"""Contracts for the reusable first-start setup capture package."""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit

import pytest

from scripts.demo_video.packages import first_start
from scripts.demo_video.packages.first_start import first_start_copy, require_fresh_instance
from scripts.demo_video_manifest import CaptureError

if TYPE_CHECKING:
    import re

    import httpx
    from playwright.sync_api import Page


class FakeResponse:
    def __init__(self, payload: object = None, *, ok: bool = True, status: int = 200) -> None:
        self.payload = payload
        self.ok = ok
        self.status = status

    def raise_for_status(self) -> None:
        pass

    def json(self) -> object:
        return self.payload


class FakeAPI:
    def __init__(
        self,
        *,
        complete: bool = False,
        novels: list[dict[str, str]] | None = None,
    ) -> None:
        self.complete = complete
        self.novels = [] if novels is None else novels
        self.calls: list[str] = []

    def get(self, path: str) -> FakeResponse:
        self.calls.append(path)
        if path == "/api/setup/status":
            return FakeResponse({"complete": self.complete})
        if path == "/api/writing/novels":
            return FakeResponse(self.novels)
        raise AssertionError(f"unexpected API read {path}")


def test_require_fresh_instance_accepts_an_unconfigured_empty_stack() -> None:
    api = FakeAPI()

    require_fresh_instance(cast("httpx.Client", api))

    assert api.calls == ["/api/setup/status", "/api/writing/novels"]


def test_require_fresh_instance_refuses_completed_setup() -> None:
    api = FakeAPI(complete=True)

    with pytest.raises(CaptureError, match="setup already complete"):
        require_fresh_instance(cast("httpx.Client", api))

    assert api.calls == ["/api/setup/status"]


def test_require_fresh_instance_refuses_an_existing_novel() -> None:
    api = FakeAPI(novels=[{"id": "existing"}])

    with pytest.raises(CaptureError, match="already contains a novel"):
        require_fresh_instance(cast("httpx.Client", api))


def test_english_copy_defines_the_six_chapters_in_order() -> None:
    assert tuple(first_start_copy("en")) == (
        "welcome",
        "basis",
        "structure",
        "ai_rules",
        "provisioning",
        "library",
    )


def test_non_english_capture_is_refused_before_recording() -> None:
    with pytest.raises(CaptureError, match="English"):
        first_start_copy("fr")


DISABLED_PROVISIONING_CTAS = frozenset(
    {
        "Explore the entity & lore graph first",
        "Enter the writing workspace directly (chapter 1)",
    }
)


def _capture_first_start(
    monkeypatch: pytest.MonkeyPatch, *, setup_ok: bool = True
) -> SimpleNamespace:
    """Drive the package's real script against the fake browser and API."""

    class FakeClock:
        value = 0.0

        def monotonic(self) -> float:
            return self.value

        def advance(self, seconds: float) -> None:
            self.value += seconds

    class FakeLocator:
        def __init__(self, page: FakePage, kind: str, label: str) -> None:
            self.page = page
            self.kind = kind
            self.label = label

        @property
        def first(self) -> FakeLocator:
            return self

        def check(self) -> None:
            assert self.kind == "radio"
            self.page.actions.append(f"radio:{self.label}")

        def click(self) -> None:
            # The provisioning step's two CTAs are disabled in the product; a
            # capture that clicks one must fail here, not pass silently.
            assert self.label not in DISABLED_PROVISIONING_CTAS, (
                f"first_start clicked the disabled provisioning CTA {self.label!r}"
            )
            assert self.kind in {"button", "link"}
            self.page.actions.append(f"{self.kind}:{self.label}")
            destinations = {
                "»Dead Signal«": "/setup/basis?demo=dead-signal",
                "Continue to step 2 — dramaturgy & structure": (
                    "/setup/structure?demo=dead-signal"
                ),
                "Continue to step 3 — AI partner & causality rules": (
                    "/setup/ai-rules?demo=dead-signal&typology=plotter&form=three-act&canon=3"
                ),
                "Continue to step 4 — provisioning & start": (
                    "/setup/provisioning?demo=dead-signal&typology=plotter&form=three-act"
                    "&canon=3&role=archivar"
                ),
                "Back to the library overview": "/",
            }
            self.page.url = f"http://narrare.test{destinations[self.label]}"

        def scroll_into_view_if_needed(self) -> None:
            pass

        def bounding_box(self) -> dict[str, float]:
            return {"x": 120.0, "y": 90.0, "width": 480.0, "height": 140.0}

    class FakeExpectation:
        def __init__(self, target: FakeLocator | FakePage) -> None:
            self.target = target

        def to_be_visible(self) -> None:
            assert isinstance(self.target, FakeLocator)
            assert self.target.kind != "hidden"
            if self.target.kind == "heading":
                self.target.page.actions.append(f"heading:{self.target.label}")
            elif self.target.kind == "text":
                self.target.page.actions.append(f"text:{self.target.label}")

        def to_be_disabled(self) -> None:
            assert isinstance(self.target, FakeLocator)
            assert self.target.kind == "field"
            self.target.page.actions.append(f"disabled:{self.target.label}")

        def to_be_checked(self) -> None:
            assert isinstance(self.target, FakeLocator)
            assert self.target.kind == "radio"
            self.target.page.actions.append(f"checked:{self.target.label}")

        def to_have_value(self, value: str) -> None:
            assert isinstance(self.target, FakeLocator)
            assert self.target.page.values[self.target.label] == value
            self.target.page.actions.append(f"value:{self.target.label}:{value}")

        def to_have_url(self, expected: str | re.Pattern[str]) -> None:
            assert isinstance(self.target, FakePage)
            if isinstance(expected, str):
                assert self.target.url.endswith(expected)
            else:
                assert expected.search(self.target.url)
            parts = urlsplit(self.target.url)
            path = parts.path + (f"?{parts.query}" if parts.query else "")
            self.target.actions.append(f"url:{path}")

    class FakePage:
        def __init__(self, clock: FakeClock, api: FakeAPI) -> None:
            self.clock = clock
            self.api = api
            self.actions: list[str] = []
            self.url = "http://narrare.test/"
            self.values = {
                "Working title (bound)": "Dead Signal",
                "Genre (bound)": "Science Fiction",
                "Canon strictness": "3",
            }

        def goto(self, url: str) -> None:
            assert url == "/"
            self.actions.append("goto:/")
            self.url = f"http://narrare.test{url}"

        def get_by_role(self, role: str, name: str, *, level: int | None = None) -> FakeLocator:
            assert name
            assert level in (None, 2)
            return FakeLocator(self, role, name)

        def get_by_label(self, label: str) -> FakeLocator:
            return FakeLocator(self, "field", label)

        def get_by_text(self, text: str, *, exact: bool = False) -> FakeLocator:
            assert exact is True
            if text == "Dead Signal":
                return FakeLocator(self, "hidden", text)
            return FakeLocator(self, "text", text)

        def wait_for_timeout(self, milliseconds: int) -> None:
            self.clock.advance(milliseconds / 1000)

        @contextmanager
        def expect_response(self, predicate: object):
            assert callable(predicate)
            yield SimpleNamespace(value=FakeResponse(ok=setup_ok, status=200 if setup_ok else 500))
            self.api.complete = True
            self.api.novels = [{"id": "created", "title": "Dead Signal"}]
            self.actions.append("setup-response")

    clock = FakeClock()
    api = FakeAPI()
    page = FakePage(clock, api)

    def fake_expect(target: FakeLocator | FakePage) -> FakeExpectation:
        return FakeExpectation(target)

    monkeypatch.setattr(
        first_start,
        "time",
        SimpleNamespace(monotonic=clock.monotonic),
        raising=False,
    )
    monkeypatch.setattr(first_start, "expect", fake_expect, raising=False)

    clip = first_start.capture(cast("Page", page), cast("httpx.Client", api), "", "en")
    return SimpleNamespace(page=page, api=api, clock=clock, clip=clip)


