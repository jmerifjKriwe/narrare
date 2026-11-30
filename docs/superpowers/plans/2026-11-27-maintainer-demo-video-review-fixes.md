# Maintainer Demo Video Review Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Resolve the independent re-review's five Important findings and re-capture a readable, genuinely guided, isolated entity-interview demo.

**Architecture:** Keep the existing recipe/package/CLI/Remotion split. Capture the full 1280×720 CSS viewport at device scale 1, normalize focuses against CSS pixels, and focus deliberate sub-regions of tall panels. Remotion upscales the unpadded 16:9 source to 1920×1080. Move the saved chapter boundary after the dossier is visible, make only the English deterministic interview ask follow-up questions, and mint/drop a unique database per run. Validate rendered metadata before publishing the MP4.

**Tech Stack:** Python 3.14, Playwright 1.61, Remotion 4.0.540, React 19, Vitest, pytest.

**Spec:** `docs/demos/README.md`, `docs/demos/entity-interview.json`, and the approved maintainer-demo-video requirements in the task handoff.

## Global Constraints

- Real browser, API and Postgres; only the LLM/embedding provider boundary is deterministic.
- Canonical `dead-signal` data stays unchanged; every capture uses a fresh isolated database.
- New demo content is review-required and never mutates canonical data automatically.
- English code, tests and developer documentation; bundled demo copy is English.
- No commit until the independent re-review is green.

## Review Focus

- A smaller CSS viewport must still produce a full unpadded 16:9 source; pin the 1280×720 viewport, DSF 1, default viewport-sized recording and focus normalization.
- Tall panels must receive a real camera zoom using realistic geometry; pin scale and clamped pan with real normalized rectangles.
- The saved caption must never precede the visible dossier; pin chapter contiguity and click/boundary order.
- The English interview must ask a follow-up while German/French fake-provider contracts stay unchanged; pin localized replies and JSON shape.
- Concurrent or failed runs must not share/reset a database and must clean up their own; pin unique naming and drop on success/failure.
- A rendered artifact must match the timeline before replacing the published MP4; pin validation-before-replace ordering.

---

### Task 1: Separate CSS capture geometry from recorded pixels

**Files:**
- Modify: `scripts/demo_video_manifest.py`
- Modify: `scripts/demo_video_cli.py`
- Modify: `scripts/demo_video/packages/entity_interview.py`
- Test: `app/kernel/tests/test_demo_video_package.py`
- Test: `app/kernel/tests/test_demo_video_cli.py`

**Interfaces:**
- Produces: `CAPTURE_WIDTH=1280`, `CAPTURE_HEIGHT=720`, `CAPTURE_SCALE=1`; recorded size matches the full CSS viewport.

- [x] Add a failing focus-normalization test using a measured CSS box.
- [x] Run it and verify the old 2560 normalization fails.
- [x] Change the constants and stale `Focus` docstring; keep `_focus()` normalized by CSS viewport.
- [x] Add a context-options test asserting viewport 1280×720, DSF 1 and no explicit record-size override.
- [x] Run focused Python tests and `just video-check`.

### Task 2: Give tall panels a real, deliberate camera move

**Files:**
- Modify: `video/src/camera.ts`
- Modify: `video/src/camera.test.ts`
- Modify: `scripts/demo_video/packages/entity_interview.py`

**Interfaces:**
- Produces: focus rectangles for interview proposal/transcript and dossier detail that are narrower/taller sub-regions of the real panels.

- [x] Add failing camera tests with realistic 1280×720 panel/dossier geometry asserting `scale > 1` and bounded pan.
- [x] Run Vitest and verify the current full-height fit fails.
- [x] Focus deliberate sub-regions and adjust the camera fit/pan without moving the caption overlay.
- [x] Run camera tests and the full video test suite.

### Task 3: Make the English deterministic interview conversational

**Files:**
- Modify: `app/kernel/llm/fake.py`
- Modify: `app/kernel/tests/test_fake_provider.py`
- Modify: `docs/demos/README.md`

**Interfaces:**
- Produces: English replies `Noted. <one object-track follow-up question>`; German/French acknowledgements unchanged.

- [x] Update the two English fake-provider expectations to include the exact follow-up questions and run to verify red.
- [x] Append the slot-specific object-track question only for English key-line interview replies.
- [x] Document that key-line input is the deterministic stand-in contract.
- [x] Run fake-provider tests and the full backend suite.

### Task 4: Start the saved chapter after the dossier is visible

**Files:**
- Modify: `scripts/demo_video/packages/entity_interview.py`
- Test: `app/kernel/tests/test_demo_video_package.py`

**Interfaces:**
- Produces: contiguous `handover → saved` chapters; the save click and dossier wait belong to `handover`.

- [x] Add a scripted-clock/package test asserting the save click precedes the saved boundary and the dossier is visible before it.
- [x] Run it and verify the current boundary fails.
- [x] Move `start = begin()` for `saved` after dossier visibility/text assertions.
- [x] Run package tests and manifest timeline validation.

### Task 5: Isolate each run and validate before publishing

**Files:**
- Modify: `scripts/demo_video_cli.py`
- Test: `app/kernel/tests/test_demo_video_cli.py`

**Interfaces:**
- Consumes: `test_database(prefix)`, `drop_database(name)` from `app/kernel/db/testsupport.py`.
- Produces: unique database per capture, guaranteed best-effort drop, metadata validation before `os.replace`.

- [x] Add failing CLI tests for unique database naming/drop on success and failure, plus metadata-validation-before-replace ordering.
- [x] Mint the database inside `capture()`, pass it to `run_stack`, and drop only that database in `finally`.
- [x] Pre-import recipe packages before stack start; resolve the default recipe against `ROOT`.
- [x] Add a small ffprobe helper using Remotion's bundled binary and assert 1920×1080, 30 fps and timeline frame count before publication.
- [x] Run CLI tests, `just check` and `just video-check`.

### Task 6: Polish renderer/copy and re-capture

**Files:**
- Modify: `video/src/DemoVideo.tsx`
- Modify: `video/src/copy.ts`
- Modify: `scripts/demo_video_cli.py`
- Modify: `scripts/demo_video_manifest.py`
- Test: `video/src/copy.test.ts`
- Test: `video/src/DemoVideo.test.tsx` if present, otherwise `video/src/camera.test.ts`

**Interfaces:**
- Produces: visible context badge, English fallback for unknown locales, localized intro/time, longer outro reading time.

- [x] Move `ClipContext` above the camera layer or remove it; verify it is visible in a rendered frame.
- [x] Fall back to English for unknown locale and localize the intro/transcript time.
- [x] Extend the outro to at least 3 seconds or shorten its sentence.
- [x] Run `just video-check`, then re-capture/re-render `docs/demos/entity-interview.json`.
- [x] Inspect representative frames and metadata.
- [x] Request independent re-review; both resulting Important findings were fixed and verified.
