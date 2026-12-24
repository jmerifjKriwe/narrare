"""The LLM provision: the endpoint gate, the creation pair, the by-value probe.

The moves the settings surface and the wizard's provisioning share, so the
rule is written once (rule 1: both call the kernel, neither owns the rule):

- :func:`gate_endpoint` — the half-configuration gate moved verbatim in
  behaviour from the settings service, refusing an endpoint that could never
  answer and naming the fields;
- :class:`ProviderProvisionRefusedError` — the refusal's shape the settings
  router translates into its 422 field list (``fields``, ``field_messages``,
  ``cleartext_fields``);
- :func:`create_provider` / :func:`create_default_profile` — the flushed rows
  the caller commits, with the key stored before the row is visible;
- :func:`store_key` — the one key-storing move (tier choice, the closed
  refusal vocabulary, the four-character hint) that the kernel create and
  the settings service's provider update share;
- :func:`probe_provider` — the wizard's "Verbindung prüfen": the gate first,
  one short completion through an adapter built straight from the values, and
  no row anywhere — no provider, no profile, no audit row.

A carried key with no place to be stored is a **probe problem** naming the
remedy (a usable keychain or ``NARRE_SECRET_KEY``), not a 503: the wizard
says it at the probe, and the save's own :class:`NoKeyStoreError` stays
provisioning's race guard for a store that vanishes between probe and
commit. Nothing here commits: the caller keeps its transaction, and
:func:`erase_provisioned_key` is the one non-transactional side effect a
failed commit rolls back with.
"""

from dataclasses import dataclass
from time import monotonic
from uuid import UUID  # noqa: TC003  the functions' parameter annotations name it

import httpx
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.kernel.errors import CLEARTEXT_REFUSAL_TYPE, DomainError, field_refusal_detail
from app.kernel.llm.anthropic_messages import ANTHROPIC_DEFAULT_BASE_URL, AnthropicMessagesProvider
from app.kernel.llm.contract import (
    CompletionRequest,
    TextProvider,
    UnknownProviderKindError,
    safe_failure_detail,
)
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.models import PROVIDER_KINDS, LLMProvider, ProviderProfile
from app.kernel.llm.openai_chat import DEFAULT_BASE_URL, OpenAIChatProvider
from app.kernel.llm.repositories import ProfileRepository, ProviderRepository
from app.kernel.network import is_private_endpoint, is_strict_private_endpoint
from app.kernel.secrets import (
    PROBE_KEY_STORE_REMEDY,
    NoKeyStoreError,
    can_store_key,
    erase_key,
    save_key,
)
from app.kernel.vendor import needs_api_key

REMOTE_KINDS = ("openai-chat", "anthropic")
"""The kinds whose row is an endpoint: the gate vets them as one family —
a base URL required (there is a vendor default at resolution, but a saved
provider that names none is a configuration nobody can read), a key required
when the endpoint is remote, and ``https://`` whenever the key would cross the
network — except to a private target, where plain http is the normal homelab
layout. Private means :func:`app.kernel.network.is_private_endpoint`, or,
once a key is carried, only the strict literal/exact-local predicate
:func:`app.kernel.network.is_strict_private_endpoint`. The fake — no endpoint, no secret —
is the only other kind today."""

PROBE_PROMPT = "Reply with a single word: ok."
"""The probe's one short ask: enough to prove the endpoint answers, cheap
enough to stay a check and not a bill."""


def _missing_field(kind: str, field: str) -> str:
    """The refusal sentence for a field that is absent or unusable as a URL."""
    return f"a half-configured {kind} provider is refused; missing or unusable: {field}"


def _cleartext_message(kind: str, *, has_key: bool) -> str:
    """The scheme refusal for a public target, naming the actual consequence."""
    consequence = (
        "plain http is cleartext and would carry the API key unprotected"
        if has_key
        else "plain http is cleartext"
    )
    return (
        f"a {kind} provider at a non-local endpoint refuses http://: {consequence}; "
        "use an https:// base_url, or an endpoint on this machine "
        "or in your local network"
    )


