"""Parsing an interchange archive, split out of format.py: frontmatter
splitting, field checks and the tree-to-dataclass readers.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

import yaml

from app.kernel.language_tag import LANGUAGE_TAG_MAX_LENGTH, is_language_tag

if TYPE_CHECKING:
    from app.kernel.interchange.tree import ArchiveTree
from app.kernel.interchange.archive import (
    METADATA_NAME,
    ArchiveError,
    ChapterFile,
    EntityFile,
    NovelArchive,
    RelationEdge,
)


def _check_length(value: str, relpath: str, field: str, limit: int, label: str = "") -> None:
    """Refuse a value wider than its column, naming the field and the limit."""
    if len(value) > limit:
        prefix = f"{label}: " if label else ""
        raise ArchiveError(
            relpath,
            f"{prefix}'{field}' is {len(value)} characters — the format allows {limit}",
        )


def _check_language_tag(value: str, relpath: str) -> None:
    """Refuse a language that no tag names, naming the field and the grammar.

    The width check runs first, so an over-long value keeps its own message.
    The value has already been trimmed to the form that is stored; this gate
    asks whether that form names a tag. The archive's case is kept — only the
    surrounding whitespace drops.
    """
    if not is_language_tag(value):
        raise ArchiveError(
            relpath,
            "'language' is not a language tag — two or three lowercase letters, "
            "then subtags of one to eight letters or digits, at most "
            f"{LANGUAGE_TAG_MAX_LENGTH} characters",
        )


def _check_non_blank(value: str, relpath: str, field: str, label: str = "") -> None:
    """Refuse a value that is present but empty or only whitespace, naming
    the field.

    Omission defaults (untitled chapter, stem-named entity, `generic` type);
    an explicit blank is a value the database would carry as an unusable row
    — a nameless entity has nothing relations can point at, a typeless one
    has no type to resolve. Refused at parse, like the length caps."""
    if not value.strip():
        prefix = f"{label}: " if label else ""
        raise ArchiveError(relpath, f"{prefix}'{field}' is blank")


_MAX_LENGTHS: dict[str, int] = {
    # The column widths the archive writes into. Validated at parse, so a
    # hostile or careless file is a named 422 instead of a database error
    # halfway through the import's one transaction.
    "title": 200,  # novels.title, chapters.title
    "author": 200,  # novels.author
    "genre": 80,  # novels.genre
    "language": LANGUAGE_TAG_MAX_LENGTH,  # novels.language
    "name": 200,  # entities.name
    "relation_type": 80,  # entity_relations.relation_type
}
"""The longest a value may be, per semantic field — the database's own widths."""


def _deslug(stem: str) -> str:
    """The inverse for bare files: hyphens become spaces, whitespace collapses."""
    title = re.sub(r"\s+", " ", stem.replace("-", " ")).strip()
    return title or "untitled"


def _stem(relpath: str) -> str:
    return relpath.rsplit("/", 1)[-1].removesuffix(".md")


