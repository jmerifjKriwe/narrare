# Stream completion, abort and total time budget — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Detect the provider's real end marker, bound the total wall clock of one attempt, close transports on abort/timeout, keep partial output for review without storing it as complete, and book every attempt once with the existing error vocabulary.

**Architecture:** `CompletionReason`, typed incomplete/budget errors and the shared default live in `app/kernel/llm/contract.py`; adapters observe the wire marker and wrap the whole attempt in the total budget; `streaming.py`/audit enforce Done-or-coded-error and one booking; the writing chat dock renders received partial text on the existing failure face.

**Tech Stack:** Python 3.14 · httpx/OpenAI SDK streaming · asyncio timeouts/cancel scopes · FastAPI SSE · React/Vite/TanStack Query · Playwright E2E.

**Design:** `docs/superpowers/specs/2026-12-25-stream-completion-budget-design.md`
**Finding:** 15 medium, Section D of the 2026-12-18 overall report plan.
**Lane:** A (re-routed from Lane B on a fresh branch because of size and the new visible partial-answer element).

## Global Constraints

- Frames remain byte-compatible to finding 27; no new transport or retry; no new table/migration/column/`ErrorCode`/task or prompt key; prompts and registry untouched.
- `error_code` vocabulary stays; incomplete/budget failures map to existing `provider-error`; every failed attempt sets `last_error_code` and is booked once under the existing `attempt_id`; `llm_attempt_keys` stays separate from the future v3 WorkAttempt.
- English code and tests; writing i18n catalogs de/en/fr sorted and key-complete; no external AI calls (test/fake providers only). Heavy gates only via `heavy-slot`; focused tests with `just test-file`, web with `just test-frontend-changed`, E2E with `just test-e2e-local`/`just test-e2e-file`. TDD red-first; commit only after fresh review.

## Review Focus

1. Local server that closes without `[DONE]`/`message_stop`: deltas remain accessible, no `done`, coded error, no completed turn, one audit booking, `last_error_code` set.
2. Endless stream with steady progress: stops at the total budget (configured or default), closes transport promptly, does not hang worker/heartbeat.
3. Explicit abort/cancel before text, after text and on close: transport closes, generator/task finishes, one booking, no `done`.
4. Exactly at the budget boundary behaves predictably; just before the boundary completes; slow local streams stay well inside the default.
5. Completed normal chat/chat dock and user stop remain byte/DOM-identical to today; unconfirmed partial text is visible for review but never stored as a completed turn.

---

### Task 1: Kernel stream contract, marker detection, total budget, abort and chat proofs

**Files:**
- Modify: `app/kernel/llm/{contract.py,streaming.py,openai_chat.py,anthropic_messages.py,audit.py}`
- Modify: `app/kernel/testing/vendor.py` (test-only local vendor helpers)
- Test: `app/kernel/tests/test_llm_{streaming,openai_chat,anthropic,audit}.py`, `app/kernel/tests/test_structured.py`, `app/kernel/tests/test_jobs.py`, `app/capabilities/chat/tests/test_free_chat.py`, `app/capabilities/chat/e2e/test_chat_e2e.py`
- Docs: `docs/superpowers/specs/2026-12-25-stream-completion-budget-design.md`, `docs/superpowers/plans/2026-12-25-stream-completion-budget.md`

**Interfaces:**
- `CompletionReason` values `marker`, `eof`, `aborted`, `time-budget`.
- `IncompleteStreamError(SafeRuntimeError)` with `.reason` and safe text `the provider stream ended before its completion marker`; `StreamTimeBudgetError(SafeRuntimeError)` with `.reason` and safe text `the provider call timed out (time budget exceeded)`; `ProviderTimeoutError(SafeRuntimeError)` with safe text `the provider call timed out`; all map via `error_code()` to `ErrorCode.PROVIDER_ERROR`.
- `DEFAULT_REQUEST_TIMEOUT = 300.0` shared in `contract.py`.
- Existing `attempt_id` remains the attempt identifier.
- `audited_stream` books `provider-error` once for incomplete/budget/abort/walk-away; `answer_events` emits `DONE_FRAME` only after provider `Done`.

