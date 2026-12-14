# No-Unchecked-Indexed-Access Settings Wave — Design Addendum

Date: 2026-12-13. Issue: #1347 (wave 2, settings). Lane: A (bounded wave, two tasks).
Parent design: 2026-12-13-no-unchecked-indexed-access-pilot-design.md — its decisions bind here unless this addendum says otherwise.

## Intent

Continue the burn-down after the merged pilot (prompts + setup, PR #1357): clean the settings capability `web/` folder (524 errors on merged main `8881b88ec`, re-measured 2026-12-13) with the proven pattern, keeping the repo-wide flag off until the total reaches zero. Expected checkpoint after this wave: **2,926** (3,450 − 524).

## Evidence (merged main, flag-on typecheck captured once)

- Settings total 524 across 9 files: six test files hold 520 (`AiRulesPage.test.tsx` 209, `SettingsPage.test.tsx` 108, `AtelierDefaultsForm.test.tsx` 84, `embeddingSection.test.tsx` 76, `UpdatesSection.test.tsx` 26, `diagnoseSection.test.tsx` 17); three production files hold one or two sites each (`providersSection.tsx` 2× TS2322, `modelsSection.tsx` TS2322, `tasksSection.tsx` TS2345).
- Repo-wide bucketing of the same run: settings catalog test accesses 460, test index 50, test other 10, production 4.

## Decisions carried over and adjusted

- `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` from the pilot (as amended by its HeyDeer rounds) is the migration target. Literal keys need no cast; finite literal-union template keys need no cast; plain-`string` dynamic keys keep an explicit `as keyof Catalog` cast at the call site.
- Sonar lesson from the pilot's gate failures: new production guard lines must execute under existing tests. Prefer bind-then-use and single-line guard forms on covered paths; no multi-line throw blocks in code the tests cannot reach. Task 2 verifies changed production lines via targeted coverage, as the pilot fix waves did.
- Task split by seam: Task 1 migrates catalog accesses in the six test files (mechanical, count-asserted); Task 2 clears the remaining index/other test sites and the four production sites, then the checkpoint recount.

## Verification evidence path

- Capture-once filtered typecheck: settings folder 0, repo-wide total 2,926, path-less diagnostics 0, all derived from one capture.
- Targeted vitest for the six settings test files plus full `just test-frontend`; `just check` green.
- Settings E2E legs green: the seven modules under `app/capabilities/settings/e2e/`.
- Targeted coverage parse for the three changed production files (changed lines hit > 0).

## Non-goals

No repo-wide flag enable; `exactOptionalPropertyTypes` untouched; no catalog helper changes (it is correct as merged); planning/knowledge/writing/shell folders keep their errors for later waves.