# Release Artifact Identity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The tested image digest is the only identity carried from the build through the gates, signature, attestations and tags; the version tag is immutable; the shared tags are updated by a separate serialized job from the successfully verified versions.

**Architecture:** `publish.yml` emits the pushed digest from `container`, passes `$IMAGE@$DIGEST` to the shared gate workflow, and in `publish` signs, attests and verifies that digest before promoting the version tag idempotently and publishing the draft last. A new `shared-tags` job owns the global `publish-promote` lane and recomputes the newest eligible version inside it.

**Tech Stack:** GitHub Actions, bash/jq/python in workflow steps, pytest contract tests with stubbed tools (docker, cosign, gh, syft), actionlint/zizmor, just.

**Spec:** `docs/superpowers/specs/2026-12-24-release-artifact-identity-design.md` (this plan argues from it).

## Global Constraints

- Lane A: per task one implementer and one reviewer; one whole-branch review at the end; no merge, no release. Real signature, tag or registry steps only inside tests/simulations, never against a real registry.
- Conventional commits; hidden types (`ci`, `test`, `chore`) carry no `User-visible` line; agent commits end with `Assisted-by: OpenCode (<model>)`, no `--no-verify`, no force push.
- Workflow tests live in `app/kernel/tests/test_release_pipeline.py` in its existing style (real YAML loaded with `BaseLoader`, real step scripts executed with stubbed commands on PATH, no network). Replace the old-order assertions; do not weaken them.
- No new mandatory gate, no new required check. A `.github/workflows/` change owes the `settings` smoke suite (CONSTRAINTS rule 2) through `just test-e2e-local` (bounded subset locally, full suite in PR CI).
- Every log ends with a line `EXIT=<code>`; heavy gates run through `heavy-slot`; output read, not assumed.

---

### Task 1: The digest from the build to the gates

**Files:**
- Modify: `.github/workflows/publish.yml` (container job outputs), `.github/workflows/release-gates.yml` (container outputs), `.github/workflows/_container-gates.yml` (image input check)
- Test: `app/kernel/tests/test_release_pipeline.py`

**Interfaces:**
- `container` job outputs add `digest` (digest this run's push recorded on the local image's `RepoDigests`, `sha256:<64 hex>`), read with `docker image inspect` after the push, not by rereading the shared `sha-<commit>` tag.
- `container-gates` `with.image` is `${{ needs.resolve.outputs.image }}@${{ needs.container.outputs.digest }}` in both callers.

- [ ] **Step 1: Failing tests first.** Assert the container job reads the digest after pushing and emits `digest`; both callers pass `image@digest` (not a tag); `_container-gates.yml` rejects an `image` without `@sha256:<64 hex>` before any `docker pull` and verifies the pulled image's digest equals the requested digest. Red proof against the unmodified workflows.
- [ ] **Step 2: Implement** the outputs, the caller wiring and the gate-side check (all three gates in `_container-gates.yml` receive the same input; the check lives where the workflow's structure requires it).
- [ ] **Step 3: Green** - `just test-file app/kernel/tests/test_release_pipeline.py` three times; record evidence.

### Task 2: Sign, attest, verify the digest, then promote the version tag

**Files:**
- Modify: `.github/workflows/publish.yml` (publish job steps and order)
- Test: `app/kernel/tests/test_release_pipeline.py`

**Interfaces:**
- `publish` consumes `needs.container.outputs.digest`; every image reference in the job is `${{ needs.resolve.outputs.image }}@${{ needs.container.outputs.digest }}`.
- No `$SOURCE` candidate-tag resolution remains in the promotion or signing steps.

- [ ] **Step 1: Failing tests first.** Assert the order: sign (digest), SBOM of the digest, SBOM attestation, provenance attestation, `cosign verify` (identity regexp + OIDC issuer), `cosign verify-attestation` for the SBOM predicate type and for provenance (same identity), then version-tag promotion; a failure at each of sign / SBOM / each attestation / each verify leaves the version tag untouched; an existing version tag with a different digest fails and is not overwritten; the same digest resumes idempotently; each moved target is read back and compared; the draft is published as the last step of the job with `--latest=false`; the shared tags are not decided or moved in this job. Red proof against the unmodified workflow.
- [ ] **Step 2: Implement** the reordered job and the idempotency/read-back/refusal logic.
- [ ] **Step 3: Green** - three runs of the test file; record evidence.

### Task 3: `shared-tags` job in its own serialized lane

**Files:**
- Modify: `.github/workflows/publish.yml` (new job `shared-tags`, job-level concurrency moves there)
- Test: `app/kernel/tests/test_release_pipeline.py`

**Interfaces:**
- `shared-tags` needs `publish`; concurrency group `publish-promote`, `cancel-in-progress: false`; `publish` has no job-level concurrency.
- Inside the job: list active GHCR version tags, parse strict MAJOR.MINOR.PATCH, compute newest overall and the newest version in every active `MAJOR.MINOR` line, read each newest version tag's digest, move `:latest` and every active `:<major.minor>` to those digests, read each moved tag back and compare, and set the GitHub Latest designation separately on the newest published (non-draft) release; `resolve` rejects a non-strict version before any publication.

- [ ] **Step 1: Failing tests first.** Assert the job wiring and concurrency (global non-cancelling lane on `shared-tags` only); execute the decision/move script against a fake registry and assert newest selection, per-line `:major.minor`, read-back mismatches failing the job, a malformed version failing closed, and no move when nothing is newer. Red proof against the unmodified workflow.
- [ ] **Step 2: Implement** the job and its script.
- [ ] **Step 3: Green** - three runs of the test file; record evidence.

### Task 4: Overlap, displacement and retry simulations; whole-branch gates

**Files:**
- Test: `app/kernel/tests/test_release_pipeline.py`
- Modify: only if a simulation exposes a defect (fix in the task's own code, flagged in the report)

- [ ] **Step 1: Simulations** with the isolated fake registry and stubbed toolchain: (a) three overlapping releases: each gets its immutable version tag, signature and attestations; a displaced waiting run (cancelled from the pending slot) leaves its version reachable because the executing run recomputes the shared tags from all active version tags; `:latest` ends on the newest version, no downgrade by an older or late run; (b) interruption between version tag and shared tag: a retry with the same digest resumes idempotently; (c) a tampered candidate tag after the build is never used: every gate and the publish job pull by digest; (d) signature, SBOM or provenance failure leaves all tags unchanged and the draft private.
- [ ] **Step 2: Whole local gates** on the branch before whole-branch review: `just test-file app/kernel/tests/test_release_pipeline.py` three times, `just test-file app/kernel/tests/test_affected.py`, `just lint`, `heavy-slot … just check`, actionlint and zizmor on the workflows, and the bounded `settings` smoke suite via `just test-e2e-local`.
- [ ] **Step 3: Whole-branch review** and PR; no merge, no release. Owner rollout step (finish or stop old promotion runs) recorded in the PR body.

## Owner Steps (outside the repo, before the first live publish with the new workflow)

1. Finish or stop active runs of the old `publish.yml` promotion so old and new job shapes never share the `publish-promote` group at once.