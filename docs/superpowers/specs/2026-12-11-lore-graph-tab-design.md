# Lore & Graph Tab in the Writing Workspace — Design

Spec for issue #870 (ledger row 5, `docs/design/stitch/gaps/2026-11-16-w4.md:98`).
Lane A: new reachable surface in the writing workspace.

## Intent and why

The five W4 variant drafts drew a mini lore graph and context chips in the
workspace inspector; the harmonized round authority omitted both from both
faces (`workspace-scene-centric.html` and `-dark.html`), because the round owns
final geometry (W4 design §6, `2026-11-16-frontend-rebuild-w4-design.md:221-223`)
and §8 named only interim "neutral geometry" (`:353`). W5 then shipped the lore
graph as the knowledge capability's own page (index #907, closed 2026-12-09) and
recorded that rows 5/6 stay out until a corrected draft draws the slot
(`docs/design/stitch/gaps/2026-11-19-knowledge.md:106-113`). This change runs
that corrected draft and implements the slot it draws.

## Goals

- A corrected Stitch draft (both faces) draws the slot in the W4 authority.
- The workspace inspector gains a "Lore & Graph" tab: compact entity
  neighbourhood glance for the selected entity, deep link to the existing
  graph page, and an honest context-sources section.
- The knowledge tab and all existing inspector content stay unchanged in
  behaviour and geometry.

## Non-goals

- No second interactive graph canvas or page; the W5 graph page stays the place
  for full graph work.
- No context-source data model or API in this change (none exists today —
  verified by search across `web/` and `app/`). Chips ship as honest empty
  geometry; the data feature is filed as its own enhancement (trigger: a scene
  can attach sources).
- No revival of the retired entity spotlight (production retired it; E2E
  asserts its absence, `app/capabilities/writing/e2e/test_workspace_e2e.py:150`).

## Constraints

- Stitch is the sole design authority; archived HTML is never hand-edited
  (`docs/design/stitch/README.md:50-53`). Owner checkpoint in Stitch before
  export (W4 design §7 recipe, `:331-335`).
- Dock open state is URL truth, per the existing registry pattern
  (`InspectorDock.tsx:69-77`); generated registry files are never hand-edited
  (`web/lib/generated/docks.ts:1`, generator `scripts/generate_capabilities.py`).
- Token classes only in UI code; EN+DE catalog strings for every new label.

## Approaches considered

- **A: two stacked cards in the existing inspector column.** Rejected: five
  cards already scroll; the variants' own answer was a dedicated tab.
- **B: "Lore & Graph" tab as in three variants, optimised (chosen).** Tab form
  kept; optimisations against production reality: shared scene-context line
  instead of a focused-entity header (no such state exists in production),
  no chip-count badge (no source data exists to count), fixed dock foot in
  both tabs, graph is glance + deep link rather than a second canvas.
- **C: chips only in workspace; graph stays solely on its page.** Rejected:
  closes #870 with only half its named geometry and drops the orientation
  glance four of five variants drew.

## Decided parts

- Draft: tab bar "Wissen | Lore & Graph", Lore tab active in the corrected
  frame; shared context line (scene code) above the tabs; inside the Lore tab,
  mini-graph card (selected entity centred, neighbours, "Graph öffnen") then
  context-sources section (disabled attach, neutral geometry, no invented
  example chips); dock foot unchanged.
- Production: second dock row for the host capability via a registry-contract
  extension in the generator (today: one dock per capability,
  `generate_capabilities.py:769-777`); face lives in `writing/web`, reads via
  the shell hooks `useEntitiesQuery` / `useNovelRelationsQuery`
  (`web/lib/query.ts:752/807`), selected entity via route search, deep link to
  `/novels/$novelId/knowledge/graph?entity=` (existing pattern,
  `knowledge/web/KnowledgeDock.tsx:862-868`).
- Ledger row 5 updated at draft landing (interim) and finalised at production
  landing; #870 closes from the production commit. The context-source data
  feature becomes exactly one `enhancement` issue with its trigger in the body.

## Left to the builder

- Exact i18n catalog paths and icon registration for the new dock row,
  verified against the du-tone test and icon registry at execution time.
- Generator test file location for the contract extension.
- Frame state details are settled at the owner checkpoint in Stitch.