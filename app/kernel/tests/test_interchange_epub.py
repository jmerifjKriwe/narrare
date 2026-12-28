# The German face's own quotes and dashes are the prose these tests assert
# literally — intentional characters, not confusable typos.
# ruff: noqa: RUF001
"""ePub interchange: the hub mirrored into an EPUB 3 book and back (design D10/D7).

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
import struct
import time
import zipfile
from pathlib import Path
from typing import Any, cast

import pytest
from lxml import etree  # pyright: ignore[reportMissingTypeStubs, reportUnknownVariableType]  # no lxml stubs; the docx file's convention

from app.kernel.errors import ErrorCode
from app.kernel.interchange.archive import ArchiveError, ChapterFile, NovelArchive
from app.kernel.interchange.container import ContainerRefusedError, sniff_format
from app.kernel.interchange.epub import read_epub, write_epub
from app.kernel.interchange.prose import join_scene_sequence, split_scene_sections
from app.kernel.interchange.report import ARCHIVE, LossWarning
from app.kernel.interchange.tree import ZIP_EPOCH
from app.kernel.testing.epub import read_book

_XML_PARSE = cast("Any", etree.fromstring)  # pyright: ignore[reportUnknownMemberType]
"""lxml's fromstring, as Any: no stubs, one cast alias at this import site -
the docx file's convention, the test surface typed."""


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
    book = read_book(data)
    assert book.get_metadata("DC", "title") == [("Der Nebel", {})]
    assert book.get_metadata("DC", "creator") == [("A. Autor", {"id": "creator"})]
    assert book.get_metadata("DC", "language") == [("de", {})]
    # The archive's language rides the documents too (M2's carry case).
    assert _html_lang(data, "EPUB/chapter00.xhtml") == "de"


def test_absent_language_writes_the_undetermined_tag_documents_stay_empty() -> None:
    """The owner ruling (2026-12-19): EPUB 3 requires exactly one
    dc:language, and a language-less book that writes none is invalid. The
    package falls back to the BCP-47 undetermined tag "und" - the honest
    absence statement, never an invented language - while the documents'
    lang attributes stay empty, exactly as the Task 4 implementer set them."""
    archive = NovelArchive(
        title="Ohne Herkunft", chapters=[ChapterFile(title="Kapitel", position=0, body="Prosa.\n")]
    )
    data = write_epub(archive)
    book = read_book(data)
    assert book.get_metadata("DC", "creator") == []
    assert book.get_metadata("DC", "language") == [("und", {})]
    # The documents' lang still renders empty - never ebooklib's "en"
    # default, and not the package's "und" either - and so does the nav's.
    assert _html_lang(data, "EPUB/chapter00.xhtml") == ""
    assert _html_lang(data, "EPUB/nav.xhtml") == ""


def test_read_epub_reads_the_undetermined_tag_as_absent() -> None:
    """The mirror of the fallback: the writer's own language-less book reads
    back with no language - "und" is the absence statement, and importing
    it invents no language."""
    archive = NovelArchive(
        title="Ohne Herkunft", chapters=[ChapterFile(title="Kapitel", position=0, body="Prosa.\n")]
    )
    imported, warnings = read_epub(write_epub(archive), source_name="ohne.epub")
    assert warnings == []
    assert imported.language is None
    assert imported.title == "Ohne Herkunft"


def test_read_epub_reads_the_undetermined_tag_case_insensitive() -> None:
    """BCP-47 tags are case-insensitive: a package that shouts the
    undetermined tag ("UND", "Und") states the same absence, and no
    language is invented from it either."""
    package = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        b'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        b"<dc:title>Probe</dc:title><dc:language>UND</dc:language></metadata>"
        b"<manifest>"
        b'<item id="c1" href="kapitel.xhtml" media-type="application/xhtml+xml"/>'
        b"</manifest>"
        b'<spine><itemref idref="c1"/></spine>'
        b"</package>"
    )
    imported, warnings = read_epub(
        _probe_epub(_MINIMAL_CHAPTER, package=package), source_name="probe.epub"
    )
    assert warnings == []
    assert imported.language is None


def test_identifier_is_content_derived() -> None:
    """The one stable identifier the EPUB spec wants: derived from the
    archive's own bytes - never the random uuid4 ebooklib defaults to, and
    never a constant: one changed word is a different edition."""
    (identifier, _) = read_book(write_epub(_archive())).get_metadata("DC", "identifier")[0]
    assert identifier.startswith("urn:uuid:")

    changed = _archive()
    changed.chapters[0].body = changed.chapters[0].body.replace("Hallo", "Hi")
    (edition, _) = read_book(write_epub(changed)).get_metadata("DC", "identifier")[0]
    assert edition != identifier

    (again, _) = read_book(write_epub(_archive())).get_metadata("DC", "identifier")[0]
    assert again == identifier


def test_spine_order_is_the_chapter_order() -> None:
    book = read_book(write_epub(_archive()))
    assert [idref for idref, _linear in book.spine] == [
        "chapter00",
        "chapter01",
        "chapter02",
        "chapter03",
    ]


