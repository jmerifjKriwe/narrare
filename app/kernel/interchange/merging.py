"""Interchange merging, split out of engine.py: folding an archive into
the standing rows (chapters, entities, relations) and reporting the
conflicts. Pure orchestration over the repositories; commits stay with
the caller.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID  # noqa: TC003  the service parameter annotations name it

from app.kernel.content import canonicalize
from app.kernel.contracts.models import ENTITY_TYPES, Chapter, Novel
from app.kernel.contracts.positions import next_chapter_position
from app.kernel.interchange.format import METADATA_NAME, NovelArchive
from app.kernel.interchange.prose import (
    canonical_sections,
    ensure_aware,
    export_body_by_chapter,
    join_scene_sequence,
    record_normalizations,
    search_text,
    split_scene_sections,
)
from app.kernel.interchange.report import ARCHIVE, Conflict, ImportReport
from app.kernel.interchange.repositories import (
    Chapters,
    Edges,
    Entities,
    NameIndex,
    Scenes,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from sqlalchemy.ext.asyncio import AsyncSession

    BeforeChapterReplace = Callable[[AsyncSession, UUID, Chapter], Awaitable[None]]
    """Runs inside the import transaction before a revised chapter's
    scenes are deleted (the caller's pre-replace hook, design 6.6)."""

    AfterChapterReplace = Callable[[AsyncSession, UUID, Chapter, ImportReport], Awaitable[None]]
    """Runs inside the import transaction after the replacement scenes
    land, with the report the hook may tally into."""


async def merge_chapters(
    session: AsyncSession,
    user_id: UUID,
    novel: Novel,
    archive: NovelArchive,
    report: ImportReport,
    *,
    before_chapter_replace: BeforeChapterReplace | None = None,
    after_chapter_replace: AfterChapterReplace | None = None,
) -> None:
    """Rule 4: revision applies title and prose; new chapters append.

    Chapters match by frontmatter `id` alone — a hand-written file without
    one is new. The stock's position is the truth: revisions never move it,
    and new chapters take append slots, not their file's position. A new
    file whose frontmatter position disagrees with `metadata.json`'s index
    position still imports (the frontmatter wins for placement) and the
    disagreement is a reported conflict; on matched chapters it is ignored.

    The prose is the chapter's scene sequence: the body splits at ``## ``
    lines, each section is normalized through ``scene-prose/2`` and becomes
    one scene with its title and position. ``---`` stays inside its scene.
    The already-current check compares the file's sequence against the
    stock's sequence joined; a revision replaces the chapter's scenes with
    the file's own sequence.
    """
    chapters = Chapters(session, user_id)
    scenes = Scenes(session, user_id)
    # The one allocator, and with it the novel-row lock: an import landing
    # beside a creation — or beside another import — must not take the same
    # number, and the lock is what makes the read see the other writer's
    # committed chapters (#521).
    position = await next_chapter_position(session, user_id=user_id, novel_id=novel.id)
    stock = await chapters.list_for_novel(novel.id)
    by_id = {chapter.id: chapter for chapter in stock}
    # The stock's prose is its scene sequence joined: the already-current
    # check compares the file's join against that, never a chapter column. A
    # landed chapter is chapter shell + one scene per file section.
    prose = export_body_by_chapter(
        await scenes.list_for_chapters([chapter.id for chapter in stock])
    )
    for file_chapter in archive.chapters:
        row = by_id.get(file_chapter.id) if file_chapter.id is not None else None
        # Canonical comparison text; normalizations are recorded only when
        # the file is actually applied (new or revised), never for a refusal.
        file_body = join_scene_sequence(split_scene_sections(file_chapter.body))
        if row is None:
            if (
                file_chapter.indexed_position is not None
                and file_chapter.indexed_position != file_chapter.position
            ):
                report.conflicts.append(
                    Conflict(
                        file_chapter.file or file_chapter.title,
                        "position disagreement: the metadata index says "
                        f"{file_chapter.indexed_position}, the frontmatter says "
                        f"{file_chapter.position} — the frontmatter wins for placement",
                        code="position_disagree",
                        params={
                            "index_position": str(file_chapter.indexed_position),
                            "file_position": str(file_chapter.position),
                        },
                    )
                )
            created = await chapters.create(novel.id, file_chapter.title, position)
            await scenes.create_sequence(
                created.id,
                canonical_sections(
                    file_chapter.file or file_chapter.title or ARCHIVE,
                    file_chapter.body,
                    report,
                ),
            )
            position += 1
            report.chapters_new += 1
            continue
        if row.title == file_chapter.title and prose.get(row.id, "") == file_body:
            report.chapters_already_current += 1
            continue
        file_updated = ensure_aware(file_chapter.updated)
        if file_updated is None or file_updated >= row.updated_at:
            row.title = file_chapter.title
            # The prose write rides the scenes now; the chapter shell's own
            # timestamp still advances on a revision the way the body write's
            # onupdate did — the export's `updated` frontmatter reads it, and
            # the revision guard compares against it.
            row.updated_at = datetime.now(UTC)
            if before_chapter_replace is not None:
                await before_chapter_replace(session, user_id, row)
            await scenes.replace_for_chapter(
                row.id,
                canonical_sections(
                    file_chapter.file or file_chapter.title or ARCHIVE,
                    file_chapter.body,
                    report,
                ),
            )
            if after_chapter_replace is not None:
                await after_chapter_replace(session, user_id, row, report)
            # Keep the snapshot current the way the old in-place body write did:
            # a later file matching this same id compares against the revision.
            prose[row.id] = file_body
            report.chapters_revised += 1
        else:
            report.conflicts.append(
                Conflict(
                    file_chapter.file or file_chapter.title,
                    "stale revision: the file's updated "
                    f"({file_updated.isoformat()}) is older than the chapter's "
                    f"updated_at ({row.updated_at.isoformat()}) — not applied",
                    code="stale_revision",
                    params={
                        "file_updated": file_updated.isoformat(),
                        "stock_updated": row.updated_at.isoformat(),
                    },
                )
            )


async def merge_entities(
    session: AsyncSession,
    user_id: UUID,
    novel: Novel,
    archive: NovelArchive,
    report: ImportReport,
) -> NameIndex:
    """Rules 1, 3, 5: match, guard, apply body/aliases/tags/name.

    A type outside the vocabulary refuses the item outright; a type
    discrepancy between a matched file and its stock row is a conflict that
    leaves the row untouched — checked before the content checks, so even an
    otherwise-identical file cannot sneak a type change through. Identity is
    the id, else the exact casefold NAME — never an alias, which would fold
    a new row into the canon entry it merely points at. A rename tallies
    once as renamed and never also as revised, and the name index is
    re-registered after every applied revision so the file's own edges
    follow the new name while the old one stops resolving. Every birth and
    every revision recomputes `search_text` and the vector in this
    transaction.
    """
    entities = Entities(session, user_id)
    stock = await entities.list_for_novel(novel.id)
    by_id = {entity.id: entity for entity in stock}
    names = NameIndex(stock)
    # Id-bearing files (matched revisions/renames) run before id-less ones:
    # an id-less file spelling an old name must not revise the row first and
    # then be overwritten by the later rename without a conflict (#346).
    for file_entity in sorted(archive.entities, key=lambda entity: entity.id is None):
        conflict_file = file_entity.file or file_entity.name
        canonical = canonicalize(file_entity.body, "entity-dossier/1", file_entity.name)
        body = canonical.text
        if file_entity.type not in ENTITY_TYPES:
            report.conflicts.append(
                Conflict(
                    conflict_file,
                    f"unknown entity type '{file_entity.type}' — not one of "
                    f"{'|'.join(ENTITY_TYPES)}; nothing created",
                    code="unknown_type",
                    params={"type": file_entity.type},
                )
            )
            continue
        row = by_id.get(file_entity.id) if file_entity.id is not None else None
        if row is None:
            matches = names.resolve_name(file_entity.name)
            if len(matches) > 1:
                report.conflicts.append(
                    Conflict(
                        conflict_file,
                        "the name matches several entities of this novel — not applied",
                        code="ambiguous_name",
                        params={"name": file_entity.name},
                    )
                )
                continue
            row = matches[0] if matches else None
        if row is None:
            record_normalizations(conflict_file, canonical, report)
            created = await entities.create(
                novel.id,
                file_entity.name,
                file_entity.type,
                body,
                file_entity.aliases,
                file_entity.tags,
            )
            names.add(created)
            report.entities_new += 1
            continue
        if row.type != file_entity.type:
            report.conflicts.append(
                Conflict(
                    conflict_file,
                    f"type discrepancy: the file says '{file_entity.type}', "
                    f"the stock row is '{row.type}' — not applied",
                    code="type_discrepancy",
                    params={"file_type": file_entity.type, "stock_type": row.type},
                )
            )
            continue
        renamed = row.name != file_entity.name
        # The comparison is canonical on both sides: a row stored before the
        # profile landed is not churned just because its bytes are not
        # canonical yet (the one-time normalizer owns that backfill).
        stored_body = canonicalize(row.content, "entity-dossier/1", row.name).text
        changed = (
            renamed
            or stored_body != body
            or list(row.aliases) != file_entity.aliases
            or list(row.tags) != file_entity.tags
        )
        if not changed:
            report.entities_already_current += 1
            continue
        file_updated = ensure_aware(file_entity.updated)
        if file_updated is not None and file_updated < row.updated_at:
            report.conflicts.append(
                Conflict(
                    conflict_file,
                    "stale revision: the file's updated "
                    f"({file_updated.isoformat()}) is older than the entity's "
                    f"updated_at ({row.updated_at.isoformat()}) — not applied",
                    code="stale_revision",
                    params={
                        "file_updated": file_updated.isoformat(),
                        "stock_updated": row.updated_at.isoformat(),
                    },
                )
            )
            continue
        row.name = file_entity.name
        record_normalizations(conflict_file, canonical, report)
        row.content = body
        row.aliases = list(file_entity.aliases)
        row.tags = list(file_entity.tags)
        row.search_text = search_text(row.name, row.aliases, row.tags)
        names.replace(row)
        if renamed:
            report.entities_renamed += 1
        else:
            report.entities_revised += 1
    return names


async def merge_relations(
    session: AsyncSession,
    user_id: UUID,
    novel: Novel,
    archive: NovelArchive,
    report: ImportReport,
    names: NameIndex,
) -> None:
    """Rule 6: edges are create-only. Both ends resolve by name (and alias)
    within the novel, created rows included; an identical edge is already
    current, the same edge with a differing note a conflict, and neither is
    ever rewritten."""
    edges = Edges(session, user_id)
    novel_entities = await Entities(session, user_id).list_for_novel(novel.id)
    stock = await edges.list_for_novel([entity.id for entity in novel_entities])
    occupied = {
        (relation.from_entity_id, relation.to_entity_id, relation.relation_type): relation
        for relation in stock
    }
    for edge in archive.relations:
        label = f"{edge.from_name} -{edge.relation_type}-> {edge.to_name}"
        sources = names.resolve(edge.from_name)
        if not sources:
            report.conflicts.append(
                Conflict(
                    label,
                    f"'{edge.from_name}' does not name an entity of this novel — edge not created",
                    code="edge_target_missing",
                    params={"name": edge.from_name},
                )
            )
            continue
        if len(sources) > 1:
            report.conflicts.append(
                Conflict(
                    label,
                    f"'{edge.from_name}' matches several entities of this novel — edge not created",
                    code="ambiguous_edge_end",
                    params={"edge": label, "name": edge.from_name},
                )
            )
            continue
        targets = names.resolve(edge.to_name)
        if not targets:
            report.conflicts.append(
                Conflict(
                    label,
                    f"'{edge.to_name}' does not name an entity of this novel — edge not created",
                    code="edge_target_missing",
                    params={"name": edge.to_name},
                )
            )
            continue
        if len(targets) > 1:
            report.conflicts.append(
                Conflict(
                    label,
                    f"'{edge.to_name}' matches several entities of this novel — edge not created",
                    code="ambiguous_edge_end",
                    params={"edge": label, "name": edge.to_name},
                )
            )
            continue
        source, target = sources[0], targets[0]
        existing = occupied.get((source.id, target.id, edge.relation_type))
        if existing is not None:
            if existing.note == edge.note:
                report.relations_already_current += 1
            else:
                report.conflicts.append(
                    Conflict(
                        label,
                        f"the edge exists with note {existing.note!r}, "
                        f"the file says {edge.note!r} — not applied",
                        code="edge_note_differs",
                        params={"edge": label},
                    )
                )
            continue
        created = await edges.create(source.id, target.id, edge.relation_type, edge.note)
        occupied[(created.from_entity_id, created.to_entity_id, created.relation_type)] = created
        report.relations_created += 1


def report_metadata_conflicts(novel: Novel, metadata: dict[str, Any], report: ImportReport) -> None:
    """Rule 7: merging never applies novel metadata — every key the metadata
    file actually carries and differs is reported. An absent key is not an
    opinion: a bare file drop merges without five spurious conflicts."""
    stock: dict[str, str | None] = {
        "title": novel.title,
        "author": novel.author,
        "genre": novel.genre,
        "blurb": novel.blurb,
        "language": novel.language,
    }
    for key, value in stock.items():
        if key not in metadata:
            continue
        if metadata[key] != value:
            report.metadata_conflicts.append(key)
            report.conflicts.append(
                Conflict(
                    METADATA_NAME,
                    f"{key} differs — not applied",
                    code="metadata_differs",
                    params={"field": key},
                )
            )
