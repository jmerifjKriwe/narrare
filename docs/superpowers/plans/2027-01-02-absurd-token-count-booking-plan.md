# Absurd Token Count Booking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A provider-reported absurd token count is booked as unknown instead of raising before the booking, so the attempt key and bucket deltas always land and the knowledge job never dispatches the model a second time.

**Architecture:** Each layer makes its own representation total around the one shared bound `MAX_TOKEN_COUNT = 2**63 - 1` defined in `contract.py` beside `Usage`, with the pure helper `sane_token_count(value) -> int | None` (sane or `None` input → value/`None`; absurd → `None`). Adapters sanitize at ingress and log absurd values with provider context; `compute_cost` returns `None` instead of overflowing; `book_attempt`, `add_daily_bucket`, and the knowledge `book_audited_call` sanitize again so no derived value can roll back the ledger.

**Tech Stack:** Python 3.14, pytest via `just test-file <path>[::node]`, SQLAlchemy async repositories, stdlib `logging` (`getLogger("narrare")`).

**Spec:** `docs/superpowers/specs/2027-01-02-absurd-token-count-booking-design.md`

## Global Constraints

- The bound is `MAX_TOKEN_COUNT = 2**63 - 1`, defined once in `app/kernel/llm/contract.py`; no other module re-derives it.
- Absurd means: not an `int` (bool counts as not-an-int), negative, or above the bound. Absurd degrades to unknown (`None`, `*_unknown` +1, `priced_calls` unchanged) — never clamped, never a fabricated cost.
- The existing `compute_cost` truth table is preserved exactly, including `kind == "fake"` and loopback `base_url` returning `0.0` before any token check.
- No schema or migration change, no new route/endpoint/surface, no worker retry change, no `Usage` contract change (no `__post_init__`).
- English in code, tests, and docs (CONSTRAINTS rule 5); lazy `%s` log formatting with logger `getLogger("narrare")` (house style `audit.py:15,44`).
- Lane A (spec §Routing): one implementer and one independent reviewer per task, whole-branch review at the end, existing chromium knowledge-flow E2E node green.
- Gates: `just test-file` for inner loops (not slot-gated); `just check` only via `heavy-slot run "<label>" -- just check` (exit 75 = blocked, report, never run directly).
- Commits end with `--trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)"`; `fix` commits carry a real `User-visible:` line.

## Review Focus

- Counts in `(2**63, 2**1024)`: today they price a huge finite cost, then the BigInteger bucket insert fails and rolls back — expect unknown tokens, no cost, attempt booked. Pinned in Task 3.
- Non-integer wire values (float, string, bool from JSON `usage` frames): today they flow into the int-typed `Usage` unchecked — expect unknown + warning, call still succeeds. Pinned in Task 2.
- Negative counts: today they produce negative costs/tokens — expect unknown. Pinned in Task 1 (compute) and Task 3 (booking).
- Absurd counts on fake/loopback providers: expect the existing `0.0` free result, not unknown cost. Pinned in Task 1.
- The knowledge run accumulator reaching `analysis_runs.usage_*` (BigInteger): expect unknown snapshot fields, never an out-of-range insert after the booking. Pinned in Task 4.

---

### Task 1: Shared bound/helper and a total `compute_cost`

**Files:**
- Modify: `app/kernel/llm/contract.py` (after `Usage`, lines 147-165)
- Modify: `app/kernel/llm/catalog.py:223-254` (`compute_cost`)
- Test: `app/kernel/tests/test_llm_catalog.py` (beside truth-table tests `:92-177`, `priced()` helper `:39-49`)

**Interfaces:**
- Consumes: nothing.
- Produces: `MAX_TOKEN_COUNT: Final` and `sane_token_count(value: object) -> int | None` in `app/kernel/llm/contract.py`. `sane_token_count(None) is None`; sane ints pass through; bool, non-int, negative, and `> MAX_TOKEN_COUNT` return `None`. Tasks 2-4 import both names from `app.kernel.llm.contract`.

