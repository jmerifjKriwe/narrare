# #1305 Undeclared error responses Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Declare every error body the settings, knowledge and chat routers already send (31 routes), regenerate the published API contract, and close #1305 — with zero behaviour change.

**Architecture:** One Lane A branch (`fix/1305-undeclared-api-errors`), one PR, three capability commits (settings → knowledge → chat). Each commit adds per-route `responses=` declarations mirroring the sent wire shapes, new body models only where no existing per-capability model matches, a declaration test file binding real responses to the declared schemas (PR #1291 pattern), and the regenerated contract files. `Closes #1305` only in the final (chat) commit.

**Tech Stack:** Python 3.14 · FastAPI · pydantic v2 · SQLAlchemy async (unchanged handlers) · `just generate` / `just check-generated` · Vitest/Playwright E2E legs (existing, unchanged).

**Spec:** `/home/kiesow/.opencode/plan/issue-1305-undeclared-api-errors-design.md` (move to `docs/superpowers/specs/` and this plan to `docs/superpowers/plans/` at build-session start, per AGENTS.md plan-mode rule; move, never copy).

## Global Constraints

- Declaration only: no handler, status-code, wire-body, route, schema (DB), migration or UI change. Any diff outside decorator `responses=` arguments, new pydantic models in the capability's own `schemas.py`, new declaration tests, and the two generated contract files is a review finding.
- CONSTRAINTS.md Rule 1: models live in the owning capability's `schemas.py`; no cross-capability imports; no shared error-body module is created.
- Existing backend wire-pin tests stay byte-unchanged and green (list per task). New tests go in new files only.
- Regenerate with `just generate` (justfile:292-295); never hand-edit `web/lib/api/openapi.json` or `web/lib/api/schema.d.ts`. Drift gate: `just check-generated` (justfile:300-311; CI `_lint.yml`, `release-gates.yml`; not part of `just check`).
- Commits: conventional `fix(<capability>): declare the error responses the <capability> endpoints already send`, body paragraph (declaration-only statement + pins), one-line real `User-visible:` line (hook-enforced), trailer `Assisted-by: OpenCode (<implementer model>)` via `git commit --trailer`. Nothing committed before its review is green; `--no-verify` and force-push forbidden.
- Every dispatch names implementer and reviewer models explicitly (local assignment table); reviewer is a separate session, read-only. UI work is not involved (no frontend code changes; generated client types regenerate mechanically).
- No new E2E leg (no new surface/reachability); the existing E2E legs of settings, knowledge, chat must run green at T4.
- `capability.yaml`, `app/generated/*`, `web/lib/generated/*`, `ErrorCode` untouched.

## Review Focus

1. A new model's `Literal` code list that does not match the strings the handler sends (worst: reembed's `embedding-not-configured` vs knowledge's existing `llm-not-configured` model) → schema validates a shape that never occurs. Pinned by declaration tests binding real responses (T1–T3).
2. A custom-422 union missing the framework mirror (`SettingsValidationBody` / `KnowledgeValidationBody` / `InterviewValidationBody`) → malformed-request 422s silently undeclared. Enumerated per route below; declaration-test malformed-body cases must stay green.
3. Two different bodies under one status declared as one (PATCH embedding profile 409 dict-count vs sentence; reembed 409 ×3) → union entries per body, checked in review against the sending lines.
4. Generated contract stale or hand-edited → `just check-generated` dirty tree. Gate run per task.
5. An existing wire-pin test edited to pass → behaviour drift disguised as declaration work. Reviewer diff-checks test files: only new `test_error_declarations.py` files may appear.

---

## File structure (whole change)

- Modify: `app/capabilities/settings/router.py`, `app/capabilities/settings/schemas.py`
- Modify: `app/capabilities/knowledge/router.py`, `app/capabilities/knowledge/schemas.py`
- Modify: `app/capabilities/chat/router.py`, `app/capabilities/chat/schemas.py`
- Create: `app/capabilities/settings/tests/test_error_declarations.py`
- Create: `app/capabilities/knowledge/tests/test_error_declarations.py`
- Create: `app/capabilities/chat/tests/test_error_declarations.py`
- Regenerate (commit per task): `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`

Conventions used below: **sentence** = `{"detail": "<str>"}` → `<Cap>ErrorRead`. **coded** = `{"detail": {"code": ..., ...}}` → `<Thing>Body`. Line numbers are current-main at verification (2026-12-11); re-locate by symbol if shifted.

**Cut rationale (for the lead's decision):** one PR with three capability commits is recommended over three sequential PRs mirroring #1291/#1292. The precedent PRs were separate because #1264 was sliced by topic at recording time; here all shapes are already verified together and the two generated contract files are single shared artifacts — three PRs would regenerate/merge-conflict them repeatedly and leave main's contract knowingly incomplete between merges. Per-capability commits keep the same review-sized diffs. Lane B is not available (one-folder rule). If the lead prefers three PRs, the same three tasks run on separate branches in the same order, regeneration in each, `Closes #1305` only in the chat PR; nothing else in this plan changes.

### Task 1: Settings declarations

**Files:**
- Modify: `app/capabilities/settings/schemas.py` (+1 new model pair, below)
- Modify: `app/capabilities/settings/router.py` (9 decorator sites)
- Create: `app/capabilities/settings/tests/test_error_declarations.py`
- Regenerate: `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`

**Interfaces:**
- Consumes: nothing from earlier tasks. Pattern source: settings router 868-882 (`probe`) and 1025-1038 (`activate`); declaration-test source: `app/capabilities/setup/tests/test_error_declarations.py`.
- Produces: settings contract delta (statuses below) in the regenerated files; T2/T3 regenerate on top.

| Route (prefix `/api/settings`) | Add declaration | Sent at (router.py) | Wire form | Model |
|---|---|---|---|---|
| GET `/tasks` (decorator :704) | 502 | 715-716 | sentence `str(error)` | existing `SettingsErrorRead` (mirror `/driver` 502 at :731-739) |
| PATCH `/providers/{provider_id}` (:574) | 404, 503 | `_provider_errors` 301-302 / 314-315 | sentence | `SettingsErrorRead` ×2 statuses |
| POST `/providers` (:531) | 503 | 538-539 | sentence | `SettingsErrorRead` |
| POST `/models` (:459) | 409 | `_profile_errors` 292-295 | coded `default-profile` | existing `DefaultProfileBody` |
| PATCH `/models/{model_id}` (:469; 409 already declared) | 404 | `_profile_errors` 288-289 | sentence | `SettingsErrorRead` |
| DELETE `/models/{model_id}` (:485; declares only 500) | 404, 409 | 288-289 / 292-295 | sentence; coded `default-profile` | `SettingsErrorRead`; `DefaultProfileBody` |
| POST `/models/{model_id}/test` (:498) | 404 | 503-504 | sentence | `SettingsErrorRead` |
| PATCH `/embedding-profiles/{profile_id}` (:927) | 404; 422 union; 409 union; 503 | `_embedding_errors` 368-369 / 376-377 / 378-379 + 380-381 / 398-399 | sentence; dict `{detail,field}` (no code); dict `{detail,count}` **and** sentence under the same 409; sentence | `SettingsErrorRead`; **new** snapshot body + mirror `SettingsValidationBody`; existing `EmbeddingDeleteGuardBody` + `SettingsErrorRead`; `SettingsErrorRead` |
| POST `/embedding-profiles` (:850) | 503 | via `_embedding_errors` 398-399, handler 861-864 | sentence | `SettingsErrorRead` |

New model (settings/schemas.py, `<Thing>Detail` + `<Thing>Body` convention):
`EmbeddingProfileSnapshotDetail {detail: str, field: str}` wrapped by
`EmbeddingProfileSnapshotBody {detail: EmbeddingProfileSnapshotDetail}` — exact
sent shape at router.py:376-377. (Name may be shortened to the local style at
implementation; fields/codes are fixed.)

**Wire-pin tests that must stay green unchanged:** `test_tasks.py:271`
`test_a_lost_provider_key_is_a_named_502`; `test_providers.py:1392`
`test_a_missing_provider_is_a_404_on_every_named_route`, `:1404`
`test_a_raw_keyring_failure_becomes_the_named_refusal_not_a_500` (503 pin via
create; PATCH-provider 503 shares the `_provider_errors` mapper — no dedicated
PATCH pin; the new declaration test covers the route);
`test_models.py:234` `test_two_concurrent_creates_keep_one_default_and_a_named_loser`,
`:282`, `:493` `test_the_default_model_cannot_be_deleted_and_the_error_names_the_way_out`,
`:1297` `test_a_missing_model_is_a_404_on_every_named_route` (PATCH/DELETE/test);
`test_embedding_profiles.py:293` `test_a_snapshot_column_cannot_change`, `:464`
`test_a_deactivate_with_documents_is_refused_with_the_count`. No existing pin for:
PATCH embedding unknown-id 404, PATCH embedding active-profile sentence 409,
PATCH/POST embedding 503 — all covered by the new declaration tests in this task.

- [ ] **Step 1: Verify shapes and record E2E paths.** Re-read the sending lines in the table; record the settings E2E spec path(s) from the repo e2e layout for T4. Confirm no shape drifted since 2026-12-11 verification; stop and report if any did.
- [ ] **Step 2: Write failing declaration tests.** Create `test_error_declarations.py` mirroring the setup precedent: for each added status above, produce the real response (unknown ids, lost key, in-use/active/snapshot profile, duplicate default) and assert (a) status + body facts as sent, (b) the body validates against the schema the route declares for that status (union member). Include one malformed-body PATCH embedding-profile request asserting the framework 422 still validates against `SettingsValidationBody`.
- [ ] **Step 3: Run to verify failure.** Run: `just test-file app/capabilities/settings/tests/test_error_declarations.py`. Expected: FAIL — declared schemas missing for the new statuses.
- [ ] **Step 4: Implement.** Add the snapshot model pair to `settings/schemas.py`; add `responses=` per the table to the 9 decorators (PATCH embedding 422 = `SettingsValidationBody | EmbeddingProfileSnapshotBody`, 409 = `EmbeddingDeleteGuardBody | SettingsErrorRead`). No handler changes.
- [ ] **Step 5: Regenerate.** Run: `just generate`. Inspect `git diff --stat`: only the two contract files change beyond the three hand files; contract diff is insertions (statuses/bodies added), no existing entry renamed or dropped.
- [ ] **Step 6: Verify.** Run: `just test-file app/capabilities/settings/tests/test_error_declarations.py` (PASS); the unchanged pin files listed above (PASS); `just check-generated` (clean tree for generated paths); `just check` (lint/typecheck green).
- [ ] **Step 7: Independent review, then commit.** Reviewer checks diff against the table (exact shapes, no handler/test-pin edits, regen committed). Commit:
  `fix(settings): declare the error responses the settings endpoints already send`
  body: routes/shapes named, declaration-only statement, pins unchanged + new declaration tests; `User-visible: The settings API documentation now declares the error responses those endpoints already return.`; trailer with the implementer model. **No `Closes #1305` here.**

### Task 2: Knowledge declarations

**Files:**
- Modify: `app/capabilities/knowledge/schemas.py` (+2 new model pairs, below)
- Modify: `app/capabilities/knowledge/router.py` (20 decorator sites)
- Create: `app/capabilities/knowledge/tests/test_error_declarations.py`
- Regenerate: `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`

**Interfaces:**
- Consumes: T1's regenerated contract (regenerate again on top; contract diffs accumulate per commit).
- Produces: knowledge contract delta below. Pattern sources: knowledge `upload` router 126-142 (sentence+coded unions, framework mirror); setup declaration tests.

| Route (prefix `/api/knowledge`) | Add declaration | Sent at (router.py) | Wire form | Model |
|---|---|---|---|---|
| POST `/reembed` (:195; 409 declares `JobLaneBusyBody` only) | widen 409 union +2 bodies | payload 221-222; sentences 223-224, 225-226; busy 227-231 (declared) | coded not-configured; sentence ×2 | **new** `EmbeddingNotConfiguredBody`; `KnowledgeErrorRead` (covers both sentences) |
| POST `/entities` (:536) | 404 | 559-562 | coded `not-found`, detail "novel not found" | **new** not-found body (below) |
| PATCH `/entities/{entity_id}` (:593) | 404; 422 union | 404: 607-608; 422: 609-610 | sentence; sentence | `KnowledgeErrorRead`; `KnowledgeValidationBody \| KnowledgeErrorRead` |
| DELETE `/entities/{entity_id}` (:614) | 404 | 627-628 | sentence | `KnowledgeErrorRead` |
| POST `/entities/{entity_id}/merge` (:740) | 404; 422 union | 422: 757-758, 759-762; 404: confirm line (open point 1) | sentence ×2; 404 per confirmation | `KnowledgeValidationBody \| KnowledgeErrorRead`; 404 model per step-1 confirmation (expected `KnowledgeErrorRead`) |
| GET `/novels/{novel_id}/entities` (:322) | 404 | 341-342 | sentence | `KnowledgeErrorRead` |
| GET `/novels/{novel_id}/suggestions` (:346) | 404 | 362-363 | sentence | `KnowledgeErrorRead` |
| POST `/suggestions/{suggestion_id}/accept` (:367) | 404 | 388-389 | sentence | `KnowledgeErrorRead` |
| POST `/suggestions/{suggestion_id}/discard` (:406; no `responses=` today) | 404, 409 | 404: 415-416; 409: 417-418 | sentence; sentence | `KnowledgeErrorRead` ×2 statuses |
| POST `/consistency/{novel_id}` (:422; 409+503 declared) | 404 | 463-464 | sentence | `KnowledgeErrorRead` |
| GET `/novels/{novel_id}/findings` (:475) | 404 | 492-493 | sentence | `KnowledgeErrorRead` |
| POST `/findings/{finding_id}/acknowledge` (:497) | 404 | 510-511 | sentence | `KnowledgeErrorRead` |
| POST `/findings/{finding_id}/dismiss` (:517) | 404 | 529-530 | sentence | `KnowledgeErrorRead` |
| GET `/novels/{novel_id}/relations` (:631) | 404 | 644-645 | sentence | `KnowledgeErrorRead` |
| GET `/entities/{entity_id}/relations` (:649) | 404 (+500 per open point 3) | 658-659 | sentence | `KnowledgeErrorRead` |
| POST `/entities/{entity_id}/relations` (:663) | 404 | 683-684 | sentence | `KnowledgeErrorRead` |
| PATCH `/relations/{relation_id}` (:697) | 404 | 714-715 | sentence | `KnowledgeErrorRead` |
| DELETE `/relations/{relation_id}` (:728; no `responses=`) | 404 (+500 per open point 3) | 736-737 | sentence | `KnowledgeErrorRead` |
| DELETE `/documents/{document_id}` (:178) | 404 | 191-192 | sentence | `KnowledgeErrorRead` |
| POST `/extraction/{novel_id}` (:269; declares 409 union only) | 503, 404 | 503: 303-309; 404: 310-311 | coded `key-unavailable`; sentence | existing `KeyUnavailableBody`; `KnowledgeErrorRead` |

New models (knowledge/schemas.py):
1. `EmbeddingNotConfiguredDetail {code: Literal["embedding-not-configured", "ai-disabled"], detail: str | None = None}` + `EmbeddingNotConfiguredBody`. Confirm literals against `NotConfiguredError.payload()` (`app/kernel/errors.py:77-81`) in step 1 — do NOT reuse `LlmNotConfiguredBody` (its codes are `llm-not-configured`/`ai-disabled`, schemas.py:193-208, a different sent shape).
2. Coded not-found for POST /entities: detail `{code: Literal["not-found"], detail: str}` + body wrapper, named per local convention (e.g. `NovelNotFoundDetail`/`NovelNotFoundBody`).

**Wire-pin tests that must stay green unchanged:** `test_knowledge.py:253`
`test_reembed_without_an_embedding_provider_is_a_named_409`, `:329`
`test_reembed_with_nothing_stale_refuses_with_409`; `test_ai_disabled_call_sites.py`
(ai-disabled code); `test_entity_create.py:122` `test_foreign_novel_is_404`, `:249`
`test_novel_deleted_before_the_flush_is_404`; `test_entity_crud.py:138`
`test_a_patch_is_validated_like_the_parse_contract`, `:390`
`test_an_entity_cannot_merge_into_itself`, `:529` `test_a_merge_cannot_cross_novels`,
`:562-584` (PATCH/DELETE/merge unknown-id 404s); `test_consistency.py:351-364`
(novel/findings 404s), `:800-807` (ack/dismiss), `:1141-1176` (503);
`test_relations.py:264-284, 571-628`; `test_entities.py:193-202`;
`test_document_management.py:141`; `test_extraction.py:462,468` (404), `:946`
`test_enqueueing_an_extraction_whose_key_is_lost_answers_503`. No existing pin for:
reembed setup-required sentence on this route (`test_review_round.py:36-44` pins
the sentence on document ingest only), novels entities/suggestions GET 404s,
entity-relations GET 404 — covered by the new declaration tests.

- [ ] **Step 1: Verify shapes.** Confirm every sending line in the table; locate the merge-404 `raise` and confirm sentence vs coded (open point 1); confirm reembed payload code literals from `app/kernel/errors.py:77-81` (open point 5); check the sibling 500 declaration on DELETE `/entities/{entity_id}` (:614-618) and apply open point 3's rule to DELETE relations + GET entity-relations.
- [ ] **Step 2: Write failing declaration tests.** New `test_error_declarations.py`: one case per added status — foreign novel (list doors, POST entities coded 404), unknown entity/suggestion/finding/relation/document ids, reembed in its three refusal states (not-configured incl. ai-disabled variant, setup-required, nothing-stale), extraction lost-key 503 + unknown novel/chapter 404, merge self/cross-novel 422 sentences + malformed-body framework 422. Each asserts sent facts and validates the body against the declared schema for that status.
- [ ] **Step 3: Run to verify failure.** Run: `just test-file app/capabilities/knowledge/tests/test_error_declarations.py`. Expected: FAIL on missing declarations.
- [ ] **Step 4: Implement.** Add the two model pairs; add/widen `responses=` per the table (reembed 409 = `JobLaneBusyBody | EmbeddingNotConfiguredBody | KnowledgeErrorRead`). No handler changes.
- [ ] **Step 5: Regenerate.** Run: `just generate`. Diff check as in T1 step 5; knowledge delta only beyond T1's committed contract.
- [ ] **Step 6: Verify.** Declaration tests PASS; all listed pin files PASS unchanged; `just check-generated` clean; `just check` green.
- [ ] **Step 7: Independent review, then commit.** Commit: `fix(knowledge): declare the error responses the knowledge endpoints already send` (cf. precedent `f4a1985e4`), body + `User-visible: The knowledge API documentation now declares the error responses those endpoints already return.` + trailer. **No `Closes #1305` here.**

### Task 3: Chat declarations (+ closes #1305)

**Files:**
- Modify: `app/capabilities/chat/schemas.py` (+1 new model pair; +1 conditional pair per step 1)
- Modify: `app/capabilities/chat/router.py` (2 decorator sites)
- Create: `app/capabilities/chat/tests/test_error_declarations.py`
- Regenerate: `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`

**Interfaces:**
- Consumes: T2's regenerated contract.
- Produces: final contract delta; this commit closes #1305.

| Route (prefix `/api/chat`) | Add declaration | Sent at | Wire form | Model |
|---|---|---|---|---|
| POST `/sessions` (:203; declares 404 `SessionNotFoundBody` only) | 422 union | `router.py:77-79` `_refusal`; raises `interviews.py:759-773`, error type `interviews.py:150-157` | coded `{code, detail}`, codes `mode-unknown` / `entity-type-required` / `entity-type-unknown` | **new** open-validation body + mirror `InterviewValidationBody` (framework 422, schemas.py:119-135 — note it is the framework mirror, not a coded body) |
| GET `/sessions?novel_id=` (:218; no `responses=`) | 404 | `interviews.py:791-792` via `_refusal` | coded `not-found` | `SessionNotFoundBody` **iff** step 1 confirms its code literal matches; else new small not-found pair in chat/schemas.py |

New model (chat/schemas.py): detail
`{code: Literal["mode-unknown", "entity-type-required", "entity-type-unknown"], detail: str}`
+ body wrapper, named per local convention. 422 declaration =
`<NewBody> | InterviewValidationBody` (precedent: turns route 422 union, router :245-263).

**Wire-pin tests that must stay green unchanged:** `test_interviews.py:778`
`test_open_requires_a_known_mode_and_type` (all three codes), `:861`
`test_list_sessions_is_the_novels_own` (404 + code). Both shapes already pinned;
declaration tests bind them to the declared schemas and add the malformed-body
framework-422 case.

- [ ] **Step 1: Verify shapes.** Confirm the three codes and status 422 at `interviews.py:150-157,759-773`; read `SessionNotFoundDetail` (chat/schemas.py:46-58) and compare its code literal with the GET sessions sent code (open point 2) — decide reuse vs new pair before writing tests.
- [ ] **Step 2: Write failing declaration tests.** New `test_error_declarations.py`: open-session with unknown mode / missing type / unknown type (three coded 422 cases), malformed open-session body (framework 422), sessions list for foreign novel (coded 404). Validate each body against the declared schema.
- [ ] **Step 3: Run to verify failure.** Run: `just test-file app/capabilities/chat/tests/test_error_declarations.py`. Expected: FAIL on missing declarations.
- [ ] **Step 4: Implement.** Add model(s); add `responses=` per the table. No handler changes.
- [ ] **Step 5: Regenerate.** Run: `just generate`. Diff check as before.
- [ ] **Step 6: Verify.** Declaration tests PASS; `test_interviews.py` pins PASS unchanged; `just check-generated` clean; `just check` green.
- [ ] **Step 7: Independent review, then commit.** Commit: `fix(chat): declare the error responses the chat endpoints already send`, body + `User-visible: The chat API documentation now declares the error responses those endpoints already return.` + trailer + **`Closes #1305`** (only in this commit, so the issue closes with the complete round).

### Task 4: Whole-branch gates and E2E legs

**Files:** none expected. If `just generate` produces a diff here, stop — a task commit missed regeneration; regenerate inside the responsible task instead of adding a cleanup commit.

- [ ] **Step 1: Contract.** Run `just generate`, then `just check-generated`. Expected: clean (no diff).
- [ ] **Step 2: Scoped verify.** Run `just verify` for the touched scope (settings, knowledge, chat backend suites + affected web tests) before the whole-branch review; read the output, not just the exit code. Record any unrelated red as pre-existing with evidence — do not reroll flakes (CONSTRAINTS.md:58-62).
- [ ] **Step 3: E2E legs.** Run the existing E2E leg of each touched capability (paths recorded in T1 step 1) via `just test-e2e-file <path>` per leg. Expected: green; no new leg (no new surface — design doc).
- [ ] **Step 4: Whole-branch review.** Fresh reviewer over the full branch diff: declaration-vs-sent table recheck (all 31 routes), no handler changes, no pin-test edits, generated diffs insertions-only per commit, commit messages per convention, `Closes #1305` only in the chat commit.
- [ ] **Step 5: Push/PR.** Push branch after every green task group per AGENTS.md (already satisfied per-commit); open the single PR with a plain-language title (not conventional — AGENTS.md PR-title rule), body referencing this plan, the design doc, and spec §3.5 as applicable.

## Counts (from the tables above)

- Routes touched: **31** (settings 9, knowledge 20, chat 2). Jobs: 0.
- Declaration sites: 31 decorator `responses=` additions/widenings.
- Status/body entries added: **46** (settings 16, knowledge 27, chat 3) — counting each union member; framework-422 mirrors included where a custom 422 is declared.
- New model pairs: **4 definite** (settings embedding-profile snapshot; knowledge embedding-not-configured; knowledge coded not-found; chat open-session coded 422) + **1 conditional** (chat not-found, only if `SessionNotFoundBody`'s literal mismatches — T3 step 1 decides). Open point 3's 500 mirror, if applied, reuses an existing sibling declaration (no new model).
- Files: **9 hand-written** (6 modified: 3 routers + 3 schemas; 3 created: declaration tests) + **2 generated** (`openapi.json`, `schema.d.ts`, regenerated per task commit). Untouched: handlers, existing tests, `capability.yaml`, `ErrorCode`, `app/generated/*`, frontend code.
- Commits: 3 task commits + whole-branch review; PRs: 1 (recommended cut).

## Open points carried into implementation

1. Merge-404 sending line/shape — T2 step 1 locates and confirms; table assumes sentence.
2. Chat `SessionNotFoundBody` code literal match — T3 step 1 decides reuse vs new pair (counted conditional above).
3. Literal-500 mirror for DELETE relations / GET entity-relations — T2 step 1 applies the sibling rule; inventing a 500 body shape is forbidden.
4. Exact E2E spec paths per capability — recorded in T1 step 1, run in T4 step 3.
5. Reembed payload code literals — confirmed from `app/kernel/errors.py:77-81` in T2 step 1 before the new model is written.
6. Line numbers drift: all citations are 2026-12-11 main; implementers re-locate by symbol if a cited line moved.