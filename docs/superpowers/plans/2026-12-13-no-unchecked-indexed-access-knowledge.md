# Knowledge Indexed-Access Wave Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean the knowledge capability web folder of `noUncheckedIndexedAccess` errors (838 on merged main) with the proven catalogText pattern.

**Architecture:** Task 1 migrates every flagged catalog access in the knowledge test files to the merged `catalogText` helper (count-asserted mechanical transform). Task 2 clears the remaining index/other test sites and the 37 production sites in graphLayout/entityCreate/LoreGraphPage with bind-and-use guards, then the checkpoint recount.

**Tech Stack:** TypeScript (strict), Biome, Vitest, pnpm, just.

**Spec:** docs/superpowers/specs/2026-12-13-no-unchecked-indexed-access-knowledge-design.md (parents: pilot + settings + planning addenda)

## Global Constraints

- Consume `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` from `web/lib/test/catalogs.ts` as merged; do not edit the helper or its test.
- Literal keys and finite literal-union template/variable keys are passed without casts; only plain-`string` dynamic keys get an explicit `as keyof Catalog` cast at the call site.
- Do not add `noUncheckedIndexedAccess` to `web/tsconfig.json`; do not touch `exactOptionalPropertyTypes`; no tsconfig changes anywhere.
- No production behavior change; new guard lines must execute under existing tests (single-line bind/guard forms, no multi-line throw blocks in uncovered code) — the Sonar new_coverage gate (>= 80) is a merge gate for this repo.
- Assertions and expected values in tests stay identical; empty-list fixes must name their runtime check (nearby length/called-times assertion, throwing `getAllBy*` query, or explicit `toBeDefined()`); `!` alone is not evidence of loud failure.
- Verification counts are always derived from ONE captured compiler output: folder count, repo-wide total, and path-less count (`grep 'error TS' <capture> | grep -vcE '\([0-9]+,[0-9]+\): error TS'`) must all match the step's expected numbers.
- Heavy gates via `openchamber-heavy wait` + `claim` in foreground; if unavailable, note it in the report and run directly.
- Conventional commits, hidden types (`refactor`), trailer `Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)` via `git commit --trailer`; no `--no-verify`; no issue number in commit subjects.

## Review Focus

- A knowledge test looks up a renamed or misspelled catalog key: literal sites fail typecheck (keyof), dynamic template sites with finite unions fail typecheck per expanded literal, plain-string sites throw `Missing catalog key: <key>` at runtime.
- A knowledge test indexes an empty DOM/mock list: identify the runtime check that fails if the expected element is missing (nearby length/called-times assertion, throwing `getAllBy*` query, or explicit `toBeDefined()`); TypeScript erases `!`, so `!` alone never proves loud failure.
- Force-layout index reads/writes and entity-resolution lookups hit an absent entry: the bound guard closes only that invalid path; valid layouts, resolutions and focus behavior are identical.
- The checkpoint recount reads 1,562 from the same capture that shows knowledge at 0 and no path-less diagnostics — a compiler that never checked the project cannot produce that combination.

---

### Task 1: Knowledge catalog migration

**Files:**
- Modify: `app/capabilities/knowledge/web/KnowledgeDock.test.tsx` (205 flagged)
- Modify: `app/capabilities/knowledge/web/LoreGraphPage.test.tsx` (112 flagged)
- Modify: `app/capabilities/knowledge/web/crudDialogs.test.tsx` (107 flagged)
- Modify: `app/capabilities/knowledge/web/DossiersPage.test.tsx` (98 flagged)
- Modify: `app/capabilities/knowledge/web/SourcesPage.test.tsx` (97 flagged)
- Modify: `app/capabilities/knowledge/web/interview/EntityInterview.test.tsx` (88 flagged)
- Modify: `app/capabilities/knowledge/web/entityCreate/EntityCreateDialog.test.tsx` (43 flagged)
- Modify: `app/capabilities/knowledge/web/EntityDossier.test.tsx` (35 flagged)
- Modify: `app/capabilities/knowledge/web/graphLayout.test.ts` (9 flagged — only if catalog sites among them)
- Modify: `app/capabilities/knowledge/web/relations.test.ts` (5 flagged — only if catalog sites among them)
- Modify: `app/capabilities/knowledge/web/entityCreate.test.ts` (2 flagged — only if catalog sites among them)

**Interfaces:**
- Consumes: `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` from `@shell/lib/test/catalogs` (merged pilot), throwing `Missing catalog key: <key>`.
- Produces: knowledge flagged total reduced by exactly the catalog-access sites migrated (column-exact count from the capture); Task 2 starts from that remainder.

- [ ] **Step 1: Capture the RED baseline once**

Run: `pnpm --dir web exec tsc --noEmit --noUncheckedIndexedAccess > /tmp/tsc-check.txt 2>&1; grep -c 'capabilities/knowledge/web' /tmp/tsc-check.txt; grep -c 'error TS' /tmp/tsc-check.txt` — prints `838` and `2400`, path-less count 0. Classify the knowledge lines by error column (catalog access vs index vs other) and record per-file catalog counts in your report.