- [ ] **Step 1:** Update/extend `test_llm_openai_chat.py` and `test_llm_anthropic.py`: marker present yields Usage/DONE; EOF without `[DONE]`/`message_stop` yields deltas/usage then raises `IncompleteStreamError` (no DONE); endless paced local stream stops at configured budget with typed budget error and observed transport close; paced stream just inside budget and at/around boundary; existing headers/body/keyless/timeout pins stay. Extend vendor with endless streaming and client-closed observation. Red first.
- [ ] **Step 2:** Implement marker observation in both adapters (OpenAI via SDK streaming-response/decoded SSE using the same client/transport; Anthropic `message_stop` flag), total per-attempt budget around connect/headers/next chunks using `resolved.request_timeout or DEFAULT_REQUEST_TIMEOUT`, shielded transport close on timeout/cancel, typed errors with completion reasons.
- [ ] **Step 3:** Update `test_llm_streaming.py`, `test_llm_audit.py`, `test_structured.py`, `test_free_chat.py`: no DONE on iterator exhaustion; exact frame bytes preserved; incomplete/budget/abort book once with `provider-error`, partial usage kept, profile `last_error_code` set; free chat markerless stream keeps partial and stores no turn. Implement `CompletionReason`, typed errors, `answer_events` Done requirement, `audited_stream` Done requirement/booking, error mapping.
- [ ] **Step 4:** Confirm worker/heartbeat cancellation tests (`test_jobs.py`) and structured partial usage stay green; adjust only if a real gap appears (no unnecessary worker change).
- [ ] **Step 5:** Extend `app/capabilities/chat/e2e/test_chat_e2e.py` with markerless-local and endless-standin tests (test providers only) asserting exact coded frame, no `done`, partial deltas, one audit row/error, `last_error_code`, closed transport for budget; run `just test-e2e-file` and `just test-e2e-local` nodes.
- [ ] **Step 6:** Run focused Python suites, `just test-frontend-changed` if touched, `heavy-slot run "Etappe 4" -- just check`; record slow-local default measurements; write report. Fresh task reviewer; fix findings; commit Task 1 (code, tests, E2E and design/plan docs) with conventional message, `User-visible:` line and `Assisted-by` trailer.

### Task 2: Partial answer visible for review in the writing chat dock

**Files:**
- Modify: `app/capabilities/writing/web/chat/{chatState.ts,useFreeChat.ts,ChatDock.tsx}`
- Modify: `app/capabilities/writing/web/i18n/{de,en,fr}.json`
- Test: `app/capabilities/writing/web/chat/{useFreeChat.test.ts,ChatDock.test.tsx}`, `app/capabilities/writing/e2e/test_chat_dock_e2e.py`

**Interfaces:**
- Failure state preserves received text; ChatDock renders it in an `AssistantBubble` with `data-testid="chat-partial"` and a not-saved/incomplete mark `data-testid="chat-partial-mark"` using new key `writing.chat.partialMark` (de/en/fr).
- Server free chat never stores on the error path (Task 1).

- [ ] **Step 1:** Extend `useFreeChat.test.ts`/`ChatDock.test.tsx`: markerless/error after deltas keeps the partial text visible with the mark and failure alert; question restored/retry; no partial on pre-stream failures; normal completed and user-stopped states unchanged. Red first.
- [ ] **Step 2:** Implement partial retention in failure state and the ChatDock partial bubble; add sorted/key-complete `writing.chat.partialMark` in de/en/fr.
- [ ] **Step 3:** Extend `app/capabilities/writing/e2e/test_chat_dock_e2e.py` with markerless-partial and endless-budget nodes (test providers only): partial visible with mark, failure alert, restored question, no assistant turn stored, audit once, profile mark; keep normal door, user stop and AI-disabled face green. Run `just test-e2e-file` and `just test-e2e-local` nodes.
- [ ] **Step 4:** Run `just test-frontend-changed`, focused checks, `heavy-slot run "Etappe 4" -- just check`/`just build`; fresh task reviewer; fix; commit Task 2 with conventional message, `User-visible:` line and `Assisted-by` trailer.

### Final review and PR

- [ ] Fresh whole-branch reviewer over `git diff narrare/main...HEAD` and Review Focus; fix findings in one wave + scoped re-review.
- [ ] Merge current `narrare/main`, run `just generate`/consistency, `heavy-slot run "Etappe 4" -- just check`, bounded E2E nodes for both files; push `feat/15-streams-complete`, open PR (plain title, body with finding 15, design/plan, proof table, final completion-reason names and attempt id), report head SHA after CI green/0 threads/0 red/rollup success.
