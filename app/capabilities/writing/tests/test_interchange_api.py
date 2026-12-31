"""The interchange HTTP surface against the real database, disk and engine.

Export and import are a novel's door: the ZIP round trip preserves the novel,
the path export writes real files and refuses to shrink an existing export,
and the import needs exactly one source, refuses what it cannot parse, and
reports what it merged. No fakes at all.
"""

import asyncio
import io
import struct
import zipfile
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, cast
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, text
from starlette.datastructures import UploadFile

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.interchange import (
    ChapterFile,
    EntityFile,
    NovelArchive,
    open_zip,
    parse_archive,
    serialize_archive,
    zip_bytes,
)
from app.kernel.llm.models import LlmAttemptKey, LlmUsageDaily

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


@pytest.fixture
def interchange_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An operator-configured interchange root under the test's tmp_path."""
    root = tmp_path / "archives"
    root.mkdir()
    monkeypatch.setenv("NARRE_INTERCHANGE_ROOT", str(root))
    return root


def _write_archive(directory: Path, title: str = "Archiv") -> None:
    """Write a minimal valid archive directory in the interchange format."""
    directory.mkdir(parents=True, exist_ok=True)
    files = serialize_archive(
        NovelArchive(
            title=title,
            chapters=[ChapterFile(title="Eins", position=0, body="Text.\n")],
            entities=[],
        )
    )
    for relpath, data in files.items():
        target = directory / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def _snapshot_files(directory: Path) -> dict[str, bytes]:
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


async def _create_novel(client: AsyncClient, title: str, chapter: str | None = None) -> UUID:
    """One novel through the API, optionally with one chapter; the id back."""
    created = await client.post("/api/writing/novels", json={"title": title})
    assert created.status_code == 201, created.text
    novel_id = UUID(created.json()["id"])
    if chapter is not None:
        made = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": chapter}
        )
        assert made.status_code == 201, made.text
    return novel_id


def _archive_zip(title: str) -> bytes:
    """A minimal valid archive as ZIP bytes: one chapter, one entity."""
    archive = NovelArchive(
        title=title,
        chapters=[ChapterFile(title="Kapitel eins", position=0, body="Der Anfang.\n")],
        entities=[EntityFile(name="Vega", type="location", aliases=[], tags=[], body="Station.\n")],
    )
    return zip_bytes(serialize_archive(archive))


def _encrypted_zip() -> bytes:
    """Valid ZIP bytes whose one entry claims encryption.

    `zipfile` refuses `read()` with RuntimeError ("password required") — the
    failure an archive from an encryption tool arrives with, not BadZipFile.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as bundle:
        bundle.writestr(zipfile.ZipInfo("secret.txt"), b"hello")
    data = bytearray(buffer.getvalue())
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        position = 0
        while (found := data.find(signature, position)) >= 0:
            flags = struct.unpack_from("<H", data, found + flag_offset)[0]
            struct.pack_into("<H", data, found + flag_offset, flags | 0x1)
            position = found + 4
    return bytes(data)


def _corrupted_zip() -> bytes:
    """Valid ZIP bytes whose one deflated entry carries a broken stream.

    The first payload byte is overwritten with an invalid deflate block type
    (BTYPE 11): `zipfile` surfaces that as `zlib.error` on `read()`, not as
    `BadZipFile` — the shape a damaged or truncated transfer arrives in. The
    archive is otherwise well-formed, so the container check passes it.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("metadata.json", b'{"title": "' + b"x" * 500 + b'"}')
    data = bytearray(buffer.getvalue())
    local = data.find(b"PK\x03\x04")
    name_length = struct.unpack_from("<H", data, local + 26)[0]
    extra_length = struct.unpack_from("<H", data, local + 28)[0]
    data[local + 30 + name_length + extra_length] = 0x07
    return bytes(data)


async def test_export_zip_round_trips() -> None:
    """mode=zip answers application/zip whose bytes parse back into the same novel."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")

        response = await client.post(f"/api/writing/novels/{novel_id}/export", json={"mode": "zip"})

        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        assert response.headers["content-disposition"] == 'attachment; filename="der-nebel.zip"'
        archive = parse_archive(open_zip(response.content))
        assert archive.title == "Der Nebel"
        assert [chapter.title for chapter in archive.chapters] == ["Erstes Kapitel"]


async def test_export_path_writes_and_refuses_non_empty_target(
    interchange_root: Path,
) -> None:
    """mode=path writes the archive to disk and refuses to shrink an existing one."""
    target = interchange_root / "export"
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")

        done = await client.post(
            f"/api/writing/novels/{novel_id}/export", json={"mode": "path", "path": str(target)}
        )
        assert done.status_code == 200
        assert done.json() == {"path": str(target), "chapters": 1, "entities": 0}

        # Real files on disk, not just a receipt.
        assert (target / "metadata.json").is_file()
        assert [entry.name for entry in sorted((target / "chapters").glob("*.md"))] == [
            "00-erstes-kapitel.md"
        ]

        # A second export must not shrink the first.
        again = await client.post(
            f"/api/writing/novels/{novel_id}/export", json={"mode": "path", "path": str(target)}
        )
        assert again.status_code == 409
        assert again.json() == {"detail": {"code": "target_not_empty", "path": str(target)}}


async def test_path_export_commit_failure_removes_a_new_target(
    interchange_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed stamp/commit rolls back and removes only the newly written tree."""
    from app.capabilities.writing.novel_repository import NovelRepository

    async def fail_stamp(self: NovelRepository, novel_id: UUID) -> None:
        raise RuntimeError("stamp failed")

    monkeypatch.setattr(NovelRepository, "touch_exported", fail_stamp)
    target = interchange_root / "export"
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")
        with pytest.raises(RuntimeError, match="stamp failed"):
            await client.post(
                f"/api/writing/novels/{novel_id}/export",
                json={"mode": "path", "path": str(target)},
            )

    assert not target.exists()
    assert await asyncio.to_thread(lambda: list(interchange_root.iterdir())) == []
    async with _client() as client:
        after = await client.get(f"/api/writing/novels/{novel_id}")
        assert after.json()["last_exported_at"] is None


