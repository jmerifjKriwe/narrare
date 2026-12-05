# Evidence and run foundation — PR 1 and PR 2 (Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every completed consistency check leaves one durable `AnalysisRun` naming the exact scene versions it read, the prompt, schema and model configuration it ran under; a later check can quote the passages it rests on as `EvidenceSpan`s resolved against those versions, with a state that never moves silently.

**Architecture:** Knowledge owns five tables — `source_versions`, `analysis_runs`, `run_sources`, `evidence_spans`, `finding_evidence` — in `app/capabilities/knowledge/models.py`; the kernel holds only the table-free pure functions (`content_hash`, `resolve_quote`, the fingerprints, `prompt_fingerprint`) in `app/kernel/evidence/` and `app/kernel/prompts/fingerprint.py`. Knowledge's `app/capabilities/knowledge/evidence.py` is the only writer of `source_versions`, `analysis_runs`, `run_sources` and `evidence_spans`; knowledge's repository layer writes `finding_evidence` and `consistency_findings.run_id` at filing (design §8.2). The lane keeps its claim/retry/outcome machinery; a run is the job's domain shape, one run per job at most, idempotent on re-run. Two additive revisions, one per PR.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy 2 async, Alembic, PostgreSQL 18 + pgvector, pytest + pytest-asyncio, Playwright; Vite + React + TanStack.

**Spec:** `docs/superpowers/specs/2026-12-01-evidence-run-foundation-design.md`, landed by the specification PR **#1190** (branch `openchamber/evidence-run-foundation-spec`) — owner-approved 2026-12-03 with Q1–Q7 answered (§15). #1190 stays as it is: it carries the design, the four rules in `docs/_shared/CONSTRAINTS.md`, the ADR-105 record and the status lines. This plan's preflight moves this plan and amends the landed design with the two counters and the §12 provenance, dated; the way-A file is outside the repository and was corrected locally by the specification session (line 4: "Decided by the owner on 2026-12-01; confirmed 2026-12-03."), so no PR touches it.

## Global Constraints

