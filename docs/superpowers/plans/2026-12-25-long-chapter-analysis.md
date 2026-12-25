# Long chapter analysis — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Analyse long chapters completely within a profile-derived prompt budget, confirm multi-call scopes before spending, show partial status on a failed segment, and enforce the same profile window for chat.

**Architecture:** Pure budget arithmetic in `app/kernel/context.py`; pure segmentation and call planning in `knowledge/extraction.py` and `knowledge/consistency.py`; the existing handlers consume the same plan builders as the new read-only preview routes. Confirmation is an optional digest in the existing job payload (no new table). Chat checks the same kernel budget before streaming.

**Tech Stack:** Python 3.14 · FastAPI · SQLAlchemy async · PostgreSQL · React/Vite/TanStack Query · TipTap-adjacent web patterns.

**Design:** `docs/superpowers/specs/2026-12-25-long-chapter-analysis-design.md`
**Finding:** 14 medium, Section D of the 2026-12-18 overall report plan.
**Lane:** A (new read-only preview routes, new user-visible confirmation surface, new E2E leg).

## Global Constraints

- Read `docs/_shared/CONSTRAINTS.md`, `AGENTS.md`, `TESTING.md` first. English in code, tests and developer docs; user-visible text in `knowledge/web/i18n/{de,en,fr}.json` (sorted, key-complete) and shared error text in `i18n/{de,en,fr}.json` only when a genuinely new shared sentence is needed.
- No new task/prompt key, no prompt-registry or template change, no new assembly module, no second registration, no new table, no new `ErrorCode`, no new transport/retry. `knowledge.extract-entities` / `knowledge.check-consistency` and their prompt series stay.
- Valid pure calculation tests must not need a running DB; keep pure functions free of DB/registry imports where they can be (budget arithmetic, `segment_text`, pure consistency call packing). `just test-file` is the inner loop; `just check` / build / full frontend run go through `heavy-slot run "Etappe 4" -- <command>`; exit 75 = blocked.
- Python changes: `just test-file <path>`; web: `just test-frontend-changed` with the named modules actually running; docs: `just test-docs`; E2E: `just test-e2e-local <node>…` / `just test-e2e-file <path>`.
- TDD: write the failing test, run it red, implement, run green. Commit only after a fresh reviewer's green gate; never commit before review. Do not touch unrelated files. Generated OpenAPI files are refreshed with `just generate` and never edited by hand; verify `just check-generated`.

## Review Focus

1. A single oversized Unicode paragraph (é, emoji, CRLF) split at exact character boundaries loses no character and duplicates none; slices reconstruct the original.
2. Unknown catalog price or unknown model shows the unknown-price wording, never `0`; fake/local may report `0.0`.
3. Scope or input grows after preview/confirmation (edit, canon, prompt override, model change): enqueue refuses `proposal-stale` or the handler fails deterministically, with zero provider calls, and the UI asks again.
4. A terminal segment failure records and shows the failed call, completed count and partial status, files no incomplete findings/suggestions, and never looks like a complete run.
5. Single-call legacy extraction/check/chat flows and old run notes are unchanged; a chat prompt exactly at the profile budget is accepted and one character over answers the budget-refused frame with no call or usage row.

---

### Task 1: Profile budget, pure segmentation, full-coverage handlers and partial status

**Files:**
- Modify: `app/kernel/context.py`, `app/kernel/tests/test_context.py`
- Modify: `app/capabilities/knowledge/extraction.py`, `app/capabilities/knowledge/consistency.py`, `app/capabilities/knowledge/evidence.py`
- Test: `app/capabilities/knowledge/tests/test_extraction.py`, `app/capabilities/knowledge/tests/test_consistency.py`

**Interfaces:**
- Produces in `app/kernel/context.py`:
  - `input_char_budget(*, context_window: int | None = None, max_output_tokens: int | None = None, model: str | None = None) -> int`.
  - `@dataclass(frozen=True) class TextBudget`: `context_window: int`, `output_tokens: int`, `input_tokens: int`, `input_chars: int`, `overhead_chars: int`, `text_chars: int`.
  - `text_budget(*, context_window=None, max_output_tokens=None, overhead_chars: int, model=None) -> TextBudget`.
