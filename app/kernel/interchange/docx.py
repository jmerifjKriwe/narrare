"""DOCX interchange: the hub tree rendered as, and read back from, a Word
manuscript (design D1/D2/D9) — write_docx exports, read_docx imports.

The writer's mirror image: Heading 1 is a chapter, Heading 2 a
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

import re
import zipfile
import zlib
from datetime import UTC, datetime
from io import BytesIO
from typing import TYPE_CHECKING, Any, cast

from docx import Document
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement  # pyright: ignore[reportUnknownVariableType]  # partial types; cast to Any at use
from docx.oxml.exceptions import InvalidXmlError
from docx.oxml.ns import qn
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph as DocxParagraph
from lxml import etree  # pyright: ignore[reportMissingTypeStubs, reportUnknownVariableType]  # no lxml stubs; the one except-clause class is aliased below, the container's convention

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
from app.kernel.errors import ErrorCode
from app.kernel.interchange.archive import ChapterFile, NovelArchive
from app.kernel.interchange.container import (
    ContainerRefusedError,
    parse_xml_part,
    read_xml_parts,
    scan_zip,
)
from app.kernel.interchange.prose import (
    blocks_body,
    has_breaks,
    has_words,
    heading_text,
    join_scene_sequence,
    resolve_title,
    scene_headings,
    split_scene_sections,
)
from app.kernel.interchange.report import LossLedger, LossWarning
from app.kernel.language_tag import is_language_tag

_XML_SYNTAX_ERROR = cast("Any", etree.XMLSyntaxError)  # pyright: ignore[reportUnknownMemberType]
"""lxml's parse-failure class, as Any: no stubs, one alias, the container's convention."""

_DOCUMENT_FAULTS: tuple[type[BaseException], ...] = (
    InvalidXmlError,
    _XML_SYNTAX_ERROR,
    KeyError,
    ValueError,
    AttributeError,
    NotImplementedError,
    UnicodeDecodeError,
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
)
"""The failures a malformed or foreign package raises through python-docx's
own layer and the reader's conversions: a schema violation python-docx checks
itself, broken part XML, a relationship or part the package names but does
not carry, the type layer's answer to content a manuscript never carries, a
part type the OPC layer cannot bind, a package feature python-docx has no
reader for, a part whose declared encoding no decoder honors — and the read
failures of a DAMAGED BINARY PART: python-docx unpacks every related part's
blob at open, so a corrupted image or a truncated stream surfaces as a bad
zip structure, a broken deflate stream or a truncation there. All are the
file's fault, never the server's — each answers the named refusal, on the
open and through the whole walk."""

if TYPE_CHECKING:
    from collections.abc import Iterator

    from docx.document import Document as DocxDocument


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


def _fresh_numbering(document: DocxDocument, start: int, depth: int) -> int:
    """One fresh numbering instance for one ordered list: a new numId bound
    to the "List Number" style's abstract definition, so the list restarts
    its count instead of continuing the style's template-wide instance. A
    list that does not begin at 1 carries its beginning on the instance —
    the definition's own w:lvlOverride/w:startOverride (ISO 29500's way to
    begin ONE list at its own number, the shared definition untouched)."""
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
    if start != 1:
        override = cast("Any", OxmlElement)("w:lvlOverride")
        override.set(qn("w:ilvl"), str(min(depth, _WORD_LEVELS - 1)))
        begin = cast("Any", OxmlElement)("w:startOverride")
        begin.set(qn("w:val"), str(start))
        override.append(begin)
        num.append(override)
    numbering.append(num)
    return highest + 1


def _style_num_id(document: DocxDocument, name: str) -> int | None:
    """The numbering instance the named list style binds; None when the
    style carries no numbering of its own."""
    try:
        style: Any = document.styles[name]
        reference: Any = style._element.pPr.numPr.numId  # pyright: ignore[reportPrivateUsage]
    except AttributeError, KeyError:
        return None
    return int(reference.val)


_WORD_LEVELS = 9
"""The numbering levels Word itself defines (`w:ilvl` 0-8); deeper nesting is foreign
structure and clamps to the deepest level, on the write and the read alike —
a bound, so no document can walk the reader into recursion."""


def _apply_num_pr(paragraph: DocxParagraph, num_id: int, depth: int = 0) -> None:
    """Bind one paragraph to `depth` of the numbering instance `num_id`."""
    properties: Any = paragraph._p.get_or_add_pPr()  # pyright: ignore[reportPrivateUsage]
    numbering_properties: Any = cast("Any", OxmlElement)("w:numPr")
    level: Any = cast("Any", OxmlElement)("w:ilvl")
    level.set(qn("w:val"), str(min(depth, _WORD_LEVELS - 1)))
    reference: Any = cast("Any", OxmlElement)("w:numId")
    reference.set(qn("w:val"), str(num_id))
    numbering_properties.append(level)
    numbering_properties.append(reference)
    properties.append(numbering_properties)


def _add_block(document: DocxDocument, block: Block, depth: int = 0) -> None:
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
        # _fresh_numbering), bound onto each of its paragraphs at the list's
        # own depth; a bullet list has no count to restart, so it keeps the
        # style as-is at the top level. A NESTED list (a list inside an
        # item) binds its level explicitly — the style alone would draw the
        # top level, and the depth the reader restores would be lost.
        numbering = _fresh_numbering(document, block.start, depth) if block.ordered else None
        for item in block.items:
            for child in item:
                if isinstance(child, Paragraph):
                    paragraph = document.add_paragraph(style=style)
                    if numbering is not None:
                        _apply_num_pr(paragraph, numbering, depth)
                    elif depth:
                        bullet_id = _style_num_id(document, style)
                        if bullet_id is not None:
                            _apply_num_pr(paragraph, bullet_id, depth)
                    _add_runs(paragraph, child.children)
                else:
                    _add_block(document, child, depth + 1)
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
    properties.language = archive.language or ""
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
        for (_, scene_body), (heading, explicit) in zip(
            scenes, scene_headings(scenes), strict=True
        ):
            if explicit:
                document.add_heading(heading, level=2)
            _add_scene_prose(document, scene_body)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# ---- DOCX import reader (design D1/D2/D9): the mirror of the writer ----

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def _w(tag: str) -> str:
    return f"{{{_W_NS}}}{tag}"


def _m(tag: str) -> str:
    return f"{{{_M_NS}}}{tag}"


_W_P = _w("p")
_W_TBL = _w("tbl")
_W_CUSTOM_XML = _w("customXml")
_W_ALT_CHUNK = _w("altChunk")
_W_PPR = _w("pPr")
_W_RPR = _w("rPr")
_W_R = _w("r")
_W_T = _w("t")
_W_BR = _w("br")
_W_CR = _w("cr")
_W_TAB = _w("tab")
_W_NOBREAK_HYPHEN = _w("noBreakHyphen")
_W_B = _w("b")
_W_I = _w("i")
_W_VAL = _w("val")
_W_NUMPR = _w("numPr")
_W_NUMID = _w("numId")
_W_ILVL = _w("ilvl")
_W_NUMFMT = _w("numFmt")
_W_START = _w("start")
_W_LVL_OVERRIDE = _w("lvlOverride")
_W_START_OVERRIDE = _w("startOverride")
_W_ABSTRACT_NUM = _w("abstractNum")
_W_ABSTRACT_ID = _w("abstractNumId")
_W_LVL = _w("lvl")
_W_PBDR = _w("pBdr")
_W_TYPE = _w("type")
_W_FOOTNOTE_REF = _w("footnoteReference")
_W_ENDNOTE_REF = _w("endnoteReference")
_W_INS = _w("ins")
_W_DEL = _w("del")
_W_MOVE_FROM = _w("moveFrom")
_W_MOVE_TO = _w("moveTo")
_W_DRAWING = _w("drawing")
_W_PICT = _w("pict")
_W_OBJECT = _w("object")
_W_HYPERLINK = _w("hyperlink")
_W_SDT = _w("sdt")
_W_SDT_CONTENT = _w("sdtContent")
_W_SMART_TAG = _w("smartTag")
_W_FLD_SIMPLE = _w("fldSimple")
_M_OMATH = _m("oMath")
_M_OMATH_PARA = _m("oMathPara")
_M_T = _m("t")
_M_NS_BRACED = "{" + _M_NS + "}"
_W_SDT_PR = _w("sdtPr")

_W_FLD_CHAR = _w("fldChar")
_W_INSTR_TEXT = _w("instrText")
_W_SYM = _w("sym")
_W_LAST_RENDERED = _w("lastRenderedPageBreak")
_W_SOFT_HYPHEN = _w("softHyphen")
_W_BOOKMARK_START = _w("bookmarkStart")
_W_BOOKMARK_END = _w("bookmarkEnd")
_W_PROOF_ERR = _w("proofErr")
_W_COMMENT_REF = _w("commentReference")
_W_COMMENT_RANGE_START = _w("commentRangeStart")
_W_COMMENT_RANGE_END = _w("commentRangeEnd")
_W_MOVE_RANGE = (
    _w("moveFromRangeStart"),
    _w("moveFromRangeEnd"),
    _w("moveToRangeStart"),
    _w("moveToRangeEnd"),
)

_TRACKED = (_W_INS, _W_DEL, _W_MOVE_FROM, _W_MOVE_TO)
"""Revision marks: their words are the named tracked-change loss, not prose.
A tracked move is both an insertion and a deletion at once; its words count
under the same class."""

_GRAPHICS = (_W_DRAWING, _W_PICT, _W_OBJECT)
"""Pictures, legacy VML shapes and embedded objects: the named image loss."""

_WRAPPERS = (_W_HYPERLINK, _W_SDT, _W_SMART_TAG, _W_FLD_SIMPLE)
"""Structural wrappers outside the scene subset: their text still lands, the
structure itself counts under the one aggregate class (ruling: no element
vanishes uncounted). The content control's CONTENT HOLDER (w:sdtContent) is
not one of them: it holds an already-counted control's own children, and
counts no second time — the block walk reads it the same way."""

_MAX_INLINE_NESTING = 32
"""The deepest wrapper nesting the walk descends into; a deeper stack is
foreign structure — each level still counts, the descent stops so no
document can walk the reader into recursion."""

_RUN_PASSTHROUGH = frozenset(
    {_W_RPR, _W_FLD_CHAR, _W_LAST_RENDERED, _W_SOFT_HYPHEN, _W_COMMENT_REF}
)
"""Run children that carry no content: the run's own properties, a field's
control marks, the rendered-page hint, a soft hyphen and the comment's
marker (the comment itself counts from its part). Every OTHER unhandled run
child — a field instruction, a symbol glyph, whatever a foreign writer
invents — counts under the aggregate: nothing content-bearing slips the
ledger uncounted."""

_INLINE_PASSTHROUGH = frozenset(
    {
        _W_PPR,
        _W_SDT_PR,
        _W_BOOKMARK_START,
        _W_BOOKMARK_END,
        _W_PROOF_ERR,
        _W_COMMENT_RANGE_START,
        _W_COMMENT_RANGE_END,
        _W_COMMENT_REF,
        _W_FLD_CHAR,
        _W_LAST_RENDERED,
        _W_SOFT_HYPHEN,
        *_W_MOVE_RANGE,
    }
)
"""Paragraph children that carry no content: properties, bookmarks, proofing
marks, comment markers, field controls, page hints, hyphen hints and the
tracked moves' range markers. Every OTHER unhandled element counts — the
ledger has no silent fallthrough."""

_MATH = (_M_OMATH, _M_OMATH_PARA)
"""Office math: outside the subset; its words land as text, the formula is
the aggregate loss."""

_DOCUMENT_PART = "word/document.xml"
"""The source every body-level loss names."""

_FOOTNOTE_PARTS = ("word/footnotes.xml", "word/endnotes.xml")
_COMMENT_PARTS = ("word/comments.xml",)

_CHAPTER_STYLE = "Heading 1"
_SCENE_STYLE = "Heading 2"
_QUOTE_STYLES = frozenset({"Quote", "Intense Quote"})


_TEMPLATE_AUTHOR = "python-docx"
"""The default template's author stamp: the same residue the writer clears on
export (nothing is inherited), so an import does not store a tool's name as a
human author either."""


def _clean_author(value: str | None) -> str | None:
    """The document's author, present or absent — the template stamp absent."""
    author = (value or "").strip()
    if not author or author == _TEMPLATE_AUTHOR:
        return None
    return author