async def test_export_path_unwritable_is_422_named(interchange_root: Path) -> None:
    """An unreachable target is a 422 naming `path`, carrying the OS reason."""
    blocker = interchange_root / "blocker"
    blocker.write_bytes(b"not a directory")
    target = blocker / "export"
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")

        response = await client.post(
            f"/api/writing/novels/{novel_id}/export",
            json={"mode": "path", "path": str(target)},
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert ["body", "path"] in [entry["loc"] for entry in detail]
        assert "Not a directory" in detail[0]["msg"]


async def test_export_path_target_that_is_a_file_is_422_named(
    interchange_root: Path,
) -> None:
    """An existing file is not an export target: the truth is "is a file", 422."""
    target = interchange_root / "already-here"
    target.write_bytes(b"not a directory yet")
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")

        response = await client.post(
            f"/api/writing/novels/{novel_id}/export",
            json={"mode": "path", "path": str(target)},
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert ["body", "path"] in [entry["loc"] for entry in detail]
        assert "is a file" in detail[0]["msg"]
        # The file is untouched: a refusal writes nothing.
        assert target.read_bytes() == b"not a directory yet"


async def test_zip_export_records_the_timestamp() -> None:
    """A ZIP export leaves its trace: the read answers a last_exported_at."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")
        before = await client.get(f"/api/writing/novels/{novel_id}")
        assert before.json()["last_exported_at"] is None

        exported = await client.post(f"/api/writing/novels/{novel_id}/export", json={"mode": "zip"})
        assert exported.status_code == 200

        after = await client.get(f"/api/writing/novels/{novel_id}")
        stamp = after.json()["last_exported_at"]
        assert stamp is not None
        assert datetime.fromisoformat(stamp).tzinfo is not None


async def test_path_export_records_the_timestamp(interchange_root: Path) -> None:
    """A path export leaves the same trace as the ZIP delivery."""
    target = interchange_root / "export"
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")
        before = await client.get(f"/api/writing/novels/{novel_id}")
        assert before.json()["last_exported_at"] is None

        done = await client.post(
            f"/api/writing/novels/{novel_id}/export", json={"mode": "path", "path": str(target)}
        )
        assert done.status_code == 200

        after = await client.get(f"/api/writing/novels/{novel_id}")
        stamp = after.json()["last_exported_at"]
        assert stamp is not None
        assert datetime.fromisoformat(stamp).tzinfo is not None


async def test_a_refused_path_export_records_nothing(interchange_root: Path) -> None:
    """A refused export leaves no trace: the column stays None."""
    target = interchange_root / "export"
    target.mkdir()
    (target / "metadata.json").write_text("{}")
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")

        refused = await client.post(
            f"/api/writing/novels/{novel_id}/export", json={"mode": "path", "path": str(target)}
        )
        assert refused.status_code == 409

        after = await client.get(f"/api/writing/novels/{novel_id}")
        assert after.json()["last_exported_at"] is None


async def test_a_missing_novel_export_records_nothing() -> None:
    """A 404 export sets nothing: no row anywhere gains a trace."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")

        missing = await client.post(f"/api/writing/novels/{uuid4()}/export", json={"mode": "zip"})
        assert missing.status_code == 404

        # The refusal wrote nothing: the one novel that exists carries no stamp.
        async with Session() as session:
            traced = await session.scalar(
                text("SELECT count(*) FROM novels WHERE last_exported_at IS NOT NULL")
            )
            assert traced == 0
        after = await client.get(f"/api/writing/novels/{novel_id}")
        assert after.json()["last_exported_at"] is None


async def test_import_zip_as_new_novel() -> None:
    """An uploaded ZIP becomes a new novel; the report counts what it made."""
    data = _archive_zip("Der Import")
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import", files={"archive": ("der-import.zip", data)}
        )
        assert response.status_code == 201
        report = response.json()
        # The exact shape the web client consumes — no more, no less.
        assert set(report) == {
            "novel_id",
            "chapters_new",
            "chapters_revised",
            "chapters_already_current",
            "entities_new",
            "entities_revised",
            "entities_renamed",
            "entities_already_current",
            "relations_created",
            "relations_already_current",
            "unanchored_comments",
            "conflicts",
            "metadata_conflicts",
            "normalizations",
        }
        novel_id = UUID(report["novel_id"])
        assert report["chapters_new"] == 1
        assert report["entities_new"] == 1
        assert report["unanchored_comments"] == 0
        assert report["conflicts"] == []
        assert report["metadata_conflicts"] == []
        assert report["normalizations"] == []

        # Real state, through the API: the novel, its chapter, its entity exist.
        novel = await client.get(f"/api/writing/novels/{novel_id}")
        assert novel.status_code == 200
        assert novel.json()["title"] == "Der Import"
        chapters = await client.get(f"/api/writing/novels/{novel_id}/chapters")
        assert [chapter["title"] for chapter in chapters.json()] == ["Kapitel eins"]
        entities = await client.get(f"/api/knowledge/novels/{novel_id}/entities")
        assert [entity["name"] for entity in entities.json()] == ["Vega"]


