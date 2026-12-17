"""DOCX export writer: the hub mirrored into Word structure (design D1/D7).

Every assertion reopens the bytes with python-docx and reads styles, runs
and core properties back - parsed structure is the contract, never bytes.
The golden fixture (generate_docx_fixture.py beside it) is the same content
as _archive() hand-rendered without write_docx: the writer's full shape
list is compared against it, so a regression the per-element tests miss
still fails. The XML reads that touch python-docx privates (a break in the
run XML, a numPr value, the thematic break's border) are confined to this
file, each with its reason on the line.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml.ns import qn

from app.kernel.interchange.archive import ChapterFile, NovelArchive
from app.kernel.interchange.docx import write_docx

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