def _open_document(data: bytes) -> DocxDocument:
    """python-docx's own reading; a package it cannot honor refuses by name.

    The caught classes are _DOCUMENT_FAULTS: every failure a malformed or
    foreign package raises through python-docx's own layer is the file's
    fault, never the server's, and answers the named refusal here.
    """
    try:
        return Document(BytesIO(data))
    except _DOCUMENT_FAULTS as error:
        raise ContainerRefusedError(
            ErrorCode.CONTAINER_INVALID,
            _DOCUMENT_PART,
            f"the document part is unreadable: {error}",
        ) from None


def _run_flags(run: Any, bold: bool, italic: bool) -> tuple[bool, bool]:
    """The run's own emphasis flags, composed onto the enclosing ones."""
    properties = run.find(_W_RPR)
    if properties is None:
        return bold, italic
    return _flag(properties, _W_B, bold), _flag(properties, _W_I, italic)


def _flag(properties: Any, tag: str, inherited: bool) -> bool:
    marker = properties.find(tag)
    if marker is None:
        return inherited
    value = marker.get(_W_VAL)
    if value is None:
        return True
    return value not in ("false", "0", "none")


def _run_nodes(
    run: Any, bold: bool, italic: bool, losses: LossLedger, source: str = _DOCUMENT_PART
) -> list[Inline]:
    """One run's content as inline nodes; emphasis wraps what has words."""
    inner: list[Inline] = []
    for child in run:
        tag = child.tag
        if tag == _W_T:
            inner.append(Text(child.text or ""))
        elif tag in (_W_BR, _W_CR):
            inner.append(Break())
        elif tag == _W_TAB:
            inner.append(Text(" "))
        elif tag == _W_NOBREAK_HYPHEN:
            inner.append(Text("-"))
        elif tag in _GRAPHICS:
            losses.add("image", source)
        elif tag in (_W_FOOTNOTE_REF, _W_ENDNOTE_REF):
            pass  # the marker vanishes with the note it names; the note counts
        elif tag not in _RUN_PASSTHROUGH:
            # A field instruction, a symbol glyph, an element a foreign
            # writer invented: nothing the scene subset can carry, and no
            # silent fallthrough — the aggregate names it.
            losses.add("unknown-element", source)
    if not (bold or italic):
        return inner
    # Emphasis wraps word spans only: a break never rides inside a mark (the
    # content pipeline trims a mark's edge breaks, and the line break is prose).
    nodes: list[Inline] = []
    span: list[Inline] = []
    for node in inner:
        if isinstance(node, Break):
            if span:
                nodes.extend(_wrap(span, bold, italic))
                span = []
            nodes.append(node)
        else:
            span.append(node)
    if span:
        nodes.extend(_wrap(span, bold, italic))
    return nodes


