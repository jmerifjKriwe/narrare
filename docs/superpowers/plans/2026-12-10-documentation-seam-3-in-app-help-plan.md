# Seam 3: In-App Help (Content + Help Centre Renderer) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** All six UI capabilities ship en help topics per Contract 2.10, the topics are reachable in the app through a Help Centre dialog in the shell, a capability without en topics fails the generated-files check, and a shell-level E2E leg proves reachability.

**Architecture:** Topics live per capability (`app/capabilities/<name>/web/help/en/<slug>.md`); the existing generator already scans, validates and emits `web/lib/generated/help.ts` (`helpFor(surface, locale?)`) plus `docs/user/help-coverage.md`. The renderer is a shell dialog (ReleaseNotesDialog pattern) — deliberately not a route, because `web/router.tsx:4-14` holds that the shell keeps no hand-written routes. The dialog consumes only the generated table, which is how the shell is allowed to reach capability content (spec §3:166-167). The E2E leg gets a new shell-level home and must be wired into `scripts/affected.py` so CI discovers it.

**Tech Stack:** TypeScript/React (web/), react-markdown 10.1.0 (already a dependency, used by ReleaseNotesDialog with no raw-HTML plugin), Python generator (`scripts/generate_capabilities.py`), pytest/Playwright-style E2E legs, just (`generate`, `check-generated`, `check`, `test-e2e-file`).

**Spec:** `docs/superpowers/specs/2026-12-10-documentation-design.md` (Seam 3 + maintenance duty; owner decisions: all six capabilities at once, own shell-level home for renderer and E2E leg). Contract: `docs/superpowers/specs/2026-11-12-capability-help-content-design.md`. Lane A (new user-visible surface; Stitch is the design authority — draft `docs/design/stitch/screens/shell/help-center.webp`).

## Global Constraints

- Contract 2.10 format is fixed: path `app/capabilities/<name>/web/help/<locale>/<topic-slug>.md`, frontmatter required fields `topic` (= filename), `title`, `surfaces` (may be `[]`), optional `order`; no other fields (generator enforces, `scan_help()` generate_capabilities.py:1025-1153). Canonical ID `<capability>.<slug>`.
- en is mandatory per topic (build error otherwise); de/fr topics are optional with en fallback flagged `fallback: true` — deliberate, contract-argued deviation from rule 5.
- Shell reaches capability content only through generated tables; the dialog imports `web/lib/generated/help.ts` and nothing from capability folders.
- No raw HTML in help markdown: render with react-markdown defaults (no rehype-raw), exactly as `web/components/ReleaseNotesDialog.tsx:23` does.
- New UI strings are shell strings: `i18n/en.json` + de + fr, keys sorted, all three locales or the catalog check fails (CONTRIBUTING.md:94-140). Regenerate catalogs with `just generate`; never hand-edit generated files.
- Hardening lands in the same change as the content: the moment a UI capability without en topics fails `check-generated`, all six capabilities must already ship topics.

## Review Focus

- A topic with `surfaces: []` or a surface string no UI passes to `helpFor` is generated, counted, and unreachable — inventory must bind topics to real surfaces.
- `helpFor` locale fallback returns English body with a mismatched `title`/locale fields; the dialog must display the topic for the active locale and mark fallback honestly.
- Markdown bodies containing raw HTML execute/render unsafely if a raw plugin creeps in; default escaping is the security posture.
- The shell E2E leg is not discovered by `scripts/affected.py` path→suite mapping, so CI never runs it (today only the SHARED `web/` rule at affected.py:42,214 runs everything).
- Generator hardening fires on a capability that legitimately has no UI surface; the failure must name the capability and the missing help dir.

---

### Task 1: en help topics for all six capabilities

**Files:**
- Create: `app/capabilities/<name>/web/help/en/<slug>.md` for knowledge, planning, prompts, settings, setup, writing (topic inventory per capability below)
- Test: none new — the generator validation is the test (Task 2 makes it strict); verify via `just generate` + inspection of generated coverage

**Interfaces:**
- Consumes: each capability's real surfaces — derive from its `web/routes.tsx` inputs and top-level components (e.g. writing: shelf, workspace/editor, zen, AI dock; settings: settings sections). Run `just generate` to refresh `web/lib/generated/help.ts` and `docs/user/help-coverage.md`.
- Produces: `helpGroups` non-empty in `web/lib/generated/help.ts`; coverage report lists topics per capability and an empty "Capabilities without help" section.

