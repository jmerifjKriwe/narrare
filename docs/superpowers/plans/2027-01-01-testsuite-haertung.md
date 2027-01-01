# Test suite hardening — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans. Steps use checkbox syntax. Implementer and Reviewer are separate; the Reviewer does not edit. Every dispatch names the model from the local assignment. A green review precedes the commit; only the Owner merges.

**Goal:** Test destruction only touches provably owned disposable databases; demonstrated test races and diagnostic gaps are closed at their cause; unknown causes stay open with evidence.

**Spec:** The architecture is `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`. Reference specs are `docs/superpowers/specs/2026-11-06-release-process-design.md` (no reset against the container; open boundary), `docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md` (chat attach), `docs/superpowers/specs/2026-12-01-test-suite-hardening-design.md` (previous hardening) and `docs/superpowers/specs/2026-12-29-measured-test-durations-design.md` (durations). §2 is the design basis for the new protection work, not an additional spec. After approval, the build session moves exactly this plan file to `docs/superpowers/plans/2027-01-01-testsuite-haertung.md`, does not copy it, and commits only after review.

**Stack:** Python 3.14, pytest/pytest-asyncio/pytest-xdist, SQLAlchemy async, real PostgreSQL 19, Playwright, Vitest/jsdom, React/TanStack Router.

## 0. Initial measurement and findings matrix

Two overlapping moving windows of 60 non-cancelled, completed `ci.yml` runs each, across branches and without aggregation:

- Audit on `aa18ef82d`: 735 jobs, 729 immediately green, 0 recovered, 6 fail_final.
- Independent retrieval on 01.01.2027 for the plan: 744 jobs, 738 pass, 0 recovered, 6 fail_final = 0.81 %; 10 cancelled runs, 1 running, 139 skipped jobs excluded, 0 retrieval errors.
- Observed skew: both writing shards each 1/22 failures (shards 2 and 4); frontend and backend shard 2 each 2/48 failures.

These are snapshots, not causality and not a flake rate. The job IDs come from the first window.

| Job ID | Finding | Status on `bd682fd8f` | Task |
| --- | --- | --- | --- |
| 164521837910 | #1697 recovery switch; editor PUT blocks | fixed by `5cd503a9b`; lock down with regression | T10 |
| 164489148066 | #1682 comment restore, did not wait for saved body | fixed by `d230c970c`; lock down with regression | T10 |
| 164532121295 | `AiRulesStep.test.tsx`, main: expected 4, actual 3; only state, no root cause proven | open | T4, T5 |
| 164517312982 | in #1685: AiRules expected 5, actual 3 and `LoreGraphPage` resize timeout | open; foreign branch | T6, T4 |
| 164499769767 | sentinel job ends `failed` instead of `done`; HTTP 200 is not proof | open | T7 |
| 164488962488 | deadline test, gw1: “Not properly terminated” | open | T8 |

## 1. Boundaries, lanes and way of working

- **No selection, gate or dependency change.** `scripts/` stays inert in `scripts/affected.py`. No fixed waits, timeout increases, retries, loosened baselines or new gates. Heavy gates run as `heavy-slot run "Label" -- just check`, `... -- just test`, `... -- just verify affected`; exit 75 is blocked. `just test-file file` is exactly one file run. E2E: `just test-e2e-local 'exact::node'`. `just test-e2e-file` expects a FILEPATH, not a `::node`; chat attach only via the existing procedure in `.github/workflows/_container-gates.yml` in a separately prepared disposable container. A partial run is not a suite pass.
- **Lane before dispatch.** Lane A requires a pre-reviewed design and plan, an additional E2E leg and a review per task and branch review. Lane B applies only within one capability, ≤15 files, ≤400 lines, without a new surface/route/schema, and only with existing green E2E coverage; evidence is limited to the actually checked paths. Pure test changes may touch multiple capability folders but no shared helpers or test configuration. T1, T3, T5, T10, T11 and T12 (once shared helpers arise) are Lane A. T1 also needs the new real PG integration counter-proof. Tooling without a frontend lane, especially T7, T8 and T13, does not claim Lane B.
- **Attach.** `stack.py:19-23` says “nothing is reset”; `Stack.reset_database` truncates under attach, and a writing test encodes that. This collision is resolved in code and tests. Destructive test helpers refuse attach as safe defence inside the test infrastructure; that is not a public product API. Active chat attach remains usable. A product or other contract change beyond test helpers is clarified first.
- **Public API stays.** No new product module, no endpoints; protection lives in the test infrastructure. Existing public functions keep their signature and behaviour outside tests.
- **Cause before fix.** Diagnose with observable state, a real database and controlled barriers. A confirmed product defect is planned as its own Lane-A fix with test and E2E evidence, not as a symptom fix. No DB mocks, no foreign databases, no cleanup of foreign processes.
- **Completion.** Small PRs sequentially; review before commit, `Assisted-by`, no hook bypass; CI green and all threads resolved after the last push; merges and auto-merge only by the Owner; then a fresh `main`. No `gh pr merge`; ignore #1681; do not adopt #1685. Unresolved causes block the affected completion.
- **Code blocks.** All following code blocks are schematic test oracles with local observation values and new test names. Helper names denote values to observe or test helpers still to be written, not existing library or project APIs.

## 2. Design basis: smallest safe ownership protection

**Gap:** The reset path allows `TRUNCATE` under attach; `drop_every_table`, `drop_database`, `db_rows.reset`, `Stack` preparation and sweep are individually unprotected. `test_database` returns the live name under attach, `url_for` the same server, and URLs can point to another database. `require_unattached`, `_NAMES`, `_RUN_DATABASES` and the marker `host/boot/pid` already exist.

