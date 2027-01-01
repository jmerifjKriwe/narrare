"""Capture reusable live-demo packages and render one guided maintainer video.

Run ``just demo-video`` for the bundled entity-interview recipe. The capture
uses the real application, API and Postgres; only the model boundary is the
deterministic fake. Each recipe package owns one browser recording and its
chapter map, so a later feature video can select existing packages without
rewriting the capture or render pipeline.
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol, TypedDict, cast

import httpx
from playwright.sync_api import (
    Browser,
    Page,
    ViewportSize,
    sync_playwright,
)
from playwright.sync_api import (
    TimeoutError as PlaywrightTimeoutError,
)
from sqlalchemy.exc import SQLAlchemyError

from app.kernel.db.testsupport import (
    DestructiveTestDatabaseRefused,
    drop_database,
    is_run_database,
    test_database,
)
from app.kernel.interchange.demos import DEMO_SLUGS
from app.kernel.testing.stack import API_URL, ATTACH, WEB_URL, Stack, run_stack, stop_shared_web
from scripts.capture_clock import clock_init_script
from scripts.demo_video.alignment import align_marked_clip
from scripts.demo_video.overlay import OVERLAY_SCRIPT
from scripts.demo_video.review import timing_table, write_sheets
from scripts.demo_video.shutdown import DEFAULT_SHUTDOWN_TIMEOUT, shutdown_watchdog
from scripts.demo_video_manifest import (
    BROWSER_LOCALES,
    CAPTURE_HEIGHT,
    CAPTURE_SCALE,
    CAPTURE_WIDTH,
    CaptureError,
    Clip,
    Recipe,
    RecipeError,
    TimelineError,
    VideoProps,
    build_video_props,
    load_recipe,
    write_promotion_suggestions,
    write_video_props,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

ROOT = Path(__file__).resolve().parents[1]
DATABASE_PREFIX = "narrare_v2_demo_video"
DEFAULT_RECIPE = ROOT / "docs/demos/entity-interview.json"
TRANSCRIPT_TIMES = {"de": "12:00", "en": "12:00 PM", "fr": "12:00"}


class DemoVideoError(RuntimeError):
    """A demo recipe cannot be captured or rendered."""


class ContextOptions(TypedDict):
    """Playwright context settings with separate CSS and recorded dimensions."""

    base_url: str
    viewport: ViewportSize
    device_scale_factor: float
    locale: str
    timezone_id: str
    color_scheme: Literal["light"]
    record_video_size: ViewportSize
    reduced_motion: Literal["reduce"]
    record_video_dir: Path


class VideoStream(TypedDict):
    width: int
    height: int
    avg_frame_rate: str
    nb_frames: str


class VideoFormat(TypedDict):
    duration: str


class VideoProbe(TypedDict):
    streams: list[VideoStream]
    format: VideoFormat


class CapturePackage(Protocol):
    """One reusable package: drive the UI and describe its recorded chapters."""

    def __call__(self, page: Page, api: httpx.Client, novel_id: str, locale: str) -> Clip: ...


def load_capture(name: str) -> CapturePackage:
    """Import a recipe package by its validated module name."""
    try:
        module = importlib.import_module(f"scripts.demo_video.packages.{name}")
    except ModuleNotFoundError as error:
        if error.name == f"scripts.demo_video.packages.{name}":
            raise DemoVideoError(f"unknown capture package {name!r}") from error
        raise DemoVideoError(f"cannot import capture package {name!r}: {error}") from error
    capture = getattr(module, "capture", None)
    if not callable(capture):
        raise DemoVideoError(f"capture package {name!r} does not expose capture()")
    return cast("CapturePackage", capture)


def render_argv(
    *,
    pnpm: Path,
    root: Path,
    composition: str,
    output: Path,
    props: Path,
    public_dir: Path,
) -> list[str]:
    """Build the fixed Remotion command; no shell and no user strings in a shell."""
    return [
        str(pnpm),
        "--dir",
        str(root / "video"),
        "exec",
        "remotion",
        "render",
        composition,
        str(output),
        f"--props={props}",
        f"--public-dir={public_dir}",
        "--codec=h264",
        "--overwrite",
    ]


def probe_video(pnpm: Path, root: Path, video: Path) -> VideoProbe:
    """Read rendered dimensions, frame rate, frame count and duration with Remotion's ffprobe."""
    command = [
        str(pnpm),
        "--dir",
        str(root / "video"),
        "exec",
        "remotion",
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,avg_frame_rate,nb_frames:format=duration",
        "-of",
        "json",
        str(video),
    ]
    result = subprocess.run(command, cwd=root, check=True, capture_output=True, text=True)  # noqa: S603
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise DemoVideoError(f"rendered video metadata is not JSON: {error}") from error
    if not isinstance(payload, dict):
        raise DemoVideoError("rendered video metadata is not an object")
    return cast("VideoProbe", payload)


