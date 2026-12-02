"""The provider service: the saved endpoints their models hang off.

The row is the endpoint facts — base URL, models URL, vendor, key — that a
profile names instead of repeating them. Everything the rows cannot say for
themselves lives here: the half-configuration gate that refuses a provider
which could never answer, the masked-key rules — the plaintext reaches
exactly one response (the create's), the column holds what
:mod:`app.kernel.secrets` returned, the hint holds the last four characters —
and the delete guard that names the models still pointed at the provider
instead of a count. Discovery asks the provider's own list URL over plain
httpx — the wire headers its kind speaks, the key held to the endpoint's
own origin (scheme, host and port).

No side effect beyond the request's own transaction: each method commits once.
"""

import contextlib
import ipaddress
from collections.abc import Sequence  # noqa: TC003
from typing import TYPE_CHECKING
from uuid import UUID  # noqa: TC003  the service's parameter annotations name it

import httpx
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.settings.schemas import PresetRead
from app.kernel.llm.anthropic_messages import ANTHROPIC_VERSION
from app.kernel.llm.catalog import snapshot_date, vendor_models
from app.kernel.llm.models import LLMProvider  # noqa: TC001
from app.kernel.llm.presets import PRESETS
from app.kernel.llm.repositories import ProfileRepository, ProviderRepository
from app.kernel.secrets import NoKeyStoreError, erase_key, load_key, save_key
from app.kernel.vendor import needs_api_key

if TYPE_CHECKING:
    from app.capabilities.settings.schemas import ProviderCreate, ProviderUpdate
    from app.kernel.llm.presets import ProviderPreset

DISCOVERY_TIMEOUT = 30.0
"""Listing models is request/response: half a minute is generous."""

REMOTE_KINDS = ("openai-chat", "anthropic")
"""The kinds whose row is an endpoint: the gate vets them as one family —
a base URL required (there is a vendor default at resolution, but a saved
provider that names none is a configuration nobody can read), a key required
when the endpoint is remote, and ``https://`` whenever the key would cross the
network — except to a private target, where plain http is the normal homelab
layout (see :func:`_is_private_endpoint`). The fake — no endpoint, no secret —
is the only other kind today."""

_PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
)
"""The address blocks a model server in the user's own network lives in."""

_PRIVATE_NAME_SUFFIXES = (".lan", ".local", ".internal", ".home.arpa")
"""The name endings a homelab DNS uses; matched on a label boundary, folded."""

CLEARTEXT_REFUSAL_TYPE = "value_error.cleartext_refused"
"""The 422 detail ``type`` a cleartext scheme refusal carries.

The field list keeps its shape — ``loc``, ``msg`` and ``type`` — so no client
needs a new schema, while a consumer can tell the cleartext refusal from every
other field refusal without rendering the wire's English sentence. The
``msg`` stays the explaining sentence for API users.
"""


def _is_private_endpoint(host: str | None) -> bool:
    """Whether ``host`` is a private target the cleartext rule spares.

    Address literals are compared in :mod:`ipaddress` against explicit
    RFC1918, loopback, link-local and unique-local blocks; names are matched
    against :data:`_PRIVATE_NAME_SUFFIXES` on an exact suffix boundary. The
    check deliberately never resolves a name: a validator must not gain a
    network side effect (and its latency) in the request path, and a name is
    private by the suffix its owner chose, not by what it resolves to today.
    """
    if not host:
        return False
    name = host.rstrip(".").lower()
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return any(name == suffix[1:] or name.endswith(suffix) for suffix in _PRIVATE_NAME_SUFFIXES)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        # ``::ffff:192.168.1.1`` is the same host as its IPv4 spelling; unwrap
        # it before the block comparison so the homelab form is not "public".
        address = address.ipv4_mapped
    return any(
        address.version == network.version and address in network for network in _PRIVATE_NETWORKS
    )


_preset_cache: tuple[tuple[ProviderPreset, tuple[str, ...], str | None], ...] | None = None
"""The presets joined with their catalog vocabulary and the snapshot's date.

The catalog is static, so the join is built once per process: a settings
visit must not re-walk the 2.5 MB snapshot per request. Everything in it is
frozen data; the reads return fresh schema copies of the rows.
"""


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


