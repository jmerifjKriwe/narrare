"""The setup-basis capture is its own seam, tested without a browser.

The helper walks the first setup wizard step the way the real capture does:
visit the page, type into the two fields, press both genre buttons, prove the
pressed state, and blur the caret before the frame. Faking the page, the
assertions and the shot keeps this a unit test: no stack, no Playwright, no
PNG.
"""

from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest

from app.kernel.db import testsupport
from scripts import screenshots
from scripts.screenshots import (  # pyright: ignore[reportPrivateUsage]
    _capture_setup_basis,  # pyright: ignore[reportPrivateUsage]  the walk is the unit under test
    _seed_canon,  # pyright: ignore[reportPrivateUsage]  the seeds are units too
    _seed_writing,  # pyright: ignore[reportPrivateUsage]
)

if TYPE_CHECKING:
    from collections.abc import Callable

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

    def fake_shot(target: Page, out: Path, name: str, *, only: Any = None) -> Path | None:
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


class FakeShotPage:
    """The page surface the shot helper touches, writing the fake PNG."""

    def __init__(self) -> None:
        self.screenshots: list[str] = []
        self.mouse = self

    def move(self, x: int, y: int) -> None:
        pass

    def evaluate(self, script: str) -> None:
        pass

    def wait_for_timeout(self, timeout: float) -> None:
        pass

    def screenshot(self, *, path: str, animations: str, caret: str) -> None:
        self.screenshots.append(path)
        Path(path).write_bytes(b"png")


def test_shot_writes_only_a_selected_frame(tmp_path: Path) -> None:
    page = FakeShotPage()
    out = tmp_path / "masters"
    out.mkdir()

    written = screenshots._shot(cast("Page", page), out, "27-causality", only={"27-causality"})  # pyright: ignore[reportPrivateUsage]
    skipped = screenshots._shot(cast("Page", page), out, "41-timeline", only={"27-causality"})  # pyright: ignore[reportPrivateUsage]

    assert written == out / "27-causality.png"
    assert skipped is None
    assert (out / "27-causality.png").read_bytes() == b"png"
    assert not (out / "41-timeline.png").exists()
    assert page.screenshots == [str(out / "27-causality.png")]


class FakeEventPage:
    """The page surface the browser-error recorder touches: its handlers."""

    def __init__(self) -> None:
        self.handlers: dict[str, Any] = {}

    def on(self, event: str, handler: Any) -> None:
        self.handlers[event] = handler


class FakeConsoleMessage:
    def __init__(self, kind: str, text: str) -> None:
        self.type = kind
        self.text = text


def test_browser_error_recorder_collects_page_and_console_errors() -> None:
    page = FakeEventPage()
    watch = screenshots._watch_browser_errors  # pyright: ignore[reportPrivateUsage]
    errors = watch(cast("Page", page))

    page.handlers["pageerror"](TypeError("boom"))
    page.handlers["console"](FakeConsoleMessage("error", "bang"))
    page.handlers["console"](FakeConsoleMessage("warning", "hush"))

    assert errors == ["pageerror: boom", "console.error: bang"]


