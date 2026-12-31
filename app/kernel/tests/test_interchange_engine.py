"""The merge engine against the real database: export, merge, refuse, report.

These tests pin the spec's decision loop (match → already-current → revision
guard → apply) over the shared models: the round trip out of and back into the
database mints fresh UUIDs but identical content, re-importing an archive is
idempotent without touching a timestamp, a stale file never overwrites newer
prose, renames ride the foreign keys, unknown types and note-differing edges
are reported conflicts, novel metadata is not applied on merge, and the
WP1 invariant — `search_text` — holds for every
entity the import births or revises.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, select

from app.kernel.content import canonicalize
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.contracts.models import Chapter, Entity, EntityRelation, Novel, Scene
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.interchange import (
    ArchiveError,
    ArchiveTree,
    ChapterFile,
    EntityFile,
    NovelArchive,
    RelationEdge,
    parse_archive,
    serialize_archive,
)
from app.kernel.interchange.demos import demo_tree
from app.kernel.interchange.engine import (
    ImportReport,
    export_novel,
    import_archive,
    split_scene_sections,
)

pytestmark = pytest.mark.usefixtures("schema", "empty_tables")

OWNER = uuid4()
STALE_BASE = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
async def a_user(empty_tables: None) -> None:
    """The users row every user-owned row of this suite reaches."""
    await seed_user(OWNER)


async def _seed_novel() -> UUID:
    """The stock novel: two chapters, two entities, one edge between them."""
    async with Session() as session:
        novel = Novel(
            user_id=OWNER,
            title="Der Wanderer",
            author="E. A. Guest",
            genre="Fantasy",
            blurb="Ein Roman über Wege.",
            language="de",
        )
        session.add(novel)
        await session.flush()
        mira = Entity(
            user_id=OWNER,
            novel_id=novel.id,
            name="Mira",
            type="character",
            content="Jung.\n",
            aliases=["Die Wanderin"],
            tags=["protagonist"],
        )
        emile = Entity(
            user_id=OWNER,
            novel_id=novel.id,
            name="Émile Zola",
            type="character",
            content="Schriftsteller.\n",
            aliases=[],
            tags=[],
        )
        session.add_all([mira, emile])
        await session.flush()
        session.add(
            EntityRelation(
                user_id=OWNER,
                from_entity_id=mira.id,
                to_entity_id=emile.id,
                relation_type="knows",
                note="aus Briefen",
            )
        )
        # The prose lives on scenes now (W4 §5): each chapter is a shell with
        # ONE scene at position 1 carrying its body — the migration's wrap.
        chapter_seeds = (
            ("Ankunft", 0, "Der Regen hörte auf.\n"),
            ("Der Pfad", 1, "Zweiter Teil.\n"),
        )
        for title, position, body in chapter_seeds:
            chapter = Chapter(user_id=OWNER, novel_id=novel.id, title=title, position=position)
            session.add(chapter)
            await session.flush()
            session.add(
                Scene(user_id=OWNER, chapter_id=chapter.id, position=1, title="", body=body)
            )
        await session.commit()
        return novel.id


async def _export(novel_id: UUID) -> tuple[str, dict[str, bytes]]:
    """Export through the engine, the way Task 4's ZIP route will."""
    async with Session() as session:
        return await export_novel(session, OWNER, novel_id)


async def _import(tree: ArchiveTree, novel_id: UUID | None) -> ImportReport:
    """Import through the engine, one transaction, committed."""
    async with Session() as session:
        return await import_archive(session, OWNER, tree, novel_id)


async def _rows(novel_id: UUID) -> tuple[list[Chapter], list[Entity], list[EntityRelation]]:
    """The novel's chapters, entities and edges, read fresh from the database."""
    async with Session() as session:
        chapters = (
            await session.scalars(
                select(Chapter)
                .where(Chapter.novel_id == novel_id, Chapter.user_id == OWNER)
                .order_by(Chapter.position)
            )
        ).all()
        entities = (
            await session.scalars(
                select(Entity)
                .where(Entity.novel_id == novel_id, Entity.user_id == OWNER)
                .order_by(Entity.created_at)
            )
        ).all()
        edges = (
            await session.scalars(
                select(EntityRelation).where(
                    EntityRelation.user_id == OWNER,
                    EntityRelation.from_entity_id.in_([entity.id for entity in entities]),
                )
            )
        ).all()
        return list(chapters), list(entities), list(edges)


async def _novel_row(novel_id: UUID) -> Novel:
    async with Session() as session:
        novel = await session.get(Novel, novel_id)
    assert novel is not None
    return novel


async def _chapters(novel_id: UUID) -> list[Chapter]:
    chapters, _, _ = await _rows(novel_id)
    return chapters


async def _scenes(novel_id: UUID) -> list[Scene]:
    """The novel's scenes, grouped by chapter in position order — the prose
    source the engine reads and writes now (W4 §5)."""
    chapters = await _chapters(novel_id)
    async with Session() as session:
        scenes = (
            await session.scalars(
                select(Scene)
                .where(
                    Scene.chapter_id.in_([chapter.id for chapter in chapters]),
                    Scene.user_id == OWNER,
                )
                .order_by(Scene.chapter_id, Scene.position)
            )
        ).all()
    return list(scenes)


async def _prose(novel_id: UUID) -> dict[UUID, str]:
    """Each chapter's prose as its scenes joined — the engine's convention,
    mirrored here so the assertions read the source the swap moved to."""
    bodies: dict[UUID, list[str]] = {}
    for scene in await _scenes(novel_id):
        bodies.setdefault(scene.chapter_id, []).append(scene.body)
    return {
        chapter_id: "\n\n".join(canonicalize(body, SCENE_PROFILE_ID).text for body in parts)
        for chapter_id, parts in bodies.items()
    }


