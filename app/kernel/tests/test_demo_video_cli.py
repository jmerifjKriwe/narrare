"""Boundary contracts for capture-package loading and Remotion rendering."""

import stat
import subprocess
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from sqlalchemy import text

from app.kernel.db import testsupport
from app.kernel.db.testsupport import DestructiveTestDatabaseRefused
from scripts import demo_video_cli
from scripts.demo_video.overlay import OVERLAY_SCRIPT
from scripts.demo_video.shutdown import DEFAULT_SHUTDOWN_TIMEOUT
from scripts.demo_video_cli import (
    DemoVideoError,
    browser_locale,
    init_script,
    load_capture,
    render_argv,
    validate_demo,
)
from scripts.demo_video_manifest import (
    Chapter,
    Clip,
    PaintMarker,
    Recipe,
    build_video_props,
    write_video_props,
)


def test_browser_locale_uses_real_regions_for_every_supported_language() -> None:
    assert browser_locale("de") == "de-DE"
    assert browser_locale("en") == "en-US"
    assert browser_locale("fr") == "fr-FR"


def test_transcript_time_uses_each_ui_locales_clock_style() -> None:
    assert demo_video_cli.transcript_time("de") == "12:00"
    assert demo_video_cli.transcript_time("en") == "12:00 PM"
    assert demo_video_cli.transcript_time("fr") == "12:00"


def test_init_script_installs_clock_pointer_and_key_cap() -> None:
    script = init_script("en")

    assert "Intl.DateTimeFormat" in script
    assert "12:00 PM" in script
    assert "toLocaleTimeString" not in script
    assert script.endswith(OVERLAY_SCRIPT)


def test_overlay_never_takes_pointer_events() -> None:
    assert OVERLAY_SCRIPT.count("pointer-events:none") == 2
    assert "nrr-demo-pointer" in OVERLAY_SCRIPT and "nrr-demo-keycap" in OVERLAY_SCRIPT


def test_overlay_uses_the_neutral_pointer_and_key_cap() -> None:
    # The owner's NEUTRAL look is fixed: a thin ink arrow with a light outline and a
    # small ink-on-paper key cap. These literals are the decision, not a suggestion.
    assert 'width="24"' in OVERLAY_SCRIPT and 'height="24"' in OVERLAY_SCRIPT
    assert "#1E1B16" in OVERLAY_SCRIPT
    assert 'stroke="#F6F3ED"' in OVERLAY_SCRIPT and 'stroke-width="1.5"' in OVERLAY_SCRIPT
    assert "bottom:32px" in OVERLAY_SCRIPT
    assert "rgba(246,243,237,0.96)" in OVERLAY_SCRIPT
    assert "font:22px" in OVERLAY_SCRIPT
    assert "border:1px solid rgba(30,27,22,0.35)" in OVERLAY_SCRIPT
    assert "border-radius:6px" in OVERLAY_SCRIPT and "padding:6px 10px" in OVERLAY_SCRIPT
    assert '"Esc"' in OVERLAY_SCRIPT
    # The cap's exact 900 ms timer, not any string containing "900".
    assert "}, 900);" in OVERLAY_SCRIPT


def test_pointer_translates_instantly_and_the_inner_svg_pulses() -> None:
    # The tip must sit at the real pointer position: the outer translate is instant, and
    # only the inner SVG moves, down for 160 ms and back over 80 ms.
    assert "transition:none" in OVERLAY_SCRIPT
    assert "transition:transform 160ms" not in OVERLAY_SCRIPT
    assert 'pointerSvg.style.transform = "scale(0.88)"' in OVERLAY_SCRIPT
    assert 'pointerSvg.style.transition = "transform 80ms ease-out"' in OVERLAY_SCRIPT
    # The hold is the timer's exact 160 ms argument, not any string containing "160".
    assert "}, 160);" in OVERLAY_SCRIPT
    assert "pointer.style.transform = `translate(${x}px, ${y}px)`;" in OVERLAY_SCRIPT


def test_overlay_names_shift_and_standalone_control() -> None:
    assert "event.shiftKey" in OVERLAY_SCRIPT
    assert 'modifiers.push("Shift")' in OVERLAY_SCRIPT
    assert '"Control"' in OVERLAY_SCRIPT and '"Ctrl"' in OVERLAY_SCRIPT
    assert 'modifiers.join("+")' in OVERLAY_SCRIPT


def test_browser_context_rasterises_the_css_viewport_at_native_output_resolution() -> None:
    raw = Path("raw")

    options = demo_video_cli.context_options("en", raw)

    viewport = options["viewport"]
    scale = options["device_scale_factor"]
    assert options["locale"] == "en-US"
    assert viewport == {"width": 1280, "height": 720}
    assert scale == 1.5
    # The recorded frame must be the viewport's own pixels times the scale:
    # no upscaled 1280x720 raster may masquerade as native 1920x1080.
    assert options["record_video_size"] == {
        "width": int(viewport["width"] * scale),
        "height": int(viewport["height"] * scale),
    }
    assert options["record_video_size"] == {"width": 1920, "height": 1080}
    assert options["record_video_dir"] == raw


