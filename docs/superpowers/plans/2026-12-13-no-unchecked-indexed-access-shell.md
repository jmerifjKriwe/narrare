# Shell Indexed-Access Wave Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean the shell (`web/`) of `noUncheckedIndexedAccess` errors (341) and switch the flag on in `web/tsconfig.json`, closing issue #1347.

**Architecture:** Task 1 migrates flagged catalog accesses in shell tests to the merged `catalogText` helper (count-asserted). Task 2 clears remaining test sites and the 47 production sites, including the generator fix for `web/lib/generated/help.ts` (regenerated, never hand-edited). Task 3 adds the flag to `web/tsconfig.json` as its own commit and verifies the build under it.

**Tech Stack:** TypeScript (strict), Biome, Vitest, pnpm, just, Python generator (`scripts/generate_capabilities.py`).

**Spec:** docs/superpowers/specs/2026-12-13-no-unchecked-indexed-access-shell-design.md (parents: pilot + settings + planning + knowledge + writing addenda)

## Global Constraints

- Consume `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` as merged; do not edit the helper or its test. Literal/finite-union keys pass without casts; plain-`string` dynamics keep an explicit `as keyof Catalog` cast.
- The flag flip is Task 3 only: until then `web/tsconfig.json` stays unchanged. `exactOptionalPropertyTypes` is never enabled here (Task 3 only measures its count for the follow-up issue).
- `web/lib/generated/help.ts` is changed only by editing its generator (`scripts/generate_capabilities.py`, `typescript_help`) and regenerating via `just generate`; never hand-edit generated output. `just check-generated` must pass.
- No production behavior change; new guard lines must execute under existing tests (single-line bind/guard forms) — Sonar new_coverage >= 80 and duplication <= 3 are merge gates. Hash values in `lib/cover/hash.ts` must stay bit-identical (`?? 0` only).
- Assertions and expected values in tests stay identical (prescribed definedness/length assertions excepted); empty-list fixes name their runtime check (length/called-times assertion, throwing `getAllBy*` query, loop-bound/explicit throw, or `toBeDefined()`); `!` alone is not evidence.
- Verification counts always derive from ONE captured compiler output (folder count, repo-wide total, path-less count from the same capture).
- Heavy gates via `openchamber-heavy wait` + `claim` in foreground; if the slot cannot be granted, note it in the report and run directly (plan fallback).
- Conventional commits, hidden types (`refactor`/`chore`), trailer `Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)` via `git commit --trailer`; no `--no-verify`; no issue number in commit subjects (the PR body carries `Closes #1347`).

## Review Focus

- A shell test looks up a renamed or misspelled catalog key: literal sites fail typecheck (keyof), finite unions fail per expanded literal, plain-string sites throw `Missing catalog key: <key>` at runtime.
- A shell test indexes an empty DOM/mock list: identify the runtime check that fails if the element is missing (length/called-times assertion, throwing query, loop bound with explicit throw, or `toBeDefined()`); TypeScript erases `!`, so `!` alone never proves loud failure.
- Production lookups hit an absent entry (status key, label slot, byte, locale order position, help topic): the bound guard closes only that path; valid rendering, hash values and navigation are identical.
- The generated help lookup: the en fallback is proven present by the generator's own scan refusal, so the assertion closes no reachable path and regeneration is byte-stable apart from that token.
- Task 3's flip: the same capture that showed 0 under the CLI flag must now pass as plain typecheck; a compiler that never ran cannot produce that combination.

---

### Task 1: Shell catalog migration

**Files:**
- Modify: `web/components/IconRail.test.tsx` (53 flagged, 49 catalog)
- Modify: `web/components/TopBar.test.tsx` (44 flagged, 43 catalog)
- Modify: `web/routes/__root.boot.test.tsx` (37 flagged, 16 catalog)
- Modify: `web/lib/language.test.tsx` (38 flagged, 6 catalog)
- Modify: `web/components/ChromeFrame.test.tsx` (15 flagged, 15 catalog)
- Modify: `web/lib/i18n.test.ts` (13 flagged, 13 catalog)
- Modify: `web/routes/__root.test.tsx` (11 flagged, 11 catalog)
- Modify: `web/ui/toast.test.tsx` (7 flagged, 7 catalog)
- Modify: `web/lib/saveStatus.test.ts` (6 flagged, 6 catalog)
- Modify: `web/ui/aiOffDialog.test.tsx` (6 flagged, 6 catalog)
- Modify: `web/lib/api/errors.test.ts` (1 flagged, 1 catalog)
- Modify: `web/lib/catalogRules.test.ts` (1 flagged, 1 catalog)
- Modify: `web/routes/__root.start.test.tsx` (1 flagged, 1 catalog)