- [ ] **Step 1: Write the failing test**

Add to `test_llm_catalog.py`:

```python
def test_absurd_token_counts_leave_the_cost_null():
    info = priced()
    for absurd in (10**400, 2**63, -1):
        assert compute_cost(info, input_tokens=absurd, output_tokens=1, base_url=REMOTE) is None
        assert compute_cost(info, input_tokens=1, output_tokens=absurd, base_url=REMOTE) is None
    # The fake kind stays free whatever the counts say (truth table unchanged).
    assert compute_cost(info, input_tokens=10**400, output_tokens=10**400, base_url=REMOTE, kind="fake") == 0.0
```

Use the file's existing constants/helpers for the remote URL; if the truth-table tests spell the remote endpoint differently, mirror them. (Today the first case raises `OverflowError: int too large to convert to float`.)

- [ ] **Step 2: Run the test to verify it fails**

Run: `just test-file app/kernel/tests/test_llm_catalog.py::test_absurd_token_counts_leave_the_cost_null`
Expected: FAIL — `OverflowError` on the first case (helper does not exist yet either way).

- [ ] **Step 3: Implement the helper in `contract.py` and totality in `compute_cost`**

In `contract.py`, after `Usage`: `MAX_TOKEN_COUNT: Final = 2**63 - 1` and `sane_token_count(value: object) -> int | None` (`None`→`None`; `type(value) is int` and `0 <= value <= MAX_TOKEN_COUNT` → value; else `None` — `type(...) is int` rejects bool without a special case).

In `catalog.py` `compute_cost`: keep the fake/loopback early `0.0` returns and the `info`/price/`None` checks in their current order; extend the token guard so a count whose `sane_token_count` is `None` (while the raw value was not) also returns `None`; wrap the final arithmetic so `OverflowError` or a non-finite result (`math.isfinite`) returns `None`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/kernel/tests/test_llm_catalog.py`
Expected: PASS (new test + unchanged truth table).

- [ ] **Step 5: Commit**

```bash
git add app/kernel/llm/contract.py app/kernel/llm/catalog.py app/kernel/tests/test_llm_catalog.py
git commit -m "fix(kernel): price absurd token counts as unknown, never overflow" -m "compute_cost is now total over reported counts: out-of-range counts cost null instead of raising OverflowError or fabricating a huge price." -m "User-visible: Usage accounting no longer breaks when a provider reports an absurd token count." --trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)"
```

---

### Task 2: Adapters sanitize reported counts and log absurd values

**Files:**
- Modify: `app/kernel/llm/anthropic_messages.py` (`input_tokens` at `:268`, `output` at `:276`; add module logger like `audit.py:15,44`)
- Modify: `app/kernel/llm/openai_chat.py` (usage yield at `:276-284`; add module logger)
- Test: `app/kernel/tests/test_llm_anthropic.py` (mirror `test_a_response_without_input_tokens_stays_unknown_in_the_audit_and_summary` at `:578`; vendor seam `monkeypatch.setattr(vendor, "MESSAGES_USAGE", ...)` per `vendor.py:565,573-630`)
- Test: `app/kernel/tests/test_llm_openai_chat.py` (mirror `test_the_adapter_streams_the_events_in_order` at `:97`; `CHAT_USAGE` at `vendor.py:170`)

**Interfaces:**
- Consumes: `sane_token_count` from Task 1 (`app.kernel.llm.contract`).
- Produces: both adapters yield `Usage` with absurd fields replaced by `None`, and emit exactly one `logger.warning` per absurd field: `"%s: absurd reported %s token count (%s) discarded"` with lazy `%s` args — model, field name (`input_tokens`/`output_tokens`), magnitude (`f"{abs(value).bit_length()} bits"` for ints, else `type(value).__name__`). Never log the raw value.

- [ ] **Step 1: Write the failing tests**

In `test_llm_anthropic.py`, mirroring the `:578` test's provider/audit setup:

```python
def test_absurd_reported_counts_stay_unknown_and_are_logged(...):
    monkeypatch.setattr(vendor, "MESSAGES_USAGE", (10**400, 2**63))
    # run _audit_stream(...) collecting events, caplog at WARNING on "narrare"
    assert Usage(input_tokens=None, output_tokens=None) in events
    assert "absurd reported input_tokens" in caplog.text
    assert "absurd reported output_tokens" in caplog.text
    # bucket row: unknown increments, priced_calls unchanged (mirror :586-604 assertions)

