# Phase 2 Contract 2.6 — Series Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Establish the Phase 2.6 Series ownership contract so a series owns shared canon and voice/prompt rules that member volumes inherit, override explicitly, and use in cross-volume generation and consistency checks.

**Architecture:** Five vertical seams under Approach B (recommended in the design spec). Task 1 completes the `Series` lifecycle contract, volume uniqueness, `NovelRead.series_id`, and the shelf-adjacent `/series/$seriesId` overview canvas (retiring `seriesIdForTitle`). Task 2 upgrades Kernel `Entity` to XOR ownership (`novel_id` XOR `series_id`) with typed `overrides_entity_id` overlays and introduces the shared `app/kernel/canon.py` (`EffectiveCanonRepository`), wiring safe `ON DELETE RESTRICT` series deletion. Task 3 exposes Knowledge Series Canon endpoints (CRUD, promote, demote, override) and surfaces Series Canon / Volume Overlay badges and actions in Dossiers, Lore Graph, and the Series Canvas. Task 4 wires `EffectiveCanonRepository` and deterministic prior-volume blurbs into `writing.continuation` and `knowledge.check-consistency`. Task 5 adds the `PromptTemplate` series scope (`novel → series → global`, with bundled as `render(...)`'s fallback), `Novel.inherit_series_voice`, and the Contract 2.3 `VoiceProfile` binding seam.

**Tech Stack:** Python 3.14 · FastAPI · SQLAlchemy Async + Alembic (ADR-103 forward-only) · PostgreSQL · React + TanStack Router + TanStack Query + openapi-typescript · Vitest · pytest + Playwright + axe

**Spec:** `docs/superpowers/specs/2026-12-12-phase2-26-series-design.md` (Contract 2.6, `ROADMAP.md:127`, closes `#418`)

> **Owner Decision Gate (before starting Task 1):** Confirm Owner Decisions #1–#5 in the spec (`§6`). This plan encodes the recommended defaults (**1=B, 2=A/B seam, 3=A, 4=A, 5=A**). Exact decision pivots are noted inside each affected task:
> - **If Decision 1 = A (shallow grouping only):** Run Task 1 (dropping `canon_count`, `SeriesCanonConflictError`, the `canon_action`/`SeriesDeleteRequest` canon actions, and the canvas's series-canon summary slot) and Task 5 (prompt tier only); skip Tasks 2, 3, and 4 entirely. Task 1's remaining pieces (Series CRUD, volume uniqueness, `NovelRead.series_id`) are unconditional.
> - **If Decision 2 = A (after Contract 2.3):** Task 5 adds Contract 2.3's `VoiceProfile` series binding directly alongside `Novel.inherit_series_voice`. **If Decision 2 = B (before 2.3):** Task 5 ships `PromptTemplate.series_id` + `Novel.inherit_series_voice` only, leaving zero throwaway voice columns.
> - **If Decision 3 = B/C:** Adjust `entities.series_id` `ondelete` and `SeriesService.delete_series` in Tasks 1–2 accordingly.
> - **If Decision 4 = B:** Omit `uq_novels_series_volume` and duplicate-volume `409` handling in Task 1.
> - **If Decision 5 = B:** Omit prior-volume blurb injection in Task 4 (keep Series Canon injection only).

## Global Constraints

- **Standing Rule 1 (`CONSTRAINTS.md:9-10`):** No new capability folder; `writing`, `knowledge`, and `prompts` NEVER import one another. Shared ORM models and `EffectiveCanonRepository` live strictly in `app/kernel/`. Frontend calls backend endpoints solely via `@shell/lib/api/client.ts`.
- **Standing Rule 2 (`CONSTRAINTS.md:11-20`):** Every user-reachable surface lands with a real Playwright E2E leg in the same task and commit, using real FastAPI + real PostgreSQL; only the configured `fake` LLM provider under `NARRE_ALLOW_FAKE=1` is allowed for AI legs.
- **Standing Rule 3 (`CONSTRAINTS.md:21`):** Zero side effects in request handlers beyond the request's own SQLAlchemy transaction; consistency checks enqueue asynchronously into `jobs` (`202 Accepted`).
- **Standing Rule 4 (`CONSTRAINTS.md:22-23`):** Every user-owned row carries `user_id`; every new/modified query lives inside a `ScopedRepository` subclass (`app/kernel/db/base.py:44-69`). Zero new entries in `ADMITTED_COMPARISONS` (`app/kernel/tests/test_user_scoping_rule.py`).
- **Standing Rule 5 (`CONSTRAINTS.md:24-33`):** English in code, tests, migrations, developer docs, and issues. Every new UI copy key lands in sorted flat catalogs for all three locales (`de`, `en`, `fr`, `i18n/registry/locales.json:2`) with exact key parity against `en`.
- **Standing Rules 6–9 (`CONSTRAINTS.md:34-41`):** Series Canon creation/promotion is explicit user origin only (AI extraction never auto-promotes). Series-aware consistency runs persist `AnalysisRun` + `SourceVersion` + `EvidenceSpan` with `prompt_version` and `schema_version`. No new LLM model or unmeasured analysis method is introduced.
- **Migrations (ADR-103):** Revisions live under `app/kernel/db/migrations/versions/` chained from head `bed4cdecd2b1`; `downgrade()` raises `RuntimeError`; model + migration ship in the same commit and pass `app/kernel/db/tests/test_migrations.py`.
- **Generated files (`justfile:291-311`):** Never hand-edit `app/generated/*`, `web/lib/generated/*`, `web/lib/api/openapi.json`, or `web/lib/api/schema.d.ts`. Run `just generate` and verify `just check-generated`.
- **Design tokens & UI placement:** Use existing token utility classes (`web/globals.css`, `DESIGN.md`); `/series/$seriesId` lives under `app/capabilities/writing/web/routes.tsx` with NO nav rail entry (P10, `2026-11-06-narrare-ui-command-fokus-design.md:174`).
- **Git & reviews (`AGENTS.md`):** Nothing committed before its task review is green. Conventional commits; `feat` commits include a single-line `User-visible:` trailer; agent commits end with `--trailer "Assisted-by: OpenCode (<model>)"`. Never use `--no-verify` or force push.

## Review Focus

1. **Case-insensitive series rename & self-rename (`409` vs `200`):** Renaming Series A to Series B's title (different case) returns `409 Conflict`; renaming Series A from `"echo"` to `"Echo"` succeeds (`200`) and updates `updated_at` without breaking `BookSettings` (now keyed by `novel.series_id`). → Pinned in Task 1 (`test_series_api.py`, `SeriesCanvasPage.test.tsx`).
2. **Novel unlink with existing overlays or cross-scope relations:** Setting `novel.series_id = None` (or moving a novel to a different series) while this novel's overlays or relations to the old series's canon exist is **refused with `409`** listing the blockers (volume ids + counts) and mutates nothing — unlinking never silently deletes overlay identity or graph edges; it proceeds cleanly once blockers are cleared, with no orphaned edges or `500` errors. → Pinned in Task 2 (`test_canon.py`) and Task 3 (`test_series_canon.py`).
3. **Standalone novels & empty series:** Novels with `series_id = None` and series with 0 volumes or 0 canon entities keep identical behavior across `EffectiveCanonRepository`, `continuation_prompt`, `check_consistency`, Dossiers, Lore Graph, and `SeriesCanvasPage` (honest empty states; promote/override actions hidden on standalone novels). → Pinned in Tasks 1, 2, 3, and 4.
4. **Cross-tenant isolation across every new endpoint:** User B calling `GET/PATCH/DELETE /api/writing/series/{a_id}`, `GET/POST /api/knowledge/series/{a_id}/entities`, `promote`/`demote`/`override` on User A's entities, or `series_id` prompt overrides receives `404` without mutating User A's state. → Pinned in Tasks 1, 2, 3, and 5 (`test_series_api.py`, `test_canon.py`, `test_series_canon.py`, `test_prompt_series_scope.py`) + `test_user_scoping_rule.py`.
5. **Large series canon & prior-volume blurb budget overflow:** A series with 50+ canon entities and multi-kilobyte prior-volume blurbs never triggers `PromptRenderError(reason="budget")` or exceeds `BODY_LIMIT = 20_000` in `writing.continuation` or `knowledge.check-consistency`; volume entities and mentioned canon entities survive deterministic truncation. → Pinned in Task 4 (`test_continuation_series.py`, `test_series_consistency.py`).

---

### Task 1: Series Domain & Lifecycle Contract + Shelf-Adjacent Series Overview Canvas

**Seam:** Complete `Series` CRUD (`GET/PATCH/DELETE`), add `description`/`updated_at` and volume uniqueness (`uq_novels_series_volume`), expose `series_id` on `NovelRead` (retiring `seriesIdForTitle` in `BookSettings`), ship the minimal shelf-adjacent `/series/$seriesId` canvas under `writing`, and prove the flow with `test_series_e2e.py`.

**Files:**
- Modify: `app/kernel/contracts/series.py:12-39`
- Modify: `app/kernel/contracts/novel.py:70-83`
- Create: `app/kernel/db/migrations/versions/<rev>_series_lifecycle_and_volume_order.py`
- Modify: `app/kernel/db/tests/test_migrations.py`
- Modify: `app/capabilities/writing/series_repository.py` (extend `SeriesRepository`) and `app/capabilities/writing/novel_repository.py`
- Modify: `app/capabilities/writing/novels.py` (series methods live on `NovelShelfMixin`; `service.py` is now a facade)
- Modify: `app/capabilities/writing/schemas.py:75-156`
- Modify: `app/capabilities/writing/novels_routes.py` (series endpoints at `:126-158`; mounted by the slim `router.py` facade)
- Modify: `app/capabilities/writing/web/bookSettings.ts:68-74` (retire `seriesIdForTitle`)
- Modify: `app/capabilities/writing/web/BookSettings.tsx` (series section; calls at `:309`, `:325`)
- Modify: `app/capabilities/writing/web/workspace.ts` (133 lines; series hooks at `:58-84`)
- Modify: `app/capabilities/writing/web/ShelfHero.tsx:97-105`
- Modify: `app/capabilities/writing/web/ShelfBookCard.tsx`
- Create: `app/capabilities/writing/web/SeriesCanvasPage.tsx`
- Modify: `app/capabilities/writing/web/routes.tsx:35-106`
- Modify: `app/capabilities/writing/web/i18n/{de,en,fr}.json`
- Create: `app/capabilities/writing/web/help/en/series.md` (help sources live under `web/help/<locale>/`; only `en` exists today — add `de`/`fr` only when those help locales land)
- Test: `app/capabilities/writing/tests/test_series.py`, `app/capabilities/writing/tests/test_series_api.py`, `app/capabilities/writing/web/SeriesCanvasPage.test.tsx`, `app/capabilities/writing/web/BookSettings.test.tsx`, `app/capabilities/writing/e2e/test_series_e2e.py`

**Interfaces:**
- **Consumes:** Existing `Series`, `Novel`, `ScopedRepository` (`app/kernel/db/base.py:44-69`), `useSeriesQuery` (`:58`) / `useCreateSeries` (`:73`) in `writing/web/workspace.ts`.
- **Produces:**
  - `Series` columns: `description: Mapped[str | None]`, `updated_at: Mapped[datetime]`.
  - Partial unique index `uq_novels_series_volume` on `novels(series_id, series_volume) WHERE series_id IS NOT NULL AND series_volume IS NOT NULL` (Decision 4 = A).
  - `NovelRead.series_id: UUID | None = None`.
  - `SeriesRead(id, title, description, created_at, updated_at, volume_count, canon_count)` and `SeriesDetailRead(SeriesRead + volumes: list[SeriesVolumeRead])` (`SeriesVolumeRead.inherit_series_voice` arrives in Task 5 with its column; Task 1 ships the volume shape without it).
  - `SeriesUpdate(title: str | None, description: str | None)` and `SeriesDeleteRequest(canon_action: Literal["demote", "delete"] | None = None, demote_to_novel_id: UUID | None = None)`.
  - Endpoints: `GET /api/writing/series/{series_id}`, `PATCH /api/writing/series/{series_id}`, `DELETE /api/writing/series/{series_id}`.
  - Exceptions: `DuplicateSeriesVolumeError`, `SeriesNotFoundError`, `SeriesCanonConflictError(canon_count: int)` (stubbed with `canon_count = 0` in Task 1, wired to `EffectiveCanonRepository` in Task 2).
  - Frontend route: `/series/$seriesId` (`seriesRoute` in `app/capabilities/writing/web/routes.tsx`), hooks `useSeriesDetailQuery(seriesId)`, `useUpdateSeries()`, `useDeleteSeries()` in `writing/web/workspace.ts`.

- [ ] **Step 1: Write failing backend & migration tests**
  - In `app/kernel/db/tests/test_migrations.py`, add:
    - `test_series_lifecycle_revision_deduplicates_volumes_and_refuses_downgrade`: seeds two novels in one series both with `series_volume = 1` before upgrading; asserts earlier `created_at` keeps `1`, later row becomes `NULL`, unique index `uq_novels_series_volume` rejects a new duplicate, `series.updated_at` is backfilled from `created_at`, and `downgrade()` raises `RuntimeError`.
  - In `app/capabilities/writing/tests/test_series_api.py`, add:
    - `test_get_patch_delete_series_lifecycle` (GET detail with ordered volumes + word counts, PATCH title & description, self-rename `"echo"` → `"Echo"` returns `200`, conflicting rename returns `409`, DELETE returns `204` and sets linked novels' `series_id = None` and `series_volume = None`).
    - `test_duplicate_series_volume_returns_409` (linking two novels with `series_volume = 1` in the same series returns `409`; gaps like `1` and `3` and `None` spin-offs succeed).
    - `test_novel_read_exposes_series_id` (`GET /api/writing/novels/{id}` returns `series_id` matching the linked series UUID, `None` when standalone).
    - `test_series_endpoints_isolate_cross_tenant_access` (User B calling GET/PATCH/DELETE on User A's series returns `404`).

- [ ] **Step 2: Run tests to verify failure**
  Run: `just test-file app/capabilities/writing/tests/test_series_api.py`
  Expected: FAIL (`404`/`405` on GET/PATCH/DELETE `/api/writing/series/{id}`, missing `series_id` on `NovelRead`).

- [ ] **Step 3: Implement Kernel model changes, Alembic migration, and Writing backend lifecycle**
  - Add `description: Mapped[str | None] = mapped_column(Text)` and `updated_at: Mapped[datetime]` to `app/kernel/contracts/series.py:12-39`.
  - Add partial unique index `uq_novels_series_volume` to `Novel.__table_args__` in `app/kernel/contracts/novel.py` (Decision 4 = A).
  - Draft and review Alembic revision from head `bed4cdecd2b1` via `just db-revision "series lifecycle and volume order"`: add `series.description`, `series.updated_at` (backfill from `created_at` then `NOT NULL`), deduplicate any legacy `(series_id, series_volume)` collisions by keeping earliest `created_at` and nulling later duplicates, create `uq_novels_series_volume`, raise `RuntimeError` in `downgrade()`.
  - Extend `SeriesRepository` (`writing/series_repository.py`) with `get_with_volumes(series_id)`, `update(series, *, title, description)`, `delete(series)` and volume count aggregate — all via `self.query()` (Rule 4).
  - Update the writing service (`writing/novels.py`): expose `series_id` in `NovelRead`, catch `UNIQUE_VIOLATION` on `uq_novels_series_volume` → `DuplicateSeriesVolumeError`, add `get_series(series_id) -> SeriesDetailRead`, `update_series(series_id, payload) -> SeriesRead` (skip duplicate conflict when `found.id == series_id`), and `delete_series(series_id, payload) -> None` (explicitly clears `series_volume = None` on unlinked novels in the same transaction so no orphaned volume numbers remain when `series_id` becomes `NULL`!).
  - Add `GET/PATCH/DELETE /api/writing/series/{series_id}` to `app/capabilities/writing/novels_routes.py` (mounted by the `router.py` facade) and schemas to `app/capabilities/writing/schemas.py`.

- [ ] **Step 4: Run backend & migration tests to verify pass**
  Run: `just test-file app/kernel/db/tests/test_migrations.py && just test-file app/capabilities/writing/tests/test_series.py && just test-file app/capabilities/writing/tests/test_series_api.py && just test-file app/kernel/tests/test_user_scoping_rule.py`
  Expected: PASS (0 failures, 0 new `ADMITTED_COMPARISONS`).

- [ ] **Step 5: Regenerate OpenAPI/routes/i18n and write failing frontend unit tests**
  - Run `just generate` so `web/lib/api/schema.d.ts` exposes `SeriesDetailRead`, `NovelRead.series_id`, and the new series endpoints.
  - In `app/capabilities/writing/web/BookSettings.test.tsx`, update fixtures to include `series_id` and add `test_book_settings_binds_by_series_id_across_rename` (verifies `seriesIdForTitle` is gone and link link-to-series navigates to `/series/$seriesId`).
  - Create `app/capabilities/writing/web/SeriesCanvasPage.test.tsx`: tests empty-series state (0 volumes), ordered volume list, inline title/description save, duplicate title `409` error feedback, duplicate volume `409` error feedback, unlink volume, and delete series flow.
  - Run `pnpm --dir web vitest run app/capabilities/writing/web/SeriesCanvasPage.test.tsx app/capabilities/writing/web/BookSettings.test.tsx` → Expected: FAIL.

- [ ] **Step 6: Implement frontend Series Canvas, retire `seriesIdForTitle`, wire Shelf/BookSettings links & `de/en/fr` i18n**
  - Remove `seriesIdForTitle` from `app/capabilities/writing/web/bookSettings.ts` and bind `BookSettings.tsx` directly to `novel.series_id`; add "Open series" link to `/series/$seriesId` when linked.
  - Add `useSeriesDetailQuery`, `useUpdateSeries`, `useDeleteSeries` in `app/capabilities/writing/web/workspace.ts` (invalidating `["series"]`, `["series", seriesId]`, and `["novels"]`).
  - Make series badge on `ShelfHero.tsx` and `ShelfBookCard.tsx` link to `/series/$seriesId` when `novel.series_id != null`.
  - Implement `app/capabilities/writing/web/SeriesCanvasPage.tsx` (token utilities only, no hard-coded colors, no fake Wave 3.8 placeholders): series header (editable title + description), ordered volumes section (status, word progress, volume number editor, unlink, open workspace), placeholder slot for shared canon summary (populated in Task 3) and series prompt/voice section (populated in Task 5), and delete series confirmation dialog.
  - Register `seriesRoute` (`/series/$seriesId`, Setup-gated, NO nav rail entry) in `app/capabilities/writing/web/routes.tsx`.
  - Add sorted keys to `app/capabilities/writing/web/i18n/{de,en,fr}.json` and help entry `app/capabilities/writing/web/help/en/series.md`; run `just generate`.

- [ ] **Step 7: Write & run Playwright E2E leg for Task 1**
  - Create `app/capabilities/writing/e2e/test_series_e2e.py` (following `test_shelf_e2e.py` API-seeding + `assert_accessible` conventions):
    - `test_series_canvas_lifecycle_and_volume_ordering`: creates series + two novels via API, links Vol 1 & Vol 2, navigates from Shelf to `/series/$seriesId`, renames series & updates description, verifies reload persistence, attempts duplicate volume number (`409` error surfaced), deletes empty-canon series and confirms both novels remain standalone on Shelf with `series_id = None` and `series_volume = None`, runs `assert_accessible`.
  - Run: `just check && just check-generated && pnpm --dir web vitest run app/capabilities/writing/web/ && just test-e2e-file app/capabilities/writing/e2e/test_series_e2e.py && just test-e2e-file app/capabilities/writing/e2e/test_shelf_e2e.py`
  - Expected: PASS.

- [ ] **Step 8: Commit Task 1 (after green task review)**
  ```bash
  git add app/kernel/contracts/series.py app/kernel/contracts/novel.py app/kernel/db/migrations/versions/ app/kernel/db/tests/test_migrations.py app/capabilities/writing/ app/generated/ web/lib/generated/ web/lib/api/ docs/user/
  git commit -m "feat(writing): add series lifecycle contract and shelf-adjacent overview canvas" \
    -m "User-visible: Authors can open, rename, describe, reorder volumes in, and safely delete a series from a dedicated shelf-adjacent overview page." \
    --trailer "Assisted-by: OpenCode (<model>)"
  ```

---

### Task 2: Two-Tier Canon Schema (`entities` XOR Ownership + Volume Overlays) & Kernel `EffectiveCanonRepository`

**Seam:** Upgrade Kernel `Entity` to XOR ownership (`novel_id` XOR `series_id`) with typed `overrides_entity_id` overlays and `ON DELETE RESTRICT` on `series_id`, create `app/kernel/canon.py` (`EffectiveCanonRepository`), and wire safe canon-aware `DELETE /api/writing/series/{id}` plus refuse-first novel-unlink blocker checks — without any cross-capability imports.

**Files:**
- Modify: `app/kernel/contracts/knowledge.py:47-93`
- Create: `app/kernel/db/migrations/versions/<rev>_entities_support_series_canon_and_overlays.py`
- Modify: `app/kernel/db/tests/test_migrations.py`
- Create: `app/kernel/canon.py`
- Create: `app/kernel/tests/test_canon.py`
- Modify: `app/capabilities/writing/novels.py` (wire `EffectiveCanonRepository` into `get_series`, `list_series`, `delete_series`, and `update_novel` unlink blocker refusal; `service.py` is a facade)
- Modify: `app/capabilities/writing/tests/test_series_api.py`

**Interfaces:**
- **Consumes:** Task 1's `Series`, `SeriesService.delete_series`, `SeriesCanonConflictError`, `ScopedRepository` (`app/kernel/db/base.py:44-69`).
- **Produces:**
  - `Entity` columns in `app/kernel/contracts/knowledge.py`: `novel_id: Mapped[UUID | None]` (`FK("novels.id", ondelete="CASCADE")`, `index=True`), `series_id: Mapped[UUID | None]` (`FK("series.id", ondelete="RESTRICT")`, `index=True`), `overrides_entity_id: Mapped[UUID | None]` (`FK("entities.id", ondelete="SET NULL")`, `index=True`), CHECK constraints `ck_entities_exact_owner`, `ck_entities_override_is_novel_scoped`, `ck_entities_no_self_override`, partial unique index `uq_entities_one_override_per_novel_canon`.
  - `app/kernel/canon.py`:
    - `CanonScope = Literal["series", "volume"]`
    - `EffectiveEntity(entity: Entity, scope: CanonScope, overridden_canon_id: UUID | None)` (frozen dataclass)
    - `EffectiveCanonRepository(ScopedRepository[Entity])`:
      - `async def list_for_novel(self, novel_id: UUID, *, include_overridden: bool = False) -> list[EffectiveEntity]`
      - `async def list_for_series(self, series_id: UUID) -> list[Entity]`
      - `async def count_for_series(self, series_id: UUID) -> int`
      - `async def get_series(self, series_id: UUID) -> Series | None` (user-scoped series read for `knowledge`/`prompts` `404`s — distinguishes owned-but-empty from unowned)
      - `async def series_canon_blockers(self, series_id: UUID, target_novel_id: UUID) -> CanonBlockers` (other volumes' overlays + cross-volume relations a bulk demote would orphan, as (volume id, count) pairs)
      - `async def demote_all_series_canon(self, series_id: UUID, target_novel_id: UUID) -> int` (refuses while `series_canon_blockers` is non-empty; never silently clears another volume's overlay/edges)
      - `async def delete_all_series_canon(self, series_id: UUID) -> int`
      - `async def novel_unlink_blockers(self, novel_id: UUID, old_series_id: UUID) -> CanonBlockers` (this novel's overlays on `old_series_id` canon + its relations to that canon; `update_novel` returns `409` listing them and changes nothing while non-empty)

- [ ] **Step 1: Write failing migration, Kernel canon, and safe-delete tests**
  - In `app/kernel/db/tests/test_migrations.py`, add `test_entities_series_canon_constraints_and_no_downgrade`: verifies XOR constraint rejects both-NULL and both-set, `ck_entities_override_is_novel_scoped` rejects series-owned override, `ck_entities_no_self_override` rejects self-override, `uq_entities_one_override_per_novel_canon` rejects duplicate overlay in the same novel, `ON DELETE RESTRICT` blocks raw `DELETE FROM series` while canon exists, and `downgrade()` raises `RuntimeError`.
  - Create `app/kernel/tests/test_canon.py`:
    - `test_effective_canon_merges_series_and_volume_with_overlay_shadowing`: Vol 1 sees base series canon; Vol 2 with an overlay sees its overlay instead of base canon (`include_overridden=False`) and sees both when `include_overridden=True`.
    - `test_standalone_novel_sees_only_its_own_entities`.
    - `test_novel_unlink_refused_409_while_overlays_or_relations_exist_and_proceeds_once_cleared` (nothing mutated on refusal).
    - `test_get_series_distinguishes_owned_empty_from_unowned` (owned series with 0 canon → row returned; other user's series → `None`).
    - `test_effective_canon_isolates_users`: User B cannot read or mutate User A's series canon.
  - In `app/capabilities/writing/tests/test_series_api.py`, add:
    - `test_delete_series_with_canon_requires_explicit_action`: `DELETE` without `canon_action` returns `409` with `canon_count == 1`; `canon_action="demote"` with invalid `demote_to_novel_id` returns `422`; `canon_action="demote"` while a Vol 2 overlay references the canon returns `409` with `blockers` (Vol 2's id + overlay count) and mutates nothing; once the overlay is cleared, `canon_action="demote"` with a valid member novel moves canon into that novel and deletes the series (`204`); `canon_action="delete"` deletes series + canon (`204`, overlays keep their content as standalone volume entities) while novels stay standalone.

- [ ] **Step 2: Run tests to verify failure**
  Run: `just test-file app/kernel/tests/test_canon.py`
  Expected: FAIL (`ModuleNotFoundError: No module named 'app.kernel.canon'`).

- [ ] **Step 3: Implement `Entity` schema update, Alembic migration, `app/kernel/canon.py`, and Writing delete/unlink wiring**
  - Update `Entity` in `app/kernel/contracts/knowledge.py:47-93` with nullable `novel_id`, `series_id` (`ondelete="RESTRICT"`), `overrides_entity_id`, the three CHECK constraints, and `uq_entities_one_override_per_novel_canon`.
  - Draft and review forward-only Alembic migration via `just db-revision "entities support series canon and overlays"` (chain from Task 1's revision; `downgrade()` raises `RuntimeError`).
  - Implement `app/kernel/canon.py` inheriting `ScopedRepository[Entity]` (Rule 4 — zero bare `user_id` comparisons outside `ScopedRepository`).
  - Update the writing service (`app/capabilities/writing/novels.py`) to instantiate `EffectiveCanonRepository(session, user_id)`:
    - Populate real `canon_count` in `SeriesRead` / `SeriesDetailRead`.
    - In `delete_series`: if `canon_count > 0`, require valid `canon_action` (`"demote"` with `demote_to_novel_id` verified to belong to this series → call `demote_all_series_canon`, or `"delete"` → call `delete_all_series_canon`) before deleting the series row, all inside one transaction.
    - In `update_novel`: when `old_series_id is not None and new_series_id != old_series_id`, compute `novel_unlink_blockers(novel.id, old_series_id)`; while non-empty return `409` listing blocker volumes/counts and change nothing, otherwise unlink in the same transaction. (Unlink handling lives in `writing/novels.py:update_novel` since the capability split.)
  - Audit Pyright types across `app/` for `Entity.novel_id: UUID | None` so `just check` stays 100% green.

- [ ] **Step 4: Run verification tests**
  Run: `just check && just test-file app/kernel/db/tests/test_migrations.py && just test-file app/kernel/tests/test_canon.py && just test-file app/kernel/tests/test_user_scoping_rule.py && just test-file app/capabilities/writing/tests/test_series_api.py && just test-e2e-file app/capabilities/writing/e2e/test_series_e2e.py`
  Expected: PASS.

- [ ] **Step 5: Commit Task 2 (after green task review)**
  ```bash
  git add app/kernel/contracts/knowledge.py app/kernel/canon.py app/kernel/db/migrations/versions/ app/kernel/db/tests/test_migrations.py app/kernel/tests/test_canon.py app/capabilities/writing/
  git commit -m "refactor(kernel): add two-tier series canon schema and EffectiveCanonRepository" \
    --trailer "Assisted-by: OpenCode (<model>)"
  ```

---

### Task 3: Shared Series Canon API, Promote / Demote / Override & Knowledge + Canvas UI

**Seam:** Expose Series Canon endpoints in `knowledge` (list/create series canon, promote novel entity → series canon, demote series canon → novel with `409` cross-volume reference guard, create volume overlay, enforce cross-scope relation invariants), surface `Series Canon` / `Volume Overlay` badges and actions in Dossiers, Lore Graph, and `SeriesCanvasPage` (via OpenAPI client only, Rule 1), and prove the entire cross-volume workflow in `test_series_canon_e2e.py`. Closes `#418`.

**Files:**
- Modify: `app/capabilities/knowledge/repository.py:180-478`
- Modify: `app/capabilities/knowledge/entities.py` (service-level reads incl. suggestion-accept at `:178`) and `relations.py`; `service.py` is now a facade
- Modify: `app/capabilities/knowledge/schemas.py`
- Modify: `app/capabilities/knowledge/entities_routes.py` and `relations_routes.py` (mounted by the `router.py` facade)
- Modify: `app/capabilities/knowledge/web/DossiersPage.tsx` (and associated hooks/components under `app/capabilities/knowledge/web/`)
- Modify: `app/capabilities/knowledge/web/LoreGraphPage.tsx`
- Modify: `app/capabilities/knowledge/web/i18n/{de,en,fr}.json`
- Modify: `app/capabilities/writing/web/SeriesCanvasPage.tsx` (populate shared canon list via OpenAPI client + safe delete-with-canon modal choice)
- Modify: `app/capabilities/writing/web/i18n/{de,en,fr}.json`
- Test: `app/capabilities/knowledge/tests/test_series_canon.py`, `app/capabilities/knowledge/web/DossiersPage.test.tsx`, `app/capabilities/writing/web/SeriesCanvasPage.test.tsx`, `app/capabilities/knowledge/e2e/test_series_canon_e2e.py`

**Interfaces:**
- **Consumes:** Task 2's `EffectiveCanonRepository`, `EffectiveEntity`, `Entity(series_id, overrides_entity_id)`, Task 1's `SeriesCanvasPage` & `DELETE /api/writing/series/{id}`.
- **Produces:**
  - `EntityRead` fields: `scope: Literal["series", "volume"]`, `novel_id: UUID | None`, `series_id: UUID | None`, `overrides_entity_id: UUID | None`.
  - Endpoints in `app/capabilities/knowledge/entities_routes.py` / `relations_routes.py` (mounted by the `router.py` facade):
    - `GET /api/knowledge/series/{series_id}/entities` → `list[EntityRead]`
    - `POST /api/knowledge/series/{series_id}/entities` (`EntityCreate`) → `201 EntityRead`
    - `POST /api/knowledge/entities/{entity_id}/promote` → `200 EntityRead` (`404`, `409` if novel standalone / already canon / overlay conflict)
    - `POST /api/knowledge/entities/{entity_id}/demote` (`EntityDemoteRequest(target_novel_id: UUID)`) → `200 EntityRead` (`404`, `409` with referencing volume IDs/count if other volumes link or override it, `422` if `target_novel_id` not in same series)
    - `POST /api/knowledge/novels/{novel_id}/entities/{canon_entity_id}/override` (`EntityOverrideCreate`) → `201 EntityRead` (`404`, `409` if already overridden or novel not in canon's series)
  - Updated `GET /api/knowledge/novels/{novel_id}/entities` and graph read endpoints returning effective canon (volume + non-shadowed series canon) with `scope` and `overrides_entity_id`.

- [ ] **Step 1: Write failing Knowledge Series Canon backend tests**
  - Create `app/capabilities/knowledge/tests/test_series_canon.py`:
    - `test_create_and_list_series_canon_visible_in_all_member_volumes`: creates canon entity on series; asserts both Vol 1 and Vol 2 entity/graph endpoints return it with `scope == "series"`, while an unrelated standalone novel does not.
    - `test_promote_volume_entity_to_series_canon_and_reject_standalone`: promotes Vol 1 entity → `novel_id=None, series_id=series.id, scope="series"`; promoting a standalone novel's entity returns `409`.
    - `test_override_canon_for_volume_shadows_only_that_volume`: Vol 2 creates overlay on Series Canon entity → Vol 2 effective list shows overlay (`scope="volume", overrides_entity_id=canon.id`), Vol 1 still shows base canon; duplicate overlay returns `409`.
    - `test_demote_blocked_409_when_other_volume_overrides_or_links_canon`: demoting to Vol 1 fails `409` while Vol 2 has an overlay or relation pointing to the canon entity; succeeds `200` once Vol 2 references are cleared.
    - `test_relation_scope_invariant_blocks_cross_series_links`: linking a Vol 1 entity to a Series Canon entity succeeds; linking two entities from unrelated novels/series returns `422`.
    - `test_ai_extraction_suggestions_stay_volume_scoped`: accepting an extraction suggestion creates a `scope="volume"` entity, never auto-promoting to Series Canon (Rule 6).
    - `test_suggestion_accept_resolves_series_canon_relation_target`: accepting an extraction suggestion whose proposed relation targets a Series Canon entity resolves that target (`knowledge/entities.py:178` read site now uses effective canon) instead of skipping it.
    - `test_series_entities_distinguish_owned_empty_from_unowned`: `GET /api/knowledge/series/{owned_empty}/entities` returns `[]`; the same call for User A's series as User B returns `404` (via kernel `get_series`).
    - `test_series_canon_endpoints_isolate_cross_tenant_access` (User B gets `404` on all new routes).

- [ ] **Step 2: Run tests to verify failure**
  Run: `just test-file app/capabilities/knowledge/tests/test_series_canon.py`
  Expected: FAIL (`404` on series canon endpoints).

- [ ] **Step 3: Implement Knowledge Series Canon repository, service, schemas, and router**
  - Update `app/capabilities/knowledge/repository.py`, `entities.py`, and `relations.py` to delegate effective-entity reads to `EffectiveCanonRepository(session, user_id)` (`app/kernel/canon.py`) — zero imports from `app/capabilities/writing/` (Rule 1). This covers suggestion-accept relation targets (`knowledge/entities.py:178`); the live preview read site (`knowledge/prompts.py:342`) follows in Task 4.
  - Add scope-compatibility validation on `EntityRelation` creation (`_assert_relation_scope_compatible`).
  - Implement `list_series_entities`, `create_series_entity`, `promote_entity`, `demote_entity`, and `create_volume_overlay` in `KnowledgeService`, ensuring single-transaction atomicity (Rule 3) and `ScopedRepository` ownership checks (Rule 4). Every series-scoped entry point first resolves ownership via `EffectiveCanonRepository.get_series` (`404` unowned, `[]` owned-but-empty) — never via a `writing` import.
  - Expose endpoints in `app/capabilities/knowledge/entities_routes.py` / `relations_routes.py` and update `EntityRead` in `schemas.py`; run `just generate`.

- [ ] **Step 4: Run backend tests to verify pass**
  Run: `just test-file app/capabilities/knowledge/tests/test_series_canon.py && just test-file app/capabilities/knowledge/tests/ && just test-file app/kernel/tests/test_user_scoping_rule.py`
  Expected: PASS (all existing single-novel knowledge tests remain green!).

- [ ] **Step 5: Write failing frontend unit tests & implement UI in Knowledge + Series Canvas**
  - Add unit tests in `DossiersPage.test.tsx` (renders `Series Canon` & `Volume Overlay` badges; shows Promote on volume entity when novel is in a series and hides it on standalone novels; shows Customize/Override & Demote on series canon; surfaces `409` demote conflict message) and `SeriesCanvasPage.test.tsx` (lists shared canon entities fetched via OpenAPI client; shows safe delete modal with demote-to-volume vs delete-canon options when `canon_count > 0`).
  - Implement UI updates in `app/capabilities/knowledge/web/DossiersPage.tsx`, `LoreGraphPage.tsx`, and `app/capabilities/writing/web/SeriesCanvasPage.tsx` (note: `SeriesCanvasPage.tsx` uses `@shell/lib/api/client.ts` only — NEVER imports from `app/capabilities/knowledge/web/`!).
  - Add sorted keys to `de/en/fr` i18n catalogs in both `knowledge` and `writing`; run `just generate`.

- [ ] **Step 6: Write & run Playwright E2E leg for Task 3**
  - Create `app/capabilities/knowledge/e2e/test_series_canon_e2e.py`:
    - `test_shared_series_canon_promote_override_demote_and_safe_delete`: seeds Series + Vol 1 + Vol 2 via API → creates character entity in Vol 1 Dossiers → promotes to Series Canon → opens Vol 2 Dossiers and Lore Graph, asserts entity appears with `Series Canon` badge → creates Vol 2 overlay with modified dossier text → asserts Vol 1 still displays original canon while Vol 2 displays overlay → attempts demote to Vol 1 while Vol 2 overlay exists and asserts `409` conflict banner → navigates to `/series/$seriesId`, attempts series delete with `demote_to_novel_id = Vol 1` and asserts `409` with blockers (nothing mutated) → removes the Vol 2 overlay → deletes series choosing `demote_to_novel_id = Vol 1` → verifies series gone, both books standalone, and canon entity preserved in Vol 1 → runs `assert_accessible`.
  - Run: `just check && just check-generated && pnpm --dir web vitest run app/capabilities/knowledge/web/ app/capabilities/writing/web/ && just test-e2e-file app/capabilities/knowledge/e2e/test_series_canon_e2e.py && just test-e2e-file app/capabilities/knowledge/e2e/test_dossiers_e2e.py && just test-e2e-file app/capabilities/knowledge/e2e/test_graph_e2e.py`
  - Expected: PASS.

- [ ] **Step 7: Commit Task 3 (after green task review)**
  ```bash
  git add app/capabilities/knowledge/ app/capabilities/writing/web/ app/generated/ web/lib/generated/ web/lib/api/
  git commit -m "feat(knowledge): share series canon across volumes with promote, demote, and overlays" \
    -m "User-visible: Series canon entities are shared across all volumes in Dossiers and Lore Graph, with explicit promote, demote, volume overlay, and safe series-delete preservation." \
    -m "Closes #418" \
    --trailer "Assisted-by: OpenCode (<model>)"
  ```

---

### Task 4: Cross-Volume Generation Context & Series-Aware Consistency Check

**Seam:** Wire `EffectiveCanonRepository` into `writing.continuation` (plus deterministic prior-volume blurbs per Decision 5 = A) and into `knowledge.check-consistency` (preserving `AnalysisRun` + `SourceVersion` + `EvidenceSpan` under Rules 6–7 and deterministic budget caps), and prove both through real UI/API/DB under `NARRE_ALLOW_FAKE=1`.

**Files:**
- Modify: `app/capabilities/writing/continuation.py:21`
- Modify: `app/capabilities/writing/prompts.py` (pure builder `continuation_prompt` at `:335`)
- Modify: `app/capabilities/writing/novel_repository.py` (add `prior_volume_blurbs(series_id, before_volume)`)
- Modify: `app/capabilities/knowledge/consistency.py:126` (`jobs.py` is a slim facade re-exporting it)
- Modify: `app/capabilities/knowledge/prompts.py:46-175,335-360` (grounding cap + live-preview read site at `:342`)
- Create: `app/capabilities/writing/tests/test_continuation_series.py`
- Create: `app/capabilities/knowledge/tests/test_series_consistency.py`
- Modify: `app/capabilities/knowledge/e2e/test_series_canon_e2e.py` (add cross-volume continuation + consistency E2E test)

**Interfaces:**
- **Consumes:** Task 2's `EffectiveCanonRepository` (`list_for_novel`), `EffectiveEntity`, `app/kernel/context.py:29-80` (`allocate`, `ContextBudgets`), `app/capabilities/knowledge/evidence.py` (`materialise_scenes`, `start_run`, `finish_run`, `attach_evidence`).
- **Produces:**
  - `NovelRepository.prior_volume_blurbs(series_id: UUID, before_volume: int) -> list[tuple[int, str, str]]` (returns `(series_volume, title, blurb)` ordered descending by `series_volume` for volumes with non-empty blurb, scoped by `user_id`).
  - Updated `_entities_block` in `writing/prompts.py` labeling `Series Canon` vs `Volume` entries and bounded `_prior_volumes_block` capped to `<= 30%` of `recent_chapters` budget (Decision 5 = A).
  - Deterministic `CANON_GROUNDING_LIMIT` helper in `knowledge/prompts.py` prioritizing volume entities + batch-mentioned series canon entities so `BODY_LIMIT = 20_000` is never exceeded.

- [ ] **Step 1: Write failing backend integration tests for cross-volume generation & consistency**
  - Create `app/capabilities/writing/tests/test_continuation_series.py`:
    - `test_continuation_prompt_includes_series_canon_mentioned_in_tail`: Vol 2 scene mentions Series Canon character → prompt includes `[Series Canon]` dossier within `referenced_entities` budget.
    - `test_continuation_prompt_uses_volume_overlay_instead_of_base_canon`: Vol 2 overlay text replaces base canon text in Vol 2 prompt; Vol 1 still receives base canon text.
    - `test_continuation_prompt_includes_prior_volume_blurbs_and_excludes_later_volumes` (Decision 5 = A): Vol 2 receives Vol 1 blurb, NOT Vol 3 blurb; standalone novel unchanged.
    - `test_continuation_prompt_handles_50_canon_entities_and_huge_blurbs_without_budget_error`: verifies no `PromptRenderError(reason="budget")` under heavy canon/blurb load.
  - Create `app/capabilities/knowledge/tests/test_series_consistency.py`:
    - `test_consistency_job_grounds_on_effective_series_canon_and_records_evidence`: runs `check_consistency` on Vol 2 with fake LLM → verifies prompt grounding includes Vol 1's promoted Series Canon + Vol 2's overlays (not shadowed base canon), records `AnalysisRun` (`prompt_version`, `schema_version`), `SourceVersion`, `ConsistencyFinding`, and `EvidenceSpan`.
    - `test_consistency_job_caps_large_series_canon_deterministically`: 60 series canon entities never break `BODY_LIMIT = 20_000`; volume entities and batch-mentioned canon entities are kept first.
    - `test_live_consistency_preview_includes_series_canon`: the live preview (`knowledge/prompts.py:342`) grounds on effective canon (Series Canon + overlays), not novel-only entities.

- [ ] **Step 2: Run tests to verify failure**
  Run: `just test-file app/capabilities/writing/tests/test_continuation_series.py && just test-file app/capabilities/knowledge/tests/test_series_consistency.py`
  Expected: FAIL (Series Canon absent from continuation prompt and consistency grounding).

- [ ] **Step 3: Implement cross-volume context & consistency wiring**
  - In `app/capabilities/writing/continuation.py:continuation_prompt`: replace `self.entities.list_for_novel(chapter.novel_id)` with `EffectiveCanonRepository(self.session, self.user_id).list_for_novel(chapter.novel_id)`; fetch `prior_volume_blurbs` when `novel.series_id is not None and novel.series_volume is not None` (Decision 5 = A).
  - In `app/capabilities/writing/prompts.py`: pass `EffectiveEntity` scope labels into `_entities_block` and add bounded prior-volume blurbs into `predecessors_section` (strictly capped to ≤ 30% of `recent_chapters`, leaving ≥ 70% for same-novel predecessors; zero change for standalone novels).
  - In `app/capabilities/knowledge/consistency.py:check_consistency`: switch `EntityRepository.list_for_novel(novel_id)` to `EffectiveCanonRepository(session, job.user_id).list_for_novel(novel_id)` and use deterministic `CANON_GROUNDING_LIMIT` ranking in `knowledge/prompts.py:consistency_variables`. Existing `start_run` / `finish_run` / `attach_evidence` automatically hashes the updated prompt into a new `prompt_version` (Rule 7).
  - In `app/capabilities/knowledge/prompts.py` live preview (~`:342`): replace `EntityRepository(...).list_for_novel(novel.id)` with `EffectiveCanonRepository(...).list_for_novel(novel.id)` so the preview grounds on the same effective canon as the job.

- [ ] **Step 4: Run backend integration tests**
  Run: `just test-file app/capabilities/writing/tests/test_continuation_series.py && just test-file app/capabilities/knowledge/tests/test_series_consistency.py && just test-file app/capabilities/writing/tests/ && just test-file app/capabilities/knowledge/tests/`
  Expected: PASS.

- [ ] **Step 5: Extend Playwright E2E leg and run with `NARRE_ALLOW_FAKE=1`**
  - Add `test_cross_volume_continuation_and_consistency_check_against_series_canon` to `app/capabilities/knowledge/e2e/test_series_canon_e2e.py`:
    - Promotes entity in Vol 1 → writes scene in Vol 2 referencing that canon entity → triggers continuation stream in Vol 2 workspace (proves 200 stream completes against real backend + DB with series canon) → opens Vol 2 Knowledge dock, runs Consistency Check (`POST /api/knowledge/consistency/{vol2_id}`), waits for job completion, asserts `analysis_runs` row exists with non-empty `prompt_version` & `schema_version` and findings + evidence render in UI → runs `assert_accessible`.
  - Run: `just check && just test-e2e-file app/capabilities/knowledge/e2e/test_series_canon_e2e.py && just test-e2e-file app/capabilities/writing/e2e/test_continuation_e2e.py`
  - Expected: PASS.

- [ ] **Step 6: Commit Task 4 (after green task review)**
  ```bash
  git add app/capabilities/writing/ app/capabilities/knowledge/
  git commit -m "feat(writing): wire shared series canon into continuation context and consistency checks" \
    -m "User-visible: Writing continuation and consistency checks automatically include shared series canon, volume overlays, and earlier volume blurbs." \
    --trailer "Assisted-by: OpenCode (<model>)"
  ```

---

### Task 5: Series Voice & Prompt Inheritance Seam (3-Tier `PromptTemplate` + `Novel.inherit_series_voice` + Contract 2.3 Seam)

**Seam:** Add the series scope tier to Kernel `PromptTemplate` (`novel → series → global → bundled`), add `Novel.inherit_series_voice` (`default=True`), bind Contract 2.3's `VoiceProfile` if merged (Decision 2 = A) or expose the clean series prompt/voice inheritance surface without throwaway schema (Decision 2 = B), update `SeriesCanvasPage`, `BookSettings`, and `prompts` API, update `docs/features/INDEX.md` if applicable, and extend `test_series_e2e.py`.

**Files:**
- Modify: `app/kernel/prompts/models.py:34-184`
- Modify: `app/kernel/prompts/rendering.py:366-470`
- Modify: `app/kernel/prompts/fingerprint.py` (`prompt_sources`/`prompt_fingerprint`/`_closure_pairs` gain optional `series_id` so series overrides are covered by `AnalysisRun.prompt_version` — Rule 7)
- Modify: `app/kernel/contracts/novel.py` (`inherit_series_voice: Mapped[bool]`)
- *(If Decision 2 = A and Contract 2.3 is merged)* Modify: `app/kernel/contracts/series.py` / Contract 2.3 `voice_profile` model to bind `series_id`
- Create: `app/kernel/db/migrations/versions/<rev>_series_prompt_tier_and_voice_inheritance.py`
- Modify: `app/kernel/db/tests/test_migrations.py`
- Modify: `app/capabilities/prompts/{service,schemas,router}.py` (no repository module exists there; `PromptTemplateRepository` lives in `app/kernel/prompts/models.py`)
- Modify: `app/capabilities/writing/{schemas,continuation,metadata,novels}.py` (`inherit_series_voice` passthrough + passing `series_id` to `render(...)` when `inherit_series_voice=True`)
- Modify: `app/capabilities/writing/web/BookSettings.tsx` (add `inherit_series_voice` toggle in section 4)
- Modify: `app/capabilities/writing/web/SeriesCanvasPage.tsx` (add series prompt/voice inheritance panel via OpenAPI client)
- Modify: `app/capabilities/writing/web/i18n/{de,en,fr}.json`
- Modify: `app/capabilities/writing/web/help/en/book-settings.md` & `series.md` (only the `en` help source exists today)
- Create: `app/kernel/prompts/tests/test_series_prompt_scope.py`
- Modify: `app/capabilities/writing/e2e/test_series_e2e.py`

**Interfaces:**
- **Consumes:** Task 1's `Series`, `SeriesCanvasPage`, `BookSettings`; `PromptTemplate` & `render` (`app/kernel/prompts/{models,rendering}.py`); Contract 2.3 `VoiceProfile` (if Decision 2 = A).
- **Produces:**
  - `PromptTemplate.series_id: Mapped[UUID | None]` (`FK("series.id", ondelete="CASCADE")`, `index=True`), CHECK `ck_prompt_templates_at_most_one_scope`, partial unique indexes `uq_prompt_templates_one_global_per_key` (`novel_id IS NULL AND series_id IS NULL`) and `uq_prompt_templates_series_scope` (`series_id IS NOT NULL`).
  - `PromptTemplateRepository._row`/`effective`/`save`/`delete` all gain `series_id` (`app/kernel/prompts/models.py:79-184`); `effective(...) -> PromptTemplate | None` resolves `novel → series → global` (bundled is `render(...)`'s fallback when `effective()` returns `None`), and `save`'s global upsert `index_where` becomes `novel_id IS NULL AND series_id IS NULL` (`models.py:158`) with a series-scoped upsert arm against `uq_prompt_templates_series_scope`.
  - `prompt_sources`/`prompt_fingerprint` gain optional `series_id`, threaded from versioned callers (`knowledge/consistency.py:258-261`); the series tier applies to every key resolved with a series context.
  - `render(session, user_id, key, variables, *, novel_id=None, series_id=None, source=None, sources=None) -> str`.
  - `Novel.inherit_series_voice: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa.true())` exposed on `NovelRead` & `NovelUpdate`.
  - Series prompt override endpoints in `app/capabilities/prompts/router.py` (`GET/PUT/DELETE` scoped by `series_id`, checking series ownership via `ScopedRepository`, `404` for other users).

- [ ] **Step 1: Write failing Kernel prompt-tier, migration, and inheritance tests**
  - In `app/kernel/db/tests/test_migrations.py`, add `test_series_prompt_tier_constraints_and_no_downgrade`: verifies `ck_prompt_templates_at_most_one_scope` rejects setting both `novel_id` and `series_id`, partial unique indexes allow one series override + one novel override + one global override for the same `prompt_key`, `novels.inherit_series_voice` defaults to `True` on existing rows, and `downgrade()` raises `RuntimeError`.
  - Create `app/kernel/prompts/tests/test_series_prompt_scope.py`:
    - `test_effective_precedence_novel_over_series_over_global_over_bundled` (verifies exact 4-tier chain including `{% include %}` resolution within the same scope).
    - `test_novel_with_inherit_series_voice_false_skips_series_tier` (falls directly from novel override to global/bundled).
    - `test_series_prompt_scope_isolates_cross_tenant_access` (User B gets `404` on User A's `series_id`, via kernel `get_series`).
    - `test_series_override_is_covered_by_prompt_fingerprint` (a series override changes `prompt_fingerprint`/`prompt_version` for a versioned run; a global save after a series row exists still upserts the global scope, not the series row).

- [ ] **Step 2: Run tests to verify failure**
  Run: `just test-file app/kernel/prompts/tests/test_series_prompt_scope.py`
  Expected: FAIL (`TypeError: effective() got an unexpected keyword argument 'series_id'`).

- [ ] **Step 3: Implement schema, migration, series-tier prompt resolution, and API wiring**
  - Update `PromptTemplate` and `PromptTemplateRepository._row`/`effective`/`save`/`delete` (`app/kernel/prompts/models.py:79-184`), `render` (`app/kernel/prompts/rendering.py`), and the fingerprint walk (`app/kernel/prompts/fingerprint.py`) with `series_id` support, single-query precedence ordering, the corrected global `index_where`, and threading `series_id` through versioned callers (`knowledge/consistency.py:258-261`).
  - Add `inherit_series_voice` to `Novel` (`app/kernel/contracts/novel.py`) and (if Decision 2 = A and Contract 2.3 is merged) bind `Series` to Contract 2.3's `VoiceProfile`.
  - Draft and review forward-only Alembic migration via `just db-revision "series prompt tier and voice inheritance"`.
  - Wire `series_id` scope into `app/capabilities/prompts/{service,schemas,router}.py` (verifying `series_id` ownership via kernel `EffectiveCanonRepository.get_series` / `ScopedRepository` — Rule 4, zero new `ADMITTED_COMPARISONS`).
  - Wire `inherit_series_voice` in `app/capabilities/writing/{schemas,metadata,novels,continuation}.py` and pass `series_id=novel.series_id if novel.inherit_series_voice else None` into `render(...)` inside `continuation_prompt` (`continuation.py:21`).
  - Run `just generate`.

- [ ] **Step 4: Run backend & migration tests**
  Run: `just test-file app/kernel/db/tests/test_migrations.py && just test-file app/kernel/prompts/tests/test_series_prompt_scope.py && just test-file app/capabilities/prompts/tests/ && just test-file app/kernel/tests/test_user_scoping_rule.py`
  Expected: PASS.

- [ ] **Step 5: Implement UI controls, `de/en/fr` i18n, help updates (`web/help/en/`), and unit tests**
  - Add `inherit_series_voice` toggle to `BookSettings.tsx` section 4 (disabled when novel is standalone) with unit test coverage in `BookSettings.test.tsx`.
  - Add series prompt/voice override section to `SeriesCanvasPage.tsx` (save/reset series-level override for `writing.continuation`, plus Contract 2.3 voice selector if Decision 2 = A) with unit test coverage in `SeriesCanvasPage.test.tsx`.
  - Update sorted `de/en/fr` i18n catalogs and help docs (`book-settings.md`, `series.md`); run `just generate`.

- [ ] **Step 6: Extend Playwright E2E leg and run full contract verification gate**
  - Add `test_series_voice_and_prompt_inheritance_with_volume_opt_out` to `app/capabilities/writing/e2e/test_series_e2e.py`:
    - Sets series-level prompt override on `/series/$seriesId` → verifies Vol 2 inherits it in continuation/preview → sets novel-level override on Vol 1 and verifies Vol 1 wins → toggles `inherit_series_voice = false` in Vol 2 `BookSettings` and verifies Vol 2 skips the series override → runs `assert_accessible`.
  - Run full verification gate:
    - `just check`
    - `just check-generated`
    - `just test-docs`
    - `just test-file scripts/tests/test_generate_help.py`
    - `just test-file app/kernel/db/tests/test_migrations.py`
    - `just test-file app/kernel/tests/test_user_scoping_rule.py`
    - `pnpm --dir web vitest run`
    - `just build`
    - `just test-e2e-file app/capabilities/writing/e2e/test_series_e2e.py`
    - `just test-e2e-file app/capabilities/knowledge/e2e/test_series_canon_e2e.py`
    - `just verify`
  - Expected: ALL PASS.

- [ ] **Step 7: Commit Task 5 (after green task review)**
  ```bash
  git add app/kernel/ app/capabilities/prompts/ app/capabilities/writing/ app/generated/ web/lib/generated/ web/lib/api/ docs/user/
  git commit -m "feat(prompts): add series prompt tier and volume voice inheritance" \
    -m "User-visible: Series can define shared voice and prompt rules that member volumes inherit automatically, with per-volume override and opt-out controls." \
    --trailer "Assisted-by: OpenCode (<model>)"
  ```

---

## Final Contract Exit Checklist (Before PR Merge)

1. Confirm `just check`, `just check-generated`, `just test-docs`, `just verify` are all green with read output.
2. Confirm `app/kernel/tests/test_user_scoping_rule.py` has zero new `ADMITTED_COMPARISONS`.
3. Confirm `docs/superpowers/specs/2026-12-12-phase2-26-series-design.md` §10 claims C1–C8 each have recorded green evidence.
4. Confirm Phase 2 Exit Criterion (`ROADMAP.md:133-134`): Wave 3.2 (cross-volume voice drift) and Wave 3.8 (full Stitch Series Canvas) can build strictly on `Series`, `Entity(series_id/overrides_entity_id)`, `EffectiveCanonRepository`, and `PromptTemplate(series_id)` / `VoiceProfile` without adding a second canon/series subsystem.
5. One whole-branch review (Lane A) over the merged Tasks 1–5 diff against the spec and `docs/_shared/CONSTRAINTS.md` is green before merge — the per-task reviews do not substitute for it.
