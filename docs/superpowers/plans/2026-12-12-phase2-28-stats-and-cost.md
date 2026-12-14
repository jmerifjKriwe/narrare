# Phase 2.8 Stats and Cost Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One user-scoped aggregate read over the `llm_calls` audit (totals, per-task and per-model spend, recorded cost with priced/unpriced coverage) rendered as a Cost view page in Settings, proven by a settings E2E leg.

**Architecture:** A kernel read beside the jobs-router precedent — `app/kernel/llm/usage.py` (scoped aggregation) behind `app/kernel/llm/router.py` (`GET /api/llm-calls/summary`), mounted in `app/api/main.py` beside the jobs router. The settings capability renders it through a capability-local query seam over the generated client. No new table, no recording change, no schema change (owner decision O5a).

**Tech Stack:** Python/FastAPI/SQLAlchemy async, Pydantic, TanStack Query + generated TS client, pytest, Playwright settings E2E suites under `app/capabilities/settings/e2e/`.

**Spec:** `docs/superpowers/specs/2026-12-12-phase2-28-stats-and-cost-design.md` (read it with this plan; section numbers below cite it). The exact user-visible string set is the design's "Copy (key set)" table — implementers do not invent labels.

## Global Constraints

- Rule 1 — one capability is one folder; the kernel read lives in `app/kernel/llm/`, the page in `app/capabilities/settings/`; no capability imports another (`CONSTRAINTS.md:9-10`).
- Rule 2 — done only with a green E2E through real UI + backend + DB; the only permitted fake is the LLM provider kind `fake` under `NARRE_ALLOW_FAKE=1` (`:11-20`).
- Rule 3 — no side effect in the request path beyond the request's own transaction (`:21`).
- Rule 4 — every user-owned row carries `user_id`; access through the scoped repository base (`:22-23`).
- Rule 5 — English in code/tests/dev docs; user-visible text in every catalog (settings capability catalogs + shared `i18n/`), sorted, same keys, all locales (`:24-33`).
- Lane A (`AGENTS.md:114-117`): one implementer and one reviewer per task, one whole-branch review, a new E2E leg. This plan is written against the design's recommendations O1a/O2a/O3a/O4a/O5a/O6a; a contrary owner decision reopens the cited design section before the affected task starts.
- `cost_usd` is summed as recorded at call time; NULL is never presented as 0 and unpriced rows are never re-priced at read time (design O2).
- Generated files (`web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`, generated client/types) come from `just generate`, never hand-edited; `web/lib/api/client.ts` is hand-written and is not touched by this plan.

## Review Focus

- A mixed group (priced rows + a NULL-cost row + a priced-at-zero fake/local row in one task group) reads as a partial sum — an owner expects the unpriced count beside the cost figure, never a bare total. Pinned in Task 1's backend test, which seeds exactly that mix in `writing.continuation` and asserts its exact `cost_usd`, `priced_calls`, and `unpriced_calls`, and in Task 1's page copy (the `settings.usage.costNote` footnote).
- A group whose token counts are all NULL shows `null`, not `0` — an owner reading "0 tokens" for unreported usage is misled. Pinned in Task 1's backend test.
- A second user's rows inflate the page — expected: never, in totals or any group. Pinned in Task 1's backend test (second user seeded, asserted absent) and Task 2's by-model test (second user on the same model string).
- An invalid `days` value (e.g. 31) is refused — expected: 422 from the `Literal` parameter, not silently coerced. Pinned in Task 1's backend test.
- The empty period (fresh instance) — expected: empty tables with the empty-state text and zeroed counts, no error face. Pinned in Task 1's frontend test and Task 1's E2E leg (visited before any call is driven; `assert_accessible` applied to the populated page).

---

### Task 1: Summary read (totals + by-task) and the Usage page, with settings E2E leg