def test_nav_and_ncx_name_the_chapters() -> None:
    book = read_book(write_epub(_archive()))
    nav = _document(book, "nav.xhtml")
    assert "Kapitel eins" in nav
    assert "Kapitel drei" in nav
    assert "chapter00.xhtml" in nav
    ncx = _document(book, "toc.ncx")
    assert "Kapitel eins" in ncx
    assert "chapter00.xhtml" in ncx


def test_titled_scene_heading_and_subset_prose_survive() -> None:
    book = read_book(write_epub(_archive()))
    first = _document(book, "chapter00.xhtml")
    assert "<h1>Kapitel eins</h1>" in first
    assert "<h2>Anfang</h2>" in first
    assert "<p>Hallo <em>kursiv</em> und <strong>fett</strong> und Zeile zwei.</p>" in first
    assert "<ul>" in first and "<li>eins</li>" in first and "<li>zwei</li>" in first
    assert "<ol>" in first and "<li>erstens</li>" in first and "<li>zweitens</li>" in first
    assert "<hr/>" in first
    assert "<p>Nach dem Umbruch.</p>" in first


def test_a_lone_untitled_scene_gets_no_heading() -> None:
    book = read_book(write_epub(_archive()))
    second = _body(book, "chapter01.xhtml")
    assert "<h1>Kapitel zwei</h1>" in second
    assert "<h2>" not in second
    assert "Ein unbetitelter Anfang." in second


def test_an_untitled_scene_among_several_is_an_empty_heading() -> None:
    book = read_book(write_epub(_archive()))
    third = _body(book, "chapter02.xhtml")
    assert "<h1>Kapitel drei</h1>" in third
    # Read as elements, not as the serializer's spelling: the second
    # Heading 2 exists and carries no words - the untitled scene's marker.
    assert _texts(_xpath(book, "chapter02.xhtml", "//xhtml:h2")) == ["Erste", ""]
    assert "Die unbetitelte Szene." in third


def test_an_empty_chapter_is_its_heading_alone() -> None:
    """The D7 exception: no scene is invented for a chapter with none - the
    document carries one empty Heading 1 and nothing else."""
    book = read_book(write_epub(_archive()))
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
    book = read_book(write_epub(archive))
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
    book = read_book(write_epub(archive))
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
    book = read_book(write_epub(archive))
    lists = _xpath(book, "chapter00.xhtml", "//xhtml:body/xhtml:ol")
    assert len(lists) == 1
    assert lists[0].get("start") == "3"
    assert _texts(_xpath(book, "chapter00.xhtml", "//xhtml:li")) == ["dritens", "viertens"]


def test_a_hard_break_renders_as_a_line_break() -> None:
    archive = NovelArchive(
        title="Umbruch",
        chapters=[ChapterFile(title="Kapitel", position=0, body="Zeile eins  \nZeile zwei.\n")],
    )
    book = read_book(write_epub(archive))
    breaks = _xpath(book, "chapter00.xhtml", "//xhtml:p/xhtml:br")
    assert len(breaks) == 1
    assert _texts(_xpath(book, "chapter00.xhtml", "//xhtml:p")) == ["Zeile einsZeile zwei."]


def test_a_nested_list_renders_inside_its_item() -> None:
    archive = NovelArchive(
        title="Stufen",
        chapters=[ChapterFile(title="Kapitel", position=0, body="- eins\n  - tief\n- zwei\n")],
    )
    book = read_book(write_epub(archive))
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
    book = read_book(data)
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


# -- the import reader (design D10/D2/D9): the writer's mirror --

FIXTURES = Path(__file__).parent / "fixtures" / "interchange"
"""The committed EPUB fixtures, built by generate_epub_fixtures.py beside
them - inputs independent of the reader under test."""


def _read_fixture(name: str, *, source_name: str = "") -> tuple[NovelArchive, list[LossWarning]]:
    return read_epub((FIXTURES / name).read_bytes(), source_name=source_name)