async def _revise_ankunft(novel_id: UUID, body: str, updated: datetime | None) -> ImportReport:
    """Revise 'Ankunft' (the export's first chapter) through the engine's own
    import path: export the stock, rewrite the file's prose and date, re-import.
    The dated-archive construction the stale-revision pins share."""
    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    revised = archive.chapters[0]  # parsed reading order: "Ankunft" is first
    assert revised.title == "Ankunft"
    revised.body = body
    revised.updated = updated
    return await _import(ArchiveTree(serialize_archive(archive)), novel_id)


async def _stamp_ankunft(novel_id: UUID, moment: datetime) -> None:
    """Set 'Ankunft's shell timestamp to a known instant — the stock's old
    stamp the revision bumps away from."""
    async with Session() as session:
        chapter = await session.scalar(
            select(Chapter).where(Chapter.novel_id == novel_id, Chapter.title == "Ankunft")
        )
        assert chapter is not None
        chapter.updated_at = moment
        await session.commit()


async def _entities(novel_id: UUID) -> list[Entity]:
    _, entities, _ = await _rows(novel_id)
    return entities


async def _novel_count() -> int:
    """How many novels this user owns — the refused path must not add one."""
    async with Session() as session:
        return int(
            await session.scalar(
                select(func.count()).select_from(Novel).where(Novel.user_id == OWNER)
            )
            or 0
        )


async def test_export_then_import_as_new_is_identical(a_user: None) -> None:
    """Export → import as a new novel: same content, all-new UUIDs."""
    novel_id = await _seed_novel()
    slug, files = await _export(novel_id)
    slug_again, files_again = await _export(novel_id)  # byte-stable, edges included
    assert (slug_again, files_again) == (slug, files)
    assert slug == "der-wanderer"

    report = await _import(ArchiveTree(files), None)
    assert report.novel_id != novel_id
    assert report.conflicts == []
    assert report.metadata_conflicts == []

    old_chapters, old_entities, old_edges = await _rows(novel_id)
    new_chapters, new_entities, new_edges = await _rows(report.novel_id)
    assert [c.title for c in new_chapters] == [c.title for c in old_chapters]
    # The prose rides the scenes now: equal chapter prose, each landed chapter
    # reconstructed as ONE scene at position 1 (the archive's wrap).
    old_prose = await _prose(novel_id)
    new_prose = await _prose(report.novel_id)
    assert [new_prose.get(c.id, "") for c in new_chapters] == [
        old_prose.get(c.id, "") for c in old_chapters
    ]
    assert [c.position for c in new_chapters] == [0, 1]
    new_scenes = await _scenes(report.novel_id)
    assert len(new_scenes) == len(new_chapters)
    assert {s.position for s in new_scenes} == {1}
    assert {s.id for s in new_scenes}.isdisjoint({s.id for s in await _scenes(novel_id)})
    assert {c.id for c in new_chapters}.isdisjoint({c.id for c in old_chapters})

    old_by_name = {e.name: e for e in old_entities}
    new_by_name = {e.name: e for e in new_entities}
    assert set(new_by_name) == set(old_by_name)
    for name, new_entity in new_by_name.items():
        old_entity = old_by_name[name]
        assert (new_entity.type, new_entity.content, new_entity.aliases, new_entity.tags) == (
            old_entity.type,
            canonicalize(old_entity.content, "entity-dossier/1", old_entity.name).text,
            old_entity.aliases,
            old_entity.tags,
        )
    assert {e.id for e in new_entities}.isdisjoint({e.id for e in old_entities})

    assert len(new_edges) == len(old_edges) == 1
    edge = new_edges[0]
    new_name_by_id = {e.id: e.name for e in new_entities}
    assert (
        new_name_by_id[edge.from_entity_id],
        new_name_by_id[edge.to_entity_id],
        edge.relation_type,
        edge.note,
    ) == ("Mira", "Émile Zola", "knows", "aus Briefen")

    new_novel = await _novel_row(report.novel_id)
    assert (
        new_novel.title,
        new_novel.author,
        new_novel.genre,
        new_novel.blurb,
        new_novel.language,
    ) == ("Der Wanderer", "E. A. Guest", "Fantasy", "Ein Roman über Wege.", "de")


async def test_reimport_same_archive_is_already_current(a_user: None) -> None:
    """The same archive twice: everything already current, no timestamp moves."""
    novel_id = await _seed_novel()
    _, files = await _export(novel_id)
    before = {c.id: c.updated_at for c in await _chapters(novel_id)}
    before |= {e.id: e.updated_at for e in await _entities(novel_id)}
    novel_before = (await _novel_row(novel_id)).updated_at

    report = await _import(ArchiveTree(files), novel_id)

    assert (report.chapters_new, report.chapters_revised, report.chapters_already_current) == (
        0,
        0,
        2,
    )
    assert (
        report.entities_new,
        report.entities_revised,
        report.entities_renamed,
        report.entities_already_current,
    ) == (0, 0, 0, 2)
    assert (report.relations_created, report.relations_already_current) == (0, 1)
    assert report.conflicts == []
    assert report.metadata_conflicts == []

    after = {c.id: c.updated_at for c in await _chapters(novel_id)}
    after |= {e.id: e.updated_at for e in await _entities(novel_id)}
    assert after == before  # already current writes nothing, bumps nothing
    # Nor does the novel move: the shelf's "last touched" stays true.
    assert (await _novel_row(novel_id)).updated_at == novel_before