def _wrap(span: list[Inline], bold: bool, italic: bool) -> list[Inline]:
    if bold and italic:
        return [Strong([Emphasis(span)])]
    if bold:
        return [Strong(span)]
    return [Emphasis(span)]


def _inline_nodes(
    element: Any,
    bold: bool,
    italic: bool,
    losses: LossLedger,
    source: str = _DOCUMENT_PART,
    depth: int = 0,
    math: bool = False,
) -> list[Inline]:
    """An element subtree in document order as inline nodes.

    Text lands wherever it is text: runs nested in hyperlinks, content
    controls, smart tags or field results are walked, and math text reads as
    plain words — each wrapper counting once under the aggregate class. The
    tracked-change and graphics subtrees are the named losses; their words do
    not pretend to be prose. Bookmarks, proofing marks and property elements
    carry no text and pass through; every other unhandled element counts —
    the ledger has no silent fallthrough. Below a counted math wrapper the
    formula's own structure (fractions, runs, their properties) is walked for
    its words and never re-counted: the wrapper is the one loss.
    """
    nodes: list[Inline] = []
    for child in element:
        tag = child.tag
        if tag == _W_R:
            run_bold, run_italic = _run_flags(child, bold, italic)
            nodes.extend(_run_nodes(child, run_bold, run_italic, losses, source))
        elif tag in _TRACKED:
            losses.add("tracked-change", source)
        elif tag in _GRAPHICS:
            losses.add("image", source)
        elif tag in _MATH:
            losses.add("unknown-element", source)
            if depth < _MAX_INLINE_NESTING:
                nodes.extend(
                    _inline_nodes(child, bold, italic, losses, source, depth + 1, math=True)
                )
        elif tag in _WRAPPERS:
            losses.add("unknown-element", source)
            if depth < _MAX_INLINE_NESTING:
                nodes.extend(_inline_nodes(child, bold, italic, losses, source, depth + 1))
        elif tag == _W_SDT_CONTENT:
            # The content holder of an already-counted control: its children
            # are the control's own — walked, never a second count.
            if depth < _MAX_INLINE_NESTING:
                nodes.extend(
                    _inline_nodes(child, bold, italic, losses, source, depth + 1, math=math)
                )
        elif tag in (_W_T, _M_T):
            nodes.append(Text(child.text or ""))
        elif tag in (_W_BR, _W_CR):
            nodes.append(Break())
        elif tag == _W_TAB:
            nodes.append(Text(" "))
        elif tag == _W_NOBREAK_HYPHEN:
            nodes.append(Text("-"))
        elif math and tag.startswith(_M_NS_BRACED):
            # The formula's inner structure below its counted wrapper (after
            # the text leaves above, which it must never shadow): walk for
            # the words, count nothing — the wrapper is the one loss.
            if depth < _MAX_INLINE_NESTING:
                nodes.extend(
                    _inline_nodes(child, bold, italic, losses, source, depth + 1, math=True)
                )
        elif tag not in _INLINE_PASSTHROUGH:
            losses.add("unknown-element", source)
    return nodes


