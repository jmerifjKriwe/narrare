"""The shared E2E seeding layer against the real app and test database.

Every request goes through FastAPI's ASGITransport and the worker's real
Postgres database: the helpers are exercised through their real HTTP doors and
their effects are read back from the rows the app wrote. The only adapter is a
sync-over-async bridge for the helpers' synchronous ``httpx.Client`` contract:
it schedules each request on this test's event loop after ``seed.py`` runs in
a worker thread, so no response is fabricated and the database engine stays on
the session loop.
"""

import asyncio
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Chapter, Novel, Scene, User
from app.kernel.db.session import Session
from app.kernel.testing.seed import (
    SETUP_ANSWERS,
    complete_setup,
    create_chapter,
    create_novel,
    delete_novel,
    write_scene,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

pytestmark = [pytest.mark.timeout(60), pytest.mark.usefixtures("schema", "empty_tables")]


class _SyncASGIClient:
    """Present the real AsyncClient/ASGITransport through seed.py's sync client.

    The seed helpers are synchronous and take an ``httpx.Client``. The test
    runs on the session loop, so each call runs the helper in a worker thread
    and schedules its real request back onto this loop; nothing is canned.
    """

    def __init__(self, client: AsyncClient, loop: asyncio.AbstractEventLoop) -> None:
        self._client = client
        self._loop = loop

    def post(self, url: str, *, json: dict[str, Any] | None = None) -> httpx.Response:
        async def send() -> httpx.Response:
            return await self._client.post(url, json=json)

        return asyncio.run_coroutine_threadsafe(send(), self._loop).result()

    def patch(self, url: str, *, json: dict[str, Any] | None = None) -> httpx.Response:
        async def send() -> httpx.Response:
            return await self._client.patch(url, json=json)

        return asyncio.run_coroutine_threadsafe(send(), self._loop).result()

    def delete(self, url: str) -> httpx.Response:
        async def send() -> httpx.Response:
            return await self._client.delete(url)

        return asyncio.run_coroutine_threadsafe(send(), self._loop).result()


@pytest.fixture
async def client() -> AsyncIterator[httpx.Client]:
    """The real app through ASGITransport, exposed as seed.py's sync client."""
    loop = asyncio.get_running_loop()
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://localhost"
    ) as async_client:
        yield cast("httpx.Client", _SyncASGIClient(async_client, loop))


async def _install(client: httpx.Client) -> dict[str, Any]:
    return await asyncio.to_thread(complete_setup, client, SETUP_ANSWERS)


async def test_complete_setup_installs_the_wizard_answers_and_clears_no_ai(
    client: httpx.Client,
) -> None:
    result = await _install(client)
    assert result["novel_title"] == SETUP_ANSWERS["novel_title"]
    assert result["genre"] == SETUP_ANSWERS["genre"]
    assert result["target_words"] == SETUP_ANSWERS["target_words"]
    assert result["author_typology"] == SETUP_ANSWERS["author_typology"]
    assert result["dramatic_form"] == SETUP_ANSWERS["dramatic_form"]
    assert result["ai_role"] == SETUP_ANSWERS["ai_role"]
    assert result["canon_strictness"] == SETUP_ANSWERS["canon_strictness"]
    assert result["chapters"] == 0

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.ai_disabled is False
        assert user.locale is None
        assert user.author_typology == SETUP_ANSWERS["author_typology"]
        assert user.dramatic_form == SETUP_ANSWERS["dramatic_form"]
        assert user.ai_role == SETUP_ANSWERS["ai_role"]
        assert user.canon_strictness == SETUP_ANSWERS["canon_strictness"]

        novel = await session.get(Novel, UUID(str(result["novel_id"])))
        assert novel is not None
        assert novel.user_id == LOCAL_USER_ID
        assert novel.title == SETUP_ANSWERS["novel_title"]
        assert novel.genre == SETUP_ANSWERS["genre"]
        assert novel.target_words == SETUP_ANSWERS["target_words"]
        assert novel.author_typology == SETUP_ANSWERS["author_typology"]
        assert novel.dramatic_form == SETUP_ANSWERS["dramatic_form"]
        assert novel.ai_role == SETUP_ANSWERS["ai_role"]
        assert novel.canon_strictness == SETUP_ANSWERS["canon_strictness"]


async def test_complete_setup_exact_status_variant_refuses_a_non_201_setup(
    client: httpx.Client,
) -> None:
    await _install(client)
    with pytest.raises(AssertionError, match="setup already complete"):
        await asyncio.to_thread(complete_setup, client, SETUP_ANSWERS, status_check="exact")


async def test_complete_setup_keeps_an_answer_title_mismatch_loud(client: httpx.Client) -> None:
    answers = {
        **SETUP_ANSWERS,
        "novel_title": "Der verworfene Titel",
        "demo": "im-stillen-wald",
    }
    with pytest.raises(AssertionError, match="setup returned novel_title"):
        await asyncio.to_thread(complete_setup, client, answers)


async def test_complete_setup_raise_mode_propagates_raise_for_status_failures(
    client: httpx.Client,
) -> None:
    await _install(client)
    with pytest.raises(httpx.HTTPStatusError) as error:
        await asyncio.to_thread(complete_setup, client, SETUP_ANSWERS)
    assert error.value.response.status_code == 409
    assert "setup already complete" in error.value.response.text


