# Session schema owner until session end — design

Date: 2027-01-02
Status: Derived from the implementation plan approved in chat; subject to independent review
Plan: `docs/superpowers/plans/2027-01-01-testsuite-haertung.md` (§2 "Test lifetime", T2)
Predecessor: `docs/superpowers/specs/2027-01-01-test-database-ownership-design.md` (T1, merged in #1707)
Architecture: `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`

## Intent

T1 bounds destructive test SQL to databases this process owns. Who creates the
process's shared database, and who drops it, still depended at the base
(`f51eab433`; line numbers below name that state) on which conftest happened
to be imported: `app/conftest.py:55-71` created it through an autouse session
fixture and `app/conftest.py:145-153` dropped the recorded names only when
that fixture ran; `scripts/tests/test_normalize_content.py:136-137` asked
`sys.modules` whether `app.conftest` was imported;
`scripts/tests/test_measure_writing.py:658-659` dropped every recorded name in
a `finally`. A run that collects `app/` but selects no `app/` test therefore
leaves its database behind until the next run's sweep reclaims it, and a
script-only run drops from a fixture.

T2 makes the lifetime independent of `app/conftest.py`: a root `conftest.py`
owns creation on demand and deletion at session end for `app` and
`scripts/tests`; a reset whose owner was never loaded fails closed with
`SchemaOwnerNotLoaded` instead of running unprotected. T2 is test-only: no
product module, route, endpoint, schema or migration changes.

## Constraints

- `docs/_shared/CONSTRAINTS.md` applies, especially the no-flake rule: no new
  wait, timeout (`pytest.mark.timeout`, sleeps) or retry; a flake is fixed at
  its cause. No gate, selection or `scripts/affected.py` change; `scripts/`
  stays inert. No CI selection change.
- T1's guard stays as merged (see "T1 rules T2 keeps"). T2 adds lifetime
  bookkeeping in front of it; it changes no refusal, right or lock.
- `--noconftest` stays what keeps `just test-docs` and `just test-pure`
  database-free (`justfile:186-194`, pinned by
  `app/kernel/tests/test_ci_contracts.py:638-650`); `--confcutdir` stays out.
- Real runs only against an own short-lived PostgreSQL 19 sandbox: no SQL
  mocks, no shared or foreign database, no cleanup of foreign processes.
- Merges and auto-merge are the Owner's act; no force push, no `--no-verify`.

## Decision

### Lifetime model

- **Process = session.** With xdist every worker is its own process with its
  own run token, names, fixtures and session end; the controller creates
  nothing. Names are minted by `test_database()` at import and touch no
  server; a database exists only after the guarded `ensure_database`.
- **Root `conftest.py`, inert on import.** pytest loads it for `app`,
  `scripts/tests` and — because rootdir is the repository — every E2E run
  including `e2e/shell`. It defines no autouse fixture and changes no
  environment, profile or name at import. The import-time decisions (the
  per-run URL, the hypothesis profile, the two fakes) stay in
  `app/conftest.py`; script-only and E2E-only runs get no database.
- **`schema_owner` — session-scoped, on demand.** Its setup calls
  `require_unattached` first, then `ensure_database(test_database())` for the
  shared default-prefix database, then registers the owner in the process
  (`app/kernel/testing/db_fixtures.py`) before control returns to the
  requesting fixture — so the owner stands before the first reset. Every
  suite's `schema` fixture depends on it explicitly.
- **Deletion only at session end.** The root `pytest_sessionfinish` calls
  `drop_run_databases()` when the process is not attached and has run
  `ensure_database`. It replaces `app/conftest.py`'s `_created`-gated hook and
  covers the shared database, E2E stack databases, `narrare_v2_migrations` and
  test-local names alike, after every fixture teardown — the order today's
  hook already had: engines disposed, stacks stopped. No fixture drops a
  database any more. A rejected alternative is the owner fixture's own
  finalizer: it would run before `_dispose_shared_engine` tears down and
  would not cover a process that created other names without requesting the
  owner.
- **Lifetime is creation, not import.** `sys.modules`, `_created` and the
  presence of a minted name prove nothing. Collection-only sessions, idle
  xdist workers and `--noconftest` runs never reach the server.
- **Fail closed.** `SchemaOwnerNotLoaded(RuntimeError)` lives beside
  `require_schema_owner(context)` in `app/kernel/testing/db_fixtures.py`.
  `rebuild_schema(database)` and `reset_tables()` call it before any
  connection. `init.reset_schema`, `ensure_database`, `Stack` preparation, the
  migration gates and E2E stacks never call it: their protocols are their own.
- **Attach as in T1.** An attached process refuses at `require_unattached`
  before any I/O, registers nothing, and the session finish does nothing.
  Non-destructive helpers and the active chat attach stay usable.
- **mutmut sandbox.** `pyproject.toml` `[tool.mutmut] also_copy` gains the
  root `conftest.py`; otherwise the four selected kernel folders lack the
  owner fixture and every database test errors at setup.

### Reset rules per area

Statements and scopes stay as they are; T2 adds the dependency only.

| Area | Session `schema` | Per test | Changed by T2 |
| --- | --- | --- | --- |
| chat, knowledge, notes, planning, prompts, settings, writing (`tests/conftest.py:15-25`) | `schema(schema_owner)` → `rebuild_schema(DATABASE)` | autouse `reset_tables()` | dependency and helper call |
| setup (`tests/conftest.py:15-30`) | dependency on `schema_owner`, body unchanged | `TRUNCATE novels, chapters, users CASCADE` (:29) | dependency only; the statements stay |
| api (`conftest.py:108-156`) | `schema(schema_owner)` → `ensure_database_head()` | head check, `TRUNCATE jobs, llm_attempt_keys, llm_usage_daily` (:141) | dependency only |
| kernel, opt-in (`conftest.py:21-43`) | `schema(schema_owner)` | `empty_tables`: `TRUNCATE jobs, users CASCADE` (:43) | dependency only; nothing autouse |
| updates (`conftest.py:34-47`) | autouse `schema(schema_owner)` | `TRUNCATE users CASCADE`, local user (:45) | dependency only |
| migrations (`db/tests/conftest.py:21-38`) | own module fixture, own prefix | — | nothing; the session finish drops the name as today |
| `scripts/tests` (no conftest) | `normalizer_schema(schema_owner)`, `measure_writing_schema(schema_owner)` → `rebuild_schema(DATABASE)` | their own rows | both drops removed; no `sys.modules` |
| E2E suites and `e2e/shell` | stacks prepare their own databases | `Stack.reset_database` | nothing; the root conftest creates nothing there |

A setup or reset error stays the primary error; a cleanup failure is reported
additionally (`drop_run_databases` keeps its per-name stderr reporting) and
never replaces it. A `try/finally` in a script fixture covers only resources
the fixture itself created.

### Where the lifetime signal lives (ruling 4)

The ruling's preferred path — needing no lifetime signal at all — does not
hold on the code: `test_database()` registers every minted name in
`_RUN_DATABASES` (`app/kernel/db/testsupport.py:358-360`), so
`drop_run_databases()` would open one admin connection per minted name
(`_drop` → `admin_name_lock`) for a process that only minted and created
nothing. A state read is unavoidable; the accessor is the ruling's sanctioned
fallback.

The session finish reads no private state: `app/kernel/db/testsupport.py`
gains a minimal public read-only accessor,

    ensured_prefixes() -> frozenset[str]

returning the once-per-prefix sweep bookkeeping `ensure_database` keeps (the
record that this process reached the server). The root finish calls
`drop_run_databases()` only when that set is non-empty, so a process that
minted names but ensured none — a collection-only session, an idle xdist
worker — opens no connection at session end. The accessor changes no refusal,
right or lock, and carries a pin
(`scripts/tests/test_schema_owner.py::test_ensured_prefixes_reports_what_ensure_database_reached`).

### Proof obligations

- **Real runs, plan commands verbatim:** `just test-file scripts/tests/test_schema_owner.py`;
  `just test-file scripts/tests/test_normalize_content.py`; `just test-file scripts/tests/test_measure_writing.py`;
  `uv run pytest scripts/tests/test_normalize_content.py app/api/test_operation_execution.py -k test_the_write_lands_every_planned_change_and_commits_once`;
  the same with `-n 2`; the capability conftests through one representative
  node each (`just test-e2e-local` or `just test-file`, never a directory run).
  The `-k` node lives in `scripts/tests/test_normalize_content.py:220`; the API
  file is collected only, which is the plan's "app loaded at collection, its
  tests disabled" case.
- **Observation:** a receipt plugin in the child records the name of every
  database the child creates (it wraps `testsupport.ensure_database` at
  `pytest_configure`, observation only); the parent intersects those names
  with `pg_database` in its admin query, which runs after the process ended
  and before any sweep, and finds them absent. OIDs are read only for the
  keeper's keep-its-OID check. A live-owner database in the swept prefix (the
  parent's own) keeps its OID: foreign processes keep their databases. The
  child environment goes through `synthetic_child_env`
  (T1's CI finding: a child must not inherit the worker's xdist identity).
- **Red, then revert:** remove the dependency from `normalizer_schema` — the
  run ends with `SchemaOwnerNotLoaded`, not green. Remove the deletion from
  the session finish — the follow-up query finds exactly one recorded ID
  after process end. Foreign IDs are neither expected nor changed. Both
  mutations go through a backup and are restored byte-identically (`cmp`).
- **Without I/O:** with the connection paths blocked (T1's interception
  preamble), a reset without owner raises `SchemaOwnerNotLoaded` and records
  no connection attempt; a collection-only session records no attempt either.
- **Errors:** an error before the first `yield` and a reset error are checked
  separately; each stays the primary error and cleanup is reported beside it.
- **Under the default budget:** the oracle runs under pytest's `timeout = 30`
  (`pyproject.toml:166`). Measured on the sandbox before implementation: the
  plan's `-k` command runs in 7.79 s as a whole `uv run` child process, so the
  oracle fits the budget without forbidden means.
- **Gates to keep:** `just test-docs`, `just test-pure` (`--noconftest`), the
  T1 pins (`test_destructive_ownership.py` and `test_db_session_dispose.py:21-55`
  (both edited; see deviations), `test_testsupport.py`,
  `test_stack_process_cleanup.py:640-665`,
  `test_affected.py:292-297`), `test_new_capability.py:93-114` with a new
  assertion that the scaffolded conftest depends on the owner, the writing
  attach refusal, and `just check` through `heavy-slot`.
- **E2E leg owed:** the real-PostgreSQL integration counter-proof above
  (test infrastructure owes integration tests, CONSTRAINTS rule 2), plus one
  real browser node through `just test-e2e-local` proving the root conftest is
  harmless in an E2E run — the Setup node T1 used
  (`app/capabilities/setup/e2e/test_setup_e2e.py::test_the_blank_path_binds_every_answer_into_the_novel_row[chromium]`).
  The attach nodes stay with the container gate in CI.

### Stop

- A fixture creates a database before the root owner; admin cleanup cannot be
  observed between test end and sweep.
- The oracle cannot be brought under the default timeout without a forbidden
  means; or the root conftest cannot stay inert for E2E runs.
- A needed change reaches `init.reset_schema`, the T1 guard or product code.

## Implementation deviations from the draft

- **Public accessor instead of a private `_SWEPT` read.** The draft's
  parenthetical named `testsupport._SWEPT` as the finish's lifetime record;
  coordinator ruling 4 (binding, recorded in the brief) forbids a private
  cross-module read and sanctions a minimal public read-only accessor.
  Implemented as `ensured_prefixes()` in `app/kernel/db/testsupport.py:182`
  with the pin named above.
- **Owner check ordering in `reset_tables`.** The check stands behind the
  T1 refusals (`require_unattached`, `require_owned_name`) and before any
  connection (the admin name lock is the first one), so T1's attach and
  unregistered-name refusal semantics — the entry tables in
  `test_destructive_ownership.py` — are unchanged.
- **T1's two positive `reset_tables` child scripts** (`test_destructive_ownership.py`:
  the owned-database reset proof and the admin-lock host-binding proof) call
  `activate_schema_owner()` now: the owner check they exercise is T2's new
  precondition, and the children play the repo-root owner's part. Their
  subjects — reset semantics and lock binding — are unchanged. This edit
  reaches into a T1-owned test file; it is forced by ruling 6 (the check
  lives in `reset_tables`) and touches no refusal test.
