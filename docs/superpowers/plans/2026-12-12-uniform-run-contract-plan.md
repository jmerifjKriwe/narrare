# Uniform Run (contract 2.1) — Implementation Plan

> For agentic workers: REQUIRED SUB-SKILL: use superpowers:subagent-driven-development
> to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> **Refreshed 2026-12-14** against merged `narrare/main` `37b1c0eb2` (merge
> `90210f610`, planning base `f7fb302ec`): knowledge's split modules,
> centralized errors and migration head `bed4cdecd2b1` are the current cites.
> **Decisions settled, no implementation release.** The owner settled D1-D7 in
> the design (section 10) as recommended on 2026-12-12; that is not a release.
> Implementation starts solely after the owner's separate explicit release for
> 2.1. If a settled decision is revisited,
> re-cut the affected task before dispatch — do not silently shrink scope.

**Goal:** Contract 2.1 (`ROADMAP.md:122`) — a run is a job with stored results,
findings and one usage record; one query reads them. Deliver the runs read
(list per novel, detail per run, one derived usage record, per-call prompt
identification) and make the extraction job record a uniform run like the
consistency check already does.

**Architecture:** Approach A of the design — everything stays knowledge-owned.
Indexes-only migration, no UI, no kernel move. Reads compose in the service (the
`_compose_findings` pattern) over the existing `analysis_runs`/`run_sources`
tables and a read-time aggregation over `llm_calls`. Extraction mirrors the
check's run sequence (`run_for_job` → `materialise_scenes` → prompt snapshot →
`start_run` → audit with `run_id`/`prompt_key` → `finish_run` → one commit)
without evidence spans or accept-path changes. (Current homes after main's
split: `extraction.py`, `consistency.py`, `prose.py`, per-resource
`*_routes.py` subrouters.)

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy async, PostgreSQL, pytest,
Playwright (existing knowledge E2E harness, `de-DE`).

**Spec:** `docs/superpowers/specs/2026-12-12-uniform-run-contract-design.md`
(decisions D1-D7 in its section 10; usage rules in its section 6.3; extraction
sequence in its section 6.2). This plan assumes the recommended answers:
D1 yes, D2 derived, D3 run-level only, D4 backend-only, D5 stay in knowledge,
D6 metadata-only, D7 capped limit. A refused decision re-cuts its task (notes
per task).

## Global Constraints

- Lane A (`AGENTS.md`): one implementer and one reviewer per task, one
  whole-branch review before merge, a new E2E leg (in the existing suites)
  per seam. A task is
  a seam: endpoint/job behavior + tests + E2E leg are one task and one commit.
- Standing rules 1-9 (`docs/_shared/CONSTRAINTS.md`) apply unchanged; in
  particular: no capability imports another (rule 1); green E2E through the
  real UI/backend/database, fakes only at the provider boundary under
  `NARRE_ALLOW_FAKE=1` (rule 2); `user_id` scoping on every read, foreign =
  404 (rule 4); English in code/tests/docs (rule 5 — no new user-visible text,
  so no i18n catalog changes).
- Handlers commit once at their terminal commit; `evidence.py` writers flush
  only and never commit. Failed jobs write no run, no audit row, no versions.
- One indexes-only additive migration in Task 1 (design section 7):
  `analysis_runs(user_id, novel_id, created_at)`, `llm_calls(user_id,
  run_id)`, `llm_calls(user_id, job_id)`,
  `consistency_findings(user_id, run_id)` — model `__table_args__` and the
  reviewed revision land in the same commit (ADR-103). No column or table
  change; if a task discovers it needs one, stop and re-plan.
- No `prompt_text`, `response_text` or `SourceVersion.text` in any new read
  payload (D6). No stored usage rollup (D2). No kernel move (D5). No UI (D4).
