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
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from docx import Document
from httpx import ASGITransport, AsyncClient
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
from app.kernel.testing.epub import read_book

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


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
    """Valid archive-shaped ZIP bytes whose entries claim encryption.

    `zipfile` refuses `read()` with RuntimeError ("password required") — the
    failure an archive from an encryption tool arrives with, not BadZipFile.
    The metadata.json marker stays readable (encryption covers entry bytes,
    never the central directory), so detection names the archive and the
    read path is what fails.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as bundle:
        bundle.writestr(zipfile.ZipInfo("metadata.json"), b'{"title": "X"}')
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


async def test_export_docx_answers_word_bytes_with_chapter_heading() -> None:
    """mode=docx answers the Word media type named <slug>.docx; the bytes
    reopen as a manuscript whose Heading 1 is the chapter (D1 mirror)."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")

        response = await client.post(
            f"/api/writing/novels/{novel_id}/export", json={"mode": "docx"}
        )

        assert response.status_code == 200
        assert response.headers["content-type"] == (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        assert response.headers["content-disposition"] == 'attachment; filename="der-nebel.docx"'
        document = Document(io.BytesIO(response.content))
        assert document.core_properties.title == "Der Nebel"
        headings: list[tuple[str, str]] = []
        for paragraph in document.paragraphs:
            name = paragraph.style.name if paragraph.style is not None else None
            if name is not None and name.startswith("Heading"):
                headings.append((name, paragraph.text))
        assert headings == [("Heading 1", "Erstes Kapitel")]


async def test_export_epub_answers_epub_bytes_with_chapter_headings() -> None:
    """mode=epub answers the EPUB media type named <slug>.epub; the bytes
    reopen as a book whose spine is the chapter (D10 mirror)."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")

        response = await client.post(
            f"/api/writing/novels/{novel_id}/export", json={"mode": "epub"}
        )

        assert response.status_code == 200
        assert response.headers["content-type"] == "application/epub+zip"
        assert response.headers["content-disposition"] == 'attachment; filename="der-nebel.epub"'
        book = read_book(response.content)
        assert book.get_metadata("DC", "title") == [("Der Nebel", {})]
        spine = [idref for idref, _linear in book.spine]
        assert len(spine) == 1
        chapter = book.get_item_with_id(spine[0])
        assert chapter is not None
        assert "<h1>Erstes Kapitel</h1>" in chapter.get_content().decode()


async def test_a_failing_epub_writer_stamps_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """A rendering error leaves the trace NULL: the stamp follows the bytes,
    never precedes them (the docx writer's own pin)."""

    def failing_writer(archive: object) -> bytes:
        raise RuntimeError("render failed")

    monkeypatch.setattr("app.capabilities.writing.interchange.write_epub", failing_writer)
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")

        with pytest.raises(RuntimeError, match="render failed"):
            # The ASGI transport carries the unhandled error to the test
            # instead of a 500 body — the row's truth is what the test pins.
            await client.post(f"/api/writing/novels/{novel_id}/export", json={"mode": "epub"})

        after = await client.get(f"/api/writing/novels/{novel_id}")
        assert after.json()["last_exported_at"] is None


async def test_a_chapter_less_epub_export_is_refused_by_name_and_stamps_nothing() -> None:
    """A novel with no chapters has no valid EPUB book (the spine needs at
    least one document): the kernel refuses by name and the capability
    answers its coded 422 — no stub book, no export trace."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")

        refused = await client.post(f"/api/writing/novels/{novel_id}/export", json={"mode": "epub"})

        assert refused.status_code == 422, refused.text
        detail = refused.json()["detail"]
        assert detail["code"] == "archive_invalid"
        assert detail["file"] == "<epub>"

        after = await client.get(f"/api/writing/novels/{novel_id}")
        assert after.json()["last_exported_at"] is None


async def test_epub_export_records_the_timestamp() -> None:
    """An ePub export leaves the same trace as the ZIP delivery."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")
        before = await client.get(f"/api/writing/novels/{novel_id}")
        assert before.json()["last_exported_at"] is None

        exported = await client.post(
            f"/api/writing/novels/{novel_id}/export", json={"mode": "epub"}
        )
        assert exported.status_code == 200

        after = await client.get(f"/api/writing/novels/{novel_id}")
        assert after.json()["last_exported_at"] is not None


async def test_docx_export_records_the_timestamp() -> None:
    """A DOCX export leaves the same trace as the ZIP delivery."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")
        before = await client.get(f"/api/writing/novels/{novel_id}")
        assert before.json()["last_exported_at"] is None

        exported = await client.post(
            f"/api/writing/novels/{novel_id}/export", json={"mode": "docx"}
        )
        assert exported.status_code == 200

        after = await client.get(f"/api/writing/novels/{novel_id}")
        assert after.json()["last_exported_at"] is not None


async def test_a_failing_docx_writer_stamps_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """A rendering error leaves the trace NULL: the stamp follows the bytes,
    never precedes them."""

    def failing_writer(archive: object) -> bytes:
        raise RuntimeError("render failed")

    monkeypatch.setattr("app.capabilities.writing.interchange.write_docx", failing_writer)
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")

        with pytest.raises(RuntimeError, match="render failed"):
            # The ASGI transport carries the unhandled error to the test
            # instead of a 500 body — the row's truth is what the test pins.
            await client.post(f"/api/writing/novels/{novel_id}/export", json={"mode": "docx"})

        after = await client.get(f"/api/writing/novels/{novel_id}")
        assert after.json()["last_exported_at"] is None


async def test_unwired_export_modes_refuse_by_named_mode_and_stamp_nothing() -> None:
    """A download mode without a writer is a named 422 on mode - never a 500,
    and no export trace is written. PDF's writer lands in Task 5; the pin
    stays on it, whatever the menu carries."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")

        refused = await client.post(f"/api/writing/novels/{novel_id}/export", json={"mode": "pdf"})
        assert refused.status_code == 422, refused.text
        detail = refused.json()["detail"]
        assert ["body", "mode"] in [entry["loc"] for entry in detail]
        assert "pdf" in detail[0]["msg"]

        after = await client.get(f"/api/writing/novels/{novel_id}")
        assert after.json()["last_exported_at"] is None


