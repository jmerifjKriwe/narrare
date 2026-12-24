"""Provider routes, split out of router.py: provider CRUD, presets,
endpoint probe and model listing delegating to ProviderService. The
facade in router.py mounts them in the original order.
"""

from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.settings.deps import (
    ProviderServiceDep,  # noqa: TC001
    UserDep,  # noqa: TC001
)
from app.capabilities.settings.schemas import (
    KeyUnavailableBody,
    PresetRead,
    ProviderCreate,
    ProviderCreated,
    ProviderHasModelsBackstopBody,
    ProviderHasModelsBody,
    ProviderProbeRequest,
    ProviderProbeResult,
    ProviderRead,
    ProviderUpdate,
    SettingsErrorRead,
)
from app.kernel.llm.models import LLMProvider  # noqa: TC001
from app.kernel.llm.provision import probe_provider

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _api_key_mask(hint: str | None) -> str | None:
    """The mask for a stored hint: last four, or presence only.

    The hint is the key's last four characters, so a hint shorter than
    four *is* the whole key — it answers presence only (``sk-…``) instead.
    A four-character hint is indistinguishable from a normal key's tail
    and shows as before, for rows saved before this rule as well.
    """
    if not hint:
        return None
    return f"sk-…{hint}" if len(hint) == 4 else "sk-…"


def _provider_masked(provider: LLMProvider) -> ProviderRead:
    """The provider row as every read shows it: the mask, never the key."""
    return ProviderRead(
        id=provider.id,
        name=provider.name,
        kind=provider.kind,
        base_url=provider.base_url,
        models_url=provider.models_url,
        vendor=provider.vendor,
        api_key_mask=_api_key_mask(provider.api_key_hint),
    )


@router.get("/providers", response_model=list[ProviderRead])
async def list_providers(service: ProviderServiceDep) -> list[ProviderRead]:
    """The user's providers, by name; every key read shows the mask."""
    return [_provider_masked(provider) for provider in await service.list()]


@router.get(
    "/presets",
    response_model=list[PresetRead],
    responses={500: {"description": "A damaged catalog snapshot surfaces as a 500"}},
)
async def list_presets(service: ProviderServiceDep) -> list[PresetRead]:
    """The nine provider presets with their catalog model ids and the date.

    The create form's one read. No user rows sit behind it, so there is no
    per-user error vocabulary — the one way it can fail is a damaged
    snapshot: a bad manual refresh raises :class:`CatalogError` through the
    catalog join and surfaces as a 500, the same loud failure every other
    catalog reader owes.
    """
    return service.presets()


@router.post(
    "/providers",
    response_model=ProviderCreated,
    status_code=201,
    responses={
        503: {
            "model": SettingsErrorRead,
            "description": "The key store cannot take or produce a key",
        }
    },
)
async def create_provider(payload: ProviderCreate, service: ProviderServiceDep) -> ProviderCreated:
    """Store one provider endpoint; the answer carries the mask, never the key."""
    provider = await service.create(payload)
    return ProviderCreated(**_provider_masked(provider).model_dump())


@router.post(
    "/providers/probe",
    response_model=ProviderProbeResult,
    responses={500: {"description": "A server fault answers 500, with no body the client reads"}},
)
async def probe_provider_endpoint(
    payload: ProviderProbeRequest, user_id: UserDep
) -> ProviderProbeResult:
    """One short completion against the endpoint the form names, by value.

    The wizard's "Verbindung prüfen": stores nothing — no row, no usage booking,
    no keyring write — so the step can test before anything is saved. The
    user dependency rides every settings route; storing nothing removes the
    session from this one, not the user. The gate's refusals keep the
    create's 422 field detail; a carried key with no place to be stored is
    the probe problem naming the remedy (the 503 stays provisioning's race
    guard); the probe's own failure is the 200 that carries it, because the
    probe ran.
    """
    outcome = await probe_provider(
        kind=payload.kind,
        base_url=payload.base_url,
        api_key=payload.api_key,
        model=payload.model,
    )
    return ProviderProbeResult(ok=outcome.ok, latency_ms=outcome.latency_ms, error=outcome.error)


@router.patch(
    "/providers/{provider_id}",
    response_model=ProviderRead,
    responses={
        404: {"model": SettingsErrorRead, "description": "Provider not found"},
        503: {
            "model": SettingsErrorRead,
            "description": "The key store cannot take or produce a key",
        },
    },
)
async def update_provider(
    provider_id: UUID, payload: ProviderUpdate, service: ProviderServiceDep
) -> ProviderRead:
    """Apply the patch; an empty ``api_key`` keeps the stored one."""
    provider = await service.update(provider_id, payload)
    return _provider_masked(provider)


@router.delete(
    "/providers/{provider_id}",
    status_code=204,
    responses={
        404: {"model": SettingsErrorRead, "description": "Provider not found"},
        409: {
            "model": ProviderHasModelsBody | ProviderHasModelsBackstopBody,
            "description": "Models still point at the provider — guard or FK backstop refused",
        },
        503: {
            "model": SettingsErrorRead,
            "description": "The key store cannot take or produce a key",
        },
    },
)
async def delete_provider(provider_id: UUID, service: ProviderServiceDep) -> None:
    """Delete a provider no model points at; the guard names the models otherwise."""
    await service.delete(provider_id)


@router.get(
    "/providers/{provider_id}/models",
    response_model=list[str],
    responses={
        404: {"model": SettingsErrorRead, "description": "Provider not found"},
        409: {
            "model": SettingsErrorRead,
            "description": "The provider has no endpoint to discover on",
        },
        502: {
            "model": SettingsErrorRead,
            "description": "The endpoint did not answer with a usable model list",
        },
        503: {
            "model": KeyUnavailableBody,
            "description": "The provider's key its tier cannot produce",
        },
    },
)
async def list_provider_models(provider_id: UUID, service: ProviderServiceDep) -> list[str]:
    """Model discovery against the provider's endpoint."""
    return await service.discover(provider_id)