- Commits: conventional, one per task; agent commits end with
  `Assisted-by: OpenCode (<model>)` via `git commit --trailer` (`AGENTS.md`,
  Git). `feat`/`docs` types that reach release notes carry a real
  `User-visible:` line; a pure endpoint with no screen still states its effect
  honestly — never a placeholder value. Exact lines: Task 1 `feat(knowledge)`
  with `User-visible: Runs of a novel are readable through the API, each with
  its usage.`; Task 2 `feat(knowledge)` with `User-visible: Entity extraction
  now records a run with its usage, readable like a consistency check.` The
  INDEX row rides these `feat` commits (it is not user documentation, so no
  separate `docs` commit). Nothing is committed before its review is green.
- Gates count only when output was read. Per task: `just test-file <path>`
  (loop), `just check`, `just test-e2e-file <path>`, `just verify` (affected
  suites). One E2E stack at a time; do not run two stacks concurrently.

## If a decision is refused (re-cut notes)

- **D2 refused (stored rollup):** Task 1 grows a `run_usage` table + migration
  and both jobs write it in `finish_run`; the derivation in section 6.3 of the
  design becomes the write-time computation and a drift test (rollup vs audit)
  is added. Task 2's outcome step grows the rollup write.
- **D3 refused for (b) (full override history now):** a separate prompts-
  capability Lane A (revision table in `app/kernel/prompts/`, endpoints,
  settings surface, Stitch round) precedes or follows this wave as its own
  plan; it is not folded into Tasks 1-2. Task 1's calls metadata stays.
- **D4 refused for (b) (endpoint is the surface):** a Stitch round precedes
  Task 1, and a UI task (runs list in the knowledge dock + its component
  tests) is added after Task 2; E2E then drives the screen, not only HTTP.
- **D5 refused for (b) (kernel move now):** a kernel-move task precedes both
  (table move = migration under ADR-103, import rewires, blast-radius tests
  per the evidence design section 8.4); Tasks 1-2 then target the kernel
  paths. D1 refused is noted in Task 2; D6/D7 in Task 1.

## Review Focus

- Task 1: usage aggregation never invents numbers (any-unreported-figure →
  NULL, section 6.3 of the design); predicate `run_id = run.id OR (run_id IS
  NULL AND job_id = run.job_id)`, always `user_id` filtered, no double count
  and no drop; list status read is one bundled job query (no N+1);
  foreign/absent run and novel answer 404; detail payload carries no text fields.
- Task 2: extraction replay path (`run_for_job` first act, loud on a run
  without outcome); single scene read; prompt snapshot taken once and bound
  into the render; audit rows carry `run_id` + `prompt_key` and write parse
  failures as `status="error"` (both knowledge closures); the five exact
  outcome assertions in `test_extraction.py` updated for `run_id`; suggestion
  filing behavior byte-identical to today; no *new* evidence span created for
  a suggestion (re-resolution of existing spans is allowed, design section 6.2).
- Both: no new migration, no capability import, no commit inside `evidence.py`.

### Task 1: Runs read endpoint over existing check runs (surface + code + E2E = one seam)

The read half of the contract over runs that already exist: list runs for a
novel, read one run with its one usage record, source metadata and per-call
prompt identification — then prove it in the E2E leg that already drives the
dock's consistency check.

**Files:**
- Modify: `app/capabilities/knowledge/schemas.py` — add `UsageRead`,
  `RunSourceRead`, `RunCallRead`, `RunRead`, `RunDetailRead`, plus a findings
  reference list on the detail read (fields per design section 6.1).
  `from_attributes` only on schemas mapped directly from a row; the composed
  run reads are built explicitly in the service, as `FindingRead` is.
- Modify: `app/capabilities/knowledge/repository.py` — run queries scoped by
  `user_id`: list by novel (newest first, capped), one run by id, findings
  count/references per run, source metadata via `run_sources` join, and the
  driving jobs' statuses in **one bundled query** for the list (no N+1;
  missing job row → `status = null`). Usage aggregation + calls list over
  `llm_calls` (kernel table read; no capability import), cut as a standalone
  `usage_for_run(session, user_id, run_id, job_id)` function with no
  knowledge-specific inputs beyond the ids, so contract 2.8 lifts it
  unchanged; every clause filters `LlmCall.user_id == user_id`.
