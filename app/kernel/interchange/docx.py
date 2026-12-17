"""DOCX export: the hub tree rendered as a Word manuscript (design D1).

The mirror image of the import reading: Heading 1 is a chapter, Heading 2 a
scene, and scene prose is the scene-prose/2 subset (paragraphs, hard breaks,
emphasis/strong runs, lists, thematic breaks) mapped onto python-docx runs
and styles. Every ordered list is bound to its own fresh numbering instance
(the "List Number" style's template-wide instance would otherwise run one
count across every list in the document, so the second chapter's list would
number 3., 4., ...). Core properties carry the novel title/author from the
archive metadata; the template's own metadata (description, dates) is
cleared — nothing is invented and nothing is inherited.

Scene headings follow the round-trip rule (D7): a titled scene always gets
Heading 2, and among several scenes each one does - an untitled scene among
them is an empty Heading 2, which the import reading opens as an untitled
scene. A lone untitled scene gets no heading: its prose is the chapter
preamble-shaped content, and re-import reads it back as the same single
untitled scene. A chapter with no scenes at all carries an empty body, so
it exports as its Heading 1 alone and re-imports as one empty scene - the
named D7 exception, not a silent invention here.

Typing: python-docx ships partial types; under the repo strict pyright the
document/paragraph/run handles are annotated with its real classes and the
few partially-unknown XML helpers are cast at this import site only - the
writer surface (write_docx) stays fully typed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from io import BytesIO
from typing import TYPE_CHECKING, Any, cast

from docx import Document
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement  # pyright: ignore[reportUnknownVariableType]  # partial types; cast to Any at use
from docx.oxml.ns import qn

from app.kernel.content import canonicalize
from app.kernel.content.ast import (
    Block,
    Break,
    Emphasis,
    Heading,
    Inline,
    ListBlock,
    Paragraph,
    Strong,
    Text,
    ThematicBreak,
)
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.interchange.prose import split_scene_sections

if TYPE_CHECKING:
    from docx.document import Document as DocxDocument
    from docx.text.paragraph import Paragraph as DocxParagraph

    from app.kernel.interchange.archive import NovelArchive


def _add_runs(
    paragraph: DocxParagraph, nodes: list[Inline], *, bold: bool = False, italic: bool = False
) -> None:
    """Inline subset -> runs; nested emphasis/strong compose their flags."""
    for node in nodes:
        if isinstance(node, Text):
            parts = node.value.split("\n")
            for index, part in enumerate(parts):
                if index > 0:
                    paragraph.add_run().add_break(WD_BREAK.LINE)
                if part:
                    run = paragraph.add_run(part)
                    run.bold = bold or None
                    run.italic = italic or None
        elif isinstance(node, Break):
            paragraph.add_run().add_break(WD_BREAK.LINE)
        elif isinstance(node, Emphasis):
            _add_runs(paragraph, node.children, bold=bold, italic=True)
        elif isinstance(node, Strong):
            _add_runs(paragraph, node.children, bold=True, italic=italic)
        else:
            # Normalized scene trees carry no other inline; render any stray
            # node text rather than dropping words silently.
            children = getattr(node, "children", None)
            if children:
                _add_runs(paragraph, list(children), bold=bold, italic=italic)
            value = getattr(node, "value", None) or getattr(node, "alt", None)
            if value:
                run = paragraph.add_run(str(value))
                run.bold = bold or None
                run.italic = italic or None


def _add_thematic_break(document: DocxDocument) -> None:
    """A horizontal rule: an empty paragraph with a bottom border."""
    paragraph = document.add_paragraph()
    properties: Any = paragraph._p.get_or_add_pPr()  # pyright: ignore[reportPrivateUsage]
    borders: Any = cast("Any", OxmlElement)("w:pBdr")
    bottom: Any = cast("Any", OxmlElement)("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "auto")
    borders.append(bottom)
    properties.append(borders)


def _fresh_numbering(document: DocxDocument) -> int:
    """One fresh numbering instance for one ordered list: a new numId bound
    to the "List Number" style's abstract definition, so the list restarts
    its count instead of continuing the style's template-wide instance."""
    numbering: Any = cast("Any", document.part.numbering_part).element
    style: Any = document.styles["List Number"]
    style_num_id = int(style._element.pPr.numPr.numId.val)  # pyright: ignore[reportPrivateUsage]
    abstract_id: int | None = None
    highest = 0
    for element in numbering.findall(qn("w:num")):
        num: Any = element
        num_id = int(num.get(qn("w:numId")))
        highest = max(highest, num_id)
        if num_id == style_num_id:
            abstract_id = int(num.find(qn("w:abstractNumId")).get(qn("w:val")))
    if abstract_id is None:
        raise ValueError('the "List Number" style has no numbering instance')
    num = cast("Any", OxmlElement)("w:num")
    num.set(qn("w:numId"), str(highest + 1))
    reference = cast("Any", OxmlElement)("w:abstractNumId")
    reference.set(qn("w:val"), str(abstract_id))
    num.append(reference)
    numbering.append(num)
    return highest + 1


