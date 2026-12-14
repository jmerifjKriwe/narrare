# No-Unchecked-Indexed-Access Shell Wave — Design Addendum

Date: 2026-12-13. Issue: #1347 (wave 6, shell — final wave). Lane: A (bounded wave, three tasks).
Parent designs: pilot, settings, planning, knowledge and writing addenda — their decisions bind here unless this addendum says otherwise.

## Intent

Finish issue #1347: clean the shell (`web/`, everything outside `app/capabilities/*/web/`) of `noUncheckedIndexedAccess` errors (341 on merged main `79b535cf6`, captured 2026-12-13 — the shell diff since that capture is empty, so the count and file list stand), then switch the flag on in `web/tsconfig.json` as the wave's final commit. After this wave the repo-wide flag-on count is **0**, the plain `pnpm --dir web typecheck` enforces the rule permanently, and the PR closes #1347. `exactOptionalPropertyTypes` stays a separate later decision (own enhancement issue with a measured count after this wave, per owner decision).

## Evidence (flag-on typecheck captured once, 2026-12-13)

- Shell total 341 across 30 files: test catalog accesses 175, other test sites 119, production sites 47 in 12 files.
- Catalog test sites concentrate in `components/IconRail.test.tsx` (49), `components/TopBar.test.tsx` (43), `routes/__root.boot.test.tsx` (16), `components/ChromeFrame.test.tsx` (15), `lib/i18n.test.ts` (13), `routes/__root.test.tsx` (11), `ui/toast.test.tsx` (7), `lib/language.test.tsx` (6), `lib/saveStatus.test.ts` (6), `ui/aiOffDialog.test.tsx` (6), and singles in `lib/api/errors.test.ts`, `lib/catalogRules.test.ts`, `routes/__root.start.test.tsx`.
- Largest non-catalog test files: `ui/icons.test.tsx` (41, SVG path walker backed by explicit throws), `lib/language.test.tsx` remainder (32), `routes/__root.boot.test.tsx` remainder (21), `lib/tokens.test.ts` (9), `lib/cover/BookCover.test.tsx` (7).
- Production patterns (read-only research 2026-12-13): `lib/generated/help.ts:356/360` comes from `scripts/generate_capabilities.py` (`typescript_help`, emitted lookup at generator line 1341) — the en fallback is provably present (the scan refuses topics without an en file), so the generator gains a non-null assertion on that one lookup and the output is regenerated, never hand-edited. `lib/cover/hash.ts` byte reads are in-bounds by construction and bitwise ops already coerce absent reads to 0 — `?? 0` keeps values bit-identical (mmh3 vectors pinned in `hash.test.ts`). `lib/format.ts` malformed dates today throw RangeError from Intl on Invalid Date — the guard keeps that failure with a named message on one line. The remaining production sites are already guarded at runtime (length checks, `in` checks, empty checks) and only need bind-and-narrow forms matching each file's convention.

## Decisions

- Three tasks in one PR: Task 1 migrates the 175 flagged catalog sites in shell tests (count-asserted); Task 2 clears the 119 remaining test sites and the 47 production sites (including the generator fix + regeneration for `help.ts`); Task 3 adds `"noUncheckedIndexedAccess": true` to `web/tsconfig.json` as its own commit and verifies plain typecheck, build and `just check` under the flag — and measures (does not fix) the `exactOptionalPropertyTypes` count for the follow-up issue.
- All prior-wave rules carry over: `catalogText` consumed read-only with exact cast discipline; new guard lines must execute under existing tests (Sonar new_coverage >= 80 is a merge gate); empty-list fixes name their runtime check; counts always from one captured compiler output.
- The generated `help.ts` change lands only via `just generate` output in the same commit as its generator change; `just check-generated` must pass.

## Verification evidence path

- Capture-once counts per task: after Task 1 repo total 166 (341 − 175); after Task 2 flag-on total 0 with web flag still off in tsconfig; after Task 3 plain `pnpm --dir web typecheck` passes under the flag.
- Targeted vitest for touched shell test files per task, full `just test-frontend` in Task 2, `just check` throughout, `just check-generated` in Task 2, web build in Task 3.
- Shell E2E leg green in Task 2 (`e2e/shell/test_help_centre_e2e.py`).
- Targeted coverage parse for changed production lines in Task 2 (hits > 0).

## Non-goals

No `exactOptionalPropertyTypes` enablement (measured only); no new gate or script (the existing plain typecheck becomes the enforcement); no behavior change on any valid path.