async def test_a_missing_novel_docx_export_is_404() -> None:
    """mode=docx on an absent novel is the scoped 404, like ZIP."""
    async with _client() as client:
        missing = await client.post(f"/api/writing/novels/{uuid4()}/export", json={"mode": "docx"})
        assert missing.status_code == 404


async def test_export_path_writes_and_refuses_non_empty_target(tmp_path: Path) -> None:
    """mode=path writes the archive to disk and refuses to shrink an existing one."""
    target = tmp_path / "export"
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


async def test_export_path_unwritable_is_422_named(tmp_path: Path) -> None:
    """An unreachable target is a 422 naming `path`, carrying the OS reason."""
    blocker = tmp_path / "blocker"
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


async def test_export_path_target_that_is_a_file_is_422_named(tmp_path: Path) -> None:
    """An existing file is not an export target: the truth is "is a file", 422."""
    target = tmp_path / "already-here"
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


async def test_path_export_records_the_timestamp(tmp_path: Path) -> None:
    """A path export leaves the same trace as the ZIP delivery."""
    target = tmp_path / "export"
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


async def test_a_refused_path_export_records_nothing(tmp_path: Path) -> None:
    """A refused export leaves no trace: the column stays None."""
    target = tmp_path / "export"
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
            "warnings",
        }
        novel_id = UUID(report["novel_id"])
        assert report["chapters_new"] == 1
        assert report["entities_new"] == 1
        assert report["unanchored_comments"] == 0
        assert report["conflicts"] == []
        assert report["metadata_conflicts"] == []
        assert report["normalizations"] == []
        # The warnings channel is mandatory: a clean archive import has none.
        assert report["warnings"] == []

        # Real state, through the API: the novel, its chapter, its entity exist.
        novel = await client.get(f"/api/writing/novels/{novel_id}")
        assert novel.status_code == 200
        assert novel.json()["title"] == "Der Import"
        chapters = await client.get(f"/api/writing/novels/{novel_id}/chapters")
        assert [chapter["title"] for chapter in chapters.json()] == ["Kapitel eins"]
        entities = await client.get(f"/api/knowledge/novels/{novel_id}/entities")
        assert [entity["name"] for entity in entities.json()] == ["Vega"]


