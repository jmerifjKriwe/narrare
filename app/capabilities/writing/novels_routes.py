"""Novel, series and activity routes, split out of router.py: handlers delegating to WritingService.
The facade in router.py mounts them in the original order."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID  # noqa: TC003

from fastapi import APIRouter, Body, Query

from app.capabilities.writing.deps import ServiceDep  # noqa: TC001
from app.capabilities.writing.schemas import (
    ActivityRead,
    FieldRefusalsRead,
    NovelCreate,
    NovelRead,
    NovelUpdate,
    SeriesCanonConflictRead,
    SeriesCreate,
    SeriesDeleteRequest,
    SeriesDetailRead,
    SeriesRead,
    SeriesUpdate,
    WritingErrorRead,
)
from app.capabilities.writing.service import MAX_ACTIVITY_DAYS, MIN_ACTIVITY_DAYS

router = APIRouter(prefix="/api/writing", tags=["writing"])


@router.get("/novels", response_model=list[NovelRead])
async def list_novels(service: ServiceDep, include_archived: bool = False) -> list[NovelRead]:
    """Return the current user's novels; archived books stay out of the
    main grid unless ``include_archived`` asks for them."""
    return list(await service.list_novels(include_archived=include_archived))


@router.get(
    "/novels/{novel_id}",
    response_model=NovelRead,
    responses={
        404: {"model": WritingErrorRead, "description": "Novel not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def get_novel(novel_id: UUID, service: ServiceDep) -> NovelRead:
    """Return an owned novel; respond with HTTP 404 when it is not found."""
    return await service.get_novel(novel_id)


@router.post(
    "/novels",
    response_model=NovelRead,
    status_code=201,
    responses={
        409: {"model": WritingErrorRead, "description": "Setup required"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def create_novel(payload: NovelCreate, service: ServiceDep) -> NovelRead:
    """Create and return a novel; respond with HTTP 409 if setup is required."""
    novel = await service.create_novel(
        payload.title,
        genre=payload.genre,
        blurb=payload.blurb,
        target_words=payload.target_words,
    )
    return NovelRead.model_validate(novel)


@router.patch(
    "/novels/{novel_id}",
    response_model=NovelRead,
    responses={
        404: {"model": WritingErrorRead, "description": "Novel not found"},
        409: {
            "model": WritingErrorRead | SeriesCanonConflictRead,
            "description": "Another volume of the series already carries this volume number,"
            " or the novel still references the old series' canon (unlink blockers in the body)",
        },
        422: {"model": WritingErrorRead, "description": "An invalid field, named in `detail`"},
    },
)
async def update_novel(novel_id: UUID, payload: NovelUpdate, service: ServiceDep) -> NovelRead:
    """Correct a novel by hand: only the fields the body carries change.

    Return the novel with its derived counts; raise HTTP 404 for an absent
    or unowned novel, or HTTP 422 naming the field for a blank or over-long
    title, an over-long genre or author, a language that is over-long
    or not a BCP-47-ish code, a status outside the vocabulary, a word
    target outside the column's bounds, a wizard answer outside the shared
    vocabularies (typology, AI role, canon strictness) or over-long
    (dramatic form), a series link that names no series of the user, or a
    volume without a series.
    """
    return await service.update_novel(novel_id, payload)


@router.delete(
    "/novels/{novel_id}",
    status_code=204,
    responses={404: {"model": WritingErrorRead, "description": "Novel not found"}},
)
async def delete_novel(novel_id: UUID, service: ServiceDep) -> None:
    """Delete an owned novel. The novel-scoped foreign keys cascade: its
    chapters, entities, relations, suggestions and findings go with the
    row; the library's documents are not the novel's and stay.

    Raise HTTP 404 for an absent or unowned novel.
    """
    await service.delete_novel(novel_id)


@router.post(
    "/novels/{novel_id}/duplicate",
    response_model=NovelRead,
    status_code=201,
    responses={
        404: {"model": WritingErrorRead, "description": "Novel not found"},
        409: {"model": WritingErrorRead, "description": "Setup required"},
    },
)
async def duplicate_novel(novel_id: UUID, service: ServiceDep) -> NovelRead:
    """Duplicate an owned novel: a new book with the same metadata and a
    full copy of its chapters, in one transaction.

    The copy is named ``„<title> (Kopie)"``, keeps the series link but no
    volume, and starts on the shelf — unarchived, never exported. Respond
    with HTTP 404 for an absent or unowned novel, or HTTP 409 if setup is
    required.
    """
    return await service.duplicate_novel(novel_id)


@router.get("/series", response_model=list[SeriesRead])
async def list_series(service: ServiceDep) -> list[SeriesRead]:
    """The current user's series, alphabetical — the book-settings
    select's list. Never another user's row (the scoped repository)."""
    return list(await service.list_series())


@router.post(
    "/series",
    response_model=SeriesRead,
    status_code=201,
    responses={
        409: {
            "model": WritingErrorRead,
            "description": (
                "Setup required, or the user already owns a series with this"
                " name (case-insensitively)"
            ),
        },
        422: {
            "model": FieldRefusalsRead,
            "description": "A nameless series, named in `detail[].loc`",
        },
    },
)
async def create_series(payload: SeriesCreate, service: ServiceDep) -> SeriesRead:
    """Create a series owned by the current user; the title is trimmed like
    a book's. Respond with HTTP 409 if setup is required or the user already
    owns a series with this name, case-insensitively (one atelier, one
    series per name), or HTTP 422 naming the field for a whitespace-only
    title (the schema refuses an empty or over-long one)."""
    series = await service.create_series(payload.title)
    return SeriesRead.model_validate(series)


@router.get(
    "/series/{series_id}",
    response_model=SeriesDetailRead,
    responses={404: {"model": WritingErrorRead, "description": "Series not found"}},
)
async def get_series(series_id: UUID, service: ServiceDep) -> SeriesDetailRead:
    """Return an owned series with its volumes in number order; respond
    with HTTP 404 when it is not found or not the current user's."""
    return await service.get_series(series_id)


