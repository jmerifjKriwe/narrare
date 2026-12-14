"""The dark-twin capture seam, tested without a browser.

Each dark master is the light frame's page re-opened in the reader's stored
dark theme. The walk — switch theme, re-open, shoot, restore light — lives
in one helper (`_capture_dark_twin`) with per-surface re-openers, so the
sequence is a unit test here instead of four copies inside the big capture
walk that only a real run exercises.
"""

from typing import TYPE_CHECKING, Any, cast

from scripts import screenshots
from scripts.screenshots import (  # pyright: ignore[reportPrivateUsage]
    _capture_dark_twin,  # pyright: ignore[reportPrivateUsage]  the walk is the unit under test
    _reopen_causality_dark,  # pyright: ignore[reportPrivateUsage]
    _reopen_dossiers_dark,  # pyright: ignore[reportPrivateUsage]
    _reopen_prompts_dark,  # pyright: ignore[reportPrivateUsage]
    _reopen_settings_dark,  # pyright: ignore[reportPrivateUsage]
)

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from playwright.sync_api import Locator, Page


class FakeLocator:
    """A locator that only remembers what it was asked for."""

    def __init__(self, page: FakePage, kind: str, **query: Any) -> None:
        self._page = page
        self.kind = kind
        self.query = query

    def click(self) -> None:
        self._page.calls.append(("click", self.kind, self.query))

    def filter(self, *, has_text: str) -> FakeLocator:
        self._page.calls.append(("filter", has_text))
        return self


class FakePage:
    """The page surface the seams touch, recording every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.gotos: list[str] = []

    def goto(self, url: str) -> None:
        self.gotos.append(url)

    def get_by_test_id(self, test_id: str) -> FakeLocator:
        return FakeLocator(self, "testid", test_id=test_id)


class FakeExpectation:
    """Records the assertions the seams make on a locator."""

    def __init__(self, page: FakePage, locator: FakeLocator) -> None:
        self._page = page
        self._locator = locator

    def to_be_visible(self) -> None:
        self._page.calls.append(("visible", self._locator.kind, self._locator.query))

    def to_have_count(self, count: int) -> None:
        self._page.calls.append(("count", self._locator.kind, self._locator.query, count))


class Rig:
    """A fake page plus the monkeypatched seams, recording one call list."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.page = FakePage()
        self.calls = self.page.calls

        def fake_expect(locator: FakeLocator) -> FakeExpectation:
            return FakeExpectation(self.page, locator)

        def fake_set_theme(_page: Page, theme: str) -> None:
            self.calls.append(("theme", theme))

        def fake_shot(_page: Page, _out: Path, name: str, *, only: Any = None) -> Path:
            self.calls.append(("shot", name))
            return _out / f"{name}.png"

        def fake_scroll(container: FakeLocator, target: FakeLocator, *, margin: int) -> None:
            self.calls.append(("scroll", container.kind, target.kind, margin))

        monkeypatch.setattr(screenshots, "expect", fake_expect)
        monkeypatch.setattr(screenshots, "_set_theme", fake_set_theme)
        monkeypatch.setattr(screenshots, "_shot", fake_shot)
        monkeypatch.setattr(screenshots, "_scroll_to_show_bottom", fake_scroll)

    def locator(self, kind: str = "testid", **query: Any) -> Locator:
        return cast("Locator", FakeLocator(self.page, kind, **query))


def test_dark_twin_switches_reopens_shoots_and_restores(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rig = Rig(monkeypatch)

    def reopen() -> None:
        rig.calls.append(("reopen",))

    written_path = _capture_dark_twin(cast("Page", rig.page), tmp_path, "46-dossiers-dark", reopen)

    assert rig.calls == [
        ("theme", "dark"),
        ("reopen",),
        ("shot", "46-dossiers-dark"),
        ("theme", "light"),
    ]
    assert written_path == tmp_path / "46-dossiers-dark.png"


def test_dark_twin_limited_to_its_shot_returns_the_written_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rig = Rig(monkeypatch)

    def reopen() -> None:
        rig.calls.append(("reopen",))

    written_path = _capture_dark_twin(
        cast("Page", rig.page), tmp_path, "46-dossiers-dark", reopen, only={"46-dossiers-dark"}
    )

    assert written_path == tmp_path / "46-dossiers-dark.png"


def test_dark_twin_outside_the_selection_returns_none_and_never_shoots(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rig = Rig(monkeypatch)

    def reopen() -> None:
        rig.calls.append(("reopen",))

    written_path = _capture_dark_twin(
        cast("Page", rig.page), tmp_path, "46-dossiers-dark", reopen, only={"27-causality"}
    )

    assert written_path is None
    assert rig.calls == []


def test_reopen_dossiers_dark_reopens_and_reselects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = Rig(monkeypatch)
    cards = rig.locator()

    _reopen_dossiers_dark(cast("Page", rig.page), "novel-1", cards)

    assert rig.page.gotos == [f"{screenshots.WEB}/novels/novel-1/knowledge/dossiers"]
    assert ("filter", "Mira") in rig.calls
    assert ("click", "testid", {}) in rig.calls
    assert ("visible", "testid", {"test_id": "dossier-overview"}) in rig.calls


def test_reopen_causality_dark_reopens_the_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(monkeypatch)

    _reopen_causality_dark(cast("Page", rig.page), "novel-2")

    assert rig.page.gotos == [f"{screenshots.WEB}/novels/novel-2/planning/causality"]
    assert ("count", "testid", {"test_id": "causality-chapter"}, 3) in rig.calls


def test_reopen_settings_dark_scrolls_the_profile_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = Rig(monkeypatch)

    _reopen_settings_dark(cast("Page", rig.page), rig.locator(), rig.locator())

    assert rig.page.gotos == [f"{screenshots.WEB}/settings"]
    assert ("scroll", "testid", "testid", 20) in rig.calls


def test_reopen_prompts_dark_reopens_at_the_top(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = Rig(monkeypatch)

    _reopen_prompts_dark(cast("Page", rig.page), rig.locator())

    assert rig.page.gotos == [f"{screenshots.WEB}/settings/prompts"]
    assert ("visible", "testid", {}) in rig.calls
    assert ("count", "testid", {"test_id": "prompt-card"}, 6) in rig.calls
    assert ("visible", "testid", {"test_id": "prompts-editor"}) in rig.calls
    assert not any(call[0] in ("nth", "scroll") for call in rig.calls)