def _needs_key(url: str) -> bool:
    """:func:`needs_api_key`, with a URL it cannot read counted as remote.

    The locality read must never be the crash: an endpoint ``httpx``
    refuses to parse could never answer a fetch, so the gate enters the
    remote branch and the shape refusal below names the field.
    """
    try:
        return needs_api_key(url)
    except httpx.InvalidURL:
        return True


def endpoint_url_problem(
    url: str, *, kind: str, field: str, has_key: bool
) -> tuple[str, bool] | None:
    """The URL-shape refusal for one endpoint field, or ``None`` when it passes.

    The rules :func:`gate_endpoint` applies to ``base_url``, written once so
    ``models_url`` answers to the same ones: a field with no usable authority
    and a scheme the fetch could never speak are missing or unusable, and
    plain ``http`` to a public target is the cleartext refusal. A URL
    ``httpx`` itself refuses to parse — a nonnumeric port, say — is
    missing or unusable too. The tuple is
    ``(message, is_cleartext)`` — the flag is what separates the scheme rule
    (its own detail type, the ``cleartext_fields`` mark) from the shape rule.

    The cleartext rule spares a private target *and* an endpoint on this
    machine — the sentence itself promises both, and :func:`needs_api_key`
    is the kernel's own "on this machine" definition (``localhost`` and
    friends, which the name-suffix rule does not know). For ``base_url``
    the two predicates never disagree: the caller runs this helper only
    when ``needs_api_key(base_url)`` holds, so the host there is never a
    local one — the second exemption exists for a ``models_url`` asked on
    this machine beside a remote endpoint. Once a key is carried
    (``has_key``), "private" narrows to the strict predicate: a suffix-named
    host no longer spares a keyed http endpoint, because its ending is not
    proof of where it resolves.
    """
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        return _missing_field(kind, field), False
    if not parsed.host:
        return _missing_field(kind, field), False
    if parsed.scheme == "http":
        private = (
            is_strict_private_endpoint(parsed.host) if has_key else is_private_endpoint(parsed.host)
        )
        if not private and needs_api_key(url):
            return _cleartext_message(kind, has_key=has_key), True
        return None
    if parsed.scheme != "https":
        return _missing_field(kind, field), False
    return None


