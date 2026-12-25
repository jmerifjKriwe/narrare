# LLM usage privacy: anonymous aggregates, run snapshots, and book-deletion cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove book-related AI texts and per-call call data, keep only anonymous daily usage sums, preserve per-run usage as a snapshot, keep a slim safe failure mark, delete a book's AI job rows with the book, and document retention and external backup limits.

**Architecture:** Replace `llm_calls` with two kernel tables — `llm_usage_daily` (anonymous daily buckets keyed by user, UTC day, task, provider kind, model) and `llm_attempt_keys` (opaque attempt UUID + owner + time, 30-day idempotency ledger) — plus six usage snapshot columns on `analysis_runs` and two safe failure-mark columns on `provider_profiles`. The one durable writer `book_attempt` books every attempt in a short transaction; `audited_stream` and `ask_structured` callers keep 07's attempt ids and `max_tokens` threading. One Alembic data migration backfills snapshots and profile marks, moves legacy `llm_calls` into buckets, deletes orphan book jobs and drops `llm_calls`. `delete_novel` deletes the book's job rows in the same transaction.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy async, PostgreSQL + Alembic, React/Vite/TanStack Query/Tailwind, Playwright E2E, pytest.

**Spec:** [LLM usage privacy design](../specs/2026-12-24-llm-usage-privacy-design.md)

## Global Constraints

Read `AGENTS.md` and `docs/_shared/CONSTRAINTS.md` before the first edit. This is a **Lane A** change: one implementer and one reviewer per task, one whole-branch review, a new E2E leg. Implementation starts only after PR #1542 (finding 07, `fix/07-output-limit-per-attempt`, commit `f541f124f7`) is merged to `main`; do not stack on an unmerged #1542. If it is still open when implementation starts, the coordinator reports to the lead and stops.

Keep 07's behaviour: `max_tokens` on every real call, attempt UUID generated before every provider attempt, failed/retrying attempts counted individually, missing tokens NULL. Use user-scoped access everywhere (rule 4); no prompt/response/error text, book/run/job/profile/prompt-key reference may enter the bucket, ledger or snapshot. No new registry, provider, retry, streaming or background-job infrastructure. Conventional commits; `--no-verify` and force push forbidden; nothing committed before review is green; every agent commit ends with `Assisted-by: OpenCode (<model>)`; user-facing docs commit type `docs` carries a real `User-visible:` line; hidden/internal commits use a hidden type (see AGENTS.md Git section). Regenerate generated files (`web/lib/api/schema.d.ts`) with `just generate`, never by hand. Keep every i18n catalog sorted and key-identical across en/de/fr.

## Review Focus

- No text, book, run, job, profile or prompt-key column/value survives anywhere in the new accounting; the only per-attempt row is the opaque `llm_attempt_keys` entry (no task/model/status/cost) with 30-day pruning.
- Duplicate `book_attempt` with the same `attempt_id` increments buckets and the profile mark once; failed/retrying attempts count individually; unknown tokens/cost stay distinguishable from zero in both buckets and snapshots.
- Migration is one transaction, handles an empty database, a populated database and re-run/idempotency; models-vs-history diff is empty; downgrade refuses with the dump path documented.
- `delete_novel` deletes its jobs rows in the same transaction and leaves other books and anonymous totals intact; 404 leaves jobs untouched.
- `UsageSummary` shape and route stay unchanged; only the documented UTC-day period granularity changes. `RunDetailRead` has no `calls`; `RunHistory.tsx` renders the snapshot and unknown values as unrecorded.
- Settings failure mark reads only `provider_profiles.last_error_code/at` with closed `ErrorCode` values; no raw text.
- `docs/user/install.md` has the retention/deletion/external-backup section; README, user guide and SECURITY.md cross-reference it; the v3 reset-undo rule is a contract note only, no invented feature.
- E2E: updated usage/run/knowledge legs plus the new book-deletion/data-absence leg run green; tests named in the plan's affected list pass.

---

### Task 1: Replace per-call AI audit with anonymous usage, run snapshot, slim failure mark and book-job cleanup

**Files:**

- Kernel LLM (registered architecture-session paths): `app/kernel/llm/models.py`,
  `app/kernel/llm/audit.py`, `app/kernel/llm/usage.py`,
  `app/kernel/llm/structured.py` (and `app/kernel/llm/router.py` docstring
  check, contract unchanged).