- Produces in `app/capabilities/knowledge/extraction.py`:
  - `@dataclass(frozen=True) class TextSpan`: `start: int`, `end: int`.
  - `segment_text(text: str, budget: int) -> list[TextSpan]`.
  - `@dataclass(frozen=True) class PlanSegment`: `chapter_id: UUID`, `position: int`, `title: str`, `start: int`, `end: int`, `call: int`.
  - `@dataclass(frozen=True) class AnalysisPlan`: `analysis: str`, `segments: tuple[PlanSegment, ...]`, `planned_calls: int`, `max_calls: int`, `answer_retries: int`, `job_attempts: int`, `estimated_cost_usd: float | None`, `plan_digest: str`.
  - `analysis_plan_digest(payload: Mapping[str, object]) -> str` (SHA-256 of canonical sorted JSON, UTF-8).
  - `async def build_extraction_plan(session, user_id, chapter, prose, resolved, *, series_id, prompt_map, prompt_version) -> AnalysisPlan`.
  - `async def record_partial_run(...)` lives in `evidence.py`; exact helper signature is the implementer's narrow choice as long as it takes the owner, job, analysis, novel_id, `SceneSource` sequence, `PromptIdentity`, schema, resolved provider, outcome dict and usage snapshot, writes in a fresh short `Session()` and commits.
- Produces in `app/capabilities/knowledge/consistency.py`:
  - `plan_consistency_calls(chapters: Sequence[tuple[UUID, int, str]], prose: Mapping[UUID, str], *, context_window: int | None, max_output_tokens: int | None, base_overhead_chars: int, model: str | None = None) -> tuple[tuple[tuple[UUID, int, str, int, int], ...], ...]` (pure; call tuple entries are `(chapter_id, position, title, start, end)`).
  - `async def build_consistency_plan(session, user_id, novel, chapters, prose, canon, resolved, *, prompt_map, prompt_version) -> AnalysisPlan`.

