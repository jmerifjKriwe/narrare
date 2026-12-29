# AI Execution and Settings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every real model call leaves Narrare through Pydantic AI behind the unchanged `TextProvider` seam, with its guarantees proved against the recorded behavior of the existing adapters and under the unchanged comparison procedure of the evaluation plan; the AI settings name what is in force, where a call goes and what it costs, can be reset per area with a preview and an atomic undo record that every successful changing reset replaces, and label a model's suitability only where a catalog statement proves it.

**Architecture:** `app/kernel/llm/execution/` builds one Pydantic AI model per call from the resolved provider. A guarded httpx2 transport dispatches each attempt once, refuses other destinations and drops credentials for keyless endpoints; it reports four data-minimal events to the one audit writer. `pydantic_ai.direct` requests are translated back into the kernel's `Delta | Usage | Done` events. The two real providers delegate to it and keep their names and constructors; the fake, the capability parsers and the SSE frames stay as they are. The OpenAI-shaped path is replaced in PR 1, the Anthropic path in PR 2 with its own proof over the product path. What both sides of a comparison need lands before the baseline. Settings extend the one cascade's answer with origin, destination, cost, reset effect and suitability. A coordinator at the application boundary resets model assignments and prompt overrides separately, each through its owner service and in one transaction; the undo record holds earlier assignments and references to prompt revisions and is replaced by every successful changing reset.

**Tech Stack:** Python 3.14 · `pydantic-ai-slim[openai]==2.84.0` (PR 1), `[openai,anthropic]` (PR 2) · `openai>=3.70.0` (the lock holds 3.58.0) · FastAPI · SQLAlchemy async · Alembic · React, TanStack Query, Vitest · the HTTP stand-ins in `app/kernel/testing/vendor.py`.

**Spec:** [Narrare v3](../specs/2026-12-22-narrare-v3-architecture-design.md), §C and §G with their paragraphs under "Compatibility" and "Required evidence" · [adoption plan](2026-12-22-narrare-v3-adoption.md), item 4 · [evaluation plan](2026-12-23-ai-evaluation-suite.md), "Migration comparison — binding before any replacement" · [ADR-102](../../architecture/decisions/ADR-102-provider-profiles-and-key-storage.md) · [standing constraints](../../_shared/CONSTRAINTS.md).

## Global Constraints

