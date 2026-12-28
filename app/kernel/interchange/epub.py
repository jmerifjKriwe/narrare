"""ePub interchange: the hub archive rendered as an EPUB 3 book and read
back (design D10) - write_epub exports, read_epub imports. The writer
refuses a novel with no chapters by name (ArchiveError): the EPUB spec's
spine needs at least one document, and an empty book would be delivered as
if it were the novel. The reader mirrors it: the container pre-scans
(container.py) before anything opens the ZIP, the spine is the chapter
order, each spine document with prose or a heading is one chapter, and its
toc/nav entry names the chapter when one points at the document - else the
document's own Heading 1, else the D9 chain's answer. A spine document
with no prose and no heading element (an image-only cover page) opens no
chapter; its images remain the named loss with the document as source.
Heading 1/2 inside a document split scenes
like the docx reader's D1: the first Heading 1 is the chapter's name (a
second one is a scene, never a second chapter), an empty Heading 2 the
untitled scene among several, content before the first Heading 2 the
first scene. Losses are named per class and part: tables and scripts drop
content and all, images (img and SVG graphics alike count as the images
they are) and embedded media (audio, video, embed, iframe, object) drop
with their words; every other element outside the subset counts under the
aggregate while its words land, a span counting nothing as the transparent
formatting wrapper. Named XHTML entities (&nbsp;, &mdash;) resolve to
text before the entity-safe parser runs, so no word vanishes into an
unresolved reference. Scaffolding - the OCF part, the package, nav, NCX,
stylesheets, unreferenced media - is not content and counts nothing.

One spine document with prose or a heading per chapter, the D1 mirror:
Heading 1 the chapter,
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
none, no language is guessed. The package still writes exactly one
dc:language, as EPUB 3 requires - the BCP-47 undetermined tag "und",
the honest absence statement a reader understands as "no language",
not an invented one. The documents' lang attributes stay as the Task 4
implementer set them: empty when the archive has no language (ebooklib's
`item.lang or book.language` fallback reads the book's own language, set
to the empty string here). The reader mirrors the rule: a package whose
dc:language is "und" imports no language - the absence travels.
"""

from __future__ import annotations

import hashlib
import html
import io
import posixpath
import re
import uuid
import zipfile
from datetime import UTC, datetime
from enum import StrEnum
from html.entities import html5
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import unquote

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
from app.kernel.errors import ErrorCode
from app.kernel.interchange.archive import ArchiveError, ChapterFile, NovelArchive
from app.kernel.interchange.container import (
    ContainerRefusedError,
    parse_xml_part,
    read_xml_parts,
    scan_zip,
)
from app.kernel.interchange.format import serialize_archive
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
from app.kernel.interchange.tree import ZIP_EPOCH
from app.kernel.language_tag import is_language_tag

if TYPE_CHECKING:
    from collections.abc import Iterator

_EPUB_MTIME = datetime(1980, 1, 2, tzinfo=UTC)
"""The write moment ebooklib is handed: one day past the ZIP epoch, the
nearest UTC instant whose LOCAL shape cannot fall before 1980-01-01 on any
real zone (ebooklib converts the mtime to local time for the ZIP entries,
and zipfile refuses timestamps before 1980). The entries themselves are
re-packed at ZIP_EPOCH; this instant survives only in dcterms:modified,
pinned here so the package never carries a wall clock."""

_UNDETERMINED = "und"
"""The BCP-47 undetermined language tag: the package's one dc:language when
the archive carries none. EPUB 3 requires exactly one dc:language, and
"und" states the absence instead of inventing a language; the reader
reads it back as absent (the module docstring's rule)."""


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
    parts = [f"<h1>{_escape(chapter.title)}</h1>"]
    for (_, scene_body), (heading, explicit) in zip(scenes, scene_headings(scenes), strict=True):
        if explicit:
            parts.append(f"<h2>{_escape(heading)}</h2>")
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
        # the documents' lang renders empty, while the package writes the
        # BCP-47 undetermined tag (EPUB 3's one dc:language), rather than
        # a guessed "en".
        book.language = ""
        # ebooklib's own metadata surface is partially typed (no stubs for
        # the parameter dict); the entry is the package's one dc:language.
        book.add_metadata("DC", "language", _UNDETERMINED)  # pyright: ignore[reportUnknownMemberType]  # ebooklib partial types; the docx file's convention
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


# ---- ePub import reader (design D10/D2/D9): the mirror of the writer ----

