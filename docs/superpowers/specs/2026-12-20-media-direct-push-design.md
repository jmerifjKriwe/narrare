# Media Direct-Push Design

Date: 2026-12-20
Status: approved in planning chat; owner decisions recorded below

## Intent

The screenshots and demo-film workflows stop opening bot pull requests. Both commit their generated assets straight to `main` with a GitHub App token that the main ruleset allows to bypass branch protection. Two adjacent CI frictions are fixed in the same change: the release pull request no longer runs CodeQL, and media-only pushes no longer retrigger post-merge workflows.

## Why

- Bot PRs (the churn behind #1390/#1391 and the weekly screenshot PRs) cost a manual merge each run although their payload is generated, deterministic output with no review value.
- The capture runs (full app stack, Playwright, Remotion) belong on hosted runners; local regeneration was rejected by the owner as too much local setup ("C ist eine schlechte Loesung, weil das sehr aufwaendige actions sind").
- The release PR diff is version-copy only; its CodeQL run (~2 min wall clock per rewrite, 363 rewrites so far) proves nothing.
- The 1-approval ruleset requirement cannot be satisfied by any human: the owner is the only collaborator. It is satisfied today only by admin bypass merges that skip every rule at once, which is the weakest possible outcome.

## Decisions (owner, 2026-12-20 chat)

1. **Direct push (A)** over auto-merged bot PRs (B: PR objects remain, rejected) and over local on-demand regeneration (C: rejected above). Assets stay committed; they are deliberately reviewed nowhere.
2. **Ruleset 18702224 on `main` changes** (owner action, via API):
   - `required_approving_review_count` -> 0: ordinary PRs merge on green required checks instead of a blanket admin bypass. Review-thread resolution and the two required aggregators stay.
   - `dismiss_stale_reviews_on_push` -> true: if a second developer ever arrives, a rewrite invalidates stale approvals instead of riding them past the gates.
   - release-please App added as bypass actor (`bypass_mode: always`): a token of this App can push to `main` past the ruleset. Deliberate accepted risk: a compromised workflow holding the App secret can rewrite `main` unchecked. Accepted because the App is least-privilege (contents/pull-requests/issues on this repository) and already holds that role for release-please.
3. **CodeQL skips the release PR** (version-copy-only diff). `main`, the weekly schedule and PR scanning are unchanged; CodeQL is advisory and names no required check.

## Behavior

- `screenshots.yml` and `demo-videos.yml` end in a direct publish: stage the regenerated assets, then `scripts/media_push.py` commits them (same message convention, `Captured-from` trailer preserved), fetches `main`, runs the stale guard (a newer capture on main wins; exit 0 with a notice instead of overwriting), rebases onto `main` (conflict: abort, exit 1), adds the trailer-advancing empty commit only when the tree is unchanged but the capture base moved, pushes `HEAD:main`, and retries fetch/guard/rebase/push up to 3 times on rejection. Never force-push. The issue-fallback reporting (`ci/screenshots`, `ci/demo-videos`) stays.
- Concurrency groups `screenshots-main` / `demo-videos-main`, `cancel-in-progress: false`: a queued media run must not fight itself.
- `ci.yml` and `release-please.yml` add `paths-ignore: ['assets/**', 'docs/screenshots/**']` to their `push: main` trigger only (never to `pull_request`), so a media commit causes no release-PR rewrite and no CI run. `scorecard.yml` stays unfiltered (cheap, whole-tree by design). The release-please.yml header records why the old 3000-files path-filter skip cannot recur for media-only pushes: they can never touch the manifest, and a large code diff still matches the trigger.
- `codeql.yml` gains a release-pr gate job (same composite action as `release-gates.yml`) and skips `analyze` when the PR is a release PR.
- The PR-lookup helpers become obsolete: `scripts/demo_video_pr.py` and, once its last consumer is gone, `scripts/screenshots_pr.py` are removed with their tests.

## Non-goals

- No change to media trigger rules (UI-path filter, `Screenshots: regenerate`/`Demo videos: regenerate` footers, weekly schedule).
- No artifact/external hosting of assets.
- No Playwright/browser E2E for this change: the proof is the post-merge dispatch (exactly one direct commit per run, no bot PR, no release-PR rewrite afterwards; CodeQL silent on the next release-PR rewrite).

## Open item

The release-please App's numeric App ID (the ruleset bypass actor needs it; private apps are not API-readable). The owner reads it from GitHub Settings -> Developer settings -> GitHub Apps -> narrare-release-please. It blocks only the live verification after merge, not the implementation.
