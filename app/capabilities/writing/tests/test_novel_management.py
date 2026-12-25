"""Managing a novel: PATCH changes only the fields the body carries; DELETE
takes the whole book — its chapters, entities, relations, suggestions and
findings — while the library's documents survive. The read carries the
export's trace, set by an export and by nothing else."""

import asyncio
from contextlib import suppress
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.main import app
from app.capabilities.writing.service import WritingService
from app.generated.locales import LOCALES
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import (
    ConsistencyFinding,
    Document,
    Entity,
    EntityRelation,
    EntitySuggestion,
)
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.jobs.models import Job

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")


async def _novel_id(client: AsyncClient, **metadata: str) -> str:
    """A created novel's id — titled "Der Nebel", plus the metadata passed."""
    created = await client.post("/api/writing/novels", json={"title": "Der Nebel", **metadata})
    assert created.status_code == 201
    return created.json()["id"]


async def test_patch_changes_only_the_fields_sent() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client, genre="Mystery", blurb="A fog rolls in.")
        patched = await client.patch(
            f"/api/writing/novels/{novel_id}", json={"author": "J. Autorin"}
        )
        assert patched.status_code == 200
        body = patched.json()
        assert body["author"] == "J. Autorin"
        # the fields the body does not carry are untouched
        assert body["title"] == "Der Nebel"
        assert body["genre"] == "Mystery"
        assert body["blurb"] == "A fog rolls in."
        assert body["language"] is None


async def test_patch_answers_the_real_chapter_and_word_counts() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        created = await client.post("/api/writing/novels", json={"title": "Der Nebel"})
        novel_id = created.json()["id"]
        chapter = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ankunft"}
        )
        assert chapter.status_code == 201
        written = await client.post(
            f"/api/writing/chapters/{chapter.json()['id']}/scenes",
            json={"body": "Der Nebel legt sich über die Bucht."},
        )
        assert written.status_code == 201
        patched = await client.patch(
            f"/api/writing/novels/{novel_id}", json={"author": "J. Autorin"}
        )
        assert patched.status_code == 200
        # the patch answers the novel's real length, not the schema's zeros
        assert patched.json()["chapter_count"] == 1
        assert patched.json()["word_count"] == 7


async def test_patch_trims_the_title() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        patched = await client.patch(
            f"/api/writing/novels/{novel_id}", json={"title": "  Die Stadt  "}
        )
        assert patched.status_code == 200
        assert patched.json()["title"] == "Die Stadt"


async def test_patch_refuses_an_empty_title() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        for title in ("", "   "):
            refused = await client.patch(f"/api/writing/novels/{novel_id}", json={"title": title})
            assert refused.status_code == 422, title
            assert refused.json()["detail"] == "invalid title"
        # the refusals wrote nothing
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        assert fetched.json()["title"] == "Der Nebel"


async def test_patch_refuses_a_bad_language_code() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        for code in ("deutsch", "d", "de-", "en_GB"):
            refused = await client.patch(f"/api/writing/novels/{novel_id}", json={"language": code})
            assert refused.status_code == 422, code
            assert refused.json()["detail"] == "invalid language"
        # the refusals wrote nothing
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        assert fetched.json()["language"] is None


async def test_patch_refuses_an_over_long_language() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        # "de" plus seven eight-letter subtags: well-formed, and 65 characters
        # wide — one past the column.
        tag = f"de-{'-'.join(['abcdefgh'] * 7)}"
        assert len(tag) == 65
        refused = await client.patch(f"/api/writing/novels/{novel_id}", json={"language": tag})
        assert refused.status_code == 422
        assert refused.json()["detail"] == "invalid language"
        # nothing was written
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        assert fetched.json()["language"] is None


async def test_patch_stores_a_language_tag_of_exactly_the_column_width() -> None:
    """Exactly 64 characters is inside the width; only 65 refuses."""
    tag = f"de-{'-'.join(['abcdefgh'] * 6)}-abcdefg"
    assert len(tag) == 64
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        patched = await client.patch(f"/api/writing/novels/{novel_id}", json={"language": tag})
        assert patched.status_code == 200
        assert patched.json()["language"] == tag
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        assert fetched.json()["language"] == tag