def validate_render(payload: VideoProbe, props: VideoProps) -> None:
    """Refuse to publish a render that does not match the validated timeline."""
    try:
        stream = payload["streams"][0]
        dimensions = (stream["width"], stream["height"])
        numerator, denominator = (int(part) for part in stream["avg_frame_rate"].split("/"))
        fps = numerator / denominator
        frames = int(stream["nb_frames"])
        duration = float(payload["format"]["duration"])
    except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError) as error:
        raise DemoVideoError(f"rendered video metadata is incomplete: {error}") from error
    if dimensions != (props.width, props.height):
        raise DemoVideoError(
            f"rendered video is {dimensions[0]}x{dimensions[1]}, "
            f"expected {props.width}x{props.height}"
        )
    if not math.isclose(fps, props.fps, abs_tol=0.001):
        raise DemoVideoError(f"rendered video is {fps:g} fps, expected {props.fps}")
    if frames != props.total_frames:
        raise DemoVideoError(f"rendered video has {frames} frames, expected {props.total_frames}")
    expected_duration = props.total_frames / props.fps
    if not math.isclose(duration, expected_duration, abs_tol=1 / props.fps):
        raise DemoVideoError(f"rendered video lasts {duration:g}s, expected {expected_duration:g}s")


def browser_locale(locale: str) -> str:
    """Map a catalog language to the browser locale used for one capture."""
    return BROWSER_LOCALES[locale]


def transcript_time(locale: str) -> str:
    """Use the UI locale's clock style for the deterministic transcript timestamp."""
    return TRANSCRIPT_TIMES[locale]


def init_script(locale: str) -> str:
    """Install the deterministic clock and the recorded pointer before app code runs."""
    return clock_init_script(transcript_time(locale)) + "\n" + OVERLAY_SCRIPT


def context_options(locale: str, raw: Path) -> ContextOptions:
    """Record the full CSS viewport so the renderer never pads gray areas."""
    return {
        "base_url": WEB_URL,
        "viewport": {"width": CAPTURE_WIDTH, "height": CAPTURE_HEIGHT},
        "device_scale_factor": CAPTURE_SCALE,
        "locale": browser_locale(locale),
        "timezone_id": "UTC",
        "color_scheme": "light",
        "record_video_size": {"width": 1920, "height": 1080},
        "reduced_motion": "reduce",
        "record_video_dir": raw,
    }


def validate_demo(demo: str) -> None:
    """Reject a typo before the capture starts a stack or mutates a database."""
    if demo not in DEMO_SLUGS:
        raise DemoVideoError(f"unknown demo {demo!r}; choose one of {', '.join(DEMO_SLUGS)}")


def _seed(api: httpx.Client, recipe: Recipe) -> str:
    """Install the bundled demo through the product's real setup endpoint."""
    # The setup contract demands exactly one way forward; the recording
    # resolves providers from the environment's fake tier, so the seed
    # takes the ai_disabled way.
    response = api.post(
        "/api/setup",
        json={"novel_title": "Dead Signal", "demo": recipe.demo, "ai_disabled": True},
    )
    response.raise_for_status()
    novel_id = str(response.json()["novel_id"])
    # The flag switches back off: the interview and continuation resolve a
    # provider on every turn, and while users.ai_disabled stands,
    # resolve_provider returns AI_DISABLED before any tier.
    patch = api.patch("/api/settings", json={"locale": recipe.locale, "ai_disabled": False})
    patch.raise_for_status()
    api.patch("/api/settings/theme", json={"theme": "light"}).raise_for_status()
    return novel_id


