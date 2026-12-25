# Long chapter analysis — design

**Finding:** 14 medium, Section D of the overall report plan (2026-12-18).
**Goal:** Extraction and the consistency check analyse the whole manuscript instead of cutting a chapter at a fixed 20,000 characters or skipping it. The prompt budget comes from the resolved profile, multi-call work is confirmed with its scope and cost first, chat obeys the same profile window, and a failed segment leaves a visible partial status.

## Fixed boundaries (v3 compatibility)

- **No new task or prompt keys, no prompt-registry change.** `knowledge.extract-entities` and `knowledge.check-consistency` keep their keys, prompt series, templates, variables and render chain. `BODY_LIMIT` and `chapter_groups` stay as the legacy fixed bound for the prompt live-test assembly (`prompts.py:_assemble_consistency`) and old run notes only; neither job handler uses them for its budget.
- **No new assembly module, no second registration.** The budget arithmetic and segmentation are pure functions in `app/kernel/context.py`, `app/capabilities/knowledge/extraction.py` and `app/capabilities/knowledge/consistency.py`, so the v3 kernel context assembly can adopt them mechanically. Nothing here declares operations, tasks or prompts.
- **No new table.** Confirmation lives in the existing job payload (digest and planned call count); the v3 WorkAttempt/WorkAuthorization orchestration replaces it later.
- **Stable error vocabulary.** No new `ErrorCode`. Stale scope uses the existing `proposal-stale` code; a missing context room uses the existing `budget-refused` code. Failed provider attempts keep using finding 07's `last_error_code` and `llm_attempt_keys` unchanged.
- **Frames and transport unchanged.** Chat refusals use the existing SSE error frame.

## Prompt budget: tokens and characters separate

`app/kernel/context.py` keeps `allocate()` for continuation untouched and adds two pure functions:

- `input_char_budget(*, context_window=None, max_output_tokens=None, model=None) -> int`: the same defaults as `allocate` (8192 window, 1024 output), refuses `output >= window` with the existing `BudgetImpossibleError` message, returns `floor((window - output) * CHARS_PER_TOKEN)`. It is an estimate derived from tokens, never a token claim.
- `text_budget(*, context_window=None, max_output_tokens=None, overhead_chars: int, model=None) -> TextBudget`: a frozen dataclass carrying `context_window`, `output_tokens`, `input_tokens`, `input_chars`, `overhead_chars` and `text_chars = input_chars - overhead_chars`. `text_chars <= 0` raises `BudgetImpossibleError` naming the pair, model and overhead: there is no room for user text, so the call is refused instead of sending an empty or truncated prompt. Token fields and character fields stay separate fields; the overhead is measured in real rendered characters.

The overhead is the **finished** prompt without user text: rendered template, purpose line, instructions and markers, plus the grounding/headings for consistency, plus the bounded malformed-answer correction allowance. Knowledge builds the empty prompt through the existing registry render (so prompt overrides are budgeted too), measures `len()`, and derives the remaining character budget with `text_budget`. For consistency the grounding block can vary per call; the overhead uses the conservative bound of the capped grounding block (`CANON_GROUNDING_LIMIT`), so an actual call never exceeds the budget. Each planned call's actual rendered prompt (plus the correction allowance) is validated against the profile's input room before confirmation; an override that renders the source variable more than once and overflows refuses deterministically.

## Segmentation and call planning

