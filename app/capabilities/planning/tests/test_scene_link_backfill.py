"""The one-time backfill: a plan links only to the scene it unambiguously names.

Old plans and written scenes were created apart; the migration pairs them once.
The rule is exact — same user, chapter and position, trimmed equal and non-blank
titles, one scene to one plan. Anything ambiguous stays unlinked, so the writer
decides instead of the backfill guessing. Each test stages the rows the way the
old data has them (plans without a link), runs the SQL once, and reads back.
"""

import importlib
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import pytest

from app.capabilities.planning.backfill import BACKFILL_SCENE_LINKS
from app.capabilities.planning.models import ScenePlan
from app.capabilities.planning.tests.test_scene_aggregate import (
    OTHER_USER,
    _client,  # pyright: ignore[reportPrivateUsage]  shared HTTP helper
    _novel_and_chapter,  # pyright: ignore[reportPrivateUsage]  shared chapter seed
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Scene
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

if TYPE_CHECKING:
    from httpx import AsyncClient
    from sqlalchemy.engine import CursorResult

pytestmark = pytest.mark.timeout(60)


async def _chapter_id(client: AsyncClient) -> UUID:
    _, chapter_id = await _novel_and_chapter(client)
    return UUID(chapter_id)


async def _backfilled(
    chapter_id: UUID,
    *,
    plan_titles: tuple[str, ...],
    scene_title: str,
    plan_position: int = 1,
    scene_position: int = 1,
    scene_user_id: UUID = LOCAL_USER_ID,
) -> tuple[list[ScenePlan], UUID]:
    """Seed one scene and the named plans, run the backfill, refresh the plans."""
    async with Session() as session:
        scene = Scene(
            id=uuid4(),
            user_id=scene_user_id,
            chapter_id=chapter_id,
            position=scene_position,
            title=scene_title,
        )
        plans = [
            ScenePlan(
                user_id=LOCAL_USER_ID,
                chapter_id=chapter_id,
                position=plan_position,
                title=title,
                scene_id=None,
                link_source="user",
            )
            for title in plan_titles
        ]
        session.add_all([scene, *plans])
        await session.commit()
        await session.execute(BACKFILL_SCENE_LINKS)
        await session.commit()
        for plan in plans:
            await session.refresh(plan)
        return plans, scene.id


async def test_the_backfill_links_an_exact_triple() -> None:
    async with _client() as client:
        chapter_id = await _chapter_id(client)

        plans, scene_id = await _backfilled(
            chapter_id, plan_titles=("Der Ruf",), scene_title="Der Ruf"
        )

        assert [plan.scene_id for plan in plans] == [scene_id]
        assert [plan.link_source for plan in plans] == ["backfill"]


async def test_a_blank_title_never_links() -> None:
    async with _client() as client:
        chapter_id = await _chapter_id(client)

        plans, _ = await _backfilled(chapter_id, plan_titles=("",), scene_title="")

        assert plans[0].scene_id is None
        assert plans[0].link_source == "user"


async def test_a_duplicate_plan_title_at_the_same_position_links_neither() -> None:
    async with _client() as client:
        chapter_id = await _chapter_id(client)

        plans, _ = await _backfilled(
            chapter_id, plan_titles=("Der Ruf", "Der Ruf"), scene_title="Der Ruf"
        )

        assert [plan.scene_id for plan in plans] == [None, None]
        assert [plan.link_source for plan in plans] == ["user", "user"]


async def test_a_position_mismatch_never_links() -> None:
    async with _client() as client:
        chapter_id = await _chapter_id(client)

        plans, _ = await _backfilled(
            chapter_id,
            plan_titles=("Der Ruf",),
            scene_title="Der Ruf",
            plan_position=2,
            scene_position=1,
        )

        assert plans[0].scene_id is None


async def test_a_foreign_users_scene_never_links() -> None:
    await seed_user(OTHER_USER)
    async with _client() as client:
        chapter_id = await _chapter_id(client)

        plans, _ = await _backfilled(
            chapter_id,
            plan_titles=("Der Ruf",),
            scene_title="Der Ruf",
            scene_user_id=OTHER_USER,
        )

        assert plans[0].scene_id is None


async def test_trimmed_titles_match() -> None:
    async with _client() as client:
        chapter_id = await _chapter_id(client)

        plans, scene_id = await _backfilled(
            chapter_id, plan_titles=(" Der Ruf ",), scene_title="Der Ruf"
        )

        assert plans[0].scene_id == scene_id
        assert plans[0].link_source == "backfill"


async def test_running_the_backfill_twice_changes_nothing() -> None:
    async with _client() as client:
        chapter_id = await _chapter_id(client)
        async with Session() as session:
            scene = Scene(
                id=uuid4(),
                user_id=LOCAL_USER_ID,
                chapter_id=chapter_id,
                position=1,
                title="Der Ruf",
            )
            plan = ScenePlan(
                user_id=LOCAL_USER_ID,
                chapter_id=chapter_id,
                position=1,
                title="Der Ruf",
                scene_id=None,
                link_source="user",
            )
            session.add_all([scene, plan])
            await session.commit()

            await session.execute(BACKFILL_SCENE_LINKS)
            await session.commit()
            await session.refresh(plan)
            first_state = (plan.id, plan.scene_id, plan.link_source)
            assert plan.scene_id == scene.id
            assert plan.link_source == "backfill"

            replay = cast("CursorResult[Any]", await session.execute(BACKFILL_SCENE_LINKS))
            await session.commit()
            await session.refresh(plan)

            assert replay.rowcount == 0
            assert (plan.id, plan.scene_id, plan.link_source) == first_state


async def test_an_existing_user_link_is_never_overwritten() -> None:
    async with _client() as client:
        chapter_id = await _chapter_id(client)
        async with Session() as session:
            linked_scene_id = uuid4()
            linked_scene = Scene(
                id=linked_scene_id,
                user_id=LOCAL_USER_ID,
                chapter_id=chapter_id,
                position=2,
                title="Schon verlinkt",
            )
            matching_scene = Scene(
                id=uuid4(),
                user_id=LOCAL_USER_ID,
                chapter_id=chapter_id,
                position=1,
                title="Der Ruf",
            )
            plan = ScenePlan(
                user_id=LOCAL_USER_ID,
                chapter_id=chapter_id,
                position=1,
                title="Der Ruf",
                scene_id=linked_scene_id,
                link_source="user",
            )
            session.add_all([linked_scene, matching_scene])
            await session.commit()
            session.add(plan)
            await session.commit()

            result = cast("CursorResult[Any]", await session.execute(BACKFILL_SCENE_LINKS))
            await session.commit()
            await session.refresh(plan)

            assert result.rowcount == 0
            assert plan.scene_id == linked_scene_id
            assert plan.link_source == "user"


async def test_two_scenes_matching_the_same_plan_link_nothing() -> None:
    async with _client() as client:
        chapter_id = await _chapter_id(client)
        async with Session() as session:
            plan = ScenePlan(
                user_id=LOCAL_USER_ID,
                chapter_id=chapter_id,
                position=1,
                title="Der Ruf",
                scene_id=None,
                link_source="user",
            )
            session.add_all(
                [
                    Scene(
                        id=uuid4(),
                        user_id=LOCAL_USER_ID,
                        chapter_id=chapter_id,
                        position=1,
                        title="Der Ruf",
                    ),
                    Scene(
                        id=uuid4(),
                        user_id=LOCAL_USER_ID,
                        chapter_id=chapter_id,
                        position=1,
                        title="Der Ruf",
                    ),
                    plan,
                ]
            )
            # scenes' (chapter_id, position) uniqueness is DEFERRABLE INITIALLY
            # DEFERRED, so both matching scenes can exist inside this open
            # transaction while the update runs. Never commit the duplicate;
            # the transaction ends in a rollback.
            await session.flush()

            result = cast("CursorResult[Any]", await session.execute(BACKFILL_SCENE_LINKS))
            await session.refresh(plan)

            assert result.rowcount == 0
            assert plan.scene_id is None
            assert plan.link_source == "user"
            await session.rollback()


def test_the_revision_runs_the_statement_this_module_tests() -> None:
    """The revision inlines its own frozen copy (a migration may not import
    capability code); this guard keeps that copy and the tested statement
    equal. Whitespace is normalized — only the SQL's words matter."""
    revision = importlib.import_module(
        "app.kernel.db.migrations.versions.9f2c7a1b4e60_link_scene_plans_to_written_scenes"
    )

    def normalize(sql: object) -> str:
        return " ".join(str(sql).split())

    assert normalize(revision.BACKFILL_SCENE_LINKS_SQL) == normalize(BACKFILL_SCENE_LINKS)
