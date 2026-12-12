"""HTTP surface for the settings. Parses, delegates, returns; no logic here.

The model routes translate the service's closed error vocabulary into the
HTTP one: a missing model is 404, the gate's refusals are 422s naming their
fields (a ``provider_id`` that is not the user's among them), the default
guard and a create or default swap that lost the race are 409s, and a failed
connection *test* is none of these — it is the 200 that carries the failure,
because the test ran. The routes are named for what they hold:
``/api/settings/models``.

The provider routes speak the same dialect: a missing provider is 404, the
gate's refusals are 422s naming their fields, a delete a model still points
at is a 409 naming the models — the service guard answers first, the FK's
RESTRICT is the atomic backstop behind it and maps to the same 409 —, a key
store that cannot take or produce a key is a 503, and a discovery that
cannot reach its endpoint is a 502.

The embedding-catalog routes reuse the codes the wire already carries: an
unknown entry is the 404, an unaccepted licence and an unpinned entry are
422s with the refusal's own sentence, and a lane already held by an active
download of the same entry is the coded 409 (``job-lane-busy``) naming that
job — the enqueue enqueues (202 with the job id); the download is the
lane's.

The embedding-profile routes speak the profile snapshot's dialect: a missing
profile is 404, the endpoint gate's refusals are 422s naming their fields
(the cleartext rule carries its machine-readable type), a hashed column in a
patch body is the snapshot's 422 naming that field alone, and the guards'
409s carry their facts beside the sentence — the document count, the entry's
state with its missing files. A failed connection *test* is none of these:
it is the 200 that carries the failure, because the test ran — and it still
stamps the row (A6), where the by-value probe stores nothing.
"""

from logging import getLogger
from time import monotonic
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.settings.catalog_service import CatalogService
from app.capabilities.settings.embedding_service import (
    EmbeddingProfileActiveError,
    EmbeddingProfileInUseError,
    EmbeddingProfileNotFoundError,
    EmbeddingService,
    EmbeddingSnapshotRefusedError,
)
from app.capabilities.settings.models_service import (
    DefaultProfileError,
    DefaultProfileRaceError,
    ModelService,
    ModelState,
    OutputProfileRefusedError,
    ProfileNotFoundError,
    ProfileRefusedError,
)
from app.capabilities.settings.providers_service import (
    NoEndpointError,
    ProviderHasModelsError,
    ProviderNotFoundError,
    ProviderService,
)
from app.capabilities.settings.schemas import (
    AssignmentRead,
    AssignmentRefusalsRead,
    AssignmentUpdate,
    CatalogEntryRead,
    DefaultProfileBody,
    DownloadAccepted,
    DownloadRequest,
    DriverRead,
    EmbeddingActivationRequest,
    EmbeddingActivationResult,
    EmbeddingCatalogProbeRequest,
    EmbeddingDeleteBackstopBody,
    EmbeddingDeleteGuardBody,
    EmbeddingNotReadyBody,
    EmbeddingProbeLicenseBody,
    EmbeddingProbeRefusalBody,
    EmbeddingProbeRequest,
    EmbeddingProfileCreate,
    EmbeddingProfileRead,
    EmbeddingProfileSnapshotBody,
    EmbeddingProfileUpdate,
    EmbeddingTestResult,
    JobLaneBusyBody,
    ModelCreate,
    ModelRead,
    ModelTestResult,
    ModelUpdate,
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
    SettingsRead,
    SettingsThemeRead,
    SettingsThemeUpdate,
    SettingsUpdate,
    SettingsValidationBody,
    TaskEffectiveRead,
)
from app.capabilities.settings.service import SettingsService
from app.kernel.auth import SetupRequiredError, current_user_id
from app.kernel.configuration import fakes_allowed
from app.kernel.contracts.models import User
from app.kernel.db.session import get_session
from app.kernel.embeddings.download import DownloadRefusedError
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.provision import (
    EmbeddingEntryRefusedError,
    EmbeddingLicenseMissingError,
    EmbeddingModelNotReadyError,
    EmbeddingProbeFailedError,
    EmbeddingProvisionRefusedError,
    probe_catalog_entry,
)
from app.kernel.errors import ErrorCode, coded, coded_detail
from app.kernel.jobs import JobLaneBusyError
from app.kernel.llm.contract import ModelDiscoveryError
from app.kernel.llm.models import (
    DEFAULT_OUTPUT_PROFILE,
    LLMProvider,
    ProviderProfile,
)
from app.kernel.llm.provision import ProviderProvisionRefusedError, probe_provider
from app.kernel.secrets import KeyUnavailableError, NoKeyStoreError

