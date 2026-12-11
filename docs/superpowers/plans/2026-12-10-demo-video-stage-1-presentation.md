# Demo-Video Präsentation Stufe 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Record the four films so that every caption still describes the action running while it is on screen, the focus block is fully in frame, and the proof stays legible at 800 px — without total-length target values.

**Architecture:** Beat cuts via additional recorder chapters (no new caption format), keep-clear as a union of several blocks on the capture side (the renderer still receives exactly one rectangle), a camera edge padding in the renderer, and a reading signal instead of a gate in the timing table.

**Tech Stack:** Python (recorder/manifest/packages under `scripts/demo_video/`), TypeScript/Remotion 4 (`video/src/`), Playwright capture, `just demo-video`, `just video-check`.

**Spec:** `docs/superpowers/specs/2026-12-10-demo-videos-presentation-design.md` (approved 2026-12-10) and `docs/superpowers/specs/2026-11-27-narrare-demo-videos-first-time-viewers-design.md` (Part A/B).

## Global Constraints

- Reading pace unchanged: `READING_CHARS_PER_SECOND = 15`, `LOOK_SECONDS = 0.8`, `MAX_HOLD_SECONDS = 3.0`, title ≤ 32, caption ≤ 90 characters (`scripts/demo_video_manifest.py:40-44`, `reading_frames()` line 57).
- Format unchanged: 1920×1080, 30 fps, intro/outro 120 frames each, `MAX_CAMERA_SCALE = 1.75`, `EDGE_SNAP_FRACTION = 0.06`, caption margin 40 px, padding 16 px, max width 600 px.
- **No total-length ceiling as acceptance** (owner decision 2026-12-10); the timing table prints a ratio, it blocks nothing.
- Proof chapter stays ≥ 2 s live; captions claim only what the frame shows; the stand-in disclosure in the outro stays.
- Commits carry no User-visible obligation (tooling/docs per AGENTS.md, e.g. `chore(tooling): …`), trailer `Assisted-by: OpenCode (<model>)`, nothing committed before the independent review is green.

## Review Focus

- Beat split on the same page: the camera must ease rather than cut, and the caption must not lead the action — check the boundary sheets for every new chapter (Tasks 4–5).
- Several keep-clear locators: with a leaving click, the snapshot must stand **before** the click, or a locator is detached (Task 2).
- Focus block taller than the viewport: the edge padding must not silently downscale to illegibility; the documented head-cut exception stays explicit and visible (Task 3).
- Union keep-clear blocks every corner: `captionCorner` falls back to bottom-left — the overview sheet must show the overlap, and the package names it as accepted (Tasks 4–5; known cases: entity review and plot storyboard).
- More chapters = more pace holds (0.8 s look each): total time may grow when it is earned; judge per chapter via `live_over_need`, not by the sum (Tasks 1, 6).

---

### Task 1: Timing signal `need_s` / `live_over_need`

**Files:** Modify `scripts/demo_video/review.py:68-105` (`timing_table`); Test: the test that pins `timing_table` today (find it by grep, expected `app/kernel/tests/test_demo_video_cli.py`).

**Interfaces:** Consumes `reading_frames(title, caption, fps)` from `scripts/demo_video_manifest.py:57`. Produces two new columns `need_s` and `live_over_need` in the output of `timing_table(props: VideoProps) -> str`; no gate, no new constant.

- [ ] **Step 1:** Write the test: for a chapter with known `live_frames`/title/caption, the row carries `need_s = reading_frames(...)/fps` and `live_over_need` formatted to one decimal.
- [ ] **Step 2:** `just test-file <timing_table test file>` — FAIL (columns missing).
- [ ] **Step 3:** Import `reading_frames` at runtime in `review.py` (today only a `TYPE_CHECKING` import, line 20) and insert the columns after `output_s`.
- [ ] **Step 4:** Test PASS; `just video-check`.
- [ ] **Step 5:** Commit `chore(tooling): show reading need beside live time in the demo timing table`.

### Task 2: Several keep-clear blocks in the recorder

**Files:** Modify `scripts/demo_video/recorder.py:137-145` (`chapter()`), snapshot/close path in the same file; Consumes `union_focus` from `scripts/demo_video/focus.py`. Test: the packages' fake-page tests (`app/kernel/tests/test_demo_video_package.py` et al.).

**Interfaces:** Produces `Recorder.chapter(identifier, focus=None, *, ready=None, keep_clear: Locator | Sequence[Locator] | None = None, scroll=True)` — backward compatible with a single locator. The union is measured at exactly the points where the single `keep_clear` is measured today, including the pre-click snapshot for a leaving click. The renderer still receives one rectangle (`DemoChapter.keepClear`); no type change in `video/src/types.ts`.

- [ ] **Step 1:** Tests: (a) a chapter with two keep-clear locators records the union area as `keep_clear`; (b) a leaving click with two locators, one of which detaches after the click, still yields both areas.
- [ ] **Step 2:** Run the tests — FAIL (signature/union missing).
- [ ] **Step 3:** Introduce normalization to a tuple, snapshot before the leaving click across all locators, union at close via `union_focus`.
- [ ] **Step 4:** All four package test files + `just video-check` PASS.
- [ ] **Step 5:** Commit `chore(tooling): let demo chapters keep several blocks clear of captions`.

### Task 3: Camera edge padding around the focus block

**Files:** Modify `video/src/camera.ts` (`chapterCamera`, `snapToPageEdges`), new constant `FOCUS_EDGE_PADDING_PX = 48`; Test `video/src/camera.test.ts`.