_OCF_NAME = "META-INF/container.xml"
_NCX_MEDIA_TYPE = "application/x-dtbncx+xml"
_XHTML_MEDIA_TYPES = frozenset({"application/xhtml+xml", "text/html"})
_MARKUP_SUFFIXES = (".xml", ".rels", ".opf", ".xhtml", ".html", ".htm", ".ncx")
"""The markup entries the container's read lifts: the OCF part, the package,
the content documents, the toc. Stylesheets and media stay unread - the
spine never walks them, they are scaffolding, not content."""

_XML_PREDEFINED = frozenset({"amp", "lt", "gt", "quot", "apos"})
_NAMED_ENTITY = re.compile(rb"&([A-Za-z][A-Za-z0-9]*);")
"""A named character entity as the bytes carry it (the semicolon form is the
only XML-valid one). The five the XML parser owns stay; every other HTML
name resolves BEFORE the parse: the entity-safe parser would refuse the
undeclared reference outright, and its text must land as text, never
vanish (design D2). One false friend: an entity-shaped literal inside a
CDATA section would come back as its numeric reference - script bodies,
the only CDATA a real book carries, drop with the named script loss
regardless."""

_TRANSPARENT_BLOCKS = frozenset({"body", "div", "section", "article", "main", "header", "footer"})
"""Layout containers with no prose meaning of their own: their content joins
the walk in order - the EPUB3 section shape must not hide a chapter's
Heading 1 from the scene split."""

_NAMED_BLOCKS = frozenset({"blockquote", "figure", "aside", "pre"})
"""Structure the subset cannot carry whose words are prose: one aggregate
count, the words land (the docx reader's wrapper rule)."""

_MEDIA_ELEMENTS = frozenset({"audio", "video", "embed", "iframe", "object"})
"""Embedded media outside the subset: the named media loss, content and all."""

_INLINE_MARKS = {"em": Emphasis, "i": Emphasis, "strong": Strong, "b": Strong}
"""The two marks, both spellings: XHTML's formatting elements read as the
subset's Emphasis and Strong, the way the docx run flags do."""

_MAX_XHTML_DEPTH = 32
"""The deepest container nesting the walk descends into; a deeper stack is
foreign structure - past it a container's words land as one paragraph, so
no document can walk the reader into recursion."""


class _SpineRef(NamedTuple):
    """One spine entry: the manifest id it names and whether the reading
    order actually carries it (linear="no" marks the book's own margin
    furniture - preliminary pages, footnote frames)."""

    idref: str
    linear: bool


class _ManifestItem(NamedTuple):
    """One package manifest entry the spine can name."""

    href: str
    media_type: str
    properties: str


class _PackageMetadata(NamedTuple):
    """The Dublin Core the hub carries: present or absent, never invented."""

    title: str
    author: str
    language: str


class _SceneBuild:
    """One scene under construction: its title, whether a heading opened it,
    and its blocks. The docx reader's section, minus Word's list machinery -
    XHTML nests its lists as elements, the ListBlock builds directly."""

    def __init__(self, title: str, *, explicit: bool) -> None:
        self.title = title
        self.explicit = explicit
        self.blocks: list[Block] = []


def _scene_has_content(built: _SceneBuild) -> bool:
    """Whether a built scene carries anything into the chapter body."""
    return bool(built.blocks or built.title or built.explicit)


class _DocumentStatus(StrEnum):
    """What one spine document becomes on import."""

    CHAPTER = "chapter"
    EMPTY_HEADING = "empty-heading"
    COVER = "cover"


class _ChapterDocument(NamedTuple):
    """One spine document read: its status, title candidate and scenes."""

    status: _DocumentStatus
    title: str
    scenes: list[_SceneBuild]


def _local(element: Any) -> str:
    """The element's local name: the walk matches structure by name, never by
    which namespace a foreign writer declared. A comment or instruction
    carries no tag and answers empty."""
    tag = element.tag
    return tag.rpartition("}")[2] if isinstance(tag, str) else ""


def _attr(element: Any, name: str) -> str:
    """An attribute by its local name - the epub: prefixed vocabulary reads
    the same way whatever prefix a writer chose."""
    for key, value in element.attrib.items():
        if key.rpartition("}")[2] == name:
            return value
    return ""


