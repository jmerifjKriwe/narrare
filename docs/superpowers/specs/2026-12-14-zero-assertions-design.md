# Zero assertions for every ratchet pattern — design record (2026-12-14)

Status: decided by the owner at the merge STOP gate of wave PR #1403
(STOP item 5, "null assertions as direct follow-up"); this follow-up
executes it. Normative authority stays `docs/design/system/DESIGN.md`
(D7 type floor and shadow tiers, D11 full tokenisation, D12 ratchet,
D15 prose-to-code) and the wave spec
`docs/superpowers/specs/2026-12-13-ui-ux-consistency-audit-design.md`.
This record adds no new design decision; it fixes the replacement
rules the burn-down applies and the end-state the gates assert.

## The remainder, re-measured on the merged tree (2026-12-14)

`web/lib/tokens.test.ts` baselines on `narrare/main` @ 37b1c0eb2
(103 files): bare-rounded 389, micro-type 260, scale-rounded 216,
banned-shadow 204, arbitrary-rounded 3, arbitrary-shadow 2 —
1,074 occurrences. `rgba-literal` and `transition-all` already sit at
corpus-wide zero with no baseline entries and stay zero.

## Replacement rules (DESIGN.md is the only yardstick)

- **Micro-type** (`text-[Npx]`): exact DESIGN steps keep their size —
  11→`text-eyebrow`, 12→`text-meta`, 13→`text-label`, 30→`text-hero`.
  Sub-floor UI text (10/9.5/9/8 px, badges and meta labels) rises to
  `text-eyebrow`: the D7 floor admits nothing below 11 px in the UI.
  The two cover-miniature monograms (`text-[7px]`, IconRail CoverChip
  and the ExplorerColumn book tile) are printed-cover objects under
  D11 and ride `[font-size:var(--cover-font-7)]` instead — the same
  spelling BookCover uses.
- **Shadows:** `shadow-sm` → `shadow-card` (Tier 2; the seams already
  migrated primary buttons, menus' triggers and cards to it);
  `shadow-lg` on floating menus → `shadow-overlay` (Tier 3);
  `shadow-md` by role — floating/hover lift → `shadow-overlay`,
  resting panels and the selected cover-pick → `shadow-card`, the
  NewBookDialog primary button's hover lift drops (its
  `hover:opacity-95` already carries the hover state, as on the
  migrated buttons). The disabled-state `shadow-none` sites (5
  continue buttons) restructure so the shadow lives only in the
  enabled branch: paint preserved, no `none` utility. Cover objects
  (`shadow-2xl` on the ShelfEmpty cover div, `shadow-inner` on the
  BasisStep mini-cover) take `[box-shadow:var(--cover-shadow)]` (D11).
  The WizardHeader brand tile's `shadow-inner` is removed (no tier
  carries an inset deboss; Tier 1 chrome is flat). WelcomePage
  legend swatches lose `shadow-xs` (flat chips); the language
  switch's raised active pill takes `shadow-card`.
- **Radii:** exact rung swaps — bare `rounded` and `rounded-sm` →
  `rounded-[var(--radius-sm)]`, `rounded-lg` →
  `rounded-[var(--radius-control)]`, `rounded-xl` →
  `rounded-[var(--radius-surface)]` (corner variants follow the same
  rung). The off-ladder sizes snap to the rung their role names:
  `rounded-md` (6 px) on menu rows, badges, chips and the chart
  tooltip → 4 px rung; on text buttons, segmented switches, the
  chart wrapper and small panels → 8 px rung;
  `rounded-2xl` (16 px) on the two panels → 12 px rung; the
  TimelinePage `calc(--radius-control - 2px)` chip (6 px) →
  4 px rung. ShelfStates' skeleton covers take the cover edge
  tokens, as BookCover does. No new radius token: the D15 ladder
  is 4/8/12/full.
- **Arbitrary shadow:** the explorer drag-insertion edges
  (`shadow-[inset_0_±2px_0_0_var(--color-primary)]`, chosen so the
  indicator never shifts layout) tokenise as
  `--drop-edge-top` / `--drop-edge-bottom` in `web/globals.css`,
  gated in `tokens.test.ts`, spelled
  `[box-shadow:var(--drop-edge-*)]` — the DESIGN.md path for a new
  elevation ("enters as a tier token with a gate case").

## Test end-state

`RATCHET_BASELINE` is deleted. The corpus describe asserts zero for
every pattern in `RATCHET_PATTERNS` (any occurrence names its file
and rule), keeping the transition-all zero test as the second
assertion. Can-fail proof on the final tree: inject one occurrence
per assertion family → both fail → revert clean.

## Docs end-state

DESIGN.md records the zero end-state dated 2026-12-14 (Shapes radius
rule, Motion paragraph, type-floor and elevation wording; the
drop-edge tokens named under Elevation). The wave spec's Appendix
rows that recorded the retained baseline (1.3, 2.5, 2.10–2.12, N4)
gain the follow-up closure. The wave ledger gains its entry.

## Accepted paint deltas (the cost of conformance, stated plainly)

Sub-floor badges grow 1–4 px; `shadow-sm`'s neutral shadow becomes
the warm card tier at the same geometry; six `rounded-md` sites move
±2 px to their rung; hover lifts on welcome doors and shelf cards
deepen to the overlay tier. No layout, behaviour or string changes.