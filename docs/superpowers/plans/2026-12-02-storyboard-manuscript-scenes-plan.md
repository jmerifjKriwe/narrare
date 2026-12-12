# Storyboard and Causality: written manuscript scenes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Storyboard and the Causality strip list written manuscript scenes, attach the existing scene plan when one is linked, and keep planning fields a separate, visible layer.

**Architecture:** A nullable `scene_plans.scene_id` links a plan to a kernel `scenes` row; planning reads written scenes read-only (the same way it already reads word counts) and returns both sources in one aggregate. The web orders written scenes by manuscript position, appends planned-only entries, and lets the writer create, link, confirm or unlink a plan from the drill-in. No prose scene is ever written by planning and no plan is ever created by a read.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy async, PostgreSQL, Alembic, React, TanStack Query/Router, Tailwind, Vitest, Playwright + axe.

**Spec:** `docs/superpowers/specs/2026-12-02-storyboard-manuscript-scenes-design.md`.

## Global Constraints

- The nine standing rules (`docs/_shared/CONSTRAINTS.md`, as of 2026-12-03); the ones this change leans on: capability isolation (planning may read kernel `scenes`, never import writing code), green user-reachable E2E, no request-path writes, `user_id` behind a scoped repository, `de`/`en`/`fr` catalogs sorted with identical keys.
- Lane A: design doc, this plan, implementer + reviewer per task, one whole-branch review, a new E2E leg. Nothing is committed before the task's review is green.
- Migration head at the start: `eaf568b9ffc7` (verified the sole head on `b1e599e26`, the merged main); exactly one head must remain.
- After any schema change: `just generate` and commit the generated files; `just check-generated` must pass.
- Never hand-edit `web/lib/generated/`; edit the source JSON and regenerate.
- Conventional commits; `feat(planning)` needs a real `User-visible:` line; every agent commit ends with `Assisted-by: OpenCode (<implementing model>)`.
- `--no-verify` and force push are forbidden.
- Issue #1017 carries `status: in-progress` while the work runs; the final commit closes it with `Closes #1017`.
- The branch is `fix/1017-manuscript-scenes`.

## Review Focus

These are the failure modes the spec implies but no single happy-path test names. Each gets its test in the owning task.

1. A chapter with written scenes and no plans must list them; it must never read "0 scenes" or "no scenes written". — Task 2.
2. A plan whose written scene was deleted must not claim a live automatic link. — Task 2 (counts) and Task 3 (badge condition).
3. A scene from another chapter or user, and a second plan for the same scene, must be refused with 422, not written. — Task 2.
4. The backfill must not link blank titles, ambiguous duplicates or mismatched positions. — Task 1.
5. An unplanned written scene must appear in the causality chain without counting as a gap. — Task 4.
6. Renaming or reordering a written scene must keep the link, because identity is the id, never the title. — Task 2.

---

### Task 1: Link columns, backfill, and the migration

**Files:**
- Modify: `app/capabilities/planning/models.py:26-57`
- Create: `app/capabilities/planning/backfill.py`
- Create: `app/kernel/db/migrations/versions/9f2c7a1b4e60_link_scene_plans_to_written_scenes.py`
- Test: `app/capabilities/planning/tests/test_scene_link_backfill.py`

**Interfaces:**
- Produces: `ScenePlan.scene_id: Mapped[UUID | None]` (FK `scenes.id`, `ON DELETE SET NULL`), `ScenePlan.link_source: Mapped[str]` (`"user"` | `"backfill"`, default `"user"`), partial unique index `uq_scene_plans_scene_id` on `scene_id WHERE scene_id IS NOT NULL`, and `BACKFILL_SCENE_LINKS` (a SQLAlchemy `TextClause`) in `app/capabilities/planning/backfill.py`.
- The later tasks rely on the column names and on `link_source` staying `backfill` until a confirm.

- [ ] **Step 1: Write the failing backfill tests**

In `app/capabilities/planning/tests/test_scene_link_backfill.py`, use the planning conftest's `empty_tables` and the session factory (`from app.kernel.db.session import Session`), plus the HTTP helpers from `test_scene_aggregate.py:_novel_and_chapter`, `_client`. Use `LOCAL_USER_ID` from `app.kernel.auth` and `OTHER_USER` defined in `test_scene_aggregate.py:32` (import it from there with `_novel_and_chapter` and `_client`; `seed_user` alone comes from `app.kernel.db.testsupport`). Seed plans with `ScenePlan(user_id=LOCAL_USER_ID, chapter_id=..., position=..., title=..., scene_id=None, link_source="user")`. Each test executes `BACKFILL_SCENE_LINKS`, commits, and refreshes the plans.