- Create: `app/capabilities/knowledge/runs.py` — a `RunMixin` with
  `list_runs(novel_id, analysis, limit)` and `get_run(run_id)` composing
  `RunRead`/`RunDetailRead` (the `_compose_findings` pattern, now
  `findings.py:23-75`). Modify: `app/capabilities/knowledge/service.py` — add
  `RunMixin` to the `KnowledgeService` facade bases (`service.py:63-71`);
  novel/run absence raises knowledge's plain `NotFoundError`
  (`errors.py:39-50`), rendered by the central handler.
- Create: `app/capabilities/knowledge/runs_routes.py` — `GET
  /novels/{novel_id}/runs` and `GET /runs/{run_id}` on its own
  `APIRouter(prefix="/api/knowledge")` (the `consistency_routes.py` pattern),
  delegated immediately via `ServiceDep` (`deps.py:38`), `responses`
  declaring the plain `KnowledgeErrorRead` 404 and a body-less 500 (no
  try/except in the route; `NotFoundError` propagates to the central handler,
  `app/api/error_handlers.py:20-32`). Modify:
  `app/capabilities/knowledge/router.py` — extend the facade
  (`router.py:17-22`) with the runs router in registration order.
- Modify (indexes-only migration, ADR-103): `__table_args__` indexes in
  `app/capabilities/knowledge/models.py` (`analysis_runs`) and
  `app/kernel/contracts/knowledge.py` (`consistency_findings`),
  `app/kernel/llm/models.py` (`llm_calls` two indexes), plus the reviewed
  revision under `app/kernel/db/migrations/versions/` generated from the
  models — all in this task's one commit.
- Create: `app/capabilities/knowledge/tests/test_runs.py` — API/integration
  tests over real rows seeded through the existing helpers
  (`tests/test_evidence.py:74-123` patterns; no factory library exists).
- Modify: `app/capabilities/knowledge/e2e/test_evidence_e2e.py` — new test in
  the extended leg (below).
- Modify (generated, via `just generate` in this task's commit):
  `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts` — new routes change
  the committed OpenAPI document (`app/api/test_openapi_doc.py` compares it,
  `scripts/check_generated.py:55-59` gates it).
- Modify: `docs/features/INDEX.md` — one row in the Knowledge table: "Run
  history (contract 2.1)", state `backend`, phase `2` (the table has no date
  column; the inventory test `app/kernel/tests/test_feature_inventory.py`
  must stay green).

**Interfaces (consumes / produces):**
- Consumes: `analysis_runs`, `run_sources`, `source_versions` metadata,
  `consistency_findings.run_id`, `llm_calls.job_id/run_id`
  (`app/capabilities/knowledge/models.py:93-157`,
  `app/kernel/llm/models.py:250`).
- Produces: `GET /api/knowledge/novels/{novel_id}/runs?analysis=&limit=50`
  (D7: default 50, max 200 — above max is a 422, not a clamp;
  `created_at DESC, id DESC`) and `GET /api/knowledge/runs/{run_id}` with
  `UsageRead` per design section 6.3 and calls metadata per D6, plus the
  indexes-only migration. Task 2 consumes these endpoints unchanged in its E2E.

**Steps:**
- [ ] Schemas first (`UsageRead` nullable token/cost/latency figures;
  `RunRead.status` nullable for lane-less runs and missing job rows), then
  the indexes-only migration, then repository aggregation implementing the
  section 6.3 rules exactly: predicate `run_id = run.id OR (run_id IS NULL
  AND job_id = run.job_id)`, always `LlmCall.user_id == owner`; per figure
  (input/output tokens, cost, latency) the sum stands only when every
  counted call reported it, else NULL; deterministic run reads `calls = 0`,
  `errors = 0`, figures NULL.
