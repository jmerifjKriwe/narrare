# The German face's own quotes and dashes are the prose these tests assert
# literally — intentional characters, not confusable typos.
# ruff: noqa: RUF001
"""ePub export writer: the hub mirrored into an EPUB 3 book (design D10/D7).

The export tests reopen the writer's bytes with ebooklib and read metadata,
spine and chapter documents back - parsed structure is the contract, never
bytes (the heading tests read parsed elements, so the serializer's
self-closed form is not pinned). The determinism pin is byte-level and
literal: the same archive in, the same EPUB bytes out, every ZIP entry
stamped at the kernel's ZIP epoch and dcterms:modified at the pinned
instant - and one write under an American zone still yields the complete
book (the local shape of the epoch must never fall before 1980). The
scene headings follow the docx writer's mirror (D7): a titled scene gets
Heading 2, a lone untitled scene gets none, an untitled scene among
several gets an empty Heading 2, and an empty chapter exports as its
Heading 1 alone. The Unicode case pins that no reader-facing name is
escaped into an entity, in the chapter, the nav and the NCX.
"""

from __future__ import annotations

import io
import os
import time
import zipfile
from typing import Any, cast

import pytest
from ebooklib import epub
from lxml import etree  # pyright: ignore[reportMissingTypeStubs, reportUnknownVariableType]  # no lxml stubs; the docx file's convention

from app.kernel.interchange.archive import ArchiveError, ChapterFile, NovelArchive
from app.kernel.interchange.epub import write_epub
from app.kernel.interchange.tree import ZIP_EPOCH

_READ_EPUB = cast("Any", epub.read_epub)  # pyright: ignore[reportUnknownMemberType]
_XML_PARSE = cast("Any", etree.fromstring)  # pyright: ignore[reportUnknownMemberType]
"""The two partially-typed ebooklib/lxml entries, one cast alias each at
this import site - the docx file's convention, the test surface typed."""
"""ebooklib's reader names its first parameter nowhere (reader.py:485); one cast
alias at this import site, the docx file's convention - the test surface above
stays typed."""


def _book(data: bytes) -> Any:
    return _READ_EPUB(io.BytesIO(data))


def _document(book: Any, file_name: str) -> str:
    item = next(item for item in book.get_items() if item.file_name == file_name)
    return item.get_content().decode("utf-8")


def _body(book: Any, file_name: str) -> str:
    item = next(item for item in book.get_items() if item.file_name == file_name)
    return item.get_body_content().decode("utf-8")


_XHTML = "http://www.w3.org/1999/xhtml"
"""The chapter documents' namespace; the xpath prefix resolves against it."""


def _xpath(book: Any, file_name: str, expression: str) -> list[Any]:
    """A parsed document's nodes for one xpath - the assertions read
    elements, never the serializer's self-closed spelling."""
    root = _XML_PARSE(_document(book, file_name).encode())
    return cast("list[Any]", root.xpath(expression, namespaces={"xhtml": _XHTML}))


def _texts(nodes: list[Any]) -> list[str]:
    """Each node's words as one string, whatever elements nest inside."""
    return ["".join(node.itertext()) for node in nodes]


def _entry(data: bytes, name: str) -> str:
    """The container's stored bytes for one entry. A re-read book's
    get_content() re-renders the document through ebooklib's template and
    answers the reader's own defaults on the root - the stored entry is
    what the writer actually emitted, and what a reader unpacks."""
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        return bundle.read(name).decode("utf-8")


def _html_lang(data: bytes, name: str) -> str | None:
    """A stored document's html lang attribute, from its own bytes."""
    root = _XML_PARSE(_entry(data, name).encode())
    return cast("str | None", root.get("lang"))


