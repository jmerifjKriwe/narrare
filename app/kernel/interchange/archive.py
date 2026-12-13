"""The interchange archive types, split out of format.py: the dataclasses
an archive carries between the parser and the serializer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime  # noqa: TC003
from uuid import UUID  # noqa: TC003

METADATA_NAME = "metadata.json"
"""The one index file every archive carries; absent means a bare file drop."""


class ArchiveError(Exception):
    """A malformed archive: the offending file (or path) and the reason."""

    def __init__(self, path: str, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"{path}: {reason}")


@dataclass
class ChapterFile:
    """One chapter as the format holds it: frontmatter plus body.

    `file` and `indexed_position` are parse provenance, not serialized
    format: the archive-relative path the chapter was read from (None on a
    file constructed in code), and the position `metadata.json`'s index lent
    it (None when the index does not name the file). `position` is the
    effective one — the frontmatter's when present — so a disagreement
    between the two is visible here and is the merge engine's reported
    conflict; the frontmatter still wins for placement.
    """

    title: str
    position: int
    body: str
    id: UUID | None = None
    updated: datetime | None = None
    file: str | None = None
    indexed_position: int | None = None


@dataclass
class EntityFile:
    """One knowledge-base entry as the format holds it.

    `file` is parse provenance, not serialized format: the archive-relative
    path the entry was read from, None on a file constructed in code.
    """

    name: str
    type: str
    aliases: list[str]
    tags: list[str]
    body: str
    id: UUID | None = None
    updated: datetime | None = None
    file: str | None = None


@dataclass
class RelationEdge:
    """One edge of `metadata.json`; both ends are entity names, not ids."""

    from_name: str
    relation_type: str
    to_name: str
    note: str | None = None


@dataclass
class NovelArchive:
    """A whole novel in the interchange format, ready to parse or serialize.

    `title` is empty when `metadata.json` is absent or carries none — the
    new-novel import path refuses an empty title, the merge path never
    applies novel metadata. `title_en` is display-only demo metadata: a string
    round-trips verbatim (no length cap), a non-string reads as absent, and it
    is never imported into the novel, whose identity stays `title` and
    `language`.
    """

    title: str
    title_en: str | None = None
    author: str | None = None
    genre: str | None = None
    blurb: str | None = None
    language: str | None = None
    chapters: list[ChapterFile] = field(default_factory=list[ChapterFile])
    entities: list[EntityFile] = field(default_factory=list[EntityFile])
    relations: list[RelationEdge] = field(default_factory=list[RelationEdge])