- **Receipt/OID split.** The draft's "the subprocess records name and OID" is
  implemented as: the child records the name (receipt plugin), the parent
  maps names to OIDs in its own admin query — one honest observation path,
  no second engine in the child.
- **Two test files request `schema_owner` directly.** `test_db_session_dispose.py`
  (both tests) and the parent-side default-database check in
  `test_destructive_ownership.py::test_reset_tables_resets_owned_database_and_seeds_local_user`
  talked to the shared engine relying on `app/conftest.py`'s removed autouse
  creation; they ask the repo-root owner for the database now, so they stay
  green in isolation (both files re-run green standalone). The scaffold
  template annotates `schema_owner: None` for the same reason — pyright
  refuses the bare name.
- **Line moves.** The `-k` node is at `:220` now (`import sys` went with the
  fixture drop); kernel/updates conftest refs shifted by one line; the
  `app/conftest.py` refs above describe the pre-T2 base state; the `[tool.mutmut]`
  block ends at `pyproject.toml:237` (one entry added).

## Out of scope

- Changing what any suite truncates; routing the raw kernel, updates, setup or
  API `TRUNCATE` statements through `reset_tables`.
- E2E stack lifetime, the migration gates' and AI-Eval's own protocols,
  `e2e/shell/conftest.py`'s explicit drop (idempotent with the root finish).
- `scripts/test_durations.json` (T13 regenerates it), any new gate, any
  selection change.
