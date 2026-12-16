"""Reading and writing prompt overrides, and the save-time gate.

The key set is closed — the registry's bundled prompts are what a user may
re-voice — so an unknown key is a 404 and every write validates first. The
gate renders the saved source through the same sandboxed renderer the real
call uses, at sample scope (the sample variables every bundled prompt
registers), and refuses by name: the render's own reason, the key's
contract, the scope rules. A refusal stores nothing; an accepted save lands
through the repository's atomic upsert, so a double submit or a true race
is one saved row, never a 500.

Every ``novel_id`` is checked against the user's own novels before it
reaches a write: an id that names another user's novel is a named 422,
never a trusted foreign key.

The preview (W8) renders a source at sample scope through the same sandbox
and answers the text beside the provenance and the diagnostics — no model
call, nothing persisted. The live test gates the editor draft through the
save gate, then hands the call to the key's own assembly (the registry's
``assemble`` slot — the capability's real context builder) and the key's
task cascade, after claiming the user's one live test per window.
"""

from dataclasses import dataclass
from time import monotonic
from typing import Final
from uuid import UUID  # noqa: TC003

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.prompts.schemas import (
    PromptDetail,
    PromptDiff,
    PromptOverride,
    PromptPreview,
    PromptPreviewDiagnostics,
    PromptSummary,
    PromptVariable,
    PromptVariableProvenance,
)
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.context import BudgetImpossibleError
from app.kernel.contracts.models import Novel
from app.kernel.embeddings.contract import EmbeddingProvider  # noqa: TC001  the live test's param
from app.kernel.errors import CodedError, DomainError, ErrorCode, NotConfiguredError
from app.kernel.llm import (
    ASSISTANT_PREFIX,
    PURPOSE_PREFIX,
    RELATIONS_PREFIX,
    REQUEST_PREFIX,
    ROSTER_PREFIX,
    SLOTS_PREFIX,
    SOURCE_PREFIX,
    TURNS_PREFIX,
    TYPE_PREFIX,
    USER_PREFIX,
)
from app.kernel.llm.resolution import AiDisabled, ResolvedProvider, resolve_provider
from app.kernel.prompts import (
    REASONS,
    LiveContextMissingError,
    LiveTestContext,
    PromptRenderError,
    PromptSpec,
    get_registry,
    referenced_names,
    render_source,
)
from app.kernel.prompts.models import PromptTemplate, PromptTemplateRepository

REFUSAL_REASONS: Final[tuple[str, ...]] = (
    "novel-scope",
    "series-scope",
    "unknown-novel",
    "contract",
)
"""The gate's own refusals, beside the render's vocabulary (``REASONS``)."""

UNCONDITIONAL_SERIES_KEYS: Final[frozenset[str]] = frozenset(
    {"knowledge.extract-entities", "knowledge.check-consistency"}
)
"""Keys whose production render resolves the series tier unconditionally.

Contract 2.6 Task 5 splits the bundled keys by the volume opt-out
(``Novel.inherit_series_voice``): the versioned analyses — extraction and
consistency — ride their novel's series tier whenever the novel belongs
to a series (their prompts are fingerprinted per run, Rule 7), while
``writing.continuation`` and the chat keys (``chat.free-chat``,
``knowledge.entity-interview``) ride it only while the volume inherits
the series voice. Every editor read and the live test resolve the series
scope per key by this split, so the template a surface shows or tests is
the template production would execute (Greptile F3). The frontend
twin is ``UNCONDITIONAL_SERIES_KEYS`` in ``PromptsPage.tsx`` — keep the
two sets in step (Greptile round 2 drift guard): a key added here must
be added there, or the editor will show a scope production never runs."""

LIVE_TEST_COOLDOWN_SECONDS: Final[float] = 30.0
"""The per-user live-test window: one test, then the wait.

The limit guards the provider's cost, not the reads: the window is peeked
before the capability's assembly runs (a clearly rate-limited request
never reaches the context reads, chat's embedding call among them) and
claimed only once its draft passed the gate, its real context assembled
and the provider call is the next thing that would happen — a refused or
context-less test burns nothing.
"""

