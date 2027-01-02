# Absurd provider token counts must not lose the booking — design

Issue: #1679 (bug, severity: minor, area: kernel)
Date: 2027-01-02
Status: approved by owner 2027-01-02

## Intent

Provider-reported token counts are untrusted wire data. An absurd count
must never stop an attempt from being booked, and on the knowledge path
it must never fail the job into a second model dispatch. The attempt
happened; the cost is derived data.

Decision criteria, in priority order:

1. The ledger beats derived data: the attempt key and the job outcome
   never depend on token or cost values.
2. No invented numbers: an absurd count becomes *unknown*, never a
   clamped maximum and never a fabricated cost.
3. Provider garbage stays visible: the adapter logs it with context
   instead of silently normalizing it away.

## Evidence (main @ 20c252080)

- `app/kernel/llm/audit.py:79-85` computes cost *before* the shield
  (`:86`); `compute_cost` raises `OverflowError` for counts >= ~2^1024
  (`catalog.py:251-254` does `int / 1e6` float arithmetic).
- `app/capabilities/knowledge/audit_booking.py:50` computes the cost
  *before* `book_attempt`, so fixing `book_attempt` alone leaves the
  knowledge path raising. The exception reaches the worker
  (`app/kernel/jobs/worker.py:181-200`), which requeues the job
  (`MAX_ATTEMPTS = 2`) and calls the model a second time.
- No adapter validates counts: Anthropic forwards `input_tokens` from
  `message_start` (`anthropic_messages.py:267-268`) and `output_tokens`
  from delta frames (`:275-282`) unchecked; OpenAI forwards SDK counts
  (`openai_chat.py:276-284`). `Usage` (`contract.py:147-165`) is a plain
  frozen dataclass.
- Counts between 2^63 and the float ceiling produce a finite (huge)
  cost in `compute_cost`, then overflow the `BigInteger` bucket columns
  (`models.py:252,254`) inside the shield: the insert fails, the
  transaction rolls back, nothing is booked (the failure is logged and
  swallowed).
- The same raw count reaches `analysis_runs.usage_input_tokens` /
  `usage_output_tokens` (BigInteger, `knowledge/models.py:145-146`) via
  `RunUsageAccumulator` (`knowledge/usage_snapshot.py:63,67`), unless
  it is sanitized in `audit_booking`.
- Unknown semantics already exist: `compute_cost` returns `None` for
  unpriceable calls, `add_daily_bucket` stores 0 with an `*_unknown`
  increment and `priced_calls` unchanged, and summaries surface
  `cost_usd=None` while `priced_calls == 0`.

## Approaches considered

1. **Booking-boundary only** — make `compute_cost` and the bucket write
   total. Smallest diff, fixes the reported bug, but the storage bound
   leaks into pricing logic, provider garbage stays invisible, and
   other `Usage` consumers (accumulator, chat, eval) still see raw
   absurd values.
2. **Ingress normalization only** — sanitize in `Usage` or the
   adapters. One choke point protecting every consumer, but a silent
   dataclass rewrite conflates "provider reported nothing" with
   "provider reported garbage" and loses the context needed to see it.
3. **Move `compute_cost` inside the shield only** (the issue's first
   proposed correction). Rejected on evidence: the knowledge path
   still raises at `audit_booking.py:50` before booking, and a raw
   absurd count still rolls back the bucket insert.
4. **Synthesis (chosen)** — each layer makes its own representation
   total: adapters detect + log + degrade to unknown; `compute_cost`
   never raises on count data; booking sanitizes again before the
   bucket write so the ledger cannot be rolled back by derived values.
   Each guard is justified locally (protocol plausibility, float
   representability, column type), not by borrowing another layer's
   limit — the shared bound below is the one value every layer already
   has to agree on.

## Design

Shared bound, defined once in `app/kernel/llm/contract.py` beside
`Usage`: `MAX_TOKEN_COUNT = 2**63 - 1`, the largest integer the storage
columns can hold and far above any real per-call count. A count is
*absurd* when it is not an `int` (bool counts as not-an-int), is
negative, or exceeds `MAX_TOKEN_COUNT`. The pure helper
`sane_token_count(value) -> int | None` returns the value when sane
(including `None` → `None`) and `None` when absurd. Absurd → unknown,
exactly like a count the provider did not report; the distinction
survives only in the adapter log line (criterion 3).

### Layer 1 — adapters (`anthropic_messages.py`, `openai_chat.py`)

Both adapters gain `logger = getLogger("narrare")` (house style,
`audit.py:15,44`). At each site where a reported count enters a
`Usage`, run it through `sane_token_count`. When the raw value was
present but absurd, log one warning with the model, the field name,
and the magnitude (bit length for ints, type name otherwise — never
the raw value, so a hostile frame cannot flood the log):