- Migration and schema tests: new
  `app/kernel/db/migrations/versions/<rev>_llm_usage_privacy.py` (revision
  placeholder `b7e4c1a9f203`, down_revision `dd4b8de714ac` or then-current
  head), `app/kernel/db/tests/test_migrations.py` (update old `llm_calls`
  index pins), new migration test module under `app/kernel/db/tests/`.
- Knowledge: `app/capabilities/knowledge/models.py` snapshot columns; `evidence.py` (`finish_run`),
  `extraction.py`, `consistency.py`, `repository.py`, `runs.py`,
  `schemas.py`, `jobs.py` docstring.
- Settings: `app/capabilities/settings/models_crud.py`,
  `model_types.py` docstrings; settings tests.
- Writing/chat/prompts call sites from design section 4.2:
  `app/capabilities/writing/novels.py` (`delete_novel`),
  `proposals.py`, `continuation_routes.py`,
  `app/capabilities/chat/turns.py`, `freechat.py`, `router.py`,
  `interviews.py`, `app/capabilities/prompts/router.py`.
- Frontend: `app/capabilities/knowledge/web/RunHistory.tsx`,
  `KnowledgeDock.test.tsx`, `app/capabilities/knowledge/web/i18n/{en,de,fr}.json`,
  regenerated `web/lib/api/schema.d.ts`.
- Tests and E2E: kernel `test_llm_audit.py`, `test_llm_usage.py`,
  `test_llm_profiles.py`, `test_llm_resolution.py`, `test_llm_provision.py`,
  `test_structured.py`; knowledge `test_runs.py`, `test_extraction.py`,
  `test_consistency.py`, `test_evidence.py`, `test_evidence_e2e.py`,
  `test_knowledge_flow_e2e.py`, `test_runs_history_e2e.py` and new
  `app/capabilities/knowledge/e2e/test_book_ai_data_deletion_e2e.py`;
  settings `test_usage_e2e.py`, `test_models.py`; writing
  `test_novel_management.py`, `test_continuation.py`,
  `test_proposals.py`, `test_prompts_writing.py`,
  `test_continuation_e2e.py`, `test_series_e2e.py`; prompts
  `test_prompts_preview_live.py`.

**Interfaces:** Final names: `LlmUsageDaily` (`llm_usage_daily`),
`LlmAttemptKey` (`llm_attempt_keys`), `book_attempt(*, attempt_id, user_id,
task_key, provider_kind, model, latency_ms, status, error_code=None,
input_tokens=None, output_tokens=None, profile_id=None, base_url=None,
kind=None, info=None) -> None`, `audited_stream(resolved, request, *,
user_id, task_key)`, slim `AuditedCall(attempt_id, latency_ms, usage,
parse_error, failure)`, `AnalysisRun.usage_calls/usage_errors/
usage_input_tokens/usage_output_tokens/usage_cost_usd/usage_latency_ms`,
`ProviderProfile.last_error_code/last_error_at`, `finish_run(session, run,
outcome, *, usage: RunUsageSnapshot)`, `RunUsageAccumulator` /
`RunUsageSnapshot` / `AttemptUsage` in knowledge usage_snapshot,
`attempt_cost` in kernel usage,
`UsageSummary` unchanged, `RunDetailRead` without `calls` (remove
`RunCallRead`).

- [ ] **Step 1 — Red proofs (before production edits).** Run the current
  failing/old tests to establish the baseline that the new contract breaks:
  `just test-file app/kernel/tests/test_llm_audit.py`,
  `just test-file app/kernel/tests/test_llm_usage.py`,
  `just test-file app/capabilities/knowledge/tests/test_runs.py`. Add/rewrite
  the failing pins first: new bucket/ledger column sets (no text or subject
  columns), duplicate-attempt idempotency, failed-attempt counting, unknown
  token/cost NULL-vs-zero rules, run snapshot strictness, profile mark
  newest-call rules, `delete_novel` job deletion + 404 no-op + other-book
  intactness. Record output before production edits.
- [ ] **Step 2 — Schema and models.** In `app/kernel/llm/models.py` remove
  `LlmCall`; add `LlmUsageDaily` and `LlmAttemptKey` exactly as design
  sections 3.1/3.2; add `ProviderProfile.last_error_code` (String(40), NULL)
  and `last_error_at` (DateTime timezone, NULL). Add the six snapshot columns
  to `AnalysisRun` in `app/capabilities/knowledge/models.py`. Keep models
  and migration in the same commit so the models-vs-history gate matches.