- [ ] **Step 2: Migrate catalog accesses in the knowledge test files**

Replace every flagged catalog index access (`de[...]`, `en[...]`, `fr[...]`, `merged[locale][...]`, including variable/template keys) with `catalogText(<accessor>, <key>)`, adding `catalogText` to each file's existing catalogs import and `import type { Catalog }` only where a cast remains. Cast rule: no cast for literals or finite literal-union templates; `as keyof Catalog` only for plain-`string` dynamic keys. Script the transform with per-file asserted counts against the Step 1 capture; assertions and expected values stay identical.

- [ ] **Step 3: Verify**

Re-capture once and derive: knowledge folder count equals the Step 1 non-catalog remainder, repo-wide total equals 2400 minus migrated catalog sites, path-less count 0.
Run targeted vitest for the migrated files: `pnpm --dir web exec vitest run ../app/capabilities/knowledge/web/KnowledgeDock.test.tsx ../app/capabilities/knowledge/web/LoreGraphPage.test.tsx ../app/capabilities/knowledge/web/crudDialogs.test.tsx ../app/capabilities/knowledge/web/DossiersPage.test.tsx ../app/capabilities/knowledge/web/SourcesPage.test.tsx ../app/capabilities/knowledge/web/interview/EntityInterview.test.tsx ../app/capabilities/knowledge/web/entityCreate/EntityCreateDialog.test.tsx ../app/capabilities/knowledge/web/EntityDossier.test.tsx ../app/capabilities/knowledge/web/graphLayout.test.ts ../app/capabilities/knowledge/web/relations.test.ts ../app/capabilities/knowledge/web/entityCreate.test.ts` — PASS.
Run: `just check` — PASS.

- [ ] **Step 4: Commit**

```bash
git add app/capabilities/knowledge/web
git commit -m "refactor(web): migrate knowledge tests to catalogText" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```

### Task 2: Knowledge index sites and production guards

**Files:**
- Modify: the knowledge test files from Task 1 (remaining flagged sites only)
- Modify: `app/capabilities/knowledge/web/graphLayout.ts` (28 sites: lines 97, 133-142, 148-157, 162-180 region)
- Modify: `app/capabilities/knowledge/web/entityCreate.ts` (7 sites: 208, 301, 303, 362, 366, 367 x2)
- Modify: `app/capabilities/knowledge/web/LoreGraphPage.tsx` (415, 418)

**Interfaces:**
- Consumes: `catalogText` as in Task 1; the post-Task-1 knowledge remainder count from Task 1's report.
- Produces: knowledge folder at 0 flagged errors; repo-wide checkpoint total 1,562.

- [ ] **Step 1: Capture the RED remainder once**

Same capture pattern as Task 1 Step 1: knowledge count equals Task 1's recorded remainder, total equals 2400 minus Task 1's migrated count, path-less 0. List every remaining site by file:line with its source line.

- [ ] **Step 2: Fix remaining test sites**

Array-index dereferences: `!` in the files' existing style where the list is asserted non-empty nearby or the query itself throws on empty (`getAllBy*`/`findAllBy*`), or bind + `expect(...).toBeDefined()` before use where no such assertion exists (mock call arrays). Other sites: bind the possibly-undefined value to a const and narrow before use without changing assertions or expected values. Name the runtime check per site in your report; empty lists must still fail loudly.

- [ ] **Step 3: Fix the 37 production sites**

Read each site in context first. `graphLayout.ts`: bind indexed reads to consts (or restructure the loop bodies minimally) so every arithmetic use is on a defined local, preserving the layout math exactly; compound writes (`dx[i] += fx`) become bind-guard-write forms on the same indices. `entityCreate.ts`: bind the single found entity and the row resolution before use, closing only the absent-entry/absent-resolution paths (skip the row or return the existing not-found shape the surrounding code already uses — match the file's own conventions, do not invent new result kinds). `LoreGraphPage.tsx`: optional-call or bind-guard the focus targets. No multi-line throw blocks. No other production change.

- [ ] **Step 4: Verify GREEN and checkpoint**

Re-capture once: knowledge 0, repo-wide total `1562`, path-less 0.
Run: `just test-frontend` — PASS.
Run: `just check` — PASS.
Run targeted coverage for the three production files through their covering tests (vitest --coverage on the knowledge test files), parse lcov, and confirm every changed production line has hits > 0; record the evidence in your report. Remove coverage directories afterwards if untracked.
Run: `just test-e2e-file` on each module under `app/capabilities/knowledge/e2e/` (`test_dossiers_e2e.py`, `test_embedding_generation_api_e2e.py`, `test_embedding_generation_e2e.py`, `test_entity_create_e2e.py`, `test_entity_interview_e2e.py`, `test_evidence_e2e.py`, `test_graph_e2e.py`, `test_knowledge_flow_e2e.py`, `test_sources_e2e.py`, `test_unconfigured_e2e.py`) — PASS each.

- [ ] **Step 5: Commit**

```bash
git add app/capabilities/knowledge/web
git commit -m "refactor(web): guard remaining knowledge indexed access" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```