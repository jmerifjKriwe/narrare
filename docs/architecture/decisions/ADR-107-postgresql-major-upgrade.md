# ADR-107 — Move installations to PostgreSQL 19 by explicit dump and restore

> **Status:** ⛔ Superseded by the owner decision of 2026-12-28 — the automated migration tool, its promotion marker/guard and staged entry-point machinery were removed; the release still runs on PostgreSQL 19 only and compose installations migrate manually as documented in [docs/user/install.md](../../user/install.md). The planning body below is the historical record.
> **Date:** 2026-12-24 (planning decisions 2026-12-23; tool dropped 2026-12-28)
> **Deciders:** Product owner (decisions of 2026-12-23); coordinated plan with isolated pilot diagnostics (2026-12-24)
> **Supersedes:** none
> **Related:** *Narrare v3 architecture design* (2026-12-22), “Authority, compatibility and acceptance”; [PostgreSQL 19 migration design](../../superpowers/specs/2026-12-23-postgresql-19-design.md), [ADR-103](ADR-103-schema-migrations.md), [standing constraints](../../_shared/CONSTRAINTS.md)

---

## Context

Narrare runs on PostgreSQL 17 today with pgvector and schema migrations owned by
Alembic through the application (ADR-103). The 2026-12-23 owner decisions make
the release after the switch run on PostgreSQL 19 exactly: the app refuses
every other server by name, and installations move by manual dump and restore
(the originally planned automated tool with its promotion marker and `release`
boundary was dropped by the owner on 2026-12-28). The old volume is kept until
a successful independent restore on 19, then a deliberate decision by the
operator is required before removal.
The planning body below records the superseded automated design.

The pilot diagnostics (run `pg19diag-bb62107b`, 2026-12-24) ran D1–D14 on
throwaway resources, synthetic data and own images only; the production code
and plan were not changed, no real installation or credential was used, and no
migration occurred. The evidence and its limits are in the pilot report and
English evidence overview; findings F1–F7 are adopted here:

- **Image and topology facts (D1–D3, D8–D10).** PostgreSQL 19 uses PGDATA
  `/var/lib/postgresql/19/docker` with `vector` 1.0.0; the pinned 17 image uses
  `/var/lib/postgresql/data` with `vector` 0.8.7; plain `postgres:19` carries no
  `vector`. The 19 entrypoint exits 1 on data under the old mount. `SHOW
  lc_collate`/`SHOW lc_ctype` are invalid on both majors; clusters default to
  UTF8 / `en_US.utf8` / provider `c`. The confirm run measured a fresh 19
  instance bootstrapped by the current app image (39 tables, revision
  `dd4b8de714ac`, HTTP 200), exclusive stop and maintenance without network
  (open transactions aborted, no legacy port reachable, control record changes
  on restart), permissions under `99:100`, and marker/transaction behaviour.
- **Restore matrix and F1 (D4).** Rows a–e and i restore with equal data,
  sequences, indexes, owners and ACLs; row h fails on its 17 dump with
  `standard_conforming_strings=off` as expected, while its 19 dump compares
  equal. PostgreSQL 18 and 19 record NOT NULL constraints in `pg_constraint`
  (`contype='n'`), PostgreSQL 17 does not: the two 18 sources already carry 21
  `_not_null` rows, so c/d (18→19) differ only by `vector`, while a/b and h/i
  (17 source→19) show the new entries (21 synthetic; 282 on the 39-table
  real-schema 17→19 case). IN-list CHECK deparse text changes too (F3). Row f —
  the prepared hosting topology where extensions are created by the platform
  and restoring role `app` is a non-superuser — **fails with the documented
  restore command** `pg_restore --exit-on-error --single-transaction
  --no-owner`: `ERROR: must be owner of extension pg_trgm` on `COMMENT ON
  EXTENSION pg_trgm IS …`; 0 tables survive. This was measured as `app` on
  17→19; the same failure on 17→17 and 19→19 is expected from the same
  extension-ownership rule, not measured — hence major-independent by
  derivation, not a measured PostgreSQL 19 regression. The prepared-server
  guide and documentation test still need the F1 correction. The current
  Restoring section uses `--no-acl` for the split-role Compose restore; that
  change addresses grants, and is not evidence that the prepared extension
  ownership case has passed.
