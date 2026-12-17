"""The merge engine: one novel out of the database, one archive back in.

The decision loop per item, in the spec's order (D11): **match** — chapters
by frontmatter `id`, entities by `id` else exact casefold `name` — then
**already-current** (the fields the rule revises are equal: no write, no
timestamp bump), then the **revision guard** (the file wins only if its
`updated` is not older than the row's `updated_at`; a missing `updated`
counts as new, not older), then **apply**. Type discrepancies conflict
before the content checks; a type outside the vocabulary refuses the item
entirely; edges are create-only, a differing `note` a conflict; novel
metadata is never applied on merge — every differing key the metadata file
actually carries is reported. Every insert mints a fresh UUID: `id` and
`updated` in frontmatter are match keys only, never stored. The report is
the receipt — counts per class plus one `Conflict` row per refusal, nothing
silent — and the whole import commits once, at the end.

The WP1 invariant travels with the rows: every entity the import births or
revises gets `search_text` (name, aliases, tags). No vector is written — no
read path consumes an entity vector.

The report's `Conflict.file` carries the archive path parse stamps onto
every chapter and entity file (`file` on the dataclasses), falling back to
the chapter title, the entity name, the edge label, or `metadata.json` when
no path is known. A hand-edited disagreement between `metadata.json`'s
index position and a new file's frontmatter position is a reported conflict —
the frontmatter still wins for placement; on matched (revised or
already-current) chapters disagreements are ignored, the stock's position
being the truth merged into.

The name index mirrors each row's *current* name and aliases: a revision
re-registers its row, so the file's own edges follow a rename, and the
pre-rename name stops resolving the moment the rename applies — a later
id-less file still spelling it is a new entity, an edge still spelling it
is a reported absence, never a silent fold. Entity identity matching (rule
1) consults names only; aliases serve edge ends (rule 6), where they are
the WP1 resolution the spec names.

Chapters: new ones append after `max(position) + 1` — 0 on an empty novel,
the house `next_position` convention — in the archive's reading order, which
is the index-then-filename order the parser settled. The stock's position is
the truth being merged into: revisions never move it, and the file's own
position only orders the new appends.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID  # noqa: TC003  runtime: Task 4 serializes ImportReport via get_type_hints

from app.kernel.interchange.format import (
    METADATA_NAME,
    ArchiveError,
    ChapterFile,
    EntityFile,
    NovelArchive,
    RelationEdge,
    parse_archive,
    serialize_archive,
    slugify,
)
from app.kernel.interchange.merging import (
    merge_chapters,
    merge_entities,
    merge_relations,
    report_metadata_conflicts,
)
from app.kernel.interchange.prose import (
    export_body_by_chapter,
    join_scene_sequence,
    split_scene_sections,
)
from app.kernel.interchange.report import (
    ARCHIVE,
    Conflict,
    ImportReport,
    Normalization,
    NovelNotFoundError,
)
from app.kernel.interchange.repositories import Chapters, Edges, Entities, Novels, Scenes

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.kernel.interchange.merging import AfterChapterReplace, BeforeChapterReplace
    from app.kernel.interchange.tree import ArchiveTree

__all__ = [
    "Conflict",
    "ImportReport",
    "Normalization",
    "NovelNotFoundError",
    "build_novel_archive",
    "export_novel",
    "import_archive",
    "join_scene_sequence",
    "split_scene_sections",
]


def _metadata(tree: ArchiveTree) -> dict[str, Any]:
    """The raw metadata mapping — parse already validated its values, but
    key *presence* is lost in the dataclasses (an absent key and an explicit
    null parse the same), and presence is what a merge compares."""
    try:
        raw = tree.read_bytes(METADATA_NAME)
    except FileNotFoundError:
        return {}
    document = json.loads(raw)
    return cast("dict[str, Any]", document)


async def build_novel_archive(
    session: AsyncSession, user_id: UUID, novel_id: UUID
) -> tuple[str, NovelArchive]:
    """One owned novel as the shared archive reading: its slug and hub tree.

    This is the one read every export format shares — the ZIP serializes the
    archive, the foreign writers (DOCX, later ePub/PDF) render it — so no
    format re-reads the rows its own way. Scoped to the user; a novel that
    does not exist or belongs to someone else raises `NovelNotFoundError`
    — the scoped absence is one answer.
    """
    novel = await Novels(session, user_id).get(novel_id)
    if novel is None:
        raise NovelNotFoundError(f"novel {novel_id} does not exist for this user")
    chapters = await Chapters(session, user_id).list_for_novel(novel_id)
    # The prose lives on the scenes: each chapter file carries its scene
    # sequence, one `## <title>` section per scene in position order — the
    # archive's scene boundaries are part of the export (design §6.1).
    scenes = await Scenes(session, user_id).list_for_chapters([chapter.id for chapter in chapters])
    prose = export_body_by_chapter(scenes)
    entities = await Entities(session, user_id).list_for_novel(novel_id)
    by_id = {entity.id: entity for entity in entities}
    edges = await Edges(session, user_id).list_for_novel([entity.id for entity in entities])
    archive = NovelArchive(
        title=novel.title,
        author=novel.author,
        genre=novel.genre,
        blurb=novel.blurb,
        language=novel.language,
        chapters=[
            ChapterFile(
                title=chapter.title,
                position=chapter.position,
                body=prose.get(chapter.id, ""),
                id=chapter.id,
                updated=chapter.updated_at,
            )
            for chapter in chapters
        ],
        entities=[
            EntityFile(
                name=entity.name,
                type=entity.type,
                aliases=list(entity.aliases),
                tags=list(entity.tags),
                body=entity.content,
                id=entity.id,
                updated=entity.updated_at,
            )
            for entity in entities
        ],
        relations=[
            RelationEdge(
                from_name=by_id[relation.from_entity_id].name,
                relation_type=relation.relation_type,
                to_name=by_id[relation.to_entity_id].name,
                note=relation.note,
            )
            for relation in edges
        ],
    )
    return slugify(novel.title), archive


async def export_novel(
    session: AsyncSession, user_id: UUID, novel_id: UUID
) -> tuple[str, dict[str, bytes]]:
    """One novel as the interchange format: the title's slug and the files.

    The ZIP/path deliveries of the shared `build_novel_archive` reading;
    signature and behavior are the pre-factor contract the tests pin.
    """
    slug, archive = await build_novel_archive(session, user_id, novel_id)
    return slug, serialize_archive(archive)


async def import_archive(
    session: AsyncSession,
    user_id: UUID,
    tree: ArchiveTree,
    novel_id: UUID | None,
    *,
    before_chapter_replace: BeforeChapterReplace | None = None,
    after_chapter_replace: AfterChapterReplace | None = None,
) -> ImportReport:
    """Import one archive: as a new novel when `novel_id` is None (title
    required, author/genre/blurb/language applied), otherwise merged into the
    existing novel by the spec's eight rules. Commits once, at the end.

    An archive carrying no chapters, no entities and no relations refuses
    outright — a `zip -r` envelope of empty directories must not merge as a
    silent 0/0 success. A novel that does not exist or belongs to someone
    else raises `NovelNotFoundError`.
    """
    archive = parse_archive(tree)
    if not archive.chapters and not archive.entities and not archive.relations:
        raise ArchiveError(ARCHIVE, "the archive carries no chapters, no entities and no relations")

    if novel_id is None:
        if not archive.title.strip():
            raise ArchiveError(METADATA_NAME, "a new novel needs a title")
        # A relations-only archive on the new-novel path would create a
        # title-only novel whose every edge conflicts (no entities to
        # resolve against); refuse it instead of that confusing state.
        # Merging into an existing novel keeps the behavior — edges that
        # resolve are created, the rest reported.
        if archive.relations and not archive.entities:
            raise ArchiveError(
                METADATA_NAME,
                "a new novel with relations needs at least one knowledge entry",
            )
        novel = await Novels(session, user_id).create(
            archive.title,
            author=archive.author,
            genre=archive.genre,
            blurb=archive.blurb,
            language=archive.language,
        )
        report = ImportReport(novel_id=novel.id)
    else:
        novel = await Novels(session, user_id).get(novel_id)
        if novel is None:
            raise NovelNotFoundError(f"novel {novel_id} does not exist for this user")
        report = ImportReport(novel_id=novel.id)
        report_metadata_conflicts(novel, _metadata(tree), report)

    await merge_chapters(
        session,
        user_id,
        novel,
        archive,
        report,
        before_chapter_replace=before_chapter_replace,
        after_chapter_replace=after_chapter_replace,
    )
    names = await merge_entities(session, user_id, novel, archive, report)
    await merge_relations(session, user_id, novel, archive, report, names)
    # The shelf's hero is the last-touched novel, and the chapter write path
    # bumps `novel.updated_at` on every edit. A merge that wrote anything is a
    # touch like any other; one that only confirmed the stock is not.
    wrote = (
        report.chapters_new
        + report.chapters_revised
        + report.entities_new
        + report.entities_revised
        + report.entities_renamed
        + report.relations_created
    )
    if novel_id is not None and wrote:
        novel.updated_at = datetime.now(UTC)
    await session.commit()
    return report
