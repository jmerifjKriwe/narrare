"""Foreign container safety: the pre-scan, format sniffing and the hardened
XML parser every foreign-format converter shares (design: Affected surfaces,
"converters pre-scan container entries before any library opens the
container").

A foreign container is opened by its converter's library (python-docx now,
ePub/Scrivener readers later), which trusts the container far more than the
interchange ever should: an un-scanned 20 MB ZIP can expand far past memory,
carry traversal entry names, encrypted entries or an entity-expansion DTD.
The pre-scan runs on the raw bytes BEFORE any library opens the container,
and every refusal is a named ErrorCode the surfaces localize. The Narrare
archive path keeps its own transport guard (tree.py) — the native format is
the one container the interchange itself defined; this module serves the
foreign converters. Both reuse the same size cap, MAX_UNCOMPRESSED_BYTES —
no second registry, no second store.

XML the interchange reads itself parses through safe_xml_parser (entities
never resolve, no DTD load, no network). python-docx's own parser is safe by
construction the same way (docx/oxml/parser.py: resolve_entities=False), so
parts only python-docx reads need no second gate; a part that declares an
internal DTD with ENTITY definitions is refused outright — entity text would
silently vanish from the prose, and a named refusal beats a silent one
(design D2).
"""

from __future__ import annotations

import io
import zipfile
import zlib
from pathlib import PurePosixPath
from typing import Any, cast

from lxml import etree  # pyright: ignore[reportMissingTypeStubs, reportUnknownVariableType]  # no lxml stubs; the XML surfaces are cast to Any at this site, the writer's own convention

from app.kernel.errors import ErrorCode
from app.kernel.interchange.format import METADATA_NAME
from app.kernel.interchange.report import ARCHIVE
from app.kernel.interchange.tree import MAX_UNCOMPRESSED_BYTES

__all__ = [
    "ARCHIVE_FORMAT",
    "DOCX_FORMAT",
    "EPUB_FORMAT",
    "MAX_CONTAINER_ENTRIES",
    "MAX_UNCOMPRESSED_BYTES",
    "ContainerRefusedError",
    "parse_xml_part",
    "read_xml_parts",
    "safe_xml_parser",
    "scan_zip",
    "sniff_format",
]

ARCHIVE_FORMAT = "archive"
"""The Narrare archive: the format's own metadata.json at the ZIP root."""

DOCX_FORMAT = "docx"
"""A Word package: the OPC content types and the main document part."""

EPUB_FORMAT = "epub"
"""An EPUB book: the OCF's container document, or a root mimetype entry
carrying the EPUB media type."""

_DOCX_MARKERS = ("[Content_Types].xml", "word/document.xml")
"""The entry names a DOCX carries; both must be present, never one alone."""

MAX_CONTAINER_ENTRIES = 10_000
"""The most entries one foreign container may carry.

A genuine manuscript holds tens of parts; ten thousand bounds the pre-scan's
own loop and any converter's walk without coming near a real book.
"""

_ENTITY_DECLARATION = b"<!ENTITY"
_DOCTYPE_DECLARATION = b"<!DOCTYPE"
"""The byte markers of an internal DTD with entity definitions.

Checked on the raw part bytes, in every encoding an XML declaration can
name (see _ENTITY_MARKERS below): XML syntax is case-sensitive and both
declarations are uppercase, so a genuine Word part (which never carries a
DTD) cannot trip this and an expansion attempt cannot hide from it.
"""

_ENTITY_MARKERS: tuple[tuple[bytes, bytes], ...] = (
    (_DOCTYPE_DECLARATION, _ENTITY_DECLARATION),
    ("<!DOCTYPE".encode("utf-16-le"), "<!ENTITY".encode("utf-16-le")),
    ("<!DOCTYPE".encode("utf-16-be"), "<!ENTITY".encode("utf-16-be")),
)
"""Each marker pair in the encodings XML actually uses: the declaration can
name UTF-8 (ASCII-superset, so the plain bytes show) or UTF-16, whose
code units interleave null bytes with the letters — the pair hides there
unless the gate reads the declared encoding. A UTF-16 pair cannot occur
inside a genuine UTF-8 part, and vice versa, so no honest part trips a
foreign encoding's search."""


def _declares_entity_dtd(payload: bytes) -> bool:
    """True when the part declares an internal DTD with entities, in the
    encoding its XML declaration names: the gate reads UTF-8 and UTF-16
    parts alike."""
    return any(doctype in payload and entity in payload for doctype, entity in _ENTITY_MARKERS)


class ContainerRefusedError(Exception):
    """A foreign container the interchange refuses before its library opens it.

    Carries the stable ErrorCode the surface localizes, the entry or part the
    refusal is about (the report's ARCHIVE marker when no single one is), and
    the technical reason for logs and tests. The service translates it into
    the writing capability's coded 422, one sentence per code in de/en/fr.
    """

    def __init__(self, code: ErrorCode, file: str, reason: str) -> None:
        self.code = code
        self.file = file
        self.reason = reason
        super().__init__(f"{file}: {reason}")


