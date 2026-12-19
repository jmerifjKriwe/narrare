"""ePub interchange, export half: the hub archive rendered as an EPUB 3
book (design D10) - write_epub exports; the import reader (Task 4) reads
it back. It refuses a novel with no chapters by name (ArchiveError): the
EPUB spec's spine needs at least one document, and an empty book would be
delivered as if it were the novel.

One spine document per chapter, the D1 mirror: Heading 1 the chapter,
Heading 2 the titled scene, scene prose the scene-prose/2 subset
mapped onto XHTML (paragraphs, <br/> hard breaks, <em>/<strong>,
<ul>/<ol> per list - every <ol> is its own element, so its count restarts
by construction - <hr/> thematic breaks). Nav (EPUB3) and NCX tables of
contents name the chapters; the spine is the reading order every reader
honors, and it is exactly the archive's chapter order.

Scene headings follow the round-trip rule (D7), word for word the docx
writer's: a titled scene always gets Heading 2, and among several scenes
each one does - an untitled scene among them is an empty Heading 2. A
lone untitled scene gets no heading: its prose is the chapter's
preamble-shaped content. A chapter with no scenes at all exports as its
Heading 1 alone - the named D7 exception, not a silent invention here.

Metadata carries nothing invented: dc:title from the novel title (empty
stays empty, the element the spec requires), dc:creator and dc:language
only when the archive carries them. The one identifier the EPUB spec
wants is derived from the archive's own serialized bytes - ebooklib's
constructor default is a random uuid4, and a novel re-exported must be
the same book, not a new one.

Determinism (the zip_bytes precedent): for a byte-identical archive,
write_epub returns byte-identical EPUB bytes, on any host zone. Fixed:
the content-derived identifier above; the write moment ebooklib is handed
(1980-01-02T00:00Z - ebooklib converts the instant to the host's LOCAL
time for the ZIP entries, and no real zone pulls that moment before
1980-01-01, where zipfile refuses); dcterms:modified carries that exact
instant; and every ZIP entry is re-packed by this module at the kernel's
ZIP_EPOCH (tree.py) - mimetype first and stored, the OCF's rule - so no
entry carries a wall clock or a zone. A failed write raises (the
`raise_exceptions` option, the boolean checked): a stub or empty buffer
is an error, never a delivered book. Not fixed across versions: ebooklib
stamps its own `generator` meta (its version string) into the package
document, so the bytes compare equal within one locked ebooklib, not
across an upgrade.

Language carries nothing invented: dc:language and the documents' lang
attribute carry the archive's language when it has one; when it has
none, no lang is guessed - the documents render an empty lang attribute
(ebooklib's `item.lang or book.language` fallback reads the book's own
language, set to the empty string here) and the package keeps no
dc:language. The EPUB 3 spec asks for exactly one dc:language; the
mirror refuses to invent one, and that honest gap is this docstring.
"""

from __future__ import annotations

import hashlib
import html
import io
import uuid
import zipfile
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from ebooklib import epub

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
from app.kernel.interchange.archive import ArchiveError
from app.kernel.interchange.format import serialize_archive
from app.kernel.interchange.prose import split_scene_sections
from app.kernel.interchange.tree import ZIP_EPOCH

if TYPE_CHECKING:
    from app.kernel.interchange.archive import ChapterFile, NovelArchive


_EPUB_MTIME = datetime(1980, 1, 2, tzinfo=UTC)
"""The write moment ebooklib is handed: one day past the ZIP epoch, the
nearest UTC instant whose LOCAL shape cannot fall before 1980-01-01 on any
real zone (ebooklib converts the mtime to local time for the ZIP entries,
and zipfile refuses timestamps before 1980). The entries themselves are
re-packed at ZIP_EPOCH; this instant survives only in dcterms:modified,
pinned here so the package never carries a wall clock."""


def _content_identifier(archive: NovelArchive) -> str:
    """The EPUB's unique identifier, derived from the archive's own bytes.

    The archive's serialization is the deterministic file dict the ZIP
    export ships; its digest - names and bodies both - mints a version-5
    UUID, so the same novel is the same book and any changed word is a
    different edition. Never the random uuid4 ebooklib defaults to."""
    files = serialize_archive(archive)
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(files[name])
    return f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, digest.hexdigest())}"


def _escape(text: str) -> str:
    """Prose into element text: & and the brackets escape, quotes do not
    (they carry no meaning in text content, and unescaping them keeps the
    reader's own punctuation visible)."""
    return html.escape(text, quote=False)


def _inline_html(nodes: list[Inline]) -> str:
    """The inline subset -> XHTML text: emphasis/strong nest, a break is
    <br/> - a Break node or a newline inside one Text node, the two shapes
    a hard break arrives in."""
    parts: list[str] = []
    for node in nodes:
        if isinstance(node, Text):
            parts.append("<br/>".join(_escape(part) for part in node.value.split("\n")))
        elif isinstance(node, Break):
            parts.append("<br/>")
        elif isinstance(node, Emphasis):
            parts.append(f"<em>{_inline_html(node.children)}</em>")
        elif isinstance(node, Strong):
            parts.append(f"<strong>{_inline_html(node.children)}</strong>")
        else:
            # Normalized scene trees carry no other inline; render any
            # stray node's words rather than dropping them silently.
            children = getattr(node, "children", None)
            if children:
                parts.append(_inline_html(list(children)))
            value = getattr(node, "value", None) or getattr(node, "alt", None)
            if value:
                parts.append(_escape(str(value)))
    return "".join(parts)