def ensure_isolated_stack() -> None:
    """Refuse an inherited attached stack; demo capture owns its database."""
    if ATTACH:
        raise DemoVideoError("demo capture needs a fresh isolated stack; unset NARRE_E2E_ATTACH")


def _log_shutdown(
    stage: str,
    package: str,
    page_url: str,
    browser_connected: bool,
    raw: Path,
    destination: Path,
) -> None:
    """Name the shutdown stage and its local state before the call can stall.

    The raw recording directory and the saved destination are separate fields, so
    a stall in any stage names both paths.
    """
    print(
        f"shutdown package={package} stage={stage} url={page_url} "
        f"browser_connected={browser_connected} raw={raw} "
        f"destination={destination} at={time.monotonic():.3f}",
        file=sys.stderr,
        flush=True,
    )


@contextmanager
def isolated_database() -> Generator[str]:
    """Mint one run's database and drop only that database after the stack stops."""
    database = test_database(DATABASE_PREFIX)
    try:
        yield database
    finally:
        primary_error = sys.exc_info()[1]
        try:
            stop_shared_web()
        finally:
            try:
                drop_database(database)
            except DestructiveTestDatabaseRefused as error:
                if not is_run_database(database):
                    pass  # no active owned object: pure refusal must not mask a primary error
                elif primary_error is not None:
                    primary_error.add_note(f"cleanup failed: {error}")
                    print(f"{database}: {error}", file=sys.stderr)
                else:
                    raise
            except (OSError, SQLAlchemyError) as error:
                print(f"{database}: {error}", file=sys.stderr)
                if primary_error is not None:
                    primary_error.add_note(f"cleanup failed: {error}")


def _capture_cleanup(database: str, stack: Stack, staging: Path) -> Callable[[], None]:
    """One idempotent cleanup for this run's owned stack, database and staging."""
    lock = threading.Lock()
    cleaned = False

    def cleanup() -> None:
        nonlocal cleaned
        with lock:
            if cleaned:
                return
            cleaned = True
        try:
            stack.stop_api()
        finally:
            try:
                stop_shared_web()
            finally:
                try:
                    drop_database(database)
                finally:
                    shutil.rmtree(staging, ignore_errors=True)

    return cleanup


