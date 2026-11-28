"""A fake browser page for the demo-video capture tests: real scripts, no browser.

The capture packages and the recorder drive Playwright for real in production, so
their tests drive the package's own script against a page that answers Playwright's
calls. The fake advances a fake clock instead of sleeping, records every action as an
event tuple the test can read, and lets the test name the element each query returns.

An expectation records what it observed: ``expect(locator).to_be_visible()`` marks the
key visible (so a later ``not_to_be_visible`` can check the transition), and a text,
value or count expectation asserts against the state the test seeded or a hook set.
Only ``never_visible`` can fail a visibility wait: those keys time out, which is how a
capture's readiness guarantee is tested.

Every query answers a fake locator typed as Playwright's ``Locator``, so a test and a
package are type-checked exactly as they are against the real page.

Event tuples, in clock order:

- ``("click", key, t)``
- ``("type", key, (text, delay), t)``
- ``("key", key, t)``
- ``("mouse-move", x, y, steps, t)``
- ``("fill", key, text, t)``, ``("evaluate", key, script, t)``, ``("check", key, t)``,
  ``("scroll", key, t)`` and ``("goto", url, t)`` for the rest.
"""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping
    from re import Pattern

    from playwright.sync_api import Locator

# Every element has the same box unless the test shaped one: a control in the
# upper left, whose centre is at (200, 120) in CSS pixels.
DEFAULT_BOX: Mapping[str, float] = {"x": 100.0, "y": 100.0, "width": 200.0, "height": 40.0}


class FakeClock:
    """A monotonic clock the fake page advances instead of sleeping."""

    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def monotonic(self) -> float:
        """The clock's reading, in seconds."""
        return self.value

    def advance(self, seconds: float) -> None:
        """Pass ``seconds`` of recording time."""
        self.value += seconds


class FakeResponse:
    """One canned HTTP response; the packages read ``ok``, ``status`` and ``json()``."""

    def __init__(self, payload: object = None, *, ok: bool = True, status: int = 200) -> None:
        self.payload = payload
        self.ok = ok
        self.status = status

    def raise_for_status(self) -> None:
        """Never raises: the packages assert on ``ok`` and ``status`` themselves."""

    def json(self) -> object:
        """The response's body."""
        return self.payload


class FakeAPI:
    """A stand-in ``httpx.Client``: one payload per path suffix, every read recorded."""

    def __init__(self, routes: Mapping[str, object] | None = None) -> None:
        self.routes: dict[str, object] = dict(routes or {})
        self.calls: list[str] = []

    def get(self, path: str) -> FakeResponse:
        """The payload of the first matching suffix; a callable payload is called."""
        self.calls.append(path)
        for suffix, payload in self.routes.items():
            if path.endswith(suffix):
                return FakeResponse(payload() if callable(payload) else payload)
        raise AssertionError(f"unexpected API read {path}")


class FakeMouse:
    """The page's real pointer, recorded where it went."""

    def __init__(self, page: FakePage) -> None:
        self.page = page

    def move(self, x: float, y: float, steps: int = 1) -> None:
        """Record one pointer move; ``steps`` is how many moves it stands for."""
        self.page.events.append(("mouse-move", x, y, steps, self.page.clock.value))


class FakeKeyboard:
    """The page's real keyboard: a named key, recorded, then handed to the hook."""

    def __init__(self, page: FakePage) -> None:
        self.page = page

    def press(self, key: str) -> None:
        """Press one key and let the test's ``on_key`` hook react to it."""
        self.page.events.append(("key", key, self.page.clock.value))
        if self.page.on_key is not None:
            self.page.on_key(key)


