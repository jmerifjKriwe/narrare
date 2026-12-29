"""The one-time content normalizer: planning, diff report and write path."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session as OrmSession

from app.kernel.db import testsupport

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator

DATABASE = testsupport.test_database()
os.environ["NARRE_DATABASE_URL"] = testsupport.url_for(DATABASE)

from app.kernel.contracts.models import Chapter, Entity, Novel, Scene  # noqa: E402
from app.kernel.db.session import Session  # noqa: E402
from scripts import normalize_content  # noqa: E402
from scripts.normalize_content import (  # noqa: E402
    Change,
    build_parser,
    entity_change,
    format_change,
    plan_changes,
    scene_change,
)


def _scene(body: str, *, title: str = "") -> Scene:
    return Scene(
        user_id=uuid4(),
        chapter_id=uuid4(),
        position=1,
        title=title,
        body=body,
    )


def _entity(name: str, content: str) -> Entity:
    return Entity(
        user_id=uuid4(),
        novel_id=uuid4(),
        name=name,
        type="character",
        content=content,
        aliases=[],
        tags=[],
    )


def test_a_canonical_scene_is_unchanged() -> None:
    assert scene_change(_scene("Erster Absatz.\n\n**Fett**.\n\n---")) is None


def test_a_scene_change_normalizes_and_reports_structural_headings() -> None:
    change = scene_change(_scene("## Szene 1\n\n**Fett**", title="Ankunft"))
    assert change is not None
    assert change.after == "Szene 1\n\n**Fett**"
    assert change.structural_headings == ("## Szene 1",)


def test_a_scene_change_uses_the_active_profile_and_keeps_lists() -> None:
    assert scene_change(_scene("- eins\n- zwei")) is None
    change = scene_change(_scene("- eins\n    - zwei"))
    assert change is not None
    assert change.after == "- eins\n\n    - zwei"


def test_an_entity_change_drops_the_duplicate_title() -> None:
    change = entity_change(_entity("Mira", "# Mira\n\n![alt](x.png)"))
    assert change is not None
    assert change.after == "alt"


def test_plan_changes_puts_scenes_before_entities() -> None:
    changes = plan_changes(
        [_scene("## Heading")],
        [_entity("Mira", "# Mira\n\nBody.")],
    )
    assert [change.kind for change in changes] == ["scene", "entity"]


def test_the_diff_report_names_both_sides() -> None:
    change = Change(
        kind="scene",
        row_id=uuid4(),
        label="Ankunft",
        before="## Szene 1\n\nText.",
        after="Szene 1\n\nText.",
        structural_headings=("## Szene 1",),
    )
    report = format_change(change)
    assert "still carries structural scene headings" in report
    assert "from-file" not in report
    assert report.startswith("scene ")
    assert "-## Szene 1" in report
    assert "+Szene 1" in report


def test_the_cli_is_a_dry_run_unless_write_is_given() -> None:
    parser = build_parser()
    assert parser.parse_args([]).write is False
    assert parser.parse_args(["--write"]).write is True


@pytest.fixture(scope="session")
def normalizer_schema() -> Iterator[None]:
    """The run's test database, rebuilt from the models for the write tests.

    ``scripts/tests`` has no conftest of its own; app/conftest.py names the
    same per-run database in a full run, while ``just test-file`` collects this
    module alone. The module names it before the session module reads its URL
    at import, then ensures and rebuilds it here like the suites under ``app/``.
    Attached runs refuse before touching the database, because the live
    instance's one database is never reset. A standalone run drops the database
    it created on teardown; in a full run app/conftest.py's session finish owns
    the drop.
    """
    from asyncio import run

    from app.kernel.db.init import reset_schema

    testsupport.require_unattached("the normalizer write tests")
    testsupport.ensure_database(DATABASE)
    run(reset_schema(testsupport.url_for(DATABASE)))
    yield
    if "app.conftest" not in sys.modules:
        testsupport.drop_run_databases()


@pytest.fixture
async def owner(normalizer_schema: None) -> UUID:
    """A clean users row for the rows a normalizer test stores."""
    from sqlalchemy import text

    async with Session() as session:
        await session.execute(text("TRUNCATE novels, chapters, users CASCADE"))
        await session.commit()
    user_id = uuid4()
    await testsupport.seed_user(user_id)
    return user_id


async def _seed_novel(
    owner: UUID,
    *,
    title: str,
    scene_body: str,
    entity_name: str,
    entity_content: str,
) -> tuple[UUID, UUID, UUID]:
    """Persist one novel with a chapter, a scene and an entity, committed."""
    async with Session() as session:
        novel = Novel(user_id=owner, title=title)
        session.add(novel)
        await session.flush()
        chapter = Chapter(user_id=owner, novel_id=novel.id, title=f"{title} Kapitel", position=0)
        session.add(chapter)
        await session.flush()
        scene = Scene(
            user_id=owner,
            chapter_id=chapter.id,
            position=1,
            title="",
            body=scene_body,
        )
        entity = Entity(
            user_id=owner,
            novel_id=novel.id,
            name=entity_name,
            type="character",
            content=entity_content,
            aliases=[],
            tags=[],
        )
        session.add_all([scene, entity])
        await session.commit()
        return novel.id, scene.id, entity.id


@contextmanager
def _commits() -> Generator[list[int]]:
    """Count commits on the real session class while the block runs."""
    commits: list[int] = []

    def _after_commit(_session: OrmSession) -> None:
        commits.append(1)

    # The sync session class is the event target: Session() wraps one.
    event.listen(OrmSession, "after_commit", _after_commit)
    try:
        yield commits
    finally:
        event.remove(OrmSession, "after_commit", _after_commit)


async def _stored_scene_body(scene_id: UUID) -> str:
    """The scene's stored body, read in a fresh session (an explicit query,
    so a guard test's `get` double cannot answer the read)."""
    from sqlalchemy import select

    async with Session() as session:
        scene = await session.scalar(select(Scene).where(Scene.id == scene_id))
    assert scene is not None
    return scene.body


