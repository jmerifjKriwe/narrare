"""The shared E2E seeding layer: one payload shape, two explicit variants.

These tests pin the helper contract without a stack, so a change to the
install sequence or a factory variant fails here rather than in a browser
suite that happens to use it.
"""

from typing import TYPE_CHECKING, Any, cast

import pytest

from app.kernel.testing.seed import (
    SETUP_ANSWERS,
    complete_setup,
    create_chapter,
    create_novel,
    delete_novel,
    write_scene,
)

if TYPE_CHECKING:
    import httpx


class _Response:
    def __init__(self, payload: dict[str, Any], *, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = f"status {status_code}"

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise AssertionError(self.text)

    def json(self) -> dict[str, Any]:
        return self._payload


class _Client:
    def __init__(self, *responses: _Response) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def _answer(self, method: str, url: str, payload: dict[str, Any] | None) -> _Response:
        self.calls.append((method, url, payload))
        return self._responses.pop(0)

    def post(self, url: str, *, json: dict[str, Any] | None = None) -> _Response:
        return self._answer("POST", url, json)

    def patch(self, url: str, *, json: dict[str, Any] | None = None) -> _Response:
        return self._answer("PATCH", url, json)

    def delete(self, url: str) -> _Response:
        return self._answer("DELETE", url, None)


def _client(*responses: _Response) -> tuple[httpx.Client, _Client]:
    fake = _Client(*responses)
    return cast("httpx.Client", fake), fake


def test_complete_setup_posts_the_answers_then_clears_the_no_ai_flag() -> None:
    payload = {"novel_title": SETUP_ANSWERS["novel_title"], "novel_id": "n-1"}
    client, fake = _client(_Response(payload, status_code=201), _Response({}, status_code=200))
    result = complete_setup(client, SETUP_ANSWERS)
    assert result["novel_id"] == "n-1"
    assert fake.calls == [
        ("POST", "/api/setup", {**SETUP_ANSWERS, "ai_disabled": True}),
        ("PATCH", "/api/settings", {"locale": None, "ai_disabled": False}),
    ]


def test_complete_setup_exact_status_variant_refuses_a_non_201_setup() -> None:
    client, _ = _client(_Response({"novel_title": SETUP_ANSWERS["novel_title"]}, status_code=200))
    with pytest.raises(AssertionError, match="status 200"):
        complete_setup(client, SETUP_ANSWERS, status_check="exact")


def test_complete_setup_exact_status_variant_refuses_a_non_200_settings_patch() -> None:
    payload = {"novel_title": SETUP_ANSWERS["novel_title"], "novel_id": "n-1"}
    client, _ = _client(_Response(payload, status_code=201), _Response({}, status_code=202))
    with pytest.raises(AssertionError, match="status 202"):
        complete_setup(client, SETUP_ANSWERS, status_check="exact")


def test_complete_setup_keeps_an_answer_title_mismatch_loud() -> None:
    client, _ = _client(
        _Response({"novel_title": "Wrong"}, status_code=201),
        _Response({}, status_code=200),
    )
    with pytest.raises(AssertionError):
        complete_setup(client, SETUP_ANSWERS)


def test_complete_setup_raise_mode_propagates_raise_for_status_failures() -> None:
    sentinel = RuntimeError("setup refused")

    class _Refusing(_Response):
        def raise_for_status(self) -> None:
            raise sentinel

    client, _ = _client(
        _Refusing({"novel_title": SETUP_ANSWERS["novel_title"]}, status_code=409),
        _Response({}, status_code=200),
    )
    with pytest.raises(RuntimeError) as error:
        complete_setup(client, SETUP_ANSWERS)
    assert error.value is sentinel


def test_create_novel_record_variant_carries_only_given_fields() -> None:
    client, fake = _client(_Response({"id": "n-1", "title": "Das Signal"}, status_code=201))
    novel = create_novel(client, "Das Signal", target_words=65000)
    assert novel == {"id": "n-1", "title": "Das Signal"}
    assert fake.calls == [
        ("POST", "/api/writing/novels", {"title": "Das Signal", "target_words": 65000})
    ]


def test_create_novel_id_variant_returns_the_id_and_requires_201() -> None:
    client, _ = _client(_Response({"id": "n-1"}, status_code=201))
    assert create_novel(client, "Das Signal", shape="id") == "n-1"
    client, _ = _client(_Response({"id": "n-1"}, status_code=200))
    with pytest.raises(AssertionError, match="status 200"):
        create_novel(client, "Das Signal", shape="id")


def test_create_chapter_id_variant_returns_the_id_and_requires_201() -> None:
    client, _ = _client(_Response({"id": "c-1"}, status_code=201))
    assert create_chapter(client, "n-1", "Ankunft", shape="id") == "c-1"
    client, _ = _client(_Response({"id": "c-1"}, status_code=200))
    with pytest.raises(AssertionError, match="status 200"):
        create_chapter(client, "n-1", "Ankunft", shape="id")


def test_write_scene_id_variant_returns_the_id_and_requires_201() -> None:
    client, _ = _client(_Response({"id": "s-1"}, status_code=201))
    assert write_scene(client, "c-1", "Der Schnee fiel.", shape="id") == "s-1"
    client, _ = _client(_Response({"id": "s-1"}, status_code=200))
    with pytest.raises(AssertionError, match="status 200"):
        write_scene(client, "c-1", "Der Schnee fiel.", shape="id")


def test_chapter_and_scene_factories_share_the_same_payload_contract() -> None:
    client, fake = _client(
        _Response({"id": "c-1"}, status_code=201),
        _Response({"id": "s-1"}, status_code=201),
    )
    assert create_chapter(client, "n-1", "Ankunft") == {"id": "c-1"}
    scene = write_scene(
        client,
        "c-1",
        "Der Schnee fiel.",
        title="Ankunft im Schnee",
        setting="Hafen",
        story_time="1912",
    )
    assert scene == {"id": "s-1"}
    assert fake.calls == [
        ("POST", "/api/writing/novels/n-1/chapters", {"title": "Ankunft"}),
        (
            "POST",
            "/api/writing/chapters/c-1/scenes",
            {
                "body": "Der Schnee fiel.",
                "title": "Ankunft im Schnee",
                "setting": "Hafen",
                "story_time": "1912",
            },
        ),
    ]


def test_delete_novel_uses_the_writing_door() -> None:
    client, fake = _client(_Response({}, status_code=204))
    delete_novel(client, "n-1")
    assert fake.calls == [("DELETE", "/api/writing/novels/n-1", None)]