def _is_thematic_break(paragraph: Any, nodes: list[Inline]) -> bool:
    """The writer's own shape: an empty paragraph with a paragraph border."""
    if has_words(nodes) or has_breaks(nodes):
        return False
    properties = paragraph._p.find(_W_PPR)  # pyright: ignore[reportPrivateUsage]
    if properties is None:
        return False
    return properties.find(_W_PBDR) is not None


def _style_name(paragraph: Any) -> str:
    try:
        style = paragraph.style
    except KeyError:
        # A style id the package never defines: prose, not structure.
        return ""
    return style.name if style is not None else ""


def _style_num_prs(paragraph: Any) -> list[Any]:
    """The style's w:numPr blocks, nearest w:basedOn first, cycle-bounded."""
    try:
        style: Any = paragraph.style
    except KeyError:
        return []
    found: list[Any] = []
    seen: set[str] = set()
    while style is not None and len(seen) < _MAX_INLINE_NESTING:
        key = str(getattr(style, "style_id", None) or id(style))
        if key in seen:
            break
        seen.add(key)
        element = getattr(style, "_element", None)
        if element is not None:
            properties = element.find(_W_PPR)
            numbering = properties.find(_W_NUMPR) if properties is not None else None
            if numbering is not None:
                found.append(numbering)
        try:
            style = style.base_style
        except KeyError, AttributeError:
            break
    return found