async def test_patch_clears_the_language_with_null_and_with_empty_string() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        chose = await client.patch(f"/api/writing/novels/{novel_id}", json={"language": "de"})
        assert chose.status_code == 200
        assert chose.json()["language"] == "de"

        # null is a value, not an absence: the language clears
        nulled = await client.patch(f"/api/writing/novels/{novel_id}", json={"language": None})
        assert nulled.status_code == 200
        assert nulled.json()["language"] is None

        chose_again = await client.patch(f"/api/writing/novels/{novel_id}", json={"language": "en"})
        assert chose_again.status_code == 200
        assert chose_again.json()["language"] == "en"

        # the empty string clears too — same honest no-answer
        emptied = await client.patch(f"/api/writing/novels/{novel_id}", json={"language": ""})
        assert emptied.status_code == 200
        assert emptied.json()["language"] is None


async def test_patch_accepts_bcp47_like_codes() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        for code in ("de", "en-GB"):
            patched = await client.patch(f"/api/writing/novels/{novel_id}", json={"language": code})
            assert patched.status_code == 200, code
            assert patched.json()["language"] == code


@pytest.mark.parametrize("code", ["zh-Hans-CN", "de-CH-1906", "hy-Latn-IT-arevela", "yue"])
async def test_patch_accepts_every_well_formed_tag(code: str) -> None:
    """A novel's language is syntax, not registry membership: any well-formed
    tag the column holds is accepted and read back unchanged."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        patched = await client.patch(f"/api/writing/novels/{novel_id}", json={"language": code})
        assert patched.status_code == 200, code
        assert patched.json()["language"] == code
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        assert fetched.json()["language"] == code


@pytest.mark.parametrize("code", LOCALES)
async def test_every_registered_locale_is_a_valid_novel_language(code: str) -> None:
    """Every registry code is a valid tag: the novel door accepts the catalog's
    languages without consulting the catalog."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        patched = await client.patch(f"/api/writing/novels/{novel_id}", json={"language": code})
        assert patched.status_code == 200, code
        assert patched.json()["language"] == code


async def test_patch_folds_a_shouted_language_code() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        patched = await client.patch(f"/api/writing/novels/{novel_id}", json={"language": "DE"})
        assert patched.status_code == 200
        assert patched.json()["language"] == "de"


async def test_patch_refuses_a_genre_over_80() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        refused = await client.patch(f"/api/writing/novels/{novel_id}", json={"genre": "x" * 81})
        assert refused.status_code == 422
        assert refused.json()["detail"] == "invalid genre"
        # the refusal wrote nothing
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        assert fetched.json()["genre"] is None


async def test_patch_refuses_an_over_long_author() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        refused = await client.patch(f"/api/writing/novels/{novel_id}", json={"author": "x" * 201})
        assert refused.status_code == 422
        assert refused.json()["detail"] == "invalid author"
        # the refusal wrote nothing
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        assert fetched.json()["author"] is None


async def test_patch_clears_an_empty_genre() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client, genre="Mystery")

        # an empty genre is no genre, not an empty string stored
        emptied = await client.patch(f"/api/writing/novels/{novel_id}", json={"genre": "  "})
        assert emptied.status_code == 200
        assert emptied.json()["genre"] is None

        # a carried null keeps clearing too
        chose = await client.patch(f"/api/writing/novels/{novel_id}", json={"genre": "Mystery"})
        assert chose.status_code == 200
        assert chose.json()["genre"] == "Mystery"
        nulled = await client.patch(f"/api/writing/novels/{novel_id}", json={"genre": None})
        assert nulled.status_code == 200
        assert nulled.json()["genre"] is None


async def test_patch_bumps_updated_at() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        before = datetime.fromisoformat(fetched.json()["updated_at"])
        patched = await client.patch(
            f"/api/writing/novels/{novel_id}", json={"author": "J. Autorin"}
        )
        assert patched.status_code == 200
        after = datetime.fromisoformat(patched.json()["updated_at"])
        assert after > before


async def test_patch_refuses_an_over_long_title() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        refused = await client.patch(f"/api/writing/novels/{novel_id}", json={"title": "x" * 201})
        assert refused.status_code == 422
        assert refused.json()["detail"] == "invalid title"
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        assert fetched.json()["title"] == "Der Nebel"