router = APIRouter(prefix="/api/settings", tags=["settings"])

logger = getLogger("narrare")

SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[UUID, Depends(current_user_id)]


def _service(session: SessionDep, user_id: UserDep) -> SettingsService:
    return SettingsService(session, user_id)


ServiceDep = Annotated[SettingsService, Depends(_service)]


def _models(session: SessionDep, user_id: UserDep) -> ModelService:
    return ModelService(session, user_id)


ModelServiceDep = Annotated[ModelService, Depends(_models)]


def _providers(session: SessionDep, user_id: UserDep) -> ProviderService:
    return ProviderService(session, user_id)


ProviderServiceDep = Annotated[ProviderService, Depends(_providers)]


def _catalog(session: SessionDep, user_id: UserDep) -> CatalogService:
    return CatalogService(session, user_id)


CatalogServiceDep = Annotated[CatalogService, Depends(_catalog)]


def _embedding(session: SessionDep, user_id: UserDep) -> EmbeddingService:
    return EmbeddingService(session, user_id)


EmbeddingServiceDep = Annotated[EmbeddingService, Depends(_embedding)]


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


def _provider_masked(provider: LLMProvider) -> ProviderRead:
    """The provider row as every read shows it: the mask, never the key."""
    return ProviderRead(
        id=provider.id,
        name=provider.name,
        kind=provider.kind,
        base_url=provider.base_url,
        models_url=provider.models_url,
        vendor=provider.vendor,
        api_key_mask=f"sk-…{provider.api_key_hint}" if provider.api_key_hint else None,
    )


def _settings(user: User | None) -> SettingsRead:
    """The settings row as every read shows it; an uninstalled instance has
    no answers, and a read creates nothing (D14)."""
    if user is None:
        return SettingsRead(
            locale=None,
            theme=None,
            author_name=None,
            daily_goal_words=None,
            update_check_interval_days=None,
            email=None,
            author_typology=None,
            dramatic_form=None,
            ai_role=None,
            canon_strictness=None,
            ai_disabled=None,
        )
    return SettingsRead(
        locale=user.locale,
        theme=user.theme,
        author_name=user.author_name,
        daily_goal_words=user.daily_goal_words,
        update_check_interval_days=user.update_check_interval_days,
        email=user.email,
        author_typology=user.author_typology,
        dramatic_form=user.dramatic_form,
        ai_role=user.ai_role,
        canon_strictness=user.canon_strictness,
        ai_disabled=user.ai_disabled,
    )


def _refusal(error: ProfileRefusedError | ProviderProvisionRefusedError) -> HTTPException:
    """The gate's refusal as a 422 naming each missing or refused field.

    An assignment's output choice is the one refusal a surface must explain:
    the coded detail carries the field and the known ceiling the choice
    missed, so the task editor can name the number and the choices that fit.
    Every other refusal keeps the field-list shape the forms mark."""
    if isinstance(error, OutputProfileRefusedError):
        return HTTPException(
            status_code=422,
            detail=coded_detail(
                ErrorCode.OUTPUT_PROFILE,
                str(error),
                field="output_profile",
                limit=error.limit,
            ),
        )
    return HTTPException(
        status_code=422,
        detail=[
            {
                "loc": ["body", field],
                "msg": (
                    error.message_for(field)
                    if isinstance(error, ProviderProvisionRefusedError)
                    else str(error)
                ),
                "type": (
                    error.type_for(field)
                    if isinstance(error, ProviderProvisionRefusedError)
                    else "value_error"
                ),
            }
            for field in error.fields
        ],
    )


def _profile_errors(error: Exception) -> HTTPException:
    """The service vocabulary's mapping, shared by every model route."""
    if isinstance(error, ProfileNotFoundError):
        return HTTPException(status_code=404, detail="profile not found")
    if isinstance(error, ProfileRefusedError):
        return _refusal(error)
    if isinstance(error, DefaultProfileError | DefaultProfileRaceError):
        return HTTPException(
            status_code=409, detail=coded_detail(ErrorCode.DEFAULT_PROFILE, str(error))
        )
    return HTTPException(status_code=500, detail=str(error))