def _archive() -> NovelArchive:
    """The docx writer's own content, plus one multi-scene chapter: the
    mirror both foreign writers render (design D1/D10)."""
    return NovelArchive(
        title="Der Nebel",
        author="A. Autor",
        language="de",
        chapters=[
            ChapterFile(
                title="Kapitel eins",
                position=0,
                body=(
                    "## Anfang\n\n"
                    "Hallo *kursiv* und **fett** und Zeile zwei.\n\n"
                    "- eins\n"
                    "- zwei\n\n"
                    "1. erstens\n"
                    "2. zweitens\n\n"
                    "---\n\n"
                    "Nach dem Umbruch.\n"
                ),
            ),
            ChapterFile(title="Kapitel zwei", position=1, body="Ein unbetitelter Anfang.\n"),
            ChapterFile(
                title="Kapitel drei",
                position=2,
                body="## Erste\n\nDer erste Absatz.\n\n##\n\nDie unbetitelte Szene.\n",
            ),
            ChapterFile(title="", position=3, body=""),
        ],
    )


def test_metadata_carries_title_author_and_language() -> None:
    data = write_epub(_archive())
    book = _book(data)
    assert book.get_metadata("DC", "title") == [("Der Nebel", {})]
    assert book.get_metadata("DC", "creator") == [("A. Autor", {"id": "creator"})]
    assert book.get_metadata("DC", "language") == [("de", {})]
    # The archive's language rides the documents too (M2's carry case).
    assert _html_lang(data, "EPUB/chapter00.xhtml") == "de"


def test_absent_author_and_language_are_not_invented() -> None:
    archive = NovelArchive(
        title="Ohne Herkunft", chapters=[ChapterFile(title="Kapitel", position=0, body="Prosa.\n")]
    )
    data = write_epub(archive)
    book = _book(data)
    assert book.get_metadata("DC", "creator") == []
    assert book.get_metadata("DC", "language") == []
    # No language carried, none invented: the stored documents' lang renders
    # empty - never ebooklib's "en" default - and so does the nav's.
    assert _html_lang(data, "EPUB/chapter00.xhtml") == ""
    assert _html_lang(data, "EPUB/nav.xhtml") == ""


def test_identifier_is_content_derived() -> None:
    """The one stable identifier the EPUB spec wants: derived from the
    archive's own bytes - never the random uuid4 ebooklib defaults to, and
    never a constant: one changed word is a different edition."""
    (identifier, _) = _book(write_epub(_archive())).get_metadata("DC", "identifier")[0]
    assert identifier.startswith("urn:uuid:")

    changed = _archive()
    changed.chapters[0].body = changed.chapters[0].body.replace("Hallo", "Hi")
    (edition, _) = _book(write_epub(changed)).get_metadata("DC", "identifier")[0]
    assert edition != identifier

    (again, _) = _book(write_epub(_archive())).get_metadata("DC", "identifier")[0]
    assert again == identifier


def test_spine_order_is_the_chapter_order() -> None:
    book = _book(write_epub(_archive()))
    assert [idref for idref, _linear in book.spine] == [
        "chapter00",
        "chapter01",
        "chapter02",
        "chapter03",
    ]


def test_nav_and_ncx_name_the_chapters() -> None:
    book = _book(write_epub(_archive()))
    nav = _document(book, "nav.xhtml")
    assert "Kapitel eins" in nav
    assert "Kapitel drei" in nav
    assert "chapter00.xhtml" in nav
    ncx = _document(book, "toc.ncx")
    assert "Kapitel eins" in ncx
    assert "chapter00.xhtml" in ncx


def test_titled_scene_heading_and_subset_prose_survive() -> None:
    book = _book(write_epub(_archive()))
    first = _document(book, "chapter00.xhtml")
    assert "<h1>Kapitel eins</h1>" in first
    assert "<h2>Anfang</h2>" in first
    assert "<p>Hallo <em>kursiv</em> und <strong>fett</strong> und Zeile zwei.</p>" in first
    assert "<ul>" in first and "<li>eins</li>" in first and "<li>zwei</li>" in first
    assert "<ol>" in first and "<li>erstens</li>" in first and "<li>zweitens</li>" in first
    assert "<hr/>" in first
    assert "<p>Nach dem Umbruch.</p>" in first


