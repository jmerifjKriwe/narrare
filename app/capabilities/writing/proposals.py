"""Writing proposals seam: the stored AI-change contract (roadmap 2.2).

One mixin of WritingService, composed by the facade in service.py. The
contract in one paragraph (design sections 6/7): a rewrite generation over
one passage lands as a stored proposal whose hunks are offset into the
stored base passage; each hunk is accepted or discarded explicitly and
exactly once; acceptance re-derives the passage from the base plus the
accepted set (bottom-up), splices it into the scene at the stored
``base_start``, and writes the scene under the proposal's running stamp —
the compare-and-swap the scene update already speaks, with the stored
stamp as ``expected_version`` and never a stamp-less write. A stamp an
outside edit moved refuses the accept, marks the proposal ``stale`` in its
own commit, and writes no scene text; discard stays allowed there.
Everything runs in the request's own transaction (constraint 3): a
successful generation's audit row rides the same commit as the proposal it
describes; a failed attempt is booked durably in its own short transaction.

The generation prompt is built here, not through the prompt registry: the
purpose marker (``PURPOSE_REWRITE``, beside ``PURPOSE_PREFIX``) is the
dispatch, and the fake answers it with a deterministic altered passage.
``prompt_version`` fingerprints this template skeleton and
``schema_version`` the one-string answer shape — the mandatory run
metadata (rules 6-7), copied onto the row, not joined to a run table that
does not cover writing runs yet (the 2.1 seam, design section 11).
"""

from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003
from datetime import UTC, datetime
from time import monotonic
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from app.capabilities.writing.base import WritingServiceBase
from app.capabilities.writing.errors import (
    HunkAlreadyDecidedError,
    NotFoundError,
    ProposalProviderError,
    ProposalStaleError,
    SceneConflictError,
    SelectionUnresolvedError,
)
from app.capabilities.writing.models import ProposalHunk
from app.capabilities.writing.scenes import body_version
from app.capabilities.writing.schemas import (
    ProposalCreate,
    ProposalHunkRead,
    ProposalRead,
    SceneRead,
)
from app.capabilities.writing.textdiff import apply_hunks, paragraph_hunks
from app.kernel.contracts.positions import lock_novel
from app.kernel.evidence import configuration_hash, content_hash, schema_fingerprint
from app.kernel.llm.audit import CallFields, book_call, record_call
from app.kernel.llm.contract import (
    PURPOSE_PREFIX,
    PURPOSE_REWRITE,
    SOURCE_PREFIX,
    CompletionRequest,
    Delta,
    Message,
    Usage,
    error_code,
    safe_failure_detail,
    single_line,
)
from app.kernel.llm.resolution import require_provider

if TYPE_CHECKING:
    from app.capabilities.writing.models import Proposal
    from app.kernel.contracts.models import Chapter, Novel, Scene
    from app.kernel.llm.resolution import ResolvedProvider

REWRITE_TASK_KEY = "writing.rewrite"
"""The resolution/audit task key the rewrite generation rides."""

REWRITE_KIND = "rewrite"
"""The first proposal kind (design section 6): later consumers add values."""

_REWRITE_INSTRUCTION = (
    "Rewrite the passage below. Keep the language and the canonical "
    "scene-prose/2 markers of the existing text. Return only the rewritten "
    "passage, without a heading or commentary."
)
"""The static half of the rewrite prompt; the fingerprint covers it."""


def _rewrite_skeleton(instruction: str | None) -> str:
    """The prompt frame ``prompt_version`` fingerprints, values excluded.

    Mirrors ``_rewrite_prompt``'s actual framing line for line — including
    the optional Instruction line, present exactly when the built prompt
    carries one — so the recorded fingerprint names the frame that was
    sent, with and without an instruction (the registry fingerprint's own
    rule, here over the in-code template).
    """
    lines = [f"{PURPOSE_PREFIX}{PURPOSE_REWRITE}", _REWRITE_INSTRUCTION]
    if instruction:
        lines.append("Instruction: {{instruction}}")
    lines.append(f"{SOURCE_PREFIX}{{{{passage}}}}")
    return "\n".join(lines)