async def test_duplicate_entity_id_is_refused_without_touching_stock(a_user: None) -> None:
    """Two entity files claiming one stock id refuse the whole archive at
    parse — no row is revised, no timestamp moves, nothing is created."""
    novel_id = await _seed_novel()
    before = {
        entity.id: (
            entity.name,
            entity.content,
            tuple(entity.aliases),
            tuple(entity.tags),
            entity.updated_at,
        )
        for entity in await _entities(novel_id)
    }
    novel_before = (await _novel_row(novel_id)).updated_at
    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    mira = next(entity for entity in archive.entities if entity.name == "Mira")
    newer = datetime.now(UTC) + timedelta(days=1)
    mira.body = "Von der ersten Datei.\n"
    mira.updated = newer
    archive.entities.append(
        EntityFile(
            name="Zweite Mira",
            type="character",
            aliases=[],
            tags=[],
            body="Von der zweiten Datei.\n",
            id=mira.id,
            updated=newer,
        )
    )

    with pytest.raises(ArchiveError) as raised:
        await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    assert raised.value.path == "kb/zweite-mira.md"
    assert "duplicate entity 'id'" in raised.value.reason
    assert str(mira.id) in raised.value.reason
    assert "kb/mira.md" in raised.value.reason
    after = {
        entity.id: (
            entity.name,
            entity.content,
            tuple(entity.aliases),
            tuple(entity.tags),
            entity.updated_at,
        )
        for entity in await _entities(novel_id)
    }
    assert after == before
    assert (await _novel_row(novel_id)).updated_at == novel_before


async def test_duplicate_chapter_id_is_refused_without_touching_stock(a_user: None) -> None:
    """Two chapter files claiming one stock id refuse the whole archive at
    parse — the chapter's title, prose and timestamp stay byte-unchanged."""
    novel_id = await _seed_novel()
    chapters_before = await _chapters(novel_id)
    prose_before = await _prose(novel_id)
    novel_before = (await _novel_row(novel_id)).updated_at
    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    ankunft = archive.chapters[0]
    newer = datetime.now(UTC) + timedelta(days=1)
    ankunft.title = "Ankunft Geändert"
    ankunft.body = "Von der ersten Datei.\n"
    ankunft.updated = newer
    archive.chapters.append(
        ChapterFile(
            title="Ankunft Zweit",
            position=99,
            body="Von der zweiten Datei.\n",
            id=ankunft.id,
            updated=newer,
        )
    )

    with pytest.raises(ArchiveError) as raised:
        await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    assert raised.value.path == "chapters/99-ankunft-zweit.md"
    assert "duplicate chapter 'id'" in raised.value.reason
    assert str(ankunft.id) in raised.value.reason
    assert "chapters/00-ankunft-geandert.md" in raised.value.reason
    assert [
        (chapter.id, chapter.title, chapter.position, chapter.updated_at)
        for chapter in await _chapters(novel_id)
    ] == [
        (chapter.id, chapter.title, chapter.position, chapter.updated_at)
        for chapter in chapters_before
    ]
    assert await _prose(novel_id) == prose_before
    assert (await _novel_row(novel_id)).updated_at == novel_before


async def test_merge_with_writes_moves_the_novel_timestamp(a_user: None) -> None:
    """A merge that writes leaves the novel the most recently touched one.

    The start page's hero reads `novel.updated_at`; the chapter write path
    bumps it on every edit, so an import that adds a row must bump it too —
    otherwise the book the user just merged into is not the one the shelf
    offers to continue.
    """
    novel_id = await _seed_novel()
    async with Session() as session:
        novel = await session.get(Novel, novel_id)
        assert novel is not None
        novel.updated_at = STALE_BASE
        await session.commit()

    report = await _import(ArchiveTree({"chapters/neu.md": b"Eine neue Zeile.\n"}), novel_id)

    assert report.chapters_new == 1
    assert (await _novel_row(novel_id)).updated_at > STALE_BASE


async def test_stale_revision_is_refused(a_user: None) -> None:
    """A file older than the stock row never overwrites newer prose."""
    novel_id = await _seed_novel()
    async with Session() as session:
        chapter = await session.scalar(
            select(Chapter).where(Chapter.novel_id == novel_id, Chapter.title == "Ankunft")
        )
        assert chapter is not None
        chapter.updated_at = STALE_BASE
        await session.commit()

    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    stale = archive.chapters[0]  # parsed reading order: "Ankunft" is first
    assert stale.title == "Ankunft"
    stale.body = "Umgeschrieben.\n"
    stale.updated = STALE_BASE - timedelta(days=1)
    files = serialize_archive(archive)

    report = await _import(ArchiveTree(files), novel_id)

    assert report.chapters_new == 0 and report.chapters_revised == 0
    assert report.chapters_already_current == 1
    assert len(report.conflicts) == 1
    conflict = report.conflicts[0]
    assert conflict.file == "chapters/00-ankunft.md"  # the archive path, not the title
    assert conflict.code == "stale_revision"
    assert set(conflict.params) == {"file_updated", "stock_updated"}
    assert "stale" in conflict.reason

    fresh = await _chapters(novel_id)
    prose = await _prose(novel_id)
    assert prose[fresh[0].id] == "Der Regen hörte auf."  # canonical-unchanged
    assert fresh[0].title == "Ankunft"


async def test_newer_file_revision_applies(a_user: None) -> None:
    """A file not older than the stock row revises title and body."""
    novel_id = await _seed_novel()
    async with Session() as session:
        chapter = await session.scalar(
            select(Chapter).where(Chapter.novel_id == novel_id, Chapter.title == "Ankunft")
        )
        assert chapter is not None
        chapter.updated_at = STALE_BASE
        await session.commit()

    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    revised = archive.chapters[0]
    revised.body = "Umgeschrieben.\n"
    revised.updated = STALE_BASE  # equal counts: not older than the row
    files = serialize_archive(archive)

    report = await _import(ArchiveTree(files), novel_id)

    assert report.chapters_revised == 1 and report.chapters_new == 0
    assert report.conflicts == []
    fresh = await _chapters(novel_id)
    prose = await _prose(novel_id)
    assert prose[fresh[0].id] == "Umgeschrieben."
    assert fresh[0].title == "Ankunft"
    # A revision reconstructs the chapter as ONE scene carrying the file's prose.
    revised_scenes = [s for s in await _scenes(novel_id) if s.chapter_id == fresh[0].id]
    assert len(revised_scenes) == 1
    assert revised_scenes[0].body == "Umgeschrieben."