- The seam stays: `TextProvider` (`app/kernel/llm/contract.py:234-251`), `CompletionRequest` (`:122-133`), `CompletionEvent = Delta | Usage | Done` (`:142-167`). Consumers, `FakeProvider`, the capability parsers behind `ask_structured` (`structured.py:85`) and the frames of `answer_events` (`streaming.py:68-105`) keep their behavior.
- One retry policy bounds SDK, validation and job retries (v3 §C): one dispatch per call, no destination switch at run time, one corrective retry for structured answers, job attempts `2`. The policy lands before the replacement and every layer reads it.
- One booking: `book_attempt(*, attempt_id, user_id, task_key, provider_kind, model, latency_ms, status, error_code=None, input_tokens=None, output_tokens=None, profile_id=None, base_url=None, kind=None, info=None)` stays the only writer for stream and structured callers. Gesamtbericht 07 (#1542, `5bd2e0c1f`) delivers the output limits (`DEFAULT_MAX_TOKENS = 4096`) and nullable token usage; the aggregate booking contract is from 05 (#1544, `0fbdcb7cd`). It books into an `llm_usage_daily` bucket (`user_id`, UTC day, `task_key`, `provider_kind`, `model`) and is idempotent on `llm_attempt_keys.attempt_id`. The transport reports events; it never writes, and it receives no request, response, header or text.
- A credential never reaches another origin; the binding of a key to its target is in force before a path is replaced (Gesamtbericht 16 and 17 are prerequisites).
- No Logfire, no telemetry, no banner: `pydantic_ai.BANNER_ENABLED = False` before the first call; a test proves that only the configured endpoint is contacted.
- The comparison procedure of the evaluation plan stays unchanged. Nothing outside `app/kernel/llm/` is part of a comparison commit; the PR head proves that its product code is that commit.
- No unused runtime path (L3): PR 1 contains no Anthropic replacement and keeps the old Anthropic path, audit included, fully working.
- A missing end marker is neither a domain success nor a done frame: the completion contract of Gesamtbericht 15 (#1560, `aa06d07f3`) is carried through to the client. The completion reason is internal and observed at the caller; it is not persisted.
- The undo record is replaced by every successful reset that changes something. There is no switch to skip it (O5).
- The dependency proof is a sentence in the PR that introduces the dependency (v2 spec `2026-10-21-narrare-v2-architecture-design.md:553-555`).
- Governance budget: no rule, registry, check script, hook, required field or mandatory document. D-REG adds one optional field under a Lead decision.
- English in code, tests and developer documentation. User-visible text in the `de`, `en` and `fr` catalogs.
- Every user-owned row carries `user_id` and goes through the scoped repository base.
- Git per AGENTS.md: a commit is made only after the task's review is green, with `--trailer "Assisted-by: OpenCode (<model>)"`, hidden commit types, a real `User-visible:` line where a user sees a change, no `--no-verify`, no force push.
- Heavy gates only through `heavy-slot run "<label>" -- <command>`; exit 75 means blocked and is reported.
- No real model call, no paid call, no external endpoint in any proof. The only fakes are the two providers at their boundaries under `NARRE_ALLOW_FAKE=1`.

## Review Focus

Five conditions the spec implies that no task's tests would otherwise exercise. Each is pinned by the named test in the task that owns the code.

1. The endpoint refuses the first attempt, or dies after text was shown, or never ends. A person expects one clear failure at the agreed time, never a second paid attempt. `test_a_refused_first_attempt_is_the_only_dispatch`, `test_a_stream_that_fails_after_text_is_not_retried`, `test_an_endless_stream_ends_at_the_total_budget` (Task 6).
2. The client closes the tab while text streams, before the first piece, after it, or during the closing frames. A person expects the transport to end, one booked attempt with missing usage left unknown, and no cleanup error. `test_an_abort_ends_the_transport_and_books_once` (Task 6) and `test_anthropic_stream_endings_match_the_openai_matrix` (Task 8).
3. A keyed provider moves to another host, or a foreign credential sits in the environment, or an error echoes a secret. A person expects the old key never to travel, the configured target to be the only one contacted, and no secret in a frame, a row or a log. `test_a_key_never_reaches_a_changed_provider_address`, `test_nothing_but_the_configured_target_is_contacted`, `test_no_error_output_carries_a_key_or_a_request_text` (Tasks 6 and 8).
4. A reset fails after the undo record was replaced and the first row was deleted, or a book is deleted while a reset runs. A person expects nothing changed afterwards and no dangling reference. `test_a_failing_apply_rolls_back_everything_including_the_old_record`, `test_deletion_concurrent_with_the_reset_is_serialized` (Task 14).
5. A user restores after another reset replaced the undo record, or after a provider moved. A person expects a refusal that names the newer record, and a moved destination that is not activated without an explicit confirmation. `test_restore_refuses_a_replaced_record`, `test_restore_activates_only_an_explicitly_confirmed_destination`, `test_a_provider_moving_during_the_restore_waits_and_never_activates_its_new_destination` (Task 14).

## Scope

**In scope**

- PR V: one retry policy and the observer parameter, before the replacement.
- PR 0: a recorded wire characterization of both existing adapters.
- PR 1: the `openai-chat` transport on Pydantic AI, plain and schema-bound calls, the settings probe through `adapter_for`. PR 2: the `anthropic` transport.
- Wire evidence for auth, retries, invalid output, abort, limits, usage, time budget and sanitized errors.
- A verifiable event version on stream responses; the frames unchanged.
- Effective AI settings with origin, destination, cost, reset effect and proven suitability.
- Reset of model assignments and of own prompt overrides, selected separately, with preview, confirmation, an atomic undo record and a restore bound to what was shown.

**Not in this delivery**

- Agents, tools, approval or deferred tools (§F); `FakeProvider` beyond one optional parameter; embeddings; model discovery.
- A change to the retry bounds, a run-time destination switch, a fallback chain.
- The aggregate usage accounting and the book-deletion contract of AI texts, the default total time budget, key binding and rollback (Gesamtbericht 07, 05, 15, 16 and 17). This plan requires them and consumes them.
- The evaluation tool's ability to run stored Anthropic profiles. It is a prerequisite owned by the evaluation plan's workstream.
- A new event envelope with progress and decision events (§D).
- A quality verdict, a ranking, and suitability "measured" from curated results.
- Any real model run. The comparisons run under the evaluation plan's procedure and the Owner's separate approval.

## Baseline facts (checked on this branch, `1bfa34e43`, 2026-12-24)

| Fact | Evidence |
|---|---|
| Providers are built by one factory; the two real classes share one constructor | `app/kernel/llm/provision.py:241-287`, `openai_chat.py:95-104`, `anthropic_messages.py:112` |
| The OpenAI adapter sets `max_retries=0`, sends `max_tokens`, `stream=True`, `stream_options.include_usage` and `response_format` named `answer`; 404 and 401 become the two typed failures | `openai_chat.py:76`, `:159-169`, `:190-207` |
| A keyless OpenAI endpoint gets a placeholder key; the Authorization header is omitted per request | `openai_chat.py:57-62`, `:81-89`, `:195` |
| The Anthropic adapter speaks raw httpx, always sends `max_tokens` (`request.max_tokens or 4096`), hoists system turns joined by a newline, adds the structured-outputs beta header for a schema, yields usage once | `anthropic_messages.py:44`, `:165-166`, `:177-198`, `:228-236` |
| Both adapters read with `connect=10, read=300, write=10, pool=10`; a profile's `request_timeout` replaces it; a client is built per call | `openai_chat.py:48`, `:170-174`, `:221-222`, `anthropic_messages.py:48` |
| Both adapters require the vendor end marker before `Done`; EOF is `IncompleteStreamError` and the existing failure mapping emits `provider-error`. PR 0 records this contract before replacement | `openai_chat.py:95-98,297-300`, `anthropic_messages.py:274,302-305`, `contract.py:174-219,275-303`, `streaming.py:122-139` |
| `answer_events` emits delta frames, lets `Usage` and `Done` pass silently and ends with the one done frame; a failure ends with the coded frame and a log entry | `streaming.py:68-105` |
| On `b1123ab1ff`, `audited_stream` allocates its UUID before streaming; `ask_structured` does so separately for each physical attempt and passes it through `AuditedCall` to caller audit callbacks. `book_attempt` is already the only usage writer. Its short transaction inserts `LlmAttemptKey` and updates the daily bucket together; on failure it logs, rolls back and returns without raising | `audit.py:50-112,145,206-207`, `structured.py:122-222`, `models.py:235-278` |
| `compute_cost`: the fake kind and a local `base_url` are free; no catalog entry, a missing price or an unreported count leaves the cost unknown, never zero | `catalog.py:223-255` |
| `ModelInfo.supports_json_schema` is a strict boolean; the refresh writes `bool(model.get("structured_output", False))`, so a missing statement becomes `False` | `catalog.py:47-57`, `:148-150`, `data/refresh.py:52` |
| The cascade reads AI-disabled, exact assignment, segment, default, environment; the environment tier can carry a key from `NARRE_LLM_API_KEY` without a provider row | `resolution.py:221-254`, `:309-314` |
| `AssignmentRepository.set` writes `output_profile="balanced"` and `output_profile_custom=None` when a caller names neither; `assign` checks the profile and the output limit before it | `repositories.py:169-198`, `assignments.py:166-198` |
| A structured answer is parsed with the capability's `parse`, then `json_repair`; one corrective retry; each attempt is audited | `structured.py:70-82`, `:100-139` |
| The entity interview is a chat prompt on `chat.ask`; chat records its calls under `chat.ask` | `app/capabilities/chat/prompts.py:546-554`, `chat/turns.py:253`, `:486-489` |
| No registered prompt field states the answer format; the schema reaches `ask_structured` at call time | `app/kernel/prompts/registry.py:116-147`, `:189-218` |
| `PromptService.save` and `restore_revision` commit themselves; `delete` removes a row without a revision; `_active_id` names the revision whose text is in force; the repository has a scope lock | `app/capabilities/prompts/service.py:517-531`, `:533-550`, `:552-566`, `:627-657`, `app/kernel/prompts/models.py:244` |
| Effective settings: `GET /api/settings/tasks` answers `TaskEffectiveRead` from `ModelService.tasks()` | `assignments_routes.py:76-106`, `assignments.py:35` |
| Stand-ins record requests: `ChatVendor.received`, `.completions()`, `.last`, `refuse_requests`, `omit_done_marker`, `set_answer`, `delay_completions`; `MessagesVendor` adds `fail_stream`, `omit_stop_frame` | `app/kernel/testing/vendor.py:235-279`, `:530-560` |
| Test helpers exist: `StreamProbeProvider`, `interrupt_response`, `event_names`; `test_a_walkaway_after_any_frame_closes_the_audited_stream` | `app/kernel/testing/streams.py:22`, `:59`, `:90`; `app/kernel/tests/test_llm_streaming.py:179` |
| pytest collects `test_*.py` everywhere under `app`; novel and series deletion are `delete_novel` and `delete_series` | `pyproject.toml:154-156`, `app/capabilities/writing/novels.py:465`, `:370` |
| No bulk reset and no settings backup exist | `app/capabilities/settings/` (searched: reset, backup, export, snapshot) |
| `pydantic-ai-slim` 2.84.0 requires Python 3.11+, lists 3.14, and requires `openai>=3.70.0` and `anthropic<3,>=1.15.0` as extras; `httpx2` 2.16.0 is locked | PyPI JSON API, read 2026-12-24; `uv.lock:697` |
| `RunUsage.requests` counts model responses, not HTTP attempts; `max_retries: 0` disables SDK retries; `request_timeout` bounds every attempt of one request including the streamed read; `first_event_timeout` bounds the wait for the first event | Context7 `/pydantic/pydantic-ai`, `docs/retries.md`, `docs/timeouts.md`, read 2026-12-24; the match with 2.84.0 is a subject of Task 3 |
| `pydantic_ai.direct.model_request_stream` returns an async context manager; the final response and its usage come from `stream.get()` after full iteration | Context7, `docs/api/direct.md` |
| `OpenAICompatibleProvider(name, base_url=, api_key=, http_client=)` takes an `httpx2.AsyncClient`; `AnthropicProvider` rejects a legacy `httpx` client; a custom transport subclasses `httpx2.AsyncBaseTransport` | Context7, `docs/models/compatible-apis.md`, `docs/models/anthropic.md`, `/pydantic/httpx2` |
| `OpenAIModelProfile(openai_chat_supports_max_completion_tokens=False)` keeps `max_tokens`; without configured instrumentation a terminal run prints a banner and later runs a version check, both off with `pydantic_ai.BANNER_ENABLED = False` | Context7, `docs/models/compatible-apis.md`, `docs/logfire.md`, `docs/network-requests.md` |
| Gesamtbericht 05 and 07: one stable ID per attempt, allocated before the call, with idempotent booking at the end; the same book state on every write path and one lock order; 15: bounded total time, a completion reason, an EOF without the end marker is never a complete result; 18: sanitized errors; 16 and 17: key bound to the origin, rollback | `~/.opencode/plan/2026-12-18-gesamtbericht-etappe-3.md:31-34`, `:57-58`, `:75-77`, `:84-85`; `…-etappe-4.md:76-78`; `…-etappe-5.md:43-44` |
| The evaluation plan groups changed paths under `app/kernel/llm/` and stops on any other path; its app adapter reaches the environment provider only | `2026-12-23-ai-evaluation-suite.md:542`, `:608`; `resolution.py:309-314` |

## Decisions

**Owner, 2026-12-24.**

- **O1 — Reset selection.** Model assignments and own prompt overrides are selected separately; nothing is deleted along with the other area.
- **O2 — Preview.** The preview separates the affected areas and their texts. Keys, provider connections and grants stay untouched.
- **O3 — Suitability.** An unknown model is labelled neutrally. A proven incompatibility with the task explains its concrete consequence and still allows the assignment. Safety limits stay in force.
- **O4 — Undo uses existing prompt revisions.** No additional full-text copies are stored in the undo record.
- **O5 — Undo record.** Only the last state per user stays retrievable, across restarts, until the next confirmed reset. Before it is replaced, the page says so. It holds earlier model assignments and references to prompt versions, no keys and no access rights. Book deletion removes the associated undo data. Every successful changing reset replaces it atomically; there is no opt-out. A preview, an abort, a conflict, a failure or a reset without effect never displaces it.
- **O6 — First measurement.** Ten German rewrite passages with a blinded single rating belong to the first measurement. The approval of the actual measurement is separate.

**Lead, 2026-12-24.**

- **L1 — Events.** Existing events stay byte-compatible; the version binding is verifiable; the new envelope is coordinated with §D.
- **L2 — Staged candidate.** Compared per affected path family with the covered cases; transport and schema-bound output separately provable; a regression is isolated; no further real run without approval.
- **L3 — No unused runtime core**, for every provider family.
- **L4 — Evidence first.** Library and transport assumptions are proven before they fix a design.
- **L5 — Lane A.** A design record exists before implementation; the Stitch references need the Owner's approval.
- **L7 — Comparison rules unchanged.** What both sides need lands before the baseline, or a cleanly isolated comparison commit is used with proof that the adopted product code is identical. The Anthropic comparison over the product path is a prerequisite before the replacement; no other provider stands in. Key-target binding and the job bound stand before any replacement.
- **L8 — D-REG**, see "Governance records".

**Technical recommendations of this plan.**

- **T1 — The seam carries the switch.** The two provider classes keep names, constructors and `list_models`; only `stream` changes.
- **T2 — Parity is a recorded fact.** A characterization test records what the existing adapters put on the wire and what they return for a fixed catalog of cases. The same test, unchanged, must pass on the candidate.
- **T3 — One guarded place per dispatch**; it reports four data-minimal events.
- **T4 — The audit stays the only writer**; `audited_stream` binds the observer to the attempt identity of Gesamtbericht 07.
- **T5 — One client per call, as today.**
- **T6 — `max_tokens` on the OpenAI-shaped wire.**
- **T7 — Structured answers stay capability-parsed**; the retry bound is read from the policy.
- **T8 — Event version on the header** (`X-Narrare-Events: 1`).
- **T9 — The cascade answers once**: origin, credential state, and a simulated state with some or all assignments ignored.
- **T10 — Cost from the execution's truth table**: `cost_basis` beside `compute_cost`.
- **T11 — Reset is bound at the application boundary**; each owner service offers transaction-free operations.
- **T12 — The undo record is one table row per user** with typed JSON: assignments and revision references only.
- **T13 — Restore goes through the owner services** with their checks, under compare-and-set, bound to the record that was shown.
- **T14 — A comparison commit holds only `app/kernel/llm/`** and, when A13 admits it, the dependency files; the whole diff to the PR head names test and E2E files only.
- **T15 — A proven lack needs a statement.** The catalog flag becomes `bool | None`; only an explicit `False` is a proven incompatibility.
- **T16 — The tests of the execution module live under `app/kernel/llm/tests/`**, inside the compared area; everything else that is a test stays in the PR head.

## Governance records

**D-REG — the optional registration field `structured_answer` (Lead decision, 2026-12-24).**

- First an existing machine-readable statement of the requirement is used. The pre-evidence says there is none: `PromptSpec` carries no answer format (`registry.py:140-147`), and the schema reaches `ask_structured` at call time. Task 10 starts by confirming that at the merged state; a statement that exists by then replaces the field.
- Only if none exists: one optional field on the existing prompt entry, `structured_answer: bool = False`, with a consistency test between the declared requirement and the three actual call paths (extraction, consistency check, interview). No second list, no duty for every entry; an entry that says nothing reads as unstructured.
- Warnings appear only on an explicit proof of non-support (T15). A missing or unclear statement leaves the model unknown.
- The consistency test names the three call paths of today one by one. It compares no closed list of registrations: a further capability may declare its requirement freely, and nothing requires it to.
- If it turns out that this needs a new governance duty, that is presented as `NEEDS-APPROVAL` with failure prevented, effort and cheaper alternative before anything is built.

**Undo table (O5).** One more table in the same database, one row per user. Decided by O5.

## Assumptions to prove before they are fixed

Task 3 proves each on a throwaway branch from `main`. A failed row stops the affected task and goes to the Lead with the measurement.

| ID | Assumption | Proven by | If it fails |
|---|---|---|---|
| A1 | The lock adds `pydantic-ai-slim`, `pydantic-graph`, `genai-prices`, `griffelib` and `tiktoken`, moves `openai` to 3.70 or later, and nothing named `logfire` | `uv lock` diff | Record the real delta; what cannot be justified is avoided by a narrower extra or named in the proof |
| A2 | With `max_retries: 0` a 429 ends the call after exactly one request, on both providers | Wire probe | Find and disable the layer that retried; a layer that cannot be switched off stops Task 6 |
| A3 | A keyless endpoint receives neither `Authorization` nor `x-api-key` once the transport drops them, on both providers | Wire probe | Strip the header the probe shows |
| A4 | The streamed OpenAI-shaped request carries `stream_options.include_usage` and `max_tokens` | Wire probe | Look up the setting in Context7; if usage cannot be requested, stop and report |
| A5 | A schema-bound request carries `response_format` of type `json_schema` named `answer`, and on Anthropic `output_format` with the beta header | Wire probe on both stand-ins | Stop and report; the schema-bound path becomes a task of its own (L2) |
| A6 | Leaving the stream context early raises no cleanup error | Probe on a delayed stand-in | Shield the context exit as `FinalizingStreamingResponse` does |
| A7 | `pydantic_ai.BANNER_ENABLED = False` keeps stderr empty and no other host is contacted | Probe under the network guard | Set `PYDANTIC_AI_NO_BANNER` at import and report the import-time side effect |
| A8 | The passed client follows no redirects, or the guard refuses the redirected request | Unit test with `httpx2.MockTransport`; wire probe with a redirect on both stand-ins | Create the client with `follow_redirects=False` |
| A9 | 401 and 404 surface with their status on both providers | Wire probe | Map the class the probe shows; `error_code` keeps its closed list |
| A10 | Environment variables of the library never choose a target or a credential when both are passed | Probe with foreign `OPENAI_*` and `ANTHROPIC_*` values set | Pass the values the library reads, or stop and report |
| A11 | `request_timeout` ends a stream that never stops sending, at the limit | Probe on an endless stand-in stream | Enforce the budget around the iteration and report |
| A12 | The import paths of Task 4 exist in 2.84.0 | Import probe | Record and use the real paths |
| A13 | The evaluation tool lists a test file under `app/kernel/llm/tests/` under the execution layer, and treats `pyproject.toml` and `uv.lock` as it treats the lock: as the migration's own dependency; measured for the `openai` extra and for the `anthropic` extra separately | `changed_paths` on scratch pairs of commits that differ only there; run before PR V is written (Task 1, Step 0) | That delta lands in a prerequisite PR before the baseline it belongs to, PR V or PR V2, and the comparison commit holds no dependency file |
| A14 | A `false` of the catalog's `structured_output` states an absence, not silence | The catalog source's documentation of the field, read in the probe | The flag never yields `restricted`; every model stays `unknown` until a statement is proven |
| A15 | A keyed call carries exactly the configured key on the wire, and a call the budget ends leaves a closed transport | Wire probe with a recorded credential header; probe on `stream_forever` under a budget | Report which; Task 4 closes the client in the shielded exit |

## File structure

**Created**

- `app/kernel/llm/execution/__init__.py`, `policy.py` (PR V); `transport.py`, `client.py`, `models.py`, `stream.py` (PR 1).
- `app/kernel/llm/tests/__init__.py`, `test_execution.py`, `test_wire_parity.py` (inside the compared area).
- `app/kernel/tests/test_llm_policy.py`; `app/kernel/tests/test_llm_wire_characterization.py` and its recorded file `app/kernel/tests/golden/llm_wire.json`; `app/kernel/testing/network_guard.py`.
- `app/kernel/contracts/settings_snapshot.py`; `app/api/reset.py`, `reset_routes.py`, `reset_schemas.py`, `app/api/test_reset.py`.
- `app/capabilities/settings/web/ai-rules/ResetDialog.tsx`, `resetQuery.ts` and their tests; `app/capabilities/settings/e2e/test_reset_e2e.py`, `test_anthropic_product_path_e2e.py`.
- `app/capabilities/prompts/tests/test_reset_operations.py` (Task 13), `app/capabilities/prompts/tests/test_structured_answer.py` (Task 10, under D-REG) and `app/capabilities/writing/tests/test_undo_data_on_deletion.py` (Task 12) — each a new file its task creates.

**Modified**

- PR V: `app/kernel/jobs/worker.py:41`, `app/kernel/llm/structured.py`, `contract.py`, `fake.py:665`, `openai_chat.py:146`, `anthropic_messages.py:152`.
- PR 1: `app/kernel/llm/openai_chat.py`, `audit.py`, `streaming.py`. PR 2: `anthropic_messages.py`, `execution/models.py`, `stream.py`.
- `app/kernel/testing/vendor.py`; `app/kernel/llm/resolution.py`, `catalog.py`, `data/refresh.py`, `data/models.json`, `__init__.py`; `app/kernel/llm/repositories.py`.
- `app/capabilities/settings/assignments.py`, `model_types.py`, `assignment_schemas.py`; `app/capabilities/prompts/service.py`; `app/kernel/prompts/registry.py` (only under D-REG).
- `app/api/main.py`; `app/capabilities/writing/novels.py:370`, `:465-480`.
- `app/capabilities/settings/web/ai-rules/tasksSection.tsx` and the three i18n catalogs; one Alembic revision; `app/kernel/db/revisions.py`.

## Prerequisites and commit sequence

The evaluation plan binds this plan (`:600`, `:641`): Parts A and B before the first pull request that replaces an execution path; Part C before the old path is removed; one database state per comparison (`:620-621`); a path outside `app/kernel/llm/` stops the rehearsal (`:608`). Its procedure is not changed by this plan.

**Gate G0, before PR V is written.** The evaluation tool is delivered. A13 is measured for both dependency deltas separately, the `openai` extra and the `anthropic` extra (Task 1, Step 0). A delta the tool lists as an uncontrolled change lands in a prerequisite PR: the `openai` extra in PR V, before `O`; the `anthropic` extra in PR V2, before `O2`. A delta the tool admits stays in the comparison commit.

**Gate G1, before PR 1 opens.** `main` holds: the evaluation tool; Gesamtbericht 05, 07, 14, 15, 16 and 17, and 26 and 27 by their own order (05 delivers `book_attempt`, `llm_usage_daily`, `llm_attempt_keys`; 07 delivers the limits and nullable usage; 15 delivers the completion contract); PR V and PR 0 of this plan. PR 0 lands after 15 and 27, so that the characterization records the old path under their completion contract. Part A names the old-side commit `O`, the `main` of that moment.

**Gate G2, candidate.** Tasks 4 to 7 are developed test-first on `feat/ai-execution-openai`; its head is `H`. From `H` a comparison commit `K` is built that contains exactly `app/kernel/llm/**` and, only when A13 admits the dependency delta of that PR, `pyproject.toml` and `uv.lock`. Everything else in `H` stays in `H`: tests under `app/kernel/tests/`, E2E legs, helper changes.

**Gate G3, identity.** Two readings, both recorded in the PR. `git diff K H -- app/kernel/llm/ pyproject.toml uv.lock` is empty. And `git diff --name-only K H` lists only test files and E2E files, each one named in the PR: files under `app/kernel/tests/`, under a capability's `e2e/` folder, and `app/capabilities/settings/e2e/helpers.py`. Any other path empties the claim: that product change moves into `K`, or the PR is split. The same two readings hold for `K2` and `H2`.

**Gate G4, Part B** runs between `O` and `K` under the unchanged procedure. `uncontrolled_changes` is empty. A dependency difference exists only as the procedure admits it, or not at all when the dependency landed in PR V.

**Gate G5.** PR 1 is opened.

**Gate G6, Part C** runs against `K`. A product-code change on `H` after `K` gives a new `K`; Part B repeats, and Part C repeats for a family whose input or output can have changed.

**Gate G7, adoption.** `H` merges after Part C and the accepted adoption decision. Its product code is `K` (G3).

PR 2 repeats G2 to G7 with `H2` and `K2`. `O2` is the `main` after PR 1, after PR V2 when A13 sends the `anthropic` extra there, and after the evaluation adapter is delivered that uses stored Anthropic profiles for all three knowledge tasks and for rewrite, proven by its own run over `messages_vendor`. Before Task 8 starts, both stand: that proof and the merged PR 1. Without the proof PR 2 stays locked.

**Adoption condition.** A record that merely exists is not enough. The adoption of a path family needs:

- the first quality measurement: three knowledge tasks with ten independent cases each in German and English, and ten German rewrite passages with a blinded pairwise human rating; one person is enough, a single judgement is labelled as such (O6);
- the consistency check with both prescribed evaluations, the located passages and the human truth check (`:615`);
- cost, usage, missing values and quality differences stated per task and provider family;
- a valid comparison and an accepted adoption decision. A regression, invalid comparability or missing coverage blocks that family; the old path stays.

**Path families and covered cases (L2).**

| Path family | Cases the evaluation covers | Comparison | Merge gate |
|---|---|---|---|
| `openai-chat`, schema-bound: extraction, consistency check, interview | the three knowledge tasks | Parts B and C over the product path with `chat_vendor`, then the approved loopback endpoint | Part C and the adoption decision |
| `openai-chat`, plain stream: rewrite | ten German rewrite passages (O6), stated separately | Parts B and C | the same |
| `openai-chat`, plain stream: continuation and free chat | none | the recorded wire characterization and the provider-boundary evidence; no quality claim | Part C of the family |
| `anthropic`, schema-bound and plain | the same tasks, stated separately per kind | Parts B and C over the product path with a stored Anthropic profile, `messages_vendor` and the approved endpoint; the provider kind documented and the same model configuration on both sides | Part C with an Anthropic model and the adoption decision; otherwise the old Anthropic path stays in `main` |

**Isolation (L2).** The characterization catalog holds plain and schema-bound cases side by side (Task 2), so equal requests on both paths are a recorded fact. On a Part C difference in a family:

1. Part B is read for the affected tasks. Part B sends identical recorded answers through both complete processing paths, the old worktree and the candidate, and compares the domain results. Where Part B differs, the cause is processing (parsing, repair, audit), not the model; it is fixed and both parts repeat.
2. Only where Part B is equal is the difference assessed as model variance, with the interleaved runs of `:613`.

## Pull request V — One retry policy and the observer parameter, before the replacement

Product code, lands before the baseline (G1). Reading every retry bound from one policy and the observer parameter are behavior-neutral; the stale-plan refusal — also for a queued legacy plan whose saved digest or count is missing or differs, while the binding itself stays byte-identical and nothing changes for its user — and the end of the automatic resubmission after `proposal-stale` are user-visible, so this task commits as `fix` with a `User-visible:` line, not as a hidden `refactor`.

### Task 1: The policy reaches every layer that retries

**Files:**
- Create: `app/kernel/llm/execution/__init__.py`, `policy.py`
- Modify: `app/kernel/jobs/worker.py:42`, `app/capabilities/knowledge/{extraction,consistency,enqueues}.py` and `app/capabilities/knowledge/web/KnowledgeDock.tsx` (both submission paths), `app/kernel/llm/structured.py:122-222`, `app/kernel/llm/contract.py:245-247`, `app/kernel/llm/fake.py:665`, `app/kernel/llm/openai_chat.py:146`, `app/kernel/llm/anthropic_messages.py:152`
- Test: `app/kernel/tests/test_llm_policy.py`; extend `app/capabilities/knowledge/tests/{test_extraction,test_consistency,test_job_lanes}.py`, `app/capabilities/knowledge/web/KnowledgeDock.test.tsx`, and `app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py`.

**Interfaces:**
- Produces: `RetryPolicy(sdk_dispatches_per_call: int = 1, output_retries: int = 1, destination_switches: int = 0, job_attempts: int = 2)` and `RETRY_POLICY = RetryPolicy()`.
- Produces: `AbortReason = Literal["cancelled", "transport", "provider", "time_budget"]`. `time_budget` is the attempt deadline (`StreamTimeBudgetError`); an order never asks for authorization because a transport timed out. A transport dispatch-cap violation stays an execution failure.
- Produces: `AttemptObserver` with `dispatched() -> None`, `response_received(status_code: int) -> None`, `completed(end: Literal["marker", "eof"]) -> None`, `aborted(reason: AbortReason) -> None`.
- Produces: `TextProvider.stream(request, *, observer: AttemptObserver | None = None)`. The fake and both old adapters accept the parameter and ignore it.
- `worker.MAX_ATTEMPTS` reads `RETRY_POLICY.job_attempts`; `ask_structured` loops `1 + RETRY_POLICY.output_retries` attempts. Both existing Knowledge planners derive `answer_retries`, `job_attempts` and `AnalysisPlan.max_calls = planned_calls * (1 + output_retries) * job_attempts * sdk_dispatches_per_call` from that policy, without adding policy inputs to the existing digest or increasing the effective retry bounds. This is the retry ceiling (one planned call → 4, two → 8), distinct from `planned_calls`, estimated effort/cost and D's authorized maximum. No extra retry or planner path.
- Keeps the pre-C digest encoding and job payload binding byte-for-byte for unchanged plans. Before **any** later digest or policy change, including D's authorization cutover, preserve job ID, payload, retry count and committed result; continue a queued legacy plan only when its saved digest/count still match and the old policy/destination is provably unchanged or strictly bounded by the original grant. Never rewrite its digest with current facts, reset counters, or grandfather a wider grant. A missing, different or unverifiable binding uses the existing no-retry stale-plan refusal before send; retain the settled old job and require an explicit new author action. Already running work keeps its original contract during cutover; do not reclassify an in-flight call as unsent.
- Tighten the existing enqueue and worker checks in this task, not D: reject a supplied stale digest or a mismatching stored digest even after 2→1; only a fresh single-pass submission may omit its digest (persist the computed digest/count). Queued adoption can return the unchanged job only on exact subject, digest and count; competing confirmation uses the existing busy-lane refusal. Both `submitCheck` and `submitExtract` may refresh previews after `proposal-stale`, but never submit the refreshed plan automatically, even at one pass. Keep the existing confirmation path and require a new explicit action.
- Produces: the class attribute `reports_wire_events: bool = False` on the three providers. A provider sets it to `True` when its `stream` reports observer events; until then the audit keeps the accounting of Gesamtbericht 07 unchanged for it. The value is pinned where it changes, in Task 6 for the OpenAI-shaped path and in Task 8 for the Anthropic path. PR V pins only the fake's, so that its test holds in the intermediate and in the final state.

- [ ] **Step 0: Measure A13 before anything in this PR is written.** With the delivered evaluation tool, run `changed_paths` and its comparison on scratch pairs of commits: two that differ only in a file `app/kernel/llm/tests/test_x.py`; two that differ only in the `openai` extra's `pyproject.toml` and `uv.lock`; two that differ only in the `anthropic` extra's. Record where each file is listed.

- [ ] **Step 1: Write the failing tests**

```python
async def test_the_policy_reaches_the_structured_path(always_malformed_provider, audit):
    with pytest.raises(MalformedAnswerError):
        await ask_structured(always_malformed_provider, "p", schema=SCHEMA, parse=failing_parse, audit=audit)
    assert audit.calls == 1 + RETRY_POLICY.output_retries == 2


def test_the_policy_reaches_the_job_bound():
    assert worker.MAX_ATTEMPTS == RETRY_POLICY.job_attempts == 2
    assert RETRY_POLICY.sdk_dispatches_per_call == 1 and RETRY_POLICY.destination_switches == 0


@pytest.mark.parametrize("provider", [FakeProvider(), OpenAIChatProvider(base_url="http://x", model="m", api_key="k"),
                                      AnthropicMessagesProvider(base_url="http://x", model="m", api_key="k")])
async def test_every_provider_accepts_an_observer(provider):
    assert "observer" in inspect.signature(provider.stream).parameters
    assert isinstance(provider.reports_wire_events, bool)      # the value belongs to the state that sets it: Tasks 6 and 8


def test_the_fake_never_reports_wire_events():
    assert FakeProvider().reports_wire_events is False
```

The existing extraction and consistency plan tests each pin `answer_retries == 1`, `job_attempts == 2`, and `max_calls == 4` and `== 8` for one and two planned calls respectively. Exercise the policy wiring in isolation; a changed retry ceiling does not silently enter the same production authorization. Add `test_pre_c_queued_plan_keeps_its_binding` to each file seeded with a digest/payload produced by the pre-C planner: matching multi-pass plans keep the same ID, payload and ceiling; stale 2→1, missing legacy binding and changed destination send zero requests. Update `test_job_lanes.py` adoption expectations (no overwrite). Replace the automatic-retry assertions in `KnowledgeDock.test.tsx` for both paths: after a stale 2→1 refresh only the original POST exists until explicit confirmation. Extend the existing long-chapter E2E node with that refusal/reconfirmation path.

- [ ] **Step 2: Run to verify they fail.** Run: `just test-file app/kernel/tests/test_llm_policy.py` and the Knowledge backend and Dock tests from Step 4. Expected: FAIL at import.
- [ ] **Step 3: Implement.** The constants, the loop in `ask_structured`, the bound in `worker.py`, the existing Knowledge plan fields/formulas, binding checks, and explicit stale-preview flow, the parameter on the protocol and on the three providers. When A13 of the `openai` extra failed in Step 0, this PR also adds `pydantic-ai-slim[openai]==2.84.0`, with the dependency proof sentence in its description; Task 4 then does not add it. When A13 of the `anthropic` extra failed, PR V2 does the same for that extra before `O2`.
- [ ] **Step 4: Run to verify they pass.** Run: `just test-file app/kernel/tests/test_llm_policy.py && just test-file app/kernel/tests/test_llm_resolution.py && just test-file app/kernel/tests/test_llm_audit.py && just test-file app/kernel/tests/test_jobs.py` and `just test-file app/capabilities/knowledge/tests/test_extraction.py && just test-file app/capabilities/knowledge/tests/test_consistency.py && just test-file app/capabilities/knowledge/tests/test_job_lanes.py && pnpm --dir web exec vitest run ../app/capabilities/knowledge/web/KnowledgeDock.test.tsx`. Run `just test-e2e-local app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py::test_a_long_chapter_confirms_and_runs_extraction`. Expected: PASS.
- [ ] **Step 5: Commit after the review is green**

```bash
git add app/kernel/llm/execution app/kernel/jobs/worker.py app/kernel/llm/structured.py app/kernel/llm/contract.py app/kernel/llm/fake.py app/kernel/llm/openai_chat.py app/kernel/llm/anthropic_messages.py app/kernel/tests/test_llm_policy.py app/capabilities/knowledge/{extraction,consistency}.py app/capabilities/knowledge/tests/{test_extraction,test_consistency,test_job_lanes}.py app/capabilities/knowledge/enqueues.py app/capabilities/knowledge/web/KnowledgeDock{,.test}.tsx app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "fix(kernel): read retry bounds from one policy and refuse stale plans" -m "User-visible: When a knowledge extraction or consistency preview is no longer current, Narrare shows the refreshed plan and waits for a new confirmation instead of resending it automatically; a stale plan is refused before any model call."
```

## Pull request 0 — The existing adapters' wire behavior is recorded

Test-only. Lands before the baseline (G1).

### Task 2: Wire characterization of both adapters

**Files:**
- Modify: `app/kernel/testing/vendor.py`
- Create: `app/kernel/tests/test_llm_wire_characterization.py`, `app/kernel/tests/golden/llm_wire.json`, `app/kernel/testing/network_guard.py`

**Interfaces:**
- Produces on both vendors: `stream_forever(chunk: str, interval: float)`, `fail_stream(error: str)`, and the property `client_closed: bool`, true once a write to the client failed or the client went away.
- Produces: `only_loopback(expected_origin: str) -> AbstractContextManager[list[str]]`: patches `socket.socket.connect`; a connection to a non-loopback address raises; every address is recorded.
- Produces: `CASES: list[WireCase]` with `WireCase(kind, name, request, setup, abort: Literal["none", "before_text", "after_text", "closing"] | None)`.
- Produces: the recorded file: per case the request (method, path, header names, which credential headers are present, body with the fixed prompt text), the response pieces the stand-in sent, the outcome (events, exception class and sanitized message), whether the vendor saw the client close, and the scoped usage-bucket deltas and new opaque attempt IDs.

The catalog, per provider kind: plain call; schema-bound call; keyless call; 401, 404, 429, 5xx; an error whose body carries markers for a key, a prompt text and a URL secret; EOF without the end marker; failure after text; endless stream under a one-second budget; usage present and absent; abort before the first piece, after a piece and while the closing frames are pending, each through `audited_stream` and `FinalizingStreamingResponse`.

- [ ] **Step 1: Add the stand-in modes and prove them** with the old adapters.
- [ ] **Step 2: Record.** Run `uv run pytest app/kernel/tests/test_llm_wire_characterization.py --update-golden` (the flag the test module defines) on the old adapters. Read the file: it is the evidence matrix of both providers.
- [ ] **Step 3: Compare.** Run: `just test-file app/kernel/tests/test_llm_wire_characterization.py`. Expected: PASS on the old path. From now on the file is the parity proof and is not edited again.
- [ ] **Step 4: Commit after the review is green**

```bash
git add app/kernel/testing/vendor.py app/kernel/testing/network_guard.py app/kernel/tests/test_llm_wire_characterization.py app/kernel/tests/golden
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "test(kernel): record the wire behavior of both adapters"
```

### Task 3: Lock, library and comparison evidence

**Files:** Read `pyproject.toml`, `uv.lock`, the evaluation tool as delivered; evidence goes into the description of PR 0 and is repeated in PR 1.

- [ ] **Step 1:** On `probe/pydantic-ai-2.84.0`, created from `main`, run `uv add "pydantic-ai-slim[openai,anthropic]==2.84.0"`. Record `git diff uv.lock | grep -E '^\+name = '` (A1).
- [ ] **Step 2:** Import every path Task 4 names (A12).
- [ ] **Step 3:** Under `only_loopback(<the stand-in's origin>)`, run the probes for A2 to A5 and A9 against `chat_vendor` and `messages_vendor`, A6 on a delayed stand-in, A7 with a TTY-like stderr, A8 against a redirect, A10 with foreign provider variables set, A11 and A15 on `stream_forever`.
- [ ] **Step 4 (A13 and A14):** A13 was measured in Task 1, Step 0, before PR V was written. Record both results here, the `openai` extra and the `anthropic` extra. Read the catalog source's documentation of `structured_output` and record whether a `false` states an absence (A14).
- [ ] **Step 5:** Delete the probe branch. Put the table of A1 to A15 with the measured values for both providers and the dependency proof sentence into the PR 0 description: what the library saves against the two hand-written adapters and their 500 lines of wire code, what it costs (the lock delta), and what smaller thing would replace it (the two adapters as they are).


## Pull request 1 — OpenAI-shaped calls run through Pydantic AI

The old Anthropic path stays in `H` as it is and keeps its audit: `AnthropicMessagesProvider` accepts `observer` since PR V and ignores it until PR 2.

### Task 4: The execution module for the OpenAI-shaped path

**Files:**
- Create: `app/kernel/llm/execution/transport.py`, `client.py`, `models.py`, `stream.py`; `app/kernel/llm/tests/__init__.py`
- Test: `app/kernel/llm/tests/test_execution.py`

**Interfaces:**
- Produces: `WireState` (`"idle"`, `"dispatched"`, `"responded"`, `"completed"`, `"aborted"`) and `RecordingObserver` with `state`, `status_code`, `end: Literal["marker", "eof"] | None`, `reason: AbortReason | None`; a second terminal call is ignored.
- Produces: `GuardedTransport(inner: httpx2.AsyncBaseTransport, *, endpoint_origin: str, drop_credentials: bool, max_dispatches: int, observer: AttemptObserver)`, `DestinationRefused`, `RetryBudgetExceeded`.
- Produces: `execution_client(*, endpoint_origin, drop_credentials, request_timeout: float | None, observer, transport: httpx2.AsyncBaseTransport | None = None) -> AbstractAsyncContextManager[httpx2.AsyncClient]`.
- Produces: `model_for(*, kind, base_url, model, api_key, http_client) -> Model`; in this PR a kind other than `openai-chat` raises `UnknownProviderKindError`.
- Produces: `settings_for(*, request, temperature_default, request_timeout, streaming) -> ModelSettings`; `messages_for(request)`; `parameters_for(request)`.
- Produces: `stream_completion(*, kind, base_url, model, api_key, request, temperature_default=None, request_timeout=None, observer=None) -> AsyncIterator[CompletionEvent]`.
- Consumes: the existing `IncompleteStreamError` with `CompletionReason.EOF` and its `ErrorCode.PROVIDER_ERROR` mapping from Gesamtbericht 15.

- [ ] **Step 1: Write the failing tests**

```python
async def test_the_transport_dispatches_once_and_refuses_the_second():
    seen = []
    inner = httpx2.MockTransport(lambda request: seen.append(request) or httpx2.Response(200))
    observer = RecordingObserver()
    guard = GuardedTransport(inner, endpoint_origin="https://api.example", drop_credentials=False,
                             max_dispatches=RETRY_POLICY.sdk_dispatches_per_call, observer=observer)
    async with httpx2.AsyncClient(transport=guard) as client:
        await client.post("https://api.example/v1/x")
        with pytest.raises(RetryBudgetExceeded):
            await client.post("https://api.example/v1/x")
    assert len(seen) == 1 and observer.state is WireState.responded


async def test_a_refused_destination_never_reports_a_dispatch():
    seen = []
    inner = httpx2.MockTransport(lambda request: seen.append(request) or httpx2.Response(200))
    observer = RecordingObserver()
    guard = GuardedTransport(inner, endpoint_origin="https://api.example", drop_credentials=False,
                             max_dispatches=1, observer=observer)
    async with httpx2.AsyncClient(transport=guard) as client:
        with pytest.raises(DestinationRefused):
            await client.post("https://other.example/v1/x")
    assert seen == [] and observer.state is WireState.idle


async def test_a_redirect_to_another_origin_never_carries_the_credential():
    seen = []
    inner = httpx2.MockTransport(lambda request: seen.append(request)
                                 or httpx2.Response(307, headers={"location": "https://other.example/v1/x"}))
    async with execution_client(endpoint_origin="https://api.example", drop_credentials=False,
                                request_timeout=None, observer=RecordingObserver(), transport=inner) as client:
        with pytest.raises(httpx2.HTTPStatusError):
            await client.post("https://api.example/v1/x", headers={"authorization": "Bearer secret"})
    assert [request.url.host for request in seen] == ["api.example"]


async def test_the_transport_drops_credentials_for_a_keyless_endpoint():
    seen = []
    inner = httpx2.MockTransport(lambda request: seen.append(request) or httpx2.Response(200))
    guard = GuardedTransport(inner, endpoint_origin="http://localhost:11434", drop_credentials=True,
                             max_dispatches=1, observer=RecordingObserver())
    async with httpx2.AsyncClient(transport=guard) as client:
        await client.post("http://localhost:11434/v1/chat/completions",
                          headers={"authorization": "Bearer placeholder", "x-api-key": "placeholder"})
    assert "authorization" not in seen[0].headers and "x-api-key" not in seen[0].headers


def test_the_observer_receives_no_request_and_no_response():
    assert sorted(name for name in vars(RecordingObserver()) if not name.startswith("_")) == [
        "end", "reason", "state", "status_code"]


def test_a_terminal_event_is_reported_once():
    observer = RecordingObserver()
    observer.dispatched(); observer.response_received(200); observer.completed("marker"); observer.aborted("cancelled")
    assert observer.state is WireState.completed and observer.end == "marker"


def test_settings_derive_from_the_policy():
    settings = settings_for(request=CompletionRequest.user("x"), temperature_default=None, request_timeout=120.0, streaming=True)
    assert settings["max_retries"] == RETRY_POLICY.sdk_dispatches_per_call - 1 == 0
    assert settings["request_timeout"] == 120.0 and settings["first_event_timeout"] == 120.0
```

Also pin equivalent default-port/case/trailing-dot origins (one dispatch) and changed scheme, host or non-default port (zero dispatches and no forwarded credential).

- [ ] **Step 2: Run to verify they fail.** Run: `just test-file app/kernel/llm/tests/test_execution.py` after creating that directory and file. Expected: FAIL at collection.
- [ ] **Step 3: Implement `transport.py`.** `handle_async_request` raises `DestinationRefused` when `app.kernel.network.endpoint_origin(str(request.url))` differs from the configured endpoint normalized by the same helper (as in credential binding and settings), raises `RetryBudgetExceeded` past `max_dispatches`, deletes `authorization` and `x-api-key` when `drop_credentials`, calls `observer.dispatched()` immediately before the inner transport and `observer.response_received(status_code)` when a response arrives.
- [ ] **Step 4: Add the dependency and implement the rest.** Run `uv add "pydantic-ai-slim[openai]==2.84.0"` unless PR V added the dependency. `execution_client` opens `create_async_httpx2_client(timeout=…, transport=GuardedTransport(transport or httpx2.AsyncHTTPTransport(), …))` with `follow_redirects=False`. `settings_for` sets `max_retries` from the policy and `request_timeout` and `first_event_timeout` from the limit. `stream_completion` enters `model_request_stream` under a shielded exit that always closes the client, whatever ends the call. It reports `completed("marker")` when the end marker of 15 was seen and `completed("eof")` when the stream ended without it. Without the marker it ends as the old path ends under 15: the existing `IncompleteStreamError` with reason `EOF` after the text already yielded, and no `DONE`, so that a missing marker is neither a domain success nor a done frame. Otherwise it yields `Delta` per text delta, one `Usage` when the final response reports counts, then `DONE`. It reports `aborted(reason)` on a failure, maps 404 and 401 without vendor text, and uses the existing monotonic deadline/remaining-time `attempt_budget` contract where A11 shows enforcement is needed; each wait uses the time left, not a new timeout on each chunk. Pin the endless-stream case to `StreamTimeBudgetError`, observer reason `time_budget`, one dispatch and the existing coded error frame without a done frame. The module sets `pydantic_ai.BANNER_ENABLED = False` at import.
- [ ] **Step 5: Run to verify they pass.** Run: `just test-file app/kernel/llm/tests/test_execution.py`. Expected: PASS.
- [ ] **Step 6: Commit after the review is green**

```bash
git add app/kernel/llm/execution app/kernel/llm/tests pyproject.toml uv.lock
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "refactor(kernel): add the Pydantic AI execution module for the OpenAI-shaped path"
```

### Task 5: The audit binds the observer to the attempt

**Files:**
- Modify: `app/kernel/llm/{audit,structured}.py`, `app/kernel/llm/execution/transport.py`, `app/capabilities/knowledge/audit_booking.py`, `app/capabilities/chat/turns.py`
- Test: `app/kernel/tests/test_llm_audit.py`, `app/capabilities/knowledge/tests/{test_extraction,test_consistency}.py`, `app/capabilities/chat/tests/test_interviews.py`

**Interfaces:**
- Consumes: `book_attempt`, `llm_usage_daily` and `llm_attempt_keys.attempt_id` as merged in 05; nullable usage as merged in 07; the internal completion reason as merged in 15.
- Produces: `audited_stream` and each `_run_attempt` / `_ask` in `ask_structured` pass one observer to the existing `TextProvider.stream(..., observer=observer)`. `AuditedCall.dispatch: DispatchEvidence` separates `"not_dispatched"` (the guarded path positively stopped before handoff), `"dispatched"` (observer's handoff marker), and `"unknown"` (no proof either way); `DispatchEvidence = Literal["not_dispatched", "dispatched", "unknown"]`. A missing marker alone, exceptions or cancellation alone, and legacy providers that do not report wire events cannot prove no send. Preserve their conservative accounting, never synthesize zero usage; D holds unknown sends for reconciliation. Report a proven non-send to the owner callback for settlement but skip `book_attempt` and usage accumulation in both `book_audited_call` and Chat `_record_calls`. Booking still uses the original UUID.
- Add an optional `begin_attempt: Callable[[], Awaitable[UUID]] | None = None` to the two audited entry points (the keyword lands in this task; D Task 2 supplies the callback). The entry point calls it after endpoint and dispatch-limit checks, immediately before marking handoff and invoking the inner transport — for the first and each corrective attempt. Without it the current in-memory UUID allocation stands; with it, the returned UUID is this attempt's identity at observer, `AuditedCall` and `book_attempt`. A raise vetoes the send: this is the last application admission point, and failed validation or a definite pre-handoff cancel dispatches nothing. No lock is held beyond it. D uses the same seam to reserve, authorize and revalidate each first/corrective send and Chat to recheck the rendered suggestion. Metered production cutover waits for wire hooks on both real adapters (Tasks 6 and 8); the configured fake applies the same checks at its simulated dispatch boundary, without inventing a network request.

| Moment | Booking contract | Observer |
|---|---|---|
| Before the call | allocate one UUID in memory | state `idle` |
| The guard or last admission check proves no handoff | no booking, key or bucket delta | `not_dispatched`; idle alone is insufficient |
| The inner transport is about to send | mark dispatch in memory; book this attempt when it ends | `dispatched()` |
| A response arrives | HTTP status is transient | `response_received(status)` |
| The stream ends | the caller observes one `Done` after the marker, or the typed incomplete failure with reason `EOF`; SSE emits an error and no `Done` for EOF | `completed("marker")` or `completed("eof")` |
| A failure or a cancel after dispatch | book one error; token counts the provider did not report remain `None` | `aborted(reason)` |
| End | one `book_attempt(attempt_id=…, …)` in the shielded `finally`; increment the matching `llm_usage_daily` bucket once and insert the opaque key at `llm_attempt_keys.attempt_id` | nothing more |

The booking transaction deduplicates the same UUID while its key is retained (30 days, then eligible for pruning). `LlmAttemptKey` is an opaque key, not usage, cost, or proof of external success. A normal return from `book_attempt` does not prove a committed booking. Test the swallowed write failure by inspecting the scoped key and bucket in a separate session. Do not retry the provider to make accounting succeed.

C Task 5 adds the optional `begin_attempt` callback keyword above; D Task 2 supplies it. The order callback validates the still-current authorization, reserves and persists the attempt UUID, and returns it immediately before each provider dispatch; the observer and `AuditedCall` carry that ID unchanged through the existing `book_attempt` caller. A corrective retry invokes the callback again. C adds no durable attempt store; D owns admission, settlement and recovery with the same identity.

- [ ] **Step 1: Read the merged contract.** Locate UUID allocation, the shielded `book_attempt` call and the caller's completion events or typed failure. There is no persisted intent, dispatch state or completion reason. Keep the existing audit transaction independent of a domain rollback.
- [ ] **Step 2: Write the failing tests.** Read before/after snapshots in a separate session, scoped to the test user: bucket key (`user_id`, UTC day, `task_key`, `provider_kind`, `model`) and the set of `llm_attempt_keys.attempt_id`. Pin the booking day. A forwarding spy captures arguments to `book_attempt` while performing the real booking. Match the new keys to those captured IDs and assert the expected bucket deltas; no test reads an individual usage row.

  - Add `test_structured_attempt_counts_only_proven_sends` to both Knowledge files and `test_interview_attempt_counts_only_proven_sends` to Chat. Test refusal and cancellation before the first send (zero requests/keys/bucket delta and no run usage increment), before correction after one malformed answer (one request/key/call, none for correction), and cancellation after a request arrives (exactly one booking for that send, unknown usage when absent). Prove an interrupted/unobserved handoff is not treated as a refundable non-send. Use the existing guarded transport probe for the before/after boundary, not a mock that merely raises without dispatch evidence.
  - `test_an_abort_before_dispatch_counts_no_attempt`: the destination guard refuses; no call to `book_attempt`, no new key and no bucket delta. A raising `begin_attempt` behaves the same, with the refusal surfacing at the caller.
  - `test_an_abort_after_dispatch_is_exactly_one_durable_attempt`: wait for the stand-in to receive the request, cancel before it sends its response and observe cancellation at the caller. One new key; the bucket gains one call, one error and one in each unknown-token counter; known-token totals do not change.
  - `test_four_attempts_with_a_domain_rollback_stay_four`: run the actual extraction worker on the database; each job attempt receives one malformed answer and one corrective answer. Roll back the first job attempt after booking. The stand-in receives four requests; four distinct keys and a four-call delta survive.
  - `test_dispatch_is_observed_before_the_response_arrives`: hold the stand-in response after receiving the request; observe dispatch on the live observer while neither the key nor the bucket has changed. Release the response and assert one booking.
  - `test_an_audit_write_failure_is_not_a_second_dispatch`: force a transactional booking failure after a dispatched request; the bucket and key stay unchanged, the provider sees one request, and the original outcome still reaches the caller.
  - `test_a_repeated_completion_report_is_idempotent`: capture the real `book_attempt` payload and replay it twice with the same UUID inside the retention window. After the first booking, the key set and every bucket counter stay unchanged.
  - `test_an_old_anthropic_call_is_accounted_as_before`: `run_ending` exercises success with explicit reported counts, failure and abort before usage. For each ending it checks the caller-visible result, one new key, and the scoped bucket delta for `anthropic`: one call, zero or one error as appropriate, and either the reported token totals or one in each unknown counter with no token-total increase. Also exercise one reported count and one `None`: update only the reported total and the other count's unknown counter.
  - `test_an_eof_without_the_end_marker_is_neither_success_nor_a_done_frame`: feed EOF to the OpenAI-shaped path. At the caller assert `IncompleteStreamError` with `reason == CompletionReason.EOF`; on a separate SSE run assert the coded error and no `Done`. Each run adds one key, call and error.

- [ ] **Step 3: Run to verify they fail.** Run: `just test-file app/kernel/tests/test_llm_audit.py` and the three structured-owner files in Step 5. Expected: FAIL for the new dispatch-based assertions; existing booking and completion behavior remains characterization.
- [ ] **Step 4: Implement.** Bind the observer to the in-memory UUID. Track dispatch and outcome in memory on both paths. Suppress booking only for a proven pre-handoff stop; pass a structured attempt's evidence through its existing audit callback. Preserve the existing conservative booking for providers without wire events. The caller observes completion through the stream result; the booking has no completion reason field.
- [ ] **Step 5: Run to verify they pass.** Run: `just test-file app/kernel/tests/test_llm_audit.py && just test-file app/kernel/tests/test_jobs.py && just test-file app/capabilities/knowledge/tests/test_extraction.py && just test-file app/capabilities/knowledge/tests/test_consistency.py && just test-file app/capabilities/chat/tests/test_interviews.py`. Expected: PASS.
- [ ] **Step 6: Commit after the review is green**

```bash
git add app/kernel/llm/{audit,structured}.py app/kernel/llm/execution/transport.py app/kernel/tests/test_llm_audit.py app/capabilities/knowledge/{audit_booking.py,tests/test_extraction.py,tests/test_consistency.py} app/capabilities/chat/{turns.py,tests/test_interviews.py}
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "refactor(kernel): bind each wire dispatch to its audited attempt"
```

### Task 6: The OpenAI-shaped provider delegates

**Files:**
- Modify: `app/kernel/llm/openai_chat.py:57-89`, `:146-225`
- Test: `app/kernel/llm/tests/test_wire_parity.py` (inside the compared area); unchanged: `test_llm_openai_chat.py`, `test_llm_wire_characterization.py`, `test_llm_provision.py`

- [ ] **Step 1: Write the failing tests**

```python
async def test_a_keyless_endpoint_receives_no_credential_header(chat_vendor):
    events = [event async for event in OpenAIChatProvider(base_url=chat_vendor.base_url, model="m", api_key="").stream(CompletionRequest.user("hello"))]
    assert type(events[-1]) is Done and "authorization" not in chat_vendor.last["headers"]


def test_the_migrated_path_reports_wire_events_and_the_old_one_does_not():   # the intermediate state only; Task 8 replaces this test
    assert OpenAIChatProvider(base_url="http://x", model="m", api_key="k").reports_wire_events is True
    assert AnthropicMessagesProvider(base_url="http://x", model="m", api_key="k").reports_wire_events is False   # the intermediate state, until PR 2
    assert FakeProvider().reports_wire_events is False


@pytest.mark.parametrize("ending", ["success", "failure", "abort"])
async def test_a_call_on_the_migrated_openai_path_is_accounted_for_every_ending(chat_vendor, resolved_for, user, ending):
    await run_ending(ending, chat_vendor, resolved_for(chat_vendor, "k"), user)


async def test_a_refused_first_attempt_is_the_only_dispatch(chat_vendor):
    chat_vendor.refuse_requests(status=429)
    with pytest.raises(Exception):
        _ = [event async for event in OpenAIChatProvider(base_url=chat_vendor.base_url, model="m", api_key="k").stream(CompletionRequest.user("hello"))]
    assert chat_vendor.completions() == 1


async def test_a_stream_that_fails_after_text_is_not_retried(chat_vendor):
    chat_vendor.fail_stream("server_error")
    with pytest.raises(Exception):
        _ = [event async for event in OpenAIChatProvider(base_url=chat_vendor.base_url, model="m", api_key="k").stream(CompletionRequest.user("hello"))]
    assert chat_vendor.completions() == 1


async def test_an_endless_stream_ends_at_the_total_budget(chat_vendor):
    chat_vendor.stream_forever("x", 0.01)
    provider = OpenAIChatProvider(base_url=chat_vendor.base_url, model="m", api_key="k", request_timeout=0.5)
    started = monotonic()
    with pytest.raises(Exception):
        _ = [event async for event in provider.stream(CompletionRequest.user("hello"))]
    assert monotonic() - started < 2 and chat_vendor.completions() == 1


async def test_a_budget_end_closes_the_transport(chat_vendor):
    chat_vendor.stream_forever("x", 0.01)
    provider = OpenAIChatProvider(base_url=chat_vendor.base_url, model="m", api_key="k", request_timeout=0.5)
    with pytest.raises(Exception):
        _ = [event async for event in provider.stream(CompletionRequest.user("hello"))]
    assert chat_vendor.client_closed and chat_vendor.completions() == 1


async def test_the_reserved_output_limit_reaches_the_wire(session, user, provider, model, chat_vendor):
    await assign(session, user.id, "writing.rewrite", model.id, OutputProfile(custom=1234))
    resolved = await require_provider(session, user.id, "writing.rewrite")
    request = CompletionRequest(messages=(Message("user", "hello"),), max_tokens=resolved.resolved_output_tokens)
    _ = [event async for event in OpenAIChatProvider(base_url=chat_vendor.base_url, model="m", api_key="k").stream(request)]
    assert resolved.resolved_output_tokens == 1234 == chat_vendor.last["body"]["max_tokens"]


@pytest.mark.parametrize("abort", ["before_text", "after_text", "closing"])
async def test_an_abort_ends_the_transport_and_books_once(chat_vendor, resolved_for, user, abort, caplog):
    before = await accounting_snapshot(user.id, task_key="writing.rewrite", kind="openai-chat", model="m")
    chat_vendor.set_answer("Ein Satz aus vielen Teilen.")
    events = audited_stream(resolved_for(chat_vendor, "k"), CompletionRequest.user("hello"), user_id=user.id, task_key="writing.rewrite")
    response = FinalizingStreamingResponse(answer_events(events, log="test"), media_type="text/event-stream", headers={})
    await serve_until(response, interrupt_response(abort))
    assert chat_vendor.client_closed and chat_vendor.completions() == 1
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    await assert_single_booking(before, errors=1, input_tokens=None, output_tokens=None)


async def test_environment_variables_never_choose_a_target_or_a_credential(chat_vendor, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-foreign")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://foreign.example/v1")
    _ = [event async for event in OpenAIChatProvider(base_url=chat_vendor.base_url, model="m", api_key="k").stream(CompletionRequest.user("hello"))]
    assert chat_vendor.completions() == 1


async def test_nothing_but_the_configured_target_is_contacted(chat_vendor):
    with only_loopback(chat_vendor.origin) as contacted:
        _ = [event async for event in OpenAIChatProvider(base_url=chat_vendor.base_url, model="m", api_key="k").stream(CompletionRequest.user("hello"))]
    assert contacted == [chat_vendor.origin]


async def test_no_error_output_carries_a_key_or_a_request_text(chat_vendor, resolved_for, user, caplog, booking_spy):
    chat_vendor.refuse_requests(status=500, payload={"error": {"message": "key sk-SECRET-1 failed for MARKERPROMPT at https://x/?k=URLSECRET"}})
    with pytest.raises(Exception) as failure:
        _ = [event async for event in audited_stream(resolved_for(chat_vendor, "sk-SECRET-1"), CompletionRequest.user("MARKERPROMPT"),
                                                     user_id=user.id, task_key="writing.rewrite")]
    booking, = booking_spy.calls
    assert booking["error_code"] in CLOSED_ERROR_CODES
    output = " ".join([str(failure.value), str(booking["error_code"])] + [r.getMessage() for r in caplog.records])
    assert all(marker not in output for marker in ("sk-SECRET-1", "MARKERPROMPT", "URLSECRET"))


async def test_a_key_never_reaches_a_changed_provider_address(session, user, provider_with_key, chat_vendor):
    # Gesamtbericht 16 as merged: a changed base_url never carries the stored key
    await move_provider(session, provider_with_key, chat_vendor.base_url)
    with pytest.raises(KeyUnavailableError):
        await require_provider(session, user.id, "writing.rewrite")
    assert chat_vendor.completions() == 0
```

`serve_until` drives the response with the `interrupt_response` helper (`app/kernel/testing/streams.py:59`) and disconnects at the named point; the abort points precede the terminal event and use a response without reported usage. `accounting_snapshot` and `assert_single_booking` implement Task 5's scoped bucket and UUID checks; `run_ending` reuses that task's ending matrix. The forwarding `booking_spy` checks the closed `ErrorCode` passed to the writer. The recorded keys of a stand-in request are read as the existing adapter tests read them. The SSE side of the sanitization case is asserted through `failure_frame`: the frame text carries none of the markers.

- [ ] **Step 2: Run to verify they fail.** Run: `just test-file app/kernel/llm/tests/test_wire_parity.py` after creating that file. Expected: FAIL, `TypeError: stream() got an unexpected keyword argument` is gone since PR V; the cases fail on the wire assertions.
- [ ] **Step 3: Delegate `stream` and remove the wire code.** `OpenAIChatProvider.stream` becomes the one delegation to `stream_completion(kind="openai-chat", …)`, and the class sets `reports_wire_events = True`. Delete `client_for`, `_NO_KEY`, `_KEYLESS_HEADERS`, `keyless_headers`, `TIMEOUT` and the OpenAI SDK imports.
- [ ] **Step 4: Run the new, the unchanged and the characterization tests.** Run: `just test-file app/kernel/llm/tests/test_wire_parity.py && just test-file app/kernel/tests/test_llm_openai_chat.py && just test-file app/kernel/tests/test_llm_wire_characterization.py && just test-file app/kernel/tests/test_llm_provision.py && just test-file app/kernel/tests/test_llm_streaming.py`. Expected: PASS each, output read. The characterization file and its recorded file are not edited. An unchanged test that pins a wire detail outside auth, retries, invalid output, abort, limits, usage and time is rewritten to name the guarantee it protects; the change is listed in the PR.
- [ ] **Step 5: Prove the product paths.** Run: `just test-e2e-local app/capabilities/writing/e2e/test_continuation_e2e.py::test_the_scene_continuation_streams_and_audits app/capabilities/settings/e2e/test_provider_models_e2e.py::test_the_register_form_lists_the_standins_model_ids app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py::test_the_knowledge_flow_runs_end_to_end`. Expected: green, output read.
- [ ] **Step 6: Commit after the review is green**

```bash
git add app/kernel/llm/openai_chat.py app/kernel/llm/tests/test_wire_parity.py app/kernel/tests
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "refactor(kernel): run OpenAI-shaped calls through Pydantic AI"
```

### Task 7: Stream responses name their event version

**Files:**
- Modify: `app/kernel/llm/streaming.py:108-128`; `app/capabilities/writing/e2e/test_continuation_e2e.py`
- Test: `app/kernel/tests/test_llm_streaming.py`

**Interfaces:**
- Produces: `EVENTS_VERSION: Final = "1"`, `EVENTS_HEADER: Final = "X-Narrare-Events"`; every `FinalizingStreamingResponse` carries the header.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_response_names_its_event_version():
    response = FinalizingStreamingResponse(streamed(Delta("Ä"), DONE), media_type="text/event-stream", headers={})
    assert response.headers[EVENTS_HEADER] == "1"


async def test_version_one_frames_are_byte_identical():
    body = "".join([frame async for frame in answer_events(streamed(Delta("Ä"), Usage(1, 2), DONE), log="test")])
    assert body == 'data: {"delta": "Ä"}\n\n' + DONE_FRAME
    assert event_names(body) == ["done"]
```

`streamed` is the helper `test_llm_streaming.py:111` defines. A delta, then usage, then done yields exactly the two existing frames (`streaming.py:79`).

- [ ] **Step 2: Run to verify they fail.** Run: `just test-file app/kernel/tests/test_llm_streaming.py`. Expected: FAIL, `ImportError: EVENTS_HEADER`.
- [ ] **Step 3: Add the header.** In `FinalizingStreamingResponse.__init__`, add `{EVENTS_HEADER: EVENTS_VERSION}`. No frame changes. The existing cases of that file keep success and error bytes, Unicode, the primed first event and the walkaway covered.
- [ ] **Step 4: Run to verify they pass, then the leg.** Run: `just test-file app/kernel/tests/test_llm_streaming.py`. Add to the continuation leg's response read: `assert response.headers["x-narrare-events"] == "1"`. Run: `just test-e2e-local app/capabilities/writing/e2e/test_continuation_e2e.py::test_the_scene_continuation_streams_and_audits`. Expected: PASS, green. Both files are in `H`, not in `K` (T16).
- [ ] **Step 5: Commit after the review is green**

```bash
git add app/kernel/llm/streaming.py app/kernel/tests/test_llm_streaming.py app/capabilities/writing/e2e/test_continuation_e2e.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(kernel): name the stream event version on the response"
```

The commit carries `User-visible: streams tell which event version they speak, so a later client can tell old and new events apart`.

## Pull request 2 — Anthropic calls run through Pydantic AI

Starts only when both prerequisites stand: PR 1 is merged after Part C; and the evaluation adapter has used stored Anthropic profiles for all three knowledge tasks and for rewrite over `messages_vendor`, proven by a run record of that tool. Neither is replaced by a decision to go on, and no other provider stands in (L7). Until then the old Anthropic path stays in `main` and works, audit included.

### Task 8: The Anthropic provider delegates

**Files:**
- Modify: `app/kernel/llm/execution/models.py`, `stream.py` (the `anthropic` branch); `app/kernel/llm/anthropic_messages.py:37-52`, `:152-243`; `pyproject.toml`, `uv.lock` (the `anthropic` extra); `app/capabilities/settings/e2e/helpers.py`
- Create: `app/capabilities/settings/e2e/test_anthropic_product_path_e2e.py`
- Test: `app/kernel/llm/tests/test_wire_parity.py` (new cases); unchanged: `test_llm_anthropic.py`, `test_llm_wire_characterization.py`

**Interfaces:**
- Produces: `model_for(kind="anthropic")` with `AnthropicModel(model, provider=AnthropicProvider(base_url=base_url, api_key=api_key or KEYLESS_PLACEHOLDER, http_client=http_client))`.
- Consumes the shared `DEFAULT_MAX_TOKENS` (4096) from `app/kernel/llm/models.py`; moves `ANTHROPIC_VERSION` and `STRUCTURED_OUTPUTS_BETA` into `execution/models.py` as far as the library settings need them. Reported usage remains nullable per token count on both paths.
- Produces: `AnthropicMessagesProvider.stream(request, *, observer=None)` on the new path; `create_anthropic_provider(page_base_url)` in `e2e/helpers.py`.

- [ ] **Step 0 (PR V2, only when A13 of the `anthropic` extra failed):** Before `O2` is named, add `pydantic-ai-slim[openai,anthropic]==2.84.0` in its own PR with the dependency proof sentence in its description. `K2` then holds no dependency file.

- [ ] **Step 1: Write the failing tests**

```python
ANSWER_SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}


async def test_anthropic_sends_max_tokens_the_system_turn_and_the_structured_beta(messages_vendor):
    request = CompletionRequest(messages=(Message("system", "Rule one\nRule two"), Message("user", "hi")), response_schema=ANSWER_SCHEMA)
    provider = AnthropicMessagesProvider(base_url=messages_vendor.base_url, model="m", api_key="k")
    events = [event async for event in provider.stream(request)]
    assert type(events[-1]) is Done
    body = messages_vendor.last["body"]
    assert body["max_tokens"] == DEFAULT_MAX_TOKENS == 4096 and body["system"] == "Rule one\nRule two"
    assert body["output_format"]["type"] == "json_schema"
    assert "structured-outputs-2025-11-13" in messages_vendor.last["headers"]["anthropic-beta"]


async def test_anthropic_keyless_call_carries_no_key_and_a_refusal_is_one_dispatch(messages_vendor):
    provider = AnthropicMessagesProvider(base_url=messages_vendor.base_url, model="m", api_key="")
    _ = [event async for event in provider.stream(CompletionRequest.user("hi"))]
    assert "x-api-key" not in messages_vendor.last["headers"]
    messages_vendor.refuse_requests(status=401)
    with pytest.raises(ProviderAuthError):
        _ = [event async for event in provider.stream(CompletionRequest.user("hi"))]
    assert len(messages_vendor.received) == 2  # one per call, none retried


def test_the_migrated_paths_report_wire_events_in_the_final_state():      # replaces the intermediate-state test of Task 6
    assert OpenAIChatProvider(base_url="http://x", model="m", api_key="k").reports_wire_events is True
    assert AnthropicMessagesProvider(base_url="http://x", model="m", api_key="k").reports_wire_events is True
    assert FakeProvider().reports_wire_events is False


@pytest.mark.parametrize("kind", ["openai-chat", "anthropic"])
@pytest.mark.parametrize("ending", ["success", "failure", "abort"])
async def test_a_call_is_accounted_the_same_on_both_migrated_paths(kind, ending, stand_in_of, resolved_for, user):
    await run_ending(ending, stand_in_of(kind), resolved_for(stand_in_of(kind), "k", kind=kind), user)


@pytest.mark.parametrize("case", ["fail_after_text", "eof_without_stop", "endless", "abort_before_text", "abort_after_text", "abort_closing"])
async def test_anthropic_stream_endings_match_the_openai_matrix(messages_vendor, resolved_for, user, case, caplog):
    before = await accounting_snapshot(user.id, task_key="writing.rewrite", kind="anthropic", model="m")
    outcome = await run_case(case, messages_vendor, resolved_for, user, kind="anthropic")
    assert len(messages_vendor.received) == 1
    await assert_single_booking(before, errors=1, input_tokens=None, output_tokens=None)
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    if case == "endless":
        assert outcome.elapsed < 2 and messages_vendor.client_closed      # proven by the shielded exit of Task 4, not assumed
    elif case.startswith("abort"):
        assert messages_vendor.client_closed
    else:
        assert outcome.raised == RECORDED[case]


async def test_an_anthropic_eof_without_the_end_marker_is_neither_success_nor_a_done_frame(messages_vendor, resolved_for, user):
    messages_vendor.omit_stop_frame()
    resolved = resolved_for(messages_vendor, "k", kind="anthropic")
    with pytest.raises(IncompleteStreamError) as failure:
        await collect(audited_stream(resolved, CompletionRequest.user("hello"), user_id=user.id, task_key="writing.rewrite"))
    assert failure.value.reason == CompletionReason.EOF
    body = await sse_body_of(resolved, user)
    assert event_names(body) == ["error"]


async def test_anthropic_no_error_output_carries_a_key_or_a_request_text(messages_vendor, resolved_for, user, caplog, booking_spy):
    messages_vendor.refuse_requests(status=500, payload={"error": {"type": "api_error", "message": "key sk-SECRET-2 for MARKERPROMPT"}})
    with pytest.raises(Exception) as failure:
        _ = [event async for event in audited_stream(resolved_for(messages_vendor, "sk-SECRET-2", kind="anthropic"),
                                                     CompletionRequest.user("MARKERPROMPT"), user_id=user.id, task_key="writing.rewrite")]
    booking, = booking_spy.calls
    assert booking["error_code"] in CLOSED_ERROR_CODES
    output = " ".join([str(failure.value), str(booking["error_code"])] + [r.getMessage() for r in caplog.records])
    assert all(marker not in output for marker in ("sk-SECRET-2", "MARKERPROMPT"))
```

`stand_in_of` returns the chat or the messages stand-in for a provider kind, and `run_ending` is the helper of Task 5; `run_case` runs one case of the characterization catalog and returns its elapsed time and the exception it raised; the matrix uses responses without reported usage and closes before the terminal event; `RECORDED` is that catalog's outcome for the case; `sse_body_of` frames one audited call with `answer_events`.

- [ ] **Step 2: Run to verify they fail.** Run: `just test-file app/kernel/llm/tests/test_wire_parity.py`. Expected: the new cases FAIL, `UnknownProviderKindError`.
- [ ] **Step 3: Delegate `stream` and remove the wire code.** Run `uv add "pydantic-ai-slim[openai,anthropic]==2.84.0"` unless PR V2 added the extra. `AnthropicMessagesProvider.stream` becomes the one delegation with `kind="anthropic"`, and the class sets `reports_wire_events = True`. Delete `_error_detail`, `_refusal`, `_stream_error`, the httpx client code and the moved constants.
- [ ] **Step 4: Run the new, the unchanged and the characterization tests.** Run: `just test-file app/kernel/llm/tests/test_wire_parity.py && just test-file app/kernel/tests/test_llm_anthropic.py && just test-file app/kernel/tests/test_llm_wire_characterization.py && just test-file app/kernel/tests/test_llm_streaming.py`. Expected: PASS each, output read. In `app/kernel/llm/tests/test_wire_parity.py`, `test_the_migrated_path_reports_wire_events_and_the_old_one_does_not` of Task 6 is deleted and replaced by `test_the_migrated_paths_report_wire_events_in_the_final_state`: the intermediate state checked `False` for the Anthropic path, the final state checks `True`, and the file holds exactly one of the two at any time. The ledger comparisons of both providers stay. In `app/kernel/tests/test_llm_audit.py`, `test_an_old_anthropic_call_is_accounted_as_before` of Task 5 is renamed to `test_an_anthropic_call_is_accounted` and kept: its outcomes hold in the final state too.
- [ ] **Step 5: Prove the product path, not only the probe.** `test_anthropic_serves_the_knowledge_tasks_and_rewrite_through_the_product`, created as the one node of the new `app/capabilities/settings/e2e/test_anthropic_product_path_e2e.py`: an Anthropic provider aimed at the stack's messages stand-in; one model on it, assigned to `knowledge.extract-entities`, `knowledge.check-consistency`, `chat.ask` and `writing.rewrite`; through the product, an extraction on a chapter, a consistency check, an interview turn and a rewrite. Assert that each result is stored as on the old path and that each exercised task increments its `anthropic` usage bucket by the expected number of provider attempts. The stand-in answers are the recorded ones of the characterization. Run: `just test-e2e-local app/capabilities/settings/e2e/test_anthropic_product_path_e2e.py::test_anthropic_serves_the_knowledge_tasks_and_rewrite_through_the_product`. Expected: green. This leg is the Lane-A proof of the path.
- [ ] **Step 6: Commit after the review is green**

```bash
git add app/kernel/llm/execution app/kernel/llm/anthropic_messages.py app/kernel/llm/tests pyproject.toml uv.lock app/capabilities/settings/e2e
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "refactor(kernel): run Anthropic calls through Pydantic AI"
```


## Pull request S1 — Effective AI settings name origin, destination, cost, reset effect and proven suitability

Shares no file with PR V, 0, 1 and 2. Lane A.

### Task 9: The cascade names the tier and the state after a reset; the catalog separates a statement from silence

**Files:**
- Modify: `app/kernel/llm/resolution.py:138-174`, `:196-254`, `:278-339`; `app/kernel/llm/catalog.py:47-57`, `:148-150` (beside `compute_cost`); `app/kernel/llm/data/refresh.py:52`; `app/kernel/llm/data/models.json` (regenerated); `app/kernel/llm/__init__.py`
- Test: `app/kernel/tests/test_llm_resolution.py`, `test_llm_catalog.py`

**Interfaces:**
- Produces: `Origin = Literal["assignment", "segment", "default", "environment"]`.
- Produces: `ResolvedProvider.origin: Origin = "assignment"`; `ResolvedProvider.credential: Literal["keyed", "keyless"] = "keyless"`, read from the key the resolution itself holds, in `from_profile` and in `environment_provider`.
- Produces: `resolve_provider(session, user_id, task_key, *, ignore: Literal["none", "exact", "all"] = "none")`.
- Produces: `OutputOrigin = Literal["assignment", "segment", "default", "environment"]`; `from_profile(profile, provider, output_profile=None, origin="assignment", *, output_origin: OutputOrigin = "default")`.
- Produces: `cost_basis(info, *, base_url, kind) -> Literal["free", "priced", "unpriced"]` from the tiers `compute_cost` reads (`catalog.py:241-250`).
- Changes: `ModelInfo.supports_json_schema: bool | None`. `_info` accepts `None` for it. `refresh.py` emits `None` when the catalog states no `structured_output`, and `False` only for a stated one. The data file is regenerated with `python -m app.kernel.llm.data.refresh` in the same commit, so that no entry keeps a `False` that only stood for silence.

Model and output provenance are independent: `ResolvedProvider.origin` names the serving model tier. `ResolvedProvider.output_origin: OutputOrigin = "default"` names the source of the applied output choice. For a profile, preserve the existing exact-else-segment output choice even when its model is skipped; without either assignment use `default`. Keep the environment fallback's existing built-in output choice (`environment`). Never derive `output_origin` from the serving model. F extends only the model tier.

Before editing, compare `resolution.py` with Gesamtbericht 07 (`:402-423`) and 30 (`:221-223`, `:291-293`) as merged.

- [ ] **Step 1: Write the failing tests**

```python
async def test_the_resolved_provider_names_the_tier_and_the_credential(session, user, exact, segment, default):
    resolved = await resolve_provider(session, user.id, "writing.rewrite")
    assert resolved.origin in {"default", "environment"} and resolved.credential == "keyless"
    await assign(session, user.id, "writing", segment.id)
    assert (await resolve_provider(session, user.id, "writing.rewrite")).origin == "segment"
    await assign(session, user.id, "writing.rewrite", exact.id)
    assert (await resolve_provider(session, user.id, "writing.rewrite")).origin == "assignment"


async def test_ignoring_assignments_simulates_the_state_after_a_reset(session, user, exact, segment, default):
    await assign(session, user.id, "writing", segment.id)
    await assign(session, user.id, "writing.rewrite", exact.id)
    one = await resolve_provider(session, user.id, "writing.rewrite", ignore="exact")
    every = await resolve_provider(session, user.id, "writing.rewrite", ignore="all")
    assert (one.origin, one.profile_id) == ("segment", segment.id)
    assert (every.origin, every.profile_id) == ("default", default.id)


async def test_model_and_output_origins_can_differ(session, user, skipped_exact_fake, segment):
    resolved = await resolve_provider(session, user.id, "writing.rewrite")
    assert resolved.origin == "segment" and resolved.profile_id == segment.id
    assert resolved.output_origin == "assignment"
    assert resolved.output_profile == "custom"
    assert resolved.resolved_output_tokens == skipped_exact_fake.output_profile_custom
    # The fixture selects custom output below the serving segment model ceiling.


def test_cost_basis_follows_the_truth_table_of_compute_cost():
    assert cost_basis(None, base_url="http://localhost:11434/v1", kind="openai-chat") == "free"
    assert cost_basis(info(prices=(1.0, 2.0)), base_url="https://api.example/v1", kind="openai-chat") == "priced"
    assert cost_basis(info(prices=(1.0, None)), base_url="https://api.example/v1", kind="openai-chat") == "unpriced"


def test_a_missing_statement_is_unknown_and_a_stated_absence_is_false():
    compacted = compact({"vendor": {"models": {"m1": {}, "m2": {"structured_output": False}, "m3": {"structured_output": True}}}})
    assert [compacted[f"vendor/{m}"]["supports_json_schema"] for m in ("m1", "m2", "m3")] == [None, False, True]
    assert _info("vendor/m1", compacted["vendor/m1"]).supports_json_schema is None
```

- [ ] **Step 2: Run to verify they fail.** Run: `just test-file app/kernel/tests/test_llm_resolution.py && just test-file app/kernel/tests/test_llm_catalog.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the cascade facts, `cost_basis`, the tri-state flag, the refresh rule and the regenerated data file. A test in `test_llm_catalog.py` pins that `free` gives `0.0`, `priced` with counts gives a number and `unpriced` gives `None` in `compute_cost`.
- [ ] **Step 4: Run to verify they pass.** Run: `just test-file app/kernel/tests/test_llm_resolution.py && just test-file app/kernel/tests/test_llm_catalog.py && just test-file app/kernel/tests/test_llm_profiles.py`. Expected: PASS.
- [ ] **Step 5: Commit after the review is green**

```bash
git add app/kernel/llm/resolution.py app/kernel/llm/catalog.py app/kernel/llm/data app/kernel/llm/__init__.py app/kernel/tests/test_llm_resolution.py app/kernel/tests/test_llm_catalog.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "refactor(kernel): name tier, credential and cost basis, and tell a stated absence from silence"
```

### Task 10: The tasks read separates the stored assignment from what serves, and warns only on a proven lack

**Files:**
- Modify: `app/capabilities/settings/model_types.py:59-77`, `assignment_schemas.py:116-143`, `assignments.py:35-110`
- Under D-REG: `app/kernel/prompts/registry.py:116-147`, `:179-218`; the registrations of `knowledge.extract-entities`, `knowledge.check-consistency` and `knowledge.entity-interview`
- Test: `app/capabilities/settings/tests/test_tasks.py`; `app/capabilities/prompts/tests/test_structured_answer.py` (new file under D-REG)

**Interfaces:**
- Adds to `TaskEffective` and `TaskEffectiveRead`: `stored: StoredAssignmentRead | None` (`profile_id`, `output_profile`, `output_profile_custom`, `hidden_reason`); `origin: Origin | None`; `output_origin: OutputOrigin | None`; `destination: DestinationRead | None` (`DestinationRead(kind, origin_url, credential)`); `cost: CostRead(basis, input_per_mtok, output_per_mtok)`; `reset_effect: ResetEffectRead(state: Literal["serves", "none", "disabled"], origin: Origin | None, output_origin: OutputOrigin | None, profile_name: str | None, destination: DestinationRead | None, cost: CostRead | None) | None`; `suitability: SuitabilityRead(state: Literal["unknown", "restricted", "not_applicable"], restrictions: list[RestrictionRead(prompt_key, requirement: Literal["json_schema"])])`.
- Under D-REG: `PromptSpec.structured_answer: bool = False`, `PromptRegistry.register(..., structured_answer: bool = False)`, `PromptRegistry.specs()`.
- Produces: `task_suitability(session, user_id, task_key, resolved) -> SuitabilityRead`, the one read model; `tasks()` uses it for the effective provider.
- Produces: `GET /api/settings/tasks/{task_key}/suitability?profile_id={uuid}` in `assignments_routes.py`: the same read model for a candidate profile, resolved through `from_profile` on the request's read-only session. It writes nothing.

Rules of the read model:

- `stored` is the task's own row, whatever serves; `hidden_reason` is `shadowed`, `profile_missing`, `ai_disabled` or `None`.
- `origin` is the serving model tier; `output_origin` is the independent applied output tier from Task 9. Both are `None` for `none` and `audit`. Carry `output_origin` separately in `TaskEffective`, `TaskEffectiveRead` and `ResetEffectRead` and through the same response builders and generated types.
- `reset_effect` exists exactly when `stored` exists and is the answer of `resolve_provider(..., ignore="exact")`: `state="disabled"` with `origin=None` when the user's AI switch stands, `state="none"` when no tier serves, else `state="serves"` with origin, profile name, destination and cost of what serves next.
- `destination` is `None` for `none`, `audit`, and a configured or environment fake (`base_url=None`). Fake can still serve and have free cost; absent destination is not an unavailable model. With a real endpoint only, `destination.origin_url` uses `app.kernel.network.endpoint_origin(resolved.base_url)`, the same normalized origin as credential binding, the wire guard and restore confirmation. `cost.basis` is `cost_basis`; prices are filled only when the basis is `priced`.
- `suitability.state` is `not_applicable` for `fake`, `none` and `audit`. It is `restricted` exactly when a prompt registered with `structured_answer` rides this task and `resolved.info` exists with `supports_json_schema is False`. A `None`, a missing entry or any other case is `unknown`. The read never refuses an assignment, and the offer of models is unchanged.
- The requirement does not depend on the effective model. The candidate route answers for the model the user is about to choose through the same read model; the page keeps no mapping of its own.
- When A14 is negative or unclear, a `False` reads as unknown as well, and nothing is `restricted`.

- [ ] **Step 1: Confirm the premise of D-REG at the merged state.** Search the registry and the capability contracts for a machine-readable statement of the answer format. If one exists, it replaces the field and this task uses it; record the finding in the task report.
- [ ] **Step 2: Write the failing tests**

```python
async def test_a_task_names_its_stored_assignment_its_origin_and_what_clearing_it_would_serve(service, assigned_exact):
    row = {r.task_key: r for r in await service.tasks()}["writing.rewrite"]
    assert row.stored.profile_id == assigned_exact.profile_id and row.origin == "assignment" and row.output_origin == "assignment"
    assert row.reset_effect.state == "serves" and row.reset_effect.origin in {"segment", "default", "environment"}
    assert row.reset_effect.output_origin in {"segment", "default", "environment"}


async def test_a_stored_assignment_under_a_disabled_switch_still_names_its_reset_effect(service, assigned_exact, ai_disabled):
    row = {r.task_key: r for r in await service.tasks()}["writing.rewrite"]
    assert row.origin is None and row.stored.profile_id == assigned_exact.profile_id
    assert row.reset_effect.state == "disabled" and row.reset_effect.origin is None


async def test_a_hidden_assignment_is_visible_with_its_reason(service, assigned_exact, shadowed_segment):
    rows = {r.task_key: r for r in await service.tasks()}
    assert rows[shadowed_segment.task_key].stored.hidden_reason == "shadowed"
    assert rows[shadowed_segment.task_key].reset_effect.state in {"serves", "none", "disabled"}


async def test_only_a_stated_absence_restricts_and_never_blocks(client, resolved_with, flagged_profile):
    def flagged(flag): return resolved_with(info=ModelInfo(supports_json_schema=flag, **MODEL_INFO_DEFAULTS))
    assert (await task_row(flagged(None), "knowledge.check-consistency")).suitability.state == "unknown"
    assert (await task_row(resolved_with(info=None), "knowledge.check-consistency")).suitability.state == "unknown"
    row = await task_row(flagged(False), "knowledge.check-consistency")
    assert [r.prompt_key for r in row.suitability.restrictions] == ["knowledge.check-consistency"]
    assert [r.prompt_key for r in (await task_row(flagged(False), "chat.ask")).suitability.restrictions] == ["knowledge.entity-interview"]
    response = await client.put("/api/settings/assignments/knowledge.check-consistency", json={"profile_id": str(flagged_profile.id)})
    assert response.status_code == 200


async def test_the_destination_is_an_origin_and_the_credential_is_the_resolved_one(resolved_with):
    row = await task_row(resolved_with(base_url="https://user:pw@api.example/v1?x=1", api_key="sk-secret"))
    assert row.destination == DestinationRead(kind="openai-chat", origin_url="https://api.example", credential="keyed")
    dumped = row.model_dump_json()
    assert "pw" not in dumped and "secret" not in dumped
```

And for the candidate route:

```python
async def test_the_candidate_suitability_is_the_same_read_model(client, service, resolved_with, profile_of):
    flagged = resolved_with(info=ModelInfo(supports_json_schema=False, **MODEL_INFO_DEFAULTS))
    await assign(client, "knowledge.check-consistency", profile_of(flagged).id)
    row = {r.task_key: r for r in await service.tasks()}["knowledge.check-consistency"]
    answer = await client.get(f"/api/settings/tasks/knowledge.check-consistency/suitability?profile_id={profile_of(flagged).id}")
    assert answer.status_code == 200 and answer.json() == row.suitability.model_dump(mode="json")


async def test_asking_for_a_candidate_writes_nothing(client, assigned_exact, other_profile):
    answer = await client.get(f"/api/settings/tasks/writing.rewrite/suitability?profile_id={other_profile.id}")
    assert answer.json()["state"] == "unknown"
    assert [row.task_key for row in await read_assignment_rows()] == [assigned_exact.task_key]
```

And, under D-REG, in `test_structured_answer.py`:

```python
SCHEMA_TO_KEY = {ENTITIES_SCHEMA: "knowledge.extract-entities", FINDINGS_SCHEMA: "knowledge.check-consistency",
                 INTERVIEW_SCHEMA: "knowledge.entity-interview"}


async def test_the_declared_requirement_matches_the_three_call_paths(monkeypatch, app_stack):
    seen = record_ask_structured(monkeypatch)        # patches the name in each capability module that imports it
    await run_extraction(app_stack); await run_consistency(app_stack); await run_interview_turn(app_stack)
    assert {id(schema) for schema in SCHEMA_TO_KEY} <= {id(schema) for schema in seen}   # the three call paths of today run with their schemas
    specs = get_registry().specs()
    for key in SCHEMA_TO_KEY.values():                                                # each of the three declares its requirement
        assert specs[key].structured_answer is True


def test_another_capability_may_declare_its_requirement():
    registry = PromptRegistry()
    registry.register("other.structured", template="t", sample_variables=dict, structured_answer=True)
    assert registry.specs()["other.structured"].structured_answer is True
```

`INTERVIEW_SCHEMA` is the constant `chat/turns.py:253` passes; `record_ask_structured` returns the schemas of the recorded calls. The test names the three call paths of today one by one and compares no set of all registered entries: a further capability may declare its requirement without failing anything, and nothing requires it to.

- [ ] **Step 3: Run to verify they fail.** Add `test_no_endpoint_has_no_destination` in `test_tasks.py` for both fake tiers, `none`, and `audit`; also assert a fake reset fallback has `state="serves"`, no destination, and free cost. Run: `just test-file app/capabilities/settings/tests/test_tasks.py`. Expected: FAIL, `TypeError` on the unknown fields.
- [ ] **Step 4: Implement** the read models, `task_suitability` and the candidate route; under D-REG the field, `specs()` and the three registrations. The consistency test covers the three call paths of today and imposes nothing on any other.
- [ ] **Step 5: Run to verify they pass, then the leg.** Run: `just test-file app/capabilities/settings/tests/test_tasks.py`. Under D-REG: `just test-file app/capabilities/prompts/tests/test_structured_answer.py`. Run: `just test-e2e-local app/capabilities/settings/e2e/test_ai_rules_e2e.py::test_the_assignment_rides_with_its_profile_and_the_resolved_number`. Expected: PASS, green.
- [ ] **Step 6: Commit after the review is green**

```bash
git add app/capabilities/settings/model_types.py app/capabilities/settings/assignment_schemas.py app/capabilities/settings/assignments.py app/capabilities/settings/tests/test_tasks.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "refactor(settings): name stored choice, origin, destination, cost, reset effect and proven suitability per task"
```

### Task 11: The AI rules page shows what is in force and warns at the selection

**Precondition (Lane A, L5):** the Stitch reference of the `settings-ai-rules-2` family (`docs/design/stitch/README.md:206`) shows the task row with origin, destination (including the state with no destination), cost basis, the single-reset consequence, and the suitability note for the selected model beside the assign control, also for a model the user is about to choose; light and dark; committed and approved by the Owner before dispatch.

**Files:**
- Modify: `app/capabilities/settings/web/ai-rules/tasksSection.tsx`; `app/capabilities/settings/web/i18n/de.json`, `en.json`, `fr.json`; `app/capabilities/settings/e2e/test_ai_rules_e2e.py`
- Test: `app/capabilities/settings/web/ai-rules/tasksSection.test.tsx` (new file)

**Interfaces:**
- i18n keys `tasks.origin.*`, `tasks.destination.*`, `tasks.cost.free`, `tasks.cost.priced`, `tasks.cost.unpriced`, `tasks.suitability.unknown`, `tasks.suitability.restricted` (with `{model}` and `{prompts}`) in all three catalogs. `tasks.destination.*` also names the state without a destination: `destination` is `None` for `none`, `audit` and a configured or environment fake (Task 8's rule), which is the normal case in Dev and under the E2E fake; the row then says so and never presents the model as unavailable, and only a real endpoint shows its normalized `origin_url`.
- `SuitabilityNote({ model, state, restrictions })` beside the assign control; the control stays enabled in every state.
- `useCandidateSuitability(taskKey, profileId)`: asks the candidate route as soon as the selection changes and before anything is saved. The note shows that answer and nothing of the page's own.

- [ ] **Step 1: Write the failing test**

```tsx
it("warns at the selection only for a stated absence, names the interview, and does not block", async () => {
  renderTasks([task("chat.ask", { suitability: { state: "unknown", restrictions: [] } })], models([
    model("Lokal", { supports_json_schema: null }), model("Alt", { supports_json_schema: false })]));
  await select("chat.ask", "Lokal");
  expect(await screen.findByText("Eignung für diese Aufgabe unbekannt")).toBeInTheDocument();
  await select("chat.ask", "Alt");
  expect(screen.getByText(/Entitätsinterview/)).toBeInTheDocument();
  expect(screen.getByRole("combobox")).toBeEnabled();
});
```

- [ ] **Step 2: Run to verify it fails.** Run: `pnpm --dir web exec vitest run ../app/capabilities/settings/web/ai-rules/tasksSection.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement** origin, destination, cost basis, the single-reset consequence and the note as the reference shows them. The note for the model just chosen comes from `useCandidateSuitability`, asked before the assignment is saved; the Vitest case asserts that the page queries the route for the candidate and renders no requirement of its own.
- [ ] **Step 4: Run to verify they pass.** Run the Vitest command (a `destination: null` fixture pins the no-destination state); add `test_the_task_row_names_its_origin_cost_and_destination` to `test_ai_rules_e2e.py` — it registers a provider whose base URL points at the test's real HTTP stand-in through the create door, as `test_provider_models_e2e.py` does with `_create_provider_at(vendor.base_url)`, and assigns it to the task, because under the E2E fake the destination is `None`; run `just test-e2e-local app/capabilities/settings/e2e/test_ai_rules_e2e.py::test_the_task_row_names_its_origin_cost_and_destination`. Expected: PASS, green.
- [ ] **Step 5: Commit after the review is green**

```bash
git add app/capabilities/settings/web/ai-rules/tasksSection.tsx app/capabilities/settings/web/ai-rules/tasksSection.test.tsx app/capabilities/settings/web/i18n app/capabilities/settings/e2e/test_ai_rules_e2e.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(settings): show what is in force for each AI task"
```

The commit carries `User-visible: each AI task shows which choice serves it, where its calls go, whether they cost anything, and which of its actions the chosen model is known not to fit`.

## Pull request S2 — Reset with preview, undo record and restore

Stacked on S1. Lane A.

### Task 12: The undo record

**Files:**
- Create: `app/kernel/contracts/settings_snapshot.py`; one Alembic revision, generated with the command ADR-103 names and reviewed
- Modify: `app/kernel/db/revisions.py:167`; `app/kernel/llm/repositories.py` (`AssignmentRepository`); `app/capabilities/writing/novels.py:370` (`delete_series`) and `:465-480` (`delete_novel`); `app/kernel/prompts/models.py` and `app/capabilities/prompts/service.py` for scoped mutation lock order
- Test: `app/kernel/db/tests/test_migrations.py`; `app/api/test_reset.py` (created in this task and extended later); `app/capabilities/writing/tests/test_undo_data_on_deletion.py` (new file)

**Interfaces:**
- Produces: `SnapshotAssignment` and `SnapshotPrompt`, pydantic models with `extra="forbid"`: an assignment item is `task_key`, `profile_id`, `profile_name`, `model`, `output_profile`, `output_profile_custom`, `updated_at` (assignment row), `profile_origin: str | None` (the normalized destination, absent without an endpoint), so that the former model can be shown; a prompt item is `prompt_key`, `novel_id`, `series_id`, `revision_id`, and `revision_id` is never null: a missing revision is created before the record is built (Task 13). No text and no credential is stored (O4, O5).
- Produces: `SettingsSnapshot`, table `settings_snapshots`: `id`, `user_id` (foreign key to `users`, `CASCADE`, not null, unique), `created_at`, `assignments` (JSON), `prompts` (JSON).
- Produces: `SettingsSnapshotRepository(session, user_id)` with `get()`, `replace(*, assignments, prompts)` (upsert on the caller's transaction), `forget_scopes(*, novel_id=None, series_id=None) -> int`, `payload(snapshot) -> SnapshotPayload` (validates both columns, raises on an unknown key) and `lock()` (row lock).
- Produces `AssignmentRepository.lock_area() -> None` in `app/kernel/llm/repositories.py`: per-user transaction advisory lock, no commit; acquired even without assignments or an undo row. Task 13 consumes it.
- Produces one lock order for reset, restore and owner deletion: user-owned `FOR UPDATE` rows first (novels by ID, then series by ID; series deletion includes affected member novels before touching canon or unlinking); use the real row-lock queries (`EffectiveCanonRepository.locked_novel` / `locked_series` on the shared kernel seam; `NovelRepository.lock_for_delete` belongs to the Writing owner repository). Re-read ownership/membership under the locks; replan rather than acquire a new novel lock after a series lock. Then take applicable per-prompt advisory locks in deterministic scope/key order (`PromptTemplateRepository._lock_scope`, keyed by user/scope/key; this is **not** a book or series row lock), the per-user `AssignmentRepository.lock_area()` transaction advisory lock introduced for reset (including prompt-only snapshots), provider rows then profile rows by ID for restore, and finally the user's undo row. Acquire required locks before rechecking and mutating those rows; never take an earlier lock after a later one. Novel row locks also serialize against Knowledge enqueue/completion before job/work rows are touched. No model call under locks.

- [ ] **Step 1: Write the failing tests**

```python
async def test_the_undo_record_holds_assignments_and_revision_references_only(session, user, assigned_with_custom_limit, overridden):
    repository = SettingsSnapshotRepository(session, user.id)
    snapshot = await repository.replace(
        assignments=[SnapshotAssignment(**assignment_item(assigned_with_custom_limit))],
        prompts=[SnapshotPrompt(prompt_key="chat.ask", novel_id=overridden.novel_id, series_id=None, revision_id=overridden.active_revision_id)])
    dumped = json.dumps([snapshot.assignments, snapshot.prompts], default=str)
    assert "api_key" not in dumped and "sk-" not in dumped and overridden.content not in dumped
    assert snapshot.assignments[0]["output_profile_custom"] == assigned_with_custom_limit.output_profile_custom


async def test_one_record_per_user_survives_a_new_session(session_factory, user):
    async with session_factory() as session:
        await SettingsSnapshotRepository(session, user.id).replace(assignments=[], prompts=[])
        await session.commit()
    async with session_factory() as session:
        assert await SettingsSnapshotRepository(session, user.id).get() is not None


async def test_a_manipulated_payload_is_refused(session, user):
    await SettingsSnapshotRepository(session, user.id).replace(assignments=[], prompts=[])
    await session.execute(text("UPDATE settings_snapshots SET assignments = :a"), {"a": '[{"task_key": "x", "api_key": "sk-1"}]'})
    with pytest.raises(ValidationError):
        payload(await SettingsSnapshotRepository(session, user.id).get())


async def test_another_users_record_is_invisible(session, user, other_user, snapshot_of):
    await snapshot_of(other_user)
    assert await SettingsSnapshotRepository(session, user.id).get() is None
```

And in `test_undo_data_on_deletion.py`: `test_deleting_a_novel_removes_its_undo_data`, `test_deleting_a_series_removes_its_undo_data`, `test_book_deletion_before_a_reset_makes_the_scope_unavailable`, `test_book_deletion_after_a_reset_leaves_no_reference` (the record's JSON names neither the novel id nor the series id, and the deleted scope's revisions are gone). `test_deletion_failure_keeps_scope_revisions_and_undo` injects failure after `forget_scopes` and verifies the unchanged scope, revisions and entire prior undo from a second session, for novel and series. `test_scoped_prompt_save_and_delete_share_row_lock_order` runs save versus real deletion on separate sessions for both scopes, proving the waiter takes the scope row before the prompt advisory lock, finishes without deadlock, and creates no revision after the scope is gone.

- [ ] **Step 2: Run to verify they fail.** Add `test_snapshot_area_lock_serializes_without_an_undo_row` in `app/api/test_reset.py`: exercise `AssignmentRepository.lock_area()` on two same-user sessions (second waits), plus an independent user (does not wait). Run `just test-file app/api/test_reset.py`; expect failure before the lock exists.
- [ ] **Step 3: Implement** the models, the repository, the migration revision and its import, `AssignmentRepository.lock_area()`, and the `forget_scopes` calls in the Writing owner deletion transaction, in the lock order above. Scoped prompt save/delete/restore also take their owned scope row lock before the per-key advisory lock (reuse the scoped lock queries at the kernel seam); an upsert holding an advisory lock must not wait on a book row held by reset/deletion. Global scope has no book row. Serialize snapshot replacement and filtering under the same per-user area lock even for prompt-only resets, including when there is no undo row to lock. Extract `delete_novel_in_tx(novel_id: UUID) -> None` and `delete_series_in_tx(series_id: UUID, payload: SeriesDeleteRequest | None = None) -> None` as owner operations on the caller's session (Writing service is user-scoped); neither commits nor rolls back. Existing public wrappers still commit once on success and roll back on error; E calls the in-transaction operations, never the committing wrappers. Forget matching snapshot items and prompt revisions before the same commit, preserving unrelated items and the surviving record's ID/time. Do not delete anonymous aggregates.
- [ ] **Step 4: Run to verify they pass.** Run: `just test-file app/api/test_reset.py && just test-file app/kernel/db/tests/test_migrations.py && just test-file app/capabilities/writing/tests/test_undo_data_on_deletion.py`. Expected: PASS.
- [ ] **Step 5: Commit after the review is green**

```bash
git add app/kernel/contracts/settings_snapshot.py app/kernel/llm/repositories.py app/kernel/db app/api/test_reset.py app/capabilities/writing/novels.py app/capabilities/writing/tests/test_undo_data_on_deletion.py app/kernel/prompts/models.py app/capabilities/prompts/service.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "refactor(kernel): add the per-user undo record"
```

### Task 13: The owner operations

**Files:**
- Modify: `app/kernel/llm/repositories.py:277`; `app/capabilities/settings/assignments.py`; `app/capabilities/prompts/service.py`
- Test: `app/capabilities/settings/tests/test_tasks.py`; `app/capabilities/prompts/tests/test_reset_operations.py` (created in Task 12)

**Interfaces:**
- Produces: `AssignmentRepository.clear_all() -> list[TaskAssignment]`; `delete_confirmed(rows: Sequence[ConfirmedRow]) -> int`, which deletes exactly the rows named by `task_key` and `updated_at`; `set_if_unchanged(task_key, profile_id, output_profile, output_profile_custom, *, expected_updated_at: datetime | None) -> bool`; `lock(task_keys)`. Consumes Task 12's `lock_area()`.
- Produces: `HiddenReason = Literal["shadowed", "profile_missing", "ai_disabled"]`; `AssignmentMixin.reset_state() -> list[ResetAssignmentRead]`.
- Produces: `DestinationConfirmation(profile_id: UUID, origin: str | None, model: str, profile_updated_at: datetime, provider_updated_at: datetime | None)`, built by `DestinationConfirmation.of(effective)` from an `EffectiveRead`: what the restore preview showed as current for a profile. A frozen model; the coordinator takes the sequence as the caller gives it and rebuilds nothing.
- Produces: `AssignmentMixin.reset_assignments(rows) -> int` and `restore_assignment(item, *, accepted_destinations: Sequence[DestinationConfirmation]) -> RestoreOutcome`; `RestoreOutcome.kind` is `restored`, `already`, `conflict`, `missing_profile`, `key_unavailable`, `destination_changed`, `confirmation_expired` or `limit_refused`.
- Produces: `PromptScope`; `PromptService.list_overrides(scopes) -> list[PromptOverrideItem]` with `key`, scope, `content`, `content_hash`, `updated_at`, `revision_id`, `restorable` and `inherited: InheritedRead(origin: Literal["series", "global", "bundled"], content, content_hash)`, computed after removing every selected scope.
- Produces: `PromptService.ensure_revisions(items) -> list[UUID]`: for an override without an active revision it records its content as a revision with source `reset`, inside the caller's transaction, and returns the revision id of every item in its order. The coordinator calls it before it builds the undo record.
- Produces: `PromptService.reset_overrides(items) -> int`: deletes the given overrides through the repository; it creates no revision.
- Produces: `PromptService.restore_items(items: Sequence[PromptRestoreItem]) -> list[PromptDetail]`: a revision must belong to the item's key and scope, and the scope to the user (`_require_novel`, `_require_series`, as `delete` does at `:545-548`); an override that exists at that scope is a `conflict` and is not touched.
- None of the service writes commits. `restore_revision` becomes a call to `restore_items` followed by one commit.

`restore_assignment` runs the checks `assign` runs (`assignments.py:168-196`): the profile must exist; the stored output profile must still fit. It resolves the profile's provider: a key its tier cannot produce gives `key_unavailable`; a provider origin that differs from the item's `profile_origin` gives `destination_changed`, and the item is written only when `accepted_destinations` holds a confirmation for that profile. For that check the provider rows and then profile rows are already locked in the Task 12 order (`ProviderRepository.lock`, `ProfileRepository.lock`, `SELECT … FOR UPDATE` in ID order) and stay locked until the write, and the confirmation's origin, model, `profile_updated_at` and `provider_updated_at` are compared with the rows as they are under the locks, immediately before the write. A confirmation that does not match gives `confirmation_expired`. A move of the provider that commits before the locks is such a difference; one that starts during the locks waits until the restore has committed and is a newer change of its own. A confirmation for destination B never activates C. It restores `output_profile` and `output_profile_custom` as stored and writes through `set_if_unchanged`.

- [ ] **Step 1: Write the failing tests**

```python
async def test_delete_confirmed_removes_exactly_the_confirmed_rows(service, assigned_exact, newer_row):
    removed = await AssignmentRepository(service.session, service.user_id).delete_confirmed([confirmed(assigned_exact)])
    assert removed == 1 and [row.task_key for row in await service.assignments()] == [newer_row.task_key]


async def test_ensure_revisions_gives_every_override_a_revision(service_with_overrides, override_without_revision):
    items = await service_with_overrides.list_overrides([global_scope()])
    assert items[0].revision_id is None and items[1].revision_id is not None
    revisions = await service_with_overrides.ensure_revisions(items)
    assert None not in revisions and revisions[1] == items[1].revision_id
    assert await service_with_overrides.reset_overrides(items) == 2


async def test_ensure_revisions_rolls_back_with_the_caller(service_with_overrides, override_without_revision):
    await service_with_overrides.ensure_revisions(await service_with_overrides.list_overrides([global_scope()]))
    await service_with_overrides.session.rollback()
    assert (await service_with_overrides.list_overrides([global_scope()]))[0].revision_id is None


async def test_list_overrides_names_the_inherited_text_after_all_selected_scopes(service_with_overrides, novel_and_series_and_global_override):
    items = await service_with_overrides.list_overrides([novel_scope, series_scope, global_scope])
    assert items[0].inherited.origin == "bundled" and items[0].inherited.content == BUNDLED_TEMPLATE


async def test_restore_items_rolls_back_whole_when_the_second_fails(service_with_overrides, refused_revision):
    items = [valid_item(), PromptRestoreItem(key=refused_revision.prompt_key, novel_id=None, series_id=None, revision_id=refused_revision.id)]
    with pytest.raises(PromptRefusedError):
        await service_with_overrides.restore_items(items)
    await service_with_overrides.session.rollback()
    assert await service_with_overrides.detail(valid_item().key, None) is None


async def test_restore_items_refuses_a_revision_of_another_scope_and_keeps_a_newer_override(service_with_overrides, foreign_revision, newer_override):
    with pytest.raises(PromptRefusedError):
        await service_with_overrides.restore_items([PromptRestoreItem(key=foreign_revision.prompt_key, novel_id=other_novel_id,
                                                                      series_id=None, revision_id=foreign_revision.id)])
    assert (await service_with_overrides.restore_items([valid_item(newer_override.key)]))[0].outcome == "conflict"


async def test_a_concurrent_assignment_between_check_and_write_is_not_overwritten(service, item):
    repository = AssignmentRepository(service.session, service.user_id)
    assert await repository.set_if_unchanged(item.task_key, item.profile_id, item.output_profile, item.output_profile_custom, expected_updated_at=None)
    assert not await repository.set_if_unchanged(item.task_key, item.profile_id, item.output_profile, item.output_profile_custom, expected_updated_at=None)
```

Plus, by name: `test_restore_assignment_restores_the_custom_limit`, `…_refuses_a_moved_destination_without_acceptance`, `…_reports_limit_refused`, `…_missing_profile`, `…_key_unavailable`, `…_already`.

- [ ] **Step 2: Run to verify they fail.** Run: `just test-file app/capabilities/settings/tests/test_tasks.py && just test-file app/capabilities/prompts/tests/test_reset_operations.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the repository operations, the service operations and the `restore_revision` refactor.
- [ ] **Step 4: Run to verify they pass.** Run the two files and `just test-file app/capabilities/prompts/tests`. Expected: PASS.
- [ ] **Step 5: Commit after the review is green**

```bash
git add app/kernel/llm/repositories.py app/capabilities/settings/assignments.py app/capabilities/prompts/service.py app/capabilities/settings/tests/test_tasks.py app/capabilities/prompts/tests
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "refactor(settings): add the transactional owner operations a reset and its undo need"
```

### Task 14: The coordinator and its routes

**Files:**
- Create: `app/api/reset.py`, `app/api/reset_routes.py`, `app/api/reset_schemas.py`
- Modify: `app/api/main.py` (mount; compare with Gesamtbericht 22 and 30 as merged); `app/api/test_reset.py`; `app/capabilities/settings/tests/test_error_declarations.py`

**Interfaces:**
- Produces: `PromptScopeRead(kind: Literal["global", "novel", "series"], id: UUID | None = None)`; `ResetSelection(assignments: bool = False, prompts: bool = False, prompt_scopes: list[PromptScopeRead] = [])`. There is no switch for the undo record.
- Produces: `EffectiveRead(profile_id, profile_name, model, origin, output_origin, destination: DestinationRead | None, cost: CostRead, output_profile, output_profile_custom, profile_updated_at: datetime, provider_updated_at: datetime | None)`: the two timestamps are the version of the profile row and of its provider row.
- Produces: `preview_reset(session, user_id, selection) -> ResetPreview` with `assignments: list[ResetAssignmentChangeRead]` (`task_key`, `hidden_reason`, `from_` with the alias `from`, `to`), `prompts: list[ResetPromptChangeRead]` (`key`, `scope`, `previous_text`, `inherited`), `untouched` (always `keys`, `provider connections`, `grants`), `consequential`, `previous_record: UndoRecordRead | None` (`id`, `created_at`, `replaced_by_this_reset`), `confirmation`.
- Produces: `apply_reset(session, user_id, selection, *, confirmation: str) -> ResetResult` (`changed: bool`, `undo_record_id`, `undo_record_created_at`, `assignments_removed`, `prompts_removed`).
- Produces: `restore_preview(session, user_id) -> RestorePreview` with, per item, `RestoreItemRead(then: SnapshotAssignmentRead, now: EffectiveRead | None)`; `SnapshotAssignmentRead` is the new projection pydantic model over the saved `SnapshotAssignment` columns, defined with it. `then` projects only the saved `SnapshotAssignment` fields (former model/profile, output choice, assignment timestamp and nullable saved origin); no historical prices, model/output tier labels, credentials or profile/provider timestamps were recorded, so do not present any. `now` is the current resolved profile with current origin, cost and version facts when available; `None` for a missing profile. Only `now` constructs `DestinationConfirmation` for a change; compare its normalized origin (or `None`) with the saved `profile_origin`. Do not fill missing historical values from today's profile.
- Produces: `restore_reset(session, user_id, *, expected_record_id: UUID, expected_created_at: datetime, accepted_destinations: Sequence[DestinationConfirmation]) -> RestoreResult`, one outcome per item, with `scope_missing`, `revision_mismatch` and `confirmation_expired`, and for a restored item `activated_origin`, the origin that was activated.
- Produces: `ResetStale(DomainError)` 409 `reset_stale`; `UndoRecordReplaced(DomainError)` 409 `undo_record_replaced`; the 422 codes `reset_nothing_selected`, `reset_scope_required`.
- Routes: `POST /api/settings/reset/preview`, `POST /api/settings/reset`, `GET /api/settings/reset/undo-record`, `POST /api/settings/reset/restore/preview`, `POST /api/settings/reset/restore`.

Rules:

1. **The simulation follows the selection.** With assignments selected, the after-state of every known task is `resolve_provider(..., ignore="all")` and every stored row is listed, hidden ones too. With prompts only, no assignment is listed or simulated. For prompts, the inherited replacement is computed after removing every selected scope.
2. **Prompt scopes are explicit**: at least one of global, a novel, a series; a global-only selection is valid.
3. **The confirmation binds the whole selected state**: the SHA-256 over canonical JSON of the selection; every stored assignment row with `updated_at`; every referenced profile with id, name, model, provider id, kind, `base_url`, `updated_at` and both prices; every selected prompt row with key, scope, `content_hash` and `updated_at`, and its inherited replacement hash; the `to` state of every listed task; and the undo record as displayed, its id and `created_at`, or its absence.
4. **Exactly the confirmed rows go.** Under the lock order of Task 12, the undo record row included (if a selected scope disappeared while waiting, return `reset_stale` without rebuilding the record), the confirmation is recomputed inside the transaction; a difference, also a replaced undo record, is the 409 `reset_stale` with a rollback. Then, in this order: `ensure_revisions` for the selected overrides; the undo record is built with the returned revision ids and replaced; the confirmed assignment rows go through `delete_confirmed` and the confirmed overrides through the repository deletion. After it, a remaining assignment row of the user means a row was inserted meanwhile: the reset stops with 409 and that row stays, the record included. A row inserted after that check is newer than the reset and stays too.
5. **Consequential** is true when a listed task changes its destination, its model, either price or its cost basis.
6. **The undo record follows O5.** A reset that removes at least one row replaces the record in the same transaction, one commit. A reset that removes nothing changes nothing, record included. A preview, a stale confirmation, a conflict and a failure never displace it. A revision created for the record is rolled back with everything else.
7. **Restore is bound to what was shown.** The record's id and creation time must match, else 409 `undo_record_replaced`. A changed normalized `endpoint_origin` is activated only for a profile the user confirmed after the restore preview, and the confirmation names what that preview showed as current: profile id, destination origin, model, the profile row's `updated_at` and the provider row's. From the confirmation check to the write, the provider row and the profile row of each item stay locked, and the check runs again under the locks immediately before the write. A move that commits before the locks gives `confirmation_expired`; a move that starts during the locks waits until the restore has committed and is a newer change of its own. A confirmation for destination B never activates C. The confirmation comes from the restore preview and is not rebuilt by the coordinator. Read the surviving snapshot items under lock after any concurrent deletion; a deleted scope is never restored, even if the earlier preview included it. Ownership of every scope is checked again; nothing is granted; one commit, and an exception rolls back everything.

- [ ] **Step 1: Write the failing tests**

```python
async def test_a_prompts_only_reset_leaves_every_assignment_untouched(session, user, assigned, overridden):
    before = [row.task_key for row in await AssignmentRepository(session, user.id).list_all()]
    selection = ResetSelection(prompts=True, prompt_scopes=[PromptScopeRead(kind="global")])
    result = await apply_reset(session, user.id, selection, confirmation=await confirm(session, user, selection))
    assert result.prompts_removed == 1 and result.assignments_removed == 0
    assert [row.task_key for row in await AssignmentRepository(session, user.id).list_all()] == before


async def test_the_preview_shows_the_whole_reset_with_texts_and_prices(session, user, exact, segment, default, overridden):
    preview = await preview_reset(session, user, ResetSelection(assignments=True, prompts=True, prompt_scopes=[PromptScopeRead(kind="novel", id=overridden.novel_id)]))
    change = next(row for row in preview.assignments if row.task_key == "writing.rewrite")
    assert change.to.profile_id == default.id and change.from_.cost.input_per_mtok != change.to.cost.input_per_mtok
    assert next(row for row in preview.prompts).previous_text == overridden.content and preview.consequential is True


async def test_a_failing_apply_rolls_back_everything_including_the_old_record(session_factory, user, assigned, overridden, old_record):
    async with session_factory() as session:
        selection = ResetSelection(assignments=True, prompts=True,
                                   prompt_scopes=[PromptScopeRead(kind="novel", id=overridden.novel_id), scope_that_refuses(session, user)])
        revisions_before = await revision_count(session, overridden)
        with pytest.raises(PromptRefusedError):        # fails at the second scope, after the record was replaced and rows went
            await apply_reset(session, user.id, selection, confirmation=await confirm(session, user, selection))
    async with session_factory() as session:           # a new session reads what is committed
        assert (await SettingsSnapshotRepository(session, user.id).get()).id == old_record.id
        assert [row.task_key for row in await AssignmentRepository(session, user.id).list_all()] == [assigned.task_key]
        assert await PromptTemplateRepository(session, user.id).row(overridden.key, overridden.novel_id) is not None
        assert await revision_count(session, overridden) == revisions_before      # a revision made for the record is rolled back too


async def test_a_row_inserted_after_the_preview_survives_and_stops_the_reset(session_factory, user, profile_id):
    async with session_factory() as session:
        selection = ResetSelection(assignments=True)
        stale = await confirm(session, user, selection)
    async with session_factory() as other:
        await AssignmentRepository(other, user.id).set("chat.ask", profile_id)
        await other.commit()
    async with session_factory() as session:
        with pytest.raises(ResetStale):
            await apply_reset(session, user.id, selection, confirmation=stale)
    async with session_factory() as session:
        assert [row.task_key for row in await AssignmentRepository(session, user.id).list_all()] == ["chat.ask"]


async def test_a_row_inserted_during_the_apply_is_preserved(session_factory, user, assigned, profile_id, monkeypatch):
    async with session_factory() as session, session_factory() as other:
        selection = ResetSelection(assignments=True)
        token = await confirm(session, user, selection)
        insert_before_the_deletion(monkeypatch, other, user, "chat.ask", profile_id)   # commits between the recomputed confirmation and the deletion
        with pytest.raises(ResetStale):
            await apply_reset(session, user.id, selection, confirmation=token)
        assert await AssignmentRepository(session, user.id).for_task("chat.ask") is not None


async def test_the_undo_record_is_replaced_by_every_changing_reset_and_by_nothing_else(session, user, assigned, old_record):
    selection = ResetSelection(assignments=True)
    await preview_reset(session, user, selection)
    assert (await SettingsSnapshotRepository(session, user.id).get()).id == old_record.id     # a preview never writes
    result = await apply_reset(session, user.id, selection, confirmation=await confirm(session, user, selection))
    record = await SettingsSnapshotRepository(session, user.id).get()
    assert result.changed is True and record.id == result.undo_record_id != old_record.id
    empty = await apply_reset(session, user.id, ResetSelection(assignments=True), confirmation=await confirm(session, user, ResetSelection(assignments=True)))
    assert empty.changed is False and (await SettingsSnapshotRepository(session, user.id).get()).id == record.id


async def test_restore_refuses_a_replaced_record(session, user, assigned, newer_record):
    with pytest.raises(UndoRecordReplaced):
        await restore_reset(session, user.id, expected_record_id=uuid4(), expected_created_at=assigned.created_at, accepted_destinations=[])


async def test_restore_activates_only_an_explicitly_confirmed_destination(session, user, assigned, provider_row):
    result = await apply_reset(session, user.id, ResetSelection(assignments=True), confirmation=await confirm(session, user, ResetSelection(assignments=True)))
    await move_provider(session, provider_row, "https://other.example/v1")
    args = dict(expected_record_id=result.undo_record_id, expected_created_at=result.undo_record_created_at)
    restored = await restore_reset(session, user.id, accepted_destinations=[], **args)
    assert restored.assignments[0].outcome == "destination_changed" and await AssignmentRepository(session, user.id).for_task(assigned.task_key) is None
    shown = (await restore_preview(session, user.id)).assignments[0]
    restored = await restore_reset(session, user.id, accepted_destinations=[DestinationConfirmation.of(shown.now)], **args)
    assert restored.assignments[0].outcome == "restored"


async def test_restore_confirmation_expires_when_the_destination_changes_after_the_preview(session, user, assigned, provider_row):
    result = await apply_reset(session, user.id, ResetSelection(assignments=True), confirmation=await confirm(session, user, ResetSelection(assignments=True)))
    await move_provider(session, provider_row, "https://b.example/v1")
    shown = (await restore_preview(session, user.id)).assignments[0]
    accepted = [DestinationConfirmation.of(shown.now)]                       # the user confirmed profile P with destination B
    await move_provider(session, provider_row, "https://c.example/v1")        # P moves on before the restore
    restored = await restore_reset(session, user.id, expected_record_id=result.undo_record_id,
                                    expected_created_at=result.undo_record_created_at, accepted_destinations=accepted)
    assert restored.assignments[0].outcome == "confirmation_expired"
    assert await AssignmentRepository(session, user.id).for_task(assigned.task_key) is None


async def test_a_provider_moving_during_the_restore_waits_and_never_activates_its_new_destination(session_factory, user, assigned, provider_row, monkeypatch):
    record = await reset_with_record(session_factory, user, assigned)
    async with session_factory() as session:                                 # the provider stands at B when the preview is shown
        await move_provider(session, provider_row, "https://b.example/v1")
    async with session_factory() as session:
        shown = (await restore_preview(session, user.id)).assignments[0]
    accepted = (DestinationConfirmation.of(shown.now),)                      # from the real restore preview, held immutable from here on
    confirmed_b = accepted[0].origin
    assert confirmed_b == "https://b.example"
    locked, go = asyncio.Event(), asyncio.Event()
    pause_before_the_restore_write(monkeypatch, locked, go)                 # signals once the rows are locked and checked, before the write
    async with session_factory() as restoring, session_factory() as moving:
        restoring_task = asyncio.create_task(restore_on_session(restoring, user, record, accepted))
        await locked.wait()
        moving_task = asyncio.create_task(move_provider(moving, provider_row, "https://c.example/v1"))   # B -> C during the locks
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(asyncio.shield(moving_task), 0.5)        # the move waits on the provider row
        go.set()
        result = await restoring_task
        await moving_task
    assert result.assignments[0].outcome == "restored" and result.assignments[0].activated_origin == confirmed_b
    async with session_factory() as check:
        assert await provider_origin(check, provider_row.id) == "https://c.example"   # C is the later normalized origin, not the activation


async def test_a_reset_refuses_when_the_displayed_undo_record_was_replaced(session_factory, user, assigned, overridden, old_record):
    async with session_factory() as first:
        selection = ResetSelection(assignments=True)
        token = await confirm(first, user, selection)                     # this preview shows old_record
    async with session_factory() as second:                               # another session resets another area
        other = ResetSelection(prompts=True, prompt_scopes=[PromptScopeRead(kind="global")])
        await apply_reset(second, user.id, other, confirmation=await confirm(second, user, other))
    async with session_factory() as first:
        with pytest.raises(ResetStale):
            await apply_reset(first, user.id, selection, confirmation=token)


async def test_the_undo_record_keeps_the_former_model_for_display(session, user, assigned):
    result = await apply_reset(session, user.id, ResetSelection(assignments=True), confirmation=await confirm(session, user, ResetSelection(assignments=True)))
    record = await SettingsSnapshotRepository(session, user.id).get()
    item = record.assignments[0]
    assert record.id == result.undo_record_id and item["profile_name"] == assigned.profile_name and item["model"] == assigned.model


async def test_restore_rolls_back_whole_when_one_item_fails(session_factory, user, assigned, second_item_that_fails):
    record = await reset_with_record(session_factory, user, assigned, second_item_that_fails.profile)
    async with session_factory() as session:
        with pytest.raises(Exception):
            await restore_reset(session, user.id, expected_record_id=record.id, expected_created_at=record.created_at, accepted_destinations=[])
    async with session_factory() as session:
        assert await AssignmentRepository(session, user.id).for_task(assigned.task_key) is None
        assert (await SettingsSnapshotRepository(session, user.id).get()).id == record.id


@pytest.mark.parametrize("scope", ["novel", "series"])
async def test_deletion_concurrent_with_the_reset_is_serialized(session_factory, user, book, overridden, scope):
    holder, locked = await hold_scope_row(session_factory, book, scope)       # a real transaction holds the row lock and signals it
    await locked
    resetting = asyncio.create_task(apply_on(session_factory, user, ResetSelection(prompts=True, prompt_scopes=[scope_of(scope, book)])))
    await assert_waiting_on_scope_row(session_factory, resetting, holder)    # reset is blocked by the real deletion transaction
    await holder.finish()                                                     # the real deletion commits
    with pytest.raises(ResetStale):
        await resetting
    async with session_factory() as check:
        assert await scope_row(check, book, scope) is None
        assert await SettingsSnapshotRepository(check, user.id).get() is None


@pytest.mark.parametrize("scope", ["novel", "series"])
async def test_deletion_concurrent_with_the_restore_is_serialized(session_factory, user, assigned, book, overridden, scope):
    record = await reset_with_record(session_factory, user, assigned, overridden, scope_of(scope, book))
    holder, locked = await hold_scope_row(session_factory, book, scope)
    await locked
    restoring = asyncio.create_task(restore_on(session_factory, user, record))
    await assert_waiting_on_scope_row(session_factory, restoring, holder)
    await holder.finish()
    restored = await restoring
    assert restored.prompts == []                                              # the deleted scope left nothing to restore
    async with session_factory() as check:
        assert await scope_row(check, book, scope) is None
        assert str(book.id) not in json.dumps((await SettingsSnapshotRepository(check, user.id).get()).prompts)   # no orphaned reference


@pytest.mark.parametrize("scope", ["novel", "series"])
async def test_deletion_after_the_reset_leaves_no_restorable_content(session_factory, user, assigned, book, overridden, scope):
    record = await reset_with_record(session_factory, user, assigned, overridden, scope_of(scope, book))
    async with session_factory() as session:
        await delete_scope(session, book, scope)                               # the real deletion, after the reset
    async with session_factory() as session:
        restored = await restore_reset(session, user.id, expected_record_id=record.id,
                                        expected_created_at=record.created_at, accepted_destinations=[])
        assert restored.prompts == [] and restored.assignments[0].outcome == "restored"
        assert str(book.id) not in json.dumps((await SettingsSnapshotRepository(session, user.id).get()).prompts)


@pytest.mark.parametrize("scope", ["novel", "series"])
async def test_deletion_after_the_restore_leaves_no_restorable_content(session_factory, user, assigned, book, overridden, scope):
    record = await reset_with_record(session_factory, user, assigned, overridden, scope_of(scope, book))
    async with session_factory() as session:
        restored = await restore_reset(session, user.id, expected_record_id=record.id,
                                        expected_created_at=record.created_at, accepted_destinations=[])
        assert [item.outcome for item in restored.prompts] == ["restored"]
    async with session_factory() as session:
        await delete_scope(session, book, scope)                               # the real deletion, after the restore
    async with session_factory() as session:
        assert await scope_row(session, book, scope) is None
        assert str(book.id) not in json.dumps((await SettingsSnapshotRepository(session, user.id).get()).prompts)


async def test_a_confirmation_binds_prices_and_texts(session, user, assigned, overridden):
    selection = ResetSelection(assignments=True)
    first = (await preview_reset(session, user, selection)).confirmation
    await session.execute(text("UPDATE provider_profiles SET name = name || ' x' WHERE id = :id"), {"id": assigned.profile_id})
    await session.commit()
    assert (await preview_reset(session, user, selection)).confirmation != first
```

Plus, by name: `test_a_global_only_prompt_selection_is_accepted`, `test_a_novel_scope_resets_only_that_scope`, `test_the_undo_record_never_names_a_credential`, `test_another_users_record_cannot_be_restored`, `test_restore_reports_a_conflict_and_keeps_the_newer_assignment`.

`confirm` calls `preview_reset` and returns its `confirmation`; `scope_that_refuses` names a scope whose deletion the prompts service refuses; `insert_before_the_deletion` wraps `AssignmentRepository.delete_confirmed` for the test and commits the new row on a second session right before the original runs; `hold_scope_row` opens a real deletion transaction, takes the row lock of the novel or of the series as Gesamtbericht 05 orders it, and signals the lock, and its `finish` runs the real single-transaction deletion on that same session and lets the owner commit once; `apply_on` and `restore_on` run on their own sessions and signal their backend PID; `assert_waiting_on_scope_row` checks `pg_blocking_pids` from a separate session before releasing the holder (bounded wait, no timing-only assertion); `reset_with_record` applies a reset of the given rows on its own session and returns the record it created; `revision_count` counts the revisions of one override; `move_provider` changes a provider's `base_url`; `pause_before_the_restore_write` wraps `AssignmentRepository.set_if_unchanged` for the test, signals and waits before the original runs; `restore_on_session` restores on a given session; `provider_origin` normalizes the stored provider URL with the same `endpoint_origin` helper as confirmation and the transport.

Add `test_restore_preview_history_is_only_the_saved_assignment` to `app/api/test_reset.py`: change the current profile name, endpoint and prices after reset; assert `then` still equals the saved projection, lacks unsaved facts, and `now` supplies the current destination and timestamps. Include a deleted profile (`now is None`) and absent endpoints (nullable origin, no URL normalization). Keep the existing B→C stale confirmation test.

- [ ] **Step 2: Run to verify they fail.** Run: `just test-file app/api/test_reset.py` (new file). Expected: FAIL at import.
- [ ] **Step 3: Implement** the coordinator, the schemas and the routes; the router delegates immediately. Add the 409 and 422 shapes to `test_error_declarations.py` as it declares the existing ones.
- [ ] **Step 4: Run to verify they pass.** Run: `just test-file app/api/test_reset.py && just test-file app/capabilities/settings/tests/test_error_declarations.py && just test-file app/api/test_main.py && just test-file app/capabilities/writing/tests/test_undo_data_on_deletion.py`. Expected: PASS.
- [ ] **Step 5: Commit after the review is green**

```bash
git add app/api/reset.py app/api/reset_routes.py app/api/reset_schemas.py app/api/test_reset.py app/api/main.py app/capabilities/settings/tests/test_error_declarations.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(settings): reset model assignments and prompt overrides separately, with an atomic undo record"
```

The commit carries `User-visible: AI settings can be reset per area with a preview; the last state stays undoable across restarts; keys and connections stay untouched`.

### Task 15: The reset dialog

**Precondition (Lane A, L5):** the Stitch reference of the `settings-ai-rules-2` family shows the reset dialog in its states, light and dark: selection (two separate boxes, the prompt scope choice with global, a novel or a series), preview (two separated lists; per row the previous and the inherited text, the destination and the price before and after; the line naming what stays untouched; the undo record that will be replaced, with its time), confirmation when consequential, the result, the undo entry with the record's time and the former model it names, the restore preview with the saved model/destination where present and current model/destination where available (no inferred history) and a confirmation per changed destination, and the restore outcomes conflict, moved destination, missing profile, missing scope, refused limit; committed and approved by the Owner before dispatch.

**Files:**
- Create: `app/capabilities/settings/web/ai-rules/ResetDialog.tsx`, `app/capabilities/settings/web/resetQuery.ts`, `ResetDialog.test.tsx`, `resetQuery.test.ts`; `app/capabilities/settings/e2e/test_reset_e2e.py`
- Modify: `app/capabilities/settings/web/ai-rules/tasksSection.tsx` (the entry); the three i18n catalogs

**Interfaces:**
- Produces: `useResetPreview()`, `useApplyReset()`, `useUndoRecord()`, `useRestorePreview()`, `useRestoreReset()` on the five routes of Task 14.

- [ ] **Step 1: Write the failing E2E leg**

```python
def test_reset_previews_applies_and_restores_without_touching_the_key(installed, page):
    provider_id = create_provider()
    model_id = create_default_model(provider_id)
    hint_before = read_providers()[0]["api_key_hint"]
    api_client().put("/api/settings/assignments/writing.rewrite", json={"profile_id": model_id}).raise_for_status()
    goto_ai_rules(page)
    page.get_by_role("button", name="Zurücksetzen…").click()
    page.get_by_label("Modellzuweisungen").check()          # prompts stay unchecked; there is no box for the undo record
    page.get_by_role("button", name="Vorschau").click()
    expect(page.get_by_test_id("reset-preview-prompts")).to_contain_text("Keine Änderung")
    page.get_by_role("button", name="Zurücksetzen").click()
    assert read_assignments() == []
    page.get_by_role("button", name="Letztes Zurücksetzen rückgängig machen").click()
    page.get_by_role("button", name="Rückgängig machen").click()
    rows = {row["task_key"]: row for row in await_assignments("writing.rewrite")}
    assert rows["writing.rewrite"]["profile_id"] == model_id
    assert read_providers()[0]["api_key_hint"] == hint_before
    api_client().put("/api/settings/assignments/writing.rewrite", json={"profile_id": model_id}).raise_for_status()
    page.get_by_role("button", name="Zurücksetzen…").click()
    expect(page.get_by_test_id("reset-replaces-undo-record")).to_be_visible()
```

The labels are the catalog's `de` sentences; the leg uses the helpers of `e2e/helpers.py`.

- [ ] **Step 2: Run to verify it fails.** Run: `just test-e2e-local app/capabilities/settings/e2e/test_reset_e2e.py::test_reset_previews_applies_and_restores_without_touching_the_key`. Expected: FAIL, the button is not found.
- [ ] **Step 3: Implement** the dialog and the entry as the reference shows them. `ResetDialog.test.tsx` pins: the two boxes are independent; there is no box for the undo record; a prompts-only preview lists no assignment; a consequential preview asks for confirmation; the replace hint names the time of the existing record; the restore preview asks per changed destination; each outcome has its own sentence.
- [ ] **Step 4: Run to verify they pass.** Run: `pnpm --dir web exec vitest run ../app/capabilities/settings/web/ai-rules ../app/capabilities/settings/web/resetQuery.test.ts`. Run: `just test-e2e-local app/capabilities/settings/e2e/test_reset_e2e.py::test_reset_previews_applies_and_restores_without_touching_the_key app/capabilities/settings/e2e/test_ai_rules_e2e.py::test_the_task_row_names_its_origin_cost_and_destination`. Expected: PASS, green.
- [ ] **Step 5: Commit after the review is green**

```bash
git add app/capabilities/settings/web/ai-rules app/capabilities/settings/web/resetQuery.ts app/capabilities/settings/web/resetQuery.test.ts app/capabilities/settings/web/i18n app/capabilities/settings/e2e/test_reset_e2e.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(settings): reset AI settings per area from the AI rules page"
```

The commit carries `User-visible: the AI rules page resets model assignments or own prompt overrides with a preview, says when the undo record is replaced, and undoes the last reset in one step`.

## Acceptance cross-check

Each acceptance of the re-review, and where this text answers it.

| Acceptance | Where |
|---|---|
| B1: both comparison pairs pass under the unchanged procedure; common prerequisites before the baseline or an isolated comparison commit with identity proof; dependency files by the actual rules | "Prerequisites and commit sequence" G1 to G7, T14, T16, A13; PR 2 keeps `settings/e2e` in `H2` (Task 8 Step 6) |
| B2: PR 1 keeps the old Anthropic path with its audit; before PR 2 the evaluation adapter uses stored Anthropic profiles for the knowledge tasks and rewrite | Task 1 gives the old adapter the parameter; Task 4 raises on `anthropic`; Task 8 prerequisites and Step 5 |
| B3: on a regression, identical recorded answers go through both complete processing paths first | "Isolation (L2)", steps 1 and 2 |
| B4: abort before dispatch counts nothing; after dispatch exactly one booking; abort at three points on both providers; a missing end marker is no success; four attempts with a rollback in real execution | Task 5 contract table and tests; Task 6 `test_an_abort_ends_the_transport_and_books_once`; Task 8 `test_anthropic_stream_endings_match_the_openai_matrix` |
| B5: the job bound in a common prerequisite; the reserved limit from the resolution to the wire | Task 1; Task 6 `test_the_reserved_output_limit_reaches_the_wire` |
| B6: key-target contract before adoption; changed address, foreign credentials, embedded secrets through log, audit and SSE; the network proof names the target | G1 (16 and 17 merged); Task 6 `test_a_key_never_reaches_a_changed_provider_address`, `test_environment_variables_never_choose_a_target_or_a_credential`, `test_no_error_output_carries_a_key_or_a_request_text`, `test_nothing_but_the_configured_target_is_contacted`; Task 8 sanitization case |
| B7: E2E proof inside the admissible structure | Task 7 Step 4: both files in `H` |
| B9: D-REG with a consistency test; warnings only on an explicit statement, at the selection; the interview named | "Governance records"; Task 9 tri-state flag; Task 10 rules and tests; Task 11 |
| B10: stored assignment and effective origin apart; hidden assignments with a correct effect | Task 10 `stored`, `reset_effect` from the stored row, tests |
| B11: selection-dependent simulation, inherited text after all selected scopes, checkable texts, actual prices, the confirmed deletion set, insertion race | Task 14 rules 1, 3, 4, 5 and tests |
| B12: the confirmation binds texts, identities and prices; locks; 409 without partial change | Task 14 rules 3 and 4 |
| B13: restore bound to the shown record and to concrete destinations; permissions re-checked; rollback after record replacement and first change, in a new session; the mixed restore case | Task 14 rules 6 and 7; `test_a_failing_apply_rolls_back_everything_including_the_old_record`, `test_restore_rolls_back_whole_when_one_item_fails` |
| B14: prompts with conflict handling and revision assignment to user, key and scope | Task 13 `restore_items` and its tests |
| B15: no opt-out; a reset without effect displaces nothing; unrestorable revisions handled before deletion; deletion before, after and concurrent with reset and restore; series deletion | Task 13 `ensure_revisions`; Task 14 rules 4 and 6; Task 12 lock order; the deletion tests of Task 14 |
| Fourth review 1: A13 before PR V, both dependency deltas apart | Gate G0; Task 1 Steps 0 and 3; Task 8 Step 0 (PR V2); row A13 |
| Fourth review 2: the whole diff `K` to `H` names test and E2E files only, likewise `K2` to `H2` | Gate G3; T14 |
| Fourth review 3: the old Anthropic accounting stays until PR 2 | Task 1 `reports_wire_events`; Task 5 Interfaces and `test_an_old_anthropic_call_is_accounted_as_before` |
| Fourth review 4: a missing end marker is neither a domain success nor a done frame | Global Constraints; Task 4 `IncompleteStreamError`; Task 5 contract table and `test_an_eof_without_the_end_marker_is_neither_success_nor_a_done_frame`; Task 8 the same case; G1 places PR 0 after 15 and 27 |
| Fourth review 5: missing revisions are created before the record, in the same transaction | Task 13 `ensure_revisions`; Task 14 rule 4; the rollback assertions of `test_a_failing_apply_rolls_back_everything_including_the_old_record` and `test_ensure_revisions_rolls_back_with_the_caller` |
| Fourth review 6: the reset confirmation binds the displayed undo record | Task 14 rules 3 and 4; `test_a_reset_refuses_when_the_displayed_undo_record_was_replaced` |
| Fourth review 7: the restore confirmation is bound to the shown destination, model and version; the former model is stored | Task 13 `DestinationConfirmation`; Task 12 item fields; Task 14 rule 7; `test_restore_confirmation_expires_when_the_destination_changes_after_the_preview`, `test_the_undo_record_keeps_the_former_model_for_display` |
| Fourth review 8: executable concurrent deletion tests, both orders, novel and series, reset and restore | Task 14: `test_deletion_concurrent_with_the_reset_is_serialized`, `test_deletion_concurrent_with_the_restore_is_serialized`, `test_deletion_after_the_reset_leaves_no_restorable_content`, `test_deletion_after_the_restore_leaves_no_restorable_content` |
| Fourth review 9: the candidate's suitability comes through the same read model | Task 10 `task_suitability` and the candidate route; Task 11 `useCandidateSuitability` |
| Fourth review 10: D-REG stays limited to the three paths of today | Task 10 Step 4 |
| Fifth review 1: the provider test follows the migration state; accounting of both providers in the intermediate and the final state | Task 1 test and Interfaces; Task 6 `test_the_migrated_path_reports_wire_events_and_the_old_one_does_not`, `test_a_call_on_the_migrated_openai_path_is_accounted_for_every_ending`; Task 8 `test_the_migrated_paths_report_wire_events_in_the_final_state`, which replaces the intermediate-state test of Task 6, and `test_a_call_is_accounted_the_same_on_both_migrated_paths` |
| Fifth review 2: version information delivered; confirmed provider and profile rows locked to the write; checked again before it; B never activates C | `EffectiveRead` and `DestinationConfirmation` with both timestamps; Task 12 lock order; Task 13 `restore_assignment`; Task 14 rule 7 and `test_a_provider_moving_during_the_restore_waits_and_never_activates_its_new_destination` |
| Fifth review 3: D-REG test names the three paths one by one, no closed list, no new duty | Task 10 `test_structured_answer.py`; "Governance records", D-REG |

## Hand-over against the evaluation plan

- **Database state.** Every comparison runs on one PostgreSQL, pgvector and schema revision (`2026-12-23-ai-evaluation-suite.md:620-621`; `2026-12-23-postgresql-19.md:45`, `:78`). That the PostgreSQL 19 switch happens first is the Lead's recommendation. After any database change both sides are measured again.
- **Approvals.** Part C names the model, the loopback endpoint, the repetitions and the split. Each campaign needs the Owner's separate approval before it runs; the approval of this plan is none. The approval is quoted in the PR.
- **Claims.** For continuation and free chat this plan claims technical parity only. No quality claim follows from it.

## Pull requests, Lane A routing and proof

| PR | Tasks | Title |
|---|---|---|
| V | 1 | Every retry bound comes from one policy, before anything is replaced |
| 0 | 2–3 | The wire behavior of both model adapters is recorded before anything replaces them |
| 1 | 4–7 | OpenAI-shaped model calls run through Pydantic AI, and streams name their event version |
| V2, only when A13 sends the `anthropic` extra here | 8, Step 0 | The Anthropic extra is in the lock before the Anthropic comparison |
| 2 | 8 | Anthropic model calls run through Pydantic AI |
| S1 | 9–11 | Each AI task shows what serves it, where its calls go, what it costs and which models are known not to fit |
| S2 | 12–15 | AI settings can be reset per area, with a preview and an undo record that survives restarts |

- **PR 0 is test-only** and runs under the test-only exception of AGENTS.md. **PR V, PR V2, PR 1, PR 2, S1 and S2 are Lane A** (a new dependency, a changed response schema, new routes and a table, new reachable dialogs). Per L5 a design record for this wave exists and is approved before the first implementing dispatch: it covers T1 to T16, D-REG, O5 and the reset contract. v3 §C and §G alone do not cover these decisions; this plan's Decisions section is the input. Each task and each whole branch get an independent review.
- **Proof per task:** `just test-file <path>`, output read. **Per PR:** `heavy-slot run "check" -- just check`, then `just check-generated`, `just test-docs` and `git diff --check`. Exit 75 is reported.
- **E2E legs owed:** PR 1 the continuation, provider-models and knowledge-flow legs (Task 6 Step 5); PR 2 `test_anthropic_product_path_e2e.py`; S1 `test_ai_rules_e2e.py`; S2 `test_reset_e2e.py` and `test_ai_rules_e2e.py`.
- **Suites that run green:** settings, knowledge, prompts, writing and chat.
- **S1 and S2 share no file with PR V, 0, 1 and 2** and run in parallel to them. S2 is stacked on S1.
- The approval of this plan authorizes neither a product migration nor a real measurement.

## Dependencies on other plans and the Gesamtbericht

The Gesamtbericht findings are contracts and, where named, prerequisites: without them a path is not replaced. Each row is re-checked against the merged state before the named task edits.

| Contract | What this plan takes | Where it attaches |
|---|---|---|
| 05, book deletion | The same book state on every write path and one lock order (Task 12); deletion of AI data irrespective of the model library (v3 `:384-386`) | `novels.py:370`, `:465-480`; Tasks 12 and 14 |
| 05 and 07, usage accounting and limits | Delivered: `book_attempt`, `llm_usage_daily`, `LlmAttemptKey` (`llm_attempt_keys.attempt_id`); `DEFAULT_MAX_TOKENS = 4096` and nullable usage. One UUID per attempt, deduplication within retention, four attempts stay four, unknown stays unknown | Task 5; PR 1 opens only with 07, 14 and 15 in `O` (`:603`) |
| 14, long chapters | The budget of a finished prompt | Knowledge capability; no edit of this plan |
| 15 and 27 | Bounded total time, a completion reason apart, abort ends transport and worker, byte-level SSE decoding | Tasks 6, 7 and 8 carry their tests; preserve 15's default total budget where a profile sets no `request_timeout` |
| 16 and 17, key bound to the origin, rollback | A stored key belongs to the normalized target origin | Prerequisite of G1; Task 6 `test_a_key_never_reaches_a_changed_provider_address`; this plan does not accept the earlier exposure for any path it replaces |
| 18, error output | Preserve safe external error frames (`failure_frame` currently emits code and allowed facts only); the correlation ID remains a diagnostic requirement, not a field delivered by the current stream | Tasks 6/8 sanitize errors; when carrying correlation in diagnostics, use an opaque local request reference, never provider text or the book-linked attempt ID. Keep v1 frame bytes unchanged; preserve event version 1 here, while D Task 5 owns the subsequent v2 envelope. Correlation is a pending diagnostic requirement, not evidence that v1 already exposes an ID |
| 22 and 30 | `app/api/main.py`; preserve 22's `GET /api/ready` (200/503, no details, outside OpenAPI); `fakes_allowed` moved | Tasks 9 and 14 compare before editing |
| Evaluation plan | The suite, the stand-ins, Parts A to C, the path grouping; its adapter's use of stored Anthropic profiles | "Prerequisites and commit sequence"; the prerequisite of Task 8 |
| PostgreSQL 19 plan | The rule of one database state (A8, `:78`) | "Hand-over" |
| Catalog plan | Its availability route consumes `resolve_provider` | Task 9 keeps the call valid |
| Sections D to F | No order, approval, dialogue state or specialist is built here | A specialist preference slots into `resolve_provider` between the exact assignment and the segment (v3 §G:301-303); the §D envelope raises `EVENTS_VERSION` to `2` |

## Self-review against the spec

| Spec point | Where this plan answers it |
|---|---|
| §C:124-125 direct requests for fixed calls, typed outputs for structured work | Task 4: `stream_completion` on `pydantic_ai.direct`; the schema reaches the wire through the library's output parameters (A5). Agents come with §F. |
| §C:126-128 no mirror of the library; retire superseded adapters; keep endpoint, credential, failure, accounting and stream integration | T1, T3, T4: the seam is Narrare's contract; Tasks 6 and 8 retire the hand-written adapters; resolution, secrets, audit and `streaming.py` stay. |
| §C:130-132 ADR-102 rows, model profiles, origin binding, key storage, keyless endpoints, vendor differences | `model_for` builds from the stored rows; Tasks 6 and 8 test keyless on the wire; 16 and 17 are a prerequisite. |
| §C:132-135 prompt contracts, revisions and fingerprint; nothing widens permissions | The registry is edited only under D-REG (Task 10). The guard refuses other origins. |
| §C:137-140 reserve output, timeouts and limits per attempt; one retry policy; no unaccounted retry; no silent replay or switch | Task 1 lands the policy before the replacement; Task 6 proves the reserved limit and the time budget; 07 holds the record. |
| §C:140-141 validate repaired outputs and record repairs | `ask_structured` keeps `parse`, `json_repair` and the audit per attempt (T7). |
| §C:142-143 versioned product events | T8 and Task 7. Progress and decision events wait for §D (L1). |
| §C:145-153 evidence boundary | Task 2 records both adapters; Task 3 measures A1 to A13; Tasks 6 and 8 pin the matrix. |
| §G:299 effective value, origin, scopes, reset effect, consequences | Tasks 9 and 10. |
| §G:300-301 preserve explicit choices; prompts by novel, series, global, bundled default | `PromptTemplateRepository.effective` is untouched; `list_overrides` names the inherited text. |
| §G:301-306 AI-disabled first, assignment, specialist preference, segment, default, environment; fakes under the switch; no silent external fallback | The cascade order is untouched; the guard refuses destinations; A10 for environment variables. |
| §G:304-306 recommend suitable models; distinguish unknown from proven lack | T15, Tasks 10 and 11: only a stated absence restricts, and it never blocks (O3). |
| §G:308-311 reset, preview, confirmation, snapshot without secrets, restore that revalidates | Tasks 12 to 15 (O1, O2, O4, O5). |
| §G:312-314 overrides with clear warnings; tenancy, authorization, truthful reporting; no mandatory telemetry | The note beside the control; scoped repositories and one record per user; banner off under the network guard; an unknown price is named. |
| §G:316-319 MCP and A2A | Nothing is built. |
| Compatibility, `:384-395` | "Dependencies on other plans and the Gesamtbericht". |
| `:397-400` preserve prior IDs, overrides and history; remove superseded paths | No id changes; prompt overrides keep their revisions; the hand-written wire code leaves `main` with the merge after Part C. |
| Required evidence, execution `:406-408` | Tasks 2, 3, 6 and 8, and the sequence. Quality and cost by task are the evaluation plan's records. |
| Required evidence, settings and evaluation `:417-420` | Reset and restore without secrets or new grants: Tasks 12 to 14. |
| Adoption plan item 4 (`2026-12-22-narrare-v3-adoption.md:76-79`) | One path family per PR; credentials, cancellation, usage and output validation compared before the predecessor goes; resets tested without secrets or grants. |

## What this delivery does not claim

- No quality claim for continuation and free chat, and none for a task without covered cases.
- No "measured" suitability and no ranking; a model without a catalog statement stays unknown.
- No durable per-attempt record of its own, no key binding, no default total time budget, no change to the retry bounds.
- That the library's wire equals the old one on every server. Tasks 2 and 3 prove it on the stand-ins.
- UI layouts: owed by the Stitch references of Tasks 11 and 15 and approved by the Owner.

## Remaining points

- **For the Owner:** the two Stitch references; each real measurement campaign.
- **For the Lead:** the design record (L5); the evaluation adapter's use of stored Anthropic profiles before Task 8; whether the schema-bound path becomes a task of its own if A5 fails; the outcome of A13 for both dependency deltas and of A14 for the catalog's negative statement; D-REG presented as `NEEDS-APPROVAL` if Task 10 Step 1 finds that it needs a new governance duty.
- **Known to the repository and not introduced here:** `app/kernel/configuration.py:231` reads `except InvalidURL, ValueError:`, noted by the research and not evaluated.