**Files:**
- Create: `app/kernel/llm/usage.py`
- Create: `app/kernel/llm/router.py`
- Create: `app/kernel/tests/test_llm_usage.py`
- Modify: `app/api/main.py` (import beside the jobs import at `:32`; mount beside `app.include_router(jobs_router)` at `:213`)
- Create: `app/capabilities/settings/web/usageQuery.ts`
- Create: `app/capabilities/settings/web/UsagePage.tsx`
- Create: `app/capabilities/settings/web/UsagePage.test.tsx`
- Modify: `app/capabilities/settings/web/routes.tsx` (lazy `/settings/usage` route beside `aiRulesRoute`, added to the exported `routes` tuple)
- Modify: `web/components/SettingsHub.tsx` (`ITEMS` at `:31-39`: fourth entry; widen the `labelKey` union)
- Modify: `app/capabilities/settings/web/i18n/en.json`, `de.json`, `fr.json` (`settings.usage.*` keys, per the design's copy table)
- Modify: `i18n/en.json`, `i18n/de.json`, `i18n/fr.json` (`shell.hub.usage`)
- Create: `app/capabilities/settings/e2e/test_usage_e2e.py`
- Generate via `just generate` (committed): `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`, and any `web/lib/generated/` paths `git status` shows changed

**Interfaces:**
- Consumes: `ScopedRepository` (`app/kernel/db/base.py:44`) with subclass shape `class X(ScopedRepository[Model]): model = Model` (precedent `app/kernel/prompts/models.py:79`); `LlmCall` (`app/kernel/llm/models.py:221-275`) and its `OK`/`ERROR` constants (`:36-39`); `get_session` / `current_user_id` deps and the schema-beside-router shape of `app/kernel/jobs/router.py`; the capability-local strict query precedent in `app/capabilities/settings/web/aiRulesQuery.ts:1-6` (query key outside the `["settings"]` prefix).
- Produces (Task 2 consumes these verbatim): in `app/kernel/llm/usage.py` —
  - `UsageDays = Literal[0, 7, 30, 90]` (Python)
  - `class LlmCallRepository(ScopedRepository[LlmCall])` with `model = LlmCall`
  - `class UsageTotals(BaseModel)`: `calls: int`, `errors: int`, `input_tokens: int | None`, `output_tokens: int | None`, `cost_usd: float | None`, `priced_calls: int`, `unpriced_calls: int`
  - `class TaskUsage(UsageTotals)`: adds `task_key: str`
  - `class UsageSummary(BaseModel)`: `period_days: int`, `totals: UsageTotals`, `by_task: list[TaskUsage]` (Task 2 adds `by_model: list[ModelUsage]`)
  - `async def summarise(session: AsyncSession, user_id: UUID, *, days: UsageDays) -> UsageSummary` — grouped query for `by_task` (Task 2 adds the `by_model` query inside the same function); totals summed in Python from the grouped rows.
  - Route: `GET /api/llm-calls/summary?days=` in `app/kernel/llm/router.py` (prefix `/api/llm-calls`, tags `["llm-calls"]`, `days: UsageDays = 30`), `response_model=UsageSummary`.
  - Frontend: in `usageQuery.ts`, `export type UsageDaysFilter = 0 | 7 | 30 | 90` (the TS mirror; the Python `UsageDays` never appears in TS) and `useUsageQuery(days: UsageDaysFilter)` returning the generated summary type, query key `["settings-usage", days]`, strict-throw (a failed read reaches the page's error face, never dressed-up nulls), reading through the generated client operation for `/api/llm-calls/summary` — the generated type/operation names are whatever `just generate` emits; do not hand-write a response type.

- [ ] **Step 1: Write the failing backend tests**

In `app/kernel/tests/test_llm_usage.py`, following the direct-row seeding and isolation pattern of `app/kernel/tests/test_llm_audit.py` (the `client` fixture in `app/api/conftest.py:103` does not load in this directory — do not use it):
`test_summary_totals_and_by_task_sum_recorded_cost_with_coverage` — seed user A within 30 days: `writing.continuation` priced (in 30_000/out 20_000, `cost_usd=0.6`, ok), `writing.continuation` unpriced (tokens NULL, `cost_usd=None`, error), `writing.continuation` priced-at-zero (in 1_000/out 500, `cost_usd=0.0`, ok), `chat.ask` priced (in 30_000/out 20_000, `cost_usd=0.3`, ok). Assert: `totals.calls == 4`, `totals.errors == 1`, `totals.input_tokens == 61_000`, `totals.cost_usd == approx(0.9)`, `totals.priced_calls == 3`, `totals.unpriced_calls == 1`; the `writing.continuation` group (first, busiest) has `calls == 3`, `errors == 1`, `input_tokens == 31_000`, `cost_usd == approx(0.6)`, `priced_calls == 2`, `unpriced_calls == 1`; `sum(by_task.calls) == totals.calls`.
`test_summary_all_null_tokens_group_is_null_not_zero` — a group whose rows all carry NULL tokens and NULL cost asserts `input_tokens is None` and `cost_usd is None` with `unpriced_calls == calls`.
`test_summary_never_counts_another_user` — seed user B's priced row inside the period; assert it appears in no total and no group.
`test_summary_periods_and_empty` — rows at 8 and 40 days old: `days=7` excludes both (`by_task == []`, totals zero, token/cost totals `None`), `days=90` and `days=0` include both.
`test_summary_rejects_unknown_days` — build a bare `FastAPI()` app in the test, `include_router` only the new llm router, override `current_user_id` (from `app.kernel.auth`) to a fixed UUID via `dependency_overrides`, and assert `GET /api/llm-calls/summary?days=31` answers 422 through `TestClient`. (Validation refuses before any session work; no database is touched by this test.)

- [ ] **Step 2: Run the backend tests to verify they fail**

Run: `just test-file app/kernel/tests/test_llm_usage.py`
Expected: FAIL — `app/kernel/llm/usage.py` does not exist.

- [ ] **Step 3: Implement `summarise` in `app/kernel/llm/usage.py` and the route in `app/kernel/llm/router.py` per the Interfaces block**

Semantics pinned by design §Recommended design: repository-scoped user filter; cutoff `datetime.now(UTC) - timedelta(days=days)` in Python, no bound for `days=0`; errors via `count(*) FILTER (WHERE status = ERROR)`; token sums NULL when a group is all-NULL; cost sum over non-NULL only, `None` when `priced_calls == 0`, priced-at-zero rows count as priced; order `calls DESC`, group key ASC; select only measure columns — never `prompt_text`/`response_text`. Mount in `app/api/main.py` beside the jobs router (`:213-214`). 2.1's refreshed per-run aggregation (§6.3 all-or-nothing NULL rule) is superseded for the shared aggregation by the owner's 2026-12-14 alignment: settled O2 semantics govern this endpoint, and at 2.8 build time `usage_for_run` is expanded/parameterized to them (design, Dependencies).

- [ ] **Step 4: Run the backend tests to verify they pass; regenerate the client**

Run: `just test-file app/kernel/tests/test_llm_usage.py`
Expected: PASS.
Run: `just generate`
Expected: `web/lib/api/openapi.json` gains `/api/llm-calls/summary` and `web/lib/api/schema.d.ts` (plus any generated client paths) updates; commit them with this task. `just check-generated` clean afterwards.

- [ ] **Step 5: Write the failing frontend test**

In `app/capabilities/settings/web/UsagePage.test.tsx` (pattern: `app/capabilities/settings/web/ai-rules/diagnoseSection.test.tsx`): mock the generated-client read with a payload whose totals carry `unpriced_calls: 1`; assert the totals row renders calls/errors/input/output/cost and the unpriced count, the footnote `settings.usage.costNote` renders, the by-task row renders, switching the period control to 7 days refetches with `days=7`, and the empty payload renders the empty-state text with no error face.

- [ ] **Step 6: Run the frontend suite to verify the new test fails**

Run: `just test-frontend`
Expected: FAIL on the new `UsagePage.test.tsx` — `UsagePage.tsx` / `usageQuery.ts` do not exist. (This recipe takes no file argument; the full web suite is the command.)

- [ ] **Step 7: Write the settings E2E leg (red, before the page exists)**

Create `app/capabilities/settings/e2e/test_usage_e2e.py`:
- Header: `pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]` (the sibling suites' marker, `test_ai_rules_e2e.py:56`); import `assert_accessible` from `app.kernel.testing.a11y` as the sibling suites do (`test_ai_rules_e2e.py:48`).
- Fixtures: the suite's `stack`/`installed` session fixtures (`conftest.py:58`, `:99`) and Playwright's `page` — no new harness.
- Flow: open `/settings/usage` on the fresh stack → empty-state text visible, hub item present, and the document title names the page (`page.title()` carries `${title} — Narrare`, `web/lib/pageTitle.ts:104-111`; assert it contains the German catalog word from the design's copy table). Then configure a fake provider + model using the existing helpers (`create_fake_provider` `helpers.py:150`, `create_model` `helpers.py:161`) and drive the model-test face exactly as `test_ai_rules_e2e.py:189-230` walks it, so a real audit row lands (`task_key="settings.test"`, `app/capabilities/settings/models_crud.py:283-288` (the model service is a facade since the capability split); the stack runs with `NARRE_ALLOW_FAKE=1`, `app/conftest.py:58`). Reload → totals and the `settings.test` row show calls ≥ 1; fake-zero cost renders as a real figure with no unpriced mark. Switch the period control to 7 days → the row remains (refetch proven; exclusion of old rows is proven by the backend period test, Step 1 — the E2E does not claim it). Run `assert_accessible(page)` on the populated page. Assert no prompt/response text appears anywhere on the page.
Run: `just test-e2e-file app/capabilities/settings/e2e/test_usage_e2e.py`
Expected: FAIL — `/settings/usage` does not exist yet.

- [ ] **Step 8: Implement the query seam and the page**

`usageQuery.ts` per Interfaces. `UsagePage.tsx`: `usePageTitle(t("settings.usage"))`, period switch (7/30/90/all-time writing `days` into the query key), totals in `<tfoot>`, by-task table (task, calls, errors, input tokens, output tokens, cost, unpriced count), the `costNote` footnote, and distinct loading/error/empty texts from the design's copy table — never a spinner copy for loading. All strings come from that table, in en/de/fr.

- [ ] **Step 9: Wire route, hub, and catalogs**

Register the lazy `/settings/usage` route in `routes.tsx` (beside `aiRulesRoute`, in the exported `routes` tuple) and the fourth hub item in `SettingsHub.tsx` (`shell.hub.usage` in the shared catalogs; reuse an existing icon name from `web/ui/icons` — the door and the surface land together, never a door to nowhere). Add `settings.usage.*` keys to the three settings catalogs per the design's copy table, sorted, same keys in en/de/fr.

- [ ] **Step 10: Run the frontend suite and the E2E leg to verify they pass**

Run: `just test-frontend`
Expected: PASS, including catalog parity.
Run: `just test-e2e-file app/capabilities/settings/e2e/test_usage_e2e.py`
Expected: PASS.

- [ ] **Step 11: Commit**

```bash
git add app/kernel/llm/usage.py app/kernel/llm/router.py app/kernel/tests/test_llm_usage.py app/api/main.py web/lib/api/openapi.json web/lib/api/schema.d.ts app/capabilities/settings/web/usageQuery.ts app/capabilities/settings/web/UsagePage.tsx app/capabilities/settings/web/UsagePage.test.tsx app/capabilities/settings/web/routes.tsx app/capabilities/settings/web/i18n/en.json app/capabilities/settings/web/i18n/de.json app/capabilities/settings/web/i18n/fr.json web/components/SettingsHub.tsx i18n/en.json i18n/de.json i18n/fr.json app/capabilities/settings/e2e/test_usage_e2e.py
git commit -m "feat(settings): usage summary read and cost page (by task)" -m "User-visible: Settings gains a Usage page showing model-call totals and per-task spend for the last 7, 30 or 90 days or all time." --trailer "Assisted-by: OpenCode (<model>)"
```

(If `just generate` also rewrote paths under `web/lib/generated/`, add exactly those paths — confirm with `git status` before committing; `web/lib/api/client.ts` is hand-written and untouched.)

### Task 2: By-model grouping on the same endpoint and page section

**Why a separate task:** Task 1 ships a shippable seam (endpoint, page, E2E green). By-model grouping is independently rejectable — a reviewer can accept the by-task page and reject the second grouped query (payload size, scan cost) without touching Task 1's seam, and the owner can drop O3's model table while keeping the rest. That is the AGENTS seam test (`AGENTS.md:149-153`): one task per seam a reviewer could split, even though the files are shared.

**Files:**
- Modify: `app/kernel/llm/usage.py` (add `ModelUsage`, second grouped query inside `summarise`)
- Modify: `app/kernel/tests/test_llm_usage.py` (extend)
- Modify: `app/capabilities/settings/web/UsagePage.tsx` (by-model section)
- Modify: `app/capabilities/settings/web/UsagePage.test.tsx` (extend)
- Modify: `app/capabilities/settings/e2e/test_usage_e2e.py` (extend: model column asserted)
- Modify: `app/capabilities/settings/web/i18n/en.json`, `de.json`, `fr.json` (by-model headings from the design's copy table)
- Generate via `just generate` (committed): `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`, any changed `web/lib/generated/` paths

**Interfaces:**
- Consumes: Task 1's `summarise`, `UsageTotals`, route, `useUsageQuery`.
- Produces: `class ModelUsage(UsageTotals)` in `usage.py` adding `model: str` and `provider_kind: str`; `UsageSummary.by_model: list[ModelUsage]` (ordering `calls DESC`, `model ASC`, `provider_kind ASC`); totals unchanged (still summed from `by_task`, invariant intact). Page by-model columns: model, provider kind, calls, errors, input tokens, output tokens, cost, unpriced count.

- [ ] **Step 1: Extend the backend tests (red)**

Add `test_summary_by_model_groups_and_never_counts_another_user`: seed user A rows across two models under one task (one priced pair, one NULL-cost row) and a user-B row carrying user A's model string; assert two `by_model` groups with exact calls/cost/coverage, B absent, and `sum(by_model.calls) == totals.calls`.

- [ ] **Step 2: Run to verify failure**

Run: `just test-file app/kernel/tests/test_llm_usage.py`
Expected: FAIL — `by_model` missing from the payload.

- [ ] **Step 3: Implement the `by_model` group query in `summarise`; regenerate the client**

Same semantics as Task 1 (scope, period, NULL rules, coverage counts), grouped by `(model, provider_kind)`. Then `just generate` so the client type gains `by_model`; `just check-generated` clean.

- [ ] **Step 4: Run the backend tests to verify they pass**

Run: `just test-file app/kernel/tests/test_llm_usage.py`
Expected: PASS.

- [ ] **Step 5: Extend the frontend test (red)**

In `UsagePage.test.tsx`, assert the by-model section renders both seeded models with provider kinds and coverage marks. Run `just test-frontend`. Expected: FAIL — no by-model section yet.

- [ ] **Step 6: Implement the by-model section**

Add the table and the three locales' headings/keys from the design's copy table.

- [ ] **Step 7: Run the frontend suite; extend and run the E2E leg**

Run: `just test-frontend`
Expected: PASS.
Extend `test_usage_e2e.py`: after driving the fake model test, the by-model table shows the fake profile's model name. Run `just test-e2e-file app/capabilities/settings/e2e/test_usage_e2e.py`. Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add app/kernel/llm/usage.py app/kernel/tests/test_llm_usage.py app/capabilities/settings/web/UsagePage.tsx app/capabilities/settings/web/UsagePage.test.tsx app/capabilities/settings/web/i18n/en.json app/capabilities/settings/web/i18n/de.json app/capabilities/settings/web/i18n/fr.json app/capabilities/settings/e2e/test_usage_e2e.py web/lib/api/openapi.json web/lib/api/schema.d.ts
git commit -m "feat(settings): per-model spend in the usage summary" -m "User-visible: The Usage page also breaks model-call cost down by model and provider." --trailer "Assisted-by: OpenCode (<model>)"
```

(Add any `web/lib/generated/` paths `just generate` rewrote, per `git status`.)

### Task 3: Whole-branch verification and record correction

**Files:**
- Modify: `docs/features/INDEX.md` (STATS-002 `idea` → `live` at `:196` only — STATS-001 already became `live` upstream with the writing statistics page)
- Modify: `ROADMAP.md` (`:91-92` activity loose-door sentence; `:111-113` Phase-1 exit residue — mark the activity door closed; the writing statistics page exists, the Structure view remains the other loose door)
- Modify: `docs/superpowers/specs/2026-11-09-llm-usage-view-design.md` (Status line only: superseded by the 2026-12-12 design — one line, no rewrite of history)

This task is documentation-plus-verification only, deliberately separate from the product tasks: the ROADMAP loose-door edits widen the review surface beyond 2.8's product contract (justified by the stale-record goal and rule 6), so they land as their own `chore(docs)` commit a reviewer can accept or reject independently.

**Interfaces:**
- Consumes: Tasks 1–2 green on their own gates.
- Produces: the corrected inventory/roadmap sentences; no code change.

- [ ] **Step 1: Measurement gate for O5 (index)**

Seed a large audit slice in a throwaway test database — tens of thousands of `llm_calls` rows for one user with a second user's rows beside them (the design's seeded-slice shape) — and time `summarise(days=30)`; record the number in the task report. If 2.1 has landed by then with its `(user_id, run_id)`/`(user_id, job_id)` indexes (revising head `bed4cdecd2b1`), re-check the timing against them before concluding O5a (this re-check is unchanged by the NULL alignment). If the read is comfortably interactive (order of a second or less on this seeded volume), O5a stands and no migration is written. If not, stop and return to the owner with the measurement — the index becomes its own reviewed decision, not a silent addition.

- [ ] **Step 2: Run the full touched gates and read the output**

Run: `just check`, `just check-generated`, `just test-file app/kernel/tests/test_llm_usage.py`, `just test-frontend`, `just test-e2e settings`, `just build`, then `just verify` for the touched suites.
Expected: all green; any red is investigated at its root cause (a flake in scope blocks completion).

- [ ] **Step 3: Correct the records and commit**

Apply the three file edits above, then commit:

```bash
git add docs/features/INDEX.md ROADMAP.md docs/superpowers/specs/2026-11-09-llm-usage-view-design.md
git commit -m "chore(docs): record stats-and-cost surfaces in inventory and roadmap" --trailer "Assisted-by: OpenCode (<model>)"
```

- [ ] **Step 4: Whole-branch review handoff**

Dispatch the Lane-A whole-branch review against this plan and the design; address findings before any merge decision. No PR or merge is part of this planning step.

## Self-review notes

Spec coverage: goals → Task 1 (endpoint, by-task, page, E2E) and Task 2 (by-model); money semantics → Task 1 Steps 1–3 + Review Focus 1–2; scoping → Task 1 Step 1 tests; copy → the design's copy table, consumed in Task 1 Step 8 and Task 2 Step 6; records correction → Task 3 Step 3; index question → Task 3 Step 1 measurement gate (O5a). Non-goals are held by construction: no per-call route, no prompt text selected, no charts, no runs join. Type names are consistent across tasks (`UsageTotals` ← `TaskUsage`/`ModelUsage` ← `UsageSummary` ← `summarise` ← route ← `useUsageQuery`; TS mirror `UsageDaysFilter` defined in Task 1's Interfaces). Every step is one checkable action with its own red/green run where a test drives it.