async def test_a_revision_bumps_the_chapter_timestamp_and_ages_older_files(
    a_user: None,
) -> None:
    """The revision's explicit ``chapter.updated_at`` bump is load-bearing: the
    export's ``updated`` frontmatter and the stale-revision guard read it. After
    a revision through the import path, a file dated NEWER than the original
    stock but OLDER than the revision is stale. Without the bump the shell would
    still carry the stock's old stamp and accept that file — this pin refuses it.
    """
    novel_id = await _seed_novel()
    await _stamp_ankunft(novel_id, STALE_BASE)

    report = await _revise_ankunft(novel_id, "Erste Überarbeitung.\n", STALE_BASE)
    assert report.chapters_revised == 1

    # The bump happened: the shell's stamp advanced past the stock's old instant.
    fresh = await _chapters(novel_id)
    ankunft = next(c for c in fresh if c.title == "Ankunft")
    assert ankunft.updated_at > STALE_BASE

    # A file dated BETWEEN the stock's old stamp and the revision's bump: newer
    # than STALE_BASE, older than the revision. The guard must refuse it as stale
    # and the revision's prose must stand. (Deleted bump → the shell still reads
    # STALE_BASE, this file is newer, and the merge would wrongly apply it.)
    older = await _revise_ankunft(novel_id, "Ältere Fassung.\n", STALE_BASE + timedelta(days=1))
    assert older.chapters_revised == 0 and older.chapters_new == 0
    assert len(older.conflicts) == 1
    assert older.conflicts[0].code == "stale_revision"
    prose = await _prose(novel_id)
    assert prose[ankunft.id] == "Erste Überarbeitung."


async def test_a_file_current_with_the_revision_still_applies(a_user: None) -> None:
    """The bump's positive twin: a file dated AT the revision's own stamp (equal
    counts as not older) still revises — the guard refuses only OLDER files, so
    the bump ages stale files out without freezing the chapter against current
    ones."""
    novel_id = await _seed_novel()
    await _stamp_ankunft(novel_id, STALE_BASE)

    report = await _revise_ankunft(novel_id, "Erste Überarbeitung.\n", STALE_BASE)
    assert report.chapters_revised == 1
    fresh = await _chapters(novel_id)
    ankunft = next(c for c in fresh if c.title == "Ankunft")
    revision_stamp = ankunft.updated_at

    # A file dated at the revision's stamp: not older → accepted, prose moves on.
    current = await _revise_ankunft(novel_id, "Zweite Überarbeitung.\n", revision_stamp)
    assert current.chapters_revised == 1
    assert current.conflicts == []
    prose = await _prose(novel_id)
    assert prose[ankunft.id] == "Zweite Überarbeitung."


async def test_bare_chapter_file_imports(a_user: None) -> None:
    """A hand-dropped file with no frontmatter and no index entry imports."""
    novel_id = await _seed_novel()
    files = {
        "chapters/ein-nachtstück.md": b"Zwei Uhr nachts.\n",
        "chapters/epilog.md": b"Und war gut.\n",
    }

    report = await _import(ArchiveTree(files), novel_id)

    assert report.chapters_new == 2
    assert report.conflicts == []
    fresh = await _chapters(novel_id)
    assert [c.position for c in fresh] == [0, 1, 2, 3]  # appended after the last stock position
    assert [c.title for c in fresh[2:]] == ["ein nachtstück", "epilog"]  # filename order, stems
    prose = await _prose(novel_id)
    assert prose[fresh[2].id] == "Zwei Uhr nachts."
    # Each hand-dropped chapter landed as one scene carrying its file's prose.
    assert prose[fresh[3].id] == "Und war gut."
    landed_scenes = [
        s for s in await _scenes(novel_id) if s.chapter_id in {fresh[2].id, fresh[3].id}
    ]
    assert len(landed_scenes) == 2
    assert {s.position for s in landed_scenes} == {1}


async def test_export_joins_a_chapters_scenes_in_position_order(a_user: None) -> None:
    """A chapter's scenes reach the archive as a scene sequence: position
    order, each scene under its ``##`` heading. ``---`` stays inside its
    scene; a single untitled scene remains the plain-body archive shape."""
    novel_id = await _seed_novel()
    async with Session() as session:
        chapter = await session.scalar(
            select(Chapter).where(Chapter.novel_id == novel_id, Chapter.title == "Ankunft")
        )
        assert chapter is not None
        # Two scenes, inserted out of position order: the join walks position.
        await session.execute(delete(Scene).where(Scene.chapter_id == chapter.id))
        session.add_all(
            [
                Scene(
                    user_id=OWNER, chapter_id=chapter.id, position=2, title="", body="Zweite Szene."
                ),
                Scene(
                    user_id=OWNER, chapter_id=chapter.id, position=1, title="", body="Erste Szene."
                ),
            ]
        )
        await session.commit()

    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    ankunft = next(c for c in archive.chapters if c.title == "Ankunft")
    assert ankunft.body == "##\n\nErste Szene.\n\n##\n\nZweite Szene."


async def test_a_chapter_body_splits_into_scenes_at_double_hash(a_user: None) -> None:
    """`## <title>` opens a scene, a bare `##` an untitled one, and `---`
    stays inside the scene as a thematic break."""
    novel_id = await _seed_novel()
    body = b"## Scene 1: Start\n\nErste.\n\n---\n\nZweite.\n\n## Scene 2\n\nDritte.\n"
    await _import(ArchiveTree({"chapters/neu.md": body}), novel_id)

    scenes = await _scenes(novel_id)
    titled = sorted((s for s in scenes if s.title), key=lambda s: s.position)
    assert [(s.position, s.title, s.body) for s in titled] == [
        (1, "Scene 1: Start", "Erste.\n\n---\n\nZweite."),
        (2, "Scene 2", "Dritte."),
    ]


