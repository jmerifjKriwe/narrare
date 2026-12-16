# Dialog Panel Focus Trap (#1423) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Panel-focused Tab/Shift+Tab inside `useModalKeys` wraps within the dialog instead of escaping behind the scrim once, including the empty-focusables case.

**Architecture:** One seam, one task: the hook-level boundary fix in `web/ui/modalKeys.tsx`, its jsdom pins, and the first real-browser E2E leg land together. `web/ui/dialog.tsx` is unchanged; the panel remains a legitimate focus landing state, now a trapped one.

**Tech Stack:** TypeScript/React (`web/ui`), Vitest + Testing Library (jsdom), Python Playwright E2E (`e2e/shell/` pattern), `just` gates via `heavy-slot`.

**Spec:** `~/.opencode/plan/2026-12-15-dialog-panel-focus-trap-design.md` (approved 2026-12-15; moved into `docs/superpowers/specs/` at execution start, Step 1d)

## Global Constraints

- English code, tests, developer docs, and GitHub artifacts; no new user-visible copy, so no i18n catalog changes (`docs/_shared/CONSTRAINTS.md` rule 5).
- The browser leg drives a real user-reachable dialog surface through the real UI — no test-only fake dialog (rule 2). A JS-only assertion substituted for keyboard proof is a review finding.
- A failing/flaky test is never skipped, `xit`-ed, or re-rolled; root-cause first (`CONSTRAINTS.md`, Flakes).
- `web/ui` is SHARED surface (`scripts/affected.py:74-78`): the affected set is all E2E suites. Confirm the set from `scripts/affected.py` and run exactly it green.
- Heavy gates (`just check`, `just verify`, E2E runs) run only via `heavy-slot run "<label>" -- <command>`; exit 75 means blocked — report, never run the gate directly.
- UI work is implemented and reviewed by subagents, never inline in the coordinating session; every dispatch names concrete implementer/reviewer models from the local assignment. The reviewer is read-only (no edit/stage/commit/push).
- Nothing is committed before review is green. Commit: `fix` type with a real `User-visible:` line, `Closes #1423` in the body, `Assisted-by: OpenCode (<implementer model>)` trailer via `git commit --trailer`. No `--no-verify`, no force push.
- `secure-issue-work` Phase 2 triage comment and Phase 3 claim happen at execution start (Step 1a), before any code.

## Review Focus

- Panel-focused empty dialog: Tab traps on the panel, but Escape must still answer through the caller (the Escape branch precedes the Tab branch and stays untouched) — pinned in Step 2.
- Focus outside the panel with an empty population: behaviour unchanged (no takeover by containers that can never hold focus) — inertness verified per caller in Step 1b, existing outside-recovery pins stay green.
- Panel wrap targets are the same live `first`/`last` population as the existing branches (DOM-order `querySelectorAll`, close cross first when shown) — no new ordering logic.
- Disabled-only-after-removal (survivor retirement lands focus on the panel): the trap recomputes the population at keydown, so single/empty pins cover the live cases, not a stale list.
- Focus genuinely outside with a non-empty population: recovery to first/last unchanged — existing pins (`modalKeys.test.tsx:83-105`) are the regression proof.

---

### Task 1: Hook panel trap + unit pins + browser E2E leg (one seam)

**Files:**
- Modify: `web/ui/modalKeys.tsx:139-152` (Tab branch of `onKey`; empty guard at `:140`)
- Modify: `web/ui/modalKeys.test.tsx` (harness `:17-29`; new pins beside wrap tests `:64-114`)
- Create: browser leg at the path decided in Step 1c (default candidate: `e2e/shell/test_dialog_focus_trap_e2e.py`, following `e2e/shell/test_release_notes_e2e.py:57-96` focus-assertion pattern)

**Interfaces:**
- Consumes: `useModalKeys(panelRef, onEscape, options?)` and exported `FOCUSABLE` — signatures unchanged.
- Produces: unchanged hook signature; new behaviour contract — panel-focused Tab wraps to first, Shift+Tab to last, empty+panel-focused traps. Later tasks (none planned) rely only on this contract.

- [ ] **Step 1: Pre-flight**
  - a. Claim the issue (`secure-issue-work`): post the Phase 2 triage comment (`classification=READY; duplicate check: none; scope: area:web`), then `gh issue edit 1423 --add-label "status: in-progress" --add-assignee jmerifjKriwe`. If `gh issue edit` fails, use the REST API for labels/assignees.
  - b. Inertness check: for each direct caller (`web/ui/dialog.tsx:71`, `web/components/HelpCentreDialog.tsx:40,81`, `web/components/IconRail.tsx:77,232`, `web/components/ReleaseNotesDialog.tsx:30,59`), record whether its panel element can ever be `document.activeElement` (has `tabIndex={-1}` or equivalent). Callers that cannot are inert under the fix; note any that can in the task report.
  - c. Browser-leg route: determine the real surface and the exact route to panel-focused state (natural landing, survivor retirement, or Playwright-arranged focus on the panel locator), and the leg's path. If no clean real-surface route exists, STOP and report to the coordinator per the design — do not substitute a JS-only assertion.
  - d. Move (never copy) the design and this plan: `~/.opencode/plan/2026-12-15-dialog-panel-focus-trap-design.md` -> `docs/superpowers/specs/`, `~/.opencode/plan/2026-12-15-dialog-panel-focus-trap-plan.md` -> `docs/superpowers/plans/`.

