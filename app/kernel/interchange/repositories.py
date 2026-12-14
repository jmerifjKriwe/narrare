"""Interchange scoped repositories, split out of engine.py: the
user-scoped row access the export and merge paths read and write through.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID  # noqa: TC003  the service parameter annotations name it

from sqlalchemy import delete

from app.kernel.contracts.models import Chapter, Entity, EntityRelation, Novel, Scene
from app.kernel.db.base import ScopedRepository
from app.kernel.interchange.prose import search_text

if TYPE_CHECKING:
    from collections.abc import Sequence


class Entities(ScopedRepository[Entity]):
    model = Entity

    async def list_for_novel(self, novel_id: UUID) -> Sequence[Entity]:
        """The novel's entities, oldest first, tie-broken by id."""
        result = await self.session.scalars(
            self.query().where(Entity.novel_id == novel_id).order_by(Entity.created_at, Entity.id)
        )
        return result.all()

    async def create(
        self,
        novel_id: UUID,
        name: str,
        type: str,  # pylint: disable=redefined-builtin
        content: str,
        aliases: Sequence[str],
        tags: Sequence[str],
    ) -> Entity:
        """Flush a new entity; `search_text` is computed here, the one writer."""
        entity = Entity(
            user_id=self.user_id,
            novel_id=novel_id,
            name=name,
            type=type,
            content=content,
            aliases=list(aliases),
            tags=list(tags),
            search_text=search_text(name, aliases, tags),
        )
        self.session.add(entity)
        await self.session.flush()
        return entity


class Novels(ScopedRepository[Novel]):
    model = Novel

    async def get(self, novel_id: UUID) -> Novel | None:
        return await self.session.scalar(self.query().where(Novel.id == novel_id))

    async def create(
        self,
        title: str,
        *,
        author: str | None,
        genre: str | None,
        blurb: str | None,
        language: str | None,
    ) -> Novel:
        novel = Novel(
            user_id=self.user_id,
            title=title,
            author=author,
            genre=genre,
            blurb=blurb,
            language=language,
        )
        self.session.add(novel)
        await self.session.flush()
        return novel


class Chapters(ScopedRepository[Chapter]):
    model = Chapter

    async def list_for_novel(self, novel_id: UUID) -> Sequence[Chapter]:
        """Reading order: position, then creation, then id — deterministic."""
        result = await self.session.scalars(
            self.query()
            .where(Chapter.novel_id == novel_id)
            .order_by(Chapter.position, Chapter.created_at, Chapter.id)
        )
        return result.all()

    async def create(self, novel_id: UUID, title: str, position: int) -> Chapter:
        chapter = Chapter(user_id=self.user_id, novel_id=novel_id, title=title, position=position)
        self.session.add(chapter)
        await self.session.flush()
        return chapter


class Scenes(ScopedRepository[Scene]):
    """The prose under the chapters (W4 §5): the archive is chapter-shaped,
    so the engine reads a chapter's prose as its scenes joined and writes a
    landed chapter's prose back as ONE scene — the migration's wrap, the
    import's reconstruction. Scene boundaries are workspace structure, not a
    manuscript fact, so they never ride the archive."""

    model = Scene

    async def list_for_chapters(self, chapter_ids: Sequence[UUID]) -> Sequence[Scene]:
        """Every scene of the given chapters, scoped, grouped by chapter in
        position order — the reading order the prose join walks."""
        if not chapter_ids:
            return []
        result = await self.session.scalars(
            self.query()
            .where(Scene.chapter_id.in_(chapter_ids))
            .order_by(Scene.chapter_id, Scene.position)
        )
        return result.all()

    async def create(
        self, chapter_id: UUID, body: str, *, title: str = "", position: int = 1
    ) -> Scene:
        """Flush one scene at its sequence position — the archive's own shape:
        an untitled scene is the localized placeholder's state, no setting or
        story_time. A landed chapter is brand new or freshly revised, so the
        positions need no allocator's lock."""
        scene = Scene(
            user_id=self.user_id,
            chapter_id=chapter_id,
            position=position,
            title=title,
            body=body,
        )
        self.session.add(scene)
        await self.session.flush()
        return scene

    async def create_sequence(self, chapter_id: UUID, sections: Sequence[tuple[str, str]]) -> None:
        """One scene per archive section, positions 1..n in reading order."""
        for index, (title, body) in enumerate(sections, start=1):
            await self.create(chapter_id, body, title=title, position=index)

    async def replace_for_chapter(
        self, chapter_id: UUID, sections: Sequence[tuple[str, str]]
    ) -> None:
        """A revision's prose write: the chapter's scenes go and the file's
        scene sequence takes their place. The delete and the inserts ride the
        caller's transaction; the deferrable position constraint checks the
        finished set at commit."""
        await self.session.execute(
            delete(Scene).where(Scene.chapter_id == chapter_id, Scene.user_id == self.user_id)
        )
        await self.create_sequence(chapter_id, sections)