class FakeLocator:
    """One page element, addressed by the stable key the test named."""

    def __init__(self, page: FakePage, key: str) -> None:
        self.page = page
        self.key = key

    @property
    def first(self) -> Locator:
        """The first match; the fake has one, so it is this locator."""
        return cast("Locator", self)

    @property
    def last(self) -> Locator:
        """The last match, keyed apart from the whole set."""
        return cast("Locator", FakeLocator(self.page, f"{self.key}:last"))

    def locator(self, selector: str) -> Locator:
        """A descendant, keyed under this element."""
        return cast("Locator", FakeLocator(self.page, f"{self.key}:{selector}"))

    def nth(self, index: int) -> Locator:
        """The element at ``index``, keyed apart from the whole set."""
        return cast("Locator", FakeLocator(self.page, f"{self.key}:nth={index}"))

    def get_by_test_id(self, key: str) -> Locator:
        """A test id scoped to this element, keyed by the id itself."""
        return cast("Locator", FakeLocator(self.page, key))

    def scroll_into_view_if_needed(self) -> None:
        """Record the scroll the real call would perform."""
        self.page.events.append(("scroll", self.key, self.page.clock.value))

    def bounding_box(self) -> dict[str, float] | None:
        """The box the test shaped for this key, else the page's default box."""
        if self.key in self.page.boxes:
            return self.page.boxes[self.key]
        return dict(DEFAULT_BOX)

    def click(self) -> None:
        """Record a click and let the test's ``on_click`` hook react to it."""
        self.page.events.append(("click", self.key, self.page.clock.value))
        if self.page.on_click is not None:
            self.page.on_click(self.key)

    def press_sequentially(self, text: str, delay: float = 0) -> None:
        """Type ``text`` into this element, character by character, in recording time."""
        self.page.values[self.key] = self.page.values.get(self.key, "") + text
        self.page.events.append(("type", self.key, (text, delay), self.page.clock.value))
        self.page.clock.advance(len(text) * delay / 1000)

    def fill(self, text: str) -> None:
        """Set the whole value at once; recorded so a test can demand typing instead."""
        self.page.values[self.key] = text
        self.page.events.append(("fill", self.key, text, self.page.clock.value))

    def evaluate(self, script: str) -> None:
        """Record the page script the package ran against this element."""
        self.page.events.append(("evaluate", self.key, script, self.page.clock.value))

    def check(self) -> None:
        """Tick a control and record it, so ``to_be_checked`` can pass."""
        self.page.checked.add(self.key)
        self.page.events.append(("check", self.key, self.page.clock.value))


class FakeExpectation:
    """Playwright's ``expect`` against the fake page, with the state it observed."""

    def __init__(self, target: object, *, negated: bool = False) -> None:
        self.target = target
        self.negated = negated

    @property
    def not_(self) -> FakeExpectation:
        """The same expectation, inverted."""
        return FakeExpectation(self.target, negated=not self.negated)

    def _locator(self) -> FakeLocator:
        target = self.target
        assert isinstance(target, FakeLocator), "the expectation needs a locator, not the page"
        return target

    def to_be_visible(self, timeout: float | None = None) -> None:
        """A key in ``never_visible`` times out; the rest appears after its own delay.

        ``page.visible_delays`` is how a test models a screen that takes real time to
        arrive: the wait costs that much recording time, so a chapter that starts on a
        freshly loaded screen is that much later than the previous one's close.
        """
        locator = self._locator()
        if self.negated:
            assert locator.key not in locator.page.visible, f"{locator.key} is visible"
            return
        if locator.key in locator.page.never_visible:
            raise PlaywrightTimeoutError(
                f"Timeout {timeout if timeout is not None else 30_000}ms exceeded"
            )
        locator.page.visible.add(locator.key)
        locator.page.clock.advance(locator.page.visible_delays.get(locator.key, 0.0))

    def not_to_be_visible(self, timeout: float | None = None) -> None:
        """The element is not on the page."""
        self.not_.to_be_visible(timeout)

    to_be_hidden = not_to_be_visible

    def to_contain_text(self, text: str) -> None:
        """Record the text the element showed."""
        locator = self._locator()
        if self.negated:
            assert text not in locator.page.texts.get(locator.key, "")
            return
        locator.page.texts[locator.key] = text

    def not_to_contain_text(self, text: str) -> None:
        """The element's text does not hold ``text``."""
        self.not_.to_contain_text(text)

    def to_have_text(self, text: str) -> None:
        """The element's whole text."""
        locator = self._locator()
        if self.negated:
            assert locator.page.texts.get(locator.key) != text
            return
        assert locator.page.texts.get(locator.key) == text

    def to_have_count(self, count: int) -> None:
        """How many matches the page holds for this key."""
        locator = self._locator()
        assert locator.page.counts.get(locator.key) == count

    def to_have_value(self, value: str) -> None:
        """The field's value, which typing and filling set."""
        locator = self._locator()
        assert locator.page.values.get(locator.key) == value

    def to_be_checked(self) -> None:
        """The control was ticked."""
        locator = self._locator()
        if self.negated:
            assert locator.key not in locator.page.checked
            return
        assert locator.key in locator.page.checked

    def to_be_disabled(self) -> None:
        """The control is disabled, as the test seeded it."""
        locator = self._locator()
        assert locator.key in locator.page.disabled

    def to_be_enabled(self) -> None:
        """The control is not disabled."""
        locator = self._locator()
        assert locator.key not in locator.page.disabled

    def to_have_url(self, expected: str | Pattern[str]) -> None:
        """The page's address, as a suffix or a pattern."""
        target = self.target
        assert isinstance(target, FakePage), "the URL expectation needs the page"
        if isinstance(expected, str):
            assert target.url.endswith(expected), f"{target.url} does not end with {expected!r}"
            return
        assert expected.search(target.url) is not None, (
            f"{target.url} matches no {expected.pattern!r}"
        )