def test_chapter_clock_precondition_names_the_first_start_package() -> None:
    # Unreachable from capture(): the origin is set before the first elapsed()
    # read, so the guard is pinned at the module-level seam it delegates to.
    with pytest.raises(CaptureError, match="first_start chapter timing started"):
        first_start._chapter_elapsed(None)  # pyright: ignore[reportPrivateUsage]


def test_capture_drives_the_real_setup_order_and_returns_no_suggestions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _capture_first_start(monkeypatch)
    page = captured.page
    api = captured.api
    clip = captured.clip

    assert page.actions == [
        "goto:/",
        "heading:Step in. Your unwritten work awaits.",
        "radio:English",
        "link:»Dead Signal«",
        "url:/setup/basis?demo=dead-signal",
        "heading:How would you like to begin your literary work?",
        "disabled:Working title (bound)",
        "value:Working title (bound):Dead Signal",
        "disabled:Genre (bound)",
        "value:Genre (bound):Science Fiction",
        "button:Continue to step 2 — dramaturgy & structure",
        "url:/setup/structure?demo=dead-signal",
        "heading:Dramaturgic framework & narrative architecture",
        "radio:The Architect (Plotter)",
        "checked:The Architect (Plotter)",
        "radio:Classic three-act arc",
        "checked:Classic three-act arc",
        "button:Continue to step 3 — AI partner & causality rules",
        "url:/setup/ai-rules?demo=dead-signal&typology=plotter&form=three-act&canon=3",
        "heading:How should your AI partner work with you?",
        "radio:Silent archivist & fact-checker",
        "checked:Silent archivist & fact-checker",
        "value:Canon strictness:3",
        "button:Continue to step 4 — provisioning & start",
        "setup-response",
        "url:/setup/provisioning?demo=dead-signal&typology=plotter&form=three-act&canon=3&role=archivar",
        "heading:Your atelier for “Dead Signal” is being bound.",
        "text:Ready (100%)",
        "link:Back to the library overview",
        "url:/",
        "heading:The Bookshelf",
        "heading:Dead Signal",
    ]
    assert api.calls == [
        "/api/setup/status",
        "/api/writing/novels",
        "/api/setup/status",
        "/api/writing/novels",
    ]
    assert api.complete is True
    assert api.novels == [{"id": "created", "title": "Dead Signal"}]
    assert clip.id == "first_start"
    assert clip.src == "captures/first_start.webm"
    assert clip.suggestions == ()
    assert clip.trim_before == pytest.approx(0.3)
    assert [chapter.id for chapter in clip.chapters] == [
        "welcome",
        "basis",
        "structure",
        "ai_rules",
        "provisioning",
        "library",
    ]
    assert clip.chapters[0].start == 0.0
    assert all(
        left.end == right.start
        for left, right in zip(clip.chapters, clip.chapters[1:], strict=False)
    )
    assert clip.chapters[-1].end == pytest.approx(clip.duration)
    assert all(chapter.focus is not None for chapter in clip.chapters)
    # The fake refuses those clicks outright; this restates the absence in the
    # recorded trace so a regressed fake cannot hide a regressed package.
    assert DISABLED_PROVISIONING_CTAS.isdisjoint(page.actions)


def test_capture_fails_when_the_setup_post_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(CaptureError, match="setup request was refused"):
        _capture_first_start(monkeypatch, setup_ok=False)
