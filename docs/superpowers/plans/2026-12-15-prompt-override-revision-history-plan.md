# Prompt Override Revision History Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prompt overrides gain an append-only revision history: every effective save stores a revision, and the settings editor can list, compare and restore revisions (restore creates a new revision, never mutates history).

**Architecture:** A new `prompt_revisions` table in the kernel (`app/kernel/prompts/`), keyed by scope values (`user_id`, `prompt_key`, `novel_id`) rather than by FK to the override row, so history survives override reset. `PromptTemplateRepository.save()` snapshots a revision in the same transaction when content changes; a migration backfills existing overrides as baseline revisions. The prompts capability adds list/compare/restore endpoints over a scoped revision repository, and the editor adds a history panel (Stitch-designed first) over new query hooks.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy async, Alembic, PostgreSQL; React + TanStack Query (capability-local web under `app/capabilities/prompts/web/`); pytest, Vitest, Playwright E2E.

**Spec:** `docs/superpowers/specs/2026-12-15-prompt-override-revision-history-design.md` (read it together with this plan; section numbers below cite it)

## Global Constraints

- Lane A (`AGENTS.md`): design doc (done, committed `82bd46703`), this plan, one implementer + one independent reviewer per task with explicitly named models, one whole-branch review, one new E2E leg, a Stitch round before frontend implementation.
- CONSTRAINTS rule 1: domain in `app/kernel/prompts/`, capability in `app/capabilities/prompts/`. Rule 3: no side effect beyond the request transaction — the caller commits, repositories never commit (`models.py:82-83`). Rule 4: every revision row carries `user_id`; all access via the user-scoped repository. Rule 5: user-visible strings only in capability i18n catalogs (`app/capabilities/prompts/web/i18n/{en,de,fr}.json`), key parity, sorted.
- `content_hash` = SHA-256 hex of the UTF-8 bytes of that revision's `content` alone — never the closure fingerprint from `fingerprint.py` (spec §2, §5).
- No FK from `prompt_revisions` to `prompt_templates`; no clear/retention/pruning anywhere; reset creates no revision (spec §2, §6).
- Migration: model + migration in the same commit; `downgrade()` raises `RuntimeError` (ADR-103 precedent); backfill in `upgrade()` (spec §5).
- Generated client regenerated with `just generate` in the API task; `just check` does **not** include `check-generated` — run `just check-generated` as its own gate (spec §9 corrected).
- Heavy gates only via `heavy-slot run "<label>" -- <command>`; exit 75 means blocked, report it, never run the gate directly (`AGENTS.md`).
- Commits: conventional; `feat(prompts)` commits carry a real one-line `User-visible:` body line; every agent commit ends with trailer `Assisted-by: OpenCode (<executor model>)` via `git commit --trailer`; no `--no-verify`, no force push; push after each green task group.

## Review Focus

The five failure inputs most likely to bite a user of this feature; each is pinned by a named test in its owning task:

1. **Restore after reset** — no override row exists for the scope; a reasonable user expects restore to recreate it. Pinned in Task 2 (API) and Task 3 (E2E leg).
2. **Another user's (or another scope's) revision id in compare/restore** — must read as not found / refused, never leak content or provenance. Pinned in Task 2 API tests.
3. **Restoring a now-invalid old text** (validation rules changed since) — refused with the named reason, current override untouched. Pinned in Task 2 API tests.
4. **Identical save or restore** — no duplicate revision, no error; history records changes only. Pinned in Task 1 (kernel) and Task 2 (restore no-op).
5. **Upgrade with existing global and novel overrides** — both backfill with correct scope, timestamp and hash; an empty database upgrades cleanly. Pinned in Task 1 migration test.

---

### Task 1: Revision table, migration/backfill, repository snapshot in `save()`

