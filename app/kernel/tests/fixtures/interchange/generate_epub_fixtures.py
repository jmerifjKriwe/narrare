"""Generate the ePub import fixtures for the interchange reader tests.

Run: uv run python app/kernel/tests/fixtures/interchange/generate_epub_fixtures.py
Regenerates the six committed EPUBs beside this script - structure is
golden, bytes are not (ZIP entries carry no wall clock here, but the point
stands: these files are inputs, never artifacts of the reader under test).

What each fixture is for (design D10/D2/D9):

- reordered-nav.epub  the D10 decision: spine order is the chapter order,
  the nav lists the same chapters in a DIFFERENT order, and the nav titles
  differ from the documents' own Heading 1s - the toc names the chapters
  when present, the spine fixes their order, and the NCX (titles in spine
  order) must not outrank the EPUB3 nav. Chapter prose carries the named
  XHTML entities (&nbsp; &mdash;), the whole subset, an empty Heading 2
  (the untitled scene among several) and a second Heading 1 that is a
  scene split, never a second chapter.
- toc-less.epub       no nav, no NCX: the chapter titles come from the
  documents' Heading 1s, and a document without one falls to the D9 chain
  (the novel title answers).
- metadata-poor.epub  no dc:title, no dc:creator, no dc:language - the D9
  stem case (the upload's file name names the novel) and the empty-string
  counts-as-absent rule.
- losses.epub         one instance of every named ePub loss class - an
  image, an SVG graphic (an image), a script, a table (whose text drops
  with it), audio (media) - plus an anchor and a blockquote with and
  without paragraph children (the aggregate's words still land, bare
  quoted text included) and a span (the transparent wrapper).
- cover-page.epub     the spine opens with an image-only cover document
  the nav names "Cover", followed by the real first chapter: the cover is
  no chapter, and its image is the named loss with the part as source.
- hostile.epub        a valid book whose one entry declares far more
  uncompressed bytes than the cap allows while staying tiny compressed:
  the pre-scan refuses before any library opens the container, and the
  compressed upload cap never fired.

The EPUBs are hand-built at the ZIP level (mimetype first and stored, the
OCF's rule) rather than written with ebooklib: the reader must honor the
OCF/OPF/NCX structure, not one library's writer habits, and only hand
building gives the lying header the hostile fixture needs.
"""

from __future__ import annotations

import io
import struct
import zipfile
from pathlib import Path

FIXTURES = Path(__file__).parent

MIMETYPE = b"application/epub+zip"


def _container(opf: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="' + opf + '"'
        ' media-type="application/oebps-package+xml"/></rootfiles></container>'
    ).encode()


_XHTML_HEAD = (
    '<?xml version="1.0" encoding="utf-8"?>'
    "<!DOCTYPE html>"
    '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="de" lang="de">'
    "<head><title>Roman</title></head><body>"
)
_XHTML_TAIL = "</body></html>"


def _chapter(title: str, body: str) -> bytes:
    heading = f"<h1>{title}</h1>" if title else ""
    return (_XHTML_HEAD + heading + body + _XHTML_TAIL).encode()


def _package(metadata: str, manifest: str, spine: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0"'
        ' unique-identifier="bookid">'
        f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">{metadata}</metadata>'
        f"<manifest>{manifest}</manifest>"
        f"<spine>{spine}</spine>"
        "</package>"
    ).encode()


def _nav(items: list[tuple[str, str]]) -> bytes:
    entries = "".join(f'<li><a href="{href}">{text}</a></li>' for text, href in items)
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        "<!DOCTYPE html>"
        '<html xmlns="http://www.w3.org/1999/xhtml"'
        ' xmlns:epub="http://www.idpf.org/2007/ops">'
        "<head><title>Inhalt</title></head><body>"
        '<nav epub:type="toc" id="toc">'
        f"<ol>{entries}</ol>"
        "</nav></body></html>"
    ).encode()