def _epub_zip(entries: dict[str, bytes]) -> bytes:
    """An EPUB-shaped container: the two OCF markers plus the caller's
    entries - the docx file's hostile-zip shape, the OCF's markers."""
    payload = {
        "mimetype": b"application/epub+zip",
        "META-INF/container.xml": (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            b'<rootfiles><rootfile full-path="EPUB/content.opf"'
            b' media-type="application/oebps-package+xml"/></rootfiles></container>'
        ),
        **entries,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as bundle:
        for name, data in payload.items():
            bundle.writestr(name, data)
    return buffer.getvalue()


_MINIMAL_PACKAGE = (
    b'<?xml version="1.0" encoding="utf-8"?>'
    b'<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
    b'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Probe</dc:title></metadata>'
    b'<manifest><item id="c1" href="kapitel.xhtml" media-type="application/xhtml+xml"/></manifest>'
    b'<spine><itemref idref="c1"/></spine>'
    b"</package>"
)

_MINIMAL_CHAPTER = (
    b'<?xml version="1.0" encoding="utf-8"?>'
    b'<html xmlns="http://www.w3.org/1999/xhtml"><body><h1>Kapitel</h1><p>Prosa.</p></body></html>'
)


def test_reader_spine_order_is_the_chapter_order_and_nav_names_the_chapters() -> None:
    """D10 exactly: the spine is the chapter order. The nav lists the same
    chapters in a different order under different names, every href carrying
    a fragment the resolution must drop - the entry still matches its
    document, wins over the document's own Heading 1, and the NCX (titles in
    spine order) does not outrank the EPUB3 nav."""
    archive, warnings = _read_fixture("reordered-nav.epub")
    assert warnings == []
    assert [chapter.title for chapter in archive.chapters] == [
        "Erster Akt",
        "Zweiter Akt",
        "Dritter Akt",
    ]
    assert archive.title == "Spine- und Nav-Reihenfolge"
    assert archive.author == "U. Urheber"
    assert archive.language == "de"


def test_reader_headings_split_scenes_and_a_second_h1_is_no_chapter() -> None:
    """D1's split inside one spine document: content before the first
    Heading 2 is the chapter's first scene, an empty Heading 2 the untitled
    scene among several - and a second Heading 1 opens a scene, never a
    second chapter (D10)."""
    archive, _ = _read_fixture("reordered-nav.epub")
    two = archive.chapters[1]
    assert [title for title, _ in split_scene_sections(two.body)] == [
        "",
        "Benannte Szene",
        "",
        "Ein zweiter Titel im Dokument",
    ]
    # The toc named the chapter differently: the document's own Heading 1
    # carries more words than the label and lands as its prose - the ruling -
    # while the title itself is never repeated as scene words.
    assert two.body.startswith("##\n\nDas zweite Kapitel\n\nDer unbetitelte Anfang")
    assert "Die unbetitelte Szene." in two.body
    assert "Nur eine Szene, kein Kapitel." in two.body


def test_reader_subset_prose_survives() -> None:
    archive, _ = _read_fixture("reordered-nav.epub")
    one = archive.chapters[0]
    assert "Das erste Kapitel" in one.body
    assert "Hallo *kursiv* und **fett**" in one.body
    assert "Zeile zwei." in one.body and "Weiter." in one.body
    assert "- eins" in one.body and "- zwei" in one.body
    assert "3. dritens" in one.body and "4. viertens" in one.body
    assert "---" in one.body and "Nach dem Umbruch." in one.body


def test_reader_named_entities_resolve_to_text() -> None:
    """&nbsp; and &mdash; in the content land as their characters - the
    entity-safe parser never strands them - and &amp; stays an ampersand."""
    archive, _ = _read_fixture("reordered-nav.epub")
    body = archive.chapters[0].body
    assert "\N{NO-BREAK SPACE}" in body
    assert "\u2014" in body
    assert "&" in body
    assert "nbsp" not in body and "mdash" not in body


def test_reader_without_a_toc_names_chapters_by_their_own_heading1() -> None:
    """No nav, no NCX: the documents' Heading 1s name the chapters, and a
    document without one falls to the D10 chain's last link - the novel's
    D9 answer."""
    archive, _ = _read_fixture("toc-less.epub")
    assert [chapter.title for chapter in archive.chapters] == ["Offenes Thema", "Der Zopf"]
    assert archive.title == "Der Zopf"


def test_reader_names_a_metadata_poor_book_by_the_file_name_stem() -> None:
    """D9: no dc:title in the package - the upload's file name stem names
    the novel; creator and language are present or absent, never invented
    (an empty string counts as absent)."""
    archive, warnings = _read_fixture("metadata-poor.epub", source_name="Mein Import.epub")
    assert archive.title == "Mein Import"
    assert archive.author is None
    assert archive.language is None
    assert warnings == []


def test_reader_refuses_when_no_title_source_is_left() -> None:
    """D9's last resort, the standing ruling: no title, no usable file name
    - the same named refusal the DOCX reader raises."""
    with pytest.raises(ContainerRefusedError) as refused:
        _read_fixture("metadata-poor.epub")
    assert refused.value.code == ErrorCode.UNTITLED_MANUSCRIPT
    assert refused.value.file == ARCHIVE


def test_reader_counts_every_named_loss_of_the_fixture() -> None:
    """One instance of each ePub loss class, named with count and part: the
    table's text drops with it (the DOCX reader's rule), so do the script's
    and the media's; the SVG graphic counts as the image it is; the anchor
    and the blockquote count under the aggregate while their words land;
    the span - the transparent formatting wrapper - counts nothing, and the
    unreferenced stylesheet and image scaffolding count nothing either. The
    bare blockquote carries the Critical's own case: counted structure with
    direct text children, whose words must land."""
    archive, warnings = _read_fixture("losses.epub")
    counted = {(warning.code, warning.source): warning.count for warning in warnings}
    assert counted == {
        ("table", "EPUB/kapitel.xhtml"): 1,
        ("image", "EPUB/kapitel.xhtml"): 2,
        ("script", "EPUB/kapitel.xhtml"): 1,
        ("media", "EPUB/kapitel.xhtml"): 1,
        ("unknown-element", "EPUB/kapitel.xhtml"): 3,
    }
    body = archive.chapters[0].body
    assert "Die Prosa steht." in body
    assert "und danach geht es weiter" in body
    assert "hinter der Grafik" in body
    assert "Skripttext" not in body
    assert "Kopf" not in body and "Zelltext" not in body
    assert "Zitierte Worte bleiben." in body
    # The bare quoted text - counted structure with DIRECT text children -
    # lands its words: a counted loss never eats them.
    assert "Direkt zitierte Worte." in body
    assert "Ein Span verschwindet als WortContainer nicht." in body
    assert "Ein Link mit Worten" in body


def test_reader_an_image_only_cover_spine_document_opens_no_chapter() -> None:
    """A spine document that is only an image is a dropped cover, not a
    chapter: the named image loss stays with the part as its source, and
    even its nav title cannot open an empty chapter beside the real one."""
    archive, warnings = _read_fixture("cover-page.epub")
    assert [chapter.title for chapter in archive.chapters] == ["Kapitel eins"]
    assert "Nach dem Cover beginnt die Geschichte." in archive.chapters[0].body
    assert warnings == [LossWarning("image", 1, "EPUB/cover.xhtml")]


def test_reader_reads_the_writer_back() -> None:
    """The D7 mirror: write_epub's bytes read back as the same chapters,
    scenes and subset prose - and no losses, since the writer emits nothing
    outside the subset."""
    source = NovelArchive(
        title="Der Nebel",
        author="A. Autor",
        language="de",
        chapters=[
            ChapterFile(title="Kapitel eins", position=0, body="## Anfang\n\nHallo *kursiv*.\n"),
            ChapterFile(title="Kapitel zwei", position=1, body="Ein unbetitelter Anfang.\n"),
        ],
    )
    archive, warnings = read_epub(write_epub(source))
    assert warnings == []
    assert [(chapter.title, chapter.body) for chapter in archive.chapters] == [
        (chapter.title, join_scene_sequence(split_scene_sections(chapter.body)))
        for chapter in source.chapters
    ]


def test_reader_an_empty_titled_chapter_falls_to_the_title_chain() -> None:
    """The writer's empty chapter (<h1/> alone, no nav words) carries no
    name anywhere: the D10 chain's last link answers with the novel's own
    title - the recorded D7 boundary for the round trip's empty-chapter
    exception."""
    source = NovelArchive(title="Der Nebel", chapters=[ChapterFile(title="", position=0, body="")])
    archive, warnings = read_epub(write_epub(source))
    assert warnings == []
    assert [(chapter.title, chapter.body) for chapter in archive.chapters] == [("Der Nebel", "")]


def test_reader_prescan_refuses_the_hostile_fixture() -> None:
    """The committed liar: one entry declares 200 MB uncompressed while the
    whole upload stays tiny compressed - the pre-scan refuses before any
    library opens the container, the 20 MB compressed cap never fired."""
    data = (FIXTURES / "hostile.epub").read_bytes()
    with pytest.raises(ContainerRefusedError) as refused:
        read_epub(data)
    assert refused.value.code == ErrorCode.CONTAINER_OVERSIZED
    assert len(data) < 4_000


def test_sniff_names_the_epub_by_content() -> None:
    """By content, never by name: the OCF document alone is the signal, and
    so is a root mimetype entry carrying the EPUB media type."""
    assert sniff_format(_epub_zip({"EPUB/content.opf": _MINIMAL_PACKAGE})) == "epub"
    ocf_only = io.BytesIO()
    with zipfile.ZipFile(ocf_only, "w", zipfile.ZIP_STORED) as bundle:
        bundle.writestr(
            "META-INF/container.xml",
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="EPUB/content.opf"/></rootfiles></container>',
        )
    assert sniff_format(ocf_only.getvalue()) == "epub"
    mimetype_only = io.BytesIO()
    with zipfile.ZipFile(mimetype_only, "w", zipfile.ZIP_STORED) as bundle:
        bundle.writestr("mimetype", b"application/epub+zip")
    assert sniff_format(mimetype_only.getvalue()) == "epub"


def test_sniff_the_archive_marker_outranks_the_epub_markers() -> None:
    both = io.BytesIO()
    with zipfile.ZipFile(both, "w", zipfile.ZIP_STORED) as bundle:
        bundle.writestr("metadata.json", b"{}")
        bundle.writestr("mimetype", b"application/epub+zip")
        bundle.writestr("META-INF/container.xml", b"<container/>")
    assert sniff_format(both.getvalue()) == "archive"


def test_reader_refuses_a_container_without_the_ocf() -> None:
    """The mimetype says EPUB, but no META-INF/container.xml names the
    package: a named refusal, never a guess about what to read."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as bundle:
        bundle.writestr("mimetype", b"application/epub+zip")
        bundle.writestr("EPUB/content.opf", _MINIMAL_PACKAGE)
        bundle.writestr("EPUB/kapitel.xhtml", _MINIMAL_CHAPTER)
    with pytest.raises(ContainerRefusedError) as refused:
        read_epub(buffer.getvalue())
    assert refused.value.code == ErrorCode.CONTAINER_INVALID
    assert refused.value.file == "META-INF/container.xml"


def test_reader_refuses_a_broken_chapter_document() -> None:
    data = _epub_zip(
        {
            "EPUB/content.opf": _MINIMAL_PACKAGE,
            "EPUB/kapitel.xhtml": b"<html><body><p>Prosa</body></html>",
        }
    )
    with pytest.raises(ContainerRefusedError) as refused:
        read_epub(data)
    assert refused.value.code == ErrorCode.CONTAINER_INVALID
    assert refused.value.file == "EPUB/kapitel.xhtml"


def test_reader_refuses_an_entity_expanding_content_document() -> None:
    """The container's own gate: an internal entity DTD in a content
    document refuses before the walk - entity text must never silently
    vanish from the prose."""
    dtd = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE html [<!ENTITY a "aaaa">]>'
        b'<html xmlns="http://www.w3.org/1999/xhtml"><body>&a;</body></html>'
    )
    data = _epub_zip({"EPUB/content.opf": _MINIMAL_PACKAGE, "EPUB/kapitel.xhtml": dtd})
    with pytest.raises(ContainerRefusedError) as refused:
        read_epub(data)
    assert refused.value.code == ErrorCode.ENTITY_UNSAFE
    assert "kapitel.xhtml" in refused.value.file


def test_reader_refuses_a_spine_id_the_manifest_never_names() -> None:
    package = _MINIMAL_PACKAGE.replace(b'<itemref idref="c1"/>', b'<itemref idref="ghost"/>')
    data = _epub_zip({"EPUB/content.opf": package, "EPUB/kapitel.xhtml": _MINIMAL_CHAPTER})
    with pytest.raises(ContainerRefusedError) as refused:
        read_epub(data)
    assert refused.value.code == ErrorCode.CONTAINER_INVALID
    assert "ghost" in refused.value.reason


def test_reader_refuses_a_spine_document_the_container_never_carries() -> None:
    data = _epub_zip({"EPUB/content.opf": _MINIMAL_PACKAGE})
    with pytest.raises(ContainerRefusedError) as refused:
        read_epub(data)
    assert refused.value.code == ErrorCode.CONTAINER_INVALID
    assert "kapitel.xhtml" in refused.value.file


def _probe_package(manifest: str, spine: str) -> bytes:
    """A package document with the caller's manifest and spine - the
    hand-built probes' one shape (metadata: a fixed title)."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Probe</dc:title></metadata>'
        f"<manifest>{manifest}</manifest>"
        f"<spine>{spine}</spine>"
        "</package>"
    ).encode()