def _resolve_entities(payload: bytes) -> bytes:
    """The named HTML entities as numeric character references, the five XML
    predefined ones untouched for the parser: a numeric reference always
    resolves, so the entity-safe parser's answer is text - never a stranded
    reference, never a refusal over a book that only used &nbsp;."""

    def substitute(match: Any) -> bytes:
        name = match.group(1).decode("ascii", "replace")
        if name in _XML_PREDEFINED:
            return match.group(0)
        value = html5.get(f"{name};")
        if value is None:
            return match.group(0)
        return "".join(f"&#{ord(character)};" for character in value).encode("ascii")

    return _NAMED_ENTITY.sub(substitute, payload)


def _parse_markup(payload: bytes, name: str) -> Any:
    """One markup part through the entity resolution and the entity-safe
    parser; a parse failure is the container's fault and refuses by name."""
    return parse_xml_part(_resolve_entities(payload), name)


def _markup_part(parts: dict[str, bytes], name: str) -> Any:
    """One named part, parsed. A part the container does not carry refuses by
    name - the container is invalid, not half-readable."""
    payload = parts.get(name)
    if payload is None:
        raise ContainerRefusedError(
            ErrorCode.CONTAINER_INVALID, name, "the container does not carry this part"
        )
    return _parse_markup(payload, name)


def _resolve_href(base_dir: str, href: str) -> str:
    """A manifest or toc href as the ZIP entry it names: the fragment drops
    (a toc entry points INSIDE a document, the anchor is the reader's own -
    InDesign-style exports carry one on every entry), the rest resolves
    relative to the naming document's directory, URL-unquoted, normalized -
    one entry-name form to match the container's entries by. A pure fragment
    names no document and answers empty."""
    target = href.partition("#")[0]
    if not target:
        return ""
    resolved = target.lstrip("/") if target.startswith("/") else posixpath.join(base_dir, target)
    return posixpath.normpath(unquote(resolved))


def _package_path(parts: dict[str, bytes]) -> str:
    """The package document's entry name, from the OCF's container part."""
    container = parts.get(_OCF_NAME)
    if container is None:
        raise ContainerRefusedError(
            ErrorCode.CONTAINER_INVALID,
            _OCF_NAME,
            "the EPUB container has no META-INF/container.xml",
        )
    root = _parse_markup(container, _OCF_NAME)
    for element in root.iter():
        if _local(element) == "rootfile":
            path = (element.get("full-path") or "").strip()
            if path:
                return path
    raise ContainerRefusedError(
        ErrorCode.CONTAINER_INVALID, _OCF_NAME, "the container names no package document"
    )


def _package_structure(
    root: Any, package_path: str
) -> tuple[dict[str, _ManifestItem], list[_SpineRef], _PackageMetadata]:
    """The manifest, the spine's idref order and the Dublin Core metadata.

    Direct children only, matched by local name: an OPF 2 or 3 package,
    namespaced or not, reads the same way. A spine that names no document is
    no book - the writer's own refusal mirrored."""
    manifest: dict[str, _ManifestItem] = {}
    spine: list[_SpineRef] = []
    title = author = language = ""
    for child in root:
        name = _local(child)
        if name == "manifest":
            for item in child:
                if _local(item) != "item":
                    continue
                identifier = item.get("id") or ""
                href = item.get("href") or ""
                if identifier and href:
                    manifest[identifier] = _ManifestItem(
                        href, item.get("media-type") or "", item.get("properties") or ""
                    )
        elif name == "spine":
            for itemref in child:
                if _local(itemref) != "itemref":
                    continue
                idref = (itemref.get("idref") or "").strip()
                if idref:
                    spine.append(_SpineRef(idref, (itemref.get("linear") or "yes") != "no"))
        elif name == "metadata":
            for element in child:
                local = _local(element)
                if local == "title" and not title:
                    title = element.text or ""
                elif local == "creator" and not author:
                    author = element.text or ""
                elif local == "language" and not language:
                    language = element.text or ""
    if not spine:
        raise ContainerRefusedError(
            ErrorCode.CONTAINER_INVALID,
            package_path,
            "the package's spine names no content document - an empty book is not the novel",
        )
    return manifest, spine, _PackageMetadata(title, author, language)


def _toc_titles(
    parts: dict[str, bytes],
    manifest: dict[str, _ManifestItem],
    base_dir: str,
) -> dict[str, str]:
    """The chapter names the toc carries, by resolved entry path: the EPUB3
    nav when the package declares one, else the EPUB2 NCX - both carry the
    same chapter names in the writer's book, and the nav is the newer
    answer; a declared nav that yields nothing (a missing or empty
    document) lets the NCX answer. The first entry naming a document wins,
    and only a non-empty name counts as present (an empty label is absent,
    not a title)."""
    for item in manifest.values():
        if "nav" in item.properties.split():
            titles = _nav_titles(parts, _resolve_href(base_dir, item.href), base_dir)
            if titles:
                return titles
            break
    for item in manifest.values():
        if item.media_type == _NCX_MEDIA_TYPE:
            return _ncx_titles(parts, _resolve_href(base_dir, item.href))
    return {}


