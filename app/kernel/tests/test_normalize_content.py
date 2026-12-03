"""The content normalizer against stored rows: the active scene profile.

The unit tests under ``scripts/tests`` pin the planning and the diff report;
these pin the write path through ``Session``. A stored list scene must survive
both a dry run and ``--write`` — normalizing it through the old ``scene-prose/1``
profile would flatten every item to a paragraph and commit the loss.
"""

from uuid import UUID, uuid4

import pytest

from app.kernel.contracts.models import Chapter, Novel, Scene
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from scripts.normalize_content import normalize

pytestmark = pytest.mark.usefixtures("schema", "empty_tables")

OWNER = uuid4()


@pytest.fixture
async def a_user(empty_tables: None) -> None:
    """The users row every user-owned row of this suite reaches."""
    await seed_user(OWNER)


async def _seed_scene(body: str) -> UUID:
    """A novel with one chapter and one scene carrying ``body``, committed."""
    async with Session() as session:
        novel = Novel(user_id=OWNER, title="Listen")
        session.add(novel)
        await session.flush()
        chapter = Chapter(user_id=OWNER, novel_id=novel.id, title="Kapitel", position=0)
        session.add(chapter)
        await session.flush()
        scene = Scene(user_id=OWNER, chapter_id=chapter.id, position=1, title="", body=body)
        session.add(scene)
        await session.commit()
        return scene.id


async def _body(scene_id: UUID) -> str:
    """The scene's stored body, read fresh from the database."""
    async with Session() as session:
        scene = await session.get(Scene, scene_id)
    assert scene is not None
    return scene.body


async def test_a_dry_run_reports_list_rows_and_writes_nothing(a_user: None) -> None:
    """The dry run reports non-canonical list rows and writes nothing; the
    canonical flat and nested lists stay byte-identical through both runs."""
    flat = await _seed_scene("- eins\n- zwei")
    nested = await _seed_scene("- eins\n\n    - zwei")
    loose = await _seed_scene("- eins\n\n- zwei")
    headed = await _seed_scene("## Titel\n\n- eins\n    - zwei")

    changes = await normalize(None, write=False)

    by_id = {change.row_id: change for change in changes}
    assert set(by_id) == {loose, headed}
    assert by_id[loose].after == "- eins\n- zwei"
    assert by_id[headed].after == "Titel\n\n- eins\n\n    - zwei"

    assert await _body(flat) == "- eins\n- zwei"
    assert await _body(nested) == "- eins\n\n    - zwei"
    assert await _body(loose) == "- eins\n\n- zwei"
    assert await _body(headed) == "## Titel\n\n- eins\n    - zwei"

    written = await normalize(None, write=True)
    assert {change.row_id for change in written} == {loose, headed}
    assert await _body(flat) == "- eins\n- zwei"
    assert await _body(nested) == "- eins\n\n    - zwei"
    assert await _body(loose) == "- eins\n- zwei"
    assert await _body(headed) == "Titel\n\n- eins\n\n    - zwei"


async def test_a_non_canonical_list_scene_normalizes_without_flattening(a_user: None) -> None:
    """A loose list and a structural heading normalize while the list stays a
    list — the v1 profile would have flattened every item to a paragraph."""
    loose = await _seed_scene("- eins\n\n- zwei")
    headed = await _seed_scene("## Titel\n\n- eins\n    - zwei")

    changes = await normalize(None, write=True)

    by_id = {change.row_id: change for change in changes}
    assert by_id[loose].after == "- eins\n- zwei"
    assert by_id[headed].after == "Titel\n\n- eins\n\n    - zwei"
    assert by_id[headed].structural_headings == ("## Titel",)
    assert await _body(loose) == "- eins\n- zwei"
    assert await _body(headed) == "Titel\n\n- eins\n\n    - zwei"