- [ ] **Step 3 — Alembic data migration.** Create the revision (design
  section 7) with DDL step 1, batched run-snapshot backfill step 2, profile
  mark backfill step 3, batched CTE delete/aggregate/upsert step 4, orphan
  book-job cleanup step 5, drop `llm_calls` step 6, `downgrade()` raising
  RuntimeError per ADR-103. Keep everything in the upgrade transaction; factor
  the data-move statement so the idempotency test can run it twice on an empty
  table. Add migration tests on an empty and a populated database (including
  old `llm_calls` prompts/answers absent from every surviving table, old
  summary/totals equality, old strict run-usage equality, profile mark cases,
  orphan vs existing book jobs, one head, models diff empty, downgrade
  refusal, re-run no-op). Update old `test_migrations.py` pins that name
  `llm_calls` indexes.
- [ ] **Step 4 — Writer and accumulator.** Rewrite
  `app/kernel/llm/audit.py`: `book_attempt` with the section 3.2
  transaction (ledger insert `ON CONFLICT DO NOTHING RETURNING`; skip on
  duplicate; bucket upsert additive; profile mark timestamp-guarded update;
  prune keys older than `ATTEMPT_KEY_RETENTION_DAYS = 30`; shield; log and
  swallow failures under `task_key`). Remove `record_call`, `book_call`,
  `CAP`, `_capped`, text fields; make `audited_stream` slim and
  idempotent per attempt. Slim `AuditedCall` in
  `app/kernel/llm/structured.py` (remove prompt/answer/failure_text; keep
  attempt_id/failure/parse_error/usage/latency_ms and 07's `max_tokens`
  threading). Add `AttemptUsage`, `RunUsageSnapshot`,
  `RunUsageAccumulator` in `app/capabilities/knowledge/usage_snapshot.py`
  and shared `attempt_cost` in `app/kernel/llm/usage.py`. Update every call site from design section 4.2
  to book with safe facts only and, in knowledge handlers, accumulate run
  usage.
- [ ] **Step 5 — Readers, settings mark, snapshots.** Rewrite
  `summarise` over `llm_usage_daily` with the section 3.1/5 NULL rules,
  grouping sets, ordering and totals rounding; days window UTC-day granular.
  Remove `LlmCallRepository`. In knowledge, replace repository per-call usage
  reads with snapshot fields; `finish_run` writes snapshot with outcome;
  `runs.py` builds `UsageRead` from snapshot; remove `RunCallRead` and
  `RunDetailRead.calls`. In settings `models_crud.states/state` read
  `ProviderProfile.last_error_code/last_error_at` directly; delete
  `_last_failure`. Update `RunHistory.tsx` (drop calls list), knowledge
  i18n catalogs, frontend fixtures, and regenerate `web/lib/api/schema.d.ts`
  via `just generate`.
- [ ] **Step 6 — Book deletion.** In `delete_novel` verify ownership, capture
  chapter ids, delete the user's `Job` rows matching payload `novel_id = id`
  or `chapter_id` in those ids, delete the novel and commit once (design 6.1).
  Assert 404 leaves jobs untouched, other book's jobs intact, deleted book has
  no job row.
- [ ] **Step 7 — Tests and E2E.** Rewrite/update the affected unit/integration
  tests named in the Files list so they assert the new buckets, snapshot,
  profile mark, migration cleanup and deletion rather than `llm_calls` text
  rows. Add the new E2E leg
  `app/capabilities/knowledge/e2e/test_book_ai_data_deletion_e2e.py`: two
  seeded books with AI runs, delete book A through the real shelf UI, then
  assert `llm_calls` absent, no book-A jobs/runs remain, book B run snapshot
  and jobs intact, anonymous bucket totals unchanged and UsagePage renders
  them; no prompt/answer text appears in page or surviving tables. Update
  `test_usage_e2e.py`, `test_runs_history_e2e.py`,
  `test_knowledge_flow_e2e.py`, `test_evidence_e2e.py`,
  `test_continuation_e2e.py`, `test_series_e2e.py` expectations to the
  snapshot/bucket contract (remove `calls` array and stored-text
  assertions).
