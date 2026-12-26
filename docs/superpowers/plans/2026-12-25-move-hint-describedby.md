# Give the tree grips their move hint as an accessible description Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expose the existing reorder hint as each grip's linked accessible description and prove keyboard reordering with focus, description and locale coverage in the browser.

**Architecture:** Render an HTML-hidden (`hidden` attribute) `moveHint` description target outside the reading order and point each grip's `aria-describedby` at it, replacing `title`; keep the positional `aria-label` and keyboard bounds/busy guards. In `ExplorerColumn`, a keyboard move keeps a focus watch keyed to the moved grip and its expected arrangement, confirmed by the parent's boolean reorder acknowledgment; `WorkspacePage.commitReorder` returns `false` on early returns and `true` after applying the optimistic cache order.

**Tech Stack:** React, TypeScript, Vitest/jsdom, Playwright, axe-core.

**Spec:** [Move hint as an accessible description](../specs/2026-12-25-move-hint-describedby-design.md)

## Global Constraints

Keep the contextual positional `aria-label`; the hint never joins the name. Use the existing de/en/fr `writing.workspace.tree.moveHint` catalog texts; add no i18n keys, API, schema, route, dependency or visible surface. Keep the one-step keyboard bounds and busy no-op behavior. No duplicate announcement: no `title` attribute and no second live region.

## Review Focus

- Each scene and chapter grip has an accessible name equal to its positional label and an accessible description equal to `moveHint`; no `title` remains.
- Keyboard ArrowUp/ArrowDown persists the order, leaves focus on the moved grip, updates its positional name and keeps the description; ends and busy state write nothing.
- Focus restoration is deterministic: a same-order notice render does not consume the watch, the expected order render restores focus if the DOM move dropped it to the body, a rejected revert or conflict/refetch arrangement restores the same grip before disarming, a cleanly settled write disarms the watch, an unapplied reorder leaves no watch armed, and another focused element is never overridden.
- de, en and fr descriptions are proved separately from the shipped catalogs.
- The new E2E leg passes with axe and survives reload; no visible layout shift.

---

### Task 1: Expose the hint and prove keyboard move

**Files:** Under `app/capabilities/writing/`, modify `web/explorerRows.tsx`,
`web/ExplorerColumn.tsx`, `web/WorkspacePage.tsx`, `web/ExplorerColumn.test.tsx`,
`e2e/test_workspace_e2e.py`, `e2e/test_crud_e2e.py` and `e2e/helpers.py`
(locale setter and shared stored-order `scene_ids`/`chapter_ids` helpers).

**Interfaces:** Keep `DragGrip`, `ChapterCard` and `DragContract` props and the
move callback signatures. The grip gains a linked hidden description element.
`ExplorerColumn`'s internal `onReorderChapters`/`onReorderScenes` props return
a boolean acknowledgment (whether the parent applied the optimistic order), and
`WorkspacePage.commitReorder` returns `false` on early returns and `true` after
writing the optimistic cache order. Focus restoration lives in
`ExplorerColumn.tsx`.

- [ ] In `ExplorerColumn.test.tsx`, pin the grip's accessible name, the
  `aria-describedby` link to the hidden `moveHint` element, and the absence of
  `title`; render with `applyLocale("en")` and `"fr"` to verify each catalog string.
  Add rerender-based unit tests for the focus-watch state machine in
  `ExplorerColumn`: (a) a same-order notice render does not consume the watch
  and a later reordered render restores focus to the moved grip, (b) a rejected
  revert restores the same grip, (c) a conflict/refetch arrangement differing
  from both the optimistic and reverted order restores the same grip before
  disarming, (d) an unapplied reorder leaves no stale watch that steals focus
  on a later render, (e) a cleanly settled write disarms the watch so a later
  old-order render cannot refocus, (f) unrelated renders do nothing and focus
  on another element is never stolen. Run
  `pnpm --dir web exec vitest run app/capabilities/writing/web/ExplorerColumn.test.tsx`
  and record the red result before editing production code.
- [ ] Add the browser leg in `test_workspace_e2e.py`: seed two chapters and two
  scenes, focus a scene grip, assert accessible name and description
  (`to_have_accessible_name`, `to_have_accessible_description`), press
  ArrowDown inside the scene-order PUT response, assert the stored order and
  that focus stays on the same scene's grip with its new positional name and
  the same description; press ArrowUp on the still-focused grip inside a
  second scene-order PUT 204 and assert focus/name/description and the restored
  order; cover the chapter grip with ArrowDown; reload and verify persistence;
  run `assert_accessible(page)`. Prove the description in de, en and fr
  separately (stored locale/reload, expected text from `t(..., locale=...)`).
  Record the red run before production edits.
- [ ] In `explorerRows.tsx`, render the HTML-hidden hint text outside the
  reading order with a unique id per grip, set `aria-describedby`, remove
  `title`, and keep the name,
  keyboard bounds and busy guard unchanged. In `ExplorerColumn.tsx`, arm a
  focus watch with the moved grip and expected arrangement only when the
  parent callback reports it applied the order; recompute the rendered order
  from the DOM, leave the watch armed through same-order renders and in-flight
  or noticed writes (for a rejected revert), restore focus before disarming on
  any matched arrangement differing from expected (exact revert or
  conflict/refetch truth), restore only when focus dropped to the body, and
  disarm when the write settles cleanly (expected order, reorder idle, notice
  clear), on unapplied order, on a superseding action, or when the component
  unmounts. In `WorkspacePage.tsx`, return `false` from `commitReorder`'s early
  returns and `true` after applying the optimistic cache update. Move the
  duplicated stored-order helpers into `e2e/helpers.py` as public
  `scene_ids`/`chapter_ids` and import them from both writing E2E modules.
- [ ] Require green: the ExplorerColumn vitest file, the new
  `just test-e2e-local <new-node>…` proofs (or `just test-e2e-file` for the inner
  loop), `heavy-slot run "move hint describedby" -- just check`, and
  `just test-docs`. Record exact commands and results.
- [ ] Independent review (fresh session, not the implementer) of the whole
  diff before any commit. Fix findings in one round, re-review only the fix diff.
- [ ] Commit after the review is green: `fix(writing): expose the reorder hint
  as the grips' accessible description` with a real `User-visible:` line and the
  `Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)` trailer.