def _split_frontmatter(text: str, relpath: str) -> tuple[dict[str, Any], str]:
    """YAML between `---` lines, or the whole text as body; malformed YAML refuses."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        return {}, text  # no frontmatter — not even a stray thematic break harmed
    closing = next(
        (index for index in range(1, len(lines)) if lines[index].rstrip("\r\n") == "---"),
        None,
    )
    if closing is None:
        return {}, text  # a `---` first line without a closer is prose, not frontmatter
    try:
        document = yaml.safe_load("".join(lines[1:closing]))
    except yaml.YAMLError as error:
        raise ArchiveError(relpath, f"invalid frontmatter YAML: {error}") from error
    except ValueError as error:
        # PyYAML's implicit timestamp resolver builds the `datetime` itself and
        # raises ValueError for one no datetime can hold (`2026-00-31T…`): not
        # a YAMLError, so without this it reached the request as a 500 instead
        # of a named refusal.
        raise ArchiveError(relpath, f"invalid frontmatter value: {error}") from error
    mapping: dict[str, Any]
    if document is None:
        mapping = {}
    elif isinstance(document, dict):
        mapping = cast("dict[str, Any]", document)
    else:
        raise ArchiveError(relpath, "frontmatter is not a mapping")
    body = "".join(lines[closing + 1 :])
    # The export writes exactly one blank line between the closing `---` and
    # the body, so the separator is exactly one line ending. `lstrip("\r\n")`
    # removed every one of them, and with them the blank lines a body of its
    # own may start with: importing an export lost a line the archive carried.
    if body.startswith("\r\n"):
        return mapping, body[2:]
    if body.startswith(("\n", "\r")):
        return mapping, body[1:]
    return mapping, body


def _fm_str(frontmatter: dict[str, Any], key: str, relpath: str) -> str | None:
    """The value, or None when the key is absent or explicitly null.

    An empty string is a value and is returned as one: callers decide by
    presence, never by truthiness.
    """
    value = frontmatter.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ArchiveError(relpath, f"'{key}' is not a string")
    return value


def _fm_int(frontmatter: dict[str, Any], key: str, relpath: str, fallback: int) -> int:
    value = frontmatter.get(key)
    if value is None:
        return fallback
    if isinstance(value, bool) or not isinstance(value, int | str):
        raise ArchiveError(relpath, f"'{key}' is not an integer")
    try:
        return int(value)
    except ValueError as error:
        raise ArchiveError(relpath, f"'{key}' is not an integer") from error


def _fm_uuid(frontmatter: dict[str, Any], key: str, relpath: str) -> UUID | None:
    value = frontmatter.get(key)
    if value is None:
        return None
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError as error:
            raise ArchiveError(relpath, f"'{key}' is not a UUID") from error
    raise ArchiveError(relpath, f"'{key}' is not a UUID")


def _fm_datetime(frontmatter: dict[str, Any], key: str, relpath: str) -> datetime | None:
    value = frontmatter.get(key)
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError as error:
            raise ArchiveError(relpath, f"'{key}' is not an ISO-8601 timestamp") from error
    raise ArchiveError(relpath, f"'{key}' is not an ISO-8601 timestamp")


def _fm_str_list(frontmatter: dict[str, Any], key: str, relpath: str) -> list[str]:
    value = frontmatter.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise ArchiveError(relpath, f"'{key}' is not a list")
    items: list[str] = []
    for entry in cast("list[object]", value):
        if not isinstance(entry, str):
            raise ArchiveError(relpath, f"'{key}' contains a value that is not a string")
        items.append(entry)
    return items


def _check_unique_id(
    seen: dict[UUID, str], identifier: UUID | None, relpath: str, kind: str
) -> None:
    """Refuse a non-null id another file of the same kind already claimed.

    Chapter and entity ids are match keys against separate stock tables, so
    the two kinds keep separate id spaces; within one kind two files naming
    one id would fold onto the same stock row (last write wins, or a revision
    counted twice). A duplicate is an ambiguous archive, refused at parse
    before any merge can touch a standing row. Id-less files never collide:
    a bare hand-written archive may carry as many of them as it likes.
    """
    if identifier is None:
        return
    first = seen.get(identifier)
    if first is not None:
        raise ArchiveError(
            relpath,
            f"duplicate {kind} 'id' {identifier} — already used by {first}",
        )
    seen[identifier] = relpath


def parse_archive(tree: ArchiveTree) -> NovelArchive:
    """Read the abstract tree into a `NovelArchive`; malformed files refuse by name."""
    metadata = _read_metadata(tree)
    return NovelArchive(
        title=_meta_str(metadata, "title") or "",
        title_en=_meta_optional_str(metadata, "title_en"),
        author=_meta_str(metadata, "author"),
        genre=_meta_str(metadata, "genre"),
        blurb=_meta_str(metadata, "blurb"),
        language=_meta_str(metadata, "language"),
        chapters=_parse_chapters(tree, metadata),
        entities=_parse_entities(tree),
        relations=_parse_relations(metadata),
    )


def _read_metadata(tree: ArchiveTree) -> dict[str, Any]:
    """`metadata.json` as a mapping; absent means an empty one (bare file drop)."""
    try:
        raw = tree.read_bytes(METADATA_NAME)
    except FileNotFoundError:
        return {}
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ArchiveError(METADATA_NAME, f"invalid JSON: {error}") from error
    if not isinstance(document, dict):
        raise ArchiveError(METADATA_NAME, "metadata is not a JSON object")
    return cast("dict[str, Any]", document)


def _meta_str(metadata: dict[str, Any], key: str) -> str | None:
    value = metadata.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ArchiveError(METADATA_NAME, f"'{key}' is not a string")
    if key == "language":
        # The stored value is the tag, not the archive's padding: trim before
        # the width gate so that gate measures what the novel will hold, and
        # keep the case the archive wrote (no fold).
        value = value.strip()
    if key in _MAX_LENGTHS:
        _check_length(value, METADATA_NAME, key, _MAX_LENGTHS[key])
    if key == "language":
        _check_language_tag(value, METADATA_NAME)
    return value


def _meta_optional_str(metadata: dict[str, Any], key: str) -> str | None:
    """A display-only string: preserved verbatim, any other JSON type absent.

    No length cap and no type error: unusable display metadata must not refuse
    a valid novel archive. Persisted metadata keeps `_meta_str`'s strictness.
    """
    value = metadata.get(key)
    return value if isinstance(value, str) else None


def _parse_chapters(tree: ArchiveTree, metadata: dict[str, Any]) -> list[ChapterFile]:
    """Every `chapters/*.md` is the truth; the index only lends its positions.

    The returned order is the reading order: frontmatter position first, the
    index's position next, the order of appearance (sorted file names) last.
    """
    indexed = _chapter_index(metadata)
    parsed: list[tuple[int, int, ChapterFile]] = []
    seen_ids: dict[UUID, str] = {}
    for order, name in enumerate(tree.chapter_names()):
        chapter = _parse_chapter(tree, name, indexed, order + 1)
        _check_unique_id(seen_ids, chapter.id, name, "chapter")
        parsed.append((chapter.position, order, chapter))
    parsed.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in parsed]


def _chapter_index(metadata: dict[str, Any]) -> dict[str, int]:
    """`metadata.json`'s chapters index as {file name: position}."""
    value = metadata.get("chapters")
    if value is None:
        return {}
    if not isinstance(value, list):
        raise ArchiveError(METADATA_NAME, "'chapters' is not a list")
    indexed: dict[str, int] = {}
    for entry in cast("list[object]", value):
        if not isinstance(entry, dict):
            raise ArchiveError(METADATA_NAME, "a chapters entry is not an object")
        chapter = cast("dict[str, Any]", entry)
        file = chapter.get("file")
        if not isinstance(file, str):
            raise ArchiveError(METADATA_NAME, "a chapters entry has no 'file'")
        name = file.removeprefix("chapters/")
        indexed[name] = _index_position(chapter.get("position"), name)
    return indexed


