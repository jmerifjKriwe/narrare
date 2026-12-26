# Release Compose Artifact and Runtime Notices Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every release publishes a `docker-compose.release.yml` asset that pins the app image to the verified digest (override kept), the install guide documents install, upgrade and rollback with compatible database state, and the runtime notices match the components the image ships.

**Architecture:** A stdlib renderer (`scripts/release_compose.py`) turns the repository compose template into a digest-pinned release asset; `publish.yml` renders it from `needs.container.outputs.digest` after the version tag is verified and read back and uploads it to the draft release before publication. `THIRD-PARTY-NOTICES.md` gets a container section checked against the Dockerfile inventory and the lockfile, and the Dockerfile checks the required license texts and web notices in the image.

**Tech Stack:** Python 3.14 stdlib, pytest, GitHub Actions, bash, Dockerfile, just.

**Spec:** `docs/superpowers/specs/2026-12-24-release-compose-and-notices-design.md` (this plan argues from it).

## Global Constraints

- Lane A: per task one implementer and one reviewer; one whole-branch review at the end; no merge, no release. Real release upload, tag or registry steps only inside tests/stubs.
- Conventional commits; hidden types (`ci`, `chore`, `test`) carry no `User-visible` line; agent commits end with `Assisted-by: OpenCode (<model>)`, no `--no-verify`, no force push.
- The pgvector pin in `docker-compose.release.yml` stays unchanged (`test_check_pins.py`). Existing tests that pin the repository compose default (`test_unraid_template.py`) keep their contract.
- A `.github/workflows/` change owes the `settings` smoke suite (CONSTRAINTS rule 2) through `just test-e2e-local` (bounded subset locally, full suite in PR CI; 2 nodes).
- Every log ends with `EXIT=<code>`; heavy gates through heavy-slot; output read, not assumed.
- This branch merges only after #1547 (finding 10): without it the compose asset would pin the manifest digest while the notes and signature use the tag-resolved index digest.

---

### Task 1: The compose renderer

**Files:**
- Create: `scripts/release_compose.py`
- Test: `scripts/tests/test_release_compose.py`

**Interfaces:**
- CLI: `python scripts/release_compose.py --template docker-compose.release.yml --digest sha256:<64hex> --output <path>`; exits non-zero on a bad digest, a template without exactly one app-image default `${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare:latest}` or a template mentioning another narrare image reference.
- Output: the template with only that default replaced by `${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare@sha256:<hex>}`; every other byte (pgvector pin included) identical.

- [ ] **Step 1: Failing tests first.** Valid digest renders a pinned default and keeps `NARRE_IMAGE` override, pgvector digest, all other lines identical; bad digest shapes refused; template without the default or with a second narrare image refused; rendering twice with the same digest is byte-identical.
- [ ] **Step 2: Implement** the renderer.
- [ ] **Step 3: Green** — `just test-file scripts/tests/test_release_compose.py` three times; record evidence.

### Task 2: Publish the versioned compose asset with the release

**Files:**
- Modify: `.github/workflows/publish.yml` (publish job), `docs/architecture/github.md`
- Test: `app/kernel/tests/test_release_pipeline.py`

**Interfaces:**
- In `publish`, after the version tag promotion and read-back and before "Publish the draft": render the artifact with `DIGEST=${{ needs.container.outputs.digest }}` into a temp path and `gh release upload "$TAG" "$asset" --clobber` (so a retry replaces the asset idempotently). Write the rendered file name deterministically (`docker-compose.release.yml`).

- [ ] **Step 1: Failing tests first.** Assert the step exists after promotion/read-back and before the draft publication, runs the renderer with the digest output (never a tag resolution), uploads the asset as `docker-compose.release.yml` with `--clobber`; behaviour tests with stub gh/docker: rendered artifact contains the tested digest, a retry with the same digest uploads identical content, a failed upload skips draft publication (failure semantics like the other steps); an existing test list of publish step names updated; docs mention the asset.
- [ ] **Step 2: Implement** the step and the github.md update.
- [ ] **Step 3: Green** — test file three times; record evidence.

### Task 3: Runtime notices and the image inventory check

**Files:**
- Modify: `THIRD-PARTY-NOTICES.md`, `Dockerfile`
- Test: `app/kernel/tests/test_container_notices.py` (new; or the existing module that reads the Dockerfile, follow the repo style)

**Interfaces:**
- `THIRD-PARTY-NOTICES.md`: container section as in the spec (MIT app, web bundle notices path, Python packages in `.venv` with their dist-info license files and the Apache-2.0 texts of `asyncpg` and `python-multipart`, runtime OS packages `postgresql-client-18` + Debian base with `/usr/share/doc/<pkg>/copyright`, release SBOM); remove the "future container image" paragraph.
- `Dockerfile`: a runtime-stage check step (before `USER 99:100`) that fails the build when `/app/web/dist/THIRD-PARTY-NOTICES.txt` is missing/empty or when the license files of `asyncpg` and `python-multipart` are missing from `.venv`; keep the image build reproducible and small (no new packages).

- [ ] **Step 1: Failing tests first.** Test parses the Dockerfile runtime stage: every runtime `apt-get install` package and the Python lockfile packages that declare Apache-2.0 (asyncpg, python-multipart) are named in the notices; the notices name no container component the image does not ship (e.g. ffmpeg, pgvector server, fonts); the Dockerfile check step exists before the USER switch and references the web notices file and both license texts. Red proof, then green.
- [ ] **Step 2: Implement** notices and Dockerfile check.
- [ ] **Step 3: Green** — test three times; `heavy-slot run "24 task3 build" -- docker build` of the default target (exit 75 = blocked: report; if disk is below 3 GB free report BLOCKED rather than shrinking proof, or justify a reduced target); record evidence.

### Task 4: Install, upgrade and rollback guide; whole-branch proof and review

**Files:**
- Modify: `docs/user/install.md` (and `docs/architecture/github.md` if a cross-reference is needed)
- Test: `scripts/tests/` doc/content test in the repository's style; `app/kernel/tests/test_release_pipeline.py` if needed

- [ ] **Step 1: Documentation** as in spec §2: Compose install from the release asset (pinned digest, `NARRE_IMAGE` override, verify digest), upgrade (backup, new asset, pull, up -d, verify), rollback (previous asset) with the database-compatibility rule (schema migrated: restore the pre-upgrade backup first; no migration: previous asset starts on the existing database), single-container examples with the release digest instead of `:latest`.
- [ ] **Step 2: Tests** that the guide names the release asset, both `--latest` removal/ digest pinning, the rollback rule and the digest verification; `just test-docs`.
- [ ] **Step 3: Whole local gates** — `just test-file scripts/tests/test_release_compose.py`, `just test-file app/kernel/tests/test_container_notices.py`, `just test-file app/kernel/tests/test_release_pipeline.py` three times each, `just test-file app/kernel/tests/test_affected.py`, `just test-file app/kernel/tests/test_check_pins.py`, `just test-file app/kernel/tests/test_unraid_template.py`, `just lint`, `heavy-slot … just check`, actionlint and zizmor, bounded `settings` E2E via `just test-e2e-local`.
- [ ] **Step 4: Whole-branch review** and PR; no merge, no release.

## Owner Steps (outside the repo)

1. After the first release with the new publish workflow, confirm on the Release page that `docker-compose.release.yml` is attached and names the release digest.