- `test_the_backfill_links_an_exact_triple` — plan and scene both `position=1`, `title="Der Ruf"`; after the SQL `scene_id == scene.id` and `link_source == "backfill"`.
- `test_a_blank_title_never_links` — both titles `""`; `scene_id is None`.
- `test_a_duplicate_plan_title_at_the_same_position_links_neither` — two plans at position 1 with `"Der Ruf"`, one scene; both `scene_id is None`.
- `test_a_position_mismatch_never_links` — plan position 2, scene position 1, same title; `scene_id is None`.
- `test_a_foreign_users_scene_never_links` — run `seed_user(OTHER_USER)` first, then insert the scene with `user_id=OTHER_USER` and the plan with `LOCAL_USER_ID`; no link.
- `test_trimmed_titles_match` — plan `" Der Ruf "`, scene `"Der Ruf"`; linked.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/capabilities/planning/tests/test_scene_link_backfill.py`
Expected: FAIL — `ImportError`/`AttributeError` for `scene_id`, `link_source`, `BACKFILL_SCENE_LINKS`.

- [ ] **Step 3: Add the model columns and the backfill constant**

In `models.py`, inside `ScenePlan`:

```python
scene_id: Mapped[UUID | None] = mapped_column(
    ForeignKey("scenes.id", ondelete="SET NULL")
)
link_source: Mapped[str] = mapped_column(String(16), default="user")
```

and a `__table_args__` with

```python
Index(
    "uq_scene_plans_scene_id",
    "scene_id",
    unique=True,
    postgresql_where=text("scene_id IS NOT NULL"),
)
```

(`Index` from `sqlalchemy`, `text` from `sqlalchemy`.)

Create `app/capabilities/planning/backfill.py` with the one-time SQL. It must join on chapter, position and user, compare `btrim(title)` with a non-blank title, and link only a one-to-one match:

```sql
UPDATE scene_plans AS plan
SET scene_id = match.scene_id, link_source = 'backfill'
FROM (
    SELECT candidate.plan_id, candidate.scene_id
    FROM (
        SELECT p.id AS plan_id, s.id AS scene_id,
               count(*) OVER (PARTITION BY p.id) AS plan_matches,
               count(*) OVER (PARTITION BY s.id) AS scene_matches
        FROM scene_plans AS p
        JOIN scenes AS s
          ON s.chapter_id = p.chapter_id
         AND s.position = p.position
         AND s.user_id = p.user_id
         AND btrim(s.title) = btrim(p.title)
         AND btrim(p.title) <> ''
        WHERE p.scene_id IS NULL
    ) AS candidate
    WHERE candidate.plan_matches = 1 AND candidate.scene_matches = 1
) AS match
WHERE plan.id = match.plan_id
```

- [ ] **Step 4: Write the migration**

Create `9f2c7a1b4e60_link_scene_plans_to_written_scenes.py` with `down_revision = "eaf568b9ffc7"` and `revision = "9f2c7a1b4e60"`. In `upgrade()`:

1. `op.add_column("scene_plans", sa.Column("scene_id", sa.Uuid(), nullable=True))`
2. `op.add_column("scene_plans", sa.Column("link_source", sa.String(length=16), nullable=False, server_default=sa.text("'user'")))`
3. `op.create_foreign_key(op.f("fk_scene_plans_scene_id_scenes"), "scene_plans", "scenes", ["scene_id"], ["id"], ondelete="SET NULL")`
4. `op.execute(BACKFILL_SCENE_LINKS)`
5. `op.alter_column("scene_plans", "link_source", server_default=None)`
6. `op.create_index("uq_scene_plans_scene_id", "scene_plans", ["scene_id"], unique=True, postgresql_where=sa.text("scene_id IS NOT NULL"))`

Import `BACKFILL_SCENE_LINKS` from `app.capabilities.planning.backfill`; the constant is frozen with this revision. `downgrade()` raises `RuntimeError("downgrade is not supported; restore the pre-migration dump ...")`, matching the recent revisions.

- [ ] **Step 5: Run the backfill tests and the migration gates**

Run: `just test-file app/capabilities/planning/tests/test_scene_link_backfill.py`
Expected: PASS (6 tests).

Run: `just test-file app/kernel/db/tests/test_migrations.py`
Expected: PASS — one head, empty database migrated equals the models.

- [ ] **Step 6: Commit after review**

```bash
git add app/capabilities/planning/models.py app/capabilities/planning/backfill.py \
  app/kernel/db/migrations/versions/9f2c7a1b4e60_link_scene_plans_to_written_scenes.py \
  app/capabilities/planning/tests/test_scene_link_backfill.py
git commit -m "refactor(planning): link scene plans to written scenes" \
  --trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)"