`logger.warning("%s: absurd reported %s token count (%s) discarded", ...)`
with lazy `%s` formatting.

Anthropic sites: `input_tokens` at `:268` (also covers
`pending_usage()`) and `output` at `:276`. OpenAI site: both SDK
fields at `:281`.

### Layer 2 — `compute_cost` (`catalog.py:223-254`)

Total over count inputs. The existing truth table is preserved
exactly — including `kind == "fake"` and loopback `base_url`
returning `0.0` "free" before any token check. After the price
checks, an absurd count (via `sane_token_count`) returns `None`
instead of reaching the arithmetic; the arithmetic itself is wrapped
so `OverflowError` or a non-finite result also returns `None`. This
alone fixes `audit_booking.py:50`, whose `attempt_cost`
(`usage.py:34-43`) delegates here.

### Layer 3 — booking (`audit.py`, `repositories.py`, `audit_booking.py`)

- `book_attempt`: sanitize both counts at entry, before
  `compute_cost` (`:78-85`) and `add_daily_bucket` (`:92-102`). No log
  here — the adapter logged in production, and this layer also serves
  direct internal callers.
- `UsageAccountingRepository.add_daily_bucket` (`repositories.py:186-239`):
  last-line guard. If sanitization turns a present-but-absurd count
  into unknown, the cost for that row is `None` too, so a direct
  caller cannot book a priced bucket with unknown tokens.
- `book_audited_call` (`knowledge/audit_booking.py:45-58`): sanitize
  immediately after extracting the counts, before `attempt_cost` and
  `accumulator.add`, so neither the daily bucket nor
  `analysis_runs.usage_*` can receive a value its column cannot hold.

No transaction split: with inputs sanitized at every entry, the
existing single shielded transaction (`audit.py:86-113`) books the
attempt key and the bucket together as before. Callers through
`book_attempt` (knowledge, chat `turns.py`, writing `proposals.py`,
`audited_stream`, testing helpers, the eval adapter) inherit the
guarantee without changes.

### Count semantics

| Reported count | Booked tokens | Cost | Bucket |
|---|---|---|---|
| sane int | as reported | computed as today | priced (`priced_calls` +1) |
| `None` (not reported) | unknown | `None` | `*_unknown` +1 |
| absurd (non-int, negative, > 2^63−1) | unknown | `None` | `*_unknown` +1 |
| absurd on fake/loopback | unknown | `0.0` free (unchanged) | priced, as today |

## Non-goals

- No schema or migration change; no new "invalid" marker column.
- No clamping to a maximum and no per-model context-window
  plausibility limit. A large but storable count (say 10^12) is still
  booked and priced exactly as reported — the residual risk is
  accepted and recorded here, not silently fixed.
- No change to worker retry policy, attempt idempotency, or the
  `Usage` dataclass contract (direct `Usage(...)` constructions keep
  carrying what they are given; layers 2–3 catch them).

## Tests and verification

- `test_llm_catalog.py`: absurd counts (`10**400`, `2**63`, `-1`, both
  directions) → `None`; fake kind with absurd counts stays `0.0`.
- `test_llm_anthropic.py` / `test_llm_openai_chat.py`: absurd wire
  counts → `Usage` unknown + warning logged; non-integer counts stay
  unknown.
- `test_llm_audit.py`: direct `book_attempt` with absurd counts books
  the attempt key and an unknown, unpriced bucket row — including the
  mid-range `2**63` case that today fabricates a huge cost and loses
  the booking.
- `test_extraction.py`: a provider yielding an absurd `Usage` books
  exactly once, dispatches the model exactly once, and the run
  snapshot shows unknown tokens/cost. This real-worker job test is
  the new E2E leg for the change (Lane A); the existing chromium
  knowledge-flow E2E node must also run green.
- `test_interviews.py`: the existing `OversizedUsageProvider` test
  (`:2626-2692`) encodes the old failure (audit failed, nothing
  booked); its assertions are updated to the new behavior — booking
  succeeds as unknown and the original cancellation is still the
  error that propagates.

## Routing

Lane A: the seam is the kernel LLM booking path, with production
changes in `app/kernel/llm/` plus the knowledge caller
`audit_booking.py` and a test-only update in chat — more than Lane B's
one capability folder, so the full protocol applies (this spec, the
plan, one implementer and reviewer per task, whole-branch review, E2E
leg above). No new route, endpoint, schema, or user-visible surface.

## Builder's remaining choices

Exact log-line wording within the format above, helper placement
beside `Usage` in `contract.py`, and whether the OpenAI test vendor
binds `CHAT_USAGE` at call time (if not, adjust the vendor seam
minimally in that task).