def test_a_lone_untitled_scene_gets_no_heading() -> None:
    book = _book(write_epub(_archive()))
    second = _body(book, "chapter01.xhtml")
    assert "<h1>Kapitel zwei</h1>" in second
    assert "<h2>" not in second
    assert "Ein unbetitelter Anfang." in second


def test_an_untitled_scene_among_several_is_an_empty_heading() -> None:
    book = _book(write_epub(_archive()))
    third = _body(book, "chapter02.xhtml")
    assert "<h1>Kapitel drei</h1>" in third
    # Read as elements, not as the serializer's spelling: the second
    # Heading 2 exists and carries no words - the untitled scene's marker.
    assert _texts(_xpath(book, "chapter02.xhtml", "//xhtml:h2")) == ["Erste", ""]
    assert "Die unbetitelte Szene." in third


def test_an_empty_chapter_is_its_heading_alone() -> None:
    """The D7 exception: no scene is invented for a chapter with none - the
    document carries one empty Heading 1 and nothing else."""
    book = _book(write_epub(_archive()))
    assert _texts(_xpath(book, "chapter03.xhtml", "//xhtml:h1")) == [""]
    assert _xpath(book, "chapter03.xhtml", "//xhtml:h2") == []
    assert _xpath(book, "chapter03.xhtml", "//xhtml:p") == []


def test_unicode_titles_and_prose_are_written_verbatim() -> None:
    archive = NovelArchive(
        title="Der Klang des Eises – ❄",
        chapters=[
            ChapterFile(
                title="Schnee & Eis <im> Frühling",
                position=0,
                body="Der Frost „hält“ – still.\n",
            )
        ],
    )
    book = _book(write_epub(archive))
    assert book.get_metadata("DC", "title")[0][0] == "Der Klang des Eises – ❄"
    assert _texts(_xpath(book, "chapter00.xhtml", "//xhtml:h1")) == ["Schnee & Eis <im> Frühling"]
    assert _texts(_xpath(book, "chapter00.xhtml", "//xhtml:p")) == ["Der Frost „hält“ – still."]


def test_entity_shaped_titles_read_back_in_the_chapter_nav_and_ncx() -> None:
    """A & and a < in a chapter's name survive everywhere a reader looks:
    the parsed words are the title itself, never the escape form - in the
    chapter document, the EPUB3 nav and the NCX alike."""
    title = "Schnee & Eis <im> Frühling"
    archive = NovelArchive(
        title="Der Nebel", chapters=[ChapterFile(title=title, position=0, body="Prosa.\n")]
    )
    book = _book(write_epub(archive))
    assert _texts(_xpath(book, "chapter00.xhtml", "//xhtml:h1")) == [title]
    assert title in _texts(_xpath(book, "nav.xhtml", "//xhtml:a"))
    ncx_root = _XML_PARSE(_document(book, "toc.ncx").encode())
    assert title in "".join(ncx_root.itertext())


def test_an_ordered_list_starting_past_one_carries_its_start() -> None:
    """The subset's start number rides the list element: a list that opens
    at 3 reads as 3, 4, ... - not silently renumbered to 1, 2."""
    archive = NovelArchive(
        title="Ab drei",
        chapters=[ChapterFile(title="Kapitel", position=0, body="3. dritens\n4. viertens\n")],
    )
    book = _book(write_epub(archive))
    lists = _xpath(book, "chapter00.xhtml", "//xhtml:body/xhtml:ol")
    assert len(lists) == 1
    assert lists[0].get("start") == "3"
    assert _texts(_xpath(book, "chapter00.xhtml", "//xhtml:li")) == ["dritens", "viertens"]


def test_a_hard_break_renders_as_a_line_break() -> None:
    archive = NovelArchive(
        title="Umbruch",
        chapters=[ChapterFile(title="Kapitel", position=0, body="Zeile eins  \nZeile zwei.\n")],
    )
    book = _book(write_epub(archive))
    breaks = _xpath(book, "chapter00.xhtml", "//xhtml:p/xhtml:br")
    assert len(breaks) == 1
    assert _texts(_xpath(book, "chapter00.xhtml", "//xhtml:p")) == ["Zeile einsZeile zwei."]


