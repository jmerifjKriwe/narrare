# Documentation and User Guide Package Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Provide an English-first user guide, glossary, troubleshooting page, and contributor quickstart; correct verified documentation drift; add one deterministic setup-wizard screenshot.

**Architecture:** Static Markdown pages around the existing generated indexes. No generator, UI, or help-registry changes. The new screenshot uses the existing Playwright capture workflow.

**Tech Stack:** Markdown, Python, pytest, Playwright, Docker/Postgres.

**Spec:** `docs/superpowers/specs/2026-11-30-documentation-user-guide-design.md`

## Global Constraints

- Developer documentation stays English. User guide prose is English first; de/fr is a separate package.
- Never hand-edit `docs/user/INDEX.md` or `docs/user/help-coverage.md`.
- No new UI, route, help renderer, docs site, locale infrastructure, or link gate.
- Document only implemented features.
- Screenshots stay English, light, deterministic, and free of real secrets.
- No commit before an independent review is green.

## Review Focus

- Mixed-case image references return in docs or templates; Task 1 pins the canonical name and checks all occurrences.
- New documentation links or image paths are broken; Tasks 3 and 4 check every changed relative target manually because no link gate exists.
- The screenshot run changes unrelated frames or captures private data; Task 2 inspects the full diff and uses only demo/fake data.
- The guide describes features that are not built; Task 3 checks each section against capability catalogs and ROADMAP.
- License notices claim missing local files or unverified provenance; Task 4 uses only verified upstream targets and removes the mem0 entry.

---

### Task 1: Normalize release image references

**Files:**
- Modify: `docs/user/install.md`
- Modify: `docker-compose.release.yml`
- Modify: `deploy/unraid/narrare.xml`
- Test/Modify: `app/kernel/tests/test_unraid_template.py:87-90`

**Interfaces:**
- Produces: canonical reference `ghcr.io/jmerifjkriwe/narrare:latest`.

- [ ] **Step 1: Pin the canonical name in the test**

In `test_the_container_is_the_published_image_and_not_privileged()`, read the repository value into `image`, expect exactly `ghcr.io/jmerifjkriwe/narrare:latest`, and add `assert image == image.lower()`. Leave the privileged assertion unchanged.

- [ ] **Step 2: Verify RED**

Run: `just test-file app/kernel/tests/test_unraid_template.py`
Expected: FAIL because the XML still has the mixed-case repository.

- [ ] **Step 3: Update all four occurrences**

Replace `ghcr.io/jmerifjKriwe/narrare` with `ghcr.io/jmerifjkriwe/narrare` in the three product files, including the description text at `narrare.xml:58`.

- [ ] **Step 4: Check for old occurrences**

Search the four files for `ghcr.io/jmerifjKriwe/narrare`.
Expected: no matches.

- [ ] **Step 5: Verify GREEN**

Run: `just test-file app/kernel/tests/test_unraid_template.py`
Expected: PASS.

---

### Task 2: Add the setup-wizard screenshot

**Files:**
- Modify: `scripts/screenshot_manifest.py`
- Modify: `scripts/screenshots.py:1211-1218`
- Create: `assets/screenshots/45-setup-basis.png`
- Regenerate: `docs/screenshots/README.md`

**Interfaces:**
- Consumes: existing `Shot` dataclass and `capture()`.
- Produces: `Shot(name="45-setup-basis", group="Settings", theme="light", readme=False)` and its PNG.

- [ ] **Step 1: Add the manifest entry**

After `24-welcome-setup`, add a shot named `45-setup-basis`, group `Settings`, theme `light`, and `readme=False`. Title and caption describe only the first setup step.

- [ ] **Step 2: Verify manifest and asset RED**

Run: `just test-file app/kernel/tests/test_screenshot_manifest.py`
Expected: PASS.

Run: `just test-file app/kernel/tests/test_screenshot_assets.py`
Expected: FAIL because the PNG and generated index entry do not exist yet.

- [ ] **Step 3: Add the capture branch**

Immediately after the `24-welcome-setup` branch and before `_seed(api)`, open `/setup/basis`, assert the English hero heading from `setup/web/i18n/en.json:74`, use the existing blank/demo, title, and genre selectors from `test_setup_e2e.py:110-118`, and capture `45-setup-basis`. Do not click `setup.basis.continue`.

- [ ] **Step 4: Prepare the capture environment**

Run: `just dev-services`
If Chromium is missing, run: `uv run playwright install chromium`
Do not run `just dev` concurrently with the capture.

- [ ] **Step 5: Run the full capture**

Run: `just screenshots`

- [ ] **Step 6: Inspect the capture diff**

Run: `git diff -- assets/screenshots docs/screenshots/README.md`
Expected: the new PNG and its generated index entry. Report unrelated frame changes instead of including them blindly.

- [ ] **Step 7: Verify GREEN**

Run: `just test-file app/kernel/tests/test_screenshot_assets.py`
Run: `just test-file app/kernel/tests/test_screenshot_manifest.py`
Run: `just check`
Expected: all PASS.

---

### Task 3: Add the user guide and honest entry points

**Files:**
- Create: `docs/user/guide.md`
- Create: `docs/user/glossary.md`
- Create: `docs/user/troubleshooting.md`
- Modify: `docs/README.md:5-10,17-21`
- Modify: `README.md:132-136,187-188`
- Modify: `docs/user/install.md`

