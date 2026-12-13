# No-Unchecked-Indexed-Access Pilot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean the prompts and setup web folders of `noUncheckedIndexedAccess` errors with a throwing catalog lookup helper, and enable the flag in video at zero.

**Architecture:** One helper (`catalogText`) in the shared test catalog module becomes the single guard site for catalog access; pilot test files migrate from direct indexing to it. The web flag stays off until the repo-wide count reaches zero; video's self-contained tsconfig gets the flag as soon as its own count reaches zero.

**Tech Stack:** TypeScript (strict), Biome (no rule against non-null assertions), Vitest, pnpm, just.

**Spec:** docs/superpowers/specs/2026-12-13-no-unchecked-indexed-access-pilot-design.md

## Global Constraints

- No production behavior change; the two setup guards (`AiRulesStep.tsx:141`, `StructureStep.tsx:172`) and the video guards close or fail fast on paths that were previously invalid or crashing.
- Do not add `noUncheckedIndexedAccess` to `web/tsconfig.json`; it stays off until the repo-wide count is verified zero (expected 3,450 after this pilot).
- Do not touch `exactOptionalPropertyTypes` anywhere.
- Catalog access goes through `catalogText`; do not sprinkle non-null assertions for catalog sites. Array-index sites in tests keep the existing `!` style.
- Error message format is exactly `Missing catalog key: <key>` with the key verbatim; English only (CONSTRAINTS rule 5).
- Capability E2E legs must run green in their task (CONSTRAINTS rule 2): prompts one module, setup four modules.
- Conventional commits with hidden types (`refactor`); trailer `Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)` via `git commit --trailer`; no `--no-verify`, no force push; the issue number never appears in a commit subject.
- Heavy gates (full typecheck tallies, `just check`, `just test-frontend`, E2E runs): run `openchamber-heavy wait "<label>"` first, then the gate via `openchamber-heavy claim <ticket> -- <command>` in the foreground. If the helper is unavailable, note it in the report and run the gate directly.

## Review Focus

- A test looks up a key that does not exist in the catalog: the helper throws immediately, naming the key, instead of the assertion failing later on `undefined`.
- A whole locale catalog is missing (`merged[locale]` undefined): the helper throws naming the requested key.
- `order[next]` walks past the last step in `AiRulesStep`/`StructureStep`: `choose` is not called with `undefined`; navigation becomes a no-op.
- A DOM list a test indexes (`radios[0]`, `cards[0]`) is empty: the `!` assertion still dereferences `undefined` and the test fails loudly rather than passing vacuously.
- Video chapter/copy lookups index past the available entries: a guard throws naming the missing index or copy instead of rendering `undefined`.

---

### Task 1: Catalog helper and prompts migration

**Files:**
- Modify: `web/lib/test/catalogs.ts` (add `catalogText` after the accessors at lines 25-27)
- Create: `web/lib/catalogs.test.ts`
- Modify: `app/capabilities/prompts/web/PromptsPage.test.tsx` (62 flagged sites)

**Interfaces:**
- Consumes: `Catalog` type already imported in `web/lib/test/catalogs.ts` from `../generated/catalogs`.
- Produces: `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` — returns the entry; throws `Error` with message `Missing catalog key: <key>` when the catalog or the entry is missing. Task 2 consumes this exact name, signature and message. Dynamic call sites (template-literal or variable keys) cast the key argument `as keyof Catalog`; literal keys are checked at compile time.

- [ ] **Step 1: Write the failing helper test**

Create `web/lib/catalogs.test.ts` importing `{ catalogText }` from `./test/catalogs` and `type Catalog` from `./generated/catalogs`, with three tests: a present key returns its value; an absent key throws with the key in the message (`expect(() => catalogText(catalog, "absent.key" as keyof Catalog)).toThrow("absent.key")`); an undefined catalog throws naming the requested key the same way.

- [ ] **Step 2: Run the helper test to verify it fails**

Run: `pnpm --dir web exec vitest run lib/catalogs.test.ts`
Expected: FAIL — `catalogText` is not exported yet.

- [ ] **Step 3: Implement `catalogText` in `web/lib/test/catalogs.ts`**

Add after the `de`/`en`/`fr` exports:

```ts
export function catalogText(catalog: Catalog | undefined, key: keyof Catalog): string {
  const value = catalog?.[key];
  if (value === undefined) {
    throw new Error(`Missing catalog key: ${key}`);
  }
  return value;
}
```

- [ ] **Step 4: Migrate the prompts test file**

