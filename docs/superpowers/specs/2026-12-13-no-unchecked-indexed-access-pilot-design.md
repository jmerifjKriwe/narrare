# No-Unchecked-Indexed-Access Pilot — Design

Date: 2026-12-13. Issue: #1347. Lane: A (bounded wave, three tasks).

## Intent and why

Enable `noUncheckedIndexedAccess` in the web TypeScript config without a
big-bang break. The flag makes every indexed access `T | undefined`, so code
must handle the absent case explicitly instead of assuming presence. Measured
2026-12-12 and re-measured 2026-12-13 on this checkout: **3,769 errors** in
97 files (writing 1,208; knowledge 838; planning 539; settings 524; shell 341;
setup 257; prompts 62). Turning the flag on today breaks the build everywhere,
so the issue's trigger is incremental: clean one capability folder at a time,
smallest first, and flip the flag only when the repo-wide count reaches zero.

## Goals

- Pilot on the two smallest folders, prompts (62) and setup (257), and prove
  the fix pattern and its real cost before committing to the large folders.
- Clear the pilot's dominant root cause — 294 of 319 pilot errors — at one
  site instead of sprinkling assertions.
- Assess `video/` in the same pass: 15 errors in three files; its tsconfig is
  self-contained, so its flag can be enabled as soon as its count reaches zero.

## Non-goals and anti-goals

- No repo-wide flag enable in `web/tsconfig.json` until the count is zero.
- `exactOptionalPropertyTypes` stays a separate, later decision.
- No production behavior change. The two setup production guards close only
  the previously invalid path (`choose(undefined)`); video guards fail fast
  where the code previously crashed on an undefined dereference.
- Anti-goal: hundreds of per-call-site non-null assertions for catalog access,
  and any permanent per-folder guard infrastructure built before the wave
  decision.

## Evidence that shapes the pilot

- All 62 prompts errors sit in `PromptsPage.test.tsx`. Setup errors sit in six
  test files (255) plus one line each in `AiRulesStep.tsx:141` and
  `StructureStep.tsx:172`.
- 294 of 319 are catalog accesses. Root: `web/lib/test/catalogs.ts:17-27`
  builds `merged: Record<string, Catalog>` via `Object.fromEntries`, so the
  exported `de`/`en`/`fr` accessors are `Catalog | undefined`, and every
  downstream `de["key"]` inherits the possibly-undefined.
- 22 further pilot errors are array-index dereferences in setup tests
  (`radios[0]`, `cards[0]`); the codebase already uses `!` for this in tests
  (e.g. `PromptsPage.test.tsx:223`), and Biome sets no ban on it
  (`biome.json:16-30`, preset none).
- No `Map.get` or generated-schema errors in the pilot folders.

## Approaches considered

1. **Root typing fix in the helper** — type the accessors precisely where they
   are defined. Smallest diff, but leaves missing-key failures as confusing
   downstream `undefined` errors in tests.
2. **Non-null assertion at each call site** — strictly folder-local, but about
   294 repeated assertions in the pilot and the same root in every later folder.
3. **Throwing lookup helper (chosen)** — one function that takes a possibly
   undefined catalog plus a key, returns the string, and throws naming the
   missing key. One guard site, clear test failures, reusable pattern for the
   wave. Cost: the largest pilot diff and a second access style until the wave
   migrates the remaining folders.

## Decisions

- Helper `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` in
  `web/lib/test/catalogs.ts`. If the catalog or the entry is missing it throws
  `Missing catalog key: <key>` with the key verbatim. It is the only guard site
  for catalog access; no fallback value.
- Task split (seams, not files): Task 1 prompts (helper plus its 62 sites,
  smallest proof), Task 2 setup (remaining catalog sites, array-index sites,
  one mock-order site, two production guards), Task 3 video (fix, then enable
  its flag).
- After Task 2, a checkpoint recount: expected repo-wide total 3,450. The wave
  decision then uses the measured pilot cost and a pattern classification of
  the remaining folders (production-code share in writing/knowledge is not yet
  classified).

## Verification evidence path

- Filtered typecheck per folder with the flag on the command line reaches 0
  (`pnpm --dir web exec tsc --noEmit --noUncheckedIndexedAccess`, tallied by
  path prefix).
- `just test-frontend` (full web unit suite) green — required because the
  helper lives in shared test support.
- `just check` green (Biome, Pyright, whole-project tsc, brand, design tokens).
- Existing E2E legs green: prompts (`test_prompts_e2e.py`), setup (four
  modules under `app/capabilities/setup/e2e/`), video via `just video-check`
  after its flag is on.
- A unit test for the helper itself (present key returns, missing key throws
  naming it, undefined catalog throws naming it) lands in Task 1.

## Constraints

- Standing rules (`docs/_shared/CONSTRAINTS.md`): capability E2E green (rule
  2); English in code, tests, developer docs and issues (rule 5) — the error
  message is English; capabilities import the shell, never each other (rule 1)
  — the helper lives in shell test support.
- Governance budget: no new gate, hook or mandatory document; the filtered
  typecheck is a verification command, not a standing gate.
- Hidden commit types (`refactor`); no `--no-verify`, no force push.