Frontmatter template (exact fields, generator-enforced):

```markdown
---
topic: <slug>
title: <human title, en>
surfaces: [<surface-id>, ...]
order: <number>
---

<body markdown>
```

- [ ] **Step 1: Inventory surfaces per capability**

For each of the six capabilities, list its user-facing surfaces from `app/capabilities/<name>/web/` (components/routes). Expected output: a topic list per capability, one topic per surface group (not one per component).

- [ ] **Step 2: Write the en topics**

Create the Markdown files with the template above; `topic` equals the filename slug; `surfaces` binds each topic to the surface IDs from Step 1 (the same strings the renderer will pass to `helpFor`). Prose: task-oriented, matches the English UI labels (de UI strings may be quoted where the guide does, but en titles are canonical).

- [ ] **Step 3: Regenerate and verify coverage**

Run: `just generate`
Then read `docs/user/help-coverage.md`.
Expected: every capability listed with topics; "Capabilities without help" empty; `helpGroups` in `web/lib/generated/help.ts` non-empty.

- [ ] **Step 4: Commit**

```bash
git add app/capabilities/*/web/help web/lib/generated/help.ts docs/user/help-coverage.md
git commit -m "feat(help): en topics for all six UI capabilities"
```
(with the plan's `User-visible:` line for the release notes at commit time per repo hook rules.)

### Task 2: Harden the generator — UI capability without en topics fails

**Files:**
- Modify: `scripts/generate_capabilities.py` (`scan_help()` 1025-1153; the without-help computation used by `help_coverage()` 1275-1327, list built at 1311-1315)
- Test: the generator's existing test file (locate via `grep -rln "scan_help\|help_coverage" scripts/tests/`; if none exists, create `scripts/tests/test_help_generation.py` modelled on neighbouring generator tests)

**Interfaces:**
- Consumes: Task 1's topics (all six capabilities pass after Task 1).
- Produces: generation raises a clear error naming capability + missing `web/help/en/` when a UI capability has no en topics; `check-generated` (justfile:265-276) therefore fails for such a capability.

- [ ] **Step 1: Write the failing test**

Test: a capability fixture with `web/` surfaces but no `web/help/en/` topics makes generation fail with the capability name in the message; a fixture with one en topic passes; a non-UI capability without help passes.

Run: `just test-file <generator test path>`
Expected: FAIL (today the capability is only listed in coverage).

- [ ] **Step 2: Implement the hard failure in the generator**

In `scan_help()` (or the facts assembly feeding `help_coverage()`), after computing the without-help list, raise the existing error type used by neighbouring validations (see stray-file error at 1060-1065 for style) when the list is non-empty. Keep the coverage report generation unchanged for the passing case.

- [ ] **Step 3: Run tests and the generated-files check**

Run: `just test-file <generator test path>` → PASS.
Run: `just check-generated` → PASS on the real tree (Task 1 topics present).

- [ ] **Step 4: Commit**

```bash
git add scripts/generate_capabilities.py <generator test path>
git commit -m "feat(help): capability without en help topics fails generation"
```

### Task 3: Help Centre dialog renderer (shell UI)

**Files:**
- Create: `web/components/HelpCentreDialog.tsx` + colocated `web/components/HelpCentreDialog.test.tsx` (pattern: `ReleaseNotesDialog.tsx` and its test)
- Modify: `web/components/TopBar.tsx` (help entry in the right chip group, lines 10-25 area; honestly-disabled precedent exists there)
- Modify: `i18n/en.json`, `i18n/de.json`, `i18n/fr.json` (shell help strings: button label, dialog title, empty/fallback hints; keys sorted)
- Regenerate: `web/lib/generated/catalogs.ts` via `just generate` (never hand-edit)

**Interfaces:**
- Consumes: `helpFor(surface: string, locale?: string): HelpTopic[]` and `helpGroups` from `web/lib/generated/help.ts` (HelpTopic fields: id, capability, topic, title, surfaces, locale, fallback, load); active locale from the app's existing locale plumbing (follow how ReleaseNotesDialog/other shell dialogs obtain it); Stitch draft `docs/design/stitch/screens/shell/help-center.webp` for layout.
- Produces: dialog component props `{ surface: string; open: boolean; onClose: () => void }` (final prop shape follows ReleaseNotesDialog); opens from TopBar; lists topics for the surface via `helpFor`, loads the body via the topic's `load()` lazy import, renders with ReactMarkdown (no raw-HTML plugin); shows the fallback hint when `topic.fallback` is true.

- [ ] **Step 1: Write the failing component test**

Model on `ReleaseNotesDialog`'s test: given mocked `helpFor` returning two topics (one `fallback: true`), assert both titles render, clicking one loads and renders its markdown body, and the fallback hint appears only for the fallback topic; assert no topic from another surface renders.

Run: `just test-frontend web/components/HelpCentreDialog.test.tsx` (or the repo's single-file frontend invocation per justfile test-frontend recipe)
Expected: FAIL (component does not exist).

- [ ] **Step 2: Implement the dialog**

Create `HelpCentreDialog.tsx`: topic list from `helpFor(surface, locale)`, body loaded via `topic.load()`, rendered with `react-markdown` defaults (`ReleaseNotesDialog.tsx:23` import pattern), dialog behaviour copied from ReleaseNotesDialog. Bind `surfaces` strings to the same IDs Task 1 used.

- [ ] **Step 3: Wire the TopBar entry and i18n strings**

Add the help button to TopBar's right chip group; add shell keys to all three catalogs (sorted); run `just generate` to rebuild catalogs.

- [ ] **Step 4: Run checks**

Run: `just test-frontend web/components/HelpCentreDialog.test.tsx` → PASS.
Run: `just check` → PASS (includes catalog completeness).

- [ ] **Step 5: Commit**

```bash
git add web/components/HelpCentreDialog.tsx web/components/HelpCentreDialog.test.tsx web/components/TopBar.tsx i18n/en.json i18n/de.json i18n/fr.json web/lib/generated/catalogs.ts
git commit -m "feat(help): help centre dialog over the generated registry"
```

### Task 4: Shell-level E2E leg + affected-suites wiring

**Files:**
- Create: `e2e/shell/test_help_centre_e2e.py` (new shell-level home — the owner-approved precedent; reuse the browser fixtures/helpers pattern from a capability leg, e.g. `app/capabilities/writing/e2e/conftest.py`/`helpers.py`, importing rather than copying where the harness allows)
- Modify: `scripts/affected.py` (suite discovery: the new path must map to a suite; today non-capability paths are undiscovered — see SHARED rule at 39-50, 214)

**Interfaces:**
- Consumes: Task 3's dialog (TopBar entry + dialog), a running stack via the repo's E2E harness (`just test-e2e-file <path>`, justfile:173-181).
- Produces: `test_help_centre_e2e.py` proving: help opens from the shell, a writing-surface topic's body is visible, and switching locale to de without a de topic shows the fallback (English body + hint) rather than an empty dialog.

- [ ] **Step 1: Write the failing E2E leg**

Follow an existing capability leg's structure (session/browser fixture, page objects or helpers as the harness provides). Assertions exactly as in Produces.

Run: `just test-e2e-file e2e/shell/test_help_centre_e2e.py`
Expected: FAIL before wiring if the entry point is unreachable; PASS after Task 3.

- [ ] **Step 2: Wire discovery in affected.py**

Add the shell leg to the path→suite mapping so touching `web/components/HelpCentreDialog.tsx` or `app/capabilities/*/web/help/` selects it; keep the SHARED `web/` behaviour intact.

Run: the affected-selection invocation used by CI for a touched help path (follow `scripts/affected.py` usage in justfile verify recipe, justfile:87-92). Expected: the new leg is selected.

- [ ] **Step 3: Run the leg and the gates**

Run: `just test-e2e-file e2e/shell/test_help_centre_e2e.py` → PASS.
Run: `just check-generated` → PASS. Run: `just verify` for the touched scope per AGENTS.md.

- [ ] **Step 4: Commit**

```bash
git add e2e/shell/test_help_centre_e2e.py scripts/affected.py
git commit -m "test(help): shell-level E2E leg for the help centre"
```
