"""DOCX export writer and import reader: the hub mirrored both ways (design D1/D7).

The export tests reopen the writer's bytes with python-docx and read styles,
runs and core properties back - parsed structure is the contract, never
bytes. The golden fixture (generate_docx_fixture.py beside it) is the same
content as _archive() hand-rendered without write_docx: the writer's full
shape list is compared against it, so a regression the per-element tests
miss still fails.

The import tests build their documents with python-docx directly (a
generator independent of the reader) and pin the committed lossy fixture
(generate_import_fixtures.py beside it) for the five named loss classes.
The container pre-scan tests craft hostile ZIPs by hand: traversal names,
an encrypted flag, a lying declared size, an entity-expansion DTD - each
refused by its named code before any library opens the container. The XML
reads that touch python-docx privates (a break in the run XML, a numPr
value, the thematic break's border) are confined to this file, each with
its reason on the line.
"""

from __future__ import annotations

import io
import struct
import zipfile
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement  # pyright: ignore[reportUnknownVariableType]  # partial types; cast to Any at use
from docx.oxml.ns import qn

from app.kernel.errors import ErrorCode
from app.kernel.interchange.archive import ChapterFile, NovelArchive
from app.kernel.interchange.container import (
    MAX_CONTAINER_ENTRIES,
    ContainerRefusedError,
    sniff_format,
)
from app.kernel.interchange.container import (
    MAX_UNCOMPRESSED_BYTES as _TREE_CAP,
)
from app.kernel.interchange.docx import read_docx, write_docx
from app.kernel.interchange.prose import join_scene_sequence, split_scene_sections

FIXTURES = Path(__file__).parent / "fixtures" / "interchange"


def _reopen(data: bytes) -> Any:
    return Document(io.BytesIO(data))


def _shapes(document: Any) -> list[tuple[str, str]]:
    return [
        ((paragraph.style.name if paragraph.style else ""), paragraph.text)
        for paragraph in document.paragraphs
    ]


def _archive() -> NovelArchive:
    return NovelArchive(
        title="Der Nebel",
        author="A. Autor",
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
            ChapterFile(title="", position=2, body=""),
        ],
    )


def test_core_properties_carry_title_and_author() -> None:
    document = _reopen(write_docx(_archive()))
    properties = document.core_properties
    assert properties.title == "Der Nebel"
    assert properties.author == "A. Autor"
    # The default template's own metadata does not ship: no description,
    # the write's own dates (the template's is 2013-12-23), the author signs.
    assert properties.comments == ""
    # python-docx reads the stamps back as UTC-aware datetimes.
    now = datetime.now(UTC)
    assert properties.created is not None and (now - properties.created).total_seconds() < 60
    assert properties.modified is not None and (now - properties.modified).total_seconds() < 60
    assert properties.last_modified_by == "A. Autor"


def test_absent_author_is_empty_not_invented() -> None:
    archive = NovelArchive(
        title="Solo",
        chapters=[ChapterFile(title="C", position=0, body="Text.\n")],
    )
    document = _reopen(write_docx(archive))
    assert document.core_properties.title == "Solo"
    assert document.core_properties.author == ""
    assert document.core_properties.last_modified_by == ""


def test_heading1_is_chapter_and_heading2_is_titled_scene() -> None:
    shapes = _shapes(_reopen(write_docx(_archive())))
    assert shapes[0] == ("Heading 1", "Kapitel eins")
    assert shapes[1] == ("Heading 2", "Anfang")


def test_lone_untitled_scene_gets_no_heading2() -> None:
    shapes = _shapes(_reopen(write_docx(_archive())))
    # Chapter two: exactly its Heading 1, then the prose - no scene heading.
    index = shapes.index(("Heading 1", "Kapitel zwei"))
    assert shapes[index + 1] == ("Normal", "Ein unbetitelter Anfang.")
    assert ("Heading 2", "") not in shapes[: index + 1]


def test_untitled_scene_among_many_gets_an_empty_heading2() -> None:
    archive = NovelArchive(
        title="T",
        chapters=[
            ChapterFile(
                title="C",
                position=0,
                body="Prolog ohne Titel.\n\n## Betitelt\n\nZweite Szene.\n",
            )
        ],
    )
    shapes = _shapes(_reopen(write_docx(archive)))
    assert shapes == [
        ("Heading 1", "C"),
        ("Heading 2", ""),
        ("Normal", "Prolog ohne Titel."),
        ("Heading 2", "Betitelt"),
        ("Normal", "Zweite Szene."),
    ]


def test_empty_chapter_exports_its_heading_alone() -> None:
    shapes = _shapes(_reopen(write_docx(_archive())))
    # The untitled, body-less chapter three: an empty Heading 1, and last.
    assert shapes[-1] == ("Heading 1", "")


def test_emphasis_and_strong_become_flagged_runs() -> None:
    document = _reopen(write_docx(_archive()))
    paragraph = next(p for p in document.paragraphs if p.text.startswith("Hallo"))
    runs = {run.text: run for run in paragraph.runs if run.text}
    assert runs["kursiv"].italic is True
    assert runs["kursiv"].bold is not True
    assert runs["fett"].bold is True
    assert runs["fett"].italic is not True
    assert "Hallo " in runs


def test_hard_break_survives_inside_the_paragraph() -> None:
    archive = NovelArchive(
        title="T",
        chapters=[
            ChapterFile(
                title="C",
                position=0,
                body="Erste Zeile  \nZweite Zeile.\n",
            )
        ],
    )
    document = _reopen(write_docx(archive))
    paragraph = next(p for p in document.paragraphs if "Erste" in p.text)
    assert "Zweite Zeile." in paragraph.text
    # run.text cannot tell a <w:br/> from a literal newline inside <w:t>
    # (Word shows the latter as a space), so the break element is pinned in
    # the paragraph XML - the one private read this property needs.
    assert "<w:br/>" in paragraph._p.xml


def test_bullet_and_numbered_lists_use_word_list_styles() -> None:
    shapes = _shapes(_reopen(write_docx(_archive())))
    assert ("List Bullet", "eins") in shapes
    assert ("List Bullet", "zwei") in shapes
    assert ("List Number", "erstens") in shapes
    assert ("List Number", "zweitens") in shapes


# The numbering XML reads below touch python-docx privates (no public API
# exposes a paragraph's numPr or the numbering part's num map); these
# module-level Clark names keep those reads one line each.
_W_NUM = qn("w:num")
_W_ABSTRACT = qn("w:abstractNumId")
_W_NUMID = qn("w:numId")
_W_VAL = qn("w:val")


def _num_id_of(paragraph: Any) -> int:
    """The paragraph's numbering instance: w:pPr/w:numPr/w:numId."""
    reference = paragraph._p.find(f"{qn('w:pPr')}/{qn('w:numPr')}/{_W_NUMID}")
    assert reference is not None, "an ordered-list paragraph carries a numPr"
    return int(reference.get(_W_VAL))