async def test_content_before_the_first_heading_is_an_untitled_scene(a_user: None) -> None:
    novel_id = await _seed_novel()
    await _import(ArchiveTree({"chapters/neu.md": b"Vorwort.\n\n## Eins\n\nText.\n"}), novel_id)
    chapter = next(c for c in await _chapters(novel_id) if c.title == "neu")
    scenes = sorted(
        (s for s in await _scenes(novel_id) if s.chapter_id == chapter.id),
        key=lambda s: s.position,
    )
    assert [(s.title, s.body) for s in scenes] == [("", "Vorwort."), ("Eins", "Text.")]


async def test_a_single_titled_scene_exports_with_its_heading(a_user: None) -> None:
    novel_id = await _seed_novel()
    await _import(ArchiveTree({"chapters/neu.md": b"## Eins\n\nText.\n"}), novel_id)
    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    chapter = next(c for c in archive.chapters if c.title == "neu")
    assert chapter.body == "## Eins\n\nText."


async def test_a_split_scene_body_round_trips_lists_through_the_archive(
    a_user: None,
) -> None:
    """A chapter body's nested list lands as one scene, exports the same
    canonical sequence, and a re-import moves nothing."""
    novel_id = await _seed_novel()
    report = await _import(
        ArchiveTree({"chapters/neu.md": b"## Szene\n\n- eins\n    - zwei"}),
        novel_id,
    )
    assert report.conflicts == []
    chapter = next(c for c in await _chapters(novel_id) if c.title == "neu")
    scenes = sorted(
        (scene for scene in await _scenes(novel_id) if scene.chapter_id == chapter.id),
        key=lambda scene: scene.position,
    )
    # Tight input nests `- zwei` directly under `- eins`; the stored body is
    # the serializer's canonical loose form. The blank line is the serializer's
    # block separation between the item's paragraph and its nested list — the
    # renderer still draws one nested list, not a data change.
    assert [(scene.title, scene.body) for scene in scenes] == [("Szene", "- eins\n\n    - zwei")]

    _, files = await _export(novel_id)
    exported = next(c for c in parse_archive(ArchiveTree(files)).chapters if c.title == "neu")
    assert exported.body == "## Szene\n\n- eins\n\n    - zwei"

    again = await _import(ArchiveTree(files), novel_id)
    assert (again.chapters_new, again.chapters_revised) == (0, 0)
    assert again.chapters_already_current == len(await _chapters(novel_id))
    _, files_again = await _export(novel_id)
    assert files_again == files


def test_the_dead_signal_demo_chapter_seven_is_two_scenes() -> None:
    archive = parse_archive(demo_tree("dead-signal"))
    chapter = next(c for c in archive.chapters if c.title == "Katharsis")
    assert [title for title, _ in split_scene_sections(chapter.body)] == [
        "Scene 1: Showdown Nevada-Array",
        "Scene 2: Verdampfung des Hauptlabors",
    ]


async def test_import_reports_every_degraded_construct(a_user: None) -> None:
    """A degradation is a normalization, never a conflict: the report names
    the file, the surface and what the construct became."""
    novel_id = await _seed_novel()
    report = await _import(
        ArchiveTree(
            {
                "chapters/neu.md": b"## Eins\n\n### Tief\n\n[Link](https://example.com)\n",
                "kb/mira.md": (
                    b"---\ntype: character\nname: Mira\n---\n\n# Mira\n\n![alt](x.png)\n"
                ),
            }
        ),
        novel_id,
    )
    assert report.conflicts == []
    assert [(n.surface, n.construct, n.action) for n in report.normalizations] == [
        ("scene", "heading", "paragraph"),
        ("scene", "link", "link_text"),
        ("entity", "image", "alt_text"),
        ("entity", "heading", "dropped"),
    ]
    assert {n.file for n in report.normalizations} == {"chapters/neu.md", "kb/mira.md"}


async def test_a_revision_replaces_the_scenes_with_the_file_sequence(
    a_user: None,
) -> None:
    """A revised chapter takes the file's own scene sequence; a plain body
    stays one untitled scene."""
    novel_id = await _seed_novel()
    async with Session() as session:
        chapter = await session.scalar(
            select(Chapter).where(Chapter.novel_id == novel_id, Chapter.title == "Ankunft")
        )
        assert chapter is not None
        chapter.updated_at = STALE_BASE
        await session.execute(delete(Scene).where(Scene.chapter_id == chapter.id))
        session.add_all(
            [
                Scene(user_id=OWNER, chapter_id=chapter.id, position=1, title="", body="Eins."),
                Scene(user_id=OWNER, chapter_id=chapter.id, position=2, title="", body="Zwei."),
            ]
        )
        await session.commit()

    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    revised = next(c for c in archive.chapters if c.title == "Ankunft")
    revised.body = "Neu geschrieben.\n"
    revised.updated = STALE_BASE  # equal counts: not older than the row
    report = await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    assert report.chapters_revised == 1
    fresh = await _chapters(novel_id)
    ankunft = next(c for c in fresh if c.title == "Ankunft")
    scenes = [s for s in await _scenes(novel_id) if s.chapter_id == ankunft.id]
    assert len(scenes) == 1
    assert scenes[0].position == 1
    assert scenes[0].body == "Neu geschrieben."


async def test_entity_rename_is_applied_and_reported(a_user: None) -> None:
    """An id-matched entity with a new name is renamed; its edges ride along."""
    novel_id = await _seed_novel()
    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    mira = next(entity for entity in archive.entities if entity.name == "Mira")
    mira.name = "Mira Winter"
    files = serialize_archive(archive)

    report = await _import(ArchiveTree(files), novel_id)

    assert report.entities_renamed == 1
    assert report.entities_revised == 0 and report.entities_new == 0

    chapters, entities, edges = await _rows(novel_id)
    assert len(chapters) == 2
    assert sorted(e.name for e in entities) == ["Mira Winter", "Émile Zola"]
    mira_row = next(e for e in entities if e.name == "Mira Winter")
    assert len(edges) == 1  # the FK edges are intact, same count
    assert edges[0].from_entity_id == mira_row.id