- **Prepared-schema restore evidence.** On the synthetic 39-table app schema
  (13 tables with one row each, 26 empty, 0 sequences; head `dd4b8de714ac`),
  both verified alternatives restore as `app` with rc=0: (a) a TOC from the
  full `pg_restore --list` with only the three verified `COMMENT - EXTENSION`
  entries (`pg_trgm`, `unaccent`, `vector`) removed and every other verified
  entry retained (291→288 in the 39-table dump; 35→32 in the 6-table probe),
  used with `-L`; (b) `pg_restore --no-comments`. The same abort-on-unexpected
  precondition applies before either variant: the list must contain exactly
  those three `COMMENT - EXTENSION` entries, no other `COMMENT -` entry and no
  unexpected object, or the procedure aborts without restoring. Both yield 39
  tables, 0 sequences, 124 indexes, 163 relations mapped owner `narrare`→`app`,
  unchanged ACLs and all effective privileges for `app` (actual SELECT over all
  39 tables rc=0); on the 6-table probe only the `--no-comments` variant was
  privilege-probed. The raw fingerprint differs only in database name, `vector`
  0.8.7→1.0.0, 282 NOT NULL `pg_constraint` entries (17→19) and the two raw
  CHECK deparse pairs. `--no-comments` would drop future object comments; the
  `-L` path keeps them but requires strict preconditions. Restore by the
  extension owner and dump-side `pg_dump --no-comments` (listed by the
  PostgreSQL 19 documentation) are untested; the dump-side option does not help
  existing archives.
- **Fingerprint F2/F3.** PostgreSQL 18 and 19 record NOT NULL constraints in
  `pg_constraint` (`<table>_<column>_not_null`); PostgreSQL 17 does not. Only
  17→19 comparisons show new rows (21 synthetic; 282 on the real 39-table
  17→19 schema), while 18→19 shows none because the 18 source already carries
  them. Name/presence normalization reduced the diff measurably but proves no
  semantic CHECK predicate equality: replacing a definition with a constant
  hides changed allowed values under the same name. The raw comparison remains
  authoritative.
- **D5 (F5).** On a diagnostic 19 server the migration tests passed (`76
  passed in 58.27s`; server PostgreSQL 19.0, `server_version_num=190000`,
  candidate image `sha256:57e84126…`, `pg_dump` 19.0, uid 99:100). The plan
  command was wrong: `app/kernel/db/testsupport.py:62` reads
  `NARRE_TEST_DATABASE_URL`, and pytest ran inside the candidate image rather
  than `just test-file`. F5 accepts the logged run as historical D5 evidence.
  The deleted env-file content is reconstructed (both URL variables set).
- **D6.** Retrieval parity was measured only as an SQL simulation on a
  synthetic 3-table schema with random vectors: 58 cosine queries and 60 word
  queries (13 non-empty, 47 empty), byte-identical outputs on 17 and 19, same
  plans. The application path with representative embeddings remains open.