In `PromptsPage.test.tsx`, replace every flagged catalog index access (`de["..."]`, `en["..."]`, `fr["..."]`, including the `merged[locale]` form if present) with `catalogText(de, "...")` (matching accessor), and add `catalogText` to the existing import from the catalogs module. Leave non-catalog indexing and the file's existing `!` assertions untouched. All 62 flagged sites must be gone; assertions and expected values stay identical.

- [ ] **Step 5: Verify GREEN**

Run: `pnpm --dir web exec vitest run lib/catalogs.test.ts` — PASS (3 tests).
Run: `just test-frontend` — PASS (full web unit suite; the helper is shared test support).
Run: `pnpm --dir web exec tsc --noEmit --noUncheckedIndexedAccess > /tmp/tsc-check.txt 2>&1; grep -c 'capabilities/prompts/web' /tmp/tsc-check.txt` — prints `0` (grep exits 1 on a zero count; judge by the printed number). From that same capture, `grep -c 'error TS' /tmp/tsc-check.txt` prints `3707` and `grep 'error TS' /tmp/tsc-check.txt | grep -vcE '\([0-9]+,[0-9]+\): error TS'` prints `0`. Accept `0` only if (a) the path-less count from that capture is `0`, and (b) the repo-wide total from that capture is `3707`, the expected checkpoint after Task 1 — a filtered `0` alone does not prove the compiler ran (a config failure before checking also prints `0`).
Run: `just check` — PASS.
Run: `just test-e2e-file app/capabilities/prompts/e2e/test_prompts_e2e.py` — PASS.

- [ ] **Step 6: Commit**

```bash
git add web/lib/test/catalogs.ts web/lib/catalogs.test.ts app/capabilities/prompts/web/PromptsPage.test.tsx
git commit -m "refactor(web): add throwing catalog lookup and migrate prompts tests" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```

### Task 2: Setup migration and production guards

**Files:**
- Modify: `app/capabilities/setup/web/steps/ConnectionStep.test.tsx` (63 errors)
- Modify: `app/capabilities/setup/web/steps/ProvisioningStep.test.tsx` (63 errors, incl. the mock-order site at line 652)
- Modify: `app/capabilities/setup/web/steps/BasisStep.test.tsx` (50 errors)
- Modify: `app/capabilities/setup/web/steps/StructureStep.test.tsx` (39 errors)
- Modify: `app/capabilities/setup/web/steps/AiRulesStep.test.tsx` (30 errors)
- Modify: `app/capabilities/setup/web/WelcomePage.test.tsx` (10 errors, incl. `merged[locale]` at line 59)
- Modify: `app/capabilities/setup/web/steps/AiRulesStep.tsx:141` (production guard)
- Modify: `app/capabilities/setup/web/steps/StructureStep.tsx:172` (production guard)

**Interfaces:**
- Consumes: `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` from Task 1, thrown message `Missing catalog key: <key>` (dynamic call sites cast the key `as keyof Catalog`).
- Produces: setup folder at zero flagged errors; repo-wide total drops from 3,769 to 3,450 at the checkpoint recount.

- [ ] **Step 1: Confirm the RED baseline**

Run: `pnpm --dir web exec tsc --noEmit --noUncheckedIndexedAccess > /tmp/tsc-check.txt 2>&1; grep -c 'capabilities/setup/web' /tmp/tsc-check.txt` — prints `257`. From that same capture, `grep -c 'error TS' /tmp/tsc-check.txt` prints `3707` and `grep 'error TS' /tmp/tsc-check.txt | grep -vcE '\([0-9]+,[0-9]+\): error TS'` prints `0`. Accept `257` only if (a) the path-less count from that capture is `0`, and (b) the repo-wide total from that capture is `3707`, the checkpoint after Task 1 (before Task 2) — a filtered count alone does not prove the compiler ran.

- [ ] **Step 2: Migrate catalog accesses in the six setup test files**

Replace every flagged `de["..."]`/`en["..."]`/`fr["..."]` and the `merged[locale]["..."]` form (WelcomePage.test.tsx:59) with `catalogText(<accessor>, "...")`, adding `catalogText` to each file's existing catalogs import. Expected: about 232 sites. Assertions and expected values stay identical.

- [ ] **Step 3: Fix the remaining test sites**

Array-index dereferences (22 sites, e.g. `radios[0].getAttribute(...)` in ConnectionStep.test.tsx:468): add `!` in the file's existing style (`radios[0]!`). Mock order (ProvisioningStep.test.tsx:652): bind `api.POST.mock.invocationCallOrder[0]` to a const, assert `expect(firstCallOrder).toBeDefined()`, then use `firstCallOrder!` where the value is consumed. Review Focus line 4 must hold: an empty list fails the test loudly.

