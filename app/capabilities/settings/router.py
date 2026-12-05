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
"""

from logging import getLogger
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.settings.catalog_service import CatalogService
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
    ProviderRefusedError,
    ProviderService,
)
from app.capabilities.settings.schemas import (
    AssignmentRead,
    AssignmentRefusalsRead,
    AssignmentUpdate,
    CatalogEntryRead,
    DownloadAccepted,
    DownloadRequest,
    DriverRead,
    ModelCreate,
    ModelRead,
    ModelTestResult,
    ModelUpdate,
    PresetRead,
    ProviderCreate,
    ProviderCreated,
    ProviderRead,
    ProviderUpdate,
    SettingsRead,
    SettingsThemeRead,
    SettingsThemeUpdate,
    SettingsUpdate,
    TaskEffectiveRead,
)
from app.capabilities.settings.service import SettingsService
from app.kernel.auth import SetupRequiredError, current_user_id
from app.kernel.configuration import fakes_allowed
from app.kernel.contracts.models import User
from app.kernel.db.session import get_session
from app.kernel.embeddings.download import DownloadRefusedError
from app.kernel.errors import ErrorCode, coded, coded_detail
from app.kernel.jobs import JobLaneBusyError
from app.kernel.llm.models import (
    DEFAULT_OUTPUT_PROFILE,
    LLMProvider,
    ProviderProfile,
)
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
    )


def _refusal(error: ProfileRefusedError | ProviderRefusedError) -> HTTPException:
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
                    if isinstance(error, ProviderRefusedError)
                    else str(error)
                ),
                "type": (
                    error.type_for(field)
                    if isinstance(error, ProviderRefusedError)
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
    if isinstance(error, ProviderRefusedError):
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


@router.get("", response_model=SettingsRead)
async def get_settings(service: ServiceDep) -> SettingsRead:
    return _settings(await service.read())


@router.patch("", response_model=SettingsRead)
async def update_settings(payload: SettingsUpdate, service: ServiceDep) -> SettingsRead:
    """The preference row's write in one transaction: the locale is always
    carried (present-and-nullable — a ``null`` hands it back to the browser,
    an absent one is the schema's refusal); the author name, the daily goal
    and the atelier's four wizard defaults are partial — a carried ``null``
    clears, an absent field keeps."""
    try:
        user = await service.write(payload)
    except SetupRequiredError:
        raise HTTPException(status_code=409, detail="setup required") from None
    return _settings(user)


@router.patch("/theme", response_model=SettingsThemeRead)
async def update_theme(payload: SettingsThemeUpdate, service: ServiceDep) -> SettingsThemeRead:
    try:
        theme = await service.write_theme(payload.theme)
    except SetupRequiredError:
        raise HTTPException(status_code=409, detail="setup required") from None
    return SettingsThemeRead(theme=theme)


@router.get("/models", response_model=list[ModelRead])
async def list_models(service: ModelServiceDep) -> list[ModelRead]:
    """The user's models, the default first; every read names its provider."""
    pairs = await service.list()
    states = await service.states(pairs)
    return [_masked(profile, provider.name, states[profile.id]) for profile, provider in pairs]


@router.post("/models", response_model=ModelRead, status_code=201)
async def create_model(payload: ModelCreate, service: ModelServiceDep) -> ModelRead:
    """Store one model under one of the user's providers; the first is the default."""
    try:
        profile, provider = await service.create(payload)
    except (ProfileRefusedError, DefaultProfileRaceError) as error:
        raise _profile_errors(error) from None
    return _masked(profile, provider.name, await service.state(profile, provider))


@router.patch("/models/{model_id}", response_model=ModelRead)
async def update_model(model_id: UUID, payload: ModelUpdate, service: ModelServiceDep) -> ModelRead:
    """Apply the patch; the provider and the model string can both move."""
    try:
        profile, provider = await service.update(model_id, payload)
    except (ProfileNotFoundError, ProfileRefusedError, DefaultProfileRaceError) as error:
        raise _profile_errors(error) from None
    return _masked(profile, provider.name, await service.state(profile, provider))


@router.delete("/models/{model_id}", status_code=204)
async def delete_model(model_id: UUID, service: ModelServiceDep) -> None:
    """Delete a non-default model; its assignments cascade with it."""
    try:
        await service.delete(model_id)
    except (ProfileNotFoundError, DefaultProfileError) as error:
        raise _profile_errors(error) from None


@router.post("/models/{model_id}/test", response_model=ModelTestResult)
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


@router.get("/presets", response_model=list[PresetRead])
async def list_presets(service: ProviderServiceDep) -> list[PresetRead]:
    """The nine provider presets with their catalog model ids and the date.

    The create form's one read. No user rows sit behind it, so there is no
    per-user error vocabulary — the one way it can fail is a damaged
    snapshot: a bad manual refresh raises :class:`CatalogError` through the
    catalog join and surfaces as a 500, the same loud failure every other
    catalog reader owes.
    """
    return service.presets()


@router.post("/providers", response_model=ProviderCreated, status_code=201)
async def create_provider(payload: ProviderCreate, service: ProviderServiceDep) -> ProviderCreated:
    """Store one provider endpoint; the full key returns once."""
    try:
        provider, api_key = await service.create(payload)
    except ProviderRefusedError as error:
        raise _refusal(error) from None
    except NoKeyStoreError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    return ProviderCreated(**_provider_masked(provider).model_dump(), api_key=api_key)


@router.patch("/providers/{provider_id}", response_model=ProviderRead)
async def update_provider(
    provider_id: UUID, payload: ProviderUpdate, service: ProviderServiceDep
) -> ProviderRead:
    """Apply the patch; an empty ``api_key`` keeps the stored one."""
    try:
        provider = await service.update(provider_id, payload)
    except (ProviderNotFoundError, ProviderRefusedError, NoKeyStoreError) as error:
        raise _provider_errors(error) from None
    return _provider_masked(provider)


@router.delete("/providers/{provider_id}", status_code=204)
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


@router.get("/providers/{provider_id}/models", response_model=list[str])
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
        422: {
            "model": AssignmentRefusalsRead,
            "description": (
                "A refused field list, or the coded output-profile conflict"
                " naming the model's known limit"
            ),
        },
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


@router.get("/tasks", response_model=list[TaskEffectiveRead])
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


@router.get("/driver", response_model=DriverRead)
async def get_driver(service: ModelServiceDep) -> DriverRead:
    """The instance's driver kind as one word, and whether fakes are allowed:
    ``unconfigured`` while nothing serves, ``fake`` while every serving tier
    is the fake adapter, else ``configured``.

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


@router.get("/embedding-catalog", response_model=list[CatalogEntryRead])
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
        )
        for state in states
    ]


@router.post(
    "/embedding-catalog/{entry_id}/download",
    response_model=DownloadAccepted,
    status_code=202,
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
