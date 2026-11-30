"""The setup-basis capture is its own seam, tested without a browser.

The helper walks the first setup wizard step the way the real capture does:
visit the page, type into the two fields, press both genre buttons, prove the
pressed state, and blur the caret before the frame. Faking the page, the
assertions and the shot keeps this a unit test: no stack, no Playwright, no
PNG.
"""

from typing import TYPE_CHECKING, Any, cast

from scripts import screenshots
from scripts.screenshots import (  # pyright: ignore[reportPrivateUsage]
    _capture_setup_basis,  # pyright: ignore[reportPrivateUsage]  the walk is the unit under test
)

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from playwright.sync_api import Page


class FakeLocator:
    """A locator that only remembers what it was asked for."""

    def __init__(self, page: FakePage, kind: str, **query: Any) -> None:
        self._page = page
        self.kind = kind
        self.query = query

    def fill(self, value: str) -> None:
        self._page.calls.append(("fill", self.kind, self.query, value))

    def click(self) -> None:
        self._page.calls.append(("click", self.kind, self.query))


class FakePage:
    """The page surface the helper touches, recording every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.gotos: list[str] = []

    def goto(self, url: str) -> None:
        self.gotos.append(url)

    def get_by_role(self, role: str, *, name: str, exact: bool = False) -> FakeLocator:
        return FakeLocator(self, "role", role=role, name=name, exact=exact)

    def get_by_label(self, label: str) -> FakeLocator:
        return FakeLocator(self, "label", name=label)

    def evaluate(self, script: str) -> None:
        self.calls.append(("evaluate", script))


class FakeExpectation:
    """Records the assertions the helper makes on a locator."""

    def __init__(self, page: FakePage, locator: FakeLocator) -> None:
        self._page = page
        self._locator = locator

    def to_be_visible(self) -> None:
        self._page.calls.append(("visible", self._locator.kind, self._locator.query))

    def to_have_attribute(self, name: str, value: str) -> None:
        self._page.calls.append(("attribute", self._locator.kind, self._locator.query, name, value))


def test_capture_setup_basis_walks_the_first_wizard_step(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    page = FakePage()
    written: list[Path] = []
    shot_path = tmp_path / "45-setup-basis.png"
    shots: list[tuple[Any, Path, str]] = []

    def fake_expect(locator: FakeLocator) -> FakeExpectation:
        return FakeExpectation(page, locator)

    def fake_shot(target: Page, out: Path, name: str) -> Path:
        shots.append((target, out, name))
        return shot_path

    monkeypatch.setattr(screenshots, "expect", fake_expect)
    monkeypatch.setattr(screenshots, "_shot", fake_shot)

    _capture_setup_basis(cast("Page", page), tmp_path, written)

    assert page.gotos == [f"{screenshots.WEB}/setup/basis"]
    assert page.calls == [
        (
            "visible",
            "role",
            {
                "role": "heading",
                "name": "How would you like to begin your literary work?",
                "exact": False,
            },
        ),
        (
            "fill",
            "label",
            {"name": "Working title of the manuscript"},
            "The Sound of the Ice",
        ),
        (
            "click",
            "role",
            {"role": "button", "name": "Mystery & noir", "exact": True},
        ),
        (
            "click",
            "role",
            {"role": "button", "name": "Literary fiction", "exact": True},
        ),
        (
            "attribute",
            "role",
            {"role": "button", "name": "Mystery & noir", "exact": True},
            "aria-pressed",
            "true",
        ),
        (
            "attribute",
            "role",
            {"role": "button", "name": "Literary fiction", "exact": True},
            "aria-pressed",
            "true",
        ),
        (
            "fill",
            "label",
            {"name": "Target length of the manuscript"},
            "80000",
        ),
        ("evaluate", "() => document.activeElement?.blur()"),
    ]
    assert shots == [(page, tmp_path, "45-setup-basis")]
    assert written == [shot_path]