def _capture_recipe(setup: bool, packages: tuple[str, ...]) -> Recipe:
    return Recipe(
        id="demo",
        title="Demo",
        demo="dead-signal",
        locale="en",
        packages=packages,
        output=Path("demo.mp4"),
        setup=setup,
    )


def _capture_fakes(
    monkeypatch: pytest.MonkeyPatch,
    novels: list[dict[str, str]],
    *,
    marker: PaintMarker | None = None,
) -> tuple[SimpleNamespace, list[str]]:
    package_ids: list[str] = []
    seed_calls: list[tuple[str, dict[str, object]]] = []
    settings_calls: list[tuple[str, dict[str, object]]] = []
    launch_args: list[list[str]] = []
    contexts: list[dict[str, object]] = []
    shutdown_order: list[str] = []
    watchdog_trace: list[tuple[str, str]] = []
    watchdog_timeouts: list[float] = []
    watchdog_cleanups: list[object] = []

    class Response:
        def __init__(self, payload: object) -> None:
            self.payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> object:
            return self.payload

    class API:
        def __enter__(self) -> API:
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

        def post(self, path: str, *, json: dict[str, object]) -> Response:
            seed_calls.append((path, json))
            return Response({"novel_id": "seeded"})

        def patch(self, path: str, *, json: dict[str, object]) -> Response:
            settings_calls.append((path, json))
            return Response({})

        def get(self, path: str) -> Response:
            assert path == "/api/writing/novels"
            return Response(novels)

    class Video:
        def save_as(self, destination: Path) -> None:
            shutdown_order.append("video")
            watchdog_trace.append(("call", "video"))
            destination.write_bytes(b"webm")

    class Page:
        url = "http://127.0.0.1:3100/novels/seeded/knowledge/graph"

        def __init__(self) -> None:
            self.video = Video()

        def add_init_script(self, _script: str) -> None:
            return None

        def close(self) -> None:
            shutdown_order.append("page")
            watchdog_trace.append(("call", "page"))

    class Context:
        def new_page(self) -> Page:
            return Page()

        def close(self) -> None:
            shutdown_order.append("context")
            watchdog_trace.append(("call", "context"))

    class Browser:
        def new_context(self, **options: object) -> Context:
            contexts.append(options)
            return Context()

        def is_connected(self) -> bool:
            return True

        def close(self) -> None:
            shutdown_order.append("browser")
            watchdog_trace.append(("call", "browser"))

    browser = Browser()
    api = API()

    @contextmanager
    def fake_isolated_database():
        yield "run-database"

    @contextmanager
    def fake_run_stack(**_kwargs: object):
        yield None

    def fake_launch(**kwargs: object) -> Browser:
        args = kwargs.get("args")
        assert isinstance(args, list)
        launch_args.append(cast("list[str]", args))
        return browser

    class FakePlaywright:
        """The sync API's shape: start() yields the driver, stop() ends it."""

        chromium = SimpleNamespace(launch=fake_launch)

        def start(self) -> FakePlaywright:
            watchdog_trace.append(("call", "playwright.start"))
            return self

        def stop(self) -> None:
            shutdown_order.append("playwright")
            watchdog_trace.append(("call", "playwright"))

    @contextmanager
    def fake_watchdog(
        stage: str,
        *,
        timeout: float = DEFAULT_SHUTDOWN_TIMEOUT,
        cleanup: object = None,
    ):
        watchdog_timeouts.append(timeout)
        watchdog_cleanups.append(cleanup)
        watchdog_trace.append(("enter", stage))
        try:
            yield
        finally:
            watchdog_trace.append(("exit", stage))

    def load_capture(name: str):
        def package(
            _page: object,
            _api: object,
            novel_id: str,
            _locale: str,
        ) -> Clip:
            package_ids.append(novel_id)
            return Clip(
                id=name,
                src=f"captures/{name}.webm",
                duration=1.0,
                chapters=(Chapter(name, name, "C", 0.0, 1.0, None),),
                paint_markers=(marker,) if marker is not None else (),
            )

        return package

    def fake_client(**_kwargs: object) -> API:
        return api

    monkeypatch.setattr(demo_video_cli, "ATTACH", False)
    monkeypatch.setattr(demo_video_cli, "isolated_database", fake_isolated_database)
    monkeypatch.setattr(demo_video_cli, "run_stack", fake_run_stack)
    monkeypatch.setattr(demo_video_cli.httpx, "Client", fake_client)
    monkeypatch.setattr(demo_video_cli, "sync_playwright", lambda: FakePlaywright())
    monkeypatch.setattr(demo_video_cli, "shutdown_watchdog", fake_watchdog)
    monkeypatch.setattr(demo_video_cli, "load_capture", load_capture)
    return SimpleNamespace(
        seed_calls=seed_calls,
        settings_calls=settings_calls,
        launch_args=launch_args,
        contexts=contexts,
        shutdown_order=shutdown_order,
        watchdog_trace=watchdog_trace,
        watchdog_timeouts=watchdog_timeouts,
        watchdog_cleanups=watchdog_cleanups,
    ), package_ids