def capture(recipe: Recipe, staging: Path) -> tuple[Clip, ...]:
    """Run every package against one fresh demo instance and save its WebM."""
    if not recipe.packages:
        raise DemoVideoError(f"recipe {recipe.id!r} has no packages to capture")
    ensure_isolated_stack()
    capture_packages = {package: load_capture(package) for package in recipe.packages}
    public = staging / "public"
    captures = public / "captures"
    captures.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "video" / "public" / "fonts", public / "fonts", dirs_exist_ok=True)
    clips: list[Clip] = []

    with (
        isolated_database() as database,
        run_stack(
            database=database,
            seed_user=False,
            env={
                "NARRE_ALLOW_FAKE": "1",
                "NARRE_LLM_PROVIDER": "fake",
                "NARRE_EMBEDDING_PROVIDER": "fake",
                "NARRE_UPDATE_CHECK_URL": "off",
            },
        ) as stack,
        httpx.Client(base_url=API_URL, timeout=30.0) as api,
    ):
        cleanup = _capture_cleanup(database, stack, staging)
        # Playwright and its browser are closed explicitly, each stage inside its own
        # watchdog, because a Chromium/CDP stall in any of them must not hang the
        # capture: the context managers would otherwise close unbounded. Starting the
        # driver waits for its first protocol message, so it is bounded too.
        browser: Browser | None = None
        last_package = recipe.packages[-1]
        page_url = ""
        raw = staging / "raw" / last_package
        destination = captures / f"{last_package}.webm"
        with shutdown_watchdog(
            "playwright.start", timeout=DEFAULT_SHUTDOWN_TIMEOUT, cleanup=cleanup
        ):
            playwright = sync_playwright().start()
        try:
            browser = playwright.chromium.launch(
                args=[
                    "--force-color-profile=srgb",
                    "--font-render-hinting=none",
                    "--disable-lcd-text",
                    "--disable-font-subpixel-positioning",
                    "--disable-gpu",
                    # Playwright's screencast source is the CSS-sized window; both
                    # this window scale and the context's device scale factor must
                    # agree, or the 1920x1080 canvas is grey-padded around a
                    # 1280x720 raster instead of recorded natively.
                    "--force-device-scale-factor=1.5",
                    "--num-raster-threads=1",
                ]
            )
            try:
                novel_id = "" if recipe.setup else _seed(api, recipe)
                for package in recipe.packages:
                    capture_package = capture_packages[package]
                    last_package = package
                    raw = staging / "raw" / package
                    raw.mkdir(parents=True, exist_ok=True)
                    context = browser.new_context(**context_options(recipe.locale, raw))
                    page = context.new_page()
                    page.add_init_script(init_script(recipe.locale))
                    clip = capture_package(page, api, novel_id, recipe.locale)
                    video = page.video
                    if video is None:
                        raise DemoVideoError(f"package {package!r} produced no browser video")
                    page_url = page.url
                    destination = captures / f"{package}.webm"
                    _log_shutdown(
                        "page.close", package, page_url, browser.is_connected(), raw, destination
                    )
                    with shutdown_watchdog(
                        f"page.close {package}", timeout=DEFAULT_SHUTDOWN_TIMEOUT, cleanup=cleanup
                    ):
                        page.close()
                    _log_shutdown(
                        "context.close", package, page_url, browser.is_connected(), raw, destination
                    )
                    with shutdown_watchdog(
                        f"context.close {package}",
                        timeout=DEFAULT_SHUTDOWN_TIMEOUT,
                        cleanup=cleanup,
                    ):
                        context.close()
                    _log_shutdown(
                        "video.save_as", package, page_url, browser.is_connected(), raw, destination
                    )
                    with shutdown_watchdog(
                        f"video.save_as {package}",
                        timeout=DEFAULT_SHUTDOWN_TIMEOUT,
                        cleanup=cleanup,
                    ):
                        video.save_as(destination)
                    _log_shutdown(
                        "video.saved", package, page_url, browser.is_connected(), raw, destination
                    )
                    if clip.id != package:
                        raise DemoVideoError(
                            f"package {package!r} returned clip id {clip.id!r}; names must match"
                        )
                    if clip.paint_markers:
                        ffmpeg = shutil.which("ffmpeg")
                        if ffmpeg is None:
                            raise DemoVideoError(
                                f"package {package!r} needs the painted-frame alignment; "
                                "system ffmpeg is not installed"
                            )
                        clip = align_marked_clip(clip, destination, Path(ffmpeg))
                    if recipe.setup and not novel_id:
                        response = api.get("/api/writing/novels")
                        response.raise_for_status()
                        novels = response.json()
                        rows = cast("list[object]", novels) if isinstance(novels, list) else []
                        first = rows[0] if rows else None
                        created_id = (
                            cast("dict[str, object]", first).get("id")
                            if isinstance(first, dict)
                            else None
                        )
                        if not isinstance(created_id, str) or not created_id:
                            raise DemoVideoError("setup capture did not create a novel")
                        novel_id = created_id
                    clips.append(clip)
                    print(f"captured {destination}")
            finally:
                # This finally only runs after launch returned, so the browser exists;
                # pyright narrows the assignment above to Browser here.
                connected = browser.is_connected()
                _log_shutdown("browser.close", last_package, page_url, connected, raw, destination)
                with shutdown_watchdog(
                    "browser.close", timeout=DEFAULT_SHUTDOWN_TIMEOUT, cleanup=cleanup
                ):
                    browser.close()
        finally:
            connected = browser.is_connected() if browser is not None else False
            _log_shutdown("playwright.stop", last_package, page_url, connected, raw, destination)
            with shutdown_watchdog(
                "playwright.stop", timeout=DEFAULT_SHUTDOWN_TIMEOUT, cleanup=cleanup
            ):
                playwright.stop()
    return tuple(clips)


