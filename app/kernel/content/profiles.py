"""The two content profiles, declared once.

``scene-prose/1`` carries paragraphs, hard breaks, emphasis, strong emphasis
and thematic breaks. ``entity-dossier/1`` carries the safe CommonMark subset
the dossier renders. Change 2 extends ``scene-prose`` with lists; until then
scene list markers degrade to paragraphs with a report.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from app.kernel.content.ast import ProfileId, Surface


@dataclass(frozen=True)
class Profile:
    id: ProfileId
    surface: Surface
    headings: bool
    lists: bool
    blockquotes: bool
    links: bool
    thematic_breaks: bool
    emphasis: bool
    strong: bool


SCENE_PROFILE = Profile(
    id="scene-prose/1",
    surface="scene",
    headings=False,
    lists=False,
    blockquotes=False,
    links=False,
    thematic_breaks=True,
    emphasis=True,
    strong=True,
)

ENTITY_PROFILE = Profile(
    id="entity-dossier/1",
    surface="entity",
    headings=True,
    lists=True,
    blockquotes=True,
    links=True,
    thematic_breaks=True,
    emphasis=True,
    strong=True,
)

PROFILES: dict[ProfileId, Profile] = {
    "scene-prose/1": SCENE_PROFILE,
    "entity-dossier/1": ENTITY_PROFILE,
}


def safe_link_url(url: str) -> bool:
    """Only these schemes may become links in the dossier."""
    candidate = url.strip()
    if not candidate or candidate.startswith("//"):
        return False
    try:
        scheme = urlsplit(candidate).scheme.lower()
    except ValueError:
        return False
    return scheme in {"http", "https", "mailto"}
