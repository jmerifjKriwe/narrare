"""The provider service: the saved endpoints their models hang off.

The row is the endpoint facts — base URL, models URL, vendor, key — that a
profile names instead of repeating them. Everything the rows cannot say for
themselves lives in the kernel's provision module: the half-configuration
gate (:func:`app.kernel.llm.provision.gate_endpoint`) runs there, and this
service keeps the reads, the patch, the delete guard that names the models
still pointed at the provider instead of a count, and the commit — the one
thing the kernel never does. The masked-key rules — no response carries
the plaintext (the create answers the mask like every read), the column holds what
:mod:`app.kernel.secrets` returned, the hint holds the last four characters —
stay here. Discovery keeps the row's own facts — the lookup, the no-endpoint
guard, the stored ``models_url`` against the endpoint rules, the key load —
and then hands the wire to the kernel's adapters: the URL choice, the kind's
headers, the credential held to the endpoint's own origin (scheme, host and
port) and the parse live behind ``TextProvider.list_models`` now.

No side effect beyond the request's own transaction: each method commits once.
"""

from collections.abc import Sequence  # noqa: TC003
from logging import getLogger
from typing import TYPE_CHECKING
from uuid import UUID  # noqa: TC003  the service's parameter annotations name it

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.settings.schemas import PresetRead
from app.kernel.errors import CodedError, DomainError, ErrorCode, coded_detail
from app.kernel.llm.catalog import snapshot_date, vendor_models
from app.kernel.llm.contract import ModelDiscoveryError, NoEndpointError
from app.kernel.llm.models import LLMProvider
from app.kernel.llm.presets import PRESETS
from app.kernel.llm.provision import (
    ProviderProvisionRefusedError,
    adapter_for,
    endpoint_url_problem,
    gate_endpoint,
    provider_base_url,
    store_key,
)
from app.kernel.llm.provision import (
    create_provider as kernel_create_provider,
)
from app.kernel.llm.repositories import ProfileRepository, ProviderRepository
from app.kernel.network import endpoint_origin
from app.kernel.secrets import NoKeyStoreError, erase_key, load_key, previous_key, rollback_key
from app.kernel.vendor import needs_api_key

logger = getLogger("narrare")

if TYPE_CHECKING:
    from app.capabilities.settings.schemas import ProviderCreate, ProviderUpdate
    from app.kernel.llm.presets import ProviderPreset

_preset_cache: tuple[tuple[ProviderPreset, tuple[str, ...], str | None], ...] | None = None
"""The presets joined with their catalog vocabulary and the snapshot's date.

The catalog is static, so the join is built once per process: a settings
visit must not re-walk the 2.5 MB snapshot per request. Everything in it is
frozen data; the reads return fresh schema copies of the rows.
"""


def _preset_catalog() -> tuple[tuple[ProviderPreset, tuple[str, ...], str | None], ...]:
    """The join behind :meth:`ProviderService.presets`, built on first read."""
    global _preset_cache
    if _preset_cache is None:
        date = snapshot_date()
        _preset_cache = tuple((entry, vendor_models(entry.vendor), date) for entry in PRESETS)
    return _preset_cache


class ProviderNotFoundError(DomainError, LookupError):
    """No provider of the user's carries the id.

    The wire sentence is the canonical ``provider not found``; the raised
    message keeps the id for the log.
    """

    status = 404

    def response_detail(self) -> str:
        return "provider not found"