async def test_patch_trims_author_and_blurb_spaces_to_none() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client, author="A", blurb="B")
        patched = await client.patch(
            f"/api/writing/novels/{novel_id}", json={"author": "   ", "blurb": "   "}
        )
        assert patched.status_code == 200
        assert patched.json()["author"] is None
        assert patched.json()["blurb"] is None


async def test_patch_with_one_good_and_one_refused_field_writes_nothing() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client, genre="Mystery")
        refused = await client.patch(
            f"/api/writing/novels/{novel_id}",
            json={"genre": "Sci-Fi", "title": ""},
        )
        assert refused.status_code == 422
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        assert fetched.json()["genre"] == "Mystery"
        assert fetched.json()["title"] == "Der Nebel"


async def test_patch_answer_carries_last_exported_at() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        patched = await client.patch(
            f"/api/writing/novels/{novel_id}", json={"author": "J. Autorin"}
        )
        assert patched.status_code == 200
        assert "last_exported_at" in patched.json()
        assert patched.json()["last_exported_at"] is None


async def test_patch_answers_404_for_a_foreign_novel() -> None:
    await seed_user(OTHER_USER)
    foreign_id = uuid4()
    async with Session() as session:
        await session.execute(
            text(
                "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                "VALUES (:id, :user_id, :title, now(), now())"
            ),
            {"id": foreign_id, "user_id": OTHER_USER, "title": "Fremd"},
        )
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        patched = await client.patch(
            f"/api/writing/novels/{foreign_id}", json={"title": "Umgetauft"}
        )
        assert patched.status_code == 404
        assert patched.json()["detail"] == "novel not found"


async def test_novel_read_carries_the_timestamp() -> None:
    """The read carries the export's trace: None until a first export sets it."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        fresh = await client.get(f"/api/writing/novels/{novel_id}")
        assert fresh.json()["last_exported_at"] is None

        exported = await client.post(f"/api/writing/novels/{novel_id}/export", json={"mode": "zip"})
        assert exported.status_code == 200

        traced = await client.get(f"/api/writing/novels/{novel_id}")
        stamp = datetime.fromisoformat(traced.json()["last_exported_at"])
        assert stamp.tzinfo is not None


async def test_an_export_leaves_the_novels_updated_at_alone(tmp_path: Path) -> None:
    """An export is a backup, not an edit: updated_at does not move.

    The column's onupdate stamps any ORM flush that touches the row without
    naming it, so the trace writer must name updated_at itself — the
    renumber idiom — or every export reads as the book's last write and the
    trace is born stale.
    """
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        before = (await client.get(f"/api/writing/novels/{novel_id}")).json()
        written_at = before["updated_at"]

        zipped = await client.post(f"/api/writing/novels/{novel_id}/export", json={"mode": "zip"})
        assert zipped.status_code == 200
        after_zip = (await client.get(f"/api/writing/novels/{novel_id}")).json()
        # byte-equal: the export added a backup stamp, not a book write
        assert after_zip["updated_at"] == written_at
        assert after_zip["last_exported_at"] is not None

        filed = await client.post(
            f"/api/writing/novels/{novel_id}/export",
            json={"mode": "path", "path": str(tmp_path / "export")},
        )
        assert filed.status_code == 200
        after_path = (await client.get(f"/api/writing/novels/{novel_id}")).json()
        assert after_path["updated_at"] == written_at
        assert datetime.fromisoformat(after_path["last_exported_at"]) >= datetime.fromisoformat(
            after_zip["last_exported_at"]
        )


async def test_delete_novel_answers_204_and_is_gone() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        deleted = await client.delete(f"/api/writing/novels/{novel_id}")
        assert deleted.status_code == 204
        # gone means gone: the shelf no longer knows the book
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        assert fetched.status_code == 404


async def test_delete_novel_cascades_chapters_entities_relations_suggestions_findings() -> None:
    """The database's cascades, not the route's promises: after the delete,
    every novel-scoped row for the id is gone — chapters, entities and their
    relations, pending suggestions, findings."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = UUID(await _novel_id(client))
        chapter = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ankunft"}
        )
        assert chapter.status_code == 201

    # The novel's canon through the kernel models (never another capability):
    # two entities, their edge, one pending suggestion and one finding.
    async with Session() as session:
        mira = Entity(user_id=LOCAL_USER_ID, novel_id=novel_id, name="Mira Vale", type="character")
        tower = Entity(user_id=LOCAL_USER_ID, novel_id=novel_id, name="Leuchtturm", type="location")
        session.add_all([mira, tower])
        await session.flush()
        session.add(
            EntityRelation(
                user_id=LOCAL_USER_ID,
                from_entity_id=mira.id,
                to_entity_id=tower.id,
                relation_type="bewacht",
            )
        )
        session.add(
            EntitySuggestion(
                user_id=LOCAL_USER_ID,
                novel_id=novel_id,
                chapter_id=UUID(chapter.json()["id"]),
                name="Robbe",
                type="object",
                status="pending",
            )
        )
        session.add(
            ConsistencyFinding(
                user_id=LOCAL_USER_ID,
                novel_id=novel_id,
                summary="Miras Augen sind blau und grün",
                status="pending",
            )
        )
        await session.commit()
        ends = (mira.id, tower.id)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        deleted = await client.delete(f"/api/writing/novels/{novel_id}")
        assert deleted.status_code == 204

    async with Session() as session:
        # one row of scalar subqueries: the answer for every table at once
        (chapters, entities, suggestions, findings, edges) = (
            await session.execute(
                text(
                    "SELECT"
                    " (SELECT count(*) FROM chapters WHERE novel_id = :novel_id),"
                    " (SELECT count(*) FROM entities WHERE novel_id = :novel_id),"
                    " (SELECT count(*) FROM entity_suggestions WHERE novel_id = :novel_id),"
                    " (SELECT count(*) FROM consistency_findings WHERE novel_id = :novel_id),"
                    " (SELECT count(*) FROM entity_relations"
                    "   WHERE from_entity_id IN (:first, :second)"
                    "      OR to_entity_id IN (:first, :second))"
                ),
                {"novel_id": novel_id, "first": ends[0], "second": ends[1]},
            )
        ).one()
        assert chapters == 0, "chapters"
        assert entities == 0, "entities"
        assert suggestions == 0, "entity_suggestions"
        assert findings == 0, "consistency_findings"
        # relations carry no novel column; their ends were this novel's entities
        assert edges == 0, "entity_relations"