async def test_export_and_import_never_carry_stored_prompt_overrides() -> None:
    """A novel's prompt override is user configuration, not novel content.

    The archive's closed file set has no slot for overrides: exporting a novel
    with a stored novel-scoped override leaves the marker out of every file,
    and importing the archive as a new novel gives the copy no override row
    while the source keeps its own.
    """
    marker = "ARCHIV-OVERRIDE-MARKER-7f3c9a"
    override_content = "Weiter: {{ tail }} — " + marker
    async with _client() as client:
        source_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")
        entity = await client.post(
            "/api/knowledge/entities",
            json={
                "novel_id": str(source_id),
                "name": "Vega",
                "type": "location",
                "aliases": [],
                "tags": [],
                "content": "Station am Rand.",
            },
        )
        assert entity.status_code == 201, entity.text

        saved = await client.put(
            "/api/prompts/writing.continuation",
            json={"content": override_content, "novel_id": str(source_id)},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["override"] == {"scope": "novel", "content": override_content}

        exported = await client.post(
            f"/api/writing/novels/{source_id}/export", json={"mode": "zip"}
        )
        assert exported.status_code == 200, exported.text
        with zipfile.ZipFile(io.BytesIO(exported.content)) as bundle:
            names = bundle.namelist()
            assert set(names) == {
                "metadata.json",
                "chapters/00-erstes-kapitel.md",
                "kb/vega.md",
            }
            for name in names:
                assert marker.encode() not in bundle.read(name)

        imported = await client.post(
            "/api/writing/novels/import", files={"archive": ("der-nebel.zip", exported.content)}
        )
        assert imported.status_code == 201, imported.text
        report = imported.json()
        copy_id = UUID(report["novel_id"])
        assert copy_id != source_id
        assert report["chapters_new"] == 1
        assert report["entities_new"] == 1

        async def _chapter_titles(novel_id: UUID) -> list[str]:
            response = await client.get(f"/api/writing/novels/{novel_id}/chapters")
            assert response.status_code == 200, response.text
            return [chapter["title"] for chapter in response.json()]

        async def _entity_facts(novel_id: UUID) -> list[tuple[str, str, str]]:
            response = await client.get(f"/api/knowledge/novels/{novel_id}/entities")
            assert response.status_code == 200, response.text
            return [(row["name"], row["type"], row["content"]) for row in response.json()]

        assert await _chapter_titles(copy_id) == await _chapter_titles(source_id)
        assert await _chapter_titles(copy_id) == ["Erstes Kapitel"]
        assert await _entity_facts(copy_id) == await _entity_facts(source_id)
        assert await _entity_facts(copy_id) == [("Vega", "location", "Station am Rand.")]

        async with Session() as session:
            source_rows = (
                await session.execute(
                    text(
                        "SELECT prompt_key, novel_id, content FROM prompt_templates "
                        "WHERE prompt_key = 'writing.continuation' AND novel_id = :novel_id"
                    ),
                    {"novel_id": source_id},
                )
            ).all()
            copy_count = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM prompt_templates "
                        "WHERE prompt_key = 'writing.continuation' AND novel_id = :novel_id"
                    ),
                    {"novel_id": copy_id},
                )
            ).scalar_one()
        assert len(source_rows) == 1
        assert source_rows[0][0] == "writing.continuation"
        assert source_rows[0][1] == source_id
        assert source_rows[0][2] == override_content
        assert marker in source_rows[0][2]
        assert copy_count == 0

        detail = await client.get(
            "/api/prompts/writing.continuation", params={"novel_id": str(copy_id)}
        )
        assert detail.status_code == 200
        assert detail.json()["override"] is None
        assert marker not in detail.json()["effective_content"]


async def test_import_path_merge_into_existing(interchange_root: Path) -> None:
    """A path import into an existing novel merges; report counts match the DB."""
    export = interchange_root / "export"
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")
        written = await client.post(
            f"/api/writing/novels/{novel_id}/export", json={"mode": "path", "path": str(export)}
        )
        assert written.status_code == 200

        merged = await client.post(
            "/api/writing/novels/import",
            data={"path": str(export), "novel_id": str(novel_id)},
        )
        assert merged.status_code == 201
        report = merged.json()
        assert UUID(report["novel_id"]) == novel_id
        assert report["chapters_already_current"] == 1
        assert report["chapters_new"] == 0
        assert report["conflicts"] == []
        assert report["metadata_conflicts"] == []

        # Merged, not duplicated: the DB still carries exactly the one chapter.
        chapters = await client.get(f"/api/writing/novels/{novel_id}/chapters")
        assert [chapter["title"] for chapter in chapters.json()] == ["Erstes Kapitel"]


async def test_imports_of_one_book_at_once_take_distinct_numbers() -> None:
    """Two imports landing together each get their own chapter number.

    The importer allocates the append slot itself; without the same lock the
    creation path takes, both read one max and the second import dies on the
    unique position (#521).
    """
    data = zip_bytes(
        serialize_archive(
            NovelArchive(
                title="Der Nebel",
                chapters=[ChapterFile(title="Kapitel eins", position=0, body="Der Anfang.\n")],
                entities=[],
            )
        )
    )

    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")

    async def one_import() -> int:
        async with _client() as client:
            response = await client.post(
                "/api/writing/novels/import",
                files={"archive": ("der-import.zip", data)},
                data={"novel_id": str(novel_id)},
            )
            return response.status_code

    codes = await asyncio.gather(*(one_import() for _ in range(4)))
    assert codes == [201] * 4

    async with _client() as client:
        listed = (await client.get(f"/api/writing/novels/{novel_id}/chapters")).json()
    assert [chapter["position"] for chapter in listed] == [0, 1, 2, 3]


