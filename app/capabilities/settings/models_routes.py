"""Model routes, split out of router.py: model CRUD and the connection
test handler delegating to ModelService. The facade in router.py mounts
them in the original order.
"""

from uuid import UUID  # noqa: TC003

from fastapi import APIRouter

from app.capabilities.settings.deps import ModelServiceDep  # noqa: TC001
from app.capabilities.settings.models_service import ModelState  # noqa: TC001
from app.capabilities.settings.schemas import (
    DefaultProfileBody,
    ModelCreate,
    ModelRead,
    ModelTestResult,
    ModelUpdate,
    SettingsErrorRead,
)
from app.kernel.llm.models import ProviderProfile  # noqa: TC001

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _masked(profile: ProviderProfile, provider_name: str, state: ModelState) -> ModelRead:
    """The model as every read shows it: its provider named, no key anywhere,
    and the state fields the page's marks speak from."""
    return ModelRead(
        id=profile.id,
        name=profile.name,
        provider_id=profile.provider_id,
        provider_name=provider_name,
        model=profile.model or "",
        is_default=profile.is_default,
        context_window=profile.context_window,
        max_output_tokens=profile.max_output_tokens,
        catalog_max_output_tokens=state.catalog_max_output_tokens,
        temperature=profile.temperature,
        request_timeout=profile.request_timeout,
        in_catalog=state.in_catalog,
        last_error_code=state.last_error_code,
        last_error_at=state.last_error_at,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


@router.get(
    "/models",
    response_model=list[ModelRead],
    responses={500: {"description": "A server fault answers 500, with no body the client reads"}},
)
async def list_models(service: ModelServiceDep) -> list[ModelRead]:
    """The user's models, the default first; every read names its provider."""
    pairs = await service.list()
    states = await service.states(pairs)
    return [_masked(profile, provider.name, states[profile.id]) for profile, provider in pairs]


@router.post(
    "/models",
    response_model=ModelRead,
    status_code=201,
    responses={
        409: {"model": DefaultProfileBody, "description": "The default create lost its race"}
    },
)
async def create_model(payload: ModelCreate, service: ModelServiceDep) -> ModelRead:
    """Store one model under one of the user's providers; the first is the default."""
    profile, provider = await service.create(payload)
    return _masked(profile, provider.name, await service.state(profile, provider))


@router.patch(
    "/models/{model_id}",
    response_model=ModelRead,
    responses={
        404: {"model": SettingsErrorRead, "description": "Profile not found"},
        409: {"model": DefaultProfileBody, "description": "The default handover lost its race"},
    },
)
async def update_model(model_id: UUID, payload: ModelUpdate, service: ModelServiceDep) -> ModelRead:
    """Apply the patch; the provider and the model string can both move."""
    profile, provider = await service.update(model_id, payload)
    return _masked(profile, provider.name, await service.state(profile, provider))


@router.delete(
    "/models/{model_id}",
    status_code=204,
    responses={
        404: {"model": SettingsErrorRead, "description": "Profile not found"},
        409: {"model": DefaultProfileBody, "description": "The default model cannot be deleted"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def delete_model(model_id: UUID, service: ModelServiceDep) -> None:
    """Delete a non-default model; its assignments cascade with it."""
    await service.delete(model_id)


@router.post(
    "/models/{model_id}/test",
    response_model=ModelTestResult,
    responses={404: {"model": SettingsErrorRead, "description": "Profile not found"}},
)
async def test_model(model_id: UUID, service: ModelServiceDep) -> ModelTestResult:
    """One cheap completion through the model's provider, audited as settings.test."""
    result = await service.test(model_id)
    return ModelTestResult(ok=result.ok, error=result.error, latency_ms=result.latency_ms)
