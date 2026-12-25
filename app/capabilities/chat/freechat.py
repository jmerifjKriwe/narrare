"""The free chat's streaming turn lane: one session, two write paths, no writes early.

A turn runs in the shape the substrate already settled. A short read takes the
session, its last turns and the novel's heading, and ends its transaction. The
prompt renders and the provider resolves on the request session; resolution's
read is the last one, and the pooled connection goes back before the stream
holds the response open. Then the answer streams — sources prelude first,
deltas, one terminal frame — and only the done frame writes: a normal send
stores user and assistant in one transaction under the session's lock, a
regenerate appends the assistant turn alone. The write re-reads the session
under that lock, so a close that landed while the model answered wins and
nothing is stored. A stopped, failed or disconnected stream never reaches the
write at all; the one record it may leave is the attempt's anonymous usage booking.
"""

import json
from collections.abc import AsyncGenerator  # noqa: TC003
from dataclasses import dataclass
from logging import getLogger
from typing import TYPE_CHECKING, cast
from uuid import UUID  # noqa: TC003

from anyio import CancelScope
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.chat.interviews import (
    MODE_FREE_CHAT,
    TRANSCRIPT_LIMIT,
    InterviewNotFoundError,
    InterviewValidationError,
    SessionClosedError,
)
from app.capabilities.chat.prompts import CHAT_KEY, turn_line
from app.capabilities.chat.repository import AssistantSessionRepository, NovelRepository
from app.capabilities.chat.service import ChatService
from app.kernel.context import BudgetImpossibleError, input_char_budget
from app.kernel.db.session import Session
from app.kernel.embeddings import AiDisabled, EmbeddingProvider
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.llm import ASSISTANT_PREFIX, USER_PREFIX
from app.kernel.llm.audit import audited_stream
from app.kernel.llm.contract import CompletionRequest
from app.kernel.llm.resolution import ResolvedProvider, resolve_provider
from app.kernel.llm.streaming import DONE_FRAME, answer_events, error_events, error_frame
from app.kernel.prompts import PromptRenderError
from app.kernel.secrets import KeyUnavailableError

if TYPE_CHECKING:
    from app.capabilities.chat.schemas import FreeTurnCreate

logger = getLogger("narrare")


@dataclass(frozen=True)
class _TurnRead:
    """The short read's result, held as values after its transaction ends."""

    session_id: UUID
    novel_id: UUID
    question: str
    # Seq of the stored question a regenerate answers; None for a normal send.
    question_seq: int | None
    regenerate: bool
    transcript: str
    novel_title: str
    novel_genre: str


def _provider_error(frame: str) -> str:
    """The dead-provider frame in this lane's own code.

    The kernel seam spells an unclassified provider death ``unknown``; the
    free chat's surface names it ``provider-error`` — the code its failure
    face speaks. The typed failures keep their own codes, and every fact the
    seam carried (the model, the detail) rides along unchanged.
    """
    for line in frame.splitlines():
        if line.startswith("data: "):
            payload = cast("object", json.loads(line[6:]))
            if isinstance(payload, dict):
                record = cast("dict[str, object]", payload)
                if record.get("code") == "unknown":
                    record["code"] = ErrorCode.PROVIDER_ERROR.value
                    return f"event: error\ndata: {json.dumps(record)}\n\n"
            return frame
    return frame


def fits_profile_budget(resolved: ResolvedProvider, prompt: str) -> bool:
    """Whether the rendered prompt fits the resolved profile's input room.

    The room is the profile window minus the task's reserved output, estimated
    in characters by the kernel allocator. A profile whose output fills or
    exceeds the window has no input room at all and refuses the same way.
    """
    try:
        budget = input_char_budget(
            context_window=resolved.context_window,
            max_output_tokens=resolved.resolved_output_tokens,
            model=resolved.model,
        )
    except BudgetImpossibleError:
        return False
    return len(prompt) <= budget


