"""Embedding routes, split out of router.py: catalog, download and
embedding-profile handlers delegating to their services. The facade in
router.py mounts them in the original order.
"""

from time import monotonic
from typing import Annotated
from uuid import UUID  # noqa: TC003

from fastapi import APIRouter, Path

from app.capabilities.settings.deps import (
    CatalogServiceDep,  # noqa: TC001
    EmbeddingServiceDep,  # noqa: TC001
)
from app.capabilities.settings.schemas import (
    CatalogEntryRead,
    DownloadAccepted,
    DownloadRequest,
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
    SettingsErrorRead,
    SettingsValidationBody,
)
from app.kernel.embeddings.models import EmbeddingProfile  # noqa: TC001
from app.kernel.embeddings.provision import probe_catalog_entry

router = APIRouter(prefix="/api/settings", tags=["settings"])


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
        # A hint shorter than four characters is the whole key: presence
        # rides on ``has_key``, the value itself never answers.
        api_key_hint=profile.api_key_hint
        if profile.api_key_hint and len(profile.api_key_hint) == 4
        else None,
    )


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
    job = await service.enqueue_download(entry_id, payload.accept_license)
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
    profile = await service.create(payload)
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
        entry = await probe_catalog_entry(payload.catalog_id)
        return EmbeddingTestResult(
            ok=True,
            dimension=entry.dimensions,
            latency_ms=round((monotonic() - started) * 1000),
            error=None,
        )
    outcome = await service.probe(payload)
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
            "model": SettingsErrorRead | EmbeddingDeleteGuardBody,
            "description": "Documents still embed with this profile, or an activation race lost",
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
    profile, embedded = await service.update(profile_id, payload)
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
    await service.delete(profile_id)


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
    outcome = await service.test(profile_id)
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
            "model": EmbeddingNotReadyBody | SettingsErrorRead,
            "description": "The entry is not ready, or an activation race lost",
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
    result = await service.activate_entry(entry_id, payload.name)
    return EmbeddingActivationResult(
        profile=_embedding_masked(result.profile, result.embedded_documents),
        stale_documents=result.stale_documents,
    )