async def test_delete_novel_leaves_documents_alone() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)

    # a document is the library's, not the novel's — it has no novel column
    async with Session() as session:
        session.add(Document(user_id=LOCAL_USER_ID, title="Recherche", embedding_width=8))
        await session.commit()
        before = await session.scalar(text("SELECT count(*) FROM documents"))
        assert before == 1

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        deleted = await client.delete(f"/api/writing/novels/{novel_id}")
        assert deleted.status_code == 204

    async with Session() as session:
        after = await session.scalar(text("SELECT count(*) FROM documents"))
        assert after == 1


async def test_delete_novel_answers_404_for_a_foreign_novel() -> None:
    await seed_user(OTHER_USER)
    foreign_id = uuid4()
    async with Session() as session:
        await session.execute(
            text(
                "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                "VALUES (:id, :user_id, :title, now(), now())"
            ),
            {"id": foreign_id, "user_id": OTHER_USER, "title": "Fremd"},
        )
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        deleted = await client.delete(f"/api/writing/novels/{foreign_id}")
        assert deleted.status_code == 404
        assert deleted.json()["detail"] == "novel not found"
    # the refusal deleted nothing: the foreign book keeps its rows
    async with Session() as session:
        kept = await session.scalar(
            text("SELECT count(*) FROM novels WHERE id = :id"), {"id": foreign_id}
        )
        assert kept == 1


async def test_delete_novel_answers_404_for_a_never_known_id() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        deleted = await client.delete(f"/api/writing/novels/{uuid4()}")
        assert deleted.status_code == 404
        assert deleted.json()["detail"] == "novel not found"


async def test_delete_chapter_answers_404_for_a_never_known_id() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        deleted = await client.delete(f"/api/writing/chapters/{uuid4()}")
        assert deleted.status_code == 404
        assert deleted.json()["detail"] == "chapter not found"


