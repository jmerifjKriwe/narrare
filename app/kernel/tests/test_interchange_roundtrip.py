# The German face's own quotes and dashes are the prose these tests assert
# literally — intentional characters, not confusable typos.
# ruff: noqa: RUF001
"""The interchange round trip (design D7): the hub archive through the
kernel's foreign writers and readers, back to the hub — parsed chapter/scene
structure and canonical scene prose equal, never file bytes. The named
exceptions are asserted as the named transformations, not skipped: the empty
chapter (its Heading 1 alone in the file, one empty scene on the way back —
0 -> 1), the lone untitled scene (no heading, re-imports untitled), the
untitled scene among several (an empty Heading 2), nested lists, an ordered
list's start number (kept by both mirrors — the DOCX writer gives its fresh
numbering instance a start override), hard breaks and
verse (one paragraph, real line breaks), unicode titles, entity-bearing
text. The Task 4 D7 boundary rides along as its own assertion: an
EMPTY-titled chapter re-imports under the novel's own title (the ePub title
chain's answer)."""

from __future__ import annotations

import io
import zipfile
from typing import Any, cast

from docx import Document
from lxml import etree  # pyright: ignore[reportMissingTypeStubs, reportUnknownVariableType]  # no lxml stubs; the epub file's convention

from app.kernel.content import canonicalize
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.interchange.archive import ChapterFile, NovelArchive
from app.kernel.interchange.docx import read_docx, write_docx
from app.kernel.interchange.epub import read_epub, write_epub
from app.kernel.interchange.prose import join_scene_sequence, split_scene_sections
from app.kernel.testing.epub import read_book

_XML_PARSE = cast("Any", etree.fromstring)  # pyright: ignore[reportUnknownMemberType]  # no lxml stubs; the epub file's convention


def _local(element: Any) -> str:
    """An element's local name: structure matches by name, never by which
    namespace a writer declared — the reader's own matching rule."""
    tag = element.tag
    return tag.rpartition("}")[2] if isinstance(tag, str) else ""


def _scene(body: str) -> str:
    """One scene's body in its canonical form — the fixture is the shape a
    hub scene row stores, so the mirror compares canon against canon."""
    return canonicalize(body, SCENE_PROFILE_ID).text


def _chapter(
    title: str, position: int, *scenes: tuple[str, str], body: str | None = None
) -> ChapterFile:
    """One chapter of one or many scenes, joined as the archive format's
    scene sequence; `body=` builds the chapter-less-scene shape directly."""
    return ChapterFile(
        title=title,
        position=position,
        body=body if body is not None else join_scene_sequence(list(scenes)),
    )


def _round_trip_archive() -> NovelArchive:
    """The fully titled round-trip book: every named D7 case as a fixture,
    each chapter carrying the scenes the hub's own rows would hold."""
    return NovelArchive(
        title="Rundreise",
        author="A. Autor",
        language="de",
        chapters=[
            _chapter(
                "Kapitel eins",
                0,
                ("Titel Szene", _scene("Erste Prosa mit *kursiv*.")),
                ("", _scene("Unbetitelte Szene mit **fett**.")),
            ),
            # The lone untitled scene: one scene, no heading.
            _chapter("Einsamer Anfang", 1, ("", _scene("Nur Prosa, keine Szene-Überschrift."))),
            # Verse: three lines riding hard breaks inside one paragraph.
            _chapter("Verse", 2, ("", _scene("Zeile eins\nZeile zwei\nZeile drei"))),
            # A nested list inside an unordered one.
            _chapter("Listen", 3, ("", _scene("- eins\n- zwei\n  - zwei-eins\n- drei"))),
            # An ordinary ordered list: the mirror carries what both
            # formats carry identically; the start number's two named
            # behaviors have their own tests below.
            _chapter("Nummern", 4, ("", _scene("1. erster Punkt\n2. zweiter Punkt"))),
            # Entity-bearing prose under an entity-bearing title.
            _chapter(
                "Fragen & Antworten",
                5,
                ("", _scene("Tom & Jerry – „Anführung“ und ein Gedankenstrich.")),
            ),
            # A unicode chapter title.
            _chapter(
                "Überraschung – Émigré", 6, ("", _scene("Prosa unter einem ungewöhnlichen Titel."))
            ),
            # The empty chapter: no scenes at all (the hub's own body-less row).
            _chapter("Leer", 7, body=""),
        ],
    )


def _titles(archive: NovelArchive) -> list[str]:
    return [chapter.title for chapter in archive.chapters]


