# Demo-video pipeline, stage 1 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the demo-video tool produce films a first-time viewer can follow — every caption readable, every operation visible, chapters that start when their screen is ready — and port the three existing packages onto it with their copy unchanged.

**Architecture:** The capture side gains a `Recorder` that owns chapter timing, pre-rolls, real pointer and typing, and a freeze at each chapter's close; the CLI records a pointer and key caps inside the page and writes review sheets after every render. The manifest computes each chapter's live, held and output frames from a reading rule; the Remotion renderer shows each chapter as a window into the recording, holds its last live frame, cuts after navigation and keeps captions clear of their subject.

**Tech Stack:** Python 3.14, Playwright (sync), pytest, pyright strict, Ruff; Remotion 4.0.540 (`Freeze`, `Video` from `@remotion/media`), TypeScript, Vitest; `ffmpeg` and `ffprobe` as shipped by Remotion (`pnpm --dir video exec remotion ffmpeg|ffprobe`).

**Spec:** [`docs/superpowers/specs/2026-11-27-narrare-demo-videos-first-time-viewers-design.md`](../specs/2026-11-27-narrare-demo-videos-first-time-viewers-design.md). Covers Part A (A1–A10) of the spec and the mechanical port of the three packages. The films' new storyboards (Part B) and the skill (Part C) are later plans.

## Global Constraints

From the spec, verbatim values:

- Reading rule: `need = ceil((len(title) + len(caption)) / 15 + 0.8 s)`; a chapter's output length is the longer of `need` and its live frames; a hold is at most 3 s and at most as long as the live part; a recording is never cut.
- Limits: chapter title ≤ 32 characters, caption ≤ 90; film title ≤ 30; intro eyebrow ≤ 45; outro title ≤ 30.
- A chapter starts only when its ready content is visible and compositor-painted **in the captured video**; DOM visibility alone is insufficient. Where needed, the package records a reference screenshot/crop and the CLI aligns the chapter start to the first matching raw-video frame after capture. No fixed millisecond settle or new computer-vision dependency is used.
- Pre-roll: 1.2 s when the camera eases, 0.8 s when it cuts. A non-navigation action closes 0.15 s after the last action; a `leaves=True` navigation click closes at the click so its hold cannot freeze a blank route. More than 0.6 s between a close and the next start means navigation and a camera cut.
- Visible operation: pointer travels in 16 steps of 16 ms, 120 ms pause, then the click; typing at 45 ms per character; key cap for named keys, 900 ms; nothing for printable characters.
- Camera: 18 frames of easing, cubic ease-out; edge snap 6 %; scale formula unchanged.
- Caption: corners in order bottom-left, bottom-right, top-right, top-left; 40 px from the edges; 16 px padding around the keep-clear rectangle; max width 600 px; title 40 px, caption 32 px, index 16 px; height estimate 116 px + 42 px per line of 26 characters.
- Cards: intro 120 frames (series line and title), outro 120 frames (eyebrow, claim, disclosure). Series line (en): `Narrare · Local-first, AI-assisted writing`.
- Overlay look, owner decision NEUTRAL: 24×24 CSS-pixel arrow, fill `#1E1B16`, stroke
  `#F6F3ED` at 1.5 px, no shadow; translation is instant and the inner SVG pulses to scale 0.88
  for 160 ms, then returns over 80 ms. Key cap bottom centre, 32 px from the bottom, paper
  background at 96 %, ink text at 22 px sans, 1 px ink border at 35 % opacity, 6 px radius,
  6×10 px padding, shown for 900 ms.
- Sheets: overview tiles 800×450; strips 480×270; written under `<system temp>/narrare-demo-video/<recipe id>/`; never inside the repository.

From the project (`AGENTS.md`, `docs/_shared/CONSTRAINTS.md`) and the owner's standing preferences:

- English in code, tests and developer documentation. No product UI, API, schema or prompt-template change.
- Execution is subagent-driven: one implementer and one reviewer per task, a whole-branch review at the end. Model pins are local and are not named here or in any shared file.
- Commits: conventional, hidden types only for this work (`chore(tooling)`, `refactor(tooling)`, `chore(docs)`, `test(tooling)`); every commit ends with the trailer `Assisted-by: OpenCode (<model>)`, added with `git commit --trailer`. `--no-verify` and force push are forbidden. Commit without a pipe (`git commit …` on its own), then confirm with `git log --oneline -1` and `git status --short`.
- Hooks: `pre-commit run` on the staged set, never `--all-files`; the push stage with `pre-commit run --hook-stage pre-push`.
- Gates: only the ones a task touches. Python tests with `just test-file <path>`; renderer tests with `pnpm --dir video exec vitest run <file>` (`just test-file` cannot collect them); `just video-check` for pyright, Biome, `tsc` and Vitest of `video/`; `just check` for lint and types of the repository.
- Real renders need `just dev-services`, Playwright's Chromium and `pnpm --dir video install`. Run one stack at a time.
- Before the first edit, check for another busy session in the same checkout (`session.list`); if there is one, move to a worktree instead of editing under it.
- The SDD ledger lives in the session-stable main checkout, not in the worktree.
- The shared demo fake asserts text, values and counts; package tests seed that state through
  `page.texts` / `values` / `counts` or the `on_click` / `on_key` hooks. Positive
  `to_be_visible` records `("visible", key, t)`, so packages can pin the exact visibility
  assertions independently of ready checks. `to_have_url`, `to_be_checked`, `to_be_disabled` and
  `to_have_value` also record expectation events, so packages can pin those baseline assertions.
  `expect_response` evaluates its predicate, so tests seed `FakeResponse.url` and
  `request.method` to match it.
- Nothing is committed before the review is green. A finding is fixed in the task that causes it, not parked.

**Prerequisite — the baseline.** On 2026-11-27 the branch `feat/maintainer-demo-video` carries the whole demo-video pipeline uncommitted: 26 status lines, among them `scripts/demo_video/`, `scripts/demo_video_cli.py`, `scripts/demo_video_manifest.py`, `video/`, `docs/demos/`, `assets/video/`, the five `test_demo_video_*.py` files and the two demo specs and three plans, plus edits to `.gitignore`, `README.md`, `justfile`, `docs/README.md`, `app/kernel/llm/fake.py` and its test. Task 0 deals with that.

## Pull requests

Two, in this order; each is green and useful on its own.

- **PR A, capture side (Tasks 1–7):** the manifest carries the new chapter fields additively, the recorder replaces the three copies of `begin`/`end`/`hold`, the page records pointer and key caps, every render writes review sheets. The old renderer ignores the new fields, so films stay valid; they gain visible operation and chapters that start when their screen is ready.
- **PR B, render side and pace (Tasks 8–12):** the timeline contract (holds, freeze), camera, caption, cards, and the package holds that satisfy the reading rule.

With the old copy, PR B's films run 46–48 s; the final four-second cards and pacing land at writing 40.8 s, first-start 51.5 s and entity 49.7 s. The 45 s limit is an acceptance of stage 2's storyboards, not of this one; the README keeps linking only `entity-interview.mp4` until stage 2.

## Review Focus

Five conditions the spec implies that no task's tests would otherwise exercise. Each has its test in the task that owns the code.

1. **A chapter's ready locator never appears.** The run must stop with a `CaptureError` that names the chapter, not with Playwright's raw timeout. — Task 2.
2. **The recorded overlay steals a click.** Both overlay elements must carry `pointer-events: none`; a missing rule turns every click into a miss or a hang. — Task 3 pins the rule; Task 7 proves it on three real renders.
3. **Typing drops characters in a controlled input.** The package asserts the field's full value after typing. — Task 4.
4. **A hold reaches past the recording's last frame.** The renderer must keep showing the chapter's last live frame, and `validate_render` must still pass. — Task 8 pins the clamp; Task 12 proves it on real renders.
5. **A chapter is closed before it has lived one frame.** A named `TimelineError`, not a negative frame count somewhere later. — Task 8.

---

### Task 0: Land the baseline, or confirm it is landed

**Files:** none of this plan's; the files listed under *Prerequisite*.

- [x] **Step 1: Read the checkout state**

Run: `git status --short`
Expected: either a clean tree, or the uncommitted baseline named under *Prerequisite*.

- [x] **Step 2: Stop and ask when the baseline is uncommitted and unreviewed**

If the pipeline files are still untracked and no review of them exists, the coordinator asks the product owner how that work should land (its own pull request first, or commits on this branch). Nothing in Tasks 1–12 starts on an uncommitted baseline.

- [x] **Step 3: Record the outcome in the SDD ledger**

One line: baseline commit range, or the owner's decision.

### Task 1: The manifest carries chapter close, keep-clear and camera mode

**Files:**
- Modify: `scripts/demo_video_manifest.py:74-83` (`Chapter`), `:135-144` (`PlacedChapter`), `:291-306` (`_validate_chapters`), `:335-356` (chapter placement), `:447-455` (props writer)
- Test: `app/kernel/tests/test_demo_video_manifest.py`

**Interfaces:**
- Produces: `CAMERA_MODES`, `Chapter.freeze_from`, `Chapter.keep_clear`, `Chapter.camera`, `PlacedChapter.live_frames`, `PlacedChapter.keep_clear`, `PlacedChapter.camera`; JSON keys `liveFrames`, `keepClear`, `camera`. Output lengths do not change in this task.

- [x] **Step 1: Write the failing tests**

With the file's existing clip and recipe builders:

```python
def test_props_carry_close_keep_clear_and_camera() -> None:
    props = build_video_props(_recipe(), (_clip(Chapter(id="a", title="T", caption="C", start=0.0, end=2.0, focus=None, freeze_from=1.5, keep_clear=Focus(0.1, 0.1, 0.2, 0.2), camera="cut")),))
    chapter = props.clips[0].chapters[0]
    assert chapter.live_frames == 45          # round(1.5 s * 30 fps)
    assert chapter.keep_clear == Focus(0.1, 0.1, 0.2, 0.2)
    assert chapter.camera == "cut"
    assert chapter.duration_frames == 60      # unchanged: the raw length

def test_chapter_rejects_a_close_outside_its_time() -> None:
    clip = _clip(Chapter(id="a", title="T", caption="C", start=0.0, end=2.0, focus=None, freeze_from=2.5))
    with pytest.raises(TimelineError, match="freeze_from"):
        build_video_props(_recipe(), (clip,))

def test_chapter_rejects_an_unknown_camera_mode() -> None:
    clip = _clip(Chapter(id="a", title="T", caption="C", start=0.0, end=2.0, focus=None, camera="pan"))
    with pytest.raises(TimelineError, match="camera"):
        build_video_props(_recipe(), (clip,))
```

Also one assertion that `write_video_props` writes `liveFrames`, `keepClear` and `camera` for each chapter.

- [x] **Step 2: Run them to verify they fail**

Run: `just test-file app/kernel/tests/test_demo_video_manifest.py`
Expected: FAIL — `Chapter` has no `freeze_from`, `keep_clear` or `camera`.

- [x] **Step 3: Extend the dataclasses**

In `scripts/demo_video_manifest.py`: `CAMERA_MODES = ("ease", "cut")`; `Chapter` gains `freeze_from: float | None = None`, `keep_clear: Focus | None = None`, `camera: str = "ease"`; `PlacedChapter` gains `live_frames: int`, `keep_clear: Focus | None`, `camera: str`.

- [x] **Step 4: Validate and place**

`_validate_chapters`: `camera` must be in `CAMERA_MODES`; `freeze_from`, when set, must satisfy `start < freeze_from <= end`; `keep_clear` goes through `_focus`. Placement: `live_frames = round(freeze_from * fps) - local_start` when `freeze_from` is set, else `local_end - local_start`. The writer emits `liveFrames`, `keepClear` and `camera`.

- [x] **Step 5: Run the tests**

Run: `just test-file app/kernel/tests/test_demo_video_manifest.py`
Expected: PASS, including every existing test unchanged.

- [x] **Step 6: Commit**

```bash
git add scripts/demo_video_manifest.py app/kernel/tests/test_demo_video_manifest.py
git commit -m "refactor(tooling): carry chapter close, keep-clear and camera mode in the demo timeline" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
```

### Task 2: The recorder, and one shared fake page for the demo tests

**Files:**
- Create: `scripts/demo_video/recorder.py`
- Create: `app/kernel/tests/demo_video_fakes.py` (a helper module beside the tests, named like the folder's `vendor_server.py`)
- Create: `app/kernel/tests/test_demo_video_recorder.py`

**Interfaces:**
- Produces:

```python
# scripts/demo_video/recorder.py
PREROLL_EASE_SECONDS = 1.2
PREROLL_CUT_SECONDS = 0.8
CLOSE_DELAY_SECONDS = 0.15
NAVIGATION_GAP_SECONDS = 0.6
POINTER_STEPS = 16
POINTER_STEP_MS = 16
CLICK_PAUSE_MS = 120
TYPE_DELAY_MS = 45

class ChapterHandle:
    def hold(self, seconds: float) -> None: ...
    def click(self, locator: Locator, *, leaves: bool = False) -> None: ...
    def type_text(self, locator: Locator, text: str) -> None: ...
    def press(self, key: str) -> None: ...

class Recorder:
    def __init__(self, page: Page, copy: Mapping[str, tuple[str, str]], *, clock: Callable[[], float] = time.monotonic) -> None: ...
    @property
    def trim_before(self) -> float: ...
    def start(self) -> None: ...            # after the first screen is ready and held: fixes trim_before and the chapter clock's origin
    @contextmanager
    def chapter(self, identifier: str, focus: Locator | None = None, *, ready: Locator | None = None, keep_clear: Locator | None = None, scroll: bool = True) -> Iterator[ChapterHandle]: ...
    def click(self, locator: Locator, *, leaves: bool = False) -> None: ...          # outside chapters: performed, never shown; leaves has no effect
    def type_text(self, locator: Locator, text: str) -> None: ...
    def press(self, key: str) -> None: ...
    def hold(self, seconds: float) -> None: ...
    def clip(self, clip_id: str, suggestions: tuple[EntitySuggestion, ...] = (), tail: float = 0.4) -> Clip: ...
```

Behaviour, in order:

- `chapter()` waits until `ready` (default: `focus`) is visible, then takes the start time. A failing wait raises `CaptureError(f"chapter {identifier!r} never became ready: {error}")`.
- Entry sets `camera`: `"cut"` when more than 0.6 s passed since the previous chapter's close, else `"ease"`; the first chapter eases. The pre-roll is 0.8 s for a cut, 1.2 s for an ease.
- `click`, `type_text` and `press` are actions; each waits until the pre-roll has elapsed before it runs. `hold` is not an action: `page.wait_for_timeout(int(seconds * 1000))`.
- `click(..., leaves=True)` snapshots the chapter's focus and keep-clear rectangles before the click; exit uses the snapshots, so a navigation cannot detach the locators before they are measured.
- `click`: scroll into view; if `bounding_box()` returns a box, move `page.mouse` from the recorder's last pointer position (initially `(0, 0)`) to the box centre in 16 steps, `page.wait_for_timeout(16)` after each; wait 120 ms; `locator.click()`.
- `type_text`: `click(locator)`, then `locator.press_sequentially(text, delay=45)`.
- Exit: when the last event was a non-navigation action, wait until 0.15 s have passed since it; that time is the close. When it was a `leaves=True` navigation click, close at the click timestamp so the hold cannot capture the route repaint. A hold is not an action. The chapter records `start`, `freeze_from = close`, focus (`focus_for_locator(focus, scroll=scroll)`), keep-clear (`focus_for_locator(keep_clear)`, or `None`).
- `clip()`: chapter `i` ends where chapter `i + 1` starts; the last ends at its close plus `tail`; `duration` is the last end. Chapters are contiguous and cover the clip.

- [x] **Step 1: Write the shared fake page**

`demo_video_fakes.py`: `FakeClock` (`value`, `monotonic()`, `advance(seconds)`), `FakeResponse`, `FakeAPI`, `FakeLocator` (`scroll_into_view_if_needed`, `bounding_box`, `click`, `press_sequentially(text, delay=0)`, `fill`, `evaluate`, `check`, `first`, `last`, `locator`, `nth`), `FakeMouse.move(x, y, steps=1)`, `FakeKeyboard.press(key)`, `FakeExpectation` (`not_`, `to_be_visible`, `not_to_be_visible`, `to_contain_text`, `not_to_contain_text`, `to_have_text`, `to_have_count`, `to_have_value`, `to_be_checked`, `to_be_disabled`, `to_be_enabled`, `to_have_url`), `FakePage` (`events`, `visible`, `never_visible`, `texts`, `values`, `counts`, `boxes`, `roles`, `labels`, `text_queries`, `visible_delays`, the hooks `on_click` and `on_key`, `get_by_test_id`, `get_by_role`, `get_by_label`, `get_by_text`, `goto`, `wait_for_timeout` → `clock.advance`, `expect_response`, `keyboard`, `mouse`), and `fake_expect(locator)`. Event tuples: `("click", key, t)`, `("type", key, (text, delay), t)`, `("key", key, t)`, `("mouse-move", x, y, steps, t)`. A default bounding box is `(100.0, 100.0, 200.0, 40.0)`; `page.boxes[key]` overrides it.

- [x] **Step 2: Write the failing recorder tests**

```python
def test_first_action_waits_for_the_pre_roll_and_a_navigation_cuts() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"a": ("T", "C"), "b": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter("a", page.get_by_test_id("box")) as handle:
        handle.click(page.get_by_test_id("box"))
    first_click = cast("float", next(e[2] for e in page.events if e[0] == "click"))
    assert first_click >= 1.2 - 1e-9
    clock.advance(1.0)
    with recorder.chapter("b", None) as handle:
        handle.press("Tab")
    clip = recorder.clip("demo")
    key = cast("float", next(e[2] for e in page.events if e[0] == "key"))
    assert clip.chapters[1].camera == "cut"
    assert key - clip.chapters[1].start >= 0.8 - 1e-9

def test_click_moves_the_pointer_in_steps_then_clicks() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter("a", page.get_by_test_id("box")) as handle:
        handle.click(page.get_by_test_id("box"))
    moves = [e for e in page.events if e[0] == "mouse-move"]
    click = next(e for e in page.events if e[0] == "click")
    assert len(moves) == 16
    assert all(e[3] == 1 for e in moves)                   # one interpolated step per call
    assert (moves[-1][1], moves[-1][2]) == (200.0, 120.0)  # the centre of the default box
    assert click[2] >= moves[-1][4] + 0.12 - 1e-9          # the pause after the pointer has arrived

def test_type_text_clicks_then_types_with_delay() -> None:
    …  # events contain ("click", "field", t) then ("type", "field", ("Continue", 45), t2)

def test_a_chapter_closes_after_its_last_action_and_a_hold_is_not_an_action() -> None:
    …  # chapter with click only: freeze_from - last click >= 0.15; chapter with hold(2.0) only: freeze_from == start + 2.0

def test_clip_chapters_are_contiguous_and_freeze_at_their_close() -> None:
    …  # chapters[0].end == chapters[1].start; chapters[i].freeze_from == the close; clip.duration == last.end + 0.4; clip.trim_before == the time before start()

def test_chapter_that_never_becomes_ready_raises_a_named_capture_error() -> None:
    …  # page.never_visible.add("panel"); pytest.raises(CaptureError, match="chapter 'x' never became ready")
```

- [x] **Step 3: Run them to verify they fail**

Run: `just test-file app/kernel/tests/test_demo_video_recorder.py`
Expected: FAIL — no module `scripts.demo_video.recorder`.

- [x] **Step 4: Implement `scripts/demo_video/recorder.py`** to the behaviour above.

- [x] **Step 5: Run the tests**

Run: `just test-file app/kernel/tests/test_demo_video_recorder.py`
Expected: PASS.

- [x] **Step 6: Commit**

```bash
git add scripts/demo_video/recorder.py app/kernel/tests/demo_video_fakes.py app/kernel/tests/test_demo_video_recorder.py
git commit -m "chore(tooling): add the demo recorder and a shared fake page" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
```

### Task 3: Pointer and key caps in the page; review sheets after every render

**Files:**
- Create: `scripts/demo_video/overlay.py`
- Create: `scripts/demo_video/review.py`
- Modify: `scripts/demo_video_cli.py:300-302` (init script), `:364-373` (after validation, before publish)
- Test: `app/kernel/tests/test_demo_video_cli.py`, `app/kernel/tests/test_demo_video_review.py` (new)

**Interfaces:**
- Produces:

```python
# scripts/demo_video/overlay.py
OVERLAY_SCRIPT: str    # JavaScript for page.add_init_script

# scripts/demo_video/review.py
OVERVIEW_TILE = (800, 450)
STRIP_TILE = (480, 270)
BOUNDARY_BEFORE_FRAMES = 15      # 0.5 s
BOUNDARY_AFTER_FRAMES = 30       # 1.0 s
STRIP_FPS = 10
ACTION_FRAMES = 8                # 5 fps over the first 1.6 s of a chapter

def overview_frames(props: VideoProps) -> list[tuple[str, int]]: ...     # (label, output frame): "intro" at intro_frames // 2; "<chapter id>" at start + 60 % of output length; "outro" at total_frames - outro_frames // 2
def chapter_starts(props: VideoProps) -> list[tuple[str, int]]: ...      # output frame where each chapter starts
def timing_table(props: VideoProps) -> str: ...                          # one line per chapter: live s, gap s (not shown), output s, characters, characters/s, camera; characters per second over the live seconds in this pull request
def write_sheets(ffmpeg: Path, rendered: Path, props: VideoProps, destination: Path) -> list[Path]: ...
```

`OVERLAY_SCRIPT` contract: runs only in the top frame and only once per document (`window.__nrrDemoOverlay`); installs on `DOMContentLoaded` when `document.body` does not exist yet; two fixed elements outside the app root, `#nrr-demo-pointer` and `#nrr-demo-keycap`, both `pointer-events: none` and a `z-index` above the app. The owner's NEUTRAL look is fixed: the pointer is a 24×24 CSS-pixel SVG arrow, fill `#1E1B16`, stroke `#F6F3ED` at 1.5 px, no shadow, its tip at the pointer position; the outer pointer translates without a transition, while the inner SVG pulses to scale 0.88 for 160 ms and returns over 80 ms. The key cap is bottom centre, 32 px from the bottom, paper background at 96 % opacity, ink text at 22 px sans, a 1 px ink border at 35 % opacity, 6 px radius and 6×10 px padding. The key cap shows the key's name for 900 ms on `keydown` of a named key (`key.length !== 1` or a modifier held); `Escape` reads `Esc`, standalone `Control` reads `Ctrl`, Shift is included in combinations, and printable characters with no modifier show nothing.

`write_sheets` runs, without a shell, `[<system ffmpeg>, …]` as `probe_video` runs Remotion's `ffprobe`, removes the destination directory first, verifies every output exists and is non-empty, and writes `overview.png` (the overview frames, `select` + `scale=800:450` + `tile=3x<rows>`), `chapter-<clip id>-<chapter id>.png` (one full-size frame per chapter, the overview frame), `boundary-<n>-<clip id>-<chapter id>.png` (16 frames at 10 fps from 0.5 s before to 1.0 s after each chapter start, `tile=4x4`) and `action-<n>-<clip id>-<chapter id>.png` (8 frames at 5 fps over each chapter's first 1.6 s, `tile=4x2`). No text is burned into the sheets; the table names the frames and qualifies each chapter as `<clip id>/<chapter id>`. The CLI resolves `ffmpeg` with `shutil.which("ffmpeg")`; Remotion's bundled binary cannot be used because it lacks `select`, `tile` and `fps`.