def _numbering_level(numbering: Any) -> int | None:
    """One numPr's clamped w:ilvl, or None when it carries none."""
    level = numbering.find(_W_ILVL)
    if level is None:
        return None
    try:
        parsed = int(level.get(_W_VAL) or 0)
    except ValueError:
        return 0
    return min(max(parsed, 0), _WORD_LEVELS - 1)


def _style_num_id_for(paragraph: Any) -> int | None:
    """The numbering instance the paragraph's style chain binds, or None."""
    for numbering in _style_num_prs(paragraph):
        reference = numbering.find(_W_NUMID)
        if reference is None:
            continue
        try:
            return int(reference.get(_W_VAL) or "") or None
        except ValueError:
            return None
    return None


def _list_depth(paragraph: Any) -> int:
    """The numbering level, clamped to Word's levels; a direct ilvl wins,
    else the style's own (through w:basedOn)."""
    properties = paragraph._p.find(_W_PPR)  # pyright: ignore[reportPrivateUsage]
    numbering = properties.find(_W_NUMPR) if properties is not None else None
    if numbering is not None:
        level = _numbering_level(numbering)
        if level is not None:
            return level
    for style_numbering in _style_num_prs(paragraph):
        level = _numbering_level(style_numbering)
        if level is not None:
            return level
    return 0


def _num_id(paragraph: Any) -> int | None:
    """The numbering instance a paragraph binds directly or through its
    style; numId 0 is Word's "numbering removed" marker and reads as absent."""
    properties = paragraph._p.find(_W_PPR)  # pyright: ignore[reportPrivateUsage]
    numbering = properties.find(_W_NUMPR) if properties is not None else None
    if numbering is not None:
        reference = numbering.find(_W_NUMID)
        if reference is not None:
            try:
                return int(reference.get(_W_VAL) or "") or None
            except ValueError:
                return None
    return _style_num_id_for(paragraph)


def _numbering_removed(paragraph: Any) -> bool:
    """True when the paragraph's numPr binds numId 0: the direct answer
    overrides the style, so even a template list style with the numbering
    switched off reads as the plain paragraph it is."""
    properties = paragraph._p.find(_W_PPR)  # pyright: ignore[reportPrivateUsage]
    if properties is None:
        return False
    numbering = properties.find(_W_NUMPR)
    if numbering is None:
        return False
    reference = numbering.find(_W_NUMID)
    return reference is not None and (reference.get(_W_VAL) or "") == "0"


_ORDERED_FORMATS = frozenset(
    {"decimal", "lowerLetter", "upperLetter", "lowerRoman", "upperRoman", "ordinal", "chicago"}
)
"""The numFmt values a Word numbering draws as a count; everything else a
definition can name (a bullet above all) draws no number."""


def _level_format(level: Any) -> str | None:
    """One w:lvl's numFmt value, or None when the level names no format."""
    fmt = level.find(_W_NUMFMT)
    if fmt is None:
        return None
    return fmt.get(_W_VAL) or ""


def _level_start(level: Any) -> int | None:
    """One w:lvl's w:start, or None when it carries none or an unreadable one."""
    begin = level.find(_W_START)
    if begin is None:
        return None
    try:
        return int(begin.get(_W_VAL) or "")
    except ValueError:
        return None


def _numbering_formats(
    document: Any,
) -> tuple[dict[int, dict[int, str]], dict[int, dict[int, int]]]:
    """numId to ilvl to numFmt, and numId to ilvl to start, read from the
    numbering part's own XML.

    A foreign template numbers paragraphs directly; the definition's format,
    not the style, tells bullet from number. w:lvlOverride applies to its
    instance: a full w:lvl overrides the level's format and start where it
    names them, and w:startOverride wins for the start. A missing or
    unreadable part answers empty, and lookups fall to the defaults
    (ordered, counted from 1).
    """
    try:
        numbering = document.part.numbering_part.element
    except KeyError, AttributeError, NotImplementedError, ValueError:
        return {}, {}
    abstracts: dict[str, dict[int, str]] = {}
    abstract_starts: dict[str, dict[int, int]] = {}
    for abstract in numbering.findall(_W_ABSTRACT_NUM):
        levels: dict[int, str] = {}
        level_starts: dict[int, int] = {}
        for level in abstract.findall(_W_LVL):
            try:
                index = int(level.get(_W_ILVL) or 0)
            except ValueError:
                continue
            fmt = _level_format(level)
            if fmt is not None:
                levels[index] = fmt
            begin = _level_start(level)
            if begin is not None:
                level_starts[index] = begin
        abstracts[abstract.get(_W_ABSTRACT_ID) or ""] = levels
        abstract_starts[abstract.get(_W_ABSTRACT_ID) or ""] = level_starts
    formats: dict[int, dict[int, str]] = {}
    starts: dict[int, dict[int, int]] = {}
    for num in numbering.findall(qn("w:num")):
        try:
            num_id = int(num.get(qn("w:numId")) or "")
        except ValueError:
            continue
        reference = num.find(_W_ABSTRACT_ID)
        if reference is None:
            continue
        key = reference.get(_W_VAL) or ""
        formats[num_id] = dict(abstracts.get(key, {}))
        starts[num_id] = dict(abstract_starts.get(key, {}))
        for override in num.findall(_W_LVL_OVERRIDE):
            try:
                index = int(override.get(_W_ILVL) or 0)
            except ValueError:
                continue
            level = override.find(_W_LVL)
            if level is not None:
                fmt = _level_format(level)
                if fmt is not None:
                    formats[num_id][index] = fmt
                begin = _level_start(level)
                if begin is not None:
                    starts[num_id][index] = begin
            override_begin = override.find(_W_START_OVERRIDE)
            if override_begin is None:
                continue
            try:
                starts[num_id][index] = int(override_begin.get(_W_VAL) or "")
            except ValueError:
                continue
    return formats, starts


