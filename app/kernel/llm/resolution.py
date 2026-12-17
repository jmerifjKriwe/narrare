"""The resolution cascade: which provider serves one task for one user.

The user's own switch reads before every tier: ``users.ai_disabled``
standing answers the frozen :data:`AI_DISABLED` sentinel — the one state no
tier may cross. Otherwise five tiers, first hit wins: the task's own
assignment, an assignment standing
in for the task's capability segment (its first dot-separated name), the
user's default model, the environment tier, and the fake. The environment
tier reads the same ``NARRE_LLM_PROVIDER`` the process-wide choice always
did, with ``openai-compatible`` as the accepted alias naming the
``openai-chat`` adapter — but it has no fake floor: an unset or blank name
serves nothing, and the cascade returns ``None``. The fake serves only under
the development switch ``NARRE_ALLOW_FAKE=1``, whether the environment names
it explicitly or the switch restores the old floor; with the switch set, a
stored provider row of kind ``fake`` serves as before.

A model resolves through its provider: the model row names the provider and
the model string, the provider row carries kind, endpoint, key and vendor,
and the catalog prices the model under the provider's vendor. The resolved
structure is what the call is audited with and what later work consumes: the
model that served, its kind and model string, and the numeric tunables — the
model's stored columns where set, the catalog's where it knows the model,
``None`` where neither does. The task's output profile rides the same
structure (W8): the serving assignment's choice, resolved to the number a
call may reserve. ``settings.test`` sits in :data:`KNOWN_TASK_KEYS` because
the settings surface audits its probe calls under it; an unlisted key
resolves all the same, so a new capability ships before its key is listed.
"""

from collections.abc import Callable  # noqa: TC003
from dataclasses import dataclass, field
from os import environ
from uuid import UUID  # noqa: TC003

from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.kernel.contracts.user import User
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.llm.catalog import ModelInfo, effective_info
from app.kernel.llm.contract import (  # the dataclass field names the provider type
    TextProvider,
    UnknownProviderKindError,
)
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.models import (
    CUSTOM_OUTPUT_PROFILE,
    DEFAULT_OUTPUT_PROFILE,
    OUTPUT_PROFILES,
    PROVIDER_KINDS,
    LLMProvider,
    ProviderProfile,
    TaskAssignment,
)
from app.kernel.llm.openai_chat import DEFAULT_BASE_URL, OpenAIChatProvider
from app.kernel.llm.provision import adapter_for, gate_endpoint
from app.kernel.llm.repositories import AssignmentRepository, ProfileRepository, ProviderRepository
from app.kernel.secrets import load_key
from app.kernel.vendor import needs_api_key

ANTHROPIC_DEFAULT_BASE_URL = "https://api.anthropic.com/v1"
"""Where the Messages wire lives when a provider row names no endpoint of its
own — the same fallback role openai-chat's ``DEFAULT_BASE_URL`` plays."""

KNOWN_TASK_KEYS: tuple[str, ...] = (
    "writing.continuation",
    "writing.rewrite",
    "chat.ask",
    "knowledge.extract-entities",
    "knowledge.check-consistency",
    "settings.test",
)

AUDIT_ONLY_TASK_KEYS: tuple[str, ...] = ("settings.test",)
"""Known keys that are audited but never routed.

The settings surface's connection probe audits its call under ``settings.test``
while it tests the model the user clicked, not the cascade's answer, so the
key has no serving tier to report. Readers that list effective providers skip
it; assignment remains API-accepted but has no consumer.
"""

ENV_PROVIDERS: dict[str, Callable[[], TextProvider]] = {
    "fake": FakeProvider,
    "openai-compatible": OpenAIChatProvider.from_environment,
}
"""The environment tier's entries: what ``NARRE_LLM_PROVIDER`` may name."""


@dataclass(frozen=True)
class OutputProfile:
    """One task's stored output-profile choice, before any ceiling is applied.

    ``name`` is an :data:`app.kernel.llm.models.OUTPUT_PROFILES` key — its
    target is the vocabulary's own number — or ``custom``, where ``custom``
    carries the explicit number the assignment stored. The default is the
    vocabulary's default: an assignment without a stored choice and no
    assignment at all both mean ``balanced`` (the column has no two-state
    semantics, W8).
    """

    name: str = DEFAULT_OUTPUT_PROFILE
    custom: int | None = None

    @property
    def target(self) -> int:
        """The profile's own output-token target, uncapped."""
        if self.name == CUSTOM_OUTPUT_PROFILE:
            if self.custom is None:
                raise ValueError("the custom output profile carries no number")
            return self.custom
        return OUTPUT_PROFILES[self.name]

    def resolved(self, ceiling: int | None) -> int:
        """The number a call may reserve: ``min(target, ceiling)`` at a ceiling.

        The ceiling is the model row's *stored* ``max_output_tokens`` — the
        one ceiling this cap reads; what the catalog knows prices the call
        and is no ceiling here (W8 ruling 5). The save gate, not this cap,
        refuses a target above the catalog's own limit when the row stores
        none. An unknown ceiling invents nothing: the target stands uncapped
        and every read shows it as is.
        """
        target = self.target
        return min(target, ceiling) if ceiling is not None else target


