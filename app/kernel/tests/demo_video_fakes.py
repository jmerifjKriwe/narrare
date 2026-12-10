"""A fake browser page for the demo-video capture tests: real scripts, no browser.

The capture packages and the recorder drive Playwright for real in production, so
their tests drive the package's own script against a page that answers Playwright's
calls. The fake advances a fake clock instead of sleeping, records every action as an
event tuple the test can read, and lets the test name the element each query returns.

An expectation asserts against the state the test seeded or a hook set; the one
exception is a visibility check, which marks the key visible (so a later
``not_to_be_visible`` can check the transition). ``never_visible`` is the one way a
visibility wait fails: those keys never appear, which is how a capture's readiness
guarantee is tested.

Every query answers a fake locator typed as Playwright's ``Locator``, so a test and a
package are type-checked exactly as they are against the real page.

Event tuples, in clock order:

- ``("click", key, t)``
- ``("type", key, (text, delay), t)``
- ``("key", key, t)``
- ``("mouse-move", x, y, steps, t)``
- ``("visible", key, t)`` for a positive visibility expectation, and
  ``("url", expected, t)``, ``("checked", key, t)``, ``("disabled", key, t)`` and
  ``("value", key, value, t)`` for the positive expectation events; a regex URL records
  its pattern string. ``("fill", key, text, t)``, ``("evaluate", key, script, t)``,
  ``("check", key, t)``, ``("scroll", key, t)`` and ``("goto", url, t)`` cover the rest.
"""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from urllib.parse import urljoin

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping
    from re import Pattern

    from playwright.sync_api import Locator

# The origin every relative address resolves against, so a URL expectation compares a
# whole address the way Playwright's page.url reports it.
FAKE_ORIGIN = "http://narrare.test"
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


class FakeRequest:
    """The request a canned response answers: its address and its method."""

    def __init__(self, url: str, method: str = "GET") -> None:
        self.url = url
        self.method = method


