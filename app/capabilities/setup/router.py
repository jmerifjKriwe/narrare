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
    SetupRequest,
    SetupResult,
    SetupStatus,
)
from app.capabilities.setup.service import AlreadySetUpError, SetupService
from app.kernel.db.session import get_session
from app.kernel.embeddings.download import DownloadRefusedError
from app.kernel.errors import ErrorCode, coded
from app.kernel.jobs import JobLaneBusyError

router = APIRouter(prefix="/api/setup", tags=["setup"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]


def _service(session: SessionDep) -> SetupService:
    return SetupService(session)


ServiceDep = Annotated[SetupService, Depends(_service)]


def _download(session: SessionDep) -> InstallationDownloadService:
    return InstallationDownloadService(session)


DownloadDep = Annotated[InstallationDownloadService, Depends(_download)]


@router.get("/status", response_model=SetupStatus)
async def status(service: ServiceDep) -> SetupStatus:
    return SetupStatus(complete=await service.is_complete())


@router.post("", response_model=SetupResult, status_code=201)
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
        )
    except AlreadySetUpError:
        raise HTTPException(status_code=409, detail="setup already complete") from None


@router.post(
    "/embeddings/{entry_id}/download",
    response_model=DownloadAccepted,
    status_code=202,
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
