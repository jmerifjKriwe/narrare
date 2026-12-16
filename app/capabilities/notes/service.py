"""The scratchpad's logic: capture, curate, find, delete — synchronous CRUD.

Pure request-path work over one user-owned table: no provider, no job, no
``ai_disabled`` gate (a surface that never embeds never calls the resolver).
Validation lives here, at the service boundary the schemas mirror: the
body must carry text, the type must be in the contract set, and tags are
normalized (trimmed, lowercased, deduplicated) under fixed limits.
"""

from collections.abc import Sequence  # noqa: TC003
from typing import Any
from uuid import UUID  # noqa: TC003

from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.notes.errors import NoteNotFoundError, NoteRefusedError
from app.capabilities.notes.models import NOTE_TYPES, Note
from app.capabilities.notes.repository import NoteRepository
from app.kernel.auth import SetupRequiredError
from app.kernel.contracts.models import User

MAX_TAGS = 20
MAX_TAG_LENGTH = 50
MAX_TITLE_LENGTH = 200


class _UnsetType:
    """The absent-carry marker for partial updates: distinct from ``None``,
    which a carried title uses to clear itself."""

    def __repr__(self) -> str:
        return "UNSET"


UNSET = _UnsetType()


def _normalize_title(title: str | None) -> str | None:
    if title is None:
        return None
    if len(title) > MAX_TITLE_LENGTH:
        raise NoteRefusedError("note title is too long")
    trimmed = title.strip()
    return trimmed if trimmed != "" else None


def _validate_type(note_type: str) -> str:
    if note_type not in NOTE_TYPES:
        raise NoteRefusedError("unknown note type")
    return note_type


def _validate_body(body: str) -> str:
    """Blank is refused, but the body itself is stored verbatim: leading
    indentation is Markdown syntax (an indented code block), so trimming
    here would silently change the document the preview showed."""
    if body.strip() == "":
        raise NoteRefusedError("note body is empty")
    return body


def _normalize_tags(tags: Sequence[str]) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        tag = str(raw).strip().lower()
        if tag == "" or tag in seen:
            continue
        if len(tag) > MAX_TAG_LENGTH:
            raise NoteRefusedError("a tag is too long")
        seen.add(tag)
        normalized.append(tag)
    if len(normalized) > MAX_TAGS:
        raise NoteRefusedError("too many tags")
    return normalized


class NotesService:
    """Every scratchpad read and write, scoped to the current owner."""

    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        self.session = session
        self.user_id = user_id
        self.notes = NoteRepository(session, user_id)

    async def _require_user(self) -> None:
        """Writes belong to a user that setup created; without one there is
        nothing to own the row, and the foreign key would say so at the worst
        possible time. The guard says it in the response instead."""
        if await self.session.get(User, self.user_id) is None:
            raise SetupRequiredError

    async def _require_note(self, note_id: UUID) -> Note:
        """The note when it is the owner's; a foreign id reads as missing,
        never as an oracle."""
        note = await self.notes.get(note_id)
        if note is None:
            raise NoteNotFoundError()
        return note

    async def list_notes(
        self,
        *,
        note_type: str | None = None,
        tag: str | None = None,
        text: str | None = None,
    ) -> Sequence[Note]:
        """The owner's notes, newest first, under the carried filters."""
        return await self.notes.list(note_type=note_type, tag=tag, text=text)

    async def create_note(
        self,
        *,
        title: str | None,
        note_type: str,
        body: str,
        tags: Sequence[str],
    ) -> Note:
        """Capture one thought and return its row."""
        await self._require_user()
        note = await self.notes.create(
            title=_normalize_title(title),
            note_type=_validate_type(note_type),
            body=_validate_body(body),
            tags=_normalize_tags(tags),
        )
        await self.session.commit()
        return note

    async def get_note(self, note_id: UUID) -> Note:
        """Return the owner's note; a foreign id answers the coded 404."""
        return await self._require_note(note_id)

    async def update_note(
        self,
        note_id: UUID,
        *,
        title: Any = UNSET,
        note_type: Any = UNSET,
        body: Any = UNSET,
        tags: Any = UNSET,
    ) -> Note:
        """Edit only the carried fields; a carried null title clears it."""
        await self._require_user()
        note = await self._require_note(note_id)
        if not isinstance(title, _UnsetType):
            note.title = _normalize_title(title)
        if not isinstance(note_type, _UnsetType):
            if note_type is None:
                raise NoteRefusedError("note type is required")
            note.note_type = _validate_type(note_type)
        if not isinstance(body, _UnsetType):
            if body is None:
                raise NoteRefusedError("note body is empty")
            note.body = _validate_body(body)
        if not isinstance(tags, _UnsetType):
            if tags is None:
                raise NoteRefusedError("note tags are required")
            note.tags = _normalize_tags(tags)
        await self.notes.save(note)
        await self.session.commit()
        return note

    async def delete_note(self, note_id: UUID) -> None:
        """Delete the owner's note; a foreign id answers the coded 404."""
        await self._require_user()
        note = await self._require_note(note_id)
        await self.notes.delete(note)
        await self.session.commit()