- **Owner decisions of 2026-12-03.** Q1: `content_hash` is over the stored text, byte for byte (today's `body_version`). Q2: a scene's versions survive the scene's deletion and go with the novel; `source_versions.scene_id` is a value, no FK. Q3: all four rules of design §14 are in force since 2026-12-03, in the cuts that section gives them. Q4: server-side only; no card, no UI, no Stitch round. Q5: PR 1 first; PR 2 only after the formatting wave's second commit (the kernel reader). Q6/D1: the five tables are knowledge's; the kernel keeps the pure functions. Q7: way A was decided 2026-12-01; way A adds the six tables to knowledge later and changes nothing for this wave.
- **The four rules in this wave.** Rule 1 gets **no accept gate** here: the only model-driven accept path (the extraction's suggestions) has no quote and would refuse every suggestion; rule 1 binds from the kanon block, which converts that path and classifies the stock (design §14). Rule 2 is enforced by `start_run`'s typed arguments, so every provider run of this wave records prompt and schema. Rules 3 and 4 bind from the blocks that take a model or method decision; this wave takes none (design §14).
- **Input version is the stored text.** `SceneSource.body` is `scene.body` as the job read it — stored bytes, markers included; `content_hash == body_version` by construction (Q1). The prompt is a *reading*, not the version: in PR 1 `prose_by_chapter` projects through `project_text(..., SCENE_PROFILE_ID)` (`app/capabilities/knowledge/jobs.py:290-318` at the test stand); after G0 the formatting wave makes that join read `N`. That rendered prompt is audited in `llm_calls.prompt_text`, so the projection is reproducible without being the version's content.
- **Design record.** Specification PR **#1190** lands the design, the four rules and the ADR record as they are. PR 1's preflight then amends the landed design, dated: §9.2 and §10.3 gain the two outcome counters, §12 records that design and rules came with #1190 and plan and run record with PR 1. The way-A record is outside the repository and was corrected locally; no PR touches it.
- **Test stand: `narrare/main` `c48bf4b8b` (the review's tree; 30 commits after `318e2db74`).** Every `path:line` below was re-read there. `main` moves; re-read a cited range when `git log` shows it moved, and never work from a stale checkout.
- **Lane A** (AGENTS.md:112-115): design, plan, one implementer and one reviewer per task, one whole-branch review, a new E2E leg. **A task is a seam** (AGENTS.md:160-164): the run record is one seam, the evidence is the other; each lands with its code, its tests and its leg. Nothing is committed before the task's review is green.
- **Commits.** Conventional; agent commits end with `git commit --trailer "Assisted-by: OpenCode (<model>)"`; author and committer stay the human. `--no-verify` and force push are forbidden. `chore(evidence)` (commit 2) and `chore(docs)` (commit 1) are hidden types and carry no `User-visible:` line; `feat(knowledge)` (commit 3) carries the one exact line given in Task 2.
- **Schema (ADR-103).** Two additive revisions, one per PR: new tables, nullable columns, no data move; the model change and its reviewed revision are one commit. **`downgrade()` raises** with the dump hint — the history never runs destructive DDL downward (`CONTRIBUTING.md:162-163`, ADR-103:197-199, the baseline and every revision). No `CheckConstraint`: closed vocabularies are short tuples in code (`RESOLUTIONS`). `just test-file app/kernel/db/tests/test_migrations.py` covers the four revision gates.
- **No new route, no new endpoint, no UI.** The existing `GET /api/knowledge/novels/{novel_id}/findings` gains response fields, and so do the existing `POST .../acknowledge` and `POST .../dismiss` answers (all three carry `FindingRead`); `just generate` rides every commit that changes it. The dock ignores the new fields.
- **Rule 4:** every new row carries `user_id`; every read goes through the owner's scope. **The import boundary (CONSTRAINTS rule 1):** knowledge imports kernel; kernel imports no capability. **Rule 3:** all materialisation, re-check and composition happen in the job's transaction or a read, never as a request side effect.
- **Commands:** `just check` · `just test-file <path>` · `just test-e2e-file <path>` · `just test-e2e knowledge` · `just generate` · `just check-generated` · frontend units with `CI=true pnpm --dir web exec vitest run ../app/capabilities/<cap>/web` (from the repo root; the `@shell` alias needs the web package's directory) · once per PR, before its whole-branch review, `CI=true just verify all`.
- **E2E and the full gate.** One E2E stack at a time: never run two `just test-e2e*` invocations concurrently, including another session's. `just verify all` runs `just test-e2e all` with the standard worker count, so run it alone on the 9-GB machine. Both PRs touch `app/kernel/`, which `scripts/affected.py` treats as shared, so `just verify` resolves every suite and coincides with `just verify all`. The knowledge suite's own `de-DE` contexts and `DATABASE` are used (`app/capabilities/knowledge/e2e/conftest.py:38`). The fake serves at the provider boundary; if the way-C PR 1 is on `main`, the suite environment already sets `NARRE_ALLOW_FAKE=1` — neither task adds a switch of its own.
- **After a review fix, rerun only the gate that covers the fix** (its test file, the E2E file, or `just check`); do not rerun `just verify all` for a local fix.
- **Existing stock:** findings filed before this wave keep `run_id = NULL` and read `evidence: []`; `llm_calls` rows before this wave keep `job_id`/`run_id` NULL. Nothing is backfilled.
- **Not in these PRs:** the extraction job on versions/quotes, any accept gate, document versions, a runs read endpoint, a card that shows quotes, TipTap anchors, gold sets.

## Review Focus

1. **An override saved before PR 2 asks for `{summary, detail}`; its answers must keep filing findings.** A missing `quotes` key offers no evidence and is not a failure. Pinned in Task 2, Step 3 (`test_an_answer_without_quotes_files_its_finding`, and the job-level `test_an_old_override_answer_still_files_its_finding`).
2. **One malformed quote must not discard the analysis.** A blank, non-string or over-`MAX_QUOTE_LENGTH` quote is dropped from its finding and counted, never raised. Pinned in Task 2, Step 3 (`test_a_malformed_quote_is_dropped_and_counted_not_the_finding`, and the job-level `test_a_malformed_quote_drops_only_itself_in_the_job`).
3. **A re-run after the outcome write died must not make a second provider pass or a second run.** Pinned in Task 1, Step 3 (`test_a_rerun_after_a_dead_outcome_write_makes_one_run_and_one_call`).
4. **A scene that goes A → B → A re-checks against A again and reads `current`, with no new version.** Pinned in Task 2, Step 2 (`test_a_scene_that_returns_to_an_earlier_text_is_current_again`).
5. **A repeated quote creates no evidence rather than wrong evidence.** The first scene in reading order that resolves it uniquely wins; still ambiguous is `Ambiguous`, never a "best" hit. Pinned in Task 2, Steps 1 and 4 (`test_a_repeated_quote_without_context_is_ambiguous`, E2E step 6).

---

## Preflight — commit 1: the plan and the design's dated amendment (not a seam)

The record has no surface, no retired code and no leg, so it is not a task (design §12). **PR #1190** (`openchamber/evidence-run-foundation-spec`) stays as it is: it lands the design, `docs/_shared/CONSTRAINTS.md` with the four rules, the ADR-105 record — the block at `:136-147` at the test stand, including its "Until a rule is approved … not in force" line — and the dated status lines. This preflight runs on a branch based on `main` after #1190 has merged: it moves the plan and amends the landed design with the two counters and the §12 provenance. The way-A record lies outside the repository and was corrected locally by the specification session (line 4: "Decided by the owner on 2026-12-01; confirmed 2026-12-03."); no PR touches it.

- [ ] **Step 1: Move this plan, never copy it**

```bash
mv /home/kiesow/.opencode/plan/2026-12-03-evidence-run-foundation-plan.md docs/superpowers/plans/
git add docs/superpowers/plans/2026-12-03-evidence-run-foundation-plan.md
```

`git mv` cannot rename across the plan directory and the worktree; `mv` plus `git add` is the move. If the plan already sits in `docs/superpowers/plans/`, this step is done; the plan commit stays either way.

- [ ] **Step 2: Amend the landed design, dated**

File: `docs/superpowers/specs/2026-12-01-evidence-run-foundation-design.md`.

- **§9.2**, where the outcome gains `run_id` and `unresolved_quotes`: `unresolved_quotes` is **every quote that created no evidence**, deduplicated-skipped quotes included (the literal reading); add `deduplicated_quotes` as the count of well-formed quotes on the findings the summary dedup skipped. Give both formulas: `unresolved_quotes = dropped_quotes + offered well-formed quotes − spans written`; `deduplicated_quotes = well-formed quotes on skipped findings`.
- **§10.3**: name both counters and the tests that pin them (the outcome test, the separate dedup-counter test, the job-level malformed-quote test and the old-override test).
- **§12**: correct the provenance: the design and the four rules came with specification PR **#1190**; commit 1 becomes this preflight (plan move plus this dated amendment) and commit 2 the run record, both in PR 1. The evidence seam stays commit 3.
- Mark the amendment **"amended 2026-12-03 with the plan"** at §9.2, §12 and the status header, so the record says when and why it moved.

`#1190` itself is not edited. The sentence in Review 2 that the two outcome counters are the literal design split becomes true by this step.

- [ ] **Step 3: Gate and commit**

Run: `just test-docs` and `just check`. Expected: PASS (prose-only static checks).

```bash
git add docs/superpowers/specs/2026-12-01-evidence-run-foundation-design.md
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(docs): record the evidence and run foundation plan

The design record gains the two outcome counters (§9.2, §10.3) and the
provenance split (§12): the design and the four rules came with #1190, the
plan and the run record with PR 1. Amended 2026-12-03 with the plan."
```

---

## Task 1: PR 1 — the run record (commit 2)

**Files:**
- Create: `app/kernel/evidence/__init__.py`, `app/kernel/evidence/hashing.py`
- Create: `app/kernel/prompts/fingerprint.py`; Modify: `app/kernel/prompts/__init__.py`
- Create: `app/capabilities/knowledge/models.py`
- Create: `app/capabilities/knowledge/evidence.py`
- Create: `app/kernel/db/migrations/versions/<id>_add_the_evidence_run_foundation.py`
- Modify: `app/kernel/contracts/knowledge.py:158-178` (`ConsistencyFinding.run_id`)
- Modify: `app/kernel/llm/models.py:221-269` (`LlmCall.job_id`, `.run_id`)
- Modify: `app/kernel/llm/audit.py:46-112` (`record_call`)
- Modify: `app/capabilities/knowledge/jobs.py:449-566` (the check: scene rows, materialise, run, audit links, `run_id`); `:375-392` (the extraction audit gains `job_id`); rely on `prose_by_chapter` at `:290-318`
- Modify: `app/capabilities/knowledge/repository.py:466-501` (`create_many` takes `run_id`)
- Modify: `app/capabilities/knowledge/schemas.py:230-238` (`FindingRead.run_id`)
- Modify: `app/capabilities/writing/service.py:4,146-151` (`body_version` delegates)
- Modify: `app/capabilities/knowledge/web/KnowledgeDock.test.tsx:91-101` (the `Finding` fixture gains `run_id: null`; the generated type makes it required)
- Test: `app/kernel/tests/test_evidence.py` (new), `app/capabilities/knowledge/tests/test_evidence.py` (new), `app/capabilities/knowledge/tests/test_consistency.py`, `app/capabilities/writing/tests/test_scenes.py:277-330`
- E2E: `app/capabilities/knowledge/e2e/test_evidence_e2e.py` (new), steps 1–2

**Interfaces:**
- Consumes: nothing new; `Scene`, `Novel`, `Chapter`, `Job`, `ResolvedProvider`.
- Produces (Task 2 relies on all of these):
  - `app.kernel.evidence.content_hash(text: str) -> str`
  - `app.kernel.evidence.schema_fingerprint(schema: Mapping[str, object]) -> str`
  - `app.kernel.evidence.model_configuration(resolved: ResolvedProvider) -> dict[str, object]`
  - `app.kernel.evidence.configuration_hash(resolved: ResolvedProvider) -> str`
  - `app.kernel.prompts.prompt_fingerprint(session, user_id: UUID, key: str, novel_id: UUID | None) -> str` (async)
  - `SourceVersion`, `AnalysisRun`, `RunSource` (`app/capabilities/knowledge/models.py`)
  - `SceneSource(novel_id, scene_id, body)` and `PromptIdentity(key, fingerprint)` (NamedTuples in `evidence.py`)
  - `async materialise_scenes(session, user_id, sources: Sequence[SceneSource]) -> Sequence[SourceVersion]`
  - `async start_run(session, user_id, *, job: Job | None, analysis: str, novel_id: UUID | None, versions: Sequence[SourceVersion], prompt: PromptIdentity | None, schema: Mapping[str, object], resolved: ResolvedProvider | None) -> AnalysisRun`
  - `async run_for_job(session, user_id, job_id: UUID) -> AnalysisRun | None`
  - `async finish_run(session, run: AnalysisRun, outcome: dict[str, object]) -> None`
  - `record_call(..., job_id: UUID | None = None, run_id: UUID | None = None)`; `LlmCall.job_id`, `LlmCall.run_id`
  - `FindingRead.run_id: UUID | None`; `body_version(body)` == `content_hash(body)`

- [ ] **Step 1: Write the failing kernel tests**

`app/kernel/tests/test_evidence.py`:

```python
from hashlib import sha256

import pytest

from app.kernel.evidence import configuration_hash, content_hash, model_configuration, schema_fingerprint
from app.kernel.evidence.hashing import _sha256_json
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.resolution import ResolvedProvider


def _resolved(**changes: object) -> ResolvedProvider:
    fields = dict(
        provider=FakeProvider(), profile_id=None, kind="fake", model="fake",
        context_window=None, max_output_tokens=None, temperature=0.2,
        request_timeout=30.0, base_url="http://localhost:11434", api_key="sk-test",
        output_profile="balanced", resolved_output_tokens=4096,
    )
    return ResolvedProvider(**{**fields, **changes})


def test_the_content_hash_is_the_stored_texts_sha256() -> None:
    assert content_hash("Mira ist 34.") == sha256("Mira ist 34.".encode("utf-8")).hexdigest()


def test_the_content_hash_keeps_whitespace_and_markers() -> None:
    assert content_hash("a\n b") != content_hash("a b")
    assert content_hash("*Mira*") != content_hash("Mira")
    assert content_hash("ä") != content_hash("a")


def test_the_schema_fingerprint_is_canonical_and_change_sensitive() -> None:
    base = {"type": "object", "properties": {"items": {"type": "array"}}}
    assert schema_fingerprint(base) == schema_fingerprint({"properties": base["properties"], "type": "object"})
    assert schema_fingerprint(base) != schema_fingerprint({**base, "required": ["items"]})


def test_the_configuration_hash_changes_with_the_temperature() -> None:
    assert configuration_hash(_resolved(temperature=0.0)) != configuration_hash(_resolved(temperature=0.7))


def test_the_configuration_hash_ignores_the_endpoint_and_the_key() -> None:
    first = _resolved(base_url="http://one", api_key="a")
    second = _resolved(base_url="http://two", api_key="b")
    assert configuration_hash(first) == configuration_hash(second)


def test_the_configuration_hash_changes_with_the_output_ceiling() -> None:
    assert configuration_hash(_resolved(resolved_output_tokens=4096)) != configuration_hash(
        _resolved(resolved_output_tokens=8192)
    )


def test_the_model_configuration_is_the_one_shaping_source() -> None:
    resolved = _resolved(temperature=0.2)
    config = model_configuration(resolved)
    assert config["kind"] == "fake" and config["model"] == "fake"
    assert config["temperature"] == 0.2
    assert "base_url" not in config and "api_key" not in config
    assert configuration_hash(resolved) == _sha256_json(model_configuration(resolved))
```

- [ ] **Step 2: Write the failing knowledge writer tests**

`app/capabilities/knowledge/tests/test_evidence.py` uses `Session` and `LOCAL_USER_ID` as the suite does (no new conftest). Seed a `Novel` per test:

```python
from uuid import uuid4

from sqlalchemy import func, select

from app.capabilities.knowledge.evidence import (
    PromptIdentity, SceneSource, finish_run, materialise_scenes, run_for_job, start_run,
)
from app.capabilities.knowledge.models import AnalysisRun, RunSource, SourceVersion
from app.capabilities.knowledge.prompts import CONSISTENCY_KEY
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Job, Novel
from app.kernel.db.session import Session
from app.kernel.evidence import content_hash, model_configuration


async def test_materialise_answers_one_row_for_one_content() -> None:
    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Buch")
        session.add(novel)
        await session.flush()
        source = SceneSource(novel.id, uuid4(), "Mira ist 34.")
        [version] = await materialise_scenes(session, LOCAL_USER_ID, [source])
        await session.commit()
        assert version.content_hash == content_hash("Mira ist 34.")
        assert version.char_count == len("Mira ist 34.")
        assert version.text == "Mira ist 34."
```

Also pin, each with its own name:
- `test_the_same_content_answers_the_same_row` — second call with the same `SceneSource` returns the same `id`; one row.
- `test_changed_content_adds_a_row` — two rows, two hashes, both cite the scene id, the second is the newest.
- `test_a_rolled_back_transaction_leaves_no_version` — materialise, `rollback()`, then count is 0.
- `test_scenes_are_materialised_in_input_order` — three sources, returned ids in that order (Task 2 maps them back by position).
- `test_start_run_writes_the_run_and_its_sources` — one `AnalysisRun` with `job_id`, `analysis`, `prompt_key`, `prompt_version`, `schema_version`, `provider_kind`, `model`, `model_config`, `model_config_hash`, `model_revision is None`; `model_config == model_configuration(resolved)`; two `RunSource` rows.
- `test_a_deterministic_run_records_its_schema_and_leaves_the_prompt_fields_null` — `resolved=None, prompt=None, schema=<dict>` succeeds: `schema_version` is set, `job_id` is the lane's, and `prompt_key`, `prompt_version`, `provider_kind`, `model`, `model_revision`, `model_config`, `model_config_hash` are all NULL.
- `test_a_second_run_for_one_job_is_refused` — second `start_run` with the same job raises `IntegrityError` on flush.
- `test_a_provider_run_without_a_prompt_is_refused` — `start_run(..., prompt=None, resolved=<ResolvedProvider>)` raises `ValueError`.
- `test_a_deterministic_run_refuses_a_prompt` — `resolved=None, prompt=PromptIdentity(...)` raises `ValueError`.
- `test_run_for_job_answers_the_runs_row_and_is_scoped` — the owner's job finds it; another `user_id` answers `None`.
- `test_finish_run_writes_the_outcome_once` — the outcome is stored; a second call raises `ValueError`.
- `test_a_global_override_changes_the_prompt_version` — save a global override via `PromptTemplateRepository(session, LOCAL_USER_ID).save(CONSISTENCY_KEY, "Override {{ purpose_line }}", None)`; the fingerprint differs.
- `test_a_novel_override_changes_the_version_at_the_novels_scope_only` — novel A differs, novel B is unchanged.
- `test_an_included_keys_override_changes_the_version` — save a `CONSISTENCY_KEY` override containing `{% include 'knowledge.extract-entities' %}`; changing the extracted key's global override changes the check key's fingerprint.
- `test_record_call_carries_the_job_and_the_run` — call `record_call(..., job_id=..., run_id=...)`, commit, select `job_id, run_id`.

- [ ] **Step 3: Write the failing check tests**

`app/capabilities/knowledge/tests/test_consistency.py` — keep the existing result assertions (`:288, :331, :348, :614, :634, :655, :678`) unchanged in PR 1; PR 2 rewrites all of them when the outcome gains `run_id` and the counters. PR 1 adds `job_id`/`run_id`/`prompt_key` to the audit query at `:303-318`.

```python
async def test_a_check_records_its_run_its_input_versions_and_its_audit_links() -> None:
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True

    [(run_id, run_job, kind, prompt_key, prompt_version, schema_version, config_hash, revision)] = rows(
        "SELECT id, job_id, provider_kind, prompt_key, prompt_version, schema_version,"
        " model_config_hash, model_revision FROM analysis_runs"
    )
    assert str(run_job) == job_id and kind == "fake" and prompt_key == "knowledge.check-consistency"
    assert revision is None
    assert all(len(value) == 64 for value in (prompt_version, schema_version, config_hash))
    assert rows("SELECT count(*) FROM run_sources") == [(2,)]
    [(audit_job, audit_run, audit_key)] = rows(
        "SELECT job_id, run_id, prompt_key FROM llm_calls"
    )
    assert (str(audit_job), str(audit_run), audit_key) == (
        job_id, str(run_id), "knowledge.check-consistency"
    )
```

Add a `rows(statement)` helper over `app.kernel.testing.db_rows.rows` with the suite's database, or inline `Session` selects; the assertions are what is pinned.

```python
async def test_a_rerun_after_a_dead_outcome_write_makes_one_run_and_one_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.capabilities.knowledge.jobs as jobs

    provider = _ScriptedProvider((_findings_json("Mira: 34 vs. 37"),))
    monkeypatch.setattr(jobs, "resolve_provider", _resolving(provider))
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True

    # The handler's commit landed; the lane's outcome write died. Requeue the
    # row the way the stale sweep would and run the lane again.
    async with Session() as session:
        await session.execute(
            text("UPDATE jobs SET status = 'queued', result = NULL WHERE id = :id"), {"id": job_id}
        )
        await session.commit()

    assert await _run_lane_once() is True
    assert len(provider.requests) == 1
    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
    assert rows("SELECT count(*) FROM consistency_findings") == [(1,)]
    async with _client() as client:
        done = (await client.get(f"/api/jobs/{job_id}")).json()
    assert done["result"] == {"findings": 1, "skipped_chapters": []}
```

Also add `test_an_empty_novel_still_leaves_one_run` — a novel without chapters completes with one `analysis_runs` row, zero `run_sources`, zero `llm_calls` — and `test_a_novel_of_only_skipped_chapters_still_leaves_one_run` — a novel whose every chapter is over `BODY_LIMIT` completes with one `analysis_runs` row, zero `run_sources`, zero `llm_calls`, and the same `skipped_chapters` result. Together they pin "one job, one run" for both zero-pass shapes: the run is written before the group loop even when `groups == []`.

Also add `test_the_finding_read_carries_its_run` — after one check, `GET /api/knowledge/novels/{id}/findings` answers the run's id in `run_id`, the value the DB holds.

`app/capabilities/writing/tests/test_scenes.py`:

```python
def test_the_body_stamp_is_the_kernel_content_hash() -> None:
    from app.capabilities.writing.service import body_version
    from app.kernel.evidence import content_hash

    for body in ("", "Mira ist 34.", "a\n b", "*Mira* ist 34."):
        assert body_version(body) == content_hash(body)
```

- [ ] **Step 4: Write the failing E2E leg (steps 1–2)**

`app/capabilities/knowledge/e2e/test_evidence_e2e.py`, real browser, real API, real Postgres, the fake provider. Reuse `installed`, `DATABASE`, `create_novel`, `create_chapter`, `write_scene` and the dock helper from the flow test (`:65-80,159`). Seed two chapters, one scene each, with `Mira ist 34.` and `Mira ist 37.`; `_seed_two_chapter_novel` returns the novel id and the two `write_scene` answers (each carries `id` and `body_version`). The file opens with the flow test's header (`pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]`) and imports `UUID`, `httpx`, `Page`, `expect`, `API_URL`, `DATABASE`, `rows`, `wait_for_job`, `assert_accessible`, `SETTLE_TIMEOUT`, `_open_dock`, and `Stack` (`TYPE_CHECKING`); `SETTLE_TIMEOUT` and `_open_dock` come from the flow test module (`test_knowledge_flow_e2e.py:62,75`).

```python
def _settle(job_id: str) -> None:
    """Wait for the enqueued check through the suite's own poll."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        wait_for_job(client, job_id)


def test_a_check_leaves_its_run_and_its_input(page: Page, installed: Stack) -> None:
    novel_id, scenes = _seed_two_chapter_novel("Mira ist 34.", "Mira ist 37.")
    stamps = [scene["body_version"] for scene in scenes]
    _open_dock(page, novel_id)
    with page.expect_response(
        lambda r: "/api/knowledge/consistency/" in r.url and r.request.method == "POST"
    ) as accepted:
        page.get_by_role("button", name="Konsistenz prüfen").click()
    job_id = accepted.value.json()["job_id"]
    _settle(job_id)
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)

    [(run_id, run_job, kind, prompt_version, schema_version, config_hash, revision)] = rows(
        DATABASE,
        "SELECT id, job_id, provider_kind, prompt_version, schema_version,"
        " model_config_hash, model_revision FROM analysis_runs",
    )
    assert run_job == UUID(job_id) and kind == "fake" and revision is None
    assert all(len(value) == 64 for value in (prompt_version, schema_version, config_hash))
    assert sorted(row[0] for row in rows(DATABASE, "SELECT content_hash FROM source_versions")) == sorted(stamps)
    assert rows(DATABASE, "SELECT count(*) FROM run_sources") == [(2,)]
    [(audit_job, audit_run, audit_key)] = rows(DATABASE, "SELECT job_id, run_id, prompt_key FROM llm_calls")
    assert (str(audit_job), str(audit_run), audit_key) == (
        job_id, str(run_id), "knowledge.check-consistency"
    )


def test_a_rerun_on_unchanged_text_adds_no_version(page: Page, installed: Stack) -> None:
    novel_id, _ = _seed_two_chapter_novel("Mira ist 34.", "Mira ist 37.")
    _open_dock(page, novel_id)
    for _ in range(2):
        with page.expect_response(
            lambda r: "/api/knowledge/consistency/" in r.url and r.request.method == "POST"
        ) as accepted:
            page.get_by_role("button", name="Konsistenz prüfen").click()
        _settle(accepted.value.json()["job_id"])
        expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)
    assert rows(DATABASE, "SELECT count(*) FROM analysis_runs") == [(2,)]
    assert rows(DATABASE, "SELECT count(*) FROM source_versions") == [(2,)]
    assert rows(DATABASE, "SELECT count(*) FROM run_sources") == [(4,)]
    assert rows(DATABASE, "SELECT count(*) FROM consistency_findings") == [(1,)]
```

`wait_for_job` is `app.kernel.testing.jobs.wait_for_job`; the conftest already imports it (`:35`). `API_URL` comes from `app.kernel.testing.stack`; `_settle` closes its client. The helper names may be adapted to the suite's; the response capture, the settle and the database assertions are what is pinned.

- [ ] **Step 5: Run the new tests to verify they fail**

Run: `just test-file app/kernel/tests/test_evidence.py`, `just test-file app/capabilities/knowledge/tests/test_evidence.py`, `just test-file app/capabilities/knowledge/tests/test_consistency.py`, `just test-file app/capabilities/writing/tests/test_scenes.py`
Expected: FAIL at import (`app.kernel.evidence` and `knowledge.models` do not exist) or at the new assertions.

- [ ] **Step 6: Implement the kernel pure functions**

`app/kernel/evidence/hashing.py`:

```python
def content_hash(text: str) -> str:
    """The stored text's SHA-256 — writing's body_version, one home."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def _sha256_json(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()

def schema_fingerprint(schema: Mapping[str, object]) -> str:
    return _sha256_json(dict(schema))

def model_configuration(resolved: ResolvedProvider) -> dict[str, object]:
    """The one shaping dict: what `configuration_hash` hashes and what a run stores."""
    return {
        "kind": resolved.kind, "model": resolved.model,
        "temperature": resolved.temperature, "request_timeout": resolved.request_timeout,
        "output_profile": resolved.output_profile,
        "resolved_output_tokens": resolved.resolved_output_tokens,
        "context_window": resolved.context_window, "max_output_tokens": resolved.max_output_tokens,
    }

def configuration_hash(resolved: ResolvedProvider) -> str:
    return _sha256_json(model_configuration(resolved))
```

`app/kernel/evidence/__init__.py` re-exports all four. The endpoint and the key are deliberately absent from `model_configuration` (design §9.3). The dict includes `kind` and `model` because the hash covers them; `model_config` stores exactly this dict, while the run's `provider_kind` and `model` columns repeat the two for querying — one source, one hash, so `model_config` and `configuration_hash` cannot drift.

`app/kernel/prompts/fingerprint.py`: `async def prompt_fingerprint(session, user_id, key, novel_id) -> str`. Walk the key's include closure: the effective source for a key (novel row → global row → bundled template, the chain of `app/kernel/prompts/models.py:107-129` and `rendering.py:399-402`), read its `{% include %}` targets through the Jinja AST (`nodes.Include`, cycle-safe with a `seen` set), recurse. Hash the canonical JSON of `sorted([key, source], key=key)` pairs with `sha256`. Export it from `app/kernel/prompts/__init__.py` (`__all__`).

- [ ] **Step 7: Implement the tables and revision 1**

`app/capabilities/knowledge/models.py` — module-level imports from `app.kernel.db.base` and SQLAlchemy only (registration imports must stay import-free of capability code, `app/kernel/db/migrate.py:188-190`):

- `SourceVersion` (`source_versions`): `id` pk; `user_id` FK users CASCADE, **overridden without `index=True`** (the composite below leads with it, the `LlmCall` pattern at `app/kernel/llm/models.py:235-238`, issue #749); `novel_id` FK novels CASCADE; `scene_id Uuid` **no FK** (Q2); `content_hash String(64)`; `text Text`; `char_count Integer`; `created_at`. `__table_args__`: `UniqueConstraint("user_id", "scene_id", "content_hash")`, `Index("ix_source_versions_user_id_scene_id_created_at", "user_id", "scene_id", "created_at")`.
- `AnalysisRun` (`analysis_runs`): `id`; `user_id`; `job_id Uuid | None, unique=True` **no FK**; `novel_id FK novels CASCADE nullable`; `analysis String(100)`; `prompt_key String(100) | None`; `prompt_version String(64) | None`; `schema_version String(64) | None`; `provider_kind String(40) | None`; `model String(200) | None`; `model_revision String(200) | None`; `model_config JSON | None`; `model_config_hash String(64) | None`; `outcome JSON | None`; `created_at`.
- `RunSource` (`run_sources`): `user_id`; `run_id` FK analysis_runs CASCADE **primary key**; `source_version_id` FK source_versions CASCADE **primary key**.

Then `ConsistencyFinding.run_id: Mapped[UUID | None] = mapped_column(Uuid)` (value, no FK) and `LlmCall.job_id`, `LlmCall.run_id` the same.

**Retention (design §6.1).** A version lives while a `run_sources` or an `evidence_spans` row names it; both tables cascade from `source_versions`, so a referenced version cannot vanish under its reference. Because only a reference creates a version, this wave produces nothing unreferenced and has no purge. Deleting a novel cascades versions, runs, links and spans; deleting a scene leaves its versions and spans (Q2).

Revision 1: `down_revision = "708f7c779277"` (the head at the test stand; revise whatever head `main` carries when the task starts), hand-written and reviewed, additive: three `create_table` calls, three `add_column` (all nullable), matching the models exactly. **`downgrade()` raises** with the dump hint, exactly like the baseline and every existing revision (`CONTRIBUTING.md:162-163`, ADR-103:197-199) — never reverse DDL. No data move. Cite ADR-103 and the model/revision one-commit rule in the docstring.

- [ ] **Step 8: Implement knowledge's writer**

`app/capabilities/knowledge/evidence.py`:

- `SceneSource = NamedTuple("SceneSource", [("novel_id", UUID), ("scene_id", UUID), ("body", str)])`; `PromptIdentity = NamedTuple("PromptIdentity", [("key", str), ("fingerprint", str)])`.
- `materialise_scenes`: for each source, `pg_insert(SourceVersion).values(...).on_conflict_do_nothing(index_elements=["user_id", "scene_id", "content_hash"])`, then read the row by the unique key; return one row per source **in input order**; never commit. Docstring: the caller read the scene under its own scope; a version is never made from a scene the transaction did not read; dedup answers the existing row on unchanged text and on A→B→A.
- `start_run`: validate (`resolved is not None` requires `prompt is not None`; `resolved is None` requires `prompt is None`; `schema` always required). With a provider, set `provider_kind`, `model`, `model_revision=None`, `prompt_key`/`prompt_version` from the identity, `model_config=model_configuration(resolved)` and `model_config_hash=configuration_hash(resolved)`. A deterministic run (`resolved is None`) leaves `prompt_key`, `prompt_version`, `provider_kind`, `model`, `model_revision`, `model_config` and `model_config_hash` NULL and keeps `schema_version=schema_fingerprint(schema)`. Write the run, `flush()` so `run.id` exists, write one `RunSource` per version, `flush()`, return the run. No commit.
- `run_for_job`: scoped select by `user_id` and `job_id`.
- `finish_run`: refuse a second write (`if run.outcome is not None: raise ValueError`), set `outcome`, `flush()`.

- [ ] **Step 9: Wire the check, the audit and the read field**

`record_call`: add `job_id: UUID | None = None`, `run_id: UUID | None = None`; pass both to `LlmCall`.

`app/capabilities/knowledge/jobs.py` — the check, in this order (design §9.2):

1. `run = await run_for_job(session, job.user_id, job.id)`; if not `None`, return `run.outcome` (the terminal commit set it).
2. Read novel, chapters, entities as today; read the scene rows of those chapters scoped and ordered (`Scene.chapter_id`, `Scene.position`) and build `sources_by_chapter: dict[UUID, list[SceneSource]]` in the `chapters` order. Each source is `SceneSource(novel_id=novel.id, scene_id=scene.id, body=scene.body)` — the **stored** body, markers and all, never the projection; this is the Q1 input version, so `content_hash(body) == body_version(scene.body)`.
3. Keep `prose_by_chapter` for the prompt and `chapter_groups` for packing. `prose_by_chapter` is a *reading*: in PR 1 it projects each stored body through `project_text(scene.body, SCENE_PROFILE_ID)` (`:290-318`); after G0 the formatting wave makes the same join read `N`. The stored text stays the version. Build `sent = [chapter for group in groups for chapter in group]`; `sources = [source for chapter in sent for source in sources_by_chapter.get(chapter.id, [])]`; `versions = await materialise_scenes(...)`. `materialise_scenes` answers one row per source in input order (Task 2 maps them back by position).
4. `resolved = await resolve_provider(session, job.user_id, "knowledge.check-consistency")` as today; `prompt = PromptIdentity(CONSISTENCY_KEY, await prompt_fingerprint(session, job.user_id, CONSISTENCY_KEY, novel_id))`; `run = await start_run(..., job=job, analysis="knowledge.check-consistency", novel_id=novel_id, versions=versions, prompt=prompt, schema=FINDINGS_SCHEMA, resolved=resolved)`.
5. Render/ask/audit as today; the audit adds `job_id=job.id`, `run_id=run.id`, `prompt_key=CONSISTENCY_KEY`. The rendered prompt — projection or `N`, whichever the join produced — is stored in `llm_calls.prompt_text`, so the reading is audited even though the version is the stored text.
6. `await repository.create_many(novel_id, findings, run_id=run.id)`; `create_many` takes `run_id` and writes it on every row.
7. `outcome = {"findings": len(findings), "skipped_chapters": skipped}`; `await finish_run(session, run, outcome)`; `report(100)`; `commit()`; `return outcome`.

The extraction job's `record_call` gains `job_id=job.id` only. `app/capabilities/writing/service.py`: `body_version` returns `content_hash(body)`; drop `hashlib` if it has no other use. `FindingRead` gains `run_id: UUID | None`.

- [ ] **Step 10: Regenerate the client**

Run: `just generate`. Expected: `web/lib/api/openapi.json` and `web/lib/api/schema.d.ts` gain `run_id`; commit the regenerated files with this task.

- [ ] **Step 11: Run every touched test to green**

Run: `just test-file app/kernel/tests/test_evidence.py`, `just test-file app/capabilities/knowledge/tests/test_evidence.py`, `just test-file app/capabilities/knowledge/tests/test_consistency.py`, `just test-file app/capabilities/writing/tests/test_scenes.py`, `just test-file app/kernel/db/tests/test_migrations.py`, and `CI=true pnpm --dir web exec vitest run ../app/capabilities/knowledge/web`
Expected: PASS.

- [ ] **Step 12: Gates**

Run: `just check`; `just test-e2e-file app/capabilities/knowledge/e2e/test_evidence_e2e.py`; `just test-e2e knowledge`; `just check-generated`. Then, once, before the task's whole-branch review: `CI=true just verify all` (kernel is a shared surface, so `verify` resolves every suite). Read every output; a gate counts only when its output was read.

- [ ] **Step 13: Commit (after the task review is green)**

```bash
git add app/kernel/ app/capabilities/knowledge/ app/capabilities/writing/service.py \
  app/capabilities/writing/tests/test_scenes.py web/lib/api/openapi.json web/lib/api/schema.d.ts
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(evidence): record a check's run and the versions it read

Every completed consistency check now writes one analysis run naming the scene
versions it read, the prompt and schema fingerprints, and the model
configuration it ran under; a re-run whose outcome write died makes no second
provider pass. The database carries three new tables and three nullable columns,
and the findings read names the run."
```

---

## Task 2: PR 2 — findings quote their passages (commit 3)

### Precondition — a blocking gate, not a step

PR 2 builds on the formatting wave's **second commit** (`feat(writing)` — the scene text format's reading side; the port plan `2026-12-04-formatting-wave-port-plan.md`, Task 1). **Amended 2026-12-04 (owner decision O1):** G0 names two symbols, no longer the two stored-side maps of §5.8 — the maps are deferred to their first consumer, and PR 2 stores its spans in N coordinates only (evidence design §6.2), so it needs neither map. The interface: the normal form of a `Scene.body` is `project_text(body, SCENE_PROFILE_ID)` from `app.kernel.content` (corpus-pinned), and **the whitespace class** is `app.kernel.content.WHITESPACE` — both delivered by that commit 2.

- [ ] **G0: Prove the reader is on `main` before any other action.**

```bash
git fetch narrare
git log --oneline narrare/main -- app/kernel | head -40        # find the formatting wave's commit 2
git grep -n "project_text\|WHITESPACE" narrare/main -- app/kernel/content   # the two symbols G0 names
uv run pytest <the reader's own test file> -q                  # its tests, by the path the grep found
```

Expected: the commit, the reader module, the shared conformance fixture, and its tests are present and green. Record in the task notes: `project_text(body, SCENE_PROFILE_ID)` as the normal-form symbol and `app.kernel.content.WHITESPACE` as **the whitespace class** — never define a copy in `quotes.py`; the resolver must fold exactly the class the normal form names. If the commit, the symbol or the export is missing, stop: PR 2 does not open; PR 1 remains the wave's delivery. Nothing in PR 2 may define a second normal form or a second reader.

**Files:**
- Create: `app/kernel/evidence/quotes.py`; Modify: `app/kernel/evidence/__init__.py`
- Modify (only if G0 finds no export): the formatting reader module under `app/kernel/` that G0 names — export the whitespace class; no other change to it
- Modify: `app/capabilities/knowledge/models.py` (add `EvidenceSpan`, `FindingEvidence`)
- Modify: `app/capabilities/knowledge/evidence.py` (re-check in `materialise_scenes`; `attach_evidence`; `spans_with_sources`; `live_scene_ids`)
- Create: `app/kernel/db/migrations/versions/<id>_add_evidence_spans.py`
- Modify: `app/capabilities/knowledge/jobs.py:226-244` (`FINDINGS_SCHEMA`), `:247-287` (`parse_findings`), `:449-566` (the check)
- Modify: `app/capabilities/knowledge/prompts.py:81-97` (template), `:117-122` (`ParsedFinding`)
- Modify: `app/kernel/llm/fake.py:194-226` (the answer's `quotes`)
- Modify: `app/capabilities/knowledge/schemas.py:230-238` (`EvidenceRead`, `FindingRead.evidence`)
- Modify: `app/capabilities/knowledge/repository.py:466-501` (`create_many` returns filed rows; `link_evidence`; `evidence_ids`), `:454-464`
- Modify: `app/capabilities/knowledge/service.py:748-756` (`list_findings` composes), `:758-790` (acknowledge/dismiss return the composed read)
- Modify: `app/capabilities/knowledge/router.py:286-331` (return the service's composed reads)
- Modify: `app/capabilities/knowledge/web/KnowledgeDock.test.tsx:91-101` (the `Finding` fixture gains `evidence: []`)
- Modify: `app/capabilities/knowledge/e2e/conftest.py` (an `update_scene` PUT helper and a `delete_scene` helper)
- Test: `app/kernel/tests/test_evidence.py`, `app/capabilities/knowledge/tests/test_evidence.py`, `app/capabilities/knowledge/tests/test_consistency.py`, `app/kernel/tests/test_fake_provider.py:247-370`
- E2E: `app/capabilities/knowledge/e2e/test_evidence_e2e.py`, steps 3–7

**Interfaces:**
- Consumes Task 1's writer, `content_hash`, `PromptIdentity`, `SceneSource`, `FindingRead.run_id`, `record_call`'s links; the formatting reader (G0).
- Produces: `RESOLUTIONS = ("current", "shifted", "ambiguous", "stale")`, `CONTEXT_CHARACTERS = 32`, `Resolved(start_n, end_n)`, `Ambiguous(hits)`, `NotFound`, `resolve_quote(normal_text, quote, prefix=None, suffix=None)` (folding the reader's whitespace class); `EvidenceSpan`, `FindingEvidence`; `SourceFacts(content_hash, scene_id)`; `attach_evidence(session, user_id, version, resolved)`; `spans_with_sources(session, user_id, span_ids)`; `live_scene_ids(session, user_id, novel_id)`; `MAX_QUOTE_LENGTH = 2_000`; `ParsedFinding.quotes`, `.dropped_quotes`; `FindingRead.evidence: list[EvidenceRead]`; the outcome gains `run_id`, `unresolved_quotes` and `deduplicated_quotes`.

- [ ] **Step 1: Write the failing resolver tests**

Extend `app/kernel/tests/test_evidence.py`:

```python
from app.kernel.evidence import Ambiguous, NotFound, Resolved, resolve_quote


def test_an_exact_quote_resolves_at_its_offsets() -> None:
    text = "Mira ist 34. Tom ist 40."
    result = resolve_quote(text, "Mira ist 34")
    assert isinstance(result, Resolved) and text[result.start_n : result.end_n] == "Mira ist 34"


@pytest.mark.parametrize("space", ["\n", "\t", "\u00a0", "\u2007", "\u202f"])
def test_whitespace_folds_to_one_space_and_maps_back(space: str) -> None:
    text = f"Mira{space}ist{space}34."
    result = resolve_quote(text, "Mira ist 34")
    assert isinstance(result, Resolved)
    assert text[result.start_n : result.end_n] == f"Mira{space}ist{space}34"


def test_context_separates_a_repeated_quote() -> None:
    text = "Erste Stimme. Mira ist 34. Zweite Stimme. Mira ist 34."
    result = resolve_quote(text, "Mira ist 34", prefix="Zweite Stimme. ", suffix=".")
    assert isinstance(result, Resolved) and result.start_n > text.index("Zweite")


def test_two_hits_without_context_are_ambiguous() -> None:
    result = resolve_quote("Mira ist 34. Mira ist 34.", "Mira ist 34")
    assert isinstance(result, Ambiguous) and len(result.hits) == 2


def test_a_missing_quote_is_not_found() -> None:
    assert isinstance(resolve_quote("Mira ist 34.", "Mira ist 37"), NotFound)


@pytest.mark.parametrize("quote", ["", "   "])
def test_an_empty_quote_is_refused(quote: str) -> None:
    with pytest.raises(ValueError):
        resolve_quote("Mira ist 34.", quote)


def test_every_resolved_span_is_the_quote_as_the_source_has_it() -> None:
    text = "Am Morgen. Mira\n ist 34. Am Abend regnet es."
    result = resolve_quote(text, "Mira ist 34")
    assert isinstance(result, Resolved)
    assert text[result.start_n : result.end_n] == "Mira\n ist 34"
```

`quotes.py` imports the whitespace class from the formatting reader G0 names and uses it for both sides; it must not define a copy. The tests pin `\n`, `\t`, U+00A0, U+2007 and U+202F; a class that misses one is a reader finding under G0, fixed at the reader, not patched here.

- [ ] **Step 2: Write the failing re-check tests**

`app/capabilities/knowledge/tests/test_evidence.py` — create a version from a `SceneSource`, attach one span with a `Resolved` from `resolve_quote(N(body), quote)` (the test imports the reader found in G0), then materialise a changed body and assert the row in place:

- `test_a_recheck_at_the_cited_offsets_is_current` — same body again; state `current`, `checked_*` equal the cited offsets.
- `test_a_recheck_elsewhere_is_shifted` — a sentence in front; `shifted`, new `checked_*`, `source_version_id` and `start_n`/`end_n` unchanged.
- `test_context_separates_a_repeated_quote` — a second copy appears elsewhere; context leaves one, state `current` or `shifted`.
- `test_a_repeated_quote_without_context_is_ambiguous` — two hits, no surviving candidate; `ambiguous`, `checked_*` NULL.
- `test_a_vanished_quote_is_stale` — the text no longer carries it; `stale`, `checked_*` NULL.
- `test_unchanged_content_leaves_every_state_as_it_was` — materialise twice with the same content; no update, no new version.
- `test_a_scene_that_returns_to_an_earlier_text_is_current_again` — A, span, B (`shifted`), A again: no new version, span `current`, `checked_*` back at the cited offsets.
- `test_attach_evidence_stores_the_sources_cut` — `quote == N[start:end]`, `prefix == N[max(0, start-32):start]`, `suffix == N[end:end+32]`, `resolution == "current"`, `checked_*` set.
- `test_spans_with_sources_answers_only_the_owners_spans` — a second user's id answers `()`.
- `test_live_scene_ids_are_the_novels_scenes_only` — a second novel's scenes are absent.

- [ ] **Step 3: Write the failing parse, read and idempotency tests**

`app/capabilities/knowledge/tests/test_consistency.py`:

```python
def test_an_answer_without_quotes_files_its_finding() -> None:
    [finding] = parse_findings('{"items": [{"summary": "Mira: 34 vs. 37", "detail": "x"}]}')
    assert finding.quotes == () and finding.dropped_quotes == 0


def test_a_malformed_quote_is_dropped_and_counted_not_the_finding() -> None:
    answer = json.dumps({"items": [{"summary": "S", "detail": None, "quotes": [
        {"quote": ""}, {"quote": 5}, {"quote": "x" * 2_001}, {"quote": "Mira ist 34"},
    ]}]})
    [finding] = parse_findings(answer)
    assert finding.quotes == ("Mira ist 34",) and finding.dropped_quotes == 3


def test_quotes_that_are_not_a_list_offer_no_evidence() -> None:
    [finding] = parse_findings('{"items": [{"summary": "S", "detail": null, "quotes": "Mira"}]}')
    assert finding.quotes == () and finding.dropped_quotes == 0
```

Also pin:
- `test_a_malformed_quote_drops_only_itself_in_the_job` — serve a scripted answer to `CONTRADICTING_BODIES` with one valid quote (`Mira ist 34`) and three malformed ones (blank, non-string, over-long); the finding files, the valid quote writes one span, `unresolved_quotes == 3` and `deduplicated_quotes == 0`. This is the job-level counterpart of the parse unit test above.
- `test_the_outcome_carries_the_run_and_both_quote_counters` — `jobs.result` carries `findings`, `skipped_chapters`, `run_id`, `unresolved_quotes` and `deduplicated_quotes`; assert `result["run_id"]` equals the `analysis_runs` row, `unresolved_quotes == 0` and `deduplicated_quotes == 0` for the first resolving run. **Every exact `done["result"]` assertion changes**, because `run_id` is dynamic and the counters are new: `:288, :331, :348, :614, :634, :655, :678`, the rerun test Task 1 adds, and the only-skipped test Task 1 adds.
- `test_the_outcome_counts_deduplicated_quotes_separately` — a second click on the same finding files no row, writes no span, and its result reads `findings: 0`, `unresolved_quotes: 2` (both quotes created no evidence) and `deduplicated_quotes: 2` (both were skipped by the summary dedup).
- `test_an_old_override_answer_still_files_its_finding` — save the pre-wave `{summary, detail}` template text (purpose line, grounding and marked chapters kept, so the fake still recognises the purpose) through `PromptTemplateRepository` for `CONSISTENCY_KEY`, serve a scripted answer without `quotes`, run the lane: the finding files, its `evidence` is `[]`, `unresolved_quotes == 0` and `deduplicated_quotes == 0`, no failure. This is the real old-override proof; the parse unit test above is its smaller pin.
- `test_create_many_returns_the_rows_it_filed` — first call returns one row; a second call on the same summary returns `()`.
- `test_a_skipped_summary_writes_no_span` — the second click on the same summary leaves `evidence_spans` and `finding_evidence` at their previous counts.
- `test_the_findings_read_carries_the_run_and_the_evidence` — GET after a check: `run_id` set; `evidence` holds the two quotes, each `current`, `scene_id` matching, `source_hash == source version content_hash`.
- `test_a_finding_filed_before_the_wave_reads_a_null_run` — raw-insert a finding with `run_id NULL`; GET gives `run_id: null`, `evidence: []`.
- `test_a_deleted_scene_reads_stale_from_the_read_model` — delete the scene row; GET gives the span `stale` though the stored column still says `current`.
- `test_another_users_finding_is_the_scoped_absence` — the existing `:525` test extended to the evidence list.

`app/kernel/tests/test_fake_provider.py:247-370`: every expected findings answer gains `"quotes": [{"quote": <the reading>}, ...]`, the same strings as `match.group(0)`, one per distinct number; `summary` and `detail` stay byte-identical. Add `test_a_repeated_reading_is_quoted_once` — the same reading twice yields one quote.

- [ ] **Step 4: Write the failing E2E steps 3–7**

Extend `app/capabilities/knowledge/e2e/test_evidence_e2e.py`. `_seed_two_chapter_novel` and the dock helper come from Step 4 of Task 1; add `update_scene(scene_id, body, expected_version)` (PUT `/api/writing/scenes/{id}` with the autosave's `expected_version`, returning the new read) and `delete_scene(scene_id)` (DELETE) to the knowledge E2E conftest, both through the API. Each test opens with `novel_id, scenes = _seed_two_chapter_novel(...)`, `first = scenes[0]["id"]` and `stamps = [scene["body_version"] for scene in scenes]`.

- `test_the_quotes_resolve` (step 3): after one check, `GET /api/knowledge/novels/{id}/findings`; the finding's `evidence` holds `Mira ist 34` and `Mira ist 37`, both `current`, each on its scene; `evidence_spans` has two rows.
- `test_a_new_version_shifts_and_nothing_is_carried_over` (step 4): `moved = update_scene(first, "Am Morgen. Mira ist 34.", stamps[0])`; click again; the finding stays pending; the span whose quote is `Mira ist 34` reads `shifted`, the other `current`; `source_versions` holds the two original rows unchanged plus one new row; the shifted span's `source_hash` differs from `moved["body_version"]`; `evidence_spans` and `finding_evidence` still hold exactly two rows, none unlinked; the re-click's result reads `unresolved_quotes: 2` and `deduplicated_quotes: 2` (both quotes belong to the summary the dedup skipped).
- `test_a_deleted_reading_goes_stale` (step 5): `update_scene(first, "Mira trifft Kavic.", stamps[0])`; click again; the fake files nothing new; the finding stays; its `Mira ist 34` span reads `stale`.
- `test_a_repeated_quote_creates_no_evidence` (step 6): a fresh book whose first scene is `Mira ist 34. Mira ist 34.` and whose second is `Mira ist 37.`; one check: the finding has one span (`Mira ist 37`, `current`), and `jobs.result` reads `unresolved_quotes: 1`, `deduplicated_quotes: 0`.
- `test_a_deleted_scene_reads_stale` (step 7): after a check, `delete_scene(scenes[1]["id"])`; GET findings: its `Mira ist 37` span reads `stale`; the version and span rows still exist.

Every leg captures the enqueue's job id (`page.expect_response` on the POST, as Task 1's leg does) and settles with `_settle` before reading the API or the database; the dock's `expect(..., timeout=SETTLE_TIMEOUT)` covers the card. Axe runs on the unchanged card as the flow test does (`assert_accessible(page)` at `test_knowledge_flow_e2e.py:178`).

- [ ] **Step 5: Run the new tests to verify they fail**

Run: `just test-file app/kernel/tests/test_evidence.py`, `just test-file app/capabilities/knowledge/tests/test_evidence.py`, `just test-file app/capabilities/knowledge/tests/test_consistency.py`, `just test-file app/kernel/tests/test_fake_provider.py`
Expected: FAIL at import (`resolve_quote`, `EvidenceSpan` absent) or at the new assertions.

- [ ] **Step 6: Implement the resolver**

`app/kernel/evidence/quotes.py`: the result types (`Resolved` and `Ambiguous` as frozen NamedTuples, `NotFound` a dataclass), `RESOLUTIONS`, `CONTEXT_CHARACTERS = 32`, and the whitespace class **imported from the formatting reader G0 names** — no local copy. `resolve_quote`:

1. Refuse a blank quote with `ValueError` before any search.
2. Normalise both sides: every run of the reader's whitespace class becomes one space; keep an index map from each normalised position back to the normal-form position (start) and past the run (end).
3. Find every occurrence of the normalised quote in the normalised text. None → `NotFound`; one → `Resolved` with offsets mapped back so the span is the source's own characters.
4. Several: keep those whose preceding text ends with the normalised prefix and whose following text begins with the normalised suffix; exactly one → `Resolved`, else `Ambiguous(hits)` in the mapped offsets.

Nothing else folds — not case, not punctuation, not quote marks. Export everything from `app/kernel/evidence/__init__.py`.

- [ ] **Step 7: Implement revision 2 and the tables**

`EvidenceSpan` (`evidence_spans`): `id`; `user_id`; `source_version_id` FK source_versions CASCADE, indexed; `quote Text`; `prefix String(64)`; `suffix String(64)`; `start_n Integer`; `end_n Integer`; `resolution String(16)`; `checked_start_n Integer | None`; `checked_end_n Integer | None`; `created_at`.
`FindingEvidence` (`finding_evidence`): `user_id`; `finding_id` FK consistency_findings CASCADE pk; `span_id` FK evidence_spans CASCADE pk.

Revision 2 revises revision 1; additive, two `create_table` calls. **`downgrade()` raises** with the dump hint (`CONTRIBUTING.md:162-163`, ADR-103:197-199) like every existing revision. No check constraint (the invariants are the resolver's; design §6.2).

- [ ] **Step 8: Implement the writer's evidence half**

`app/capabilities/knowledge/evidence.py`:

- `materialise_scenes` gains the re-check (design §6.5): after the per-source upsert, load every span citing **any** version of that scene (join on `SourceVersion.scene_id`, scoped), compute `N(body)` through the formatting reader once per scene, and re-resolve each span with `resolve_quote(N, span.quote, span.prefix, span.suffix)`. `Resolved` → `current` when the hit equals the cited `(start_n, end_n)`, else `shifted`; `Ambiguous` → `ambiguous`; `NotFound` → `stale`; `checked_*` is the hit or NULL. Update in place; never move `source_version_id`, `start_n` or `end_n`.
- `attach_evidence(session, user_id, version, resolved)`: compute `N(version.text)`, write one span with `quote = N[start:end]`, prefix/suffix cut 32 characters either side, `resolution="current"`, `checked_*` = the resolved offsets; flush; return it. The caller links it in the same transaction.
- `spans_with_sources(session, user_id, span_ids)`: scoped select joined to `SourceVersion`; return `(EvidenceSpan, SourceFacts(content_hash, scene_id))` in `created_at, id` order; never the manuscript text.
- `live_scene_ids(session, user_id, novel_id)`: the novel's current scene ids, scoped — `Scene` has no `novel_id`, so join `Chapter` on `Scene.chapter_id` and filter `Chapter.novel_id`, both kernel contracts; never the manuscript text.

`create_many(novel_id, findings, run_id=None)` returns `Sequence[ConsistencyFinding]` — the rows it filed, in input order, not the summaries it skipped; `evidence_ids(finding_ids)` returns `dict[UUID, list[UUID]]`; `link_evidence(finding_id, span_ids)` writes `FindingEvidence` rows.

- [ ] **Step 9: Change the ask, the parse and the fake**

`FINDINGS_SCHEMA`: each item gains `"quotes": {"type": "array", "items": {"type": "object", "properties": {"quote": {"type": "string"}}, "required": ["quote"], "additionalProperties": False}}`; add `"quotes"` to the item's `required`.

`ParsedFinding` gains `quotes: tuple[str, ...] = ()` and `dropped_quotes: int = 0`. `parse_findings`: a missing `quotes` key or a non-list value offers no evidence and counts nothing; each element must be a dict whose `quote` is a non-blank string of at most `MAX_QUOTE_LENGTH = 2_000` characters, otherwise it is dropped and `dropped_quotes` grows by one. An item without a summary still raises, and a non-JSON answer still fails the job.

The bundled template (`CONSISTENCY_TEMPLATE`) asks for the readings verbatim in their own `quotes` entries and names the new shape `{"summary": string, "detail": string, "quotes": [{"quote": string}]}`; the purpose line and marked payloads stay, so `purpose_contract_factory` still passes. Extend `test_the_prompts_declare_their_purpose_and_answer_shape` with the quotes shape.

`fake.py`'s `_findings_answer`: keep `summary`/`detail` byte-identical and add `"quotes": [{"quote": reading} for reading in by_number.values()]` — one per distinct number, the reading as written (`match.group(0)`, deduplicated by number as the readings dict already is). Update every expected answer in `test_fake_provider.py`.

- [ ] **Step 10: Wire the job's resolution and the outcome**

In `check_consistency`, per group, after `ask_structured` returns the parsed findings. Define in `jobs.py` two NamedTuples so the resolutions ride the finding concretely: `ResolvedQuote(version: SourceVersion, hit: Resolved)` and `EvidenceFinding(parsed: ParsedFinding, evidence: tuple[ResolvedQuote, ...])`.

Before the group loop, build `version_by_scene = dict(zip([source.scene_id for source in sources], versions))` once.

1. For each finding, for each of its `quotes`, walk the group's scene versions in reading order (the groups' chapters, then their scenes by position) and call `resolve_quote(N(version.text), quote)` (no prefix/suffix at creation). The first scene that answers `Resolved` names that version; keep `ResolvedQuote(version, hit)`. `NotFound`/`Ambiguous` in one scene does not stop the walk. A quote that resolves nowhere is unresolved. Build `EvidenceFinding(parsed, tuple(resolved))`.
2. Drop findings whose summary was already seen in this run **after** resolving (design §9.2); the resolutions ride the finding. Keep two counts: `deduplicated_quotes` is the number of well-formed quotes on the findings the summary dedup skipped — in-run or already pending in the database; `unresolved_quotes` is **every quote that created no evidence** — the literal design §9.2 field. Compute it as `dropped_quotes (all parsed findings) + every offered well-formed quote − spans actually written`; a re-click on a pending summary therefore counts its quotes as unresolved (they created no span) *and* as deduplicated. The two counters do not overlap in meaning: `deduplicated_quotes` is the subset the summary dedup skipped, `unresolved_quotes` is the evidence-free total.
3. `filed = await repository.create_many(novel_id, [f.parsed for f in pending], run_id=run.id)`; map `filed_by_summary`; for each pending finding whose summary was filed, `attach_evidence` per resolved quote and `repository.link_evidence(finding.id, [span.id ...])`.
4. `outcome = {"findings": len(filed), "skipped_chapters": skipped, "run_id": str(run.id), "unresolved_quotes": unresolved, "deduplicated_quotes": deduplicated}`; `finish_run`; `report(100)`; `commit`.

- [ ] **Step 11: Compose the read model**

`EvidenceRead` in `schemas.py`: `quote`, `prefix`, `suffix`, `scene_id`, `source_hash`, `resolution`. `FindingRead` keeps Task 1's `run_id: UUID | None` and gains `evidence: list[EvidenceRead]`.

`KnowledgeService.list_findings` returns `Sequence[FindingRead]`: one `evidence_ids` call for the page, one `spans_with_sources` call over all span ids, one `live_scene_ids` call; the reported `resolution` is `stale` when the span's `scene_id` is not in the live set, else the stored state. `acknowledge_finding` and `dismiss_finding` return the same composed read for their one row. The router returns the service's values directly; `FindingRead.model_validate(row)` disappears from these three routes.

- [ ] **Step 12: Regenerate the client**

Run: `just generate`. Expected: `evidence` and `run_id` appear in the typed client; commit the regenerated files.

- [ ] **Step 13: Run every touched test to green**

Run: `just test-file app/kernel/tests/test_evidence.py`, `just test-file app/capabilities/knowledge/tests/test_evidence.py`, `just test-file app/capabilities/knowledge/tests/test_consistency.py`, `just test-file app/kernel/tests/test_fake_provider.py`, `just test-file app/kernel/db/tests/test_migrations.py`, and `CI=true pnpm --dir web exec vitest run ../app/capabilities/knowledge/web`
Expected: PASS.

- [ ] **Step 14: Gates**

Run: `just check`; `just test-e2e-file app/capabilities/knowledge/e2e/test_evidence_e2e.py`; `just test-e2e knowledge`; `just check-generated`. Then, once, before the task's whole-branch review: `CI=true just verify all`. Read every output.

- [ ] **Step 15: Commit (after the task review is green)**

```bash
git add app/kernel/ app/capabilities/knowledge/ web/lib/api/openapi.json web/lib/api/schema.d.ts
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(knowledge): let findings quote their passages

User-visible: The consistency check's bundled prompt, shown in the prompt editor, now asks for each contradiction's readings as their own field."
```

(The API's `evidence` field is not user-visible in this wave: the finding card is unchanged and no UI reads it. The line claims only the prompt text a user can read, as design §12 spells out.)

---

## Whole-branch review and the PRs

Each PR has one task and one seam; the task review and the whole-branch review therefore read the same code, but they are two reviews and both happen.

- [ ] **Review 1 (PR 1).** One reviewer, independent of the implementer, reads the whole diff against `main`: one hash over scene text (writing delegates, no second `sha256`); versions deduplicated and never orphaned; one run per job at most, `job_id` unique and no FK; the check's first act is the idempotency look; the check's `record_call` names job, run and prompt, and the extraction's names job only; `model_config` is `model_configuration(resolved)`, one source with the hash; `run_id` is a value, not a reference; the revision matches the models exactly and its `downgrade()` raises; the findings read still validates. The reviewer runs the gates whose output the diff could change and reports findings. One consolidated fix round answers every finding; nothing is deferred. After the fix, run only the gate covering it.
- [ ] **Review 2 (PR 2).** Same shape, plus: G0's reader evidence is in the PR body (the formatting commit hash, the module, the symbol, the whitespace class); no second normal form and no copied whitespace class; `resolve_quote` only folds whitespace and refuses a blank quote; no span for an unfiled finding; a malformed quote never discards a finding; an old override's answer still files (the job test); the two outcome counters are the literal design split, now written into the design by the preflight amendment; the derived `stale` writes nothing; `spans_with_sources` returns facts, never manuscript text; cross-user reads are the scoped absence. E2E steps 3–7 each drive the dock.
- [ ] **Push after each green task group** so review never faces a wall of commits. Then open each PR.
- [ ] **PR 1 title** (plain sentence, not conventional): "Each consistency check records the run and the text it read". Body: the spec path, this plan, Q1–Q7, the revision, specification PR #1190's rules/ADR record and deviation, and that PR 2 follows the formatting wave.
- [ ] **PR 2 title:** "A finding can quote the passages it rests on". Body: the spec, this plan, G0's evidence, and the formatting-wave dependency. PR 2 opens only after G0 is green on `main`; PR 1 is honestly usable alone either way.
- [ ] **Merge order:** the owner merges; the lead does not. PR 1 first, then the formatting wave's commit 2, then PR 2.