_LIVE_TEST_LAST: dict[UUID, float] = {}
"""The ledger of claims: each user's monotonic time of their last live test."""


class LiveTestRateLimitedError(CodedError, RuntimeError):
    """The user's last live test is still inside the window.

    ``retry_after`` carries the remaining seconds, whole — the Retry-After
    header's number.
    """

    status = 429
    code = ErrorCode.RATE_LIMITED

    def __init__(self, retry_after: float) -> None:
        super().__init__(
            f"a live test just ran; the next one is allowed in {retry_after:.0f} seconds"
        )
        self.retry_after = max(1, round(retry_after))

    @property
    def headers(self) -> dict[str, str]:
        return {"Retry-After": str(self.retry_after)}


class PromptNotFoundError(DomainError, LookupError):
    """No bundled prompt carries the key."""

    status = 404


class PromptSeriesNotFoundError(DomainError, LookupError):
    """No series of the caller's carries the id (Contract 2.6).

    The series scope's ownership read is the kernel's
    ``EffectiveCanonRepository.get_series``: another user's series and
    an invented id read absent alike, and the answer is the 404 — the
    scope names nothing the caller may write into.
    """

    status = 404


class PromptRefusedError(DomainError, ValueError):
    """The save-time gate refuses; ``reason`` names which refusal, the message says more.

    ``reason`` is one of :data:`REFUSAL_REASONS` or the render's own
    vocabulary (:data:`REASONS`) — a reason outside the union is a
    programming error and raises before any 422 can carry it. A cause that
    names itself carries its fact as data: ``line`` for a syntax error,
    ``name`` for an undefined variable or an unresolved include; a cause that
    names nothing carries neither.
    """

    status = 422

    def __init__(
        self,
        reason: str,
        detail: str,
        *,
        line: int | None = None,
        name: str | None = None,
    ) -> None:
        if reason not in REFUSAL_REASONS and reason not in REASONS:
            raise ValueError(
                f"'{reason}' is outside the refusal vocabulary {REFUSAL_REASONS + REASONS}"
            )
        self.reason = reason
        self.line = line
        self.name = name
        super().__init__(detail)

    def response_detail(self) -> dict[str, object]:
        body: dict[str, object] = {"reason": self.reason, "detail": str(self)}
        if self.line is not None:
            body["line"] = self.line
        if self.name is not None:
            body["name"] = self.name
        return body


def _bundled_include(name: str) -> str:
    """The include chain of a purely bundled render: bundled resolves bundled."""
    return get_registry().spec(name).template  # unknown -> include-missing


def _read_series_scope(
    key: str,
    novel: Novel | None,
    novel_id: UUID | None,
    series_id: UUID | None,
) -> UUID | None:
    """The series scope one editor read resolves under, per key (Greptile F3).

    The production rule, read-side: a bare series ask (no novel) and an
    explicit series that is not the volume's own series resolve as
    asked — the caller named that scope. The volume's own series
    resolves by the key's production rule (:data:`UNCONDITIONAL_SERIES_KEYS`):
    knowledge keys always, the gated keys only while the volume
    inherits the series voice. An opted-out volume's writing key then
    reads novel -> global exactly as its continuation renders, while
    its knowledge keys still show the series tier production executes.
    """
    if series_id is None:
        return None
    if novel_id is None or novel is None:
        return series_id
    if novel.series_id != series_id:
        return series_id
    if key in UNCONDITIONAL_SERIES_KEYS or novel.inherit_series_voice:
        return series_id
    return None


def _override_of(row: PromptTemplate | None) -> PromptOverride | None:
    """The row as a read shows it: which tier answered, and its content."""
    if row is None:
        return None
    if row.novel_id is not None:
        scope = "novel"
    elif row.series_id is not None:
        scope = "series"
    else:
        scope = "global"
    return PromptOverride(scope=scope, content=row.content)