def test_a_nested_list_renders_inside_its_item() -> None:
    archive = NovelArchive(
        title="Stufen",
        chapters=[ChapterFile(title="Kapitel", position=0, body="- eins\n  - tief\n- zwei\n")],
    )
    book = _book(write_epub(archive))
    outer = _xpath(book, "chapter00.xhtml", "//xhtml:body/xhtml:ul")
    assert len(outer) == 1
    nested = _xpath(book, "chapter00.xhtml", "//xhtml:body/xhtml:ul/xhtml:li/xhtml:ul")
    assert len(nested) == 1
    nested_items = _xpath(
        book, "chapter00.xhtml", "//xhtml:body/xhtml:ul/xhtml:li/xhtml:ul/xhtml:li"
    )
    assert _texts(nested_items) == ["tief"]
    outer_items = outer[0].xpath("xhtml:li", namespaces={"xhtml": _XHTML})
    assert len(outer_items) == 2
    # The second item's own words; the first item's itertext carries the
    # nested list's too, so only the last item's text asserts by name.
    assert _texts(outer_items[1:]) == ["zwei"]


def test_the_container_carries_no_wall_clock() -> None:
    """The determinism pin, literal: every ZIP entry sits at the kernel's
    ZIP epoch (mimetype first and stored, the OCF's rule) and
    dcterms:modified is the pinned instant - no entry reads the host's
    clock, so no zone or run can move the bytes."""
    data = write_epub(_archive())
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        infos = bundle.infolist()
        assert infos[0].filename == "mimetype"
        assert infos[0].compress_type == zipfile.ZIP_STORED
        for info in infos:
            assert info.date_time == ZIP_EPOCH, (info.filename, info.date_time)
        opf = next(name for name in bundle.namelist() if name.endswith(".opf"))
        assert b'property="dcterms:modified">1980-01-02T00:00:00Z<' in bundle.read(opf)


def test_the_writer_is_independent_of_the_host_zone() -> None:
    """West of UTC the epoch's LOCAL shape falls before 1980, where zipfile
    refuses - a failure the raw writer swallows into a stub. The write must
    still produce the complete book, every entry at the kernel's epoch."""
    original = os.environ.get("TZ")
    os.environ["TZ"] = "America/New_York"
    time.tzset()
    try:
        data = write_epub(_archive())
    finally:
        if original is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = original
        time.tzset()
    book = _book(data)
    assert [idref for idref, _linear in book.spine] == [
        "chapter00",
        "chapter01",
        "chapter02",
        "chapter03",
    ]
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        assert bundle.infolist()[0].filename == "mimetype"
        for info in bundle.infolist():
            assert info.date_time == ZIP_EPOCH, (info.filename, info.date_time)


def test_a_failed_write_raises_instead_of_delivering_a_stub(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ebooklib swallows a failed write into a False return; the writer
    raises - a stub or empty buffer is an error, never a delivered book."""

    def failing_write(target: object, book: object, options: dict[str, object]) -> bool:
        return False

    monkeypatch.setattr("app.kernel.interchange.epub.epub.write_epub", failing_write)
    with pytest.raises(RuntimeError, match="returned no book"):
        write_epub(_archive())


def test_a_novel_without_chapters_is_refused_by_name() -> None:
    """The spec's spine needs at least one document; an empty book is not
    the novel. The kernel refuses by name before any bytes are written."""
    with pytest.raises(ArchiveError) as refused:
        write_epub(NovelArchive(title="Leer"))
    assert refused.value.path == "<epub>"
    assert "no chapters" in refused.value.reason


def test_the_same_archive_writes_byte_identical_epubs() -> None:
    """The determinism pin: no wall-clock, no random identifier, no drift."""
    assert write_epub(_archive()) == write_epub(_archive())
