# Test database ownership guard for destructive test SQL — design

Date: 2027-01-01
Status: Derived from the implementation plan approved in chat; subject to independent review
Plan: `docs/superpowers/plans/2027-01-01-testsuite-haertung.md` (§2, T1)
Architecture: `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`

## Intent

Destructive test helpers can reach a database they do not own. Under
`NARRE_E2E_ATTACH`, `Stack.reset_database` and `db_rows.reset` truncate the
attached instance's live database through `test_database` and `url_for`.
Outside attach, `drop_every_table`, `drop_database`, `_drop`, `sweep`,
`reset_schema`, `reset_tables`, `Stack._prepare` and `install_empty` are
individually unprotected, a URL may name another database than the one checked,
and setup fixtures can reset without an ownership check. The existing marker
`narrare-run host=… boot=… pid=…`, the per-process names in `_NAMES` and
`_RUN_DATABASES`, the name shape and `require_unattached` already hold every
fact the guard needs.

T1 closes the hole centrally at the destructive primitives. It is a test-only
change: no product module, route, endpoint, schema or migration changes; the
active chat E2E on an attached instance remains usable; existing public
functions keep their signatures and behaviour outside tests. A refusal is safe
defence inside the test infrastructure, not a product API contract.

## Constraints

- `docs/_shared/CONSTRAINTS.md` applies, especially rules 3 and 5 and the
  no-flake rule. Work is English; no new gate, registry, checker or selection
  change.
- The release-process design (2026-11-06) says attach has no reset path against
  the container; the capability-aware-gates design (2026-11-28) keeps the
  attached chat suite on one origin and one database without reset or spawn.
- The existing Writing test expectation that an attached fixture path resets is
  incompatible with that promise and is replaced by a refusal test. A positive
  reset on a process-owned database remains green.
- No SQL mock, no connection to a real/shared test database for the red proof,
  no live mutation, no `WITH FORCE` probe and no cleanup of foreign processes or
  databases. Tests run against their own short-lived PostgreSQL 19 sandbox.
- `prepare_database` and production bootstrap remain untouched. No engine patch.

## Decision

One central ownership guard at the destructive primitives, using the existing
ownership data and a lock only where create, drop and reset can actually race.
No new token, OID platform, public API or redundant wrapper around
`require_unattached`.

### Refusal and ownership rules

- `DestructiveTestDatabaseRefused` lives in `app/kernel/db/refusals.py` —
  a module of its own keeps one stable class identity across
  `importlib.reload(testsupport)`, and `testsupport` re-exports it so every
  existing caller is unchanged — and subclasses `RuntimeError`, so existing
  callers expecting `RuntimeError` keep working while new tests assert the
  specific refusal. `require_unattached(context)`
  raises it and is called directly before any connection by every destructive
  entry; there is no wrapper.
- A process-owned operation requires all of: a name minted by this process
  (`_NAMES`/`_RUN_DATABASES`), the generator's name shape where applicable,
  and a database marker naming this host, boot and pid. A name alone or
  `_NAMES` alone is not proof of ownership. Creation accepts a name this
  process minted earlier even after a successful drop removed its active
  registration, so the legitimate drop-then-recreate caller keeps working;
  normal drop still requires the running registration.
- An attached process and a name that is not registered to this process
  (including one with the wrong shape) refuse with
  `DestructiveTestDatabaseRefused` before any connection. A marker mismatch,
  a foreign host or a target connection bound to another database is recognized
  after read-only identity queries on the admin or verified target connection
  and refuses before any mutation or write; no SQL effect runs before ownership
  is proven. No silent success. Non-destructive helpers (`rows`, `seed_user`,
  `_seed_local_user`, stack acquisition/attach dispatch) stay available, so the
  attached chat E2E still runs.
- `verify_registered_target(connection, name, operation)` checks this process's
  registration, `current_database() == name` and the process marker. Table or
  schema mutations run on that same target connection after the check;
  `drop_every_table`, `reset_tables` and `reset_schema` verify their own target
  before mutating it.

### Separate rights

- **Creation** (`ensure_database` and cross-database creation helpers): only a
  name minted by this process is accepted. Under the name lock it creates and
  marks a missing database; an existing name without this process's marker is
  neither commented nor adopted and is refused. An idempotent call for a
  database already marked by this process remains valid. Active registration
  is set only after ownership is proven; a refusal leaves no active run-owned
  registration. If CREATE succeeds and the marker write fails, only the newly
  created unmarked object proven by its observed OID is compensated; when that
  identity is absent or changed, the helper refuses with a diagnostic naming
  the residual database instead of dropping or adopting it.
- **Normal drop** (`drop_database`, `_drop`, `drop_run_databases`): requires
  running registration, the process marker and the target database identity
  checked on the admin connection. `drop_database` removes the registration
  only after the drop succeeds; a failed drop keeps it. `drop_run_databases`
  keeps its per-name stderr reporting and continues to the next name.
