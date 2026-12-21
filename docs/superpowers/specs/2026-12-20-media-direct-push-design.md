# Media Direct-Push Design

Date: 2026-12-20
Status: approved in planning chat; owner decisions recorded below

## Intent

The screenshots and demo-film workflows stop opening bot pull requests. Both commit their generated assets straight to `main` with a GitHub App token that the main ruleset allows to bypass branch protection. One adjacent CI friction is fixed in the same change: media-only pushes no longer retrigger post-merge workflows. (A second, skipping CodeQL on the release PR, was planned here and reversed before implementation; decision 3 records both.)

## Why

- Bot PRs (the churn behind #1390/#1391 and the weekly screenshot PRs) cost a manual merge each run although their payload is generated, deterministic output with no review value.
- The capture runs (full app stack, Playwright, Remotion) belong on hosted runners; local regeneration was rejected by the owner as too much local setup ("C ist eine schlechte Loesung, weil das sehr aufwaendige actions sind").
- The 1-approval ruleset requirement cannot be satisfied by any human: the owner is the only collaborator. It is satisfied today only by admin bypass merges that skip every rule at once, which is the weakest possible outcome.

## Decisions (owner, 2026-12-20 chat)

1. **Direct push (A)** over auto-merged bot PRs (B: PR objects remain, rejected) and over local on-demand regeneration (C: rejected above). Assets stay committed; they are deliberately reviewed nowhere.
2. **Ruleset 18702224 on `main` changes** (owner action, via API):
   - `required_approving_review_count` -> 0: ordinary PRs merge on green required checks instead of a blanket admin bypass. Review-thread resolution and the two required aggregators stay.
   - `dismiss_stale_reviews_on_push` -> true: if a second developer ever arrives, a rewrite invalidates stale approvals instead of riding them past the gates.
   - release-please App added as bypass actor (`bypass_mode: always`): a token of this App can push to `main` past the ruleset. Deliberate accepted risk: a compromised workflow holding the App secret can rewrite `main` unchecked. Accepted because the App is least-privilege (contents/pull-requests/issues on this repository) and already holds that role for release-please.
3. **CodeQL skips the release PR** — made 2026-12-20 on the argument that the release PR diff is version-copy only and its CodeQL run (~2 min wall clock per rewrite, 363 rewrites so far) proves nothing. **Reversed by the owner on 2026-12-21 before implementation:** `.github/workflows/codeql.yml` keeps its `pull_request` trigger unfiltered on purpose — Scorecard's SAST check counts a merged PR as checked only when its head carries a completed CodeQL run (alert #10), so skipping release PRs would chronically cost score points. `codeql.yml` is not changed by this design; release PRs keep their analysis.

## Behavior

- `screenshots.yml` and `demo-videos.yml` end in a direct publish: the capture leaves its output in the worktree and `scripts/media_push.py` publishes it (same message convention, `Captured-from` trailer preserved). It fetches `main`, runs the stale guard against the family's record file (a newer capture on main wins; exit 0 with a notice instead of overwriting; until the first record has landed the guard falls back to the trailer of main's last commit touching the paths), builds the publication directly on fetched main: the publication asserts exactly what this capture owns - a push capture with a shot selection asserts its selected frames' files (the workflow passes them as repeatable `--assert` paths, built from the manifest) plus everything the worktree changed or removed under the family paths, so unselected frames keep fetched main's versions and a queued earlier publication's fresher frames are not reverted by this run's older checkout; a full dispatch or schedule capture passes no `--assert` (its checkout is `main`) and asserts via the worktree diff alone, so every frame the capture rewrote lands; a `--assert` path absent from the worktree fails the run instead of silently removing main's file; and main-side files the capture never had are left alone. A rebase and its conflicts do not exist. Every publication also records the capture base in the family's `.captured-from` record - carried by the same commit when bytes changed, published as a record-only commit when the capture base moved but no byte did (a change to no frame or film) - pushes `HEAD:main`, and retries fetch/guard/build/push up to 3 times on rejection. A scheduled no-op at a recorded base pushes nothing: the record's last touch is main's tip. The `Captured-from` trailer names the revision that produced the assets, never the publication checkout - the demo-film publish copies the films into a `main` checkout and takes its base from `github.sha`, the render revision. Never force-push. The issue-fallback reporting (`ci/screenshots`, `ci/demo-videos`) stays.
- Concurrency groups `screenshots` / `demo-videos`, `cancel-in-progress: false`: a queued media run must not fight itself.
- `ci.yml` and `release-please.yml` add `paths-ignore: ['assets/**', 'docs/screenshots/**']` to their `push: main` trigger only (never to `pull_request`), so a media commit causes no release-PR rewrite and no CI run. `scorecard.yml` stays unfiltered (cheap, whole-tree by design). The release-please.yml header records why the old 3000-files path-filter skip cannot recur for media-only pushes: they can never touch the manifest, and a large code diff still matches the trigger.
- `codeql.yml` is unchanged: release PRs keep their unfiltered `pull_request` analysis (decision 3 was reversed), so the media-only push filter is the only post-merge saving.
- The PR-lookup helpers become obsolete: `scripts/demo_video_pr.py` and, once its last consumer is gone, `scripts/screenshots_pr.py` are removed with their tests.

## Non-goals

- No change to media trigger rules (UI-path filter, `Screenshots: regenerate`/`Demo videos: regenerate` footers, weekly schedule).
- No artifact/external hosting of assets.
- No *new media-specific* Playwright/browser E2E for this change: the existing `settings` smoke suite stays the harness proof for a `.github/workflows/` change (CONSTRAINTS rule 2; `scripts/affected.py` maps a harness change to it), and the proof specific to this design is the post-merge `workflow_dispatch` (exactly one direct commit per run, no bot PR, no release-PR rewrite afterwards).

## Ruleset change (applied)

Applied to ruleset 18702224 on `main` on 2026-12-21 via the API, and verified by
a `GET` of the ruleset afterwards:

- `required_approving_review_count`: 0 (was 1).
- `dismiss_stale_reviews_on_push`: true (was false).
- Bypass actors: the repository admin role and the release-please App
  (Integration 5465757), both `bypass_mode: always`.
- `require_last_push_approval`: true at apply time; an owner edit on the same
  day (2026-12-21T08:19:59Z) turned it off and added `SonarCloud Code
  Analysis` as a third required status check beside `ci-required` and
  `release-gates-required`.
- Unchanged: `require_extra_approval_for_unattributed_changes`, review-thread
  resolution, and `merge` as the only merge method.