def _list_start(starts: dict[int, dict[int, int]], paragraph: Any) -> int:
    """The numbering instance's own beginning — the start override or the
    definition's w:start, at the paragraph's level. A negative start clamps
    to 0, the floor the ePub reader also uses; 0 is kept."""
    num_id = _num_id(paragraph)
    if num_id is None:
        return 1
    return max(starts.get(num_id, {}).get(_list_depth(paragraph), 1), 0)


def _numbering_ordered(formats: dict[int, dict[int, str]], paragraph: Any) -> bool:
    """Bullet or number: the definition's format decides (a format missing
    at a depth falls back to the nearest defined one), else the style's
    convention: a List Bullet style unordered, anything else ordered."""
    num_id = _num_id(paragraph)
    if num_id is not None:
        levels = formats.get(num_id, {})
        depth = _list_depth(paragraph)
        fmt = levels.get(depth)
        if fmt is None and levels:
            nearest = min(levels, key=lambda level: (abs(level - depth), level))
            fmt = levels[nearest]
        if fmt is not None:
            return fmt in _ORDERED_FORMATS
    return _style_name(paragraph) != "List Bullet"


def _list_key(paragraph: Any, style: str) -> str:
    """The list paragraph's effective numbering instance (direct or through
    its style), else its style name. Different instances are distinct lists,
    so a count restarts where the document restarts it."""
    num_id = _num_id(paragraph)
    return f"num:{num_id}" if num_id is not None else f"style:{style}"


class _ListNest:
    """One run of list paragraphs, nested by their numbering depth.

    Deeper items become a nested list inside the previous item's blocks; a
    marker switch at the same depth (bullets meeting numbers) starts a
    sibling list, so the numbering survives — and so does a numbering
    INSTANCE change: two adjacent runs on different instances are distinct
    lists, each restarting its own count.
    """

    def __init__(self) -> None:
        self.roots: list[Block] = []
        # (depth, key, list, container) — the container is where the list
        # itself lives: the roots, or the parent item's blocks when nested.
        self._stack: list[tuple[int, str, ListBlock, list[Block]]] = []

    def add(self, depth: int, ordered: bool, key: str, start: int, block: Block) -> None:
        while self._stack and self._stack[-1][0] > depth:
            self._stack.pop()
        if self._stack and self._stack[-1][0] == depth:
            _, top_key, top_list, container = self._stack[-1]
            if top_list.ordered == ordered and top_key == key:
                top_list.items.append([block])
                return
            fresh = ListBlock(ordered=ordered, start=start, items=[[block]])
            container.append(fresh)
            self._stack.append((depth, key, fresh, container))
            return
        fresh = ListBlock(ordered=ordered, start=start, items=[[block]])
        container = self._stack[-1][2].items[-1] if self._stack else self.roots
        container.append(fresh)
        self._stack.append((depth, key, fresh, container))


class _Section:
    """One scene under construction: its title and its blocks.

    ``explicit`` marks a scene a Heading 2 OPENED - the writer emits an
    empty Heading 2 for an untitled scene among company, and an empty body
    does not unmake the scene the heading names. The chapter's own fresh
    scene after the Heading 1 is not explicit: empty, it is the D7
    empty-chapter shape, whose body stays empty and whose re-import is one
    empty scene.
    """

    def __init__(self, title: str, *, explicit: bool = False) -> None:
        self.title = title
        self.explicit = explicit
        self.blocks: list[Block] = []
        self._list: _ListNest | None = None

    def open_list_item(self, depth: int, ordered: bool, key: str, start: int, block: Block) -> None:
        if self._list is None:
            self._list = _ListNest()
        self._list.add(depth, ordered, key, start, block)

    def add_block(self, block: Block) -> None:
        self.close_list()
        self.blocks.append(block)

    def close_list(self) -> None:
        if self._list is not None:
            self.blocks.extend(self._list.roots)
            self._list = None