def test_a_non_integer_reported_count_stays_unknown_and_is_logged(...):
    monkeypatch.setattr(vendor, "MESSAGES_USAGE", (1.5, 7))
    assert Usage(input_tokens=None, output_tokens=7) in events
    assert "absurd reported input_tokens" in caplog.text
```

In `test_llm_openai_chat.py`:

```python
def test_absurd_reported_counts_stay_unknown_and_are_logged(...):
    monkeypatch.setattr(vendor, "CHAT_USAGE", (10**400, 7))
    assert Usage(input_tokens=None, output_tokens=7) in events
    assert "absurd reported input_tokens" in caplog.text
```

First confirm `_chat_frames` (`vendor.py:205-228`) reads module-level `CHAT_USAGE` at call time like `_messages_frames` does; if it binds at import, adjust that one seam in `vendor.py` inside this task and say so in the commit body.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/kernel/tests/test_llm_anthropic.py::test_absurd_reported_counts_stay_unknown_and_are_logged` and the OpenAI analogue.
Expected: FAIL — events carry the raw absurd ints (and the OpenAI/Anthropic stream may raise downstream); no warning in caplog.

- [ ] **Step 3: Implement sanitization + warning at the three sites**

Anthropic: sanitize `input_tokens` right after `:268` (covers `pending_usage()` at `:221-231` and the `:267-268` read) and `output` at `:276` before the `Usage` yield at `:275-282`. OpenAI: sanitize both SDK fields before the yield at `:281`. Pattern per field: `clean = sane_token_count(raw)`; if `clean is None and raw is not None`, emit the warning above; use `clean` thereafter. Add `from logging import getLogger` + `logger = getLogger("narrare")` to both modules.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/kernel/tests/test_llm_anthropic.py` and `just test-file app/kernel/tests/test_llm_openai_chat.py`
Expected: PASS (new tests + existing usage/audit assertions unchanged).

- [ ] **Step 5: Commit**

```bash
git add app/kernel/llm/anthropic_messages.py app/kernel/llm/openai_chat.py app/kernel/tests/test_llm_anthropic.py app/kernel/tests/test_llm_openai_chat.py
git commit -m "fix(kernel): discard absurd adapter token counts as unknown, with a warning" -m "Anthropic and OpenAI adapters sanitize reported counts at ingress and log each absurd field with its magnitude instead of forwarding it unchecked." -m "User-visible: A provider reporting absurd token counts no longer breaks usage booking; the garbage stays visible in the log." --trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)"
```

---

### Task 3: Booking sanitizes again so the ledger cannot roll back

**Files:**
- Modify: `app/kernel/llm/audit.py` (entry of `book_attempt`, `:51-113`; sanitize before `compute_cost` at `:78-85`)
- Modify: `app/kernel/llm/repositories.py` (entry of `add_daily_bucket`, `:186-239`)
- Test: `app/kernel/tests/test_llm_audit.py` (helpers `a_user` `:167-169`, `_make_profile` `:171-196`, `ACME_TURBO` `:103-112`, `_bucket` `:114-140`; mirror priced assertions `:199-315`)
- Test: `app/capabilities/chat/tests/test_interviews.py` (`test_failed_interview_booking_preserves_the_original_cancellation`, `:2626-2692`, `OversizedUsageProvider` at `:2639`)

**Interfaces:**
- Consumes: `sane_token_count` from Task 1.
- Produces: `book_attempt(..., input_tokens=10**400, output_tokens=2**63, ...)` on a priced remote profile books the attempt key, one call, both counts unknown, `priced_calls` unchanged, stored `cost_usd` 0.0 with summary cost `None` — and raises nothing. `add_daily_bucket` called directly with an absurd count stores unknown for that field and `cost=None` handling exactly as `book_attempt` would.

- [ ] **Step 1: Write the failing test**

In `test_llm_audit.py`, mirroring the priced-remote booking test (`:199-315`) with `ACME_TURBO`/`REMOTE_URL`:

```python
async def test_book_attempt_books_absurd_counts_as_unknown(...):
    before_keys, before_bucket = ...
    await book_attempt(..., info=ACME_TURBO, base_url=REMOTE_URL,
                       input_tokens=10**400, output_tokens=2**63)
    # attempt key inserted exactly once; bucket: calls +1, input/output unknown +1 each,
    # priced_calls unchanged, cost_usd stored 0.0; summarise(...) cost is None