**Alternatives:** Checking only callers fails on forgotten paths. Name-prefix checks fail on attach and arbitrary names. A new token/OID platform would be larger than the demonstrated gap. Chosen is one central guard at the destructive primitives with the existing ownership data and a lock only for concrete concurrency.

**Rules:**
1. Before any connection stands the direct use of the existing `require_unattached(context)` and the check for a name minted in this process. A name alone or `_NAMES` alone is not proof of ownership. For table mutations, the actually changing target connection checks `current_database()` and the existing process marker and runs the mutation on that same connection.
2. Creation, normal drop and sweep remain separate rights. Creation creates and registers only a new database; an existing unregistered name is neither commented nor adopted. Normal drop requires the running registration. Sweep may act only with a marker for host/boot, a provably dead PID and the generated name pattern; it checks marker and OID under the admin lock and drops the observed database. No prefix alone suffices.
3. An advisory lock is taken only where concrete concurrency between create, drop and reset requires it. All name-based operations take it **once per operation** on an admin connection to `postgres`, not on the target database, and pass the lock/context to inner helpers; those do not take the same lock again on a second connection. A competing process uses its own connection to the same admin database. For `DROP DATABASE` there is no active check connection to the target; the target ID is checked in the admin connection and dropped under the same lock. A table reset holds the name lock via the admin connection and checks the target connection before the mutation.
4. Protected are all primitives including admin and `reset_tables`: `ensure_database`, `drop_database`, `_drop`, `drop_every_table`, `drop_run_databases`, `sweep`, `reset_schema`, `db_rows.reset`, `reset_tables`, `Stack._prepare`/`reset_database`, `install_empty` and the setup conftest. Production `prepare_database` and bootstrap remain untouched. An engine patch is not protection; direct SQL calls must go through the primitives or the same guard.
5. Boundary: testing happens exclusively in an own isolated sandbox. An external superuser outside the test protocol is not a protection target; for table mutations the target connection stays bound to its database.

**Test lifetime, independent of `app/conftest.py`:** There is currently no root conftest and no shared script conftest. New is `conftest.py` at the repo root; pytest loads it for `app` and `scripts/tests`. A session fixture registers the shared schema owner **before** the first fixture reset runs, and its finalizer cleans up only at session end via the protected admin paths. App and script fixtures depend on it explicitly; `normalizer_schema`, `measure_writing_schema` and the `_created` logic in `app/conftest.py` are switched to it. Errors before the first reset or during reset do not make a valid schema; the original error stays visible. After the test process, admin checks before any sweep runs.

## 3. Five review risks and their tests

| Risk | Expectation | Test |
| --- | --- | --- |
| direct admin/truncate path bypasses the guard | also `_drop`, sweep, `reset_tables` and setup refuse unregistered ownership | T1 `test_each_destructive_entry_refuses_unregistered_scratch` |
| lock on the target database does not work against admin drop | all name operations use the same admin database; target binding holds | T1 `test_drop_and_reset_share_the_admin_name_lock` |
| schema cleanup depends on unloaded `app/conftest.py` | root session owner cleans before sweep, also with `-k` and xdist | T2 `test_session_owner_cleans_when_app_conftest_is_not_loaded` |
| test waits for the target URL and hides lost input | role and canon remain after a real return path through step 5 | T4 `test_two_controls_stay_in_url_before_activation`, T5 `test_ai_rules_back_to_structure_preserves_role_and_canon` |
| trace contains secrets or promises artifacts without context | artifacts only with context and failure with flag; scrubbing proven | T11 `test_failure_matrix_before_and_after_context_close` |

## 4. Tasks

### T1 – Limit destructive test SQL to own ownership

**Lane:** A. **Files:** `app/kernel/db/testsupport.py`, `app/kernel/db/init.py`, `app/kernel/testing/db_rows.py`, `app/kernel/testing/db_fixtures.py`, `app/kernel/testing/stack.py`, `app/kernel/testing/fixtures.py`, `app/capabilities/setup/e2e/conftest.py`; new `app/kernel/db/tests/test_destructive_ownership.py`; existing tests `app/kernel/db/tests/test_testsupport.py`, `app/kernel/tests/test_stack_reset.py`, `app/capabilities/writing/tests/test_e2e_fixture_reset.py`.

**Proposed internal interfaces:** The existing `require_unattached(context)` is called directly, without a redundant wrapper. `verify_registered_target(connection, name, operation)` checks registration, `current_database()` and marker; `admin_name_lock(name)` is taken only for concrete need once per operation and passed on. No public API, no new token without a demonstrated gap.

- [ ] **A – Red proof without I/O:** In a separate process, the attach configuration is set before import, with a synthetic sentinel URL that is not a reachable DSN. All DB connection paths including admin as well as sync and async are intercepted before the call and make every connection attempt fail as `UnexpectedDatabaseIO`. Every destructive entry must raise `DestructiveTestDatabaseRefused` and the I/O recorder must stay empty. No SQL mock, no connection, no real DSN.
- [ ] **B – Private sandbox only:** Then exclusively in a freshly and briefly started PostgreSQL 19 cluster created for this probe, with two synthetic test databases. One is registered in the child process; the other `unregistered_scratch_db` simulates an unregistered database. The test roles reach nothing outside this cluster. A call against the unregistered sandbox database must refuse and leave its sentinel table unchanged. Then mapping cases between the two sandbox databases, `reset_tables` and its own positive case. No live mutation, no `WITH FORCE` probe; disposal only of the own cluster.
- [ ] **Lock and special rights:** Hold the admin name lock and start creation, drop and reset. Competing processes wait with their own connection to the same admin database observably in `pg_locks`; inner helpers do not take the lock again. For drop no connection to the target database is open. A dead marker of an own run is swept; live owner, foreign host and unregistered sandbox remain. `drop_database` removes the registration only after success.
- [ ] **Clean up the attach contract:** `Stack.reset_database` and `db_rows.reset` refuse attach themselves; non-destructive helpers remain. The writing test asserts the refusal; a positive reset on an own database stays green. The refusal is safe defence in the test infrastructure, not a product change.

