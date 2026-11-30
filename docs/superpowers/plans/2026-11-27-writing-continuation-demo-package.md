# Writing Continuation Demo Package Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Add a second reusable maintainer demo-video package that records the real English writing-continuation flow from request through ghost review, explicit acceptance and autosave.

**Architecture:** Keep the existing recipe/package/CLI/Remotion split. The package discovers chapter 1 of `dead-signal` through the API, drives the real workspace UI, and returns a suggestion-free `Clip`. A narrow deterministic fake-provider branch recognizes the package's exact English instruction and streams an English continuation; all existing continuation behavior stays unchanged.

**Tech Stack:** Python 3.14, Playwright 1.61, httpx, Remotion 4.0.540, pytest.

**Spec:** `docs/superpowers/specs/2026-11-27-writing-continuation-demo-package-design.md`

## Global Constraints

- Real browser, API and Postgres; only the LLM provider boundary is deterministic.
- Canonical `dead-signal` data stays unchanged; every capture uses a fresh isolated database.
- The package is English-only and returns `suggestions=()`.
- Use condition-based waits for streaming, acceptance and autosave.
- Keep all work uncommitted until the independent review is green.

## Review Focus

- A missing or changed chapter/scene must fail before recording with a named `CaptureError`.
- The ghost proposal must remain outside the scene until the explicit Tab acceptance.
- The package must wait for the scene PUT and saved status before claiming persistence.
- The exact English demo instruction may change fake output, but generic and German continuation must remain byte-identical.
- The rendered clip must be full-frame English footage with contiguous chapters and no promotion report entries.

---

### Task 1: Add the deterministic English continuation branch

**Files:**
- Modify: `app/kernel/llm/fake.py`
- Modify: `app/kernel/tests/test_fake_provider.py`
- Modify: `docs/demos/README.md`

**Interfaces:**
- Produces: exact instruction `Continue in English with a relay beneath the station.` streams `Somewhere behind the console a relay clicked, once.`

- [x] Add a failing provider-boundary test for the exact English continuation instruction and a regression assertion for unchanged generic German continuation.
- [x] Run the focused tests and verify the English case fails while the German case passes.
- [x] Add `_demo_continuation(prompt)` and use its pieces only for the exact instruction on a continuation-shaped prompt.
- [x] Document the instruction as a deterministic stand-in contract.
- [x] Run `uv run pytest app/kernel/tests/test_fake_provider.py app/capabilities/writing/tests/test_continuation.py -q`.

### Task 2: Share focus normalization and add the package

**Files:**
- Create: `scripts/demo_video/focus.py`
- Modify: `scripts/demo_video/packages/entity_interview.py`
- Modify: `app/kernel/tests/test_demo_video_package.py`
- Create: `scripts/demo_video/packages/writing_continuation.py`
- Create: `app/kernel/tests/test_demo_video_writing_continuation.py`

**Interfaces:**
- Consumes: `Focus`, `Chapter`, `Clip`, `CaptureError`, `focus_for_locator`.
- Produces: `capture(page, api, novel_id, locale) -> Clip` with id `writing_continuation`.

- [x] Move `focus_for_locator` into `scripts/demo_video/focus.py`, update the entity package import, and keep the existing focus test green.
- [x] Add failing package tests for English-only copy, chapter discovery/preflight, exact instruction, contiguous chapters, explicit accept-before-save ordering and `suggestions=()`.
- [x] Run the new tests and verify they fail because the package does not exist.
- [x] Implement API preflight for chapter title `Ghost in the Machine` and chapter position 0 and scene position 1 (the two API lists use different bases); refuse a missing scene or a body already containing the continuation.
- [x] Implement the real UI flow: select chapter, fill instruction, click `Continue writing`, wait for `Accept suggestion`, press Tab under a scene-PUT response expectation, wait for zero ghost pills and `Automatically saved`, then verify the saved body through the API.
- [x] Use chapters `open`, `ask`, `review`, `accept`, `saved` with holds 2.4/1.0/3.0/1.2/3.0 seconds and deliberate focuses.
- [x] Run package tests, existing entity-package tests and `just video-check`.

### Task 3: Add the recipe, docs and rendered artifact

**Files:**
- Create: `docs/demos/writing-continuation.json`
- Modify: `docs/demos/README.md`

**Interfaces:**
- Produces: `assets/video/writing-continuation.mp4` and an empty review-required suggestions report.

- [x] Add a failing recipe contract test for id `writing-continuation`, locale `en`, package `writing_continuation`, and output `assets/video/writing-continuation.mp4`.
- [x] Create the recipe and document the package, English stand-in instruction and empty suggestion report.
- [x] Run manifest/package tests and `just check`.
- [x] Capture and render with `just demo-video --recipe docs/demos/writing-continuation.json`.
- [x] Inspect representative frames and ffprobe metadata: full-frame 1920×1080, 30 fps, expected frame count, English ghost text, acceptance and saved state.
- [x] Run writing continuation E2E, `just test`, `just test-frontend`, and `just build`.
- [x] Request independent review and fix all Critical/Important findings before commit.