def _style_num_id(document: Any) -> int:
    """The numbering instance the "List Number" style binds to."""
    return int(document.styles["List Number"]._element.pPr.numPr.numId.val)  # pyright: ignore[reportPrivateUsage]


def test_two_numbered_lists_carry_distinct_numbering_instances() -> None:
    """Each ordered list binds to its own fresh numbering instance, so the
    second list restarts its count instead of continuing the first's."""
    archive = NovelArchive(
        title="T",
        chapters=[
            ChapterFile(
                title="C",
                position=0,
                body="1. erstens\n2. zweitens\n\nKapiteltext.\n\n1. drittens\n2. viertens\n",
            )
        ],
    )
    document = _reopen(write_docx(archive))
    numbered = [
        p for p in document.paragraphs if p.style is not None and p.style.name == "List Number"
    ]
    assert [p.text for p in numbered] == ["erstens", "zweitens", "drittens", "viertens"]
    first_list, second_list = _num_id_of(numbered[0]), _num_id_of(numbered[2])
    assert _num_id_of(numbered[1]) == first_list
    assert _num_id_of(numbered[3]) == second_list
    assert first_list != second_list
    # Neither list is the style's own template instance, and both fresh
    # instances exist in the numbering part bound to its abstract
    # definition - what Word reads to draw 1., 2., ...
    style_num_id = _style_num_id(document)
    assert first_list != style_num_id
    assert second_list != style_num_id
    numbering = document.part.numbering_part.element
    defined = {
        int(num.get(_W_NUMID)): int(num.find(_W_ABSTRACT).get(_W_VAL))
        for num in numbering.findall(_W_NUM)
    }
    style_abstract = defined[style_num_id]
    assert defined[first_list] == style_abstract
    assert defined[second_list] == style_abstract


def test_writer_overrides_the_instances_start() -> None:
    """An ordered list that does not begin at 1 gives its fresh numbering
    instance a start override (ISO 29500's w:lvlOverride/w:startOverride on
    the w:num) — Word's own way to begin ONE instance at its own number
    without touching the shared definition. A list beginning at 1 writes
    none: the definition's start already says 1."""
    archive = NovelArchive(
        title="T",
        chapters=[
            ChapterFile(title="C", position=0, body="5. fuenf\n6. sechs\n\n1. erstens\n"),
        ],
    )
    numbering = _reopen(write_docx(archive)).part.numbering_part.element
    overrides: dict[int, str] = {}
    for num in numbering.findall(_W_NUM):
        level = num.find(qn("w:lvlOverride"))
        if level is None:
            continue
        start = level.find(qn("w:startOverride"))
        if start is not None:
            overrides[int(num.get(_W_NUMID))] = start.get(_W_VAL) or ""
    assert sorted(overrides.values()) == ["5"]


def test_thematic_break_is_a_bordered_paragraph() -> None:
    document = _reopen(write_docx(_archive()))
    bordered_at = [i for i, p in enumerate(document.paragraphs) if "w:pBdr" in p._p.xml]
    assert len(bordered_at) == 1
    assert document.paragraphs[bordered_at[0]].text == ""
    assert document.paragraphs[bordered_at[0] + 1].text == "Nach dem Umbruch."


def test_writer_shapes_equal_the_hand_built_golden() -> None:
    """The golden oracle: the fixture (generate_docx_fixture.py beside it)
    hand-renders the same content as _archive() without write_docx, and the
    writer's full shape list must equal it - style and text of every
    paragraph, in order. A writer regression the per-element tests miss
    fails here against an independent artefact."""
    golden = _reopen((FIXTURES / "golden.docx").read_bytes())
    assert _shapes(_reopen(write_docx(_archive()))) == _shapes(golden)


# ---- DOCX import reader (design D1/D2/D9) and the container pre-scan ----

LOSSY = FIXTURES / "lossy.docx"


def _docx(title: str | None = None) -> bytes:
    """A small independent generator: python-docx builds the bytes, never read_docx."""
    document = Document()
    if title is not None:
        document.core_properties.title = title
    return _save(document)


def _save(document: Any) -> bytes:
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _heading(document: Any, text: str, level: int) -> None:
    document.add_heading(text, level=level)


def _para(document: Any, text: str, style: str | None = None) -> Any:
    return document.add_paragraph(text, style=style)


def _set_ilvl(paragraph: Any, level: int) -> None:
    """Bind a list paragraph to nesting depth `level` (the numPr the writer
    also binds for ordered lists) - the XML read is this file's own."""
    properties: Any = paragraph._p.get_or_add_pPr()  # pyright: ignore[reportPrivateUsage]
    numbering: Any = cast("Any", OxmlElement)("w:numPr")
    depth: Any = cast("Any", OxmlElement)("w:ilvl")
    depth.set(qn("w:val"), str(level))
    numbering.append(depth)
    properties.append(numbering)


# -- D1: headings become chapters and scenes --


def test_reader_heading1_is_chapter_and_heading2_is_titled_scene() -> None:
    document = Document()
    _heading(document, "Kapitel eins", 1)
    _heading(document, "Anfang", 2)
    _para(document, "Hallo Prosa.")
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert archive.title == "probe"  # the D9 chain: the upload's file name stem
    assert [(c.title, c.body) for c in archive.chapters] == [
        ("Kapitel eins", "## Anfang\n\nHallo Prosa."),
    ]


def test_reader_lone_untitled_scene_stays_a_plain_body() -> None:
    """The writer emits no Heading 2 for a lone untitled scene; the reader
    reads the plain prose back as the same single untitled scene."""
    document = Document()
    _heading(document, "Kapitel zwei", 1)
    _para(document, "Ein unbetitelter Anfang.")
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert archive.chapters[0].body == "Ein unbetitelter Anfang."


def test_reader_untitled_scene_among_many_reads_the_empty_heading2() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    _para(document, "Prolog ohne Titel.")
    _heading(document, "", 2)
    _para(document, "Betitelte Szene.")
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert archive.chapters[0].body == ("##\n\nProlog ohne Titel.\n\n##\n\nBetitelte Szene.")


def test_reader_empty_chapter_is_its_heading_alone() -> None:
    document = Document()
    _heading(document, "Leer", 1)
    _heading(document, "Voll", 1)
    _para(document, "Text.")
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert [c.title for c in archive.chapters] == ["Leer", "Voll"]
    assert archive.chapters[0].body == ""


def test_reader_preamble_before_the_first_heading_is_an_untitled_scene() -> None:
    """D1a: prose before the first Heading 1 opens the first chapter's
    untitled scene; a Heading 2 before any Heading 1 opens a titled one."""
    document = Document()
    _para(document, "Vom Autor.")
    _heading(document, "Vorwort", 2)
    _para(document, "Vorwortstext.")
    _heading(document, "Kapitel eins", 1)
    _para(document, "Prosa.")
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert len(archive.chapters) == 1
    assert archive.chapters[0].title == "Kapitel eins"
    assert archive.chapters[0].body == (
        "##\n\nVom Autor.\n\n## Vorwort\n\nVorwortstext.\n\n##\n\nProsa."
    )