def _apply_num_pr(paragraph: DocxParagraph, num_id: int) -> None:
    """Bind one paragraph to level 0 of the numbering instance `num_id`."""
    properties: Any = paragraph._p.get_or_add_pPr()  # pyright: ignore[reportPrivateUsage]
    numbering_properties: Any = cast("Any", OxmlElement)("w:numPr")
    level: Any = cast("Any", OxmlElement)("w:ilvl")
    level.set(qn("w:val"), "0")
    reference: Any = cast("Any", OxmlElement)("w:numId")
    reference.set(qn("w:val"), str(num_id))
    numbering_properties.append(level)
    numbering_properties.append(reference)
    properties.append(numbering_properties)


def _add_block(document: DocxDocument, block: Block) -> None:
    if isinstance(block, Paragraph):
        paragraph = document.add_paragraph()
        _add_runs(paragraph, block.children)
    elif isinstance(block, Heading):
        # Normalized scene prose has no headings (they became paragraphs);
        # a stray one renders as its text, never as a chapter/scene heading.
        paragraph = document.add_paragraph()
        _add_runs(paragraph, block.children)
    elif isinstance(block, ThematicBreak):
        _add_thematic_break(document)
    elif isinstance(block, ListBlock):
        style = "List Number" if block.ordered else "List Bullet"
        # An ordered list carries its own numbering instance (see
        # _fresh_numbering), bound onto each of its paragraphs; a bullet
        # list has no count to restart, so it keeps the style as-is.
        numbering = _fresh_numbering(document) if block.ordered else None
        for item in block.items:
            for child in item:
                if isinstance(child, Paragraph):
                    paragraph = document.add_paragraph(style=style)
                    if numbering is not None:
                        _apply_num_pr(paragraph, numbering)
                    _add_runs(paragraph, child.children)
                else:
                    _add_block(document, child)
    else:
        # Blockquote/CodeBlock/HtmlBlock/Drop do not survive scene
        # normalization; render their text blocks if one ever arrives.
        children = getattr(block, "children", None)
        if children:
            for child in children:
                _add_block(document, child)
        value = getattr(block, "value", None)
        if value:
            document.add_paragraph(str(value))


def _add_scene_prose(document: DocxDocument, body: str) -> None:
    """One scene canonical Markdown subset as DOCX paragraphs."""
    document_tree = canonicalize(body, SCENE_PROFILE_ID).document
    for block in document_tree.children:
        _add_block(document, block)


def write_docx(archive: NovelArchive) -> bytes:
    """The hub archive as DOCX bytes (design D1, export mirror)."""
    document = Document()
    properties = document.core_properties
    properties.title = archive.title or ""
    properties.author = archive.author or ""
    # The default template's metadata (a "generated by python-docx"
    # description, 2013 dates, revision 1) is the template's, not this
    # novel's: clear it, stamp now, and let the author sign the write.
    properties.comments = ""
    now = datetime.now(UTC).replace(tzinfo=None)  # python-docx stores naive UTC
    properties.created = now
    properties.modified = now
    properties.last_modified_by = archive.author or ""
    for chapter in archive.chapters:
        document.add_heading(chapter.title, level=1)
        scenes = split_scene_sections(chapter.body)
        multi = len(scenes) > 1
        for scene_title, scene_body in scenes:
            if multi or scene_title:
                document.add_heading(scene_title, level=2)
            _add_scene_prose(document, scene_body)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()
