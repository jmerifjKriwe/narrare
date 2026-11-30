# Tag-driven container release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build, gate, promote and sign the container from the release tag, and publish the GitHub Release only after every gate succeeds.

**Architecture:** release-please creates a draft Release and an immediate tag. `publish.yml` runs on `push: tags: ['v*']`, owns the four container gates, builds one candidate from the tag, promotes one digest, and publishes the draft last. Ordinary PR CI keeps `ci-required` as its only required check; under PR #1084 it retains the independent Stage-2 approval gates and `video-check` while the old PR-digest release handoff stays retired.

**Tech Stack:** GitHub Actions, Docker Buildx, GHCR, Cosign, release-please, PyYAML/pytest, just.

**Spec:** `docs/superpowers/specs/2026-11-30-tag-driven-release-design.md`

> **PR #1084 union override (2026-11-30):** The tag-driven workflow supersedes
> the old PR-digest release handoff only. Stage-2 `video-check` and the four
> approval-triggered `container*` gates remain in `ci.yml` as independent
> pre-merge checks; `publish.yml` builds and promotes the tagged commit.

## Global Constraints

- Actions are pinned by commit SHA with a trailing release comment.
- `.github/workflows/` changes owe the `settings` smoke suite.
- The release draft is published only by the final successful step.
- No new required status check or ruleset change; admin bypass stays.
- Broken Release entries are deleted only after the first green tag-driven publish; Git tags stay.
- No task commit lands before its independent review is green; the controller commits after review.
- Code, tests and developer documentation are English.

## Review Focus

- A tag event arrives before the draft Release: the workflow waits boundedly and fails without publishing.
- Any container gate fails: promotion and `--draft=false` never run; the draft remains private.
- All gates use one candidate digest: downstream jobs pull `:sha-<tag commit>` and promotion names that same source.
- Previous releases lack images: upgrade walks backward to the first existing version image; registry outages fail.
- A manual dispatch targets a missing or already-published release: it fails closed and never republishes or rebuilds a public release.

---

### Task 1: Move release artefact gates to the tag workflow

**Files:**
- Create: `app/kernel/tests/test_release_pipeline.py`
- Modify: `release-please-config.json:1-34`
- Modify: `.github/workflows/publish.yml:1-169`
- Modify: `.github/workflows/ci.yml:3-26,376-724,726-818`
- Test: `app/kernel/tests/test_release_pipeline.py`

**Interfaces:**
- Consumes: existing `.github/actions/container-smoke`; existing four container gate implementations.
- Produces: tag-triggered `Publish` workflow with jobs `container`, `container-e2e`, `container-upgrade`, `container-external`, `publish`; ordinary CI retains the independent Stage-2 review gates and `video-check`.

- [ ] **Step 1: Write failing tests for the release contract**

Create `app/kernel/tests/test_release_pipeline.py` with PyYAML and JSON loaders. Assert:

```python
config["draft"] is True
config["force-tag-creation"] is True
workflow["on"]["push"]["tags"] == ["v*"]
"release" not in workflow["on"]
workflow["on"]["workflow_dispatch"]["inputs"]["tag"]["required"] is True
```

For `ci.yml`, assert the PR #1084 union: `pull_request_review`, `video-check`, all four `container*` jobs, their approval guards, and their `ci-required` needs/env/verdict wiring remain. For `publish.yml`, assert the four gate jobs and final `publish` job exist, `publish` needs all gates, and the last publish step contains `gh release edit "$TAG" --draft=false --latest` while no earlier step does.

- [ ] **Step 2: Run the tests and verify the expected red**

Run: `just test-file app/kernel/tests/test_release_pipeline.py -v`
Expected: FAIL because the config keys are absent and `publish.yml` has a release trigger; the PR #1084 union assertions also protect the retained Stage-2 gates.

- [ ] **Step 3: Add a shell-verdict test for previous-release selection and verify red**

Extract the future `Find the previous release's image` step from the parsed workflow and execute it with fake `gh` and `docker` executables in `tmp_path`. Cover: newest release missing image falls back to an older existing image; no releases skips; an inspect error other than not-found fails. Run the same test command and expect FAIL because the tag-driven step does not exist yet.

- [ ] **Step 4: Add root `draft: true` and `force-tag-creation: true`**

Place both beside `always-update` in `release-please-config.json`; leave package-specific settings unchanged.

- [ ] **Step 5: Replace `publish.yml` triggers and header**

Use `push.tags: ['v*']` plus the existing `workflow_dispatch.inputs.tag`; remove `release: published`; use per-tag concurrency with `cancel-in-progress: false`; explain that the tag is the released source and the draft stays private until the final step.

- [ ] **Step 6: Resolve the tag and wait for its draft**