class Edges(ScopedRepository[EntityRelation]):
    model = EntityRelation

    async def list_for_novel(self, entity_ids: Sequence[UUID]) -> Sequence[EntityRelation]:
        """Every edge whose source is one of the novel's entities, scoped,
        oldest first with the id as tie-break — the order that keeps an
        export's `relations` array byte-stable across exports."""
        if not entity_ids:
            return []
        result = await self.session.scalars(
            self.query()
            .where(EntityRelation.from_entity_id.in_(entity_ids))
            .order_by(EntityRelation.created_at, EntityRelation.id)
        )
        return result.all()

    async def create(
        self, from_entity_id: UUID, to_entity_id: UUID, relation_type: str, note: str | None
    ) -> EntityRelation:
        relation = EntityRelation(
            user_id=self.user_id,
            from_entity_id=from_entity_id,
            to_entity_id=to_entity_id,
            relation_type=relation_type,
            note=note,
        )
        self.session.add(relation)
        await self.session.flush()
        return relation


class NameIndex:
    """A novel's entities by name and by alias, trimmed and casefolded.

    Two resolutions, kept apart on purpose: :meth:`resolve_name` is the
    entity identity match (rule 1 — `id`, else exact casefold *name*), where
    an alias is never consulted, because an alias points at a canon row
    without being one; :meth:`resolve` adds the aliases and serves the edge
    ends (rule 6), where the WP1 suggestion-accept resolution the spec names
    reads both. Entities the import births join the pool, and a revision
    re-registers its row: the index always mirrors the row's current name
    and aliases, so the file's own edges follow a rename while the
    pre-rename name stops resolving the moment the rename applies — a later
    id-less file still spelling it is a new entity, an edge still spelling
    it a reported absence, never a silent fold.
    """

    def __init__(self, entities: Sequence[Entity]) -> None:
        self._by_name: dict[str, list[Entity]] = {}
        self._by_alias: dict[str, list[Entity]] = {}
        self._keys: dict[UUID, tuple[str, tuple[str, ...]]] = {}
        for entity in entities:
            self.add(entity)

    def add(self, entity: Entity) -> None:
        name_key = entity.name.strip().casefold()
        alias_keys = tuple(alias.strip().casefold() for alias in entity.aliases)
        self._by_name.setdefault(name_key, []).append(entity)
        for key in alias_keys:
            self._by_alias.setdefault(key, []).append(entity)
        self._keys[entity.id] = (name_key, alias_keys)

    def replace(self, entity: Entity) -> None:
        """Re-register a revised row: the stale keys are released before the
        current name and aliases bind, so no old spelling keeps pointing at
        the row it no longer names. (Releasing an unregistered id filters by
        row id and is a no-op.)"""
        old_name_key, old_alias_keys = self._keys.get(entity.id, ("", ()))
        rows = [row for row in self._by_name.get(old_name_key, []) if row.id != entity.id]
        if rows:
            self._by_name[old_name_key] = rows
        else:
            self._by_name.pop(old_name_key, None)
        for key in old_alias_keys:
            rows = [row for row in self._by_alias.get(key, []) if row.id != entity.id]
            if rows:
                self._by_alias[key] = rows
            else:
                self._by_alias.pop(key, None)
        self.add(entity)

    def resolve_name(self, wanted: str) -> list[Entity]:
        """Exact trimmed-casefold NAME matches — entity identity only."""
        return list(self._by_name.get(wanted.strip().casefold(), []))

    def resolve(self, wanted: str) -> list[Entity]:
        """Exact trimmed-casefold matches over names and aliases — the edge
        ends' resolution; empty means absent, several means ambiguous."""
        key = wanted.strip().casefold()
        found = {entity.id: entity for entity in self._by_name.get(key, [])}
        for entity in self._by_alias.get(key, []):
            found.setdefault(entity.id, entity)
        return list(found.values())