@router.patch(
    "/series/{series_id}",
    response_model=SeriesRead,
    responses={
        404: {"model": WritingErrorRead, "description": "Series not found"},
        409: {
            "model": WritingErrorRead,
            "description": "The user already owns a series with this name (case-insensitively)",
        },
        422: {
            "model": FieldRefusalsRead,
            "description": "A nameless series, named in `detail[].loc`",
        },
    },
)
async def update_series(series_id: UUID, payload: SeriesUpdate, service: ServiceDep) -> SeriesRead:
    """Rename or describe an owned series: only the carried fields change.

    Respond with HTTP 404 for an absent or unowned series, HTTP 409 when
    another series of the user already carries the name
    case-insensitively (naming itself again in another case stands), or
    HTTP 422 naming the field for a whitespace-only title.
    """
    return await service.update_series(series_id, payload)


@router.delete(
    "/series/{series_id}",
    status_code=204,
    responses={
        404: {"model": WritingErrorRead, "description": "Series not found"},
        409: {
            "model": SeriesCanonConflictRead,
            "description": "The series still owns canon and needs an explicit choice",
        },
        422: {
            "model": FieldRefusalsRead,
            "description": "A demote without a volume of this series, named in detail[].loc",
        },
    },
)
async def delete_series(
    series_id: UUID,
    service: ServiceDep,
    payload: Annotated[SeriesDeleteRequest | None, Body()] = None,
) -> None:
    """Delete an owned series; its books stay as standalone novels with
    neither link nor volume number. Respond with HTTP 404 for an absent
    or unowned series. The canon choice rides the optional body
    (Contract 2.6, Decision 3 = A): while the series owns canon, HTTP 409
    with ``canon_count`` (and ``blockers`` on a blocked demote), or HTTP
    422 when the demote target is no volume of this series."""
    await service.delete_series(series_id, payload)


@router.get("/activity", response_model=ActivityRead)
async def activity(
    service: ServiceDep,
    days: Annotated[int, Query(ge=MIN_ACTIVITY_DAYS, le=MAX_ACTIVITY_DAYS)] = 30,
) -> ActivityRead:
    """The atelier's daily words across all owned novels: the window's
    points (zero-days included), the streak of consecutive days with a
    nonzero net ending today or yesterday, the mean net words per day
    over the whole window, and today's net. ``days`` bounds the window
    to 1..365; the default is 30. The day boundary is the server's UTC
    date. The user's daily goal rides along (W4 row 25):
    ``daily_goal_words`` (null when unset), ``goal_met`` and
    ``goal_remaining`` — the day's progress against it, never a book
    target.
    """
    return await service.activity(days)