```

Cover the mid-range `2**63` output deliberately: today it computes a finite huge cost and the bucket insert rolls back. Add a direct `add_daily_bucket` case with `input_tokens=-1, cost=12.5` asserting the stored row has unknown input and the passed cost is discarded to unknown-cost handling (same unknown/`priced_calls` outcome as above).

- [ ] **Step 2: Run the test to verify it fails**

Run: `just test-file app/kernel/tests/test_llm_audit.py::test_book_attempt_books_absurd_counts_as_unknown`
Expected: FAIL — `OverflowError` escapes `book_attempt` (nothing booked).

- [ ] **Step 3: Implement entry sanitization in `book_attempt` and the last-line guard in `add_daily_bucket`**

`book_attempt`: rebind `input_tokens = sane_token_count(input_tokens)` and likewise output at entry, before `compute_cost` and the bucket write. No log here.

`add_daily_bucket`: sanitize both counts at entry; when sanitization turned a present absurd count into `None`, treat the row's cost as `None` (unknown) regardless of the passed `cost`. Keep every other argument and the upsert semantics unchanged.

Also update `test_interviews.py:2626-2692` in this task: `OversizedUsageProvider` (`output_tokens=10**400`) now books successfully as unknown. Flip only the evidence assertions — drop `"chat.ask audit failed"` and account-unchanged expectations, assert instead the booked unknown delta via the file's existing `account(...)` helpers, keep `"OverflowError" not in caplog.text`, and keep the test's core assertion that the original cancellation (not a booking error) is what propagates.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/kernel/tests/test_llm_audit.py` and `just test-file app/capabilities/chat/tests/test_interviews.py::test_failed_interview_booking_preserves_the_original_cancellation`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/kernel/llm/audit.py app/kernel/llm/repositories.py app/kernel/tests/test_llm_audit.py app/capabilities/chat/tests/test_interviews.py
git commit -m "fix(kernel): book attempts with absurd counts as unknown instead of losing them" -m "book_attempt and add_daily_bucket sanitize counts before pricing and storage, so a derived-data failure can no longer roll back the attempt key. The oversized-usage chat test now encodes the booked-as-unknown outcome." -m "User-visible: Attempts are booked with unknown cost when a provider reports absurd token counts, instead of vanishing from usage accounting." --trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)"
```

---

### Task 4: Knowledge path sanitizes before accumulator and proves one dispatch

**Files:**
- Modify: `app/capabilities/knowledge/audit_booking.py` (sanitize after `:45-47`, before `attempt_cost` at `:48` and `accumulator.add` at `:49-58`)
- Test: `app/capabilities/knowledge/tests/test_extraction.py` (mirror `test_four_attempts_with_a_domain_rollback_stay_four` at `:2848-2891`; helpers `_resolving` `:102`, `_priced_resolved` `:142-160`, `_enqueue_extraction` `:292-315`, `_run_lane_once` `:272`; provider must yield `Usage` — `_RecordingProvider` `:371-396` yields none, so define the absurd provider in-test like chat's `OversizedUsageProvider`)

**Interfaces:**
- Consumes: `sane_token_count` from Task 1; Tasks 1-3 guarantees (total `compute_cost`, booking stores unknowns).
- Produces: `book_audited_call` never passes an out-of-range count to `attempt_cost`, `RunUsageAccumulator`, or `book_attempt`; the extraction job with an absurd-usage provider completes after exactly one dispatch with the attempt booked once.

- [ ] **Step 1: Write the failing test**

In `test_extraction.py`, mirroring the four-attempts test's worker/bookings setup (`pinned_booking_day`, `bookings` fixture, `account().usage_since(before)`):

```python
def test_an_absurd_usage_books_once_without_a_second_dispatch(...):
    # provider yields Delta, Usage(input_tokens=10**400, output_tokens=2**63), DONE
    # enqueue extraction, run the lane (bounded _run_lane_once loop like :2848)
    assert len(provider.requests) == 1
    assert after.keys - before.keys == {attempt_id}   # exactly the booked attempt
    assert after.usage_since(before) == <unknown-token delta tuple per attempts.py check_structured_attempts>
    # run snapshot: usage_input_tokens is None, usage_output_tokens is None, usage_cost_usd is None