def _ncx(title: str, items: list[tuple[str, str]]) -> bytes:
    points = "".join(
        f'<navPoint id="np{index}" playOrder="{index}">'
        f"<navLabel><text>{text}</text></navLabel>"
        f'<content src="{href}"/></navPoint>'
        for index, (text, href) in enumerate(items, start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        '<head><meta name="dtb:uid"'
        ' content="urn:uuid:057dfc92-4a27-4b62-9c86-7d7f2d4d1b35"/></head>'
        f"<docTitle><text>{title}</text></docTitle>"
        f"<navMap>{points}</navMap>"
        "</ncx>"
    ).encode()


def _zip(entries: list[tuple[str, bytes]]) -> bytes:
    """The entries as the OCF requires: the mimetype first and stored."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            bundle.writestr(info, data)
    return buffer.getvalue()


def _write(name: str, data: bytes) -> None:
    (FIXTURES / name).write_bytes(data)


# -- reordered-nav.epub: the D10 fixture --

opf_path = "EPUB/content.opf"

_CH_ONE = _chapter(
    "Das erste Kapitel",
    "<p>Auftrag&nbsp;und ein Strich &mdash; dazu &amp; noch mehr Zeug.</p>"
    "<h2>Szene eins</h2>"
    "<p>Hallo <em>kursiv</em> und <strong>fett</strong> und Zeile zwei.<br/>Weiter.</p>"
    "<ul><li>eins</li><li>zwei</li></ul>"
    '<ol start="3"><li>dritens</li><li>viertens</li></ol>'
    "<hr/><p>Nach dem Umbruch.</p>",
)
_CH_TWO = _chapter(
    "Das zweite Kapitel",
    "<p>Der unbetitelte Anfang der Szene.</p>"
    "<h2>Benannte Szene</h2><p>Die benannte Szene.</p>"
    "<h2></h2><p>Die unbetitelte Szene.</p>"
    "<h1>Ein zweiter Titel im Dokument</h1><p>Nur eine Szene, kein Kapitel.</p>",
)
_CH_THREE = _chapter(
    "Das dritte Kapitel",
    "<h2>Schluss</h2><p>Die letzte Szene.</p>",
)
_NAV_ORDER = [
    ("Dritter Akt", "ch-three.xhtml#ende"),
    ("Erster Akt", "ch-one.xhtml#anfang"),
    ("Zweiter Akt", "ch-two.xhtml#szene"),
]
_SPINE_ORDER = [
    ("Das erste Kapitel", "ch-one.xhtml"),
    ("Das zweite Kapitel", "ch-two.xhtml"),
    ("Das dritte Kapitel", "ch-three.xhtml"),
]
_METADATA_FULL = (
    "<dc:title>Spine- und Nav-Reihenfolge</dc:title>"
    "<dc:creator>U. Urheber</dc:creator>"
    "<dc:language>de</dc:language>"
)
_MANIFEST_THREE = (
    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
    '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
    '<item id="c1" href="ch-one.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="c2" href="ch-two.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="c3" href="ch-three.xhtml" media-type="application/xhtml+xml"/>'
)
_SPINE_THREE = '<itemref idref="c1"/><itemref idref="c2"/><itemref idref="c3"/>'

_write(
    "reordered-nav.epub",
    _zip(
        [
            ("mimetype", MIMETYPE),
            ("META-INF/container.xml", _container(opf_path)),
            ("EPUB/content.opf", _package(_METADATA_FULL, _MANIFEST_THREE, _SPINE_THREE)),
            ("EPUB/nav.xhtml", _nav(_NAV_ORDER)),
            ("EPUB/toc.ncx", _ncx("Spine- und Nav-Reihenfolge", _SPINE_ORDER)),
            ("EPUB/ch-one.xhtml", _CH_ONE),
            ("EPUB/ch-two.xhtml", _CH_TWO),
            ("EPUB/ch-three.xhtml", _CH_THREE),
        ]
    ),
)

# -- toc-less.epub: no nav, no NCX --

opf_path = "OEBPS/content.opf"

_CH_A = _chapter("Offenes Thema", "<p>Die erste Szene des ersten Kapitels.</p>")
_CH_B = _chapter("", "<p>Ein Dokument ohne eigene Überschrift.</p>")
_METADATA_TOCLESS = "<dc:title>Der Zopf</dc:title><dc:language>de</dc:language>"
_MANIFEST_TWO = (
    '<item id="c1" href="teil-eins.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="c2" href="teil-zwei.xhtml" media-type="application/xhtml+xml"/>'
)
_SPINE_TWO = '<itemref idref="c1"/><itemref idref="c2"/>'
_MANIFEST_ONE = '<item id="c1" href="kapitel.xhtml" media-type="application/xhtml+xml"/>'
_write(
    "toc-less.epub",
    _zip(
        [
            ("mimetype", MIMETYPE),
            ("META-INF/container.xml", _container(opf_path)),
            (
                "OEBPS/content.opf",
                _package(_METADATA_TOCLESS, _MANIFEST_TWO, _SPINE_TWO),
            ),
            ("OEBPS/teil-eins.xhtml", _CH_A),
            ("OEBPS/teil-zwei.xhtml", _CH_B),
        ]
    ),
)

# -- metadata-poor.epub: the D9 stem case --

opf_path = "EPUB/content.opf"

_CH_P = _chapter("Einziges Kapitel", "<p>Nur Prosa, kein Titel im Paket.</p>")
_write(
    "metadata-poor.epub",
    _zip(
        [
            ("mimetype", MIMETYPE),
            ("META-INF/container.xml", _container(opf_path)),
            (
                "EPUB/content.opf",
                _package("", _MANIFEST_ONE, '<itemref idref="c1"/>'),
            ),
            ("EPUB/kapitel.xhtml", _CH_P),
        ]
    ),
)

# -- losses.epub: one instance of every named ePub loss class --

opf_path = "EPUB/content.opf"

_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108020000009077"
    "53de0000000c4944415408d763f8cfc000000301010018dd8db00000000049454e44ae426082"
)
_CH_L = _chapter(
    "Verlustreich",
    "<p>Die Prosa steht.</p>"
    '<p>Ein Bild <img src="bilder/fleck.png" alt="Fleck"/> und danach geht es weiter.</p>'
    "<p>Ein Stueck Grafik "
    '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1">'
    "<rect/></svg> hinter der Grafik.</p>"
    "<script>window.alert('Skripttext');</script>"
    "<table><tr><th>Kopf</th><td>Zelltext</td></tr></table>"
    '<audio src="ton.mp3"/>'
    "<blockquote><p>Zitierte Worte bleiben.</p></blockquote>"
    "<blockquote>Direkt zitierte Worte.</blockquote>"
    "<p>Ein <span>Span</span> verschwindet als WortContainer nicht.</p>"
    '<p><a href="https://example.org">Ein Link mit Worten</a> und danach weiter.</p>',
)
_write(
    "losses.epub",
    _zip(
        [
            ("mimetype", MIMETYPE),
            ("META-INF/container.xml", _container(opf_path)),
            (
                "EPUB/content.opf",
                _package(
                    "<dc:title>Verlustreich</dc:title>",
                    '<item id="c1" href="kapitel.xhtml" media-type="application/xhtml+xml"/>'
                    '<item id="img1" href="bilder/fleck.png" media-type="image/png"/>',
                    '<itemref idref="c1"/>',
                ),
            ),
            ("EPUB/kapitel.xhtml", _CH_L),
            ("EPUB/bilder/fleck.png", _PNG),
            ("EPUB/stil.css", b"body { font-family: serif }"),
        ]
    ),
)

# -- cover-page.epub: an image-only cover spine document is no chapter --

opf_path = "EPUB/content.opf"

_COVER_PAGE = _chapter("", '<img src="cover.png" alt="Cover"/>')
_CH_COVER_AFTER = _chapter("Kapitel eins", "<p>Nach dem Cover beginnt die Geschichte.</p>")
_NAV_COVER = [("Cover", "cover.xhtml"), ("Kapitel eins", "chapter.xhtml")]
_MANIFEST_COVER = (
    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
    '<item id="cover" href="cover.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="c1" href="chapter.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="cover-img" href="cover.png" media-type="image/png"/>'
)
_SPINE_COVER = '<itemref idref="cover"/><itemref idref="c1"/>'
_write(
    "cover-page.epub",
    _zip(
        [
            ("mimetype", MIMETYPE),
            ("META-INF/container.xml", _container(opf_path)),
            (
                "EPUB/content.opf",
                _package(
                    "<dc:title>Mit Cover</dc:title><dc:language>de</dc:language>",
                    _MANIFEST_COVER,
                    _SPINE_COVER,
                ),
            ),
            ("EPUB/nav.xhtml", _nav(_NAV_COVER)),
            ("EPUB/cover.xhtml", _COVER_PAGE),
            ("EPUB/chapter.xhtml", _CH_COVER_AFTER),
            ("EPUB/cover.png", _PNG),
        ]
    ),
)

# -- hostile.epub: the tiny-compressed, huge-declared entry --

opf_path = "EPUB/content.opf"

_CH_H = _chapter("Kapitel", "<p>Die Prosa.</p>")
hostile = bytearray(
    _zip(
        [
            ("mimetype", MIMETYPE),
            ("META-INF/container.xml", _container(opf_path)),
            (
                "EPUB/content.opf",
                _package(
                    "<dc:title>Feindlich</dc:title>",
                    '<item id="c1" href="kapitel.xhtml" media-type="application/xhtml+xml"/>',
                    '<itemref idref="c1"/>',
                ),
            ),
            ("EPUB/kapitel.xhtml", _CH_H),
            ("EPUB/bombe.bin", b"x" * 40),
        ]
    )
)
# The central directory's declared uncompressed size lies: one entry claims
# far past the cap while its compressed bytes stay tiny.
central = hostile.find(b"PK\x01\x02")
while central >= 0:
    name_length = struct.unpack_from("<H", hostile, central + 28)[0]
    name = bytes(hostile[central + 46 : central + 46 + name_length])
    if name == b"EPUB/bombe.bin":
        struct.pack_into("<I", hostile, central + 24, 200_000_000)
        break
    central = hostile.find(b"PK\x01\x02", central + 4)
else:
    raise SystemExit("the hostile entry was never patched")
_write("hostile.epub", bytes(hostile))

print("fixtures written:", sorted(p.name for p in FIXTURES.glob("*.epub")))