def _provider_errors(error: Exception) -> HTTPException:
    """The provider service vocabulary's mapping, shared by every provider route."""
    if isinstance(error, ProviderNotFoundError):
        return HTTPException(status_code=404, detail="provider not found")
    if isinstance(error, ProviderProvisionRefusedError):
        return _refusal(error)
    if isinstance(error, ProviderHasModelsError):
        return HTTPException(
            status_code=409,
            detail=coded_detail(
                ErrorCode.PROVIDER_HAS_MODELS, str(error), models=list(error.models)
            ),
        )
    if isinstance(error, NoEndpointError):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(error, NoKeyStoreError):
        return HTTPException(status_code=503, detail=str(error))
    return HTTPException(status_code=500, detail=str(error))


def _embedding_masked(profile: EmbeddingProfile, embedded_documents: int) -> EmbeddingProfileRead:
    """The profile as every read shows it: the snapshot, no key anywhere —
    ``has_key`` and the four-character hint are all a read carries."""
    return EmbeddingProfileRead(
        id=profile.id,
        name=profile.name,
        kind=profile.kind,
        base_url=profile.base_url,
        model=profile.model,
        model_revision=profile.model_revision,
        dimensions=profile.dimensions,
        normalisation=profile.normalisation,
        language_range=profile.language_range,
        batch_size=profile.batch_size,
        is_active=profile.is_active,
        license_accepted_at=profile.license_accepted_at,
        last_checked_at=profile.last_checked_at,
        last_check_ok=profile.last_check_ok,
        embedded_documents=embedded_documents,
        has_key=bool(profile.api_key) or profile.api_key_hint is not None,
        api_key_hint=profile.api_key_hint,
    )


def _embedding_refusal(error: EmbeddingProvisionRefusedError) -> HTTPException:
    """The gate's refusal as a 422 naming each missing or refused field, the
    provider field-list's shape — the cleartext rule keeps its machine
    readable type, so no client needs a new schema."""
    return HTTPException(
        status_code=422,
        detail=[
            {
                "loc": ["body", field],
                "msg": error.message_for(field),
                "type": error.type_for(field),
            }
            for field in error.fields
        ],
    )


def _embedding_errors(error: Exception) -> HTTPException:
    """The embedding service vocabulary's mapping, shared by every profile route.

    The snapshot's refusal is the one single-field shape: the 422 names the
    hashed column alone. The guards' 409s carry their facts beside the
    sentence — the document count, the entry's state and its missing files —
    so a face names numbers, not a printed string it would have to parse.
    """
    if isinstance(error, EmbeddingProfileNotFoundError):
        return HTTPException(status_code=404, detail="profile not found")
    if isinstance(error, EmbeddingEntryRefusedError):
        if error.reason == "unknown":
            return HTTPException(status_code=404, detail=error.message)
        return HTTPException(status_code=422, detail=error.message)
    if isinstance(error, EmbeddingProvisionRefusedError):
        return _embedding_refusal(error)
    if isinstance(error, EmbeddingSnapshotRefusedError):
        return HTTPException(status_code=422, detail={"detail": str(error), "field": error.field})
    if isinstance(error, EmbeddingProfileInUseError):
        return HTTPException(status_code=409, detail={"detail": str(error), "count": error.count})
    if isinstance(error, EmbeddingProfileActiveError):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(error, EmbeddingModelNotReadyError):
        return HTTPException(
            status_code=409,
            detail={
                "detail": str(error),
                "state": error.state,
                "problems": list(error.problems),
            },
        )
    if isinstance(error, EmbeddingLicenseMissingError):
        return HTTPException(
            status_code=422,
            detail={"detail": str(error), "license_id": error.license_id},
        )
    if isinstance(error, EmbeddingProbeFailedError):
        return HTTPException(status_code=422, detail=str(error))
    if isinstance(error, NoKeyStoreError):
        return HTTPException(status_code=503, detail=str(error))
    return HTTPException(status_code=500, detail=str(error))


@router.get(
    "",
    response_model=SettingsRead,
    responses={500: {"description": "A server fault answers 500, with no body the client reads"}},
)
async def get_settings(service: ServiceDep) -> SettingsRead:
    return _settings(await service.read())