REWRITE_SCHEMA: dict[str, object] = {"type": "string"}
"""The answer shape the generation contracts: one canonical-prose string.
Recorded as ``schema_version``; not sent as ``response_schema`` — the builder
chose the purpose marker over a JSON envelope so provider output stays the
prose itself, byte-exact for the diff (contract.py, ``PURPOSE_REWRITE``)."""


def _rewrite_prompt(passage: str, instruction: str | None) -> str:
    """The generation prompt: purpose line, instruction, passage last.

    The passage rides behind ``SOURCE_PREFIX`` as the final block, which is
    where the fake's rewrite branch reads it; the writer instruction is
    collapsed to one line so it can never pose as a marker.
    """
    lines = [f"{PURPOSE_PREFIX}{PURPOSE_REWRITE}", _REWRITE_INSTRUCTION]
    if instruction:
        lines.append(f"Instruction: {single_line(instruction)}")
    lines.append(f"{SOURCE_PREFIX}{passage}")
    return "\n".join(lines)


def _recompute_status(current: str, hunks: Sequence[ProposalHunk]) -> str:
    """The proposal status after a hunk decision (design section 7's table).

    One function for every door, accept, hunk discard and proposal discard
    alike: while hunks pend, the proposal is ``partially_applied`` once one
    hunk landed and ``pending`` before that (a discard that leaves others
    pending changes nothing); with none pending it is ``applied`` if any
    hunk was accepted, else ``discarded`` — the proposal-discard precedence
    falls out of the same rule. A ``stale`` proposal stays stale while
    hunks pend (accept stays refused there); when its last pending hunk is
    discarded it lands by the same truth rule as every other door —
    ``applied`` when at least one hunk was accepted (landed changes stay
    visible as applied), else ``discarded``. Coordinator decision,
    superseding the design section 7 table's stale row: discard writes no
    scene text, so it is never refused by the stamp.
    """
    pending = any(hunk.status == "pending" for hunk in hunks)
    accepted = any(hunk.status == "accepted" for hunk in hunks)
    if current == "stale":
        return "stale" if pending else ("applied" if accepted else "discarded")
    if pending:
        return "partially_applied" if accepted else "pending"
    return "applied" if accepted else "discarded"