class _ChapterBuild:
    """One chapter under construction: its title and scene sections.

    ``is_preamble`` marks the candidate first chapter that content before
    the first Heading 1 built: the chapter's Heading 1 adopts it with the
    heading's title; a document that never carries a Heading 1 keeps it
    under the D9 title.
    """

    def __init__(self, title: str, *, is_preamble: bool) -> None:
        self.title = title
        self.is_preamble = is_preamble
        self.sections: list[_Section] = []

    def section(self) -> _Section:
        if not self.sections:
            self.sections.append(_Section(""))
        return self.sections[-1]

    def open_section(self, title: str, *, explicit: bool = True) -> None:
        current = self.section()
        current.close_list()
        self.sections.append(_Section(title, explicit=explicit))

    def body(self) -> str:
        for section in self.sections:
            section.close_list()
        sections = [
            (section.title, blocks_body(section.blocks))
            for section in self.sections
            if section.blocks or section.title or section.explicit
        ]
        return join_scene_sequence(sections)


def _paragraph_block(paragraph: Any, losses: LossLedger) -> Block | None:
    """One body paragraph as a block, or None when it carries nothing.

    The writer's thematic break — an empty paragraph with a paragraph
    border — is read back as the subset's own break; anything else without
    words or breaks is layout spacing and carries no prose.
    """
    nodes = _inline_nodes(paragraph._p, False, False, losses)  # pyright: ignore[reportPrivateUsage]
    if _is_thematic_break(paragraph, nodes):
        return ThematicBreak()
    if not has_words(nodes) and not has_breaks(nodes):
        return None
    return Paragraph(children=nodes)


def _count_notes(
    parts: dict[str, bytes], names: tuple[str, ...], code: str, losses: LossLedger
) -> None:
    """Footnote/endnote/comment instances, counted from their raw package parts.

    python-docx has no footnote or comment API, so the inventory reads the
    parts by name and counts the real entries: a ``type`` attribute marks the
    separator scaffolding every Word file carries, not a note.
    """
    for name in names:
        data = parts.get(name)
        if data is None:
            continue
        root = parse_xml_part(data, name)
        entry = _w(name.removesuffix(".xml").rsplit("/", 1)[-1].rstrip("s"))
        count = 0
        for child in root:
            if child.tag == entry and child.get(_W_TYPE) is None:
                count += 1
        if count:
            losses.add(code, name, count)


_FURNITURE_PARTS = re.compile(r"^word/(?:header|footer)[0-9]*\.xml$")
"""The page-furniture parts: a header or footer repeats per page, so its
words are not manuscript prose and do not land in the hub — but a part that
carries content still counts, so nothing the package holds vanishes
uncounted."""


def _count_furniture(parts: dict[str, bytes], losses: LossLedger) -> None:
    """Content-bearing header/footer parts, inventoried.

    Words in the page furniture are the aggregate loss (the part as the
    source); the walk itself names pictures and revision marks the furniture
    carries, under their own classes with the part as the source. A part
    whose only content is the scaffolding every Word file carries counts
    nothing, and a part the reader cannot parse refuses by name like any
    other part.
    """
    for name in sorted(parts):
        if _FURNITURE_PARTS.match(name) is None:
            continue
        root = parse_xml_part(parts[name], name)
        words = 0
        for paragraph in root.iter(_W_P):
            nodes = _inline_nodes(paragraph, False, False, losses, name)
            if has_words(nodes):
                words += 1
        if words:
            losses.add("unknown-element", name, words)


def _iter_blocks(document: Any, scope: Any, losses: LossLedger, depth: int = 0) -> Iterator[Any]:
    """The body's block items in document order: the paragraphs and tables
    python-docx's own surface yields, plus the wrappers that hold whole
    BLOCKS — that surface skips them, and a skipped wrapper would make every
    paragraph inside it vanish uncounted. A content control or a custom-XML
    wrapper counts once under the aggregate and its children read like the
    body's own, bounded like the inline walk; an altChunk names external
    merged content the reader does not adopt — it counts, nothing vanishes
    uncounted. Everything else at body level (section properties, revision
    markers) carries no manuscript block."""
    for child in scope:
        tag = child.tag
        if tag == _W_P:
            yield DocxParagraph(child, document)
        elif tag == _W_TBL:
            yield DocxTable(child, document)
        elif tag == _W_SDT:
            losses.add("unknown-element", _DOCUMENT_PART)
            if depth < _MAX_INLINE_NESTING:
                content = child.find(_W_SDT_CONTENT)
                if content is not None:
                    yield from _iter_blocks(document, content, losses, depth + 1)
        elif tag == _W_CUSTOM_XML:
            losses.add("unknown-element", _DOCUMENT_PART)
            if depth < _MAX_INLINE_NESTING:
                yield from _iter_blocks(document, child, losses, depth + 1)
        elif tag == _W_ALT_CHUNK:
            losses.add("unknown-element", _DOCUMENT_PART)


