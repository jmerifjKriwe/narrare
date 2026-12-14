"""Serializing an interchange archive, split out of format.py: slug
assignment and the tree-of-bytes writers.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

import yaml

from app.kernel.interchange.archive import METADATA_NAME, ChapterFile, EntityFile, NovelArchive


def slugify(text: str) -> str:
    """Lowercase, ASCII-folded, non-alphanumerics to `-`, trimmed; empty -> untitled."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", folded.lower())
    return slug.strip("-") or "untitled"


def _assign_slugs[K](keys: list[tuple[K, ...]]) -> list[str]:
    """A slug per entry key; collisions are suffixed in sorted-key order.

    Which same-slug name keeps the bare slug is a pure function of the key
    set, never of list arrival: whichever entry sorts first wins `slug`, the
    next wins `slug-2`, and so on. Serialize→parse→serialize is therefore a
    fixed point (parse returns entities in file-name order, and
    `anna-2.md` sorts before `anna.md`), and a swapped input list produces
    the same files.
    """
    # Tie-break on the original index so identical keys never swap slugs
    # across re-serialization (see follow-up #345): the key set alone
    # cannot distinguish them, so input order is the last resort.
    order = sorted(range(len(keys)), key=lambda index: (keys[index], index))
    slugs: list[str] = [""] * len(keys)
    taken: set[str] = set()
    for index in order:
        base = str(keys[index][0])
        candidate = base
        suffix = 2
        while candidate in taken:
            candidate = f"{base}-{suffix}"
            suffix += 1
        taken.add(candidate)
        slugs[index] = candidate
    return slugs


_YAML_WIDTH = 10**6
"""No line wrapping: the frontmatter is a data file, not prose."""


def _dump_frontmatter(mapping: dict[str, Any]) -> str:
    """Deterministic YAML: insertion order, no wrapping, unicode literal."""
    return yaml.safe_dump(mapping, sort_keys=False, allow_unicode=True, width=_YAML_WIDTH)


def _file_bytes(frontmatter: str, body: str) -> bytes:
    """One Markdown file: frontmatter block, one blank line, the body as-is."""
    text = f"---\n{frontmatter}---\n"
    if body:
        text += f"\n{body}"
    return text.encode("utf-8")


def serialize_archive(archive: NovelArchive) -> dict[str, bytes]:
    """The archive's files, `metadata.json` first, everything deterministic."""
    files: dict[str, bytes] = {}
    # The discriminator (id, then body) keeps slug assignment a pure function
    # of the key set rather than of list arrival: two chapters/entities that
    # share a title/position/name but differ in payload no longer swap files
    # when their input order changes (see follow-up #345 and the Codacy
    # review). Truly identical keys keep the original index as the last
    # resort, which never affects distinguishable entries.
    chapter_keys = [
        (
            slugify(chapter.title),
            chapter.title,
            chapter.position,
            str(chapter.id) if chapter.id is not None else "",
            chapter.body,
        )
        for chapter in archive.chapters
    ]
    chapter_slugs = _assign_slugs(chapter_keys)
    chapter_names = [
        f"chapters/{chapter.position:02d}-{slug}.md"
        for chapter, slug in zip(archive.chapters, chapter_slugs, strict=True)
    ]
    entity_keys = [(slugify(entity.name), entity.name, entity.body) for entity in archive.entities]
    entity_slugs = _assign_slugs(entity_keys)
    entity_names = [f"kb/{slug}.md" for slug in entity_slugs]

    files[METADATA_NAME] = _metadata_bytes(archive, chapter_names)
    for name, chapter in zip(chapter_names, archive.chapters, strict=True):
        files[name] = _chapter_bytes(chapter)
    for name, entity in zip(entity_names, archive.entities, strict=True):
        files[name] = _entity_bytes(entity)
    return files


def _metadata_bytes(archive: NovelArchive, chapter_names: list[str]) -> bytes:
    document: dict[str, Any] = {"title": archive.title}
    if archive.title_en is not None:
        document["title_en"] = archive.title_en
    document.update(
        {
            key: value
            for key, value in (
                ("author", archive.author),
                ("genre", archive.genre),
                ("blurb", archive.blurb),
                ("language", archive.language),
            )
            if value is not None
        }
    )
    document["chapters"] = [
        {"file": name, "position": chapter.position}
        for name, chapter in zip(chapter_names, archive.chapters, strict=True)
    ]
    relations: list[dict[str, str]] = []
    for edge in archive.relations:
        relation = {"from": edge.from_name, "type": edge.relation_type, "to": edge.to_name}
        if edge.note is not None:
            relation["note"] = edge.note
        relations.append(relation)
    document["relations"] = relations
    return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _chapter_bytes(chapter: ChapterFile) -> bytes:
    frontmatter: dict[str, Any] = {"title": chapter.title, "position": chapter.position}
    if chapter.id is not None:
        frontmatter["id"] = str(chapter.id)
    if chapter.updated is not None:
        frontmatter["updated"] = chapter.updated.isoformat()
    return _file_bytes(_dump_frontmatter(frontmatter), chapter.body)


def _entity_bytes(entity: EntityFile) -> bytes:
    frontmatter: dict[str, Any] = {
        "type": entity.type,
        "name": entity.name,
        "aliases": entity.aliases,
        "tags": entity.tags,
    }
    if entity.id is not None:
        frontmatter["id"] = str(entity.id)
    if entity.updated is not None:
        frontmatter["updated"] = entity.updated.isoformat()
    return _file_bytes(_dump_frontmatter(frontmatter), entity.body)