def test_reader_without_heading1_is_one_chapter_of_the_title_chain() -> None:
    """A document without any Heading 1 is one chapter whose title is the
    D9 title; Heading 2s still split its scenes."""
    document = Document()
    document.core_properties.title = "Der Nebel"
    _heading(document, "Szene A", 2)
    _para(document, "Text A.")
    _heading(document, "Szene B", 2)
    _para(document, "Text B.")
    archive, _ = read_docx(_save(document), source_name="nebel.docx")
    assert [c.title for c in archive.chapters] == ["Der Nebel"]
    assert archive.chapters[0].body == "## Szene A\n\nText A.\n\n## Szene B\n\nText B."


def test_reader_without_any_heading_at_all_is_one_untitled_prose_scene() -> None:
    document = Document()
    document.core_properties.title = "Fragment"
    _para(document, "Nur Prosa, keine Gliederung.")
    archive, _ = read_docx(_save(document), source_name="fragment.docx")
    assert [c.title for c in archive.chapters] == ["Fragment"]
    assert archive.chapters[0].body == "Nur Prosa, keine Gliederung."


def test_reader_heading3_and_deeper_keep_their_words_as_a_paragraph() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    _heading(document, "Szene", 2)
    _heading(document, "Tiefgestaffelt", 3)
    _para(document, "Fließtext.")
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert archive.chapters[0].body == "## Szene\n\nTiefgestaffelt\n\nFließtext."


# -- D1: runs become the scene subset --


def test_reader_emphasis_strong_breaks_and_lists_read_back() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    paragraph = document.add_paragraph()
    plain = paragraph.add_run("Hallo ")
    assert plain is not None
    italic = paragraph.add_run("kursiv")
    italic.italic = True
    paragraph.add_run(" und ")
    bold = paragraph.add_run("fett")
    bold.bold = True
    bold.add_break()
    paragraph.add_run("Zweite Zeile.")
    _para(document, "eins", style="List Bullet")
    _para(document, "zwei", style="List Bullet")
    _para(document, "erstens", style="List Number")
    _para(document, "zweitens", style="List Number")
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    body = archive.chapters[0].body
    assert "Hallo *kursiv* und **fett**" in body
    assert "**fett**\nZweite Zeile." in body
    assert "- eins\n- zwei" in body
    assert "1. erstens\n2. zweitens" in body


def test_reader_nested_list_items_keep_their_depth() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    _para(document, "außen", style="List Bullet")
    inner = _para(document, "innen", style="List Bullet")
    _set_ilvl(inner, 1)
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert "- außen\n\n    - innen" in archive.chapters[0].body


def test_reader_thematic_break_is_a_bordered_empty_paragraph() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    _para(document, "Davor.")
    paragraph = document.add_paragraph()
    properties: Any = paragraph._p.get_or_add_pPr()  # pyright: ignore[reportPrivateUsage]
    borders: Any = cast("Any", OxmlElement)("w:pBdr")
    bottom: Any = cast("Any", OxmlElement)("w:bottom")
    bottom.set(qn("w:val"), "single")
    borders.append(bottom)
    properties.append(borders)
    _para(document, "Danach.")
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert archive.chapters[0].body == "Davor.\n\n---\n\nDanach."


# -- D9: the title chain, asserted per source --


def test_reader_title_chain_core_properties_come_first() -> None:
    archive, _ = read_docx(_docx("Der Nebel"), source_name="anders.docx")
    assert archive.title == "Der Nebel"


def test_reader_title_chain_falls_back_to_the_file_name_stem() -> None:
    """A Word file saved without properties is the normal case: it imports
    under its file name's stem, trimmed — a Windows path separator is a
    separator, not part of the name."""
    archive, _ = read_docx(_docx(""), source_name="  Mein Import.docx ")
    assert archive.title == "Mein Import"
    windows, _ = read_docx(_docx(""), source_name="C:\\Users\\ich\\roman.docx")
    assert windows.title == "roman"


def test_reader_title_chain_refuses_when_no_name_is_left() -> None:
    """No core title and no usable file name is a named refusal - never a
    stored invented title (ruling 1: the backend does not speak a locale)."""
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(_docx(""), source_name=".docx")
    assert refused.value.code == ErrorCode.UNTITLED_MANUSCRIPT


def test_reader_metadata_is_present_or_absent_never_invented() -> None:
    document = Document()
    document.core_properties.title = "Der Nebel"
    document.core_properties.author = "A. Autor"
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert archive.author == "A. Autor"
    assert archive.genre is None and archive.language is None and archive.blurb is None
    untitled_author, _ = read_docx(_docx("Solo"))
    assert untitled_author.author is None


# -- D2: every loss class is named with a count and a source --


def test_reader_counts_every_named_loss_of_the_fixture() -> None:
    """The committed lossy.docx carries one instance of table, image,
    footnote, comment and each tracked-change kind; the reader names them
    all, and the prose that survives lands in the hub."""
    archive, warnings = read_docx(LOSSY.read_bytes(), source_name="lossy.docx")
    counted = {(w.code, w.source): w.count for w in warnings}
    assert counted == {
        ("table", "word/document.xml"): 1,
        ("image", "word/document.xml"): 1,
        ("footnote", "word/footnotes.xml"): 1,
        ("comment", "word/comments.xml"): 1,
        ("tracked-change", "word/document.xml"): 2,
    }
    assert [c.title for c in archive.chapters] == ["Kapitel eins"]
    assert "## Anfang" in archive.chapters[0].body
    assert "Echter Prosaabsatz." in archive.chapters[0].body
    # The revision's own words are the named loss, never the prose.
    assert "Eingeschoben" not in archive.chapters[0].body
    assert "Gestrichen" not in archive.chapters[0].body


def test_the_reader_reads_the_writer_back() -> None:
    """The D7 mirror, pinned early: write_docx's bytes read back as the same
    chapters, scenes and subset prose - and no losses, since the writer
    emits nothing outside the subset."""
    source = _archive()
    archive, warnings = read_docx(write_docx(source))
    assert warnings == []
    assert [(c.title, c.body) for c in archive.chapters] == [
        (c.title, join_scene_sequence(split_scene_sections(c.body))) for c in source.chapters
    ]


def test_reader_clean_document_reports_no_losses() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    _para(document, "Reine Prosa.")
    _, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []


# -- the container pre-scan: refused before any library opens the bytes --


def _docx_zip(entries: dict[str, bytes]) -> bytes:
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


def test_sniff_names_the_archive_and_the_docx_by_content() -> None:
    narrare = io.BytesIO()
    with zipfile.ZipFile(narrare, "w") as bundle:
        bundle.writestr("metadata.json", b"{}")
    assert sniff_format(narrare.getvalue()) == "archive"
    assert sniff_format(_docx_zip({})) == "docx"


