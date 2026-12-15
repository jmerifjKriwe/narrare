# Zero assertions for every ratchet pattern — plan (2026-12-14)

Spec: `docs/superpowers/specs/2026-12-14-zero-assertions-design.md`
(decisions D7/D11/D12/D15 of the wave spec; owner STOP item 5 on
PR #1403). Lane A (103 files, every capability folder plus `web/`);
seams are the capability folders, paperwork proportional to a
mechanical conformance burn: this plan, per-seam targeted frontend
tests, one independent whole-branch review, E2E legs per touched
capability via `just verify all`.

## Tasks

1. **Oddball sites by hand** (exact-string edits, counts asserted):
   the 5 `shadow-none` continue-button restructures; explorerRows
   drop-edge tokens (`web/globals.css` `--drop-edge-top/bottom` +
   gate case); `rounded-md` ×12, `rounded-2xl` ×2 and the
   TimelinePage calc chip snapped per the spec table; shadow
   oddballs beyond the scripted defaults (`shadow-inner` ×2,
   `shadow-xs` ×4, `shadow-2xl` ×1, `shadow-md` role splits ×9,
   hover lifts); the two `text-[7px]` cover monograms.
2. **Scripted migration** of the remaining corpus (line-scoped,
   comment lines skipped, per-pattern counts printed and matched
   against the re-measured remainder): micro-type steps,
   `shadow-sm`→`shadow-card`, `shadow-lg`→`shadow-overlay`,
   radii rung swaps incl. corner variants, ShelfStates cover radii.
   Diff reviewed hunk by hunk for comment/text damage.
3. **Zero-form test** (`web/lib/tokens.test.ts`): delete
   `RATCHET_BASELINE` and the upper-bound machinery comments; the
   corpus describe asserts zero per pattern (transition-all keeps
   its own zero test); drop-edge gate case beside the shadow tiers.
   Can-fail proof: inject `text-[10px]` and `transition-all` →
   both corpus assertions fail → revert clean. Targeted vitest
   green on the clean tree.
4. **Docs**: DESIGN.md zero end-state (Shapes, Motion, Typography,
   Elevation) after re-fetching `narrare/main`; wave-spec Appendix
   rows 1.3/2.5/2.10–2.12/N4 closed by the follow-up; ledger entry.
   Regenerate `docs/design/system/tokens.css` (`just design-tokens`)
   for the new globals tokens.
5. **Gates on the final tree** (serial; `openchamber-heavy` absent
   on this machine, deviation recorded): `just check`,
   `just test-docs`, `just test-frontend`, `just verify all`.
6. **Review, commits, PR**: independent read-only `plan` session
   reviews the whole diff (odd-ball table in the spec is the
   checklist); fix rounds scoped to findings. Commits after
   APPROVE: `chore(plan)`, `fix(web)` (User-visible line; footer
   `Demo videos: regenerate` — the filmed surfaces in
   `docs/demos/` restyle), `test(web)` (zero-form + pins),
   `chore(docs)` (DESIGN.md + Appendix). Trailer
   `Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)`.
   PR against `main`, plain-language title, body citing STOP
   item 5, gates read and the review verdict. STOP before merge.