class FakeResponse:
    """One canned HTTP response; the packages read ``ok``, ``status``, ``url`` and ``json()``."""

    def __init__(
        self,
        payload: object = None,
        *,
        ok: bool = True,
        status: int = 200,
        url: str = "",
        method: str = "GET",
    ) -> None:
        self.payload = payload
        self.ok = ok
        self.status = status
        self.url = url
        self.request = FakeRequest(url, method)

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

    def filter(
        self, *, has_text: str | None = None, has: object = None, **_ignored: object
    ) -> Locator:
        """The matches by contained text, keyed by that text or the contained key."""
        if has is not None:
            return cast(
                "Locator", FakeLocator(self.page, f"{self.key}:has={cast('FakeLocator', has).key}")
            )
        return cast("Locator", FakeLocator(self.page, f"{self.key}:has-text={has_text}"))

    def nth(self, index: int) -> Locator:
        """The element at ``index``, keyed apart from the whole set."""
        return cast("Locator", FakeLocator(self.page, f"{self.key}:nth={index}"))

    def get_by_test_id(self, key: str) -> Locator:
        """A test id scoped to this element, keyed by the id itself."""
        return cast("Locator", FakeLocator(self.page, key))

    def get_by_role(self, role: str, name: str | None = None, **_filters: object) -> Locator:
        """A descendant this role and accessible name address, keyed under this element."""
        suffix = role if name is None else f"{role}:{name}"
        return cast("Locator", FakeLocator(self.page, f"{self.key}:{suffix}"))

    def get_by_label(self, label: str, **_filters: object) -> Locator:
        """A labelled control inside this element."""
        return cast("Locator", FakeLocator(self.page, f"{self.key}:label:{label}"))

    def get_by_text(self, text: str, exact: bool = False) -> Locator:
        """Visible text inside this element."""
        del exact  # the fake has one match per text
        return cast("Locator", FakeLocator(self.page, f"{self.key}:text:{text}"))

    def scroll_into_view_if_needed(self, **_ignored: object) -> None:
        """Record the scroll; Playwright's keyword arguments (timeout, …) are ignored."""
        self.page.events.append(("scroll", self.key, self.page.clock.value))

    def bounding_box(self, **_ignored: object) -> dict[str, float] | None:
        """The box the test shaped for this key, else the page's default box; keywords ignored."""
        if self.key in self.page.boxes:
            return self.page.boxes[self.key]
        return dict(DEFAULT_BOX)

    def click(self, **_ignored: object) -> None:
        """Record a click and let the test's ``on_click`` hook react; keywords are ignored."""
        self.page.events.append(("click", self.key, self.page.clock.value))
        if self.page.on_click is not None:
            self.page.on_click(self.key)

    def press_sequentially(self, text: str, delay: float = 0, **_ignored: object) -> None:
        """Type ``text`` into this element, character by character, in recording time."""
        self.page.values[self.key] = self.page.values.get(self.key, "") + text
        self.page.events.append(("type", self.key, (text, delay), self.page.clock.value))
        self.page.clock.advance(len(text) * delay / 1000)

    def fill(self, text: str, **_ignored: object) -> None:
        """Set the whole value at once; recorded so a test can demand typing instead."""
        self.page.values[self.key] = text
        self.page.events.append(("fill", self.key, text, self.page.clock.value))

    def evaluate(self, script: str, arg: object = None, **_ignored: object) -> None:
        """Record the page script the package ran; its argument is accepted and ignored."""
        self.page.events.append(("evaluate", self.key, script, self.page.clock.value))

    def check(self, **_ignored: object) -> None:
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

    def to_be_visible(self, *, visible: bool = True, timeout: float | None = None) -> None:
        """Playwright's visibility expectation; ``visible=False`` means "not on the page".

        A key in ``never_visible`` raises ``AssertionError``: it never appears. A key
        that appears for the first time costs the recording time ``visible_delays`` names
        for it, so a screen that takes 0.7 s to arrive makes the next chapter start that
        much later; a re-check of a key already on the page costs nothing. Every positive
        expectation is recorded as ``("visible", key, t)``; the negated path is not.
        """
        locator = self._locator()
        wanted = visible != self.negated
        if not wanted:
            assert locator.key not in locator.page.visible, f"{locator.key} is visible"
            return
        if locator.key in locator.page.never_visible:
            raise AssertionError(f"{locator.key} never became visible")
        if locator.key in locator.page.visible:
            locator.page.events.append(("visible", locator.key, locator.page.clock.value))
            return
        locator.page.visible.add(locator.key)
        locator.page.clock.advance(locator.page.visible_delays.get(locator.key, 0.0))
        locator.page.events.append(("visible", locator.key, locator.page.clock.value))

    def not_to_be_visible(self, timeout: float | None = None) -> None:
        """The element is not on the page."""
        self.not_.to_be_visible(timeout=timeout)

    to_be_hidden = not_to_be_visible

    def to_contain_text(self, text: str) -> None:
        """The element's text holds ``text``; the page's state is read, never written."""
        locator = self._locator()
        held = locator.page.texts.get(locator.key, "")
        if self.negated:
            assert text not in held, f"{locator.key} holds {text!r}"
            return
        assert text in held, f"{locator.key} does not hold {text!r}: {held!r}"
        locator.page.events.append(("text", locator.key, text, locator.page.clock.value))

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
        """How many matches the page holds for this key; a key without one has none."""
        locator = self._locator()
        actual = locator.page.counts.get(locator.key, 0)
        if self.negated:
            assert actual != count, f"{locator.key} has {count} matches"
            return
        assert actual == count, f"{locator.key} has {actual} matches"

    def to_have_value(self, value: str) -> None:
        """The field's value, which typing and filling set."""
        locator = self._locator()
        actual = locator.page.values.get(locator.key)
        if self.negated:
            assert actual != value, f"{locator.key} holds {value!r}"
            return
        assert actual == value, f"{locator.key} holds {actual!r}"
        locator.page.events.append(("value", locator.key, value, locator.page.clock.value))

    def to_be_checked(self) -> None:
        """The control was ticked."""
        locator = self._locator()
        if self.negated:
            assert locator.key not in locator.page.checked
            return
        assert locator.key in locator.page.checked
        locator.page.events.append(("checked", locator.key, locator.page.clock.value))

    def to_be_disabled(self) -> None:
        """The control is disabled, as the test seeded it."""
        locator = self._locator()
        if self.negated:
            assert locator.key not in locator.page.disabled, f"{locator.key} is disabled"
            return
        assert locator.key in locator.page.disabled, f"{locator.key} is enabled"
        locator.page.events.append(("disabled", locator.key, locator.page.clock.value))

    def to_be_enabled(self) -> None:
        """The control is not disabled."""
        locator = self._locator()
        if self.negated:
            assert locator.key in locator.page.disabled, f"{locator.key} is enabled"
            return
        assert locator.key not in locator.page.disabled, f"{locator.key} is disabled"

    def to_have_url(self, expected: str | Pattern[str]) -> None:
        """The page's address: a string is resolved against the fake origin and compared whole."""
        target = self.target
        assert isinstance(target, FakePage), "the URL expectation needs the page"
        if isinstance(expected, str):
            resolved = urljoin(f"{FAKE_ORIGIN}/", expected)
            if self.negated:
                assert target.url != resolved, f"{target.url} is {resolved}"
                return
            assert target.url == resolved, f"{target.url} is not {resolved}"
            recorded = expected
        else:
            matched = expected.search(target.url) is not None
            if self.negated:
                assert not matched, f"{target.url} matches {expected.pattern!r}"
                return
            assert matched, f"{target.url} matches no {expected.pattern!r}"
            recorded = expected.pattern
        target.events.append(("url", recorded, target.clock.value))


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
        self.url = f"{FAKE_ORIGIN}/"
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

    def screenshot(self, **_ignored: object) -> bytes:
        """Capture the compositor surface the paint marker stores."""
        self.events.append(("screenshot", "page", self.clock.value))
        return b""

    def goto(self, url: str, **_ignored: object) -> None:
        """Record the navigation and adopt the resolved address; keywords are ignored."""
        self.events.append(("goto", url, self.clock.value))
        self.url = urljoin(f"{FAKE_ORIGIN}/", url)

    def wait_for_timeout(self, milliseconds: int) -> None:
        """Pass the time the real page would sleep through."""
        self.clock.advance(milliseconds / 1000)

    def evaluate(self, script: str, arg: object = None, **_ignored: object) -> object:
        """Record a page-level script; the fake carries no real overlay to answer."""
        del arg
        self.events.append(("evaluate", "page", script, self.clock.value))
        return None

    @contextmanager
    def expect_response(
        self, predicate: Callable[[FakeResponse], bool]
    ) -> Generator[SimpleNamespace]:
        """The canned response, checked against the package's own predicate before the body runs."""
        assert predicate(self.response), f"the canned response is not expected: {self.response.url}"
        yield SimpleNamespace(value=self.response)


def fake_expect(target: object) -> FakeExpectation:
    """Stand in for Playwright's ``expect`` on the fake page."""
    return FakeExpectation(target)


def fake_page(*, api: FakeAPI | None = None) -> tuple[FakeClock, FakePage]:
    """One fake page and the clock that drives it."""
    clock = FakeClock()
    return clock, FakePage(clock, api=api)