- [ ] **Step 4: Add the two production guards**

In `AiRulesStep.tsx` and `StructureStep.tsx`, between `const id = order[next];` and `choose(id);` insert exactly:

```ts
  if (id === undefined) return;
```

No other production change.

- [ ] **Step 5: Verify GREEN and checkpoint recount**

Run: `pnpm --dir web exec tsc --noEmit --noUncheckedIndexedAccess > /tmp/tsc-check.txt 2>&1; grep -c 'capabilities/setup/web' /tmp/tsc-check.txt` — prints `0`. From that same capture, `grep -c 'error TS' /tmp/tsc-check.txt` prints `3450` and `grep 'error TS' /tmp/tsc-check.txt | grep -vcE '\([0-9]+,[0-9]+\): error TS'` prints `0`. Accept `0` only if (a) the path-less count from that capture is `0`, and (b) the repo-wide total from that capture equals `3450`, the expected checkpoint after Task 2 — a filtered `0` alone does not prove the compiler ran.
Run: `just test-frontend` — PASS.
Run: `just check` — PASS.
Run: `just test-e2e-file` on each of `test_setup_e2e.py`, `test_connection_e2e.py`, `test_no_ai_e2e.py`, `test_no_ai_ai_rules_e2e.py` under `app/capabilities/setup/e2e/` — PASS each.
Run: `grep -c 'error TS' /tmp/tsc-check.txt` — prints `3450` from the capture above (checkpoint; record the actual number in the report).

- [ ] **Step 6: Commit**

```bash
git add app/capabilities/setup/web
git commit -m "refactor(web): migrate setup tests to catalogText and guard step order" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```

### Task 3: Video indexed access and flag enable

**Files:**
- Modify: `video/src/DemoVideo.tsx` (10 errors: lines 136, 139, 141, 164, 166, 228, 231, 235, 236)
- Modify: `video/src/camera.ts` (3 errors: lines 206, 212)
- Modify: `video/src/copy.ts` (2 errors: lines 32, 36)
- Modify: `video/tsconfig.json` (add the flag last)

**Interfaces:**
- Consumes: nothing from Tasks 1-2 (independent tree).
- Produces: `video/tsconfig.json` with `"noUncheckedIndexedAccess": true`; its plain `pnpm --dir video typecheck` then enforces the flag.

- [ ] **Step 1: Confirm the RED baseline**

Run: `pnpm --dir video exec tsc --noEmit --noUncheckedIndexedAccess > /tmp/tsc-check.txt 2>&1; grep -c 'error TS' /tmp/tsc-check.txt` — prints `15`. From that same capture, `grep 'error TS' /tmp/tsc-check.txt | grep -vcE '\([0-9]+,[0-9]+\): error TS'` prints `0`. Accept `15` only if (a) the path-less count from that capture is `0`, and (b) the printed number is the direct total for this run (the expected baseline `15`), not a filtered count — a compiler that fails before checking can also produce a plausible-looking count.

- [ ] **Step 2: Fix the three files**

At each flagged site, narrow before use with a guard that throws an `Error` naming the missing chapter index or copy key (for the `copy.ts` assignments, throw naming the missing outro entry instead of assigning `undefined`). Valid chapters and copy render exactly as before; no new copy text is invented.

- [ ] **Step 3: Verify GREEN, then enable the flag**

Run: `pnpm --dir video exec tsc --noEmit --noUncheckedIndexedAccess > /tmp/tsc-check.txt 2>&1; grep -c 'error TS' /tmp/tsc-check.txt` — prints `0`. From that same capture, `grep 'error TS' /tmp/tsc-check.txt | grep -vcE '\([0-9]+,[0-9]+\): error TS'` prints `0`. Accept `0` only if (a) the path-less count from that capture is `0`, and (b) the direct typecheck total from that capture itself is `0` — a filtered `0` alone does not prove the compiler ran; the plain `pnpm --dir video typecheck` below must then PASS with the flag on.
Then add `"noUncheckedIndexedAccess": true` to `compilerOptions` in `video/tsconfig.json`.
Run: `pnpm --dir video typecheck` — PASS.
Run: `pnpm --dir video test` — PASS.
Run: `just video-check` — PASS.

- [ ] **Step 4: Commit**

```bash
git add video/src video/tsconfig.json
git commit -m "refactor(video): fix indexed access and enable noUncheckedIndexedAccess" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"
```