class PromptService:
    """The overrides over the registry; the commit is always here."""

    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        self.session = session
        self.user_id = user_id

    def _repository(self) -> PromptTemplateRepository:
        return PromptTemplateRepository(self.session, self.user_id)

    def _spec(self, key: str) -> PromptSpec:
        """The bundled spec for the key; an unknown key is the 404."""
        try:
            return get_registry().spec(key)
        except KeyError:
            raise PromptNotFoundError(f"unknown prompt key: '{key}'") from None

    async def _require_novel(self, novel_id: UUID) -> None:
        """The authorized read behind every ``novel_id``: the user's own novel.

        A foreign or invented id is refused by name — the scope's write is
        never allowed to ride on an id nobody authorized.
        """
        owned = await self.session.scalar(
            select(Novel.id).where(Novel.id == novel_id, Novel.user_id == self.user_id)
        )
        if owned is None:
            raise PromptRefusedError(
                "unknown-novel",
                f"no novel '{novel_id}' of yours; an override's novel must be one of yours",
            )

    async def _require_series(self, series_id: UUID) -> None:
        """The authorized read behind every ``series_id``: the caller's series.

        The kernel's scoped ``get_series`` is the one ownership read
        (Rule 1 — no import of writing's series repository): a foreign
        or invented id is the 404, never a trusted foreign key.
        """
        series = await EffectiveCanonRepository(self.session, self.user_id).get_series(series_id)
        if series is None:
            raise PromptSeriesNotFoundError(f"no series '{series_id}' of yours")

    async def _require_series_context(
        self, spec: PromptSpec, novel_id: UUID | None, series_id: UUID
    ) -> None:
        """The live test's series scope (fix round 1, I-1; per key, Greptile F3):
        the request's series context must be the volume's own series,
        admitted by the key's production rule.

        A series context rides a novel context, only where the key
        carries the scope, and only for the series the volume belongs
        to — anything else is the named 422, refused before any
        provider call, so the executed template can never ride a scope
        the editor did not show. A foreign series id is the 404, like
        every series read. The inherit opt-out gates only the keys
        production gates (:data:`UNCONDITIONAL_SERIES_KEYS` excepted):
        an opted-out volume tests its knowledge keys at their real
        series scope and is refused the rest.
        """
        if novel_id is None:
            raise PromptRefusedError(
                "series-scope",
                "a series live test names its volume; test it at a novel scope",
            )
        if not spec.novel_scopable:
            raise PromptRefusedError(
                "series-scope",
                f"'{spec.key}' carries no series scope; test it without a series",
            )
        await self._require_series(series_id)
        novel = await EffectiveCanonRepository(self.session, self.user_id).owned_novel(novel_id)
        if novel is None or novel.series_id != series_id:
            raise PromptRefusedError(
                "series-scope",
                "this volume does not inherit that series; test it at the volume's own scope",
            )
        if spec.key not in UNCONDITIONAL_SERIES_KEYS and not novel.inherit_series_voice:
            raise PromptRefusedError(
                "series-scope",
                "this volume does not inherit that series; test it at the volume's own scope",
            )

    def _refuse_scope(
        self, spec: PromptSpec, novel_id: UUID | None, series_id: UUID | None = None
    ) -> None:
        """A ``novel_id``/``series_id`` is only legal where the key carries it.

        Deliberate asymmetry (WP4 follow-up #392): ``detail`` and ``diff`` accept
        a ``novel_id`` for any key and fall back to the global tier when the key
        is not novel-scopable, so a page can render in a novel context; ``save``
        and ``delete`` refuse a novel scope for such a key, because there is no
        per-novel row to write or remove. The series scope rides the same
        rule (Contract 2.6): a series override exists only where a novel
        override could, and a write names at most one scope. No override
        leaks either way.
        """
        if novel_id is not None and series_id is not None:
            raise PromptRefusedError(
                "series-scope",
                "an override lives in one scope: name a novel or a series, not both",
            )
        if novel_id is not None and not spec.novel_scopable:
            raise PromptRefusedError(
                "novel-scope",
                f"'{spec.key}' carries no novel scope; save it without a novel",
            )
        if series_id is not None and not spec.novel_scopable:
            raise PromptRefusedError(
                "series-scope",
                f"'{spec.key}' carries no series scope; save it without a series",
            )

    async def validate(
        self, key: str, content: str, novel_id: UUID | None = None, *, series_id: UUID | None = None
    ) -> None:
        """The save-time gate: refuse by name, store nothing.

        Design note (WP4 follow-up #389): the gate resolves ``{% include %}``
        for this key to the content being saved and every other key to its
        bundled template, so an override that includes another key validates
        against that key's bundled (sample) variables. A hand-set template can
        include another key, and call-time render walks the full chain;
        chain-resolved validation at save time is deferred — the bundled target
        is the contract the gate checks.

        The unknown key is the 404; ``novel_id`` is checked for scope and
        ownership; the content renders through the sandbox at sample scope —
        includes resolving to the saved content for this key, to the bundled
        templates for the others — and the key's contract runs over the
        render. Every refusal is a :class:`PromptRefusedError` the router
        answers with a 422 naming the reason.
        """
        spec = self._spec(key)
        self._refuse_scope(spec, novel_id, series_id)
        if novel_id is not None:
            await self._require_novel(novel_id)
        if series_id is not None:
            await self._require_series(series_id)

        def include(name: str) -> str:
            # The chain at sample scope: this key's chain resolves to the
            # content being saved, every other key to its bundled template.
            if name == key:
                return content
            return get_registry().spec(name).template  # unknown -> include-missing

        try:
            rendered = render_source(content, spec.sample_variables(), include=include)
        except PromptRenderError as error:
            raise PromptRefusedError(
                error.reason, error.detail, line=error.line, name=error.name
            ) from None
        if spec.contract is not None and not spec.contract(rendered):
            raise PromptRefusedError(
                "contract",
                f"the rendered prompt fails the contract of '{key}': "
                "the frame the caller depends on did not survive the re-voice",
            )

    async def list(
        self, novel_id: UUID | None, *, series_id: UUID | None = None
    ) -> list[PromptSummary]:
        """Every bundled key with its facts and its override tiers."""
        if novel_id is not None:
            await self._require_novel(novel_id)
        if series_id is not None:
            await self._require_series(series_id)
        novel = (
            await EffectiveCanonRepository(self.session, self.user_id).owned_novel(novel_id)
            if novel_id is not None
            else None
        )
        registry = get_registry()
        registered = registry.keys()
        repository = self._repository()
        summaries: list[PromptSummary] = []
        for key in registered:
            spec = registry.spec(key)
            global_row = await repository.effective(key, None)
            novel_row = await repository.effective(key, novel_id) if novel_id is not None else None
            # One list ask carries every key: the series tier resolves per
            # key by the production rule (Greptile F3), so an opted-out
            # volume's catalog marks its knowledge keys' series face and
            # its writing key's inherited face in the same answer.
            scoped_series_id = _read_series_scope(key, novel, novel_id, series_id)
            series_row = (
                await repository.effective(key, None, series_id=scoped_series_id)
                if scoped_series_id is not None
                else None
            )
            summaries.append(
                PromptSummary(
                    key=key,
                    novel_scopable=spec.novel_scopable,
                    override_global=global_row is not None,
                    override_novel=novel_row is not None and novel_row.novel_id is not None,
                    override_series=series_row is not None and series_row.series_id is not None,
                    bundled_summary=_bundled_summary(spec),
                )
            )
        return summaries

    async def detail(
        self, key: str, novel_id: UUID | None, *, series_id: UUID | None = None
    ) -> PromptDetail:
        """One key as the editor shows it: the bundled source, the legend,
        the override in force, the source a render would use."""
        spec = self._spec(key)
        if novel_id is not None:
            await self._require_novel(novel_id)
        if series_id is not None:
            await self._require_series(series_id)
        novel = (
            await EffectiveCanonRepository(self.session, self.user_id).owned_novel(novel_id)
            if novel_id is not None
            else None
        )
        row = await self._repository().effective(
            key, novel_id, series_id=_read_series_scope(key, novel, novel_id, series_id)
        )
        return PromptDetail(
            bundled_content=spec.template,
            variables=[
                PromptVariable(name=name, example=str(value))
                for name, value in spec.sample_variables().items()
            ],
            override=_override_of(row),
            effective_content=row.content if row is not None else spec.template,
        )

    async def diff(
        self, key: str, novel_id: UUID | None, *, series_id: UUID | None = None
    ) -> PromptDiff:
        """The bundled template against the override in force for the scope."""
        spec = self._spec(key)
        if novel_id is not None:
            await self._require_novel(novel_id)
        if series_id is not None:
            await self._require_series(series_id)
        novel = (
            await EffectiveCanonRepository(self.session, self.user_id).owned_novel(novel_id)
            if novel_id is not None
            else None
        )
        row = await self._repository().effective(
            key, novel_id, series_id=_read_series_scope(key, novel, novel_id, series_id)
        )
        return PromptDiff(
            bundled_content=spec.template,
            override_content=row.content if row is not None else None,
        )

    async def save(
        self, key: str, content: str, novel_id: UUID | None, *, series_id: UUID | None = None
    ) -> PromptDetail:
        """Validate, then upsert the scope's row; the fresh detail answers.

        The gate runs first — a refusal stores nothing. The accepted write
        lands through the repository's single-statement upsert, so two
        concurrent saves on an empty scope serialize at the database and the
        loser becomes the update, never an ``IntegrityError``; the commit is
        here, inside the request's own transaction.
        """
        await self.validate(key, content, novel_id, series_id=series_id)
        await self._repository().save(key, content, novel_id, series_id=series_id)
        await self.session.commit()
        return await self.detail(key, novel_id, series_id=series_id)

    async def delete(
        self, key: str, novel_id: UUID | None, *, series_id: UUID | None = None
    ) -> None:
        """Remove the override for the scope; a scope with no row stays a 204.

        The key and the scope rules are checked like every write: an unknown
        key is the 404, a foreign ``series_id`` the 404, a foreign or
        impossible ``novel_id`` the named 422 — the reset never acts on an
        id nobody authorized. The other tier is untouched.
        """
        spec = self._spec(key)
        self._refuse_scope(spec, novel_id, series_id)
        if novel_id is not None:
            await self._require_novel(novel_id)
        if series_id is not None:
            await self._require_series(series_id)
        await self._repository().delete(key, novel_id, series_id=series_id)
        await self.session.commit()

    async def preview(
        self,
        key: str,
        novel_id: UUID | None,
        content: str | None,
        *,
        series_id: UUID | None = None,
    ) -> PromptPreview:
        """Render a source at sample scope through the save gate's sandbox.

        The scope's saved effective is the source when no draft is carried
        (the bundled template when neither exists); a carried draft renders
        as it stands. The include chain is the gate's own — the source under
        preview resolves its key's own includes, every other key to its
        bundled template — so what the editor sees is exactly what a save
        would validate. A render the sandbox refuses raises
        :class:`PromptRefusedError` the router answers with the named 422;
        a contract failure is a diagnostic (``contract_ok``), not a refusal —
        the preview's job is to show the draft beside what the save would
        say about it. No model call, nothing persisted, no write at all.
        """
        spec = self._spec(key)
        if novel_id is not None:
            await self._require_novel(novel_id)
        if series_id is not None:
            await self._require_series(series_id)
        novel = (
            await EffectiveCanonRepository(self.session, self.user_id).owned_novel(novel_id)
            if novel_id is not None
            else None
        )
        scoped_series_id = _read_series_scope(key, novel, novel_id, series_id)
        if content is None:
            row = await self._repository().effective(key, novel_id, series_id=scoped_series_id)
            source = row.content if row is not None else spec.template
        else:
            source = content

        def include(name: str) -> str:
            # The gate's chain at sample scope: the source under preview for
            # its own key, the bundled templates for every other.
            if name == key:
                return source
            return get_registry().spec(name).template  # unknown -> include-missing

        try:
            rendered = render_source(source, spec.sample_variables(), include=include)
        except PromptRenderError as error:
            raise PromptRefusedError(
                error.reason, error.detail, line=error.line, name=error.name
            ) from None
        reads = referenced_names(source)
        return PromptPreview(
            rendered=rendered,
            variables=[
                PromptVariableProvenance(name=name, value=str(value), used=name in reads)
                for name, value in spec.sample_variables().items()
            ],
            diagnostics=PromptPreviewDiagnostics(
                chars=len(rendered),
                lines=rendered.count("\n") + 1,
                contract_ok=None if spec.contract is None else spec.contract(rendered),
            ),
        )

    async def prepare_live_test(
        self,
        key: str,
        content: str | None,
        novel_id: UUID | None,
        embeddings: EmbeddingProvider | AiDisabled | None,
        *,
        series_id: UUID | None = None,
    ) -> LiveTestPrepared:
        """Gate the draft, resolve the key's task, assemble the real context.

        The order is the promise: the save gate runs on a carried draft
        before anything else (a refusal is the 422, no window burned); the
        scope rules and the owned-novel read hold as on every route; the
        key's task cascade resolves (a key its tier can no longer produce
        raises :class:`app.kernel.secrets.KeyUnavailableError`, the router's
        503 face). The window is then **peeked before the assembly runs** —
        a request clearly inside it is refused there, so a rate-limited test
        never reaches the capability's context reads, chat's embedding call
        among them — and **claimed after it**, once a provider call is the
        next thing that would happen: a refused or context-less test
        consumed no provider, so it spends no wait, and a render the
        assembly refuses is the named 422 (:class:`PromptRefusedError`), a
        book with nothing to assemble :class:`LiveContextMissingError`, the
        router's 409.

        Nothing here writes: the draft never becomes an override, the
        assembly reads only, and the audit is the stream's own row.
        """
        spec = self._spec(key)
        self._refuse_scope(spec, novel_id)
        if novel_id is not None:
            await self._require_novel(novel_id)
        if series_id is not None:
            await self._require_series_context(spec, novel_id, series_id)
        source: str | None
        if content is not None:
            await self.validate(key, content, novel_id)
            source, mode = content, "draft"
        else:
            row = await self._repository().effective(key, novel_id, series_id=series_id)
            # The pick at the REQUEST's scope, the bundled template as its
            # fallback: `None` would let the assembly resolve the chain at a
            # scope of its own choosing (the writing test's latest scene
            # names its novel), executing a template the editor never showed.
            source, mode = (row.content if row is not None else spec.template), "effective"

        # The spec may ride another task's assignment: the interview is a key
        # of its own but a chat task, so the resolution uses `spec.task_key`.
        resolved = await resolve_provider(self.session, self.user_id, spec.task_key)
        if resolved is None:
            # No tier serves: the live test cannot exist, and the face is the
            # named missing model rather than a generic provider failure.
            raise NotConfiguredError(ErrorCode.LLM_NOT_CONFIGURED)
        if isinstance(resolved, AiDisabled):
            # The user's own switch: the same named refusal, the new code —
            # the live test cannot exist while AI is off.
            raise NotConfiguredError(ErrorCode.AI_DISABLED)
        assemble = spec.assemble
        if assemble is None:
            # Every bundled key registers one; a key without its assembly is
            # a registration gap, not a user-facing refusal.
            raise RuntimeError(f"the bundled prompt '{key}' carries no live assembly")

        # The early peek: refuse before any context read or embedding call.
        peek = _peek_live_test_window(self.user_id)
        if peek > 0:
            raise LiveTestRateLimitedError(peek)

        context = LiveTestContext(
            session=self.session,
            user_id=self.user_id,
            novel_id=novel_id,
            source=source,
            resolved=resolved,
            embeddings=embeddings,
            series_id=series_id,
        )
        try:
            assembled = await assemble(context)
        except LiveContextMissingError:
            raise
        except PromptRenderError as error:
            raise PromptRefusedError(
                error.reason, error.detail, line=error.line, name=error.name
            ) from None
        except BudgetImpossibleError as error:
            raise PromptRefusedError("budget", str(error)) from None

        # The claim: the window is recorded only when the provider call is
        # the next thing that would happen. Between the peek and this point
        # a sibling request may have claimed first — then the claim refuses.
        retry_after = _claim_live_test_slot(self.user_id)
        if retry_after > 0:
            raise LiveTestRateLimitedError(retry_after)
        return LiveTestPrepared(
            key=key,
            task_key=spec.task_key,
            novel_id=novel_id,
            series_id=series_id,
            source_mode=mode,
            facts=assembled.facts,
            prompt=assembled.prompt,
            resolved=resolved,
        )


