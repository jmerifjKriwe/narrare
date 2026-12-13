# Planning Indexed-Access Wave Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean the planning capability web folder of `noUncheckedIndexedAccess` errors (539 on merged main) with the pilot/settings catalogText pattern.

**Architecture:** Task 1 migrates every flagged catalog access in the six planning test files to the merged `catalogText` helper (count-asserted mechanical transform). Task 2 clears the remaining index/other test sites and the six `sceneDrillIn.tsx` production sites with bind-and-use guards, then the checkpoint recount.

**Tech Stack:** TypeScript (strict), Biome, Vitest, pnpm, just.

**Spec:** docs/superpowers/specs/2026-12-13-no-unchecked-indexed-access-planning-design.md (parents: pilot + settings addenda)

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

- A planning test looks up a renamed or misspelled catalog key: literal sites fail typecheck (keyof), dynamic template sites with finite unions fail typecheck per expanded literal, plain-string sites throw `Missing catalog key: <key>` at runtime.
- A planning test indexes an empty DOM/mock list: identify the runtime check that fails if the expected element is missing (nearby length/called-times assertion, throwing `getAllBy*` query, or explicit `toBeDefined()`); TypeScript erases `!`, so `!` alone never proves loud failure.
- `sceneDrillIn` byte writes and index swaps hit an absent entry (short byte array, swap index out of range): the bound guard closes only that invalid path; valid bytes and swaps are identical.
- The checkpoint recount reads 2,387 from the same capture that shows planning at 0 and no path-less diagnostics — a compiler that never checked the project cannot produce that combination.

---

### Task 1: Planning catalog migration

**Files:**
- Modify: `app/capabilities/planning/web/StoryboardPage.test.tsx` (303 flagged)
- Modify: `app/capabilities/planning/web/CausalityPage.test.tsx` (74 flagged)
- Modify: `app/capabilities/planning/web/timelineDialogs.test.tsx` (67 flagged)
- Modify: `app/capabilities/planning/web/TimelinePage.test.tsx` (64 flagged)
- Modify: `app/capabilities/planning/web/planningQuery.test.ts` (13 flagged)
- Modify: `app/capabilities/planning/web/storyboardDialogs.test.tsx` (12 flagged)

**Interfaces:**
- Consumes: `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` from `@shell/lib/test/catalogs` (merged pilot), throwing `Missing catalog key: <key>`.
- Produces: planning flagged total reduced by exactly the catalog-access sites migrated (column-exact count from the capture); Task 2 starts from that remainder.

- [ ] **Step 1: Capture the RED baseline once**

Run: `pnpm --dir web exec tsc --noEmit --noUncheckedIndexedAccess > /tmp/tsc-check.txt 2>&1; grep -c 'capabilities/planning/web' /tmp/tsc-check.txt; grep -c 'error TS' /tmp/tsc-check.txt` — prints `539` and `2926`, path-less count 0. Classify the planning lines by error column (catalog access vs index vs other) and record per-file catalog counts in your report.

- [ ] **Step 2: Migrate catalog accesses in the six test files**

Replace every flagged catalog index access (`de[...]`, `en[...]`, `fr[...]`, `merged[locale][...]`, including variable/template keys) with `catalogText(<accessor>, <key>)`, adding `catalogText` to each file's existing catalogs import and `import type { Catalog }` only where a cast remains. Cast rule: no cast for literals or finite literal-union templates; `as keyof Catalog` only for plain-`string` dynamic keys. Script the transform with per-file asserted counts against the Step 1 capture; assertions and expected values stay identical.

- [ ] **Step 3: Verify**

Re-capture once and derive: planning folder count equals the Step 1 non-catalog remainder, repo-wide total equals 2926 minus migrated catalog sites, path-less count 0.
Run targeted vitest for the six files: `pnpm --dir web exec vitest run ../app/capabilities/planning/web/StoryboardPage.test.tsx ../app/capabilities/planning/web/CausalityPage.test.tsx ../app/capabilities/planning/web/timelineDialogs.test.tsx ../app/capabilities/planning/web/TimelinePage.test.tsx ../app/capabilities/planning/web/planningQuery.test.ts ../app/capabilities/planning/web/storyboardDialogs.test.tsx` — PASS.
Run: `just check` — PASS.

- [ ] **Step 4: Commit**

```bash
git add app/capabilities/planning/web
git commit -m "refactor(web): migrate planning tests to catalogText" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```

### Task 2: Planning index sites and production guards

**Files:**
- Modify: the six planning test files from Task 1 (remaining flagged sites only)
- Modify: `app/capabilities/planning/web/sceneDrillIn.tsx` (65, 66, 486 x2, 502 x2)

**Interfaces:**
- Consumes: `catalogText` as in Task 1; the post-Task-1 planning remainder count from Task 1's report.
- Produces: planning folder at 0 flagged errors; repo-wide checkpoint total 2,387.

- [ ] **Step 1: Capture the RED remainder once**

Same capture pattern as Task 1 Step 1: planning count equals Task 1's recorded remainder, total equals 2926 minus Task 1's migrated count, path-less 0. List every remaining site by file:line with its source line.

- [ ] **Step 2: Fix remaining test sites**

Array-index dereferences: `!` in the files' existing style where the list is asserted non-empty nearby or the query itself throws on empty (`getAllBy*`), or bind + `expect(...).toBeDefined()` before use where no such assertion exists (mock call arrays). Other sites: bind the possibly-undefined value to a const and narrow before use without changing assertions or expected values. Name the runtime check per site in your report; empty lists must still fail loudly.

- [ ] **Step 3: Fix the six production sites in `sceneDrillIn.tsx`**

Read each site in context first. Byte writes (65–66): bind each possibly-undefined byte and narrow before the read-modify-write in a single-line form the surrounding code's tests execute. Index swaps (486, 502): bind both swapped values and swap only when both are defined, preserving valid-path order and references exactly. No multi-line throw blocks. No other production change.

- [ ] **Step 4: Verify GREEN and checkpoint**

Re-capture once: planning 0, repo-wide total `2387`, path-less 0.
Run: `just test-frontend` — PASS.
Run: `just check` — PASS.
Run targeted coverage for `sceneDrillIn.tsx` through its covering tests (vitest --coverage on the planning test files), parse lcov, and confirm every changed production line has hits > 0; record the evidence in your report. Remove coverage directories afterwards if untracked.
Run: `just test-e2e-file` on each module under `app/capabilities/planning/e2e/` (`test_causality_e2e.py`, `test_drill_in_e2e.py`, `test_manuscript_scenes_e2e.py`, `test_storyboard_e2e.py`, `test_timeline_e2e.py`) — PASS each.

- [ ] **Step 5: Commit**

```bash
git add app/capabilities/planning/web
git commit -m "refactor(web): guard remaining planning indexed access" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```