def _probe_chapter(body: str) -> bytes:
    return (
        '<html xmlns="http://www.w3.org/1999/xhtml"><body><h1>Kapitel</h1>'
        + body
        + "</body></html>"
    ).encode()


def _probe_epub(chapter: bytes, *, package: bytes | None = None) -> bytes:
    entries = {"EPUB/content.opf": package or _MINIMAL_PACKAGE, "EPUB/kapitel.xhtml": chapter}
    return _epub_zip(entries)


def test_reader_comments_are_never_prose() -> None:
    """A comment or processing instruction is neither words nor structure
    nor content: its text never lands in the prose nor in a scene title,
    and - invisible scaffolding, like the nav or a stylesheet - it bills no
    loss wherever it sat."""
    chapter = (
        b'<html xmlns="http://www.w3.org/1999/xhtml"><body><h1>Kommentare</h1>'
        b"<p>Er sagte <!-- leise --> nichts.</p>"
        b"<h2>Kapitel<!-- x -->ende</h2>"
        b"<p>Die Szene.</p>"
        b"</body></html>"
    )
    archive, warnings = read_epub(_probe_epub(chapter))
    assert warnings == []
    body = archive.chapters[0].body
    assert "Er sagte" in body and "nichts." in body
    assert "leise" not in body
    assert "## Kapitelende" in body


