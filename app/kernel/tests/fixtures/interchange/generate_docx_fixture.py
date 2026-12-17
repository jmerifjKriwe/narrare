"""Generate the golden DOCX fixture for the interchange writer tests.

Run: uv run python app/kernel/tests/fixtures/interchange/generate_docx_fixture.py
Regenerates golden.docx beside this script - structure is golden, bytes are
not (DOCX writers stamp times).

What the golden is for: the writer's oracle. It carries the same content as
the tests' `_archive()` - same novel title/author, chapters, scene titles
and prose - hand-rendered with python-docx directly, never through
write_docx, so the test can compare the writer's full shape list (style and
text of every paragraph, in order) against an independent artefact; a
writer regression the per-element tests miss shows up as a shape
difference. The same file is later Task 2's round-trip input: the DOCX
reader opens it the way the import reading opens an upload.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from docx import Document
from docx.oxml import OxmlElement  # pyright: ignore[reportUnknownVariableType]  # partial types; cast to Any at use
from docx.oxml.ns import qn


def build() -> Path:
    document = Document()
    document.core_properties.title = "Der Nebel"
    document.core_properties.author = "A. Autor"
    # Chapter one, scene "Anfang": the prose subset hand-rendered, the
    # writer's own mapping spelled out by hand.
    document.add_heading("Kapitel eins", level=1)
    document.add_heading("Anfang", level=2)
    paragraph = document.add_paragraph("Hallo ")
    emphasis = paragraph.add_run("kursiv")
    emphasis.italic = True
    paragraph.add_run(" und ")
    strong = paragraph.add_run("fett")
    strong.bold = True
    paragraph.add_run(" und Zeile zwei.")
    document.add_paragraph("eins", style="List Bullet")
    document.add_paragraph("zwei", style="List Bullet")
    document.add_paragraph("erstens", style="List Number")
    document.add_paragraph("zweitens", style="List Number")
    divider = document.add_paragraph()
    properties: Any = divider._p.get_or_add_pPr()  # pyright: ignore[reportPrivateUsage]
    borders: Any = cast("Any", OxmlElement)("w:pBdr")
    bottom: Any = cast("Any", OxmlElement)("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "auto")
    borders.append(bottom)
    properties.append(borders)
    document.add_paragraph("Nach dem Umbruch.")
    # Chapter two: the lone untitled scene - prose without a Heading 2.
    document.add_heading("Kapitel zwei", level=1)
    document.add_paragraph("Ein unbetitelter Anfang.")
    # Chapter three: empty, its Heading 1 alone.
    document.add_heading("", level=1)
    target = Path(__file__).with_name("golden.docx")
    document.save(str(target))
    return target


if __name__ == "__main__":
    print(build())