class ProviderProvisionRefusedError(DomainError, ValueError):
    """The gate refuses this configuration; ``fields`` names the columns.

    ``field_messages`` names a field's own reason when the shared sentence
    would be wrong for it — a present, syntactically valid ``base_url``
    refused for its scheme is not "missing or unusable". ``cleartext_fields``
    marks the fields whose refusal is the cleartext scheme rule, carried as
    the machine-readable detail type.
    """

    status = 422

    def __init__(
        self,
        fields: tuple[str, ...],
        message: str,
        *,
        field_messages: dict[str, str] | None = None,
        cleartext_fields: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.fields = fields
        self.field_messages = field_messages or {}
        self.cleartext_fields = cleartext_fields

    def message_for(self, field: str) -> str:
        """The refusal to show for one field; the shared sentence when it has none."""
        return self.field_messages.get(field, str(self))

    def type_for(self, field: str) -> str:
        """The 422 detail type for one field; the cleartext rule has its own."""
        return CLEARTEXT_REFUSAL_TYPE if field in self.cleartext_fields else "value_error"

    def response_detail(self) -> list[dict[str, object]]:
        return field_refusal_detail(self.fields, self.message_for, self.type_for)


def gate_endpoint(
    *,
    kind: str,
    base_url: str | None,
    has_key: bool,
    models_url: str | None = None,
) -> None:
    """Refuse a configuration that could never answer, naming the fields.

    A remote-kind provider (:data:`REMOTE_KINDS`) needs a ``base_url`` —
    the row *is* the endpoint — an ``api_key`` when the endpoint is remote
    (a local server may answer without one), and an ``https://`` endpoint
    whenever the key would cross the network — a public ``http://`` address
    would carry the bearer credential in cleartext. A private target is the
    exception: a model server on the LAN speaks plain http as the normal
    layout, so cleartext is allowed there even with a key. A fake has no
    endpoint and needs nothing. Broken config never reaches a model call.

    A ``models_url`` — the list URL discovery asks — vets under the same
    endpoint rules whenever one is set (:func:`endpoint_url_problem`): the
    stored key would ride the discovery request to that URL too, so a
    public cleartext list address is refused on its own field.

    The scheme refusal carries its own sentence: the URL is present and
    well-formed, so the shared "missing or unusable" wording would name
    the wrong fault. A present but unsupported scheme keeps that wording,
    and so does a scheme without an authority — ``https:host`` and
    ``https://`` have no endpoint to call, whatever their scheme.
    """
    if kind not in REMOTE_KINDS:
        return
    messages: dict[str, str] = {}
    cleartext_fields: list[str] = []
    if not base_url:
        messages["base_url"] = _missing_field(kind, "base_url")
    elif _needs_key(base_url):
        if not has_key:
            messages["api_key"] = _missing_field(kind, "api_key")
        problem = endpoint_url_problem(base_url, kind=kind, field="base_url", has_key=has_key)
        if problem is not None:
            messages["base_url"], cleartext = problem
            if cleartext:
                cleartext_fields.append("base_url")
    if models_url:
        problem = endpoint_url_problem(models_url, kind=kind, field="models_url", has_key=has_key)
        if problem is not None:
            messages["models_url"], cleartext = problem
            if cleartext:
                cleartext_fields.append("models_url")
    if messages:
        raise ProviderProvisionRefusedError(
            tuple(messages),
            "; ".join(messages.values()),
            field_messages=messages,
            cleartext_fields=tuple(cleartext_fields),
        )


def provider_base_url(kind: str, base_url: str | None) -> str | None:
    if base_url:
        return base_url.rstrip("/")
    if kind == "openai-chat":
        return DEFAULT_BASE_URL
    if kind == "anthropic":
        return ANTHROPIC_DEFAULT_BASE_URL
    return None


def adapter_for(
    *,
    kind: str,
    base_url: str,
    api_key: str,
    model: str,
    request_timeout: float | None = None,
    temperature_default: float | None = None,
    models_url: str | None = None,
) -> TextProvider:
    """The kind's adapter over the endpoint values — the one construction.

    :func:`app.kernel.llm.resolution.from_profile` builds the serving adapter
    through this factory from the stored rows, and the by-value probe builds
    its adapter through the same factory from the form's values, so a
    profile-built and a value-built adapter of one configuration are
    constructed identically. ``base_url`` arrives resolved: the caller has
    already applied its default and stripped its trailing slash (the row's
    normalized spelling). ``models_url`` rides to the remote adapters for
    discovery (:meth:`TextProvider.list_models`); streaming ignores it. An
    unknown kind has no adapter and refuses by name.
    """
    if kind == "openai-chat":
        return OpenAIChatProvider(
            base_url=base_url,
            model=model,
            api_key=api_key,
            request_timeout=request_timeout,
            temperature_default=temperature_default,
            models_url=models_url,
        )
    if kind == "anthropic":
        return AnthropicMessagesProvider(
            base_url=base_url,
            model=model,
            api_key=api_key,
            request_timeout=request_timeout,
            temperature_default=temperature_default,
            models_url=models_url,
        )
    if kind == "fake":
        # A fake stores no key and names no endpoint; the model string is
        # free text, carried through to the audit.
        return FakeProvider()
    raise UnknownProviderKindError(
        f"provider carries unknown kind {kind!r}; known: {'|'.join(PROVIDER_KINDS)}"
    )


@dataclass(frozen=True)
class ProbeOutcome:
    """One probe's answer: it ran, and it either answered or named why."""

    ok: bool
    latency_ms: int
    error: str | None


async def probe_provider(
    *, kind: str, base_url: str | None, api_key: str | None, model: str
) -> ProbeOutcome:
    """One short completion built straight from the values; stores nothing.

    The gate runs first — the same refusal the create answers with, the 422
    shape the settings router translates. A carried key with
    ``not can_store_key()`` is the probe problem naming the remedy, so the
    wizard says it at the probe and not with a 503 at provisioning. Then one
    short completion runs through the adapter the values build — the same
    construction the stored rows build (:func:`adapter_for`) — and whatever
    the endpoint answers is the outcome, never an exception and never a row:
    no provider, no profile, no audit row. A probe stores nothing.
    """
    started = monotonic()
    base_url = base_url.rstrip("/") if base_url else None
    gate_endpoint(kind=kind, base_url=base_url, has_key=bool(api_key))
    if api_key and not can_store_key():
        return ProbeOutcome(ok=False, latency_ms=_latency(started), error=PROBE_KEY_STORE_REMEDY)
    adapter = adapter_for(kind=kind, base_url=base_url or "", api_key=api_key or "", model=model)
    try:
        stream = adapter.stream(CompletionRequest.user(PROBE_PROMPT))
        async for _ in stream:
            pass
    except Exception as failure:
        error = safe_failure_detail(failure) or "the provider call failed"
        return ProbeOutcome(ok=False, latency_ms=_latency(started), error=error)
    return ProbeOutcome(ok=True, latency_ms=_latency(started), error=None)


async def create_provider(
    session: AsyncSession,
    user_id: UUID,
    *,
    name: str,
    kind: str,
    base_url: str | None,
    models_url: str | None,
    vendor: str | None,
    api_key: str,
) -> LLMProvider:
    """The user's new provider row, flushed but not committed — the key stored first.

    The gate runs before any row exists, so a refusal leaves nothing behind.
    The flush assigns the id the key is stored under (:func:`save_key`), and
    a key tier that refuses aborts before anything a reader could see is
    committed — save_key before the row is visible, the reverse order would
    let a visible row point at a key that was never written. The caller
    commits; a commit that fails after the store rolls the write back with
    :func:`erase_provisioned_key`. A raw keyring failure between its probe
    and its write is mapped into the closed vocabulary — the caller names a
    refusal, never a traceback.
    """
    base_url = base_url.rstrip("/") if base_url else None
    gate_endpoint(kind=kind, base_url=base_url, has_key=bool(api_key), models_url=models_url)
    providers = ProviderRepository(session, user_id)
    provider = await providers.create(
        name=name,
        kind=kind,
        base_url=base_url,
        models_url=models_url,
        vendor=vendor,
    )
    try:
        column, hint = store_key(provider.id, api_key)
        if hint is not None:
            await providers.update(provider, api_key=column, api_key_hint=hint)
    except Exception:
        # The caller learns the id only when this function returns, so the
        # store-and-update pair owns its own window: a failure between the
        # store and the update erases the stored key before re-raising —
        # nothing orphaned behind a row the caller never saw.
        erase_key(provider.id)
        raise
    return provider


async def create_default_profile(
    session: AsyncSession, user_id: UUID, provider: LLMProvider, *, name: str, model: str
) -> ProviderProfile:
    """The user's default profile over the provider, flushed but not committed.

    ``is_default=True`` rides the create: the partial unique index on the
    user's defaults is the race guard, so two concurrent creates cannot both
    mint a default — exactly one insert commits, the other refuses at the
    database. The caller commits.
    """
    profiles = ProfileRepository(session, user_id)
    return await profiles.create(
        name=name,
        provider_id=provider.id,
        model=model,
        is_default=True,
    )


def erase_provisioned_key(provider_id: UUID) -> None:
    """Remove the keychain entry a provisioned provider's key lives in.

    The one side effect no transaction can roll back: a caller whose commit
    failed after :func:`create_provider` stored the key rolls it back with
    this erase. The Fernet tier has no keychain entry — the ciphertext sits
    in the column the rollback discards — so the erase stays quiet there.
    """
    erase_key(provider_id)


def store_key(provider_id: UUID, plaintext: str) -> tuple[str, str | None]:
    """Store the key in the best tier; return the column value and the hint.

    The one storing move the provider row's two writers share:
    :func:`create_provider` on the kernel side and the settings service's
    provider update on the surface side. The raw exceptions a keyring
    backend can raise between its probe and its write are mapped into the
    closed vocabulary — the caller names a refusal, never a traceback — and
    the hint is the last four characters, never more.
    """
    if not plaintext:
        return "", None
    try:
        column = save_key(provider_id, plaintext)
    except NoKeyStoreError:
        raise
    except Exception:
        raise NoKeyStoreError("the key store failed while saving") from None
    return column, plaintext[-4:]


def _latency(started: float) -> int:
    """The milliseconds since ``started``, rounded the way the outcomes read."""
    return round((monotonic() - started) * 1000)