def test_reader_marks_wrap_words_only() -> None:
    """A mark wraps words, never emptiness: an empty em carries no
    asterisks, a whitespace em its space, an image under a strong is the
    image's loss alone - and a break inside a mark survives as a break
    riding outside it, the docx reader's rule."""
    chapter = _probe_chapter(
        "<p>vor<em><br/></em>nach</p>"
        '<p>Leer<em></em><em> </em>zeichen<strong><img src="x.png"/></strong>.</p>'
    )
    archive, warnings = read_epub(_probe_epub(chapter))
    counted = {(warning.code, warning.source): warning.count for warning in warnings}
    assert counted == {("image", "EPUB/kapitel.xhtml"): 1}
    body = archive.chapters[0].body
    assert "**" not in body
    assert "vornach" not in body
    assert "vor" in body and "nach" in body
    assert "Leer zeichen." in body


def test_reader_a_list_walks_its_other_children() -> None:
    """A list element's other children - a table between the items, a
    paragraph where an item belongs - are walked after the items: named
    classes counted, words kept, nothing silent."""
    chapter = _probe_chapter(
        "<ol><li>eins</li><table><tr><td>Zelltext</td></tr></table><li>zwei</li></ol>"
        "<ul><p>Protisch.</p></ul>"
    )
    archive, warnings = read_epub(_probe_epub(chapter))
    counted = {(warning.code, warning.source): warning.count for warning in warnings}
    assert counted == {("table", "EPUB/kapitel.xhtml"): 1}
    body = archive.chapters[0].body
    assert "1. eins" in body and "2. zwei" in body
    assert "Protisch." in body
    assert "Zelltext" not in body