def assignment_output_profile(assignment: TaskAssignment | None) -> OutputProfile:
    """The assignment's stored choice as the kernel's type, the default when none.

    The cascade's first hit decides — the task's own assignment or the
    segment stand-in — and its profile rides whatever model that tier chose.
    """
    if assignment is None:
        return OutputProfile()
    return OutputProfile(assignment.output_profile, assignment.output_profile_custom)


@dataclass(frozen=True)
class ResolvedProvider:
    """One task's provider for one user, with the facts the call is audited with.

    ``provider`` answers; everything else describes the choice. The numeric
    fields are the model's stored columns merged with the catalog's
    (:func:`app.kernel.llm.catalog.effective_info`) — ``None`` when neither
    knows. ``info`` is that merge itself, computed once here: the audit and
    the job handlers price the call from it instead of merging again. A
    ``None`` info means no catalog tier reached the model; ``api_key`` is
    the plaintext the provider's tier produced; it never reaches a log line,
    a response, an audit row, or a repr — the dataclass keeps it out of the
    generated one.

    The output profile is the task's, not the model's (W8):
    ``output_profile`` names the choice the serving assignment carried
    (``balanced`` when none did), and ``resolved_output_tokens`` is the
    number a call may reserve — the profile's target, ``min``-ed with the
    model's stored ``max_output_tokens`` where one is stored, standing
    uncapped where none is. ``max_output_tokens`` keeps its own meaning: the
    model's ceiling as the merge knows it, never the task's reservation.
    """

    provider: TextProvider
    profile_id: UUID | None
    kind: str
    model: str
    context_window: int | None
    max_output_tokens: int | None
    temperature: float | None
    request_timeout: float | None
    base_url: str | None
    api_key: str | None = field(default=None, repr=False)
    info: ModelInfo | None = None
    output_profile: str = DEFAULT_OUTPUT_PROFILE
    resolved_output_tokens: int = OUTPUT_PROFILES[DEFAULT_OUTPUT_PROFILE]


@dataclass(frozen=True)
class AiDisabled:
    """The user's own answer to "should AI write here?": off.

    Resolution returns the one instance :data:`AI_DISABLED` when
    ``users.ai_disabled`` stands — read before any tier, so neither a stored
    model nor the environment can shadow the choice. The sentinel is
    neither ``None`` (no tier serves — the missing-model answer) nor a
    provider, so a call site that consumes it as one or dismisses it as the
    other fails loudly instead of calling out. The JSON faces map it
    through :func:`require_provider` to
    :attr:`ErrorCode.AI_DISABLED`; the streaming faces answer the same
    code as an SSE error frame.
    """


AI_DISABLED = AiDisabled()
"""The one AI-off answer every resolver shares."""


async def resolve_provider(
    session: AsyncSession, user_id: UUID, task_key: str
) -> ResolvedProvider | AiDisabled | None:
    """Resolve the provider for one user's task, down the five-tier cascade.

    The user's own switch reads first (PR 3): ``users.ai_disabled`` standing
    answers the frozen :data:`AI_DISABLED` sentinel before any tier is
    consulted — the one state no stored model or environment choice can
    shadow, because it is the user's, not the configuration's.

    Reads only, on the caller's session: resolution never writes, so the
    request's own transaction stays the only one. A task assignment whose
    model is gone (the database cascades the assignment with the model, and
    the model with its provider) falls through to the next tier without a
    sound, and a provider whose key its tier can no longer produce raises
    :class:`app.kernel.secrets.KeyUnavailableError` — the message names the
    row, never the key — before any call runs. A stored provider of kind
    ``fake`` serves only under the development switch; without it the candidate
    is skipped and the next tier is tried — a stale fake assignment cannot
    shadow a real segment, default or environment tier. The assignment that hit
    also carries the task's output profile (the exact assignment's choice when
    one exists, else the segment's); the resolved structure states the choice
    and the number it reserves (:meth:`OutputProfile.resolved`). ``None`` means
    no tier serves.
    """
    # Imported here: configuration imports this module, so a module-level
    # import would close the cycle.
    from app.kernel.configuration import fakes_allowed

    user = await session.get(User, user_id)
    if user is not None and user.ai_disabled:
        return AI_DISABLED

    assignments = AssignmentRepository(session, user_id)
    exact = await assignments.for_task(task_key)
    segment = await assignments.for_prefix(task_key.split(".")[0], exclude=task_key)
    output_profile = assignment_output_profile(exact if exact is not None else segment)

    profiles = ProfileRepository(session, user_id)
    ordered = await profiles.ordered()  # the default first, then by name
    candidates: list[UUID] = []
    for candidate in (exact, segment):
        if candidate is not None and candidate.profile_id not in candidates:
            candidates.append(candidate.profile_id)
    if ordered and ordered[0].id not in candidates:
        candidates.append(ordered[0].id)

    providers = ProviderRepository(session, user_id)
    for profile_id in candidates:
        profile = await profiles.get(profile_id)
        if profile is None:
            continue
        provider = await providers.get(profile.provider_id)
        if provider is None:
            continue
        if provider.kind == "fake" and not fakes_allowed():
            continue
        return from_profile(profile, provider, output_profile=output_profile)
    return environment_provider()