- [x] **Step 1: Apply the recorded NEUTRAL look**

Owner decision, 2026-11-28: thin dark arrow with a light outline, small key cap bottom centre,
ink on paper, unobtrusive. Use the exact values in the contract above; do not design a variant.

- [x] **Step 2: Write the failing tests**

```python
def test_init_script_installs_clock_pointer_and_key_cap() -> None:
    script = init_script("en")
    assert "toLocaleTimeString" in script
    assert script.endswith(OVERLAY_SCRIPT)

def test_overlay_never_takes_pointer_events() -> None:
    assert OVERLAY_SCRIPT.count("pointer-events:none") == 2
    assert "nrr-demo-pointer" in OVERLAY_SCRIPT and "nrr-demo-keycap" in OVERLAY_SCRIPT

def test_overview_frames_cover_intro_chapters_and_outro() -> None:
    …  # props: intro 120, chapters of 150 and 90 output frames, outro 120
    assert overview_frames(props) == [("intro", 60), ("a", 120 + 90), ("b", 270 + 54), ("outro", 480 - 60)]

def test_boundary_and_action_windows_straddle_each_chapter_start() -> None:
    …  # chapter_starts(props) == [("a", 120), ("b", 270)]

def test_write_sheets_uses_system_ffmpeg_without_a_shell(monkeypatch) -> None:
    …  # argv[0] == the resolved system ffmpeg; no shell keyword True; returns the four kinds of files in destination

def test_write_sheets_removes_stale_files_and_names_chapters_by_clip(monkeypatch) -> None:
    …  # a stale file is gone after the write; two clips reusing chapter id "a" produce distinct chapter paths

def test_failed_sheets_do_not_stop_publication(monkeypatch) -> None:
    …  # write_sheets raises OSError: the MP4 is still replaced, the notice names the MP4 to watch
```

- [x] **Step 3: Run them to verify they fail**

Run: `just test-file app/kernel/tests/test_demo_video_cli.py` and `just test-file app/kernel/tests/test_demo_video_review.py`
Expected: FAIL — no `init_script`, no `scripts.demo_video.review`.

- [x] **Step 4: Implement `overlay.py`, `review.py` and the CLI changes**

`init_script(locale) -> str` in the CLI returns the clock override followed by `OVERLAY_SCRIPT`; the capture loop calls `page.add_init_script(init_script(recipe.locale))`. In `produce`, after `validate_render`: `sheets_dir = Path(tempfile.gettempdir()) / "narrare-demo-video" / recipe.id`; resolve `ffmpeg = shutil.which("ffmpeg")`; when present, call `write_sheets(Path(ffmpeg), rendered, props, sheets_dir)`, print `review sheets: <dir>` and the timing table; when absent, print `review sheets skipped: system ffmpeg not found; install ffmpeg to produce sheets`. A `CalledProcessError` or `OSError` prints `review sheets skipped (…): watch <mp4>` on stderr and the run continues to publish.

- [x] **Step 5: Run the tests and the checks**

Run: `just test-file app/kernel/tests/test_demo_video_cli.py`, `just test-file app/kernel/tests/test_demo_video_review.py`, `just video-check`
Expected: PASS.

- [x] **Step 6: Prove the sheets on a real MP4**

Call `write_sheets` with the system `ffmpeg` against `assets/video/entity-interview.mp4` and the
current props. Expected: `overview.png`, every chapter/boundary/action sheet exists and is
non-empty; no `review sheets skipped` message. Record the command and output in the report.

- [x] **Step 7: Commit**

```bash
git add scripts/demo_video/overlay.py scripts/demo_video/review.py scripts/demo_video_cli.py app/kernel/tests/test_demo_video_cli.py app/kernel/tests/test_demo_video_review.py
git commit -m "chore(tooling): record pointer and key caps, and write review sheets" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
```

### Task 4: Port `writing_continuation` to the recorder

**Files:**
- Modify: `scripts/demo_video/packages/writing_continuation.py:97-215`
- Test: `app/kernel/tests/test_demo_video_writing_continuation.py` (its in-test fakes move to `demo_video_fakes.py`)

**Interfaces:**
- Consumes: `Recorder` (Task 2). Chapter ids and order stay `open, ask, review, accept, saved`; the copy stays as it is.

- [x] **Step 1: Rewrite the test on the shared fakes, and make it demand the new behaviour**

`test_capture_accepts_before_saved_and_returns_no_suggestions` keeps every assertion it has today except: `page.values["prompt"] == INSTRUCTION` must come from `press_sequentially` (assert an event `("type", "prompt", (INSTRUCTION, 45), t)` exists and no `fill` event does); the minimum **live** seconds replace the dwell minimums: `open` 2.9, `ask` 3.7, `review` 3.4, `accept` 3.3, `saved` 3.3, measured as `freeze_from - start`; `review.camera == "ease"` and `{c.camera for c in clip.chapters} == {"ease"}` (the ask hold is before the click and the API read-back is after the saved chapter, so no false navigation gap); seed `page.visible_delays["ghost-preview"] = 0.3` to model a realistic render wait; and `expect(prompt).to_have_value(INSTRUCTION)` is asserted by the package (the fake page records it).

- [x] **Step 2: Run it to verify it fails**

Run: `just test-file app/kernel/tests/test_demo_video_writing_continuation.py`
Expected: FAIL — the package still calls `fill`.

- [x] **Step 3: Port the package**

`Recorder(page, copy)` before `page.goto`; after the chapter toggle's assertions and `hold(0.3)`: `recorder.start()`. Then, in order:

- `chapter("open", prose)`: `hold(2.9)`
- `chapter("ask", prompt)`: `type_text(prompt, INSTRUCTION)`; `expect(prompt).to_have_value(INSTRUCTION)`; `hold(0.8)`; `click(continue_writing)`; `expect(ghost).to_be_visible()`
- `chapter("review", ghost)`: today's four expectations; the centring `evaluate`; `hold(3.4)`
- `chapter("accept", accepted, ready=accept, scroll=False)`: `press("Tab")` inside `page.expect_response(…)`; today's assertions; `hold(1.6)`; `click(focus_f9)`; the zen expectation and centring `evaluate`
- `chapter("saved", accepted, scroll=False)`: `hold(3.3)`
- the API read-back, unchanged, after the saved chapter so its latency falls into the final
  never-shown tail