def test_reader_a_declared_nav_falls_to_the_ncx() -> None:
    """A declared nav that is missing from the ZIP names nothing - the NCX
    still answers, its content src's fragment dropped (D10 holds for the
    EPUB2 toc as well)."""
    manifest = (
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        '<item id="c1" href="kapitel.xhtml" media-type="application/xhtml+xml"/>'
    )
    ncx = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        b'<navMap><navPoint id="n1" playOrder="1">'
        b"<navLabel><text>Aus dem Inhaltsverzeichnis</text></navLabel>"
        b'<content src="kapitel.xhtml#oben"/></navPoint></navMap></ncx>'
    )
    data = _epub_zip(
        {
            "EPUB/content.opf": _probe_package(manifest, '<itemref idref="c1"/>'),
            "EPUB/toc.ncx": ncx,
            "EPUB/kapitel.xhtml": _MINIMAL_CHAPTER,
        }
    )
    archive, _ = read_epub(data)
    assert [chapter.title for chapter in archive.chapters] == ["Aus dem Inhaltsverzeichnis"]


def test_reader_empty_anchors_count_nothing() -> None:
    """Page anchors carry nothing by design: no aggregate count on clean
    prose, their place in the flow kept."""
    chapter = _probe_chapter('<p>Erste <a id="page_1"></a>Prosa <a id="page_2"></a>steht.</p>')
    archive, warnings = read_epub(_probe_epub(chapter))
    assert warnings == []
    assert "Erste Prosa steht." in archive.chapters[0].body


def test_reader_a_bare_break_is_no_loss() -> None:
    """A block-level break is not an unsupported element: the words around
    it land uncounted."""
    chapter = _probe_chapter("<p>oben</p><br/><p>unten</p>")
    archive, warnings = read_epub(_probe_epub(chapter))
    assert warnings == []
    body = archive.chapters[0].body
    assert "oben" in body and "unten" in body


def test_reader_a_negative_start_clamps() -> None:
    """An <ol start> past the values a re-parse can read clamps - the list
    stays a list instead of serialising as '-3. a'."""
    chapter = _probe_chapter('<ol start="-3"><li>a</li><li>b</li></ol>')
    archive, _ = read_epub(_probe_epub(chapter))
    body = archive.chapters[0].body
    assert "-3." not in body
    assert "0. a" in body and "1. b" in body


def test_reader_skips_non_linear_and_non_content_spine_entries() -> None:
    """The reading order reads past its own furniture: an NCX spined by a
    sloppy writer and a linear="no" appendix are no chapters - the NCX is
    scaffolding, and the appendix's words are the book's, so their leaving
    the reading order is counted, never silent."""
    manifest = (
        '<item id="c1" href="kapitel.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="c2" href="anhang.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="toc" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
    )
    data = _epub_zip(
        {
            "EPUB/content.opf": _probe_package(
                manifest,
                '<itemref idref="c1"/><itemref idref="toc" linear="no"/>'
                '<itemref idref="c2" linear="no"/>',
            ),
            "EPUB/kapitel.xhtml": _MINIMAL_CHAPTER,
            "EPUB/anhang.xhtml": _probe_chapter("<p>Der Anhang.</p>"),
            "EPUB/toc.ncx": b"<ncx/>",
        }
    )
    archive, warnings = read_epub(data)
    assert [chapter.title for chapter in archive.chapters] == ["Kapitel"]
    assert warnings == [LossWarning("unknown-element", 1, "EPUB/anhang.xhtml")]