async def require_provider(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
    """Resolve the provider, refusing by name when no tier serves or AI is off.

    The JSON faces' half of the cascade: they cannot answer anything when
    :func:`resolve_provider` returns ``None``, so the missing model becomes
    :class:`app.kernel.errors.NotConfiguredError` with
    :attr:`ErrorCode.LLM_NOT_CONFIGURED` and each router maps it to its own
    coded 409. The user's own switch — the :class:`AiDisabled` sentinel —
    becomes the same refusal with :attr:`ErrorCode.AI_DISABLED`, so a
    switched-off user and a not-configured one are two answers with two
    remedies. The streaming faces keep the raw cascade because they answer
    the same conditions as SSE error frames.
    """
    resolved = await resolve_provider(session, user_id, task_key)
    if resolved is None:
        raise NotConfiguredError(ErrorCode.LLM_NOT_CONFIGURED)
    if isinstance(resolved, AiDisabled):
        raise NotConfiguredError(ErrorCode.AI_DISABLED)
    return resolved


def environment_provider() -> ResolvedProvider | None:
    """The environment tier: ``NARRE_LLM_PROVIDER`` decides.

    An unset or blank name serves nothing. Under the development switch
    ``NARRE_ALLOW_FAKE=1`` that same state restores the fake floor, so the
    suites and E2E stacks keep answering as before; without the switch ``None``
    is the honest answer. ``openai-compatible`` names the ``openai-chat``
    adapter reading ``NARRE_LLM_BASE_URL``/``NARRE_LLM_MODEL``/
    ``NARRE_LLM_API_KEY`` — the audit's kind column records the adapter's name,
    which is the only change. An explicit ``fake`` without the switch refuses
    by name, and anything else refuses loudly, exactly as the process-wide
    choice always did.
    """
    # Imported here: configuration imports this module, so a module-level
    # import would close the cycle.
    from app.kernel.configuration import fakes_allowed

    name = environ.get("NARRE_LLM_PROVIDER", "").strip()
    if not name:
        if not fakes_allowed():
            return None
        name = "fake"
    if name not in ENV_PROVIDERS:
        raise RuntimeError(
            f"unknown LLM provider {name!r}; known: {', '.join(sorted(ENV_PROVIDERS))}"
        )
    if name == "fake" and not fakes_allowed():
        raise RuntimeError(
            "NARRE_LLM_PROVIDER=fake is a development-only provider; "
            "set NARRE_ALLOW_FAKE=1 to allow it"
        )
    if name == "openai-compatible":
        chat = OpenAIChatProvider.from_environment()
        adapter: TextProvider = chat
        kind, model = "openai-chat", chat.model
        base_url: str | None = chat.base_url
        api_key: str | None = chat.api_key
    else:
        adapter = ENV_PROVIDERS[name]()
        kind, model = "fake", "fake"
        base_url = api_key = None
    info, context_window, max_output_tokens = _merged(model, None, None, None)
    return ResolvedProvider(
        provider=adapter,
        profile_id=None,
        kind=kind,
        model=model,
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        temperature=None,
        request_timeout=None,
        base_url=base_url,
        api_key=api_key,
        info=info,
        # No assignment anywhere: the default profile answers, and with no
        # stored ceiling it stands uncapped at its target.
        output_profile=DEFAULT_OUTPUT_PROFILE,
        resolved_output_tokens=OutputProfile().resolved(None),
    )


def from_profile(
    profile: ProviderProfile,
    provider: LLMProvider,
    output_profile: OutputProfile | None = None,
) -> ResolvedProvider:
    """The model tiers' resolution: the provider row carries the endpoint.

    The cascade calls this with the model it chose, that model's provider and
    the assignment's output profile; the settings surface calls it with the
    model a probe names and no profile, so both build the identical adapter
    from the identical rows. The kind, the endpoint and the key are the
    provider's — a model never carries them — and the vendor names the
    catalog tier the model is priced under. A provider whose key its tier
    can no longer produce raises
    :class:`app.kernel.secrets.KeyUnavailableError` before any call runs —
    except a local endpoint configured without a key, which never had one to
    lose (the settings gate allows exactly that). The stored endpoint is
    re-vetted through the provision gate here too: a legacy row saved
    before the strict cleartext rule refuses by name instead of sending
    its key over http to a suffix-named host. Only the completion
    destination is re-vetted: ``models_url`` never rides a completion, and
    discovery vets it on its own path, so a legacy suffix-named list URL
    disables discovery, not calls.
    """
    if provider.kind == "openai-chat":
        base_url = (provider.base_url or DEFAULT_BASE_URL).rstrip("/")
        api_key: str = _provider_key(provider, base_url)
        gate_endpoint(kind="openai-chat", base_url=base_url, has_key=bool(api_key))
        model = profile.model or ""
        adapter = adapter_for(
            kind="openai-chat",
            base_url=base_url,
            api_key=api_key,
            model=model,
            request_timeout=profile.request_timeout,
            temperature_default=profile.temperature,
        )
        kind = "openai-chat"
    elif provider.kind == "anthropic":
        base_url = (provider.base_url or ANTHROPIC_DEFAULT_BASE_URL).rstrip("/")
        api_key = _provider_key(provider, base_url)
        gate_endpoint(kind="anthropic", base_url=base_url, has_key=bool(api_key))
        model = profile.model or ""
        adapter = adapter_for(
            kind="anthropic",
            base_url=base_url,
            api_key=api_key,
            model=model,
            request_timeout=profile.request_timeout,
            temperature_default=profile.temperature,
        )
        kind = "anthropic"
    elif provider.kind == "fake":
        # A fake stores no key; its model string is free text, ignored for
        # answering and carried through to the audit.
        adapter = FakeProvider()
        kind, model = "fake", profile.model or "fake"
        base_url, api_key = "", ""
    else:
        raise UnknownProviderKindError(
            f"provider {provider.id} carries unknown kind {provider.kind!r};"
            f" known: {'|'.join(PROVIDER_KINDS)}"
        )
    info, context_window, max_output_tokens = _merged(
        model, provider.vendor, profile.context_window, profile.max_output_tokens
    )
    # The task's output reservation: the assignment's target, capped by the
    # model row's stored ceiling where one is stored (W8). No assignment —
    # the settings probe's path — means the default profile.
    choice = output_profile if output_profile is not None else OutputProfile()
    return ResolvedProvider(
        provider=adapter,
        profile_id=profile.id,
        kind=kind,
        model=model,
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        temperature=profile.temperature,
        request_timeout=profile.request_timeout,
        # A fake has no endpoint to name; a remote-kind provider always does.
        base_url=base_url or None,
        api_key=api_key or None,
        info=info,
        output_profile=choice.name,
        resolved_output_tokens=choice.resolved(profile.max_output_tokens),
    )


def _provider_key(provider: LLMProvider, base_url: str) -> str:
    """The provider's key, or the empty no-key of a keyless local endpoint.

    A non-empty column (Fernet ciphertext) or a stored hint (the keyring tier
    wrote the plaintext elsewhere) names a key whichever tier holds it must
    produce again — or refuse by name. Neither, on a local endpoint, is the
    gate-allowed keyless configuration: no key, no header. A remote endpoint
    without a stored key is a row the gate refuses; resolution refuses by
    name instead of calling out silently keyless.
    """
    if provider.api_key or provider.api_key_hint is not None or needs_api_key(base_url):
        return load_key(provider.id, provider.api_key)
    return ""


def _merged(
    model: str,
    vendor: str | None,
    context_window: int | None,
    max_output_tokens: int | None,
) -> tuple[ModelInfo | None, int | None, int | None]:
    """The one merge: the catalog's facts, and the two windows after the override.

    ``effective_info`` already applies the caller's stored windows over the
    catalog's — trying the provider's ``vendor/model`` spelling first — so
    the returned info *is* the merged fact sheet. The two ints keep the
    stored value where the model set one — even on a model no tier reaches,
    where the info is ``None`` and the model's numbers are the only source.
    Every consumer takes its facts from here instead of merging a second
    time.
    """
    info = effective_info(
        model,
        vendor=vendor,
        profile_context_window=context_window,
        profile_max_output_tokens=max_output_tokens,
    )
    return (
        info,
        context_window if context_window is not None else (info.context_window if info else None),
        max_output_tokens
        if max_output_tokens is not None
        else (info.max_output_tokens if info else None),
    )