def test_setup_capture_skips_seed_and_refreshes_the_created_novel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls, package_ids = _capture_fakes(monkeypatch, [{"id": "created"}])

    clips = demo_video_cli.capture(_capture_recipe(True, ("first_start", "later")), tmp_path)

    assert calls.seed_calls == []
    assert calls.settings_calls == []
    assert package_ids == ["", "created"]
    assert tuple(clip.id for clip in clips) == ("first_start", "later")


def test_setup_capture_fails_when_no_novel_was_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _calls, package_ids = _capture_fakes(monkeypatch, [])

    with pytest.raises(DemoVideoError, match="did not create a novel"):
        demo_video_cli.capture(_capture_recipe(True, ("first_start",)), tmp_path)

    assert package_ids == [""]


def test_an_empty_recipe_is_refused_before_playwright_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls, _package_ids = _capture_fakes(monkeypatch, [{"id": "seeded"}])

    with pytest.raises(DemoVideoError, match="has no packages to capture"):
        demo_video_cli.capture(_capture_recipe(False, ()), tmp_path)

    assert calls.shutdown_order == []


def test_default_capture_still_seeds_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls, package_ids = _capture_fakes(monkeypatch, [{"id": "seeded"}])

    demo_video_cli.capture(_capture_recipe(False, ("entity_interview", "later")), tmp_path)

    assert calls.seed_calls == [
        (
            "/api/setup",
            {"novel_title": "Dead Signal", "demo": "dead-signal", "ai_disabled": True},
        )
    ]
    assert calls.settings_calls == [
        ("/api/settings", {"locale": "en", "ai_disabled": False}),
        ("/api/settings/theme", {"theme": "light"}),
    ]
    assert package_ids == ["seeded", "seeded"]


def test_every_shutdown_call_runs_inside_its_own_stage_watchdog(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls, _package_ids = _capture_fakes(monkeypatch, [{"id": "seeded"}])

    demo_video_cli.capture(_capture_recipe(False, ("entity_interview",)), tmp_path)

    # Every watchdog-wrapped call is proven inside its stage: each call token sits
    # strictly between its stage's enter and exit, and nothing else does. Startup is
    # bounded with the same stages.
    assert calls.watchdog_trace == [
        ("enter", "playwright.start"),
        ("call", "playwright.start"),
        ("exit", "playwright.start"),
        ("enter", "page.close entity_interview"),
        ("call", "page"),
        ("exit", "page.close entity_interview"),
        ("enter", "context.close entity_interview"),
        ("call", "context"),
        ("exit", "context.close entity_interview"),
        ("enter", "video.save_as entity_interview"),
        ("call", "video"),
        ("exit", "video.save_as entity_interview"),
        ("enter", "browser.close"),
        ("call", "browser"),
        ("exit", "browser.close"),
        ("enter", "playwright.stop"),
        ("call", "playwright"),
        ("exit", "playwright.stop"),
    ]
    assert calls.shutdown_order == ["page", "context", "video", "browser", "playwright"]
    # Every stage runs on the one fail-fast bound, never a widening one.
    assert calls.watchdog_timeouts == [DEFAULT_SHUTDOWN_TIMEOUT] * 6

    err = capsys.readouterr().err
    for stage in (
        "stage=page.close",
        "stage=context.close",
        "stage=video.save_as",
        "stage=video.saved",
        "stage=browser.close",
        "stage=playwright.stop",
    ):
        assert stage in err
    assert "url=http://127.0.0.1:3100/novels/seeded/knowledge/graph" in err
    # The raw recording directory and the saved destination are logged as separate
    # fields on every stage line, so a stall names both paths.
    assert f"raw={tmp_path / 'raw' / 'entity_interview'}" in err
    assert f"destination={tmp_path / 'public' / 'captures' / 'entity_interview.webm'}" in err
    assert "browser_connected=True" in err
    lowered = err.lower()
    for secret in ("token", "secret", "password", "authorization"):
        assert secret not in lowered


def test_every_shutdown_watchdog_shares_the_same_run_scoped_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls, _package_ids = _capture_fakes(monkeypatch, [{"id": "seeded"}])

    demo_video_cli.capture(_capture_recipe(False, ("entity_interview",)), tmp_path)

    assert len(calls.watchdog_cleanups) == 6
    cleanup = calls.watchdog_cleanups[0]
    assert callable(cleanup)
    assert all(candidate is cleanup for candidate in calls.watchdog_cleanups)


def test_capture_pairs_the_context_scale_with_the_window_scale_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls, _package_ids = _capture_fakes(monkeypatch, [{"id": "seeded"}])

    demo_video_cli.capture(_capture_recipe(False, ("entity_interview",)), tmp_path)

    # The screencast's source size follows the window scale; the page's pixels
    # follow the context scale. Only both together record 1920x1080 natively;
    # the context alone leaves a grey-padded 1280x720 raster in the frame.
    assert "--force-device-scale-factor=1.5" in calls.launch_args[0]
    assert calls.contexts[0]["device_scale_factor"] == 1.5
    assert calls.contexts[0]["record_video_size"] == {"width": 1920, "height": 1080}


def test_isolated_database_mints_and_drops_one_run(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, ...]] = []

    def mint(prefix: str) -> str:
        events.append(("mint", prefix))
        return "run-database"

    def stop() -> None:
        events.append(("stop",))

    def drop(name: str) -> None:
        events.append(("drop", name))

    monkeypatch.setattr(demo_video_cli, "test_database", mint)
    monkeypatch.setattr(demo_video_cli, "stop_shared_web", stop)
    monkeypatch.setattr(demo_video_cli, "drop_database", drop)

    with demo_video_cli.isolated_database() as database:
        assert database == "run-database"

    assert events == [
        ("mint", "narrare_v2_demo_video"),
        ("stop",),
        ("drop", "run-database"),
    ]