**Files:**
- Modify: `app/kernel/prompts/models.py` (new `PromptRevision` model + `PromptRevisionRepository`, `content_hash()` helper, `save()` snapshot, public `row()`)
- Create: `app/kernel/db/migrations/versions/<rev>_add_prompt_revisions.py` (via `just db-revision "add prompt revisions"`, then hand-edited)
- Test: `app/kernel/tests/test_prompts_repository.py`, `app/kernel/db/tests/test_migrations.py`

**Interfaces:**
- Consumes: existing `PromptTemplateRepository.save(prompt_key, content, novel_id)` (`models.py:131`); `ScopedRepository[PromptTemplate]` base (`app/kernel/db/base.py:44-69`, `__init__(session, user_id)`, `query()` user-scoped); migration helpers in `test_migrations.py` (`alembic_config(url):86`, `drop_every_table`, hardcoded predecessor pattern `:765`).
- Produces (Task 2 consumes verbatim):
  - `PromptRevision(UserOwned)`, `__tablename__ = "prompt_revisions"`, columns: `id` UUID PK default `uuid4`; `user_id` inherited; `novel_id` UUID|None FK `novels.id` ON DELETE CASCADE nullable; `prompt_key` String(80); `content` Text; `content_hash` String(64); `source` String(16); `restored_from` UUID|None FK `prompt_revisions.id` ON DELETE SET NULL; `created_at` DateTime(tz) default now(UTC). Index name via `NAMING_CONVENTION` (`base.py:10-16`): `ix_prompt_revisions_user_id_prompt_key_novel_id_created_at` on `(user_id, prompt_key, novel_id, created_at)`.
  - `def content_hash(content: str) -> str` in `models.py`: `hashlib.sha256(content.encode("utf-8")).hexdigest()`.
  - `class PromptRevisionRepository(ScopedRepository[PromptRevision])` with `model = PromptRevision`:
    - `async def record(self, prompt_key: str, content: str, novel_id: UUID | None, source: str, restored_from: UUID | None = None, created_at: datetime | None = None) -> PromptRevision` — computes hash via `content_hash()`, inserts, flushes, returns row; never commits.
    - `async def list_for(self, prompt_key: str, novel_id: UUID | None) -> list[PromptRevision]` — `novel_id IS NULL` when None else equality; order `created_at DESC, id DESC`.
    - `async def get(self, revision_id: UUID) -> PromptRevision | None` — user-scoped via `query()`.
  - `PromptTemplateRepository.save()` gains keyword-only `source: str = "save"`, `restored_from: UUID | None = None`; before the upsert it reads the exact-scope row (existing `_row(..., fresh=True)` path); after the upsert, if there was no row or its content differs, it records the revision through `PromptRevisionRepository(self.session, self.user_id)` in the same transaction. Identical content → upsert only, no revision.
  - `PromptTemplateRepository.row(prompt_key, novel_id) -> PromptTemplate | None` — public exact-scope read wrapping `_row(prompt_key, novel_id, fresh=True)` (Task 2 needs exact-scope presence, which `effective()` cannot tell from tier fallback).
  - Migration `<rev>_add_prompt_revisions.py`: `down_revision` = current head at implementation time (design verified `b9108c98649d`; re-verify). `upgrade()`: `op.create_table` mirroring the model (all names via `op.f(...)` per `NAMING_CONVENTION`), then backfill `INSERT INTO prompt_revisions ... SELECT` from `prompt_templates` with `source='backfill'`, `restored_from=NULL`, `created_at=updated_at`, hash over UTF-8 content (SQL `encode(sha256(convert_to(content, 'UTF8')), 'hex')` or Python-side rows — either, test pins equality with `content_hash()`); frozen SQL/values inlined, no application imports. `downgrade()` raises `RuntimeError` (precedent `a2a1bab7a298:108-118`).