async def test_import_needs_exactly_one_source() -> None:
    """Neither or both of archive/path is a 422 naming the fields."""
    async with _client() as client:
        neither = await client.post("/api/writing/novels/import", data={"novel_id": str(uuid4())})
        assert neither.status_code == 422
        fields = [entry["loc"] for entry in neither.json()["detail"]]
        assert ["body", "archive"] in fields
        assert ["body", "path"] in fields

        both = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("x.zip", _archive_zip("Der Import"))},
            data={"path": "/somewhere"},
        )
        assert both.status_code == 422
        fields = [entry["loc"] for entry in both.json()["detail"]]
        assert ["body", "archive"] in fields
        assert ["body", "path"] in fields


async def test_oversized_zip_is_413() -> None:
    """One byte over MAX_ARCHIVE_BYTES is refused before it is parsed."""
    from app.capabilities.writing.service import MAX_ARCHIVE_BYTES

    data = b"x" * (MAX_ARCHIVE_BYTES + 1)
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import", files={"archive": ("big.zip", data)}
        )
        assert response.status_code == 413
        assert response.json() == {"detail": "archive too large"}


async def test_oversized_zip_is_refused_before_it_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The route checks the upload's size, so an oversized body never lands in
    memory; the service check stays the authority behind it."""
    from app.capabilities.writing.service import MAX_ARCHIVE_BYTES

    async def never_read(*_args: object, **_kwargs: object) -> bytes:
        raise AssertionError("the oversized upload was read into memory")

    monkeypatch.setattr(UploadFile, "read", never_read)
    data = b"x" * (MAX_ARCHIVE_BYTES + 1)
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import", files={"archive": ("big.zip", data)}
        )
        assert response.status_code == 413
        assert response.json() == {"detail": "archive too large"}


async def test_directory_over_cap_is_422_at_api_level(interchange_root: Path) -> None:
    """A server-side directory whose files expand past the cap answers 422,
    not 500 — the tree's named refusal reaches the HTTP surface (#367)."""
    from app.kernel.interchange.tree import MAX_UNCOMPRESSED_BYTES

    source = interchange_root / "big"
    source.mkdir()
    (source / "metadata.json").write_text('{"title": "X"}')
    (source / "chapters").mkdir()
    # Sparse file: apparent size past the cap, no disk allocated.
    big = source / "chapters" / "01-big.md"
    with big.open("wb") as handle:
        handle.truncate(MAX_UNCOMPRESSED_BYTES + 1)

    async with _client() as client:
        response = await client.post("/api/writing/novels/import", data={"path": str(source)})
    assert response.status_code == 422


async def test_malformed_archive_is_422_with_file_named() -> None:
    """A ZIP whose metadata.json is not JSON is a 422 naming the file."""
    data = zip_bytes({"metadata.json": b"{ definitely not json"})
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import", files={"archive": ("broken.zip", data)}
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["file"] == "metadata.json"
        assert detail["reason"]


async def test_encrypted_archive_is_422_with_file_named() -> None:
    """An encrypted entry raises RuntimeError at read, not BadZipFile; it is a
    refusal naming the archive, never a 500."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import", files={"archive": ("locked.zip", _encrypted_zip())}
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["code"] == "archive_invalid"
        assert detail["file"] == "<archive>"
        assert "encrypted" in detail["reason"].lower()


async def test_corrupted_archive_payload_is_422_with_file_named() -> None:
    """A damaged deflate stream raises zlib.error at read; it is the archive's
    fault, named in the 422 — never an unhandled 500 the UI reads as an outage."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import", files={"archive": ("corrupt.zip", _corrupted_zip())}
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["code"] == "archive_invalid"
        assert detail["file"] == "<archive>"
        assert detail["reason"]


async def test_import_path_source_unreachable_is_422_named(
    interchange_root: Path,
) -> None:
    """A server-side path that is not there is a 422 naming `path` — not a
    500 and not a 404, and without the OS's own words for why it is not
    there: that answer would be a filesystem oracle."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import", data={"path": str(interchange_root / "missing")}
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert ["body", "path"] in [entry["loc"] for entry in detail]
        assert detail[0]["msg"].endswith(": is not a readable directory")
        assert "No such file" not in detail[0]["msg"]


async def test_import_path_answers_one_way_for_missing_and_non_directory(
    interchange_root: Path,
) -> None:
    """A missing path and an existing regular file are the same 422: the
    form must not tell the caller which of the two the server sees."""
    existing = interchange_root / "plain.txt"
    existing.write_text("not an archive")
    missing = interchange_root / "missing"

    async with _client() as client:
        file_answer = await client.post("/api/writing/novels/import", data={"path": str(existing)})
        missing_answer = await client.post(
            "/api/writing/novels/import", data={"path": str(missing)}
        )

    assert file_answer.status_code == missing_answer.status_code == 422
    file_detail = file_answer.json()["detail"]
    missing_detail = missing_answer.json()["detail"]
    assert [entry["loc"] for entry in file_detail] == [["body", "path"]]
    assert [entry["loc"] for entry in missing_detail] == [["body", "path"]]
    # The same sentence, each naming only the path the caller sent.
    assert file_detail[0]["msg"].replace(str(existing), "<path>") == missing_detail[0][
        "msg"
    ].replace(str(missing), "<path>")


async def test_import_path_os_error_does_not_disclose_the_backend_detail(
    interchange_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A permission failure is refused like any other unreadable path: the
    OS's ``strerror`` would disclose existence and access state."""
    existing = interchange_root / "export"
    existing.mkdir()

    def denied(*_args: object, **_kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("app.capabilities.writing.interchange.read_rooted_directory", denied)
    async with _client() as client:
        response = await client.post("/api/writing/novels/import", data={"path": str(existing)})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert ["body", "path"] in [entry["loc"] for entry in detail]
    assert detail[0]["msg"].endswith(": is not a readable directory")
    assert "Permission denied" not in detail[0]["msg"]
    assert "Permission" not in detail[0]["msg"]


async def test_import_new_novel_without_the_setup_user_is_409_and_writes_nothing() -> None:
    """A new-novel import writes rows owned by a user; on an instance setup
    has not created, it answers the create route's 409 and writes nothing."""
    async with Session() as session:
        await session.execute(delete(User).where(User.id == LOCAL_USER_ID))
        await session.commit()

    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("der-import.zip", _archive_zip("Der Import"))},
        )
        assert response.status_code == 409
        assert response.json() == {"detail": "setup required"}
        # The refused import committed nothing: no novel on the shelf.
        assert (await client.get("/api/writing/novels")).json() == []


