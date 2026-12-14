# Writing Indexed-Access Wave Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean the writing capability web folder of `noUncheckedIndexedAccess` errors (1,221 on merged main) with the proven catalogText pattern.

**Architecture:** Task 1 migrates every flagged catalog access in the writing test files to the merged `catalogText` helper (count-asserted mechanical transform). Task 2 clears the remaining index/other test sites and the 19 production sites across seven files with bind-and-use guards, then the checkpoint recount.

**Tech Stack:** TypeScript (strict), Biome, Vitest, pnpm, just.

**Spec:** docs/superpowers/specs/2026-12-13-no-unchecked-indexed-access-writing-design.md (parents: pilot + settings + planning + knowledge addenda)

## Global Constraints

- Consume `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` from `web/lib/test/catalogs.ts` as merged; do not edit the helper or its test.
- Literal keys and finite literal-union template/variable keys are passed without casts; only plain-`string` dynamic keys get an explicit `as keyof Catalog` cast at the call site.
- Do not add `noUncheckedIndexedAccess` to `web/tsconfig.json`; do not touch `exactOptionalPropertyTypes`; no tsconfig changes anywhere.
- No production behavior change; new guard lines must execute under existing tests (single-line bind/guard forms, no multi-line throw blocks in uncovered code) — the Sonar new_coverage gate (>= 80) is a merge gate for this repo.
- Assertions and expected values in tests stay identical; empty-list fixes must name their runtime check (nearby length/called-times assertion, throwing `getAllBy*`/`findAllBy*` query, or explicit `toBeDefined()`); `!` alone is not evidence of loud failure.
- Verification counts are always derived from ONE captured compiler output: folder count, repo-wide total, and path-less count (`grep 'error TS' <capture> | grep -vcE '\([0-9]+,[0-9]+\): error TS'`) must all match the step's expected numbers.
- Heavy gates via `openchamber-heavy wait` + `claim` in foreground; if unavailable, note it in the report and run directly.
- Conventional commits, hidden types (`refactor`), trailer `Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)` via `git commit --trailer`; no `--no-verify`; no issue number in commit subjects.

## Review Focus

- A writing test looks up a renamed or misspelled catalog key: literal sites fail typecheck (keyof), dynamic template sites with finite unions fail typecheck per expanded literal, plain-string sites throw `Missing catalog key: <key>` at runtime.
- A writing test indexes an empty DOM/mock list: identify the runtime check that fails if the expected element is missing (nearby length/called-times assertion, throwing `getAllBy*` query, or explicit `toBeDefined()`); TypeScript erases `!`, so `!` alone never proves loud failure.
- Production lookups hit an absent entry (missing dock slot, out-of-range zen position, unresolved scene code): the bound guard closes only that invalid path; valid rendering, positions and navigation are identical.
- The checkpoint recount reads 341 from the same capture that shows writing at 0 and no path-less diagnostics — a compiler that never checked the project cannot produce that combination.

---

### Task 1: Writing catalog migration