- [ ] **Step 1: Write failing kernel tests** in `test_prompts_repository.py` (extend, following `two_users` fixture `:28` and `PROMPT_TEMPLATE_COLUMNS` pin `:235-250`):
  - `test_save_snapshots_a_revision_and_a_second_change_snapshots_another`: save "A" → `list_for` has 1 (`source=save`, hash == `content_hash("A")`); save "B" → 2, newest first, contents ["B", "A"].
  - `test_identical_save_creates_no_revision`: save "A" twice → still 1 revision.
  - `test_revision_rows_are_scoped_to_their_user_and_scope`: OTHER's repository `list_for` is empty; novel scope and global scope lists are independent.
  - `test_save_with_restore_source_records_provenance`: `save(..., source="restore", restored_from=<id>)` → newest revision has that source and `restored_from`.
  - Column pin: `PROMPT_REVISION_COLUMNS == {"id","user_id","novel_id","prompt_key","content","content_hash","source","restored_from","created_at"}` asserted against `Base.metadata.tables[PromptRevision.__tablename__]`.
- [ ] **Step 2: Run to verify failure**

Run: `just test-file app/kernel/tests/test_prompts_repository.py`
Expected: FAIL — `PromptRevision`/`content_hash` undefined (import error at collection).
- [ ] **Step 3: Write failing migration test** in `app/kernel/db/tests/test_migrations.py` following the provider-backfill pattern (`:765-909`): hardcoded `PROMPT_REVISIONS_PREDECESSOR` = head before this migration; `drop_every_table(url)`; upgrade to predecessor; raw-SQL seed one global and one novel `prompt_templates` row with known `updated_at`; upgrade to head; assert exactly 2 revisions, scopes correct, `source='backfill'`, `created_at` equals seeded `updated_at`, `content_hash` equals `hashlib.sha256(content.encode()).hexdigest()`; assert empty-database run also passes via the existing `test_empty_database_migrated_equals_the_models` gate (`:211-219`, no test change needed — it must simply stay green).
- [ ] **Step 4: Run to verify failure**

Run: `just test-file app/kernel/db/tests/test_migrations.py -k prompt_revisions`
Expected: FAIL — no such revision; table missing.
- [ ] **Step 5: Implement** the model, repository, `content_hash()`, `save()` snapshot and `row()` in `models.py`; create the migration with `just db-revision "add prompt revisions"` and hand-edit `upgrade()`/`downgrade()` per Interfaces (re-verify Alembic head first: `uv run alembic heads`).
- [ ] **Step 6: Run tests to verify pass**

Run: `just test-file app/kernel/tests/test_prompts_repository.py`
Run: `just test-file app/kernel/db/tests/test_migrations.py`
Expected: PASS, including the models-vs-history gate and the backfill test. Also re-run the existing atomic-save race test (`test_prompts_api.py::test_two_saves_racing_on_an_empty_scope_both_land`) since `save()` changed:
Run: `just test-file app/capabilities/prompts/tests/test_prompts_api.py`
Expected: PASS (no API behavior change yet).
- [ ] **Step 7: Commit**

```bash
git add app/kernel/prompts/models.py app/kernel/db/migrations/versions/<rev>_add_prompt_revisions.py app/kernel/tests/test_prompts_repository.py app/kernel/db/tests/test_migrations.py
git commit -m "feat(prompts): store a revision with every prompt override save" -m "User-visible: Saved prompt overrides now retain their previous texts as restorable revisions." --trailer "Assisted-by: OpenCode (<executor model>)"
```

---

### Task 2: Revisions API — list, compare, restore

**Files:**
- Modify: `app/capabilities/prompts/schemas.py`, `app/capabilities/prompts/service.py`, `app/capabilities/prompts/router.py`
- Regenerate: `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts` (via `just generate`)
- Test: `app/capabilities/prompts/tests/test_prompts_api.py`

