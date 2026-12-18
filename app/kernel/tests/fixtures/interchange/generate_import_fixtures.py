"""Generate the lossy DOCX fixture for the interchange import tests.

Run: uv run python app/kernel/tests/fixtures/interchange/generate_import_fixtures.py
Regenerates lossy.docx beside this script - structure is golden, bytes are
not (DOCX writers stamp times).

What the fixture is for: the import reader's loss inventory (design D2). It
carries one instance of every named loss class - a table, an inline image,
a real footnotes part, a real comments part, a tracked insertion and a
tracked deletion - plus the prose that survives them. python-docx has no
footnote, comment or revision API, so the generator does honest package
surgery: reference runs are injected into document.xml through python-docx's
own XML layer, and the footnotes/comments parts, their relationships and
their content-type overrides are added at the ZIP level, the way a word
processor writes them.
"""

from __future__ import annotations

import io
import struct
import zipfile
import zlib
from pathlib import Path
from typing import Any, cast

from docx import Document
from docx.oxml import (
    parse_xml,  # pyright: ignore[reportUnknownVariableType]
)
from docx.oxml.ns import nsdecls
from lxml import etree  # pyright: ignore[reportMissingTypeStubs, reportUnknownVariableType]  # no lxml stubs; the serialization surface is cast to Any, the kernel's convention

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_CONTENT_TYPES_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_FOOTNOTES_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes"
_COMMENTS_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"

FOOTNOTE_ID = 101
COMMENT_ID = 202
INS_ID = 303
DEL_ID = 304
REVISION_AUTHOR = "R. Revisor"
REVISION_DATE = "2026-12-17T10:00:00Z"
COMMENT_AUTHOR = "L. Lektor"

FOOTNOTES_PART = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f"<w:footnotes {nsdecls('w')}>"
    '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
    '<w:footnote w:type="continuationSeparator" w:id="0">'
    "<w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>"
    f'<w:footnote w:id="{FOOTNOTE_ID}"><w:p><w:r><w:t xml:space="preserve">'
    "Die erhaltene Fussnote.</w:t></w:r></w:p></w:footnote>"
    "</w:footnotes>"
).encode()

COMMENTS_PART = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f"<w:comments {nsdecls('w')}>"
    f'<w:comment w:id="{COMMENT_ID}" w:author="{COMMENT_AUTHOR}" '
    f'w:date="{REVISION_DATE}" w:initials="LL"><w:p><w:r><w:t xml:space="preserve">'
    "Der erhaltene Kommentar.</w:t></w:r></w:p></w:comment>"
    "</w:comments>"
).encode()


def _tiny_png() -> bytes:
    """One red pixel as a hand-built PNG: an image part without a binary artifact."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    pixels = zlib.compress(bytes([0, 255, 0, 0]))
    signature = bytes([0x89]) + b"PNG" + bytes([0x0D, 0x0A, 0x1A, 0x0A])
    return signature + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def _append_xml(paragraph: Any, xml: str) -> None:
    """One run-level fragment into a paragraph, through python-docx's own
    parser - the same element classes a Word file carries."""
    paragraph._p.append(parse_xml(xml))  # pyright: ignore[reportPrivateUsage]


def build() -> Path:
    document = Document()
    document.core_properties.title = "Verlustreich"
    document.add_heading("Kapitel eins", level=1)
    document.add_heading("Anfang", level=2)
    paragraph = document.add_paragraph("Echter Prosaabsatz.")
    # The footnote marker after the prose; the comment ranges over the words.
    _append_xml(
        paragraph,
        f'<w:r {nsdecls("w")}><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr>'
        f'<w:footnoteReference w:id="{FOOTNOTE_ID}"/></w:r>',
    )
    _append_xml(paragraph, f'<w:commentRangeStart {nsdecls("w")} w:id="{COMMENT_ID}"/>')
    _append_xml(paragraph, f'<w:commentRangeEnd {nsdecls("w")} w:id="{COMMENT_ID}"/>')
    _append_xml(
        paragraph,
        f'<w:r {nsdecls("w")}><w:rPr><w:rStyle w:val="CommentReference"/></w:rPr>'
        f'<w:commentReference w:id="{COMMENT_ID}"/></w:r>',
    )
    # The tracked changes: an insertion and a deletion in their own paragraph.
    revision = document.add_paragraph()
    _append_xml(
        revision,
        f'<w:ins {nsdecls("w")} w:id="{INS_ID}" w:author="{REVISION_AUTHOR}" '
        f'w:date="{REVISION_DATE}"><w:r><w:t xml:space="preserve">Eingeschoben</w:t></w:r></w:ins>',
    )
    _append_xml(
        revision,
        f'<w:del {nsdecls("w")} w:id="{DEL_ID}" w:author="{REVISION_AUTHOR}" '
        f'w:date="{REVISION_DATE}"><w:r><w:delText xml:space="preserve">Gestrichen</w:delText>'
        "</w:r></w:del>",
    )
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Zelle"
    document.add_picture(io.BytesIO(_tiny_png()))

    buffer = io.BytesIO()
    document.save(buffer)
    target = Path(__file__).with_name("lossy.docx")
    _add_parts(buffer.getvalue(), target)
    return target


def _add_parts(package: bytes, target: Path) -> None:
    """The footnotes and comments parts into the saved package, with the
    relationships and content-type overrides that make them real."""
    overrides = [
        (
            "/word/footnotes.xml",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
        ),
        (
            "/word/comments.xml",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml",
        ),
    ]
    relationships = [
        ("rIdFootnotes900", _FOOTNOTES_TYPE, "footnotes.xml"),
        ("rIdComments901", _COMMENTS_TYPE, "comments.xml"),
    ]
    with zipfile.ZipFile(io.BytesIO(package)) as source:
        entries = {info.filename: source.read(info) for info in source.infolist()}
    content_types = cast("Any", parse_xml(entries["[Content_Types].xml"]))
    for part_name, content_type in overrides:
        override = parse_xml(
            f'<Override xmlns="{_CONTENT_TYPES_NS}" PartName="{part_name}" '
            f'ContentType="{content_type}"/>'
        )
        content_types.append(override)
    entries["[Content_Types].xml"] = _serialize(content_types)
    rels = cast("Any", parse_xml(entries["word/_rels/document.xml.rels"]))
    for rel_id, rel_type, rel_target in relationships:
        rels.append(
            parse_xml(
                f'<Relationship xmlns="{_RELS_NS}" Id="{rel_id}" Type="{rel_type}" '
                f'Target="{rel_target}"/>'
            )
        )
    entries["word/_rels/document.xml.rels"] = _serialize(rels)
    entries["word/footnotes.xml"] = FOOTNOTES_PART
    entries["word/comments.xml"] = COMMENTS_PART
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, data in entries.items():
            bundle.writestr(name, data)


def _serialize(element: Any) -> bytes:
    return cast("Any", etree).tostring(
        element, xml_declaration=True, encoding="UTF-8", standalone=True
    )


if __name__ == "__main__":
    print(build())