**Interfaces:** Produces the invariant: if the focus block fits at the chosen scale (≤ frame minus 2×48 px), its on-screen rectangle lies fully inside the padding after the pre-roll. If it does not fit (taller than the viewport, or deliberately wider through `zoom` like the causality strip at 1.23×), today's behavior stays unchanged — no silent downscaling.

- [ ] **Step 1:** Tests: (a) a fitting focus block ends with ≥ 48 px on all four sides; (b) a block taller than the viewport: scale unchanged; (c) a zoom chapter (causality zoom): today's behavior pinned.
- [ ] **Step 2:** `just video-check` — FAIL in (a).
- [ ] **Step 3:** Pan adjustment after clamp/snap in `chapterCamera`; lower the scale only if the block fits the padding at the smaller scale.
- [ ] **Step 4:** `just video-check` PASS (incl. Vitest, typecheck, lint).
- [ ] **Step 5:** Commit `chore(tooling): keep the focused block inside a padded camera frame`.

### Task 4: Beat split for Writing + Plot, neighbour keep-clears

**Files:** Modify `scripts/demo_video/packages/writing_continuation.py`, `scripts/demo_video/packages/plot_planning.py`; Test `app/kernel/tests/test_demo_video_writing_continuation.py`, `app/kernel/tests/test_demo_video_plot_planning.py`.

**Interfaces:** Consumes Task 2 (list `keep_clear`). Produces additional chapter IDs per film with their own copy (title ≤ 32, caption ≤ 90, exact copy pinned by the tests as today). Plot: `scene_plan` becomes *Add* (two scenes created in the drill-in) and *Write* (dialog: type Conflict/Resolution, save) — the causal chain into the gap proof stays. Writing: the ask chapter is cut at the Continue-writing action (typing vs. sending; the ghost arrival stays its own review chapter, as today). Neighbour keep-clears: Writing review/accept additionally keep the instruction bar clear; Plot remap additionally keeps the dialog clear (today already a post-hoc union — move it onto the Task 2 API).

- [ ] **Step 1:** Rewrite the tests for the new chapter list, copy, live minima and keep-clear unions — FAIL.
- [ ] **Step 2:** `just test-file` per file — FAIL as expected.
- [ ] **Step 3:** Rebuild the packages; proof chapters (Saved resp. Causality) unchanged at ≥ 2 s live.
- [ ] **Step 4:** Both test files + `just video-check` PASS.
- [ ] **Step 5:** Commit `chore(tooling): split the long demo chapters at their action beats`.

### Task 5: Beat split for Entity + First-start, neighbour keep-clears for all films

**Files:** Modify `scripts/demo_video/packages/entity_interview.py`, `scripts/demo_video/packages/first_start.py`; Test `app/kernel/tests/test_demo_video_package.py`, `app/kernel/tests/test_demo_video_first_start.py`.

**Interfaces:** As Task 4. Entity: `answers` is cut at the answers (first answer + reply, then the rest to the complete proposal); the proposal state stays visible per beat. First-start: chapters cut at real screen changes (the structure flow has two steps), the library hold goes to the reading measure instead of a blanket 5 s — the caption determines the output, not another number. Neighbour keep-clears: Entity saved (dossier alone as focus **and** keep-clear; there is no dossier+node-pair union) and First-start ai_rules (role finder **plus** strictness block via Task 2).

- [ ] **Step 1:** Rewrite the tests (chapter list, copy, minima, keep-clear) — FAIL.
- [ ] **Step 2:** Run the existing test files — FAIL as expected.
- [ ] **Step 3:** Rebuild the packages.
- [ ] **Step 4:** Both test files + `just video-check` PASS.
- [ ] **Step 5:** Commit `chore(tooling): split the interview and first-start chapters at their beats`.

### Task 6: Re-record, sight, document

**Files:** Create/Regenerate `assets/video/*.mp4` + `*.suggestions.json`; Modify `docs/demos/README.md` (beat model, timing signal, keep-clear unions).

- [ ] **Step 1:** `just dev-services` (if needed), per recipe `just demo-video --recipe docs/demos/<film>.json`; read the timing table per run and note `live_over_need` per chapter.
- [ ] **Step 2:** Open the overview, action and boundary sheets; acceptance per film: caption current at the action beat, no overlap on the named blocks (known all-corners cases explicitly visible in the sheet), nothing half-cut inside the focus block, proof legible at the 800 px overview tile.
- [ ] **Step 3:** Watch every MP4 once in real time (motion was previously unchecked).
- [ ] **Step 4:** `just video-check` + `just check` + `git diff --check` green; the entity `suggestions.json` still holds exactly the one `review-required` entity.
- [ ] **Step 5:** Commit `chore(tooling): re-record the demo films on the beat model` (trailer as usual).

---

## Follow-up plans (own plans after stage 1)

- **Stage 2 — Skill:** Create `.agents/skills/recording-demo-videos/SKILL.md` (< 500 words, judgement only), pointer in `docs/demos/README.md` ("Add a feature", step 1). RED/GREEN with uncommitted test runs (the zen film as a fresh agent's test piece using only README + skill).
- **Stage 3a — Zen film:** New package `scripts/demo_video/packages/zen_mode.py` + recipe + film; needs F9 capture through the recorder.
- **Stage 3b — Consistency check:** First the stand-in fix in `app/kernel/llm/fake.py` (`_findings_answer` ignores `Scene:`/`Level:` tokens, answers only a typed contradiction) with tests in `test_fake_provider.py`; then package + film. Reject-per-Esc stays an optional addition to the writing film.
- **Stage 4 — de/fr:** Copy dicts in `writing_continuation.py`, `first_start.py`, `plot_planning.py` (entity already has them), locale no longer refused; recipes `locale: de`/`fr`, outputs `assets/video/<id>-de.mp4` resp. `-fr.mp4`, links in both READMEs. German first.
