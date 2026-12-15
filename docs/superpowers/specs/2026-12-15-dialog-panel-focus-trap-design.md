# Dialog panel focus trap — design (#1423)

Status: approved 2026-12-15. Branch: fix/1423-dialog-shift-tab-wrap. Lane: A.

## Intent

A modal must never surrender focus outside its surface for one keypress,
including when the panel itself holds focus (issue #1423, area: web,
kind: a11y, severity: minor).

## Evidence (verified in code, 2026-12-15)

- `web/ui/dialog.tsx:115` sets `tabIndex={-1}` on the panel; landing logic
  `:81-102` focuses the panel when there is no initial-focus target and no
  focusable content other than the close cross.
- `web/ui/modalKeys.tsx:30-31` FOCUSABLE selector excludes `[tabindex="-1"]`.
- Wrap logic `:139-152`: Shift+Tab branch `:144-148` fires only when
  `active === first || !panel.contains(active)`. `contains()` includes the
  panel itself, so panel-focused Shift+Tab gets no `preventDefault()` and
  native tabbing escapes behind the scrim for one keypress.
- Tab from the panel is equally unwrapped by the hook; it stays inside
  only by DOM-order luck (next tabbable is the close cross).
- Empty focusables (`:140` early return): panel-only dialogs can escape
  in both directions, unbounded.
- Pre-existing gap in the shared primitive since introduction
  (`f8c45190b5`, 2026-12-01); newly reachable via the #1397 knowledge
  Dialog migration. Not a regression from that migration.

## Approaches considered

1. **Hook-level fix in `modalKeys.tsx` (chosen).** Panel counts as a
   boundary in both directions; empty list traps on the panel. Covers
   `Dialog` and direct `useModalKeys` callers uniformly.
2. Dialog-only fix in `dialog.tsx` (rejected). Smallest blast radius, but
   leaves the same latent gap in `HelpCentreDialog`,
   `ReleaseNotesDialog`, and `IconRail`, which call `useModalKeys`
   directly.
3. Landing-avoidance only (rejected). Never focusing the panel fails when
   there is nothing else to focus, and panel focus also arises mid-session
   when the focused control unmounts (survivor retirement).

## Chosen semantics (all in `web/ui/modalKeys.tsx`)

- `active === panel` + Shift+Tab + non-empty list: `preventDefault()`,
  focus last focusable.
- `active === panel` + Tab + non-empty list: `preventDefault()`, focus
  first focusable (explicit wrap, no DOM-order luck).
- Empty list + panel-focused: trap on the panel — prevent both
  directions, focus stays. Escape handling untouched. Empty list +
  focus outside panel: unchanged current behaviour.
- Single focusable falls out of the same rule (`first === last`).
- Outside-recovery, disabled exclusion, `enabled=false` stand-down:
  unchanged.
- `web/ui/dialog.tsx` unchanged; panel-as-landing-fallback remains a
  legitimate state, now a trapped one.

## Non-goals

Landing logic, `tabIndex`, the FOCUSABLE selector, caller markup.

## Caller blast radius (builder verifies inertness)

`web/ui/dialog.tsx:71` (sole consumer `AiOffDialog` via setup/settings),
`web/components/HelpCentreDialog.tsx:40,81`,
`web/components/IconRail.tsx:77,232`,
`web/components/ReleaseNotesDialog.tsx:30,59`.
For containers that can never be `document.activeElement`, the panel
branches are inert; the builder confirms per caller before changing code.

## Proof (Lane A)

- Unit pins in `web/ui/modalKeys.test.tsx` beside the existing wrap tests
  (`:64-114`, harness `:17-29`): panel-focused Shift+Tab -> last,
  panel-focused Tab -> first, panel-focused empty -> stays,
  panel-focused single -> sole control. Existing pins stay green.
- New browser E2E leg: real Tab/Shift+Tab from the focused panel stays
  inside the dialog. Load-bearing unknown: no existing surface obviously
  lands focus on the panel naturally (AiOffDialog focuses its back button
  on open; `tabindex={-1}` is never in tab order). Builder's first task is
  confirming how a real-browser leg reaches panel-focused state
  (survivor retirement, close-cross-only dialog, or Playwright-arranged
  focus). If no clean route exists, stop and report — do not silently
  substitute a JS-only assertion.
- jsdom cannot show native tab escape; unit pins assert the hook contract
  (`preventDefault` + focus target), the browser leg proves the symptom
  is gone.

## Gates / routing

- `web/ui` is SHARED surface (`scripts/affected.py:74-78`): affected =
  all E2E suites, plus the new leg. Heavy gates via `heavy-slot`.
- Commit type `fix` with a real `User-visible:` line; `Closes #1423`.
- `secure-issue-work` Phase 2 triage comment + Phase 3 claim
  (`status: in-progress`, assignee) at implementation start.