def test_reader_counts_a_document_the_spine_never_names() -> None:
    """A content document the spine never reaches is the one skip left -
    counted under the aggregate, never silent; the nav document is the toc,
    not content, and counts nothing."""
    manifest = (
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        '<item id="c1" href="kapitel.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="lost" href="verloren.xhtml" media-type="application/xhtml+xml"/>'
    )
    nav = (
        b'<html xmlns="http://www.w3.org/1999/xhtml"><body><nav><ol>'
        b'<li><a href="kapitel.xhtml">Kapitel</a></li></ol></nav></body></html>'
    )
    data = _epub_zip(
        {
            "EPUB/content.opf": _probe_package(manifest, '<itemref idref="c1"/>'),
            "EPUB/nav.xhtml": nav,
            "EPUB/kapitel.xhtml": _MINIMAL_CHAPTER,
            "EPUB/verloren.xhtml": _probe_chapter("<p>Verloren.</p>"),
        }
    )
    archive, warnings = read_epub(data)
    assert warnings == [LossWarning("unknown-element", 1, "EPUB/verloren.xhtml")]
    assert [chapter.title for chapter in archive.chapters] == ["Kapitel"]


def test_reader_an_image_only_spine_is_refused_by_name() -> None:
    """A spine that names no content document is no book - refused by name,
    the writer's own refusal mirrored, never an empty novel."""
    manifest = '<item id="cover" href="cover.png" media-type="image/png"/>'
    data = _epub_zip(
        {
            "EPUB/content.opf": _probe_package(manifest, '<itemref idref="cover"/>'),
            "EPUB/cover.png": b"png",
        }
    )
    with pytest.raises(ContainerRefusedError) as refused:
        read_epub(data)
    assert refused.value.code == ErrorCode.CONTAINER_INVALID
    assert "names no content document" in refused.value.reason


def test_reader_an_all_cover_spine_is_refused_by_name() -> None:
    """Every content document is an image-only cover: the book still has no
    chapter, refused by name instead of delivered as an empty novel."""
    manifest = (
        '<item id="cover" href="cover.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="img" href="cover.png" media-type="image/png"/>'
    )
    cover = (
        b'<?xml version="1.0" encoding="utf-8"?>'
        b'<html xmlns="http://www.w3.org/1999/xhtml"><body>'
        b'<img src="cover.png" alt="Cover"/></body></html>'
    )
    data = _epub_zip(
        {
            "EPUB/content.opf": _probe_package(manifest, '<itemref idref="cover"/>'),
            "EPUB/cover.xhtml": cover,
            "EPUB/cover.png": b"png",
        }
    )
    with pytest.raises(ContainerRefusedError) as refused:
        read_epub(data)
    assert refused.value.code == ErrorCode.CONTAINER_INVALID
    assert "names no content chapter" in refused.value.reason
    assert "cover" in refused.value.reason


def test_reader_markup_suffixes_match_case_insensitively() -> None:
    """The markup entries lift by name, whatever case a writer typed: a
    .XHTML chapter reads like any other."""
    package = _MINIMAL_PACKAGE.replace(b'href="kapitel.xhtml"', b'href="kapitel.XHTML"')
    data = _epub_zip({"EPUB/content.opf": package, "EPUB/kapitel.XHTML": _MINIMAL_CHAPTER})
    archive, warnings = read_epub(data)
    assert warnings == []
    assert [chapter.title for chapter in archive.chapters] == ["Kapitel"]