def test_sniff_refuses_an_unknown_format_by_name() -> None:
    garbage = io.BytesIO()
    with zipfile.ZipFile(garbage, "w") as bundle:
        bundle.writestr("roman.md", b"Text")
    for data in (b"kein container", garbage.getvalue()):
        with pytest.raises(ContainerRefusedError) as refused:
            sniff_format(data)
        assert refused.value.code == ErrorCode.FORMAT_UNKNOWN


def test_prescan_refuses_traversal_and_backslash_entry_names() -> None:
    traversal = _docx_zip({"word/../evil.xml": b"<x/>"})
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(traversal)
    assert refused.value.code == ErrorCode.CONTAINER_INVALID
    assert "evil.xml" in refused.value.file
    # A backslash separator is Windows path traversal in disguise.
    backslash = _docx_zip({"word\\bad.xml": b"<x/>"})
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(backslash)
    assert refused.value.code == ErrorCode.CONTAINER_INVALID


def test_prescan_refuses_encrypted_entries_before_the_library() -> None:
    data = bytearray(_docx_zip({"word/media/x.bin": b"payload"}))
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        position = 0
        while (found := data.find(signature, position)) >= 0:
            flags = struct.unpack_from("<H", data, found + flag_offset)[0]
            struct.pack_into("<H", data, found + flag_offset, flags | 0x1)
            position = found + 4
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(bytes(data))
    assert refused.value.code == ErrorCode.CONTAINER_ENCRYPTED


def test_prescan_refuses_an_oversized_expansion_while_the_compressed_cap_stays_shut() -> None:
    """A lying header: the declared size is far past the tree cap while the
    compressed bytes stay tiny - the pre-scan refuses before python-docx
    could ever see the container, and the 20 MB upload cap never fired."""
    data = bytearray(_docx_zip({}))
    central = data.find(b"PK\x01\x02")
    assert central >= 0
    # Central directory entry: uncompressed size lives at +24.
    struct.pack_into("<I", data, central + 24, _TREE_CAP + 1)
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(bytes(data))
    assert refused.value.code == ErrorCode.CONTAINER_OVERSIZED
    assert len(data) < 4_000


def test_prescan_refuses_an_entry_count_past_the_bound() -> None:
    entries = {f"word/media/f{index}.bin": b"x" for index in range(MAX_CONTAINER_ENTRIES)}
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(_docx_zip(entries))
    assert refused.value.code == ErrorCode.CONTAINER_OVERSIZED


def test_prescan_refuses_an_entity_expansion_part_by_name() -> None:
    """The billion-laughs shape: an internal DTD whose entity expands -
    refused by name, never parsed."""
    dtd = (
        b"<?xml version='1.0'?>"
        b"<!DOCTYPE document ["
        b"<!ENTITY a 'aaaa'>"
        b"<!ENTITY b '&a;&a;'>"
        b"]> <w:document/>"
    )
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(_docx_zip({"word/settings.xml": dtd}))
    assert refused.value.code == ErrorCode.ENTITY_UNSAFE
    assert "settings.xml" in refused.value.file


def test_reader_malformed_document_xml_refuses_by_name() -> None:
    broken = _docx_zip({})
    # Realistically malformed: the main document part is not XML at all.
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(broken)) as source, zipfile.ZipFile(buffer, "w") as target:
        for info in source.infolist():
            payload = source.read(info)
            if info.filename == "word/document.xml":
                payload = b"<w:document"
            target.writestr(info, payload)
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(buffer.getvalue())
    assert refused.value.code == ErrorCode.CONTAINER_INVALID


# -- the review's regressions: nothing content-bearing vanishes, nothing
#    honest is flattened (fix round 1) --


def _png_bytes() -> bytes:
    """One real 1x1 RGB PNG, built here: the image loss's own bytes."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        head = struct.pack(">I", len(data)) + tag + data
        return head + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff"))
        + chunk(b"IEND", b"")
    )


def _set_num_pr(paragraph: Any, num_id: int, level: int) -> None:
    """Direct numbering as a foreign template writes it: the paragraph binds
    instance `num_id` at `level` regardless of its style - the XML write
    is this file's own."""
    properties: Any = paragraph._p.get_or_add_pPr()  # pyright: ignore[reportPrivateUsage]
    numbering: Any = cast("Any", OxmlElement)("w:numPr")
    depth: Any = cast("Any", OxmlElement)("w:ilvl")
    depth.set(qn("w:val"), str(level))
    reference: Any = cast("Any", OxmlElement)("w:numId")
    reference.set(qn("w:val"), str(num_id))
    numbering.append(depth)
    numbering.append(reference)
    properties.append(numbering)


def _depth_of(paragraph: Any) -> int:
    """The paragraph's own numbering level (the numPr read is this file's)."""
    properties = paragraph._p.find(f"{qn('w:pPr')}/{qn('w:numPr')}/{qn('w:ilvl')}")
    return 0 if properties is None else int(properties.get(qn("w:val")))


def _style_num_id_of(document: Any, name: str) -> int:
    return int(document.styles[name]._element.pPr.numPr.numId.val)  # pyright: ignore[reportPrivateUsage]


def test_reader_a_formatted_only_paragraph_survives() -> None:
    """A paragraph whose every word rides inside a mark is word-bearing:
    bold-only prose is prose, never empty layout spacing."""
    document = Document()
    _heading(document, "Kapitel", 1)
    paragraph = document.add_paragraph()
    bold = paragraph.add_run("Nur fett.")
    bold.bold = True
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert "**Nur fett.**" in archive.chapters[0].body


def test_reader_a_formatted_only_bordered_paragraph_is_no_thematic_break() -> None:
    """The writer's break is an EMPTY bordered paragraph; a bordered
    paragraph with formatted words stays the paragraph it is."""
    document = Document()
    _heading(document, "Kapitel", 1)
    paragraph = document.add_paragraph()
    bold = paragraph.add_run("Umrandet, aber Worte.")
    bold.bold = True
    properties: Any = paragraph._p.get_or_add_pPr()  # pyright: ignore[reportPrivateUsage]
    borders: Any = cast("Any", OxmlElement)("w:pBdr")
    bottom: Any = cast("Any", OxmlElement)("w:bottom")
    bottom.set(qn("w:val"), "single")
    borders.append(bottom)
    properties.append(borders)
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert "---" not in archive.chapters[0].body
    assert "**Umrandet, aber Worte.**" in archive.chapters[0].body