```python
# Test oracle (schematic; local observables, new test names).
def test_each_destructive_entry_refuses_unregistered_scratch(unregistered_scratch_db):
    seed_sentinel(unregistered_scratch_db, "keep")  # own short-lived sandbox only
    for operation in DESTRUCTIVE_ENTRIES:          # includes reset_tables
        with pytest.raises(DestructiveTestDatabaseRefused):
            operation(unregistered_scratch_db)
    assert sentinel_rows(unregistered_scratch_db) == [("keep",)]
```

**Proof:** Temporarily remove the marker/registration check in the isolated cluster: the unregistered sandbox sentinel table changes and the test goes red. Without the concrete lock, the observed concurrency between create/drop/reset goes red. Revert.

**Commands:** `just test-file app/kernel/db/tests/test_testsupport.py`; `just test-file app/kernel/db/tests/test_destructive_ownership.py`; `just test-file app/kernel/tests/test_stack_reset.py`; `just test-file app/capabilities/writing/tests/test_e2e_fixture_reset.py`; `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_blank_path_binds_every_answer_into_the_novel_row[chromium]'`. Chat attach only in the own prepared disposable container according to `.github/workflows/_container-gates.yml:216-224`; the active nodes `test_the_image_shell_retrieves_and_streams_a_sourced_answer` and `test_an_over_budget_ask_answers_budget_refused_and_books_nothing` stay green.

**Stop:** A direct SQL path cannot be routed through a primitive; the lock would be database-local or taken twice; chat attach requires a product change.

### T2 – Shared schema owner until session end

**Lane:** A because of shared test configuration. **Files:** new `conftest.py` at the repo root; `app/conftest.py` (`_created`, cleanup), `app/kernel/testing/db_fixtures.py`, all seven capability `tests/conftest.py`, `app/api/conftest.py`, `app/kernel/tests/conftest.py`, `app/kernel/db/tests/conftest.py`, `app/kernel/updates/tests/conftest.py`, `scripts/tests/test_normalize_content.py`, `scripts/tests/test_measure_writing.py`; new `scripts/tests/test_schema_owner.py`.

- [ ] **Choose the path:** The root session fixture is activated only on demand before the first reset fixture requests it, and finalizes via admin. Unrelated script and E2E runs get no database. A missing load of the guard makes reset fail with `SchemaOwnerNotLoaded` instead of running unprotected.
- [ ] **Switch fixtures:** Script fixtures get `try/finally` only for their user counter; deletion happens exclusively in the session finalizer. `sys.modules` is not a lifetime. A setup/reset error remains the primary error; cleanup is reported additionally.
- [ ] **Real runs:** Beforehand record the names/IDs of the DBs created in the subprocess; the admin follow-up query checks exactly these disjoint IDs before every sweep. Foreign processes keep their DBs. Test subprocess without app and a run in which the app is loaded at collection but its tests are disabled: `uv run pytest scripts/tests/test_normalize_content.py app/api/test_operation_execution.py -k test_the_write_lands_every_planned_change_and_commits_once`, also the same run with `-n 2`. Errors before the first `yield` and reset errors are checked separately.

```python
# Test oracle (schematic; local observables, new test names; helper names are not existing APIs).
def test_session_owner_cleans_when_app_conftest_is_not_loaded(tmp_path):
    result = run_pytest(tmp_path, ["scripts/tests/test_normalize_content.py", "app/api/test_operation_execution.py", "-k", "test_the_write_lands_every_planned_change_and_commits_once"])
    created = own_created_database_ids(result)  # carried along to the run/subprocess
    assert result.returncode == 0
    assert admin_database_ids() & created == set()  # disjoint, before every sweep; foreign ids remain
```

**Proof:** Remove the dependency from `normalizer_schema`: the run ends with `SchemaOwnerNotLoaded`, not green. Remove the finalizer: the follow-up query finds exactly one of the previously recorded IDs after process end; red. Foreign IDs are neither expected nor changed. Revert.

**Commands:** `just test-file scripts/tests/test_schema_owner.py`; `just test-file scripts/tests/test_normalize_content.py`; `just test-file scripts/tests/test_measure_writing.py`; `uv run pytest scripts/tests/test_normalize_content.py app/api/test_operation_execution.py -k test_the_write_lands_every_planned_change_and_commits_once`; `uv run pytest -n 2 scripts/tests/test_normalize_content.py app/api/test_operation_execution.py -k test_the_write_lands_every_planned_change_and_commits_once`; the seven conftest files via one representative node of the capability each with `just test-e2e-local` or `just test-file`, not by directory run.

**Stop:** A fixture creates a DB before the root owner; admin cleanup cannot be observed between test end and sweep.

### T3 – Use PG-19 tools for real; only prove snapshot behaviour

**Lane:** A. **Files:** `app/kernel/db/tests/test_migrations.py`, `app/kernel/db/tests/test_roles.py`, `.github/actions/container-upgrade/verify_restore.py` and existing tests in `test_migrations.py`. No behaviour change to `capture_snapshot` while no defect is proven.