def test_sniff_refuses_an_oversized_mimetype_entry() -> None:
    """A mimetype entry claiming far past the cap refuses by name before
    anything reads it - the sniff allocates 64 bytes, never the claim. The
    OCF document is absent, so the mimetype is the signal that must speak."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as bundle:
        bundle.writestr("mimetype", b"application/epub+zip")
        bundle.writestr("EPUB/content.opf", _MINIMAL_PACKAGE)
    data = bytearray(buffer.getvalue())
    central = data.find(b"PK\x01\x02")
    while central >= 0:
        name_length = struct.unpack_from("<H", data, central + 28)[0]
        if bytes(data[central + 46 : central + 46 + name_length]) == b"mimetype":
            struct.pack_into("<I", data, central + 24, 200_000_000)
            break
        central = data.find(b"PK\x01\x02", central + 4)
    else:
        raise AssertionError("the mimetype entry was never found")
    with pytest.raises(ContainerRefusedError) as refused:
        sniff_format(bytes(data))
    assert refused.value.code == ErrorCode.CONTAINER_OVERSIZED
    assert refused.value.file == "mimetype"


def test_reader_a_nav_document_in_the_spine_is_no_chapter() -> None:
    """The toc document in the spine (default linear) is the book's own
    furniture: no chapter, no loss - the manifest loop's answer, spined or
    not."""
    manifest = (
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        '<item id="c1" href="kapitel.xhtml" media-type="application/xhtml+xml"/>'
    )
    nav = (
        b'<html xmlns="http://www.w3.org/1999/xhtml"><body><nav><ol>'
        b'<li><a href="kapitel.xhtml">Kapitel</a></li></ol></nav></body></html>'
    )
    data = _epub_zip(
        {
            "EPUB/content.opf": _probe_package(
                manifest, '<itemref idref="c1"/><itemref idref="nav"/>'
            ),
            "EPUB/nav.xhtml": nav,
            "EPUB/kapitel.xhtml": _MINIMAL_CHAPTER,
        }
    )
    archive, warnings = read_epub(data)
    assert [chapter.title for chapter in archive.chapters] == ["Kapitel"]
    assert warnings == []


def test_reader_verse_reads_as_verse() -> None:
    """A block-level break joins the flow it sits in: the words before and
    after it land in ONE paragraph with a real line break - verse never
    reads as one paragraph per line, a pre's lines keep theirs, and the
    whitespace every pretty-printing tool scatters between the elements
    does not turn the join back into paragraph splits."""
    chapter = _probe_chapter(
        "<p>oben</p><br/><p>unten</p><pre>Zeile 1<br/>Zeile 2</pre>"
        "<p>Zeile 1</p>\n    <br/>\n    <p>Zeile 2</p>\n    <br/>\n    <p>Zeile 3</p>"
        "<blockquote>\n  <p>a</p>\n  <br/>\n  <p>b</p>\n</blockquote>"
    )
    archive, warnings = read_epub(_probe_epub(chapter))
    counted = {(warning.code, warning.source): warning.count for warning in warnings}
    assert counted == {("unknown-element", "EPUB/kapitel.xhtml"): 2}
    body = archive.chapters[0].body
    assert body.startswith("oben\nunten")
    assert "Zeile 1\nZeile 2" in body
    assert "Zeile 1\n\n\nZeile 2" not in body
    assert "Zeile 1\nZeile 2\nZeile 3" in body
    assert "a\nb" in body


def test_reader_a_break_never_pulls_across_a_scene_boundary() -> None:
    """The join stops where the scene ends: a break before a Heading 2
    leaves the next scene its own clean body - the break is not pulled
    across the scene boundary."""
    chapter = _probe_chapter("<p>oben</p><br/><h2>Szene</h2><p>unten</p>")
    archive, _ = read_epub(_probe_epub(chapter))
    assert [title for title, _ in split_scene_sections(archive.chapters[0].body)] == ["", "Szene"]
    assert archive.chapters[0].body.endswith("unten")


def test_reader_whitespace_beside_a_break_is_layout() -> None:
    """An inline break with markup whitespace at its edge is still one hard
    break: the newline a pretty-printer leaves beside the <br/> must not
    widen it into a paragraph split - in a paragraph and in an item alike."""
    chapter = _probe_chapter(
        "<p>Zeile eins<br/>\n    Zeile zwei</p><ol><li>eins<br/>\n    zwei</li></ol>"
    )
    archive, warnings = read_epub(_probe_epub(chapter))
    assert warnings == []
    body = archive.chapters[0].body
    assert "Zeile eins\nZeile zwei" in body
    assert "Zeile eins\n\nZeile zwei" not in body
    assert "1. eins\n    zwei" in body
    assert "eins\n\nzwei" not in body


def test_reader_a_heading_inside_an_item_is_a_demoted_paragraph() -> None:
    """A heading inside an item reads as the block path reads it: the words
    land as a demoted paragraph and the rank bills nothing."""
    chapter = _probe_chapter("<ol><li><h3>Titel</h3> Text danach.</li></ol>")
    archive, warnings = read_epub(_probe_epub(chapter))
    assert warnings == []
    body = archive.chapters[0].body
    assert "Titel" in body and "Text danach." in body


def test_reader_a_list_items_children_classify_themselves() -> None:
    """A list item's child element is classified by ITSELF - the shared
    per-child classifier's answer, the same a paragraph's walk gives: marks
    and breaks survive, images/scripts/media count their classes with their
    content dropping, a content anchor counts the aggregate - and the
    writer's own list shape round-trips its marks."""
    chapter = _probe_chapter(
        "<ol><li><em>kursiv</em> und <strong>fett</strong></li>"
        "<li>Zeile eins<br/>Zeile zwei</li>"
        '<li>Ein Bild <img src="x.png"/> und danach weiter.</li>'
        "<li><script>alert('Skripttext')</script>nach dem Skript</li>"
        '<li><audio src="ton.mp3">Fallbacktext</audio> nach dem Ton</li>'
        '<li><a href="https://example.org">Ein Link</a> und weiter</li></ol>'
    )
    archive, warnings = read_epub(_probe_epub(chapter))
    counted = {(warning.code, warning.source): warning.count for warning in warnings}
    assert counted == {
        ("image", "EPUB/kapitel.xhtml"): 1,
        ("script", "EPUB/kapitel.xhtml"): 1,
        ("media", "EPUB/kapitel.xhtml"): 1,
        ("unknown-element", "EPUB/kapitel.xhtml"): 1,
    }
    body = archive.chapters[0].body
    assert "1. *kursiv* und **fett**" in body
    assert "Zeile eins" in body and "Zeile zwei" in body
    assert "Zeile einsZeile zwei" not in body
    assert "Ein Bild  und danach weiter." in body
    assert "Skripttext" not in body and "alert" not in body
    assert "nach dem Skript" in body
    assert "Fallbacktext" not in body
    assert "nach dem Ton" in body
    assert "Ein Link" in body and "und weiter" in body