def test_isolated_database_drops_after_a_failed_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dropped: list[str] = []

    def mint(prefix: str) -> str:
        return "run-database"

    def stop() -> None:
        pass

    def drop(name: str) -> None:
        dropped.append(name)

    monkeypatch.setattr(demo_video_cli, "test_database", mint)
    monkeypatch.setattr(demo_video_cli, "stop_shared_web", stop)
    monkeypatch.setattr(demo_video_cli, "drop_database", drop)

    with pytest.raises(RuntimeError, match="capture failed"), demo_video_cli.isolated_database():
        raise RuntimeError("capture failed")

    assert dropped == ["run-database"]


def test_isolated_database_does_not_mask_primary_error_for_unregistered_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mint(_prefix: str) -> str:
        return "never_registered_0000000000000000"

    monkeypatch.setattr(demo_video_cli, "test_database", mint)
    monkeypatch.setattr(demo_video_cli, "stop_shared_web", lambda: None)
    primary = RuntimeError("capture failed before ownership")

    with (
        pytest.raises(RuntimeError, match="capture failed before ownership") as error,
        demo_video_cli.isolated_database(),
    ):
        raise primary

    assert error.value is primary


def test_isolated_database_preserves_primary_error_and_reports_active_cleanup_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def mint(_prefix: str) -> str:
        return "active-run-database"

    def active(_name: str) -> bool:
        return True

    monkeypatch.setattr(demo_video_cli, "test_database", mint)
    monkeypatch.setattr(demo_video_cli, "stop_shared_web", lambda: None)
    monkeypatch.setattr(demo_video_cli, "is_run_database", active, raising=False)

    def fail_drop(_name: str) -> None:
        raise DestructiveTestDatabaseRefused("marker changed on active database")

    monkeypatch.setattr(demo_video_cli, "drop_database", fail_drop)
    primary = RuntimeError("capture failed after ownership")

    with (
        pytest.raises(RuntimeError, match="capture failed after ownership") as error,
        demo_video_cli.isolated_database(),
    ):
        raise primary

    assert error.value is primary
    notes = getattr(error.value, "__notes__", [])
    assert any("cleanup failed" in note and "marker changed" in note for note in notes), notes
    assert "marker changed on active database" in capsys.readouterr().err


def test_isolated_database_surfaces_active_cleanup_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mint(_prefix: str) -> str:
        return "active-run-database"

    def active(_name: str) -> bool:
        return True

    monkeypatch.setattr(demo_video_cli, "test_database", mint)
    monkeypatch.setattr(demo_video_cli, "stop_shared_web", lambda: None)
    monkeypatch.setattr(demo_video_cli, "is_run_database", active, raising=False)

    def fail_drop(_name: str) -> None:
        raise DestructiveTestDatabaseRefused("active cleanup was refused")

    monkeypatch.setattr(demo_video_cli, "drop_database", fail_drop)

    with (
        pytest.raises(DestructiveTestDatabaseRefused, match="active cleanup was refused"),
        demo_video_cli.isolated_database(),
    ):
        pass


async def test_isolated_database_preserves_primary_error_after_failed_ensure() -> None:
    database = testsupport.test_database(demo_video_cli.DATABASE_PREFIX)
    async with testsupport.admin_name_lock(database) as connection:
        await connection.execute(text(f'CREATE DATABASE "{database}"'))
        oid = await connection.scalar(
            text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": database}
        )
        assert oid is not None
        observed_oid = int(oid)
    try:
        with (
            pytest.raises(
                DestructiveTestDatabaseRefused, match="refused existing database"
            ) as error,
            demo_video_cli.isolated_database() as name,
        ):
            assert name == database
            testsupport.ensure_database(database)
        assert "not minted" not in str(error.value)
    finally:
        async with testsupport.admin_name_lock(database) as connection:
            current = await connection.scalar(
                text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": database}
            )
            if current is not None and int(current) == observed_oid:
                await connection.execute(text(f'DROP DATABASE IF EXISTS "{database}"'))