async def test_import_path_merge_into_existing(tmp_path: Path) -> None:
    """A path import into an existing novel merges; report counts match the DB."""
    export = tmp_path / "export"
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


async def test_directory_over_cap_is_422_at_api_level(tmp_path: Path) -> None:
    """A server-side directory whose files expand past the cap answers 422,
    not 500 — the tree's named refusal reaches the HTTP surface (#367)."""
    from app.kernel.interchange.tree import MAX_UNCOMPRESSED_BYTES

    source = tmp_path / "big"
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


async def test_import_path_source_unreachable_is_422_named(tmp_path: Path) -> None:
    """A server-side path that is not there is a 422 naming `path` — not a
    500 and not a 404, and without the OS's own words for why it is not
    there: that answer would be a filesystem oracle."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import", data={"path": str(tmp_path / "missing")}
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert ["body", "path"] in [entry["loc"] for entry in detail]
        assert detail[0]["msg"].endswith(": is not a readable directory")
        assert "No such file" not in detail[0]["msg"]


async def test_import_path_answers_one_way_for_missing_and_non_directory(
    tmp_path: Path,
) -> None:
    """A missing path and an existing regular file are the same 422: the
    form must not tell the caller which of the two the server sees."""
    existing = tmp_path / "plain.txt"
    existing.write_text("not an archive")
    missing = tmp_path / "missing"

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
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A permission failure is refused like any other unreadable path: the
    OS's ``strerror`` would disclose existence and access state."""
    existing = tmp_path / "export"
    existing.mkdir()

    def denied(_path: Path) -> None:
        raise PermissionError(13, "Permission denied", str(_path))

    monkeypatch.setattr("app.capabilities.writing.interchange.open_directory", denied)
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


# ---- foreign formats at the same door (design D1/D2/D6/D9) ----


def _docx_bytes(title: str | None = None) -> bytes:
    """A small DOCX through python-docx directly: the reader's independent generator."""
    document = Document()
    if title is not None:
        document.core_properties.title = title
    document.add_heading("Kapitel eins", level=1)
    document.add_paragraph("Der Anfang.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _docx_with_table() -> bytes:
    document = Document()
    document.add_heading("Kapitel eins", level=1)
    document.add_paragraph("Der Anfang.")
    document.add_table(rows=2, cols=2)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _foreign_zip(entries: dict[str, bytes]) -> bytes:
    """A DOCX-shaped container: the two markers plus the caller's entries."""
    payload = {
        "[Content_Types].xml": b"<Types/>",
        "word/document.xml": b"<w:document/>",
        **entries,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as bundle:
        for name, data in payload.items():
            bundle.writestr(name, data)
    return buffer.getvalue()


async def test_import_docx_as_new_novel() -> None:
    """A DOCX upload becomes a new novel; the core-properties title names it."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("manuskript.docx", _docx_bytes(title="Der Nebel"))},
        )
        assert response.status_code == 201, response.text
        report = response.json()
        assert report["chapters_new"] == 1
        assert report["warnings"] == []
        novel = await client.get(f"/api/writing/novels/{report['novel_id']}")
        assert novel.json()["title"] == "Der Nebel"
        chapters = await client.get(f"/api/writing/novels/{report['novel_id']}/chapters")
        assert [chapter["title"] for chapter in chapters.json()] == ["Kapitel eins"]


async def test_import_docx_reports_the_named_table_loss() -> None:
    """D2: a dropped table is named in the report's warnings channel."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("manuskript.docx", _docx_with_table())},
        )
        assert response.status_code == 201, response.text
        assert response.json()["warnings"] == [
            {"code": "table", "count": 1, "source": "word/document.xml"}
        ]


async def test_import_docx_title_comes_from_the_file_name_stem() -> None:
    """D9: a Word file saved without properties imports under its stem."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("Mein Import.docx", _docx_bytes())},
        )
        assert response.status_code == 201, response.text
        novel = await client.get(f"/api/writing/novels/{response.json()['novel_id']}")
        assert novel.json()["title"] == "Mein Import"


async def test_import_docx_without_any_title_source_is_refused() -> None:
    """D9's last resort: no core title and no usable file name is a named
    refusal, never a stored invented title."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": (".docx", _docx_bytes())},
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["code"] == "untitled-manuscript"
        assert detail["file"] == "<archive>"