def _scenes(archive: NovelArchive, title: str) -> list[tuple[str, str]]:
    """One chapter's scene sections: titles and canonical bodies — the
    parsed scene structure the D7 mirror compares."""
    chapter = next(chapter for chapter in archive.chapters if chapter.title == title)
    return [
        (scene_title, canonicalize(body, SCENE_PROFILE_ID).text)
        for scene_title, body in split_scene_sections(chapter.body)
    ]


def _mirror(source: NovelArchive, reimported: NovelArchive) -> None:
    """The D7 equality: parsed chapter/scene structure and canonical scene
    prose equal — never file bytes, and the same assertions for both
    formats, so the suite proves the mirror, not an implementation."""
    assert reimported.title == source.title
    assert reimported.author == source.author
    assert _titles(reimported) == _titles(source)
    for source_chapter, reimported_chapter in zip(
        source.chapters, reimported.chapters, strict=True
    ):
        assert reimported_chapter.position == source_chapter.position
        assert _scenes(reimported, source_chapter.title) == _scenes(source, source_chapter.title)


def test_docx_round_trip_mirrors_structure_and_subset_prose() -> None:
    """hub -> write_docx -> read_docx -> hub: the whole book back, scene by
    scene, prose word for word in its canonical form — and no losses, since
    the writer emits nothing outside the subset. The named exceptions stand
    in the fixture and are asserted at their own level below; this is the
    one mirror they all ride."""
    source = _round_trip_archive()
    reimported, warnings = read_docx(write_docx(source), source_name="rundreise.docx")
    assert warnings == []
    _mirror(source, reimported)
    # The untitled scene among several re-imports untitled, in its place.
    assert [title for title, _ in _scenes(reimported, "Kapitel eins")] == ["Titel Szene", ""]
    # The lone untitled scene: no heading carried it, and it is one scene.
    assert [title for title, _ in _scenes(reimported, "Einsamer Anfang")] == [""]
    # The verse rides its hard breaks in ONE paragraph, the breaks real.
    verse = _scenes(reimported, "Verse")[0][1]
    assert "Zeile eins\nZeile zwei\nZeile drei" in verse
    # The nested list survives nested (the canonical indentation is the
    # structure's own shape).
    assert "- zwei\n\n    - zwei-eins" in _scenes(reimported, "Listen")[0][1]
    # The DOCX core properties carry title, author and the language the
    # hub carries — present or absent, never invented.
    assert reimported.language == "de"


def test_epub_round_trip_mirrors_structure_and_subset_prose() -> None:
    """hub -> write_epub -> read_epub -> hub: the same mirror, the same
    named exceptions, the spine the chapter order — and no losses."""
    source = _round_trip_archive()
    reimported, warnings = read_epub(write_epub(source), source_name="rundreise.epub")
    assert warnings == []
    _mirror(source, reimported)
    assert [title for title, _ in _scenes(reimported, "Kapitel eins")] == ["Titel Szene", ""]
    assert [title for title, _ in _scenes(reimported, "Einsamer Anfang")] == [""]
    verse = _scenes(reimported, "Verse")[0][1]
    assert "Zeile eins\nZeile zwei\nZeile drei" in verse
    assert "- zwei\n\n    - zwei-eins" in _scenes(reimported, "Listen")[0][1]
    # The ePub carries the hub's metadata both ways, language included.
    assert reimported.language == "de"


def test_docx_round_trip_keeps_an_ordered_lists_start_number() -> None:
    """The DOCX mirror keeps the start number: the list's fresh numbering
    instance carries a start override, so a list beginning at 5 re-imports
    counted from 5 — the same named behavior the ePub mirror pins."""
    source = NovelArchive(
        title="Zaehler",
        chapters=[_chapter("Zaehler", 0, ("", _scene("5. fuenf\n6. sechs\n7. sieben")))],
    )
    reimported, warnings = read_docx(write_docx(source), source_name="zaehler.docx")
    assert warnings == []
    body = _scenes(reimported, "Zaehler")[0][1]
    assert "5. fuenf" in body and "6. sechs" in body and "7. sieben" in body


def test_docx_round_trip_keeps_a_zero_start_number() -> None:
    """The DOCX mirror keeps a list starting at 0: the writer's fresh
    instance carries the zero override and the reader keeps it."""
    source = NovelArchive(
        title="Zaehler",
        chapters=[_chapter("Zaehler", 0, ("", _scene("0. null\n1. eins")))],
    )
    reimported, warnings = read_docx(write_docx(source), source_name="zaehler.docx")
    assert warnings == []
    body = _scenes(reimported, "Zaehler")[0][1]
    assert "0. null" in body and "1. eins" in body


