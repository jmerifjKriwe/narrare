# Settings Indexed-Access Wave Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean the settings capability web folder of `noUncheckedIndexedAccess` errors (524 on merged main) with the pilot's catalogText pattern.

**Architecture:** Task 1 migrates every flagged catalog access in the six settings test files to the merged `catalogText` helper (count-asserted mechanical transform). Task 2 clears the remaining index/other test sites and the four production sites with bind-and-use guards, then the checkpoint recount.

**Tech Stack:** TypeScript (strict), Biome, Vitest, pnpm, just.

**Spec:** docs/superpowers/specs/2026-12-13-no-unchecked-indexed-access-settings-design.md (parent: 2026-12-13-no-unchecked-indexed-access-pilot-design.md)

## Global Constraints

- Consume `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` from `web/lib/test/catalogs.ts` as merged; do not edit the helper or its test.
- Literal keys and finite literal-union template keys are passed without casts; only plain-`string` dynamic keys get an explicit `as keyof Catalog` cast at the call site.
- Do not add `noUncheckedIndexedAccess` to `web/tsconfig.json`; do not touch `exactOptionalPropertyTypes`; no tsconfig changes anywhere.
- No production behavior change; new guard lines must execute under existing tests (single-line bind/guard forms, no multi-line throw blocks in uncovered code) — the Sonar new_coverage gate (>= 80) is a merge gate for this repo.
- Assertions and expected values in tests stay identical; only access forms change.
- Verification counts are always derived from ONE captured compiler output file: folder count, repo-wide total, and path-less count (`grep 'error TS' <capture> | grep -vcE '\([0-9]+,[0-9]+\): error TS'`) must all match the step's expected numbers.
- Heavy gates via `openchamber-heavy wait` + `claim` in foreground; if unavailable, note it in the report and run directly.
- Conventional commits, hidden types (`refactor`), trailer `Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)` via `git commit --trailer`; no `--no-verify`; no issue number in commit subjects.

## Review Focus

- A settings test looks up a renamed or misspelled catalog key: literal sites fail typecheck (keyof), dynamic template sites with finite unions fail typecheck per expanded literal, plain-string sites throw `Missing catalog key: <key>` at runtime.
- A settings test indexes an empty DOM/mock list: identify the runtime check that fails if the expected element is missing (a nearby length/called-times assertion, a throwing `getAllBy*` query, or an explicit `toBeDefined()`); TypeScript erases `!`, so `!` alone never proves loud failure.
- `providersSection`/`modelsSection`/`tasksSection` production lookups hit an absent record entry: the bound guard closes the invalid path without changing any valid rendering.
- The checkpoint recount reads 2,926 from the same capture that shows settings at 0 and no path-less diagnostics — a compiler that never checked the project cannot produce that combination.

---

### Task 1: Settings catalog migration

**Files:**
- Modify: `app/capabilities/settings/web/ai-rules/AiRulesPage.test.tsx` (209 flagged)
- Modify: `app/capabilities/settings/web/SettingsPage.test.tsx` (108 flagged)
- Modify: `app/capabilities/settings/web/AtelierDefaultsForm.test.tsx` (84 flagged)
- Modify: `app/capabilities/settings/web/ai-rules/embeddingSection.test.tsx` (76 flagged)
- Modify: `app/capabilities/settings/web/UpdatesSection.test.tsx` (26 flagged)
- Modify: `app/capabilities/settings/web/ai-rules/diagnoseSection.test.tsx` (17 flagged)

**Interfaces:**
- Consumes: `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` from `@shell/lib/test/catalogs` (merged pilot), throwing `Missing catalog key: <key>`.
- Produces: settings flagged total reduced by exactly the catalog-access sites migrated (expected ~460 + any variable-key catalog sites among the test-other bucket); Task 2 starts from that count.

- [ ] **Step 1: Capture the RED baseline once**

Run: `pnpm --dir web exec tsc --noEmit --noUncheckedIndexedAccess > /tmp/tsc-check.txt 2>&1; grep -c 'capabilities/settings/web' /tmp/tsc-check.txt; grep -c 'error TS' /tmp/tsc-check.txt` — prints `524` and `3450`. Classify the settings lines by source line (catalog access vs index vs other) and record per-file catalog counts in your report.