@dataclass(frozen=True)
class LiveTestPrepared:
    """The gated, assembled live test: everything the stream needs.

    ``prompt`` is the rendered source the provider answers; ``facts`` names
    what rode in (the context frame's payload); ``resolved`` is the tier the
    call rides and the audit names. ``source_mode`` says which source the
    prompt rendered — ``draft`` when the request carried one, ``effective``
    when the chain's pick served (an override, or the bundled template).
    ``task_key`` is the assignment key the call rode (the spec's, not
    necessarily the prompt key); ``key`` stays the prompt key the editor
    named and the audit records.
    """

    key: str
    task_key: str
    novel_id: UUID | None
    series_id: UUID | None
    source_mode: str
    facts: dict[str, str]
    prompt: str
    resolved: ResolvedProvider


def _peek_live_test_window(user_id: UUID) -> float:
    """The user's remaining live-test wait, without moving the window.

    Read-only on purpose: the preparation peeks before it assembles, so a
    clearly rate-limited request is refused before it can reach the
    capability's context reads — chat's embedding call among them.
    """
    last = _LIVE_TEST_LAST.get(user_id)
    if last is None:
        return 0.0
    elapsed = monotonic() - last
    if elapsed < LIVE_TEST_COOLDOWN_SECONDS:
        return LIVE_TEST_COOLDOWN_SECONDS - elapsed
    return 0.0