- [ ] **Step 8 — Gates.** Run and read:
  - `just test-file app/kernel/tests/test_llm_audit.py`
  - `just test-file app/kernel/tests/test_llm_usage.py`
  - `just test-file app/kernel/tests/test_llm_profiles.py`
  - `just test-file app/kernel/tests/test_llm_resolution.py`
  - `just test-file app/kernel/db/tests/test_migrations.py`
  - `just test-file app/capabilities/knowledge/tests/test_runs.py`
  - `just test-file app/capabilities/knowledge/tests/test_extraction.py`
  - `just test-file app/capabilities/knowledge/tests/test_consistency.py`
  - `just test-file app/capabilities/knowledge/tests/test_evidence.py`
  - `just test-file app/capabilities/settings/tests/test_models.py`
  - `just test-file app/capabilities/writing/tests/test_novel_management.py`
  - `just test-file app/capabilities/prompts/tests/test_prompts_preview_live.py`
  - `just test-frontend-changed` (and the affected web tests)
  - `just test-e2e-local app/capabilities/settings/e2e/test_usage_e2e.py app/capabilities/knowledge/e2e/test_runs_history_e2e.py app/capabilities/knowledge/e2e/test_book_ai_data_deletion_e2e.py`
    (bounded five-minute proof; run the other affected E2E suites through the
    normal PR/verify path if they exceed the bounded budget)
  - `just test-docs`
  - `heavy-slot run "llm usage privacy" -- just check`
- [ ] **Step 9 — Review and commit.** Independent reviewer on the whole diff;
  then commit code/schema/migration/tests/E2E as one conventional commit,
  e.g. `fix(llm): keep only anonymous usage sums and clean book AI data`,
  with a real `User-visible:` line naming the observable change (book deletion
  removes its AI job rows; run detail shows the run usage summary; external
  copies documented), and
  `Assisted-by: OpenCode (<model>)` trailer.

---

### Task 2: Document retention, deletion, and the limits of external backups

This is a separate small documentation commit in the same PR (code commit
lands Task 1 first; docs commit follows once the code review is green, or both
commits are reviewed together per the coordinator's dispatch). No production
code changes.

**Files:** `docs/user/install.md`, `README.md`, `docs/user/guide.md`,
`SECURITY.md`.

**Interfaces:** None (documentation only). Heading in `docs/user/install.md`:
`### Retention, deletion, and the limits of backups` under `## Backups`,
anchor `#retention-deletion-and-the-limits-of-backups`. Cross-references from
README `## Why local`, guide `## Providers, models, and output profiles`,
SECURITY `## Threat model`; all relative links resolve.

- [ ] **Step 1 — Install section.** Add the subsection with the exact meaning
  of design section 10: what AI data is stored (anonymous daily usage buckets,
  per-run snapshot, safe profile failure code/time; no prompt/response/error
  text or per-call logs), retention periods (usage totals until
  deletion/install removal; attempt keys 30 days; run snapshot with the book;
  profile mark until replaced/cleared), book-deletion scope (book content, AI
  runs, job rows in one transaction; anonymous totals and other books stay),
  and external limits (pre-upgrade automatic dumps in `/backups`, daily dumps
  and off-host copies/snapshots, stdout/stderr logs captured by the container
  runtime/operator; app writes no log files and rotates none; restoring an old
  dump revives deleted data; upgrade aggregates legacy per-call rows and
  deletes them while the pre-upgrade dump keeps the old copy until rotated;
  cloud providers' own retention; future reset-undo follows the book-deletion
  rule).
- [ ] **Step 2 — Cross-references.** Add the concise sentence/paragraph and
  link to the new section in `README.md` (`## Why local`),
  `docs/user/guide.md` (`## Providers, models, and output profiles`) and
  `SECURITY.md` (`## Threat model` residual-copies bullet), each relative link
  resolving from its own file.
- [ ] **Step 3 — Gates.** `just test-docs` (documentation gate; relative links
  and documented trees) and read the full output. If the docs-only branch rule
  applies after merge, a documentation-only change may be pushed directly, but
  this commit rides the same Lane A PR as Task 1.
- [ ] **Step 4 — Review and commit.** Reviewer checks wording against design
  section 10 (no promise of reset undo, no claim that backups are reachable);
  commit as `docs(user): document AI data retention and external backups`
  with a real `User-visible:` line and
  `Assisted-by: OpenCode (<model>)` trailer.

---

## Notes for the coordinator

- PR title is plain language, not conventional: e.g. "Keep only anonymous AI
  usage data and clean book-related AI records" (no phase/wave/T-number).
- #1542 gate: implementation starts from `main` only after PR #1542 merges.
  If #1542 is still open when implementation is dispatched, report to the lead
  and do not start; do not stack 05 on an unmerged base.
- Registered architecture-session paths forwarded from the design:
  `app/kernel/llm/usage.py`, `app/kernel/llm/models.py`,
  `app/kernel/llm/audit.py` (and unchanged route contract
  `app/kernel/llm/router.py`); lock order with 07 recorded in design
  section 4.3.
