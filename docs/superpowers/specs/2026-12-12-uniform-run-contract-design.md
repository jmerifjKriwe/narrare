# Uniform Run (contract 2.1) — runs read endpoint, extraction as a run, prompt history by run (design)

> **Status:** Planning draft 2026-12-12 — design plus implementation plan, no
> implementation. Decisions D1-D7 (section 10) were settled by the owner on
> 2026-12-12 as recommended; that settles the decisions only — implementation
> starts solely after the owner's separate explicit release for 2.1.
> **Date:** 2026-12-12.
> **Type:** Planning for **Lane A** (`AGENTS.md`, Frontend & UI / two lanes):
> a new API endpoint and a changed job contract owe a design doc, a plan, one
> implementer and one reviewer per task, one whole-branch review and a new
> E2E leg in the existing evidence suite. This document is the design doc; the plan is
> `docs/superpowers/plans/2026-12-12-uniform-run-contract-plan.md`.
> **Origin:** `ROADMAP.md:122` — contract 2.1: "A run is a job with stored
> results, findings and one usage record; one query reads them." Unlocks:
> Analysis, planning AI, plot checks, title and name lists, prompt history.
> Phase-2 exit (`ROADMAP.md:133-134`): "every family below can be built as a
> variant of a contract, not as a new subsystem."
> **Authority:** the v2 architecture spec
> `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md` (section 3
> evidence-and-run insert, `:183-195`: an analysis run is the domain shape of
> a job (D10), not a second run mechanism; the objects are kernel domain once
> two capabilities use them, the capability's own until then) and
> `docs/_shared/CONSTRAINTS.md` (nine standing rules).
> **Depends on:** the evidence-and-run foundation design of 2026-12-01
> (`docs/superpowers/specs/2026-12-01-evidence-run-foundation-design.md`,
> approved 2026-12-03), which built `SourceVersion`/`AnalysisRun` for the
> consistency check and named a runs read endpoint and every history surface
> as non-goals (`:107-108`). Contract 2.8 (stats and cost) reads the same
> `llm_calls` audit from the other side (section 9).
> **Verified:** 2026-12-12 against `f7fb302ec` (branch
> `feat/phase2-21-uniform-run`); refreshed 2026-12-14 against merged
> `narrare/main` `37b1c0eb2` (merge `90210f610`) — knowledge's job/router/
> service split, the centralized error handling, the chat split, the auth
> module and the v2 spec insert moved the cited lines,
> behavior and decisions D1-D7 unchanged. Research rounds 1-4 from the
> predecessor session; round 5 repeated 2026-12-12 and re-mapped 2026-12-14.

## 1. Intent and why

Eleven analysis reports must not become eleven schemas (`ROADMAP.md`, Phase 2
lead-in). The evidence foundation gave exactly one job — the consistency
check — a durable run record: what it read (`SourceVersion`/`RunSource`),
what it asked under (prompt and schema fingerprints), what it ran on (model
facts and configuration hash), what it answered (`outcome`), and one audit
row per provider call, linked by `llm_calls.run_id`.

That is a record for one family, written for a consistency check, readable
only in the database. Contract 2.1 is the step that makes it the uniform
contract every later family builds on:

- a second, differently-shaped job (entity extraction, whose stored result
  is suggestions, not findings) records the same run shape — proving the
  shape is a variant, not a consistency-check special case;
- one query reads a run: its stored-result reference (findings on the
  detail read; suggestions by outcome count plus their existing read), and
  its one usage record (the aggregated `llm_calls` of the run), without a
  second truth beside the audit;
- the prompt identity of every past run is readable (prompt key +
  fingerprint per run, per-call metadata), which is the data the unlocked
  "prompt history" feature stands on.

Without this contract, each Phase-3 family (analysis, planning AI, title and
name lists) would again decide alone where its result, its usage metering
and its prompt identity live — the eleven-schemas failure the phase exists
to prevent.

## 2. Goals, non-goals, anti-goals

**Goals**

- G1 — Every knowledge analysis job records one `AnalysisRun` with input
  versions, prompt/schema identity, model facts and stored outcome:
  today the check (`consistency.py:263` `start_run`), after this contract also the
  extraction (`extraction.py:62`).
- G2 — One read query per run and one list query per novel return run,
  stored-result counts/references, input-source metadata and exactly one
  usage record (aggregated calls, tokens, cost, latency, errors). Result
  lists themselves stay on their existing endpoints; runs carry counts and
  references (section 6.1) — for extraction that is the honest 2.1 depth
  (D1).
- G3 — The usage record is derived from `llm_calls` (matched by `run_id`,
  falling back to `job_id` for a caller that writes a run but audits by job
  only), never a second stored
  metering table. Unknown cost stays unknown (NULL), never 0.
- G4 — Prompt history by run: prompt key and fingerprint on the run,
  per-call prompt identification on the detail read — enough for a later
  history surface, without storing prompt text a second time.
- G5 — Legacy stays honest: pre-foundation findings keep `run_id` NULL, a
  deterministic run reads a usage record with `calls = 0`, and nothing is
  backfilled or invented (evidence design G4).
- G6 — A green E2E leg drives the real dock flows (check and extraction)
  and reads the runs back through the new endpoint.

**Non-goals**

- A run screen, run-history panel or finding card changes. There is no
  Stitch draft for runs today (searched `docs/design/stitch/` 2026-12-12: no
  runs screen), and Stitch is the sole design authority (`AGENTS.md`,
  Frontend & UI). A surface is a follow-up Lane A with its own Stitch round.
  Tension named, not hidden: the evidence design counts even "[a] runs read
  endpoint" among surfaces (`:107-108`: "every one is a surface, and a
  surface is Stitch's"), because that wave weighed a user-facing history.
  This contract ships no user-facing surface — the endpoint is API-only
  `backend` state in the INDEX sense (API serves it, no screen offers it);
  when a screen arrives it is Stitch's. D4 puts exactly this choice to the
  owner.
- Prompt-override revision history with compare/restore (the v1 feature
  `docs/archive/v1/features/ai-ux/CR-AUFG-07-19-prompt-history.md`): an
  append-only revision table in `app/kernel/prompts/`, endpoints and a
  settings surface. Decision D3.
- Converting extraction suggestions into evidence spans, or gating any
  accept path on evidence. The evidence design (section 5.5) explicitly kept
  extraction evidence with the later canon block; this contract records a
  run for extraction, not evidence for its suggestions.
- Moving run tables to the kernel, a `run_usage` table, or a second run
  worker/queue. Decisions D2/D5, anti-goals below.
- Contract 2.8's cost surface (per-task spend over time). Section 9 names the seam
  so 2.1 and 2.8 share one aggregation reading, not two.
- Chat interviews and other `ask_structured` callers
  (`app/capabilities/chat/turns.py:247`, the chat split's home of the
  interview ask) becoming runs. They are not
  jobs; the kernel move waits for a second capability (Approach B).

**Anti-goals**

- A second run mechanism (queue, worker, claim of its own) — ADR-105 point
  3, evidence design section 2.
- A stored usage rollup that can disagree with `llm_calls`.
- Exposing stored prose (`SourceVersion.text`) or per-call `prompt_text`/
  `response_text` through the runs read: both duplicate manuscript text into
  a list/detail payload. Decision D6.
- Backfilling runs for pre-contract extraction jobs: they have no run row
  to hang a read on (their calls stay audit history by `job_id` — 2.8's
  seam), and no run row is invented for them.

## 3. Constraints

- Standing rules 1-9 (`docs/_shared/CONSTRAINTS.md`): one capability one
  folder, no capability imports another (rule 1); a capability is done only
  with a green E2E through the real UI, backend and database, the only fakes
  being the two providers at their boundaries under `NARRE_ALLOW_FAKE=1`
  (rule 2); no side effect in the request path beyond the request's own
  transaction (rule 3); every user-owned row carries `user_id`, access
  through the scoped repository (rule 4); English in code and developer
  docs, user-visible text only through the i18n catalogs (rule 5 — this
  contract adds no user-visible text); rules 6-9 (evidence or explicit user
  origin, mandatory prompt/schema version metadata, gold sets, measured
  quality) are untouched and stay in force.
- Lane A (`AGENTS.md`): design doc, plan, one implementer and one reviewer
  per task, a whole-branch review, a new E2E leg. A task is a seam: surface,
  code and E2E leg are one task and one commit.
- Jobs (evidence design section 9.1, spec D10/D14): handlers commit once at the end
  (`consistency.py:386-387` for the check), `MAX_ATTEMPTS = 2`
  (`app/kernel/jobs/worker.py:41`), the enqueue rides the request's
  transaction, and the evidence writer never commits
  (`app/capabilities/knowledge/evidence.py:5-8`).
- Rule 2 for this read, explicitly: the E2E leg drives the existing dock
  flows in the real UI (a user-reachable path exists) and reads the endpoint
  over HTTP inside the same leg. The endpoint is a user API, not a
  developer-only tool, so it owes this leg, not only integration tests.
  Every aggregation and call list filters `llm_calls.user_id` to the owner
  (rule 4).
- Governance budget (spec section 8): no new rule, registry, check script or
  mandatory document. This contract adds none.
- Stitch is the sole design authority for UI; this contract adds no UI
  (D4). One E2E stack at a time on the 9-GB machine; `de-DE` contexts
  (`app/capabilities/conftest.py:12-14`).

## 4. Where `main` stands (verified 2026-12-12, re-verified 2026-12-14)

| Fact | Where |
|---|---|
| Run tables exist, knowledge-owned: `SourceVersion`, `AnalysisRun`, `RunSource`, `EvidenceSpan`, `FindingEvidence`; `job_id` unique, no FK, so a run outlives the lane row; deterministic runs carry NULL provider/prompt with schema fingerprint kept | `app/capabilities/knowledge/models.py:93,107,135`; migrations `9d3b71c4ae52` (runs) and `a2a1bab7a298` (spans); current head `bed4cdecd2b1` (three unrelated scene migrations since the planning base, planned indexes still absent) |
| Only the consistency check records a run: idempotency look first, `materialise_scenes`, `start_run` before the provider loop, audit closure writes `run_id`, `finish_run`, `report(100)`, one commit | `app/capabilities/knowledge/consistency.py:179-184,236,258-273,287,293-295,321-332,378-387` (audit still hard-writes `status="ok"` at `:287`) |
| The check's outcome already stores `run_id`, filed count and quote counters | `consistency.py:378-384` |
| Extraction is a job with a stored result but **no run**: suggestions filed, audit row names `job_id` only (no `run_id`, no `prompt_key`, hard `status="ok"`), outcome `{suggestions, truncated}` is the lane's copy only; `jobs.py` is now a thin facade (`:44-54` registry) | `app/capabilities/knowledge/extraction.py:62-165` (audit closure `:121-146`), `prose.py:37` (`prose_by_chapter`), `repository.py:414` (`create_many` returns `None`) |
| Findings carry `run_id` (NULL = pre-foundation) and the findings read already composes evidence per finding, but no run facts (prompt, model, sources, usage) are readable anywhere | `app/kernel/contracts/knowledge.py:180`; `schemas.py:477-503`; `findings.py:23-84`; route in `consistency_routes.py:59-78`; no `/runs` route exists (searched 2026-12-14) |
| `llm_calls` carries `job_id`/`run_id` as plain values (no FK) and `record_call` accepts both; unknown cost is NULL by contract ("never 0") | `app/kernel/llm/models.py:250,260-261`; `app/kernel/llm/audit.py:46-80` |
| Prompt overrides are replaced in place (one row per key/scope, upsert); there is no revision history table or endpoint. The run's `prompt_version` fingerprint is the only stable identity of a past prompt | `app/kernel/prompts/models.py:34-76,131-175`; `models.py:115-117` |
| Evidence writer is reusable as-is: `materialise_scenes` (dedup by content hash, flush-only), `start_run` (provider run requires prompt identity; deterministic refuses it), `run_for_job`, `finish_run` (second outcome write refused) | `app/capabilities/knowledge/evidence.py:134,186,238,250` |
| Worker/session mechanics: handler owns its session and commits once; audit callbacks ride that commit (D3); retry after a dead outcome write must read the stored run instead of re-asking | `app/kernel/jobs/worker.py:41,65-72,157-197`; `app/kernel/llm/audit.py:70-71` (audit rides the caller's commit); `evidence.py:238-247` (replay look), `:209-210` (never commits) |
| API conventions for the new read: capability auto-mount, `user_id` scope with foreign = 404, `*Read` schemas, full-list reads today, no pagination convention; errors centralized (plain `DomainError` detail vs coded) and the router is now per-resource `*_routes.py` subrouters mounted by a facade, service logic in mixins on a facade — a new runs read follows that split | `app/api/main.py:205-207`; `app/api/error_handlers.py:20-32`; `app/kernel/errors.py:60-92`; `app/capabilities/knowledge/errors.py:39-62`; `router.py:17-22`; `service.py:63-71`; `deps.py:38` (`ServiceDep`) |
| E2E today proves runs only as SQL rows behind the dock's check; no `/runs` read is touched by any E2E. The extraction dock flow lives in the knowledge-flow E2E (`test_knowledge_flow_e2e.py:133` click), the check flow in the evidence E2E (`_run_check` `:102-109`); `test_extraction.py` outcome assertions moved to `:195,215,233,337,452`. Fixtures are hand-written helpers + truncate conftests, no factory library | `app/capabilities/knowledge/e2e/test_evidence_e2e.py:112-293`; `app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py:133`; `app/capabilities/knowledge/tests/conftest.py:15-40`; `app/capabilities/knowledge/tests/test_evidence.py:74-123` |
| No Stitch draft for a runs or prompt-history screen exists (`screens/editing/revision-history.html` is scene revision history, not runs) | `docs/design/stitch/screens/` (searched 2026-12-12) |

## 5. Approaches considered

### Approach A — Complete the contract inside knowledge (recommended)

Keep the tables where they are. (1) Add the runs read (list per novel,
detail per run, one derived usage record, source metadata, per-call prompt
identification) to the existing knowledge router/service/repository.
(2) Make `extract_entities` record a run exactly like the check does —
`run_for_job` first, per-scene source versions, one prompt-identity
snapshot, `start_run` before the ask, audit with `run_id` + `prompt_key`,
`finish_run` with `{suggestions, truncated, run_id}` — but no evidence
spans and no change to suggestion filing or accept paths.

Trade-off: proves uniformity across two result shapes (findings vs
suggestions) with an indexes-only migration and zero new UI. The run shape stays
knowledge's until a second capability adopts it, per the v2 spec's own
placement rule. Cost: extraction's stored result is still referenced by
count, not by id list (the existing suggestions read stays the result
surface), and prompt history is fingerprint-level (D3).

### Approach B — Kernel run core plus full prompt history now

Move `AnalysisRun`/`SourceVersion`/`RunSource` to `app/kernel/`, generalize
findings to a results link, add a stored `run_usage` rollup row, add the
prompt-override revision table with list/compare/restore endpoints and a
settings surface, and convert chat interviews to runs as the second
capability. This is the end state the v2 spec allows — once two
capabilities use the objects — bought all at once.

Trade-off against: it contradicts the placement rule's timing (one
capability uses runs today; the move would be speculative), duplicates the
audit into a rollup table that 2.8 must then reconcile, pulls a Stitch
round and a settings panel into a contract whose line says "one query
reads them", and is an XL wave. Rejected for 2.1; the design keeps every
seam (usage derivation, prompt identification) in a shape B can lift later.

### Approach C — Read-only completion, extraction stays non-uniform

Add only the runs read over today's check runs; leave extraction a job
without a run, documented as legacy. Smallest possible change, no job
contract touched.

Trade-off against: the contract sentence says "a run is a job …" as the
uniform shape; with only one conforming job kind, the Phase-2 exit
("every family can be built as a variant") is asserted, not demonstrated.
The first Phase-3 family would still have to decide whether to record a
run, re-opening exactly the per-family decision this contract exists to
close. Rejected as the recommendation; it is the fallback if D1 is refused.

| | A (recommended) | B kernel + full history | C read-only |
|---|---|---|---|
| Migration | indexes only | several tables | none |
| UI / Stitch | none | settings panel + Stitch round | none |
| Uniformity proven | check + extraction | all callers | check only |
| Usage truth | derived from audit | stored rollup (drift risk) | derived |
| Size | M (section 13) | XL | S |

## 6. Recommended design (Approach A)

### 6.1 Read endpoints

Two routes in a new per-resource subrouter `runs_routes.py` (the current
convention: `consistency_routes.py:22` pattern, mounted by extending the
facade router `router.py:17-22`, prefix `/api/knowledge`), delegating to
the service (`ServiceDep`, `deps.py:38`). Foreign or absent rows answer
404 with the plain `KnowledgeErrorRead` detail: the service raises
knowledge's plain `NotFoundError` (`errors.py:39-50`) and the central
handler (`app/api/error_handlers.py:20-32`) renders it — no try/except in
the route, the `list_findings` pattern (`consistency_routes.py:59-78`):

- `GET /api/knowledge/novels/{novel_id}/findings` keeps its shape; the new
  list is `GET /api/knowledge/novels/{novel_id}/runs` — newest first,
  `limit` capped (D7), optional `analysis` filter. Absent/unowned novel:
  404, the `list_findings` pattern (`consistency_routes.py:59-78`). Order is
  `created_at DESC, id DESC` (id as tiebreaker); a `limit` above the max is
  a 422 from FastAPI validation, not a clamp.
- `GET /api/knowledge/runs/{run_id}` — one run with its usage record,
  source metadata and per-call prompt identification.

Schemas in `app/capabilities/knowledge/schemas.py`, composed in the service
(the `_compose_findings` pattern, now `findings.py:23-75` on the
`FindingMixin`; runs composition follows as its own mixin on the facade
`service.py:63-71`):

- `RunRead`: `id`, `analysis`, `novel_id`, `job_id`, `status` (the driving
  job's status via `job_id` — `queued`/`running`/`done`/`failed`; `null`
  when no lane drove the run or the job row is gone — a run outlives it by
  design), `prompt_key`,
  `prompt_version`, `schema_version`, `provider_kind`, `model`,
  `model_revision`, `created_at`, `outcome` (the stored result dict),
  `sources_count`, `findings_count` (count of `consistency_findings.run_id`;
  extraction runs read 0 here — their result count is
  `outcome.suggestions`), and `usage`.
- `UsageRead` (the one usage record): `calls`, `input_tokens`,
  `output_tokens`, `cost_usd`, `latency_ms`, `errors`. Aggregation rules in
  section 6.3.
- `RunDetailRead` extends `RunRead` with `sources` (`scene_id`,
  `content_hash`, `char_count` per linked version — never `text`) and
  `calls` (per `llm_calls` row: `task_key`, `prompt_key`, `provider_kind`,
  `model`, `status`, `error_code`, token counts, `cost_usd`, `latency_ms`,
  `created_at` — never `prompt_text`/`response_text`, D6). Detail also
  carries `findings` references (`id`, `summary`, `status`) for check runs;
  extraction runs read an empty list — suggestions carry no `run_id` link
  in 2.1 (D1 option a2, not taken).

Repository reads stay inside knowledge's scoped base (rule 4): runs by
`(user_id, novel_id)`, detail by `(user_id, id)`, job statuses for a list
in one bundled scoped query (never N+1), usage/calls over `llm_calls` by
the section 6.3 predicate. No other
capability is imported; `llm_calls` is a kernel table and reading it is the
2.8 seam (section 9), not a capability import.

### 6.2 Extraction records a run

Mirror the check's sequence (`consistency.py:179-387`) inside `extract_entities`,
keeping every existing behavior that is not the run record:

1. `run_for_job` as the first act (mirror `consistency.py:179-184`); a committed run returns its stored
   outcome (today's `{suggestions, truncated}` plus `run_id`) — a retry
   after a dead outcome write must not re-ask the provider or re-file
   suggestions (evidence design section 9.1). `create_many`'s pending-dedupe
   (`repository.py:414-440`) already makes a re-file harmless, but the
   provider pass is the expensive half and the run read is the cheap guard.
2. Read the chapter's scenes **once**, in order, and build both the joined
   prose (`projected_prose`, `prose.py:23`) and the `SceneSource` list from
   that single read — replacing `prose_by_chapter` (`prose.py:37`) for
   extraction, not running beside it (two reads under READ COMMITTED can
   disagree, the check's pinned hazard, `consistency.py:211`). `materialise_scenes` them.
   `run_sources` then means: the scenes the join was built from, as read —
   including any beyond the prompt cut. The version stores the scene body
   as read; the `BODY_LIMIT` cut stays a prompt-side fact reported as
   `outcome.truncated` — no version is fabricated for a cut slice.
   Side effect, intended and named: `materialise_scenes` re-resolves
   existing spans for those scenes (`evidence.py:146-148,182`) exactly as
   every source read does. No new span is created for a suggestion.
3. One prompt-identity snapshot (`prompt_sources` + `prompt_fingerprint`
   over `EXTRACTION_KEY`, novel scope = the chapter's novel), as the check
   does (`consistency.py:258-262`), and the render consumes that same snapshot
   (`source=sources[EXTRACTION_KEY]`, `sources=sources` — mirror
   `consistency.py:330-331`), so fingerprint and rendered prompt cannot drift
   apart mid-job. Order is snapshot → render → provider resolution →
   `start_run`, preserving today's error precedence (render refusal before
   provider refusal, `extraction.py:101-119`).
4. `start_run(job=job, analysis="knowledge.extract-entities", ...)` before
   `ask_structured`; the audit closure additionally writes
   `prompt_key=EXTRACTION_KEY` and `run_id=run.id` (`record_call` already
   accepts both, `audit.py:61-62`).
5. `finish_run` with `{suggestions, truncated, run_id}` (filed count keeps
   today's meaning: parsed count including dedupe-skipped duplicates),
   `report(100)`, the one terminal commit. Suggestions filing is unchanged;
   no evidence span is created for a suggestion.

Failed jobs write no run row, exactly as today they write no audit row: the
run lands with the terminal commit or not at all.

### 6.3 The one usage record

Derived at read time, one aggregation over `llm_calls`:

- Predicate, always additionally `llm_calls.user_id = owner`:
  `run_id = run.id OR (run_id IS NULL AND job_id = run.job_id)`. A run
  written by a future caller that audits by job only is read the same way;
  a call carrying both ids is counted by the first arm only — no double
  count, and a job-only call beside a both-ids call is not dropped.
- `calls` counts rows; `errors` counts rows recorded as failed
  (`status != 'ok'` or `error_code` set — section 8 makes both knowledge
  closures write parse failures that way). Per figure (`input_tokens`,
  `output_tokens`, `cost_usd`, `latency_ms`): the sum stands only when
  **every** counted call reported that figure; a single unreported figure
  makes that sum `NULL` (unknown is not 0, the audit table's own contract).
- A deterministic run (no provider) has no calls: the record reads
  `calls = 0`, `errors = 0`, and token/cost/latency figures `NULL` —
  present, not absent, so "no provider was involved" is distinguishable
  from "run not found".

### 6.4 Prompt history by run

What this contract delivers is the run-level half of prompt history: every
run names the prompt it asked under (`prompt_key` + `prompt_version`
fingerprint of the effective sources, `models.py:115-117`) and every call
names its prompt key and model. A later history surface can group runs by
prompt key and show fingerprint changes over time without any new storage.

What it deliberately does not deliver (D3): the override revision history —
today an override save replaces the row in place
(`app/kernel/prompts/models.py:131-175`), so "which text did prompt X have
last month, and restore it" is unanswerable from stored data. That is a
prompts-capability feature (append-only revisions, compare/restore, its own
Lane A and Stitch round), unlocked — not delivered — by 2.1, because the
fingerprint on every run is what makes a restored revision verifiable
against the runs that used it.

## 7. Touched surfaces

| Surface | Change |
|---|---|
| Schema | **Indexes only — one small additive migration, no column or table change.** `analysis_runs(user_id, novel_id, created_at)` for the list read; `llm_calls(user_id, run_id)` and `(user_id, job_id)` for the usage aggregation (today only `(user_id, profile_id, created_at)` exists, `llm/models.py:232`); `consistency_findings(user_id, run_id)` for the count. ADR-103 process applies (model + reviewed revision in one commit, revising current head `bed4cdecd2b1`); the migration gates in `just test` cover it. |
| Endpoints | New: `GET /novels/{novel_id}/runs`, `GET /runs/{run_id}` (knowledge). Unchanged: findings read, jobs poll, extraction/check enqueue. The generated API files (`web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`) regenerate in Task 1 (`just generate`, gated by `just check-generated` / `test_openapi_doc`). |
| Job behavior | `extract_entities` additionally writes one run + source versions in its existing terminal commit; audit rows gain `run_id`/`prompt_key`. Observable job result gains `run_id` in the outcome copy. |
| UI | None in this contract (D4). The dock flows that drive check/extraction are unchanged and are the E2E entry. |
| E2E leg | New tests in the existing suites: `test_evidence_e2e.py` (dock check → runs list/detail over HTTP, usage cross-checked against `llm_calls` SQL) and `test_knowledge_flow_e2e.py` (dock extraction → extraction run readable the same way). |
| Docs/state | One `docs/features/INDEX.md` row in the Knowledge table — "Run history" (contract 2.1), state `backend` (API serves, no surface), phase `2` — landed with Task 1, wording updated in Task 2. `ROADMAP.md` contract text is owner-owned and is not edited here. |

## 8. Runtime and idempotency notes

Worker/session mechanics are unchanged (round 5): the handler owns its
session, the audit callback rides the terminal commit, `evidence.py`
flushes only. The one new correctness obligation is extraction's replay
path: `run_for_job` returns the stored outcome before any scene read or
provider call, and a run row without an outcome is a loud `ValueError`,
the check's pinned behavior (`consistency.py:179-184`). Both knowledge audit
  closures also write each attempt's own outcome — `status="error"`,
  `error=call.parse_error`, `error_code=EXTRACTION_FAILED` when
  `parse_error` is set (the chat pattern, now `chat/turns.py:462-500`;
  `AuditedCall.parse_error`, `structured.py:42-54`) — otherwise
  `UsageRead.errors` could never count a parse failure, since both closures
  hard-write `status="ok"` today (`extraction.py:135`, `consistency.py:287`). A malformed first
  attempt followed by a good retry reads `errors = 1` beside the good call.
  Retry semantics stay
`MAX_ATTEMPTS = 2`; a first attempt that dies before its commit leaves no
run, no versions and no audit row — rollback takes all three together.

## 9. Dependencies on other Phase-2 contracts

- **2.8 Stats and cost** (hardest seam): both contracts read `llm_calls`.
  2.1 aggregates per run; 2.8 aggregates per task/user over time. The
  aggregation reading in section 6.3 (NULL-cost rule, job fallback) is written to
  be lifted into the kernel audit read 2.8 needs, so the two contracts do
  not grow divergent cost arithmetic. Neither blocks the other; agreeing
  the NULL rule now is the coordination point. Task 1 cuts the aggregation
  as a standalone `(session, user_id, run_id, job_id)` function with no
  knowledge-specific inputs beyond the row ids, so 2.8 lifts it unchanged;
  until then it stays knowledge-local.
- **2.2 Proposal and diff**: extraction suggestions are today's proposal
  shape without hunks. The run outcome stores counts and the `run_id`, not
  suggestion internals, so 2.2 can change what a proposal is without
  changing what a run recorded.
- **2.4 Versions and comments**: `SourceVersion` retention already ties to
  it (evidence design section 6.1); runs read source metadata, never text, so a
  later version model replaces the metadata source without breaking the
  read contract.
- **Phase 3 Analysis wave**: deterministic analyses (readability first)
  are runs with `provider_kind` NULL — the model and `start_run` already
  refuse/allow exactly that split (section 6.3's zero-call record is their usage
  shape).
- **Planning AI / title and name lists** (unlocks): each registers a job kind
  in the same `handlers` facade (`jobs.py:50-54`, re-exporting the split
  job modules) and records its run the
  section 6.2 way. No schema step remains for them to invent.
- **Prompt history feature** (unlock): section 6.4 states what 2.1 delivers and
  what the prompts-capability follow-up still owes.

## 10. Owner decisions

Implementation waits for these. Each states the recommendation; refusing a
recommendation changes scope as noted, it does not silently shrink it.

- **D1 — Does extraction record a run in 2.1, and how deep does its result link go?**
  Options: (a) yes — run record without evidence spans, outcome count only
  (recommended: uniformity demonstrated on a second result shape; no new
  evidence, no canon change; `materialise_scenes` still re-resolves
  *existing* spans as every source read does, section 6.2 step 2);
  (a2) yes, plus `entity_suggestions.run_id` (kernel contract +
  migration + `create_many` signature) so extraction results are
  run-scoped readable like findings (deeper uniformity, one more column
  and a changed writer contract); (b) no — Approach C, read-only over
  check runs, uniformity asserted but unproven. Recommendation: **(a)**;
  if (a2) is chosen it is added to Task 2 with its migration.
- **D2 — Usage record: derived from `llm_calls`, or a stored rollup row?**
  Options: (a) derived aggregation at read time (recommended — one truth,
  no drift, matches audit design and 2.8's read shape);
  (b) stored `run_usage` written at `finish_run` (extra table + migration,
  can disagree with the audit after any later audit fix). Recommendation:
  **(a)**.
- **D3 — Prompt-history depth in 2.1?**
  Options: (a) run-level only: prompt key + fingerprint per run, per-call
  identification on the detail read (recommended — deliverable now, unlocks
  the panel); (b) additionally the full override revision history
  (append-only table in `kernel/prompts`, list/compare/restore endpoints,
  settings surface + Stitch) — a second Lane A contract folded into this
  one, roughly doubling it; (c) none — not even calls metadata; prompt history would then rest on
  the run fingerprint alone, with no per-call identification. Recommendation:
  **(a)**; (b) is filed as its own contract when picked up.
- **D4 — User-visible surface now, or backend-only?** This decision also
  resolves the evidence design's sentence that a runs read endpoint is
  itself a surface (`:107-108`). Options: (a) backend-only: endpoints + E2E
  through the existing dock flows, screen later with a Stitch round
  (recommended on this reading: `backend` in the INDEX sense is an API with
  no screen offering it — no user-facing surface ships, so Stitch's surface
  authority is not pre-empted, only sequenced after; no draft exists today);
  (b) treat the endpoint itself as the surface: a Stitch round designs the
  runs read experience *before* the endpoint is exposed, then a UI task
  joins the wave (sequences before Task 1 and delays the contract).
  Recommendation: **(a)**, with the tension recorded here rather than
  silently reinterpreted.
- **D5 — Move run tables to the kernel now?**
  Options: (a) stay knowledge-owned (recommended — v2 spec: kernel once two
  capabilities use them; one uses them today, and section 6 keeps the seams
  liftable); (b) move now (Approach B's placement half — churn without a
  second consumer to prove the generalized shape). Recommendation: **(a)**.
- **D6 — Payload exposure on the detail read?**
  Options: (a) metadata only — source stamps/counts, call identification,
  never source `text`, never `prompt_text`/`response_text` (recommended —
  payload stays small; manuscript text is not duplicated into a list API;
  a history panel can add an explicit opt-in read later); (b) full texts.
  Recommendation: **(a)**.
- **D7 — List bounds?**
  Options: (a) `limit` query, default 50, max 200, newest-first, no offset
  (recommended — runs grow unboundedly per novel; findings' unbounded list
  is the legacy pattern, not the target); runs older than the newest 200
  for a novel are then not list-reachable in 2.1 (detail by id still works)
  — accepted here, paging (keyset cursor) arrives with the first surface
  that needs it); (b) unbounded full list like today's findings.
  Recommendation: **(a)**.

## 11. Risks and mitigations

| Risk | Mitigation in this design |
|---|---|
| Extraction replay double-asks the provider or double-files after a dead outcome write | `run_for_job` first act returns stored outcome (section 6.2 step 1); pinned by a test that kills the outcome write between commit and lane ack, mirroring the check's (section 8) |
| Usage aggregation invents numbers (0 cost, summed NULL tokens) | section 6.3 rules: any-unknown → NULL per figure; `calls` always counts rows; tests pin mixed known/unknown cost |
| Job-fallback double-counts calls carrying both ids | `run_id` match wins, job match only fills runs with no `run_id` calls (section 6.3); a call is never in both buckets |
| Source versions for extraction store full scene text while the prompt was cut at `BODY_LIMIT` | Version = text as read from the DB; the cut stays a prompt fact in `outcome.truncated`. No version fabricated for a slice (section 6.2 step 2) |
| Extraction's `materialise_scenes` re-resolves existing evidence spans (a write where none existed in this job) | Intended side effect, identical to every source read today; named in section 6.2 step 2. Test pins: no *new* span rows for suggestions; refreshed resolutions on existing spans are allowed |
| Detail payload leaks manuscript/prompt text or balloons | D6 metadata-only; sources carry hash + length, calls carry identification |
| 2.8 grows a second, divergent cost arithmetic | section 9 seam: section 6.3's NULL/job-fallback rules are the shared reading both contracts implement |
| E2E proves SQL rows but not the read (today's leg) | The extended leg reads list+detail over HTTP after the real dock flow and cross-checks usage against `llm_calls` SQL (G6) |
| Scope creep into the kernel move or prompt-override history | D3/D5 keep both out by decision; section 5 records what reopening them costs |

## 12. Verification plan

Per task (plan doc): `just test-file` on the touched knowledge test file,
then `just check`, then the E2E file `just test-e2e-file
app/capabilities/knowledge/e2e/test_evidence_e2e.py` (check seam) and
`test_knowledge_flow_e2e.py` (extraction seam), then `just verify`
(affected suites). Whole-branch: `just verify all` only if the branch
review asks for it — Task 1 touches SHARED surfaces (`app/kernel/llm/models.py`, the knowledge contract, migrations), so `just verify` owes effectively every suite, not only knowledge's. The indexes-only migration (section 7) runs under the normal migration
gates (`app/kernel/db/tests/test_migrations.py` via `just test`). A gate counts only when its output was read (`AGENTS.md`,
Verify). No E2E stack runs twice concurrently; the leg reuses the existing
module-scoped stack and `de-DE` context.

Proof obligations beyond green suites: the E2E leg asserts (i) after a dock
check, the runs list returns the check's run with `prompt_version` set and
a usage record whose calls/tokens equal the `llm_calls` SQL; (ii) after a
dock extraction (in `test_knowledge_flow_e2e.py`, where that flow lives),
an `analysis = knowledge.extract-entities` run exists with
source links per scene sent and suggestions count in the outcome; (iii) a
foreign/absent run or novel answers 404 (unit/API tests, single-user local
service: scope is `user_id`, `app/kernel/auth/__init__.py:11,23-29`).

## 13. Size

Approach A is a medium wave: two seams, an indexes-only migration, no UI. Roughly
600-900 changed lines including tests (read endpoints + aggregation about 350,
extraction run recording about 150, tests/E2E about 300), one new test file, one
extended E2E file, one INDEX row. Approach B would be XL (kernel move +
three tables + prompts surface + Stitch); Approach C is S but leaves the
exit criterion asserted, not shown (section 5).

## 14. Success criteria

Contract 2.1 is met when: a knowledge analysis job's run — result
reference, findings or suggestions count, source metadata, prompt identity
and one usage record — is readable through one list query and one detail
query; both job kinds (check, extraction) record runs; a deterministic run
reads a zero-call usage record; and the Phase-2 exit test passes in the
weak, honest form: the next family (analysis, planning AI, a title list)
registers a handler and records its run by the section 6.2 sequence, with no new
schema decision left to invent. Extraction uniformity is count-level in
2.1 — its run references suggestions by outcome count, not by a
`run_id` on the suggestion rows (D1 option a2 remains available if the
owner wants the deeper link). The prompt-history panel and the runs
screen remain follow-ups, named as such in section 6.4 and D3/D4 — unlocked by
this contract, not delivered by it.