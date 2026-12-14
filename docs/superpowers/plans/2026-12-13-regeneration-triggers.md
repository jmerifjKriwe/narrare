# Regeneration Trigger Unification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Video and screenshot regeneration trigger only when their output can change, decide with one shared core — and screenshots select per shot instead of all-or-nothing.

**Architecture:** A new shared module `scripts/regeneration_decide.py` takes over footer scanning, diff/message reading, range validation and BEFORE widening. Both `*_decide.py` keep their path table as a thin layer on top. Screenshots gets a per-shot mapping from the manifest and a `--shots` subset in capture; the workflows stay separate and gain parity in BEFORE widening and a hard `ref: main`.

**Tech Stack:** Python 3.14, GitHub Actions YAML, just, pytest via the existing decide tests.

**Spec:** Chat design from 2026-12-13 in the plan session, moved directly into the plan at the owner's request; decisions: A+B combination, weekly run stays, screenshot fallback all frames, manual screenshot dispatch hard on main.

## Global Constraints

- No `paths:` filter on `push`, no PR events, weekly cron stays (Screenshots Sun 06:00, Video Sun 07:00) — the cheap decide job still runs on every push to `main`.
- Footer semantics unchanged: `Demo videos:` / `Screenshots:` with `regenerate` / `skip`, `regenerate` always wins, `--no-merges` scan, bot commits without a footer, pending-PR suppression untouched.
- Capture is en-US: only en-i18n files trigger; de/fr alone never trigger.
- Screenshot fallback: shared or unmapped paths always mean all 30 shots — never guess what a path does not hit.
- Manual screenshot dispatch runs hard from `main` with a visible note in the run log; video capture from the ref with publish from `main` stays unchanged.
- No new user surfaces, no schema change; routing before the first dispatch is Lane A, because a shared module plus per-shot breaks the Lane B frame.
- Commits only after the task's green review gate, type `chore(tooling)`, the `Assisted-by` trailer is set by the committing agent; push after every green task group.

## Review Focus

- Displaced push in screenshots: a UI path from a skipped push must appear in the widened range and trigger.
- A de/fr-only change triggers in neither pipeline; en-i18n triggers all recipes for video and the affected or all shots for screenshots.
- A shared file (`web/globals.css`, tokens, layout, fonts) falls back to all 30 shots for screenshots and to all recipes for video.
- A renamed/deleted recipe, package or shot file must neither crash nor falsely select all or nothing.
- A manual screenshot dispatch from a feature branch with differing assets creates a PR whose diff contains only assets and index against `main` — no feature commits.

## File Structure

- Create: `scripts/regeneration_decide.py` — shared core: `footer_action(messages, keyword)`, `commit_messages(before, sha)`, `changed_files(before, sha)`, `validate_range(before, sha)`, `resolve_before(before, sha, workflow_file, repository, token)`.
- Modify: `scripts/demo_video_decide.py`, `scripts/screenshots_decide.py` — only path tables and selection remain; they call the core.
- Modify: `scripts/screenshot_manifest.py` — shot mapping to paths (`shots_for_paths(changed) -> list[str] | None`, `None` = all).
- Modify: `scripts/screenshots.py` — capture subset via `--shots`, index always complete from the manifest.
- Modify: `.github/workflows/demo-videos.yml`, `.github/workflows/screenshots.yml` — shared widening call, screenshot parity, hard `ref: main`.
- Modify: `CONTRIBUTING.md:216-254` — policy texts for narrowed patterns, per-shot and dispatch behaviour, each in the task that changes the behaviour.
- Test: existing decide tests of both pipelines under `app/kernel/tests/` plus new tests for core, tables and mapping in the same test-module group.

---

### Task 1: Shared decide core, behaviour-preserving

**Files:**
- Create: `scripts/regeneration_decide.py`
- Modify: `scripts/demo_video_decide.py:59-66,159-190`, `scripts/screenshots_decide.py:45-52,78-106`
- Test: `app/kernel/tests/test_demo_video_decide.py`, screenshot decide test module

**Interfaces:**
- Consumes: nothing.
- Produces: `footer_action(messages: str, keyword: str) -> str | None` (`"regenerate"`/`"skip"`), `commit_messages(before: str, sha: str) -> str`, `changed_files(before: str, sha: str) -> list[str]`, `validate_range(before: str, sha: str) -> None`, `resolve_before(before: str, sha: str, workflow_file: str, repository: str, token: str) -> str` — returns `before`, or the SHA of the last successful run of the same workflow when it is an ancestor of `sha`. Both deciders and both workflows consume exactly these signatures from Task 4 on.

- [ ] **Step 1: Write a failing test for a core flow** — displaced range: `footer_action` recognises `regenerate` even when it is not in the last commit; `resolve_before` returns the passed `before` unchanged for a non-ancestor SHA (subprocess for `gh api` mocked in the test).
- [ ] **Step 2: Run the tests, confirm FAIL** — Run: `just test-file app/kernel/tests/test_demo_video_decide.py` (plus the screenshot test module). Expected: import/attribute error on the new module.
- [ ] **Step 3: Implement the core, move both deciders onto it** — Move existing logic 1:1, keep the previous scripts' error messages and exit behaviour, change no path patterns.
- [ ] **Step 4: Tests green** — Run: both decide test modules plus `just check`. Expected: PASS, existing assertions stay green unchanged.
- [ ] **Step 5: Review gate, then commit** — `chore(tooling): extract shared regeneration decision core`.

### Task 2: Narrow path tables in both pipelines

