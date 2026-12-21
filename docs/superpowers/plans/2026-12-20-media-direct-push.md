# Media Direct-Push Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Screenshots and demo-film workflows commit their assets directly to `main`; the ruleset drops the unmeetable approval requirement.

**Architecture:** A small, tested Python helper (`scripts/media_push.py`) owns commit-push-retry, stale guard and rebase; both workflows call it with an App token whose App is a ruleset bypass actor. Trigger filters keep media pushes from retriggering post-merge workflows.

**Tech Stack:** GitHub Actions, Python 3.14 stdlib, pytest, just/uv, actionlint+zizmor.

**Spec:** `docs/superpowers/specs/2026-12-20-media-direct-push-design.md` (this plan argues from it).

## Global Constraints

- No `--no-verify`, no force push. Conventional commits; hidden types (`ci`, `chore`, `test`) carry no `User-visible` line. Agent commits end with the trailer `Assisted-by: OpenCode (<model>)`.
- Bot commits carry no `Screenshots: regenerate` / `Demo videos: regenerate` footer (self-trigger guard).
- `paths-ignore` goes on the `push` trigger only, never on `pull_request`.
- The bypass is a deliberate owner-accepted risk (spec, decision 2).
- No *new media-specific* Playwright/browser E2E: the existing `settings` smoke suite stays the harness proof for a `.github/workflows/` change (CONSTRAINTS rule 2; `scripts/affected.py` maps a harness change to it), and the post-merge `workflow_dispatch` is the live proof (spec, non-goals).

## Owner Steps (outside the repo, before the first live run)