async def test_import_into_foreign_novel_is_404() -> None:
    """Merging into another user's novel is the same answer as a missing one."""
    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign = Novel(user_id=OTHER_USER, title="Fremd")
        session.add(foreign)
        await session.commit()
        foreign_id = foreign.id

    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("der-import.zip", _archive_zip("Der Import"))},
            data={"novel_id": str(foreign_id)},
        )
        assert response.status_code == 404
        assert response.json() == {"detail": "novel not found"}


async def test_import_reports_conflicts_with_file_and_reason() -> None:
    """A refused item is a conflict row naming its archive file and why."""
    archive = NovelArchive(
        title="Mit Konflikt",
        entities=[EntityFile(name="Drache", type="dragon", aliases=[], tags=[], body="Zu groß.\n")],
    )
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("konflikt.zip", zip_bytes(serialize_archive(archive)))},
        )
        assert response.status_code == 201
        report = response.json()
        assert report["entities_new"] == 0
        assert len(report["conflicts"]) == 1
        conflict = report["conflicts"][0]
        assert set(conflict) == {"file", "reason", "code", "params"}
        assert conflict["file"] == "kb/drache.md"
        assert conflict["code"] == "unknown_type"
        assert conflict["params"] == {"type": "dragon"}
        assert "unknown entity type 'dragon'" in conflict["reason"]

        # The refused item was not created: the novel has no entity.
        novel_id = UUID(report["novel_id"])
        entities = await client.get(f"/api/knowledge/novels/{novel_id}/entities")
        assert entities.json() == []


async def test_import_duplicate_entity_id_is_422_named() -> None:
    """Two entity files with one frontmatter id refuse the archive at parse:
    422 with the existing archive_invalid shape naming the file and the clash."""
    shared_id = UUID("a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d")
    files = {
        "metadata.json": b'{"title": "Doppelt"}',
        "kb/eins.md": (
            f"---\ntype: character\nname: Eins\nid: {shared_id}\n---\n\nEins.\n"
        ).encode(),
        "kb/zwei.md": (
            f"---\ntype: character\nname: Zwei\nid: {shared_id}\n---\n\nZwei.\n"
        ).encode(),
    }
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("doppelt.zip", zip_bytes(files))},
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["code"] == "archive_invalid"
        assert detail["file"] == "kb/zwei.md"
        assert "duplicate entity 'id'" in detail["reason"]
        assert str(shared_id) in detail["reason"]
        assert "kb/eins.md" in detail["reason"]
        # The refusal landed before any write: no novel on the shelf.
        assert (await client.get("/api/writing/novels")).json() == []


async def test_export_path_mode_needs_a_path() -> None:
    """mode=path without a target path is a 422 naming the field."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")

        response = await client.post(
            f"/api/writing/novels/{novel_id}/export", json={"mode": "path"}
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert ["body", "path"] in [entry["loc"] for entry in detail]


async def test_foreign_novel_is_404() -> None:
    """Exporting another user's novel id is the same answer as a missing one —
    proven against a same-shaped novel the local user does own."""
    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign = Novel(user_id=OTHER_USER, title="Fremd")
        session.add(foreign)
        await session.commit()
        foreign_id = foreign.id

    async with _client() as client:
        own_id = await _create_novel(client, "Fremd")
        own = await client.post(f"/api/writing/novels/{own_id}/export", json={"mode": "zip"})
        assert own.status_code == 200

        response = await client.post(
            f"/api/writing/novels/{foreign_id}/export", json={"mode": "zip"}
        )
        assert response.status_code == 404


PATH_REFUSED_MESSAGE = "path is not allowed under the interchange root"


def _path_refused(response: Response) -> str:
    assert response.status_code == 422, response.text
    detail = cast("list[dict[str, object]]", response.json()["detail"])
    assert isinstance(detail, list), response.text
    assert [entry["loc"] for entry in detail] == [["body", "path"]]
    message = detail[0]["msg"]
    assert isinstance(message, str)
    assert message == PATH_REFUSED_MESSAGE
    return message


async def test_path_mode_is_refused_when_root_is_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without NARRE_INTERCHANGE_ROOT both server-side path forms refuse 422
    naming the variable; ZIP export and upload import keep working."""
    monkeypatch.delenv("NARRE_INTERCHANGE_ROOT", raising=False)
    target = tmp_path / "export"
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")

        exported = await client.post(
            f"/api/writing/novels/{novel_id}/export",
            json={"mode": "path", "path": str(target)},
        )
        assert exported.status_code == 422
        detail = exported.json()["detail"]
        assert [entry["loc"] for entry in detail] == [["body", "path"]]
        assert "NARRE_INTERCHANGE_ROOT" in detail[0]["msg"]
        assert "disabled" in detail[0]["msg"]
        assert not target.exists()

        imported = await client.post("/api/writing/novels/import", data={"path": str(tmp_path)})
        assert imported.status_code == 422
        import_detail = imported.json()["detail"]
        assert [entry["loc"] for entry in import_detail] == [["body", "path"]]
        assert import_detail[0]["msg"] == detail[0]["msg"]

        # The transports that do not consult the root stay untouched.
        zipped = await client.post(f"/api/writing/novels/{novel_id}/export", json={"mode": "zip"})
        assert zipped.status_code == 200
        uploaded = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("der-import.zip", _archive_zip("Der Upload"))},
        )
        assert uploaded.status_code == 201