- **Pure segmentation** in `extraction.py`: `TextSpan(start, end)` and `segment_text(text: str, budget: int) -> list[TextSpan]`. Paragraphs are split at blank-line seams (scene prose is joined with the same `"\n\n"` seam, so scene boundaries are paragraph boundaries); paragraphs are packed in reading order up to `budget`; a single paragraph over `budget` is divided at character (Unicode code point) boundaries as the last resort. Invariants: spans are half-open, non-overlapping, contiguous (`first.start == 0`, `next.start == previous.end`, `last.end == len(text)`), every span is `text[start:end]`, no character is lost or duplicated; empty text yields one `(0, 0)` span so existing empty-chapter behaviour stays one call; `budget <= 0` raises `ValueError`.
- **Pure consistency planning** in `consistency.py`: given chapters in reading order, their projected prose, and the profile limits/base overhead, it packs chapter spans into calls. Consecutive spans and whole chapters share a call whenever they fit the remaining prompt room (merged sources in one consistency prompt, as the check has always grouped chapters), and a long chapter is split across calls instead of being skipped. Every chapter's spans cover its full prose gap-free; no chapter is skipped for length. Calls preserve reading order. A chapter whose single span plus its heading leaves no user-text room raises `BudgetImpossibleError`.
- **Extraction calls:** one provider call per chapter span, in order; the rendered prompt carries the exact slice `prose[start:end]`. Entities from all calls are collected in order and filed once through the existing repository path (its duplicate handling unchanged). A chapter of 19,999 / 20,000 / 20,001 characters, multi-byte prose, or one oversized paragraph is covered by the calls the budget requires; the old 20,000 bound no longer cuts anything.
- **Consistency calls:** each call's prompt carries its planned chapter entries (title plus exact slice) together with the canon grounding; findings are merged across calls and deduplicated by summary as before. Quote resolution intersects each producing segment's chapter prose offsets with the projected scene ranges, resolves quotes only within those intersections and translates hits back to the full scene's normal-form offsets before attaching evidence. Cross-call findings merge by summary and keep their source versions.
- **Outcomes:** success outcomes carry `calls` and `segments` (each `chapter_id`, `start`, `end`, `call`; consistency also `position`, `title`) so the source intervals can be read from the API and checked for gap-free coverage. New outcomes no longer write `truncated` or `skipped_chapters`; the run history keeps rendering those keys for old runs.

## Confirmation before multi-call work

