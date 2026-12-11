# Seam 4: de/fr User Documentation — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The six user pages (guide, install, troubleshooting, glossary, reverse-proxy, import-export) exist in German and French as mirror folders, gated by the extended link test; English remains canonical.

**Architecture:** Hand-written mirror files `docs/user/de/<page>.md` and `docs/user/fr/<page>.md`, translated against the frozen EN texts after Seams 1-2. No generator, no docs site, no change to the capability-generated `docs/user/INDEX.md` (the generator reads capability.yaml and catalogs only, never prose pages — generate_capabilities.py:1779). The only code change is one glob line in the doc gate so locale files are covered.

**Tech Stack:** Markdown; verification via `just test-docs`.

**Spec:** `docs/superpowers/specs/2026-12-10-documentation-design.md` (Seam 4; owner decisions: agents author de/fr, owner reviews in the PR flow; register follows the catalogs — du-forms in de, terminology follows the catalogs).

## Global Constraints

- English is canonical: translations mirror the EN structure page for page (same headings, same order) so drift is visible in diff.
- Asset and cross-page links are file-relative from one level deeper: `../../assets/...` becomes `../../../assets/...` (guide.md:42 pattern); links to sibling pages stay bare filenames.
- `docs/user/INDEX.md` is generated — do not hand-edit and do not regenerate for prose changes; `just check-generated` must stay green untouched by this seam.
- Update order within a seam-4 change: EN page first (already frozen), then de, then fr.

## Review Focus

- A translated page keeps EN link depths and every link 404s — the extended gate must catch this, which is why the glob widening lands with the first mirror file.
- German prose uses Sie instead of du, or invents UI terms instead of the de catalog wording (app/capabilities/*/web/i18n/de.json) — owner PR review is the bar.
- A translation silently drops a warning (plaintext-key warning install.md:244-252, origin rule) — heading-parity check against EN catches structural loss.
- Someone "fixes" INDEX.md by hand to list the new pages — generated file, must be reverted.

---

### Task 1: Gate covers locale mirrors

**Files:**
- Modify: `scripts/tests/test_doc_paths.py:25` (GLOB `docs/user/*.md` is non-recursive)
- Test: `scripts/tests/test_doc_paths.py`

**Interfaces:**
- Consumes: Seam 1's extended gate.
- Produces: DOCUMENTS includes `docs/user/de/*.md` and `docs/user/fr/*.md` via added globs (`docs/user/*/*.md` covers both; keep the top-level glob for the EN pages).

- [ ] **Step 1: Write the failing assertion**

Add a regression-style assertion (model on existing tests at 201-247) that a `docs/user/de/` fixture path is in `DOCUMENTS` after collection.

Run: `just test-file scripts/tests/test_doc_paths.py`
Expected: FAIL (glob does not reach subfolders).

- [ ] **Step 2: Widen the glob**

Add `docs/user/*/*.md` to GLOBS (test_doc_paths.py:24-30).

- [ ] **Step 3: Run the doc tests**

Run: `just test-docs`
Expected: PASS (no locale files yet — empty glob expansion is fine).

- [ ] **Step 4: Commit**

```bash
git add scripts/tests/test_doc_paths.py
git commit -m "test(docs): gate covers de/fr user-doc mirrors"
```

### Task 2: German mirror (6 pages)

**Files:**
- Create: `docs/user/de/guide.md`, `docs/user/de/install.md`, `docs/user/de/troubleshooting.md`, `docs/user/de/glossary.md`, `docs/user/de/reverse-proxy.md`, `docs/user/de/import-export.md`
- Modify: `docs/user/de/guide.md` "Where to go next" equivalent only as part of the translated page itself (mirror parity)

**Interfaces:**
- Consumes: frozen EN pages in `docs/user/` (including Seam 2's two new pages).
- Produces: complete de mirrors; UI terminology taken from the de catalogs (`app/capabilities/*/web/i18n/de.json`, shared `i18n/de.json`); du-forms throughout.

- [ ] **Step 1: Translate guide and install**

Mirror headings/order; fix link depths (`../../../assets/...`, sibling links bare); terminology from de catalogs.

- [ ] **Step 2: Translate troubleshooting, glossary, reverse-proxy, import-export**

Same rules. Warnings are translated, never summarised away.

- [ ] **Step 3: Run the doc tests**

Run: `just test-docs`
Expected: PASS — every de link resolves under the widened glob.

- [ ] **Step 4: Commit**

```bash
git add docs/user/de
git commit -m "docs(user): deutsche Fassung der sechs User-Seiten"
```
(with the plan's `User-visible:` line at commit time.)

### Task 3: French mirror (6 pages)

**Files:**
- Create: `docs/user/fr/guide.md`, `docs/user/fr/install.md`, `docs/user/fr/troubleshooting.md`, `docs/user/fr/glossary.md`, `docs/user/fr/reverse-proxy.md`, `docs/user/fr/import-export.md`

**Interfaces:**
- Consumes: frozen EN pages; fr catalogs for terminology (`i18n/fr.json`, capability fr.json files).
- Produces: complete fr mirrors under the same link discipline as Task 2.

- [ ] **Step 1: Translate all six pages**

Gateway/glossary/install first, then troubleshooting, reverse-proxy, import-export. Heading parity with EN.

- [ ] **Step 2: Run the doc tests and generated-files check**

Run: `just test-docs` → PASS.
Run: `just check-generated` → PASS unchanged (INDEX.md untouched).

- [ ] **Step 3: Commit**

```bash
git add docs/user/fr
git commit -m "docs(user): Fassung française des six pages utilisateur"
```
(with the plan's `User-visible:` line at commit time; commit subject language follows repo convention — English preferred if the hook/locales require it.)

### Task 4: Hub pointers to the translations

**Files:**
- Modify: `README.md:212-229` (documentation list notes de/fr mirrors next to the user pages)
- Modify: `docs/README.md:5-18` (Using the application notes the mirrors)

**Interfaces:**
- Consumes: Tasks 2-3 mirror files.
- Produces: a reader landing on either hub can find the de/fr pages in one click; EN pages themselves stay unchanged (no per-page language switcher).

- [ ] **Step 1: Add the hub pointers**

One line per hub naming the mirror folders with file-relative links (`docs/user/de/install.md` from README.md; `user/de/install.md` from docs/README.md — each resolved by the gate).

- [ ] **Step 2: Run the doc tests**

Run: `just test-docs`
Expected: PASS.

- [ ] **Step 3: Commit**

```bash
git add README.md docs/README.md
git commit -m "docs(user): verlinke de/fr-User-Doku von den Hubs"
```