async def test_unknown_entity_type_is_a_conflict(a_user: None) -> None:
    """A type outside the vocabulary is a conflict; nothing is created."""
    novel_id = await _seed_novel()
    archive = NovelArchive(
        title="Der Wanderer",  # stock title: no metadata noise in this test
        entities=[
            EntityFile(name="Smaug", type="dragon", aliases=[], tags=[], body="Ein Drache.\n")
        ],
    )

    report = await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    assert report.entities_new == 0
    assert len(report.conflicts) == 1
    assert report.conflicts[0].file == "kb/smaug.md"  # the archive path (parse-stamped)
    assert report.conflicts[0].code == "unknown_type"
    assert report.conflicts[0].params == {"type": "dragon"}
    assert "dragon" in report.conflicts[0].reason
    _, entities, _ = await _rows(novel_id)
    assert sorted(e.name for e in entities) == ["Mira", "Émile Zola"]  # nothing created


async def test_type_discrepancy_is_a_conflict(a_user: None) -> None:
    """An id-matched entity whose type differs is skipped, not rewritten."""
    novel_id = await _seed_novel()
    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    mira = next(entity for entity in archive.entities if entity.name == "Mira")
    mira.type = "location"  # stock says character; everything else identical
    files = serialize_archive(archive)

    report = await _import(ArchiveTree(files), novel_id)

    assert report.entities_new == 0 and report.entities_revised == 0
    assert report.entities_renamed == 0 and report.entities_already_current == 1
    assert len(report.conflicts) == 1
    assert report.conflicts[0].file == "kb/mira.md"  # the archive path, not the name
    assert report.conflicts[0].code == "type_discrepancy"
    assert report.conflicts[0].params == {"file_type": "location", "stock_type": "character"}
    assert "type" in report.conflicts[0].reason

    _, entities, edges = await _rows(novel_id)
    mira_row = next(e for e in entities if e.name == "Mira")
    assert mira_row.type == "character"  # row unchanged
    assert mira_row.content == "Jung.\n"
    assert len(edges) == 1


async def test_edges_are_create_only(a_user: None) -> None:
    """Identical edge is already current; a note difference and an absent
    target are conflicts; nothing is ever rewritten or silently dropped."""
    novel_id = await _seed_novel()
    archive = NovelArchive(
        title="Der Wanderer",
        relations=[
            RelationEdge(
                from_name="Mira", relation_type="knows", to_name="Émile Zola", note="aus Briefen"
            ),
            RelationEdge(
                from_name="Mira", relation_type="knows", to_name="Émile Zola", note="ANDERS"
            ),
            RelationEdge(from_name="Émile Zola", relation_type="mentors", to_name="Caspar"),
        ],
    )

    report = await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    assert (report.relations_created, report.relations_already_current) == (0, 1)
    assert len(report.conflicts) == 2
    reasons = [c.reason for c in report.conflicts]
    assert any("ANDERS" in reason or "note" in reason for reason in reasons)
    differing = next(c for c in report.conflicts if c.code == "edge_note_differs")
    assert differing.params == {"edge": "Mira -knows-> Émile Zola"}
    absent = next(c for c in report.conflicts if "mentors" in c.file)
    assert absent.file == "Émile Zola -mentors-> Caspar"  # the conflict names the edge
    assert absent.code == "edge_target_missing"
    assert absent.params == {"name": "Caspar"}

    _, _, edges = await _rows(novel_id)
    assert len(edges) == 1  # nothing created
    assert edges[0].note == "aus Briefen"  # never an unguarded overwrite


async def test_merge_does_not_touch_novel_metadata(a_user: None) -> None:
    """On merge, differing metadata fields are reported and never applied."""
    novel_id = await _seed_novel()
    archive = NovelArchive(
        title="Anderer Titel",
        genre="Sci-Fi",
        chapters=[ChapterFile(title="Ankunft", position=0, body="Der Regen hörte auf.\n")],
    )

    report = await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    assert report.metadata_conflicts == ["title", "genre"]
    assert [c.file for c in report.conflicts if c.file == "metadata.json"] == [
        "metadata.json",
        "metadata.json",
    ]
    assert [c.code for c in report.conflicts] == ["metadata_differs", "metadata_differs"]
    assert [c.params for c in report.conflicts] == [{"field": "title"}, {"field": "genre"}]
    novel = await _novel_row(novel_id)
    assert novel.title == "Der Wanderer"  # the row is unchanged
    assert novel.genre == "Fantasy"  # the archive's "Sci-Fi" was not applied
    assert novel.author == "E. A. Guest"
    assert report.chapters_new == 1  # the archive's one chapter still imports (no id)


async def test_new_novel_applies_metadata(a_user: None) -> None:
    """The new-novel path applies title, author, genre, blurb and language."""
    archive = NovelArchive(
        title="Dead Signal",
        author="J. Autorin",
        genre="Sci-Fi",
        blurb="Ein Signal ohne Absender.",
        language="en",
        chapters=[ChapterFile(title="Ankunft", position=1, body="Das Quellen band.\n")],
        entities=[EntityFile(name="Vega", type="location", aliases=[], tags=[], body="Station.\n")],
    )

    report = await _import(ArchiveTree(serialize_archive(archive)), None)

    novel = await _novel_row(report.novel_id)
    assert novel.title == "Dead Signal"
    assert novel.author == "J. Autorin"
    assert novel.genre == "Sci-Fi"
    assert novel.blurb == "Ein Signal ohne Absender."
    assert novel.language == "en"
    assert report.chapters_new == 1 and report.entities_new == 1
    assert report.conflicts == []


