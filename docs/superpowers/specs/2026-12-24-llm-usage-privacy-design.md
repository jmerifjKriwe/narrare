# LLM usage privacy: anonymous aggregates, run snapshots, and book-deletion cleanup (design)

> **Status:** Planning draft 2026-12-24 — design and plan only, no implementation.
> **Date:** 2026-12-24.
> **Type:** **Lane A** (`AGENTS.md`, two lanes): schema/data change, changed wire
> response for run detail and changed book-deletion behaviour owe a design doc,
> a plan, one implementer and one reviewer per task, one whole-branch review and
> an E2E leg.
> **Origin:** audit finding C/05 (Plan "Gesamtbericht", section C, 05 hoch):
> "Buchbezogene KI-Texte und Einzelaufrufdaten entfernen, nur anonyme
> Verbrauchssummen behalten. Protokolle und Altbestände bereinigen; nach
> Buchlöschung keine zu löschenden Textkopien, andere Bücher intakt.
> Aufbewahrung und Grenzen externer Sicherungen dokumentieren."
> Architecture session guard rail: "C/05: Buchbezogene KI-Texte und Aufrufdaten
> loeschen, nur anonyme Verbrauchssummen behalten; spaetere Reset-Ruecknahmedaten
> ebenfalls loeschen; Sperrreihenfolge mit 07 abstimmen."
> **Lead decisions (24.12. 21:35 UTC):**
> (A) Lane A with this design and its plan; (B) knowledge runs keep per-run
> usage as an aggregated snapshot on `analysis_runs`, read by the UI instead
> of `llm_calls`; (C) the settings failure mark stays slim — only a safe error
> category/code and timestamp on `provider_profiles`, same migration;
> (D) book deletion deletes the book's `jobs` rows in the same transaction as
> `delete_novel`; (E) design and plan target current main with PR #1542
> (finding 07, `fix/07-output-limit-per-attempt`, commit `f541f124f7`) merged
> first; implementation does **not** stack on an open #1542. If #1542 is still
> open when implementation starts, the coordinator reports to the lead and does
> not build on an old interface.
> **Approval and architecture status (24.12. 21:30 UTC):** the architecture
> session answered the forwarded short summary with a usage-limit error
> (resets 2026-12-25 06:17 UTC) and is unreachable until then. The lead
> approved implementation on the written guard rails of 24.12. 17:32 UTC:
> remove book-related AI texts and call data, keep only anonymous consumption
> sums, order after finding 07 (merged before 05), no new registry, provider,
> retry or streaming infrastructure, existing task keys kept, and reset-undo
> data only as a v3 contract note in the documentation. This design and plan
> are authoritative; deviations or new schema proposals go to the lead first.
> The architecture feedback is still pending.
> **Authority:** v2 architecture spec
> `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`;
> `docs/_shared/CONSTRAINTS.md` (nine rules; rule 2 E2E, rule 4 user-owned
> rows, rule 5 i18n, rule 6-8 evidence);
> `docs/superpowers/specs/2026-12-12-uniform-run-contract-design.md` (contract
> 2.1 run record); `docs/superpowers/specs/2026-11-09-llm-usage-view-design.md`
> (contract 2.8 usage summary); PR #1542's writer interface as the reference
> already merged into main.
> **Verified:** 2026-12-24 against main `ade80f3b4` (this worktree) and PR
> #1542 `f541f124f7`; every code location named below was read in those trees.

## 1. Intent and why

Today `llm_calls` is the one per-call audit table (`app/kernel/llm/models.py:221-279`).
Each row carries `prompt_text` and `response_text` (capped at 64 KB,
`audit.py:34-43`), `novel_id`, `job_id`, `run_id`, `prompt_key`,
`profile_id`, `error`, `error_code`, tokens, cost, latency and status. The
table has no foreign key to a novel on purpose (`models.py:9-13,245-254`), so
book deletion leaves the rows behind with their texts and identifiers. The
same unbounded table feeds:

- the anonymous usage summary (`app/kernel/llm/usage.py:105-188`, route
  `GET /api/llm-calls/summary`, `UsagePage.tsx`);
- the per-run usage record and per-call list
  (`app/capabilities/knowledge/repository.py:834-990`, `runs.py:107-159`,
  `RunHistory.tsx`);
- the settings failure mark, which reads the newest row per profile
  (`app/capabilities/settings/models_crud.py:335-358`).

After PR #1542 every real provider attempt is booked individually in its own
transaction under a caller-generated attempt UUID through `book_call`
(`audit.py` in `f541f124f7`). That makes failed attempts and retries honest,
but multiplies surviving per-call texts and book identifiers.

The finding asks for one coherent cut: keep only **anonymous** consumption
sums, remove book-related AI texts and per-call data, keep per-run history
useful without per-call rows, clean legacy rows in the upgrade, delete a
book's AI-related records with the book, and document what stays outside the
app's reach (backups and stdout logs).

## 2. Goals, non-goals, anti-goals

**Goals**

- G1 — No AI prompt, response, error sentence, book identifier, run/job/profile
  identifier or prompt key is stored in the usage accounting after this cut.
  The usage table holds only daily anonymous buckets keyed by user, UTC day,
  task key, provider kind and model.
- G2 — Every booked provider attempt still counts exactly once, including
  failed attempts, retries and attempts of failed jobs (07's durable booking
  contract), and unknown consumption (NULL tokens/cost) stays distinguishable
  from zero.
- G3 — Knowledge run history keeps its per-run usage record from an
  aggregated snapshot written once with the run's terminal outcome.
- G4 — The settings failure mark keeps working from a slim safe pair on the
  profile: a closed `ErrorCode` string and a timestamp, never raw text.
- G5 — Deleting a book deletes the book's `jobs` rows in the same transaction;
  no orphaned book-related job or call row remains. Other books and the
  anonymous totals stay intact.