**Interfaces:**
- Consumes: `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` from `@shell/lib/test/catalogs` (merged pilot), throwing `Missing catalog key: <key>`.
- Produces: repo-wide flagged total reduced by exactly the catalog-access sites migrated (expected 175); Task 2 starts from that remainder.

- [ ] **Step 1: Capture the RED baseline once**

Run: `pnpm --dir web exec tsc --noEmit --noUncheckedIndexedAccess > /tmp/tsc-check.txt 2>&1; grep -c 'error TS' /tmp/tsc-check.txt` — prints `341`, path-less count 0. Classify the shell sites by error column (catalog access vs other) and record per-file catalog counts in your report; the `merged.<locale>` accesses in `__root.boot.test.tsx` count as catalog when the flagged column is the locale accessor or its index.

- [ ] **Step 2: Migrate catalog accesses in the thirteen test files**

Replace every flagged catalog index access (`de[...]`, `en[...]`, `fr[...]`, `merged[locale][...]`, `merged.<locale>[...]`, including variable/template keys) with `catalogText(<accessor>, <key>)`, adding `catalogText` to each file's existing catalogs import and `import type { Catalog }` only where a cast remains. Cast rule: no cast for literals or finite literal-union templates; `as keyof Catalog` only for plain-`string` dynamic keys. Script the transform with per-file asserted counts against the Step 1 capture; assertions and expected values stay identical.

- [ ] **Step 3: Verify**

Re-capture once and derive: repo-wide total equals 341 minus migrated catalog sites (expected 166), path-less count 0.
Run targeted vitest for the migrated files: `pnpm --dir web exec vitest run components/IconRail.test.tsx components/TopBar.test.tsx routes/__root.boot.test.tsx lib/language.test.tsx components/ChromeFrame.test.tsx lib/i18n.test.ts routes/__root.test.tsx ui/toast.test.tsx lib/saveStatus.test.ts ui/aiOffDialog.test.tsx lib/api/errors.test.ts lib/catalogRules.test.ts routes/__root.start.test.tsx` — PASS.
Run: `just check` — PASS.

- [ ] **Step 4: Commit**

```bash
git add web/components/IconRail.test.tsx web/components/TopBar.test.tsx web/routes/__root.boot.test.tsx web/lib/language.test.tsx web/components/ChromeFrame.test.tsx web/lib/i18n.test.ts web/routes/__root.test.tsx web/ui/toast.test.tsx web/lib/saveStatus.test.ts web/ui/aiOffDialog.test.tsx web/lib/api/errors.test.ts web/lib/catalogRules.test.ts web/routes/__root.start.test.tsx
git commit -m "refactor(web): migrate shell tests to catalogText" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```

### Task 2: Shell index sites, production guards and generator fix

**Files:**
- Modify: shell test files from Task 1 (remaining flagged sites only), plus `web/ui/icons.test.tsx`, `web/lib/tokens.test.ts`, `web/lib/cover/BookCover.test.tsx`, `web/ui/dramaticFormSelect.test.tsx`, `web/components/HelpCentreDialog.test.tsx`, `web/lib/help.test.ts`
- Modify: `web/components/IconRail.tsx` (390, 410), `web/components/TopBar.tsx` (91), `web/components/chrome.ts` (39, 40)
- Modify: `web/lib/numberWords.ts` (37), `web/lib/format.ts` (37), `web/lib/cover/hash.ts` (39 x4, 54, 57, 60)
- Modify: `web/lib/language.tsx` (265, 365, 462, 463, 557, 579, 588), `web/ui/modalKeys.tsx` (147, 151)
- Modify: `web/lib/content/serialize.ts` (69-84, 102), `web/lib/content/normalize.ts` (60, 61)
- Modify: `scripts/generate_capabilities.py` (`typescript_help` emitted lookup, ~line 1341) and regenerated `web/lib/generated/help.ts`

**Interfaces:**
- Consumes: `catalogText` as in Task 1; the post-Task-1 remainder count from Task 1's report.
- Produces: shell at 0 flagged errors under the CLI flag (tsconfig still off); Task 3 flips the flag.

- [ ] **Step 1: Capture the RED remainder once**

Same capture pattern as Task 1 Step 1: repo total equals 341 minus Task 1's migrated count (expected 166), path-less 0. List every remaining site by file:line with its source line.

- [ ] **Step 2: Fix remaining test sites**

