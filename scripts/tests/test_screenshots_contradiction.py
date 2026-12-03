"""The contradiction plant's decision, tested without a backend.

The helper counts the needle across a chapter's scenes and picks the first
scene that carries it, renumbering exactly one mention. A split chapter is the
regression: one mention in each of two scenes must still plant the
contradiction, and a chapter with fewer than two mentions must fail before any
write. The HTTP wiring stays with the real-stack proof; this unit test pins
the decision the split broke.
"""

import pytest

from scripts.screenshots import _renumber_one_mention  # pyright: ignore[reportPrivateUsage]


def test_split_scene_mentions_renumber_one_and_keep_the_other() -> None:
    scenes: list[dict[str, object]] = [
        {"id": "scene-1", "body": "The file says Research Facility 7."},
        {"id": "scene-2", "body": "Nothing here."},
        {"id": "scene-3", "body": "Later, Research Facility 7 was sealed."},
    ]

    scene, body = _renumber_one_mention(scenes)

    assert scene is scenes[0]
    assert body == "The file says Research Facility 9."
    assert scenes[2]["body"] == "Later, Research Facility 7 was sealed."


def test_chapter_with_one_mention_fails_before_any_choice() -> None:
    scenes: list[dict[str, object]] = [
        {"id": "scene-1", "body": "The file says Research Facility 7."},
        {"id": "scene-2", "body": "Nothing here."},
    ]

    with pytest.raises(SystemExit, match="twice in one chapter"):
        _renumber_one_mention(scenes)


def test_same_scene_pair_still_renumbers_the_first_mention() -> None:
    scenes: list[dict[str, object]] = [
        {"id": "scene-1", "body": "Facility was 7. The file still said Facility was 7."},
    ]

    scene, body = _renumber_one_mention(
        scenes, needle="Facility was 7", replacement="Facility was 9"
    )

    assert scene is scenes[0]
    assert body == "Facility was 9. The file still said Facility was 7."