def _walk_body(
    document: Any,
    losses: LossLedger,
    fallback_title: str,
    formats: dict[int, dict[int, str]],
    starts: dict[int, dict[int, int]],
) -> list[ChapterFile]:
    """The document body as chapters and scenes (design D1a).

    Heading 1 opens a chapter, Heading 2 a titled scene, an empty Heading 2 an
    untitled one among titled company; prose before the first Heading 1 and
    Heading 2s without any become the first chapter's scenes; a document with
    no Heading 1 at all is one chapter under the D9 title. Heading 3 and
    deeper keep their words as a paragraph. Tables are the named table loss.
    """
    chapters: list[_ChapterBuild] = []
    current: _ChapterBuild | None = None

    def target() -> _ChapterBuild:
        nonlocal current
        if current is None:
            current = _ChapterBuild("", is_preamble=True)
            chapters.append(current)
        return current

    for item in _iter_blocks(document, document.element.body, losses):
        if isinstance(item, DocxTable):
            losses.add("table", _DOCUMENT_PART)
            continue
        paragraph = item
        style = _style_name(paragraph)
        if style == _CHAPTER_STYLE:
            title = heading_text(
                _inline_nodes(paragraph._p, False, False, losses)  # pyright: ignore[reportPrivateUsage]
            )
            if current is not None and current.is_preamble:
                current.title = title
                current.is_preamble = False
            else:
                current = _ChapterBuild(title, is_preamble=False)
                chapters.append(current)
            # The heading closes the scene sequence that came before it: the
            # chapter's own prose opens a fresh scene (untitled until a
            # Heading 2 names one). The fresh scene is NOT explicit — empty,
            # it is the D7 empty-chapter shape, whose body stays empty.
            current.open_section("", explicit=False)
            continue
        chapter = target()
        if style == _SCENE_STYLE:
            chapter.open_section(
                heading_text(
                    _inline_nodes(paragraph._p, False, False, losses)  # pyright: ignore[reportPrivateUsage]
                )
            )
            continue
        section = chapter.section()
        if style.startswith("Heading ") and style.removeprefix("Heading ").isdigit():
            # Heading 3 and deeper: the words stay, the rank does not.
            nodes = _inline_nodes(paragraph._p, False, False, losses)  # pyright: ignore[reportPrivateUsage]
            if has_words(nodes) or has_breaks(nodes):
                section.add_block(Paragraph(children=nodes))
            continue
        block = _paragraph_block(paragraph, losses)
        if not _numbering_removed(paragraph) and (
            style in {"List Bullet", "List Number"} or _num_id(paragraph) is not None
        ):
            # Template list styles, a foreign style bound to numbering, and
            # direct numbering alike are list items; the numbering definition
            # shapes them, falling back to the style's convention.
            if isinstance(block, Paragraph):
                ordered = _numbering_ordered(formats, paragraph)
                section.open_list_item(
                    _list_depth(paragraph),
                    ordered,
                    _list_key(paragraph, style),
                    _list_start(starts, paragraph),
                    block,
                )
            continue
        if style in _QUOTE_STYLES:
            # A quotation's structure is outside the scene subset; the words
            # land as the paragraph they become (the aggregate loss names it).
            losses.add("unknown-element", _DOCUMENT_PART)
        if block is not None:
            section.add_block(block)
    if current is not None and current.is_preamble:
        current.title = fallback_title
    return [
        ChapterFile(title=chapter.title, position=index, body=chapter.body())
        for index, chapter in enumerate(chapters)
    ]


def read_docx(data: bytes, *, source_name: str = "") -> tuple[NovelArchive, list[LossWarning]]:
    """DOCX bytes as the hub archive plus the named losses (design D1/D2/D9).

    The container pre-scans before any library opens it; the D9 title chain
    (core properties, then the upload's file name stem, then a named refusal)
    names the novel — and the heading-less chapter. Author is present or
    absent, genre/blurb are never invented; a language rides only when the
    hub's own tag grammar accepts the core property's answer — an unusable
    one is omitted, not mangled. Every expected read or conversion failure
    through the walk is the file's fault and answers the named refusal;
    nothing raw escapes to the caller.
    """
    infos = scan_zip(data)
    parts = read_xml_parts(data, infos)
    document = _open_document(data)
    losses = LossLedger()
    _count_notes(parts, _FOOTNOTE_PARTS, "footnote", losses)
    _count_notes(parts, _COMMENT_PARTS, "comment", losses)
    _count_furniture(parts, losses)
    title = resolve_title(document.core_properties.title or "", source_name)
    author = _clean_author(document.core_properties.author)
    language = (document.core_properties.language or "").strip()
    formats, starts = _numbering_formats(document)
    try:
        chapters = _walk_body(document, losses, title, formats, starts)
        archive = NovelArchive(
            title=title,
            author=author,
            language=language if is_language_tag(language) else None,
            chapters=chapters,
        )
    except _DOCUMENT_FAULTS as error:
        raise ContainerRefusedError(
            ErrorCode.CONTAINER_INVALID,
            _DOCUMENT_PART,
            f"the document is unreadable: {error}",
        ) from None
    return archive, losses.warnings()