- [ ] **Step 1 (kernel tests, red):** Add to `test_context.py`: defaults give `input_char_budget() == floor((8192 - 1024) * 3.5)`; `max_output_tokens >= context_window` raises `BudgetImpossibleError` with the existing pair/model message; `text_budget` returns separate token/char fields and `text_chars == input_chars - overhead_chars`; overhead equal to `input_chars` and one over raise `BudgetImpossibleError` naming the overhead; explicit `context_window=2048, max_output_tokens=None` returns `floor((2048-1024)*3.5)`; `allocate()` results are unchanged. Run `just test-file app/kernel/tests/test_context.py`; expect red (AttributeError/import error).
- [ ] **Step 2 (kernel code):** In `app/kernel/context.py` implement `input_char_budget`, `TextBudget`, `text_budget` per the design. Share the effective-window arithmetic with `allocate` without changing `allocate`'s existing outputs or error message. Run the test file green.
- [ ] **Step 3 (segmentation tests, red):** In `test_extraction.py` add pure tests for `segment_text`: exact coverage/reconstruction over paragraphs, multi-byte `é`/`😀` prose, CRLF paragraphs, an oversized single paragraph split into `budget`-sized code-point spans, empty text -> `[TextSpan(0, 0)]`, `budget <= 0` raises `ValueError`; assert `slices[0].start == 0`, adjacent `end == start`, `last.end == len(text)`, `"".join(text[s.start:s.end] for s in slices) == text` and no span longer than `budget`. In `test_consistency.py` add pure tests for `plan_consistency_calls` with a small `base_overhead_chars`: every chapter's spans cover its full prose gap-free; two short chapters share one call; a long chapter splits across calls in reading order; a chapter whose heading alone consumes the block budget raises `BudgetImpossibleError`; no chapter is skipped. Run both files red.
- [ ] **Step 4 (segmentation code):** Implement `segment_text`, `PlanSegment`, `AnalysisPlan`, `analysis_plan_digest`, `build_extraction_plan` in `extraction.py`, and `plan_consistency_calls` / `build_consistency_plan` in `consistency.py`. Budget rules: render the effective prompt through the existing registry snapshot with an empty body (`extraction_variables(chapter_title=..., body="")`) to measure exact extraction overhead; for consistency render with `consistency_variables(entities=canon, chapters=[])` but replace `grounding` with a string of `max(CANON_GROUNDING_LIMIT, len("None accepted yet."))` characters so the bound covers the capped grounding block, then compute the remaining chapter-block budget with `input_char_budget`. Compute `max_calls = planned_calls * 2 * 2` (one malformed-answer retry inside `ask_structured`, `MAX_ATTEMPTS = 2` worker attempts), `answer_retries = 1`, `job_attempts = MAX_ATTEMPTS`. Estimate cost per call with `compute_cost(resolved.info, input_tokens=ceil(prompt_chars / CHARS_PER_TOKEN), output_tokens=resolved.resolved_output_tokens, base_url=resolved.base_url, kind=resolved.kind)`; `None` if any call is `None`, else sum and `round(..., 6)`. Digest includes analysis key, prompt fingerprint, resolved model/kind/base_url/context window/output tokens, chapter ids/positions/titles, SHA-256 of each chapter's prose (and canon tuples for consistency), and the call/segment list. Raise `BudgetImpossibleError` when `text_budget` refuses.
- [ ] **Step 5 (handler extraction):** Rewrite `extract_entities` to read the chapter/scenes/prompt identity/resolved provider as today, build the extraction plan, revalidate confirmation (`if plan.planned_calls >= 2 and job.payload.get("plan_digest") != plan.plan_digest: raise JobFailed("the analysis scope changed after confirmation; confirm the plan again")`), materialise all read scene versions, start the run, then loop `plan.segments`: render the prompt through the same snapshot with `body=prose[span.start:span.end]`, call `ask_structured`, collect entities; report progress after each call and 100 before the terminal commit. Remove `BODY_LIMIT` slicing and the `truncated` outcome; outcome carries `suggestions`, `run_id`, `calls`, `segments` (each `chapter_id`, `start`, `end`, `call`). Wrap the call loop: on failure inside the loop, if `job.retry_count + 1 >= MAX_ATTEMPTS` write the partial failed run via the evidence helper with outcome `{"partial": True, "failed_call": k, "completed_calls": k, "planned_calls": plan.planned_calls, "suggestions": 0, "segments": [...], "run_id": ...}` and no suggestions, then re-raise the original error; non-terminal attempts re-raise without a run. Update existing truncation tests to the new outcomes (19,999 / 20,000 / 20,001 with the default profile split at the profile budget; add a small-profile-limit test and a marker beyond the old 20,000 bound reaching the provider; multi-byte and oversized paragraph; merged suggestions; terminal failure partial outcome via the worker's second attempt with a provider failing on the second call; handler stale digest refusal with zero provider calls).
- [ ] **Step 6 (handler consistency):** Rewrite `check_consistency` to build the consistency plan, apply the same digest revalidation, materialise versions for every chapter in the plan (all chapters are covered; no skipped list), start the run, then loop over planned calls: render `consistency_variables(entities=canon, chapters=[(segment.title, prose[chapter_id][start:end]) for segment in call])` through the snapshot; resolve quotes against the call's unique chapters (full versions) as today; merge/dedupe findings by summary; report progress after each call. Success outcome carries `findings`, `run_id`, `unresolved_quotes`, `deduplicated_quotes`, `calls`, `segments` (including `position`, `title`, `call`); no `skipped_chapters`. Terminal call-loop failure writes the partial failed run with `findings: 0` and the same partial keys, no findings/spans, then re-raises. Update the existing oversized/skip tests to assert gap-free coverage across calls and findings merged; add marker-behind-20,000 reaching the provider, no duplicate/missing slices, and terminal failure partial outcome.
- [ ] **Step 7 (verify):** Run `just test-file app/kernel/tests/test_context.py`, `just test-file app/capabilities/knowledge/tests/test_extraction.py`, `just test-file app/capabilities/knowledge/tests/test_consistency.py`; all green. Also run the existing prompt-live-test/prompt registry tests that touch `chapter_groups` / `BODY_LIMIT` to prove unchanged behaviour (`just test-file app/capabilities/prompts/tests/test_prompt_live_test.py` or the test file containing `_assemble_consistency`).
- [ ] **Step 8:** Request a fresh reviewer for the task diff and gates; fix findings; commit the task plus the design and plan docs with a conventional commit (`feat(knowledge): analyse long chapters within the profile budget`) including `User-visible:` line and `Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)` trailer.

---

### Task 2: Preview routes, confirmation contract, UI dialog, partial notes and knowledge E2E

**Files:**
- Modify: `app/capabilities/knowledge/{enqueues.py,consistency_routes.py,extraction_routes.py,schemas.py,errors.py,service.py,runs.py if needed}`
- Modify: `app/capabilities/knowledge/web/{KnowledgeDock.tsx,knowledgeQuery.ts,RunHistory.tsx,i18n/de.json,i18n/en.json,i18n/fr.json}`
- Regenerate: `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts` (`just generate`)
- Test: `app/capabilities/knowledge/tests/{test_extraction.py,test_consistency.py,test_knowledge.py or enqueue tests}`, `app/capabilities/knowledge/web/{KnowledgeDock.test.tsx,knowledgeQuery.test.ts}`, `app/capabilities/knowledge/e2e/{test_knowledge_flow_e2e.py,test_runs_history_e2e.py}`
- If needed: `app/capabilities/knowledge/e2e/helpers.py` (test-only helpers)

**Interfaces:**
- Consumes Task 1's `build_extraction_plan`, `build_consistency_plan`, `AnalysisPlan`, `AnalysisPlanRead` field list, `BudgetImpossibleError`.
- Produces :
  - Schemas in `schemas.py`: `PlannedSegmentRead(chapter_id: UUID, position: int, title: str, start: int, end: int, chars: int, call: int)`, `AnalysisPlanRead(analysis: str, planned_calls: int, max_calls: int, answer_retries: int, job_attempts: int, estimated_cost_usd: float | None, segments: list[PlannedSegmentRead], plan_digest: str)`, `ConsistencyRequest(plan_digest: str | None = None)`, `ExtractionRequest(chapter_id: UUID, plan_digest: str | None = None)`.
  - Errors in `knowledge/errors.py`: small `CodedError` subclasses with existing codes only — `PlanStaleError` (`ErrorCode.PROPOSAL_STALE`, status 409), `BudgetRefusedError` (`ErrorCode.BUDGET_REFUSED`, status 409).
  - Service methods `plan_consistency(novel_id)` / `plan_extraction(novel_id, chapter_id)` returning `AnalysisPlan`; enqueue service methods accept `plan_digest: str | None = None`.
  - Routes: `GET /api/knowledge/consistency/{novel_id}/plan` and `GET /api/knowledge/extraction/{novel_id}/plan?chapter_id=<uuid>` with the existing auth/ownership/refusal response shapes; both enqueue routes accept the optional body/digest.
  - Web hooks in `knowledgeQuery.ts`: `useConsistencyPlanQuery` / `useExtractionPlanQuery` (or one parameterized hook) using GET, disabled when target absent, with query keys under `["knowledge", "plan", …]`; enqueue mutations take `plan_digest`.

- [ ] **Step 1 (API tests, red):** Add tests for previews: a normal chapter returns `planned_calls: 1`, segment interval `start=0, end=len`, `max_calls == 4 * planned_calls`, estimated cost `0.0` for fake/local and `None` for an unknown catalog model/provider without price; a long chapter returns `planned_calls >= 2` and segments covering prose gap-free; budget-impossible (tiny window/output) returns 409 `budget-refused`; preview makes no provider call and writes no run/job; foreign/absent novel or chapter is 404; enqueue of a multi-call plan without or with a stale digest returns 409 `proposal-stale`, creates no job and makes zero provider calls; with the current digest it returns 202 and stores `plan_digest` and `planned_calls` in the job payload; a single-call enqueue still works without body; a handler whose job payload digest is stale fails with `JobFailed` before any provider call. Run the relevant unit files red.
- [ ] **Step 2 (API code):** Implement routes, service planning/enqueue validation, errors, schemas, payload fields and handler revalidation wiring. Ensure preview reads reuse the same prompt snapshot/render path as handlers and no side effect is written. Run `just test-file` on the affected knowledge test files green. Run `just generate` and inspect the OpenAPI diff for only the new routes/schemas/field; run `just check-file` equivalents as allowed; do not edit generated files by hand.
- [ ] **Step 3 (web tests, red):** In `KnowledgeDock.test.tsx` add cases: single-call check/extraction goes straight to enqueue with the digest and no dialog; multi-call check/extraction opens the confirmation dialog showing calls/max calls/retry frame, cost or unknown price, and segment/chapter parts; cancel closes with zero enqueue calls; confirm posts the enqueue with `plan_digest`; a `proposal-stale` enqueue refusal refetches the preview and reopens the dialog with the fresh plan without creating a job; a `budget-refused` preview refusal shows the localized budget sentence and enqueues nothing. In `RunHistory` tests add: a new complete run with `segments` shows no skip/truncation note; a partial outcome (`partial: true, failed_call: 1, completed_calls: 1, planned_calls: 2`) shows the failed badge and the localized partial note naming the call and completed count; old `truncated` / `skipped_chapters` outcomes keep their notes. Add i18n parity coverage for every new key in de/en/fr. Run `just test-frontend-changed` on the touched web test modules red/green.
- [ ] **Step 4 (web code):** Add the preview queries/hooks, confirmation dialog flow using the existing `KnowledgeConfirmDialog` pattern for both check and extraction, i18n keys (sorted, same keys in all three catalogs; cost formatting following the existing usage/cost helper with an explicit unknown-price text), and RunHistory partial notes. Do not implement the catalog track's availability route or check-control pre-check; keep the click -> preview -> (dialog) -> enqueue order so it slots after availability later. Re-run web tests green.
- [ ] **Step 5 (E2E):** Extend `test_knowledge_flow_e2e.py` with a long chapter (e.g. > 20,000 chars including a marker after the old 20,000-bound and multi-byte text) proving: click opens the confirmation dialog with multiple calls and zero provider calls before confirm; Cancel yields zero runs/usage; Confirm starts the job; the run succeeds with `planned_calls >= 2`, outcome segments gap-free and findings/suggestions from the marker behind the old bound. Extend `test_runs_history_e2e.py` so the long-chapter check shows its full segmented coverage in history without the old skip note (use the existing test providers; no real provider). Run `just test-e2e-file` inner loop and `just test-e2e-local` for the two nodes; both green.
- [ ] **Step 6:** Fresh task review; fix findings; commit with conventional commit (`feat(knowledge): confirm multi-call analyses and show partial status`) with `User-visible:` and `Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)`.

---

### Task 3: Chat budget guard and chat E2E

**Files:**
- Modify: `app/capabilities/chat/{router.py,freechat.py}` (and `turns.py` only if it has a separate provider stream path)
- Test: `app/capabilities/chat/tests/{test_chat.py,test_free_chat.py}`, `app/capabilities/chat/e2e/test_chat_e2e.py`

**Interfaces:**
- Consumes Task 1's `input_char_budget(context_window=..., max_output_tokens=..., model=...) -> int` and `BudgetImpossibleError`.
- Produces: a small shared chat check (e.g. helper in chat router/freechat or session-free function) that raises/returns the coded budget refusal; wire order is resolve provider -> build prompt -> check `len(prompt) <= input_char_budget(...)` -> close session -> stream.

- [ ] **Step 1 (unit tests, red):** In `test_chat.py` and `test_free_chat.py` add tests that a prompt longer than the resolved profile's input character room answers exactly `event: error\ndata: {"code": "budget-refused"}\n\n` (same framing helper as existing error-frame tests), makes no provider call and writes no usage/turn row; a prompt exactly at the budget boundary is accepted (provider called); a profile where `output >= context_window` answers the same budget refusal. Build prompts/profiles deterministically with a mocked/scripted provider and explicit `ResolvedProvider` limits; do not call a real provider. Run the two test files red.
- [ ] **Step 2 (code):** Implement the check in `/api/chat/ask` and every free-chat/turn stream path after `resolve_provider` and before `session.close()`/streaming; use the existing SSE error frame builder and `ErrorCode.BUDGET_REFUSED`. Keep retrieval, transcript and normal answers unchanged. Run both test files green.
- [ ] **Step 3 (E2E):** Extend `test_chat_e2e.py` with an over-budget ask (large question or a small-window test profile, using test providers) asserting the `budget-refused` frame, no answer deltas/done, no new usage row; keep the normal chat path green. Run `just test-e2e-file app/capabilities/chat/e2e/test_chat_e2e.py` and `just test-e2e-local` for that node.
- [ ] **Step 4:** Fresh task review; fix; commit (`fix(chat): refuse prompts beyond the profile context window` or hidden type with exact `User-visible:` if user-observable; include `Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)`).

---

### Final whole-branch review and PR

- [ ] Run `heavy-slot status`; run `heavy-slot run "Etappe 4" -- just check` and the required frontend/build gate per TESTING.md; read full logs; exit 0 only.
- [ ] Run the three E2E legs with `just test-e2e-local` (knowledge flow, runs history, chat) and record output.
- [ ] Fresh whole-branch reviewer over `git diff narrare/main...HEAD` with review focus; fix findings; push branch `feat/14-long-chapter-analysis` to `narrare`, open PR with plain-language title, body referencing finding 14, design/plan and proof table; ensure generated files committed; report PR URL and head SHA.