async def _stored_entity_content(entity_id: UUID) -> str:
    """The entity's stored content, read in a fresh session (an explicit query)."""
    from sqlalchemy import select

    async with Session() as session:
        entity = await session.scalar(select(Entity).where(Entity.id == entity_id))
    assert entity is not None
    return entity.content


async def test_the_write_lands_every_planned_change_and_commits_once(owner: UUID) -> None:
    """``--write`` stores every planned change and commits the batch once:
    a fresh session sees both rows normalized."""
    novel_id, scene_id, entity_id = await _seed_novel(
        owner,
        title="Ziel",
        scene_body="## Szene 1\n\n**Fett**",
        entity_name="Mira",
        entity_content="# Mira\n\nBody.",
    )
    with _commits() as commits:
        changes = await normalize_content.normalize(novel_id, write=True)
    assert commits == [1]
    assert [change.kind for change in changes] == ["scene", "entity"]
    assert changes[0].after == "Szene 1\n\n**Fett**"
    assert changes[1].after == "Body."
    assert await _stored_scene_body(scene_id) == "Szene 1\n\n**Fett**"
    assert await _stored_entity_content(entity_id) == "Body."


async def test_the_write_refuses_a_scene_row_that_is_not_a_scene(
    owner: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row that did not load as the model its change names is a database out
    of step with the plan: the run refuses by name and commits nothing.

    The schema never loads a ``Scene`` id as anything else, so the row that
    violates the guard is constructed directly (TESTING.md: type guards the
    schema makes unreachable); the session itself is the real PostgreSQL one.
    """
    novel_id, scene_id, _ = await _seed_novel(
        owner,
        title="Szene",
        scene_body="## Szene 1\n\nText.",
        entity_name="Mira",
        entity_content="Ein Absatz.",
    )
    constructed = SimpleNamespace(id=scene_id)
    real_get = AsyncSession.get

    async def _get(self: AsyncSession, entity: Any, ident: Any, *args: Any, **kwargs: Any) -> Any:
        if entity is Scene and ident == scene_id:
            return constructed
        return await real_get(self, entity, ident, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "get", _get)
    with _commits() as commits, pytest.raises(RuntimeError, match="did not load as a Scene"):
        await normalize_content.normalize(novel_id, write=True)
    assert commits == []
    assert await _stored_scene_body(scene_id) == "## Szene 1\n\nText."


async def test_the_write_refuses_an_entity_row_that_is_not_an_entity(
    owner: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An entity row that is not an entity is refused by name, and nothing is
    committed; the violating row is a constructed input, the session real."""
    novel_id, scene_id, entity_id = await _seed_novel(
        owner,
        title="Entity",
        scene_body="Ein Absatz.",
        entity_name="Mira",
        entity_content="# Mira\n\nBody.",
    )
    constructed = SimpleNamespace(id=entity_id)
    real_get = AsyncSession.get

    async def _get(self: AsyncSession, entity: Any, ident: Any, *args: Any, **kwargs: Any) -> Any:
        if entity is Entity and ident == entity_id:
            return constructed
        return await real_get(self, entity, ident, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "get", _get)
    with _commits() as commits, pytest.raises(RuntimeError, match="did not load as an Entity"):
        await normalize_content.normalize(novel_id, write=True)
    assert commits == []
    assert await _stored_scene_body(scene_id) == "Ein Absatz."
    assert await _stored_entity_content(entity_id) == "# Mira\n\nBody."


async def test_normalizing_one_novel_leaves_another_novels_rows_alone(owner: UUID) -> None:
    """The novel filter scopes both scenes and entities: normalizing one novel
    writes neither the other novel's scenes nor its entities."""
    _, other_scene_id, other_entity_id = await _seed_novel(
        owner,
        title="Andere",
        scene_body="## Andere\n\nText.",
        entity_name="Andere",
        entity_content="# Andere\n\nText.",
    )
    target_id, target_scene_id, target_entity_id = await _seed_novel(
        owner,
        title="Ziel",
        scene_body="## Ziel\n\nText.",
        entity_name="Ziel",
        entity_content="# Ziel\n\nText.",
    )
    changes = await normalize_content.normalize(target_id, write=True)
    assert {change.row_id for change in changes} == {target_scene_id, target_entity_id}
    assert await _stored_scene_body(target_scene_id) == "Ziel\n\nText."
    assert await _stored_entity_content(target_entity_id) == "Text."
    assert await _stored_scene_body(other_scene_id) == "## Andere\n\nText."
    assert await _stored_entity_content(other_entity_id) == "# Andere\n\nText."