async def test_import_epub_as_new_novel() -> None:
    """An EPUB upload becomes a new novel: the package's dc:title names it,
    the spine is the chapter order and its nav entries the chapter titles."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={
                "archive": (
                    "manuskript.epub",
                    (_FIXTURES / "reordered-nav.epub").read_bytes(),
                )
            },
        )
        assert response.status_code == 201, response.text
        report = response.json()
        assert report["chapters_new"] == 3
        assert report["warnings"] == []
        novel = await client.get(f"/api/writing/novels/{report['novel_id']}")
        assert novel.json()["title"] == "Spine- und Nav-Reihenfolge"
        chapters = await client.get(f"/api/writing/novels/{report['novel_id']}/chapters")
        assert [chapter["title"] for chapter in chapters.json()] == [
            "Erster Akt",
            "Zweiter Akt",
            "Dritter Akt",
        ]


async def test_import_epub_title_comes_from_the_file_name_stem() -> None:
    """D9: an EPUB without dc:title imports under the upload name's stem."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={
                "archive": (
                    "Mein Import.epub",
                    (_FIXTURES / "metadata-poor.epub").read_bytes(),
                )
            },
        )
        assert response.status_code == 201, response.text
        novel = await client.get(f"/api/writing/novels/{response.json()['novel_id']}")
        assert novel.json()["title"] == "Mein Import"


async def test_import_epub_without_any_title_source_is_refused() -> None:
    """D9's last resort on the ePub side: no package title and no usable
    file name is the same named refusal the DOCX reader raises."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": (".epub", (_FIXTURES / "metadata-poor.epub").read_bytes())},
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["code"] == "untitled-manuscript"
        assert detail["file"] == "<archive>"


async def test_import_epub_reports_the_named_losses() -> None:
    """D2: the ePub losses ride the one report, per class with count and
    part - the committed lossy fixture's inventory, in the report's stable
    class order."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={
                "archive": (
                    "verlustreich.epub",
                    (_FIXTURES / "losses.epub").read_bytes(),
                )
            },
        )
        assert response.status_code == 201, response.text
        assert response.json()["warnings"] == [
            {"code": "table", "count": 1, "source": "EPUB/kapitel.xhtml"},
            {"code": "image", "count": 2, "source": "EPUB/kapitel.xhtml"},
            {"code": "script", "count": 1, "source": "EPUB/kapitel.xhtml"},
            {"code": "media", "count": 1, "source": "EPUB/kapitel.xhtml"},
            {"code": "unknown-element", "count": 3, "source": "EPUB/kapitel.xhtml"},
        ]


async def test_import_unknown_format_is_refused_by_name() -> None:
    """Not a ZIP at all, and a ZIP with neither format's signature: both are
    the named unknown format, not a library's crash."""
    plain_zip = io.BytesIO()
    with zipfile.ZipFile(plain_zip, "w") as bundle:
        bundle.writestr("roman.md", b"Text")
    async with _client() as client:
        for payload in (b"kein container", plain_zip.getvalue()):
            response = await client.post(
                "/api/writing/novels/import", files={"archive": ("datei.bin", payload)}
            )
            assert response.status_code == 422
            assert response.json()["detail"]["code"] == "format-unknown"


async def test_import_oversized_foreign_container_is_refused_before_the_library() -> None:
    """A lying header expands far past the tree cap while the compressed
    bytes stay tiny: the pre-scan refuses, the 20 MB cap never fired."""
    data = bytearray(_foreign_zip({}))
    central = data.find(b"PK\x01\x02")
    struct.pack_into("<I", data, central + 24, 200_000_000)
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import", files={"archive": ("bombe.docx", bytes(data))}
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["code"] == "container-oversized"
        assert "expands" in detail["reason"]