def test_reader_formatted_only_list_items_and_lower_headings_survive() -> None:
    """A list item or lower heading whose words all ride inside a mark keeps
    its words - and its list shape."""
    document = Document()
    _heading(document, "Kapitel", 1)
    item = document.add_paragraph("Aufzaehlung", style="List Bullet")
    item.clear()
    bold = item.add_run("Aufzaehlung")
    bold.bold = True
    lower = document.add_heading("Zwischentitel", level=3)
    lower.clear()
    italic = lower.add_run("Zwischentitel")
    italic.italic = True
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    body = archive.chapters[0].body
    assert "- **Aufzaehlung**" in body
    assert "Zwischentitel" in body


def test_round_trip_keeps_a_formatted_only_paragraph() -> None:
    """The writer's mirror: a strong-only paragraph reads back as itself."""
    source = NovelArchive(
        title="T", chapters=[ChapterFile(title="C", position=0, body="**Nur fett.**\n")]
    )
    hub, warnings = read_docx(write_docx(source))
    assert warnings == []
    assert [(c.title, c.body) for c in hub.chapters] == [
        (c.title, join_scene_sequence(split_scene_sections(c.body))) for c in source.chapters
    ]


def test_reader_names_a_block_content_control_and_lands_its_text() -> None:
    """A content control wrapped around whole BLOCKS is invisible to
    python-docx's own surface - the reader walks it: the wrapper counts,
    the words inside land."""
    document = Document()
    _heading(document, "Kapitel", 1)
    paragraph = _para(document, "Im Inhaltssteuerelement.")
    # The wrap is package surgery on python-docx's own XML - this file's
    # convention; the body element is cast here, its members stay Any.
    body: Any = document.element.body  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    index: Any = body.index(paragraph._p)  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    element = paragraph._p
    for _ in range(2):
        sdt: Any = cast("Any", OxmlElement)("w:sdt")
        sdt.append(cast("Any", OxmlElement)("w:sdtPr"))
        content: Any = cast("Any", OxmlElement)("w:sdtContent")
        content.append(element)
        sdt.append(content)
        element = sdt
    body.insert(index, element)  # pyright: ignore[reportUnknownMemberType]
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    counted = {(w.code, w.source): w.count for w in warnings}
    assert counted == {("unknown-element", "word/document.xml"): 2}
    assert "Im Inhaltssteuerelement." in archive.chapters[0].body


def test_reader_names_field_and_symbol_runs() -> None:
    """A field instruction and a symbol glyph are content the subset cannot
    carry: counted, never a silent fallthrough - and never prose."""
    document = Document()
    _heading(document, "Kapitel", 1)
    paragraph = document.add_paragraph()
    run = paragraph.add_run("Vor der Marke ")
    instruction: Any = cast("Any", OxmlElement)("w:instrText")
    instruction.text = "PAGE \\* MERGEFORMAT"
    run._r.append(instruction)  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType]  # the XML write is this file's own
    symbol: Any = cast("Any", OxmlElement)("w:sym")
    symbol.set(qn("w:font"), "Wingdings")
    run._r.append(symbol)  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType]  # the XML write is this file's own
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    counted = {(w.code, w.source): w.count for w in warnings}
    assert counted == {("unknown-element", "word/document.xml"): 2}
    assert "PAGE" not in archive.chapters[0].body
    assert "Vor der Marke" in archive.chapters[0].body


def test_reader_inventories_content_bearing_page_furniture() -> None:
    """Words in a page header are not manuscript prose - the hub does not
    adopt them - but the receipt names the part they lived in."""
    document = Document()
    _heading(document, "Kapitel", 1)
    _para(document, "Echte Prosa.")
    header = document.sections[0].header
    header.is_linked_to_previous = False
    header.paragraphs[0].add_run("Kopfzeilenwort")
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    counted = {(w.code, w.source): w.count for w in warnings}
    assert counted == {("unknown-element", "word/header1.xml"): 1}
    assert "Kopfzeilenwort" not in archive.chapters[0].body
    assert "Echte Prosa." in archive.chapters[0].body


def test_reader_names_a_pictured_header() -> None:
    """A picture in the page furniture is the image loss, the part the
    source."""
    document = Document()
    _heading(document, "Kapitel", 1)
    header = document.sections[0].header
    header.is_linked_to_previous = False
    header.paragraphs[0].add_run().add_picture(io.BytesIO(_png_bytes()))
    _, warnings = read_docx(_save(document), source_name="probe.docx")
    counted = {(w.code, w.source): w.count for w in warnings}
    assert counted == {("image", "word/header1.xml"): 1}


def test_reader_ignores_empty_furniture_scaffolding() -> None:
    """The header part every Word file can carry with nothing in it counts
    nothing - scaffolding is not a loss."""
    document = Document()
    _heading(document, "Kapitel", 1)
    header = document.sections[0].header
    header.is_linked_to_previous = False
    _, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []


def test_reader_keeps_an_explicitly_empty_untitled_scene_between_titled_ones() -> None:
    """The writer emits an empty Heading 2 for an untitled scene among
    company - also when the scene's body is empty. The heading named it;
    the scene stays."""
    document = Document()
    _heading(document, "Kapitel", 1)
    _heading(document, "Erste", 2)
    _para(document, "Erste.")
    _heading(document, "", 2)
    _heading(document, "Dritte", 2)
    _para(document, "Dritte.")
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert archive.chapters[0].body == "## Erste\n\nErste.\n\n##\n\n## Dritte\n\nDritte."


def test_reader_keeps_an_explicitly_empty_last_scene() -> None:
    """An untitled empty scene at the chapter's end keeps the heading it
    was given - dropping it would unmake the scene the writer emitted."""
    document = Document()
    _heading(document, "Kapitel", 1)
    _heading(document, "Erste", 2)
    _para(document, "Erste.")
    _heading(document, "", 2)
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert archive.chapters[0].body == "## Erste\n\nErste.\n\n##"


def test_round_trip_keeps_an_explicitly_empty_untitled_scene() -> None:
    """The D7 mirror holds for the untitled empty scene: emitted as an
    empty Heading 2, read back as that scene."""
    source = NovelArchive(
        title="T",
        chapters=[ChapterFile(title="C", position=0, body="## Erste\n\nErste.\n\n##\n")],
    )
    hub, warnings = read_docx(write_docx(source))
    assert warnings == []
    assert [(c.title, c.body) for c in hub.chapters] == [
        (c.title, join_scene_sequence(split_scene_sections(c.body))) for c in source.chapters
    ]


def test_writer_binds_nested_list_depth() -> None:
    """A nested list binds its level explicitly - the style alone would
    draw the top level, and the depth would be lost on the read back."""
    source = NovelArchive(
        title="T",
        chapters=[ChapterFile(title="C", position=0, body="- au\u00dfen\n\n    - innen\n")],
    )
    document = _reopen(write_docx(source))
    bullets = [p for p in document.paragraphs if p.style.name == "List Bullet"]
    assert [_depth_of(p) for p in bullets] == [0, 1]