def _nav_titles(parts: dict[str, bytes], nav_path: str, base_dir: str) -> dict[str, str]:
    """The EPUB3 nav document's entries: every anchor in the toc nav, a
    nested outline included, its text and resolved target."""
    payload = parts.get(nav_path)
    if payload is None:
        return {}
    root = _parse_markup(payload, nav_path)
    toc: Any = None
    fallback: Any = None
    for element in root.iter():
        if _local(element) == "nav":
            if fallback is None:
                fallback = element
            if "toc" in _attr(element, "type").split():
                toc = element
                break
    if toc is None:
        toc = fallback
    if toc is None:
        return {}
    titles: dict[str, str] = {}
    nav_dir = posixpath.dirname(nav_path)
    for anchor in toc.iter():
        if _local(anchor) != "a":
            continue
        path = _resolve_href(nav_dir, anchor.get("href") or "")
        text = " ".join("".join(anchor.itertext()).split())
        if path and text:
            titles.setdefault(path, text)
    return titles


def _ncx_titles(parts: dict[str, bytes], ncx_path: str) -> dict[str, str]:
    """The EPUB2 NCX's entries: each navPoint's label text and its content
    src, nested points included."""
    payload = parts.get(ncx_path)
    if payload is None:
        return {}
    root = _parse_markup(payload, ncx_path)
    titles: dict[str, str] = {}
    ncx_dir = posixpath.dirname(ncx_path)
    for point in root.iter():
        if _local(point) != "navPoint":
            continue
        text = ""
        source = ""
        for child in point:
            if _local(child) == "navLabel":
                text = " ".join("".join(child.itertext()).split())
            elif _local(child) == "content":
                source = child.get("src") or ""
        path = _resolve_href(ncx_dir, source)
        if text and path:
            titles.setdefault(path, text)
    return titles


def _document_body(root: Any, name: str) -> Any:
    """A content document's body element; XHTML requires one, and a document
    without one is the container's fault - refused by name, not half-read."""
    for element in root.iter():
        if _local(element) == "body":
            return element
    raise ContainerRefusedError(
        ErrorCode.CONTAINER_INVALID, name, "the content document has no body"
    )


def _text_nodes(value: str) -> list[Inline]:
    """A text run as the subset's node; the whitespace a serialized document
    scatters between elements is layout, the content pipeline flattens it."""
    return [Text(value)] if value else []


def _inline_child(child: Any, losses: LossLedger, source: str, depth: int) -> list[Inline]:
    """One inline-level element as the subset's nodes - the ONE classifier
    every inline walk shares (a paragraph's children, a list item's
    children): the element ITSELF is classified here, never its children in
    the caller's place. A mark wraps its words (a break rides outside it),
    a break is a break, a span the transparent formatting wrapper, an img
    or an SVG graphic the image it is, a script and embedded media their
    classes with their content dropping, an anchor with words the
    aggregate - and an empty page anchor, whose emptiness is the point,
    bills nothing. Anything else counts once under the aggregate while its
    words land (the docx reader's wrapper rule); a comment or instruction
    is neither words nor structure at all."""
    if not isinstance(child.tag, str):
        return []
    name = _local(child)
    if name in _INLINE_MARKS:
        inner = _inline_nodes(child, losses, source, depth + 1)
        if not has_words(inner) and not has_breaks(inner):
            # Emptiness wraps nothing (an empty em would serialise as
            # literal asterisks) and scaffolding wraps nothing (an image
            # under a strong is the image's loss alone).
            return inner
        if not has_breaks(inner):
            return [_INLINE_MARKS[name](inner)]
        # A break rides OUTSIDE its mark (the docx reader's rule - the
        # pipeline trims a mark's edge breaks): the word spans wrap, the
        # breaks pass between them.
        nodes: list[Inline] = []
        span: list[Inline] = []
        for node in inner:
            if isinstance(node, Break):
                if span:
                    nodes.append(_INLINE_MARKS[name](span))
                    span = []
                nodes.append(node)
            else:
                span.append(node)
        if span:
            nodes.append(_INLINE_MARKS[name](span))
        return nodes
    if name == "br":
        return [Break()]
    if name == "span":
        return _inline_nodes(child, losses, source, depth + 1)
    if name in ("img", "svg"):
        losses.add("image", source)
        return []
    if name == "script":
        losses.add("script", source)
        return []
    if name in _MEDIA_ELEMENTS:
        losses.add("media", source)
        return []
    if name == "a":
        inner = _inline_nodes(child, losses, source, depth + 1)
        if has_words(inner) or has_breaks(inner):
            # An anchor is structure the subset cannot carry - but a page
            # anchor carries nothing at all, and honest counting does not
            # bill scaffolding as a loss.
            losses.add("unknown-element", source)
        return inner
    losses.add("unknown-element", source)
    return _inline_nodes(child, losses, source, depth + 1)