- [ ] Service mixin + facade wiring, subrouter + facade extension in the
  findings pattern (the no-try/except-in-routes gate is
  `app/api/test_error_handlers.py:319-343`); absent or foreign novel/run answers plain 404 via
  `NotFoundError` (never 403, never coded), declared in `responses`.
- [ ] Tests in `test_runs.py`: list newest-first + cap + analysis filter;
  detail joins sources metadata (hash/char_count, no text field anywhere in
  the payload — assert key absence); usage over a check run equals the
  `llm_calls` aggregation computed in SQL by the test; mixed known/unknown
  cost **and** mixed known/unknown tokens each yield that figure `null`;
  a mixed run (one both-ids call + one job-only call) counts both exactly
  once via the predicate — no double count, no drop; (the pre-contract
  extraction has no run row and is *not* backfilled: its calls stay audit
  history, design section 6.3); status reads `null` for a run whose job row
  is absent;
  deterministic run (provider NULL, zero calls) reads the zero record;
  foreign novel/run 404.
- [ ] E2E (same task, same commit): extend `test_evidence_e2e.py` — drive the
  dock check through the real UI as the existing tests do, then read
  `GET /novels/{id}/runs` and `GET /runs/{run_id}` over HTTP and assert:
  one run, `prompt_version` set, findings count matches, usage record equals
  the `llm_calls` SQL (`rows()` helper, `app/kernel/testing/db_rows.py:31-46`).
- [ ] Gates: `just test-file app/capabilities/knowledge/tests/test_runs.py`,
  `just check`, `just test-e2e-file
  app/capabilities/knowledge/e2e/test_evidence_e2e.py`, `just verify`.
- [ ] Reviewer pass on this task alone; fix findings; then commit (one commit,
  endpoint + tests + E2E + INDEX row).

**Decision note:** if D7 is refused (unbounded list), drop the cap and its
test; if D6 is refused (full texts), stop — the payload change reopens design
section 6.1 and needs its own payload-size ruling before dispatch.

### Task 2: Extraction records a uniform run (job behavior + tests + E2E = one seam)

The uniformity half: `extract_entities` records the same run shape as the
check, so a second result shape (suggestions) proves the contract. No evidence
spans, no suggestion-filing change, no accept-path change (design sections
2, 6.2).

**Files:**
- Modify: `app/capabilities/knowledge/extraction.py` — `extract_entities`
  (`:62-165`; `jobs.py` is now only the `handlers` facade `:44-54`): replay
  guard, **single** scene read building prose via `projected_prose`
  (`prose.py:23`) + scene sources (replaces `prose_by_chapter`, `prose.py:37`,
  here) — the read goes through a scoped repository method in
  `repository.py` (new file-list entry below): a new hand-written
  `Scene.user_id == owner` comparison in `extract_entities` would break
  the shrink-only pin (`test_user_scoping_rule.py:48`, admitted count 1) —
  `materialise_scenes`, prompt snapshot bound into `render(...,
  source=..., sources=...)`, `start_run` before `ask_structured`, audit
  closure (`:121-146`) gains `prompt_key=EXTRACTION_KEY` + `run_id=run.id`
  and writes parse failures as `status="error"`/`error`/`EXTRACTION_FAILED`;
  the same audit-status alignment in `check_consistency`'s closure
  (`consistency.py:287`); `finish_run` outcome `{suggestions, truncated,
  run_id}`, existing `report(100)` + single commit kept. Reuse `evidence.py`
  unchanged (`materialise_scenes:134`, `start_run:186`, `run_for_job:238`,
  `finish_run:250`); import `PromptIdentity`, `prompt_sources`,
  `prompt_fingerprint` the way the check does (`consistency.py:258-262`).
- Modify: `app/capabilities/knowledge/repository.py` — the scoped
  chapter-scenes read for extraction (owner comparison lives at repository
  level, per the user-scoping pin above).
