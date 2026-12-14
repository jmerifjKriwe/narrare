# Demo Films Regenerate Only on Request — Design

Date: 2026-12-14. Lane: routed to Lane A artifacts on 2026-12-14 — the change crossed the Lane B line budget (~1,438 changed lines) before review; it stays one branch (`chore/demo-films-on-request`), unmerged. Review: technically green; the findings of the fix round (2026-12-14) are folded in.

## Intent

Every capture changed the committed bytes of screenshot shots 33/34 and all four demo films, so the regeneration workflows kept opening bot pull requests (#1390, #1391 — closed 2026-12-14, once the churn was fixed) that the owner had to approve by hand. The films additionally re-rendered on every push whose paths could alter a frame, which made the noise structural, not incidental. Goal: byte-stable captures, and films that render only when someone asks for them.

## Spike findings (measured 2026-12-14)

- **The transcript stamp is rendered, not stored.** A turn's stamp is the server's wall clock — `created_at` defaults to `datetime.now(UTC)` (`app/capabilities/chat/models.py:82-84`) — and the transcript renders it in the browser through `Intl.DateTimeFormat(...).format(...)` (`web/lib/format.ts:22`, called by `timeOf` in `app/capabilities/knowledge/web/interview/Transcript.tsx` with hour+minute options). Pinning `Date` alone cannot fix a rendered stamp.
- **The existing pin was dead code.** Both capture entry points overrode `Date.prototype.toLocaleTimeString` (pre-change `scripts/screenshots.py:1344`, `scripts/demo_video_cli.py:218`), an API with no caller under `web/`, `app/` (outside tests) or `video/`. The override did nothing; shots 33/34 drifted with the real stamp.
- **The films record wall-clock UI.** `scripts/demo_video_cli.py` captures the live app — the same server-side stamps — so every film re-render drifted too.
- **A second capture-only drift surfaced during recapture:** the lore graph's framing is fitted once when its container is first measured (`app/capabilities/knowledge/web/LoreGraphPage.tsx`, `setView(fitTransform(...))` on first measure); racing the interview column's settling changes the zoom deterministically-between-two-states. The layout itself is pure (`app/capabilities/knowledge/web/graphLayout.ts`, no randomness).

## Decisions

1. **Pin at the render seam, not the server clock.** A shared helper (`scripts/capture_clock.py`, stdlib-only) builds an init script that wraps `Intl.DateTimeFormat.prototype.format`: a formatter whose resolved options ask for an hour and a minute answers with the one fixed label (`TRANSCRIPT_TIME` in `scripts/screenshots.py`, `TRANSCRIPT_TIMES` in `scripts/demo_video_cli.py`); date-only and hour-only formatting keep the real value. The wrap goes through the property descriptor — on current engines `format` is an accessor whose getter throws off-prototype (the Node probe caught this).
2. **Films regenerate only on request.** `workflow_dispatch` renders every recipe; a push renders only when a non-merge commit in its range carries the `Demo videos: regenerate` footer (scan unchanged: `--no-merges`, via `scripts/regeneration_decide.py`). The Sunday schedule and the entire path-to-recipe mapping are removed from `scripts/demo_video_decide.py` and `demo-videos.yml`. `Demo videos: skip` stays harmless: without path triggers there is nothing it could override.
3. **Accepted cost (owner decision):** without the footer, films silently go stale — a frame-changing commit renders nothing until someone asks. That trade buys the end of bot-PR churn.
4. **Publish adopts an open film PR.** An explicit render must not die silently on an already-open update PR: the rendered films are pushed onto that PR's branch (fetch with the token URL — the checkout runs `persist-credentials: false`), commit only on a diff, `--force-with-lease`; a failed lookup, fetch, checkout or push fails the job. **Not exercised live against GitHub** — the contract is pinned by the workflow tests only.
5. **Graph framing pinned capture-side.** `scripts/screenshots.py::_pin_graph_view` clicks the HUD's `reset-view` before shots 33/34, recomputing the pure fit against the settled container. Capture tooling; no product change.

## Scope

Only `scripts/` (capture tooling and the decider), `.github/workflows/demo-videos.yml`, tests (`app/kernel/tests/test_demo_video_cli.py`, `app/kernel/tests/test_demo_video_decide.py`, `scripts/tests/test_capture_clock.py`), and docs (the `AGENTS.md` Git section, `CONTRIBUTING.md`, `docs/demos/README.md`, the `docs/architecture/github.md` workflow map, `.agents/skills/recording-demo-videos/SKILL.md`), plus the recaptured PNGs. No product code, no schema, no route. Unchanged on purpose: the Screenshots workflow's own triggers, and the known defect in `scripts/screenshots_pr.py`'s pending lookup (outside this change's scope).

## Verification

Double capture of shots 33/34 byte-identical (`33 a5e8e6fd…`, `34 d36a5c62…`, full log in `.superpowers/sdd/lane-b-demo-films-on-request/capture-log.md`); targeted test files, `just check`, the settings E2E smoke (owed by the CI-file constraint rule), and `just verify` green (run 2; run 1 reddened on a load flake in `app/capabilities/writing/web/WorkspacePage.test.tsx`, 87/87 in isolation — pre-existing, coordinator's issue).