**Files:**
- Modify: `scripts/demo_video_decide.py:50-57`, `scripts/screenshots_decide.py:40-43`
- Modify: `CONTRIBUTING.md:216-254` (only the path-list sections)
- Test: both decide test modules

**Interfaces:**
- Consumes: core from Task 1 unchanged.
- Produces: narrowed tables — `i18n/` en locales only, `web/` without test/config patterns, `video/` without test/doc patterns, `scripts/demo_video/*.py` without pure review/shutdown paths, demo archive only the used `dead-signal` part. The implementer verifies the exact patterns against the actual tree (`i18n/` layout, `web/` test files) before coding and pins them in the tests.

- [ ] **Step 1: Write failing tests** — a de-i18n file in `changed_files` yields `run=False` at both deciders; en-i18n yields `run=True`; `web/**/*.test.*` yields False; a `video/` test file yields False for video; an unused demo-archive path yields False, `dead-signal` True.
- [ ] **Step 2: Confirm FAIL** — Run: both decide tests. Expected: FAIL at the new assertions, existing ones green.
- [ ] **Step 3: Narrow the patterns and align the CONTRIBUTING path lists** — no change to footer, priority or selection logic.
- [ ] **Step 4: Tests green** — Run: both decide tests plus `just check`. Expected: PASS.
- [ ] **Step 5: Review gate, then commit** — `chore(tooling): narrow regeneration path tables to output-changing inputs`.

### Task 3: Screenshots per-shot plus capture subset

**Files:**
- Modify: `scripts/screenshot_manifest.py` (after `SHOTS`, `:141-362`)
- Modify: `scripts/screenshots_decide.py` (selection instead of boolean)
- Modify: `scripts/screenshots.py` (CLI filter, publish)
- Modify: `.github/workflows/screenshots.yml:52-55,96-97` (pass through outputs `shots`/`shots_json`)
- Test: screenshot decide test module, manifest tests

**Interfaces:**
- Consumes: `changed_files` from Task 1; shot identification is the existing field of the `SHOTS` entries — the implementer uses the existing key and invents no second one.
- Produces: `shots_for_paths(changed: Iterable[str]) -> list[str] | None` in the manifest (`None` = all shots, fallback for shared/unmapped paths); decider outputs `shots`, `shots_json` analogous to video `recipes/recipes_json`; `scripts/screenshots.py --shots <csv>` captures only these shots, the index is always rendered complete.

- [ ] **Step 1: Write failing tests** — a shot's route/component path selects only its shot(s); `web/globals.css` and an unmapped `web/` path yield `None`/all; `--shots` with one shot writes only its PNG, the index contains all entries.
- [ ] **Step 2: Confirm FAIL** — Run: screenshot tests. Expected: FAIL, mapping function does not exist.
- [ ] **Step 3: Implement mapping, decider selection, CLI filter, workflow pass-through** — the `skip` footer applies only with an empty selection and no global path; `regenerate` and the first push select all shots as before.
- [ ] **Step 4: Tests green** — Run: screenshot tests plus `just check`. Expected: PASS, full capture without `--shots` unchanged.
- [ ] **Step 5: Review gate, then commit** — `chore(tooling): select screenshots per shot instead of all-or-nothing`.

### Task 4: Workflow parity — BEFORE widening and hard `main`

**Files:**
- Modify: `.github/workflows/screenshots.yml` (decide job `:30-55`, checkout `:81-83`)
- Modify: `.github/workflows/demo-videos.yml:60-68` (replace inline `gh api` with a core call, behaviour the same)
- Modify: `CONTRIBUTING.md:216-231` (screenshot dispatch behaviour)
- Test: core tests from Task 1 cover `resolve_before`; workflow syntax via `just check` if anchored there, otherwise the implementer's documented local YAML check

**Interfaces:**
- Consumes: `resolve_before` from Task 1.
- Produces: screenshot decide with `actions: read` plus `REPOSITORY`/`GH_TOKEN` env and the same widening step as video; screenshot checkout with `ref: main`, an explanatory comment and a log note stating from which ref and which SHA capture ran.

- [ ] **Step 1: Write a failing test for the screenshot widening path** — at the decider level: a passed widened `before` contains the displaced push's UI path and yields `run=True`. (The YAML step itself is pinned by the core test from Task 1, not by a workflow test.)
- [ ] **Step 2: Confirm FAIL** — Run: screenshot decide tests. Expected: FAIL, because the workflow does not yet pass the wide range.
- [ ] **Step 3: Move both workflows onto the core call; pin the screenshot checkout hard to `main` with comment and note log** — the video publish checkout and its comment stay unchanged.
- [ ] **Step 4: Tests green** — Run: both decide tests plus `just check`. Expected: PASS.
- [ ] **Step 5: Review gate, then commit** — `chore(tooling): widen screenshot diff range and pin dispatch to main`.

### Task 5: Overall verification and whole-branch review

**Files:** no new changes except review fixes in the task files above.

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces: a green branch with evidence that no trigger behaviour outside the Global Constraints deviates.

- [ ] **Step 1: Read the full gates** — Run: `just check`, both decide test modules, manifest tests. Expected: PASS with the output read.
- [ ] **Step 2: Document a manual dispatch probe** — trigger the screenshot workflow from a feature branch; expected evidence: the log note names `main`, the resulting PR diff contains only assets/index. No merge of this probe.
- [ ] **Step 3: Whole-branch review against the Review Focus** — each of the five points named with task and test, or followed up as a fix in the task.
- [ ] **Step 4: Commit the review fixes, if any fall** — no empty closing commit.