def test_capture_cleanup_stops_only_the_owned_stack_and_database_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[str, str]] = []
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "raw").write_bytes(b"raw")

    class OwnedStack:
        def stop_api(self) -> None:
            events.append(("stop-api", "owned"))

    def stop_web() -> None:
        events.append(("stop-web", "owned"))

    def drop(database: str) -> None:
        events.append(("drop", database))

    monkeypatch.setattr(demo_video_cli, "stop_shared_web", stop_web)
    monkeypatch.setattr(demo_video_cli, "drop_database", drop)
    cleanup = demo_video_cli._capture_cleanup(  # pyright: ignore[reportPrivateUsage]  the scoped cleanup is the unit under test
        "run-database", cast("demo_video_cli.Stack", OwnedStack()), staging
    )

    cleanup()
    cleanup()

    assert events == [
        ("stop-api", "owned"),
        ("stop-web", "owned"),
        ("drop", "run-database"),
    ]
    assert not staging.exists()


def _render_fixture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, object],
    *,
    render_error: Exception | None = None,
) -> tuple[Path, Path, list[object]]:
    output = tmp_path / "demo.mp4"
    output.write_bytes(b"previous render")
    recipe_path = tmp_path / "recipe.json"
    recipe_path.write_text(
        """{
          "id": "demo",
          "title": "Demo",
          "demo": "dead-signal",
          "locale": "en",
          "packages": ["entity_interview"],
          "output": "demo.mp4"
        }""",
        encoding="utf-8",
    )
    clip = Clip(
        id="entity_interview",
        src="captures/entity_interview.webm",
        duration=1.0,
        chapters=(
            Chapter(
                id="graph",
                title="G",
                caption="C",
                start=0.0,
                end=1.0,
                focus=None,
            ),
        ),
    )
    events: list[object] = []

    def fake_capture(recipe: Recipe, staging: Path) -> tuple[Clip, ...]:
        return (clip,)

    def fake_which(name: str) -> str:
        return "/usr/bin/pnpm" if name == "pnpm" else "/usr/bin/ffmpeg"

    def fake_run(command: list[str], **kwargs: object) -> None:
        events.append("render")
        if render_error is not None:
            raise render_error

    def fake_probe(pnpm: Path, root: Path, video: Path) -> dict[str, object]:
        events.append("probe")
        return payload

    def fake_replace(source: Path, destination: Path) -> None:
        events.append(Path(destination).name)

    def fake_write_sheets(
        ffmpeg: Path,
        rendered: Path,
        props: object,
        sheets: Path,
    ) -> list[Path]:
        assert ffmpeg == Path("/usr/bin/ffmpeg")
        events.append("sheets")
        return []

    monkeypatch.setattr(demo_video_cli, "capture", fake_capture)
    monkeypatch.setattr(demo_video_cli.shutil, "which", fake_which)
    monkeypatch.setattr(demo_video_cli.subprocess, "run", fake_run)
    monkeypatch.setattr(demo_video_cli, "probe_video", fake_probe)
    monkeypatch.setattr(demo_video_cli.os, "replace", fake_replace)
    monkeypatch.setattr(demo_video_cli, "write_sheets", fake_write_sheets)
    return output, recipe_path, events


def test_produce_validates_the_render_before_replacing_the_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, recipe_path, events = _render_fixture(
        tmp_path,
        monkeypatch,
        {
            "streams": [
                {"width": 1920, "height": 1080, "avg_frame_rate": "30/1", "nb_frames": "270"}
            ],
            "format": {"duration": "9.0"},
        },
    )

    assert demo_video_cli.produce(recipe_path, output) == output
    assert events[:3] == ["render", "probe", "sheets"]
    assert events[3:] == ["demo.mp4", "demo.suggestions.json"]