**Files:**
- Modify: `app/capabilities/writing/web/ShelfPage.test.tsx` (235 flagged)
- Modify: `app/capabilities/writing/web/WorkspacePage.test.tsx` (210 flagged)
- Modify: `app/capabilities/writing/web/SceneEditor.test.tsx` (141 flagged)
- Modify: `app/capabilities/writing/web/BookSettings.test.tsx` (127 flagged)
- Modify: `app/capabilities/writing/web/ZenMode.test.tsx` (56 flagged)
- Modify: `app/capabilities/writing/web/LoreGraphDock.test.tsx` (54 flagged)
- Modify: `app/capabilities/writing/web/EditorColumn.test.tsx` (52 flagged)
- Modify: `app/capabilities/writing/web/ExplorerColumn.test.tsx` (51 flagged)
- Modify: `app/capabilities/writing/web/TreeDialogs.test.tsx` (43 flagged)
- Modify: `app/capabilities/writing/web/InspectorDock.test.tsx` (37 flagged)
- Modify: `app/capabilities/writing/web/GoalSetter.test.tsx` (36 flagged)
- Modify: `app/capabilities/writing/web/StatisticsPage.test.tsx` (30 flagged)
- Modify: `app/capabilities/writing/web/TreeMenu.test.tsx` (24 flagged)
- Modify: `app/capabilities/writing/web/ShelfBanner.test.tsx` (22 flagged)
- Modify: `app/capabilities/writing/web/workspace.test.tsx` (21 flagged)
- Modify: `app/capabilities/writing/web/PromptBar.test.tsx` (17 flagged)
- Modify: `app/capabilities/writing/web/WorkspaceStates.test.tsx` (15 flagged)
- Modify: `app/capabilities/writing/web/useAutosave.test.tsx` (12 flagged)
- Modify: `app/capabilities/writing/web/statistics.test.ts` (11 flagged)
- Modify: `app/capabilities/writing/web/chat/useFreeChat.test.ts` (4 flagged)
- Modify: `app/capabilities/writing/web/SceneSplit.test.tsx` (3 flagged)
- Modify: `app/capabilities/writing/web/BookSettings.registry.test.tsx` (1 flagged)

**Interfaces:**
- Consumes: `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` from `@shell/lib/test/catalogs` (merged pilot), throwing `Missing catalog key: <key>`.
- Produces: writing flagged total reduced by exactly the catalog-access sites migrated (column-exact count from the capture); Task 2 starts from that remainder.

- [ ] **Step 1: Capture the RED baseline once**

Run: `pnpm --dir web exec tsc --noEmit --noUncheckedIndexedAccess > /tmp/tsc-check.txt 2>&1; grep -c 'capabilities/writing/web' /tmp/tsc-check.txt; grep -c 'error TS' /tmp/tsc-check.txt` — prints `1221` and `1562`, path-less count 0. Classify the writing lines by error column (catalog access vs index vs other) and record per-file catalog counts in your report.

- [ ] **Step 2: Migrate catalog accesses in the writing test files**

Replace every flagged catalog index access (`de[...]`, `en[...]`, `fr[...]`, `merged[locale][...]`, including variable/template keys) with `catalogText(<accessor>, <key>)`, adding `catalogText` to each file's existing catalogs import and `import type { Catalog }` only where a cast remains. Cast rule: no cast for literals or finite literal-union templates; `as keyof Catalog` only for plain-`string` dynamic keys. Script the transform with per-file asserted counts against the Step 1 capture; assertions and expected values stay identical.

- [ ] **Step 3: Verify**

Re-capture once and derive: writing folder count equals the Step 1 non-catalog remainder, repo-wide total equals 1562 minus migrated catalog sites, path-less count 0.
Run targeted vitest for the migrated files: `pnpm --dir web exec vitest run ../app/capabilities/writing/web/ShelfPage.test.tsx ../app/capabilities/writing/web/WorkspacePage.test.tsx ../app/capabilities/writing/web/SceneEditor.test.tsx ../app/capabilities/writing/web/BookSettings.test.tsx ../app/capabilities/writing/web/ZenMode.test.tsx ../app/capabilities/writing/web/LoreGraphDock.test.tsx ../app/capabilities/writing/web/EditorColumn.test.tsx ../app/capabilities/writing/web/ExplorerColumn.test.tsx ../app/capabilities/writing/web/TreeDialogs.test.tsx ../app/capabilities/writing/web/InspectorDock.test.tsx ../app/capabilities/writing/web/GoalSetter.test.tsx ../app/capabilities/writing/web/StatisticsPage.test.tsx ../app/capabilities/writing/web/TreeMenu.test.tsx ../app/capabilities/writing/web/ShelfBanner.test.tsx ../app/capabilities/writing/web/workspace.test.tsx ../app/capabilities/writing/web/PromptBar.test.tsx ../app/capabilities/writing/web/WorkspaceStates.test.tsx ../app/capabilities/writing/web/useAutosave.test.tsx ../app/capabilities/writing/web/statistics.test.ts ../app/capabilities/writing/web/chat/useFreeChat.test.ts ../app/capabilities/writing/web/SceneSplit.test.tsx ../app/capabilities/writing/web/BookSettings.registry.test.tsx` — PASS.
Run: `just check` — PASS.

