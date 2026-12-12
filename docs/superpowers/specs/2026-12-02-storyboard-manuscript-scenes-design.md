# Storyboard and causality: link planned scenes to written scenes (design)

> **Status:** Approved by the owner. The build session moves this
> into `docs/superpowers/specs/` and the plan into `docs/superpowers/plans/` per
> AGENTS.md — move, never copy).
> **Type:** Capability change (Lane A) under `area: planning`.
> **Issue:** #1017 — *Storyboard and causality ignore manuscript scenes*
> (bug, `severity: minor`), found in the click-only UI audit on 2026-11-27.
> **Design authority:** `docs/_shared/CONSTRAINTS.md` (five rules, capability
> shape) and the v2 architecture spec
> (`docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`). The W4
> rebuild spec (`2026-11-16-frontend-rebuild-w4-design.md`) deferred this link and
> this design executes that deferral.

---

## 1. Intent and why

A writer can write manuscript scenes in the editor while Storyboard reports
"0 Szenen gesamt" and Causality reports "Noch keine Szenen verfasst". Planning
reads only `scene_plans` rows; no production path copies or derives prose scenes
into that substrate. The planning copy and the user guide currently promise the
opposite ("a faithful mirror of your manuscript", "all three read the same
scenes"). The empty state is therefore indistinguishable from missing data.

The fix makes the planning views read the manuscript as their primary scene list
and attaches the existing planning note to the written scene when one exists. It
keeps planning data where it belongs (conflict, resolution, beats, status stay
planning concepts) and makes the boundary visible instead of implied.

This is the model the W4 rebuild chose and deferred:

> "Planning `ScenePlan` untouched in W4. The planning wave adds a nullable
> `scene_id` FK → writing `Scene` and reconciles ordering (model A's deferred
> link). No dual-write, no sync logic in W4."
> — `2026-11-16-frontend-rebuild-w4-design.md:164-168`

## 2. Goals, non-goals, anti-goals

**Goals**

- G1 — Storyboard and Causality list every written manuscript scene, in
  manuscript order, with its planning note when one exists.
- G2 — A written scene without a plan is visible and actionable ("Plan anlegen"),
  never silently absent and never counted as a causality gap.
- G3 — A plan without a written scene stays visible ("geplant, noch nicht
  geschrieben").
- G4 — The plan-to-scene link is optional, one-to-one, user-scoped, and survives a
  scene deletion as an unlinked plan.
- G5 — Existing plans are auto-linked only on an exact, unambiguous
  (chapter, position, title) one-to-one match, and that automatic link is visibly
  marked until the writer saves the plan.
- G6 — Counts, empty states and copy tell the truth: scenes and order come from
  the manuscript; conflict, resolution, beats and status come from the plan.
- G7 — The existing E2E legs for storyboard, causality and drill-in prove the new
  behavior with scenes written through the writing API, not only seeded plans.

**Non-goals**

- No dual-write or sync: writing never creates or updates plan rows; planning
  never creates or updates prose scenes.
- No plan materialization on read or on view open (no request-path side effect).
- No prose analysis: conflict/resolution/status are not inferred from scene text.
- No change to the writing capability's models, API or editor behavior.
- No merge of the two models: planning-before-writing stays possible.
- No new dock, no timeline surface change beyond the counters that already read
  the same aggregate.
- No changes to the Stitch design authority; this is behavior and copy.

**Anti-goals**

- A view that silently mixes scenes and plans with an unreliable match (position
  or title only) and calls it a mirror.
- Backfilling every existing plan by best guess and leaving the result unmarked.
- Turning "not planned" into a causality gap, which would blame the writer for a
  planning state.
- A migration that loses or duplicates planning notes.
- Deferred review findings, any severity.

## 3. Constraints

- The nine standing rules (`docs/_shared/CONSTRAINTS.md`, as of 2026-12-03);
  the ones this change leans on: capability isolation
  (planning may reference kernel tables, never import writing code), green
  user-reachable E2E, no request-path side effects, `user_id` behind a scoped
  repository, all user-visible strings in `de`/`en`/`fr` with key parity.
- Capability shape: `router.py` delegates, `service.py` holds logic,
  `repository.py` owns tables, `schemas.py` defines shapes; generated views and
  catalogs are never hand-edited.
- Lane A: schema change, design doc, plan, implementer + reviewer per task, one
  whole-branch review, a new E2E leg.
- Conventional commits with a real `User-visible:` line (`feat(planning)`); the
  issue closes from the commit (`Closes #1017`).
- The issue carries `status: in-progress` while the work runs.

## 4. Approaches considered (owner chose V2)

| Approach | What it means | Why not / why |
|---|---|---|
| V1 — display only | Planning reads prose scenes and matches plans by position/title, no schema change | Fragile: rename or reorder breaks the match, two truths. Rejected. |
| **V2 — optional link** | Nullable `scene_id` on `scene_plans`; views list written scenes and attach plans by link; plans may exist unwritten | **Chosen.** The W4-deferred model A link. Stable, one-to-one, honest. |
| V3 — automatic mirror | Every written scene materializes a plan row | Dual-write, delete/rename questions, empty plan fields anyway. W4 explicitly rejected it. Not built. |
| V4 — one model | Planning fields move onto `scenes`; `scene_plans` disappears | Loses planning-before-writing and the planning workspace; large migration. Rejected. |
| B — keep separate | Label views "planned scenes", fix copy, add a bridge | Honest but smaller: does not make the views reflect the manuscript. The owner chose to fulfill the promise instead. |

## 5. The change

### 5.1 Data model

`scene_plans` grows two columns:

- `scene_id` — nullable UUID, FK to kernel `scenes.id`, `ON DELETE SET NULL`.
  Null means "planned, not written" (or not yet linked).
- `link_source` — `'user'` or `'backfill'`, default `'user'`. A `'backfill'` row
  was linked by the migration and carries the visible notice (G5).

A partial unique index on `scene_id` (where not null) enforces at most one plan
per written scene. The service additionally refuses a link whose scene belongs to
another chapter, novel or user, with a typed refusal rather than a database error.

A scene deletion leaves the plan in place with `scene_id = NULL`; it becomes a
planned-only entry. No planning data is lost.

### 5.2 Migration and backfill

One Alembic revision under `app/kernel/db/migrations/versions/`:

1. add `scene_id` and `link_source`, the partial unique index and the FK;
2. backfill only exact matches: same `chapter_id`, same `position`, same `title`,
   and exactly one plan and one scene for that triple; mark those rows
   `link_source = 'backfill'`. The title must be non-blank after trimming;
   untitled plans and scenes are never linked on position alone;
3. leave every ambiguous or non-matching plan unlinked.

The backfill is deterministic and idempotent. It never pairs one scene with two
plans; if a triple is ambiguous, nothing is linked.

### 5.3 Backend (planning capability)

- `ScenePlanRepository` gains a read-only query for written scenes of a chapter
  or a set of chapters (id, title, position, word count), reading the kernel
  `scenes` table the way `word_counts` already does. Planning still never writes
  prose scenes.
- `get_aggregate` returns one ordered entry list per chapter: written scenes by
  manuscript position, each with its linked plan or `null`; then unlinked plans by
  plan position (planned-only). The aggregate also reports counts (written,
  planned, unplanned, planned-only) so the web does not derive them.
- `save_aggregate` accepts `scene_id` on an upsert and validates the chapter,
  novel and user boundary. Linking an existing plan to an existing scene uses the
  same save path; a scene already linked to another plan is refused. It sets
  `link_source = 'user'` for entries the writer changes, so a reviewed backfill
  link loses its notice. Unlinking is a normal save with `scene_id = null`.
- Storyboard's chapter read derives from the same entry list: written scene
  count, planned count, and a chapter state that distinguishes "written, nothing
  planned" from "planned, nothing written" and "empty".
- Causality's chain is built over the same entries. Unplanned written scenes are
  shown as unplanned and excluded from gap counting; planned-only entries are
  shown as planned-not-written. No prose is analyzed.
- Timeline's status counters add an "ohne Plan" bucket for written scenes without
  a plan and use written scenes as the total; an unplanned scene is never shown as
  planned. No new timeline surface.

**Refusals** (422/409, typed): scene not found or not owned; scene in another
chapter; second plan for the same scene; stale aggregate version (existing CAS).

### 5.4 Web (planning capability)

- The shared `useNovelScenes` hook returns the ordered entries and counts;
  Storyboard, Causality, Timeline and the drill-in consume the same shape.
- Storyboard: the chapter card counts written scenes and shows "x von y geplant";
  unplanned written scenes render as scene cards with "Noch nicht geplant" and a
  "Plan anlegen" action that opens the drill-in with the scene title prefilled.
  Planned-only entries render after the written scenes, marked "geplant, noch
  nicht geschrieben".
- Causality: the per-chapter track lists written scenes in order; an unplanned
  scene shows "nicht geplant" and no gap badge; planned-only entries show their
  conflict/resolution with the planned-only marker.
- Drill-in: works for a written scene without a plan (draft created from the
  scene) and for a plan; shows an "automatisch zugeordnet" badge for backfilled
  links with a one-line explanation, a "Zuordnung bestätigen" action and a
  "Verknüpfung lösen" action. Confirming sets `link_source = 'user'`; an ordinary
  content save does not clear the badge.
- Title: a linked entry displays the written scene's title. The plan's own title
  is used only for planned-only entries; creating a plan from a scene seeds it
  with the scene title.
- Linking: an unplanned written scene offers "Mit Plan verknüpfen" (choose one of
  the chapter's unlinked plans); a planned-only entry offers "Mit Szene
  verknüpfen" (choose one of the chapter's unlinked written scenes). Both are the
  same picker inside the drill-in; confirming saves the link through the normal
  aggregate path. Nothing links automatically after the one-time backfill.
- Notice: while at least one backfilled link with a live scene exists, Storyboard
  and Causality show a short notice naming the count and the reason ("nach
  Kapitel, Position und Titel eindeutig zugeordnet"). The count is per novel;
  entries carry the badge per plan. A backfilled row whose scene was deleted has
  no badge and is not counted. No dismiss state is stored.
- Empty state: only when a chapter has neither written scenes nor plans; copy
  names both sources.

### 5.5 Copy and documentation

- `app/capabilities/planning/web/i18n/{de,en,fr}.json`: replace the mirror claims
  and the count/empty-state strings with the precise two-source statement; add the
  new labels (unplanned, planned-only, notice, badge, confirm, unlink, the link
  picker and its empty state). All three catalogs, sorted, same keys; plural
  categories as the contract requires.
- `docs/user/guide.md` (planning section): same correction, including the note
  that conflict/resolution are planning fields.
- `docs/features/INDEX.md` planning row: behavior note, still `live`.
- Generated catalogs are not hand-edited.

### 5.6 Tests and gates

- Backend (`app/capabilities/planning/tests/`): aggregate with scenes only, plans
  only and mixed; ordering; link on create; chapter/user refusal; duplicate link;
  scene deletion leaves an unlinked plan; backfill exact-match and ambiguity cases;
  counts and chapter states.
- Frontend (Vitest): Storyboard counts and unplanned cards; Causality unplanned
  marker and no gap; planned-only rendering; drill-in create-from-scene, the
  link picker in both directions, badge, confirm and unlink; copy/catalog parity.
- E2E (`app/capabilities/planning/e2e/`): a new leg (new file) seeds real prose
  scenes through the writing API (new helper in `helpers.py`), then proves
  Storyboard lists them, Causality marks them unplanned without gaps,
  "Plan anlegen" persists a linked plan across reload, and the planned-then-
  written flow links an existing plan to a later-written scene. The existing
  storyboard, causality and drill-in legs stay green and are adjusted where
  counts or copy changed; axe checks stay.
- Gates: `just check`; `just verify` for the planning scope (and writing if a
  helper changes there); the planning E2E suite. A gate counts only when its
  output was read.

## 6. Decisions taken (owner)

1. **Scene deleted** → the plan stays, unlinked, as planned-only. (Keep planning
   data.)
2. **Existing plans** → auto-link only on an exact, unambiguous (chapter,
   position, title) one-to-one match, and mark every such link visibly until the
   writer saves the plan.
3. **Unplanned written scene in Causality** → shown as "not planned", never
   counted as a gap.
4. **Ordering** → written scenes in manuscript order first, then planned-only
   entries by plan position. (Builder call, recorded here.)
5. **No auto-create** → a plan exists only after an explicit save. (Builder call,
   recorded here.)
6. **Read path** → planning reads the kernel `scenes` table read-only, as it
   already does for word counts. (Builder call, recorded here.)
7. **Counts** → "Szenen gesamt" means written scenes; the planned count is
   separate; planned-only entries have their own marker. (Builder call, recorded
   here.)
8. **Backfill titles** → non-blank trimmed titles only; untitled rows never link
   on position alone. (Builder call.)
9. **Timeline** → an "ohne Plan" counter; the total is written scenes; unplanned
   is never shown as planned. (Builder call.)
10. **Badge** → clears only on an explicit "Zuordnung bestätigen" or an unlink,
    not on an ordinary content save. (Builder call.)
11. **Entry title** → the written scene's title wins; the plan title remains for
    planned-only entries. (Builder call.)
12. **Notice scope** → per-novel count, per-plan badge, only while the linked
    scene exists. (Builder call.)
13. **E2E** → a new leg file is required; the existing legs stay green.
    (Builder call.)
14. **Link path** → a manual "Verknüpfen" picker in the drill-in, in both
    directions, for the planned-then-written case; no automatic linking beyond
    the one-time backfill. (Owner, 2026-12-02.)

## 7. Left to the builder

- Exact JSON shape of the aggregate and entries (one `entries` list vs parallel
  lists), as long as ordering and counts come from the server.
- Migration mechanics (batch backfill in SQL or Python) and the precise index /
  check-constraint spelling.
- New chapter-state and notice vocabulary, subject to catalog parity and the
  existing status semantics.
- Component structure and the drill-in draft plumbing for a scene without a plan.
- E2E helper placement and fixture shape.
- Whether the change ships as one PR or a small sequence of seams; the E2E leg
  lands with the surface.

## 8. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Backfill guesses wrong and mislabels a plan | Exact triple, one-to-one only; ambiguous rows stay unlinked; visible badge and unlink action. |
| Aggregate becomes N+1 across chapters | One scene query for the chapter set plus the existing grouped plan query. |
| Copy still overpromises | Rewrite all three catalogs and the guide in the same change; catalog-parity tests. |
| Causality treats unplanned scenes as gaps | Explicit unplanned state; gap count computed only over planned entries; tests. |
| Reorder/rename breaks linkage | Link is by id, never by title/position at runtime; only the one-time backfill uses the triple. |
| E2E seeds only plans (today) | New writing-scene helper in the planning E2E helpers; both sources seeded. |
| Plan/Scene chapter drift | Service validates chapter, novel and user on every save. |

## 9. Closure

- #1017 closes from the implementing commit (`Closes #1017`), with a
  `User-visible:` line describing the new scene list and the plan action.
- The issue's "what closes it" is satisfied by the integration branch: the views
  list manuscript scenes, and the plan boundary is labeled where it matters.