def test_browser_error_report_is_silent_when_clean_and_indented_when_not(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = screenshots._report_browser_errors  # pyright: ignore[reportPrivateUsage]
    report([])
    assert capsys.readouterr().err == ""

    report(["pageerror: boom", "console.error: bang"])
    assert capsys.readouterr().err == (
        "browser errors during the capture:\n  pageerror: boom\n  console.error: bang\n"
    )


def test_browser_error_report_on_failure_is_silent_without_a_failure(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = screenshots._report_browser_errors_on_failure  # pyright: ignore[reportPrivateUsage]
    report(["pageerror: boom"])
    assert capsys.readouterr().err == ""

    try:
        raise RuntimeError("capture failed")
    except RuntimeError:
        report(["pageerror: boom"])
    assert "pageerror: boom" in capsys.readouterr().err


def test_capture_setup_basis_with_a_filtered_shot_appends_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The real _shot answers None for a frame outside the selection, and
    # the walk still visits the wizard step: only the append is skipped,
    # so the written list never names a file that was not written.
    page = FakePage()
    written: list[Path] = []

    def fake_expect(locator: FakeLocator) -> FakeExpectation:
        return FakeExpectation(page, locator)

    monkeypatch.setattr(screenshots, "expect", fake_expect)

    _capture_setup_basis(cast("Page", page), tmp_path, written, only={"27-causality"})

    assert page.gotos == [f"{screenshots.WEB}/setup/basis"]
    assert written == []


def _fake_capture(names: list[str], calls: list[Any]) -> Any:
    def capture(out: Path, shots: Any = None) -> list[Path]:
        calls.append(shots)
        selected = list(shots) if shots is not None else names
        out.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for name in selected:
            path = out / f"{name}.png"
            path.write_bytes(b"new-" + name.encode())
            written.append(path)
        return written

    return capture


def test_main_subset_capture_keeps_unselected_masters_and_renders_the_full_index(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from scripts.screenshot_manifest import SHOTS, render_index

    out = tmp_path / "assets" / "screenshots"
    out.mkdir(parents=True)
    for shot in SHOTS:
        (out / shot.filename).write_bytes(b"old-" + shot.name.encode())
    index = tmp_path / "docs" / "README.md"
    calls: list[Any] = []
    monkeypatch.setattr(screenshots, "capture", _fake_capture([s.name for s in SHOTS], calls))

    assert (
        screenshots.main(["--out", str(out), "--index", str(index), "--shots", "27-causality"]) == 0
    )

    assert calls == [("27-causality",)]
    assert (out / "27-causality.png").read_bytes() == b"new-27-causality"
    for shot in SHOTS:
        if shot.name != "27-causality":
            assert (out / shot.filename).read_bytes() == b"old-" + shot.name.encode(), shot.name
    rendered = index.read_text(encoding="utf-8")
    assert rendered == render_index(SHOTS)
    for shot in SHOTS:
        assert shot.filename in rendered


def test_main_full_capture_without_shots_replaces_the_whole_set(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from scripts.screenshot_manifest import SHOTS

    out = tmp_path / "assets" / "screenshots"
    out.mkdir(parents=True)
    (out / "stale-extra.png").write_bytes(b"stale")
    for shot in SHOTS:
        (out / shot.filename).write_bytes(b"old-" + shot.name.encode())
    index = tmp_path / "docs" / "README.md"
    calls: list[Any] = []
    monkeypatch.setattr(screenshots, "capture", _fake_capture([s.name for s in SHOTS], calls))

    assert screenshots.main(["--out", str(out), "--index", str(index)]) == 0

    assert calls == [None]
    assert not (out / "stale-extra.png").exists()
    for shot in SHOTS:
        assert (out / shot.filename).read_bytes() == b"new-" + shot.name.encode(), shot.name


def test_main_rejects_an_unknown_shot_before_capturing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(screenshots, "capture", _fake_capture([], calls))

    with pytest.raises(SystemExit) as exit_info:
        screenshots.main(
            [
                "--out",
                str(tmp_path / "assets" / "screenshots"),
                "--index",
                str(tmp_path / "docs" / "README.md"),
                "--shots",
                "99-nope",
            ]
        )

    assert exit_info.value.code == 2
    assert calls == []


# --- publish_subset guards and --shots CLI routing ---


def _subset_fixture(tmp_path: Path, staged_names: list[str]) -> tuple[Path, Path, Path, Path]:
    from scripts.screenshot_manifest import SHOTS

    masters = tmp_path / "assets" / "screenshots"
    masters.mkdir(parents=True)
    for shot in SHOTS:
        (masters / shot.filename).write_bytes(b"old-" + shot.name.encode())
    index = tmp_path / "docs" / "README.md"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text("previous index\n", encoding="utf-8")
    staged = tmp_path / "stage" / "masters"
    staged.mkdir(parents=True)
    for name in staged_names:
        (staged / f"{name}.png").write_bytes(b"new-" + name.encode())
    staged_index = tmp_path / "stage" / "README.md"
    staged_index.write_text("new index\n", encoding="utf-8")
    return masters, index, staged, staged_index


def test_publish_subset_deduplicates_duplicate_names(tmp_path: Path) -> None:
    from scripts.screenshots_publish import publish_subset

    masters, index, staged, staged_index = _subset_fixture(tmp_path, ["27-causality"])

    publish_subset(masters, index, staged, staged_index, ["27-causality", "27-causality"])

    assert (masters / "27-causality.png").read_bytes() == b"new-27-causality"
    assert (masters / "41-timeline.png").read_bytes() == b"old-41-timeline"
    assert index.read_text(encoding="utf-8") == "new index\n"


def test_publish_subset_rejects_empty_names(tmp_path: Path) -> None:
    from scripts.screenshots_publish import publish_subset

    masters, index, staged, staged_index = _subset_fixture(tmp_path, ["27-causality"])

    with pytest.raises(SystemExit, match="at least one shot name"):
        publish_subset(masters, index, staged, staged_index, [])


def test_publish_subset_rejects_a_missing_staged_png(tmp_path: Path) -> None:
    from scripts.screenshots_publish import publish_subset

    masters, index, staged, staged_index = _subset_fixture(tmp_path, ["27-causality"])

    with pytest.raises(SystemExit, match=r"missing=\['41-timeline\.png'\]"):
        publish_subset(masters, index, staged, staged_index, ["27-causality", "41-timeline"])


def test_publish_subset_rejects_a_missing_retained_master(tmp_path: Path) -> None:
    from scripts.screenshots_publish import publish_subset

    masters, index, staged, staged_index = _subset_fixture(tmp_path, ["27-causality"])
    (masters / "37-shelf.png").unlink()

    with pytest.raises(SystemExit, match=r"missing=\['37-shelf\.png'\]"):
        publish_subset(masters, index, staged, staged_index, ["27-causality"])

    # The refusal lands before any swap or index write: the destination
    # and the previous index are exactly as they stood.
    assert (masters / "27-causality.png").read_bytes() == b"old-27-causality"
    assert (staged / "27-causality.png").read_bytes() == b"new-27-causality"
    assert index.read_text(encoding="utf-8") == "previous index\n"


def test_publish_subset_rejects_an_extra_staged_png(tmp_path: Path) -> None:
    from scripts.screenshots_publish import publish_subset

    masters, index, staged, staged_index = _subset_fixture(tmp_path, ["27-causality", "extra"])

    with pytest.raises(SystemExit, match=r"extra=\['extra\.png'\]"):
        publish_subset(masters, index, staged, staged_index, ["27-causality"])


def test_capture_refuses_an_attached_stack_before_creating_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(screenshots, "ATTACH", True, raising=False)
    started: list[str] = []

    def fail_vendor() -> object:
        started.append("vendor")
        raise AssertionError("vendor must not start for an attached capture")

    monkeypatch.setattr(screenshots, "chat_vendor", fail_vendor)
    out = tmp_path / "out"

    with pytest.raises(SystemExit, match="isolated stack"):
        screenshots.capture(out)

    assert not out.exists()
    assert started == []


def test_main_refuses_an_attached_stack_before_creating_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(screenshots, "ATTACH", True, raising=False)
    calls: list[object] = []

    def fail_capture(*_args: object, **_kwargs: object) -> list[Path]:
        calls.append("capture")
        raise AssertionError("capture must not run for an attached stack")

    monkeypatch.setattr(screenshots, "capture", fail_capture)
    out = tmp_path / "assets" / "screenshots"
    index = tmp_path / "docs" / "README.md"

    with pytest.raises(SystemExit, match="isolated stack"):
        screenshots.main(["--out", str(out), "--index", str(index)])

    assert not out.parent.exists()
    assert not index.parent.exists()
    assert calls == []


def test_capture_skips_database_cleanup_when_attached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(screenshots, "ATTACH", True, raising=False)
    monkeypatch.setattr(screenshots, "ensure_isolated_stack", lambda: None, raising=False)
    dropped: list[str] = []

    def stop_vendor() -> None:
        raise RuntimeError("stop capture in vendor setup")

    monkeypatch.setattr(screenshots, "chat_vendor", stop_vendor)
    monkeypatch.setattr(screenshots, "stop_shared_web", lambda: None)
    monkeypatch.setattr(screenshots, "drop_database", dropped.append)

    with pytest.raises(RuntimeError, match="stop capture in vendor setup"):
        screenshots.capture(tmp_path / "out")

    assert dropped == []


def test_capture_preserves_the_primary_error_when_web_stop_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing shared-web stop neither blocks the drop nor replaces the capture error."""
    monkeypatch.setattr(screenshots, "ensure_isolated_stack", lambda: None, raising=False)
    calls: list[str] = []

    def stop_web() -> None:
        calls.append("stop")
        raise RuntimeError("web stop failed")

    monkeypatch.setattr(screenshots, "stop_shared_web", stop_web)
    monkeypatch.setattr(screenshots, "drop_database", calls.append)

    def stop_vendor() -> None:
        raise RuntimeError("capture failed in vendor setup")

    monkeypatch.setattr(screenshots, "chat_vendor", stop_vendor)

    with pytest.raises(RuntimeError, match="capture failed in vendor setup") as failed:
        screenshots.capture(tmp_path / "out")

    assert calls == ["stop", screenshots.DATABASE]
    assert any("web stop failed" in note for note in getattr(failed.value, "__notes__", []))


def test_capture_preserves_the_primary_error_when_the_database_drop_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An individual ownership refusal is visible on the original error."""
    invalid = "malformed_screenshot"
    monkeypatch.setattr(screenshots, "DATABASE", invalid)
    monkeypatch.setattr(testsupport, "_RUN_DATABASES", [invalid])
    monkeypatch.setattr(screenshots, "stop_shared_web", lambda: None)
    primary = RuntimeError("capture failed in vendor setup")

    def stop_vendor() -> None:
        raise primary

    monkeypatch.setattr(screenshots, "chat_vendor", stop_vendor)
    with pytest.raises(RuntimeError) as failed:
        screenshots.capture(tmp_path / "out")

    assert failed.value is primary
    assert any(invalid in note for note in getattr(primary, "__notes__", []))


async def test_capture_drops_only_its_own_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pending = testsupport._RUN_DATABASES  # pyright: ignore[reportPrivateUsage]
    recorded = pending.copy()
    own = testsupport.test_database("capture_own")
    other = testsupport.test_database("capture_other")
    monkeypatch.setattr(screenshots, "DATABASE", own)
    monkeypatch.setattr(screenshots, "stop_shared_web", lambda: None)

    def stop_vendor() -> None:
        raise RuntimeError("stop before opening a browser")

    monkeypatch.setattr(screenshots, "chat_vendor", stop_vendor)
    try:
        testsupport.ensure_database(own)
        testsupport.ensure_database(other)
        async with testsupport.admin_name_lock(other) as conn:
            before = await testsupport._database_identity(conn, other)  # pyright: ignore[reportPrivateUsage]
        assert before is not None
        # Isolate the bystander check from other tests' session databases.
        pending[:] = [own, other]
        try:
            with pytest.raises(RuntimeError, match="stop before opening a browser"):
                screenshots.capture(tmp_path / "out")
        finally:
            pending[:0] = recorded
        assert not testsupport.is_run_database(own)
        assert testsupport.is_run_database(other)
        async with testsupport.admin_name_lock(other) as conn:
            assert await testsupport._database_identity(conn, other) == before  # pyright: ignore[reportPrivateUsage]
            assert await testsupport._database_identity(conn, own) is None  # pyright: ignore[reportPrivateUsage]
    finally:
        for name in (own, other):
            if testsupport.is_run_database(name):
                testsupport.drop_database(name)


class _CleanupProbeClock:
    def install(self, *, time: Any) -> None:
        pass


class _CleanupProbePage:
    """Just enough page for capture()'s opening statements on faked frames."""

    def __init__(self) -> None:
        self.handlers: dict[str, Any] = {}
        self.clock = _CleanupProbeClock()

    def on(self, event: str, handler: Any) -> None:
        self.handlers[event] = handler

    def add_init_script(self, _script: str) -> None:
        pass

    def goto(self, _url: str) -> None:
        pass

    def get_by_role(self, *_args: Any, **_kwargs: Any) -> object:
        return object()


class _CleanupProbeContext:
    def __enter__(self) -> _CleanupProbeContext:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def new_page(self) -> _CleanupProbePage:
        return _CleanupProbePage()


class _CleanupProbeBrowser:
    def __enter__(self) -> _CleanupProbeBrowser:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def new_context(self, **_kwargs: Any) -> _CleanupProbeContext:
        return _CleanupProbeContext()


class _CleanupProbeChromium:
    def launch(self, **_kwargs: Any) -> _CleanupProbeBrowser:
        return _CleanupProbeBrowser()


class _CleanupProbePlaywright:
    def __init__(self) -> None:
        self.chromium = _CleanupProbeChromium()


@pytest.mark.parametrize("failure", ["web", "database"])
def test_capture_surfaces_cleanup_errors_without_a_primary_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """A green capture whose cleanup fails must not succeed silently."""
    from contextlib import contextmanager

    monkeypatch.setattr(screenshots, "ensure_isolated_stack", lambda: None, raising=False)
    dropped: list[str] = []

    def stop_web() -> None:
        raise RuntimeError("web stop failed")

    if failure == "web":
        monkeypatch.setattr(screenshots, "stop_shared_web", stop_web)
        monkeypatch.setattr(screenshots, "drop_database", dropped.append)
    else:
        monkeypatch.setattr(screenshots, "stop_shared_web", lambda: None)
        monkeypatch.setattr(screenshots, "DATABASE", "malformed_screenshot")
        monkeypatch.setattr(testsupport, "_RUN_DATABASES", ["malformed_screenshot"])

    @contextmanager
    def fake_vendor():
        yield _FakeVendor()

    @contextmanager
    def fake_stack(**_kwargs: Any):
        yield None

    @contextmanager
    def fake_api():
        yield object()

    @contextmanager
    def fake_sync_playwright():
        yield _CleanupProbePlaywright()

    monkeypatch.setattr(screenshots, "chat_vendor", fake_vendor)
    monkeypatch.setattr(screenshots, "run_stack", fake_stack)
    monkeypatch.setattr(screenshots, "_api", fake_api)
    monkeypatch.setattr(screenshots, "sync_playwright", fake_sync_playwright)

    def fake_expect(_locator: Any) -> _WalkExpectation:
        return _WalkExpectation()

    def fake_shot(_page: Any, out: Path, name: str, only: Any = None) -> Path:
        return out / f"{name}.png"

    def fake_setup_basis(*_args: Any, **_kwargs: Any) -> None:
        pass

    def fake_seed(_api: Any) -> tuple[str, list[str]]:
        return ("novel", ["a", "b", "c"])

    def fake_plant(*_args: Any) -> None:
        pass

    def fake_route(_api: Any, _vendor: Any) -> tuple[str, str]:
        return ("pid", "mid")

    def fake_capture(*_args: Any, **_kwargs: Any) -> list[Path]:
        return []

    monkeypatch.setattr(screenshots, "expect", fake_expect)
    monkeypatch.setattr(screenshots, "_shot", fake_shot)
    monkeypatch.setattr(screenshots, "_capture_setup_basis", fake_setup_basis)
    monkeypatch.setattr(screenshots, "_seed", fake_seed)
    monkeypatch.setattr(screenshots, "_plant_contradiction", fake_plant)
    monkeypatch.setattr(screenshots, "_route_model", fake_route)
    monkeypatch.setattr(screenshots, "_capture", fake_capture)

    if failure == "web":
        with pytest.raises(RuntimeError, match="web stop failed"):
            screenshots.capture(tmp_path / "out")
        assert dropped == [screenshots.DATABASE]
    else:
        with pytest.raises(
            testsupport.DestructiveTestDatabaseRefused, match="malformed_screenshot"
        ):
            screenshots.capture(tmp_path / "out")


def test_main_rejects_an_empty_shots_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(screenshots, "capture", _fake_capture([], calls))

    with pytest.raises(SystemExit) as exit_info:
        screenshots.main(
            [
                "--out",
                str(tmp_path / "assets" / "screenshots"),
                "--index",
                str(tmp_path / "docs" / "README.md"),
                "--shots",
                "",
            ]
        )

    assert exit_info.value.code == 2
    assert "--shots needs at least one shot name" in capsys.readouterr().err
    assert calls == []


def test_main_with_every_shot_name_routes_through_full_publish(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from scripts.screenshot_manifest import SHOTS

    out = tmp_path / "assets" / "screenshots"
    out.mkdir(parents=True)
    (out / "stale-extra.png").write_bytes(b"stale")
    for shot in SHOTS:
        (out / shot.filename).write_bytes(b"old-" + shot.name.encode())
    index = tmp_path / "docs" / "README.md"
    calls: list[Any] = []
    monkeypatch.setattr(screenshots, "capture", _fake_capture([s.name for s in SHOTS], calls))
    all_names = ",".join(shot.name for shot in reversed(SHOTS))

    assert screenshots.main(["--out", str(out), "--index", str(index), "--shots", all_names]) == 0

    assert calls == [tuple(shot.name for shot in SHOTS)]
    assert not (out / "stale-extra.png").exists()
    for shot in SHOTS:
        assert (out / shot.filename).read_bytes() == b"new-" + shot.name.encode(), shot.name


class _WalkLocator:
    """A locator that chains to itself and reports one in-frame box."""

    def __call__(self, *_args: Any, **_kwargs: Any) -> _WalkLocator:
        return self

    def __getattr__(self, name: str) -> Any:
        if name == "bounding_box":
            return lambda: {"x": 10.0, "y": 900.0, "width": 100.0, "height": 50.0}
        return _WalkLocator()


class _WalkExpectation:
    """Every playwright expectation passes without touching the page."""

    def __getattr__(self, _name: str) -> Callable[..., None]:
        def _noop(*_args: Any, **_kwargs: Any) -> None:
            return None

        return _noop


class _WalkClock:
    def pause_at(self, _when: Any) -> None:
        pass

    def resume(self) -> None:
        pass


class _WalkKeyboard:
    def press(self, _key: str) -> None:
        pass


class _WalkMouse:
    def move(self, _x: int, _y: int) -> None:
        pass


class _WalkPage:
    """The page surface the whole capture walk touches, writing fake PNGs."""

    def __init__(self) -> None:
        self.screenshots: list[str] = []
        self.gotos: list[str] = []
        self.mouse = _WalkMouse()
        self.clock = _WalkClock()
        self.keyboard = _WalkKeyboard()

    def goto(self, url: str) -> None:
        self.gotos.append(url)

    def evaluate(self, script: str) -> Any:
        if "new Date" in script:
            return "2026-01-01T12:00:00+00:00"
        return None

    def wait_for_timeout(self, _timeout: float) -> None:
        pass

    def reload(self) -> None:
        pass

    def screenshot(self, *, path: str, animations: str, caret: str) -> None:
        self.screenshots.append(path)
        Path(path).write_bytes(b"png")

    def get_by_test_id(self, _test_id: str) -> _WalkLocator:
        return _WalkLocator()

    def get_by_role(self, *_args: Any, **_kwargs: Any) -> _WalkLocator:
        return _WalkLocator()

    def get_by_text(self, *_args: Any, **_kwargs: Any) -> _WalkLocator:
        return _WalkLocator()

    def get_by_label(self, *_args: Any, **_kwargs: Any) -> _WalkLocator:
        return _WalkLocator()

    def locator(self, _selector: str) -> _WalkLocator:
        return _WalkLocator()


class _FakeVendor:
    """The chat stand-in seam: the walk only ever queues answers on it."""

    def set_answer(self, _answer: str) -> None:
        return None


@pytest.mark.parametrize(
    "shot",
    ["46-dossiers-dark", "47-causality-dark", "48-settings-hub-dark", "49-prompts-dark"],
)
def test_capture_walk_limited_to_a_dark_twin_returns_its_written_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, shot: str
) -> None:
    # The full walk runs against fakes (seeds and theme switches stubbed
    # at their module seams, page/locators generic, _shot and
    # _capture_dark_twin real): limiting the selection to one dark twin
    # returns exactly that twin's written PNG, for every twin call site
    # in the walk, and no other frame is shot.
    page = _WalkPage()
    vendor = _FakeVendor()
    out = tmp_path / "masters"
    out.mkdir()

    def fake_set_theme(_page: Any, _theme: str) -> None:
        return None

    def fake_expect(_locator: Any) -> _WalkExpectation:
        return _WalkExpectation()

    def fake_seed_writing(_api: Any) -> tuple[str, str, str]:
        return ("writing-novel", "arrival", "signal")

    def fake_noop(*_args: Any, **_kwargs: Any) -> None:
        return None

    def fake_seed_canon(*_args: Any) -> str:
        return "canon-novel"

    def fake_seed_causality(_api: Any) -> str:
        return "causality-novel"

    def fake_seed_timeline(_api: Any) -> str:
        return "timeline-novel"

    def fake_seed_storyboard(_api: Any) -> str:
        return "storyboard-novel"

    monkeypatch.setattr(screenshots, "expect", fake_expect)
    monkeypatch.setattr(screenshots, "_set_theme", fake_set_theme)
    monkeypatch.setattr(screenshots, "_seed_writing", fake_seed_writing)
    monkeypatch.setattr(screenshots, "_plant_contradiction", fake_noop)
    monkeypatch.setattr(screenshots, "_run_check", fake_noop)
    monkeypatch.setattr(screenshots, "_seed_canon", fake_seed_canon)
    monkeypatch.setattr(screenshots, "_seed_causality", fake_seed_causality)
    monkeypatch.setattr(screenshots, "_seed_timeline", fake_seed_timeline)
    monkeypatch.setattr(screenshots, "_seed_storyboard", fake_seed_storyboard)
    monkeypatch.setattr(screenshots, "_drop_local_endpoint", fake_noop)

    written = screenshots._capture(  # pyright: ignore[reportPrivateUsage]
        cast("Page", page),
        out,
        cast("Any", vendor),
        cast("Any", object()),
        ("provider-id", "model-id"),
        shots={shot},
    )

    expected = out / f"{shot}.png"
    assert written == [expected]
    assert expected.read_bytes() == b"png"
    assert page.screenshots == [str(expected)]


def _seed_api(suggestions: list[dict[str, str]], accepted: list[str]) -> httpx.Client:
    """The API as the two seeds see it, without a stack: ids in sequence, the
    suggestions listed as given, and every accept recorded."""
    ids = iter(("novel-1", "chapter-1", "chapter-2", "chapter-3"))

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/writing/novels" or (
            path.startswith("/api/writing/novels/") and path.endswith("/chapters")
        ):
            return httpx.Response(200, json={"id": next(ids)})
        if "/extraction/" in path:
            return httpx.Response(200, json={"job_id": "job-1"})
        if path.endswith("/accept"):
            accepted.append(path.split("/")[-2])
            return httpx.Response(200, json={})
        if path.endswith("/suggestions"):
            return httpx.Response(200, json=suggestions)
        return httpx.Response(200, json={})  # a written scene

    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://seed")


def test_the_seeds_refuse_an_extraction_job_that_did_not_end_done(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A canon or a cast that never finished extracting is no seed for a
    screenshot: both seeds stop at the job, naming how it ended."""

    def wait(_client: object, _job_id: str) -> dict[str, str]:
        return {"status": "failed"}  # the job ended, and not well

    monkeypatch.setattr(screenshots, "wait_for_job", wait)
    with (
        _seed_api([], []) as canon_api,
        pytest.raises(RuntimeError, match="the extraction job ended failed"),
    ):
        _seed_canon(canon_api, "Titel", "Prosa.", ["Mira"])
    with (
        _seed_api([], []) as writing_api,
        pytest.raises(RuntimeError, match="the extraction job ended failed"),
    ):
        _seed_writing(writing_api)


def test_the_seeds_accept_the_suggestions_in_their_own_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The accept order is the seed's, whatever order the queue lists: the
    rows' creation timestamps follow it, and the browsing surfaces read those."""

    def wait(_client: object, _job_id: str) -> dict[str, str]:
        return {"status": "done"}

    monkeypatch.setattr(screenshots, "wait_for_job", wait)
    cast_suggestions = [
        {"id": "s-vulcan", "name": "Vulcan"},
        {"id": "s-mira", "name": "Mira"},
        {"id": "s-kavic", "name": "Kavic"},
    ]
    accepted: list[str] = []
    with _seed_api(cast_suggestions[:2], accepted) as canon_api:
        novel_id = _seed_canon(canon_api, "Titel", "Prosa.", ["Mira", "Vulcan"])
    assert novel_id == "novel-1"
    assert accepted == ["s-mira", "s-vulcan"]
    accepted.clear()
    with _seed_api(cast_suggestions, accepted) as writing_api:
        assert _seed_writing(writing_api) == ("novel-1", "chapter-1", "chapter-2")
    assert accepted == ["s-mira", "s-kavic", "s-vulcan"]