async def test_import_maintains_search_text(a_user: None) -> None:
    """New and content-changed entities carry search_text; an already-current
    entity is untouched, sentinel search text and all."""
    novel_id = await _seed_novel()
    async with Session() as session:
        mira = await session.scalar(
            select(Entity).where(Entity.novel_id == novel_id, Entity.name == "Mira")
        )
        assert mira is not None
        mira.search_text = "sentinel"
        await session.commit()
    mira_updated_at = next(
        entity for entity in await _entities(novel_id) if entity.name == "Mira"
    ).updated_at

    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    archive.entities.append(
        EntityFile(
            name="Caspar", type="location", aliases=["Der See"], tags=["ort"], body="Ein See.\n"
        )
    )
    emile = next(entity for entity in archive.entities if entity.name == "Émile Zola")
    emile.body = "Schriftsteller und Mentor.\n"
    report = await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    assert (report.entities_new, report.entities_revised, report.entities_already_current) == (
        1,
        1,
        1,
    )
    assert report.relations_already_current == 1

    _, entities, _ = await _rows(novel_id)
    by_name = {e.name: e for e in entities}

    caspar = by_name["Caspar"]
    assert caspar.search_text == "Caspar Der See ort"

    emile_row = by_name["Émile Zola"]
    assert emile_row.search_text == "Émile Zola"

    mira_row = by_name["Mira"]
    assert mira_row.search_text == "sentinel"
    assert mira_row.updated_at == mira_updated_at


async def test_empty_archive_is_refused(a_user: None) -> None:
    """A `zip -r` envelope — directories, no chapters, no entities, no
    relations — refuses on both paths instead of merging as a silent 0/0
    success. An archive that carries at least one of the three imports."""
    novel_id = await _seed_novel()
    envelope = ArchiveTree(
        {
            "metadata.json": '{"title": "Leere Hülle"}\n'.encode(),
            "chapters/.keep": b"",
            "kb/.keep": b"",
        }
    )

    with pytest.raises(ArchiveError):
        await _import(envelope, None)
    with pytest.raises(ArchiveError):
        await _import(envelope, novel_id)

    assert await _novel_count() == 1  # the refused new-novel path created nothing
    chapters, entities, _ = await _rows(novel_id)
    assert len(chapters) == 2 and len(entities) == 2


async def test_an_alias_is_never_an_identity(a_user: None) -> None:
    """Rule 1 matches id, else exact casefold NAME: an id-less file named as
    an existing entity's alias is a new entity, never a silent overwrite of
    the canon row it merely points at."""
    novel_id = await _seed_novel()
    archive = NovelArchive(
        title="Der Wanderer",
        entities=[
            EntityFile(name="Die Wanderin", type="character", aliases=[], tags=[], body="Neu.\n")
        ],
    )

    report = await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    assert report.entities_new == 1
    assert report.entities_renamed == 0 and report.entities_revised == 0
    assert report.conflicts == []

    _, entities, _ = await _rows(novel_id)
    mira = next(e for e in entities if e.name == "Mira")
    assert mira.content == "Jung.\n"  # the canon row is untouched
    wanderin = next(e for e in entities if e.name == "Die Wanderin")
    assert wanderin.id != mira.id


async def test_rename_refreshes_the_name_index(a_user: None) -> None:
    """After the rename applies, the file's own name-based edges resolve
    against the new name; the old name stops resolving — an edge still
    spelling it is a reported absence, never a silent fold."""
    novel_id = await _seed_novel()
    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    mira = next(entity for entity in archive.entities if entity.name == "Mira")
    mira.name = "Mira Winter"
    archive.relations.append(
        RelationEdge(
            from_name="Émile Zola",
            relation_type="mentors",
            to_name="Mira Winter",
            note="aus Briefen",
        )
    )
    report = await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    assert report.entities_renamed == 1
    assert report.relations_created == 1  # the new-name edge resolved and was created
    assert len(report.conflicts) == 1
    stale = report.conflicts[0]  # the export's edge still spells the old name
    assert stale.file == "Mira -knows-> Émile Zola"
    assert stale.code == "edge_target_missing"
    assert stale.params == {"name": "Mira"}
    assert "does not name" in stale.reason

    _, _, edges = await _rows(novel_id)
    assert len(edges) == 2


async def test_a_renamed_row_s_old_name_does_not_resurrect_it(a_user: None) -> None:
    """The stale-key regression: once the rename applies, a second id-less
    file spelling the old name is a NEW entity — not the renamed row folded
    back through a key the index no longer holds."""
    novel_id = await _seed_novel()
    _, files = await _export(novel_id)
    archive = parse_archive(ArchiveTree(files))
    mira = next(entity for entity in archive.entities if entity.name == "Mira")
    mira.name = "Mira Winter"
    archive.entities.append(
        EntityFile(name="Mira", type="character", aliases=[], tags=[], body="Die Alte.\n")
    )
    report = await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    assert report.entities_renamed == 1 and report.entities_new == 1

    _, entities, _ = await _rows(novel_id)
    assert sorted(e.name for e in entities) == ["Mira", "Mira Winter", "Émile Zola"]
    winter = next(e for e in entities if e.name == "Mira Winter")
    assert winter.content == "Jung."  # the renamed row kept its own body
    resurrected = next(e for e in entities if e.name == "Mira")
    assert resurrected.content == "Die Alte."  # the new row carries the second file
    assert resurrected.id != winter.id


