# No-Unchecked-Indexed-Access Knowledge Wave — Design Addendum

Date: 2026-12-13. Issue: #1347 (wave 4, knowledge). Lane: A (bounded wave, two tasks).
Parent designs: pilot, settings and planning addenda — their decisions bind here unless this addendum says otherwise.

## Intent

Continue the burn-down after the merged planning wave (PR #1365): clean the knowledge capability `web/` folder (838 errors on merged main `2febee99f`, re-measured 2026-12-13) with the proven pattern, keeping the repo-wide flag off until the total reaches zero. Expected checkpoint after this wave: **1,562** (2,400 − 838; the repo total on current main is 2,400 — 13 above the planning checkpoint 2,387 from main merges since, knowledge itself unchanged at 838).

## Evidence (merged main, flag-on typecheck captured once)

- Knowledge total 838 across 14 files: eleven test files hold 801 (`KnowledgeDock.test.tsx` 205, `LoreGraphPage.test.tsx` 112, `crudDialogs.test.tsx` 107, `DossiersPage.test.tsx` 98, `SourcesPage.test.tsx` 97, `EntityInterview.test.tsx` 88, `EntityCreateDialog.test.tsx` 43, `EntityDossier.test.tsx` 35, `graphLayout.test.ts` 9, `relations.test.ts` 5, `entityCreate.test.ts` 2); three production files hold 37 (`graphLayout.ts` 28 force-layout index reads/writes, `entityCreate.ts` 7 lookup/resolution sites, `LoreGraphPage.tsx` 2 focus sites).
- Earlier bucketing (pre-settings count): knowledge catalog test accesses 652, test index 123, test other 26, production 37. Column-exact counts are Task 1's Step 1 job.

## Decisions carried over

- `catalogText(catalog: Catalog | undefined, key: keyof Catalog): string` as merged is the migration target; literal and finite-union keys pass without casts, plain-`string` dynamics keep an explicit cast.
- Sonar lesson: new production guard lines must execute under existing tests (bind-then-use / single-line forms); Task 2 verifies changed production lines via targeted coverage. The graphLayout loops index arrays by construction-derived indices — guards there must stay on the executed path and keep the arithmetic identical.
- Review-criterion lesson: empty-list fixes must name their runtime check (length/called-times assertion, throwing `getAllBy*` query, or explicit `toBeDefined()`); `!` alone is not evidence.
- Task split by seam: Task 1 migrates catalog accesses in the knowledge test files (count-asserted); Task 2 clears remaining index/other test sites and the 37 production sites, then the checkpoint recount.

## Verification evidence path

- Capture-once filtered typecheck: knowledge folder 0, repo-wide total 1,562, path-less diagnostics 0, all from one capture.
- Targeted vitest for the knowledge test files plus full `just test-frontend`; `just check` green.
- Knowledge E2E legs green: the eleven modules under `app/capabilities/knowledge/e2e/`.
- Targeted coverage parse for the three changed production files (changed lines hit > 0).

## Non-goals

No repo-wide flag enable; `exactOptionalPropertyTypes` untouched; no catalog helper changes; writing/shell folders keep their errors for later waves.