@pytest.mark.parametrize("kind", ["missing", "file", "relative"])
async def test_path_mode_refuses_an_unusable_root_without_host_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    if kind == "missing":
        root = tmp_path / "missing-root"
        configured = str(root)
    elif kind == "file":
        root = tmp_path / "root-file"
        root.write_bytes(b"not a directory")
        configured = str(root)
    else:
        configured = "relative-root"
    monkeypatch.setenv("NARRE_INTERCHANGE_ROOT", configured)

    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        exported = await client.post(
            f"/api/writing/novels/{novel_id}/export",
            json={"mode": "path", "path": configured + "/export"},
        )
        message = _path_refused(exported)
        assert str(tmp_path) not in message
        assert configured not in message

        imported = await client.post("/api/writing/novels/import", data={"path": configured})
        assert _path_refused(imported) == message


async def test_in_root_relative_and_absolute_paths_round_trip(
    interchange_root: Path,
) -> None:
    """Relative and absolute request paths under the root write and read, and
    the receipt is the normalized root joined with the relative components."""
    relative_target = "exports/first"
    absolute_target = interchange_root / "absolute-export"
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")

        written = await client.post(
            f"/api/writing/novels/{novel_id}/export",
            json={"mode": "path", "path": relative_target},
        )
        assert written.status_code == 200
        assert written.json()["path"] == str(interchange_root / "exports" / "first")
        assert (interchange_root / "exports" / "first" / "metadata.json").is_file()

        absolute = await client.post(
            f"/api/writing/novels/{novel_id}/export",
            json={"mode": "path", "path": str(absolute_target)},
        )
        assert absolute.status_code == 200
        assert absolute.json()["path"] == str(absolute_target)

        merged_relative = await client.post(
            "/api/writing/novels/import",
            data={"path": relative_target, "novel_id": str(novel_id)},
        )
        assert merged_relative.status_code == 201
        assert merged_relative.json()["chapters_already_current"] == 1

        imported_absolute = await client.post(
            "/api/writing/novels/import",
            data={"path": str(absolute_target)},
        )
        assert imported_absolute.status_code == 201
        assert imported_absolute.json()["chapters_new"] == 1
        imported_id = UUID(imported_absolute.json()["novel_id"])
        imported = await client.get(f"/api/writing/novels/{imported_id}")
        assert imported.json()["title"] == "Der Nebel"


async def test_a_symlink_at_the_root_itself_is_resolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "real-archives"
    real.mkdir()
    link = tmp_path / "archives-link"
    link.symlink_to(real, target_is_directory=True)
    monkeypatch.setenv("NARRE_INTERCHANGE_ROOT", str(link))

    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")
        exported = await client.post(
            f"/api/writing/novels/{novel_id}/export",
            json={"mode": "path", "path": "from-link"},
        )
        assert exported.status_code == 200
        assert exported.json()["path"] == str(link / "from-link")
        assert (real / "from-link" / "metadata.json").is_file()
        imported = await client.post("/api/writing/novels/import", data={"path": "from-link"})
        assert imported.status_code == 201


async def test_paths_outside_the_root_are_refused_and_outside_files_unchanged(
    tmp_path: Path, interchange_root: Path
) -> None:
    outside = tmp_path / "outside"
    _write_archive(outside, "Aussen")
    lookalike = tmp_path / "archives2"
    lookalike.mkdir()
    (lookalike / "keep.bin").write_bytes(b"keep")
    outside_snapshot = _snapshot_files(outside)
    lookalike_snapshot = _snapshot_files(lookalike)
    root_snapshot = _snapshot_files(interchange_root)

    refused_paths = [
        str(outside / "export"),
        str(lookalike / "export"),
        f"{interchange_root}/../outside/export",
        "../outside/export",
        str(interchange_root),
        ".",
        f"{interchange_root}/x\x00y",
    ]
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        for request_path in refused_paths:
            response = await client.post(
                f"/api/writing/novels/{novel_id}/export",
                json={"mode": "path", "path": request_path},
            )
            message = _path_refused(response)
            assert str(tmp_path) not in message

        for request_path in (
            str(outside),
            str(lookalike),
            f"{interchange_root}/../outside",
            "../outside",
            str(interchange_root),
            "/",
        ):
            response = await client.post("/api/writing/novels/import", data={"path": request_path})
            assert _path_refused(response) == PATH_REFUSED_MESSAGE

        empty = await client.post("/api/writing/novels/import", data={"path": ""})
        assert empty.status_code == 422
        assert ["body", "path"] in [entry["loc"] for entry in empty.json()["detail"]]

        assert _snapshot_files(outside) == outside_snapshot
        assert _snapshot_files(lookalike) == lookalike_snapshot
        assert _snapshot_files(interchange_root) == root_snapshot
        novels = (await client.get("/api/writing/novels")).json()
        assert [novel["title"] for novel in novels] == ["Der Nebel"]