class ProviderHasModelsError(CodedError, RuntimeError):
    """The provider still has models pointed at it; ``models`` names them.

    ``models`` is ``None`` on the FK backstop's answer, which names no
    model the guard could not see; the payload then omits the fact.
    """

    status = 409
    code = ErrorCode.PROVIDER_HAS_MODELS

    def __init__(
        self,
        models: Sequence[str] | None = None,
        message: str = "the provider still has models pointed at it",
    ) -> None:
        super().__init__(message)
        self.models = tuple(models) if models is not None else None

    def payload(self) -> dict[str, object]:
        if self.models is None:
            return coded_detail(self.code, str(self))
        return coded_detail(self.code, str(self), models=list(self.models))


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

    async def create(self, payload: ProviderCreate) -> LLMProvider:
        """Store one provider endpoint.

        Returns the row; no response carries the plaintext key.

        The kernel's :func:`app.kernel.llm.provision.create_provider` owns the
        rule: the gate runs there, the row is flushed, and the keyring write
        precedes the commit, so a key tier that fails aborts before anything a
        reader could see is committed — the reverse order would let a visible
        row point at a key that was never written. A commit that fails after
        the write rolls the keyring write back with ``rollback_key``, so no
        orphaned secret survives a failed save. The profile create documents
        the same ordering (F-10).
        """
        provider = await kernel_create_provider(
            self.session,
            self.user_id,
            name=payload.name,
            kind=payload.kind,
            base_url=payload.base_url,
            models_url=payload.models_url,
            vendor=payload.vendor,
            api_key=payload.api_key or "",
        )
        written_column = provider.api_key if payload.api_key else None
        try:
            await self.session.commit()
        except Exception:
            rollback_key(provider.id, "", None, None, written_column)
            await self.session.rollback()
            raise
        return provider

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
            raise ProviderProvisionRefusedError(("name",), "a provider name cannot be cleared")

        base_url = (
            (payload.base_url.rstrip("/") if payload.base_url else None)
            if "base_url" in set_fields
            else provider.base_url
        )
        # The vetting runs on the endpoint that will stand after the patch:
        # an unpatched field keeps its stored value, models_url included —
        # adding a key must not smuggle a stored suffix-named list URL past
        # the cleartext rule.
        models_url = payload.models_url if "models_url" in set_fields else provider.models_url
        stored_a_key = bool(provider.api_key) or provider.api_key_hint is not None
        gate_endpoint(
            kind=provider.kind,
            base_url=base_url,
            has_key=bool(payload.api_key) or stored_a_key,
            models_url=models_url,
        )
        if "base_url" in set_fields and stored_a_key and not payload.api_key:
            old_url = provider_base_url(provider.kind, provider.base_url)
            new_url = provider_base_url(provider.kind, base_url)
            if old_url and new_url and endpoint_origin(old_url) != endpoint_origin(new_url):
                raise ProviderProvisionRefusedError(
                    ("base_url",),
                    "changing the provider endpoint's origin requires a new api_key;"
                    " the stored key stays bound to its previous origin",
                )
        updates: dict[str, object] = {}
        for field in ("name", "models_url", "vendor"):
            if field in set_fields:
                updates[field] = getattr(payload, field)
        if "base_url" in set_fields:
            # The normalized spelling, never the payload's raw one.
            updates["base_url"] = base_url
        if payload.api_key:
            # The keychain compensation reads the predecessor key and writes
            # the replacement before commit; the row lock serializes
            # concurrent key replacements so the captured predecessor is the
            # committed winner's key, never a stale pre-commit value.
            locked = await self.session.scalar(
                providers.query()
                .where(LLMProvider.id == provider_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if locked is None:
                raise ProviderNotFoundError(f"no provider {provider_id}")
            provider = locked
        # Read the prior tier before the store overwrites it.
        prior_column = provider.api_key
        prior_hint = provider.api_key_hint
        prior_key = previous_key(provider.id, prior_column, prior_hint)
        written_column: str | None = None
        try:
            if payload.api_key:
                column, hint = store_key(provider.id, payload.api_key)
                written_column = column
                updates["api_key"] = column
                updates["api_key_hint"] = hint
            if updates:
                await providers.update(provider, **updates)
            await self.session.commit()
        except Exception:
            rollback_key(provider.id, prior_column, prior_hint, prior_key, written_column)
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
        own) refuses the delete with an IntegrityError, answered here
        with the same 409 the guard gives. Nothing cascades away silently.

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
        # Read the prior tier before the erase overwrites the keychain.
        prior_column = provider.api_key
        prior_hint = provider.api_key_hint
        prior_key = previous_key(provider.id, prior_column, prior_hint)
        # The flush is the refusal point: before the keychain, never after.
        try:
            await providers.delete(provider)
        except IntegrityError:
            await self.session.rollback()
            raise ProviderHasModelsError(models=None) from None
        try:
            erase_key(provider.id)
        except NoKeyStoreError:
            raise
        except Exception:
            raise NoKeyStoreError("the key store failed while erasing") from None
        try:
            await self.session.commit()
        except Exception:
            # The erase touched the keychain only when the row was keychain-backed
            # (empty column); a Fernet-tier row's ciphertext rolled back with the row.
            # A failed capture (prior_key None) means the erase may have no-opped;
            # calling rollback with None would delete an intact key, so trust only
            # a key that was actually captured.
            if prior_key is not None:
                rollback_key(provider.id, prior_column, prior_hint, prior_key, prior_column)
            await self.session.rollback()
            raise

    async def discover(self, provider_id: UUID) -> list[str]:
        """The model ids the provider's endpoint offers, sorted and deduplicated.

        The row's facts stay here: the scoped lookup, the no-endpoint guard
        (a fake, or a remote row without a base URL — kept verbatim so a fake
        row still refuses before any key load), the stored ``models_url``
        against the endpoint rules (a row saved before the gate existed
        cannot be fetched either) and the key load, whose failure refuses by
        name before any request runs. The wire is the adapter's: the URL
        choice, the kind's headers, the credential held to the endpoint's
        exact origin — scheme AND host AND port — the refused redirect and
        the parse live behind :meth:`TextProvider.list_models`.

        A transport, status, redirect or parse failure — any unexpected
        non-domain adapter failure — is wrapped here as
        :class:`ModelDiscoveryError`, the generic 502; domain failures
        (a lost key, no endpoint) pass through unwrapped. The endpoint
        rules' refusal over a stored ``models_url`` is the 409 this
        service has always answered a no-endpoint row with.
        """
        provider = await self._providers().get(provider_id)
        if provider is None:
            raise ProviderNotFoundError(f"no provider {provider_id}")
        if provider.kind == "fake":
            raise NoEndpointError("a fake provider has no endpoint to discover models on")
        endpoint = provider.base_url
        if not endpoint:
            raise NoEndpointError("the provider has no endpoint to discover models on")
        stored_key = bool(provider.api_key) or provider.api_key_hint is not None
        base_problem = endpoint_url_problem(
            endpoint, kind=provider.kind, field="base_url", has_key=stored_key
        )
        if base_problem is not None:
            raise NoEndpointError(base_problem[0])
        if provider.models_url:
            problem = endpoint_url_problem(
                provider.models_url,
                kind=provider.kind,
                field="models_url",
                has_key=stored_key,
            )
            if problem is not None:
                raise NoEndpointError(problem[0])
        try:
            api_key = (
                load_key(provider.id, provider.api_key)
                if provider.api_key or provider.api_key_hint is not None or needs_api_key(endpoint)
                else ""
            )
            adapter = adapter_for(
                kind=provider.kind,
                base_url=endpoint,
                api_key=api_key,
                model="",
                models_url=provider.models_url,
            )
            return await adapter.list_models()
        except ModelDiscoveryError:
            logger.error("model discovery failed for provider %s", provider_id)
            raise
        except DomainError:
            raise
        except Exception:
            logger.error("model discovery failed for provider %s", provider_id)
            raise ModelDiscoveryError("model discovery failed") from None
