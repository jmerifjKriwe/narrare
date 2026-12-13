# No-Unchecked-Indexed-Access Writing Wave — Design Addendum

Date: 2026-12-13. Issue: #1347 (wave 5, writing). Lane: A (bounded wave, two tasks).
Parent designs: pilot, settings, planning and knowledge addenda — their decisions bind here unless this addendum says otherwise.

## Intent

Continue the burn-down after the merged knowledge wave (PR #1370): clean the writing capability `web/` folder (1,221 errors on merged main `582b7018b`, re-measured 2026-12-13) with the proven pattern, keeping the repo-wide flag off until the total reaches zero. Expected checkpoint after this wave: **341** (1,562 − 1,221) — exactly the shell remainder, which is the final wave before the flag flip.

## Evidence (merged main, flag-on typecheck captured once)

- Writing total 1,221 across 29 files: 22 test files hold 1,202 (largest: `ShelfPage.test.tsx` 235, `WorkspacePage.test.tsx` 210, `SceneEditor.test.tsx` 141, `BookSettings.test.tsx` 127); 7 production files hold 19 sites (`LoreGraphDock.tsx` 8 slot lookups, `zenFocus.ts` 3, `ZenMode.tsx` 2 focus sites, `sceneTree.ts` 2, `zenTimer.ts` 2, `BookSettings.tsx` 1 `choose(id)`, `activity.ts` 1).
- Repo total on the same capture: 1,562 (writing 1,221 + shell 341; every other capability at 0).

## Decisions carried over

- `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` as merged is the migration target; literal and finite-union keys pass without casts, plain-`string` dynamics keep an explicit cast.
- Sonar lesson: new production guard lines must execute under existing tests (bind-then-use / single-line forms, helpers only where existing tests already execute them); Task 2 verifies changed production lines via targeted coverage.
- Review-criterion lesson: empty-list fixes must name their runtime check (length/called-times assertion, throwing `getAllBy*`/`findAllBy*` query, or explicit `toBeDefined()`); `!` alone is not evidence.
- Task split by seam: Task 1 migrates catalog accesses in the writing test files (count-asserted, column-exact); Task 2 clears remaining index/other test sites and the 19 production sites, then the checkpoint recount.

## Verification evidence path

- Capture-once filtered typecheck: writing folder 0, repo-wide total 341, path-less diagnostics 0, all from one capture.
- Targeted vitest for the writing test files plus full `just test-frontend`; `just check` green.
- Writing E2E legs green: the ten modules under `app/capabilities/writing/e2e/`.
- Targeted coverage parse for the seven changed production files (changed lines hit > 0).

## Non-goals

No repo-wide flag enable in this wave (the shell wave flips it); `exactOptionalPropertyTypes` untouched; no catalog helper changes; shell folder keeps its 341 errors for the final wave.