- `return recorder.clip("writing_continuation")`

The closures `elapsed`, `begin`, `end`, `hold` and the `trim_before` bookkeeping go.

- [x] **Step 4: Run the tests**

Run: `just test-file app/kernel/tests/test_demo_video_writing_continuation.py`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add scripts/demo_video/packages/writing_continuation.py app/kernel/tests/test_demo_video_writing_continuation.py app/kernel/tests/demo_video_fakes.py
git commit -m "refactor(tooling): record writing continuation through the recorder" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
```

### Task 5: Port `first_start` to the recorder

**Files:**
- Modify: `scripts/demo_video/packages/first_start.py:75-218`
- Test: `app/kernel/tests/test_demo_video_first_start.py` (its in-test fakes move to `demo_video_fakes.py`)

**Interfaces:**
- Consumes: `Recorder` (Task 2). Chapter ids and order stay `welcome, basis, structure, ai_rules, provisioning, library`; the copy stays as it is.

- [x] **Step 1: Rewrite the tests on the shared fakes, and make them demand the new behaviour**

The action-trace test keeps its copy assertions and its six-chapter order. New: every chapter has `freeze_from` set; `freeze_from - start` is at least `welcome` 3.4 s, `basis` 3.8 s, `structure` 2.8 s, `ai_rules` 3.8 s, `provisioning` 4.3 s, `library` 4.4 s; `basis`, `structure`, `ai_rules`, `provisioning` and `library` have `camera == "cut"` (seed `page.visible_delays[<ready key>] = 0.7` for each destination); `trim_before` is about 0.3 s; chapters stay contiguous and end at `duration`; no focus is `None`. A test-only `Recorder` spy records every `(locator key, leaves)` call, and the fake removes the current chapter's focus box on each leaving click, so the exact five `leaves=True` flags and the pre-click snapshots are proven. Positive visibility expectations are recorded as events and asserted as an exact key set; URL, disabled, checked and value expectations are recorded and asserted as an exact ordered list. The `goto`-first assertion is paired with `first.start == 0.0` and does not claim more than it proves.

- [x] **Step 2: Run them to verify they fail**

Run: `just test-file app/kernel/tests/test_demo_video_first_start.py`
Expected: FAIL — chapters carry no `freeze_from`.

- [x] **Step 3: Port the package**

`Recorder(page, copy)` before `page.goto("/")`; after the English radio and `hold(0.3)`: `recorder.start()`. Then:

- `chapter("welcome", welcome)`: `hold(3.4)`; `click(dead_signal_link, leaves=True)`
- `chapter("basis", title, ready=basis)`: the URL and field assertions; `hold(3.8)`; `click(continue_step_2, leaves=True)`
- `chapter("structure", form, ready=structure)`: `click(typology)`; `expect(typology).to_be_checked()`; `click(form)`; `expect(form).to_be_checked()`; `hold(2.8)`; `click(continue_step_3, leaves=True)`
- `chapter("ai_rules", role, ready=rules)`: `click(role)`; `expect(role).to_be_checked()`; the slider value 3; `hold(3.8)`; `click(continue_step_4, leaves=True)` inside `page.expect_response(…)`
- `chapter("provisioning", provisioning, ready=provisioning)`: the URL and heading assertions; `Ready (100%)`; `hold(4.3)`; `click(back_to_library, leaves=True)`
- `chapter("library", book, ready=book)`: the URL, `The Bookshelf` and `Dead Signal` assertions; the two API checks; `hold(4.4)`
- `return recorder.clip("first_start")`

`locator.check()` becomes `click` plus `to_be_checked()`, so the pointer shows the choice.

- [x] **Step 4: Run the tests**

Run: `just test-file app/kernel/tests/test_demo_video_first_start.py`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add scripts/demo_video/packages/first_start.py app/kernel/tests/test_demo_video_first_start.py app/kernel/tests/demo_video_fakes.py
git commit -m "refactor(tooling): record first start through the recorder" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
```

### Task 5b: Cover the standalone renderer in dependency updates and audit

**Files:**
- Modify: `.github/dependabot.yml`
- Modify: `.github/workflows/nightly.yml`
- Modify: `.github/workflows/ci.yml`
- Modify: `docs/demos/README.md`
- Modify: `docs/architecture/github.md`

**Interfaces:** none; the root pnpm workspace stays unchanged.

- [x] **Step 1: Read the existing root npm updater and nightly audit**

Use the root entry's monthly schedule, 7/30-day cooldown, limit 5, `chore` + scope commit shape,
`dependencies`/`npm` labels, and `minor-patch` / `major-updates` groups verbatim for the new
`directory: /video` entry. Do not move `video/` into the root workspace.

- [x] **Step 2: Add the `/video` Dependabot entry**

A second `package-ecosystem: npm` entry with `directory: /video` and the same structure as the
root entry; a short comment explains that `video/` is a standalone workspace.

- [x] **Step 3: Extend the nightly audit and add an always-run renderer check**

After the root `pnpm audit --audit-level high` step, add:

```yaml
- name: pnpm audit (video renderer)
  # video/ is standalone, so the root audit never reads its lockfile.
  run: |
    test -f video/pnpm-workspace.yaml
    test -f video/pnpm-lock.yaml
    pnpm --dir video audit --audit-level high
```

In `ci.yml`, add a `video-check` job with `needs: changes`, the same non-review/non-release `if`
as `frontend`/`build`, `contents: read`, a 10-minute timeout, the pinned checkout, the composite
setup action with Python and Node enabled, a guard step that requires both
`video/pnpm-workspace.yaml` and `video/pnpm-lock.yaml`, `pnpm --dir video install --frozen-lockfile`,
and `just video-check`. Do not path-filter it: `ci-required` treats a skipped required job as a broken
graph, and a path-filtered required check is the pending-check trap the workflow already documents.
Update the nightly audit job header to name both pnpm lockfiles and the two pnpm audit runs.

Add `video-check` to `ci-required.needs`, its `VIDEO_CHECK` environment variable, the review-run
and release-PR owed-skip lists, and the normal required-success list. Update the aggregator's
comment to name the new gate.

- [x] **Step 4: Document the coverage and repair the CI page**

In `docs/demos/README.md`, keep the one-paragraph renderer coverage note and add that normal CI
runs install plus `just video-check` for the standalone workspace, and that both CI and the
nightly refuse to run when the standalone workspace or lockfile is missing. Clarify that
`just video-check` is optional in the local command list but required in normal CI events, and
say "no path filter" rather than "always-run" (review events and release PRs legitimately skip).

In `docs/architecture/github.md`: add the `video-check` job to the CI description, add an
`npm /video` Dependabot row with the same schedule/groups/cooldown, say the nightly audits both
lockfiles, and replace the stale "No docker" bullet with the accurate statement that docker has
an entry without cooldown and there is no devcontainers entry.

- [x] **Step 5: Verify**

Run `just check`, `just video-check`, `pnpm --dir video install --frozen-lockfile`,
`git diff --check`, parse the three YAML files, assert the `/video` updater and the nightly step,
assert `video-check` is in `ci-required`'s needs/env/all three gate lists and both the CI install
and nightly audit guard the standalone workspace and lockfile, run
`pnpm --dir video audit --audit-level high`, and run `zizmor --offline .github/workflows` when
available. Record the report's workspace-file concern as untested or correct it: the audit scope
comes from the lockfile, not from renaming the workspace settings file.

- [x] **Step 6: Commit**

```bash
git add .github/dependabot.yml .github/workflows/nightly.yml .github/workflows/ci.yml docs/demos/README.md docs/architecture/github.md
git commit -m "chore(ci): complete the standalone renderer dependency checks" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
```

### Task 6: Port `entity_interview` to the recorder

**Files:**
- Modify: `scripts/demo_video/packages/entity_interview.py:149-281`
- Test: `app/kernel/tests/test_demo_video_package.py` (its in-test fakes move to `demo_video_fakes.py`)

**Interfaces:**
- Consumes: `Recorder` (Task 2). Chapter ids and order stay `graph, start, answers, review, handover, saved`; the copy, the key-line syntax and the suggestion stay as they are. The answers are still entered with `fill` in this stage; visible typing arrives with stage 2's natural sentences.

- [x] **Step 1: Rewrite the tests on the shared fakes, and make them demand the new behaviour**

Keep the exact EN/FR copy assertions and the six-chapter order. New minimum live seconds (`freeze_from - start`): `graph` 3.8, `start` 3.4, `answers` 4.8, `review` 4.0, `handover` 3.6, `saved` 4.0. Keep: `handover.end == saved.start`, and the save click happens before `saved.start`. All six cameras must be `ease`: seed `page.visible_delays["entity-interview"] = 0.3` for the panel render and `page.visible_delays["entity-dossier"] = 0.7` for the save latency inside the saved chapter. A test-only Recorder spy pins the exact `(key, leaves)` list (only `entity-create-save` is True), and the fake removes the dialog box/visibility on that click so the pre-click focus snapshot is proven. Record the API read-back start and return timestamps; assert start exactly at the saved chapter's end and return at that end plus the modelled latency; independently pin the latency model to 0.7 s; explain the absolute-clock origin at the comparison; assert the dossier remains visible for the full 4.0 s hold. The outside new-entity click is in the never-shown tail, not a recorder action; do not claim its pointer glide is filmed.

- [x] **Step 2: Run them to verify they fail**

Run: `just test-file app/kernel/tests/test_demo_video_package.py`
Expected: FAIL — chapters carry no `freeze_from`.

- [x] **Step 3: Port the package**

`Recorder(page, copy["chapters"])` before `page.goto(…)`; after the two graph expectations and `hold(0.3)`: `recorder.start()`. Then:

- `chapter("graph")`: `hold(3.8)`
- `click(new_entity)` outside any chapter
- `chapter("start", proposal, ready=panel)`: `click(type_object)`; `hold(0.8)`; `hold(1.2)`; `click(start)`; `expect(proposal).to_be_visible()`
- `chapter("answers", proposal)`: for each of the three lines: the composer's `fill(text)` (unchanged), `hold(1.6)`, then `click(send)`; the proposal text expectation
- `chapter("review", transcript)`: the two scroll `evaluate` calls; `expect(save).to_be_enabled()`; `hold(4.0)`
- `chapter("handover", dialog, ready=save_button)`: `click(save)`; today's dialog assertions; `hold(3.6)`; `click(entity_create_save, leaves=True)`
- `chapter("saved", relation_list, ready=graph_page)`: `expect(dialog).not_to_be_visible()`; the dossier and relation-list assertions; `hold(4.0)`
- the API read-back and `entity_suggestion`, unchanged; `return recorder.clip("entity_interview", (suggestion,))`

- [x] **Step 4: Run the tests**

Run: `just test-file app/kernel/tests/test_demo_video_package.py`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add scripts/demo_video/packages/entity_interview.py app/kernel/tests/test_demo_video_package.py app/kernel/tests/demo_video_fakes.py
git commit -m "refactor(tooling): record the entity interview through the recorder" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
```

### Task 7: PR A exit — three real renders, the sheets read, the guide amended

**Files:**
- Modify: `docs/demos/README.md:31-39` (honesty paragraph), `:118-127` ("Add a feature")
- Regenerate: `assets/video/{writing-continuation,first-start,entity-interview}.mp4` and `.suggestions.json`
- Review fix round: `scripts/demo_video/packages/first_start.py`, `scripts/demo_video/packages/entity_interview.py`, `scripts/demo_video/recorder.py` (docstring only), `scripts/demo_video/alignment.py` (new), `scripts/demo_video_manifest.py`, `scripts/demo_video_cli.py`, their tests, and the two affected MP4s

- [x] **Step 1: Render the three recipes, one after the other**

Run: `just demo-video --recipe docs/demos/writing-continuation.json`, then `first-start.json`, then `entity-interview.json`
Expected: each prints `review sheets: <dir>`, the timing table and `wrote assets/video/<id>.mp4`.

- [x] **Step 2: Read every sheet**

For each film open `overview.png`, every `action-<n>-<id>.png` and every `boundary-<n>-<id>.png` and check:
1. The pointer is on the control when a chapter's first action happens, never before its pre-roll.
2. In `writing-continuation` the instruction is typed character by character and a key cap reads `Tab` at the accept.
3. No click misses: every chapter shows the state its assertions promised.
4. Chapters begin on a ready screen in the raw table. The recorder's approved rule marks `cut` only when the close-to-start gap exceeds 0.6 s; the old renderer ignores the field in this pull request, so `ease` on a fast real navigation is expected rather than a failure.
Record what you saw, frame by frame, in the SDD ledger.

- [x] **Step 3: Watch each MP4 once** for what sheets cannot show: pointer travel, key-cap timing, flicker.

- [x] **Step 4: Amend `docs/demos/README.md`**

Two paragraphs, nothing else in this pull request: after the stand-in disclosure, that the pointer and the key caps are recorded from the session's real pointer position and key events and nothing is drawn that did not happen; that review sheets require the system `ffmpeg` (Remotion's bundled binary lacks `select`, `tile` and `fps`) and that a missing ffmpeg skips sheets with a notice but never blocks the render or publishing the MP4 **for unmarked films; first-start's painted-frame alignment is a marked capture and fails loudly without ffmpeg rather than publishing a misleading film**; under "Add a feature", that `just demo-video` prints a review-sheets directory and that step 4 means opening its sheets before the film is trusted.

Add a short **Renderer licence** paragraph: Remotion 4.0.540 is used under the Free License; the product owner confirmed on 2026-11-28 that the project meets the free eligibility; authoritative terms: `https://github.com/remotion-dev/remotion/blob/main/LICENSE.md` (linked from Remotion's official licence page). The package's `SEE LICENSE IN LICENSE.md` is not an SPDX expression, so the required `dependency-review` check may fail as unresolved. That is an expected, consciously accepted deviation, not a reason to replace the renderer or buy a Company License. The actual PR check must be read before merge; if it fails only for this reason, record that result and the acceptance here. No PR exists yet, so the check is pending.

- [x] **Step 5: Run the checks of the whole pull request**

Run: `just video-check`, `just check`, `just test-file app/kernel/tests/test_demo_video_recorder.py`
Expected: PASS.

- [x] **Step 6: Commit and review**

```bash
git add assets/video
git commit -m "chore(tooling): re-render the demo films with visible operation" --trailer "Assisted-by: OpenCode (<model>)"
git add docs/demos/README.md
git commit -m "chore(docs): describe recorded overlays and review sheets" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -2
```

Then the independent review of the pull request's whole diff.

- [x] **Step 7: Close the real-render review findings**

The first review found two Important visual defects and three evidence/prose defects. Fix them in one scoped round:

1. `first_start/library` must start after the library has painted in the captured video, not when the previous provisioning page is still visible. Replace the fixed settle with a reference marker: wait on the content-bearing Dead Signal card, capture its bounding box plus `page.screenshot()` bytes, and attach a non-serialized `PaintMarker(chapter_id="library", png=..., crop=...)` to the returned `Clip`. After `video.save_as()` and before `build_video_props()`, align the clip against the raw WebM with system `ffmpeg` + Pillow: decode `[nominal_start - 0.5 s, nominal_start + 1.5 s]`, compare the marker crop to each frame at/after the nominal start, and move the chapter start to the first matching frame. Move the previous chapter's `end` with it, keep `freeze_from` and the final `end`, recompute the last camera from the new gap, clear the marker, and fail loudly when no frame matches. No OpenCV/numpy dependency, parallel screencast, rAF or fixed settle. Add pure alignment tests plus CLI wiring tests. Re-render `first-start` at least three times and prove every `boundary-6-first_start-library.png` starts on the painted library with no blank/partial head. Missing system ffmpeg must fail a marked capture rather than publish a misleading film; update the README's optional-ffmpeg wording accordingly.
2. `entity_interview/answers` must show the panel containing the composer and Send interactions, not crop to the proposal card. Add a failing focus assertion for the panel, change the chapter focus to the panel, re-render `entity-interview`, and prove the action/boundary sheets show the composer, pointer and all three sends.
3. Correct `task-7-report.md`: the pointer-on-chip frame is `frames/first/c6.3.png`, not the blank `clicks/first-start-6.55.png`; replace the claim that every chapter starts ready with the library-head finding and its fix evidence; point the accepted library proof to §14 rather than the rejected §10 settle; narrow the entity `boundary-3` claim to the camera ease (the composer is visible after the pre-roll, while the action/send frames prove the interactions); state that `start-tile-run*.png` are resized copies of boundary tile 6, not independent extractions.
4. Change the README's missing-ffmpeg sentence to "never blocks the render or publishing the MP4."
5. Correct both recorder docstrings (module and `Recorder` class) so they say `freeze_from` marks the close and the contiguous source can contain navigation footage; do not claim the current renderer never shows the tail or gap.

Run the two affected package tests, the recorder tests, `just video-check`, `just check`, both affected renders, full MP4 decodes, sheet/frame re-review and `git diff --check`. Commit code/tests, regenerated assets and docs separately with hidden types and the required trailer. The welcome-caption overlap remains Task 10's keep-clear placement concern; the navigation tail itself remains Task 8's freeze concern. Neither is mislabeled as a Task 7 readiness failure.

### Task 8: The timeline contract — reading time, holds, freeze; renderer windows

One seam across Python and TypeScript: the lengths Python computes are the lengths the renderer shows, so both land in one commit or `validate_render` fails between them.

**Files:**
- Modify: `scripts/demo_video_manifest.py:135-144` (`PlacedChapter`), `:291-306`, `:309-381`, `:447-455`
- Modify: `scripts/demo_video/review.py` (output-window sheet starts and held/gap table)
- Modify: `scripts/demo_video/alignment.py`, `scripts/demo_video/packages/first_start.py`, `scripts/demo_video/packages/entity_interview.py`, `scripts/demo_video/recorder.py` (pre-review paint/close fixes)
- Modify: `video/src/types.ts`, `video/src/camera.ts`, `video/src/DemoVideo.tsx:184-219` (`ClipScene`), `:233-242`
- Create: `video/src/timeline.ts`
- Test: `app/kernel/tests/test_demo_video_manifest.py`, `app/kernel/tests/test_demo_video_review.py`, `app/kernel/tests/test_demo_video_alignment.py`, `app/kernel/tests/test_demo_video_first_start.py`, `app/kernel/tests/test_demo_video_package.py`, `app/kernel/tests/test_demo_video_recorder.py`, `app/kernel/tests/test_demo_video_cli.py`, `video/src/timeline.test.ts`, `video/src/camera.test.ts`

**Interfaces:**
- Produces (Python):

```python
READING_CHARS_PER_SECOND = 15
LOOK_SECONDS = 0.8
MAX_HOLD_SECONDS = 3.0
TITLE_MAX_CHARS = 32
CAPTION_MAX_CHARS = 90

def reading_frames(title: str, caption: str, fps: int) -> int: ...   # ceil((len(title) + len(caption)) / 15 * fps + 0.8 * fps)
def hold_frames(live_frames: int, need_frames: int) -> int: ...       # max(0, need - live)
```

`PlacedChapter`: `live_frames`, `hold_frames`, `gap_frames`, `duration_frames = live_frames + hold_frames`. `PlacedClip.duration_frames` is the sum of its chapters' output lengths. JSON keys per chapter: `localStartFrame`, `liveFrames`, `holdFrames`, `gapFrames`, `durationFrames`, `focus`, `keepClear`, `camera`. `Clip.paint_markers` remains capture-only reference data and is never serialized.

- Produces (TypeScript):