def test_produce_prints_the_review_sheets_and_timing_table(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output, recipe_path, _events = _render_fixture(tmp_path, monkeypatch, _probe_payload())

    demo_video_cli.produce(recipe_path, output)

    captured = capsys.readouterr()
    assert "review sheets:" in captured.out
    assert "characters_per_s" in captured.out
    assert "graph" in captured.out


def test_produce_uses_a_private_sheets_root_instead_of_the_predictable_parent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output, recipe_path, _events = _render_fixture(tmp_path, monkeypatch, _probe_payload())
    temp_root = tmp_path / "temp"
    temp_root.mkdir()
    sentinel = tmp_path / "sentinel"
    (sentinel / "demo").mkdir(parents=True)
    marker = sentinel / "demo" / "keep.txt"
    marker.write_bytes(b"keep")
    (temp_root / "narrare-demo-video").symlink_to(sentinel, target_is_directory=True)
    sheets: list[Path] = []

    def record_sheets(
        ffmpeg: Path,
        rendered: Path,
        props: object,
        destination: Path,
    ) -> list[Path]:
        sheets.append(destination)
        return []

    monkeypatch.setattr(demo_video_cli.tempfile, "gettempdir", lambda: str(temp_root))
    monkeypatch.setattr(demo_video_cli, "write_sheets", record_sheets)

    demo_video_cli.produce(recipe_path, output)

    assert marker.read_bytes() == b"keep"
    assert len(sheets) == 1
    destination = sheets[0]
    assert destination.name == "demo"
    assert destination.parent.parent == temp_root
    assert destination.parent.name.startswith("narrare-demo-video-")
    assert stat.S_IMODE(destination.parent.stat().st_mode) == 0o700
    assert destination.parent.stat().st_uid == demo_video_cli.os.geteuid()
    assert f"review sheets: {destination}" in capsys.readouterr().out


def test_produce_removes_stale_sheets_roots_but_never_symlinks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output, recipe_path, _events = _render_fixture(tmp_path, monkeypatch, _probe_payload())
    temp_root = tmp_path / "temp"
    temp_root.mkdir()
    stale = temp_root / "narrare-demo-video-old123"
    (stale / "demo").mkdir(parents=True)
    (stale / "demo" / "keep.txt").write_text("stale", encoding="utf-8")
    other = temp_root / "narrare-demo-video-other1"
    (other / "entity-interview").mkdir(parents=True)
    (other / "entity-interview" / "keep.txt").write_text("other", encoding="utf-8")
    sentinel = tmp_path / "sentinel"
    sentinel.mkdir()
    marker = sentinel / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    link = temp_root / "narrare-demo-video-link"
    link.symlink_to(sentinel, target_is_directory=True)

    def record_sheets(
        ffmpeg: Path,
        rendered: Path,
        props: object,
        destination: Path,
    ) -> list[Path]:
        return []

    monkeypatch.setattr(demo_video_cli.tempfile, "gettempdir", lambda: str(temp_root))
    monkeypatch.setattr(demo_video_cli, "write_sheets", record_sheets)

    demo_video_cli.produce(recipe_path, output)

    assert not stale.exists()
    assert (other / "entity-interview" / "keep.txt").read_text(encoding="utf-8") == "other"
    assert marker.read_text(encoding="utf-8") == "keep"
    assert link.is_symlink()


def test_produce_keeps_sheets_roots_owned_by_another_user(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output, recipe_path, _events = _render_fixture(tmp_path, monkeypatch, _probe_payload())
    temp_root = tmp_path / "temp"
    temp_root.mkdir()
    stale = temp_root / "narrare-demo-video-foreign1"
    (stale / "demo").mkdir(parents=True)
    (stale / "demo" / "keep.txt").write_text("foreign", encoding="utf-8")

    def record_sheets(
        ffmpeg: Path,
        rendered: Path,
        props: object,
        destination: Path,
    ) -> list[Path]:
        return []

    def wrong_uid() -> int:
        return 999999

    monkeypatch.setattr(demo_video_cli.tempfile, "gettempdir", lambda: str(temp_root))
    monkeypatch.setattr(demo_video_cli.os, "geteuid", wrong_uid)
    monkeypatch.setattr(demo_video_cli, "write_sheets", record_sheets)

    demo_video_cli.produce(recipe_path, output)

    assert (stale / "demo" / "keep.txt").read_text(encoding="utf-8") == "foreign"


def test_failed_sheets_do_not_stop_publication(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output, recipe_path, events = _render_fixture(tmp_path, monkeypatch, _probe_payload())

    def fail_sheets(
        ffmpeg: Path,
        rendered: Path,
        props: object,
        sheets: Path,
    ) -> list[Path]:
        raise OSError("ffmpeg failed")

    monkeypatch.setattr(demo_video_cli, "write_sheets", fail_sheets)

    assert demo_video_cli.produce(recipe_path, output) == output

    # The film is still published; the run says which MP4 to watch by hand.
    assert events == ["render", "probe", "demo.mp4", "demo.suggestions.json"]
    captured = capsys.readouterr()
    assert "review sheets skipped" in captured.err
    assert f"watch {output}" in captured.err


def test_missing_system_ffmpeg_skips_sheets_and_still_publishes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output, recipe_path, events = _render_fixture(tmp_path, monkeypatch, _probe_payload())

    def which(name: str) -> str | None:
        return "/usr/bin/pnpm" if name == "pnpm" else None

    monkeypatch.setattr(demo_video_cli.shutil, "which", which)

    assert demo_video_cli.produce(recipe_path, output) == output

    assert events == ["render", "probe", "demo.mp4", "demo.suggestions.json"]
    captured = capsys.readouterr()
    assert (
        "review sheets skipped: system ffmpeg not found; "
        "install ffmpeg to produce sheets" in captured.err
    )
    assert "review sheets:" not in captured.out


def test_produce_leaves_the_previous_output_when_render_metadata_is_wrong(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, recipe_path, events = _render_fixture(
        tmp_path,
        monkeypatch,
        {
            "streams": [
                {"width": 1280, "height": 720, "avg_frame_rate": "30/1", "nb_frames": "270"}
            ],
            "format": {"duration": "9.0"},
        },
    )

    with pytest.raises(DemoVideoError, match="1920x1080"):
        demo_video_cli.produce(recipe_path, output)

    assert output.read_bytes() == b"previous render"
    assert events == ["render", "probe"]


def _probe_payload(
    *,
    frame_rate: str = "30/1",
    frames: str = "270",
    duration: str = "9.0",
) -> dict[str, object]:
    return {
        "streams": [
            {
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": frame_rate,
                "nb_frames": frames,
            }
        ],
        "format": {"duration": duration},
    }


def test_produce_leaves_the_previous_output_when_the_render_frame_rate_is_wrong(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, recipe_path, events = _render_fixture(
        tmp_path, monkeypatch, _probe_payload(frame_rate="24/1")
    )

    with pytest.raises(DemoVideoError, match="24 fps"):
        demo_video_cli.produce(recipe_path, output)

    assert output.read_bytes() == b"previous render"
    assert events == ["render", "probe"]


def test_produce_leaves_the_previous_output_when_the_render_frame_count_is_wrong(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, recipe_path, events = _render_fixture(
        tmp_path, monkeypatch, _probe_payload(frames="200")
    )

    with pytest.raises(DemoVideoError, match="200 frames"):
        demo_video_cli.produce(recipe_path, output)

    assert output.read_bytes() == b"previous render"
    assert events == ["render", "probe"]


def test_produce_leaves_the_previous_output_when_the_render_duration_is_wrong(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, recipe_path, events = _render_fixture(
        tmp_path, monkeypatch, _probe_payload(duration="7.0")
    )

    with pytest.raises(DemoVideoError, match="7s"):
        demo_video_cli.produce(recipe_path, output)

    assert output.read_bytes() == b"previous render"
    assert events == ["render", "probe"]


def test_produce_leaves_the_previous_output_when_the_render_process_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, recipe_path, events = _render_fixture(
        tmp_path,
        monkeypatch,
        _probe_payload(),
        render_error=subprocess.CalledProcessError(1, ["remotion"]),
    )

    with pytest.raises(subprocess.CalledProcessError):
        demo_video_cli.produce(recipe_path, output)

    assert output.read_bytes() == b"previous render"
    assert events == ["render"]
    assert list(tmp_path.glob(".demo-video-*")) == []


def test_validate_demo_rejects_an_unknown_slug_before_capture() -> None:
    with pytest.raises(DemoVideoError, match="unknown demo"):
        validate_demo("not-a-demo")


def test_load_capture_does_not_hide_a_package_import_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_import(name: str) -> None:
        raise ModuleNotFoundError("missing dependency", name="missing_dependency")

    monkeypatch.setattr(demo_video_cli.importlib, "import_module", fail_import)

    with pytest.raises(DemoVideoError, match="cannot import capture package"):
        load_capture("entity_interview")


def test_capture_refuses_an_attached_stack(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(demo_video_cli, "ATTACH", True)

    with pytest.raises(DemoVideoError, match="fresh isolated"):
        demo_video_cli.ensure_isolated_stack()


def test_load_capture_resolves_a_reusable_package_module() -> None:
    capture = load_capture("entity_interview")

    assert capture.__module__ == "scripts.demo_video.packages.entity_interview"
    assert callable(capture)


def test_load_capture_rejects_an_unknown_package_with_a_named_error() -> None:
    with pytest.raises(DemoVideoError, match="unknown capture package"):
        load_capture("missing_package")


def test_failed_capture_leaves_the_previous_mp4_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "demo.mp4"
    output.write_bytes(b"previous render")
    recipe_path = tmp_path / "recipe.json"
    recipe_path.write_text(
        """{
          "id": "demo",
          "title": "Demo",
          "demo": "dead-signal",
          "locale": "de",
          "packages": ["entity_interview"],
          "output": "demo.mp4"
        }""",
        encoding="utf-8",
    )

    def fail_capture(recipe: object, staging: Path) -> tuple[object, ...]:
        raise DemoVideoError("capture failed")

    monkeypatch.setattr(demo_video_cli, "capture", fail_capture)

    with pytest.raises(DemoVideoError, match="capture failed"):
        demo_video_cli.produce(recipe_path, output)

    assert output.read_bytes() == b"previous render"
    assert list(tmp_path.glob(".demo-video-*")) == []


def test_main_formats_a_failed_render_without_a_traceback(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_render(*args: object, **kwargs: object) -> None:
        raise subprocess.CalledProcessError(1, ["remotion"])

    monkeypatch.setattr(demo_video_cli, "produce", fail_render)

    with pytest.raises(SystemExit) as raised:
        demo_video_cli.main([])

    assert raised.value.code == 1
    assert "demo video:" in capsys.readouterr().err


def test_main_formats_an_http_failure_without_a_traceback(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    request = httpx.Request("POST", "http://narrare.test/api/setup")
    failure = httpx.HTTPStatusError(
        "500 Internal Server Error",
        request=request,
        response=httpx.Response(500, request=request),
    )

    def fail_produce(*args: object, **kwargs: object) -> None:
        raise failure

    monkeypatch.setattr(demo_video_cli, "produce", fail_produce)

    with pytest.raises(SystemExit) as raised:
        demo_video_cli.main([])

    captured = capsys.readouterr()
    assert raised.value.code == 1
    assert captured.err.startswith("demo video: 500 Internal Server Error")
    assert "Traceback" not in captured.err


def test_main_formats_a_playwright_timeout_without_a_traceback(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_produce(*args: object, **kwargs: object) -> None:
        raise PlaywrightTimeoutError("Timeout 30000ms exceeded.")

    monkeypatch.setattr(demo_video_cli, "produce", fail_produce)

    with pytest.raises(SystemExit) as raised:
        demo_video_cli.main([])

    captured = capsys.readouterr()
    assert raised.value.code == 1
    assert "demo video:" in captured.err
    assert "Timeout 30000ms exceeded." in captured.err
    assert "Traceback" not in captured.err


def test_render_argv_passes_props_public_dir_and_h264_output() -> None:
    argv = render_argv(
        pnpm=Path("/usr/bin/pnpm"),
        root=Path("/repo"),
        composition="DemoVideo",
        output=Path("/repo/assets/video/demo.mp4"),
        props=Path("/repo/.demo-video/props.json"),
        public_dir=Path("/repo/.demo-video/public"),
    )

    assert argv == [
        "/usr/bin/pnpm",
        "--dir",
        "/repo/video",
        "exec",
        "remotion",
        "render",
        "DemoVideo",
        "/repo/assets/video/demo.mp4",
        "--props=/repo/.demo-video/props.json",
        "--public-dir=/repo/.demo-video/public",
        "--codec=h264",
        "--overwrite",
    ]


def test_capture_aligns_a_marked_clip_against_the_saved_webm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = PaintMarker("first_start", b"screenshot", (0, 0, 10, 10))
    calls: list[tuple[Clip, Path, Path]] = []

    def fake_align(clip: Clip, webm: Path, ffmpeg: Path) -> Clip:
        calls.append((clip, webm, ffmpeg))
        return replace(clip, paint_markers=())

    def which_ffmpeg(name: str) -> str:
        assert name == "ffmpeg"
        return "/usr/bin/ffmpeg"

    monkeypatch.setattr(demo_video_cli, "align_marked_clip", fake_align)
    monkeypatch.setattr(demo_video_cli.shutil, "which", which_ffmpeg)
    _capture_fakes(monkeypatch, [], marker=marker)
    recipe = _capture_recipe(False, ("first_start",))

    clips = demo_video_cli.capture(recipe, tmp_path)

    assert len(calls) == 1
    marked, webm, ffmpeg = calls[0]
    assert marked.paint_markers == (marker,)
    assert webm == tmp_path / "public" / "captures" / "first_start.webm"
    assert ffmpeg == Path("/usr/bin/ffmpeg")
    assert clips[0].paint_markers == ()
    props = build_video_props(recipe, clips)
    props_path = tmp_path / "props.json"
    write_video_props(props_path, props)
    serialized = props_path.read_text()
    assert "paint" not in serialized.lower()
    assert "marker" not in serialized.lower()


def test_capture_with_a_marker_fails_loudly_without_system_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = PaintMarker("first_start", b"screenshot", (0, 0, 10, 10))

    def which_nothing(name: str) -> str | None:
        return None

    _capture_fakes(monkeypatch, [], marker=marker)
    monkeypatch.setattr(demo_video_cli.shutil, "which", which_nothing)

    with pytest.raises(DemoVideoError, match="system ffmpeg"):
        demo_video_cli.capture(_capture_recipe(False, ("first_start",)), tmp_path)


def test_capture_without_a_marker_never_calls_alignment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_align(*_args: object, **_kwargs: object) -> Clip:
        pytest.fail("alignment must not run for an unmarked clip")

    def fail_which(name: str) -> str:
        pytest.fail(f"capture resolved {name!r} for an unmarked clip")
        raise AssertionError

    monkeypatch.setattr(demo_video_cli, "align_marked_clip", fail_align)
    monkeypatch.setattr(demo_video_cli.shutil, "which", fail_which)
    _capture_fakes(monkeypatch, [])

    clips = demo_video_cli.capture(_capture_recipe(False, ("first_start",)), tmp_path)

    assert clips[0].paint_markers == ()


def test_key_cap_is_promoted_to_its_own_composited_layer() -> None:
    # The capture launches Chromium with --disable-gpu. In that software compositing the
    # cap's opacity-only appearance is not damaged into Playwright's screencast: the live
    # DOM and a screenshot carry it, the recorded frames do not. Promoting it onto its own
    # layer keeps the real keydown path and makes the film record the cap.
    assert "will-change:transform" in OVERLAY_SCRIPT
    assert "translateX(-50%) translateZ(0)" in OVERLAY_SCRIPT