def _remove_stale_sheets_roots(parent: Path, recipe_id: str) -> None:
    """Remove superseded sheets roots for ``recipe_id`` that this user owns.

    The root itself stays a fresh mkdtemp (a predictable shared path is a
    symlink-attack surface), but a root holding an earlier set for the same
    recipe is deleted instead of accumulating: only real directories owned
    by this user, matching the mkdtemp pattern and containing this recipe's
    sheet directory are touched; symlinks are never followed, and other
    recipes' latest sets stay. Two concurrent runs of the same recipe on
    one host can still delete each other's sheets — review artifacts only,
    never the published film.
    """
    if not hasattr(os, "geteuid"):
        return
    for entry in parent.glob("narrare-demo-video-*"):
        if not (entry / recipe_id).is_dir():
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if entry.is_symlink() or not entry.is_dir() or info.st_uid != os.geteuid():
            continue
        shutil.rmtree(entry, ignore_errors=True)


def produce(recipe_path: Path, output: Path | None = None) -> Path:
    """Capture, validate and render a recipe, replacing its output only on success."""
    recipe = load_recipe(recipe_path)
    validate_demo(recipe.demo)
    destination = output or (ROOT / recipe.output)
    if not destination.is_absolute():
        destination = ROOT / destination
    if destination.suffix != ".mp4":
        raise DemoVideoError("output must end in .mp4")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".demo-video-", dir=destination.parent))
    try:
        clips = capture(recipe, staging)
        try:
            props = build_video_props(recipe, clips)
        except TimelineError as error:
            raise DemoVideoError(str(error)) from error
        props_path = staging / "props.json"
        write_video_props(props_path, props)
        pnpm = shutil.which("pnpm")
        if pnpm is None:
            raise DemoVideoError("pnpm is required to render the demo video")
        rendered = staging / "rendered.mp4"
        command = render_argv(
            pnpm=Path(pnpm),
            root=ROOT,
            composition="DemoVideo",
            output=rendered,
            props=props_path,
            public_dir=staging / "public",
        )
        print(" ".join(command))
        subprocess.run(command, cwd=ROOT, check=True)  # noqa: S603 fixed argv, no shell
        validate_render(probe_video(Path(pnpm), ROOT, rendered), props)
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            print(
                "review sheets skipped: system ffmpeg not found; install ffmpeg to produce sheets",
                file=sys.stderr,
            )
        else:
            sheets_parent = Path(tempfile.gettempdir())
            _remove_stale_sheets_roots(sheets_parent, recipe.id)
            sheets_root = Path(tempfile.mkdtemp(prefix="narrare-demo-video-"))
            sheets_dir = sheets_root / recipe.id
            try:
                write_sheets(Path(ffmpeg), rendered, props, sheets_dir)
            except (subprocess.CalledProcessError, OSError) as error:
                print(f"review sheets skipped ({error}): watch {destination}", file=sys.stderr)
            else:
                print(f"review sheets: {sheets_dir}")
                print(timing_table(props))
        suggestions = tuple(suggestion for clip in clips for suggestion in clip.suggestions)
        suggestions_path = staging / "suggestions.json"
        write_promotion_suggestions(suggestions_path, recipe.demo, suggestions)
        os.replace(rendered, destination)
        report = destination.with_suffix(".suggestions.json")
        os.replace(suggestions_path, report)
        print(f"wrote {destination}")
        print(f"wrote {report} (review required)")
        return destination
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    """Capture and render one recipe; a failed run leaves the previous MP4 intact."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recipe", type=Path, default=DEFAULT_RECIPE)
    parser.add_argument("--out", type=Path, help="override the recipe's output path")
    args = parser.parse_args(argv)
    try:
        produce(args.recipe, args.out)
    except (
        DemoVideoError,
        RecipeError,
        CaptureError,
        subprocess.CalledProcessError,
        httpx.HTTPError,
        PlaywrightTimeoutError,
    ) as error:
        parser.exit(1, f"demo video: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
