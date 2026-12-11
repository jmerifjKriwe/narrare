"""HTTP surface for first run. Parses, delegates, returns."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.setup.download import InstallationDownloadService
from app.capabilities.setup.schemas import (
    DownloadAccepted,
    DownloadAsk,
    DownloadJobRead,
    SetupErrorRead,
    SetupJobLaneBusyBody,
    SetupLicenseBody,
    SetupNotReadyRead,
    SetupRequest,
    SetupResult,
    SetupStatus,
    SetupValidationBody,
)
from app.capabilities.setup.service import AlreadySetUpError, ConnectionRefusedError, SetupService
from app.kernel.db.session import get_session
from app.kernel.embeddings.download import DownloadRefusedError
from app.kernel.embeddings.provision import (
    EmbeddingEntryRefusedError,
    EmbeddingLicenseMissingError,
    EmbeddingModelNotReadyError,
    EmbeddingProbeFailedError,
    EmbeddingProvisionRefusedError,
)
from app.kernel.errors import ErrorCode, coded
from app.kernel.jobs import JobLaneBusyError
from app.kernel.llm.provision import ProviderProvisionRefusedError
from app.kernel.secrets import NoKeyStoreError

router = APIRouter(prefix="/api/setup", tags=["setup"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]


def _service(session: SessionDep) -> SetupService:
    return SetupService(session)


ServiceDep = Annotated[SetupService, Depends(_service)]


def _download(session: SessionDep) -> InstallationDownloadService:
    return InstallationDownloadService(session)


DownloadDep = Annotated[InstallationDownloadService, Depends(_download)]


@router.get(
    "/status",
    response_model=SetupStatus,
    responses={500: {"description": "A server fault answers 500, with no body the client reads"}},
)
async def status(service: ServiceDep) -> SetupStatus:
    return SetupStatus(complete=await service.is_complete())


@router.post(
    "",
    response_model=SetupResult,
    status_code=201,
    responses={
        404: {
            "model": SetupErrorRead,
            "description": "The connection's catalogue entry is unknown",
        },
        409: {
            "model": SetupErrorRead | SetupNotReadyRead,
            "description": "Setup already complete — or the connection's entry is not ready.",
        },
        422: {
            "model": SetupValidationBody | SetupErrorRead | SetupLicenseBody,
            "description": "Refused by name — field list, refusal sentence, or licence facts.",
        },
        503: {"model": SetupErrorRead, "description": "The key store cannot take a key"},
    },
)
async def complete(payload: SetupRequest, service: ServiceDep) -> SetupResult:
    try:
        return await service.complete(
            payload.novel_title,
            payload.demo,
            genre=payload.genre,
            target_words=payload.target_words,
            author_typology=payload.author_typology,
            dramatic_form=payload.dramatic_form,
            ai_role=payload.ai_role,
            canon_strictness=payload.canon_strictness,
            connection=payload.connection,
            ai_disabled=payload.ai_disabled,
        )
    except AlreadySetUpError:
        raise HTTPException(status_code=409, detail="setup already complete") from None
    except NoKeyStoreError as error:
        # Call 14: the race guard the probe cannot replace — the store may
        # vanish between the wizard's green probe and this commit. The 503
        # names the remedy, the same shape the settings create answers.
        raise HTTPException(status_code=503, detail=str(error)) from None
    except (ProviderProvisionRefusedError, EmbeddingProvisionRefusedError) as error:
        raise HTTPException(
            status_code=422,
            detail=[
                {
                    "loc": ["body", field],
                    "msg": error.message_for(field),
                    "type": error.type_for(field),
                }
                for field in error.fields
            ],
        ) from None
    except EmbeddingEntryRefusedError as error:
        if error.reason == "unknown":
            raise HTTPException(status_code=404, detail=error.message) from None
        raise HTTPException(status_code=422, detail=error.message) from None
    except EmbeddingLicenseMissingError as error:
        raise HTTPException(
            status_code=422,
            detail={"detail": str(error), "license_id": error.license_id},
        ) from None
    except EmbeddingModelNotReadyError as error:
        raise HTTPException(
            status_code=409,
            detail={
                "detail": str(error),
                "state": error.state,
                "problems": list(error.problems),
            },
        ) from None
    except EmbeddingProbeFailedError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    except ConnectionRefusedError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.post(
    "/embeddings/{entry_id}/download",
    response_model=DownloadAccepted,
    status_code=202,
    responses={
        404: {"model": SetupErrorRead, "description": "The catalogue carries no such entry"},
        409: {
            "model": SetupErrorRead | SetupJobLaneBusyBody,
            "description": "Setup already complete — or a download already holds the lane",
        },
        422: {
            "model": SetupValidationBody | SetupErrorRead,
            "description": "Refused by name — field list, or the refusal's sentence.",
        },
    },
)
async def download_embedding_model(
    entry_id: Annotated[str, Path(min_length=1)],
    payload: DownloadAsk,
    download: DownloadDep,
) -> DownloadAccepted:
    """Enqueue the wizard's installation download and answer 202 with its job.

    The request only enqueues (D14): the download runs in the job lane, its
    progress on the job the wizard polls. The refusals are the catalog
    download's own — unknown 404, licence and unpinned 422, a busy lane the
    coded 409 naming the holder — and the closed door stands before them:
    once a user row exists, setup already ran, and the settings surface's
    download is the door (409 ``setup already complete``, the same answer
    the setup call gives).
    """
    try:
        job = await download.enqueue(entry_id, payload.accept_license)
    except AlreadySetUpError:
        raise HTTPException(status_code=409, detail="setup already complete") from None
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


@router.get(
    "/embeddings/downloads/{job_id}",
    response_model=DownloadJobRead,
    responses={
        404: {"model": SetupErrorRead, "description": "Job not found"},
        409: {"model": SetupErrorRead, "description": "Setup already complete"},
    },
)
async def read_installation_download(job_id: UUID, download: DownloadDep) -> DownloadJobRead:
    """The installation job's state, for the wizard's progress poll.

    Only an ownerless download answers: a user's own job is the generic
    jobs read's business and any other id is the scoped 404. The closed
    door stands before the look — after setup the wizard no longer polls
    here, and the answer is the same 409 the enqueue gives.
    """
    try:
        job = await download.read(job_id)
    except AlreadySetUpError:
        raise HTTPException(status_code=409, detail="setup already complete") from None
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return DownloadJobRead(
        id=job.id,
        kind=job.kind,
        status=job.status,
        progress=job.progress,
        error=job.error,
        result=job.result,
    )
