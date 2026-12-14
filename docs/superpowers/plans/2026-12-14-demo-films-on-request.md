# Demo Films Regenerate Only on Request — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the pinned captures byte-stable (shots 33/34) and gate the demo films behind an explicit request (footer or dispatch), ending the bot-PR churn (#1390/#1391, closed 2026-12-14).

**Architecture:** Two seams, one branch (`chore/demo-films-on-request`, unmerged). Seam 1 pins the rendered transcript stamp at the render seam (`Intl.DateTimeFormat`) and recaptures the two drifting shots; seam 2 reduces `decide()` to the footer scan, removes schedule and path triggers from `demo-videos.yml`, makes the publish job adopt an open film PR, and moves the living docs to the new trigger contract. No product code changes.

**Tech Stack:** Python 3.14 (pytest, Playwright sync API), Node (Intl probe), GitHub Actions YAML, just.

**Spec:** docs/superpowers/specs/2026-12-14-demo-films-on-request-design.md

**Evidence:** `.superpowers/sdd/lane-b-demo-films-on-request/` (RED outputs, gate logs, capture hashes, final git state)

## Global Constraints

- No product code: nothing under `web/` or `app/` outside test files; no schema, migration or route.
- The Screenshots workflow's triggers and `scripts/screenshots_pr.py`'s pending-PR lookup stay untouched (owner decisions).
- Footer keyword `Demo videos` and `scripts/regeneration_decide.py`'s scan semantics unchanged.

## Task 1 — Pin the transcript clock at the render seam; recapture shots 33/34 ✅

- [x] RED: change `test_init_script_installs_clock_pointer_and_key_cap` (`app/kernel/tests/test_demo_video_cli.py`) to demand an `Intl.DateTimeFormat` pin without `toLocaleTimeString`; run against the old code — FAILED (`assert 'Intl.DateTimeFormat' in 'Date.prototype.toLocaleTimeString = …'`).
- [x] GREEN: new `scripts/capture_clock.py::clock_init_script` — wraps the `format` accessor via its property descriptor (plain prototype access throws on current engines; the Node probe caught this), label `json.dumps`-escaped; wire `scripts/screenshots.py` and `scripts/demo_video_cli.py::init_script`; delete the dead `toLocaleTimeString` overrides. Test PASSED.
- [x] `scripts/tests/test_capture_clock.py`: execute the generated script with Node — hour+minute → label (also with a `"` in the label), hour-only → real hour (`9 AM`), date-only → real date (`December 14, 2026`). Fix round: with `CI=true` and no Node binary the probe must FAIL (the tests job installs no Node — `_test.yml` `node: "false"`, the runner image is the supplier; proven: 2 failed), outside CI it skips (proven: 2 skipped).
- [x] Recapture shots 33/34 twice via `--shots 33-entity-interview,34-entity-interview-dark`; first recapture exposed the graph fit-on-first-measure race → capture-side `_pin_graph_view` (HUD `reset-view` click) in `scripts/screenshots.py`; second pair byte-identical: `33 a5e8e6fd…`, `34 d36a5c62…` (`capture-log.md`, `capture-hashes-pinnedA/B.txt`).
- [x] Gates: `just test-file` on the three touched test files, screenshot manifest/assets/capture suites (119 passed), `just check` green.

## Task 2 — Films regenerate only on request; publish adopts an open film PR; docs move ✅

- [x] RED: `test_push_with_a_film_path_without_a_footer_skips` against the old `decide()` — FAILED (`assert True is False`).
- [x] GREEN: `scripts/demo_video_decide.py::decide` — dispatch → all recipes; first push → all; push → only with a `Demo videos: regenerate` footer in a non-merge commit; every other event skips. `recipes_for_paths`/`GLOBAL_PATH`/`PACKAGE_PATH`/`RECIPE_PATH` removed (grep: only `decide()` and tests used them); `load_recipes` stays as the recipe validation and the recipe list. `test_demo_video_decide.py` rewritten to the new semantics (32 passed).
- [x] `.github/workflows/demo-videos.yml`: schedule block removed (dispatch + push stay), header comment and widen-step comment updated, `notify-failure`'s dead `schedule` clause removed; publish job adopts an open film PR's branch (`gh pr view` → token-URL fetch → `git checkout -B`), commits only on a diff, pushes with `--force-with-lease`, fails loudly on lookup/fetch/checkout/push errors; `gh pr create` only on the new-branch path. Workflow contract tests updated (schedule absent from triggers, adoption pinned).
- [x] Docs on the new trigger contract: `AGENTS.md` Git section (**Demo films** paragraph), `docs/architecture/github.md` workflow map (the missing `demo-videos.yml` row), `CONTRIBUTING.md`, `docs/demos/README.md`, `.agents/skills/recording-demo-videos/SKILL.md`.
- [x] Gates: settings E2E smoke `test_unconfigured_e2e.py` (2 passed, Heavy-Slot; owed by the CI-file constraint rule), `just verify` green on run 2 — 279 E2E passed (run 1 red on a pre-existing load flake in `app/capabilities/writing/web/WorkspacePage.test.tsx`, 87/87 in isolation; coordinator files the issue).