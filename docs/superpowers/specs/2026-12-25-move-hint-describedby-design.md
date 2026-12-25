# Give the tree grips their move hint as an accessible description

The manuscript explorer's drag grips carry a positional accessible name
(`Szene 1 in Kapitel 1 verschieben`, `Kapitel 1 verschieben`) and keep the
catalog hint `writing.workspace.tree.moveHint` only in a `title` attribute.
A `title` tooltip is not a reliable accessible description, so screen readers
may not announce how to move the row. The keyboard move already exists
(ArrowUp/ArrowDown on a focused grip), but its browser E2E proof and the
hint's link to the grip are missing.

## Approaches

Keep `title` alone: rejected, because a tooltip is not a dependable accessible
description. Add `aria-describedby` and keep `title`: rejected, because the
hint could be announced twice. Replace `title` with a linked HTML-hidden
description target referenced by `aria-describedby`, outside the reading
order and accessibility tree, so the hint is exposed exactly once as the
accessible description; leave the accessible name untouched: chosen.

## Contract

- **Name:** each grip keeps its unambiguous positional `aria-label` from
  `writing.workspace.tree.moveScene` or `writing.workspace.tree.moveChapter`.
  The hint is never folded into the name.
- **Description:** each grip's `aria-describedby` points at an HTML-hidden
  description target (`hidden` attribute) carrying the locale's
  `writing.workspace.tree.moveHint`, outside the reading order and accessibility
  tree. AccName includes hidden nodes referenced by `aria-describedby`, so the
  hint is exposed exactly once as the accessible description; the `title`
  attribute is removed, with no duplicate announcement and no layout change.
- **Keyboard move:** ArrowUp/ArrowDown on a focused grip keeps its existing
  one-step move within the chapter or chapter rail; endpoints and a busy
  reorder stay no-ops. The page's internal reorder callback reports whether
  it applied the optimistic arrangement; the explorer keeps a focus watch
  for the moved grip and the expected arrangement until the rendered DOM
  takes that order (a same-order notice render does not consume it),
  restores focus before disarming whenever a matched watch sees any
  arrangement other than expected (the exact rejected revert or a 409/refetch
  truth with another row) and the DOM dropped focus to the body, never steals
  focus from another element, disarms when the page did not apply the order,
  and disarms a cleanly settled write (expected order rendered, reorder idle,
  notice clear) so no later return to the old order can steal focus. After the
  optimistic reorder, focus stays on the moved row's grip, the grip's name
  reflects its new position and the description stays the localized hint.
- **Locales:** no new catalog keys. The existing `moveHint` text is used from
  the de, en and fr catalogs, and the accessible description is proved
  separately in each language.
- **E2E:** extend `app/capabilities/writing/e2e/test_workspace_e2e.py` with
  keyboard moves at scene and chapter level: focus, ArrowDown and ArrowUp at
  scene level (ArrowDown at chapter level), the persisted order, focus and
  accessible name/description after the move, the three locales, reload
  persistence and the axe WCAG A/AA floor. Update the explorer unit test for
  the description link, the absent `title`, the localized strings and the
  focus-watch state machine (same-order render, reorder, exact revert,
  conflict/refetch arrangement, clean-settle disarm, unapplied reorder,
  unrelated renders and no focus theft).
- No API, schema, route, new visible surface, dependency or kernel/prompt
  change.