- **D7, D11, D12, D14 — pilot dependent/open; current stand separated.** At
  pilot time A5 and Task-5 artifacts were absent. D7's partial candidate probe
  (client 19 boots/reads, 19→19 dump/restore; current client 18 cannot dump a
  19 server) did not replace A5's flow. D11 used a candidate Compose block and
  measured the ownership error and Compose floor v2.26.0; the delivered file
  is owed. D12's candidate fails a read-only start at `CREATE EXTENSION IF NOT
  EXISTS vector`; Task-5 verification code is owed. D14 used candidate Compose
  and `.venv/bin/python -m app.kernel.db.init` (equivalent of `just db-init`);
  delivered file and real `db-init` are owed. **Current stand (2026-12-24,
  after A5 merge #1531):** A5 is merged as `6495b57d2` and
  `.github/actions/container-upgrade/action.yml` now has isolated restore,
  content and decryption verification, and negative probes (coordination
  report); the merged same-major leg on main is still pinned to 17
  (`.github/actions/container-upgrade/action.yml`, 17 image operand), so its green main job log on 17 must be read and D7's
  complete candidate flow on 19 (and its log) remains open; D7 does not wait
  for Task 5. The regular same-major 19 log comes only after the Task 5 flip
  or from an explicitly named separate pre-run. D11/D12/D14 still depend on
  delivered Task-5 artifacts. Coordination reports
  `app/kernel/db/tests/test_migrations.py` as `80 passed`; that is neither a CI
  job log nor D7 and replaces neither the A5 main same-major job log on 17 nor
  the D7 proof.
- **D13.** A 1,000,000-row table (1.02 GB text, 1,116 MB relation) digested in
  14.67 s, streaming 1,029,888,896 B (sha256 `1c6c9c43…`), PostgreSQL temp
  +1.05 GB, host peak RSS 19.91 MiB in the Python reader only (`RUSAGE_SELF`,
  excluding Docker CLI/psql), with `work_mem='512MB'` set (not Task-4
  defaults); not repeated in confirm probes. No supported database size is
  fixed by this probe.
- **D10 and D12 protection limits.** The read-only default can be overridden
  in a session by any role, including non-superuser `ro_user` (`SET
  default_transaction_read_only=off` then INSERT succeeds). It is additional
  protection only; the lock is exclusive ownership of the data directory.

Pins were confirmed by pull: `pgvector/pgvector@sha256:982950097fbc56a7e66f3e2a064d767c7421bd58cf879d9ea1e4be403e2bb837`
(19.0, vector 1.0.0), plain `postgres:19@sha256:a3b48114862b375a73475637947e96ac529f8833eb805f85e9b3c7257e5f03e8`,
pinned 17 `sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd`
(17.12, vector 0.8.7), pinned 18 `sha256:38681dc6eaf55308e2a4c6de392d131652dcfac70e1263e35cd9b5ea3fe39782`
(18.7, vector 0.8.7).

### Current stand (after A5 merge #1531)

Separate from the historical pilot basis above; it updates prerequisites only
and lifts nothing:

- PR #1531 (`ci/upgrade-restore-proof`) merged on `narrare/main` at 2026-12-24
  17:19 UTC as commit `6495b57d2`. A5 is no longer missing or pending.
- Per the coordination report, `.github/actions/container-upgrade/action.yml`
  now contains the isolated restore, content and decryption verification, and
  negative probes. The same-major job on main is still pinned to 17; its
  green main job log on 17 has not been read as evidence yet.
  The regular same-major log on 19 comes only after Task 5
  flips the gate or from an explicitly named separate pre-run, not before.
- Coordination reports `app/kernel/db/tests/test_migrations.py` as `80 passed`;
  this is not a CI job log and not the complete D7 flow on 19, and replaces
  neither the A5 main same-major job log on 17 nor D7. The pilot's measured D5
  stays `76 passed in 58.27s`.
- Still open: the main same-major job log on 17 (merged job pinned to 17) and,
  separately, D7's complete A5 candidate flow on 19 and its log (not blocked on
  Task 5, not circular); D11/D14 with delivered Task-5 Compose files; D12
  with Task-5 verification code; D6 application path; D13 under Task-4
  defaults/CLI-inclusive RSS if claimed. Regular same-major 19 log only after
  the Task 5 flip or from an explicitly named separate pre-run. F1 remains
  class S: Tasks 4–6 stay stopped until the guide/test amendment and the
  separate pre-gate F1 re-establishment proof; no migration is approved; Task 1
  remains incomplete.
- **Basis note (2026-12-25, after pilot #1544):** since #1544 the `llm_calls` table is removed on `narrare/main` (`llm_usage_daily`, `llm_attempt_keys`; Alembic head `b7e4c1a9f203`). The restore and comparison tasks of this decision measure the schema that is current at run time; the historical pilot lines above stay as recorded.
- **Merged deployment baseline:** 19 (#1546, `4759369b4`) provides
  `NARRE_INTERCHANGE_ROOT` and the `archives` mount. 21 (#1549, `a3fcb7767`)
  provides the Compose `migrate` service with `NARRE_MIGRATION_DATABASE_URL`
  and optional `NARRE_FORMER_DB_USER`; runtime takes `NARRE_DATABASE_URL` or
  `NARRE_DB_*`, with `narrare_app` and `NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1`
  in release Compose. 22 (#1552, `deda2f58d`) provides `GET /api/ready`,
  which answers 200/503 without details and is excluded from OpenAPI.
  Use these contracts for the remaining proofs.

---

## Decision Drivers

- Preserve IDs, history, settings, overrides, keys and active jobs across the
  upgrade; refuse unsafe downgrade; prove backup restoration on representative
  data (v3 spec acceptance).
- No silent first installation beside legacy data; no second data store; no new
  dependency, service, rule, hook or mandatory document (standing constraints,
  governance budget).
- The migration is explicit, resumable after interruption, refuses every
  unclear state by name, and keeps a return to 17 lossless until one explicit
  `release`; the planning mandate is no approval to migrate real data.
- One server version after the switch (PostgreSQL 19 exactly); compose-only
  automatic path, while an operator's own server gets a documented transition.
- Restore and comparison must not paper over a known failure or prove equality
  it did not measure (CONSTRAINTS rule 6: evidence or explicit origin).
- No credentials in arguments/logs; throwaway isolated resources for diagnosis.

---

## Options Considered

### Option A — Explicit dump and restore with a separate migration tool (chosen)

A single migration tool identifies the source offline, binds it to the
installation's physical volume, stops the previous stack, controls the 17
cluster exclusively in a `--network none` maintenance container, dumps one
database, restores into a marked scratch database on a new 19 server, compares
content, runs the app image's separate `python -m app.kernel.db.migrate`
entry point against the scratch database, promotes once with its marker in one
transaction, verifies reads in a bound container without published ports, and
holds the migrated data directory under maintenance ownership (`1999`, parent
mode `0700`) with the regular service bound to `999:999` from the release on.
`release` lifts the boundary after an explicit source check and hands the
directory to `999` last; `return-to-17` works only before `release`.

**Pros:** preserves the documented backup/restore toolchain and schema
migrations; supports an explicit, audited state machine and lossless return;
one capability boundary without new infrastructure; matches the owner
decisions.

**Cons:** needs careful ownership/isolation handling during the transition; a
dump requires disk space and downtime; prepared-server restore needs a
corrected documented path (F1).

### Option B — `pg_upgrade` in one container

**Pros:** in-place catalog conversion.

**Cons:** requires both major binaries in one container; in-place or `--link`
operation ends the before-`release` return path; conflicts with the image
entrypoint layout and the explicit release boundary.

### Option C — Image bump / volume in place / dual-major support

**Pros:** no new tool.

**Cons:** PostgreSQL 19 cannot open a 17 cluster in place; the entrypoint exits
on the old mount; a bumped compose service would risk a silent empty start; the
owner decision requires PostgreSQL 19 exactly after the switch, and dual-major
support adds an unapproved compatibility surface.

### F1 sub-options — Restore on a prepared server as non-superuser `app`

- **F1-A documented raw `pg_restore`** — rejected: fails at the three `COMMENT
  ON EXTENSION` entries; 0 tables restored. Measured as `app` for 17→19;
  failure on 17→17 and 19→19 is expected from the same rule, not measured.
- **F1-B restore as the extension owner or superuser** — not selected as the
  documented app path; untested in the pilot and not always available.
- **F1-C `-L` TOC with only the three extension comments removed** — require a
  full `pg_restore --list` with exactly the three verified `COMMENT -
  EXTENSION` entries (`pg_trgm`, `unaccent`, `vector`), no other `COMMENT -`
  entry and no unexpected object; remove only those three lines and retain
  every other verified entry (291→288; 6-table 35→32); abort before either
  variant on any unexpected entry/object; never delete comments wholesale.
  Verified rc=0 with equal data on the 6-table schema and with equal content,
  expected owner mapping (`narrare`→`app`, 163 relations) and all effective
  privileges on the 39-table prepared schema; keeps future object comments.
- **F1-D `--no-comments`** — verified rc=0 with equal data on the 6-table
  schema (privilege probe there only for this variant) and with equal content,
  expected owner mapping (163 relations `narrare`→`app`) and all effective
  privileges on the 39-table prepared schema; accepted as a named alternative
  with the explicit limit that it drops future object comments and the same
  abort-on-unexpected precondition before restoring.
- **F1-E dump-side `pg_dump --no-comments`** — exists per PostgreSQL 19 docs,
  untested in the pilot and does not help existing archives; not a restore
  answer.

### F2/F3 sub-options — Constraint comparison

- **Raw catalog equality including PG 19 `pg_constraint` NOT NULL rows** —
  rejected as the contract: it would reject 17→19 restores because PostgreSQL
  18/19 record NOT NULL constraints that a 17 source lacks (21 synthetic and
  282 on the 39-table real-schema case for 17→19; 18 sources already carry
  them, so c/d 18→19 shows no such delta).
- **Name/presence-only normalization or constant CHECK definitions** — rejected
  as proof: it is a measured diff reduction only and can hide changed allowed
  values under the same name.
- **Structural NOT NULL plus raw CHECK predicate comparison** (chosen):
  compare NOT NULL from column `attnotnull`; compare CHECK predicates as
  definitions, never infer predicate equality from names; refuse unknown
  differences; normalize nothing without a coordinator decision and negative
  probes; raw comparison remains authoritative.

---

## Decision

**We choose Option A for the architecture**, with the decisions of 2026-12-23:
the release runs on PostgreSQL 19 exactly; a compose installation moves by
manual dump and restore into `pgdata19` (the separately started automated tool
planned here was dropped by the owner on 2026-12-28); returning before writes
is possible with the untouched old volume; the old volume is never deleted
automatically and is kept until a successful independent restore on 19,
then a deliberate decision by the operator is required before removal;
every change of database state starts a
new evaluation baseline (A8). A single container with an operator's PostgreSQL
is moved manually as the guide documents, and the app refuses the old server by
name.

**F1 (class S, major-independent by derivation):** the documented restore
command as `app` was measured to fail on a prepared server for 17→19; 17→17 and
19→19 are expected to fail by the same extension-ownership rule, not measured,
so it is major-independent by derivation rather than a measured PG-19
regression. **Choose F1-C, the targeted `-L` path.** Verify the complete
`pg_restore --list` against the expected archive inventory. Require exactly
one `COMMENT - EXTENSION` entry each for `pg_trgm`, `unaccent`, `vector`, no
other comment and no unexpected object. Refuse any unknown deviation before
restoring; remove exactly those three entries and keep every other verified
entry unchanged and in order (291→288; six-table 35→32). Restore via
`pg_restore -L`. The pilot's `--no-comments` comparison is evidence only,
not a supported fallback.

**Tasks 4–6 remain stopped.** Before they can start, correct the prepared-server
instructions in `docs/user/install.md` and their documentation test, and record
the separate [F1 re-establishment proof](../../superpowers/specs/2026-12-23-postgresql-19-design.md#f1--prepared-server-restore-and-separate-pre-gate).
Use separately prepared disposable 19 targets for raw failure, filtered success,
the historical no-comments control and abort on an unexpected entry. Output
must show empty targets after failure/refusal and equal content, expected
ownership and effective privileges after the filtered restore. Task 6 X-H2 is
later regression coverage and cannot satisfy this precondition.

**F2/F3 (class P):** compare NOT NULL structurally via column nullability
(`attnotnull`), not through `pg_constraint` `contype='n'` rows (PostgreSQL 18
and 19 record them; 17 does not, so only 17→19 shows new rows: 21 synthetic,
282 on the real 39-table schema; 18→19 shows none); compare CHECK predicates as
definitions and never infer semantic equality from names; refuse unknown
differences; require negative probes (changed nullability, changed predicate,
changed allowed values under the same name, unexpected object) before any
acceptance. Raw definitions remain authoritative; no CHECK equivalence
exception is approved and the comparator and negative probes are still owed.

**F4:** use `pg_database.datcollate`, `datctype` and `datlocprovider`, not
the invalid `SHOW lc_collate` and `SHOW lc_ctype` commands.

**D5/F5 (class P):** The logged candidate-image pytest run with
`NARRE_TEST_DATABASE_URL` (`76 passed in 58.27s`) satisfies only the
historical D5 evidence requirement for Task 2. It establishes nothing about
full CI, D7, later candidates or an operational migration.

**Historical status (2026-12-24):** this ADR was 🔄 Proposed. Independent re-review and the Lead's
overall assessment are outstanding. Task 1 remains open. F1 still blocks
Tasks 4–6. No migration or release is approved.

---

## Rationale

Dump and restore preserves the documented backup contract and lets the tool
own one explicit state machine instead of an in-place catalog upgrade whose
return path would be lost. Isolating the migrated data directory by ownership
(`1999`, parent mode `0700`) and binding the regular compose service to
`999:999` prevents a regular start from exposing an unreleased promotion
regardless of whether the maintenance container runs; the read-only default is
only additional protection because every role including non-superusers can
override it in a session (D10).

F1's strict alternatives follow the measured evidence: the raw documented
restore was measured to fail as `app` on 17→19 for the prepared topology (17→17
and 19→19 are expected to fail by the same extension-ownership rule, not
measured), while both verified alternatives restore the complete synthetic
39-table schema (13 one-row tables, 26 empty, 0 sequences) with equal content
and all effective privileges under the expected owner mapping (163 relations
`narrare`→`app`) and zero sequences. On
the 6-table probe, privilege checking covered only the `--no-comments`
variant; both variants were data-compared there, and both variants were fully
checked on the 39-table schema. The `-L` path is preferred where object comments
may matter because `--no-comments` would drop future object comments; both are
bounded by the precondition that the list contains exactly three extension
comments, only those three lines are removed while every other verified entry
is retained (291→288; 35→32), and any unexpected entry or object aborts before
restoring. No evidence exists for restore as extension owner or for `pg_dump
--no-comments`, so neither is claimed.

F2/F3's structural comparison avoids both known failure modes: requiring raw
equality would reject correct 17→19 restores because PostgreSQL 18/19 record
NOT NULL constraints in `pg_constraint` that a 17 source lacks (21 synthetic
and 282 on the real 39-table 17→19 case; 18 sources already carry them, so
18→19 shows none); comparing only names would hide predicate changes. The pilot
measured the existing name-based normalization as a diff reduction only, so
negative probes and refusal of unknown differences are part of the guarantee.

D13 measured a useful cost point (1,000,000 rows / 1.02 GB text, 14.67 s,
1,029,888,896 B, 19.91 MiB Python-reader peak RSS, `work_mem='512MB'`), but
does not establish a supported size or CLI-inclusive memory bound; those
remain open if claimed. At pilot time D7, D11, D12 and D14 were dependent on
absent A5/Task-5 artifacts; under Current stand A5 is merged (#1531,
`6495b57d2`) with isolated restore, content/decryption verification and
negative probes, but the main same-major job log on 17 (merged job still pinned
to 17) and D7's complete flow on 19 and its log remain open, the regular
same-major 19 log comes only after the Task 5 flip or from an explicitly named
separate pre-run, D11/D12/D14 still need Task-5 artifacts, and the
coordination-reported `80 passed` in `test_migrations` replaces neither the
job log nor D7.

---

## Consequences

**Positive:**

- One explicit migration path with a named state machine, resumable phases,
  markers in the database catalog, verified handover and lossless return until
  `release`; no silent first start.
- The prepared-server restore selects the targeted TOC path with explicit
  validation and refusal boundaries. The raw failure and the pilot control
  remain part of the evidence.
- Fingerprint comparison is defined structurally for NOT NULL and remains
  honest about CHECK predicates; negative probes make hidden drift fail.
- Measured image digests, entrypoint behavior, privileges, ownership isolation,
  Compose floor v2.26.0 and cost data exist for the implementation tasks.

**Negative / Tradeoffs:**

- F1 class S keeps Tasks 4–6 stopped until the guide/test amendment and
  separate F1 proof. The chosen `-L` path needs strict TOC validation; restore
  by extension owner and dump-side `--no-comments` are untested.
- Any CHECK normalization remains open (class P) and raw comparison stays
  authoritative; names never prove predicate equality.
- A5 is merged (#1531, `6495b57d2`) with isolated restore, content and
  decryption verification and negative probes, but its same-major job on main
  is still pinned to 17: the green main job log on 17 and separately D7's
  complete flow on 19 and its log remain open (the regular same-major 19 log
  comes only after the Task 5 flip or from an explicitly named separate
  pre-run); D11/D12/D14 still need Task-5 code and the delivered Compose files
  (the coordination-reported `80 passed` in `test_migrations` replaces neither
  a job log nor D7); D6 needs the application path with representative
  embeddings; D13 needs Task-4 default `work_mem` and CLI-inclusive RSS if a
  limit is claimed; no supported database size is fixed yet.
- Task 1 is not complete: the dedicated design document is drafted, ADR-107
  is proposed, independent review and the Lead's overall view are outstanding,
  and no commit or release exists.

**Constraints introduced:**

- None beyond the standing constraints: no tenth rule, registry, check script,
  hook, required field or mandatory document; no second data store; no new
  dependency or service.
- The migration tool is not approved for real data by this record.

---

## Implementation Notes

- *PostgreSQL 19 Migration Implementation Plan* (2026-12-23) defines the
  interfaces. The linked design records corrected commands, pilot limits,
  acceptance and task start conditions. Task 1 awaits review, ADR acceptance
  and commit; Tasks 4–6 are stopped by F1. Tasks 2 and 3 need their own start
  decisions.
- Files and interfaces belong to the plan: `scripts/upgrade_postgres_17_to_19.sh`
  (removed 2026-12-28), `app/kernel/db/revisions.py`, `app/kernel/db/bootstrap.py`,
  `docker-compose.release.yml`, `docker-compose.dev.yml`,
  `docs/user/install.md`, `docs/user/troubleshooting.md`,
  `docs/dev/QUICKSTART.md`, and their tests. No product code or migration was
  changed by the pilot or by drafting this ADR.
- F1 procedure for prepared servers: use the targeted TOC path in the Decision.
  Every other verified entry must survive unchanged; the historical
  `--no-comments` control does not ship as an alternative. The independent
  pre-gate proof and matching guide/test amendment precede Tasks 4–6.
- F2/F3 comparison: NOT NULL via `pg_attribute.attnotnull`; CHECK predicates
  via raw `pg_get_constraintdef` (authoritative); unknown differences refused;
  negative probes mandatory; normalization only by coordinator decision and
  never by replacing definitions with a constant.
- Evidence source for accepted findings: pilot report and English evidence
  overview of run `pg19diag-bb62107b` (2026-12-24), which records limits and
  reconstructed commands; no machine paths or secrets belong in repository
  documents.
- Still required before any release:
  corrected prepared-server instructions and doc tests, the separate pre-gate F1
  re-establishment proof, full Task-4/5/6 implementation and proofs, the main
  A5 same-major job log on 17,
  D7's complete candidate flow on 19 and its log with merged A5 (#1531,
  `6495b57d2`; regular 19 log only after the Task 5 flip or a separately named
  pre-run; the reported `80 passed` in `test_migrations` is not a substitute),
  D11/D14 with delivered Compose, D12 with Task-5 code, D6 application path,
  D13 default-settings measurement if claimed, field trials and the full review
  gates named by the plan.

---

## Review Trigger

- [ ] When the F1 guide/test amendment
      and separate proof are recorded (before Tasks 4–6; not Task 6 X-H2).
      Revisit any proposed CHECK equivalence rule only with a positive control
      and mandatory negative probes.
- [ ] When A5's green main job log on 17 is read and, separately, D7's complete
      candidate flow on 19 and its log are recorded, enabling the Task-6
      cross-major proof. The regular same-major 19 log comes only after the
      Task 5 flip or from an explicitly named separate pre-run. D7 does not
      wait for Task 5; the reported `80 passed` in `test_migrations` is neither
      a job log nor D7.
- [ ] When Task-5 delivered Compose files and verification start exist, so D11,
      D12 and D14 can run without candidate stand-ins.
- [ ] When the prepared-server restore instructions in `docs/user/install.md` or
      their documentation tests change, or restore by the extension owner / `pg_dump
      --no-comments` is measured.
- [ ] When representative embeddings exercise the application retrieval path
      (D6) or a supported database size/memory bound is claimed (D13 under
      Task-4 defaults and CLI-inclusive RSS).
- [ ] When PostgreSQL 19 or the restore/ownership topology changes, or before
      any release or any migration of real data.
