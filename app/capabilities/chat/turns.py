"""The interview turn-engine mixin, split out of interviews.py: taking
a turn (prompt, ask, write-back, call recording) over the shared base.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from dataclasses import dataclass
from logging import getLogger
from uuid import UUID  # noqa: TC003

from anyio import CancelScope

from app.capabilities.chat.errors import (
    ExtractionFailedError,
    InterviewNotFoundError,
    InterviewValidationError,
    PromptRefusedError,
    ProviderCallError,
    ProviderUnavailableError,
    SessionClosedError,
)
from app.capabilities.chat.interview_base import (
    MODEL_ACTS,
    TRANSCRIPT_LIMIT,
    TRANSCRIPT_READ_LIMIT,
    InterviewServiceBase,
)
from app.capabilities.chat.merging import (
    accepted_text,
    drop_suggested,
    failure_name,
    merge_proposal,
    pending_turn,
    read_proposal,
    relations_for_prompt,
)
from app.capabilities.chat.models import AssistantTurn  # noqa: TC001
from app.capabilities.chat.parsing import (
    INTERVIEW_SCHEMA,
    InterviewAnswer,
    parse_answer,
    proposal_slots,
)
from app.capabilities.chat.prompts import (
    CHAT_KEY,
    INTERVIEW_KEY,
    ROSTER_LIMIT,
    novel_variables,
    roster_for_prompt,
    turn_line,
)
from app.capabilities.chat.schemas import TurnCreate, TurnReadback
from app.kernel.contracts.models import Entity  # noqa: TC001
from app.kernel.errors import ErrorCode, NotConfiguredError, safe_error_text
from app.kernel.llm import (
    ASSISTANT_PREFIX,
    USER_PREFIX,
    AuditedCall,
    MalformedAnswerError,
    ask_structured,
    single_line,
)
from app.kernel.llm.audit import book_attempt
from app.kernel.llm.resolution import AiDisabled, ResolvedProvider, resolve_provider
from app.kernel.prompts import PromptRenderError, render

logger = getLogger("narrare")


@dataclass(frozen=True)
class _TurnState:
    """The short read's result, held as values after its transaction ends.

    The ORM objects are detached here on purpose: step 3 loads the session
    again under the lock, and a stale identity-mapped row would hide the
    concurrent turn the merge exists for.
    """

    session_id: UUID
    novel_id: UUID
    entity_type: str
    proposal: dict[str, object] | None
    closed: bool
    turns: list[AssistantTurn]
    heading: tuple[str, str | None]
    roster: list[Entity]
    roster_cut: bool
    series_id: UUID | None = None


class TurnMixin(InterviewServiceBase):
    async def take_turn(self, session_id: UUID, payload: TurnCreate) -> TurnReadback:
        """Run one turn's three steps: the short read, the call, the write."""
        model_act = payload.act in MODEL_ACTS
        state = await self._read_turn_state(session_id, with_prompt=model_act)
        # Closed answers first, before the turn's own validation: the spec's
        # table gives a turn against a closed session one answer, and step 3
        # checks closed before it reads a suggestion too.
        if state.closed:
            raise SessionClosedError(f"session {session_id} was closed")
        text = payload.text
        pending_seq: int | None = None
        if payload.act == "accept-suggestion":
            pending = await self._pending_suggestion(session_id)
            pending_seq = pending.seq if pending is not None else None
            text = accepted_text(payload.text, pending.suggestion if pending else None)
        await self.session.commit()
        # The read's rows leave the identity map: step 3 must load the session
        # as it stands under the lock, not as step 1 saw it.
        self.session.expunge_all()

        calls: list[AuditedCall] = []
        resolved: ResolvedProvider | AiDisabled | None = None
        answer: InterviewAnswer | None = None
        if model_act:
            try:
                prompt = await self._render_prompt(state, payload, text)
            except PromptRenderError as error:
                raise PromptRefusedError(str(error)) from None
            try:
                resolved = await resolve_provider(self.session, self.user_id, CHAT_KEY)
                if resolved is None:
                    raise NotConfiguredError(ErrorCode.LLM_NOT_CONFIGURED)
                if isinstance(resolved, AiDisabled):
                    # The user's own switch, not a missing model: the central
                    # handler's coded 409 names it, and no call ran.
                    raise NotConfiguredError(ErrorCode.AI_DISABLED)
            except NotConfiguredError:
                # A missing model answers the central handler's coded 409, not
                # the generic 502: the writer can fix it in Settings, and no call ran.
                raise
            except Exception as error:
                fallback = f"the provider could not be resolved ({type(error).__name__})"
                raise ProviderUnavailableError(safe_error_text(error, fallback=fallback)) from None
            # The prompt's override read and resolution end here: nothing
            # reads the database while the provider is answering.
            await self.session.commit()
            answer = await self._ask(prompt, calls, resolved)
        try:
            return await self._write_turn(
                state, payload, text, answer, calls, resolved, pending_seq
            )
        except asyncio.CancelledError:
            # The abandoned write leaves proven sends to their own booking.
            if calls and resolved is not None:
                await self._book_calls_shielded(calls, resolved)
            raise

    async def _read_turn_state(self, session_id: UUID, *, with_prompt: bool) -> _TurnState:
        """Step 1: the session, its proposal and the turns the prompt may need."""
        session = await self.sessions.get(session_id)
        if session is None:
            raise InterviewNotFoundError("the session is absent or not yours")
        # The writer's current turn takes the transcript's last place, so the
        # model reads at most twenty conversation turns including this answer.
        turns = await self.sessions.last_turns(session_id, TRANSCRIPT_LIMIT - 1)
        heading: tuple[str, str | None] = ("", None)
        roster: list[Entity] = []
        roster_cut = False
        series_id: UUID | None = None
        if with_prompt and session.closed_at is None:
            found = await self.novels.heading(session.novel_id)
            heading = found if found is not None else ("", None)
            entities = await self.roster.names_for_novel(session.novel_id, ROSTER_LIMIT + 1)
            roster_cut = len(entities) > ROSTER_LIMIT
            roster = entities[:ROSTER_LIMIT]
            voice = await self.novels.series_voice(session.novel_id)
            series_id = voice[0] if voice is not None and voice[1] else None
        return _TurnState(
            session_id=session.id,
            novel_id=session.novel_id,
            entity_type=session.entity_type or "",
            proposal=session.proposal,
            closed=session.closed_at is not None,
            turns=turns,
            heading=heading,
            roster=roster,
            roster_cut=roster_cut,
            series_id=series_id,
        )

    async def _render_prompt(self, state: _TurnState, payload: TurnCreate, text: str) -> str:
        """Step 2: render the registered interview prompt for this turn."""
        title, genre = state.heading
        lines = [
            turn_line(ASSISTANT_PREFIX if turn.role == "assistant" else USER_PREFIX, turn.text)
            for turn in state.turns
        ]
        lines.append(turn_line(USER_PREFIX, text))
        variables: dict[str, object] = {
            **novel_variables(title, genre or ""),
            "entity_type": state.entity_type,
            "slots": json.dumps(proposal_slots(state.proposal), ensure_ascii=False),
            "relations": json.dumps(relations_for_prompt(state.proposal), ensure_ascii=False),
            "transcript": "\n".join(lines),
            "roster": roster_for_prompt(state.roster, state.roster_cut),
            "request": payload.act or "answer",
        }
        return await render(
            self.session,
            self.user_id,
            INTERVIEW_KEY,
            variables,
            novel_id=state.novel_id,
            series_id=state.series_id,
        )

    async def _ask(
        self,
        prompt: str,
        calls: list[AuditedCall],
        resolved: ResolvedProvider,
    ) -> InterviewAnswer:
        """Step 2's call: the structured ask, its audit collected while it runs."""

        async def audit(call: AuditedCall) -> None:
            calls.append(call)

        try:
            return await ask_structured(
                resolved.provider,
                prompt,
                schema=INTERVIEW_SCHEMA,
                parse=parse_answer,
                audit=audit,
                max_tokens=resolved.resolved_output_tokens,
            )
        except asyncio.CancelledError:
            # There will be no turn write. Finish the independent bookings
            # even if the request is cancelled again during cleanup.
            await self._book_calls_shielded(calls, resolved)
            raise
        except MalformedAnswerError as error:
            reason = str(error) or "the answer is not the contracted JSON"
            # Each completed attempt's own read decides its row: both failed
            # here, and each carries the reason its own answer gave.
            await self._write_calls(calls, resolved)
            raise ExtractionFailedError(reason) from None
        except Exception as error:
            # The raising attempt was audited by ask_structured too; its row
            # carries the provider error and the earlier malformed attempt
            # keeps its own extraction-failed outcome.
            await self._write_calls(calls, resolved)
            raise ProviderCallError(failure_name(error)) from None

    async def _write_turn(
        self,
        state: _TurnState,
        payload: TurnCreate,
        text: str,
        answer: InterviewAnswer | None,
        calls: list[AuditedCall],
        resolved: ResolvedProvider | None,
        accepted_seq: int | None,
    ) -> TurnReadback:
        """Step 3: lock, allocate, write, merge and audit in one transaction.

        ``accepted_seq`` is the suggestion step 1 settled on: step 3 accepts
        only that same turn, still pending, so a suggestion another turn
        created while the model answered is never accepted under an answer
        prepared for its predecessor.
        """
        locked = await self.sessions.lock(state.session_id)
        if locked is None:
            if resolved is not None:
                await self._book_calls_shielded(
                    calls,
                    resolved,
                    status="error",
                    error_code=ErrorCode.NOT_FOUND,
                )
            await self.session.rollback()
            raise InterviewNotFoundError("the session is absent or not yours")
        if locked.closed_at is not None:
            if resolved is not None:
                await self._book_calls_shielded(
                    calls,
                    resolved,
                    status="error",
                    error_code=ErrorCode.SESSION_CLOSED,
                )
            # The rollback expired every identity-map row: read the novel
            # from the step-1 state, never from ``locked`` after it.
            await self.session.rollback()
            raise SessionClosedError(f"session {state.session_id} was closed")

        pending: AssistantTurn | None = None
        if payload.act == "accept-suggestion":
            pending = await self._pending_suggestion(state.session_id)
            if pending is None or pending.seq != accepted_seq:
                reason = "the pending suggestion changed while the answer was prepared"
                if resolved is not None:
                    await self._book_calls_shielded(
                        calls,
                        resolved,
                        status="error",
                        error_code=ErrorCode.SUGGESTION_MISMATCH,
                    )
                await self.session.rollback()
                raise InterviewValidationError(ErrorCode.SUGGESTION_MISMATCH, reason)
            try:
                text = accepted_text(payload.text, pending.suggestion)
            except InterviewValidationError as error:
                if resolved is not None:
                    await self._book_calls_shielded(
                        calls,
                        resolved,
                        status="error",
                        error_code=error.code,
                    )
                await self.session.rollback()
                raise

        seq = await self.sessions.next_seq(state.session_id)
        await self.sessions.append_turn(state.session_id, seq, "user", text, act=payload.act)

        if payload.act == "reject-suggestion":
            pending = await self._pending_suggestion(state.session_id)
            if pending is not None:
                await self.sessions.set_suggestion_state(pending, "rejected")
            await self.session.commit()
            return TurnReadback(
                reply=None,
                proposal=read_proposal(locked.proposal),
                suggestion=None,
                seq=seq,
            )

        if payload.act == "drop-suggestions":
            proposal = drop_suggested(locked.proposal)
            await self.sessions.set_proposal(locked, proposal)
            await self.session.commit()
            return TurnReadback(
                reply=None,
                proposal=read_proposal(proposal),
                suggestion=None,
                seq=seq,
            )

        if answer is None or resolved is None:
            # Unreachable while MODEL_ACTS and the three acts agree; the
            # check keeps the write path typed without an assert in production.
            raise ProviderCallError("the model act produced no answer")

        if payload.act == "accept-suggestion" and pending is not None:
            await self.sessions.set_suggestion_state(pending, "accepted")

        suggestion = None
        if answer.suggestion is not None:
            suggestion = single_line(answer.suggestion) or None
        assistant_seq = seq + 1
        await self.sessions.append_turn(
            state.session_id,
            assistant_seq,
            "assistant",
            answer.reply,
            suggestion=suggestion,
            suggestion_state="pending" if suggestion is not None else None,
        )
        if payload.act == "no-idea":
            # The model proposes an answer to its last question; the proposal
            # is not changed, so a guessed slot never becomes the writer's.
            proposal = locked.proposal
        else:
            proposal = merge_proposal(locked.proposal, state.proposal, answer, payload.act)
            await self.sessions.set_proposal(locked, proposal)
        await self._record_calls(calls, resolved)
        await self.session.commit()
        return TurnReadback(
            reply=answer.reply,
            proposal=read_proposal(proposal),
            suggestion=suggestion,
            seq=assistant_seq,
        )

    async def _pending_suggestion(self, session_id: UUID) -> AssistantTurn | None:
        """The newest suggestion still pending, read over the whole transcript.

        Step 1 reads it for an accepted turn, so the prompt carries the settled
        answer; step 3 re-reads it under the session's lock, which is the
        authoritative read the settlement uses. The two settlement acts name
        the suggestion the panel showed, which may be older than the prompt's
        twenty-turn window; the read is the transcript, up to
        ``TRANSCRIPT_READ_LIMIT`` turns, so a suggestion is settled however long
        the interview ran.
        """
        turns = await self.sessions.last_turns(session_id, TRANSCRIPT_READ_LIMIT)
        return pending_turn(turns)

    async def _book_calls_shielded(
        self,
        calls: list[AuditedCall],
        resolved: ResolvedProvider,
        *,
        status: str = "ok",
        error_code: ErrorCode | None = None,
    ) -> None:
        """Finish proven sends' bookings under a shield, even across a cancel.

        A second disconnect must not interrupt the independent bookings or
        replace the original cancellation; no provider data enters the log.
        """
        if not calls:
            return
        with CancelScope(shield=True):
            booking = asyncio.create_task(
                self._write_calls(calls, resolved, status=status, error_code=error_code)
            )
            try:
                while not booking.done():
                    with suppress(asyncio.CancelledError):
                        await asyncio.shield(booking)
                # A second disconnect may have interrupted the final await.
                booking.result()
            except asyncio.CancelledError, Exception:
                # Keep the original cancellation and no provider data.
                logger.error("%s audit failed", CHAT_KEY)

    async def _write_calls(
        self,
        calls: list[AuditedCall],
        resolved: ResolvedProvider,
        *,
        status: str = "ok",
        error_code: ErrorCode | None = None,
    ) -> None:
        """A failed turn's attempted calls, each booked in its own short session.

        ``calls`` are the attempts the structured ask made; a raising attempt
        is an error with ``provider-error``, a parse-failed attempt its own
        ``extraction-failed`` row, and the rest take ``status``/``error_code``.
        ``book_attempt`` commits each attempt on its own so a turn that cannot
        commit cannot erase a call that ran.
        """
        if not calls:
            return
        await self._record_calls(
            calls,
            resolved,
            status=status,
            error_code=error_code,
        )

    async def _record_calls(
        self,
        calls: list[AuditedCall],
        resolved: ResolvedProvider,
        *,
        status: str = "ok",
        error_code: ErrorCode | None = None,
    ) -> None:
        """One anonymous booking per provider attempt, keyed by its attempt id.

        A completed attempt whose answer did not parse tells its own outcome:
        ``error``/``extraction-failed``; a raising attempt is
        ``error``/``provider-error``; every other row takes the caller's
        status. Every booking runs durably in its own short transaction under
        the attempt UUID; no prompt, answer or error text is stored.
        """
        for call in calls:
            if call.dispatch == "not_dispatched":
                # A proven non-send: nothing left, so there is no attempt to book.
                continue
            if call.failure is not None:
                row_status = "error"
                row_code: ErrorCode | None = ErrorCode.PROVIDER_ERROR
            elif call.parse_error is not None:
                row_status = "error"
                row_code = ErrorCode.EXTRACTION_FAILED
            else:
                row_status = status
                row_code = error_code
            await book_attempt(
                attempt_id=call.attempt_id,
                user_id=self.user_id,
                task_key=CHAT_KEY,
                provider_kind=resolved.kind,
                model=resolved.model,
                latency_ms=call.latency_ms,
                status=row_status,
                error_code=str(row_code) if row_code is not None else None,
                input_tokens=call.usage.input_tokens if call.usage else None,
                output_tokens=call.usage.output_tokens if call.usage else None,
                profile_id=resolved.profile_id,
                base_url=resolved.base_url,
                kind=resolved.kind,
                info=resolved.info,
            )