def test_round_trip_keeps_nested_list_depth() -> None:
    source = NovelArchive(
        title="T",
        chapters=[ChapterFile(title="C", position=0, body="- au\u00dfen\n\n    - innen\n")],
    )
    hub, warnings = read_docx(write_docx(source))
    assert warnings == []
    assert [(c.title, c.body) for c in hub.chapters] == [
        (c.title, join_scene_sequence(split_scene_sections(c.body))) for c in source.chapters
    ]


def test_round_trip_keeps_distinct_adjacent_numbered_lists() -> None:
    """Two ordered lists side by side ride different numbering instances
    (the writer binds one fresh instance per list); the reader keeps them
    apart, so each restarts its count."""
    body = "1. erstens\n2. zweitens\n\n1. drittens\n2. viertens\n"
    source = NovelArchive(title="T", chapters=[ChapterFile(title="C", position=0, body=body)])
    hub, warnings = read_docx(write_docx(source))
    assert warnings == []
    assert [(c.title, c.body) for c in hub.chapters] == [
        (c.title, join_scene_sequence(split_scene_sections(c.body))) for c in source.chapters
    ]


def test_reader_direct_numbering_on_a_foreign_style_is_a_list() -> None:
    """A foreign template numbers paragraphs directly - numPr without the
    template's list styles. The numbering definition's format, not the
    style, decides bullet or number; the item stays a list."""
    document = Document()
    _heading(document, "Kapitel", 1)
    numbered = _para(document, "direkt nummeriert")
    _set_num_pr(numbered, _style_num_id_of(document, "List Number"), 0)
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert "1. direkt nummeriert" in archive.chapters[0].body


def test_reader_direct_bullet_numbering_stays_unordered() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    bulleted = _para(document, "direkt gepunktet")
    _set_num_pr(bulleted, _style_num_id_of(document, "List Bullet"), 0)
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert "- direkt gepunktet" in archive.chapters[0].body


def test_reader_unresolvable_direct_numbering_defaults_to_ordered() -> None:
    """No readable numbering definition: the numbered list is the
    convention a manuscript's direct numbering carries, and the structure
    survives either way."""
    document = Document()
    _heading(document, "Kapitel", 1)
    unknown = _para(document, "ohne Definition")
    _set_num_pr(unknown, 99, 0)
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert "1. ohne Definition" in archive.chapters[0].body


def _numbering_with_start(document: Any, start: int, *, override: int | None = None) -> int:
    """One foreign numbering definition whose first level begins at `start`
    (the abstract's w:start), bound to a fresh instance — optionally with
    that instance's own w:startOverride, the answer Word reads first. The
    XML write is this file's own; the shapes are ISO 29500's, the abstract
    inserted before the existing num instances."""
    numbering: Any = document.part.numbering_part.element
    abstracts = numbering.findall(qn("w:abstractNum"))
    abstract_id = max((int(a.get(qn("w:abstractNumId"))) for a in abstracts), default=0) + 1
    abstract = cast("Any", OxmlElement)("w:abstractNum")
    abstract.set(qn("w:abstractNumId"), str(abstract_id))
    level = cast("Any", OxmlElement)("w:lvl")
    level.set(qn("w:ilvl"), "0")
    fmt = cast("Any", OxmlElement)("w:numFmt")
    fmt.set(qn("w:val"), "decimal")
    level.append(fmt)
    begin = cast("Any", OxmlElement)("w:start")
    begin.set(qn("w:val"), str(start))
    level.append(begin)
    abstract.append(level)
    first_num = numbering.find(_W_NUM)
    if first_num is not None:
        first_num.addprevious(abstract)
    else:
        numbering.append(abstract)
    nums = numbering.findall(_W_NUM)
    num_id = max((int(num.get(_W_NUMID)) for num in nums), default=0) + 1
    num = cast("Any", OxmlElement)("w:num")
    num.set(qn("w:numId"), str(num_id))
    reference = cast("Any", OxmlElement)("w:abstractNumId")
    reference.set(qn("w:val"), str(abstract_id))
    num.append(reference)
    if override is not None:
        level_override = cast("Any", OxmlElement)("w:lvlOverride")
        level_override.set(qn("w:ilvl"), "0")
        start_override = cast("Any", OxmlElement)("w:startOverride")
        start_override.set(qn("w:val"), str(override))
        level_override.append(start_override)
        num.append(level_override)
    numbering.append(num)
    return num_id


def _w_element(tag: str, **attributes: str) -> Any:
    element = cast("Any", OxmlElement)(tag)
    for name, value in attributes.items():
        element.set(qn(f"w:{name}"), value)
    return element


def _numbering_with_full_level_override(
    document: Any,
    *,
    start: int,
    fmt: str = "decimal",
    base_start: int = 1,
    base_fmt: str = "decimal",
    level: int = 0,
    start_override: int | None = None,
) -> int:
    """One numbering instance whose w:lvlOverride carries a full w:lvl."""
    numbering: Any = document.part.numbering_part.element
    abstracts = numbering.findall(qn("w:abstractNum"))
    abstract_id = max((int(a.get(qn("w:abstractNumId"))) for a in abstracts), default=0) + 1
    abstract = _w_element("w:abstractNum", abstractNumId=str(abstract_id))
    base_level = _w_element("w:lvl", ilvl=str(level))
    base_level.append(_w_element("w:start", val=str(base_start)))
    base_level.append(_w_element("w:numFmt", val=base_fmt))
    abstract.append(base_level)
    first_num = numbering.find(_W_NUM)
    if first_num is not None:
        first_num.addprevious(abstract)
    else:
        numbering.append(abstract)
    nums = numbering.findall(_W_NUM)
    num_id = max((int(num.get(_W_NUMID)) for num in nums), default=0) + 1
    num = _w_element("w:num", numId=str(num_id))
    num.append(_w_element("w:abstractNumId", val=str(abstract_id)))
    level_override = _w_element("w:lvlOverride", ilvl=str(level))
    if start_override is not None:
        level_override.append(_w_element("w:startOverride", val=str(start_override)))
    full_level = _w_element("w:lvl", ilvl=str(level))
    full_level.append(_w_element("w:start", val=str(start)))
    full_level.append(_w_element("w:numFmt", val=fmt))
    level_override.append(full_level)
    num.append(level_override)
    numbering.append(num)
    return num_id


def _add_numbered_style(document: Any, name: str, num_id: int, *, level: int | None = None) -> Any:
    """A non-template paragraph style bound to the numbering instance."""
    style = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    properties = style._element.get_or_add_pPr()
    numbering = cast("Any", OxmlElement)("w:numPr")
    if level is not None:
        ilvl = cast("Any", OxmlElement)("w:ilvl")
        ilvl.set(_W_VAL, str(level))
        numbering.append(ilvl)
    reference = cast("Any", OxmlElement)("w:numId")
    reference.set(_W_VAL, str(num_id))
    numbering.append(reference)
    properties.append(numbering)
    return style


def _set_style_num_id(document: Any, name: str, num_id: int) -> None:
    style: Any = document.styles[name]
    reference: Any = style._element.pPr.numPr.numId
    reference.set(_W_VAL, str(num_id))