def _trim_at_breaks(nodes: list[Inline]) -> list[Inline]:
    """Whitespace the markup scattered beside a hard break is layout: the
    words before and after the break are adjacent, and a newline at the
    break's edge must not widen the break into a paragraph split. An edge
    left empty by the trim is dropped."""
    trimmed: list[Inline] = []
    for index, node in enumerate(nodes):
        if not isinstance(node, Text):
            trimmed.append(node)
            continue
        value = node.value
        if trimmed and isinstance(trimmed[-1], Break):
            value = value.lstrip()
        if index + 1 < len(nodes) and isinstance(nodes[index + 1], Break):
            value = value.rstrip()
        if value:
            trimmed.append(Text(value))
    return trimmed


def _inline_nodes(element: Any, losses: LossLedger, source: str, depth: int = 0) -> list[Inline]:
    """An element's inline content as the subset's nodes: its own words,
    then each child through the shared per-child classifier, then whatever
    follows the child. The depth cap lands a deep container's words as one
    text node instead of a deeper walk."""
    if not isinstance(element.tag, str):
        return []
    if depth >= _MAX_XHTML_DEPTH:
        words = "".join(element.itertext())
        return [Text(words)] if words.strip() else []
    nodes: list[Inline] = list(_text_nodes(element.text or ""))
    for child in element:
        nodes.extend(_inline_child(child, losses, source, depth))
        nodes.extend(_text_nodes(child.tail or ""))
    return _trim_at_breaks(nodes)


def _paragraph_block(element: Any, losses: LossLedger, source: str) -> Block | None:
    """A paragraph or a demoted heading (Heading 3 and deeper keep their
    words, the rank does not) as its block; whitespace-only layout carries
    no prose and lands nothing."""
    nodes = _inline_nodes(element, losses, source)
    if not has_words(nodes) and not has_breaks(nodes):
        return None
    return Paragraph(children=nodes)


def _list_item(li: Any, losses: LossLedger, source: str) -> list[Block]:
    """One item's content in document order: its inline run first, then the
    block children - a nested list rides the item (the writer's shape), a
    paragraph child lands as its block, an hr stays a break, and block
    structures an item never carries count once while their words join the
    item's text."""
    inline: list[Inline] = list(_text_nodes(li.text or ""))
    blocks: list[Block] = []
    for child in li:
        name = _local(child)
        if name in ("ul", "ol"):
            blocks.extend(_list_block(child, losses, source))
        elif name in ("p", "h1", "h2", "h3", "h4", "h5", "h6"):
            # The block path's own answer for paragraphs and demoted
            # headings: the words land as a block, the rank bills nothing.
            block = _paragraph_block(child, losses, source)
            if block is not None:
                blocks.append(block)
        elif name == "hr":
            blocks.append(ThematicBreak())
        elif name == "table":
            losses.add("table", source)
        elif name in _NAMED_BLOCKS or name in _TRANSPARENT_BLOCKS:
            # Quoted or layout structure inside an item: the block walker
            # counts it and lands its words as the paragraphs they are -
            # never flattened into the item's own line.
            blocks.extend(_block_nodes(child, losses, source))
        else:
            # The element ITSELF classifies here - the shared per-child
            # answer (marks, breaks, images, media, scripts, anchors, the
            # unknown aggregate), never its children in the item's place.
            inline.extend(_inline_child(child, losses, source, 0))
        inline.extend(_text_nodes(child.tail or ""))
    inline = _trim_at_breaks(inline)
    if has_words(inline) or has_breaks(inline):
        blocks.insert(0, Paragraph(children=inline))
    return blocks


