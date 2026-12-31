"""The interchange format's contract: one archive, two transports, no drift.

These tests pin what Tasks 3-5 build on: the round trip out of and back into
the format is byte-identical, a directory and a ZIP of the same files parse
into the same archive, bare hand-written Markdown falls back to documented
defaults, malformed frontmatter names the offending file, serialization is
deterministic (slug rule, zero-padded positions, `metadata.json` first), and
relations ride `metadata.json` as `from`/`type`/`to`/`note?`.
"""

import io
import json
import struct
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from app.kernel.interchange import (
    ArchiveError,
    ChapterFile,
    EntityFile,
    NovelArchive,
    RelationEdge,
    open_directory,
    open_zip,
    parse_archive,
    serialize_archive,
    write_directory,
    zip_bytes,
)
from app.kernel.interchange.tree import MAX_UNCOMPRESSED_BYTES

_CHAPTER_ID = UUID("0f0e8d4a-7b3c-4d5e-8f90-1a2b3c4d5e6f")
_ENTITY_ID = UUID("a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d")
_UPDATED = datetime(2026, 1, 15, 12, 30, tzinfo=UTC)


def _archive() -> NovelArchive:
    """A small but complete archive: unicode, colons, ids, notes, empty lists.

    `file` and `indexed_position` ride on chapters and entities because the
    round trip below compares a *parsed* archive: parse stamps the paths it
    read from and the index positions the metadata lent, and serialize must
    forget both again (byte-identical files, no provenance in the format).
    """
    return NovelArchive(
        title="Der Wanderer",
        author="E. A. Guest",
        genre="Fantasy",
        blurb="Ein Roman über Wege.",
        language="de",
        chapters=[
            ChapterFile(
                title="Ankunft: Am Tor",
                position=1,
                body="Der Regen hörte auf.\n",
                id=_CHAPTER_ID,
                updated=_UPDATED,
                file="chapters/01-ankunft-am-tor.md",
                indexed_position=1,
            ),
            ChapterFile(
                title="Der Pfad",
                position=2,
                body="Zweiter Teil ohne id.",
                file="chapters/02-der-pfad.md",
                indexed_position=2,
            ),
            ChapterFile(
                title="",
                position=3,
                body="Ohne Titel.\n",
                file="chapters/03-untitled.md",
                indexed_position=3,
            ),
        ],
        # Parse returns entities in kb-filename order: emile-zola, mira, unbenannt.
        entities=[
            EntityFile(
                name="Émile Zola",
                type="character",
                aliases=[],
                tags=[],
                body="Schriftsteller.",
                id=_ENTITY_ID,
                updated=_UPDATED,
                file="kb/emile-zola.md",
            ),
            EntityFile(
                name="Mira",
                type="character",
                aliases=["Die Wanderin"],
                tags=["protagonist"],
                body="## Beschreibung\nJung.\n",
                file="kb/mira.md",
            ),
            EntityFile(
                name="Unbenannt",
                type="generic",
                aliases=[],
                tags=[],
                body="Ohne Namen.",
                file="kb/unbenannt.md",
            ),
        ],
        relations=[
            RelationEdge(
                from_name="Mira", relation_type="knows", to_name="Émile Zola", note="aus Briefen"
            ),
            RelationEdge(from_name="Émile Zola", relation_type="mentors", to_name="Mira"),
        ],
    )


def test_round_trip_is_byte_identical(tmp_path: Path) -> None:
    """Write, read back, serialize again: same bytes, same archive."""
    files = serialize_archive(_archive())
    target = tmp_path / "archive"
    write_directory(target, files)

    parsed = parse_archive(open_directory(target))
    assert parsed == _archive()

    files_again = serialize_archive(parsed)
    assert files_again == files
    assert next(iter(files_again)) == "metadata.json"


def test_zip_and_directory_parse_identically(tmp_path: Path) -> None:
    """The transport is invisible: ZIP bytes and a directory parse the same."""
    files = serialize_archive(_archive())
    assert zip_bytes(files) == zip_bytes(files)

    write_directory(tmp_path / "dir", files)
    from_directory = parse_archive(open_directory(tmp_path / "dir"))
    from_zip = parse_archive(open_zip(zip_bytes(files)))
    assert from_zip == from_directory


def test_bare_md_without_frontmatter_uses_defaults() -> None:
    """A hand-dropped file needs nothing: stem as title, appearance order, generic."""
    files = {
        "chapters/the-quest.md": b"Ein Kapitel ohne Frontmatter.\n",
        "kb/wizard.md": b"## Beschreibung\nEin alter Zauberer.\n",
    }

    parsed = parse_archive(open_zip(zip_bytes(files)))

    assert parsed.title == ""
    assert parsed.author is None and parsed.genre is None
    assert parsed.blurb is None and parsed.language is None
    assert parsed.relations == []
    assert parsed.chapters == [
        ChapterFile(
            title="the quest",
            position=1,
            body="Ein Kapitel ohne Frontmatter.\n",
            file="chapters/the-quest.md",
            # No metadata.json, no index: the position rides on appearance.
            indexed_position=None,
        )
    ]
    assert parsed.entities == [
        EntityFile(
            name="wizard",
            type="generic",
            aliases=[],
            tags=[],
            body="## Beschreibung\nEin alter Zauberer.\n",
            file="kb/wizard.md",
        )
    ]