def test_epub_round_trip_keeps_an_ordered_lists_start_number() -> None:
    """The ePub mirror keeps the start number too: every <ol> its own
    element, so a list beginning at 5 re-imports counted from 5."""
    source = NovelArchive(
        title="Zaehler",
        chapters=[_chapter("Zaehler", 0, ("", _scene("5. fuenf\n6. sechs\n7. sieben")))],
    )
    reimported, warnings = read_epub(write_epub(source), source_name="zaehler.epub")
    assert warnings == []
    body = _scenes(reimported, "Zaehler")[0][1]
    assert "5. fuenf" in body and "6. sechs" in body and "7. sieben" in body


def test_epub_round_trip_verse_reads_under_pretty_printed_markup() -> None:
    """The named verse case against a document the writer never emits: its
    own verse chapter re-serialized with a newline and an indent beside each
    <br/> — pretty-printed markup — reads back the same ONE paragraph with
    real line breaks, and no losses (the whitespace is layout, the break is
    prose)."""
    source = NovelArchive(
        title="Verse",
        chapters=[_chapter("Verse", 0, ("", _scene("Zeile eins\nZeile zwei\nZeile drei")))],
    )
    data = write_epub(source)
    repacked = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as book,
        zipfile.ZipFile(repacked, "w", zipfile.ZIP_DEFLATED) as bundle,
    ):
        for info in book.infolist():
            payload = book.read(info.filename)
            if info.filename == "EPUB/chapter00.xhtml":
                payload = payload.decode().replace("<br/>", "<br/>\n    ").encode()
            entry = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            entry.compress_type = info.compress_type
            bundle.writestr(entry, payload)
    reimported, warnings = read_epub(repacked.getvalue(), source_name="verse.epub")
    assert warnings == []
    verse = _scenes(reimported, "Verse")[0][1]
    assert "Zeile eins\nZeile zwei\nZeile drei" in verse


def test_docx_round_trip_empty_chapter_exports_its_heading_alone() -> None:
    """The named empty-chapter exception (0 -> 1): a chapter with no scenes
    exports as its Heading 1 alone — python-docx's own re-open shows the one
    paragraph — and re-imports as one untitled, empty scene. The hub's
    scene-less row becomes the file's heading, and the file's heading the
    hub's one empty scene."""
    source = NovelArchive(title="Rundreise", chapters=[_chapter("Leer", 0, body="")])
    data = write_docx(source)
    document = Document(io.BytesIO(data))
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    assert paragraphs == ["Leer"]
    reimported, warnings = read_docx(data, source_name="rundreise.docx")
    assert warnings == []
    assert _titles(reimported) == ["Leer"]
    assert _scenes(reimported, "Leer") == [("", "")]


def test_epub_round_trip_empty_chapter_exports_its_heading_alone() -> None:
    """The named empty-chapter exception on the ePub mirror: the chapter's
    spine document carries the Heading 1 alone — no scene heading, no prose
    (read back parsed, never as bytes) — and re-imports as one untitled,
    empty scene."""
    source = NovelArchive(title="Rundreise", chapters=[_chapter("Leer", 0, body="")])
    data = write_epub(source)
    book = read_book(data)
    document = _XML_PARSE(
        next(item for item in book.get_items() if item.file_name == "chapter00.xhtml")
        .get_content()
        .decode()
        .encode()
    )
    body = next(element for element in document.iter() if _local(element) == "body")
    children = [_local(child) for child in body]
    assert children == ["h1"]
    heading = next(element for element in body if _local(element) == "h1")
    assert heading.text == "Leer"
    reimported, warnings = read_epub(data, source_name="rundreise.epub")
    assert warnings == []
    assert _titles(reimported) == ["Leer"]
    assert _scenes(reimported, "Leer") == [("", "")]


def test_epub_round_trip_an_empty_titled_chapter_re_imports_under_the_novels_title() -> None:
    """Task 4's recorded D7 boundary, asserted as its own round trip: an
    EMPTY-titled chapter re-imports under the novel's own title — the title
    chain's answer when neither the toc nor the document names it. (The
    DOCX mirror keeps an explicit empty Heading 1 untitled; the boundary is
    the ePub chain's, pinned by the kernel epub tests as well.)"""
    source = NovelArchive(title="Der Nebel", chapters=[_chapter("", 0, body="")])
    reimported, warnings = read_epub(write_epub(source), source_name="nebel.epub")
    assert warnings == []
    assert _titles(reimported) == ["Der Nebel"]
    assert _scenes(reimported, "Der Nebel") == [("", "")]