- [ ] Print server major and versions of `pg_dump`/`pg_restore`; only a pair with the same major as PG 19 is used. The existing version diagnosis stays; a 17.10 pair is refused before the dump. If the 19 pair is missing locally or in the image, the external installation is released with its location named and without a repo dependency. No fake programs, no PATH replacement, no skip.
- [ ] Run real dumps/restore with synthetic data and matching roles; reference and head migration stay. Error roles are not masked by a privileged fallback.
- [ ] `capture_snapshot`: tests for new creation in a missing parent folder (folder is created), file mode `0600` on creation, `--out -` writes only JSON to stdout and no file. An existing file is **characterized**: `O_TRUNC` replaces it; this result is reported, not silently changed into an overwrite prohibition. The same applies to error paths; a contract change would have to be clarified separately.
- [ ] `verify_restore` reads the file path unchanged; a test with that file checks revision and synthetic key. No real data.

```python
# Test oracle (schematic; local observables, new test names; helper names are not existing APIs).
def test_capture_snapshot_creates_parent_and_mode_0600(tmp_path, snapshot_args):
    target = tmp_path / "missing" / "before.json"
    result = run_snapshot_cli(snapshot_args(out=target))
    assert result.returncode == 0
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["revision"] == expected_revision
    assert target.parent.is_dir()
    assert (target.stat().st_mode & 0o777) == 0o600
```

**Proof:** Temporarily remove the major check: the 17/19 test goes red. Temporarily remove `parent.mkdir`: the new-creation test goes red. A change to `O_TRUNC` is tested only after a separate decision, not as an invented fix.

**Commands:** `just test-file app/kernel/db/tests/test_migrations.py`; `just test-file app/kernel/db/tests/test_roles.py`. For external tooling need, installation is an environment step to release, not a gate.

**Stop:** No PG-19 pair available; role check requires privileges the run does not have; file semantics would have to change without a decision.

### T4 – AiRules: two real changes before activation

**Lane:** B as a setup test change while no product defect is confirmed; otherwise A. **Files:** `app/capabilities/setup/web/steps/AiRulesStep.test.tsx`, reading `AiRulesStep.tsx` and `app/capabilities/setup/web/wizardState.ts`. Do not change jsdom dependency; #1685 stays separate.

- [ ] Test drives navigation with delay, changes **role and canon** (e.g. `lektor` and 4 or 5) immediately one after the other, and waits for both observable target values only then. Activation must not count as a substitute for stored state.
- [ ] If the test confirms a lost change, it stays red and describes the order; fix only as Lane A. If the test is too early, it waits for state without softening the rapid sequence.
- [ ] On jsdom 30/31 repeat only in an isolated disposable environment without changing the project lock; note version and result as external observation, not as a reproduced fix.

```ts
// Test oracle (schematic; local observables, new test names; helper names are not existing APIs).
it("test_two_controls_stay_in_url_before_activation", async () => {
  changeRole("lektor")
  changeCanon(4)
  await settledLocation()
  expect(searchParams().get("role")).toBe("lektor")
  expect(searchParams().get("canon")).toBe("4")
  expect(nextButton()).toBeEnabled()
})
```

**Proof:** Temporarily omit only the canon update while the role stays correct: the new URL check goes red with 3 instead of 4/5. The second mutation analogously omits only the role update. No temporal random claim; revert.

**Commands:** `pnpm --dir web exec vitest run ../app/capabilities/setup/web/steps/AiRulesStep.test.tsx`; for the affected existing E2E node `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_blank_path_binds_every_answer_into_the_novel_row[chromium]'`.

**Stop:** jsdom version unavailable; lost state demonstrably lies in the product, then separate Lane-A fix.

### T5 – Real return path from AI Rules to Structure, values through step 5

**Lane:** A (new browser coverage). **File:** `app/capabilities/setup/e2e/test_setup_e2e.py`; on a confirmed product defect the wizard/router files. Use the existing diagnosis of the setup run, not T11.

- [ ] New test: `test_ai_rules_back_to_structure_preserves_role_and_canon` (confirm name via collect before start). On the AI rules page `AiRulesStep` select `role=lektor` and `canon=4` in the demo path or `canon=5` in the second path. Then click its real back link to `/setup/structure` (step 2), there click the real continue action back to `AiRulesStep`, check selection and URL, then continue to `/setup/connection` and finish setup. Do not use Connection→AI Rules as the checked return path.
- [ ] Demo `dead-signal`, `form=three-act`, `typology=plotter`; `role=lektor`, `canon=4` (demo) or `5` (second path). After completion check the POST field `canon_strictness` and persistence in `users`/`novels` plus the existing bindings from step 5. Visible selection and URL must not fall back to default 3. No `goto` as return path, no fixed wait.
- [ ] On deviation first distinguish wizard state, URL or persistence. Fix only with this evidence as Lane A.

```python
# Test oracle (schematic; local observables, new test names; helper names are not existing APIs).
def test_ai_rules_back_to_structure_preserves_role_and_canon(page, stack, api, ...):
    choose_ai_rules(role="lektor", canon=4)           # start on AiRulesStep, demo path
    activate_the_real_back_link_to_structure(page)     # visible link, no goto
    page.wait_for_url(lambda url: urlparse(url).path == "/setup/structure")
    params = parse_qs(urlparse(page.url).query)        # order-independent
    assert params["role"] == ["lektor"] and params["canon"] == ["4"]
    activate_the_real_continue_from_structure(page)    # back to AiRulesStep
    assert selected_ai_rules(page) == ("lektor", 4)
    activate_the_real_continue_to_connection(page)
    assert urlparse(page.url).path == "/setup/connection"
    finish_setup(page)
    assert read_user_and_novel(stack)["canon_strictness"] == 4
    assert api_saved_bindings(api) == expected_demo_bindings(form="three-act", typology="plotter")
```

**Proof:** Temporarily drop only one query parameter in the back link while selection stays intact: the URL check after the return path goes red. Do not test the same loss by changing the test to `goto`. Revert.