def _add_based_style(document: Any, name: str, base: str) -> Any:
    style = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    style.base_style = document.styles[base]
    return style


def test_reader_reads_the_definitions_start() -> None:
    """A foreign numbering definition whose level begins at 5: the list is
    counted from 5 — w:start read beside the numFmt that already decides
    bullet or number, the start no longer a silent loss on import."""
    document = Document()
    _heading(document, "Kapitel", 1)
    item = _para(document, "erster")
    _set_num_pr(item, _numbering_with_start(document, 5), 0)
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert "5. erster" in archive.chapters[0].body


def test_reader_the_instances_start_override_wins() -> None:
    """The instance's w:startOverride overrides the definition's w:start:
    two instances on one abstract read each one's own beginning."""
    document = Document()
    _heading(document, "Kapitel", 1)
    item = _para(document, "erster")
    _set_num_pr(item, _numbering_with_start(document, 5, override=7), 0)
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert "7. erster" in archive.chapters[0].body


def test_reader_reads_the_start_inside_a_full_level_override() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    num_id = _numbering_with_full_level_override(document, start=6, level=1)
    item = _para(document, "erster")
    _set_num_pr(item, num_id, 1)
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert archive.chapters[0].body == "6. erster"


def test_reader_reads_the_format_inside_a_full_level_override() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    num_id = _numbering_with_full_level_override(
        document, start=1, fmt="decimal", base_fmt="bullet"
    )
    item = _para(document, "erster")
    _set_num_pr(item, num_id, 0)
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert archive.chapters[0].body == "1. erster"


def test_reader_reads_a_style_only_lists_start_from_its_styles_instance() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    num_id = _numbering_with_start(document, 6)
    _set_style_num_id(document, "List Number", num_id)
    _para(document, "erster", style="List Number")
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert archive.chapters[0].body == "6. erster"


def test_reader_a_foreign_style_bound_to_numbering_is_a_numbered_list() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    num_id = _numbering_with_full_level_override(document, start=6, level=1)
    _add_numbered_style(document, "Fremdliste", num_id, level=1)
    _para(document, "erster", style="Fremdliste")
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert archive.chapters[0].body == "6. erster"


def test_reader_a_style_based_on_list_number_inherits_its_start() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    num_id = _numbering_with_start(document, 6)
    _set_style_num_id(document, "List Number", num_id)
    _add_based_style(document, "AbgeleiteteNummer", "List Number")
    _para(document, "erster", style="AbgeleiteteNummer")
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert archive.chapters[0].body == "6. erster"


def test_reader_a_style_based_on_list_bullet_stays_unordered() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    _add_based_style(document, "AbgeleitetePunkte", "List Bullet")
    _para(document, "gepunktet", style="AbgeleitetePunkte")
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert archive.chapters[0].body == "- gepunktet"


def test_reader_a_nested_foreign_bullet_style_stays_unordered() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    _add_numbered_style(document, "Fremdpunkte", _style_num_id_of(document, "List Bullet"), level=1)
    _para(document, "gepunktet", style="Fremdpunkte")
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert archive.chapters[0].body == "- gepunktet"


def test_reader_start_override_wins_over_a_full_levels_start() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    num_id = _numbering_with_full_level_override(document, start=6, start_override=7)
    item = _para(document, "erster")
    _set_num_pr(item, num_id, 0)
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert archive.chapters[0].body == "7. erster"


def test_reader_keeps_a_zero_start_like_the_epub_reader() -> None:
    document = Document()
    _heading(document, "Kapitel", 1)
    item = _para(document, "null")
    _set_num_pr(item, _numbering_with_start(document, 0), 0)
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    assert warnings == []
    assert archive.chapters[0].body == "0. null"


def test_reader_clamps_a_foreign_list_depth() -> None:
    """An ilvl past the levels Word defines is foreign structure: clamped
    to the deepest level, the words stay, the walk stays finite."""
    document = Document()
    _heading(document, "Kapitel", 1)
    deep = _para(document, "tief gestaffelt")
    _set_num_pr(deep, 99, 999)
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert "tief gestaffelt" in archive.chapters[0].body


def test_reader_bounds_content_control_nesting() -> None:
    """Wrapper nesting past the walk's bound still counts every level it
    sees, stops descending, and never walks into recursion."""
    document = Document()
    _heading(document, "Kapitel", 1)
    paragraph = _para(document, "Eingeschachtelt.")
    # The wrap is package surgery on python-docx's own XML - this file's
    # convention; the body element is cast here, its members stay Any.
    body: Any = document.element.body  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    index: Any = body.index(paragraph._p)  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    element = paragraph._p
    for _ in range(40):
        sdt: Any = cast("Any", OxmlElement)("w:sdt")
        sdt.append(cast("Any", OxmlElement)("w:sdtPr"))
        content: Any = cast("Any", OxmlElement)("w:sdtContent")
        content.append(element)
        sdt.append(content)
        element = sdt
    body.insert(index, element)  # pyright: ignore[reportUnknownMemberType]
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    counted = sum(w.count for w in warnings if w.code == "unknown-element")
    assert counted == 33  # every wrapper the bound lets the walk see
    assert "Eingeschachtelt." not in archive.chapters[0].body


def test_reader_carries_a_usable_core_language_and_omits_the_rest() -> None:
    """The core properties' language rides when the hub's own tag grammar
    accepts it - as stored, never folded - and is omitted when it does not
    or is not there (never invented, never mangled)."""
    document = Document()
    document.core_properties.language = "de-DE"
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    assert archive.language == "de-DE"
    for unusable in ("", "1031", "Deutsch"):
        document.core_properties.language = unusable
        archive, _ = read_docx(_save(document), source_name="probe.docx")
        assert archive.language is None
    missing, _ = read_docx(_docx("Solo"), source_name="probe.docx")
    assert missing.language is None


# -- the container boundary: expected read failures answer the named
#    refusal, the bounds hold on ordinary malformed files --