def _index_position(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int | str):
        raise ArchiveError(METADATA_NAME, f"chapters entry '{name}': 'position' is not an integer")
    try:
        return int(value)
    except ValueError as error:
        raise ArchiveError(
            METADATA_NAME, f"chapters entry '{name}': 'position' is not an integer"
        ) from error


def _parse_chapter(
    tree: ArchiveTree, name: str, indexed: dict[str, int], appearance: int
) -> ChapterFile:
    text = _decode(tree.read_bytes(name), name)
    frontmatter, body = _split_frontmatter(text, name)
    title = _fm_str(frontmatter, "title", name)
    # The index is keyed by the bare file name (`_chapter_index` strips the
    # `chapters/` prefix); look the chapter up under the same key.
    index_position = indexed.get(name.removeprefix("chapters/"))
    # Presence, not truthiness: an exported `title: ''` is a value and must
    # come back untitled, not be re-invented from the file stem.
    effective_title = title if title is not None else _deslug(_stem(name))
    _check_length(effective_title, name, "title", _MAX_LENGTHS["title"])
    return ChapterFile(
        title=effective_title,
        position=_fm_int(
            frontmatter,
            "position",
            name,
            appearance if index_position is None else index_position,
        ),
        body=body,
        id=_fm_uuid(frontmatter, "id", name),
        updated=_fm_datetime(frontmatter, "updated", name),
        file=name,
        indexed_position=index_position,
    )