def _list_block(element: Any, losses: LossLedger, source: str) -> list[Block]:
    """One list element as its blocks: the ListBlock of the items' inline
    content, a nested list riding the parent item - the writer's own shapes,
    so the round trip reads them back. An <ol start="N"> carries its start
    number, clamped to what a re-parse can read; the element's OTHER
    children (a sibling list, a table, an image, a paragraph) walk through
    the block mapper after the items - named classes counted, words kept;
    stray markup text counts under the aggregate wherever it sits; a list
    without items lands only what walked."""
    ordered = _local(element) == "ol"
    start = 1
    if ordered:
        try:
            start = max(int((element.get("start") or "").strip() or "1"), 0)
        except ValueError:
            start = 1
    items: list[list[Block]] = []
    trailing: list[Block] = []
    for candidate in element:
        if _local(candidate) == "li":
            item = _list_item(candidate, losses, source)
            if item:
                items.append(item)
        else:
            trailing.extend(_block_nodes(candidate, losses, source))
    stray = (element.text or "") + "".join(
        child.tail or "" for child in element if _local(child) != "li"
    )
    if stray.strip():
        # Words sitting outside any item are nothing the subset can place:
        # counted, never silent.
        losses.add("unknown-element", source)
    blocks: list[Block] = []
    if items:
        blocks.append(ListBlock(ordered=ordered, start=start, items=items))
    blocks.extend(trailing)
    return blocks


def _content_stream(element: Any, depth: int = 0) -> Iterator[tuple[str, Any]]:
    """The element's content as an ordered stream: ("text", str) for the words
    between elements, ("element", node) for each one. Transparent layout
    containers unfold into the stream, so a section or div wrapper never
    hides a heading from the scene split (the EPUB3 section shape); past the
    depth cap a container stays whole - its words ride the stream as one
    text event, its structure stays the walk's to count."""
    yield "text", element.text or ""
    for child in element:
        if _local(child) in _TRANSPARENT_BLOCKS and depth + 1 < _MAX_XHTML_DEPTH:
            yield from _content_stream(child, depth + 1)
        else:
            yield "element", child
        yield "text", child.tail or ""


def _join_break(blocks: list[Block], child_blocks: list[Block]) -> list[Block]:
    """A waiting block-level break merges the next paragraph into the
    previous one - the break a real line break between their words, verse
    reading as verse. Anything that is no paragraph lands as it is."""
    first = child_blocks[0] if child_blocks else None
    if isinstance(first, Paragraph) and blocks and isinstance(blocks[-1], Paragraph):
        blocks[-1].children.append(Break())
        blocks[-1].children.extend(first.children)
        return child_blocks[1:]
    if isinstance(first, Paragraph):
        first.children.insert(0, Break())
    return child_blocks


def _block_nodes(element: Any, losses: LossLedger, source: str, depth: int = 0) -> list[Block]:
    """One block element as the scene's blocks: the classifier and the walk.

    The paragraph-ish elements and lists map one to one; a table, a script,
    embedded media, an image count their classes and drop; a named structure
    (a blockquote, a figure) and any other unhandled element count once under
    the aggregate while their words land through the content walk - the
    ledger has no silent fallthrough, and the quoted content's own headings
    never split scenes. Text between the blocks lands as its own paragraph.
    Past the depth cap a container's words land as one paragraph instead of a
    deeper walk."""
    if not isinstance(element.tag, str):
        # A comment or processing instruction: no content, no structure, no
        # count at the block level - its words are never prose, never a loss.
        return []
    name = _local(element)
    if name in ("p", "h3", "h4", "h5", "h6"):
        block = _paragraph_block(element, losses, source)
        return [block] if block is not None else []
    if name in ("ul", "ol"):
        return _list_block(element, losses, source)
    if name == "hr":
        return [ThematicBreak()]
    if name == "br":
        # A bare break is a line break wherever it sits - verse reads as
        # verse, not as an unsupported element. The block shape is the
        # one-break paragraph; the pipeline folds it into the flow.
        return [Paragraph(children=[Break()])]
    if name == "table":
        # The table's content drops with it, the docx reader's rule.
        losses.add("table", source)
        return []
    if name == "script":
        losses.add("script", source)
        return []
    if name in _MEDIA_ELEMENTS:
        losses.add("media", source)
        return []
    if name in ("img", "svg"):
        losses.add("image", source)
        return []
    losses.add("unknown-element", source)
    if depth + 1 >= _MAX_XHTML_DEPTH:
        words = "".join(element.itertext())
        return [Paragraph(children=[Text(words)])] if words.strip() else []
    blocks: list[Block] = []
    pending: list[Inline] = []
    joining = False

    def flush() -> None:
        if has_words(pending) or has_breaks(pending):
            blocks.append(Paragraph(children=list(pending)))
        pending.clear()

    for kind, payload in _content_stream(element, depth + 1):
        if kind == "text":
            pending.extend(_text_nodes(payload))
        elif _local(payload) == "br":
            # A block-level break joins the flow it sits in: the words
            # before and after it land in ONE paragraph, the break a real
            # line break - never a paragraph split, never a count.
            if has_words(pending) or has_breaks(pending) or not blocks:
                pending.append(Break())
            else:
                flush()
                joining = True
        else:
            flush()
            child_blocks = _block_nodes(payload, losses, source, depth + 1)
            if joining:
                joining = False
                child_blocks = _join_break(blocks, child_blocks)
            blocks.extend(child_blocks)
    flush()
    return blocks