- [ ] **Step 2: Migrate catalog accesses in the six test files**

Replace every flagged catalog index access (`de[...]`, `en[...]`, `fr[...]`, `merged[locale][...]`, including variable/template keys) with `catalogText(<accessor>, <key>)`, adding `catalogText` to each file's existing catalogs import and `import type { Catalog }` only where a cast remains. Cast rule: no cast for literals or finite literal-union templates; `as keyof Catalog` only for plain-`string` dynamic keys. Script the transform with per-file asserted counts against the Step 1 capture; assertions and expected values stay identical.

- [ ] **Step 3: Verify**

Re-capture once and derive: settings folder count equals the Step 1 non-catalog remainder (524 minus migrated catalog sites), repo-wide total equals 3450 minus migrated catalog sites, path-less count 0.
Run targeted vitest for the six files: `pnpm --dir web exec vitest run ../app/capabilities/settings/web/ai-rules/AiRulesPage.test.tsx ../app/capabilities/settings/web/SettingsPage.test.tsx ../app/capabilities/settings/web/AtelierDefaultsForm.test.tsx ../app/capabilities/settings/web/ai-rules/embeddingSection.test.tsx ../app/capabilities/settings/web/UpdatesSection.test.tsx ../app/capabilities/settings/web/ai-rules/diagnoseSection.test.tsx` — PASS.
Run: `just check` — PASS.

- [ ] **Step 4: Commit**

```bash
git add app/capabilities/settings/web
git commit -m "refactor(web): migrate settings tests to catalogText" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```

### Task 2: Settings index sites and production guards

**Files:**
- Modify: the six settings test files from Task 1 (remaining flagged sites only)
- Modify: `app/capabilities/settings/web/ai-rules/providersSection.tsx` (75, 237 — TS2322)
- Modify: `app/capabilities/settings/web/ai-rules/modelsSection.tsx` (376 — TS2322)
- Modify: `app/capabilities/settings/web/ai-rules/tasksSection.tsx` (124 — TS2345)

**Interfaces:**
- Consumes: `catalogText` as in Task 1; the post-Task-1 settings remainder count from Task 1's report.
- Produces: settings folder at 0 flagged errors; repo-wide checkpoint total 2,926.

- [ ] **Step 1: Capture the RED remainder once**

Same capture pattern as Task 1 Step 1: settings count equals Task 1's recorded remainder, total equals 3450 minus Task 1's migrated count, path-less 0. List every remaining site by file:line with its source line.

- [ ] **Step 2: Fix remaining test sites**

Array-index dereferences: `!` in the files' existing style where the list is asserted non-empty nearby, or bind + `expect(...).toBeDefined()` before use where no such assertion exists (mock call arrays). Other sites: bind the possibly-undefined value to a const and narrow before use without changing assertions or expected values. Empty lists must still fail loudly.

- [ ] **Step 3: Fix the four production sites**

Read each site in context first. Bind the possibly-undefined lookup to a const and narrow it in the form the surrounding code already uses (single-line guard or conditional render on the bound const), preserving valid-path rendering exactly. No multi-line throw blocks. No other production change.

- [ ] **Step 4: Verify GREEN and checkpoint**

Re-capture once: settings 0, repo-wide total `2926`, path-less 0.
Run: `just test-frontend` — PASS.
Run: `just check` — PASS.
Run targeted coverage for the three production files through their covering test files (vitest --coverage on the settings test files), parse lcov, and confirm every changed production line has hits > 0; record the evidence in your report. Remove coverage directories afterwards if untracked.
Run: `just test-e2e-file` on each module under `app/capabilities/settings/e2e/` (`test_settings_e2e.py`, `test_ai_rules_e2e.py`, `test_embedding_catalog_e2e.py`, `test_embedding_profiles_e2e.py`, `test_provider_models_e2e.py`, `test_unconfigured_e2e.py`, `test_updates_e2e.py`) — PASS each.

- [ ] **Step 5: Commit**

```bash
git add app/capabilities/settings/web
git commit -m "refactor(web): guard remaining settings indexed access" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```