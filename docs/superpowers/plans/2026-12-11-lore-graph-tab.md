# Lore & Graph Tab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Draw the lore graph / context chips slot into the W4 workspace authority via a corrected Stitch draft, then ship a "Lore & Graph" inspector tab (entity neighbourhood glance + deep link + honest context-source geometry) in production.

**Architecture:** Two seams. Task 1 is a Stitch round (both faces, owner checkpoint gate) landing as archive files plus a ledger interim update. Task 2 extends the generated dock-registry contract so the host capability can export its own dock, and implements the Lore face in `app/capabilities/writing/web` over the existing shell query hooks — no new API, no new page.

**Tech Stack:** Stitch (MCP generate/edit + owner export) · React + TanStack Router · Python capability generator (`scripts/generate_capabilities.py`) · Vitest · pytest + Playwright E2E

**Spec:** `docs/superpowers/specs/2026-12-11-lore-graph-tab-design.md` (issue #870, ledger row 5)

## Global Constraints

- Stitch is the sole design authority; never hand-edit archived HTML (`docs/design/stitch/README.md:50-53`). Owner checkpoint in Stitch before any export (W4 design §7, `docs/superpowers/specs/2026-11-16-frontend-rebuild-w4-design.md:331-335`).
- Generated files are never hand-edited; regenerate with `just generate` and keep `just check-generated` green (`web/lib/generated/docks.ts:1`, `justfile:291-311`).
- The URL is the whole dock open state; the back button closes the tab (`app/capabilities/writing/web/InspectorDock.tsx:69-77`).
- Token utility classes only; no hard-coded colours (`InspectorDock.tsx:86-243`).
- No new API or schema for context sources — none exists; chips render the honest empty/disabled geometry (precedent: Stil trigger, `PromptBar.tsx:111-122`).
- Every new user-visible string lands in both EN and DE catalogs (du-tone parity test, `InspectorDock.test.tsx:440`).
- Nothing is committed before its task review is green; conventional commits; `feat` carries a one-line `User-visible:`; agent commits end with trailer `Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)`.

## Review Focus

1. Deep link or tab click opens the Lore tab via URL (`?entity=` preserved); back button closes it — `InspectorDock.test.tsx` registry-composition patterns (`:383-439`).
2. Novel with zero entities/relations → honest empty state, no crash, "Graph öffnen" still navigates.
3. Selected entity with no relations → centre node alone, no invented neighbours.
4. Default inspector unchanged: findings badge (`InspectorDock.test.tsx:225`), atmosphere + cover cards render in both tab states, entity spotlight stays absent.
5. Stale generated registry or draft/production drift → `check-generated` and the Task 1 audit checklist catch it; production never renders fictional example chips.

---

### Task 1: Corrected Stitch Draft and Ledger Interim

**Files:**
- Stitch project `15314899202287259920` (`docs/design/stitch/README.md:187-194`): edit screen if API-visible, else `generate_screen_from_text` (`README.md:241-247`); light frame is authoritative, dark rides the token ladder (`README.md:22-28`) — corrections and dark face only as new generation.
- Replace at the same file names: `docs/design/stitch/screens/writing/workspace-scene-centric.html`, `.webp`, `workspace-scene-centric-dark.html`, `-dark.webp`
- Modify if dimensions change: `docs/design/stitch/README.md:118-119`
- Modify: `docs/design/stitch/gaps/2026-11-16-w4.md:98` (row 5 interim status)

**Interfaces:**
- Consumes: approved optimized-B geometry from the design spec (tab bar "Wissen | Lore & Graph", shared scene-context line, Lore tab active, mini-graph card, context-sources section with disabled attach and neutral geometry, fixed dock foot).
- Produces: approved draft geometry + copy that Task 2 implements verbatim in layout terms.

- [ ] **Step 1: Generate/edit the corrected draft in Stitch, both faces.** Keep file names stable; do not rename screens (recorded names/ids come from the generation/edit response only).
- [ ] **Step 2 (HARD GATE): Owner checkpoint in Stitch.** Stop here and report DONE_WITH_CONCERNS with the screen identification and what to approve — no export before the owner approves the frame state and chip geometry.
- [ ] **Step 3:** After checkpoint approval: owner exports; unpack into the archive replacing the four files at the same names.
- [ ] **Step 4:** Audit both faces against the design-spec checklist and variant sections 2/3 (audit method: ledger `:396-400`); list intentional removals (entity spotlight card does not return). Run `just check`; read the output.
- [ ] **Step 5:** Update ledger row 5 to the drafted interim; #870 stays open. Include `docs/superpowers/specs/2026-12-11-lore-graph-tab-design.md` and this plan file in the commit. Commit: `chore(docs): draw lore graph and context chip slots in the workspace draft` with trailer; body references #870 without closing it.

---

### Task 2: Registry Extension, Lore & Graph Face, E2E

**Files:**
- Modify: `scripts/generate_capabilities.py` (`scan_docks:824-877`, `_dock_path:764-778` if needed)
- Modify: `app/capabilities/writing/web/routes.tsx` (export `dockRoutes`, path `lore`, search `{ entity?: string }` mirroring `knowledge/web/routes.tsx:78-85`)
- Create: `app/capabilities/writing/web/LoreGraphDock.tsx`
- Modify: `app/capabilities/writing/web/InspectorDock.tsx` (`{ novel, entry }: { novel: Novel; entry: SceneEntry | undefined }`); `app/capabilities/writing/web/WorkspacePage.tsx` (pass `activeEntry`)
- Modify: EN + DE i18n catalogs (keys `writing.dockTitle`, `writing.loreDock.*`); icon registration if the `writing` glyph is missing
- Regenerate: `web/lib/generated/docks.ts` (via `just generate`, never by hand)
- Test: `app/capabilities/writing/web/InspectorDock.test.tsx`, create `app/capabilities/writing/web/LoreGraphDock.test.tsx`, generator tests (locate the file covering `generate_capabilities.py`)
- Test E2E: `app/capabilities/writing/e2e/test_workspace_e2e.py`
- Modify: `docs/design/stitch/gaps/2026-11-16-w4.md:98` (row 5 final)

**Interfaces:**
- Consumes: Task 1 approved draft; `useEntitiesQuery(novelId): UseQueryResult<Entity[]>` and `useNovelRelationsQuery(novelId): UseQueryResult<Relation[]>` (`web/lib/query.ts:752/807`); `sceneCodeNumbers(entry: SceneEntry)` (`workspace.ts:102-104`); graph route `/novels/$novelId/knowledge/graph` with `search: { entity }`.
- Produces: second dock row `{ id: "writing", path: "/novels/$novelId/lore", titleKey: "writing.dockTitle" }` in the generated registry; Lore face centres the `?entity=` selection, lists neighbours from the filtered relations, entity chips in the face change the search param, "Graph öffnen" deep-links to the graph page.

- [ ] **Step 1: Write failing tests first** (tab navigation + URL truth in the `InspectorDock.test.tsx` harness `:127-146`; face tests: centre + neighbours only, relationless entity, empty novel, disabled attach, context line with and without entry). Run `pnpm --dir web test app/capabilities/writing/web/LoreGraphDock.test.tsx` — expected FAIL (no tab/face yet).
- [ ] **Step 2: Extend the registry contract** so the host capability may also export `dockRoutes` with exactly one path literal; add/extend the generator test; run `just generate`; expected: new row in `docks.ts`, `just check-generated` green.
- [ ] **Step 3: Implement the face and header context line minimally** to pass Step 1 (no invented chips, no count badge, no focused-entity state).
- [ ] **Step 4:** Re-run the Step 1 vitest files — expected PASS, pristine output. Run `just check`; read the output.
- [ ] **Step 5: E2E leg in the same task:** extend `test_workspace_e2e.py` (open Lore & Graph tab, face visible, attach disabled, graph page reachable, atmosphere/cover still rendered). Run `just test-e2e-file app/capabilities/writing/e2e/test_workspace_e2e.py` — expected PASS (240 s timeout budget, `justfile:198-207`).
- [ ] **Step 6:** File exactly one `enhancement` issue for real scene-attached context sources via `secure-issue-work` (English, trigger + location in body, `area: knowledge`, no `severity:`), finalise ledger row 5 referencing it, commit `feat(writing): add Lore & Graph inspector tab` with one-line `User-visible:`, `Closes #870`, trailer.