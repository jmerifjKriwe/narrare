"""The contradiction plant, tested at its HTTP seam without a stack.

The helper lists a chapter's scenes, counts the needle across them, and
renumbers one occurrence in the first scene that carries it. The regression is
a split chapter: one mention in each of two scenes must still plant the
contradiction, and a chapter with fewer than two mentions must fail before any
write. The fake serves the scene list and applies each PUT, so the assertions
read the state a writer would see.
"""

import json

import httpx
import pytest

from scripts.screenshots import _plant_contradiction  # pyright: ignore[reportPrivateUsage]


def _client(scenes: list[dict[str, str]], writes: list[tuple[str, str]]) -> httpx.Client:
    """A client that serves the scene list and applies every PUT body."""
    by_id = {scene["id"]: scene for scene in scenes}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=scenes)
        if request.method == "PUT":
            scene_id = request.url.path.rsplit("/", 1)[-1]
            body = str(json.loads(request.content)["body"])
            writes.append((request.url.path, body))
            by_id[scene_id]["body"] = body
            return httpx.Response(200, json={"id": scene_id, "body": body})
        raise AssertionError(f"unexpected {request.method} {request.url}")

    return httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler))


def test_split_scene_mentions_renumber_one_and_keep_the_other() -> None:
    scenes = [
        {"id": "scene-1", "body": "The file says Research Facility 7."},
        {"id": "scene-2", "body": "Nothing here."},
        {"id": "scene-3", "body": "Later, Research Facility 7 was sealed."},
    ]
    writes: list[tuple[str, str]] = []
    with _client(scenes, writes) as api:
        _plant_contradiction(api, {"id": "chapter-1"})

    assert writes == [
        ("/api/writing/scenes/scene-1", "The file says Research Facility 9."),
    ]
    assert scenes[0]["body"] == "The file says Research Facility 9."
    assert scenes[2]["body"] == "Later, Research Facility 7 was sealed."


def test_chapter_with_one_mention_fails_before_any_write() -> None:
    scenes = [
        {"id": "scene-1", "body": "The file says Research Facility 7."},
        {"id": "scene-2", "body": "Nothing here."},
    ]
    writes: list[tuple[str, str]] = []
    with (
        _client(scenes, writes) as api,
        pytest.raises(SystemExit, match="twice in one chapter"),
    ):
        _plant_contradiction(api, {"id": "chapter-1"})

    assert writes == []


def test_same_scene_pair_still_renumbers_the_first_mention() -> None:
    scenes = [
        {"id": "scene-1", "body": "Facility was 7. The file still said Facility was 7."},
    ]
    writes: list[tuple[str, str]] = []
    with _client(scenes, writes) as api:
        _plant_contradiction(
            api,
            {"id": "chapter-1"},
            needle="Facility was 7",
            replacement="Facility was 9",
        )

    assert writes == [
        (
            "/api/writing/scenes/scene-1",
            "Facility was 9. The file still said Facility was 7.",
        ),
    ]