async def test_import_entity_unsafe_container_is_refused() -> None:
    dtd = (
        b"<?xml version='1.0'?>"
        b"<!DOCTYPE document [<!ENTITY a 'aaaa'><!ENTITY b '&a;&a;'>]> <w:document/>"
    )
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("dokument.docx", _foreign_zip({"word/settings.xml": dtd}))},
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["code"] == "entity-unsafe"
        assert detail["file"] == "word/settings.xml"


async def test_import_encrypted_foreign_container_is_refused() -> None:
    data = bytearray(_foreign_zip({}))
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        position = 0
        while (found := data.find(signature, position)) >= 0:
            flags = struct.unpack_from("<H", data, found + flag_offset)[0]
            struct.pack_into("<H", data, found + flag_offset, flags | 0x1)
            position = found + 4
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import", files={"archive": ("locked.docx", bytes(data))}
        )
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "container-encrypted"


async def test_import_archive_at_the_door_as_a_new_novel() -> None:
    """D6: the same door accepts a Narrare archive as a new novel — its title
    is the metadata.json's own."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("der-import.zip", _archive_zip("Am Regal"))},
        )
        assert response.status_code == 201, response.text
        novel = await client.get(f"/api/writing/novels/{response.json()['novel_id']}")
        assert novel.json()["title"] == "Am Regal"


_FIXTURES = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "interchange"

_LOSSY_FIXTURE = _FIXTURES / "lossy.docx"


def _damaged_docx_bytes() -> bytes:
    """The committed lossy fixture with one flipped payload byte in its
    image part: python-docx unpacks every related part's blob at open, so
    the damage is the file's fault there — ordinary corruption, no exploit."""
    data = bytearray(_LOSSY_FIXTURE.read_bytes())
    name_at = data.find(b"word/media/image1.png")
    local = data.rfind(b"PK\x03\x04", 0, name_at)
    name_length = struct.unpack_from("<H", data, local + 26)[0]
    extra_length = struct.unpack_from("<H", data, local + 28)[0]
    data[local + 30 + name_length + extra_length] ^= 0xFF
    return bytes(data)


async def test_import_docx_with_a_damaged_binary_part_is_422_named() -> None:
    """A DOCX whose image part is corrupted answers the named container
    refusal at the door — never a 500, the open failure is the file's."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("beschaedigt.docx", _damaged_docx_bytes())},
        )
        assert response.status_code == 422, response.text
        detail = response.json()["detail"]
        assert detail["code"] == "container-invalid"
        # The open is of the document as a whole; the reason carries the
        # decoder's answer (the damaged stream), the code the surface
        # localizes is the stable one.
        assert "decompressing" in detail["reason"] or "unreadable" in detail["reason"]


async def test_import_native_merge_without_metadata_still_merges() -> None:
    """The native merge the 2.x shelf shipped: ZIP bytes holding only
    chapters/*.md (and kb/*.md), no metadata.json. The format's metadata is
    optional on the merge path, so content-based detection must not turn the
    format's own merge into a foreign file."""
    full = zip_bytes(
        serialize_archive(
            NovelArchive(
                title="Der Nebel",
                chapters=[ChapterFile(title="Aus dem Merge", position=0, body="Der Merge.\n")],
                entities=[
                    EntityFile(name="Vega", type="location", aliases=[], tags=[], body="Station.\n")
                ],
            )
        )
    )
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(full)) as source,
        zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for info in source.infolist():
            if info.filename != "metadata.json":
                target.writestr(info, source.read(info))
    merge = buffer.getvalue()

    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel", chapter="Erstes Kapitel")
        merged = await client.post(
            "/api/writing/novels/import",
            files={"archive": ("merge.zip", merge)},
            data={"novel_id": str(novel_id)},
        )
        assert merged.status_code == 201, merged.text
        report = merged.json()
        assert UUID(report["novel_id"]) == novel_id
        assert report["chapters_new"] == 1
        assert report["entities_new"] == 1
        chapters = await client.get(f"/api/writing/novels/{novel_id}/chapters")
        assert [chapter["title"] for chapter in chapters.json()] == [
            "Erstes Kapitel",
            "Aus dem Merge",
        ]