class FakePage:
    """One fake page: the clock, the state the test seeds, and every action's record.

    Query overrides: ``roles`` maps ``(role, accessible name)`` to a key, ``labels``
    maps a label to a key and ``text_queries`` maps visible text to a key. An
    unregistered query still answers, with a key the test would see in the trace.
    ``visible_delays`` is what a visibility wait for a key costs in recording time.
    """

    def __init__(self, clock: FakeClock | None = None, *, api: FakeAPI | None = None) -> None:
        self.clock = clock if clock is not None else FakeClock()
        self.api = api
        self.events: list[tuple[object, ...]] = []
        self.visible: set[str] = set()
        self.never_visible: set[str] = set()
        self.visible_delays: dict[str, float] = {}
        self.checked: set[str] = set()
        self.disabled: set[str] = set()
        self.texts: dict[str, str] = {}
        self.values: dict[str, str] = {}
        self.counts: dict[str, int] = {}
        self.boxes: dict[str, dict[str, float] | None] = {}
        self.roles: dict[tuple[str, str | None], str] = {}
        self.labels: dict[str, str] = {}
        self.text_queries: dict[str, str] = {}
        self.url = "http://narrare.test/"
        self.response = FakeResponse()
        self.on_click: Callable[[str], None] | None = None
        self.on_key: Callable[[str], None] | None = None
        self.mouse = FakeMouse(self)
        self.keyboard = FakeKeyboard(self)

    def get_by_test_id(self, key: str) -> Locator:
        """The element with this test id."""
        return cast("Locator", FakeLocator(self, key))

    def get_by_role(self, role: str, name: str | None = None, **_filters: object) -> Locator:
        """The element this role and accessible name address."""
        default = f"{role}:{name}" if name is not None else role
        return cast("Locator", FakeLocator(self, self.roles.get((role, name), default)))

    def get_by_label(self, label: str) -> Locator:
        """The field this label names."""
        return cast("Locator", FakeLocator(self, self.labels.get(label, f"label:{label}")))

    def get_by_text(self, text: str, exact: bool = False) -> Locator:
        """The element this visible text addresses."""
        del exact  # the fake has one match per text
        return cast("Locator", FakeLocator(self, self.text_queries.get(text, f"text:{text}")))

    def goto(self, url: str) -> None:
        """Record the navigation and adopt the address."""
        self.events.append(("goto", url, self.clock.value))
        self.url = f"http://narrare.test{url}"

    def wait_for_timeout(self, milliseconds: int) -> None:
        """Pass the time the real page would sleep through."""
        self.clock.advance(milliseconds / 1000)

    @contextmanager
    def expect_response(self, predicate: object) -> Generator[SimpleNamespace]:
        """The response the page answers with; the predicate is the real one."""
        assert callable(predicate)
        yield SimpleNamespace(value=self.response)


def fake_expect(target: object) -> FakeExpectation:
    """Stand in for Playwright's ``expect`` on the fake page."""
    return FakeExpectation(target)


def fake_page(*, api: FakeAPI | None = None) -> tuple[FakeClock, FakePage]:
    """One fake page and the clock that drives it."""
    clock = FakeClock()
    return clock, FakePage(clock, api=api)