- G6 — The Alembic upgrade aggregates legacy `llm_calls` rows into the
  buckets, backfills run snapshots and profile marks, cleans legacy orphan
  book jobs, deletes the old rows and drops the table — transactionally and
  idempotently, tested on an empty and a populated database.
- G7 — Installation documentation gains a concrete retention-and-external-
  backups section with cross-references; the v3 reset-undo rule is recorded as
  a contract note only.
- G8 — The affected E2E legs run green and one new E2E leg proves book
  deletion leaves no book AI data while anonymous totals remain.

**Non-goals**

- No new registry, provider, retry, streaming or background-job
  infrastructure. No new route beyond the existing `/api/llm-calls/summary`
  and knowledge run reads.
- No change to prompt/response rendering, provider adapters, retry policy,
  output-limit threading, or `ask_structured`'s parse/repair logic
  (07 stays).
- No change to user-authored book content or its existing cascades (chapters,
  scenes, entities, suggestions, findings, source versions, evidence spans,
  chat turns, proposals, scene versions, prompt overrides/revisions). Those
  are not AI call logs.
- No implementation of reset undo (v3, not on main; contract note only).
- No new authentication or encryption work.

**Anti-goals**

- No second per-call log or shadow copy under another name. The attempt-key
  ledger holds no call facts (section 3.2).
- No "unknown becomes 0": token/cost sums stay NULL when the recorded calls
  did not report them; buckets carry explicit unknown/priced counters.
- No book/run/job/profile link in the usage table — not even nullable columns
  reserved "for later".
- No retroactive reduction of anonymous totals when a book is deleted.

## 3. Data model

Four schema changes, one migration (section 7). All new user-owned tables
carry `user_id` with the standard `users.id` `ON DELETE CASCADE` FK.

### 3.1 Anonymous daily usage bucket — `llm_usage_daily` / `LlmUsageDaily`