- [ ] **Step 4: Commit**

```bash
git add app/capabilities/writing/web
git commit -m "refactor(web): migrate writing tests to catalogText" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```

### Task 2: Writing index sites and production guards

**Files:**
- Modify: the writing test files from Task 1 (remaining flagged sites only)
- Modify: `app/capabilities/writing/web/LoreGraphDock.tsx` (284, 285, 296, 297, 314, 318, 319, 325 — slot lookups)
- Modify: `app/capabilities/writing/web/zenFocus.ts` (49, 77 x2)
- Modify: `app/capabilities/writing/web/ZenMode.tsx` (198, 202 — focus sites)
- Modify: `app/capabilities/writing/web/sceneTree.ts` (96, 97)
- Modify: `app/capabilities/writing/web/zenTimer.ts` (62, 86)
- Modify: `app/capabilities/writing/web/BookSettings.tsx` (155 — `choose(id)`)
- Modify: `app/capabilities/writing/web/activity.ts` (47)

**Interfaces:**
- Consumes: `catalogText` as in Task 1; the post-Task-1 writing remainder count from Task 1's report.
- Produces: writing folder at 0 flagged errors; repo-wide checkpoint total 341.

- [ ] **Step 1: Capture the RED remainder once**

Same capture pattern as Task 1 Step 1: writing count equals Task 1's recorded remainder, total equals 1562 minus Task 1's migrated count, path-less 0. List every remaining site by file:line with its source line.

- [ ] **Step 2: Fix remaining test sites**

Array-index dereferences: `!` in the files' existing style where the list is asserted non-empty nearby or the query itself throws on empty (`getAllBy*`/`findAllBy*`), or bind + `expect(...).toBeDefined()` before use where no such assertion exists (mock call arrays). Other sites: bind the possibly-undefined value to a const and narrow before use without changing assertions or expected values. Name the runtime check per site in your report; empty lists must still fail loudly.

- [ ] **Step 3: Fix the 19 production sites**

Read each site in context first. `LoreGraphDock.tsx`: bind the slot once per render branch and narrow before use (the slot list is built from the same data the render consumes). `zenFocus.ts`/`zenTimer.ts`: bind indexed chars/positions and guard the invalid index without changing the scan math. `ZenMode.tsx`: bind focus targets and optional-call/guard. `sceneTree.ts`: bind the code-numbers result before destructuring use. `activity.ts`: bind the last element before indexing into the derived arrays. `BookSettings.tsx`: guard the chosen id before `choose(id)` (single-line form matching the file's existing patterns). No multi-line throw blocks. No other production change.

- [ ] **Step 4: Verify GREEN and checkpoint**

Re-capture once: writing 0, repo-wide total `341`, path-less 0.
Run: `just test-frontend` — PASS.
Run: `just check` — PASS.
Run targeted coverage for the seven production files through their covering tests (vitest --coverage on the writing test files), parse lcov, and confirm every changed production line has hits > 0; record the evidence in your report. Remove coverage directories afterwards if untracked.
Run: `just test-e2e-file` on each module under `app/capabilities/writing/e2e/` (`test_chat_dock_e2e.py`, `test_continuation_e2e.py`, `test_crud_e2e.py`, `test_editor_e2e.py`, `test_mobile_e2e.py`, `test_shelf_e2e.py`, `test_statistics_e2e.py`, `test_unconfigured_e2e.py`, `test_workspace_e2e.py`, `test_zen_e2e.py`) — PASS each.

- [ ] **Step 5: Commit**

```bash
git add app/capabilities/writing/web
git commit -m "refactor(web): guard remaining writing indexed access" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```