async def test_delete_last_chapter_keeps_empty_novel_and_bumps_updated_at() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_id = await _novel_id(client)
        chapter = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": "Einziger"}
        )
        assert chapter.status_code == 201
        chapter_id = chapter.json()["id"]
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        before = datetime.fromisoformat(fetched.json()["updated_at"])

        deleted = await client.delete(f"/api/writing/chapters/{chapter_id}")
        assert deleted.status_code == 204

        after = await client.get(f"/api/writing/novels/{novel_id}")
        assert after.status_code == 200
        assert after.json()["chapter_count"] == 0
        assert datetime.fromisoformat(after.json()["updated_at"]) > before


async def test_delete_novel_deletes_its_jobs_rows_in_the_same_transaction() -> None:
    """Deleting one book removes its job rows (novel_id and legacy chapter_id)
    and leaves another book's jobs and the other book itself intact."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_a = UUID(await _novel_id(client, title="Buch A"))
        novel_b = UUID(await _novel_id(client, title="Buch B"))
        chapter_a = UUID(
            (
                await client.post(f"/api/writing/novels/{novel_a}/chapters", json={"title": "A1"})
            ).json()["id"]
        )
        chapter_b = UUID(
            (
                await client.post(f"/api/writing/novels/{novel_b}/chapters", json={"title": "B1"})
            ).json()["id"]
        )

    async with Session() as session:
        jobs = [
            Job(
                user_id=LOCAL_USER_ID, kind="check-consistency", payload={"novel_id": str(novel_a)}
            ),
            Job(
                user_id=LOCAL_USER_ID,
                kind="extract-entities",
                payload={"chapter_id": str(chapter_a)},
            ),
            Job(
                user_id=LOCAL_USER_ID,
                kind="extract-entities",
                payload={"novel_id": str(novel_a), "chapter_id": str(chapter_a)},
            ),
            Job(
                user_id=LOCAL_USER_ID, kind="check-consistency", payload={"novel_id": str(novel_b)}
            ),
            Job(
                user_id=LOCAL_USER_ID,
                kind="extract-entities",
                payload={"novel_id": str(novel_b), "chapter_id": str(chapter_b)},
            ),
        ]
        session.add_all(jobs)
        await session.commit()
        kept_ids = {jobs[3].id, jobs[4].id}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        deleted = await client.delete(f"/api/writing/novels/{novel_a}")
        assert deleted.status_code == 204
        kept_book = await client.get(f"/api/writing/novels/{novel_b}")
        assert kept_book.status_code == 200

    async with Session() as session:
        rows = (
            await session.execute(
                text("SELECT id, payload FROM jobs WHERE user_id = :user_id ORDER BY id"),
                {"user_id": LOCAL_USER_ID},
            )
        ).all()
        remaining = {row.id for row in rows}
    assert remaining == kept_ids
    assert all(row.payload["novel_id"] == str(novel_b) for row in rows)


async def test_delete_novel_404_leaves_jobs_untouched() -> None:
    """An absent or foreign novel's 404 does not delete any job row."""
    await seed_user(OTHER_USER)
    foreign_id = uuid4()
    async with Session() as session:
        await session.execute(
            text(
                "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                "VALUES (:id, :user_id, :title, now(), now())"
            ),
            {"id": foreign_id, "user_id": OTHER_USER, "title": "Fremd"},
        )
        foreign_job = Job(
            user_id=OTHER_USER,
            kind="check-consistency",
            payload={"novel_id": str(foreign_id)},
        )
        own_job = Job(
            user_id=LOCAL_USER_ID,
            kind="check-consistency",
            payload={"novel_id": str(uuid4())},
        )
        session.add_all([foreign_job, own_job])
        await session.commit()
        job_ids = {foreign_job.id, own_job.id}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        foreign = await client.delete(f"/api/writing/novels/{foreign_id}")
        absent = await client.delete(f"/api/writing/novels/{uuid4()}")
    assert foreign.status_code == 404
    assert absent.status_code == 404
    async with Session() as session:
        remaining = set(
            (
                await session.execute(
                    text("SELECT id FROM jobs WHERE user_id IN (:a, :b)"),
                    {"a": LOCAL_USER_ID, "b": OTHER_USER},
                )
            )
            .scalars()
            .all()
        )
        foreign_kept = await session.scalar(
            text("SELECT count(*) FROM novels WHERE id = :id"), {"id": foreign_id}
        )
    assert job_ids <= remaining
    assert foreign_kept == 1