def _claim_live_test_slot(user_id: UUID) -> float:
    """Claim the user's live-test window; the remaining wait, 0.0 when free.

    A refused claim moves nothing: the user's window stays where their last
    real claim put it, so the wait is honest rather than extended. The
    check-then-set has no lock — a benign race by design: the limiter is a
    single-process cost guard, and the worst case is two concurrent
    requests both passing the peek and one extra provider call landing,
    never a correctness failure.
    """
    remaining = _peek_live_test_window(user_id)
    if remaining > 0:
        return remaining
    _LIVE_TEST_LAST[user_id] = monotonic()
    return 0.0


SUMMARY_MARKER_PREFIXES: Final = (
    PURPOSE_PREFIX,
    SOURCE_PREFIX,
    TYPE_PREFIX,
    SLOTS_PREFIX,
    RELATIONS_PREFIX,
    TURNS_PREFIX,
    ROSTER_PREFIX,
    REQUEST_PREFIX,
    USER_PREFIX,
    ASSISTANT_PREFIX,
)
"""The lines a list row's subtitle never shows: the purpose line and the markers.

One rule for every key: a machine token never reaches the card, whatever its
purpose, so a card whose template opens with ``PURPOSE: <purpose>`` starts at
its first prose line. The section markers are skipped too, so the prose after
a ``TURNS:`` or ``ROSTER:`` header is read the same way.
"""


def _bundled_summary(spec: PromptSpec) -> str:
    """The bundled prompt rendered at sample scope, cut for the list row.

    Machine marker lines never reach the card's subtitle; the prose after them
    does, and the cut stays at 120 characters.
    """
    rendered = render_source(spec.template, spec.sample_variables(), include=_bundled_include)
    lines = [line for line in rendered.splitlines() if not line.startswith(SUMMARY_MARKER_PREFIXES)]
    return "\n".join(lines).strip()[:120]
