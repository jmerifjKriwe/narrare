"""Contracts for the reusable writing-continuation capture package."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from scripts.demo_video.packages import writing_continuation
from scripts.demo_video.packages.writing_continuation import (
    CONTINUATION,
    INSTRUCTION,
    capture,
    chapter_button_name,
    continuation_copy,
    find_demo_scene,
)
from scripts.demo_video_manifest import (
    CaptureError,
    OutroCopy,
    Recipe,
    build_video_props,
    load_recipe,
)

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Page


SEED_BODY = "Lila was out there. And I was going to bring her home."


def test_bundled_recipe_selects_the_english_writing_continuation_package() -> None:
    root = Path(__file__).resolve().parents[3]

    recipe = load_recipe(root / "docs/demos/writing-continuation.json")

    assert recipe == Recipe(
        id="writing-continuation",
        title="Keep the good line",
        subtitle="Review a continuation before it becomes manuscript.",
        demo="dead-signal",
        locale="en",
        packages=("writing_continuation",),
        output=Path("assets/video/writing-continuation.mp4"),
        outro=OutroCopy(
            title="You keep the final say.",
            body="Nothing is saved until you review and approve it.",
        ),
    )


def test_continuation_copy_is_english_and_has_one_continuous_narrative() -> None:
    copy = continuation_copy("en")

    assert tuple(copy) == ("open", "ask", "review", "accept", "saved")
    assert copy["open"][0] == "Open the scene"
    assert copy["review"][0] == "Review the ghost text"
    assert copy["saved"][0] == "Keep the good line"
    assert INSTRUCTION == "Continue in English with a relay beneath the station."
    assert CONTINUATION == "Somewhere behind the console a relay clicked, once."

    with pytest.raises(CaptureError, match="English"):
        continuation_copy("de")


def test_find_demo_scene_selects_chapter_one_and_checks_the_body() -> None:
    chapter = {"id": "chapter-1", "title": "Ghost in the Machine", "position": 0}
    scene = {"id": "scene-1", "position": 1, "body": SEED_BODY}

    assert find_demo_scene([chapter], [scene]) == (chapter, scene)

    with pytest.raises(CaptureError, match="Ghost in the Machine"):
        find_demo_scene([], [scene])
    with pytest.raises(CaptureError, match="scene"):
        find_demo_scene([chapter], [])
    with pytest.raises(CaptureError, match="already contains"):
        find_demo_scene([chapter], [{**scene, "body": f"{SEED_BODY}\n\n{CONTINUATION}"}])
    with pytest.raises(CaptureError, match="expected hook"):
        find_demo_scene([chapter], [{**scene, "body": ""}])
    with pytest.raises(CaptureError, match="expected hook"):
        find_demo_scene([chapter], [{**scene, "body": "A different hook entirely."}])


def test_chapter_button_name_matches_the_tree_rows_accessible_name() -> None:
    # The package clicks the tree row's chapter button by the accessible name the
    # product builds from the chapter's number and title, never by button order.
    assert (
        chapter_button_name({"id": "chapter-1", "title": "Ghost in the Machine", "position": 0})
        == "Chapter 1 — Ghost in the Machine"
    )
    assert (
        chapter_button_name({"id": "chapter-2", "title": "", "position": 1})
        == "Chapter 2 — Untitled chapter"
    )


def test_chapter_clock_precondition_names_the_writing_package() -> None:
    # Unreachable from capture(): the origin is set before the first elapsed()
    # read, so the guard is pinned at the module-level seam it delegates to.
    with pytest.raises(CaptureError, match="writing_continuation chapter timing started"):
        writing_continuation._chapter_elapsed(None)  # pyright: ignore[reportPrivateUsage]


def _capture_writing_continuation(
    monkeypatch: pytest.MonkeyPatch, *, saved_ok: bool = True
) -> SimpleNamespace:
    """Drive the package's real script against the fake browser and API."""

    class FakeClock:
        value = 0.0

        def monotonic(self) -> float:
            return self.value

        def advance(self, seconds: float) -> None:
            self.value += seconds

    class FakeResponse:
        def __init__(self, data: object = None, *, ok: bool = True, status: int = 200) -> None:
            self.data = data
            self.ok = ok
            self.status = status

        def raise_for_status(self) -> None:
            pass

        def json(self) -> object:
            return self.data

    class FakeAPI:
        def __init__(self) -> None:
            self.body = SEED_BODY

        def get(self, path: str) -> FakeResponse:
            if path.endswith("/chapters"):
                return FakeResponse(
                    [{"id": "chapter-1", "title": "Ghost in the Machine", "position": 0}]
                )
            if path.endswith("/scenes"):
                return FakeResponse(
                    [{"id": "scene-1", "position": 1, "body": self.body, "title": ""}]
                )
            raise AssertionError(f"unexpected API read {path}")

    class FakeLocator:
        def __init__(self, page: FakePage, key: str) -> None:
            self.page = page
            self.key = key

        @property
        def first(self) -> FakeLocator:
            return self

        @property
        def last(self) -> FakeLocator:
            return FakeLocator(self.page, f"{self.key}:last")

        def locator(self, selector: str) -> FakeLocator:
            return FakeLocator(self.page, f"{self.key}:{selector}")

        def evaluate(self, script: str) -> None:
            self.page.events.append(("evaluate", self.key, script, self.page.clock.value))

        def get_by_role(self, role: str, name: str | None = None) -> FakeLocator:
            assert role == "button"
            assert name == "Chapter 1 — Ghost in the Machine", (
                f"chapter row clicked by an unstable locator: {name!r}"
            )
            self.page.events.append(("chapter-row-button", name, self.page.clock.value))
            return FakeLocator(self.page, "chapter-open")

        def scroll_into_view_if_needed(self) -> None:
            pass

        def bounding_box(self) -> None:
            return None

        def fill(self, text: str) -> None:
            self.page.values[self.key] = text
            self.page.events.append(("fill", self.key, text, self.page.clock.value))

        def click(self) -> None:
            self.page.events.append(("click", self.key, self.page.clock.value))
            if self.key == "continue":
                self.page.visible.update({"ghost-preview", "accept"})
                self.page.counts["accept"] = 1
                self.page.counts["ghost-preview"] = 1
                self.page.texts["ghost-preview"] = CONTINUATION
            if self.key == "focus":
                self.page.visible.add("zen-mode")

    class FakeExpectation:
        def __init__(self, locator: FakeLocator, negated: bool = False) -> None:
            self.locator = locator
            self.negated = negated

        @property
        def not_(self) -> FakeExpectation:
            return FakeExpectation(self.locator, not self.negated)

        def to_be_visible(self, timeout: float | None = None) -> None:
            assert timeout in (None, 10_000)
            if self.negated:
                assert self.locator.key not in self.locator.page.visible
                return
            if self.locator.key == "accept":
                assert self.locator.key in self.locator.page.visible
            self.locator.page.visible.add(self.locator.key)
            self.locator.page.events.append(
                ("visible", self.locator.key, self.locator.page.clock.value)
            )

        def not_to_be_visible(self) -> None:
            assert self.locator.key not in self.locator.page.visible

        to_be_hidden = not_to_be_visible

        def to_contain_text(self, text: str) -> None:
            assert not self.negated
            self.locator.page.texts[self.locator.key] = text

        def not_to_contain_text(self, text: str) -> None:
            assert text not in self.locator.page.texts[self.locator.key]

        def to_have_text(self, text: str) -> None:
            assert self.locator.page.texts[self.locator.key] == text

        def to_have_count(self, count: int) -> None:
            assert self.locator.page.counts[self.locator.key] == count

        def to_have_value(self, value: str) -> None:
            assert self.locator.page.values[self.locator.key] == value

    class FakeKeyboard:
        def __init__(self, page: FakePage) -> None:
            self.page = page

        def press(self, key: str) -> None:
            if key == "Control+End":
                self.page.events.append(("control-end", self.page.clock.value))
                return
            assert key == "Tab"
            self.page.events.append(("tab", self.page.clock.value))
            self.page.api.body = f"{SEED_BODY}\n\n{CONTINUATION}"
            self.page.counts["accept"] = 0
            self.page.counts["ghost-preview"] = 0
            self.page.visible.discard("accept")
            self.page.visible.discard("ghost-preview")
            self.page.visible.add("saved-foot")
            self.page.texts["prose"] = self.page.api.body
            self.page.clock.advance(0.001)

    class FakePage:
        def __init__(self, clock: FakeClock, api: FakeAPI) -> None:
            self.clock = clock
            self.api = api
            self.events: list[tuple[object, ...]] = []
            self.visible: set[str] = set()
            self.counts: dict[str, int] = {}
            self.texts: dict[str, str] = {"prose": SEED_BODY, "workspace-ribbon": "Chapter 1"}
            self.values: dict[str, str] = {}
            self.keyboard = FakeKeyboard(self)

        def get_by_test_id(self, key: str) -> FakeLocator:
            return FakeLocator(self, key)

        def get_by_role(self, role: str, name: str | None = None) -> FakeLocator:
            if role == "textbox" and name == "Scene prose":
                return FakeLocator(self, "prose")
            if role == "textbox" and name == "Instruction for the continuation":
                return FakeLocator(self, "prompt")
            if role == "button" and name == "Continue writing":
                return FakeLocator(self, "continue")
            if role == "button" and name == "Accept suggestion":
                return FakeLocator(self, "accept")
            if role == "button" and name == "Focus (F9)":
                return FakeLocator(self, "focus")
            raise AssertionError(f"unexpected role query {role!r} {name!r}")

        def get_by_text(self, text: str, exact: bool = False) -> FakeLocator:
            if text == "Automatically saved":
                return FakeLocator(self, "saved-foot")
            if text == CONTINUATION:
                return FakeLocator(self, "accepted")
            raise AssertionError(f"unexpected text query {text!r}")

        def goto(self, url: str) -> None:
            assert url == "/novels/novel"

        def wait_for_timeout(self, milliseconds: int) -> None:
            self.clock.advance(milliseconds / 1000)

        @contextmanager
        def expect_response(self, predicate: object):
            assert callable(predicate)
            yield SimpleNamespace(value=FakeResponse(ok=saved_ok, status=200 if saved_ok else 500))

    clock = FakeClock()
    api = FakeAPI()
    page = FakePage(clock, api)

    def fake_expect(locator: FakeLocator) -> FakeExpectation:
        return FakeExpectation(locator)

    monkeypatch.setattr(writing_continuation.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(writing_continuation, "expect", fake_expect)

    clip = capture(cast("Page", page), cast("httpx.Client", api), "novel", "en")
    return SimpleNamespace(page=page, api=api, clock=clock, clip=clip)


def test_capture_accepts_before_saved_and_returns_no_suggestions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _capture_writing_continuation(monkeypatch)
    page = captured.page
    api = captured.api
    clip = captured.clip
    chapters = {chapter.id: chapter for chapter in clip.chapters}
    saved_start = clip.trim_before + chapters["saved"].start
    tab_time = cast("float", next(event[1] for event in page.events if event[0] == "tab"))
    saved_visible = cast(
        "float",
        next(
            event[2] for event in page.events if event[0] == "visible" and event[1] == "saved-foot"
        ),
    )

    assert clip.id == "writing_continuation"
    assert clip.suggestions == ()
    assert api.body == f"{SEED_BODY}\n\n{CONTINUATION}"
    assert tab_time < saved_visible <= saved_start
    assert page.values["prompt"] == INSTRUCTION
    assert any(event[0] == "click" and event[1] == "focus" for event in page.events)
    assert "zen-mode" in page.visible
    assert any(
        event[0] == "chapter-row-button" and event[1] == "Chapter 1 — Ghost in the Machine"
        for event in page.events
    )
    scrolls = [event for event in page.events if event[0] == "evaluate"]
    assert any(
        event[1] == "ghost-preview" and "block: 'center'" in cast("str", event[2])
        for event in scrolls
    )
    assert any(
        event[1] == "accepted" and "block: 'center'" in cast("str", event[2]) for event in scrolls
    )
    for identifier, minimum in {
        "open": 2.4,
        "ask": 1.0,
        "review": 3.0,
        "accept": 1.2,
        "saved": 3.0,
    }.items():
        chapter = chapters[identifier]
        assert chapter.end - chapter.start >= minimum - 1e-9
    recipe = Recipe(
        id="writing-continuation",
        title="Keep the good line",
        subtitle="Review a continuation before it becomes manuscript.",
        demo="dead-signal",
        locale="en",
        packages=("writing_continuation",),
        output=Path("assets/video/writing-continuation.mp4"),
    )
    build_video_props(recipe, (clip,))


def test_capture_fails_when_the_save_request_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(CaptureError, match="save request was refused"):
        _capture_writing_continuation(monkeypatch, saved_ok=False)
