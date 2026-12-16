"""Note persistence. All scoped to one user; a foreign row reads absent."""

from collections.abc import Sequence  # noqa: TC003
from uuid import UUID  # noqa: TC003

from sqlalchemy import or_

from app.capabilities.notes.models import Note
from app.kernel.db.base import ScopedRepository


def _like_pattern(text: str) -> str:
    """A contains-match pattern with the LIKE wildcards in the text escaped,
    so a search for a literal percent or underscore means those characters."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class NoteRepository(ScopedRepository[Note]):
    model = Note

    async def list(
        self,
        *,
        note_type: str | None = None,
        tag: str | None = None,
        text: str | None = None,
    ) -> Sequence[Note]:
        """The owner's notes, newest first, narrowed by the carried filters.

        ``tag`` is a JSONB containment match on the normalized tag set;
        ``text`` is a plain substring search over body and title that needs
        no provider — the lexical face decision D5 settled.
        """
        query = self.query()
        if note_type is not None:
            query = query.where(Note.note_type == note_type)
        if tag is not None:
            query = query.where(Note.tags.contains([tag.strip().lower()]))
        if text is not None and text.strip() != "":
            pattern = _like_pattern(text.strip())
            query = query.where(
                or_(
                    Note.body.ilike(pattern, escape="\\"),
                    Note.title.ilike(pattern, escape="\\"),
                )
            )
        query = query.order_by(Note.updated_at.desc(), Note.created_at.desc())
        result = await self.session.scalars(query)
        return result.all()

    async def get(self, note_id: UUID) -> Note | None:
        """The note when it is the owner's; a foreign id reads as absent."""
        return await self.session.scalar(self.query().where(Note.id == note_id))

    async def create(
        self, *, title: str | None, note_type: str, body: str, tags: list[str]
    ) -> Note:
        note = Note(user_id=self.user_id, title=title, note_type=note_type, body=body, tags=tags)
        self.session.add(note)
        await self.session.flush()
        return note

    async def save(self, note: Note) -> Note:
        await self.session.flush()
        return note

    async def delete(self, note: Note) -> None:
        await self.session.delete(note)
        await self.session.flush()