**Interfaces:**
- Consumes (Task 1): `PromptRevisionRepository(session, user_id)` with `record/list_for/get`; `content_hash(content)`; `PromptTemplateRepository.row/save(..., source=, restored_from=)`; existing `PromptService.validate(key, content, novel_id)` (`service.py:216`), `PromptNotFoundError` (404, `:110`), `PromptRefusedError(reason, detail)` (`:116`, validates reason against `REFUSAL_REASONS + REASONS`), `_spec(key)` (404 for unknown key, `:179-184`), `_REFUSAL_RESPONSES`/`_NOT_FOUND_RESPONSES` (`router.py:76-84`).
- Produces (Task 3 consumes verbatim):
  - Schemas in `schemas.py` (plain `BaseModel`, matching file style):
    - `PromptRevisionSummary`: `id: UUID`, `prompt_key: str`, `novel_id: UUID | None`, `content_hash: str`, `source: Literal["save", "restore", "backfill"]`, `restored_from: UUID | None`, `created_at: datetime`, `is_active: bool`.
    - `PromptRevisionText(PromptRevisionSummary)`: + `content: str`.
    - `PromptRevisionCompare`: `first: PromptRevisionText`, `second: PromptRevisionText` (order mirrors the `from`/`to` parameters).
  - Service methods on `PromptService`:
    - `async def revisions(self, key: str, novel_id: UUID | None) -> list[PromptRevisionSummary]` — `_spec` check; `list_for`; `is_active` true only for the newest revision when `repo.row(key, novel_id)` exists and `content_hash(row.content)` equals that revision's hash.
    - `async def compare_revisions(self, key: str, from_id: UUID, to_id: UUID) -> PromptRevisionCompare` — `_spec` check; both via scoped `get`; unknown/other-user → `PromptNotFoundError`; different `prompt_key` than path or different `novel_id` between them, or `from_id == to_id` → `PromptRefusedError("revision-scope", ...)`; add `"revision-scope"` to `REFUSAL_REASONS` (`service.py:71`).
    - `async def restore_revision(self, key: str, revision_id: UUID) -> PromptDetail` — `_spec`; scoped `get` else 404; scope (`novel_id`) taken from the revision; `validate(key, revision.content, revision.novel_id)` (refusal propagates, nothing written); `repo.save(key, revision.content, revision.novel_id, source="restore", restored_from=revision.id)` (identical content → snapshot skipped by Task 1 logic = idempotent no-op); `session.commit()`; return fresh `detail(key, revision.novel_id)` — same shape/order as `save()` (`:310-322`).
  - Router endpoints (signatures mirror `router.py:88-151` style; `key: Annotated[str, Path(min_length=1)]`):
    - `GET /{key}/revisions?novel_id=` → `list[PromptRevisionSummary]`, handler `list_prompt_revisions(service, key, novel_id=None)`.
    - `GET /{key}/revisions/compare?from=&to=` → `PromptRevisionCompare`, handler `compare_prompt_revisions(service, key, from_id: Annotated[UUID, Query(alias="from")], to_id: Annotated[UUID, Query(alias="to")])`. Declare it before any `/{key}/revisions/{revision_id}` GET would exist (none does — restore is POST-only).
    - `POST /{key}/revisions/{revision_id}/restore` → `PromptDetail`, handler `restore_prompt_revision(service, key, revision_id: UUID)`. No request body.
    - All three carry `_KEY_RESPONSES`-equivalent 404/422 response declarations consistent with neighboring endpoints.