class ProposalMixin(WritingServiceBase):
    async def _record_rewrite_call(
        self,
        resolved: ResolvedProvider,
        *,
        attempt_id: UUID,
        prompt: str,
        response_text: str,
        latency_ms: int,
        usage: Usage | None,
        status: str,
        novel_id: UUID,
        error: str | None = None,
        code: str | None = None,
        durable: bool = False,
    ) -> None:
        """Record one generation attempt, keyed by its stable attempt id.

        The ok row is added to the caller's session and rides the proposal
        commit (constraint 3); ``durable`` books a failed attempt in its
        own short transaction via ``book_call`` so a later rollback cannot
        erase a paid-for call. ``error``/``code`` carry the failure on the
        error bookings; the ok booking leaves them NULL.
        """
        fields: CallFields = {
            "user_id": self.user_id,
            "task_key": REWRITE_TASK_KEY,
            "provider_kind": resolved.kind,
            "model": resolved.model,
            "latency_ms": latency_ms,
            "status": status,
            "prompt_text": prompt,
            "response_text": response_text,
            "input_tokens": usage.input_tokens if usage else None,
            "output_tokens": usage.output_tokens if usage else None,
            "novel_id": novel_id,
            "error": error,
            "error_code": code,
            "profile_id": resolved.profile_id,
            "base_url": resolved.base_url,
            "kind": resolved.kind,
            "info": resolved.info,
        }
        if durable:
            await book_call(attempt_id=attempt_id, **fields)
            return
        await record_call(self.session, attempt_id=attempt_id, **fields)

    async def _proposal_scope(self, novel_id: UUID, scene_id: UUID) -> tuple[Novel, Scene, Chapter]:
        """The novel, scene and chapter the nested path names, scoped.

        The novel answers 404 ``novel not found`` when absent or another
        user's; the scene answers 404 ``scene not found`` the same way, and
        a scene the named novel does not hold (through its chapter) is the
        same absence — the nested path never confirms another book's shelf.
        """
        novel = await self.novels.get(novel_id)
        if novel is None:
            raise NotFoundError("novel not found")
        scene = await self.get_scene(scene_id)
        chapter = await self.get_chapter(scene.chapter_id, message="scene not found")
        if chapter.novel_id != novel_id:
            raise NotFoundError("scene not found")
        return novel, scene, chapter

    def _proposal_read(self, proposal: Proposal, hunks: Sequence[ProposalHunk]) -> ProposalRead:
        """One proposal row as the response shape, its hunks in review order."""
        return ProposalRead.model_validate(proposal).model_copy(
            update={"hunks": [ProposalHunkRead.model_validate(hunk) for hunk in hunks]}
        )

    async def _locked_proposal(
        self, novel_id: UUID, scene_id: UUID, proposal_id: UUID
    ) -> tuple[Proposal, list[ProposalHunk]]:
        """The proposal and its hunks locked, scoped to the nested path.

        A proposal another user owns, or one filed under another novel or
        scene, answers the scoped 404 ``proposal not found`` — existence
        under a different parent is not confirmed. The caller holds the
        book lock already (``lock_novel`` first, the house order), so the
        row locks taken here queue behind it instead of deadlocking a
        scene save that took the book first.
        """
        proposal = await self.proposals.locked(proposal_id)
        if proposal is None or proposal.novel_id != novel_id or proposal.scene_id != scene_id:
            raise NotFoundError("proposal not found")
        hunks = list(await self.proposal_hunks.locked_for_proposal(proposal_id))
        return proposal, hunks

    @staticmethod
    def _find_hunk(hunks: Sequence[ProposalHunk], hunk_id: UUID) -> ProposalHunk:
        """The named hunk of the locked set, or the scoped 404 ``hunk not found``."""
        hunk = next((row for row in hunks if row.id == hunk_id), None)
        if hunk is None:
            raise NotFoundError("hunk not found")
        return hunk

    @staticmethod
    def _require_pending(hunk: ProposalHunk) -> None:
        """Exactly-once: a decided hunk refuses the second decision, either door."""
        if hunk.status != "pending":
            raise HunkAlreadyDecidedError(hunk.proposal_id, hunk.id)

    async def _reload_scene(self, scene: Scene) -> Scene:
        """The scene re-read scoped and fresh, or ``scene not found``.

        The refusal faces build their SceneRead from the committed row, not
        the instance this session loaded before its locks: the scoped
        repository query (user scope, ``populate_existing``) re-reads it,
        and a row deleted mid-flight answers the same scoped 404 every
        other door gives — never a refresh of a dead instance.
        """
        fresh = await self.scenes.get_fresh(scene.id)
        if fresh is None:
            raise NotFoundError("scene not found")
        return fresh

    async def _stale_refusal(self, proposal: Proposal, scene: Scene) -> ProposalStaleError:
        """Record ``stale`` in its own commit and build the refusal it raises.

        The one write a refused accept makes: the proposal's status, so the
        panel can say honestly that the scene changed underneath it. The
        scene text is never touched on this path (byte-identical stands).
        """
        proposal.status = "stale"
        await self.session.commit()
        scene = await self._reload_scene(scene)
        (words,) = await self.scenes.count_words(scene.body)
        return ProposalStaleError(proposal.id, self._scene_with_words(scene, words))

    async def create_proposal(
        self, novel_id: UUID, scene_id: UUID, payload: ProposalCreate
    ) -> ProposalRead | None:
        """Generate a rewrite proposal over one passage and store its hunks.

        Two phases over the request's own transaction. Phase one reads the
        scene unlocked: the carried ``expected_version`` must equal the
        committed body's stamp (the house CAS refusal, ``SceneConflictError``
        carrying the stored scene) and the passage must resolve to exactly
        one occurrence in the canonical body — absent or ambiguous refuses
        409 before any provider call. The read transaction then ends, so no
        lock or connection is held while the provider answers. Phase two
        takes the book lock and re-checks both facts against the committed
        body — a save that landed mid-generation refuses the same way,
        storing nothing — then audits the call and stores proposal and
        hunks in the one commit. A generation equal to the base diffs to
        zero hunks: no proposal is stored (the audit stands) and the caller
        answers the honest no-change ``None``.

        Return the stored proposal with its hunks, or ``None`` for no
        change. Raise NotFoundError for an absent or unowned novel/scene,
        SceneConflictError for a moved stamp, SelectionUnresolvedError for
        an unresolvable passage, the coded ``NotConfiguredError`` when no
        provider serves (or AI is off), ProposalProviderError when the
        provider dies mid-answer, and the passthrough ``KeyUnavailableError``
        (503, its own code) when a stored key cannot be produced. A call
        that ran is always booked (``ok`` beside the proposal or its no-change
        commit, ``error`` in its own short transaction on the failure paths);
        a call that never ran books nothing.
        """
        await self._require_user()
        _novel, scene, _chapter = await self._proposal_scope(novel_id, scene_id)
        body = await self.scenes.committed_body(scene.id)
        if body is None:
            raise NotFoundError("scene not found")
        if body_version(body) != payload.expected_version:
            # The conflict face shows the stored scene, re-read: the
            # pre-read instance may predate the committed body just read.
            scene = await self._reload_scene(scene)
            (words,) = await self.scenes.count_words(scene.body)
            raise SceneConflictError(self._scene_with_words(scene, words))
        first = body.find(payload.passage)
        if first < 0 or body.find(payload.passage, first + 1) >= 0:
            raise SelectionUnresolvedError
        base_start = first
        # The read transaction ends here: the commit releases the scene
        # row — no lock on it is held while the provider answers (the
        # chat turn's own order). require_provider opens a fresh pool
        # transaction for its resolution reads, and that transaction
        # stays open across the generation below; what it never holds
        # is the scene row's lock. A lost key
        # (KeyUnavailableError, 503 key-unavailable) and a missing or
        # disabled provider (NotConfiguredError, coded 409) pass through
        # unchanged — their own codes name the remedy, and no call ran, so
        # no audit row claims one.
        await self.session.commit()
        resolved = await require_provider(self.session, self.user_id, REWRITE_TASK_KEY)
        prompt = _rewrite_prompt(payload.passage, payload.instruction)
        request = CompletionRequest(
            messages=(Message(role="user", content=prompt),),
            temperature=resolved.temperature,
            max_tokens=resolved.resolved_output_tokens,
        )
        attempt_id = uuid4()
        pieces: list[str] = []
        usage: Usage | None = None
        started = monotonic()
        try:
            async for event in resolved.provider.stream(request):
                if isinstance(event, Delta):
                    pieces.append(event.text)
                elif isinstance(event, Usage):
                    usage = event
        except Exception as error:
            # The call was paid for, so it is booked — status error, the
            # partial answer included — in its own short transaction before
            # the refusal raises (the stream finalizer's rule). Nothing else
            # was written; the booking is the only side effect.
            detail = safe_failure_detail(error) or (
                f"the provider call failed ({type(error).__name__})"
            )
            await self._record_rewrite_call(
                resolved,
                attempt_id=attempt_id,
                prompt=prompt,
                response_text="".join(pieces),
                latency_ms=round((monotonic() - started) * 1000),
                usage=usage,
                status="error",
                novel_id=novel_id,
                error=detail,
                code=str(error_code(error)),
                durable=True,
            )
            await self.session.commit()
            raise ProposalProviderError(detail) from None
        proposed = "".join(pieces)
        latency_ms = round((monotonic() - started) * 1000)
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        current = await self.scenes.committed_body(scene.id)
        if current is None:
            # Deleted under the generation: the call still happened and is
            # booked first (its own short transaction, the neighbour branch's
            # rule) — the audit row carries no scene reference, so the
            # booking stands without the row it raced.
            await self._record_rewrite_call(
                resolved,
                attempt_id=attempt_id,
                prompt=prompt,
                response_text=proposed,
                latency_ms=latency_ms,
                usage=usage,
                status="error",
                novel_id=novel_id,
                error="the scene disappeared while the rewrite was generating",
                durable=True,
            )
            await self.session.commit()
            raise NotFoundError("scene not found")
        if body_version(current) != payload.expected_version or (
            current[base_start : base_start + len(payload.passage)] != payload.passage
        ):
            # The generation raced a save and lost: booked as the error it
            # is for this request, in its own short transaction, before the
            # refusal — the call happened and must not vanish from the audit.
            await self._record_rewrite_call(
                resolved,
                attempt_id=attempt_id,
                prompt=prompt,
                response_text=proposed,
                latency_ms=latency_ms,
                usage=usage,
                status="error",
                novel_id=novel_id,
                error="the scene changed while the rewrite was generating",
                durable=True,
            )
            await self.session.commit()
            scene = await self._reload_scene(scene)
            (words,) = await self.scenes.count_words(scene.body)
            raise SceneConflictError(self._scene_with_words(scene, words))
        specs = paragraph_hunks(payload.passage, proposed)
        await self._record_rewrite_call(
            resolved,
            attempt_id=attempt_id,
            prompt=prompt,
            response_text=proposed,
            latency_ms=latency_ms,
            usage=usage,
            status="ok",
            novel_id=novel_id,
        )
        if not specs:
            await self.session.commit()
            return None
        proposal = await self.proposals.create(
            novel_id=novel_id,
            scene_id=scene.id,
            kind=REWRITE_KIND,
            status="pending",
            body_version=body_version(current),
            base_passage=payload.passage,
            base_start=base_start,
            instruction=payload.instruction,
            prompt_version=content_hash(_rewrite_skeleton(payload.instruction)),
            schema_version=schema_fingerprint(REWRITE_SCHEMA),
            model_config_hash=configuration_hash(resolved),
            job_id=None,
            run_id=None,
            source_version_id=None,
        )
        # One batch flush for the whole hunk set: the creation already
        # holds the novel lock, and a flush per hunk would only stretch
        # it. The list order is the ordinal order the specs came in.
        hunks = await self.proposal_hunks.create_many(
            [
                ProposalHunk(
                    user_id=self.user_id,
                    proposal_id=proposal.id,
                    ordinal=spec.ordinal,
                    base_start=spec.base_start,
                    base_end=spec.base_end,
                    replacement=spec.replacement,
                    quote=spec.quote,
                    prefix=spec.prefix,
                    suffix=spec.suffix,
                )
                for spec in specs
            ]
        )
        await self.session.commit()
        return self._proposal_read(proposal, hunks)

    async def list_proposals(
        self, novel_id: UUID, scene_id: UUID, status: str
    ) -> Sequence[ProposalRead]:
        """One scene's proposals in the requested state, hunks included, oldest first."""
        _novel, scene, _chapter = await self._proposal_scope(novel_id, scene_id)
        proposals = await self.proposals.list_for_scene(scene.id, status)
        hunks = await self.proposal_hunks.list_for_proposals([row.id for row in proposals])
        by_proposal: dict[UUID, list[ProposalHunk]] = {}
        for hunk in hunks:
            by_proposal.setdefault(hunk.proposal_id, []).append(hunk)
        return [
            self._proposal_read(proposal, by_proposal.get(proposal.id, []))
            for proposal in proposals
        ]

    async def accept_hunk(
        self, novel_id: UUID, scene_id: UUID, proposal_id: UUID, hunk_id: UUID
    ) -> SceneRead:
        """Accept one pending hunk: splice its effect into the scene, once.

        Lock order is the house order that cannot deadlock a scene save:
        the book's row first (``lock_novel``), then the proposal, then its
        hunks — all ``FOR UPDATE``, all scoped. A decided hunk refuses
        ``hunk_already_decided`` before anything else. The accept carries
        no client stamp: the proposal's stored ``body_version`` is compared
        against the committed body read under the lock, and a mismatch (or
        the passage segment no longer being the previously derived one)
        records the proposal ``stale`` and refuses ``proposal-stale`` with
        no scene write. On a match the passage is re-derived from the
        stored base plus the accepted set including this hunk, applied
        bottom-up, and spliced over the previously derived passage's span
        at ``base_start`` — so accepts of sibling hunks compose in any
        order, and only an edit the proposal did not make can stale it.
        The write is the manual equivalent of ``update_scene`` with
        ``expected_version`` set to the stored stamp: the same
        compare-under-the-novel-lock, done here instead of there so the
        hunk decision and the stamp advance commit atomically with it
        (``update_scene`` commits internally) — and with canonicalization
        deliberately skipped, because the derived body is the stored
        canonical text with opaque replacements swapped in, never
        re-parsed (design R2). The write itself rides the scene
        repository's own save (word counts and the novel timestamp
        inherited), the activity diff counts in the
        same transaction, and the hunk, the proposal's advanced stamp and
        its recomputed status commit together. Return the updated scene
        read with its new stamp; raise NotFoundError scoped, the two coded
        409s above.
        """
        await self._require_user()
        _novel, scene, _chapter = await self._proposal_scope(novel_id, scene_id)
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        proposal, hunks = await self._locked_proposal(novel_id, scene.id, proposal_id)
        hunk = self._find_hunk(hunks, hunk_id)
        self._require_pending(hunk)
        committed = await self.scenes.committed_body(scene.id)
        if committed is None:
            raise NotFoundError("scene not found")
        if proposal.status == "stale" or body_version(committed) != proposal.body_version:
            # A stale proposal's accept stays refused even if the scene
            # later returned to the stamped text: staleness was recorded
            # honestly and the writer discards or regenerates (D5).
            if proposal.status == "stale":
                scene = await self._reload_scene(scene)
                (words,) = await self.scenes.count_words(committed)
                raise ProposalStaleError(proposal.id, self._scene_with_words(scene, words))
            raise await self._stale_refusal(proposal, scene)
        accepted = [row for row in hunks if row.status == "accepted"]
        regions = [(row.base_start, row.base_end, row.replacement) for row in accepted]
        previously = apply_hunks(proposal.base_passage, regions)
        span_end = proposal.base_start + len(previously)
        if committed[proposal.base_start : span_end] != previously:
            raise await self._stale_refusal(proposal, scene)
        derived = apply_hunks(
            proposal.base_passage, [*regions, (hunk.base_start, hunk.base_end, hunk.replacement)]
        )
        new_body = committed[: proposal.base_start] + derived + committed[span_end:]
        old_words, new_words = await self.scenes.count_words(committed, new_body)
        scene = await self.scenes.save(scene, {"body": new_body}, novel_id)
        # The landed write shares the one anchor hook (autosave/restore):
        # passage comments re-resolve against the accepted body in this
        # same transaction (existence-guarded inside the hook).
        await self._reresolve_scene(scene)
        delta = new_words - old_words
        if delta:
            await self.daily_words.add_words(novel_id, datetime.now(UTC).date(), delta)
        hunk.status = "accepted"
        hunk.decided_at = datetime.now(UTC)
        proposal.body_version = body_version(new_body)
        proposal.status = _recompute_status(proposal.status, hunks)
        await self.session.commit()
        return self._scene_with_words(scene, new_words)

    async def discard_hunk(
        self, novel_id: UUID, scene_id: UUID, proposal_id: UUID, hunk_id: UUID
    ) -> ProposalRead:
        """Discard one pending hunk under lock and recompute the proposal.

        The exactly-once rule is the accept's own: a decided hunk refuses
        ``hunk_already_decided`` on this door too. Discard writes no scene
        text, so a ``stale`` proposal discards honestly — its status lands
        ``discarded`` once the last pending hunk is gone.
        """
        await self._require_user()
        _novel, scene, _chapter = await self._proposal_scope(novel_id, scene_id)
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        proposal, hunks = await self._locked_proposal(novel_id, scene.id, proposal_id)
        hunk = self._find_hunk(hunks, hunk_id)
        self._require_pending(hunk)
        hunk.status = "discarded"
        hunk.decided_at = datetime.now(UTC)
        proposal.status = _recompute_status(proposal.status, hunks)
        await self.session.commit()
        return self._proposal_read(proposal, hunks)

    async def discard_proposal(
        self, novel_id: UUID, scene_id: UUID, proposal_id: UUID
    ) -> ProposalRead:
        """Discard the whole proposal: every pending hunk discarded at once.

        Proposal-level housekeeping, never acceptance — no scene text
        moves. The precedence rule decides the landing status: ``applied``
        when at least one hunk was accepted, else ``discarded`` (the same
        recompute the per-hunk doors run, with no pending left). Discarding
        an already-decided proposal is a no-op read of its settled state.
        """
        await self._require_user()
        _novel, scene, _chapter = await self._proposal_scope(novel_id, scene_id)
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        proposal, hunks = await self._locked_proposal(novel_id, scene.id, proposal_id)
        for hunk in hunks:
            if hunk.status == "pending":
                hunk.status = "discarded"
                hunk.decided_at = datetime.now(UTC)
        proposal.status = _recompute_status(proposal.status, hunks)
        await self.session.commit()
        return self._proposal_read(proposal, hunks)