**Commands:** `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_ai_rules_back_to_structure_preserves_role_and_canon[chromium]'`; then individually: `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_blank_path_binds_every_answer_into_the_novel_row[chromium]'`; `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_demo_path_keeps_the_archives_identity_and_binds_the_settings[chromium]'`; `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_language_contract_rides_one_home_and_the_chrome_frames_only_the_shelf[chromium]'`; `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_wizard_state_survives_deep_links_and_a_returning_visit_shows_the_shelf[chromium]'`.

**Stop:** Return path only via History API; new surface needed; cause not demonstrated.

### T6 – #1685: narrowly check version-dependent jsdom rounding

**Ownership:** foreign Dependabot branch. Before starting check status/SHA; open means diagnosis to its owner, no adoption. **File:** `app/capabilities/knowledge/web/LoreGraphPage.test.tsx`.

- [ ] External hints are not own results: measure on the actually installed jsdom versions whether **only 31** rounds and 30 does not. Reproduce 501.7611259→501.761 and 1.3070991→1.3071 with version, seed and probe.
- [ ] Only if proven and the error concerns exclusively DOM against raw expected values: compare x/y with `toBeCloseTo(rawX, 2)` and `toBeCloseTo(rawY, 2)`, k with `toBeCloseTo(rawK, 4)`. No 5e-5 tolerance for x/y. DOM against DOM and zoom/reset stay exact (`toBe`).
- [ ] Counter-check against the threshold: a value just outside the permitted rounding must go red, one inside green; swapped DOM rectangles must go red at the strict check. No expansion to other geometry tests.

```ts
// Test oracle (schematic; local observables, new test names; helper names are not existing APIs).
expect(domX).toBeCloseTo(rawX, 2)
expect(domY).toBeCloseTo(rawY, 2)
expect(domK).toBeCloseTo(rawK, 4)
expect(domX).not.toBeCloseTo(rawX + 0.006, 2)
expect(domRectA.left).toBe(domRectB.left)
```

**Proof:** Temporarily set x/y back to four decimal places: the proven jsdom-31 rounding fails; the counter-check exposes the too-wide tolerance. A product defect in transform values would not be a test fix.

**Commands:** `pnpm --dir web exec vitest run ../app/capabilities/knowledge/web/LoreGraphPage.test.tsx`; `just test-e2e-local 'app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py::test_the_knowledge_flow_runs_end_to_end[chromium]'`. No command changes #1685.

**Stop:** 30 rounds too or only 30, the tolerance does not apply without new justification. Deviation in DOM-DOM, zoom or reset is not a rounding case; changes on the foreign branch are excluded.

### T7 – Sentinel: job status and assignment; #1636 separately

**Lane:** tooling diagnosis without Lane-B claim; product fix A. **File:** `app/api/test_operation_execution.py`, test `app/api/test_operation_execution.py::test_cleanup_removes_a_leftover_job_before_a_sentinel_job_runs`. **Original failure:** job 164499769767, finally `failed` instead of `done`; HTTP 200 proves no job status.

- [ ] Read job, run assignment, status sequence, attempt count and error class directly from PostgreSQL; phases: leftover present, cleanup finished, sentinel enqueued, claimed, finished. No payloads/secrets. An HTTP status is only context.
- [ ] First reproduce the sentinel alone with a controlled barrier between cleanup and claim, then with a second explicitly started worker. Check exactly one sentinel job, one attempt and no leftover; on `failed` the error class. Temporarily remove the cleanup effect: the test must go red on status/assignment, not on HTTP.
- [ ] **#1636 separately:** `scripts/tests/test_ai_eval_app_adapter.py::test_an_early_worker_exit_leaves_no_database_behind`. Before/after process exit, classification `worker_failed` vs `worker_exited` and count admin databases; no shared cause claim with the sentinel. Only if an error reproduces there, its own small fix.

```python
# Test oracle (schematic; local observables, new test names; helper names are not existing APIs).
assert observed.status == "done"
assert observed.attempts == 1
assert observed.other_jobs == []
assert admin_databases(prefix=run_prefix) == []
```

**Proof:** Replace the status check with HTTP 200: the test stays green on `failed` and is thus demonstrably insufficient; the real assertion must go red when cleanup is removed.

**Commands:** `just test-file app/api/test_operation_execution.py`; `just test-file scripts/tests/test_ai_eval_app_adapter.py`. No simulated runs, no retry.

**Stop:** Error only with foreign processes/DBs; cause only hidden by longer waiting.

### T8 – Deadline failure: keep the existing no-launch check, inspect the environment

**Lane:** tooling diagnosis without Lane-B claim; product fix A. **File:** `scripts/tests/test_e2e_local.py`, exact failing node `scripts/tests/test_e2e_local.py::test_a_deadline_hit_between_planning_and_launch_answers_4`. Originally job 164488962488, gw1: “Not properly terminated”. `test_local_deadline_includes_selection_and_setup` :425 is **not** the failing node.

- [ ] Do not rebuild the existing control: `in_process=True`, `FakeClock`, `_fake_planner` with `spending_collect`, `clock.advance(500.0)`, `budget_s=300.0`, exit 4, `launches == []`, stderr “budget expired before the run”. The check in `scripts/e2e_local.py:1692-1697` lies before `spawn` :1704-1706.
- [ ] Run the same node in isolation with and without `pytest-xdist` and record setup, test, teardown and process end separately. Preserve the original worker error text and exit code; do not set `gw1` as the cause. Observe own child processes/groups, time source and whether a teardown error hides the test error. No additional wait, no rerun.
- [ ] If the error only appears in the runner/teardown path, fix it there with a reproducing minimal process setup. If only memory/OS pressure appears, document resource measurement and block. #1636 stays with T7.