- Modify: `app/capabilities/knowledge/tests/test_extraction.py` — run-record
  assertions (below), the five exact outcome assertions (`:195,215,233,337,452`
  on current main) updated to include `run_id`, and the writes-nothing tests
  (`:418-430`) extended to assert zero `analysis_runs`/`source_versions`
  rows. Note the moved monkeypatch targets: provider stubs now patch
  `app.capabilities.knowledge.extraction.require_provider`, not `knowledge.jobs.*`. Modify
  `app/capabilities/knowledge/tests/test_evidence.py` only if a shared helper
  needs extraction's source-reading twin; prefer local helpers as today.
- Modify: `app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py` — the
  extraction dock flow lives there (`:133`); the new assertions ride that
  flow. (`test_evidence_e2e.py` keeps the check-run assertions from Task 1.)
- Modify: `docs/features/INDEX.md` — the Task 1 "Run history" row's wording
  gains "extraction runs included" (state stays `backend`, phase `2`).

**Interfaces (consumes / produces):**
- Consumes: Task 1's endpoints for its E2E assertions; `evidence.py` writer as
  built; `record_call(job_id=, run_id=, prompt_key=)` as built
  (`app/kernel/llm/audit.py:46-80`); `EntitySuggestionRepository.create_many`
  unchanged (`repository.py:414`).
- Produces: one `analysis_runs` row per extraction job
  (`analysis = "knowledge.extract-entities"`, `job_id` unique), `run_sources`
  links per scene read, audit rows naming the run, stored outcome
  `{suggestions, truncated, run_id}` returned verbatim on replay. Job result
  observed by the lane gains `run_id` (additive).

**Steps:**
- [ ] Replay guard first: `existing = await run_for_job(session, owner(job),
  job.id)` as the handler's first act; committed run with outcome returns it;
  run without outcome raises `ValueError` (mirror `consistency.py:179-184`).
- [ ] Scene sources, **one read**: read the chapter's scenes in position
  order under owner scope once, build the prose with `projected_prose`
  (`prose.py:23`) and the `SceneSource` list from those same rows
  (replacing `prose_by_chapter` in this handler — two reads under READ
  COMMITTED can disagree, `consistency.py:211`), and `materialise_scenes`
  them before provider resolution, mirroring the check (`consistency.py:236`). `run_sources` =
  scenes the join was built from, as read (design section 6.2 step 2).
  `materialise_scenes` also re-resolves existing spans for those scenes —
  intended, pinned by test (no new spans). Version text = scene body as
  read; the `BODY_LIMIT` cut remains prompt-side, reported via
  `outcome.truncated`. If `require_provider` refuses with AI-disabled, the
  handler fails terminally exactly as today — and the flushed versions roll
  back with the transaction (no run, as no audit row today).
- [ ] One prompt snapshot over `EXTRACTION_KEY` scoped to the chapter's novel
  (`prompt_sources` + `prompt_fingerprint`, mirror `consistency.py:258-262`),
  the render bound to it (`render(..., source=sources[EXTRACTION_KEY],
  sources=sources)`, mirror `consistency.py:330-331`), order snapshot → render →
  `require_provider` → `start_run(job=job,
  analysis="knowledge.extract-entities", novel_id=chapter.novel_id,
  versions=..., prompt=identity, schema=ENTITIES_SCHEMA, resolved=resolved)`
  before `ask_structured` (preserves today's render-before-provider error
  precedence).
- [ ] Audit closures: add `prompt_key=EXTRACTION_KEY` and `run_id=run.id` to
  extraction's `record_call`, and in **both** closures write each attempt's
  own outcome (`status="error"`, `error=call.parse_error`,
  `error_code=ErrorCode.EXTRACTION_FAILED` when `call.parse_error` is set —
  the chat pattern, now `chat/turns.py:462-500`). All other arguments
  unchanged.