def _preset_catalog() -> tuple[tuple[ProviderPreset, tuple[str, ...], str | None], ...]:
    """The join behind :meth:`ProviderService.presets`, built on first read."""
    global _preset_cache
    if _preset_cache is None:
        date = snapshot_date()
        _preset_cache = tuple((entry, vendor_models(entry.vendor), date) for entry in PRESETS)
    return _preset_cache


class ProviderNotFoundError(LookupError):
    """No provider of the user's carries the id."""


class ProviderRefusedError(ValueError):
    """The gate refuses this create or update; ``fields`` names the columns.

    ``field_messages`` names a field's own reason when the shared sentence
    would be wrong for it — a present, syntactically valid ``base_url``
    refused for its scheme is not "missing or unusable". ``cleartext_fields``
    marks the fields whose refusal is the cleartext scheme rule; the router
    gives them the machine-readable detail type.
    """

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


class ProviderHasModelsError(RuntimeError):
    """The provider still has models pointed at it; ``models`` names them."""

    def __init__(self, models: Sequence[str], message: str) -> None:
        super().__init__(message)
        self.models = tuple(models)


class NoEndpointError(RuntimeError):
    """The provider has no endpoint (a fake), so there is nothing to ask."""


class ProviderService:
    """The provider invariants over the repositories; the commit is always here."""

    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        self.session = session
        self.user_id = user_id

    def _providers(self) -> ProviderRepository:
        return ProviderRepository(self.session, self.user_id)

    def _profiles(self) -> ProfileRepository:
        return ProfileRepository(self.session, self.user_id)

    async def list(self) -> Sequence[LLMProvider]:
        """Every provider of the user's, by name."""
        return await self._providers().ordered()

    def presets(self) -> list[PresetRead]:
        """The nine presets with their catalog vocabulary and the date.

        One read for the whole create form: the fields it fills, the model
        picker's list (the vendor's catalog ids, bare and sorted), and the
        snapshot's date beside it. A vendor the catalog does not carry joins
        to an empty list — the picker is then simply empty, and free text
        still saves. The join itself is cached per process
        (:func:`_preset_catalog`); this maps it into the read schema.
        """
        return [
            PresetRead(
                id=entry.id,
                label=entry.label,
                kind=entry.kind,
                base_url=entry.base_url,
                models_url=entry.models_url,
                vendor=entry.vendor,
                model=entry.model,
                note_key=entry.note_key,
                models=list(models),
                snapshot_date=date,
            )
            for entry, models, date in _preset_catalog()
        ]

    async def create(self, payload: ProviderCreate) -> tuple[LLMProvider, str | None]:
        """Store one provider endpoint.

        Returns the row and the plaintext key exactly once — the one response
        that may carry it is the create's.

        The keyring write precedes the commit: ``_store_key`` runs on the
        flushed row, so a key tier that fails there aborts before anything a
        reader could see is committed. The reverse order would let a visible
        row point at a key that was never written. A commit that fails after
        the write rolls the keyring write back with ``erase_key``, so no
        orphaned secret survives a failed save. The profile create documents
        the same ordering (F-10).
        """
        base_url = payload.base_url.rstrip("/") if payload.base_url else None
        self._gate(kind=payload.kind, base_url=base_url, has_key=bool(payload.api_key))
        providers = self._providers()
        provider = await providers.create(
            name=payload.name,
            kind=payload.kind,
            base_url=base_url,
            models_url=payload.models_url,
            vendor=payload.vendor,
        )
        column, hint = self._store_key(provider.id, payload.api_key or "")
        if hint is not None:
            await providers.update(provider, api_key=column, api_key_hint=hint)
        try:
            await self.session.commit()
        except Exception:
            # The keyring write already happened; roll it back so a failed
            # commit leaves no orphaned secret behind a row that never landed.
            if payload.api_key:
                with contextlib.suppress(Exception):
                    erase_key(provider.id)
            await self.session.rollback()
            raise
        return provider, payload.api_key or None

    async def update(self, provider_id: UUID, payload: ProviderUpdate) -> LLMProvider:
        """Apply the patch; an absent or empty ``api_key`` keeps the stored one.

        The kind is what the provider is, so it is not editable; the gate runs
        on the patched endpoint with the stored key taken into account, the
        way the profile patch does — redirecting a stored credential to a
        cleartext endpoint is refused here too. The stored ``base_url`` is
        the normalized form the gate computed, not the payload's raw
        spelling: the create strips, and so must the update, or a
        trailing-slash patch would store an endpoint the keys and the
        locality tier read differently than the gate vetted.
        """
        providers = self._providers()
        provider = await providers.get(provider_id)
        if provider is None:
            raise ProviderNotFoundError(f"no provider {provider_id}")
        set_fields = payload.model_fields_set
        if "name" in set_fields and payload.name is None:
            raise ProviderRefusedError(("name",), "a provider name cannot be cleared")

        base_url = (
            (payload.base_url.rstrip("/") if payload.base_url else None)
            if "base_url" in set_fields
            else provider.base_url
        )
        stored_a_key = bool(provider.api_key) or provider.api_key_hint is not None
        self._gate(
            kind=provider.kind,
            base_url=base_url,
            has_key=bool(payload.api_key) or stored_a_key,
        )
        updates: dict[str, object] = {}
        for field in ("name", "models_url", "vendor"):
            if field in set_fields:
                updates[field] = getattr(payload, field)
        if "base_url" in set_fields:
            # The normalized spelling, never the payload's raw one.
            updates["base_url"] = base_url
        # Remember the prior credential so a failed commit can restore it
        # instead of leaving the provider keyless.
        prior_column = provider.api_key
        prior_plaintext = None
        if prior_column:
            with contextlib.suppress(Exception):
                prior_plaintext = load_key(provider.id, prior_column)
        if payload.api_key:
            column, hint = self._store_key(provider.id, payload.api_key)
            updates["api_key"] = column
            updates["api_key_hint"] = hint
        if updates:
            await providers.update(provider, **updates)
        try:
            await self.session.commit()
        except Exception:
            # A new key was already written to the keyring; roll it back and
            # restore the prior credential so a failed commit does not leave
            # the provider keyless.
            if payload.api_key:
                with contextlib.suppress(Exception):
                    erase_key(provider.id)
                if prior_plaintext is not None:
                    with contextlib.suppress(Exception):
                        save_key(provider.id, prior_plaintext)
            await self.session.rollback()
            raise
        return provider

    async def delete(self, provider_id: UUID) -> None:
        """Remove a provider no model points at; its key goes with it.

        The guard refuses while a model of the user's still points here,
        naming the models — the way out, not a count. Behind the guard the
        database's own RESTRICT on the model-to-provider FK is the atomic
        backstop: a pointer the guard cannot see (written between the
        guard's read and the delete, or by a path the write gate does not
        own) refuses the delete with an IntegrityError, which the router
        maps to the same 409. Nothing cascades away silently.

        The erase is the one non-transactional side effect, so the delete
        flushes before the keychain is touched: RESTRICT refuses at the
        flush, and only a delete that is really going through erases —
        an erase that ran first would leave a live provider whose key is
        gone (the hint intact, every later call a 503, the only recovery
        a re-typed key). A key-store failure at the erase still prevents
        the delete: the session never commits, and the row stays as it
        was.
        """
        providers = self._providers()
        provider = await providers.get(provider_id)
        if provider is None:
            raise ProviderNotFoundError(f"no provider {provider_id}")
        profiles = self._profiles()
        if await profiles.count_for_provider(provider.id):
            names = tuple(await profiles.models_for_provider(provider.id))
            raise ProviderHasModelsError(
                names,
                "the provider still has models pointed at it"
                f" ({', '.join(names)}); point them at another provider or delete them first",
            )
        # The flush is the refusal point: before the keychain, never after.
        await providers.delete(provider)
        try:
            erase_key(provider.id)
        except NoKeyStoreError:
            raise
        except Exception as failure:
            raise NoKeyStoreError(f"the key store failed while erasing: {failure}") from failure
        await self.session.commit()

    async def discover(self, provider_id: UUID) -> list[str]:
        """The model ids the provider's endpoint offers, sorted and deduplicated.

        The request goes to the provider's own list URL — ``models_url`` when
        the row names one, ``{base_url}/models`` otherwise — with the wire
        headers its kind speaks: a bearer credential for ``openai-chat``,
        ``x-api-key`` and the version header for ``anthropic``. The key
        travels only when the list URL sits on the base URL's exact origin —
        scheme AND host AND port, an ``httpx.URL`` comparison — and never
        over plain http for a remote endpoint: a list served from another
        origin, a same-host ``http://…/models`` beside an ``https`` base
        included, is asked anonymously, and a keyless local endpoint carries
        no credential at all. A fake provider has no endpoint to ask.

        A redirect is not followed — httpx keeps ``follow_redirects`` off
        here, so a 302 raises into the router's 502 instead of a second
        request. That is the conservative reading on purpose: a redirect
        is a new host answering, and the key-withholding rule above cannot
        see where a hop would land, so the saved request is refused rather
        than carried anywhere the row does not name.

        Any transport or endpoint failure propagates for the router to name
        (502); a key its tier can no longer produce refuses by name before
        any request runs. A body that is not the wire's shape — non-JSON,
        no ``data`` list, entries without ``id`` — fails the same way: a
        list that cannot be parsed is not a list of models.
        """
        provider = await self._providers().get(provider_id)
        if provider is None:
            raise ProviderNotFoundError(f"no provider {provider_id}")
        if provider.kind == "fake":
            raise NoEndpointError("a fake provider has no endpoint to discover models on")
        endpoint = provider.base_url
        if not endpoint:
            raise NoEndpointError("the provider has no endpoint to discover models on")
        url = provider.models_url or f"{endpoint}/models"
        api_key = (
            load_key(provider.id, provider.api_key)
            if provider.api_key or provider.api_key_hint is not None or needs_api_key(endpoint)
            else ""
        )
        headers: dict[str, str] = {}
        if provider.kind == "anthropic":
            # The wire's protocol header rides every request; only the
            # credential below is gated on the origin (and on existing at
            # all).
            headers["anthropic-version"] = ANTHROPIC_VERSION
        list_url = httpx.URL(url)
        endpoint_url = httpx.URL(endpoint)
        if (
            api_key
            and list_url.scheme == endpoint_url.scheme
            and list_url.host == endpoint_url.host
            and list_url.port == endpoint_url.port
            and not (list_url.scheme == "http" and needs_api_key(endpoint))
        ):
            # The credential follows its exact origin — scheme, host and
            # port — and never crosses plain http for a remote endpoint: a
            # list served beside the chat endpoint on another port, another
            # scheme, or another host never sees the key, whatever the
            # endpoint it belongs to would accept. The host name alone was
            # not enough — the same machine listens on many ports, and a
            # keyless-looking host match is not the endpoint's answer.
            if provider.kind == "anthropic":
                headers["x-api-key"] = api_key
            else:
                headers["Authorization"] = f"Bearer {api_key}"
        async with httpx.AsyncClient(timeout=DISCOVERY_TIMEOUT) as client:
            response = await client.get(url, headers=headers)
        response.raise_for_status()
        return sorted({str(entry["id"]) for entry in response.json()["data"]})

    def _gate(self, *, kind: str, base_url: str | None, has_key: bool) -> None:
        """Refuse a configuration that could never answer, naming the fields.

        A remote-kind provider (:data:`REMOTE_KINDS`) needs a ``base_url`` —
        the row *is* the endpoint — an ``api_key`` when the endpoint is remote
        (a local server may answer without one), and an ``https://`` endpoint
        whenever the key would cross the network — a public ``http://`` address
        would carry the bearer credential in cleartext. A private target is the
        exception: a model server on the LAN speaks plain http as the normal
        layout, so cleartext is allowed there even with a key. A fake has no
        endpoint and needs nothing. Broken config never reaches a model call.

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
        elif needs_api_key(base_url):
            if not has_key:
                messages["api_key"] = _missing_field(kind, "api_key")
            url = httpx.URL(base_url)
            if not url.host:
                messages["base_url"] = _missing_field(kind, "base_url")
            elif url.scheme == "http":
                if not _is_private_endpoint(url.host):
                    messages["base_url"] = _cleartext_message(kind, has_key=has_key)
                    cleartext_fields.append("base_url")
            elif url.scheme != "https":
                messages["base_url"] = _missing_field(kind, "base_url")
        if messages:
            raise ProviderRefusedError(
                tuple(messages),
                "; ".join(messages.values()),
                field_messages=messages,
                cleartext_fields=tuple(cleartext_fields),
            )

    def _store_key(self, provider_id: UUID, plaintext: str) -> tuple[str, str | None]:
        """Store the key in the best tier; return the column value and the hint.

        The raw exceptions a keyring backend can raise between its probe and
        its write are mapped into the closed vocabulary — the caller names a
        refusal, never a traceback.
        """
        if not plaintext:
            return "", None
        try:
            column = save_key(provider_id, plaintext)
        except NoKeyStoreError:
            raise
        except Exception as failure:
            raise NoKeyStoreError(f"the key store failed while saving: {failure}") from failure
        return column, plaintext[-4:]