Resolve `TAG` from `inputs.tag || github.ref_name`, `VERSION="${TAG#v}"`, `COMMIT` from the checked-out tag, `IMAGE="ghcr.io/${GITHUB_REPOSITORY,,}"`, `MAJOR_MINOR="${version%.*}"`, and `SOURCE="$IMAGE:sha-$COMMIT"`. Wait boundedly for `gh release view "$TAG"` and require `isDraft == true`; timeout or an already-published release fails.

- [ ] **Step 7: Move `container` into `publish.yml`**

Copy the existing build, 450 MB check, shared smoke and candidate push. Build with `REVISION=<tag commit>` and push `SOURCE`; no PR-head expression remains in `publish.yml`.

- [ ] **Step 8: Move the three downstream container gates**

Copy `container-e2e`, `container-upgrade` and `container-external`; each needs `container`, checks out the tag, and pulls `SOURCE`. Change upgrade lookup to walk `gh release list --exclude-drafts --json tagName` newest-first, inspect each `:${tag#v}`, choose the first existing manifest, skip only when none exists, and fail on other inspect errors.

- [ ] **Step 9: Add the final `publish` job**

It needs all four gates, runs only after success, uses the `release` environment and existing permissions, logs in to GHCR, promotes `SOURCE` to version/minor/latest, installs the pinned Cosign action, signs the digest, appends digest and candidate size to the draft notes, and runs `gh release edit "$TAG" --draft=false --latest` as the last step. On failure, append a draft-only warning and exit non-zero without publishing.

- [ ] **Step 10: Retain the Stage-2 approval gates under the PR #1084 union**

Keep `pull_request_review`, its concurrency suffix and review guards; keep all four `container*` jobs and their `needs`, environment values, review-mode verdict block and release-PR skip entries in `ci-required`. Keep `video-check` required and judged. Release-PR detection, `version-bump`, normal PR gates and the single required context stay; only the old PR-digest release handoff is retired.

- [ ] **Step 11: Run the contract tests**

Run: `just test-file app/kernel/tests/test_release_pipeline.py -v`
Expected: PASS.

- [ ] **Step 12: Run workflow lint and the fast gate**

Run: `just check`
Then run the repository's pinned workflow-lint command or the `workflow-lint` job's actionlint/zizmor commands locally.
Expected: PASS with no new suppressions.

- [ ] **Step 13: Run the required settings smoke E2E**

Run: `just test-e2e-file app/capabilities/settings/e2e/test_settings_e2e.py`
Expected: PASS.

- [ ] **Step 14: Self-review the complete uncommitted diff**

Read `git diff --stat` and `git diff -U10`. Confirm PR-head expressions remain only in the independent Stage-2 pre-merge gates, none remain in `publish.yml`, no release trigger remains in `publish.yml`, the draft publish is last, and normal PR conditions keep their review guards. Do not commit; the controller commits after independent review.

### Task 2: Update the release record and operational proof checklist

**Files:**
- Modify: `docs/architecture/github.md:14-28,81-93`
- Modify: `docs/superpowers/specs/2026-11-06-release-process-design.md:141-161,225-240`
- Modify: `docs/user/install.md:54-56`
- Modify: `docs/superpowers/specs/2026-11-30-tag-driven-release-design.md` proof section

**Interfaces:**
- Consumes: Task 1 workflow shape and test names.
- Produces: documentation that matches the tag-driven flow and an explicit post-merge proof/cleanup runbook.

- [ ] **Step 1: Update the workflow map and `ci-required` description**

`ci.yml` retains the PR #1084 review/container gates and `video-check`; `publish.yml` lists tag/dispatch triggers and the five tag-driven jobs; document that the draft is published last and `ci-required` remains the only required check.

- [ ] **Step 2: Mark the old approval-artefact design as superseded**

Keep the historical decision, but state that v0.6.x exposed the PR-approval handoff as unreliable and link the new design. Record the PR #1084 override: only that handoff is superseded; the independent Stage-2 pre-merge gates remain. Update install wording so digest notes describe the tag-built image.

- [ ] **Step 3: Add the live proof and cleanup checklist**

Record: v0.6.2 draft/tag exists; four gates pass; upgrade chooses v0.3.1; version/minor/latest share one digest; release is published only afterward. Then list the five `gh release delete` commands without `--cleanup-tag` and tag/latest verification.

- [ ] **Step 4: Run static prose checks**

Run the repository's documentation/static check command used by `just check` or the relevant pre-commit hooks on the changed docs.
Expected: PASS.

- [ ] **Step 5: Self-review the complete uncommitted diff**

Read `git diff --stat` and `git diff -U10`; confirm the map, historical spec, install wording and proof checklist agree. Do not commit; the controller commits after independent review.
