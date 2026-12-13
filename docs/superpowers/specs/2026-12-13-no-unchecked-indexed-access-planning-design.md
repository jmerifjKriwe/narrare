# No-Unchecked-Indexed-Access Planning Wave — Design Addendum

Date: 2026-12-13. Issue: #1347 (wave 3, planning). Lane: A (bounded wave, two tasks).
Parent designs: pilot and settings addenda — their decisions bind here unless this addendum says otherwise.

## Intent

Continue the burn-down after the merged settings wave (PR #1361): clean the planning capability `web/` folder (539 errors on merged main `f69b966f7`, re-measured 2026-12-13) with the proven pattern, keeping the repo-wide flag off until the total reaches zero. Expected checkpoint after this wave: **2,387** (2,926 − 539).

## Evidence (merged main, flag-on typecheck captured once)

- Planning total 539 across 7 files: six test files hold 533 (`StoryboardPage.test.tsx` 303, `CausalityPage.test.tsx` 74, `timelineDialogs.test.tsx` 67, `TimelinePage.test.tsx` 64, `planningQuery.test.ts` 13, `storyboardDialogs.test.tsx` 12); one production file holds 6 (`sceneDrillIn.tsx`: two byte read-modify-writes at lines 65–66, two index-swap sites at 486 and 502).
- Repo-wide bucketing of the same run (2026-12-13, pre-settings count): planning catalog test accesses 406, test index 104, test other 23, production 6.

## Decisions carried over

- `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` as merged is the migration target; literal and finite-union keys pass without casts, plain-`string` dynamics keep an explicit cast.
- Sonar lesson: new production guard lines must execute under existing tests (bind-then-use / single-line forms); Task 2 verifies changed production lines via targeted coverage.
- Review-criterion lesson: empty-list fixes must name the runtime check that fails (length/called-times assertion, throwing `getAllBy*` query, or explicit `toBeDefined()`); `!` alone is not evidence.
- Task split by seam: Task 1 migrates catalog accesses in the six test files (count-asserted); Task 2 clears remaining index/other test sites and the six `sceneDrillIn.tsx` production sites, then the checkpoint recount.

## Verification evidence path

- Capture-once filtered typecheck: planning folder 0, repo-wide total 2,387, path-less diagnostics 0, all from one capture.
- Targeted vitest for the six planning test files plus full `just test-frontend`; `just check` green.
- Planning E2E legs green: the five modules under `app/capabilities/planning/e2e/`.
- Targeted coverage parse for `sceneDrillIn.tsx` changed lines (hits > 0).

## Non-goals

No repo-wide flag enable; `exactOptionalPropertyTypes` untouched; no catalog helper changes; knowledge/writing/shell folders keep their errors for later waves.