async def test_symlink_targets_and_parents_are_refused_without_touching_external_files(
    tmp_path: Path, interchange_root: Path
) -> None:
    external = tmp_path / "external"
    external.mkdir()
    sentinel = external / "sentinel.txt"
    sentinel.write_bytes(b"keep")

    external_archive = tmp_path / "external-archive"
    _write_archive(external_archive, "Extern")
    external_archive_snapshot = _snapshot_files(external_archive)

    target_link = interchange_root / "target-link"
    target_link.symlink_to(external, target_is_directory=True)
    parent_link = interchange_root / "parent-link"
    parent_link.symlink_to(external, target_is_directory=True)
    inside_dir = interchange_root / "inside-dir"
    inside_dir.mkdir()
    inside_link = interchange_root / "inside-link"
    inside_link.symlink_to(inside_dir, target_is_directory=True)

    archive_link = interchange_root / "archive-link"
    archive_link.symlink_to(external_archive, target_is_directory=True)
    real_archive = interchange_root / "real-archive"
    _write_archive(real_archive, "Innen")
    alias_archive = interchange_root / "alias-archive"
    alias_archive.symlink_to(real_archive, target_is_directory=True)
    import_parent_link = interchange_root / "import-parent-link"
    import_parent_link.symlink_to(external_archive, target_is_directory=True)

    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")

        for request_path in (
            str(target_link),
            str(parent_link / "export"),
            str(inside_link / "export"),
        ):
            response = await client.post(
                f"/api/writing/novels/{novel_id}/export",
                json={"mode": "path", "path": request_path},
            )
            assert _path_refused(response) == PATH_REFUSED_MESSAGE

        for request_path in (
            str(archive_link),
            str(alias_archive),
            str(import_parent_link / "sub"),
        ):
            response = await client.post("/api/writing/novels/import", data={"path": request_path})
            assert _path_refused(response) == PATH_REFUSED_MESSAGE

    assert target_link.is_symlink() and parent_link.is_symlink()
    assert sentinel.read_bytes() == b"keep"
    assert sorted(entry.name for entry in external.iterdir()) == ["sentinel.txt"]
    assert not (inside_dir / "export").exists()
    assert _snapshot_files(external_archive) == external_archive_snapshot
    # No imported novel came from the symlinked archive.
    async with _client() as client:
        novels = (await client.get("/api/writing/novels")).json()
        assert [novel["title"] for novel in novels] == ["Der Nebel"]


async def test_import_refuses_format_surface_symlinks_and_ignores_foreign_entries(
    tmp_path: Path, interchange_root: Path
) -> None:
    external_meta = tmp_path / "external-metadata.json"
    external_meta.write_bytes(b'{"title":"Extern"}')
    external_chapter = tmp_path / "external-chapter.md"
    external_chapter.write_bytes(b"---\ntitle: Extern\nposition: 0\n---\n\nText.\n")
    external_kb = tmp_path / "external-kb.md"
    external_kb.write_bytes(b"---\ntype: location\nname: Extern\n---\n\nText.\n")
    external_dir = tmp_path / "external-dir"
    external_dir.mkdir()
    snapshot = {
        "meta": external_meta.read_bytes(),
        "chapter": external_chapter.read_bytes(),
        "kb": external_kb.read_bytes(),
    }

    sym_meta = interchange_root / "sym-meta"
    _write_archive(sym_meta, "SymMeta")
    (sym_meta / "metadata.json").unlink()
    (sym_meta / "metadata.json").symlink_to(external_meta)

    sym_chapter = interchange_root / "sym-chapter"
    _write_archive(sym_chapter, "SymChapter")
    (sym_chapter / "chapters" / "00-eins.md").unlink()
    (sym_chapter / "chapters" / "00-eins.md").symlink_to(external_chapter)

    sym_kb = interchange_root / "sym-kb"
    _write_archive(sym_kb, "SymKb")
    (sym_kb / "kb").mkdir()
    (sym_kb / "kb" / "externe.md").symlink_to(external_kb)

    sym_chapters_dir = interchange_root / "sym-chapters-dir"
    _write_archive(sym_chapters_dir, "SymChaptersDir")
    for child in (sym_chapters_dir / "chapters").iterdir():
        child.unlink()
    (sym_chapters_dir / "chapters").rmdir()
    (sym_chapters_dir / "chapters").symlink_to(external_dir, target_is_directory=True)

    valid_meta = interchange_root / "valid-metadata.json"
    valid_meta.write_bytes(b'{"title":"Gueltig"}')
    sym_inside = interchange_root / "sym-inside"
    _write_archive(sym_inside, "SymInside")
    (sym_inside / "metadata.json").unlink()
    (sym_inside / "metadata.json").symlink_to(valid_meta)

    async with _client() as client:
        for request_path in (
            str(sym_meta),
            str(sym_chapter),
            str(sym_kb),
            str(sym_chapters_dir),
            str(sym_inside),
        ):
            response = await client.post("/api/writing/novels/import", data={"path": request_path})
            assert _path_refused(response) == PATH_REFUSED_MESSAGE

        foreign_ok = interchange_root / "foreign-ok"
        _write_archive(foreign_ok, "Fremd ignoriert")
        (foreign_ok / "foreign-link").symlink_to(external_meta)
        (foreign_ok / "chapters" / "ignored.txt").write_text("ignored")
        imported = await client.post("/api/writing/novels/import", data={"path": "foreign-ok"})
        assert imported.status_code == 201
        novel = await client.get(f"/api/writing/novels/{imported.json()['novel_id']}")
        assert novel.json()["title"] == "Fremd ignoriert"

    assert external_meta.read_bytes() == snapshot["meta"]
    assert external_chapter.read_bytes() == snapshot["chapter"]
    assert external_kb.read_bytes() == snapshot["kb"]