async def test_create_novel_record_variant_stores_the_carried_fields(
    client: httpx.Client,
) -> None:
    await _install(client)
    novel = await asyncio.to_thread(
        create_novel,
        client,
        "Das Signal",
        genre="Science-Fiction",
        blurb="Ein Funkspruch aus der Tiefe.",
        target_words=65000,
    )
    plain = await asyncio.to_thread(create_novel, client, "Ohne Angaben")
    assert novel["title"] == "Das Signal"
    assert novel["genre"] == "Science-Fiction"
    assert novel["blurb"] == "Ein Funkspruch aus der Tiefe."
    assert novel["target_words"] == 65000
    assert plain["title"] == "Ohne Angaben"
    assert plain["genre"] is None
    assert plain["blurb"] is None
    assert plain["target_words"] is None

    async with Session() as session:
        stored = await session.get(Novel, UUID(str(novel["id"])))
        assert stored is not None
        assert stored.genre == "Science-Fiction"
        assert stored.blurb == "Ein Funkspruch aus der Tiefe."
        assert stored.target_words == 65000
        plain_stored = await session.get(Novel, UUID(str(plain["id"])))
        assert plain_stored is not None
        assert plain_stored.genre is None
        assert plain_stored.blurb is None
        assert plain_stored.target_words is None


async def test_create_novel_id_variant_returns_the_id_and_requires_201(
    client: httpx.Client,
) -> None:
    await _install(client)
    novel_id = await asyncio.to_thread(create_novel, client, "Das Signal", shape="id")
    async with Session() as session:
        stored = await session.get(Novel, UUID(str(novel_id)))
        assert stored is not None
        assert stored.title == "Das Signal"

    with pytest.raises(AssertionError, match="detail"):
        await asyncio.to_thread(create_novel, client, "", shape="id")


async def test_create_chapter_id_variant_returns_the_id_and_requires_201(
    client: httpx.Client,
) -> None:
    await _install(client)
    novel_id = await asyncio.to_thread(create_novel, client, "Das Signal", shape="id")
    chapter_id = await asyncio.to_thread(create_chapter, client, novel_id, "Ankunft", shape="id")
    async with Session() as session:
        stored = await session.get(Chapter, UUID(str(chapter_id)))
        assert stored is not None
        assert stored.novel_id == UUID(str(novel_id))
        assert stored.title == "Ankunft"

    with pytest.raises(AssertionError, match="detail"):
        await asyncio.to_thread(create_chapter, client, str(uuid4()), "Ankunft", shape="id")


async def test_write_scene_id_variant_returns_the_id_and_requires_201(
    client: httpx.Client,
) -> None:
    await _install(client)
    novel_id = await asyncio.to_thread(create_novel, client, "Das Signal", shape="id")
    chapter_id = await asyncio.to_thread(create_chapter, client, novel_id, "Ankunft", shape="id")
    scene_id = await asyncio.to_thread(
        write_scene,
        client,
        chapter_id,
        "Der Schnee fiel.",
        title="Ankunft im Schnee",
        shape="id",
    )
    async with Session() as session:
        stored = await session.get(Scene, UUID(str(scene_id)))
        assert stored is not None
        assert stored.chapter_id == UUID(str(chapter_id))
        assert stored.title == "Ankunft im Schnee"

    with pytest.raises(AssertionError, match="detail"):
        await asyncio.to_thread(write_scene, client, str(uuid4()), "Der Schnee fiel.", shape="id")


async def test_chapter_and_scene_record_variants_store_the_carried_fields(
    client: httpx.Client,
) -> None:
    await _install(client)
    novel = await asyncio.to_thread(create_novel, client, "Das Signal")
    chapter = await asyncio.to_thread(create_chapter, client, novel["id"], "Ankunft")
    assert chapter["title"] == "Ankunft"
    assert chapter["novel_id"] == novel["id"]

    scene = await asyncio.to_thread(
        write_scene,
        client,
        chapter["id"],
        "Der Schnee fiel.",
        title="Ankunft im Schnee",
        setting="Hafen",
        story_time="1912",
    )
    assert scene["chapter_id"] == chapter["id"]
    assert scene["title"] == "Ankunft im Schnee"
    assert scene["setting"] == "Hafen"
    assert scene["story_time"] == "1912"
    assert scene["body"] == "Der Schnee fiel."

    async with Session() as session:
        stored_chapter = await session.get(Chapter, UUID(str(chapter["id"])))
        assert stored_chapter is not None
        assert stored_chapter.novel_id == UUID(str(novel["id"]))
        assert stored_chapter.title == "Ankunft"
        stored_scene = await session.get(Scene, UUID(str(scene["id"])))
        assert stored_scene is not None
        assert stored_scene.chapter_id == UUID(str(chapter["id"]))
        assert stored_scene.title == "Ankunft im Schnee"
        assert stored_scene.setting == "Hafen"
        assert stored_scene.story_time == "1912"
        assert stored_scene.body == "Der Schnee fiel."


async def test_delete_novel_uses_the_writing_door(client: httpx.Client) -> None:
    await _install(client)
    novel = await asyncio.to_thread(create_novel, client, "Das Signal")
    await asyncio.to_thread(delete_novel, client, novel["id"])
    async with Session() as session:
        assert await session.get(Novel, UUID(str(novel["id"]))) is None
        remaining = (
            await session.scalars(select(Novel).where(Novel.id == UUID(str(novel["id"]))))
        ).all()
        assert remaining == []

    with pytest.raises(httpx.HTTPStatusError) as error:
        await asyncio.to_thread(delete_novel, client, novel["id"])
    assert error.value.response.status_code == 404