def safe_xml_parser() -> Any:
    """The parser for XML the interchange reads itself: entities never resolve,
    no DTD is loaded, no network is touched."""
    return cast("Any", etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))  # pyright: ignore[reportUnknownMemberType]


_XML_SYNTAX_ERROR = cast("Any", etree.XMLSyntaxError)  # pyright: ignore[reportUnknownMemberType]
"""lxml's parse-failure class, as Any: no stubs, one alias, two readers."""


def parse_xml_part(data: bytes, name: str) -> Any:
    """One package part as an lxml element, parsed entity-safe.

    A parse failure is the container's fault and refuses by name — a part
    the inventory cannot read is not a part the import can honor.
    """
    try:
        return cast("Any", etree.fromstring(data, safe_xml_parser()))  # pyright: ignore[reportUnknownMemberType]
    except _XML_SYNTAX_ERROR as error:
        raise ContainerRefusedError(
            ErrorCode.CONTAINER_INVALID, name, f"the XML part is unreadable: {error}"
        ) from None


def scan_zip(data: bytes) -> list[zipfile.ZipInfo]:
    """The foreign container's file entries, refusing what no converter may open.

    Runs on the raw bytes before any library sees the container: entry names
    (absolute paths, ``..`` and backslash traversal refuse — a foreign
    container is never skipped past, it is refused by name), the entry count,
    the encrypted flag, and the entries' declared sizes against
    MAX_UNCOMPRESSED_BYTES — the same cap the archive transport bounds its
    reads with. Nothing is decompressed here: a lying header cannot turn the
    scan itself into an allocation.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            declared_infos = bundle.infolist()
    except (zipfile.BadZipFile, NotImplementedError, UnicodeDecodeError) as error:
        raise ContainerRefusedError(
            ErrorCode.CONTAINER_INVALID, ARCHIVE, f"not a readable ZIP container: {error}"
        ) from None
    # The entry bound counts DIRECTORIES too: entries are entries, and a
    # container padded past the bound with nameless folders refuses before
    # any converter walks what remains.
    if len(declared_infos) > MAX_CONTAINER_ENTRIES:
        raise ContainerRefusedError(
            ErrorCode.CONTAINER_OVERSIZED,
            ARCHIVE,
            f"the container holds {len(declared_infos)} entries "
            f"— at most {MAX_CONTAINER_ENTRIES} are read",
        )
    infos = [info for info in declared_infos if not info.is_dir()]
    for info in infos:
        name = info.filename
        parts = PurePosixPath(name).parts
        if "\\" in name:
            raise ContainerRefusedError(
                ErrorCode.CONTAINER_INVALID,
                name,
                "the entry name carries a backslash path separator",
            )
        if not parts or parts[0] == "/" or ".." in parts:
            raise ContainerRefusedError(
                ErrorCode.CONTAINER_INVALID, name, "the entry name leaves the container root"
            )
        if info.flag_bits & 0x1:
            raise ContainerRefusedError(
                ErrorCode.CONTAINER_ENCRYPTED, name, "the entry is encrypted"
            )
    if len(infos) > MAX_CONTAINER_ENTRIES:
        raise ContainerRefusedError(
            ErrorCode.CONTAINER_OVERSIZED,
            ARCHIVE,
            f"the container holds {len(infos)} entries — at most {MAX_CONTAINER_ENTRIES} are read",
        )
    declared = 0
    for info in infos:
        declared += info.file_size
        if declared > MAX_UNCOMPRESSED_BYTES:
            raise ContainerRefusedError(
                ErrorCode.CONTAINER_OVERSIZED,
                info.filename,
                f"the container expands to more than {MAX_UNCOMPRESSED_BYTES} bytes",
            )
    return infos


def read_xml_parts(
    data: bytes,
    infos: list[zipfile.ZipInfo],
    suffixes: tuple[str, ...] = (".xml", ".rels"),
) -> dict[str, bytes]:
    """Every markup part's bytes, gated: an internal entity DTD refuses by name.

    The gate runs before the converter's library opens the container, so even
    the parts only that library reads have been checked for the one XML shape
    that could hide an expansion. Reads are bounded by what is left of the
    uncompressed cap — the same budget discipline the archive transport uses.
    `suffixes` names the markup extensions the caller's format lifts: the
    OPC's default here, the ePub reader's wider list (package, content
    documents, toc) at its own call — media and stylesheets stay unread,
    the spine never walks them.
    """
    parts: dict[str, bytes] = {}
    remaining = MAX_UNCOMPRESSED_BYTES
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            for info in infos:
                name = info.filename
                if not name.lower().endswith(suffixes):
                    continue
                try:
                    with bundle.open(info) as handle:
                        payload = handle.read(remaining + 1)
                except (
                    zipfile.BadZipFile,
                    RuntimeError,
                    NotImplementedError,
                    zlib.error,
                    EOFError,
                ) as error:
                    # The read failures a damaged or lying entry raises: a
                    # broken local header, an encrypted entry (password
                    # required), an unsupported compression method, a
                    # damaged or truncated deflate stream. The scan passed
                    # the central directory; the entry itself is the file's
                    # fault, and it refuses by name like any other.
                    raise ContainerRefusedError(
                        ErrorCode.CONTAINER_INVALID, name, f"the entry is unreadable: {error}"
                    ) from None
                if len(payload) > remaining:
                    raise ContainerRefusedError(
                        ErrorCode.CONTAINER_OVERSIZED,
                        name,
                        f"the container expands to more than {MAX_UNCOMPRESSED_BYTES} bytes",
                    )
                remaining -= len(payload)
                if _declares_entity_dtd(payload):
                    raise ContainerRefusedError(
                        ErrorCode.ENTITY_UNSAFE,
                        name,
                        "the part declares an internal DTD with entities",
                    )
                parts[name] = payload
    except (zipfile.BadZipFile, NotImplementedError, UnicodeDecodeError) as error:
        raise ContainerRefusedError(
            ErrorCode.CONTAINER_INVALID, ARCHIVE, f"not a readable ZIP container: {error}"
        ) from None
    return parts


_MERGE_DIRECTORIES = ("chapters", "kb")
"""The only directories the archive format's surface reads (tree.py): a
bare merge is a ZIP whose every file lives there."""


def _is_bare_merge(names: set[str]) -> bool:
    """A native metadata-optional merge: every file a chapters/*.md or
    kb/*.md, no metadata.json. The format's own merge shape — the metadata
    is optional on the merge path (parsing reads novel metadata only when
    the index is there), so content-based detection must not turn a native
    merge into a foreign file."""
    files = {name for name in names if not name.endswith("/")}
    if not files:
        return False
    for name in files:
        parts = PurePosixPath(name).parts
        if len(parts) != 2 or parts[0] not in _MERGE_DIRECTORIES or not parts[1].endswith(".md"):
            return False
    return True


_EPUB_MIME = b"application/epub+zip"
"""The mimetype entry's content that names an EPUB - the media type the OCF
requires, read from the entry itself, never assumed from a name."""


def _is_epub(data: bytes, names: set[str]) -> bool:
    """The EPUB signature by content: the OCF's container document (no other
    format carried here names META-INF/container.xml), or a root mimetype
    entry whose content is the EPUB media type. The mimetype read is bounded
    - the entry is a fixed short string, so a lying header decompresses 64
    bytes, never its claim, and a header claiming past the cap refuses by
    name before anything reads. A mimetype read that fails - a damaged or
    locked entry - stays silent, and only the OCF signal may still speak."""
    if "META-INF/container.xml" in names:
        return True
    if "mimetype" not in names:
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            info = bundle.getinfo("mimetype")
            if info.file_size > MAX_UNCOMPRESSED_BYTES:
                raise ContainerRefusedError(
                    ErrorCode.CONTAINER_OVERSIZED,
                    "mimetype",
                    f"the entry declares more than {MAX_UNCOMPRESSED_BYTES} bytes",
                )
            with bundle.open(info) as handle:
                return handle.read(64).strip() == _EPUB_MIME
    except zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error, EOFError:
        return False


def sniff_format(data: bytes) -> str:
    """The upload's format by content, never by its name or extension.

    A ZIP with the archive format's metadata.json at the root is a Narrare
    archive, and so is a ZIP holding only the metadata-optional merge
    surface (chapters/*.md, kb/*.md); a ZIP carrying the OPC content types
    and the Word main document is a DOCX; a ZIP with the OCF's container
    document, or with a root mimetype entry carrying the EPUB media type,
    is an EPUB; anything else — not a ZIP at all, or a ZIP with none of the
    signatures — refuses as an unknown format: bytes the read cannot
    classify are named, never guessed. Entry NAMES are content, never the
    upload's own name; encryption only ever covers an entry's bytes, never
    the central directory, so the signature read is safe on encrypted
    containers too.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            names = set(bundle.namelist())
    except zipfile.BadZipFile, NotImplementedError, UnicodeDecodeError:
        raise ContainerRefusedError(
            ErrorCode.FORMAT_UNKNOWN, ARCHIVE, "the upload is not a readable ZIP container"
        ) from None
    if METADATA_NAME in names or _is_bare_merge(names):
        return ARCHIVE_FORMAT
    if all(marker in names for marker in _DOCX_MARKERS):
        return DOCX_FORMAT
    if _is_epub(data, names):
        return EPUB_FORMAT
    raise ContainerRefusedError(
        ErrorCode.FORMAT_UNKNOWN,
        ARCHIVE,
        "neither a Narrare archive (metadata.json or a bare chapters//kb merge), "
        "a DOCX ([Content_Types].xml + word/document.xml), nor an EPUB "
        "(META-INF/container.xml or a root mimetype carrying application/epub+zip)",
    )