async def _backend_waits_on_lock(pid: int, task: asyncio.Task[object]) -> bool:
    """Whether the session behind ``pid`` is parked on a row lock right now."""
    async with Session() as probe:
        for _ in range(300):
            if task.done():
                return False
            waiting = await probe.scalar(
                text("SELECT wait_event_type FROM pg_stat_activity WHERE pid = :pid"),
                {"pid": pid},
            )
            if waiting == "Lock":
                return True
            await asyncio.sleep(0.01)
    return False


async def test_delete_waits_for_an_inflight_handler_without_blocking_progress() -> None:
    """Deleting a book while a handler holds its FK key-share lock waits for
    the handler to commit *before* touching job rows, so the handler's own
    session can still write progress without forming a lock cycle."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        novel_a = UUID(await _novel_id(client, title="Buch A"))
        novel_b = UUID(await _novel_id(client, title="Buch B"))
        chapter_a = UUID(
            (
                await client.post(f"/api/writing/novels/{novel_a}/chapters", json={"title": "A1"})
            ).json()["id"]
        )
        chapter_b = UUID(
            (
                await client.post(f"/api/writing/novels/{novel_b}/chapters", json={"title": "B1"})
            ).json()["id"]
        )

    async with Session() as seed:
        job_a = Job(
            user_id=LOCAL_USER_ID,
            kind="check-consistency",
            status="running",
            payload={"novel_id": str(novel_a)},
        )
        job_b = Job(
            user_id=LOCAL_USER_ID,
            kind="check-consistency",
            status="queued",
            payload={"novel_id": str(novel_b)},
        )
        legacy_a = Job(
            user_id=LOCAL_USER_ID,
            kind="extract-entities",
            payload={"chapter_id": str(chapter_a)},
        )
        legacy_b = Job(
            user_id=LOCAL_USER_ID,
            kind="extract-entities",
            payload={"chapter_id": str(chapter_b)},
        )
        seed.add_all([job_a, job_b, legacy_a, legacy_b])
        await seed.commit()
        job_a_id, job_b_id, legacy_b_id = job_a.id, job_b.id, legacy_b.id

    async with Session() as handler, Session() as delete_session:
        # The handler's flushed run holds an FK key-share lock on novel A
        # until this transaction commits — the state extraction reports
        # progress from before its terminal commit.
        await handler.execute(
            text(
                "INSERT INTO analysis_runs "
                "(id, user_id, job_id, novel_id, analysis, created_at) "
                "VALUES (:id, :user_id, :job_id, :novel_id, 'knowledge.check-consistency', now())"
            ),
            {
                "id": uuid4(),
                "user_id": LOCAL_USER_ID,
                "job_id": job_a_id,
                "novel_id": novel_a,
            },
        )
        delete_pid = await delete_session.scalar(text("SELECT pg_backend_pid()"))
        delete_task = asyncio.create_task(
            WritingService(delete_session, LOCAL_USER_ID).delete_novel(novel_a)
        )
        try:
            assert await _backend_waits_on_lock(delete_pid, delete_task), (
                "delete_novel must wait for the handler's FK key-share lock on the novel"
            )
            assert not delete_task.done()

            async def report_progress() -> None:
                async with Session() as progress:
                    await progress.execute(
                        text("UPDATE jobs SET progress = 50 WHERE id = :id"), {"id": job_a_id}
                    )
                    await progress.commit()

            await asyncio.wait_for(report_progress(), timeout=5)
            await handler.commit()
            await asyncio.wait_for(delete_task, timeout=5)
        finally:
            if not delete_task.done():
                delete_task.cancel()
                with suppress(asyncio.CancelledError):
                    await delete_task
            await delete_session.rollback()
            await handler.rollback()

    async with Session() as session:
        remaining_novels = set((await session.scalars(text("SELECT id FROM novels"))).all())
        remaining_jobs = set((await session.scalars(text("SELECT id FROM jobs"))).all())
    assert remaining_novels == {novel_b}
    assert remaining_jobs == {job_b_id, legacy_b_id}