One row per `(user_id, UTC day, task_key, provider_kind, model)`. No
`novel_id`, `run_id`, `job_id`, `profile_id`, `prompt_key`, text, error
sentence or per-call timestamp.

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `user_id` | UUID | no | PK; FK `users.id` ON DELETE CASCADE (overrides `UserOwned`'s single index; composite PK leads with it) |
| `day` | DATE | no | PK; UTC calendar day of the attempt's booking timestamp (`created_at.date()`) |
| `task_key` | String(100) | no | PK; e.g. `knowledge.check-consistency` |
| `provider_kind` | String(40) | no | PK |
| `model` | String(200) | no | PK |
| `calls` | Integer | no | attempts booked (default 0) |
| `errors` | Integer | no | booked attempts with `status == "error"` (default 0) |
| `input_tokens` | BigInteger | no | sum of reported input tokens (default 0) |
| `input_tokens_unknown` | Integer | no | count of calls with NULL input tokens (default 0) |
| `output_tokens` | BigInteger | no | sum of reported output tokens (default 0) |
| `output_tokens_unknown` | Integer | no | count of calls with NULL output tokens (default 0) |
| `cost_usd` | Float | no | sum of priced costs (default 0.0) |
| `priced_calls` | Integer | no | count of calls with non-NULL cost (default 0) |

Primary key `(user_id, day, task_key, provider_kind, model)`. No extra index:
every read filters `user_id` first and the PK leads with it. `unpriced_calls`
is not stored: it is `calls - priced_calls`.

**Unknown vs zero in the bucket (read rule).** A bucket can contain calls
that reported a figure and calls that did not. The read reproduces contract
2.8's settled O2 semantics:

- input tokens: NULL iff `input_tokens_unknown == calls` (no call in the
  group reported a value), otherwise the stored `input_tokens` sum (a real
  reported zero stays 0);
- output tokens: same rule;
- cost: NULL iff `priced_calls == 0`, otherwise the stored `cost_usd` sum
  (a priced-at-zero fake/local call has `priced_calls > 0` and reports
  `0.0`, never NULL);
- `priced_calls` / `unpriced_calls` are returned beside the cost sum as
  today.

`cost_usd` keeps the existing `Float` shape; totals round to 6 decimals in
`_totals` as today, groups keep the SQL sum. A bucket row is created with the
attempt's values on first insert and incremented atomically on conflict
(`ON CONFLICT ... DO UPDATE SET calls = llm_usage_daily.calls + EXCLUDED.calls,
...`), so concurrent bookings serialise on the bucket row without lost
updates.

### 3.2 Per-attempt idempotency ledger — `llm_attempt_keys` / `LlmAttemptKey`

The finding removes per-call data; 07 still requires that booking the same
attempt twice (retry, process crash between provider and terminal commit,
concurrent booking) increments the bucket exactly once, while each distinct
failed attempt counts individually. That needs one durable dedup token per
attempt. The smallest honest token is the attempt UUID itself:

| Column | Type | Notes |
| --- | --- | --- |
| `attempt_id` | UUID | primary key; the caller-generated UUID PR #1542 creates before each provider attempt |
| `user_id` | UUID | NOT NULL; FK `users.id` ON DELETE CASCADE; inherited user index for cascade scoping |
| `created_at` | DateTime(timezone=True) | NOT NULL; booking time (UTC); indexed (`ix_llm_attempt_keys_created_at`) for pruning |

That is the whole row: no task key, model, provider kind, status, tokens,
cost, latency, text, book id, run id, job id or prompt key. It cannot tell
what was asked, by which model, whether it succeeded or what it cost; it only
proves the owner booked this opaque attempt id at this time so a duplicate
booking is ignored.

**Trade-off (recorded).** Keeping pure anonymous sums with durable
exactly-once booking and no per-attempt row is impossible across process
deaths: without a durable key the retry must either double-count or skip an
attempt that was never booked (at-most-once loses a failed attempt, violating
07's "failed attempts counted individually"). Tying idempotency to a job/run
row would leak a book/run link into the audit path and fail for chat,
proposals, streams and settings tests where no durable run exists; it would
also break when book deletion removes the job row. The opaque ledger is
therefore the justified minimum. It is not "per-call data" in the finding's
sense: the finding's risk is prompt/response/error text and per-call detail
attributable to a book or run; the ledger holds only an unguessable random
key, owner and booking time.

**Retention and pruning.** Constant `ATTEMPT_KEY_RETENTION_DAYS = 30` in
`app/kernel/llm/audit.py`. Every successful booking transaction runs a
per-user prune (standing rule 4: the owner predicate rides the bulk write):

`DELETE FROM llm_attempt_keys
WHERE user_id = :user_id AND created_at < :now - interval '30 days'`

against the `created_at` index (a range delete that touches nothing until
that user's keys age out; one indexed statement per booking, no scheduler or
new infrastructure). Another user's expired keys stay until that user next
books. A duplicate banked after its key aged out would double-count one
attempt; no normal path can re-book an attempt id 30 days later (attempt ids
live only for one handler execution or one stream). Deleting an account/users
cascades its keys immediately. Book deletion does **not** need to touch the
ledger because the ledger holds no book link or book data; the key expires on
the same 30-day clock.

**Booking algorithm (one transaction, own short session, shielded):**

1. `created_at = datetime.now(UTC)`, `day = created_at.date()`.
2. `INSERT INTO llm_attempt_keys (attempt_id, user_id, created_at) VALUES (...)
   ON CONFLICT (attempt_id) DO NOTHING RETURNING attempt_id`. If no row is
   returned, the attempt was already booked: commit/no-op and return without
   touching the bucket or profile mark.
3. Compute cost with the existing truth table
   `compute_cost(info, input_tokens=..., output_tokens=..., base_url=..., kind=...)`
   (`app/kernel/llm/catalog.py`).
4. Upsert the bucket row for `(user_id, day, task_key, provider_kind, model)`
   adding: `calls += 1`; `errors += 1 if status == "error" else 0`;
   `input_tokens += COALESCE(input_tokens, 0)`;
   `input_tokens_unknown += 1 if input_tokens IS NULL`; output likewise;
   `cost_usd += COALESCE(cost, 0.0)`; `priced_calls += 1 if cost IS NOT NULL`.
5. Update the profile failure mark (section 3.4).
6. Prune expired keys (above).
7. Commit. Any exception is logged as `logger.exception("%s audit failed",
   task_key)` and never raised into the caller; the rollback removes key,
   bucket change and mark together.

### 3.3 Analysis run usage snapshot — columns on `analysis_runs`

Add six nullable-sum columns to `app/capabilities/knowledge/models.py`
`AnalysisRun` (and matching model declarations):

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `usage_calls` | Integer | no, server_default `0` | booked attempts attributed to this run's committing execution |
| `usage_errors` | Integer | no, server_default `0` | failed attempts among them |
| `usage_input_tokens` | BigInteger | yes | strict sum: NULL when any counted attempt did not report input tokens (or no calls) |
| `usage_output_tokens` | BigInteger | yes | same |
| `usage_cost_usd` | Float | yes | strict sum: NULL when any counted attempt is unpriced (or no calls) |
| `usage_latency_ms` | Integer | yes | sum of attempt latencies; NULL when no calls |

Strictness keeps the existing `UsageRead` reading
(`repository.py:907-990`, "unknown is never read as zero"): a run with one
priced and one unpriced call reads cost NULL; a deterministic run (no provider
call) reads `calls: 0, errors: 0` and every sum NULL. A real reported zero
remains 0.

**When written.** `finish_run(session, run, outcome, *, usage: RunUsageSnapshot)`
(`app/capabilities/knowledge/evidence.py:250`) writes `outcome` and the six
snapshot columns once in the handler's terminal commit. The guard on
`run.outcome is not None` also protects the snapshot. Handlers
(`extraction.py`, `consistency.py`) create a `RunUsageAccumulator`, add one
`AttemptUsage` in each audit callback, and pass `accumulator.snapshot()` to
`finish_run`. Deterministic runs pass an empty accumulator snapshot. The
knowledge-specific accumulator, snapshot and attempt types live in the
knowledge capability (`app/capabilities/knowledge/usage_snapshot.py`), not
the kernel:

- `AttemptUsage(input_tokens, output_tokens, cost_usd, latency_ms, failed)`;
- `RunUsageAccumulator.add(attempt)` / `.snapshot() -> RunUsageSnapshot`;
- `RunUsageSnapshot(calls, errors, input_tokens, output_tokens, cost_usd,
  latency_ms)`;
- the shared pricing helper `attempt_cost(resolved, input_tokens, output_tokens)`
  stays in `app/kernel/llm/usage.py` so the bucket writer and the snapshot
  accumulator compute the same cost from `ResolvedProvider`.

**Failed and retried job attempts accounting.** Every provider attempt is
booked into the anonymous bucket immediately (section 4), including attempts
of a handler execution that later raises and is retried by the lane. A failed
execution commits no `analysis_runs` row, so no run snapshot exists for it;
its attempts live only in the anonymous totals. The snapshot of the
eventually committed run covers the attempts made by that committing
execution (a parse-failed first attempt plus its repair retry inside the same
execution count as 2 calls / 1 error; a rerun after a dead outcome write finds
the committed run through `run_for_job` and writes nothing new). This is a
deliberate consequence of anonymity: per-run attribution of an aborted
execution dies with the execution; the aggregate keeps it.

**Existing rows (migration).** The data migration backfills every
`analysis_runs` row from `llm_calls` with the old attribution predicate and
strict reading (`repository.py:834-990`): `calls` = count of calls where
`user_id` matches and (`run_id = run.id` OR (`run_id IS NULL` AND
`job_id = run.job_id`)); `errors` = calls where `status <> 'ok' OR
error_code IS NOT NULL`; input/output tokens and cost sum only when every
counted call reported them, else NULL; latency sums (column was NOT NULL) or
NULL when no calls. Runs with no calls get `calls = 0, errors = 0`, sums
NULL. This reproduces the old read exactly.

**Read path and UI.** `RunRead.usage` keeps its exact `UsageRead` shape
(`calls, errors, input_tokens, output_tokens, cost_usd, latency_ms`) and is
assembled from the snapshot columns in `runs.py`; `RunDetailRead` loses its
`calls` list and `RunCallRead` is removed (no per-call rows exist anymore;
the detail still carries outcome, source metadata, findings references and
the one usage record). `RunHistory.tsx` removes the "Calls" list block
(`RunHistory.tsx:343-368`) and keeps the usage line and usage detail read
from `data.usage`; unknown values already render as "unrecorded"/dash, never
as invented zero. Remove the unused `knowledge.dock.runCallsHeading` key
from the en/de/fr knowledge catalogs (rule 5: same keys in every catalog).
The changed public shape updates `web/lib/api/schema.d.ts` through the
existing generator.

### 3.4 Slim settings failure mark — columns on `provider_profiles`

Add two nullable columns to `ProviderProfile` (`app/kernel/llm/models.py`):

| Column | Type | Notes |
| --- | --- | --- |
| `last_error_code` | String(40) | a closed `ErrorCode` wire value (`app/kernel/errors.py:15-59`), NULL when the newest call was not a coded failure |
| `last_error_at` | DateTime(timezone=True) | UTC booking timestamp of that newest call |

No message, no provider response, no prompt, no book or run reference. The
booking transaction updates it in the same short transaction as the bucket
(section 4): a coded failure sets the pair when the profile's stored mark is
absent or not newer (`WHERE last_error_at IS NULL OR last_error_at <=
:created_at`); a clean call or a code-less failure (consumer-interrupted
stream) clears the pair under the same timestamp guard. This mirrors the old
`_last_failure` rule (`models_crud.py:335-358`) without a per-call scan and
keeps a late-completing older attempt from overwriting a newer verdict.

The settings read becomes direct: `models_crud.states` and `state` build
`ModelState` from the profile row's `last_error_code` / `last_error_at`
(remove `_last_failure` and its per-profile query); route and UI shape are
unchanged (`settings/provider_schemas.py:149-150`,
`modelsSection.tsx:332-335`, `diagnoseSection.tsx:143,260`). Migration
backfills the pair from the newest `llm_calls` row per `(user_id,
profile_id)` when that row is `status = 'error'` with a non-NULL
`error_code`; all other profiles stay NULL.

## 4. Call interface and writers

### 4.1 Final interface after 05 (and after #1542 on main)

`app/kernel/llm/audit.py` exposes:

```python
async def book_attempt(
    *,
    attempt_id: UUID,
    user_id: UUID,
    task_key: str,
    provider_kind: str,
    model: str,
    latency_ms: int,
    status: str,                 # "ok" | "error" (OK/ERROR)
    error_code: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    profile_id: UUID | None = None,
    base_url: str | None = None,
    kind: str | None = None,
    info: ModelInfo | None = None,
) -> None
```

It performs the durable idempotent booking of section 3.2: own shielded
`Session()`, short transaction, `ON CONFLICT` key insert, bucket upsert,
profile mark update, retention prune, commit; logs and swallows audit errors
under `task_key`. No text parameters exist, so no caller can pass a prompt,
answer, error sentence, book id, run id, job id or prompt key into the
storage layer.

`record_call` and `book_call` are removed (record_call's session-bound work
is gone; book_call's durable transaction is the base of book_attempt).
`CAP`, `_capped` and the `LlmCall` model are removed.

`audited_stream(resolved, request, *, user_id, task_key)` keeps its role as
the one streaming finalizer but loses `novel_id` and `prompt_key` and never
assembles prompt/response text for storage: it generates `attempt_id = uuid4()`
before the provider call, tracks status, `error_code`, usage and latency, and
in its shielded `finally` calls `book_attempt(...)`. `pieces` is no longer
accumulated for auditing.

`ask_structured(provider, prompt, *, schema, parse, audit, max_tokens=None)`
(PR #1542's threading and attempt-id generation) stays. `AuditedCall` drops
its text fields (`prompt`, `answer`, `failure_text`) and keeps facts needed
for booking: `attempt_id`, `latency_ms`, `usage`, `parse_error`, `failure`.
Prompts and answers remain local variables of the provider request and parse
path; they are never collected for the audit. Callers map each attempt in
their audit callback to `book_attempt` with:

- `attempt_id=call.attempt_id`;
- `status="error"` if `call.failure is not None` or `call.parse_error is
  not None`, else the caller's status;
- `error_code`: the existing mapping's closed code
  (`error_code(call.failure)` when the provider raised,
  `ErrorCode.EXTRACTION_FAILED` for a malformed answer, otherwise the
  caller's code), never exception text;
- token counts from `call.usage` (NULL when absent), `latency_ms`,
  resolved provider facts (`resolved.kind`, `resolved.model`,
  `resolved.profile_id`, `resolved.base_url`, `resolved.info`).

Knowledge handlers additionally add an `AttemptUsage` (from
`app/capabilities/knowledge/usage_snapshot.py`) to their
`RunUsageAccumulator` in the same callback, computing cost with the kernel's
`attempt_cost(resolved, input_tokens, output_tokens)`.

**What PR #1542 contributes and what changes:**

- Replaced/removed by 05: `LlmCall` table and model; `record_call`;
  `book_call` (replaced by `book_attempt`); prompt/response/error/book/run/
  job fields in the writer signature; `audited_stream`'s book/prompt
  parameters and text assembly; `book_call`'s `LLM_CALL_COLUMNS` tests and
  database assertions on `llm_calls`.
- Kept unchanged from 07: `max_tokens` threading everywhere (all call sites
  pass the resolved reservation or `DEFAULT_MAX_TOKENS` 4096); attempt-id
  generation before every real provider attempt (in `ask_structured` and
  `audited_stream`, carried on `AuditedCall.attempt_id`); booking every
  attempt including failed/raising/parse-failed attempts; durable own-short-
  transaction booking; keeping missing token counts NULL instead of zero
  (including Anthropic's missing input tokens); `AuditedCall.failure` to
  distinguish a raising attempt.
- 05 adds to 07's contract: the anonymous bucket instead of a call row, the
  opaque key ledger, the profile failure mark, the run snapshot accumulator,
  and the absence of any stored text or subject link.

### 4.2 Call sites (after #1542 on main)

- `app/capabilities/chat/turns.py`, `freechat.py`, `router.py`,
  `interviews.py`: drop `novel_id`/`prompt_key` from writer calls; keep
  attempt ids and failure/parse mapping; text stays in turn/chat request
  handling only.
- `app/capabilities/knowledge/extraction.py`, `consistency.py`: audit
  callback books with `book_attempt` and accumulates `AttemptUsage`; create
  `RunUsageAccumulator`, pass snapshot to `finish_run`; remove
  `novel_id`/`run_id`/`job_id`/`prompt_key` args.
- `app/capabilities/writing/proposals.py`,
  `continuation_routes.py`: drop text/novel arguments; keep attempt ids.
- `app/capabilities/prompts/router.py`: `audited_stream` signature change;
  preview draft text is not persisted.
- `app/capabilities/settings/models_crud.py`: model test/probe uses
  `audited_stream` with no text storage; failure mark read from profile.
- No call site passes prompt/response/error text to storage; texts are never
  serialized into the ledger, bucket or snapshot.

### 4.3 Lock order with 07 (architecture guard rail)

One booking transaction touches, in this fixed order: (1) insert the new
`llm_attempt_keys` row, (2) upsert one `llm_usage_daily` row (row lock on
the bucket key), (3) atomic `UPDATE provider_profiles` (row lock, guarded by
`last_error_at` comparison), (4) range-delete this user's expired keys. No
other path acquires these tables in a different order: settings saves touch
`provider_profiles` only; book deletion locks `novels` FOR UPDATE first,
then touches `jobs` (no bucket/profile key); the handler's run snapshot is
written on
`analysis_runs` in the handler's terminal transaction, after booking short
transactions have committed. No long transaction holds a bucket lock while
waiting on a profile row or a job/novel row. This ordering is the contract
with 07 and is recorded here for the architecture session; 07 has no
migration, so the two changes compose on main after #1542 lands.

## 5. Reads, routes and UI

- `GET /api/llm-calls/summary` (`app/kernel/llm/router.py:41-48`) keeps its
  path, query vocabulary `days ∈ {0,7,30,90}` and response model
  `UsageSummary` / `TaskUsage` / `ModelUsage` / `UsageTotals` unchanged.
  `summarise` (in `app/kernel/llm/usage.py`) reads `llm_usage_daily`
  instead of `llm_calls`: one grouped query over buckets within the window,
  aggregated per task and per (model, provider_kind) with the same
  `GROUPING SETS` shape and ordering (calls desc, then key). `days=0` is
  all time; otherwise the window is UTC-day granular: include buckets with
  `day >= (now(UTC) - timedelta(days=days - 1)).date()`. A days=N period is
  N UTC calendar days including today (today and the N-1 prior days, each
  whole). This is the one documented contract adjustment: period filtering
  coarsens from exact timestamp to whole UTC days; a 7-day selection covers
  seven dates, never eight.
  Unknown/zero rules from section 3.1 and total summation from by-task groups
  keep the existing invariants (`sum(by_task.calls) == totals.calls`,
  by-model partitions the same snapshot).
- `GET /api/knowledge/novels/{id}/runs` and
  `GET /api/knowledge/runs/{id}`: `RunRead.usage` from snapshot columns;
  `RunDetailRead` drops `calls` and `RunCallRead` disappears.
  `repository.py` removes `RunCallFacts`, `calls_for_runs`,
  `usage_for_runs`, `facts_for_calls`, `usage_facts_for`,
  `usage_for_run`; `runs.py` no longer queries `llm_calls`.
- `UsagePage.tsx` / `usageQuery.ts`: no shape change; props and rendering
  stay as they are.
- `RunHistory.tsx`: remove the per-call list block; the row and detail keep
  `usageLine`, token text and unrecorded rendering for NULL sums. Remove
  `knowledge.dock.runCallsHeading` from all knowledge catalogs and update
  `KnowledgeDock.test.tsx` / fixture objects to drop `calls`.
- Settings AI-rules UI: no shape change; `last_error_code` / `last_error_at`
  labels keep rendering the existing safe code.
- `web/lib/api/schema.d.ts` regenerated (`just generate`), not edited by hand.

## 6. Book deletion and legacy cleanup

### 6.1 `delete_novel`

`app/capabilities/writing/novels.py:465-481` runs today one `DELETE FROM
novels` and commits. It becomes one transaction:

1. verify the novel exists for the owner and lock its row FOR UPDATE (an
   absent or foreign novel answers 404 with no side effects). This lock is
   first, before any job row is touched: it waits for every active handler's
   foreign-key KEY SHARE lock on the novel to commit, so a handler that
   reports progress on its own session is never blocked by a delete that
   already holds its job row (the deadlock the lock order closes);
2. capture the novel's chapter ids (for legacy jobs that carry only
   `chapter_id`);
3. `DELETE FROM jobs WHERE user_id = :user_id AND (payload->>'novel_id' = :id
   OR payload->>'chapter_id' IN (:chapter_ids))` — the payload stores the
   book id as text (`enqueues.py` adds `novel_id` to every knowledge job
   payload); the chapter arm covers pre-rollout extraction jobs whose payload
   names only the chapter; a job an enqueue committed just before this lock
   is visible and deleted;
4. `DELETE FROM novels WHERE id = :id AND user_id = :user_id` (existing
   cascade: chapters, scenes, entities, suggestions, findings, source
   versions/evidence/runs/run_sources, chat sessions/turns, proposals/hunks,
   scene versions, prompt overrides/revisions, daily words; `documents`
   survive as library rows);
5. one commit.

Enqueues close the other race: both enqueue doors (`knowledge/base.py`
ownership check plus `knowledge/enqueues.py` lane lock) take the owned novel
row FOR KEY SHARE (compatible with active handlers and other enqueues,
conflicting with delete's FOR UPDATE), recheck existence under it and hold it
through the job insert commit. A concurrent delete therefore either waits for
the enqueue and then deletes the committed job, or commits first and the
enqueue rejects the missing novel — never an orphan job for a deleted book.

No `llm_calls` cleanup is needed after this cut because no `llm_calls` table
exists and buckets have no book link; the anonymous totals already counted
that book's calls stay and other books' jobs/rows are untouched. The jobs
table keeps no FK to novels, so the explicit delete is the guarantee; the
matching predicate is a JSON text comparison (`Job.payload['novel_id'].as_string()`
in SQLAlchemy), user-scoped via the indexed `jobs.user_id`; jobs history is
small on a single-user installation and book deletion is rare, so no new
column or JSON index is added. A running job whose row is deleted has no row
to update; its handler committing a run against the deleted novel rolls back
on the FK and leaves no half-written state, and no new job row survives.

### 6.2 Legacy cleanup in the migration

The upgrade deletes jobs rows that are already orphaned in existing
databases: payload has `novel_id` but no matching novel for the same owner,
or payload has no `novel_id` and its `chapter_id` matches no current
chapter. Jobs whose book/chapter still exists are kept as that book's history
and will be removed by 6.1 when the book is deleted, but a surviving legacy
book-related AI job (payload carrying `novel_id` or `chapter_id`, or a
`knowledge.extract-entities`/`knowledge.check-consistency` task key) with an
error text has that error replaced by a fixed safe diagnostic sentence
(`AI job failed; error details were not retained.`); status, progress, retry
count, payload and result are preserved. Older parse failures could persist a
rejected answer excerpt through `jobs.error` (`parsing.py` no longer echoes
the rejected answer for new failures). No other table needs a data cleanup:
all other AI/book rows cascade on novel delete; `source_versions`,
`evidence_spans`, `consistency_findings`, suggestions, chat turns/proposals
are book content with existing cascades and are not call logs.

## 7. Alembic migration

One revision, generated by `just db-revision "llm usage privacy"` (expected
file `app/kernel/db/migrations/versions/<rev>_llm_usage_privacy.py`; the
12-hex revision id is assigned by the tool — placeholder `b7e4c1a9f203` in
the plan). `down_revision = "dd4b8de714ac"` (the head at plan time; PR #1542
adds no migration, and the implementation rebases the revision on the
then-current head if another migration landed first).

**Upgrade steps, in order, inside one transaction** (PostgreSQL transactional
DDL; the whole upgrade commits or rolls back):

1. **DDL** — create `llm_usage_daily` (PK and columns of 3.1), create
   `llm_attempt_keys` (PK, FKs, `ix_llm_attempt_keys_created_at`, user
   index), add the six `usage_*` columns to `analysis_runs` (counts NOT NULL
   default 0; sums nullable), add `last_error_code` / `last_error_at` to
   `provider_profiles`.
2. **Backfill run snapshots** from `llm_calls` while it still exists, by the
   section 3.3 predicate and strict formulas, batched over runs (e.g. 5,000
   runs per UPDATE, ordered by created_at/id) to bound statement memory.
   Idempotent: the same values are recomputed on re-execution.
3. **Backfill profile failure marks** from the newest `llm_calls` row per
   `(user_id, profile_id)` (`ORDER BY created_at DESC, id DESC`, tie broken
   deterministically): set the pair only when that row has `status = 'error'`
   and a non-NULL `error_code`; otherwise leave NULL. Idempotent.
4. **Move legacy calls into buckets**, batched (e.g. 10,000 rows per
   statement, ordered by created_at, id): a `WITH moved AS (DELETE FROM
   llm_calls WHERE id IN (SELECT id FROM llm_calls ORDER BY created_at, id
   LIMIT N) RETURNING user_id, (created_at AT TIME ZONE 'UTC')::date AS day,
   task_key, provider_kind, model, status, input_tokens, output_tokens,
   cost_usd) INSERT INTO llm_usage_daily ... SELECT ... FROM moved GROUP BY
   ... ON CONFLICT (user_id, day, task_key, provider_kind, model) DO UPDATE
   SET calls = llm_usage_daily.calls + EXCLUDED.calls, ...`. Per group:
   `calls = count(*)`; `errors = count(*) FILTER (WHERE status = 'error')`;
   `input_tokens = COALESCE(sum(input_tokens), 0)`;
   `input_tokens_unknown = count(*) FILTER (WHERE input_tokens IS NULL)`;
   output likewise; `cost_usd = COALESCE(sum(cost_usd), 0.0)`;
   `priced_calls = count(cost_usd)`. Repeat until `moved` returns no rows.
   Because each batch deletes exactly the rows it aggregates and the upsert is
   additive, executing the mover again on an empty table changes nothing
   (idempotent); a crash rolls the whole transaction back.
5. **Delete legacy orphan book jobs and scrub book job errors** per
   section 6.2: text comparison of JSON extraction against the current
   `novels` / `chapters` ids (same owner), then replace legacy failed
   book-related AI job error text with the fixed safe diagnostic sentence
   while preserving status and retry fields.
6. **Drop `llm_calls`** (table and its indexes/constraints). No other table
   remains with prompt/response/error/call columns.

**Downgrade.** `downgrade()` raises `RuntimeError` after the repo's convention
(ADR-103): the removed per-call rows and their texts cannot be reconstructed
from aggregates, and the history never runs destructive DDL downward. The
pre-migration dump that `prepare_database` writes to `/backups` before this
upgrade is the return path; it still contains the old `llm_calls` texts until
the operator rotates it (documented in section 10).

**Migration tests** (database-backed, including the models-vs-history gate
`diff_against_models`):

- empty database at the previous head → upgrade to new head creates tables and
  columns, no rows, model diff empty, one head;
- populated database seeded at the previous head (users, novels/chapters,
  analysis runs with calls by `run_id` and job fallback, provider profiles
  with newest success/coded failure/code-less error, priced/unpriced/NULL
  token/cost rows, multiple tasks/models/days, book-related jobs incl. legacy
  chapter-only, orphan rows and a failed book job whose error carries a
  rejected-answer marker, plus an unrelated job error that must stay) →
  upgrade produces exact buckets, snapshots, profile marks, orphan-job
  cleanup, scrubbed failed-job error text with preserved status/retry,
  drops `llm_calls`, totals equal the old summary read and quotes/answers
  (including the job error marker) do not appear in any surviving table;
- re-run/idempotency: a second Alembic upgrade is a no-op; invoking the data
  mover on the emptied table adds no bucket rows or changes (test helper
  factor out or execute the SQL twice before drop);
- downgrade raises and leaves schema untouched.

## 8. Retention, deletion and external reach

**Kept in the database after 05:**

- `llm_usage_daily`: anonymous daily sums (per user, UTC day, task, provider
  kind, model; calls/errors, known token/cost sums, unknown/priced counts).
  Retained indefinitely (the all-time Usage period reads it) and **not**
  reduced by book deletion; removed only with the user row (account delete) or
  the database.
- `llm_attempt_keys`: opaque attempt id + owner + booking time, pruned after
  30 days per user on that user's booking path; removed with the user row.
- `analysis_runs` usage snapshot columns: per-run aggregated usage, deleted
  with the run → deleted with the novel cascade.
- `provider_profiles.last_error_code` / `last_error_at`: one safe closed
  code and time per profile; replaced/cleared by newer calls; deleted with the
  profile.
- Existing book content and job history for a book: until the book is deleted
  (section 6), other books unaffected; legacy failed book-related AI job error
  text is scrubbed by the upgrade (section 6.2), and new failures no longer
  echo rejected answers.

**Deleted/not stored by 05:** per-call rows (whole `llm_calls` table), prompt
texts, response texts, error sentences in usage accounting, book/run/job/
profile/prompt-key links, per-call latency/status/token/cost records,
truncated text flags. Saved conversations, proposals, scenes and other
generated book content are not usage accounting; they follow their own
book/session retention and deletion rules. Book deletion removes the book's
jobs rows, runs, runs' snapshots and all cascade book content in the same
transaction.

**Outside the app's reach (documented, not app-deletable):** pre-upgrade and
daily logical dumps (automatic `/backups` volume and off-host copies),
PostgreSQL/disk snapshots, and server stdout/stderr logs captured by Docker,
journald or the operator. The app writes no log files and rotates no logs;
container log retention is external. Cloud models receive prompts under the
provider's own terms. Restoring an old dump brings back old rows/texts; only
the operator's backup rotation expires them. Any future v3 reset-undo storage
of book AI data follows the same deletion rule (section 9).

## 9. Reset-undo contract note (v3, future — not implemented)

On main today no reset-undo/restore history for AI call data exists. Prompt
revision history and scene versions around a user's own reset/restore are
user-authored content with existing novel cascades and are not part of this
change. Recording only the contract, inventing no table or code: any future
v3 reset-undo feature that stores book-related AI data or copies must (a) not
add per-call AI text/call logs outside the rules above, (b) delete its
book-related undo/restore rows in the same transaction as `delete_novel` (FK
CASCADE or explicit delete), (c) keep no row beyond the documented undo
window, and (d) never weaken the anonymous-bucket rule. This note goes into
the design record; no user-facing feature is claimed.

## 10. Documentation changes

Exact files/headings and meaning:

- `docs/user/install.md` — new subsection `### Retention, deletion, and the
  limits of backups` under `## Backups` (before `### Daily copy`). Content:
  what Narrare's AI usage accounting stores (anonymous daily totals; per-run
  usage snapshot; last safe failure code/time on a model profile; no prompts,
  answers, error sentences or per-call logs for those calls), that saved
  conversations, proposals, scenes and other generated book content are
  separate book/session content with their own deletion rules, how long each
  is kept (usage totals until deletion/install removal; attempt ledger 30
  days, pruned on the next booking by that user; run snapshot with the book;
  failure mark until replaced/cleared), what book deletion removes (all book
  data, AI job rows and runs in one database transaction) and what it does
  not (anonymous totals stay; other books untouched), that upgrades scrub
  legacy failed book-related AI job error text, what lies outside the app's
  reach (automatic pre-upgrade and daily dumps, off-host copies/snapshots,
  server stdout/stderr logs whose retention is the operator's/container
  runtime's; app writes no log files; cloud providers keep what they receive
  under their terms; restoring an old dump revives deleted data; upgrades
  aggregate legacy per-call rows, delete them and scrub legacy book job
  errors, but the pre-upgrade dump still holds them until rotated), and that
  a future reset-undo of book AI data will follow the same deletion rule.
- `README.md` — under `## Why local`, one sentence: AI usage accounting
  stores no prompts, answers or per-call logs and usage is anonymous totals;
  saved conversations and generated book content follow their own book/session
  deletion rules; deleted books lose their AI records and jobs inside the
  database while backups/logs outside the app keep older copies until the
  operator rotates them; link to
  `docs/user/install.md#retention-deletion-and-the-limits-of-backups`.
- `docs/user/guide.md` — under `## Providers, models, and output profiles`,
  one paragraph after the provider/driver paragraphs: no prompt/answer/per-call
  log storage in AI usage accounting, saved conversations and generated book
  content stay as book/session content until deleted, Usage shows only
  anonymous per-day totals, deleting a book removes its AI data and jobs,
  external backups/logs are the user's to expire; link to
  `install.md#retention-deletion-and-the-limits-of-backups`.
- `SECURITY.md` — under `## Threat model`, one bullet **Residual copies
  outside the app**: deleting a book or its runs cannot erase backups,
  dumps, snapshots or server stdout logs, nor what a cloud provider received;
  link to `docs/user/install.md#retention-deletion-and-the-limits-of-backups`.

No other user-facing text changes; no new i18n keys (one key removed from
the knowledge catalogs).

## 11. Affected files and registered architecture-session paths

**Registered architecture-session paths (lead forwards this list):**

- `app/kernel/llm/models.py` — remove `LlmCall`; add
  `LlmUsageDaily`, `LlmAttemptKey`; add `ProviderProfile.last_error_code`
  / `last_error_at`. Constants `OK`/`ERROR` stay.
- `app/kernel/llm/audit.py` — `book_attempt` (new), `audited_stream`
  (slimmed), delete `record_call`, `book_call`, `CAP`, `_capped`.
- `app/kernel/llm/usage.py` — `summarise` over `llm_usage_daily`;
  shared `attempt_cost`; remove `LlmCallRepository`. The knowledge-specific
  `RunUsageSnapshot`, `RunUsageAccumulator` and `AttemptUsage` live in
  `app/capabilities/knowledge/usage_snapshot.py`.
- `app/kernel/llm/repositories.py` — `ProfileRepository.mark_last_error`
  and `UsageAccountingRepository` (attempt key, daily bucket, per-user prune,
  grouped summary rows).
- `app/kernel/llm/router.py` — route/path/schema unchanged (no code change
  beyond docstring if any).
- `app/kernel/llm/structured.py` — `AuditedCall` slims (no text fields);
  keeps `attempt_id`, `failure`, `parse_error`, `usage`, `latency_ms`,
  `max_tokens`.
- `app/kernel/db/migrations/versions/<rev>_llm_usage_privacy.py` — new
  migration (revision as in section 7).
- `app/capabilities/knowledge/models.py` — `AnalysisRun` snapshot columns.
- `app/capabilities/knowledge/evidence.py` — `finish_run` takes
  `usage: RunUsageSnapshot`.
- `app/capabilities/knowledge/repository.py` — remove per-call usage read
  functions; `runs.py`/`schemas.py` read snapshot; `RunDetailRead.calls` /
  `RunCallRead` removed.
- `app/capabilities/knowledge/extraction.py`, `consistency.py` — booking
  and accumulator in audit callbacks; `runs.py`, `jobs.py` docstrings.
- `app/capabilities/settings/models_crud.py`, `model_types.py` — read
  profile mark columns; remove `_last_failure`.
- `app/capabilities/writing/novels.py` and `novel_repository.py` —
  `delete_novel` locks the owned novel FOR UPDATE first, deletes book jobs,
  then the novel, in one transaction; `app/capabilities/knowledge/base.py`
  and `enqueues.py` take the novel FOR KEY SHARE for the enqueue race guard.
- Chat/writing/prompts call sites listed in 4.2; frontend
  `app/capabilities/knowledge/web/RunHistory.tsx`, knowledge web tests and
  i18n catalogs; regenerated `web/lib/api/schema.d.ts`.
- Tests: kernel `test_llm_audit.py`, `test_llm_usage.py`,
  `test_llm_profiles.py`, `test_llm_resolution.py`,
  `test_llm_provision.py`, `test_structured.py`,
  `app/kernel/db/tests/test_migrations.py` (add new migration test file);
  knowledge `test_runs.py`, `test_extraction.py`,
  `test_consistency.py`, `test_evidence.py`; settings
  `test_models.py`, `test_llm_profiles.py`; writing
  `test_novel_management.py`, `test_continuation.py`,
  `test_proposals.py`, `test_prompts_writing.py`; prompts
  `test_prompts_preview_live.py`; chat tests; E2E
  `test_usage_e2e.py`, `test_runs_history_e2e.py`,
  `test_knowledge_flow_e2e.py`, `test_evidence_e2e.py`,
  `test_continuation_e2e.py`, `test_series_e2e.py`;
  new E2E `app/capabilities/knowledge/e2e/test_book_ai_data_deletion_e2e.py`.
- Docs: `docs/user/install.md`, `README.md`, `docs/user/guide.md`,
  `SECURITY.md`.

## 12. Settled decisions and open items

Settled by the lead (24.12. 21:35 UTC): A-E above; aggregate-only usage,
run snapshot, slim profile mark, job deletion with the book, #1542-first
implementation. Implementation gate: **PR #1542 must be merged to main before
the implementation task starts**; if it is still open, the coordinator reports
to the lead and does not build on the old interface.

No open product decisions remain. Implementation detail to pin at code time:
the exact generated Alembic revision id (placeholder `b7e4c1a9f203`) and the
exact final name of the kernel cost helper / accumulator fields, which follow
the names in sections 3.1-4.1 unless the architecture session records a
rename.
