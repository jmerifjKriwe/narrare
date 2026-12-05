"""The Python half of the shared content corpus.

The same corpus feeds the TypeScript suite (``web/lib/content/content.test.ts``);
a rule that drifts on either side turns one of the two red.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any, cast

import pytest

from app.kernel.content import canonicalize, project_text
from app.kernel.content.ast import Normalization, ProfileId, Surface

CORPUS = (
    Path(__file__).resolve().parents[4] / "app" / "kernel" / "content" / "corpus" / "corpus.json"
)
ENTRIES: list[dict[str, Any]] = json.loads(CORPUS.read_text(encoding="utf-8"))["entries"]


def _normalizations(raw: list[dict[str, str]]) -> list[Normalization]:
    return [
        Normalization(
            surface=cast("Surface", item["surface"]),
            construct=item["construct"],
            action=item["action"],
        )
        for item in raw
    ]


@pytest.mark.parametrize("entry", ENTRIES, ids=[entry["name"] for entry in ENTRIES])
def test_canonical_text_matches_the_corpus(entry: dict[str, Any]) -> None:
    profile: ProfileId = entry["profile"]
    result = canonicalize(entry["source"], profile, entry.get("name_field"))
    assert result.text == entry["canonical"]


@pytest.mark.parametrize("entry", ENTRIES, ids=[entry["name"] for entry in ENTRIES])
def test_plain_projection_matches_the_corpus(entry: dict[str, Any]) -> None:
    profile: ProfileId = entry["profile"]
    assert project_text(entry["source"], profile, entry.get("name_field")) == entry["plain"]


@pytest.mark.parametrize("entry", ENTRIES, ids=[entry["name"] for entry in ENTRIES])
def test_normalizations_match_the_corpus(entry: dict[str, Any]) -> None:
    profile: ProfileId = entry["profile"]
    result = canonicalize(entry["source"], profile, entry.get("name_field"))
    assert result.normalizations == _normalizations(entry["normalizations"])


@pytest.mark.parametrize("entry", ENTRIES, ids=[entry["name"] for entry in ENTRIES])
def test_serialization_is_byte_stable(entry: dict[str, Any]) -> None:
    profile: ProfileId = entry["profile"]
    once = canonicalize(entry["source"], profile, entry.get("name_field")).text
    twice = canonicalize(once, profile, entry.get("name_field")).text
    assert twice == once


def test_the_whitespace_class_is_the_one_python_reader_names() -> None:
    from app.kernel.content import WHITESPACE

    assert WHITESPACE.pattern == r"\s+"
    for space in ("\t", "\n", "\u00a0", "\u2007", "\u202f", "\u3000"):
        assert WHITESPACE.sub(" ", f"Mira{space}ist") == "Mira ist"


def test_adjacent_emphasis_merges_to_one_mark_and_one_text_node() -> None:
    from app.kernel.content.ast import Document, Emphasis, Paragraph, Text

    assert canonicalize("_a_*b*", "entity-dossier/1").document == Document(
        [Paragraph([Emphasis([Text("ab")])])]
    )


MARKER_PIECES = ("a", " ", "*", "_", "-", "+", "\n", "\\", "#", "1.", "---", ">")


@pytest.mark.parametrize("profile", ["scene-prose/1", "scene-prose/2", "entity-dossier/1"])
def test_generated_marker_soup_round_trips(profile: ProfileId) -> None:
    """The escape set's own property: any marker-heavy string canonicalizes to
    bytes that canonicalize to themselves. A single failing pair names the
    source in both suites' output."""
    for size in (1, 2, 3):
        for pieces in itertools.product(MARKER_PIECES, repeat=size):
            source = "".join(pieces)
            once = canonicalize(source, profile).text
            assert canonicalize(once, profile).text == once, repr(source)