def test_prescan_counts_directory_entries_toward_the_bound() -> None:
    """Entries are entries: a container padded past the bound with
    directory entries refuses in the pre-scan, before any converter walks
    what remains."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("word/", b"")
        bundle.writestr("word/media/", b"")
        for index in range(MAX_CONTAINER_ENTRIES - 1):
            bundle.writestr(f"word/media/f{index}.bin", b"x")
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(buffer.getvalue())
    assert refused.value.code == ErrorCode.CONTAINER_OVERSIZED


def test_read_refuses_a_damaged_entry_stream_by_name() -> None:
    """A deflate stream that lies until read: the scan passes the central
    directory, the read refuses the entry by its own name - the file's
    fault, never a raw traceback."""
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(_save(Document()))) as source,
        zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for info in source.infolist():
            target.writestr(info, source.read(info))
    data = bytearray(buffer.getvalue())
    name_at = data.find(b"word/document.xml")
    local = data.rfind(b"PK\x03\x04", 0, name_at)
    name_length = struct.unpack_from("<H", data, local + 26)[0]
    extra_length = struct.unpack_from("<H", data, local + 28)[0]
    data[local + 30 + name_length + extra_length] = 0x07
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(bytes(data))
    assert refused.value.code == ErrorCode.CONTAINER_INVALID
    assert "document.xml" in refused.value.file


def test_prescan_refuses_an_entity_part_declared_in_utf16() -> None:
    """The entity gate reads the encoding the XML declaration names: the
    same internal-DTD shape in UTF-16 refuses like its UTF-8 twin."""
    dtd = (
        "<?xml version='1.0' encoding='UTF-16'?>"
        "<!DOCTYPE document [<!ENTITY a 'aaaa'>]>"
        " <w:document/>"
    ).encode("utf-16")
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(_docx_zip({"word/settings.xml": dtd}))
    assert refused.value.code == ErrorCode.ENTITY_UNSAFE
    assert "settings.xml" in refused.value.file


def test_reader_reads_a_utf16_document_part() -> None:
    """And the gate stays honest the other way: a genuine part that
    declares UTF-16 parses - no refusal, the prose lands."""
    document = Document()
    _heading(document, "Kapitel", 1)
    _para(document, "Prosa.")
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(_save(document))) as source,
        zipfile.ZipFile(buffer, "w") as target,
    ):
        for info in source.infolist():
            payload = source.read(info)
            if info.filename == "word/document.xml":
                body_xml = payload.decode("utf-8").split("?>", 1)[1]
                payload = (
                    "<?xml version='1.0' encoding='UTF-16' standalone='yes'?>" + body_xml
                ).encode("utf-16")
            target.writestr(info, payload)
    archive, warnings = read_docx(buffer.getvalue(), source_name="probe.docx")
    assert warnings == []
    assert len(archive.chapters) == 1


def test_reader_access_failure_of_a_real_package_refuses_by_name() -> None:
    """A package whose relationships name a part it does not carry: the
    access failure is the file's fault and answers the named refusal at
    the real boundary - a genuine python-docx document, one part removed."""
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(_save(Document()))) as source,
        zipfile.ZipFile(buffer, "w") as target,
    ):
        for info in source.infolist():
            if info.filename != "word/styles.xml":
                target.writestr(info, source.read(info))
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(buffer.getvalue())
    assert refused.value.code == ErrorCode.CONTAINER_INVALID


# -- fix round 2: the block walk's last silent corners, the damaged binary
#    part, numId 0, and the counted-once math wrapper --


def test_reader_names_a_block_custom_xml_wrapper_and_lands_its_text() -> None:
    """A custom-XML wrapper around whole BLOCKS is another shape the
    python-docx surface skips: counted once, the words inside land - never
    a body that silently loses the paragraph."""
    document = Document()
    _heading(document, "Kapitel", 1)
    paragraph = _para(document, "Im Custom-XML-Wrapper.")
    body: Any = document.element.body  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    index: Any = body.index(paragraph._p)  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    wrapper: Any = cast("Any", OxmlElement)("w:customXml")
    wrapper.set(qn("w:uri"), "urn:probe")
    wrapper.append(paragraph._p)
    body.insert(index, wrapper)  # pyright: ignore[reportUnknownMemberType]
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    counted = {(w.code, w.source): w.count for w in warnings}
    assert counted == {("unknown-element", "word/document.xml"): 1}
    assert "Im Custom-XML-Wrapper." in archive.chapters[0].body


def test_reader_names_an_alt_chunk() -> None:
    """An altChunk names external merged content the reader does not adopt:
    the chunk counts - nothing vanishes uncounted."""
    document = Document()
    _heading(document, "Kapitel", 1)
    _para(document, "Echte Prosa.")
    chunk: Any = cast("Any", OxmlElement)("w:altChunk")
    chunk.set(qn("r:id"), "rId99")
    document.element.body.append(chunk)  # pyright: ignore[reportUnknownMemberType]
    _, warnings = read_docx(_save(document), source_name="probe.docx")
    counted = {(w.code, w.source): w.count for w in warnings}
    assert counted == {("unknown-element", "word/document.xml"): 1}


def test_read_refuses_a_damaged_binary_part_by_name() -> None:
    """A corrupted image part: python-docx unpacks every related part's blob
    at open, so one flipped payload byte is the FILE's fault - the named
    container refusal with the part in the reason, never a raw traceback."""
    data = bytearray(LOSSY.read_bytes())
    name_at = data.find(b"word/media/image1.png")
    local = data.rfind(b"PK\x03\x04", 0, name_at)
    name_length = struct.unpack_from("<H", data, local + 26)[0]
    extra_length = struct.unpack_from("<H", data, local + 28)[0]
    data[local + 30 + name_length + extra_length] ^= 0xFF
    with pytest.raises(ContainerRefusedError) as refused:
        read_docx(bytes(data))
    assert refused.value.code == ErrorCode.CONTAINER_INVALID


def test_reader_num_id_zero_is_no_numbering() -> None:
    """numId 0 is Word's own "numbering removed": the paragraph keeps its
    words and loses the list - not a drawn number nothing renders."""
    document = Document()
    _heading(document, "Kapitel", 1)
    removed = _para(document, "Fortsetzung ohne Nummer", style="List Number")
    _set_num_pr(removed, 0, 0)
    archive, _ = read_docx(_save(document), source_name="probe.docx")
    body = archive.chapters[0].body
    assert "Fortsetzung ohne Nummer" in body
    assert "1. Fortsetzung" not in body


def test_reader_counts_a_math_content_control_once() -> None:
    """An inline content control wrapping a formula counts the WRAPPERS once
    each - the formula's runs and properties are its one loss, never three
    rows for one construct, and the formula's words still land."""
    document = Document()
    _heading(document, "Kapitel", 1)
    paragraph = document.add_paragraph()
    paragraph.add_run("Vor der Formel ")
    sdt: Any = cast("Any", OxmlElement)("w:sdt")
    sdt.append(cast("Any", OxmlElement)("w:sdtPr"))
    content: Any = cast("Any", OxmlElement)("w:sdtContent")
    omath: Any = cast("Any", OxmlElement)("m:oMath")
    math_run: Any = cast("Any", OxmlElement)("m:r")
    math_t: Any = cast("Any", OxmlElement)("m:t")
    math_t.text = "a+b"
    math_run.append(math_t)
    omath.append(math_run)
    content.append(omath)
    sdt.append(content)
    paragraph._p.append(sdt)  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType]  # the XML write is this file's own
    archive, warnings = read_docx(_save(document), source_name="probe.docx")
    counted = {(w.code, w.source): w.count for w in warnings}
    assert counted == {("unknown-element", "word/document.xml"): 2}
    assert "a+b" in archive.chapters[0].body