class FreeChatService:
    """One user's free conversations: read a turn, stream it, store it on done."""

    def __init__(
        self,
        session: AsyncSession,
        user_id: UUID,
        embeddings: EmbeddingProvider | AiDisabled | None,
    ) -> None:
        self.session = session
        self.user_id = user_id
        self.chat = ChatService(session, user_id, embeddings)
        self.sessions = AssistantSessionRepository(session, user_id)
        self.novels = NovelRepository(session, user_id)

    async def stream_turn(self, session_id: UUID, payload: FreeTurnCreate) -> AsyncGenerator[str]:
        """The lane's frames for one turn: sources, deltas, one terminal frame.

        The refusals before the stream opens raise — the router writes them
        as JSON (absent 404, closed 409, mode and no-context 422, embedding
        mismatch 409). The failures /ask answers with a frame answer with a
        frame here too, byte for byte: no embedding provider, a refused
        override, a lost key, the user's own switch, a missing model.
        """
        state = await self._read_turn(session_id, payload)
        try:
            prompt, passages = await self.chat.prepare_free(
                question=state.question,
                transcript=state.transcript,
                novel_id=state.novel_id,
                novel_title=state.novel_title,
                novel_genre=state.novel_genre,
            )
        except NotConfiguredError as error:
            facts: dict[str, str] = {"detail": str(error)} if error.detail else {}
            return error_events(error.code, **facts)
        except PromptRenderError:
            logger.exception("free chat prompt refused")
            return error_events(ErrorCode.PROMPT_REFUSED)
        # Resolution reads the user's profiles on the request's own session,
        # so it must run before the connection goes back — the /ask order.
        try:
            resolved = await resolve_provider(self.session, self.user_id, CHAT_KEY)
        except KeyUnavailableError:
            logger.exception("free chat provider resolution failed")
            return error_events(ErrorCode.KEY_UNAVAILABLE)
        if isinstance(resolved, AiDisabled):
            return error_events(ErrorCode.AI_DISABLED)
        if resolved is None:
            return error_events(ErrorCode.LLM_NOT_CONFIGURED)
        if not fits_profile_budget(resolved, prompt):
            logger.warning("free chat budget refused")
            return error_events(ErrorCode.BUDGET_REFUSED)
        # The pooled connection goes back before the provider stream holds
        # the response open: nothing reads the database during the stream,
        # and the done-path write opens its own session.
        await self.session.close()
        sources = [
            {
                "chunk_id": str(passage.chunk_id),
                "document_title": passage.document_title,
                "text": passage.text,
            }
            for passage in passages
        ]
        events = answer_events(
            audited_stream(
                resolved,
                CompletionRequest.user(prompt, max_tokens=resolved.resolved_output_tokens),
                user_id=self.user_id,
                task_key=CHAT_KEY,
            ),
            prelude=[f"data: {json.dumps({'sources': sources})}\n\n"],
            log="free chat stream failed",
        )
        return self._with_write(events, state=state)

    async def _read_turn(self, session_id: UUID, payload: FreeTurnCreate) -> _TurnRead:
        """The short read: session, closed and mode checks, turns, heading.

        Closed answers before the mode check, as the interview lane's turn
        does. The read ends its transaction (`commit`) and hands back plain
        values, so nothing later reads a stale identity-mapped row.
        """
        session = await self.sessions.get(session_id)
        if session is None:
            raise InterviewNotFoundError("the session is absent or not yours")
        if session.closed_at is not None:
            raise SessionClosedError(f"session {session_id} was closed")
        if session.mode != MODE_FREE_CHAT:
            raise InterviewValidationError(
                ErrorCode.MODE_UNKNOWN,
                f"mode {session.mode!r} is not {MODE_FREE_CHAT!r}",
            )
        turns = await self.sessions.last_turns(session_id, TRANSCRIPT_LIMIT)
        heading = await self.novels.heading(session.novel_id)
        title, genre = heading if heading is not None else ("", "")
        question = payload.text
        question_seq: int | None = None
        if payload.regenerate:
            stored_turn = await self.sessions.last_completed_question_turn(session_id)
            if stored_turn is None:
                raise InterviewValidationError(
                    ErrorCode.NO_CONTEXT,
                    "there is no completed question to answer again",
                )
            question_seq, question = stored_turn
        transcript = "\n".join(
            turn_line(ASSISTANT_PREFIX if turn.role == "assistant" else USER_PREFIX, turn.text)
            for turn in turns
        )
        state = _TurnRead(
            session_id=session.id,
            novel_id=session.novel_id,
            question=question,
            question_seq=question_seq,
            regenerate=payload.regenerate,
            transcript=transcript,
            novel_title=title,
            novel_genre=genre or "",
        )
        await self.session.commit()
        return state

    async def _with_write(
        self, events: AsyncGenerator[str], *, state: _TurnRead
    ) -> AsyncGenerator[str]:
        """Yield the lane's frames; write on done, before the done frame goes out.

        Deltas accumulate as they pass. An error frame passes through
        unwritten. On the done frame the store runs first — shielded, in its
        own session — and only then is done yielded, so a reader who holds
        the done frame holds a stored pair. A regenerate superseded by a
        newer question yields the order_mismatch error frame instead of
        done (ORDER_MISMATCH's shared sentence is the generic
        changed-elsewhere one), and writes nothing. A disconnect closes
        this generator and the audited one inside it alike, and the store
        never runs.
        """
        answer: list[str] = []
        try:
            async for frame in events:
                if frame == DONE_FRAME:
                    stored = True
                    with CancelScope(shield=True):
                        stored = await self._store_answer(state, "".join(answer))
                    if stored:
                        yield frame
                    else:
                        yield error_frame(ErrorCode.ORDER_MISMATCH)
                elif frame.startswith("event: error"):
                    yield _provider_error(frame)
                else:
                    if frame.startswith("data: "):
                        try:
                            payload = json.loads(frame[6:])
                        except ValueError:
                            payload = None
                        if isinstance(payload, dict):
                            delta = cast("dict[str, object]", payload).get("delta")
                            if isinstance(delta, str):
                                answer.append(delta)
                    yield frame
        finally:
            with CancelScope(shield=True):
                await events.aclose()

    async def _store_answer(self, state: _TurnRead, answer: str) -> bool:
        """The done-path write: pair or assistant-only, under the session's lock.

        Returns whether the done frame may go out. The session is re-read
        under the lock: absent-locked or closed means the close that landed
        mid-stream wins, and nothing is written (the done frame still goes
        out, as the closed-mid-stream pin holds). A regenerate whose
        question is no longer the newest user turn — a newer question pair
        landed meanwhile, from another tab — writes nothing and returns
        False, so the caller yields an error instead of done; appending
        then would misassociate the answer under the newer question. The
        anonymous booking stands either way — audited_stream committed it
        before this write ran, not a turn.
        """
        async with Session() as session:
            sessions = AssistantSessionRepository(session, self.user_id)
            locked = await sessions.lock(state.session_id)
            if locked is None or locked.closed_at is not None:
                await session.rollback()
                return True
            if state.regenerate:
                newest = await sessions.newest_user_turn(state.session_id)
                if newest is None or newest[0] != state.question_seq:
                    await session.rollback()
                    return False
            seq = await sessions.next_seq(state.session_id)
            if state.regenerate:
                await sessions.append_turn(state.session_id, seq, "assistant", answer)
            else:
                await sessions.append_turn(state.session_id, seq, "user", state.question)
                await sessions.append_turn(state.session_id, seq + 1, "assistant", answer)
            await session.commit()
            return True
