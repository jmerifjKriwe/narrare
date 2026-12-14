"""Interchange prose helpers, split out of engine.py: scene-section
splitting/joining, canonicalisation bookkeeping and search text. Pure
text work; the merge and export paths call these.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID  # noqa: TC003  the service parameter annotations name it

from app.kernel.content import Canonicalized, canonicalize
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.contracts.models import Scene  # noqa: TC001
from app.kernel.interchange.report import Normalization

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.kernel.interchange.report import ImportReport


def split_scene_sections(body: str) -> list[tuple[str, str]]:
    """A chapter body as its scene sections.

    A line starting ``## `` opens a scene and carries its title (the rest of
    the line); a bare ``##`` opens an untitled one. Content before the first
    heading is an untitled scene when non-empty. ``---`` stays inside the
    current scene — it is a thematic break, never a delimiter.
    """
    sections: list[tuple[str, str]] = []
    title = ""
    lines: list[str] = []
    opened = False
    for line in body.splitlines():
        if line == "##" or line.startswith("## "):
            if opened or "".join(lines).strip():
                sections.append((title, "\n".join(lines)))
            title = line[3:].strip() if line.startswith("## ") else ""
            lines = []
            opened = True
        else:
            lines.append(line)
    if opened or "".join(lines).strip():
        sections.append((title, "\n".join(lines)))
    return sections or [("", body)]


def canonical_sections(file: str, body: str, report: ImportReport) -> list[tuple[str, str]]:
    """Each section through the scene profile; every degradation is reported."""
    sections: list[tuple[str, str]] = []
    for title, text in split_scene_sections(body):
        result = canonicalize(text, SCENE_PROFILE_ID)
        record_normalizations(file, result, report)
        sections.append((title, result.text))
    return sections


def record_normalizations(file: str, result: Canonicalized, report: ImportReport) -> None:
    for item in result.normalizations:
        report.normalizations.append(Normalization(file, item.surface, item.construct, item.action))


def join_scene_sequence(sections: Sequence[tuple[str, str]]) -> str:
    """The scene sequence as the archive's Markdown form.

    A single untitled scene stays its plain body (the old one-scene archive
    shape, byte-compatible); a titled scene or a multi-scene chapter carries
    ``## <title>`` headings, with a bare ``##`` for an untitled scene among
    them.
    """
    if len(sections) == 1 and sections[0][0] == "":
        return canonicalize(sections[0][1], SCENE_PROFILE_ID).text
    parts: list[str] = []
    for title, body in sections:
        canonical = canonicalize(body, SCENE_PROFILE_ID).text
        heading = f"## {title}" if title else "##"
        parts.append(f"{heading}\n\n{canonical}" if canonical else heading)
    return "\n\n".join(parts)


def export_body_by_chapter(scenes: Sequence[Scene]) -> dict[UUID, str]:
    """Each chapter as its scene sequence, scenes in position order."""
    grouped: dict[UUID, list[Scene]] = {}
    for scene in scenes:
        grouped.setdefault(scene.chapter_id, []).append(scene)
    return {
        chapter_id: join_scene_sequence([(scene.title, scene.body) for scene in items])
        for chapter_id, items in grouped.items()
    }


def search_text(name: str, aliases: Sequence[str], tags: Sequence[str]) -> str:
    """The maintained concatenation the trigram search runs over."""
    return " ".join([name, *aliases, *tags])


def ensure_aware(moment: datetime | None) -> datetime | None:
    """A hand-written `updated` without an offset means UTC: rule 3 compares
    timezone-aware instants, and exports always carry one."""
    if moment is None or moment.tzinfo is not None:
        return moment
    return moment.replace(tzinfo=UTC)
