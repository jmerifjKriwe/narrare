# Stream completion, abort and total time budget — design

**Finding:** 15 medium, Section D of the 2026-12-18 overall report plan.
**Goal:** A provider stream is complete only when its wire end marker arrived. EOF without the marker, an exhausted total per-attempt time budget, and an explicit abort each end the attempt with a coded failure (never a silent done), close the transport, keep any received text accessible for review, and book the attempt once. Local slow providers remain compatible.
**Lane:** A. The change crossed the Lane B limits mid-flight (22 hand-edited files, 1265 changed lines across kernel, chat, writing UI and two E2E suites) and adds a visible partial-answer element on the existing chat docking failure face; it is re-routed on a fresh branch `feat/15-streams-complete` with this design and plan.

## Constraints

- Frames stay byte-compatible to finding 27: `event: done\ndata: {}\n\n`, `data: {"delta": ...}`, `event: error\ndata: {"code": ..., ...}`. No new transport or retry; the OpenAI adapter keeps the same SDK client/transport (using the SDK streaming-response/SSE path to observe the wire marker), Anthropic keeps its existing httpx client.
- No new table, migration, column, `ErrorCode`, task/prompt key or registry change. The closed error vocabulary stays; incomplete and time-budget failures map to the existing `provider-error` code. `llm_attempt_keys` stays separate from the future v3 WorkAttempt; the existing `attempt_id: UUID` remains the attempt identifier.
- Every failed stream attempt sets the profile's `last_error_code` (finding 07 contract) and is booked exactly once.
- `prompts.py` and the prompt registry are untouched.

## Completion reasons and typed failures

In `app/kernel/llm/contract.py` (internal, never persisted):

- `CompletionReason` (string values):
  - `marker` — the provider's wire completion marker arrived (OpenAI `[DONE]`, Anthropic `message_stop`).
  - `eof` — the stream ended at EOF without the marker; carried by `IncompleteStreamError.reason`.
  - `aborted` — consumer close/cancel before a terminal event; reported internally by the audit finalizer.
  - `time-budget` — the per-attempt wall-clock budget expired; carried by `StreamTimeBudgetError.reason`.
- `IncompleteStreamError` (safe detail: `the provider stream ended before its completion marker`), `ProviderTimeoutError` (safe detail: `the provider call timed out`, for a transport connect/read timeout before the total budget) and `StreamTimeBudgetError` (safe detail: `the provider call timed out (time budget exceeded)`) map through `error_code()` to existing `ErrorCode.PROVIDER_ERROR`. The display boundary maps both timeout sentences to `errors.providerTimeout` and the incomplete sentence to `errors.providerStreamError`.
- Attempt identifier stays `attempt_id: UUID`, generated before every real provider attempt in `audited_stream` / structured `_run_attempt` and stored in `llm_attempt_keys.attempt_id`. These are the final names reported to the architecture session for v3 adoption.

## Marker detection and stream reading

- **OpenAI:** `with_streaming_response.create(...)` with a subclass of the SDK's public `AsyncStream` observes the decoded `[DONE]` SSE event; the same client, headers, body, timeout and retry settings remain. Marker seen -> received Usage then `DONE`. EOF without marker -> yield already received deltas/usage, then raise `IncompleteStreamError` (no `DONE`).
- **Anthropic:** existing SSE loop observes `message_stop`; marker seen -> pending usage then `DONE`. EOF without it -> yield received deltas/usage, then raise `IncompleteStreamError` (no `DONE`). In-stream `error` events keep their existing typed failure.
- **`streaming.answer_events`** emits `DONE_FRAME` only when the provider `Done` event was observed; an iterator that ends without it becomes the incomplete coded error frame. Existing exact-frame bytes and generic error mapping are unchanged.
- **`audited_stream`** requires `Done` for `OK`; incomplete, time-budget, cancellation and consumer walk-away book as error with code `provider-error` (so `last_error_code` is set), one booking per attempt id. Behavior of direct `book_attempt` with a code-less error stays unchanged.
- Recorded compatibility: local OpenAI-shaped servers/proxies omitting `[DONE]` and Anthropic proxies omitting `message_stop` now answer an incomplete coded error instead of `DONE`.

## Per-attempt total time budget

- One shared default constant `DEFAULT_REQUEST_TIMEOUT = 300.0` seconds in `contract.py`; when the resolved profile has `request_timeout=None` the total per-attempt budget is this default (the previous per-read bound was also 300 s in both adapters — nothing is shortened arbitrarily). A configured profile `request_timeout` bounds both the transport wait and the total attempt wall clock.
- `attempt_budget(deadline)` wraps every network wait of one attempt — connect, response headers and every next chunk — so continuous progress cannot extend the attempt beyond the budget. On expiry `StreamTimeBudgetError` is raised and the response/client transport is closed under a shielded cancel scope; `attempt_budget` is unit-tested against mocked clock/deadline (past deadline, expiry during await, external cancellation passthrough) and adapters have controlled-clock near-boundary tests plus real-clock endless-stream tests.
- Slow-local reference measurements (local test vendor, no external AI): OpenAI paced stream 1.481 s, Anthropic paced stream 0.840 s under the 300 s default; endless stream with `request_timeout=0.4` stopped at 0.402 s / 0.401 s with the transport closed. Slow local output has ample headroom, and the budget cuts endless streams promptly.

## Abort and worker

A consumer close/cancel closes the inner provider stream and its transport under a shielded cancel scope; `answer_events` closes the audited generator in its finally. No `worker.py` change is needed: the worker already cancels and awaits its heartbeat on handler exit, and cancellation propagates through the handler's provider stream; existing cancel-grace, heartbeat and structured-attempt tests stay green. Each aborted attempt is booked once as a coded error.

## Unconfirmed partial text

- **Server (free chat):** deltas already received are yielded before the coded error frame; the error path never calls `_store_answer`, so an incomplete or timed-out answer is never stored as a completed turn.
- **Writing chat dock:** the existing failure face keeps the received partial answer visible for review in an `AssistantBubble` (`data-testid="chat-partial"`) marked not saved/incomplete (`data-testid="chat-partial-mark"`, new catalog key `writing.chat.partialMark` in de/en/fr: "Nicht gespeichert · unvollständig" / "Not saved · incomplete" / "Non enregistré · incomplet") above the failure alert, with the question restored and retry available. Completed answers and user-stopped partials keep today's behavior.
- No new route, endpoint, screen or dialog.

## Acceptance

- Regular end marker -> normal answer, one `Done`/`done` frame, unchanged bytes.
- EOF without marker -> deltas/usage stay accessible, coded `provider-error` frame, no `done`, no stored turn, one booked attempt with `provider-error`, profile `last_error_code` set.
- Total budget -> controlled tests just before the boundary succeed; at/after the boundary stop with the typed budget error, closed transport, one booking, bounded elapsed.
- Explicit abort before/after text and on close -> transport closed, no `done`, worker/handler finishes promptly, one booking.
- E2E with test providers only: `app/capabilities/chat/e2e/test_chat_e2e.py` (normal, markerless partial, endless budget) and `app/capabilities/writing/e2e/test_chat_dock_e2e.py` (normal door, user stop, AI-disabled face, markerless partial, endless budget).

## Non-goals

No new transport, retry, table, migration, `ErrorCode`, task/prompt key or registry change; no background job cancellation endpoint; no real external AI provider calls.