def test_metadata_index_lends_its_position() -> None:
    """A file without a frontmatter position takes the index's; with one, the
    frontmatter wins and the disagreement is visible as provenance."""
    files = {
        "metadata.json": (
            b'{"title": "X", "chapters": ['
            b'{"file": "chapters/indexed.md", "position": 4},'
            b'{"file": "chapters/disputed.md", "position": 4}]}'
        ),
        "chapters/indexed.md": b"Kein Frontmatter-Position.\n",
        "chapters/disputed.md": b"---\ntitle: Disputed\nposition: 9\n---\n\nNeun.\n",
    }

    parsed = parse_archive(open_zip(zip_bytes(files)))

    indexed = next(c for c in parsed.chapters if c.title == "indexed")
    assert indexed.position == 4  # the index lent it; appearance would say 2
    assert indexed.indexed_position == 4
    disputed = next(c for c in parsed.chapters if c.title == "Disputed")
    assert disputed.position == 9  # the frontmatter wins for placement
    assert disputed.indexed_position == 4  # the disagreement is visible to the engine
    assert parsed.chapters == sorted(parsed.chapters, key=lambda c: (c.position, c.file or ""))


def test_malformed_frontmatter_names_the_file() -> None:
    """Bad YAML refuses the parse and the message carries the relpath."""
    files = {
        "metadata.json": b'{"title": "X"}',
        "chapters/01-x.md": b"---\ntitle: [unclosed\n---\nKapitel.\n",
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "chapters/01-x.md"
    assert "chapters/01-x.md" in str(raised.value)


def test_duplicate_chapter_id_is_refused_by_name() -> None:
    """Two chapter files claiming one id refuse at parse, naming the later file."""
    files = {
        "chapters/01-eins.md": (
            f"---\ntitle: Eins\nposition: 1\nid: {_CHAPTER_ID}\n---\n\nErster.\n"
        ).encode(),
        "chapters/02-zwei.md": (
            f"---\ntitle: Zwei\nposition: 2\nid: {_CHAPTER_ID}\n---\n\nZweiter.\n"
        ).encode(),
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "chapters/02-zwei.md"
    assert "duplicate chapter 'id'" in raised.value.reason
    assert str(_CHAPTER_ID) in raised.value.reason
    assert "chapters/01-eins.md" in raised.value.reason


def test_duplicate_entity_id_is_refused_by_name() -> None:
    """Two knowledge-base files claiming one id refuse at parse, naming the later file."""
    files = {
        "kb/eins.md": (
            f"---\ntype: character\nname: Eins\nid: {_ENTITY_ID}\n---\n\nErster.\n"
        ).encode(),
        "kb/zwei.md": (
            f"---\ntype: character\nname: Zwei\nid: {_ENTITY_ID}\n---\n\nZweiter.\n"
        ).encode(),
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "kb/zwei.md"
    assert "duplicate entity 'id'" in raised.value.reason
    assert str(_ENTITY_ID) in raised.value.reason
    assert "kb/eins.md" in raised.value.reason


def test_chapter_and_entity_may_share_an_id() -> None:
    """Chapters and entities match separate stock tables, so their id spaces
    are independent; the same UUID across the two kinds is not a duplicate."""
    files = {
        "chapters/01-eins.md": (
            f"---\ntitle: Eins\nposition: 1\nid: {_CHAPTER_ID}\n---\n\nText.\n"
        ).encode(),
        "kb/eins.md": (
            f"---\ntype: character\nname: Eins\nid: {_CHAPTER_ID}\n---\n\nText.\n"
        ).encode(),
    }

    parsed = parse_archive(open_zip(zip_bytes(files)))

    assert parsed.chapters[0].id == _CHAPTER_ID
    assert parsed.entities[0].id == _CHAPTER_ID


def test_directory_reads_only_the_format_surface(tmp_path: Path) -> None:
    """A directory is not a filesystem walk: the format's three groups are the
    archive, and everything beside them (a checkout, a binary, a stray note)
    is never opened — typing `.` must not read the whole repository."""
    target = tmp_path / "archive"
    (target / "chapters").mkdir(parents=True)
    (target / "kb").mkdir()
    (target / "metadata.json").write_text('{"title": "Der Wanderer"}', encoding="utf-8")
    (target / "chapters" / "01-start.md").write_text("Der Anfang.\n", encoding="utf-8")
    (target / "kb" / "mira.md").write_text("Mira.\n", encoding="utf-8")
    # Foreign files, one of them invalid UTF-8: reading it would refuse a parse
    # of a perfectly good archive.
    (target / ".venv" / "lib").mkdir(parents=True)
    (target / ".venv" / "lib" / "huge.py").write_bytes(b"\xff" * 4096)
    (target / "notes.txt").write_text("not part of the archive", encoding="utf-8")
    (target / "kb" / "notes.txt").write_bytes(b"\xff\xfe not markdown")

    tree = open_directory(target)
    parsed = parse_archive(tree)

    # The tree itself is the contract: an `rglob("*")` reader parses the same
    # archive and would pass the assertions below, so the foreign paths must
    # be absent from the tree, not merely ignored by the parser.
    with pytest.raises(FileNotFoundError):
        tree.read_bytes(".venv/lib/huge.py")
    with pytest.raises(FileNotFoundError):
        tree.read_bytes("notes.txt")

    assert parsed.title == "Der Wanderer"
    assert [chapter.file for chapter in parsed.chapters] == ["chapters/01-start.md"]
    assert [entity.file for entity in parsed.entities] == ["kb/mira.md"]


def test_zip_claiming_more_than_the_uncompressed_cap_is_refused_named() -> None:
    """A ZIP whose entry claims to expand past the cap refuses before it is
    read — the compressed upload cap does not bound what `read()` would hold."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as bundle:
        bundle.writestr(zipfile.ZipInfo("metadata.json"), b"{}")
    data = bytearray(buffer.getvalue())
    for signature, offset in ((b"PK\x03\x04", 22), (b"PK\x01\x02", 24)):
        struct.pack_into("<I", data, data.find(signature) + offset, MAX_UNCOMPRESSED_BYTES + 1)

    with pytest.raises(ArchiveError) as raised:
        open_zip(bytes(data))

    assert raised.value.path == "metadata.json"
    assert str(MAX_UNCOMPRESSED_BYTES) in raised.value.reason


def test_directory_over_the_uncompressed_cap_is_refused_named(tmp_path: Path) -> None:
    """A directory whose files total past the cap refuses, naming the path."""
    target = tmp_path / "archive"
    (target / "chapters").mkdir(parents=True)
    (target / "metadata.json").write_text('{"title": "X"}', encoding="utf-8")
    with (target / "chapters" / "01-big.md").open("wb") as handle:
        handle.truncate(MAX_UNCOMPRESSED_BYTES + 1)  # sparse: the size is what counts

    with pytest.raises(ArchiveError) as raised:
        open_directory(target)

    assert raised.value.path == str(target)
    assert str(MAX_UNCOMPRESSED_BYTES) in raised.value.reason


@pytest.mark.parametrize(
    ("raw_title_en", "expected"),
    [
        (42, None),
        (True, None),
        ([1, 2], None),
        ({"x": 1}, None),
        ("", ""),
        ("x" * 201, "x" * 201),
    ],
)
def test_unusable_display_title_never_blocks_a_valid_archive(
    raw_title_en: object, expected: str | None
) -> None:
    """Display-only metadata cannot refuse novel content: non-strings read as
    absent, and a string survives serialization verbatim with no length cap."""
    files = {
        "metadata.json": json.dumps(
            {
                "title": "Der Wanderer",
                "title_en": raw_title_en,
                "chapters": [{"file": "chapters/01-ankunft.md", "position": 1}],
            }
        ).encode(),
        "chapters/01-ankunft.md": (
            "---\ntitle: Ankunft\nposition: 1\n---\n\nDer Regen hörte auf.\n"
        ).encode(),
        "kb/mira.md": b"---\ntype: character\nname: Mira\n---\n\nDie Wanderin.\n",
    }

    parsed = parse_archive(open_zip(zip_bytes(files)))

    assert parsed.title_en == expected
    assert parsed.title == "Der Wanderer"
    assert [chapter.title for chapter in parsed.chapters] == ["Ankunft"]
    assert [entity.name for entity in parsed.entities] == ["Mira"]

    # The serialized archive carries the same display state: a non-string key
    # is dropped, while an empty or overlong string round-trips verbatim.
    reparsed = parse_archive(open_zip(zip_bytes(serialize_archive(parsed))))
    assert reparsed.title_en == expected


def test_over_long_metadata_title_is_refused_by_name() -> None:
    """A field wider than its column refuses at parse, naming field and limit —
    never a database error halfway through the import."""
    files = {
        "metadata.json": json.dumps({"title": "x" * 201}).encode(),
        "chapters/a.md": b"Text.\n",
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "metadata.json"
    assert "title" in raised.value.reason
    assert "200" in raised.value.reason


def test_a_language_tag_wider_than_the_column_is_refused_by_name() -> None:
    """A language tag past the column width refuses at parse, naming the limit.

    The tag is well-formed — a primary subtag and seven eight-letter subtags —
    so only its width can refuse it, one character past the widened column.
    """
    tag = f"de-{'-'.join(['abcdefgh'] * 7)}"
    assert len(tag) == 65
    files = {
        "metadata.json": json.dumps({"title": "X", "language": tag}).encode(),
        "chapters/a.md": b"Text.\n",
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "metadata.json"
    assert "language" in raised.value.reason
    assert "64" in raised.value.reason


@pytest.mark.parametrize("value", ["deutsch", "German"])
def test_a_language_that_is_no_tag_is_refused_by_name(value: str) -> None:
    """A value no tag names refuses at parse, naming ``language``.

    The same value through the novel update endpoint is a 422; the archive's
    front matter must not smuggle it into the novel through the import.
    """
    files = {
        "metadata.json": json.dumps({"title": "X", "language": value}).encode(),
        "chapters/a.md": b"Text.\n",
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "metadata.json"
    assert "language" in raised.value.reason
    assert "not a language tag" in raised.value.reason


def test_a_well_formed_language_is_stored_as_the_archive_wrote_it() -> None:
    """The import does not fold: the archive's value is the stored value.

    The merge's conflict report compares the archive's value with the stored
    one, so ``DE`` stays ``DE`` — the update path's fold is the update's own.
    """
    files = {
        "metadata.json": json.dumps({"title": "X", "language": "DE"}).encode(),
        "chapters/a.md": b"Text.\n",
    }

    parsed = parse_archive(open_zip(zip_bytes(files)))

    assert parsed.language == "DE"


def test_a_padded_language_is_stored_trimmed_with_its_case_kept() -> None:
    """The stored tag is the tag, not the archive's surrounding whitespace.

    Validation folds (trims) before it asks whether the value names a tag, so
    ``" de"`` is accepted; what the novel stores must be the accepted tag,
    whose case is preserved as written.
    """
    files = {
        "metadata.json": json.dumps({"title": "X", "language": " de"}).encode(),
        "chapters/a.md": b"Text.\n",
    }

    parsed = parse_archive(open_zip(zip_bytes(files)))

    assert parsed.language == "de"


def test_a_padded_tag_is_measured_by_the_stored_width() -> None:
    """The width check measures what is stored, not the archive's padding.

    The tag is exactly the column width; the padding around it would push the
    raw value past 64. Since the stored value is the trimmed tag, that is the
    value the width gate must measure.
    """
    tag = f"de-{'-'.join(['abcdefgh'] * 6)}-abcdefg"
    assert len(tag) == 64
    files = {
        "metadata.json": json.dumps({"title": "X", "language": f"  {tag}  "}).encode(),
        "chapters/a.md": b"Text.\n",
    }

    parsed = parse_archive(open_zip(zip_bytes(files)))

    assert parsed.language == tag


def test_a_language_tag_of_exactly_the_column_width_parses() -> None:
    """Exactly 64 characters is inside the width; only 65 refuses."""
    tag = f"de-{'-'.join(['abcdefgh'] * 6)}-abcdefg"
    assert len(tag) == 64
    files = {
        "metadata.json": json.dumps({"title": "X", "language": tag}).encode(),
        "chapters/a.md": b"Text.\n",
    }

    parsed = parse_archive(open_zip(zip_bytes(files)))

    assert parsed.language == tag


def test_a_long_language_tag_round_trips() -> None:
    """A registry code wider than the old column survives parse and serialize."""
    archive = NovelArchive(title="X", language="hy-Latn-IT-arevela")
    files = serialize_archive(archive)

    parsed = parse_archive(open_zip(zip_bytes(files)))

    assert parsed.language == "hy-Latn-IT-arevela"
    assert serialize_archive(parsed) == files


def test_over_long_chapter_title_is_refused_by_name() -> None:
    """A chapter title past the column width is the same named refusal, and it
    names the chapter file that carries it."""
    files = {
        "metadata.json": b'{"title": "X"}',
        "chapters/01-lang.md": ("---\ntitle: " + "x" * 201 + "\n---\n\nText.\n").encode(),
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "chapters/01-lang.md"
    assert "title" in raised.value.reason
    assert "200" in raised.value.reason


def test_over_long_relation_type_is_refused_by_name() -> None:
    """A relation type wider than its column refuses, naming the relation."""
    files = {
        "metadata.json": json.dumps(
            {"title": "X", "relations": [{"from": "A", "type": "t" * 81, "to": "B"}]}
        ).encode(),
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "metadata.json"
    assert "relation #1" in raised.value.reason
    assert "80" in raised.value.reason


def test_over_long_entity_name_is_refused_by_name() -> None:
    """An entity name past the column width refuses at parse, naming the kb
    file that carries it — the shared helper's own coverage."""
    files = {
        "metadata.json": b'{"title": "X"}',
        "kb/lang.md": ("---\ntype: character\nname: " + "x" * 201 + "\n---\n\nText.\n").encode(),
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "kb/lang.md"
    assert "name" in raised.value.reason
    assert "200" in raised.value.reason


def test_blank_entity_name_is_refused_by_name() -> None:
    """A nameless entity has nothing other rows can point at: a present-but-
    blank `name` refuses at parse, naming the file and the field — while an
    absent `name` still falls back to the file stem."""
    files = {
        "metadata.json": b'{"title": "X"}',
        "kb/leer.md": b"---\ntype: character\nname: ''\n---\n\nLeer.\n",
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "kb/leer.md"
    assert "name" in raised.value.reason

    whitespace = {
        "metadata.json": b'{"title": "X"}',
        "kb/leer.md": b"---\ntype: character\nname: '   '\n---\n\nLeer.\n",
    }
    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(whitespace)))

    assert raised.value.path == "kb/leer.md"
    assert "name" in raised.value.reason


def test_blank_explicit_entity_type_is_refused_by_name() -> None:
    """An explicit `type: ''` refuses — a typeless entity is as illegitimate
    as a nameless one; an absent type still defaults to `generic`."""
    files = {
        "metadata.json": b'{"title": "X"}',
        "kb/typlos.md": b"---\ntype: ''\nname: Etwas\n---\n\nEtwas.\n",
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "kb/typlos.md"
    assert "type" in raised.value.reason


def test_blank_relation_type_is_refused_by_name() -> None:
    """A blank relation type refuses, naming the relation."""
    files = {
        "metadata.json": json.dumps(
            {"title": "X", "relations": [{"from": "A", "type": "  ", "to": "B"}]}
        ).encode(),
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "metadata.json"
    assert "relation #1" in raised.value.reason
    assert "type" in raised.value.reason


def test_empty_chapter_title_still_round_trips() -> None:
    """`title: ''` stays legal — an untitled chapter is a real state, and the
    blank title survives serialize → parse → serialize unchanged."""
    files = {
        "metadata.json": b'{"title": "X"}',
        "chapters/01-ohne.md": b"---\ntitle: ''\nposition: 1\n---\n\nOhne Titel.\n",
    }

    parsed = parse_archive(open_zip(zip_bytes(files)))
    assert [chapter.title for chapter in parsed.chapters] == [""]

    first = serialize_archive(parsed)
    again = parse_archive(open_zip(zip_bytes(first)))
    assert serialize_archive(again) == first


def test_leading_blank_line_in_the_body_survives_the_round_trip() -> None:
    """A bare file may open with blank lines — prose drops them by accident.

    The export writes exactly one separator line after the frontmatter, and
    the parser must remove exactly that one: stripping every leading line
    ending ate the body's own blank lines, so importing what an export wrote
    lost a line the archive had already carried. Found by the Atheris target
    (`scripts/fuzz_archive.py`), input `\\r\\n`.
    """
    files = {
        "metadata.json": b'{"title": "X"}',
        "chapters/01-blank.md": b"\r\n\r\nA blank line, then prose.\n",
    }

    parsed = parse_archive(open_zip(zip_bytes(files)))
    assert parsed.chapters[0].body == "\r\n\r\nA blank line, then prose.\n"

    first = serialize_archive(parsed)
    again = parse_archive(open_zip(zip_bytes(first)))
    assert serialize_archive(again) == first


def test_impossible_yaml_timestamp_is_refused_by_name() -> None:
    """A timestamp no `datetime` can hold is the archive's fault, not the server's.

    PyYAML's implicit timestamp resolver builds a `datetime` while loading, and
    a month of 0 raises `ValueError` — not `YAMLError`. It escaped the parse,
    so the upload reached the request as a 500 instead of a named 422. Found by
    the Atheris target (`scripts/fuzz_archive.py`).
    """
    files = {
        "metadata.json": b'{"title": "X"}',
        "chapters/01-bad.md": (b"---\ntitle: T\nupdated: 2026-00-31T12:00:00+00:00\n---\nbody\n"),
    }

    with pytest.raises(ArchiveError) as raised:
        parse_archive(open_zip(zip_bytes(files)))

    assert raised.value.path == "chapters/01-bad.md"
    assert "month must be in 1..12" in raised.value.reason


def test_serialize_is_deterministic() -> None:
    """Twice the same archive, twice the same bytes; slug and padding pinned."""
    first = serialize_archive(_archive())
    second = serialize_archive(_archive())
    assert first == second
    assert next(iter(first)) == "metadata.json"
    assert set(first) == {
        "metadata.json",
        "chapters/01-ankunft-am-tor.md",
        "chapters/02-der-pfad.md",
        "chapters/03-untitled.md",  # an empty title exports the untitled slug
        "kb/emile-zola.md",
        "kb/mira.md",
        "kb/unbenannt.md",
    }

    pinned = serialize_archive(
        NovelArchive(
            title="S",
            chapters=[
                ChapterFile(title="Kapitel 7!", position=7, body=""),
                ChapterFile(title="", position=12, body=""),
            ],
            entities=[
                EntityFile(name="Anna", type="generic", aliases=[], tags=[], body=""),
                EntityFile(name="ANNA", type="generic", aliases=[], tags=[], body=""),
                EntityFile(name="", type="generic", aliases=[], tags=[], body=""),
            ],
        )
    )
    assert set(pinned) == {
        "metadata.json",
        "chapters/07-kapitel-7.md",  # <nn> is the zero-padded position
        "chapters/12-untitled.md",  # empty title slugs to untitled
        "kb/anna.md",
        "kb/anna-2.md",  # ASCII-folding ANNA collides with Anna -> -2
        "kb/untitled.md",
    }


def test_slug_collision_assignment_is_order_free() -> None:
    """Which same-slug name keeps the bare slug is a pure function of the names.

    "ANNA" sorts before "Anna", so ANNA rides `anna.md` regardless of list
    order — and because parse returns entities in file-name order, the
    re-serialization is a fixed point instead of swapping the two files.
    """
    files = serialize_archive(
        NovelArchive(
            title="S",
            entities=[
                EntityFile(name="Anna", type="generic", aliases=[], tags=[], body="Die Erste."),
                EntityFile(name="ANNA", type="generic", aliases=[], tags=[], body="Die Zweite."),
            ],
        )
    )
    swapped = serialize_archive(
        NovelArchive(
            title="S",
            entities=[
                EntityFile(name="ANNA", type="generic", aliases=[], tags=[], body="Die Zweite."),
                EntityFile(name="Anna", type="generic", aliases=[], tags=[], body="Die Erste."),
            ],
        )
    )
    assert files == swapped
    assert set(files) == {"metadata.json", "kb/anna.md", "kb/anna-2.md"}
    assert (
        files["kb/anna.md"]
        == serialize_archive(
            NovelArchive(
                title="S",
                entities=[
                    EntityFile(name="ANNA", type="generic", aliases=[], tags=[], body="Die Zweite.")
                ],
            )
        )["kb/anna.md"]
    )

    again = serialize_archive(parse_archive(open_zip(zip_bytes(files))))
    assert again == files


def test_metadata_json_relations_parse() -> None:
    """Relations round-trip through metadata.json as from/type/to/note?."""
    files = serialize_archive(_archive())
    metadata = json.loads(files["metadata.json"])
    assert metadata == {
        "title": "Der Wanderer",
        "author": "E. A. Guest",
        "genre": "Fantasy",
        "blurb": "Ein Roman über Wege.",
        "language": "de",
        "chapters": [
            {"file": "chapters/01-ankunft-am-tor.md", "position": 1},
            {"file": "chapters/02-der-pfad.md", "position": 2},
            {"file": "chapters/03-untitled.md", "position": 3},
        ],
        "relations": [
            {"from": "Mira", "type": "knows", "to": "Émile Zola", "note": "aus Briefen"},
            {"from": "Émile Zola", "type": "mentors", "to": "Mira"},  # no note key
        ],
    }

    parsed = parse_archive(open_zip(zip_bytes(files)))
    assert parsed.relations == _archive().relations


def test_write_failure_leaves_no_partial_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A write that dies mid-loop leaves no target for the retry to trip on.

    The originals: a full disk (ENOSPC) or a permission change (EACCES) part
    way through. Nothing of the half-written tree may survive, or the retry
    would meet its own debris as `target not empty`.
    """
    files = {
        "metadata.json": b'{"title": "X"}',
        "chapters/00-erstes-kapitel.md": b"Der Anfang.\n",
    }
    real_write = Path.write_bytes

    def die_on_the_chapter(self: Path, data: bytes) -> int:
        if self.name == "00-erstes-kapitel.md":
            raise OSError(28, "No space left on device")
        return real_write(self, data)

    monkeypatch.setattr(Path, "write_bytes", die_on_the_chapter)
    target = tmp_path / "export"

    with pytest.raises(OSError):
        write_directory(target, files)

    assert not target.exists()
    assert list(tmp_path.iterdir()) == []  # nor a staging directory


def test_write_into_an_existing_empty_target_succeeds(tmp_path: Path) -> None:
    """The atomic rename may replace an empty directory, the one non-empty refuses."""
    target = tmp_path / "export"
    target.mkdir()
    files = {"metadata.json": b"{}"}

    write_directory(target, files)

    assert (target / "metadata.json").read_bytes() == b"{}"
    assert list(tmp_path.iterdir()) == [target]


def test_write_directory_refuses_traversal_and_absolute_keys(tmp_path: Path) -> None:
    """A relpath key that escapes the staging root refuses by name instead of
    writing outside the target (follow-up #343)."""
    for bad in ("../escape.md", "a/../b.md", "/abs.md"):
        target = tmp_path / f"t-{bad.replace('/', '_')}"
        with pytest.raises(ArchiveError):
            write_directory(target, {bad: b"x"})


def test_write_directory_overwrites_symlinked_empty_target(tmp_path: Path) -> None:
    """A symlink to an empty directory is replaced instead of crashing on
    rmdir (follow-up #348)."""
    target = tmp_path / "link"
    real = tmp_path / "real"
    real.mkdir()
    target.symlink_to(real, target_is_directory=True)
    files = {"metadata.json": b"{}"}

    write_directory(target, files)

    assert not target.is_symlink()
    assert (target / "metadata.json").read_bytes() == b"{}"


def test_open_directory_ignores_nested_chapter_files(tmp_path: Path) -> None:
    """Only `chapters/*.md` (direct) is read; nested files are ignored, matching
    the docstring and ZIP parity (follow-up #368)."""
    root = tmp_path / "archive"
    (root / "chapters" / "drafts").mkdir(parents=True)
    (root / "chapters" / "01-top.md").write_text("---\ntitle: Top\nposition: 1\n---\n\nBody.\n")
    (root / "chapters" / "drafts" / "nested.md").write_text("---\ntitle: Nested\n---\n\nNope.\n")
    (root / "metadata.json").write_text('{"title": "X"}')

    archive = parse_archive(open_directory(root))

    assert [chapter.title for chapter in archive.chapters] == ["Top"]


def test_slug_assignment_stable_for_duplicate_keys() -> None:
    """Repeated serialization of identical-key entries yields the same files,
    and reordering equivalent inputs does not swap their slugs (follow-up
    #345)."""
    archive = NovelArchive(
        title="S",
        chapters=[
            ChapterFile(title="K", position=1, body="First."),
            ChapterFile(title="K", position=1, body="Second."),
        ],
    )
    first = serialize_archive(archive)
    second = serialize_archive(archive)
    assert first == second

    reordered = NovelArchive(
        title="S",
        chapters=[
            ChapterFile(title="K", position=1, body="Second."),
            ChapterFile(title="K", position=1, body="First."),
        ],
    )
    reordered_files = serialize_archive(reordered)
    # The chapter files (names and bytes) are identical regardless of input
    # order: the body-derived discriminator keeps slugs from swapping.
    chapter_files_first = {k: v for k, v in first.items() if k.startswith("chapters/")}
    chapter_files_reordered = {
        k: v for k, v in reordered_files.items() if k.startswith("chapters/")
    }
    assert chapter_files_first == chapter_files_reordered


def _write_rooted_archive(directory: Path, title: str = "Rooted") -> None:
    directory.mkdir(parents=True, exist_ok=True)
    files = serialize_archive(
        NovelArchive(
            title=title,
            chapters=[ChapterFile(title="Eins", position=0, body="Text.\n")],
            entities=[],
        )
    )
    for relpath, data in files.items():
        target = directory / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def test_rooted_root_and_request_path_parsing() -> None:
    """The root validates at startup; request paths normalize lexically only."""
    from app.kernel.interchange import rooted

    assert rooted.parse_interchange_root("") is None
    assert rooted.parse_interchange_root("   ") is None
    assert rooted.parse_interchange_root("/srv/archives") == "/srv/archives"
    assert rooted.parse_interchange_root("/srv//archives/./") == "/srv/archives"
    for bad in ("archives", "/srv/../archives", "/srv/\x00/x", "/", "///", "/./"):
        with pytest.raises(ValueError):
            rooted.parse_interchange_root(bad)

    root = "/srv/narrare/archives"
    assert rooted.parse_request_path("/srv/narrare/archives/a/./b//c", root) == (
        "a",
        "b",
        "c",
    )
    assert rooted.parse_request_path("a/./b//c", root) == ("a", "b", "c")
    for bad in (
        "",
        "/",
        root,
        f"{root}/",
        "/srv/narrare/archives2/a",
        "/srv/narrare/other/a",
        f"{root}/../x",
        "../x",
        "a/../b",
        ".",
        "./",
        "a\x00b",
    ):
        with pytest.raises(rooted.InterchangePathError) as raised:
            rooted.parse_request_path(bad, root)
        assert str(raised.value) == rooted.PATH_REFUSED_MESSAGE


def test_rooted_open_refuses_disabled_missing_and_non_directory_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    from app.kernel.interchange import rooted

    monkeypatch.delenv(rooted.INTERCHANGE_ROOT_ENV, raising=False)
    with pytest.raises(rooted.InterchangePathError) as disabled, rooted.open_interchange_root():
        pass
    assert str(disabled.value) == rooted.PATH_MODE_DISABLED_MESSAGE
    assert rooted.INTERCHANGE_ROOT_ENV in str(disabled.value)

    missing = tmp_path / "missing-root"
    monkeypatch.setenv(rooted.INTERCHANGE_ROOT_ENV, str(missing))
    with (
        pytest.raises(rooted.InterchangePathError) as missing_refusal,
        rooted.open_interchange_root(),
    ):
        pass
    assert str(missing_refusal.value) == rooted.PATH_REFUSED_MESSAGE
    assert str(tmp_path) not in str(missing_refusal.value)

    file_root = tmp_path / "file-root"
    file_root.write_bytes(b"not a dir")
    monkeypatch.setenv(rooted.INTERCHANGE_ROOT_ENV, str(file_root))
    with pytest.raises(rooted.InterchangePathError) as file_refusal, rooted.open_interchange_root():
        pass
    assert str(file_refusal.value) == rooted.PATH_REFUSED_MESSAGE

    real = tmp_path / "real-root"
    real.mkdir()
    link = tmp_path / "linked-root"
    link.symlink_to(real, target_is_directory=True)
    monkeypatch.setenv(rooted.INTERCHANGE_ROOT_ENV, str(link))
    with rooted.open_interchange_root() as (root_fd, root):
        assert root == str(link)
        assert os.fstat(root_fd).st_ino == os.stat(real).st_ino


def test_rooted_read_directory_reads_surface_refuses_symlinks_and_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.kernel.interchange import rooted

    root = tmp_path / "archives"
    root.mkdir()
    archive = root / "novel"
    _write_rooted_archive(archive, "Rooted")
    (archive / "chapters" / "notes.txt").write_text("ignored")
    (archive / "foreign.txt").write_text("ignored")
    (archive / "chapters" / "drafts").mkdir()
    (archive / "chapters" / "drafts" / "nested.md").write_text("ignored")

    monkeypatch.setenv(rooted.INTERCHANGE_ROOT_ENV, str(root))
    with rooted.open_interchange_root() as (root_fd, root_text):
        tree = rooted.read_rooted_directory(root_fd, root_text, "novel")
        parsed = parse_archive(tree)
        assert parsed.title == "Rooted"
        assert [chapter.title for chapter in parsed.chapters] == ["Eins"]
        assert tree.chapter_names() == ["chapters/00-eins.md"]

        with pytest.raises(FileNotFoundError):
            rooted.read_rooted_directory(root_fd, root_text, "missing")

        outside = tmp_path / "outside"
        _write_rooted_archive(outside, "Outside")
        link = root / "linked"
        link.symlink_to(outside, target_is_directory=True)
        with pytest.raises(rooted.InterchangePathError):
            rooted.read_rooted_directory(root_fd, root_text, "linked")

        sym_archive = root / "sym-metadata"
        _write_rooted_archive(sym_archive, "Sym")
        external_meta = tmp_path / "external.json"
        external_meta.write_bytes(b'{"title":"External"}')
        metadata = sym_archive / "metadata.json"
        metadata.unlink()
        metadata.symlink_to(external_meta)
        with pytest.raises(rooted.InterchangePathError):
            rooted.read_rooted_directory(root_fd, root_text, "sym-metadata")
        assert external_meta.read_bytes() == b'{"title":"External"}'

        sym_chapters = root / "sym-chapters"
        _write_rooted_archive(sym_chapters, "SymChapters")
        chapters = sym_chapters / "chapters"
        for child in chapters.iterdir():
            child.unlink()
        chapters.rmdir()
        external_chapters = tmp_path / "external-chapters"
        external_chapters.mkdir()
        chapters.symlink_to(external_chapters, target_is_directory=True)
        with pytest.raises(rooted.InterchangePathError):
            rooted.read_rooted_directory(root_fd, root_text, "sym-chapters")

        big = root / "big"
        _write_rooted_archive(big, "Big")
        huge = big / "chapters" / "01-huge.md"
        with huge.open("wb") as handle:
            handle.truncate(MAX_UNCOMPRESSED_BYTES + 1)
        with pytest.raises(ArchiveError) as raised:
            rooted.read_rooted_directory(root_fd, root_text, "big")
        assert "expands to more than" in str(raised.value)


def test_rooted_write_writes_replaces_refuses_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.kernel.interchange import rooted

    root = tmp_path / "archives"
    root.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    sentinel = external / "sentinel.txt"
    sentinel.write_bytes(b"keep")
    files = {"metadata.json": b'{"title": "X"}', "chapters/00-a.md": b"Body.\n"}

    monkeypatch.setenv(rooted.INTERCHANGE_ROOT_ENV, str(root))
    with rooted.open_interchange_root() as (root_fd, root_text):
        written = rooted.write_rooted_directory(root_fd, root_text, "nested/export", files)
        assert written.receipt_path == str(root / "nested" / "export")
        assert written.components == ("nested", "export")
        assert written.pre_existed is False
        assert (root / "nested" / "export" / "metadata.json").read_bytes() == b'{"title": "X"}'
        assert (root / "nested" / "export" / "chapters" / "00-a.md").read_bytes() == b"Body.\n"

        with pytest.raises(ArchiveError) as not_empty:
            rooted.write_rooted_directory(root_fd, root_text, "nested/export", files)
        assert "target not empty" in str(not_empty.value)

        empty = root / "empty"
        empty.mkdir()
        replaced = rooted.write_rooted_directory(root_fd, root_text, "empty", files)
        assert replaced.pre_existed is True
        assert (empty / "metadata.json").read_bytes() == b'{"title": "X"}'

        file_target = root / "file"
        file_target.write_bytes(b"file")
        with pytest.raises(rooted.RootedTargetIsFileError):
            rooted.write_rooted_directory(root_fd, root_text, "file", files)
        assert file_target.read_bytes() == b"file"

        link = root / "link"
        link.symlink_to(external, target_is_directory=True)
        with pytest.raises(rooted.InterchangePathError):
            rooted.write_rooted_directory(root_fd, root_text, "link", files)
        parent_link = root / "parent-link"
        parent_link.symlink_to(external, target_is_directory=True)
        with pytest.raises(rooted.InterchangePathError):
            rooted.write_rooted_directory(root_fd, root_text, "parent-link/export", files)
        assert sentinel.read_bytes() == b"keep"
        assert sorted(entry.name for entry in external.iterdir()) == ["sentinel.txt"]

        with pytest.raises(ArchiveError):
            rooted.write_rooted_directory(root_fd, root_text, "bad", {"../escape": b"x"})
        assert not (root / "bad").exists()

        real_write = rooted._write_relative_file  # pyright: ignore[reportPrivateUsage]
        calls = 0

        def fail_on_second(staging_fd: int, parts: tuple[str, ...], data: bytes) -> None:
            nonlocal calls
            calls += 1
            real_write(staging_fd, parts, data)
            if calls == 2:
                raise OSError(28, "No space left on device")

        monkeypatch.setattr(  # pyright: ignore[reportPrivateUsage]
            rooted, "_write_relative_file", fail_on_second
        )
        with pytest.raises(OSError):
            rooted.write_rooted_directory(
                root_fd,
                root_text,
                "failing",
                {"metadata.json": b"{}", "chapters/00-a.md": b"x"},
            )
        monkeypatch.setattr(  # pyright: ignore[reportPrivateUsage]
            rooted, "_write_relative_file", real_write
        )
        assert not (root / "failing").exists()
        assert not any(entry.name.startswith(".failing.tmp-") for entry in root.iterdir())

        removable = root / "removable"
        rooted.write_rooted_directory(root_fd, root_text, "removable", files)
        rooted.remove_rooted_target(root_fd, ("removable",))
        assert not removable.exists()


def test_a_component_swapped_to_a_symlink_after_parsing_cannot_redirect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Binding happens at open time from the root fd: a swap after the lexical
    parse is met as a symlink and refused, never followed."""
    from app.kernel.interchange import rooted

    root = tmp_path / "archives"
    root.mkdir()
    inside = root / "inside"
    _write_rooted_archive(inside, "Inside")
    outside = tmp_path / "outside"
    _write_rooted_archive(outside, "Outside")
    external_snapshot = {
        path.relative_to(outside).as_posix(): path.read_bytes()
        for path in outside.rglob("*")
        if path.is_file()
    }
    monkeypatch.setenv(rooted.INTERCHANGE_ROOT_ENV, str(root))

    real_parse = rooted.parse_request_path
    swapped: list[str] = []

    def swap_after_parse(request_path: str, root_text: str) -> tuple[str, ...]:
        parts = real_parse(request_path, root_text)
        if request_path not in swapped:
            swapped.append(request_path)
            target = root / "swap"
            moved = root / "swap-moved"
            if (target.exists() or target.is_symlink()) and not moved.exists():
                target.rename(moved)
            target.symlink_to(outside, target_is_directory=True)
        return parts

    monkeypatch.setattr(rooted, "parse_request_path", swap_after_parse)
    with rooted.open_interchange_root() as (root_fd, root_text):
        with pytest.raises(rooted.InterchangePathError):
            rooted.read_rooted_directory(root_fd, root_text, "swap")

        with pytest.raises(rooted.InterchangePathError):
            rooted.write_rooted_directory(
                root_fd, root_text, "swap/export", {"metadata.json": b"{}"}
            )
    assert {
        path.relative_to(outside).as_posix(): path.read_bytes()
        for path in outside.rglob("*")
        if path.is_file()
    } == external_snapshot
