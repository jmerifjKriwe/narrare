"""HTTP surface for the scratchpad. Parses, delegates, returns; no logic here."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.notes.models import Note
from app.capabilities.notes.schemas import (
    NoteCreate,
    NoteNotFoundBody,
    NoteRead,
    NotesErrorRead,
    NotesValidationBody,
    NoteUpdate,
)
from app.capabilities.notes.service import UNSET, NotesService
from app.kernel.auth import current_user_id
from app.kernel.db.session import get_session

router = APIRouter(prefix="/api/notes", tags=["notes"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[UUID, Depends(current_user_id)]


def _service(session: SessionDep, user_id: UserDep) -> NotesService:
    """Build the notes service with the request session and current owner."""
    return NotesService(session, user_id)


ServiceDep = Annotated[NotesService, Depends(_service)]

_REFUSED_422 = {
    "model": NotesErrorRead | NotesValidationBody,
    "description": "A refused note, named in detail, or the framework field list",
}


@router.get(
    "",
    response_model=list[NoteRead],
    responses={422: {"model": NotesValidationBody, "description": "A field list"}},
)
async def list_notes(
    service: ServiceDep,
    note_type: Annotated[Literal["idea", "concept", "question", "other"] | None, Query()] = None,
    tag: Annotated[str | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
) -> list[Note]:
    """List the owner's notes, newest first, under the type/tag/text filters.

    The text filter is a plain substring search over body and title — no
    provider is involved, so an unconfigured instance searches the same way.
    """
    return list(await service.list_notes(note_type=note_type, tag=tag, text=q))


@router.post(
    "",
    response_model=NoteRead,
    status_code=201,
    responses={
        409: {"model": NotesErrorRead, "description": "Setup required"},
        422: _REFUSED_422,
    },
)
async def create_note(payload: NoteCreate, service: ServiceDep) -> Note:
    """Capture one thought and return it.

    Raise HTTP 409 without the setup-created user, or HTTP 422 for a blank
    body or tags past the normalization limits.
    """
    return await service.create_note(
        title=payload.title,
        note_type=payload.note_type,
        body=payload.body,
        tags=payload.tags,
    )


@router.get(
    "/{note_id}",
    response_model=NoteRead,
    responses={404: {"model": NoteNotFoundBody, "description": "Note not found"}},
)
async def get_note(note_id: UUID, service: ServiceDep) -> Note:
    """Return the owner's note; a foreign id answers the coded 404."""
    return await service.get_note(note_id)


@router.patch(
    "/{note_id}",
    response_model=NoteRead,
    responses={
        404: {"model": NoteNotFoundBody, "description": "Note not found"},
        409: {"model": NotesErrorRead, "description": "Setup required"},
        422: _REFUSED_422,
    },
)
async def update_note(note_id: UUID, payload: NoteUpdate, service: ServiceDep) -> Note:
    """Edit only the carried fields; a carried null title clears it.

    Raise HTTP 404 for an absent or foreign note, HTTP 409 without the
    setup-created user, or HTTP 422 for a blank body or a null type/tags.
    """
    carried = payload.model_fields_set
    return await service.update_note(
        note_id,
        title=payload.title if "title" in carried else UNSET,
        note_type=payload.note_type if "note_type" in carried else UNSET,
        body=payload.body if "body" in carried else UNSET,
        tags=payload.tags if "tags" in carried else UNSET,
    )


@router.delete(
    "/{note_id}",
    status_code=204,
    responses={
        404: {"model": NoteNotFoundBody, "description": "Note not found"},
        409: {"model": NotesErrorRead, "description": "Setup required"},
    },
)
async def delete_note(note_id: UUID, service: ServiceDep) -> None:
    """Delete the owner's note; a foreign id answers the coded 404."""
    await service.delete_note(note_id)