- [ ] **Step 2: Write the failing unit pins in `web/ui/modalKeys.test.tsx`**

  Harness change: add `tabIndex={-1}` to the `Panel` div (`:17-29`, mirroring `dialog.tsx:115`; the FOCUSABLE selector excludes `[tabindex="-1"]`, so the population is unchanged). Add two harness components beside `Panel`, following the `SuspendedPanel` pattern (`:33-45`): `EmptyPanel` (panel div `tabIndex={-1}`, `role="dialog"`, no controls) and `SinglePanel` (same div with one `<button>only</button>`).

  New tests (existing style: `render`, `screen.getByRole`, `.focus()`, `fireEvent.keyDown(document, ...)`, assert `document.activeElement`):
  - `it("Shift+Tab on the panel wraps to the last control")` — focus panel (`getByRole("dialog", { name: "panel" })`), Shift+Tab, expect last button active.
  - `it("Tab on the panel wraps to the first control")` — focus panel, Tab, expect first button active.
  - `it("Tab on an empty panel stays on the panel")` and `it("Shift+Tab on an empty panel stays on the panel")` — jsdom performs no native tab movement, so also assert the contract directly: `expect(fireEvent.keyDown(document, { key: "Tab" })).toBe(false)` (default prevented) and panel still active.
  - `it("Tab on the panel with a single control lands on that control")` and the Shift+Tab twin — focus `SinglePanel` panel, expect the `only` button active.
  - `it("Escape on an empty trapped panel still answers")` — focus panel, Escape, expect `onEscape` called once.

- [ ] **Step 3: Run the unit pins red**

  Run: `cd web && pnpm vitest run ui/modalKeys.test.tsx`
  Expected: FAIL — the two panel-wrap pins and single-control pins (focus stays on the panel; hook does nothing today) and the empty-trap `preventDefault` pins (currently the `:140` early return). Existing pins PASS.

- [ ] **Step 4: Write the browser leg red**

  Create the leg at the Step 1c path, following the neighboring shell leg's fixtures and assertion style. Assertions (real keyboard, real dialog surface, panel-focused via the Step 1c route):
  - `Shift+Tab` -> last in-dialog control `to_be_focused()` (not any element behind the scrim);
  - `Tab` -> first in-dialog control `to_be_focused()`;
  - Escape still closes/answers per the surface's own rule.
  Run: `heavy-slot run "1423-e2e-red" -- just test-e2e-file <leg-path>`
  Expected: FAIL on current code — panel-focused Shift+Tab escapes (active element leaves the dialog). If the leg cannot observe the escape red, STOP and report; a leg that passes before the fix proves nothing.

- [ ] **Step 5: Implement the boundary in `web/ui/modalKeys.tsx` (`onKey`, Tab section)**

  Replace the empty guard and branch conditions so the panel itself is a boundary (exact logic; surrounding code unchanged, Escape branch untouched):

  ```ts
  const nodes = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE));
  const active = document.activeElement;
  if (nodes.length === 0) {
    if (active === panel) event.preventDefault();
    return;
  }
  const first = nodes[0];
  const last = nodes[nodes.length - 1];
  if (event.shiftKey) {
    if (active === first || active === panel || !panel.contains(active)) {
      event.preventDefault();
      last?.focus();
    }
  } else if (active === last || active === panel || !panel.contains(active)) {
    event.preventDefault();
    first?.focus();
  }
  ```

  The explicit `active === panel` is required because `panel.contains(panel)` is true.

- [ ] **Step 6: Run unit green**

  Run: `cd web && pnpm vitest run ui/modalKeys.test.tsx ui/dialog.test.tsx`
  Expected: PASS — new pins plus all existing pins (outside recovery, disabled exclusion, `enabled=false` stand-down, Dialog landing/return).

- [ ] **Step 7: Run the browser leg green**

  Run: `heavy-slot run "1423-e2e-green" -- just test-e2e-file <leg-path>`
  Expected: PASS (exit 0, output read).

- [ ] **Step 8: Review, then gates**

  Independent reviewer (named model, read-only) reviews the whole diff against the design: inertness notes from Step 1b, no `dialog.tsx` change, Escape untouched, leg drives a real surface. Fix findings and re-review. Then:
  - `heavy-slot run "1423-check" -- just check`
  - `heavy-slot run "1423-verify" -- just verify` (covers the `scripts/affected.py` set for this change; record exactly which suites ran — SHARED surface owes all E2E suites)
  Expected: all green, output read. Red is not skippable and never re-rolled.

- [ ] **Step 9: Commit and push**

  ```bash
  git add web/ui/modalKeys.tsx web/ui/modalKeys.test.tsx <leg-path> docs/superpowers/specs/2026-12-15-dialog-panel-focus-trap-design.md docs/superpowers/plans/2026-12-15-dialog-panel-focus-trap-plan.md
  git commit --trailer "Assisted-by: OpenCode (<implementer model>)" -m "fix(web): keep focus inside a dialog when its panel holds focus" -m "User-visible: Keyboard users tabbing from a dialog panel no longer land behind the dialog for one keypress." -m "Closes #1423"
  git push -u narrare fix/1423-dialog-shift-tab-wrap
  ```

  Then remove the claim marker (`gh issue edit 1423 --remove-label "status: in-progress"` is superseded by `Closes #1423` on merge; leave removal to the close-out step).