- [ ] **Step 1: Write failing API tests** in `test_prompts_api.py` (helpers: `_client() :47`, inline `client.put`, second user via `seed_user(UUID("...0002"))` pattern `:416`):
  - `test_revisions_list_summaries_newest_first_without_content`: PUT A, PUT B → GET revisions → 2 summaries, sources `save`, hashes match `content_hash`, no `content` field/key in JSON, newest `is_active` true, older false; GET after DELETE (reset) still lists both, none active.
  - `test_revisions_are_user_and_scope_scoped`: other user's GET → empty list; novel-scope list independent from global.
  - `test_compare_returns_both_texts`: `?from=<A>&to=<B>` → `first.content == A`, `second.content == B`.
  - `test_compare_refuses_other_scope_and_unknown`: compare global vs novel revision → 422 `revision-scope`; unknown id → 404; other user's id → 404 (Review Focus 2).
  - `test_restore_creates_new_revision_with_provenance`: PUT A, PUT B, POST restore A → detail effective content A; list now 3, newest `source=restore`, `restored_from` == A's revision id, `is_active` true.
  - `test_restore_after_reset_recreates_the_override` (Review Focus 1): PUT A, DELETE, POST restore → effective content A again.
  - `test_restore_of_now_invalid_text_is_refused_and_changes_nothing` (Review Focus 3): PUT a text that validates, replace it, then restore the first after making it invalid per current rules (use the test file's existing invalid-content fixture/body shapes from `:256-427`) → 422 named refusal; GET detail still shows current text; no new revision.
  - `test_restore_of_current_content_is_a_noop` (Review Focus 4): restore the active revision → 200 detail, revision count unchanged.
- [ ] **Step 2: Run to verify failure**

Run: `just test-file app/capabilities/prompts/tests/test_prompts_api.py`
Expected: FAIL — revision routes 404.
- [ ] **Step 3: Implement** schemas, service methods and router endpoints per Interfaces (mirror `save()`/`diff()` commit and error patterns in `service.py`; do not hand-translate errors in the router).
- [ ] **Step 4: Regenerate the client**

Run: `just generate`
Expected: `web/lib/api/openapi.json` and `web/lib/api/schema.d.ts` gain the three paths; no unrelated diff (revert unrelated churn if the generator produces any and note it).
- [ ] **Step 5: Run tests to verify pass**

Run: `just test-file app/capabilities/prompts/tests/test_prompts_api.py`
Expected: PASS (all pre-existing tests unchanged in behavior).
Run: `heavy-slot run "prompts check-generated" -- just check-generated`
Expected: PASS (this gate is separate from `just check`).
- [ ] **Step 6: Commit**

```bash
git add app/capabilities/prompts/schemas.py app/capabilities/prompts/service.py app/capabilities/prompts/router.py app/capabilities/prompts/tests/test_prompts_api.py web/lib/api/openapi.json web/lib/api/schema.d.ts
git commit -m "feat(prompts): list, compare and restore prompt override revisions via API" -m "User-visible: Prompt revision history can be listed, compared and restored." --trailer "Assisted-by: OpenCode (<executor model>)"
```

Push after this green task group. Reviewer gate for Tasks 1–2 happens per task before the next task starts (Lane A).

---

### Task 3: Stitch round, editor history panel, hooks, i18n, component tests, E2E leg

**Precondition (gate, not a step to skip):** Stitch screens for the history panel — list (incl. provenance + active marker), two-selection compare, restore confirmation, empty state, and after-reset state — following the current `PromptEditor` design; owner picks the direction. No frontend code before that pick (spec §8). The exact component layout inside the approved screens is the builder's; the testids and hook signatures below are the contract either way.

**Files:**
- Modify: `app/capabilities/prompts/web/promptsQuery.ts`, `app/capabilities/prompts/web/PromptEditor.tsx`, `app/capabilities/prompts/web/i18n/{en,de,fr}.json`
- Test: `app/capabilities/prompts/web/PromptsPage.test.tsx`, `app/capabilities/prompts/e2e/test_prompts_e2e.py` (+ `e2e/helpers.py` only if a needed helper is missing)
- Consumes: generated client paths from Task 2 (`/api/prompts/{key}/revisions`, `/api/prompts/{key}/revisions/compare`, `/api/prompts/{key}/revisions/{revision_id}/restore`); shared `ConfirmDialog` (`web/ui/dialog.tsx:558`); existing hook patterns `usePromptDiff(key, novelId, open)` (`promptsQuery.ts:155`), `useSavePrompt` cache pattern (`:179-196`).

**Interfaces:**
- `promptsQuery.ts`:
  - `export function usePromptRevisions(key: string | null, novelId: string | null, enabled: boolean): UseQueryResult<PromptRevisionSummary[]>` — key `["prompts", "revisions", key, novelId]`, GET `/api/prompts/{key}/revisions` with `novel_id` param when set; enabled only when `key` non-null and panel open.
  - `export function useRestorePrompt(): UseMutationResult<PromptDetail, WireError, { key: string; revisionId: string }>` — POST `/api/prompts/{key}/revisions/{revisionId}/restore`; onSuccess sets detail cache for the revision's scope (response `PromptDetail` has no scope field — read scope from the mutated revision summary passed in variables: extend variables to `{ key, revisionId, novelId }`) and invalidates the prompts family like `useSavePrompt`.
  - Compare read: plain query in the same file, `usePromptRevisionCompare(key, fromId, toId, enabled)` with key `["prompts", "revisions-compare", key, fromId, toId]`.
- `PromptEditor.tsx`: history section rendered below the diff panel (`:444-479` region) following the Stitch screens; minimum testids: `history-panel`, `history-entry` (per row), `history-restore-button` (per row), `history-compare-button` (per row, toggles selection), `revision-compare-panel`, `revision-compare-first`, `revision-compare-second`, `history-empty`, restore via shared `ConfirmDialog` with scrim/body testids `history-restore-confirm`. Panel available with no override (after reset); entries show localized timestamp, source label (`save`/`restore` incl. "restored from" + date of origin when `restored_from` set — origin summary resolved from the loaded list by id, absent origin renders source label only), short hash (first 8 chars), active marker when `is_active`.
- i18n: new flat sorted keys under `prompts.history.*` in all three catalogs (en/de/fr parity): panel title, empty state, source labels (save/restore/backfill), restored-from label, active marker, compare button/labels, restore button, confirmation title/body (states a new revision is created). No user-visible string outside catalogs.
- E2E leg `test_prompt_history_compare_and_restore` in `test_prompts_e2e.py` (pattern `:192`, `t("prompts.*")` constants `:52-82`, helpers `save_override/goto_prompts`): save text A via editor or `save_override`, change to B, open history, select A+B compare, assert both panes show the texts; restore A through the confirmation; assert editor shows A and history gained a restore entry; reset the override; assert history still lists entries and A can be restored again (Review Focus 1 through the real UI).

- [ ] **Step 1: Confirm the Stitch precondition** — screens exist, owner picked a direction; record the chosen screen names in the task report. If no pick yet: stop, report blocked on design, do not start frontend code.
- [ ] **Step 2: Write failing component tests** in `PromptsPage.test.tsx` (mock style: `vi.mock("@shell/lib/api/client")` `:30`, `api.GET/POST.mockImplementation` per path `:133-140`, `:310-373`):
  - history list renders entries with source label, short hash and active marker from a mocked GET revisions reply.
  - empty revisions reply renders `history-empty`.
  - selecting two entries and opening compare renders both texts in `revision-compare-first/second` from a mocked compare reply.
  - restore flow: click `history-restore-button` → confirmation shows → confirm calls POST restore with the revision id; editor content updates to the restored text (mocked detail reply) (Review Focus 1 component half).
- [ ] **Step 3: Run to verify failure**

Run: `heavy-slot run "prompts web tests" -- pnpm --dir web exec vitest run ../app/capabilities/prompts/web/PromptsPage.test.tsx`
Expected: FAIL — history testids absent. (If Vitest's root rejects the `../app/...` path, run the capability's web tests via the project target the suite already uses and note the exact command in the report; the assertion set does not change.)
- [ ] **Step 4: Implement** hooks in `promptsQuery.ts`, panel + compare + confirmation in `PromptEditor.tsx` per the approved Stitch screens, and `prompts.history.*` keys in en/de/fr.
- [ ] **Step 5: Run component tests to verify pass** (same command as Step 3).
Expected: PASS.
- [ ] **Step 6: Write the E2E leg** per Interfaces; add only missing localization constants/helpers.
- [ ] **Step 7: Run the prompts E2E file**

Run: `heavy-slot run "prompts e2e" -- just test-e2e-file app/capabilities/prompts/e2e/test_prompts_e2e.py`
Expected: PASS, including the new history leg and all pre-existing legs. Exit 75 = slot timeout → report blocked, never run directly.
- [ ] **Step 8: Commit**

```bash
git add app/capabilities/prompts/web/promptsQuery.ts app/capabilities/prompts/web/PromptEditor.tsx app/capabilities/prompts/web/i18n/en.json app/capabilities/prompts/web/i18n/de.json app/capabilities/prompts/web/i18n/fr.json app/capabilities/prompts/web/PromptsPage.test.tsx app/capabilities/prompts/e2e/test_prompts_e2e.py app/capabilities/prompts/e2e/helpers.py
git commit -m "feat(prompts): show revision history with compare and restore in the prompt editor" -m "User-visible: The prompt editor now lists saved revisions to compare and restore." --trailer "Assisted-by: OpenCode (<executor model>)"
```

Push after green. (Omit `e2e/helpers.py` from the add if unchanged.)

---

### Task 4: Whole-branch verification and review gate

**Files:** none expected; fixes found here are small follow-up commits on the same branch, each re-reviewed.

- [ ] **Step 1: Run the capability gates and read the output**

Run: `heavy-slot run "prompts verify" -- just verify app/capabilities/prompts`
Expected: PASS.
Run: `heavy-slot run "prompts head check" -- just check`
Expected: PASS or pre-existing failures proven unrelated by output (name them with evidence; exit 75 = blocked, report, do not rerun directly).
- [ ] **Step 2: Whole-branch review** — one reviewer (read-only, explicitly named model per local assignment) reviews the full branch diff against the spec, with the five Review Focus items as explicit checklist lines. Findings are fixed and re-verified before merge; nothing merges with an open finding.
- [ ] **Step 3: Push the green branch** (`git push` to `narrare`) and confirm CI on the head commit is green by its status rollup before calling the work done.

## Self-review against the spec

- §2 goals G1–G7 → Tasks 1 (G1, G5), 2 (G2–G4, G6 API half), 3 (G3/G4/G6 UI half, G7). Non-goals (no clear/retention/run-matching/bundled revisions/reset revision) → Global Constraints + no task implements them. Anti-goal (no FK to `prompt_templates`, no mutation) → Task 1 model.
- §5 model/migration → Task 1 Interfaces + Steps 3–5 (incl. hash pin and RuntimeError downgrade). §6 semantics → Task 1 `save()` snapshot/source plumbing, Task 2 restore/active/no-op, reset unchanged. §7 API → Task 2 (paths, scope-from-revision, response shapes). §8 Stitch precondition + hooks + i18n → Task 3 precondition and Interfaces. §9 tests/gates → per-task steps; `check-generated` corrected to its own gate (inventory finding).
- Step scan: every step names files, signatures or assertions; the only deliberate builder latitude is Stitch-determined layout (Task 3 precondition) and the Vitest invocation path fallback, both bounded by fixed testids/assertions.
- Type consistency: `PromptRevisionSummary/Text/Compare`, service method names, hook names and testids are defined once in Task 2/3 Interfaces and consumed unchanged downstream; `source`/`restored_from` plumbing uses Task 1's exact `save()` keyword names.
- Review Focus: all five items map to named tests (Tasks 1–3 as listed per item).
- Proportion: plan is longer than the spec (interface inventory), but contains no function bodies beyond spec-pinned values.