**Interfaces:**
- Consumes: screenshots `24-welcome-setup`, `45-setup-basis`, `37-shelf`, `20-workspace-rebuilt`, `35-workspace-continuation`, `22-zen`, `29-ai-rules`.
- Produces: static English long-form documentation outside the generated index.

- [ ] **Step 1: Write `guide.md`**

Cover: start here, first-run setup, shelf/editor/autosave, continuation and Ghost Text, Zen and keyboard shortcuts, providers/models/output profiles, and a short overview of knowledge, planning, settings, and prompts. Embed images with `../../assets/screenshots/<name>.png`.

- [ ] **Step 2: Write `glossary.md`**

Include only terms evidenced in i18n catalogs or capability docs, including dossier, relation, source, prompt, continuation, storyboard, causality, beats, and output profile.

- [ ] **Step 3: Write `troubleshooting.md`**

Cover startup/origins/secret key, extensions, upgrade/dump/restore, and provider/model/embedding/rate-limit errors. Link to `install.md` for operational detail instead of duplicating it.

- [ ] **Step 4: Correct the entry points**

- `docs/README.md`: point "User guide" at `user/guide.md`; point the installation path at `user/install.md`, not `README.md#getting-started`.
- Root README: link the guide, installation, and glossary/troubleshooting from the existing user entry points. Do not link the quickstart yet; Task 4 adds that after the file exists.
- `install.md`: link the guide and troubleshooting page.

- [ ] **Step 5: Verify documentation**

Open and verify every changed relative link and image path manually.
Run: `just check-generated`
Expected: PASS.
Run: `git diff --check`
Expected: PASS.

---

### Task 4: Add the contributor quickstart and factual corrections

**Files:**
- Create: `docs/dev/QUICKSTART.md`
- Modify: `CONTRIBUTING.md`
- Modify: `README.md:147-151,179-191`
- Modify: `THIRD-PARTY-NOTICES.md:16,18-20`
- Modify: `ROADMAP.md:24,123`
- Modify: `docs/README.md:17-21`

**Interfaces:**
- Produces: a short non-normative entry point; existing rule files remain authoritative.

- [ ] **Step 1: Add the quickstart**

Four blocks: orientation links to `AGENTS.md`, `CONSTRAINTS.md`, `CONTRIBUTING.md`, and `TESTING.md`; `just dev-setup`/`just dev`; daily gates; links to schema, i18n, screenshots, merge drivers, follow-ups, lanes, and Git. Do not paraphrase rules or add gates.

- [ ] **Step 2: Correct CONTRIBUTING**

- Translate the German paragraph at `:246-252` into English without changing its meaning.
- Move the prose sentence out of the bash block at `:287-294`.
- Update both Postgres client references to version 17 for the local Compose stack, noting that the container image ships 18 for backups.

- [ ] **Step 3: Correct the README**

- Remove the trailing colon from the requirements paragraph.
- Update the Postgres client version to 17, matching Compose, with the container-image 18 note.
- Link the contributor quickstart in the developer section and the corresponding developer entry point in `docs/README.md`.

- [ ] **Step 4: Repair the third-party notices**

- `building-pydantic-ai-agents`: link `https://github.com/pydantic/skills/blob/main/LICENSE`.
- `mem0`: remove the entry because no local skill remains.
- `shadcn-ui` and the other 15 Stitch-derived skills: group them under `google-labs-code/stitch-skills` and its Apache-2.0 license; do not claim `shadcn-ui/ui` provenance.
- Remove the stale `vercel-react-view-transitions` row; add `secure-issue-work` as first-party.
- `tailwind-design-system`: link `https://github.com/wshobson/agents/blob/main/LICENSE`.
- Represent all 24 local skill folders at folder level; state that this is not a file-by-file audit.

- [ ] **Step 5: Correct ROADMAP claims**

- Replace German UI labels with canonical English catalog labels.
- Replace the claim that help files already exist with the current state: registry and generator exist; content and renderer are pending.

- [ ] **Step 6: Verify documentation**

Check every changed link manually.
Run: `just check-generated`
Expected: PASS.
Run: `git diff --check`
Expected: PASS.

---

### Task 5: Whole-package verification, review, and commit

- [ ] **Step 1: Read all covering gates**

Run: `just check`
Run: `just check-generated`
Run: `just test-file app/kernel/tests/test_unraid_template.py`
Run: `just test-file app/kernel/tests/test_screenshot_assets.py`
Run: `just test-file app/kernel/tests/test_screenshot_manifest.py`
Also read `git diff --stat`, `git status`, and `git diff --check`.

- [ ] **Step 2: Dispatch the independent whole-diff review**

The reviewer checks the complete uncommitted change against the five Review Focus points. No app E2E leg is required because no app surface or app behavior changes.

- [ ] **Step 3: Run one consolidated fix round**

Address every Important and Minor finding. Re-run only the gates the fixes touch. One scoped re-review reads only the fix diff.

- [ ] **Step 4: Commit only after green review**

Use a conventional `docs` commit with a real `User-visible:` line and an `Assisted-by: OpenCode (<actual executing model>)` trailer. Push or integrate only with explicit owner approval.