```python
# Test oracle (schematic; local observables, new test names; helper names are not existing APIs).
assert result.returncode == 4
assert launches == []
assert "budget expired before the run" in capsys.readouterr().err
assert not any(group_is_owned_by_this_run(pid) for pid in remaining_groups)
```

**Proof:** Temporarily remove the clock advance in the planner: exit 4 is no longer hit deterministically; test red. Remove the guard release: the existing guard test goes red. The environment diagnosis must show the original worker error, not only a new error.

**Commands:** `just test-file scripts/tests/test_e2e_local.py`; for the counter-check `uv run pytest -n 2 'scripts/tests/test_e2e_local.py::test_a_deadline_hit_between_planning_and_launch_answers_4' 'scripts/tests/test_e2e_local.py::test_local_deadline_includes_selection_and_setup'`, then the failing node alone with `uv run pytest 'scripts/tests/test_e2e_local.py::test_a_deadline_hit_between_planning_and_launch_answers_4'`. No simulated run.

**Stop:** Cause remains unclear after isolated observation or is only hideable by more time.

### T9 – Worker ownership: separate cases for retry, old owner and deletion

**Lane:** test diagnosis without Lane-B claim; worker/schema fix A. **Files:** `app/kernel/tests/test_jobs.py`, `app/capabilities/writing/tests/test_novel_management.py`, `app/kernel/jobs/worker.py` only after diagnosis.

- [ ] **Case A:** A transient error with `retry_count=1` ends as `JobFailed`; the late return must not write a new attempt or success. Separate from requeue.
- [ ] **Case B:** Worker A pauses before late writing; sweep demonstrably re-enqueues the job, worker B claims and writes. A renewed claim token, not `RUNNING`, proves ownership. A must not overwrite B; recheck for deleted and finished job separately.
- [ ] **Case C:** A running handler holds the existing book lock; after releasing the lock the book is deleted. Only then does the same worker attempt the late `_write`/`_report_progress`. The book stays deleted, no stranded entry. No combined flow of A/B/C.
- [ ] Barrier is observable state; a test interleaved only by timing does not count as proof. If the claim token is missing, that is a design finding.

```python
# Test oracle (schematic; local observables, new test names; APIs not assumed to exist).
before = read_job_snapshot(worker_b_claim_id)   # status, attempt, progress, result for B
run_late_worker_a_return_stranded_and_write()
after = read_job_snapshot(worker_b_claim_id)
assert after == before                           # B stays unchanged
assert read_job_snapshot(deleted_id) is None    # deletion case separate
```

**Proof:** Temporarily check only `status == RUNNING`: A falsely counts as owner, the comparison of B's snapshot goes red. Remove the ownership check on late writing: B's status/attempt/progress/result change, test red. Remove the barrier: no deterministic proof. In the deletion case the snapshot is re-read after book deletion and late write of the same worker.

**Commands:** `just test-file app/kernel/tests/test_jobs.py`; `just test-file app/capabilities/writing/tests/test_novel_management.py`; on schema change additionally the existing writing E2E leg with exact nodes.

**Stop:** Unambiguous ownership impossible without contract/schema change; public job semantics affected.

### T10 – Recovery and comment restore: positive regressions beside the protection switches

**Lane:** A (new E2E coverage), independent of T9. **File:** `app/capabilities/writing/e2e/test_editor_e2e.py`; existing nodes `test_the_protection_switch_round_trips`, `test_the_reader_owns_the_protection_switch`, `test_zen_names_the_degraded_local_protection`. Does not require the writing diagnostics recorder from T11.

- [ ] New positive test `test_confirmed_save_stays_out_of_recovery_after_off_on_reload` beside the protection-switch round trip. Real online save: while the response is pending a draft is present. Then release and await the successful real PUT response, prove the saved body via API, and only then observe the ACK effect: IndexedDB and a freshly loaded reader are empty **before** OFF. Confirm OFF, switch ON again, await visible state, reload; text stays and recovery is empty. Do not suppress ACK in the positive test.
- [ ] Controlled mutation only in the negative proof: temporarily omit ACK, then the draft remains; the test goes red **before** OFF. Keep the negative test from #1697, unsaved draft and old session with fencing. Comment regression from #1682: await the saved body; the restored comment comes from persistence. The already fixed defect stays a regression case.
- [ ] No product fix without a failing new case. Confirmed defect stays Lane A.

```python
# Test oracle (schematic; local observables, new test names; APIs not assumed to exist).
def test_confirmed_save_stays_out_of_recovery_after_off_on_reload(page, stack, api):
    hold_real_put_response()
    assert recovery_draft_present(page)                 # response still pending
    release_successful_real_put_and_await(page)
    assert api_get_saved_body(stack) == saved_text     # real persistence
    assert indexeddb_drafts(page) == []                 # ACK effect, before OFF
    reload_reader(page)
    assert reader_text_has_no_recovery(page)
    switch_protection_off_and_confirm(page)
    switch_protection_on_and_wait_visible(page)
    page.reload()
    assert editor_text(page) == saved_text
    assert recovery_draft_present(page) is False
```

**Proof:** Temporarily omit only ACK while the real save is stored: the draft remains, the positive test goes red before OFF. Remove fencing: the old session overwrites, the separate negative case goes red. The control releases the successful response; an ACK that is too early is not a test mutation.