async def test_index_disagreement_on_a_new_file_is_reported(a_user: None) -> None:
    """A hand-written file whose frontmatter position disagrees with the
    metadata index still imports (frontmatter wins for placement) and the
    disagreement is a reported conflict naming the archive path."""
    novel_id = await _seed_novel()
    files = {
        "metadata.json": (
            b'{"title": "Der Wanderer", "chapters": [{"file": "chapters/neu.md", "position": 1}]}'
        ),
        "chapters/neu.md": b"---\ntitle: Neu\nposition: 7\n---\n\nSieben.\n",
    }

    report = await _import(ArchiveTree(files), novel_id)

    assert report.chapters_new == 1  # the file imports regardless
    assert len(report.conflicts) == 1
    conflict = report.conflicts[0]
    assert conflict.file == "chapters/neu.md"  # the conflict carries the archive path
    assert conflict.code == "position_disagree"
    assert conflict.params == {"index_position": "1", "file_position": "7"}
    assert "1" in conflict.reason and "7" in conflict.reason

    fresh = await _chapters(novel_id)
    assert [c.position for c in fresh] == [0, 1, 2]  # appended after the stock
    assert fresh[2].title == "Neu"


async def test_edges_only_archive_is_not_refused(a_user: None) -> None:
    """No chapters, no entities — but relations: the widened refusal keeps
    only truly empty archives out; a resolvable edges-only archive merges."""
    novel_id = await _seed_novel()
    archive = NovelArchive(
        title="Der Wanderer",
        relations=[
            RelationEdge(
                from_name="Émile Zola",
                relation_type="mentors",
                to_name="Mira",
                note="aus Briefen",
            )
        ],
    )

    report = await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    assert report.relations_created == 1
    assert report.conflicts == []
    _, _, edges = await _rows(novel_id)
    assert len(edges) == 2


async def test_missing_or_foreign_novel_is_a_lookup_error(a_user: None) -> None:
    """The scoped absence is one answer: export and merge-import on a novel
    that is missing or belongs to someone else raise LookupError."""
    novel_id = await _seed_novel()
    other = uuid4()
    await seed_user(other)
    async with Session() as session:
        foreign = Novel(user_id=other, title="Fremd")
        session.add(foreign)
        await session.commit()
        foreign_id = foreign.id

    async with Session() as session:
        with pytest.raises(LookupError):
            await export_novel(session, OWNER, uuid4())  # missing
        with pytest.raises(LookupError):
            await export_novel(session, other, novel_id)  # another user's
    chapter_tree = ArchiveTree({"chapters/neu.md": b"Text.\n"})  # non-empty: passes the refusal
    async with Session() as session:
        with pytest.raises(LookupError):
            await import_archive(session, OWNER, chapter_tree, uuid4())  # missing
        with pytest.raises(LookupError):
            await import_archive(session, OWNER, chapter_tree, foreign_id)  # another user's

    assert await _novel_count() == 1  # this user's one novel; nothing was created


async def test_relations_only_archive_refused_on_new_novel_path(a_user: None) -> None:
    """A relations-only archive on the new-novel path refuses instead of
    creating a title-only novel whose every edge conflicts (#347)."""
    archive = NovelArchive(
        title="Der Wanderer",
        relations=[
            RelationEdge(from_name="Mira", relation_type="knows", to_name="Émile", note=None),
        ],
    )
    tree = ArchiveTree(serialize_archive(archive))

    with pytest.raises(ArchiveError):
        await _import(tree, None)


async def test_id_bearing_entity_file_runs_before_id_less(a_user: None) -> None:
    """An id-less file spelling an old name cannot revise a row that a later
    rename then overwrites silently (#346): id-bearing files run first."""
    novel_id = await _seed_novel()
    # Rename Mira -> Mira2 via an id-bearing file, carrying a body change.
    mira_id = (await _entities(novel_id))[0].id  # Mira is first
    archive = NovelArchive(
        title="Der Wanderer",
        entities=[
            EntityFile(
                name="Mira2",
                type="character",
                aliases=[],
                tags=[],
                body="Renamed.\n",
                id=mira_id,
            ),
            # id-less file still spelling the old name: must NOT fold into Mira.
            EntityFile(name="Mira", type="character", aliases=[], tags=[], body="Stale spell.\n"),
        ],
    )
    report = await _import(ArchiveTree(serialize_archive(archive)), novel_id)

    names = [entity.name for entity in (await _entities(novel_id))]
    assert "Mira2" in names
    # The id-less "Mira" is a new entity, not a silent overwrite of Mira2.
    assert names.count("Mira") == 1
    assert report.entities_renamed == 1
    assert report.entities_new == 1


# (uses the existing _entities helper above)


async def test_the_dead_signal_demo_imports_canonical(a_user: None) -> None:
    """The bundled demo through the real import path in an isolated database:
    the scene sequence splits, every stored body is canonical, and the entity
    duplicate H1s are reported and gone. This is the demo path's evidence; a
    dev database re-seed is operational, not code."""
    report = await _import(demo_tree("dead-signal"), None)
    assert report.conflicts == []

    chapters = await _chapters(report.novel_id)
    katharsis = next(chapter for chapter in chapters if chapter.title == "Katharsis")
    scenes = sorted(
        (scene for scene in await _scenes(report.novel_id) if scene.chapter_id == katharsis.id),
        key=lambda scene: scene.position,
    )
    assert [scene.title for scene in scenes] == [
        "Scene 1: Showdown Nevada-Array",
        "Scene 2: Verdampfung des Hauptlabors",
    ]
    for scene in scenes:
        assert scene.body == canonicalize(scene.body, SCENE_PROFILE_ID).text
        assert not any(line.startswith("## ") for line in scene.body.splitlines())
    assert "The shuttle lifted off from Basin City at dawn." in scenes[0].body
    assert "Horizon Station appeared on the sensors after three days." in scenes[1].body
    assert "---" in scenes[1].body.splitlines()

    entities = await _entities(report.novel_id)
    assert len(entities) == 18
    for entity in entities:
        assert entity.content == canonicalize(entity.content, "entity-dossier/1", entity.name).text
        assert not entity.content.startswith(f"# {entity.name}\n")
    basin = next(entity for entity in entities if entity.name == "Basin City")
    assert "A small mining town in Nevada" in basin.content
    assert any(
        normalization.construct == "heading" and normalization.action == "dropped"
        for normalization in report.normalizations
    )
