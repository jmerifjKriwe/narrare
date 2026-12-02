"""The content profiles, declared once.

``scene-prose/2`` carries paragraphs, hard breaks, emphasis, strong emphasis,
thematic breaks and lists. ``scene-prose/1`` is the earlier pinned declaration
kept for the corpus and for pinned degradation tests: it carries the same
constructs without lists, so scene list markers degrade to paragraphs with a
report. ``entity-dossier/1`` carries the safe CommonMark subset the dossier
renders.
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


SCENE_PROFILE_V1 = Profile(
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

SCENE_PROFILE = Profile(
    id="scene-prose/2",
    surface="scene",
    headings=False,
    lists=True,
    blockquotes=False,
    links=False,
    thematic_breaks=True,
    emphasis=True,
    strong=True,
)

#: The profile every scene consumer reads and writes.
SCENE_PROFILE_ID: ProfileId = SCENE_PROFILE.id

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
    "scene-prose/1": SCENE_PROFILE_V1,
    "scene-prose/2": SCENE_PROFILE,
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