**Commands:** `just test-e2e-local 'app/capabilities/writing/e2e/test_editor_e2e.py::test_confirmed_save_stays_out_of_recovery_after_off_on_reload[chromium]'`; `just test-e2e-local 'app/capabilities/writing/e2e/test_editor_e2e.py::test_the_protection_switch_round_trips[chromium]'`; `just test-e2e-local 'app/capabilities/writing/e2e/test_editor_e2e.py::test_the_reader_owns_the_protection_switch[chromium]'`; `just test-e2e-local 'app/capabilities/writing/e2e/test_editor_e2e.py::test_zen_names_the_degraded_local_protection[chromium]'`; comment restore `just test-e2e-local 'app/capabilities/writing/e2e/test_comments_e2e.py::test_anchor_drift_shift_stale_restore_roundtrip[chromium]'`. No attach for local recovery states.

**Stop:** Confirmation indistinguishable from sending; test would have to set internal storage; new UI surface needed.

### T11 – Extend the existing Playwright recorder

**Lane:** B within Writing while the module stays there and an additional real consumer is missing; moving it would need new routing. **Files:** `app/capabilities/writing/e2e/persistent_context_diagnostics.py` (class `PersistentContextRecorder`), `app/capabilities/writing/e2e/conftest.py` (:41-97), `app/capabilities/writing/tests/test_persistent_context_diagnostics.py`, `app/capabilities/writing/e2e/test_recovery_delivery_e2e.py` (direct-context cases). Setup continues to use its existing diagnosis.

- [ ] Reuse and extend the recorder first in the existing Writing module, without a duplicate. Move to the kernel only with another real consumer. Real Playwright trace ZIPs, screenshots and notes on console, pageerror and requestfailed events into `test-results`. Every visible page and every context is registered, including the three direct LAN contexts; unregistered contexts are not promised.
- [ ] Failure matrix before/after `close`: error with open context → ZIP, screenshot, notes; setup error before context creation → notes, no invented files; teardown error after closed context → only already saved notes; teardown before close → artifacts. Success creates no files; an error without flag creates no files. An error in the recorder does not replace the test error.
- [ ] Sanitize file names safely; no headers, cookies, storage, URLs with query or free error text. Check trace/screenshot against synthetic secrets before saving; on hit no artifact, the note names only the redaction phase. Separate processes with the real plugin and intentionally failing test cases.

```python
# Test oracle (schematic; local observables, new test names; APIs not assumed to exist).
assert set(path.suffix for path in artifacts) == {".zip", ".png", ".txt"}
assert "Bearer plan-secret" not in all_text_and_trace_entries(artifacts)
assert artifacts_for("success_with_flag") == []
assert artifacts_for("failure_without_flag") == []
assert artifacts_for("setup_failure_before_context") == notes_only()
assert artifacts_for("teardown_failure_after_close") == notes_only()
```

**Proof:** Remove the flag check: an error without flag creates artifacts, the associated comparison goes red. Remove a registered context: screenshot/ZIP count red. Temporarily write an exception containing a secret into it: the scrub test goes red. Remove the close order: the matrix assigns the error wrongly.

**Commands:** `just test-file app/capabilities/writing/tests/test_persistent_context_diagnostics.py`; both tmp_path-only nodes without browser suffix: `just test-e2e-local 'app/capabilities/writing/e2e/test_recovery_delivery_e2e.py::test_recovery_lan_https_trust_boundary'` and `just test-e2e-local 'app/capabilities/writing/e2e/test_recovery_delivery_e2e.py::test_recovery_built_delivery_and_worker_upgrades'`, each once with `NARRE_E2E_TRACE=1` and once without. Setup tests keep their existing diagnosis.

**Stop:** Trace contains a secret despite scrubbing; context is already closed and an artifact is nevertheless expected; product code would need instrumentation.

### T12 – Merge identical test contracts

**Lane:** B only for pure test files without shared helpers; new shared test modules are A. **Scope:** initial finding 169 `*.test.ts(x)`, 473 function declarations, 33 groups of identical normalized bodies; candidates only. Checked are the pairs `rectOf`/`stubViewport` in `web/ui/menu.test.tsx` and `app/capabilities/writing/web/TreeMenu.test.tsx`; `stubMotion` in `web/ui/feedback.test.tsx` and `web/ui/spinner.test.tsx`; `scriptSettings` in `web/routes/__root.test.tsx` and `web/routes/__root.boot.test.tsx`; `watchSettingsFetches` in `web/lib/language.test.tsx` and `web/routes/__root.boot.test.tsx`; `renderWithOpener` in `app/capabilities/writing/web/passageDialogs.test.tsx` and `TreeDialogs.test.tsx`.

- [ ] Share only identical contracts: setup, return, mock restoration, DOM cleanup, error case. Differing `novel`, `sceneRow`, `scriptStatus` stay local. Use #1700 helpers `expectReturned`, `returnedStatus`, `novelRow`, `deadSignalNovel` only with a matching contract. No universal mock layer.
- [ ] If a helper is shared, a clearly named test module arises (proposal) and the lane is determined anew by file count/test-only boundary. Every helper restores spies/globals in `finally`/`afterEach`. Tests in reverse file order and with random test order must not depend on each other.
- [ ] Only the proven pairs, not all 33 groups.

```ts
// Test oracle (schematic; local observables, new test names; helper names are not existing APIs).
afterEach(() => { vi.restoreAllMocks(); cleanup(); })
expect(secondFileRenderedWithoutSetupFromFirst()).toBeVisible()
```

**Proof:** Remove a restoration: the second run goes red. Make a substantively differing contract equal: the existing substantive assertion goes red. Remove an expected `watchSettingsFetches` observation: the associated test goes red.

**Commands:** `pnpm --dir web exec vitest run ui/menu.test.tsx ../app/capabilities/writing/web/TreeMenu.test.tsx ui/feedback.test.tsx ui/spinner.test.tsx routes/__root.test.tsx routes/__root.boot.test.tsx lib/language.test.tsx ../app/capabilities/writing/web/passageDialogs.test.tsx ../app/capabilities/writing/web/TreeDialogs.test.tsx`; then the same files in reverse order. On a Writing test change the Writing E2E leg exactly.