@router.patch(
    "",
    response_model=SettingsRead,
    responses={409: {"model": SettingsErrorRead, "description": "Setup required"}},
)
async def update_settings(payload: SettingsUpdate, service: ServiceDep) -> SettingsRead:
    """The preference row's write in one transaction. Every field is partial:
    an absent field keeps the stored answer, a carried ``null`` clears it —
    the locale's null hands the choice back to the browser, so a flag-only
    body (the AI switch) never carries another tab's language answer. The
    author name, the daily goal and the atelier's four wizard defaults follow
    the same rule. The AI switch is partial without the null: a carried
    boolean sets it, an absent field keeps it, and a carried ``null`` is the
    schema's refusal — a switch has no third state. A body naming no field is
    refused: ``{}`` is a client bug, never a silent no-op."""
    try:
        user = await service.write(payload)
    except SetupRequiredError:
        raise HTTPException(status_code=409, detail="setup required") from None
    return _settings(user)


@router.patch(
    "/theme",
    response_model=SettingsThemeRead,
    responses={409: {"model": SettingsErrorRead, "description": "Setup required"}},
)
async def update_theme(payload: SettingsThemeUpdate, service: ServiceDep) -> SettingsThemeRead:
    try:
        theme = await service.write_theme(payload.theme)
    except SetupRequiredError:
        raise HTTPException(status_code=409, detail="setup required") from None
    return SettingsThemeRead(theme=theme)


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
    try:
        profile, provider = await service.create(payload)
    except (ProfileRefusedError, DefaultProfileRaceError) as error:
        raise _profile_errors(error) from None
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
    try:
        profile, provider = await service.update(model_id, payload)
    except (ProfileNotFoundError, ProfileRefusedError, DefaultProfileRaceError) as error:
        raise _profile_errors(error) from None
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
    try:
        await service.delete(model_id)
    except (ProfileNotFoundError, DefaultProfileError) as error:
        raise _profile_errors(error) from None


@router.post(
    "/models/{model_id}/test",
    response_model=ModelTestResult,
    responses={404: {"model": SettingsErrorRead, "description": "Profile not found"}},
)
async def test_model(model_id: UUID, service: ModelServiceDep) -> ModelTestResult:
    """One cheap completion through the model's provider, audited as settings.test."""
    try:
        result = await service.test(model_id)
    except ProfileNotFoundError:
        raise HTTPException(status_code=404, detail="profile not found") from None
    return ModelTestResult(ok=result.ok, error=result.error, latency_ms=result.latency_ms)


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
    """Store one provider endpoint; the full key returns once."""
    try:
        provider, api_key = await service.create(payload)
    except ProviderProvisionRefusedError as error:
        raise _refusal(error) from None
    except NoKeyStoreError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    return ProviderCreated(**_provider_masked(provider).model_dump(), api_key=api_key)


@router.post(
    "/providers/probe",
    response_model=ProviderProbeResult,
    responses={500: {"description": "A server fault answers 500, with no body the client reads"}},
)
async def probe_provider_endpoint(
    payload: ProviderProbeRequest, user_id: UserDep
) -> ProviderProbeResult:
    """One short completion against the endpoint the form names, by value.

    The wizard's "Verbindung prüfen": stores nothing — no row, no audit row,
    no keyring write — so the step can test before anything is saved. The
    user dependency rides every settings route; storing nothing removes the
    session from this one, not the user. The gate's refusals keep the
    create's 422 field detail; a carried key with no place to be stored is
    the probe problem naming the remedy (the 503 stays provisioning's race
    guard); the probe's own failure is the 200 that carries it, because the
    probe ran.
    """
    try:
        outcome = await probe_provider(
            kind=payload.kind,
            base_url=payload.base_url,
            api_key=payload.api_key,
            model=payload.model,
        )
    except ProviderProvisionRefusedError as error:
        raise _refusal(error) from None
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
    try:
        provider = await service.update(provider_id, payload)
    except (ProviderNotFoundError, ProviderProvisionRefusedError, NoKeyStoreError) as error:
        raise _provider_errors(error) from None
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
    try:
        await service.delete(provider_id)
    except (ProviderNotFoundError, ProviderHasModelsError, NoKeyStoreError) as error:
        raise _provider_errors(error) from None
    except IntegrityError:
        # The FK's RESTRICT is the guard's atomic backstop: a model pointer
        # the guard could not see refused the delete at the database. The
        # answer is the same 409 the guard gives — no cascade ever drops a
        # task's model behind a 204.
        raise HTTPException(
            status_code=409,
            detail=coded_detail(
                ErrorCode.PROVIDER_HAS_MODELS,
                "the provider still has models pointed at it",
            ),
        ) from None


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
            "description": "The endpoint did not answer, or its key is gone",
        },
    },
)
async def list_provider_models(provider_id: UUID, service: ProviderServiceDep) -> list[str]:
    """Model discovery against the provider's endpoint."""
    try:
        return await service.discover(provider_id)
    except ProviderNotFoundError:
        raise HTTPException(status_code=404, detail="provider not found") from None
    except NoEndpointError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except KeyUnavailableError as error:
        raise HTTPException(status_code=502, detail=str(error)) from None
    except ModelDiscoveryError:
        logger.exception("model discovery failed for provider %s", provider_id)
        raise HTTPException(status_code=502, detail="model discovery failed") from None
    except Exception:
        logger.exception("model discovery failed for provider %s", provider_id)
        raise HTTPException(status_code=502, detail="model discovery failed") from None


