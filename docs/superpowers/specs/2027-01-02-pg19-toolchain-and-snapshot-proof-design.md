# PG-19 client pair and snapshot file proof — design

Date: 2027-01-02
Status: Derived from the implementation plan approved in chat; subject to independent review
Plan: `docs/superpowers/plans/2027-01-01-testsuite-haertung.md` (§1 boundaries, T3)
Predecessors: `docs/superpowers/specs/2027-01-01-test-database-ownership-design.md` (T1, merged in #1707) and `docs/superpowers/specs/2027-01-02-test-session-schema-owner-design.md` (T2, PR #1712)
Architecture: `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`

## Intent

The suite proves real dumps and restores against a PostgreSQL 19 server: the
migration round trip, the fixed reference pair and the actual head
(`app/kernel/db/tests/test_migrations.py`), and a dump and restore under the
runtime role (`app/kernel/db/tests/test_roles.py`). Which client pair ran is
shown nowhere on the green path. Only `test_migrations.py` asks for a
matching pair (`_require_matching_pg_toolchain`, `:2385-2414`), and its
refusal is pinned as pure text (`:2417-2469`), never on the real path;
`test_roles.py` dumps with whatever `pg_dump` PATH offers (`:1184`), which
on this machine is 17.10 and dies inside `pg_dump` against the 19 server
instead of being refused before the dump.

`capture_snapshot`'s file branch
(`.github/actions/container-upgrade/verify_restore.py:199-204`) has no test.
The upgrade proof runs `--out -` and writes the file itself
(`test_migrations.py:2833-2854`); the action redirects stdout and runs
`chmod 644` (`action.yml:294-302`). Nothing states what `--out <file>` does
to a missing parent, a new or an existing file, or on an error.

T3 closes both without a behaviour change: the real pair is printed and
pinned, a missing or wrong pair is refused before any dump in both files, and
the `--out` contract is proven as it is and reported. Line numbers below name
the state at `7e3f2d88e` (`main` `f51eab433` plus T2); T3 starts from a fresh
`main` after #1712 merges, which is that tree. T3 is test-only: no product
module, route, endpoint, schema, migration, workflow or CI selection changes.
`verify_restore.py` stays byte-identical; a defect the characterization
proves is reported and waits for the Owner's decision — a Stop, not a fix.

## Constraints

- `docs/_shared/CONSTRAINTS.md` applies: rule 2 (a maintainer-only tool owes
  integration tests against the real database, never an E2E; the only
  permitted fakes are the two providers), rule 5 (English), the no-flake rule.
- **Not permitted in any form:** a new wait, sleep, `pytest.mark.timeout`,
  retry or rerun-to-green; a loosened or pre-seeded flake baseline; `skip` or
  `xfail`; a mock of the database — every snapshot test reads its revision
  and provider key from a real database; a fake `pg_dump`/`pg_restore` on
  PATH or a shim standing in for a PATH tool; a CI selection change
  (`scripts/affected.py` untouched, `scripts/` stays inert, no workflow or
  `Dockerfile` edit — `app/kernel/tests/test_check_pins.py:212-215` pins the
  client steps).
- pytest's defaults stay: `timeout = 30` (`pyproject.toml:166`),
  `filterwarnings = error` (`:163-165`). `scripts/flake_baseline.json:1372-1377`
  may only shrink; `scripts/test_durations.json` is not hand-edited (T13).
- T1's guard and T2's lifetime rules stay as merged (below). T3 creates and
  drops only process-owned databases through the existing helpers.
- Real runs only against an own short-lived PostgreSQL 19 sandbox; never
  `127.0.0.1:5433`, no foreign database or process.
- Merges and auto-merge are the Owner's act; no force push, no `--no-verify`.

## Decision

### Model

- **One check, real tools, before any dump.** `_require_matching_pg_toolchain`
  stays the private helper of `test_migrations.py`. It reads the server
  version (`SHOW server_version`), resolves `pg_dump` and `pg_restore` through
  `shutil.which`, runs their real `--version`, and hands both to the unchanged
  diagnosis `_pg_toolchain_refusal` (`:2351-2382`). On the green path it now
  **prints one line** — server version and major, each tool's path and version.
  pytest captures it, so a red dump test shows the pair that ran, and the
  evidence run shows it with `-rA`. On a missing or wrong-major pair it fails
  through `pytest.fail` with the existing diagnosis (paths, versions, server
  major, install hint): a refusal, never a skip.
- **The version response is the only seam.** The new refusal test varies what
  the server reports for `SHOW server_version` and nothing else — the tools,
  their `--version` output and the call order are real. This is the in-file
  precedent's form (`test_roles.py:1037-1050`: "Only the version response
  varies"). No helper signature changes; no fake program, no PATH replacement.
- **`test_roles.py` calls the same check.** The dump test calls it before
  `dump_database` (`:1184`) and before `subprocess.run` is recorded (`:1182`),
  so `calls` still holds only the dump and its acceptance probe. Where the
  helper lives for both files is settled by ruling 1; the plan's file list
  admits no new file.
- **The pair is an environment fact, not a repository dependency.** CI installs
  `postgresql-client-19` and prepends `/usr/lib/postgresql/19/bin`
  (`.github/workflows/_test.yml:79-87`); the image does the same
  (`Dockerfile:67-82`); locally the pair extracted from the pinned image lives
  in `/home/kiesow/.local/pg19-client/bin`
  (`pg_dump (PostgreSQL) 19.0 (Debian 19.0-2.pgdg13+1)`), deliberately off
  the global PATH. The task's commands prepend that directory; nothing in the
  repository names it, and nothing is installed.

### Toolchain rules

1. Only a real pair whose `--version` major equals the server's major is used;
   the server is PostgreSQL 19 (`test_server_major_is_exactly_19`, `:3455-3468`).
2. Every test in the two files that runs `pg_dump` — directly or through
   `dump_database`/`prepare_database(backup=True)`, whose acceptance probe is
   `pg_restore --list` (`app/kernel/db/backup.py:259`) — or `pg_restore`, calls
   the check first. A forgotten caller fails inside the tool; it never passes
   with the wrong pair.
3. A refusal names what ran: tool paths, versions, server version and major.
4. Error roles are not masked: a role error is asserted as the helper's own
   refusal (`require_restored_owner`, `verify_restore.py:161-169`, pinned at
   `test_migrations.py:3232-3282`); no probe reconnects with higher privileges
   to make it pass. The restore runs as `PGUSER`, the privileged migration
   role, with `--no-owner`; the runtime role stays unprivileged
   (`test_roles.py:1136-1240`).

### The `--out` contract, characterized — not changed

`capture_snapshot` (`verify_restore.py:192-205`) reads the revision and the
provider key first (`:193-194`), then writes. The rows are the reading of the
code at `7e3f2d88e`; each is pinned by a test against a real database as it is,
and a row that does not hold is a finding for the report, never a change.

| Case | Today |
| --- | --- |
| new file, missing parent | parent folders created (`:200`); file created with `O_WRONLY \| O_CREAT \| O_TRUNC, 0o600` (`:201`), so its mode is `0o600 & ~umask` (`0600` under the measured umask `0002`); stdout carries the revision only (`:204`); exit 0 |
| `--out -` | stdout is one JSON document `{"revision", "api_key"}` (`:196-198`); no file is touched; exit 0 |
| existing file | truncated **in place** (same inode): content replaced, no tail bytes; **mode unchanged** — `0o600` applies at creation only, a `0644` file stays `0644`; stdout revision; exit 0 |
| database read fails (unknown provider) | `VerificationFailedError` → `error: …` on stderr (`:368-370`), exit 1; no folder, no file |
| path error at the file (a parent component is a file; the target is a directory) | `FileExistsError` (the parent component is a file) and `IsADirectoryError` (the target is a directory), uncaught → traceback, exit 1; no file — the database was read already |
| write fails after open | the previous content is already truncated and lost; a raw `OSError` traceback, exit 1; an empty or partial file remains |

`verify_key` (`:214`) and `verify_restore` (`:237`) read `Path(args.snapshot)`
unchanged; a file written by `capture_snapshot` feeds both and yields the
revision and the synthetic key.

**Reported, not tested** — observations for the Owner, no fix: a symlinked
target is followed (no `O_NOFOLLOW`); the file is not fsynced; the action's
own snapshot file is created by shell redirect and then `chmod 644`
(`action.yml:294-302`), so the
helper's `0o600` never applies on the release path although the docstring
calls the file private (`verify_restore.py:14-16`). A contract change for any
of these needs the Owner's separate decision.

### Reset and lifetime rules T3 keeps (T1, T2)

- The migration gates' `url` fixture keeps its own protocol
  (`app/kernel/db/tests/conftest.py:24-38`): `require_unattached`,
  `ensure_database`, `drop_every_table`, `ensure_extensions`. T2's
  `SchemaOwnerNotLoaded` is never raised there; T3 adds no `schema_owner`
  dependency and no shared-schema reset.
- Scratch databases are minted by `test_database`, ensured and dropped by the
  guarded primitives in the test's own `finally`
  (`_cleanup_run_databases`/`_finish_cleanup`, `test_migrations.py:2680-2703`;
  `_isolated_database`, `test_roles.py:168-179`) — never by a fixture for the
  shared database. The shared run database is dropped only by the repo-root
  `pytest_sessionfinish` (`conftest.py:47-60`, through
  `testsupport.ensured_prefixes()`, `testsupport.py:182`).
- `_fresh_database`'s drop-then-ensure (`:2675-2677`) keeps working on T1's
  mint history; a primary error stays the primary error and a cleanup failure
  is a note beside it. No fixture sweeps a prefix it does not own.

### Counter-proofs

**Positive** — green with the 19 pair first on PATH, own sandbox:

- **P1 provenance.** The check passes and its printed line names the real
  server version and both real tool versions; the majors are equal, and 19.
- **P2 existing proofs unchanged.** `test_dump_and_restore_round_trip`
  (`:2513`), `test_upgrade_dump_restores_reference_pair_into_fresh_target`
  (`:3187`) and `test_upgrade_dump_restores_actual_current_head_into_fresh_target`
  (`:3206`) — reference and head, synthetic prose and a synthetic key.
- **P3 roles.** `test_dump_and_restore_with_roles_keeps_password_out_of_argv_and_logs`
  (`test_roles.py:1136`) is green with the check first; `calls` keeps its
  kind, the password stays out of argv and logs, data and runtime ACLs are
  restored.
- **P4 `--out`.** The contract rows: a new file in a missing parent with mode
  `0600` (`test_capture_snapshot_creates_parent_and_mode_0600`), `--out -`
  writing only JSON and no file, an existing file replaced in place with its
  mode unchanged, and each error row.
- **P5 the file feeds the readers.** `verify-key` and `verify-restore` with the
  file `capture_snapshot` wrote check revision and synthetic key (synthetic
  data only; one Fernet key per run, `:2583-2586`).

**Negative:**

- **N1 wrong major, real path.** The server reports a major that differs from
  the real tools': the check fails with the diagnosis naming the real paths and
  versions, and no dump is attempted (the dump directory stays empty). The
  fake major is derived from the real probes' majors — one above the higher
  of the two installed clients — so the refusal is deterministic whatever
  pair is installed.
- **N2 the real 17.10 pair.** With this machine's default pair first on PATH
  (`~/.local/bin` → `~/.local/pg17-client/bin`,
  `17.10 (Debian 17.10-1.pgdg12+1)`) against the PG-19 sandbox, both plan
  commands refuse every tool-needing test before its dump: no `PGDMP`
  artefact, no `pg_dump` "server version mismatch" text. Log kept; local
  evidence, not a suite pass.
- **N3 no pair on PATH** (in, as a test). The check refuses with `missing from PATH`
  and the server major — never a skip.

**Red, then revert** — each through a backup, restored byte-identically
(`cmp`):

- **R1** remove the major comparison in `_pg_toolchain_refusal`
  (`:2366-2373`): N1 and
  `test_wrong_major_toolchain_refusal_names_tools_versions_and_fix` go red;
  restore, green.
- **R2** remove `target.parent.mkdir(...)` (`verify_restore.py:200`): the
  new-creation test goes red; restore, green; `git diff` shows no change to
  `verify_restore.py`.
- **R3** (sensitivity only, nothing committed): swap `O_TRUNC` for `O_EXCL` —
  the existing-file characterization goes red. `O_TRUNC` itself is changed
  only after the Owner's decision, never as an invented fix.

### Proof obligations

- **Commands, verbatim:** `just test-file app/kernel/db/tests/test_migrations.py`;
  `just test-file app/kernel/db/tests/test_roles.py`. Each runs twice on the
  own sandbox: with `/home/kiesow/.local/pg19-client/bin` first on PATH
  (green, P1–P5) and with the machine default pair (N2, refused before every
  dump). `NARRE_TEST_DATABASE_URL` aims both at the sandbox; `just test-file`
  takes exactly one file. For external tooling need, installation is an
  environment step to release, not a gate — none is needed here.
- **Provenance line in the log:** one direct read-only run,
  `uv run pytest app/kernel/db/tests/test_migrations.py -rA -k toolchain`,
  beside the verbatim commands; the printed server major and tool versions are
  recorded in the evidence. Not a suite result.
- **Red proofs:** R1 and R2 (R3 in, as local evidence), red and green output kept.
- **Budget:** every new test under the default `timeout = 30`; durations
  measured on the sandbox before review; no marker, no sleep.
- **Gates to keep:** `heavy-slot run "T3 check" -- just check` (the flake
  baseline shrinks or stays); `git diff --check`; `verify_restore.py`
  byte-identical.
- **Pins that owe a re-run only if their file changes** (it must not):
  `app/kernel/tests/test_release_pipeline.py` — the action fake prints JSON and
  ignores `--out` (`:4534-4540`), helper order (`:5749-5756`), `PGUSER`
  (`:5873-5884`); `app/kernel/tests/test_check_pins.py:212-215`.
- **E2E leg owed:** none. `scripts/affected.py` answers "owes nothing" for both
  test files (unit test files under `app/` are executed by no browser leg).
  Lane A's leg is the real-PostgreSQL-19 integration counter-proofs above
  (CONSTRAINTS rule 2), as in T1 and T2. A change to `verify_restore.py` would
  owe the `settings` smoke suite and is a Stop here.
- **Sandbox hygiene:** before and after each battery `pg_database` on the
  sandbox holds only system databases plus own scratch names; the container is
  removed and verified gone.

### Stop

- No PG-19 pair available locally or in the image (at `7e3f2d88e`: present).
- A role check needs privileges the run does not have (`CREATE ROLE` on the
  sandbox admin connection, `test_migrations.py:3244-3246`): stop and report,
  never a privileged fallback.
- A file semantic would have to change without a decision: every defect the
  characterization proves is reported and waits for the Owner.
- The real-path refusal can be shown only with a fake program, a PATH
  replacement or a skip: N2 stays local evidence and nothing is added to CI.
- A needed edit reaches a workflow, `scripts/`, `scripts/affected.py`, product
  code, `backup.py`, the T1 guard or T2's owner.
- The helper's home needs a file outside the plan's list: the coordinator
  decides before dispatch (a non-test-named file under `app/kernel/` makes
  `scripts/affected.py` owe every suite).

### Coordinator rulings (2027-01-02, before the first dispatch)

Binding for T3; they replace the open decisions this draft carried.

1. **The home of the check used by `test_roles.py` is option (a).** The check
   stays a private helper of `test_migrations.py` (inside the plan's file
   list); `test_roles.py` imports it absolutely
   (`from app.kernel.db.tests.test_migrations import …`). The tests are
   packages (`__init__.py` on every level) and `pythonpath = ["."]` holds the
   default import mode, so no conftest and no non-test file is touched:
   `app/kernel/db/tests/conftest.py` stays byte-identical. Conditions: the
   import has no module-level side effect; ruff and pyright stay clean; both
   verbatim commands stay green. If the import cannot meet them: stop and
   report — never fall back to (b) or (c) unasked.
2. **N2 is local evidence only**, recorded with its log in the report. No
   permanent test discovers a wrong-major pair: CI guarantees only the 19
   pair and the runner's `/usr/bin` holds 16 by accident — such a test would
   be a new environment-dependent failure.
3. **Optional characterizations:** N3 is in, as a test. R3 (`O_TRUNC` →
   `O_EXCL`, sensitivity only) is in, as local evidence for the Owner's
   `O_TRUNC` decision. The failed-write row is in, bounded — only the
   sink-failure precedent's fault-injection pattern, under the default
   `timeout = 30`, `verify_restore.py` byte-identical, and a docstring
   stating it pins current behaviour pending the Owner's decision. The order
   pin (every dumping test calls the check first) is out — a source-text pin
   over test code; N1 and N2 prove the refusal directly. Making "check
   first" structural (a fixture that checks before it hands out a dump) is
   allowed as design, not owed.
4. **The spec travels in T3's commit**: moved (not copied) to
   `docs/superpowers/specs/2027-01-02-pg19-toolchain-and-snapshot-proof-design.md`;
   its status line is T2's wording ("Derived from the implementation plan
   approved in chat; subject to independent review"); this section replaces
   "Decisions for the coordinator".
5. **E2E leg: none owed** by browser suites — `scripts/affected.py` owes
   nothing for unit test files under `app/`. Lane A's leg is the real
   PostgreSQL 19 integration counter-proofs above (P1–P5, N1–N3, R1–R3), as
   in T1 and T2.

Observations for the Owner — verify, report, do not fix: the `O_TRUNC` loss
on a failed write, the action's `chmod 644`, uncaught tracebacks. T3's
report states each with file:line and whether it is proven; the Owner
decides on issues or a Lane-A fix afterwards.

## Out of scope

- Any change to `capture_snapshot`, `verify_key`, `verify_restore`,
  `restore_dump` or `action.yml`: an overwrite prohibition, `0600` on existing
  files, `O_NOFOLLOW`, fsync, an atomic rename, catching `OSError` into
  `VerificationFailedError`, the action's `chmod 644`.
- Installing a client pair anywhere; CI, `Dockerfile` or `justfile` changes.
- `app/kernel/db/backup.py`'s command, acceptance probe and
  `NARRE_BACKUP_TIMEOUT`; the external-pg17 container gate
  (`.github/workflows/_container-gates.yml:460-475`).
- `scripts/test_durations.json` (T13 regenerates it), any gate, any selection.