async def _replace_chapter_body(
    client: AsyncClient, novel_id: UUID, chapter_id: UUID, body: str
) -> None:
    archive = NovelArchive(
        title="Archiv",
        chapters=[
            ChapterFile(
                title="Kapitel",
                position=0,
                body=body,
                id=chapter_id,
                updated=datetime.now(UTC) + timedelta(days=1),
            )
        ],
        entities=[],
    )
    response = await client.post(
        "/api/writing/novels/import",
        data={"novel_id": str(novel_id)},
        files={"archive": ("replacement.zip", zip_bytes(serialize_archive(archive)))},
    )
    assert response.status_code == 201, response.text


async def test_deleting_book_removes_rescue_rows_and_keeps_usage_totals() -> None:
    async with _client() as client:
        novel_a = await _create_novel(client, "Buch A", chapter="Kapitel A")
        chapter_a = UUID(
            (await client.get(f"/api/writing/novels/{novel_a}/chapters")).json()[0]["id"]
        )
        old_scene = await client.post(
            f"/api/writing/chapters/{chapter_a}/scenes",
            json={"title": "Alt", "body": "Geretteter Text."},
        )
        assert old_scene.status_code == 201, old_scene.text
        await _replace_chapter_body(client, novel_a, chapter_a, "## Neu\n\nNeuer Text.\n")
        listed_a = (await client.get(f"/api/writing/novels/{novel_a}/displaced-scenes")).json()
        assert len(listed_a) == 1

        novel_b = await _create_novel(client, "Buch B", chapter="Kapitel B")
        chapter_b = UUID(
            (await client.get(f"/api/writing/novels/{novel_b}/chapters")).json()[0]["id"]
        )
        kept_scene = await client.post(
            f"/api/writing/chapters/{chapter_b}/scenes",
            json={"title": "Bleibt", "body": "Bleibender Text."},
        )
        assert kept_scene.status_code == 201, kept_scene.text
        await _replace_chapter_body(client, novel_b, chapter_b, "## Neu\n\nAnderer Text.\n")

        async with Session() as session:
            session.add(
                LlmUsageDaily(
                    user_id=LOCAL_USER_ID,
                    day=date(2026, 12, 25),
                    task_key="writing.rewrite",
                    provider_kind="anthropic",
                    model="claude-test",
                    calls=3,
                    errors=1,
                    input_tokens=10,
                    output_tokens=20,
                    cost_usd=0.1,
                    priced_calls=1,
                )
            )
            session.add(LlmAttemptKey(attempt_id=uuid4(), user_id=LOCAL_USER_ID))
            await session.commit()

        deleted = await client.delete(f"/api/writing/novels/{novel_a}")
        assert deleted.status_code == 204, deleted.text
        assert (
            await client.get(f"/api/writing/novels/{novel_a}/displaced-scenes")
        ).status_code == 404
        listed_b = (await client.get(f"/api/writing/novels/{novel_b}/displaced-scenes")).json()
        assert len(listed_b) == 1

    async with Session() as session:
        rescue_a = await session.scalar(
            text("SELECT count(*) FROM scene_versions WHERE novel_id = :id"),
            {"id": novel_a},
        )
        usage_calls = await session.scalar(
            text(
                "SELECT calls FROM llm_usage_daily "
                "WHERE user_id = :user_id AND task_key = 'writing.rewrite'"
            ),
            {"user_id": LOCAL_USER_ID},
        )
        attempts = await session.scalar(
            text("SELECT count(*) FROM llm_attempt_keys WHERE user_id = :user_id"),
            {"user_id": LOCAL_USER_ID},
        )
    assert rescue_a == 0
    assert usage_calls == 3
    assert attempts == 1


async def test_zip_export_excludes_versions_comments_and_rescue_data() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Archiv", chapter="Kapitel")
        chapter_id = UUID(
            (await client.get(f"/api/writing/novels/{novel_id}/chapters")).json()[0]["id"]
        )
        old_text = "Alter Text nur in der Rettung."
        old_scene = await client.post(
            f"/api/writing/chapters/{chapter_id}/scenes",
            json={"title": "Alt", "body": old_text},
        )
        assert old_scene.status_code == 201, old_scene.text
        comment_body = "Geheimer Kommentar."
        comment = await client.post(
            f"/api/writing/scenes/{old_scene.json()['id']}/comments",
            json={"body": comment_body},
        )
        assert comment.status_code == 201, comment.text
        await _replace_chapter_body(client, novel_id, chapter_id, "## Neu\n\nImportierter Text.\n")
        listed = (await client.get(f"/api/writing/novels/{novel_id}/displaced-scenes")).json()
        assert len(listed) == 1
        exported = await client.post(f"/api/writing/novels/{novel_id}/export", json={"mode": "zip"})
        assert exported.status_code == 200, exported.text
        assert exported.headers["content-type"] == "application/zip"

    with zipfile.ZipFile(io.BytesIO(exported.content)) as bundle:
        names = sorted(bundle.namelist())
        combined = "\n".join(bundle.read(name).decode("utf-8", errors="replace") for name in names)
    assert names
    assert all(name == "metadata.json" or name.startswith("chapters/") for name in names)
    assert not any(
        marker in name for name in names for marker in ("scene_versions", "comment", "rescue")
    )
    assert old_text not in combined
    assert comment_body not in combined
    assert "Importierter Text." in combined
    archive = parse_archive(open_zip(exported.content))
    assert len(archive.chapters) == 1