**Stop:** Contracts differ substantively; shared helper would change production code or shared configuration without Lane A.

### T13 – Durations, double costs and honest data provenance

**Lane:** tooling/test data without Lane-B claim; no selection change. **Files:** `scripts/test_durations.json` (247 of 248 test files, missing `app/capabilities/writing/tests/test_persistent_context_diagnostics.py`), `scripts/e2e_durations.json` (51 files plus 5 separate E2E measurements), `web/lib/tokens.test.ts` and callers in `justfile:85-86,237-258` read-only.

- [ ] Cost: `tokens.test.ts` intentionally runs in the fast gate and in coverage. Measure runtimes separately and record them as cost; no selection, coverage or gate change, no cache trick. `just test-frontend` and coverage only via heavy-slot.
- [ ] Use generator standard mode: `uv run python -m scripts.suite_durations` and `uv run python -m scripts.e2e_durations` (last three matching successful runs) or append numeric IDs. No invented flags. Exit 2 means missing source and is reported; then no value by hand. Include the missing file only if the generator assigns it from matching runs. Do not change the atomic write.
- [ ] Check provenance: reproduce the generated file with the same sources in a disposable copy; every entry must match file and job. Missing assignment is not replaced by an estimate.

```python
# Test oracle (schematic; local observables, new test names; helper names are not existing APIs).
assert set(json.loads(durations_path.read_text())) >= {
    "app/capabilities/writing/tests/test_persistent_context_diagnostics.py"
} or generator_reported_missing_source
assert manual_estimates_added == 0
```

**Proof:** Mutate a generated value in a copy: the byte comparison against a rerun with the same IDs goes red. A missing assignment is reported as missing source and not replaced by an invented entry or manually edited file.

**Commands:** `uv run python -m scripts.suite_durations`; `uv run python -m scripts.e2e_durations`; `pnpm --dir web exec vitest run lib/tokens.test.ts`; coverage via `heavy-slot run "coverage web" -- pnpm --dir web test:coverage`. No new gate.

**Stop:** No matching runs; generator cannot assign without a selection change; optimisation requires a gate change.

### T14 – Final measurement, matrix and Owner handoff

**Dependency:** T1–T13 complete or explicitly blocked. No new document/gate in the repo; report in the closing PR.

- [ ] Exact command: `uv run python -m scripts.flake_report --repo jmerifjKriwe/narrare --runs 60 --json`. Save runs and retrievals; count cancelled, running and skipped jobs separately, check `runs_errored == 0` and `errors == []`. Record the earlier audit 735/729/0/6, plan retrieval 744/738/0/6/0.81 %, exclusions as in §0. Moving overlapping windows: no causality, no flake rate.
- [ ] Closing matrix with all six job IDs, cause/status, task, exact test or CI run and remaining uncertainty. Already fixed #1682 and #1697 stand as regression proof, not as open defects. Classify new final failures individually; unresolved ones block the affected branch. Shares only with denominator and exclusions.
- [ ] Compare representative duration and shard skew before/after for the same job types; do not mix aggregates. Targeted red-green mutations in a disposable copy/isolated DB, each reverted. A green run without a matching counter-check does not prove effectiveness.
- [ ] Owner handoff: merged PRs, unchanged gates/selection, confirmed attach decision, blockers and next commands. Merges and auto-merge only by the Owner, no foreign PR.

```python
# Test oracle (schematic; local observables, new test names; APIs not assumed to exist).
report = json.loads(flake_report_json)
assert report["runs_errored"] == 0 and report["errors"] == []
total = report["total"]
assert total["attempts"] == total["first_attempt_pass"] + total["first_attempt_fail_recovered"] + total["first_attempt_fail_final"]
assert all(row["evidence"] for row in closure_matrix)
```

**Proof:** Temporarily remove exclusion counting: the sum of jobs and exclusions does not match; matrix check goes red. Assign an open job to a “fixed” row although no fix exists: evidence check red. Revert.

**Commands:** `uv run python -m scripts.flake_report --repo jmerifjKriwe/narrare --runs 60 --json`; for local gates exclusively `heavy-slot run "verify" -- just verify affected`, severity according to AGENTS. No suite pass from partial runs.

**Stop:** Non-reproducible run, unresolved product defect, foreign DB or unmerged predecessor.

## 5. PR cuts

1. T1 alone (Lane A), then T2 alone. T1 leaves the existing fixture cleanup unchanged; T2 introduces the root owner and dependencies and removes the old deletion only in the same PR. No intermediate state with removed cleanup.
2. T3 separately (tools/snapshot); no file contract change without a decision.
3. T4 (test only if no product defect), T5 (setup, new E2E coverage) and T6 (#1685 only after ownership/reconciliation) in ascending order. T11 is prerequisite for neither T4 nor T5.
4. T7, T8, T9 and T10 separately; #1636 only as its own check, T9 in three separate cases, T10 independently as Lane A.
5. T11 in the Writing module, T12 only after contract equality and renewed lane check, T13 via generator, T14 after Owner merges on fresh `main`.

## 6. Definition of done

A strand is complete only with green independent review before commit, green required CI, resolved threads, Owner merge and fresh `main`: destructive test paths respect ownership and attach; cleanup also works without `app/conftest.py`; PG-19 dump/restore and snapshot are proven; the AiRules return path to step 2 preserves role/canon through step 5; jsdom tolerance is version-based and narrow; sentinel/deadline/worker have a cause or blocker; recovery including comment restore is checked positively and negatively; trace artifacts are safe and complete according to the failure matrix; only identical test contracts are shared; durations have provenance; the closing matrix names every number and uncertainty.