def _chapter_scenes(
    body: Any, losses: LossLedger, source: str, taken_title: str
) -> _ChapterDocument:
    """One spine document as its status, chapter title candidate and scenes.

    The first Heading 1 names the chapter (D10: one document is one chapter;
    content before it is the first, untitled scene). Every later Heading 1
    and every Heading 2 opens a scene - an EMPTY Heading 2 the untitled
    scene among several (D7). Everything else lands in the open scene. When
    the toc already named the chapter, the document's own Heading 1 is
    prose instead - kept only when it differs from the toc's answer and
    carries more words than it, never repeating the title. A document with
    neither prose nor a heading element is a COVER (no chapter); an empty
    Heading 1 is EMPTY_HEADING and still opens its chapter under the title
    chain, the recorded round-trip boundary."""
    scenes: list[_SceneBuild] = []
    chapter_title = ""
    seen_heading = False
    current: _SceneBuild | None = None
    pending: list[Inline] = []
    joining = False

    def scene() -> _SceneBuild:
        nonlocal current
        if current is None:
            current = _SceneBuild("", explicit=False)
            scenes.append(current)
        return current

    def flush() -> None:
        nonlocal pending
        if has_words(pending) or has_breaks(pending):
            scene().blocks.append(Paragraph(children=pending))
        pending = []

    def open_scene(title: str) -> None:
        nonlocal current, joining
        flush()
        joining = False
        current = _SceneBuild(title, explicit=True)
        scenes.append(current)

    for kind, payload in _content_stream(body):
        if kind == "text":
            pending.extend(_text_nodes(payload))
            continue
        name = _local(payload)
        if name == "h1":
            heading = heading_text(_inline_nodes(payload, losses, source))
            joining = False
            if seen_heading:
                open_scene(heading)
            elif (
                taken_title
                and heading != taken_title
                and len(heading.split()) > len(taken_title.split())
            ):
                seen_heading = True
                flush()
                scene().blocks.append(Paragraph(children=[Text(heading)]))
            else:
                seen_heading = True
                chapter_title = heading
                flush()
        elif name == "h2":
            open_scene(heading_text(_inline_nodes(payload, losses, source)))
        elif name == "br":
            # A block-level break joins the flow it sits in (verse reads as
            # verse): the words before and after it land in ONE paragraph,
            # the break a real line break - never a paragraph split, never
            # a count.
            if has_words(pending) or has_breaks(pending) or not scene().blocks:
                pending.append(Break())
            else:
                flush()
                joining = True
        else:
            flush()
            child_blocks = _block_nodes(payload, losses, source)
            if joining:
                joining = False
                child_blocks = _join_break(scene().blocks, child_blocks)
            scene().blocks.extend(child_blocks)
    flush()
    if chapter_title or any(_scene_has_content(built) for built in scenes):
        status = _DocumentStatus.CHAPTER
    elif seen_heading:
        status = _DocumentStatus.EMPTY_HEADING
    else:
        status = _DocumentStatus.COVER
    return _ChapterDocument(status, chapter_title, scenes)