def _list_html(block: ListBlock) -> str:
    """One list element; its items' blocks inside the <li>, a nested list
    riding the parent item - and every <ol> its own element, so each
    ordered list's count restarts where the document restarts it. An
    ordered list that does not begin at 1 carries its start attribute."""
    tag = "ol" if block.ordered else "ul"
    opening = f'{tag} start="{block.start}"' if block.ordered and block.start != 1 else tag
    items: list[str] = []
    for item in block.items:
        # The one-paragraph item - every item a markdown list carries - is
        # the <li>'s bare text, the CommonMark shape; only a multi-block or
        # nested item keeps its inner elements.
        if len(item) == 1 and isinstance(item[0], Paragraph):
            items.append(f"<li>{_inline_html(item[0].children)}</li>")
            continue
        inner: list[str] = []
        for child in item:
            if isinstance(child, ListBlock):
                inner.append(_list_html(child))
            else:
                inner.extend(_block_html(child))
        items.append(f"<li>{''.join(inner)}</li>")
    body = "\n".join(items)
    return f"<{opening}>\n{body}\n</{tag}>"


def _block_html(block: Block) -> list[str]:
    """One block as its XHTML element(s); a list element, the rest singly."""
    if isinstance(block, ListBlock):
        return [_list_html(block)]
    if isinstance(block, Paragraph):
        return [f"<p>{_inline_html(block.children)}</p>"]
    if isinstance(block, Heading):
        # Normalized scene prose has no headings (they became paragraphs);
        # a stray one renders as its text, never as a chapter/scene heading.
        return [f"<p>{_inline_html(block.children)}</p>"]
    if isinstance(block, ThematicBreak):
        return ["<hr/>"]
    # Blockquote/CodeBlock/HtmlBlock/Drop do not survive scene normalization;
    # render their text blocks if one ever arrives (the docx fallback).
    children = getattr(block, "children", None)
    if children:
        return [line for child in children for line in _block_html(child)]
    value = getattr(block, "value", None)
    return [f"<p>{_escape(str(value))}</p>"] if value else []


def _scene_prose_html(body: str) -> str:
    """One scene canonical Markdown subset as XHTML blocks."""
    document = canonicalize(body, SCENE_PROFILE_ID).document
    return "\n".join(line for block in document.children for line in _block_html(block))


def _chapter_document(chapter: ChapterFile) -> str:
    """One chapter's XHTML body: Heading 1 the chapter, the scene mirror
    under it - a titled scene Heading 2, an untitled scene among several
    an empty Heading 2, a lone untitled scene no heading at all."""
    scenes = split_scene_sections(chapter.body)
    multi = len(scenes) > 1
    parts = [f"<h1>{_escape(chapter.title)}</h1>"]
    for scene_title, scene_body in scenes:
        if multi or scene_title:
            parts.append(f"<h2>{_escape(scene_title)}</h2>")
        prose = _scene_prose_html(scene_body)
        if prose:
            parts.append(prose)
    return "\n".join(parts)


def write_epub(archive: NovelArchive) -> bytes:
    """The hub archive as EPUB 3 bytes (design D10, export mirror).

    A novel with no chapters refuses by name: the spine needs at least one
    document, and an empty book is not the novel.
    """
    if not archive.chapters:
        raise ArchiveError(
            "<epub>", "the novel has no chapters; an EPUB book needs at least one document"
        )
    book = epub.EpubBook()
    book.set_identifier(_content_identifier(archive))
    book.set_title(archive.title or "")
    if archive.author:
        book.add_author(archive.author)
    if archive.language:
        book.set_language(archive.language)
    else:
        # No language carried, none invented - see the module docstring:
        # the documents' lang renders empty and the package keeps no
        # dc:language, rather than a guessed "en".
        book.language = ""
    chapters: list[epub.EpubHtml] = []
    for index, chapter in enumerate(archive.chapters):
        item = epub.EpubHtml(
            uid=f"chapter{index:02d}",
            title=chapter.title,
            file_name=f"chapter{index:02d}.xhtml",
            lang=archive.language,
        )
        item.set_content(_chapter_document(chapter))
        book.add_item(item)
        chapters.append(item)
    book.toc = tuple(chapters)
    book.add_item(epub.EpubNav())
    book.add_item(epub.EpubNcx())
    # The spine is the reading order: the archive's chapter order, exactly
    # (the nav document rides the manifest, not the reading order).
    book.spine = list(chapters)
    buffer = io.BytesIO()
    if not epub.write_epub(buffer, book, {"mtime": _EPUB_MTIME, "raise_exceptions": True}):
        # The bool's own answer: with raise_exceptions ebooklib re-raises,
        # so False here names a silent stub - a failure, never a book.
        raise RuntimeError("the EPUB writer returned no book")
    return _repack(buffer)


def _repack(source: io.BytesIO) -> bytes:
    """ebooklib's entries again, each stamped at the kernel's ZIP epoch.

    ebooklib writes the entries at the mtime converted to the host's local
    time - and the mimetype entry under a string name, at the wall clock -
    so its container differs across zones and runs. The kernel's zip_bytes
    discipline applies instead: the same entries in ebooklib's own order
    (mimetype first, stored, the OCF's rule), their bytes at ZIP_EPOCH,
    the file mode normalized like zip_bytes' - nothing else moves."""
    packed = io.BytesIO()
    with (
        zipfile.ZipFile(source) as book,
        zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as bundle,
    ):
        for info in book.infolist():
            entry = zipfile.ZipInfo(info.filename, date_time=ZIP_EPOCH)
            entry.compress_type = info.compress_type
            entry.create_system = 3
            entry.external_attr = 0o644 << 16
            bundle.writestr(entry, book.read(info.filename))
    return packed.getvalue()