- **Sweep** (`sweep` / `_sweep`): handles crashed runs' databases that are not
  registered in this process. It may drop only a name matching the generated
  shape, carrying a marker naming this host with a provably dead pid, with the
  observed database OID checked under the admin name lock. Prefix alone, a
  live owner, a foreign host, a missing marker or an unshaped name is kept.
  The drop uses the observed OID under the same lock.

### Locking

`admin_name_lock(name)` takes one session-scoped advisory lock keyed
deterministically by the target database name on an admin connection to
`postgres`, never on the target database; it binds to the admin database on
the target/session URL's server, so `reset_tables` and URL-targeted helpers
serialize on the same server they mutate. Every name-based operation acquires
it **once per operation** and passes the acquired lock/context to inner helpers;
an inner helper never takes the same lock again on a second connection. A
competing process uses its own connection to the same admin database and must
wait observably in `pg_locks`.

- Create, normal drop and sweep's check-and-drop take the lock around their
  admin-side name work; no target connection is needed for `DROP DATABASE`.
- A table/schema reset holds the admin name lock on the admin connection while
  the target connection verifies `current_database()` and the marker and runs
  the mutation on that same connection.
- Only concrete concurrency earns a lock; no lock is added to unrelated paths.
  Inner helpers must not deadlock by acquiring the lock twice.

### Protected entries

All destructive test primitives are guarded, including admin and setup paths:
`ensure_database`, `drop_database`, `_drop`, `drop_every_table`,
`drop_run_databases`, `sweep`/`_sweep`, `reset_schema`,
`db_rows.reset`, `reset_tables`, `Stack._prepare`, `Stack.reset_database`,
`_reset_cached_stack`/`_reset`, `install_empty` and the setup E2E
`fresh_instance` fixture. `Stack.reset_database` and `db_rows.reset` refuse
attach themselves rather than relying on a caller. `install_empty` and the setup
fixture also refuse attach directly. Direct SQL paths must go through these
primitives or the same guard; an engine patch is not protection. `drop_schema_objects` guards its own connection (attachment, current
database and ownership marker) rather than being a public unguarded delete
helper. Test tooling that prepares its own stack (screenshots and the
new-capability template) mints its own per-run database through
`test_database` and cleans it up; the generated integration fixture uses the
guarded `reset_tables` primitive, never direct TRUNCATE. Fixed names are never
adopted, and pre-existing fixed-name databases are left untouched. Test
fixtures sweep only their own unique prefixes; raw test cleanup drops only the
database whose OID matches the object the test observed, never restamping or
relabeling ownership.

T1 stops at this guard and the listed test updates. The existing
`app/conftest.py` fixture cleanup stays unchanged. The root `conftest.py`,
the session schema owner and fixture-lifetime rewrite belong to T2 and must not
be introduced here — T2 carries them out in
`docs/superpowers/specs/2027-01-02-test-session-schema-owner-design.md`.

### Proof obligations

- **Red proof without I/O:** a separate process sets the attach configuration
  before import with a synthetic unreachable sentinel URL. Every database
  connection path, sync and async including admin, is intercepted before the
  call and records `UnexpectedDatabaseIO` on any attempt. Every destructive
  entry raises `DestructiveTestDatabaseRefused`; the I/O recorder stays empty.
  This is connection interception, not a SQL mock and not a real DSN.
- **Private PostgreSQL 19 sandbox:** two synthetic databases are created in a
  fresh, short-lived cluster; one is registered in the child, one
  `unregistered_scratch_db` is not. A call against the unregistered sandbox
  refuses and leaves its sentinel table byte-for-byte unchanged. Then mapping
  between the two sandbox databases, `reset_tables` and the positive owned case
  are proven. Dispose of only that cluster.
- **Lock and special rights:** hold the admin name lock and start creation,
  drop and reset; competing processes wait on their own admin connections,
  observable in `pg_locks`, and inner helpers do not re-acquire. Drop has no
  open connection to the target. A dead marker of this run is swept; live owner,
  foreign host and unregistered sandbox stay. `drop_database` removes
  registration only after success.
- **Mutation checks:** disable the marker/registration check in the isolated
  cluster and the unregistered sentinel changes (test red); omit the concrete
  lock and the concurrency case fails; restore. Screen the attach contract by
  asserting the Writing test refusal and keeping a positive owned-database reset
  green. The Setup bounded E2E node and active chat attach nodes in a prepared
  disposable container stay green; chat-attach proof never runs against an
  unisolated environment.

## Out of scope

- T2's root session owner and fixture lifetime rewrite — carried out in
  `docs/superpowers/specs/2027-01-02-test-session-schema-owner-design.md`.
- Any product change needed to make chat attach work; attach already uses the
  non-resetting path.
- Protection from an external superuser outside the test protocol; the target
  connection remains bound to its verified database for table mutations.
- Any new general sandbox platform, CLI, gate or registry.