Per the research patterns: `icons.test.tsx` path walker already throws on short input (`p.length < arity`, `arity === undefined`) — bind destructured/indexed numbers to consts so the existing throws become the narrowing checks, without changing expected SVG output. `language.test.tsx` chip-menu `items[n]` without length asserts get bind + `expect(...).toBeDefined()`; radio-face indices keep `!` only where the exact-labels assertion pins them. `__root.boot.test.tsx` `merged.<locale>` accesses get bind + loud throw before use (the glob-seeded guarantee is the runtime check). `tokens.test.ts` loop bounds and explicit throws already back its sites — bind consts. `BookCover.test.tsx` record lookups iterate `Object.keys` of the same record — bind consts. `dramaticFormSelect`/`HelpCentreDialog`/`help.test` sites already sit behind adjacent assertions — `!` at the flagged access only. No assertion or expected value changes beyond prescribed definedness/length additions.

- [ ] **Step 3: Fix the 47 production sites**

Per file, matching each file's own convention (research details in the spec's parent wave reports and code comments): `IconRail.tsx` bind the STATUS_KEYS key before `t()` (the `in` guard at 389 already proves presence) and bind the email split element; `TopBar.tsx` same split bind; `chrome.ts` bind word/char elements with the file's existing `?? ""` fallback; `numberWords.ts` single-line guard returning the existing digit fallback for an absent key (unreachable after the 1–20 bound at line 34); `format.ts` single-line guard throwing a named `RangeError` for a malformed date (the same failure Intl produces today); `hash.ts` `?? 0` on every byte read (bit-identical by bitwise coercion, mmh3 vectors pinned); `language.tsx` `?.focus()` forms, `?? 0` comparisons, and `=== undefined` early returns exactly as the file already does elsewhere; `modalKeys.tsx` optional focus calls; `serialize.ts`/`normalize.ts` bind loop elements before dereferencing (loop bounds already guarantee presence). No multi-line throw blocks in production; `format.ts`'s one-line throw is the only intentional throw and names the malformed value's failure.

- [ ] **Step 4: Fix the generator and regenerate**

In `scripts/generate_capabilities.py` (`typescript_help`, ~line 1341), add the non-null assertion to the emitted en-fallback lookup (`group.locales["en"]!`) so the generated `picked` narrows to the entry type. Run `just generate`, confirm the only generated diffs are `web/lib/generated/help.ts` (the `!` token at the two flagged lines' source) with no other drift, and commit generator + regenerated output together.

- [ ] **Step 5: Verify GREEN**

Re-capture once: repo-wide total `0`, path-less 0 (flag still off in tsconfig at this point).
Run: `just test-frontend` — PASS.
Run: `just check` — PASS. Run: `just check-generated` — PASS.
Run targeted coverage for the changed production files through their covering tests (vitest --coverage on the shell test files), parse lcov, and confirm every changed executable production line has hits > 0; record the evidence. Remove coverage directories afterwards if untracked.
Run: `just test-e2e-file e2e/shell/test_help_centre_e2e.py` — PASS.

- [ ] **Step 6: Commit**

```bash
git add web scripts/generate_capabilities.py
git commit -m "refactor(web): guard remaining shell indexed access" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```

### Task 3: Enable the flag

**Files:**
- Modify: `web/tsconfig.json` (add `"noUncheckedIndexedAccess": true` to `compilerOptions`)

**Interfaces:**
- Consumes: Task 2's zero-count capture under the CLI flag.
- Produces: plain `pnpm --dir web typecheck` now enforces the flag; repo-wide count stays 0; measured `exactOptionalPropertyTypes` count recorded in the report for the follow-up issue (coordinator files it after merge).

- [ ] **Step 1: Flip the flag**

Add `"noUncheckedIndexedAccess": true` to `compilerOptions` in `web/tsconfig.json` (next to `"strict": true`). No other config change.

- [ ] **Step 2: Verify under the flag**

Run: `pnpm --dir web typecheck` — PASS (this is now the flag-on typecheck).
Run: `pnpm --dir web build` — PASS.
Run: `just check` — PASS.
Measure only: `pnpm --dir web exec tsc --noEmit --exactOptionalPropertyTypes > /tmp/tsc-eopt.txt 2>&1; grep -c 'error TS' /tmp/tsc-eopt.txt` — record the number and the per-area split in your report; do not fix anything for it.

- [ ] **Step 3: Commit**

```bash
git add web/tsconfig.json
git commit -m "refactor(web): enable noUncheckedIndexedAccess" -m "Final step of issue 1347: with every capability and the shell at zero flagged sites, the web typecheck now enforces the flag permanently. Closes #1347." --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```