```ts
// video/src/types.ts
export type DemoCameraMode = "ease" | "cut";
export type DemoChapter = {id: string; title: string; caption: string; focus: DemoFocus | null; keepClear: DemoFocus | null; camera: DemoCameraMode; localStartFrame: number; liveFrames: number; holdFrames: number; gapFrames: number; durationFrames: number;};

// video/src/timeline.ts
export type ChapterWindow = {index: number; from: number; duration: number; live: number; hold: number};
export function chapterWindows(clip: DemoClip): ChapterWindow[]: ...            // from = running sum of liveFrames + holdFrames
export function sourceOffset(window: ChapterWindow, frame: number): number: ... // Math.min(frame, window.live - 1)
```

- [ ] **Step 1: Write the failing Python tests**

```python
def test_reading_frames_follow_the_rule() -> None:
    assert reading_frames("You decide", "Tab accepts the ghost: now it is manuscript.", 30) == 134   # 55 characters
    assert reading_frames("T", "", 30) == 26                                                     # 1 character: 2 frames + 24

def test_a_short_recording_is_held_and_a_long_one_is_not_cut() -> None:
    assert hold_frames(90, 134) == 44
    assert hold_frames(200, 134) == 0

def test_hold_beyond_three_seconds_or_the_live_part_is_refused() -> None:
    …  # live 30 frames, need 134: TimelineError, match="shorten the caption or let the moment last longer"

def test_caption_limits_are_enforced() -> None:
    …  # 33-character title and 91-character caption: TimelineError naming the chapter

def test_chapter_closed_within_a_frame_is_refused() -> None:
    …  # freeze_from == start: TimelineError, match="shorter than one frame"

def test_clip_length_is_the_sum_of_output_lengths() -> None:
    …  # chapters with live 80 and 90 frames and captions needing 134 and 100: durations 134 and 110; clip.duration_frames == 244; total_frames == 60 + 244 + 90

def test_gap_frames_are_the_raw_tail_after_the_close() -> None:
    …  # chapter end 2.0 s, freeze_from 1.6 s at 30 fps: gap_frames == 12; freeze_from == end: gap_frames == 0; JSON key gapFrames is emitted
```

Adapt the existing frame-math tests to the rule: where they pinned a chapter's raw length, they now pin `live + hold`.

- [ ] **Step 2: Write the failing TypeScript tests**

```ts
test("windows are contiguous and add up to the clip", () => {
  …  // chapters {live: 60, hold: 74} and {live: 90, hold: 10}: windows [{from: 0, duration: 134}, {from: 134, duration: 100}]; sum == clip.durationFrames
});
test("a hold keeps showing the last live frame", () => {
  expect(sourceOffset({index: 0, from: 0, duration: 134, live: 60, hold: 74}, 59)).toBe(59);
  expect(sourceOffset({index: 0, from: 0, duration: 134, live: 60, hold: 74}, 133)).toBe(59);
});
```

- [ ] **Step 3: Run them to verify they fail**

Run: `just test-file app/kernel/tests/test_demo_video_manifest.py`; `pnpm --dir video exec vitest run src/timeline.test.ts`
Expected: FAIL.

- [ ] **Step 4: Implement the Python side**

In `build_video_props`, per chapter: reject a title over 32 or a caption over 90 characters; `live_frames` as in Task 1, refused when below one frame; `hold = hold_frames(live_frames, reading_frames(title, caption, fps))`, refused when `hold > min(round(MAX_HOLD_SECONDS * fps), live_frames)` with `TimelineError(f"chapter {id!r} is live for {live:.1f}s but its caption needs {need:.1f}s: shorten the caption or let the moment last longer")`; `gap_frames = local_end - round(freeze_from * fps)` when `freeze_from` is set, else 0; `duration_frames = live + hold`. The clip's length is the sum; `cursor` advances by it. The writer emits `gapFrames`; the renderer carries but does not use it.

- [ ] **Step 5: Implement the renderer side**

`types.ts` as above. `camera.ts` gains `chapterCamera(chapter, previous, localFrame, width, height)`: the eased camera between the previous chapter's target (the full frame for the first chapter) and this chapter's, over 18 frames; `cameraForFrame` keeps its signature by locating the window and delegating. `DemoVideo.tsx`'s `ClipScene` renders, per chapter, a `<Sequence from={window.from} durationInFrames={window.duration} name={chapter.title}>` holding `<Freeze frame={sourceOffset(window, frame)} active={frame >= window.live}>` — `frame` is the sequence-local frame — around the camera layer and its `<Video src={staticFile(clip.src)} trimBefore={clip.trimBeforeFrames + chapter.localStartFrame} … />`, followed by that chapter's caption.

- [ ] **Step 6: Run the tests and the checks**

Run: `just test-file app/kernel/tests/test_demo_video_manifest.py`; `pnpm --dir video exec vitest run src/timeline.test.ts src/camera.test.ts`; `just video-check`
Expected: PASS.

- [ ] **Step 7: Prove it on a real render**

Run: `just demo-video --recipe docs/demos/writing-continuation.json`, then `just demo-video --recipe docs/demos/first-start.json`
Expected: both runs pass `validate_render`; the timing table shows a `held` column; every `boundary-<n>-<id>.png` in both films shows the previous chapter's last live frame up to the cut and a ready screen after it — no blank page. `boundary-6-first_start-library.png` must start on the painted shelf, not the route shell. These renders are proof only: record their tables/sheets in the report, then restore generated assets so Task 12 owns the final film commits.

- [ ] **Step 8: Commit**

```bash
git add scripts/demo_video_manifest.py scripts/demo_video/review.py scripts/demo_video/alignment.py scripts/demo_video/packages/first_start.py scripts/demo_video/packages/entity_interview.py scripts/demo_video/recorder.py video/src/types.ts video/src/timeline.ts video/src/timeline.test.ts video/src/DemoVideo.tsx video/src/camera.ts video/src/camera.test.ts app/kernel/tests/test_demo_video_manifest.py app/kernel/tests/test_demo_video_review.py app/kernel/tests/test_demo_video_alignment.py app/kernel/tests/test_demo_video_first_start.py app/kernel/tests/test_demo_video_package.py app/kernel/tests/test_demo_video_recorder.py app/kernel/tests/test_demo_video_cli.py
git commit -m "chore(tooling): hold each demo chapter until its caption is read" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
```

- [ ] **Step 9: Close the real-render paint and hold findings before review**

The first proof run exposed two correctness gaps. Fix both in one pre-review round:

1. Raise `first_start/library`'s recorded hold from 4.4 s to 5.0 s so a 0.5 s paint alignment cannot push the required hold past 3.0 s. Pin the actual `live ≈ 4.5 s`, `need = 7.1 s`, `hold ≈ 2.6 s` case in a test.
2. Generalize `align_marked_clip` beyond the last chapter. Add an `ai_rules` paint marker captured from the target role card before the chapter; align a middle chapter by moving its start and the previous chapter's end only, leaving its `end`, `freeze_from` and all later chapters untouched. Pin contiguity and camera recomputation in alignment tests.
3. Re-render first-start at least three times. Every run must pass `validate_render`; `boundary-4-first_start-ai_rules.png` and `boundary-6-first_start-library.png` must both start on painted content, with no shell/blank head. Restore proof assets afterward.

Run the affected package/alignment/manifest/CLI tests, `just video-check`, `just check` and `git diff --check`. Commit with a hidden tooling type and the required trailer.

- [ ] **Step 10: Close the review's outgoing-frame and evidence findings**

The task review approved the timeline contract but found one Important capture-close defect and four Minors. Fix all now:

1. A `leaves=True` navigation click must close its chapter at the click timestamp, not 0.15 s later. Add recorder tests pinning leaving-click close == click time and non-leaving close == click + 0.15 s. Add 0.15 s to each package hold immediately before a leaving click so the existing visible-action live minima stay unchanged; update the exact hold pins rather than lowering them. Because the captured click frame can itself be blank, extend `PaintMarker` with an `incoming | outgoing` edge. Capture an outgoing content crop before each leaving click and align `freeze_from` to the last matching raw frame at or before the click. Outgoing alignment changes only `freeze_from`; incoming alignment still changes start/previous end. Accept one incoming and one outgoing marker per chapter, validate each edge sequence, and increase pre-click holds if the real aligned live time would otherwise fall below the existing minima.
2. Change `timing_table.characters_per_s` to output seconds now; Task 12 keeps and re-verifies it.
3. Replace the substring-based marker serialization test with an exact serialized-key assertion.
4. Add a camera test proving a hold does not move or re-trigger the camera after the pre-roll.
5. Correct the Task 8 report: `review.py` is in scope; §8's fixed concerns are historical; §9.5 must not claim the outgoing frame is painted when it was the navigation frame; §1/§8 must not say characters/s uses live seconds after §10; cite the actual `/tmp/opencode/step11/r{1,2,3}/render.log` paths. Describe the new outgoing-marker alignment and final proof without treating `starts-and-holds.png` as outgoing-hold evidence.
6. The first-start proof also exposed incoming paint lag at `provisioning`. Allow adjacent paint markers when they arrive in chapter order: a later marker may move the earlier marked chapter's `end`, which only extends its raw gap; `freeze_from`, output length and later chapters remain valid. Add content markers for all five setup destinations (`basis`, `structure`, `ai_rules`, `provisioning`, `library`) and pin an adjacent-chain alignment test. Re-render first-start three times and entity-interview once. Every boundary strip in both films must be free of blank/half-loaded tiles, including outgoing holds and every incoming setup head. Restore proof assets.

Run recorder/package/alignment/manifest/review/CLI tests, camera/timeline tests, `just video-check`, `just check` and `git diff --check`. Commit with a hidden tooling type and the required trailer.

- [ ] **Step 11: Close the residual alignment hardening findings**

The round-2 re-review found no new Critical/Important breakage but four latent Minor gaps. Close them now:

1. Replace the first-start outgoing wordmark-only sentinel with a fixed viewport crop that includes both chrome and visible page content, so a future header-first shell cannot match. Keep the entity dialog's content crop.
2. Clamp the outgoing search window to `chapter.start`, so a short chapter can never match the previous chapter.
3. Validate `PaintMarker.edge` at runtime with a named `CaptureError`, not a raw `KeyError`.
4. Carry each marked chapter's minimum live seconds on its marker and re-assert it after all alignment; a large shift must fail rather than silently ship a too-short chapter.
5. Correct the remaining report drift: mark §11.6 historical, cite the six `action-*.png` strips instead of nonexistent `actions.png`, and describe the fixed viewport crop accurately.
6. Re-render first-start three times and entity-interview once. Every incoming head and outgoing hold must remain painted, all aligned live minima must pass, and proof assets must be restored.

Run all demo-video Python tests, timeline/camera tests, `just video-check`, `just check` and `git diff --check`. Commit with a hidden tooling type and the required trailer.

- [ ] **Step 12: Bound the Playwright shutdown hang**

A real entity capture stalled for 30 minutes between package return and `video.save_as`: the raw WebM was complete, but `context.close()` never returned. The trigger did not reproduce in one instrumented run; normal close takes ~1.6 s and save ~0.07 s. Add a fail-fast shutdown watchdog rather than another blind retry:

1. Close the page explicitly before the context, and log the package, stage, page URL, browser connection state and video path before each shutdown step.
2. Wrap `page.close`, `context.close` and `video.save_as` individually with a 60 s watchdog. On expiry, print the current stage, dump all thread stacks, and exit the process with code 124 so a Chromium/CDP stall cannot hang the session indefinitely.
3. Write a subprocess test that a hung shutdown exits 124 with the stage and stack dump, plus a success test that the watchdog is cancelled. Pin page→context→video ordering in the CLI fake.
4. Run one controlled entity capture with the stage logs; do not repeat it to chase the non-reproduced trigger. Record normal timings and the watchdog evidence in the report.

Run CLI/demo-video tests, `just video-check`, `just check` and `git diff --check`. Commit with a hidden tooling type and the required trailer.

- [ ] **Step 13: Reconcile the alignment floor and harden the remaining shutdown edges**

The round-3 re-review found one Important regression and several residual Minor gaps. Fix all now:

1. Keep the library's recorded hold/minimum at 5.0 s, but set its post-alignment `min_live` floor to the accepted 4.5 s (0.5 s paint lag). Add a test proving a 0.5 s shift passes and a larger shift fails; do not weaken the package's 5.0 s recorded-live test.
2. Replace the structure outgoing top-60% crop with a less scroll/hover-sensitive fixed band (header plus stable content). Keep `MATCH_MAD=8.0`; measure clear margin below it in three real renders rather than raising the global threshold.
3. Extend the shutdown watchdog to `browser.close()` and `playwright.stop()`, and strengthen the CLI test so every shutdown call is proven inside its stage watchdog. Log raw video path and destination separately.
4. Correct report wording: page/app chrome, marker-floor tolerance, actual no-orphan evidence, and the outgoing reference-crop description.
5. Re-render first-start three times and entity-interview once. Every head/hold stays painted, library 0.5 s alignment remains valid, structure MAD has margin, all shutdown stages are bounded, and assets are restored.

Run all demo-video Python tests, timeline/camera tests, `just video-check`, `just check` and `git diff --check`. Commit with a hidden tooling type and the required trailer.

### Task 9: Camera — cut after navigation, still during action, edge snap

**Files:**
- Modify: `video/src/camera.ts`, `video/src/DemoVideo.tsx`
- Test: `video/src/camera.test.ts`

**Interfaces:**
- Consumes: `DemoChapter.camera` and `chapterCamera` (Task 8).
- Produces:

```ts
export const EDGE_SNAP_FRACTION = 0.06;
export function snapToPageEdges(camera: Camera, width: number, height: number): Camera: ...
```

- [ ] **Step 1: Write the failing tests**

```ts
test("a chapter that cuts starts on its target", () => {
  …  // camera "cut", local frame 0: equals targetFor(focus)
});
test("the camera is still from the end of the pre-roll", () => {
  …  // camera "ease": chapterCamera at local frame 18 deep-equals the value at local frame 60
});
test("a sliver of the page edge is pulled flush", () => {
  // The page scales around its centre, so flush is ±width*(scale-1)/2; the
  // original x = 0 / -width*(scale-1) examples assumed a top-left origin.
  expect(snapToPageEdges({scale: 1.2, x: 172, y: 78}, 1920, 1080)).toEqual({scale: 1.2, x: 192, y: 108});
  expect(snapToPageEdges({scale: 1.2, x: -20, y: 0}, 1920, 1080)).toEqual({scale: 1.2, x: -20, y: 0});   // 176.7 px/143.3 px margins: nothing to snap
});
```

The five existing `cameraForFrame` cases stay, values unchanged.

- [ ] **Step 2: Run them to verify they fail**

Run: `pnpm --dir video exec vitest run src/camera.test.ts`
Expected: FAIL on the three new cases.

- [ ] **Step 3: Implement**

`chapterCamera` returns the target at once when `chapter.camera === "cut"`; `"ease"` keeps the cubic ease. `snapToPageEdges`: the page scales around `center center`, so the visible region is `left = (width*(scale-1)/2 - x)/scale`, `right = left + width/scale` (and `top`/`bottom` likewise). A side that begins or ends within 6 % of the viewport's edge is set flush — `x = ±width*(scale-1)/2` for left/right, `y = ±height*(scale-1)/2` for top/bottom — applied after the clamps. (The top-left `x = 0` / `-width*(scale-1)` arithmetic would not be flush for this renderer; see the ruling in `progress.md`.) `DemoVideo.tsx` applies `snapToPageEdges` to the camera returned for each frame before rendering the page layer.

- [ ] **Step 4: Run the tests and prove it on a render**

Run: `pnpm --dir video exec vitest run src/camera.test.ts`; `just video-check`; `just demo-video --recipe docs/demos/first-start.json`
Expected: PASS; in the sheets no heading or button is half-cut at a frame edge inside the focused block and no header sliver shows. The current first-start captures include real `camera: cut` chapters (notably `provisioning`, and `structure` in some runs), so the render must exercise the cut branch: each cut chapter's first frame equals its target camera. Record the timing rows and boundary proof. If a particular run has no cut chapter, say so and keep the unit test as the cut proof; do not invent a delay. This render is proof only; restore generated assets afterward so Task 12 owns final films.

- [ ] **Step 5: Commit**

```bash
git add video/src/camera.ts video/src/camera.test.ts video/src/DemoVideo.tsx
git commit -m "chore(tooling): cut after navigation and snap the demo camera to page edges" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
```

### Task 10: Caption — keep-clear corner, size, no badge

**Files:**
- Create: `video/src/placement.ts`
- Modify: `video/src/DemoVideo.tsx:131-182` (`ChapterCaption`, `ClipContext`), `:206`
- Test: `video/src/placement.test.ts` (new)

**Interfaces:**
- Produces:

```ts
export type Corner = "bottom-left" | "bottom-right" | "top-right" | "top-left";
export const CAPTION_MARGIN = 40;
export const CAPTION_MAX_WIDTH = 600;
export const KEEP_CLEAR_PADDING = 16;
export function estimateCaptionHeight(caption: string): number: ...                       // 84 + 42 * max(1, ceil(length / 26))
export function keepClearScreenRect(keepClear: DemoFocus, camera: Camera, width: number, height: number): Rect: ...
export function captionCorner(keepClear: DemoFocus | null, camera: Camera, caption: string, width: number, height: number): Corner: ...
export function captionInset(corner: Corner): {left?: number; top?: number; right?: number; bottom?: number}: ...
```

- [ ] **Step 1: Write the failing tests**

```ts
test("the height estimate counts lines of 26 characters", () => {
  expect(estimateCaptionHeight("")).toBe(158);
  expect(estimateCaptionHeight("x".repeat(26))).toBe(158);
  expect(estimateCaptionHeight("x".repeat(27))).toBe(200);
});
test("a subject in the lower left sends the caption to the lower right", () => {
  expect(captionCorner({x: 0.1, y: 0.6, width: 0.3, height: 0.3}, {scale: 1, x: 0, y: 0}, "c".repeat(60), 1920, 1080)).toBe("bottom-right");
});
test("no subject, or one that fills the frame, keeps the lower left", () => {
  expect(captionCorner(null, {scale: 1, x: 0, y: 0}, "c", 1920, 1080)).toBe("bottom-left");
  expect(captionCorner({x: 0, y: 0, width: 1, height: 1}, {scale: 1, x: 0, y: 0}, "c", 1920, 1080)).toBe("bottom-left");
});
test("the subject's screen rectangle follows the camera", () => {
  …  // focus {0.5, 0.5, 0.2, 0.2}, camera {1.5, 0, 0}: left == 960 + (960 - 960) * 1.5, width == 0.2 * 1920 * 1.5
});
```

- [ ] **Step 2: Run them to verify they fail**

Run: `pnpm --dir video exec vitest run src/placement.test.ts`
Expected: FAIL — no module.

- [ ] **Step 3: Implement**

`placement.ts`: the screen rectangle maps a page point `p` to `width / 2 + (p - width / 2) * scale + camera.x` (and `y` likewise); `captionCorner` takes the first corner whose box — `estimateCaptionHeight` high, up to 600 wide, 40 px from its edges — does not intersect the keep-clear rectangle grown by 16 px; `bottom-left` when none fits. `DemoVideo.tsx`: `ChapterCaption` uses `chapter.keepClear ?? chapter.focus`, the chapter's target camera, the corner and the new sizes (index 16, title 40, caption 32 with line height 1.3, `maxWidth: 600`); `ClipContext` is deleted.

- [ ] **Step 4: Run the tests and prove it on a render**

Run: `pnpm --dir video exec vitest run src/placement.test.ts`; `just video-check`; `just demo-video --recipe docs/demos/entity-interview.json`
Expected: PASS; on `overview.png` no caption touches its chapter's subject and no title badge sits in the top-left. `handover` is the documented fallback: its dialog blocks all four corners, so the caption stays bottom-left over the dialog.

- [ ] **Step 5: Commit**

```bash
git add video/src/placement.ts video/src/placement.test.ts video/src/DemoVideo.tsx
git commit -m "chore(tooling): place demo captions clear of their subject" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
```