1. Ruleset 18702224 (`main`): `required_approving_review_count` -> 0; `dismiss_stale_reviews_on_push` -> true; add the release-please App as bypass actor (`bypass_mode: always`, `actor_type: Integration` with the App's numeric ID).
2. Verify: `gh api repos/jmerifjKriwe/narrare/rulesets/18702224` shows the new values.
   Status: approvals and dismiss values pending the App ID (open item in the spec); the controller performs this change on the owner's behalf once the ID is known.

---

### Task 1: `scripts/media_push.py` + tests

**Files:**
- Create: `scripts/media_push.py`
- Test: `scripts/tests/test_media_push.py`

**Interfaces (produces; consumed by Tasks 2 and 3):**
- `parse_captured_from(message: str) -> str | None`
- `latest_capture(rev: str, paths: Sequence[str]) -> str | None` - the `Captured-from` trailer of the last commit on `rev` touching `paths`
- `is_superseded(capture: str, latest: str | None) -> bool` - true when main's recorded capture is a strict descendant of `capture` (a newer capture got there first); an equal or older record is not superseded
- CLI: `media_push.py --push-url URL --message MSG --capture-base SHA --record PATH --paths PATH [--paths ...] [--retries 3]` (`--record` is required since [review amendments](#review-amendments-2026-12-21), F2)

**Behavior (ruling: the CLI commits the staged changes itself - the workflow only stages):**
1. Commit the staged changes with `--message` (skip the commit when nothing is staged).
2. `git fetch <push-url> main`
3. Stale guard: read the record with the trailer fallback (`git show FETCH_HEAD:<record>`, falling back to `latest_capture(FETCH_HEAD, paths)` when the record is absent; a foreign/unresolvable id is never superseded per the amendments), and if `is_superseded(--capture-base, recorded)`, exit 0 with a notice and push nothing.
4. `git rebase FETCH_HEAD` (conflict: `--abort`, exit 1).
5. If the resulting tree is identical to `FETCH_HEAD` (empty diff) and the capture base is newer than the last trailer, replace the no-op commit with `--allow-empty` so the trailer advances; if the tree is identical and the trailer is already current, exit 0. *(Superseded by the [review amendments](#review-amendments-2026-12-21) below: this step writes the family's `.captured-from` record commit instead - a record write is always a real path change, never an empty commit.)*
6. `git push <push-url> HEAD:main` (plain push; a rejection is never resolved with force).
7. On rejection repeat steps 2-6 up to `--retries` times, then exit 1.

- [ ] **Step 1: Write the failing tests** - at least: `test_parse_captured_from_reads_trailer`, `test_superseded_capture_exits_zero_without_push` (remote with a newer capture; temp repos + injectable git runner), `test_push_retries_after_remote_moved`, `test_conflict_aborts_and_returns_one`, `test_identical_tree_advances_trailer_with_empty_commit`, `test_nothing_staged_skips_commit`.
- [ ] **Step 2: Run red** - `just test-file scripts/tests/test_media_push.py` -> FAIL (module missing).
- [ ] **Step 3: Implement** - the functions above, stdlib only (`subprocess`, `argparse`), style per `scripts/tests/` neighbors (`from __future__ import annotations`, module docstring explaining the why).
- [ ] **Step 4: Run green** - same command -> PASS, output pristine.
- [ ] **Step 5: Commit** - `test(scripts): pin the media push retry and stale guard`.

### Task 2: `screenshots.yml` pushes directly

**Files:**
- Modify: `.github/workflows/screenshots.yml` (header; the publish steps ~184-446; issue fallback ~449-509 stays)
- Keeps: `scripts/screenshots_pr.py` (still consumed by `scripts/demo_video_pr.py`; removed in Task 3)

**Consumes (Task 1):** the `media_push.py` CLI.

- [ ] **Step 1:** Concurrency group `screenshots-main`, `cancel-in-progress: false`.
- [ ] **Step 2:** App-token step (`actions/create-github-app-token` with `secrets.RELEASE_PLEASE_CLIENT_ID`/`secrets.RELEASE_PLEASE_PRIVATE_KEY`, `contents: write`) in the publish job; credential helper keeps the token out of argv, as today.
- [ ] **Step 3:** Remove the pending-PR lookup and adoption (the `scripts.screenshots_pr` call, branch adoption and stacking, ~305-403); keep the staging (mirror / orphan cleanup); keep the `Captured-from` trailer; replace branch push + `gh pr create` with the `media_push.py` call using `--paths assets/screenshots --paths docs/screenshots`.
- [ ] **Step 4:** Rewrite the header comment: no PR, no review, bypass documented (spec decision 2).
- [ ] **Step 5:** Lint - `heavy-slot run "check" -- just check` -> green (actionlint/zizmor; if the slot times out with exit 75, report blocked - never run the gated command directly).
- [ ] **Step 6: Commit** - `ci(screenshots): push regenerated assets directly to main`.

### Task 3: `demo-videos.yml` pushes directly

**Files:**
- Modify: `.github/workflows/demo-videos.yml` (header; branch/adoption ~218-252; push ~301-305; PR/comment ~307+)
- Remove: `scripts/demo_video_pr.py`, `scripts/screenshots_pr.py` and their tests (orphaned by this task; grep consumers first and report any survivor)

**Consumes (Task 1):** the `media_push.py` CLI.

- [ ] **Step 1:** Concurrency group `demo-videos-main`, `cancel-in-progress: false`.
- [ ] **Step 2:** Remove the film-PR adoption and `--force-with-lease`; App token as in Task 2; `media_push.py` with `--paths assets/video`; keep the issue fallback.
- [ ] **Step 3:** Rewrite the header comment as in Task 2.
- [ ] **Step 4:** Lint as in Task 2.
- [ ] **Step 5: Commit** - `ci(demo-videos): push rendered films directly to main`.

### Task 4: Filter follow-up runs

**Files:**
- Modify: `.github/workflows/ci.yml` (push trigger, ~6-10)
- Modify: `.github/workflows/release-please.yml` (push trigger, ~31-34, plus its header comment)

- [ ] **Step 1:** Add `paths-ignore: ['assets/**', 'docs/screenshots/**']` to both `push: branches: [main]` triggers - never to `pull_request`. Comment why: media commits change nothing these runs test; for release-please, record why the old 3000-files path-filter skip cannot recur for media-only pushes (spec, behavior).
- [ ] **Step 2:** Leave `scorecard.yml` unfiltered - justify in one line in the same commit body area (cheap, whole-tree by design).
- [ ] **Step 3:** Lint as in Task 2. **Commit** - `ci: ignore media-only pushes in post-merge runs`.

### Task 5: CodeQL skips the release PR

**DROPPED 2026-12-21 — owner decision; CodeQL stays on release PRs (Scorecard SAST, alert #10). Do not implement.**

**Files:**
- Modify: `.github/workflows/codeql.yml` (header ~4-7; `analyze` job)

- [ ] **Step 1:** Add a gate job on the pattern of `release-gates.yml`'s `changes` job (~41): checkout + `.github/actions/release-pr`; `analyze` gains `needs` and `if: needs.<gate>.outputs.release_pr != 'true'`.
- [ ] **Step 2:** Update the header comment (release PR = version copies only; main and schedule scanning unchanged).
- [ ] **Step 3:** Lint as in Task 2. **Commit** - `ci(codeql): skip the release pull request`.

### Task 6: Documentation

**Files:**
- Modify: `docs/architecture/github.md` (workflow table; ruleset section ~192-202)
- Modify: `CONTRIBUTING.md` (~202-265)
- The spec already exists at `docs/superpowers/specs/2026-12-20-media-direct-push-design.md` and this plan at `docs/superpowers/plans/2026-12-20-media-direct-push.md` (committed at setup; nothing to create here)

- [ ] **Step 1:** github.md: screenshots/demo-films as direct push; ruleset: approvals 0, stale-dismiss true, App bypass actor (marked done when the ruleset change has landed).
- [ ] **Step 2:** CONTRIBUTING: describe the direct commit instead of the bot PR; note the missing asset review.
- [ ] **Step 3: Commit** - `chore(docs): record the media direct-push decision`.

## Verification

- Local: `just test-file scripts/tests/test_media_push.py` and `heavy-slot run "check" -- just check` -> green.
- No *new media-specific* Playwright/browser E2E - a workflow change proves nothing new in a browser; the `settings` smoke suite remains the harness proof for `.github/workflows/` changes, and the post-merge `workflow_dispatch` is the live proof.
- After merge (the real proof): `workflow_dispatch` of screenshots and demo-videos; expect exactly one direct commit on `main` per run, no bot PR, no release-PR rewrite afterwards.
- Prerequisite: the ruleset change (approvals 0, stale-dismiss, App bypass) has landed.

Routing: Lane A (non-capability folders, ruleset change, docs and spec). One implementer and one reviewer per task, whole-branch review at the end.

## Review amendments (2026-12-21)

Findings from the PR review and the merge conflict, ruled by the controller and implemented in fix wave 2:

- **C1 - unshallow before the guard compares** (wave 1): the workflows' depth-1 checkouts are completed with `git fetch --unshallow` before the stale guard's `merge-base --is-ancestor` runs; otherwise the first steady-state run after a capture landed died on commits it could not name.
- **I1 - the workflow-shaped already-current fast path** (wave 1): nothing staged, main at the captured commit, identical tree - the run exits 0 and pushes nothing, so a scheduled no-op stacks no commit. Wave 2 keys this fast path on the record file instead of the captured commit (F2).
- **F1 - the render revision as capture base**: the demo-film publish takes its capture base from `CAPTURE_BASE: ${{ github.sha }}` (the revision the render jobs rendered), not from the publish checkout's `git rev-parse HEAD` - that checkout is `main` and only stages, and a base read from it let a retried older render overwrite newer films.
- **F2 - the record file replaces the empty commit**: every publication records its capture base in the family's `--record` file (`docs/screenshots/.captured-from`, `assets/video/.captured-from`); the guard reads it (trailer fallback until the first record lands), a no-op at a moved base pushes a record commit instead of an empty commit, and the steady-state fast path keys on the record. The empty-commit argument in Task 1's behavior (step 5) was the bug: a commit that changes no path is invisible to the guard, so a retried older run could overwrite a newer validated capture.
- **F3 - the SonarCloud consequence in github.md**: the required `SonarCloud Code Analysis` check is skipped for the release PR, Dependabot-authored PRs and fork PRs (no `SONAR_TOKEN` on forks), so those PRs never receive the status and merge only through the admin bypass; recorded in the ruleset section of `docs/architecture/github.md`. Ruleset, `ci.yml` and the required checks are unchanged - the owner decides that separately.
- **F4/F5 - wording**: the `is_superseded` contract under Task 1 is corrected (true when main's recorded capture is a strict descendant of `capture`; an equal or older record is not superseded), and the "no Playwright/browser E2E" constraint means no *new media-specific* E2E - the `settings` smoke suite stays the harness proof for the workflow change (CONSTRAINTS rule 2), and the post-merge `workflow_dispatch` is the live proof.
- **W - record-only rebase conflicts resolve with the capture base** (wave 4): when `git diff --name-only --diff-filter=U` lists only the record file, the conflict is resolved by writing this run's capture base, staging it and continuing the rebase (a failed continue aborts and exits 1); any other conflicted path still aborts and exits 1, so a newer record-only commit no longer kills a publication whose assets merge cleanly.
- **W2 - build the publication on fetched main, no rebase** (wave 5): the publication is built directly on fetched main — the family paths are replaced wholesale with the capture's output in a throwaway `.git/media-push-index` index (`read-tree FETCH_HEAD`, `update-index` for every checkout or worktree family file, `--force-remove` for a file the capture dropped, `write-tree`, `commit-tree -p FETCH_HEAD`, then `reset --hard` on the detached checkout) and pushed as a plain `HEAD:main`. A commit that carried only the frames differing from its own checkout left a stale frame on main whenever a concurrent publication had already landed a different byte for a path the newer capture reproduced unchanged; replacing the family wholesale cannot, main-side files the capture never had are left alone, and the rebase with its conflict handling is deleted. The workflows stage nothing (`git add` lines removed) and the kernel pins assert the hand-off without a staging step.
- **F6 - a partial capture asserts its selection, not the family** (wave 6): the wholesale family replacement reverted main's fresher unselected frames whenever a push capture's older checkout held stale bytes for them (a queued earlier publication had landed them from a newer capture), while the record claimed the newer capture base - and the demo films had the mirror problem. `scripts/media_push.py` gains repeatable `--assert PATH` (validated like `--record`, inside the `--paths` trees): the publication stages exactly the assert set - the worktree's changes and deletions under the family paths, the brand-new files, the asserted frames whether or not their bytes differ from the checkout, and the record - and leaves fetched main's bytes for everything else; an asserted file absent from the worktree fails the run. `screenshots.yml` builds one `--assert` per selected frame from a new `scripts/screenshot_manifest --files-for-shots` CLI and passes none for a dispatch or schedule (their checkout is `main`, so the worktree diff alone asserts the full capture); the demo-film publish asserts each recipe's film and its suggestions file.