- [ ] Outcome: `finish_run(run, {"suggestions": len(entities), "truncated":
  truncated, "run_id": str(run.id)})`, then the existing `report(100)` and the
  single terminal commit. Suggestion filing code untouched; assert no
  `EvidenceSpan`/`FindingEvidence` row is written for suggestions.
- [ ] Tests: update the five exact outcome assertions (`test_extraction.py`
  `:195,215,233,337,452`) to include `run_id`; extend the writes-nothing
  tests (`:418-430`) with zero-run/zero-version assertions; provider stubs
  patch `knowledge.extraction.require_provider` (moved target). Run row fields
  (prompt key/fingerprint/schema/model) after a real lane run
  (`_run_lane_once` pattern, `test_extraction.py:74-79`); malformed first
  attempt + good retry reads `errors = 1` in the usage record; no new
  evidence-span rows for suggestions (re-resolution of existing spans
  allowed); one
  `run_sources` link per scene of the chapter; audit row names job + run +
  prompt key; replay: a second handler invocation for the same job returns the
  stored outcome without a second provider call and without new suggestions
  (kill-the-outcome-write variant mirroring the check's tests); AI-disabled
  race writes no run and no versions; truncated chapter still records
  `truncated: true` with full-scene versions.
- [ ] E2E (same task, same commit): in `test_knowledge_flow_e2e.py`, after
  the real extraction dock flow, settle via `wait_for_job`, then read the
  runs list filtered by
  `analysis=knowledge.extract-entities` and the detail: usage record present
  (calls >= 1, tokens equal `llm_calls` SQL), suggestions count in outcome
  equals the filed suggestions, sources count equals scenes in the chapter.
- [ ] Gates: `just test-file app/capabilities/knowledge/tests/test_extraction.py`,
  `just test-file app/capabilities/knowledge/tests/test_runs.py` (Task 1 tests
  still green), `just check`, `just test-e2e-file
  app/capabilities/knowledge/e2e/test_evidence_e2e.py` **and**
  `just test-e2e-file
  app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py`, `just verify`.
- [ ] Reviewer pass on this task alone; fix findings; then commit (one commit).

**Decision note:** if D1 is refused, this task is deleted whole and Task 1
becomes the contract (Approach C) — its E2E then covers check runs only and
the INDEX row says so. Nothing else in Task 1 changes.

### Task 3: Whole-branch review and contract closure (no new surface)

No code seam of its own: the branch review Lane A owes, plus the state
records that close the contract honestly.

**Files:**
- Modify (docs only, if the reviews find drift): `docs/features/INDEX.md`
  (runs row final wording/state), bug/enhancement issues per `AGENTS.md`
  Issues if reviewers surface out-of-scope work (no `follow-up` label).

**Steps:**
- [ ] Whole-branch review by the reviewer role against the design (sections
  6.1-6.4, 11, 14): every goal G1-G6 demonstrable, every anti-goal respected,
  D1-D7 as approved. Findings are fixed in the task they belong to, never as a
  cleanup commit at branch end.
- [ ] Full affected verify: `just verify` (knowledge affected; kernel is
  read-only except the Task 1 indexes);
  `just verify all` only if the review finds cross-capability risk.
- [ ] File the two follow-ups as enhancement issues now (trigger + place in
  the body, no `follow-up` label — `AGENTS.md` Issues): prompt-override
  revision history (trigger: the runs read proves fingerprint-level history
  is asked for; place: prompts capability) and the runs screen (trigger: a
  first user asks where a run came from; place: knowledge dock, needs a
  Stitch round first). Named-in-design is not a filing.

## Sequencing and gates summary

Task 1 → Task 2 → Task 3, strictly in order (Task 2's E2E consumes Task 1's
endpoints). Each implementation task lands as one green, reviewed commit;
push after every green task group (`AGENTS.md`). No PR is opened by this plan;
branch integration (merge commit, PR title rules) follows `AGENTS.md` Git
section when the owner picks the branch up.