Order stays: availability (the catalog track's pre-click check, added later) -> multi-call confirmation -> enqueue -> handler revalidation.

- **Read-only preview routes** (new, Lane A): `GET /api/knowledge/consistency/{novel_id}/plan` and `GET /api/knowledge/extraction/{novel_id}/plan?chapter_id=…`. Both resolve the task provider (so ai-disabled / not-configured / key-unavailable keep their existing refusals), load owned novel/chapter and scenes, render the effective prompt, and answer `AnalysisPlanRead`: `analysis`, `planned_calls`, `max_calls`, `answer_retries` (1), `job_attempts` (2), `estimated_cost_usd` (`float | null`), `segments` (chapter id, position, title, start, end, chars, call), `plan_digest`. The preview makes no provider call and writes nothing.
- **Retry frame and cost:** `max_calls = planned_calls * 2 * 2` (one malformed-answer retry inside `ask_structured`, one worker re-run, `MAX_ATTEMPTS = 2`). Estimated cost per call uses the catalog prices through `compute_cost` with estimated input tokens from the prompt characters and the reserved output tokens (`resolved.resolved_output_tokens`); unknown model or price gives `null` (never 0); fake/local returns 0.0. Sums are rounded to 6 decimals.
- **Digest:** SHA-256 over canonical JSON of the analysis key, prompt fingerprint, resolved model/kind/base_url/limits, chapter ids/titles/positions, prose content hash (and canon hash for consistency), and the planned segments/calls. Any scope or input change makes the digest stale.
- **Enqueue contract:** both enqueue request bodies accept an optional `plan_digest` (`ConsistencyRequest` is new and optional; `ExtractionRequest` gains the optional field). If the recomputed plan needs two or more calls, the matching digest is required; a missing or stale digest refuses with HTTP 409 and the existing `proposal-stale` code, enqueues nothing and makes zero provider calls. A single-call plan keeps today's direct enqueue without confirmation. The job payload stores `plan_digest` and `planned_calls`.
- **Handler revalidation:** before any provider call the handler recomputes the plan. If it needs two or more calls and the payload digest is missing or differs, it fails deterministically with `JobFailed` (no retry, zero calls): the manuscript or model changed after confirmation and the user must confirm the new scope again. Single-call jobs without a digest keep working.
- **No room for user text:** the preview answers HTTP 409 with `budget-refused` (and a safe sentence); the handler fails deterministically with `JobFailed` if the race happens at run time.

## Partial status on segment failure

When a provider/answer failure occurs during the call loop on the terminal attempt (`job.retry_count + 1 >= MAX_ATTEMPTS`), the handler writes a failed run record in a short separate transaction before re-raising: the run has the same prompt/schema/model identity, the scene versions it read, its usage snapshot, and an outcome `{"partial": true, "failed_call": k, "completed_calls": k, "planned_calls": n, "segments": …}` with no findings/suggestions filed from the incomplete attempt. Non-terminal attempts still leave no run, as today, and the worker retries once. The job ends `failed`; the run history shows the failed badge and a localized partial note naming the failed call and completed count, never a clean complete result. Old outcomes keep rendering their existing truncation/skip notes.

## Chat budget check

After provider resolution and before streaming (and before `session.close()`), every chat stream path (`/api/chat/ask` and free chat/turn streams) checks `len(rendered_prompt) <= input_char_budget(context_window=resolved.context_window, max_output_tokens=resolved.resolved_output_tokens, model=resolved.model)`. A prompt that does not fit (or a profile whose output fills the window) ends with the existing SSE frame `event: error\ndata: {"code": "budget-refused"}\n\n`, makes no provider call and writes no turn or usage row. Retrieval, transcript reading and normal chat are unchanged.

## UI

- **Knowledge dock:** check and extraction triggers first request the preview. A one-call plan enqueues immediately with the digest, preserving today's one-click flow. A multi-call plan opens the existing confirmation dialog pattern (`KnowledgeConfirmDialog`) showing planned calls, max calls/retry frame, estimated cost or the unknown-price wording, and the segments/chapter parts; Cancel closes without enqueue (zero calls); Confirm posts the enqueue with the digest. A `proposal-stale` refusal refetches the preview for the chapter being confirmed (never a later active-chapter change) and reopens the dialog with the new scope instead of starting; an unavailable original chapter surfaces an error without switching. Preview refusals (including `budget-refused`) are shown in the existing alert/error face, no enqueue happens.
- **Run history:** renders the partial-failure note (failed call/segment and completed count) for `outcome.partial`, keeps old `truncated`/`skipped_chapters` notes, and leaves complete runs without a partial note. All new texts live in `knowledge/web/i18n/{de,en,fr}.json`, sorted and key-complete.
- **Generated client:** `just generate` refreshes `web/lib/api/openapi.json` and `web/lib/api/schema.d.ts` for the two routes and request/schema changes.

## Acceptance

- 19,999 / 20,000 / 20,001 characters, multi-byte prose, one oversized paragraph and a small profile limit all reach the provider completely for extraction and consistency; source intervals cover the prose gap-free with no duplicate or missing slices.
- A multi-call start without a matching confirmation refuses with zero provider calls; cancel yields zero calls; a scope change re-asks; budget refusal is clear.
- A failing terminal segment records and shows the failed call and partial status; incomplete output is never filed as a complete result.
- Existing single-call knowledge flows, the prompt registry/keys, old run notes and normal chat behave as before; chat over the profile window answers the budget-refused frame.
- E2E: `knowledge/e2e/test_knowledge_flow_e2e.py`, `knowledge/e2e/test_runs_history_e2e.py` and `chat/e2e/test_chat_e2e.py` with test providers.

## Non-goals

No prompt/task key, prompt template or registry change; no new assembly module; no new table; no new transport/retry; no availability route or check-control pre-check (v3 catalog track); no chat truncation or summarization; no rename of existing error codes.