def read_epub(data: bytes, *, source_name: str = "") -> tuple[NovelArchive, list[LossWarning]]:
    """EPUB bytes as the hub archive plus the named losses (D10/D2/D9).

    The container pre-scans before anything opens the ZIP (container.py); the
    spine is the chapter order and each spine document with prose or a
    heading is one chapter, named by its toc/nav entry when one points at
    the document, else its own Heading 1, else the D9 chain's answer
    (dc:title, then the upload's file name stem, then the named untitled
    refusal). A spine document with no prose and no heading element (an
    image-only cover page) opens no chapter; its images stay the named
    image loss with the document as source. dc:creator and dc:language are
    present or absent, never invented - a language rides only when the hub's
    own tag grammar accepts it, an unusable one is omitted, not mangled, and
    the undetermined tag "und" reads as the absence it states. The
    spine's own non-content entries (a spined NCX, a spined image) are
    skipped without a count, and so is the nav document in the spine; a
    linear="no" XHTML CONTENT document is no chapter, but its leaving the
    reading order is counted - the book's words never vanish silently; the
    same counts a content document the spine never reaches; a spine that
    names no content document, or only dropped covers, refuses by name, an
    empty book is not the novel.
    Every expected read or parse failure of the open and the walk refuses as
    the named container error; nothing raw escapes."""
    infos = scan_zip(data)
    parts = read_xml_parts(data, infos, suffixes=_MARKUP_SUFFIXES)
    package_path = _package_path(parts)
    package_dir = posixpath.dirname(package_path)
    manifest, spine, metadata = _package_structure(_markup_part(parts, package_path), package_path)
    title = resolve_title(metadata.title, source_name)
    language = metadata.language.strip()
    if language.casefold() == _UNDETERMINED:
        # The writer's own absence statement (and any book that says the
        # same, in whatever case BCP-47 allows): the undetermined tag
        # imports no language - nothing is invented on the way back in.
        language = ""
    author = metadata.author.strip()
    toc_titles = _toc_titles(parts, manifest, package_dir)
    losses = LossLedger()
    chapters: list[ChapterFile] = []
    saw_content_document = False
    for ref in spine:
        item = manifest.get(ref.idref)
        if not ref.linear:
            # The reading order's own margin furniture (linear="no") is no
            # chapter - but a CONTENT document outside the reading order is
            # still the book's words: counted, never silent (the nav
            # document stays scaffolding).
            if (
                item is not None
                and item.media_type in _XHTML_MEDIA_TYPES
                and "nav" not in item.properties.split()
            ):
                path = _resolve_href(package_dir, item.href)
                if path:
                    losses.add("unknown-element", path)
            continue
        if item is None:
            raise ContainerRefusedError(
                ErrorCode.CONTAINER_INVALID,
                package_path,
                f"the spine names no manifest item: {ref.idref}",
            )
        if item.media_type not in _XHTML_MEDIA_TYPES:
            # A non-content spine entry (the NCX a sloppy writer spined, a
            # cover document): no chapter, no loss - the reading order
            # skips it, the way every reader does.
            continue
        if "nav" in item.properties.split():
            # The toc document in the spine is the book's own furniture,
            # not a chapter - skipped uncounted, the manifest loop's own
            # answer (M8).
            continue
        document_path = _resolve_href(package_dir, item.href)
        if not document_path:
            raise ContainerRefusedError(
                ErrorCode.CONTAINER_INVALID, item.href, "the manifest href names no document"
            )
        saw_content_document = True
        body = _document_body(_markup_part(parts, document_path), document_path)
        document = _chapter_scenes(body, losses, document_path, toc_titles.get(document_path) or "")
        if document.status is _DocumentStatus.COVER:
            continue
        sections = [
            (built.title, blocks_body(built.blocks))
            for built in document.scenes
            if _scene_has_content(built)
        ]
        chapters.append(
            ChapterFile(
                title=toc_titles.get(document_path) or document.title or title,
                position=len(chapters),
                body=join_scene_sequence(sections),
            )
        )
    if not chapters:
        reason = (
            "the spine names no content chapter - every content document is a cover page"
            if saw_content_document
            else "the spine names no content document - an empty book is not the novel"
        )
        raise ContainerRefusedError(ErrorCode.CONTAINER_INVALID, package_path, reason)
    spined = {ref.idref for ref in spine}
    for identifier, item in manifest.items():
        # A content document the spine never reaches is the one skip left -
        # counted, never silent (the nav document is the toc, not content).
        if identifier in spined or "nav" in item.properties.split():
            continue
        if item.media_type in _XHTML_MEDIA_TYPES:
            path = _resolve_href(package_dir, item.href)
            if path:
                losses.add("unknown-element", path)
    return (
        NovelArchive(
            title=title,
            author=author or None,
            language=language if is_language_tag(language) else None,
            chapters=chapters,
        ),
        losses.warnings(),
    )