def _parse_entities(tree: ArchiveTree) -> list[EntityFile]:
    """Every `kb/*.md`, in sorted file-name order."""
    entities: list[EntityFile] = []
    seen_ids: dict[UUID, str] = {}
    for name in tree.kb_names():
        text = _decode(tree.read_bytes(name), name)
        frontmatter, body = _split_frontmatter(text, name)
        entity_name = _fm_str(frontmatter, "name", name)
        entity_type = _fm_str(frontmatter, "type", name)
        # Presence, not truthiness — but a present value must be usable:
        # `name: ''` and `type: ''` are blanks, and blanks refuse, while an
        # absent name falls back to the file stem and an absent type to
        # `generic`. (`title: ''` on chapters stays legal — an untitled
        # chapter is a real state, and nothing else points at it.)
        if entity_name is not None:
            _check_non_blank(entity_name, name, "name")
        if entity_type is not None:
            _check_non_blank(entity_type, name, "type")
        effective_name = entity_name if entity_name is not None else _deslug(_stem(name))
        _check_length(effective_name, name, "name", _MAX_LENGTHS["name"])
        entity = EntityFile(
            name=effective_name,
            type=entity_type if entity_type is not None else "generic",
            aliases=_fm_str_list(frontmatter, "aliases", name),
            tags=_fm_str_list(frontmatter, "tags", name),
            body=body,
            id=_fm_uuid(frontmatter, "id", name),
            updated=_fm_datetime(frontmatter, "updated", name),
            file=name,
        )
        _check_unique_id(seen_ids, entity.id, name, "entity")
        entities.append(entity)
    return entities


def _parse_relations(metadata: dict[str, Any]) -> list[RelationEdge]:
    value = metadata.get("relations")
    if value is None:
        return []
    if not isinstance(value, list):
        raise ArchiveError(METADATA_NAME, "'relations' is not a list")
    edges: list[RelationEdge] = []
    for index, entry in enumerate(cast("list[object]", value), start=1):
        if not isinstance(entry, dict):
            raise ArchiveError(METADATA_NAME, f"relation #{index} is not an object")
        relation = cast("dict[str, Any]", entry)
        label = f"relation #{index}"
        note = relation.get("note")
        if note is not None and not isinstance(note, str):
            raise ArchiveError(METADATA_NAME, f"{label}: 'note' is not a string")
        relation_type = _meta_required(relation, "type", label)
        _check_non_blank(relation_type, METADATA_NAME, "type", label)
        _check_length(relation_type, METADATA_NAME, "type", _MAX_LENGTHS["relation_type"], label)
        edges.append(
            RelationEdge(
                from_name=_meta_required(relation, "from", label),
                relation_type=relation_type,
                to_name=_meta_required(relation, "to", label),
                note=note,
            )
        )
    return edges


def _meta_required(relation: dict[str, Any], key: str, label: str) -> str:
    value = relation.get(key)
    if value is None:
        raise ArchiveError(METADATA_NAME, f"{label} has no '{key}'")
    if not isinstance(value, str):
        raise ArchiveError(METADATA_NAME, f"{label}: '{key}' is not a string")
    return value


def _decode(raw: bytes, relpath: str) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ArchiveError(relpath, "file is not UTF-8") from error