### Task 11: Cards and recipe shape

**Files:**
- Modify: `scripts/demo_video_manifest.py:41-61` (`OutroCopy`, `Recipe`), `:191-249` (`_outro`, `_recipe`), `:309-381`
- Modify: `docs/demos/entity-interview.json`, `docs/demos/first-start.json`, `docs/demos/writing-continuation.json`
- Modify: `video/src/types.ts`, `video/src/copy.ts`, `video/src/Root.tsx`, `video/src/DemoVideo.tsx` (`Intro`, `Outro`, `DemoVideo`)
- Test: `app/kernel/tests/test_demo_video_manifest.py`, `video/src/copy.test.ts`

**Interfaces:**
- Produces: `Recipe` without `subtitle`; `OutroCopy(title: str)`; `INTRO_EYEBROW_MAX_CHARS = 45`, `CARD_TITLE_MAX_CHARS = 30`; defaults `intro_frames=120`, `outro_frames=120`; `DemoOutro = {title: string}`; `DemoVideoProps` without `subtitle`.

- [ ] **Step 1: Write the failing tests**

Python:

```python
def test_recipe_rejects_subtitle_and_outro_body() -> None:
    …  # a recipe with "subtitle": RecipeError, match="unknown recipe fields: subtitle"; an outro with "body": RecipeError, match="unknown outro fields: body"

def test_recipe_rejects_titles_over_thirty_characters() -> None:
    …  # a 31-character film title: RecipeError, match="title"; a 31-character outro title: RecipeError, match="outro title"

def test_cards_last_120_frames_by_default() -> None:
    …  # build_video_props without card arguments: intro_frames == 120 and outro_frames == 120

def test_bundled_writing_recipe_keeps_only_the_final_say_title() -> None:
    …  # load_recipe(ROOT / "docs/demos/writing-continuation.json"); outro == OutroCopy(title="You keep the final say."); a leftover body would make load_recipe raise
```

TypeScript (`copy.test.ts`):

```ts
test("the series line names Narrare and its difference in every locale", () => {
  expect(introCopy("en")).toBe("Narrare · Local-first, AI-assisted writing");
  for (const line of Object.values(INTRO_COPY_LINES)) expect(line.length).toBeLessThanOrEqual(45);
});
test("a recipe overrides the outro title and keeps eyebrow and footer", () => { … });   // replaces today's title-and-body case
```

- [ ] **Step 2: Run them to verify they fail**

Run: `just test-file app/kernel/tests/test_demo_video_manifest.py`; `pnpm --dir video exec vitest run src/copy.test.ts`
Expected: FAIL.

- [ ] **Step 3: Implement**

Python: drop `subtitle` from `Recipe`, `_recipe`'s allowed set and `VideoProps`; `OutroCopy` keeps `title` only; `_recipe` refuses a film title over 30 characters and `_outro` an outro title over 30 (`RecipeError`); `build_video_props` defaults to 120 and 120. The three recipes lose `subtitle` and `outro.body`. TypeScript: `INTRO_COPY` becomes `Narrare · Local-first, AI-assisted writing` (en), `Narrare · Lokales, KI-gestütztes Schreiben` (de), `Narrare · Écriture locale assistée par IA` (fr), exported as `INTRO_COPY_LINES` as well; `COPY` loses `body`; `resolvedOutro` overrides `title` only; `Intro` renders eyebrow and title; `Outro` renders eyebrow, title and footer; `Root.tsx` defaults: `introFrames: 120`, `outroFrames: 120`, `totalFrames: 240`, no `subtitle`.

- [ ] **Step 4: Run the tests and prove it on a render**

Run: the two test commands; `just video-check`; `just test-file app/kernel/tests/test_demo_video_writing_continuation.py`, `just test-file app/kernel/tests/test_demo_video_first_start.py`, `just test-file app/kernel/tests/test_demo_video_package.py` (their `Recipe(...)` builders lose `subtitle`)
Then: `just demo-video --recipe docs/demos/writing-continuation.json`
Expected: PASS; the intro shows the series line and the title for 4 s, the outro the claim and the disclosure for 4 s.

- [ ] **Step 5: Commit**

```bash
git add scripts/demo_video_manifest.py docs/demos video/src app/kernel/tests/test_demo_video_manifest.py app/kernel/tests/test_demo_video_writing_continuation.py app/kernel/tests/test_demo_video_first_start.py app/kernel/tests/test_demo_video_package.py
git commit -m "chore(tooling): four-second demo cards without subtitle and body" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -1
```

### Task 12: Holds that satisfy the reading rule; PR B exit

**Files:**
- Modify: `scripts/demo_video/packages/{writing_continuation,first_start,entity_interview}.py` (hold values only), `scripts/demo_video/review.py` (table columns)
- Modify: `docs/demos/README.md` (the guide)
- Regenerate: `assets/video/*.mp4` and `.suggestions.json`
- Test: the three package tests

**Interfaces:**
- Consumes: Tasks 4–6 and 8–11.

- [ ] **Step 1: Extend the timing table**

`timing_table` columns: `chapter`, `live_s`, `held_s`, `gap_s`, `output_s`, `characters`, `characters_per_s`, `camera`, with the chapter cell qualified as `<clip id>/<chapter id>`, `held_s = hold_frames / fps`, `gap_s = gap_frames / fps` (the raw tail that is not shown), `output_s = duration_frames / fps`, and `characters_per_s` over the output length. Task 8 implements the output denominator; Task 12 keeps it and re-verifies the real tables. Test: a props with one chapter of 90 live, 44 held and 12 gap frames and 55 characters prints `3.0`, `1.5`, `0.4`, `4.5` and `12` in that row.

- [ ] **Step 2: Set the holds**

With the old copy the rule asks for these minimum recorded live seconds before post-capture paint alignment; Tasks 4–6 already hold them: `writing`: open 2.9, ask 3.7, review 3.4, accept 3.3, saved 3.3. `first-start`: welcome 3.55, basis 3.95, structure 2.95, ai_rules 3.95, provisioning 4.45, library 5.0. `entity`: graph 3.8, start 3.4, answers 4.8, review 4.0, handover 3.75, saved 4.0. Run the three package tests: each ends with `build_video_props(recipe, (clip,))` passing and, for every placed chapter, `hold_frames <= min(90, live_frames)`. The aligned first-start library can lose 0.1–0.5 s of live source to the measured paint offset and has a post-alignment floor of 4.5 s; judge the final film by that floor, output length, hold limit and the real-render audit, not by the pre-alignment 5.0 s package minimum. Raise a recorded hold where a test or a render says otherwise; never shorten a caption here.

- [ ] **Step 3: Render the three recipes and read everything**

Run: the three `just demo-video --recipe …` commands, one after the other.
Expected per film, read from the table and the sheets:
1. No chapter above 15 characters/s; no hold above 3 s.
2. No blank or half-loaded frame in any boundary strip.
3. The caption box does not touch the chapter's keep-clear rectangle in any `chapter-<id>.png`, except the entity `handover`, where every corner is blocked and bottom-left stays by design.
4. The pointer is on the control in every action strip; typed text is readable; the key cap shows `Tab`.
5. Nothing is half-cut at a frame edge inside the focused block.
6. The last chapter of each film is live for at least 2 s.
7. `docs/demos/writing-continuation.json` has no `outro.body`; the rendered outro contains only
   the eyebrow, `You keep the final say.` and the stand-in disclosure, and no frame contains
   `Nothing is saved until you review and approve it.`
Record each item per film in the SDD ledger.

- [ ] **Step 4: Watch each MP4 once.**

- [ ] **Step 5: Rewrite `docs/demos/README.md`**

It stays the tool's authority and now says: the films are made for first-time viewers; the reading rule with its numbers and the error it raises; chapters start when their screen is ready and freeze at their close; the recorder and its pre-rolls; pointer, typing and key caps recorded from real input; review sheets require system `ffmpeg` and what to look for in each; the recipe without `subtitle` and with an outro `title` only; intro and outro of 4 s.

- [ ] **Step 6: Run the checks of the whole pull request**

Run: `just video-check`, `just check`, `just test-file app/kernel/tests/test_demo_video_manifest.py`, `just test-file app/kernel/tests/test_demo_video_cli.py`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add scripts/demo_video docs/demos assets/video app/kernel/tests
git commit -m "chore(tooling): pace the ported demo packages to the reading rule" --trailer "Assisted-by: OpenCode (<model>)"
git commit -m "chore(docs): describe the demo-video rules for first-time viewers" --trailer "Assisted-by: OpenCode (<model>)"
git log --oneline -2
```

- [ ] **Step 8: Open the follow-up issue the spec names**

`gh issue create --label follow-up --label "area: kernel" --title "Fake consistency provider reports scene headings as contradictions" --body-file <file>`; the body names `_findings_answer` in `app/kernel/llm/fake.py`, the two findings it returns on `dead-signal`, and that a consistency-check film depends on it. Filed under the wave's index issue when there is one, as `AGENTS.md` prescribes.

- [ ] **Step 9: Whole-branch review**

The independent review of PR B's whole diff; every finding is fixed before the merge.

## Self-review

- **Spec coverage:** A1 → Task 8; A2 → Tasks 2 and 8; A3 → Task 9; A4 → Task 10; A5 → Task 11; A6 → Tasks 2 and 3; A7 → Task 2; A8 → Tasks 3, 8 (held column) and 12; A9 → Tasks 10 (badge) and 4 (zen stays until stage 2's storyboard removes it); A10 → Tasks 1, 8, 11 and each test file. Stage-1 exit of the spec's *Stages* section → Tasks 7 and 12.
- **Not in this plan, by design:** Part B's storyboards and copy, the natural interview sentences and their stand-in branch, the planning film, README links (stage 2); the skill (stage 3).
- **Deviations from the spec's letter, to be mirrored there:** the recorder has no `wait` (packages call `expect` directly); sheets carry no burned timestamps and the table has no corner column; the overview tiles are 800×450 to match the embed size; per-chapter full frames and action strips are added.