```

---

### Task 2: Aggregate read and link write path

**Files:**
- Modify: `app/capabilities/planning/schemas.py:15-92`
- Modify: `app/capabilities/planning/repository.py:47-174`
- Modify: `app/capabilities/planning/service.py:104-212,363-516`
- Modify: `app/capabilities/planning/tests/test_scene_aggregate.py`
- Modify: `app/capabilities/planning/tests/test_storyboard.py`
- Modify (fixtures only): `web/lib/query.test.ts:408-560`, `app/capabilities/planning/web/StoryboardPage.test.tsx:193-248`, `CausalityPage.test.tsx:79-148`, `TimelinePage.test.tsx:131-157`
- Generated: `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`, `web/lib/generated/*`

**Interfaces:**
- Produces:
  - `ManuscriptSceneRead(id: UUID, title: str, position: int, word_count: int)`
  - `SceneCountsRead(written: int, planned: int, unplanned: int, planned_only: int, backfill: int)`
  - `SceneRead` gains `scene_id: UUID | None` and `link_source: str`
  - `SceneAggregateRead` gains `manuscript_scenes: list[ManuscriptSceneRead]` and `counts: SceneCountsRead`
  - `SceneUpsert` gains `scene_id: UUID | None = None` and `confirm_link: bool = False`
  - `ScenePlanRepository.list_written_scenes(chapter_id: UUID) -> Sequence[tuple[Scene, int]]`
  - `ScenePlanRepository.owned_written_scenes(chapter_id: UUID, scene_ids: set[UUID]) -> dict[UUID, Scene]`
  - `ScenePlanRepository.linked_elsewhere(scene_ids: set[UUID], plan_ids: set[UUID], chapter_id: UUID) -> set[UUID]`
  - `StoryboardRepository.written_counts(chapter_ids: Sequence[UUID]) -> dict[UUID, int]`
  - `sync_status` may now be `"unplanned"`.
- Consumes: Task 1's columns and index.

- [ ] **Step 1: Write the failing aggregate tests**

Add to `test_scene_aggregate.py`:

```python
async def _write_scene(client, chapter_id, title="", body=""):
    response = await client.post(
        f"/api/writing/chapters/{chapter_id}/scenes",
        json={"title": title, "body": body},
    )
    assert response.status_code == 201
    return response.json()
```

- `test_the_aggregate_lists_written_scenes_without_plans` — two written scenes; GET; `manuscript_scenes` has both titles in position order, `scenes == []`, `counts == {"written": 2, "planned": 0, "unplanned": 2, "planned_only": 0, "backfill": 0}`.
- `test_the_aggregate_appends_planned_only_plans` — one written scene plus one plan without link; `manuscript_scenes` first, the plan in `scenes`, `planned_only == 1`.
- `test_put_links_a_plan_to_a_written_scene` — PUT a plan with `scene_id`; GET; `scene_id` echoes, `link_source == "user"`, `planned == 1`, `unplanned == 0`.
- `test_put_refuses_a_scene_from_another_chapter` — second chapter's scene; PUT on the first chapter; 422; aggregate unchanged.
- `test_put_refuses_a_duplicate_scene_link_in_the_payload` — two upserts with the same `scene_id`; 422.
- `test_put_refuses_a_scene_linked_by_a_plan_in_another_chapter` — seed that plan directly with `ScenePlan(...)`; 422.
- `test_put_unlinks_and_returns_the_plan_to_planned_only` — link, then PUT `scene_id: null`; `planned_only == 1`, `planned == 0`.
- `test_put_confirming_a_backfill_link_marks_it_user` — seed plan with `link_source="backfill"` and `scene_id`; PUT with `confirm_link: true`; `link_source == "user"`, `counts.backfill == 0`.
- `test_put_without_confirm_keeps_a_backfill_link` — same seed, PUT unchanged; `link_source == "backfill"`, `counts.backfill == 1`.
- `test_deleting_a_written_scene_leaves_a_planned_only_plan` — link, then `DELETE /api/writing/scenes/{id}`; GET; `scene_id is None`, `counts.planned_only == 1`, `counts.backfill == 0`.
- `test_renaming_the_written_scene_keeps_the_link` — link, then `PUT /api/writing/scenes/{id}` with a new title; GET; `scene_id` unchanged and the new title in `manuscript_scenes`.

Add to `test_storyboard.py`:

- `test_storyboard_reports_unplanned_for_written_scenes_without_plans` — `_chapter(..., body="…")`, no plan; `sync_status == "unplanned"`.
- `test_storyboard_does_not_read_empty_for_a_written_scene_with_an_empty_body` — create the chapter, then write the scene directly (`POST /api/writing/chapters/{chapter_id}/scenes` with `{"body": ""}`, expecting 201): `_chapter(..., body="")` writes no scene, because that helper creates one only for a non-empty body. The aggregate then reports `sync_status == "unplanned"`, never `"empty"`.
- `test_storyboard_reports_on_track_for_a_linked_plan` — written scene plus a linked plan with status `"planned"`; `sync_status == "on_track"`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/capabilities/planning/tests/test_scene_aggregate.py`
Expected: FAIL — the aggregate has no `manuscript_scenes`/`counts`; PUT ignores `scene_id`.

- [ ] **Step 3: Implement schemas, repository and service**

Schemas: add the three read models and the two `SceneUpsert` fields exactly as in Interfaces. `SceneRead` keeps `from_attributes=True`; `scene_id` and `link_source` come from the mapped row.

Repository:

- `list_written_scenes` — `select(Scene, func.coalesce(_word_count_expression(Scene.body), 0))` where `chapter_id` and `user_id`, ordered by `Scene.position`; return `(scene, int(words))` tuples.
- `owned_written_scenes` — `select(Scene).where(Scene.chapter_id == chapter_id, Scene.user_id == self.user_id, Scene.id.in_(scene_ids))`; return by id.
- `linked_elsewhere` — `select(ScenePlan.scene_id).where(ScenePlan.scene_id.in_(scene_ids), ScenePlan.id.not_in(plan_ids), ScenePlan.chapter_id != chapter_id)`; plans in this chapter that are absent from the payload are deleted by the save.
- In `StoryboardRepository`, `written_counts` — `select(Scene.chapter_id, func.count(Scene.id))` grouped by chapter, scoped to user.

Service `_read(chapter, scenes, written)` builds:
`manuscript_scenes` from the tuples; `counts` where `planned` = plans with a scene, `unplanned` = written scenes whose id is not in the linked set, `planned_only` = plans without a scene, `backfill` = linked plans whose `link_source == "backfill"`.

`_changes` adds `"scene_id": upsert.scene_id`. In `save_aggregate`, for each upsert compute the existing row first: if `existing.scene_id != upsert.scene_id`, set `link_source = "user"`; else if `upsert.confirm_link` and `existing.link_source == "backfill"`, set `link_source = "user"`.

`_refuse_before_write` gains `chapter_id` and, before the writes: refuse duplicate `scene_id`s in the payload (422 `duplicate scene link`), resolve the payload's scene ids through `owned_written_scenes` and refuse any miss (422 `unknown written scene id`), then refuse `linked_elsewhere` hits (422 `scene already planned`).

`_sync_status` gains keyword arguments `written: int` and `linked: int`; replace the `words == 0` emptiness tests with `written == 0` (a written scene exists even when its body is empty), keep `words` for the `completed` branch, and after the existing `planned` branch return `"unplanned"` when `written > 0 and linked == 0`. `get_storyboard` loads `written_counts` and passes it through `_chapter_entries`; `linked` is the count of plans with a `scene_id` in that chapter. The second `_chapter_entry` call site in `set_chapter_stage` (`service.py:483-516`, call at `:508`) passes the same explicit `written`/`linked` counts for its chapter, so the stage PUT returns the new statuses too.

- [ ] **Step 4: Run the backend tests to verify they pass**

Run: `just test-file app/capabilities/planning/tests/test_scene_aggregate.py`
Expected: PASS.
Run: `just test-file app/capabilities/planning/tests/test_storyboard.py`
Expected: PASS.

- [ ] **Step 5: Regenerate the client and update the TypeScript fixtures**

Run: `just generate`
Then update the typed aggregate fixtures so `pnpm --dir web typecheck` passes: every `SceneAggregate` literal gains `manuscript_scenes: []` and `counts: { written: 0, planned: 0, unplanned: 0, planned_only: 0, backfill: 0 }` (use the real values in fixtures that assert counts), and every plan row gains `scene_id: null` and `link_source: "user"`.

Run: `just check-generated`
Expected: PASS, no stale generated files.

- [ ] **Step 6: Commit after review**

```bash
git add app/capabilities/planning app/kernel/db web/lib/api web/lib/generated \
  web/lib/query.test.ts
git commit -m "refactor(planning): read and link written scenes in the aggregate" \
  --trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)"
```

---

### Task 3: Storyboard and drill-in surface

**Files:**
- Modify: `app/capabilities/planning/web/StoryboardPage.tsx:118-200,212-274,354-397,538-550`
- Modify: `app/capabilities/planning/web/sceneDrillIn.tsx:73-93,157-192,218-496`
- Modify: `app/capabilities/planning/web/storyboardDialogs.tsx:464-607,692-694`
- Create: `app/capabilities/planning/web/backfillNotice.tsx`
- Modify: `app/capabilities/planning/web/i18n/{de,en,fr}.json`
- Modify: `app/capabilities/planning/web/StoryboardPage.test.tsx`, `storyboardDialogs.test.tsx`
- Modify: `app/capabilities/planning/e2e/helpers.py` (add `write_scene`, beside `_client`)
- Create: `app/capabilities/planning/e2e/test_manuscript_scenes_e2e.py`

**Interfaces:**
- Consumes: the Task 2 aggregate (`counts`, `manuscript_scenes`, `scene_id`, `link_source`) and `sync_status == "unplanned"`.
- Produces: `BackfillNotice({ count }: { count: number })`; `LinkDialog({ titleKey, emptyKey, options, onPick, onClose, openerId })` in `storyboardDialogs.tsx`; `SceneEditDialog` gains `titleLocked: boolean`.
- New i18n keys, in sorted position in all three catalogs: `planning.storyboard.planProgress`, `plannedOnlyCount`, `unplannedScene`, `plannedOnly`, `autoLinked`, `autoLinkedNote`, `confirmLink`, `unlinkScene`, `linkPlan`, `linkScene`, `linkPlanTitle`, `linkSceneTitle`, `linkEmpty`, `backfillNotice`, `addPlanForScene`, `drillInEmpty`, and `planning.sync.unplanned`.

- [ ] **Step 1: Write the failing page tests**

In `StoryboardPage.test.tsx`, extend `sceneAggregate` with `manuscript_scenes` and `counts`, and add:

- `test_the_chapter_card_counts_written_scenes_and_plan_progress` — counts `{written: 7, planned: 5, unplanned: 2, planned_only: 0, backfill: 0}`; card shows the written count and the plan progress.
- `test_the_backfill_notice_names_the_count` — two aggregates with `backfill: 1` each; the notice reads the summed count.
- `test_the_drill_in_lists_a_written_scene_without_a_plan` — a written scene not linked to a plan renders as an unplanned row with `data-testid="drill-in-unplanned"`.
- `test_the_drill_in_creates_a_plan_from_a_written_scene` — clicking `plan-from-scene` adds a draft row whose `scene_id` is the scene id and whose title is the manuscript title.
- `test_the_drill_in_links_a_plan_to_a_written_scene` — a planned-only row offers `link-scene`; picking the written scene opens the save bar and PUTs `scene_id`.
- `test_the_drill_in_links_an_unplanned_scene_to_an_existing_plan` — an unplanned scene offers `link-plan`; picking a planned-only plan sends its `scene_id`.
- `test_confirming_a_backfill_link_clears_the_badge` — a linked plan with `link_source: "backfill"` shows the badge; `confirm-link` plus save sends `confirm_link: true`.
- `test_unlinking_restores_the_planned_only_marker` — `unlink-scene` sets `scene_id: null` and the row shows the planned-only badge after save.
- `test_a_linked_plan_shows_the_manuscript_title_and_locks_the_title_field` — the row uses the scene title; the edit dialog hides the title input.

In `storyboardDialogs.test.tsx`, add `test_the_link_dialog_lists_its_options_and_empty_state`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pnpm --dir web exec vitest run ../app/capabilities/planning/web/StoryboardPage.test.tsx ../app/capabilities/planning/web/storyboardDialogs.test.tsx`
Expected: FAIL — the counts still come from `scenes.length`; no unplanned rows, link actions or notice.

- [ ] **Step 3: Implement the Storyboard counts and the backfill notice**

StoryboardPage: build `sceneCounts` from `aggregate.counts` instead of `aggregate.scenes.length`; `scenesTotal` sums `counts.written`; `backfillTotal` sums `counts.backfill`; render `<BackfillNotice count={backfillTotal} />` above the board. The card foot renders `scenesCount` with `counts.written`, then `planProgress` with `{planned, written}` when `written > 0`, then `plannedOnlyCount` when `planned_only > 0`.

`BackfillNotice` returns `null` for `count < 1`; otherwise a `data-testid="backfill-notice"` paragraph with `planning.storyboard.backfillNotice`.

- [ ] **Step 4: Implement the drill-in rows and the title lock**

Drill-in: `draftFrom` sets `scene_id: scene.scene_id ?? null` and uses the manuscript title from `aggregate.manuscript_scenes` for linked plans; `serialize` includes `scene_id ?? ""` and `confirm_link ? "1" : "0"`. Compute `manuscriptById`, `linkedSceneIds`, `unplannedScenes = aggregate.manuscript_scenes.filter(s => !linkedSceneIds.has(s.id))`, and `backfillIds` from plans with `link_source === "backfill" && scene_id !== null`. Render linked and planned-only draft rows as today, but: linked rows use the manuscript title; planned-only rows carry the `plannedOnly` badge and a `link-scene` action; unplanned scenes render as `data-testid="drill-in-unplanned"` rows with `unplannedScene`, `plan-from-scene` and, when a planned-only row exists, `link-plan`; backfill rows carry `autoLinked`/`autoLinkedNote`, `confirm-link` and `unlink-scene`. Render `drillInEmpty` when `counts.written === 0 && aggregate.scenes.length === 0`. The chapter chip count uses `counts.written`.

`SceneEditDialog` with `titleLocked`: render the title as text (no input) and return the unchanged title in `onApply`.

- [ ] **Step 5: Implement the drill-in actions and LinkDialog**

- `plan-from-scene` appends a draft row `{ id: mintSceneId(), scene_id: scene.id, title: scene.title, purpose: "", conflict: "", resolution: "", beats: [], status: "planned" }`.
- `link-scene` on a planned-only row opens `LinkDialog` with the unplanned scenes; picking sets that row's `scene_id`.
- `link-plan` on an unplanned scene opens `LinkDialog` with the planned-only draft rows; picking sets that row's `scene_id` to the scene.
- `confirm-link` sets `confirm_link: true` on the row; `unlink-scene` sets `scene_id: null`. Both ride the normal save bar.

Add `LinkDialog` to `storyboardDialogs.tsx`, mirroring `SceneEditDialog`'s dialog shell (focus, Esc, `openerId`): a title from `titleKey`, one button per `options` entry, `emptyKey` when the list is empty, and `onClose`.

- [ ] **Step 6: Update the catalogs**

Add every key from Interfaces in sorted position in `de`, `en` and `fr`, with du-tone German, and the exact text:
- `planProgress`: de `{planned} von {written} geplant`, en `{planned} of {written} planned`, fr `{planned} sur {written} planifiées`.
- `unplannedScene`: `Noch nicht geplant` / `Not planned yet` / `Pas encore planifiée`.
- `plannedOnly`: `Geplant, noch nicht geschrieben` / `Planned, not written yet` / `Planifiée, pas encore rédigée`.
- `autoLinked`: `Automatisch zugeordnet` / `Linked automatically` / `Associée automatiquement`.
- `autoLinkedNote`: `Nach Kapitel, Position und Titel eindeutig zugeordnet.` / `Linked unambiguously by chapter, position and title.` / `Associée sans ambiguïté par chapitre, position et titre.`
- `backfillNotice`: de `{count, plural, one {# Plan wurde automatisch einer Szene zugeordnet.} other {# Pläne wurden automatisch Szenen zugeordnet.}}`; en `{count, plural, one {# plan was linked to a scene automatically.} other {# plans were linked to scenes automatically.}}`; fr `{count, plural, one {# plan a été associé automatiquement à une scène.} other {# plans ont été associés automatiquement à des scènes.}}`.
- `planning.sync.unplanned`: `Ohne Plan` / `No plan` / `Sans plan`.
- `plannedOnlyCount`: de `{count, plural, one {# Plan ohne Szene} other {# Pläne ohne Szene}}`, en `{count, plural, one {# plan without a scene} other {# plans without a scene}}`, fr `{count, plural, one {# plan sans scène} other {# plans sans scène}}`.
- `confirmLink`: `Zuordnung bestätigen` / `Confirm the link` / `Confirmer l'association`.
- `unlinkScene`: `Verknüpfung lösen` / `Unlink` / `Dissocier`.
- `linkScene`: `Mit Szene verknüpfen` / `Link to a scene` / `Associer à une scène`.
- `linkPlan`: `Mit Plan verknüpfen` / `Link to a plan` / `Associer à un plan`.
- `linkSceneTitle`: `Welche Szene gehört zu diesem Plan?` / `Which scene belongs to this plan?` / `Quelle scène appartient à ce plan ?`.
- `linkPlanTitle`: `Welcher Plan gehört zu dieser Szene?` / `Which plan belongs to this scene?` / `Quel plan appartient à cette scène ?`.
- `linkEmpty`: `Keine passenden Einträge im Kapitel.` / `No matching entries in this chapter.` / `Aucune entrée correspondante dans ce chapitre.`.
- `addPlanForScene`: `Plan anlegen` / `Create a plan` / `Créer un plan`.
- `drillInEmpty`: `Noch keine Szenen und keine Pläne in diesem Kapitel.` / `No written scenes and no plans in this chapter yet.` / `Aucune scène rédigée ni plan dans ce chapitre pour l'instant.`.

Run: `just generate`
Expected: catalogs regenerate; `just check-generated` passes.

- [ ] **Step 7: Add the E2E helper and the Storyboard leg**

Copy the writing helper into `app/capabilities/planning/e2e/helpers.py`, where `_client` lives (the non-fixture helpers moved out of `conftest.py`):

```python
def write_scene(chapter_id: str, body: str, *, title: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"body": body}
    if title is not None:
        payload["title"] = title
    with _client() as client:
        response = client.post(f"/api/writing/chapters/{chapter_id}/scenes", json=payload)
    response.raise_for_status()
    return response.json()
```

Create `test_manuscript_scenes_e2e.py` using the `installed` fixture and `goto_storyboard`:

- `test_the_storyboard_counts_a_written_scene_without_a_plan` — novel + chapter + `write_scene`; the card shows one scene and `0 von 1 geplant`.
- `test_the_drill_in_creates_a_plan_from_a_written_scene` — open the drill-in, click `plan-from-scene`, fill conflict/resolution, save, reload; the row is a plan and no unplanned row remains.
- `test_the_drill_in_links_a_plan_to_a_written_scene` — save a planned-only plan through the API, write the scene, open the drill-in, click `link-scene`, pick the scene, save, reload; the row shows the manuscript title.
- `test_the_storyboard_clears_the_axe_floor` — `assert_accessible(page)` after opening the drill-in.

Run: `just test-e2e-file app/capabilities/planning/e2e/test_manuscript_scenes_e2e.py`
Expected: PASS.

Run: `just test-e2e-file app/capabilities/planning/e2e/test_storyboard_e2e.py`
Expected: PASS after adjusting scene-count assertions to the written count.

- [ ] **Step 8: Commit after review**

```bash
git add app/capabilities/planning/web app/capabilities/planning/e2e app/capabilities/planning/web/i18n
git commit -m "feat(planning): show written scenes in the storyboard" \
  --trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)" \
  -m "User-visible: Storyboard and its scene drill-in now list your written manuscript scenes and let you plan, link, confirm or unlink them."
```

---

### Task 4: Causality, Timeline, and the copy

**Files:**
- Modify: `app/capabilities/planning/web/CausalityPage.tsx:63-199,255-288,383-442`
- Modify: `app/capabilities/planning/web/TimelinePage.tsx:161-183,448-512`
- Modify: `app/capabilities/planning/web/i18n/{de,en,fr}.json` (causality, timeline, sync)
- Modify: `app/capabilities/planning/web/CausalityPage.test.tsx`, `TimelinePage.test.tsx`
- Modify: `app/capabilities/planning/e2e/test_causality_e2e.py`, `test_timeline_e2e.py`, `test_manuscript_scenes_e2e.py`
- Modify: `docs/user/guide.md:335-354`, `docs/features/INDEX.md:105-112`

**Interfaces:**
- Consumes: Task 2's aggregate and Task 3's `BackfillNotice`, `planning.storyboard.plannedOnlyCount` and plan progress copy.
- Produces: the causality chain over `manuscript_scenes` plus planned-only plans; the timeline counter `unplanned`; the corrected two-source copy.

- [ ] **Step 1: Write the failing Causality and Timeline tests**

In `CausalityPage.test.tsx`, extend the fixtures and add:

- `test_an_unplanned_written_scene_stands_in_the_chain_without_a_gap` — one written scene without a plan; the card shows `unplanned` and the chain reads gapless (`chainWhole`).
- `test_a_planned_only_plan_is_marked` — a plan without a scene appears after the written scenes with the planned-only badge.
- `test_the_chain_counts_written_scenes_and_planned_only_entries` — chips use the written total; planned-only is named separately.
- `test_the_empty_state_needs_neither_written_scenes_nor_plans` — written `0` and plans `0` shows the empty state; a planned-only plan keeps the view populated.

In `TimelinePage.test.tsx`:

- `test_the_counters_include_scenes_without_a_plan` — counts `{written: 2, unplanned: 2, planned: 0}` renders the unplanned counter and no invented status.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pnpm --dir web exec vitest run ../app/capabilities/planning/web/CausalityPage.test.tsx ../app/capabilities/planning/web/TimelinePage.test.tsx`
Expected: FAIL — the chain reads only plans; the counters know no unplanned bucket.

- [ ] **Step 3: Implement Causality**

Build each chapter's entries from `aggregate.manuscript_scenes` in order, each with its linked plan (`plan.scene_id`), then append plans with `scene_id === null`. `scenesTotal` sums written entries; `plannedOnlyTotal` sums appended plans; `empty` is true only when both totals are 0. `countGaps` counts `plan !== null && (conflict.trim() === "" || resolution.trim() === "")`; an unplanned written scene has `plan === null` and is never a gap.

`sceneCard` renders three variants: linked (manuscript title, plan fields), unplanned (manuscript title, `causality.unplanned` badge, `causality.unplannedNote`, no conflict/resolution), planned-only (plan title, plan fields, planned-only badge). Render `<BackfillNotice count={summedBackfill} />` above the track and `plannedOnlyCount` beside the scene total when `plannedOnlyTotal > 0`.

- [ ] **Step 4: Implement Timeline**

Timeline: add `unplanned` to the counters from `counts.unplanned` and render a fifth chip with `planning.timeline.scenesUnplanned` after `scenesPlanned`. Do not classify unplanned scenes as planned.

- [ ] **Step 5: Update the catalogs and the docs**

Catalogs, all three, sorted:
- `planning.causality.unplanned`: `Nicht geplant` / `Not planned` / `Non planifiée`.
- `planning.causality.unplannedNote`: `Für diese geschriebene Szene gibt es noch keinen Plan — kein Kausalitätsbefund.` / `This written scene has no plan yet — no causality finding.` / `Cette scène rédigée n'a pas encore de plan — aucun constat de causalité.`
- Replace `planning.causality.bento3Body` with the two-source statement: `Änderungen an einer geschriebenen Szene erscheinen sofort in der Leiste; Konflikt und Auflösung kommen aus deinem Plan.` / `Changes to a written scene appear in the strip at once; conflict and resolution come from your plan.` / `Les changements d'une scène rédigée apparaissent aussitôt dans la barre ; conflit et résolution viennent de ton plan.`
- Replace `planning.causality.laterNote` with: `Die Leiste verbindet deine geschriebenen Szenen mit den Konflikt- und Auflösungsfeldern deiner Pläne. Eine Szene ohne Plan bleibt sichtbar, ohne Kausalitätsbefund.` / `The strip joins your written scenes to the conflict and resolution fields of your plans. A scene without a plan stays visible, without a causality finding.` / `La barre relie tes scènes rédigées aux champs conflit et résolution de tes plans. Une scène sans plan reste visible, sans constat de causalité.`
- `planning.causality.empty`: `Noch keine Szenen und keine Pläne` / `No written scenes and no plans yet` / `Aucune scène rédigée ni plan pour l'instant`.
- `planning.causality.emptyNote`: `Schreib eine Szene im Editor oder plane eine im Storyboard — die Leiste zeigt danach beide Quellen.` / `Write a scene in the editor or plan one in the storyboard — the strip then shows both sources.` / `Écris une scène dans l'éditeur ou planifie-en une dans le storyboard — la barre montre ensuite les deux sources.`
- `planning.timeline.scenesUnplanned`: `{count, plural, one {# Szene ohne Plan} other {# Szenen ohne Plan}}` / `{count, plural, one {# scene without a plan} other {# scenes without a plan}}` / `{count, plural, one {# scène sans plan} other {# scènes sans plan}}`.

Docs: rewrite the Planning section at `docs/user/guide.md:335-354` (the false claims are at `:338` and `:351`) so the three views no longer claim to "read the same scenes"; state that Storyboard/Causality list written scenes, that conflict/resolution/beats come from the plan, and that an unplanned scene stays visible without a causality finding. Update the planning rows in `docs/features/INDEX.md:105-112` to say the causality strip reads written scenes and plan fields.

Run: `just generate`
Expected: catalogs regenerate; `just check-generated` passes.

- [ ] **Step 6: Extend the E2E leg and run the suites**

Append to `test_manuscript_scenes_e2e.py`:

- `test_the_causality_chain_marks_an_unplanned_scene_without_a_gap` — write a scene without a plan; the chain shows `causality-scene`, the unplanned marker, and `chainWhole`.
- `test_the_timeline_counts_a_scene_without_a_plan` — `timeline-counters` shows one scene without a plan.

Adjust `test_causality_e2e.py` and `test_timeline_e2e.py` where counts or copy changed.
Run: `just test-e2e-file app/capabilities/planning/e2e/test_manuscript_scenes_e2e.py`
Run: `just test-e2e-file app/capabilities/planning/e2e/test_causality_e2e.py`
Run: `just test-e2e-file app/capabilities/planning/e2e/test_timeline_e2e.py`
Expected: PASS, axe checks included.

- [ ] **Step 7: Run the full scoped gate**

Run: `just verify planning`
Expected: PASS — lint, typecheck, backend tests, frontend tests, build, planning E2E.

- [ ] **Step 8: Commit after review**

```bash
git add app/capabilities/planning/web app/capabilities/planning/e2e docs/user/guide.md docs/features/INDEX.md
git commit -m "feat(planning): show written scenes in the causality strip" \
  --trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)" \
  -m "User-visible: The causality strip lists your written scenes, marks unplanned ones and no longer counts them as gaps; the chronology counts scenes without a plan." \
  -m "Closes #1017"
```