@router.get("/assignments", response_model=list[AssignmentRead])
async def list_assignments(service: ModelServiceDep) -> list[AssignmentRead]:
    """Every task assignment of the user's, ordered by task key."""
    return [
        AssignmentRead(
            task_key=assignment.task_key,
            profile_id=assignment.profile_id,
            output_profile=assignment.output_profile,
            output_profile_custom=assignment.output_profile_custom,
        )
        for assignment in await service.assignments()
    ]


@router.put(
    "/assignments/{task_key}",
    response_model=AssignmentRead,
    responses={
        404: {"model": SettingsErrorRead, "description": "Profile not found"},
        422: {
            "model": AssignmentRefusalsRead,
            "description": (
                "A refused field list, or the coded output-profile conflict"
                " naming the model's known limit"
            ),
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def put_assignment(
    task_key: Annotated[str, Path(min_length=1)],
    payload: AssignmentUpdate,
    service: ModelServiceDep,
) -> AssignmentRead:
    """Point the task at a model, or clear it with ``profile_id: null``.

    Any non-empty task key is accepted — unknown keys are forward-compatible.
    The output profile rides the save; a body that omits it states
    ``balanced`` (the profile column has no two-state semantics, W8).
    """
    try:
        assignment = await service.assign(task_key, payload.profile_id, payload.output_choice())
    except (ProfileNotFoundError, ProfileRefusedError) as error:
        raise _profile_errors(error) from None
    return AssignmentRead(
        task_key=task_key,
        profile_id=assignment.profile_id if assignment else None,
        # A cleared assignment stores nothing: the default profile answers.
        output_profile=assignment.output_profile if assignment else DEFAULT_OUTPUT_PROFILE,
        output_profile_custom=assignment.output_profile_custom if assignment else None,
    )


@router.get(
    "/tasks",
    response_model=list[TaskEffectiveRead],
    responses={
        502: {
            "model": SettingsErrorRead,
            "description": "A provider key its tier cannot produce fails the read by name",
        }
    },
)
async def list_tasks(service: ModelServiceDep) -> list[TaskEffectiveRead]:
    """The effective provider per known task key, for the page's task list.

    Reads only: each row is the resolution cascade's answer, never a write
    and never an audit row. A provider whose key its tier can no longer
    produce fails the read by name — 502, as discovery maps the same class —
    so a lost key is never a bare 500.
    """
    try:
        rows = await service.tasks()
    except KeyUnavailableError as error:
        raise HTTPException(status_code=502, detail=str(error)) from None
    return [
        TaskEffectiveRead(
            task_key=row.task_key,
            profile_id=row.profile_id,
            profile_name=row.profile_name,
            kind=row.kind,
            assignable=row.assignable,
            output_profile=row.output_profile,
            resolved_output_tokens=row.resolved_output_tokens,
        )
        for row in rows
    ]


@router.get(
    "/driver",
    response_model=DriverRead,
    responses={
        502: {
            "model": SettingsErrorRead,
            "description": "A provider key its tier cannot produce fails the read by name",
        }
    },
)
async def get_driver(service: ModelServiceDep) -> DriverRead:
    """The instance's driver kind as one word, and whether fakes are allowed:
    ``unconfigured`` while nothing serves, ``fake`` while every serving tier
    is the fake adapter, ``disabled`` while the user's own AI switch stands,
    else ``configured``.

    The offline card's one-word truth, the tasks read's own resolution
    reduced — so its failure is the tasks read's failure: a provider whose
    key its tier can no longer produce fails the read by name (502, the
    same mapping as the tasks read), and the card claims nothing. The
    switch's own answer rides beside the word.
    """
    try:
        kind = await service.driver()
    except KeyUnavailableError as error:
        raise HTTPException(status_code=502, detail=str(error)) from None
    return DriverRead(kind=kind, fakeAllowed=fakes_allowed())


@router.get(
    "/embedding-catalog",
    response_model=list[CatalogEntryRead],
    responses={500: {"description": "A damaged catalog or unreadable manifest surfaces as a 500"}},
)
async def list_embedding_catalog(service: CatalogServiceDep) -> list[CatalogEntryRead]:
    """The shipped embedding models, in catalog order, each with its state on
    this instance's disk.

    Reads only: the catalog file and the model directory answer, no user row
    is read and nothing is written (D14). A damaged catalog or a manifest
    that cannot be read surfaces as a 500, the same loud failure every other
    catalog reader owes.
    """
    states = await service.list_entries()
    return [
        CatalogEntryRead(
            id=state.entry.id,
            dimensions=state.entry.dimensions,
            bytes=state.entry.bytes,
            languages=list(state.entry.languages),
            license_id=state.entry.license_id,
            license_requires_acceptance=state.entry.license_requires_acceptance,
            batch_size=state.entry.batch_size,
            state=state.state,
            downloaded_bytes=state.downloaded_bytes,
            label_key=state.entry.label_key,
            languages_key=state.entry.languages_key,
            variant=state.entry.variant,
            license_key=state.entry.license_key,
            license_url=state.entry.license_url,
            min_ram_mb=state.entry.min_ram_mb,
            min_disk_mb=state.entry.min_disk_mb,
            license_accepted_at=state.license_accepted_at,
        )
        for state in states
    ]


@router.post(
    "/embedding-catalog/{entry_id}/download",
    response_model=DownloadAccepted,
    status_code=202,
    responses={
        404: {"model": SettingsErrorRead, "description": "The catalog carries no such entry"},
        409: {
            "model": JobLaneBusyBody,
            "description": "A download of the same entry already holds the lane",
        },
        422: {
            "model": SettingsValidationBody | SettingsErrorRead,
            "description": "A framework field list, or an unaccepted licence or unpinned entry",
        },
    },
)
async def download_embedding_model(
    entry_id: Annotated[str, Path(min_length=1)],
    payload: DownloadRequest,
    service: CatalogServiceDep,
) -> DownloadAccepted:
    """Enqueue the download of one catalog entry and answer 202 with its job.

    The request only enqueues (D14): the download runs in the job lane, its
    progress on the job the UI polls. The service's refusals map without a
    new wire code: an unknown entry is the 404, an unaccepted licence and an
    unpinned entry are 422s carrying the refusal's own sentence, and a lane
    already held by an active download of the same entry is the coded 409
    naming that job.
    """
    try:
        job = await service.enqueue_download(entry_id, payload.accept_license)
    except DownloadRefusedError as refusal:
        if refusal.reason == "unknown":
            raise HTTPException(status_code=404, detail=str(refusal)) from None
        raise HTTPException(status_code=422, detail=str(refusal)) from None
    except JobLaneBusyError as busy:
        raise HTTPException(
            status_code=409,
            detail=coded(ErrorCode.JOB_LANE_BUSY, job_id=str(busy.job.id)),
        ) from None
    return DownloadAccepted(job_id=job.id)


@router.get("/embedding-profiles", response_model=list[EmbeddingProfileRead])
async def list_embedding_profiles(service: EmbeddingServiceDep) -> list[EmbeddingProfileRead]:
    """The user's embedding profiles, the active row first, each with its
    document count, its licence record and its last-check stamp.

    Reads only: the grouped count and the rows answer, nothing is written
    (D14). The stamp pair answers null together until a first check ran —
    ``PATCH is_active`` never writes it, because it probes nothing.
    """
    return [_embedding_masked(profile, count) for profile, count in await service.list()]


@router.post(
    "/embedding-profiles",
    response_model=EmbeddingProfileRead,
    status_code=201,
    responses={
        503: {
            "model": SettingsErrorRead,
            "description": "The key store cannot take or produce a key",
        }
    },
)
async def create_embedding_profile(
    payload: EmbeddingProfileCreate, service: EmbeddingServiceDep
) -> EmbeddingProfileRead:
    """Store one endpoint profile; the key returns never.

    An endpoint profile only — an ``onnx`` profile is born by activating a
    catalog entry, so the create's kind vocabulary is the one endpoint name.
    The gate's refusals are 422s naming their fields, a key store that
    cannot take a key is the 503, and the mask is all any read carries.
    """
    try:
        profile = await service.create(payload)
    except (EmbeddingProvisionRefusedError, NoKeyStoreError) as error:
        raise _embedding_errors(error) from None
    return _embedding_masked(profile, 0)


@router.post(
    "/embedding-profiles/probe",
    response_model=EmbeddingTestResult,
    responses={
        404: {"model": SettingsErrorRead, "description": "The catalog carries no such entry"},
        409: {
            "model": EmbeddingNotReadyBody,
            "description": "The entry is not ready — its state and missing files",
        },
        422: {
            "model": SettingsValidationBody | EmbeddingProbeRefusalBody | EmbeddingProbeLicenseBody,
            "description": "Refused by name — field list, catalogue sentence, or licence facts.",
        },
    },
)
async def probe_embedding_endpoint(
    payload: EmbeddingProbeRequest, service: EmbeddingServiceDep
) -> EmbeddingTestResult:
    """One short probe by value: the form's endpoint, or a catalogue entry.

    The endpoint branch is the create form's fields — the gate's refusals
    are the create's 422s, the probe's own failure is the 200 that carries
    it, because the probe ran. A catalogue body runs the activation's own
    check (:func:`app.kernel.embeddings.provision.probe_catalog_entry`):
    the refusals keep the activation's status codes and detail shapes, then
    the model loads and embeds one short text — the answer carries the
    entry's dimension and the latency, and nothing is stored. The wizard's
    green embedding face is this door (spec §5.4, Frage 4, 2026-12-07,
    recommendation a).
    """
    if isinstance(payload, EmbeddingCatalogProbeRequest):
        started = monotonic()
        try:
            entry = await probe_catalog_entry(payload.catalog_id)
        except (
            EmbeddingEntryRefusedError,
            EmbeddingLicenseMissingError,
            EmbeddingModelNotReadyError,
            EmbeddingProbeFailedError,
        ) as error:
            raise _embedding_errors(error) from None
        return EmbeddingTestResult(
            ok=True,
            dimension=entry.dimensions,
            latency_ms=round((monotonic() - started) * 1000),
            error=None,
        )
    try:
        outcome = await service.probe(payload)
    except EmbeddingProvisionRefusedError as error:
        raise _embedding_refusal(error) from None
    return EmbeddingTestResult(
        ok=outcome.ok,
        dimension=outcome.dimension,
        latency_ms=outcome.latency_ms,
        error=outcome.error,
    )


@router.patch(
    "/embedding-profiles/{profile_id}",
    response_model=EmbeddingProfileRead,
    responses={
        404: {"model": SettingsErrorRead, "description": "Profile not found"},
        409: {
            "model": EmbeddingDeleteGuardBody,
            "description": "Documents still embed with this profile",
        },
        422: {
            "model": SettingsValidationBody | EmbeddingProfileSnapshotBody,
            "description": "A framework field list or a refused snapshot column",
        },
        503: {
            "model": SettingsErrorRead,
            "description": "The key store cannot take or produce a key",
        },
    },
)
async def update_embedding_profile(
    profile_id: UUID, payload: EmbeddingProfileUpdate, service: EmbeddingServiceDep
) -> EmbeddingProfileRead:
    """Apply the patch; an empty ``api_key`` keeps the stored one.

    A hashed column in the body is the snapshot's 422, naming that field.
    ``is_active: true`` flips old-false before new-true in one transaction
    and probes nothing — the stamp stays whatever the last test wrote;
    ``false`` is refused with the document count while documents embed with
    the profile, else the environment generation serves again.
    """
    try:
        profile, embedded = await service.update(profile_id, payload)
    except (
        EmbeddingProfileNotFoundError,
        EmbeddingProvisionRefusedError,
        EmbeddingSnapshotRefusedError,
        EmbeddingProfileInUseError,
        NoKeyStoreError,
    ) as error:
        raise _embedding_errors(error) from None
    return _embedding_masked(profile, embedded)


@router.delete(
    "/embedding-profiles/{profile_id}",
    status_code=204,
    responses={
        404: {"model": SettingsErrorRead, "description": "Profile not found"},
        409: {
            "model": SettingsErrorRead | EmbeddingDeleteGuardBody | EmbeddingDeleteBackstopBody,
            "description": "The active guard's sentence, or a guard's facts",
        },
        503: {
            "model": SettingsErrorRead,
            "description": "The key store cannot take or produce a key",
        },
    },
)
async def delete_embedding_profile(profile_id: UUID, service: EmbeddingServiceDep) -> None:
    """Delete a profile that is not active and that no document embeds with.

    Each guard is the coded 409 naming its fact: the count, or the active
    state. Behind the guards the FK's RESTRICT is the atomic backstop — a
    document pointer the guard could not see refuses the delete at the
    database, and the answer is the same 409. Nothing cascades away
    silently.
    """
    try:
        await service.delete(profile_id)
    except (
        EmbeddingProfileNotFoundError,
        EmbeddingProfileActiveError,
        EmbeddingProfileInUseError,
        NoKeyStoreError,
    ) as error:
        raise _embedding_errors(error) from None
    except IntegrityError:
        # The FK's RESTRICT is the guard's atomic backstop: a document
        # pointer the count could not see refused the delete at the
        # database. The answer is the same 409 the guard gives — no
        # generation is ever deleted behind a 204.
        raise HTTPException(
            status_code=409,
            detail={
                "detail": "the profile still embeds documents (the database refused the delete)"
            },
        ) from None


@router.post(
    "/embedding-profiles/{profile_id}/test",
    response_model=EmbeddingTestResult,
    responses={404: {"model": SettingsErrorRead, "description": "Profile not found"}},
)
async def test_embedding_profile(
    profile_id: UUID, service: EmbeddingServiceDep
) -> EmbeddingTestResult:
    """One short probe through the profile's configuration, stamped.

    The outcome is data, not a status: a dead endpoint, a refused key or a
    missing model file is the 200 that carries it. The stamp always rides
    the answer's transaction — a failure overwrites an older success (A6),
    because the stamp is one check's truth, not a health claim.
    """
    try:
        outcome = await service.test(profile_id)
    except EmbeddingProfileNotFoundError as error:
        raise _embedding_errors(error) from None
    return EmbeddingTestResult(
        ok=outcome.ok,
        dimension=outcome.dimension,
        latency_ms=outcome.latency_ms,
        error=outcome.error,
    )


@router.post(
    "/embedding-catalog/{entry_id}/activate",
    response_model=EmbeddingActivationResult,
    responses={
        404: {"model": SettingsErrorRead, "description": "The catalog carries no such entry"},
        409: {
            "model": EmbeddingNotReadyBody,
            "description": "The entry is not ready — its state and missing files",
        },
        422: {
            "model": SettingsValidationBody | EmbeddingProbeRefusalBody | EmbeddingProbeLicenseBody,
            "description": "Refused by name — field list, catalogue sentence, or licence facts.",
        },
    },
)
async def activate_embedding_entry(
    entry_id: Annotated[str, Path(min_length=1)],
    payload: EmbeddingActivationRequest,
    service: EmbeddingServiceDep,
) -> EmbeddingActivationResult:
    """The card's one-click activation: create-or-reuse, probe, flip.

    The refusals run in A3's order before anything loads — the unknown
    entry is the 404, an unpinned entry names ``NARRE_EMBEDDING_CATALOG``,
    an unaccepted licence names the licence, a state that is not ``ready``
    names the state and every missing file — and a failed probe is the 422
    carrying the provider's own sentence, with the previous profile left
    active and unstamped. On success one transaction stamps the passed
    check, copies the manifest's licence record and flips the active row.
    The call never starts a job: ``stale_documents`` is the answer, the
    re-embed is the user's next click (A5).
    """
    try:
        result = await service.activate_entry(entry_id, payload.name)
    except (
        EmbeddingEntryRefusedError,
        EmbeddingLicenseMissingError,
        EmbeddingModelNotReadyError,
        EmbeddingProbeFailedError,
    ) as error:
        raise _embedding_errors(error) from None
    return EmbeddingActivationResult(
        profile=_embedding_masked(result.profile, result.embedded_documents),
        stale_documents=result.stale_documents,
    )
