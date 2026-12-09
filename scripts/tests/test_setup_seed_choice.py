"""The capture seeds speak the setup contract, tested without a stack.

Since the setup endpoint demands exactly one way forward — a ``connection``
or ``ai_disabled`` — a bare demo payload is a 422, and that is how the
screenshot capture died at seed time. Each test records the requests its
seed makes through a fake client and replays the endpoint's validation on
the recorded bodies: no database, no browser, no network.
"""

from typing import TYPE_CHECKING, cast

from app.capabilities.setup.schemas import SetupRequest
from scripts import screenshots
from scripts.demo_video_cli import _seed as demo_video_seed  # pyright: ignore[reportPrivateUsage]
from scripts.demo_video_manifest import Recipe
from scripts.screenshots import _seed as screenshots_seed  # pyright: ignore[reportPrivateUsage]

if TYPE_CHECKING:
    from pathlib import Path

    import httpx

NOVEL_ID = "novel-1"
"""The stand-in novel id both fake stacks answer the setup call with."""


class FakeResponse:
    """A 200 whose JSON body is the route's canned payload."""

    def __init__(self, payload: object) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> object:
        return self._payload


class FakeClient:
    """The httpx.Client surface the seeds touch, recording every call."""

    def __init__(self, routes: dict[tuple[str, str], object]) -> None:
        self.calls: list[tuple[str, str, object]] = []
        self._routes = routes

    def _respond(self, method: str, url: str, json: object | None) -> FakeResponse:
        self.calls.append((method, url, json))
        if (method, url) not in self._routes:
            raise AssertionError(f"unexpected request: {method} {url}")
        return FakeResponse(self._routes[(method, url)])

    def post(self, url: str, json: object | None = None) -> FakeResponse:
        return self._respond("POST", url, json)

    def patch(self, url: str, json: object | None = None) -> FakeResponse:
        return self._respond("PATCH", url, json)

    def get(self, url: str) -> FakeResponse:
        return self._respond("GET", url, None)


def _setup_call(client: FakeClient) -> tuple[str, str, object]:
    """The one recorded setup request; a second would mean a re-seed."""
    setup = [call for call in client.calls if call[:2] == ("POST", "/api/setup")]
    assert len(setup) == 1
    return setup[0]


def _validated_setup(call: tuple[str, str, object]) -> SetupRequest:
    """Replay the endpoint's validation: what a 422 here would have meant."""
    return SetupRequest.model_validate(call[2])


def test_screenshots_seed_takes_the_ai_disabled_way() -> None:
    client = FakeClient(
        {
            ("POST", "/api/setup"): {"novel_id": NOVEL_ID},
            ("PATCH", "/api/settings"): {},
            ("POST", "/api/writing/novels"): {},
            ("GET", f"/api/writing/novels/{NOVEL_ID}/chapters"): [],
        }
    )
    novel_id, chapters = screenshots_seed(cast("httpx.Client", client))

    assert novel_id == NOVEL_ID
    assert chapters == []
    request = _validated_setup(_setup_call(client))
    assert request.demo == screenshots.DEMO
    assert request.connection is None
    assert request.ai_disabled is True
    settings = [call for call in client.calls if call[:2] == ("PATCH", "/api/settings")]
    assert settings == [("PATCH", "/api/settings", {"locale": "en", "ai_disabled": False})]


def test_demo_video_seed_takes_the_ai_disabled_way(tmp_path: Path) -> None:
    recipe = Recipe(
        id="entity-interview",
        title="Entity interview",
        demo="dead-signal",
        locale="de",
        packages=(),
        output=tmp_path / "entity-interview.mp4",
        setup=True,
    )
    client = FakeClient(
        {
            ("POST", "/api/setup"): {"novel_id": NOVEL_ID},
            ("PATCH", "/api/settings"): {},
            ("PATCH", "/api/settings/theme"): {},
        }
    )
    novel_id = demo_video_seed(cast("httpx.Client", client), recipe)

    assert novel_id == NOVEL_ID
    request = _validated_setup(_setup_call(client))
    assert request.demo == recipe.demo
    assert request.connection is None
    assert request.ai_disabled is True
    settings = [call for call in client.calls if call[:2] == ("PATCH", "/api/settings")]
    assert settings == [("PATCH", "/api/settings", {"locale": "de", "ai_disabled": False})]