```

Derive the exact `usage_since` tuple and the snapshot access from `app/capabilities/knowledge/tests/attempts.py` (`check_structured_attempts`, `_run_usage` at `:132`) rather than inventing values; the snapshot assertions pin the accumulator/`analysis_runs` BigInteger path.

- [ ] **Step 2: Run the test to verify it fails**

Run: `just test-file app/capabilities/knowledge/tests/test_extraction.py::test_an_absurd_usage_books_once_without_a_second_dispatch`
Expected: FAIL — today the job is retried and the provider is dispatched a second time, with nothing booked (Tasks 1-3 alone do not cover the accumulator insert).

- [ ] **Step 3: Implement sanitization in `book_audited_call`**

Right after extracting `input_tokens`/`output_tokens` (`:45-47`), rebind both through `sane_token_count` before `attempt_cost`, `accumulator.add`, and `book_attempt`. No log here (adapter logs in production; this layer covers direct `Usage` producers such as scripted providers). No other behavior change.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/capabilities/knowledge/tests/test_extraction.py::test_an_absurd_usage_books_once_without_a_second_dispatch`, then `just test-file app/capabilities/knowledge/tests/test_extraction.py::test_structured_attempt_counts_only_proven_sends` and `::test_four_attempts_with_a_domain_rollback_stay_four` as regression neighbours.
Expected: PASS.

- [ ] **Step 5: Run the existing E2E leg and the full gate**

Run: `just test-e2e-local 'app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py::test_a_long_chapter_confirms_and_runs_extraction[chromium]'`
Expected: PASS (existing extraction/usage-counting leg stays green; the new leg for this change is Step 1's real-worker test).
Then: `heavy-slot run "issue-1679 check" -- just check`
Expected: PASS. Exit 75 means blocked — report it, never run `just check` directly.

- [ ] **Step 6: Commit**

```bash
git add app/capabilities/knowledge/audit_booking.py app/capabilities/knowledge/tests/test_extraction.py
git commit -m "fix(knowledge): sanitize reported counts before the run accumulator" -m "book_audited_call degrades absurd counts to unknown before pricing, accumulating, and booking, so the extraction job completes after one dispatch and books the attempt once." -m "User-visible: Knowledge jobs no longer fail and retry when a provider reports absurd token counts." --trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)"
```