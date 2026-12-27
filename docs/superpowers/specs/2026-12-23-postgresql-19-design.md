# PostgreSQL 19 migration design

**Status:** Proposed; Task 1 documentation for review. The 2026-12-23 owner
decisions authorize planning. The 2026-12-24 pilot used disposable resources
and synthetic data; this record authorizes neither operation on real data
nor a release. See [ADR-107](../../architecture/decisions/ADR-107-postgresql-major-upgrade.md).
The source is the *PostgreSQL 19 Migration Implementation Plan* (2026-12-23),
including its pilot diagnostics and Task 4 interfaces. The *Narrare v3
architecture design* (2026-12-22), “Authority, compatibility and acceptance”,
requires preservation of prior IDs, overrides, history and active jobs, refusal
of unsafe downgrade and representative backup restoration.

## Diagnostics

Evidence from run `pg19diag-bb62107b`. **Measured** describes what ran.
**Deviating** denotes a different command or environment; **candidate** denotes
a stand-in for an undelivered artifact; **open** denotes an unproved condition.
Commands below identify the effective operations, not a replay script.
The source plan explicitly marks reconstructions: among them the D5 env-file
and first-run script and the decryption command (only its result was logged,
and the throwaway key was deleted). S deviations stop Tasks 4–6 until the
guarantee is re-established; P deviations go to the coordinator before the
dependent task; I results are informative.

| Case | Class | Command or probe | Recorded output and verdict |
| --- | --- | --- | --- |
| D1 — images | P | In the pinned 17, vector 19 and plain 19 images: `echo "$PGDATA"`, `id postgres`, `postgres --version`; SQL `SHOW server_version`, `SHOW server_version_num`, `SHOW server_encoding`, and the catalog queries below. | Measured with corrected catalog command (F4): 17.12 at `/var/lib/postgresql/data`, 19.0 at `/var/lib/postgresql/19/docker`; vector 0.8.7/1.0.0 respectively; plain 19 without vector. Clusters UTF8 / `en_US.utf8` / `en_US.utf8`, provider `c`. `SHOW lc_collate` and `SHOW lc_ctype` errored as unrecognized parameters on 17 and 19. |
| D2 — old mount | I | Start pinned 19 twice with volume at `/var/lib/postgresql/data`: seeded 17, then empty; compare file hash/count. | Measured: both exit 1, “in 18+, these Docker images are configured to store database data”; seeded hash unchanged (1270 files), empty volume still 0 files. |
| D3 — silent start | I | Boot current pilot app (client 18, uid 99:100) against fresh 19, then count tables, check revision/extension and HTTP; search for guard. | Measured red for Task 3: 39 tables, `dd4b8de714ac`, vector 1.0.0, HTTP 200, no guard match. |
| D4 — restore | S/I | `pg_dump --format=custom --no-owner`; `pg_restore --list`; restore with `--exit-on-error --single-transaction --no-owner` into a separate empty database per row; compare fingerprints. | Measured: matrix below. Prepared `app` raw restore failed (F1, S). F2/F3 catalog deltas are not proof that the final comparator passes. |
| D5 — schema gates | P | In candidate app image as 99:100 with `HOME` set and `NARRE_TEST_DATABASE_URL` pointed at the disposable 19 server: `.venv/bin/python -m pytest app/kernel/db/tests/test_migrations.py -v -p no:cacheprovider`. | Measured green with deviating command (F5): `76 passed in 58.27s`, exit 0; server PostgreSQL 19.0 (Debian 19.0-2.pgdg13+1), `190000`, `pg_dump` 19.0; candidate `sha256:57e84126495c88b179fe2256689a442c088d77568c8223296d20d9721c18bfa1`. Deleted env-file content reconstructed (both URL variables set). Decision below. |
| D6 — retrieval | I | `psql` with hand-written equivalents of application cosine and `word_similarity` queries on a synthetic 3-table schema; random 768-dimensional vectors, limit 5, threshold 0.5. | Measured SQL simulation only: byte-identical (320 lines), 58 cosine and 60 word queries (13 non-empty, 47 empty word results), empty/one/three-row cases and equal plan shapes. Real application path, representative embeddings and full `scripts/embedding_eval/corpus/cases-v2.json` gold queries open. |
| D7 — A5 on 19 | P | Partial candidate (only client changed to 19): boot current app on fresh 19, boot/read candidate, try dump with client 18.7 and dump/restore with 19; compare. | Dependent at pilot time, still open for full flow: current app seeded 39 tables at `dd4b8de714ac` without a dump; candidate boot/read worked; 19→19 restore succeeded with two CHECK deparse pairs; client 18.7 against 19.0 failed with version mismatch, exit 3. Merged A5 changes the prerequisite, not this verdict. |
| D8 — exclusive source | S | Hold write transaction, `docker compose stop`, inspect control record with `pg_controldata`; launch maintenance with `--network none`, probe with `docker exec` and a second project-network container; restart previous stack without writes. | Measured: stop exit 0 in 0.19 s, transaction aborted, clean shutdown; only tool backend; DNS/TCP from peer failed, neither port nor ingress; REDO `0/19617F8`→`0/19618E8` after restart, same identifier; Compose project and `pgdata` labels seen; `pg_restore --list` exit 0, 291 entries. Binary dump removed during redaction; text retained. |
| D9 — permissions | S | As app uid/gid 99:100 inspect fresh and initialized 17 volumes mounted read-only at `/legacy-pgdata`; inspect `PG_VERSION` as root. | Measured: fresh `0:0` mode `0755`, listable empty; initialized `999:999` mode `0700`, `PG_VERSION` mode `0600`, not listable; root reads `17`. Unreadable is not evidence of emptiness. |
| D10 — database markers | S | `COMMENT ON DATABASE`, rename, restart and dump/restore; read `shobj_description`; commit and abort the transaction containing `ALTER DATABASE … SET default_transaction_read_only = on`, two renames and two comments; try fresh-session writes. | Measured: markers follow rename/restart, restored copy has no comment, all-or-none transaction, setting follows rename, normal fresh write fails. Both superuser and non-superuser `ro_user` override via `SET default_transaction_read_only=off` and insert. Binary dump removed during redaction; text retained. |
| D11 — ownership transfers | S | `docker compose up -d` with candidate service `user: "999:999"`; isolated `1999:1999` maintenance with `pg_isready` and joined-namespace TCP; verify owner/mode across takeover and handover, attempt ordinary `up` with maintenance running and stopped. | Candidate only: fresh regular and maintenance clusters started, no port published; ordinary start during and after maintenance failed `mkdir: cannot create directory '/var/lib/postgresql/19': Permission denied`, ownership unchanged; healthy after handover. Delivered Task-5 Compose proof remains open (F7). |
| D12 — verification start | S | Candidate boot against read-only promoted DB; 60 s before/after fingerprint and peer access probe. Delivered probe must use `NARRE_MIGRATION_VERIFY=<run>`, `NARRE_UPDATE_CHECK_URL=off`, and no active jobs. | Partial/open: candidate exits 3 at `CREATE EXTENSION IF NOT EXISTS vector`; fingerprint unchanged while app not running, peer has no route. Restore itself succeeded; a trailing removal error caused the misleading `target restore rc=1` log label. Need healthy, isolated, side-effect-free verification with Task-5 code. |
| D13 — digest cost | P | Stream Task-4-style ordered `COPY … TO STDOUT` into SHA-256 for 1,000,000 synthetic rows; measure time, bytes, temporary space and reader RSS. | Measured with limits: 14.67 s, 1,029,888,896 B streamed, `1c6c9c43…`, table 1,170,653,184 B, server temp delta about 1.05 GB, reader peak 19.91 MiB. No capacity bound; see below. |
| D14 — developer target | P | With only candidate Compose `postgres` up, restore a client-17 archive with 19 into `narrare_v2_dev`; run `.venv/bin/python -m app.kernel.db.init`, compare fingerprints. | Candidate: empty initially; source 39 tables at `dd4b8de714ac`, restore and init exit 0; fingerprints byte-identical before/after init. Delivered Compose and actual `just db-init` open (F7). |

**Corrected D1 catalog queries (F4):**

```sql
SELECT datname, pg_encoding_to_char(encoding), datcollate, datctype,
       datlocprovider::text
FROM pg_database
WHERE datname IN ('postgres', 'template0', 'template1')
ORDER BY datname;

SELECT name, default_version, coalesce(installed_version, '')
FROM pg_available_extensions
WHERE name IN ('vector', 'pg_trgm', 'unaccent')
ORDER BY name;
```

**Pull-confirmed pins consumed by Tasks 2 and 5.** The 19 pgvector index
contains amd64 and arm64; product ships amd64. Use digests in deployment and
account for live references in `scripts/check_pins.py`; tags here identify
the tested images.

| Image | Version | Digest | `vector` |
| --- | --- | --- | --- |
| `pgvector/pgvector:1.0.0-pg19` | 19.0 | `sha256:982950097fbc56a7e66f3e2a064d767c7421bd58cf879d9ea1e4be403e2bb837` | 1.0.0 |
| `postgres:19` | 19.0 | `sha256:a3b48114862b375a73475637947e96ac529f8833eb805f85e9b3c7257e5f03e8` | Absent |
| pinned pgvector 17 | 17.12 | `sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd` | 0.8.7 |
| pinned pgvector 18 | 18.7 | `sha256:38681dc6eaf55308e2a4c6de392d131652dcfac70e1263e35cd9b5ea3fe39782` | 0.8.7 |

### D4 restore matrix

Synthetic fixtures included foreign keys, sequences, `jsonb`, `bytea`, vectors,
umlauts and backslashes, an encrypted value and a finished job. For rows a–e
and i, exit 0 and equal data, sequences, indexes, owners and ACLs; catalog
differences are called out separately. All rows except g are class S.

| Row | Source → dump client → restore client → target | Measured result |
| --- | --- | --- |
| a | 17 → 17 → 19 → 19 | Tool and daily archive path; vector upgrade and 21 synthetic NOT NULL catalog rows added. |
| b | 17 → 19 → 19 → 19 | Own-server transition; same catalog deltas as a. |
| c | 18 → 18 → 19 → 19 | Client-18/server-18 archives; only vector differs (18 already records the 21 NOT NULL rows). |
| d | 18 → 19 → 19 → 19 | Own-server transition; same catalog delta as c. |
| e | 19 → 19 → 19 → 19 | Identical on the regular-operation fixture. |
| f | 17 → 17 → 19 → prepared 19, non-superuser `app` | Raw restore exit 1, `ERROR: must be owner of extension pg_trgm` at `COMMENT ON EXTENSION`, 0 tables. Verified alternatives and limits below. |
| g | 19 → 19 → 17 → 17 and 19 → 19 → 19 → 19 | Both exit 0; informative only. Client 19 → target 17 unproved; no downgrade promise. |
| h | 17 with `standard_conforming_strings=off` → 17 or 19 → 19 → 19 | Backslash probe: client 17 dump fails (restore exit 1); client 19 dump restores and compares equal apart from known catalog deltas. |
| i | 17 → 18 → 19 → 19 | Historical automatic archives; NOT NULL delta from 17 and vector upgrade. |

On the pilot's historical app schema (39 tables: 13 one-row, 26 empty;
0 sequences; 124 indexes), both targeted `-L` and `--no-comments` restored as
`app`, exit 0 with equal content, unchanged ACLs, effective privileges and
actual SELECT on all 39 tables; 163 relations mapped owner `narrare` → `app`.
The raw comparison differs in database name, vector version, 282 NOT NULL
catalog rows and two CHECK deparse pairs. Both variants were content-compared
on the six-table fixture; there only `--no-comments` was privilege-probed.
The targeted list had 291→288 entries (39-table) and 35→32 (six-table).
Same-major prepared failures on 17→17 and 19→19 follow by reasoning from
extension ownership, but were not measured. Restore by the extension owner
and dump-side `pg_dump --no-comments` remain untested.

### Current evidence and task boundaries

- A5 merged as #1531 (`6495b57d2`) with isolated restore, content/decryption
  checks and negative probes. BASE's same-major action still uses the pinned
  17 server. Its green **main 17 job log** is owed separately from **D7**:
  run the complete merged A5 seed, pre-migration archive, candidate boot,
  isolated restore and comparison on 19 and retain that job log. D7 can run
  before Task 5. The regular same-major 19 log follows the flip, unless a
  separate pre-run is named. The reported `80 passed` after A5 is neither log.
- The historical fixture is not today's schema: #1544 removed `llm_calls`
  in favor of `llm_usage_daily` and `llm_attempt_keys` (head `b7e4c1a9f203`).
  Use the current schema when proving the delivered system; use the specified
  historical-shaped sample for the separate F1 proof.
- Preserve the deployment baseline: #1546's `NARRE_INTERCHANGE_ROOT` and
  `archives`; #1549's dedicated migration service, `NARRE_MIGRATION_DATABASE_URL`
  and unprivileged runtime role; #1552's `/api/ready`. D11/D14 need delivered
  Compose (the candidate omitted host ports); D12 needs the verification start.
- The current [restore guide](../../user/install.md#restoring) uses `--no-acl`
  in its split-role Compose example, then reprovisions runtime grants through
  the migration role. That example is distinct from the historical F1 probe
  as `app` on a prepared server. Preserve the role/grant contract in the guide
  amendment and test the actual effective privileges in F1's separate proof.
- The historical D5 evidence condition for Task 2 is accepted; Task 2 still
  awaits review/routing. Task 3 awaits explicit start authorization.
  Tasks 4–6 remain stopped by F1. Task 5 also needs the
  Task 2 pins, Task 3 guard, Task 4 tool and both A5/D7 logs; Task 6 proves
  the integrated path alongside A5 and keeps the workflow `settings` smoke.
  Task 7 needs all task evidence and independent whole-branch review.

## Guarantees

These are design contracts; the named tests are obligations, not completed proofs.

| ID | Guarantee and construction | Proof |
| --- | --- | --- |
| G1 | Empty Compose boot requires an explicit one-shot declaration; an unreadable legacy mount cannot attest emptiness. An unbound start refuses an unreleased promotion. | Task 3; X-B1–X-B3, X-B5 and X-A2. |
| G2 | Identify read-only, without creating or guessing a source. Bind it by label or explicit name and by the previous file's resolved mount; use the physical volume. | Task 4; X-B5–X-B7, X-E3. |
| G3 | Hold exclusive source access from effective stop through dump and while release commits. Abort open transactions, recheck jobs/backends in bound maintenance, no network. | D8/D10 limits; Task 4; X-C5/X-C6/X-R2. |
| G4 | Reuse a dump only when its hash and the stopped source's control record still match. Any source restart can invalidate it without writes. | D8; Task 4; X-C4/X-C5. |
| G5 | Promote once; rename and stamp in a single transaction, using the catalog to resume. | Task 4; X-C3. |
| G6 | Target belongs only to maintenance before release. Mode `0700` parent and ordered ownership transfer between maintenance `1999:1999` and regular service `999:999` protect even a stopped target. No network except bound participants; read-only default is additional protection. | D11/D12 on delivered artifacts; Task 4; X-A1/X-A2/X-A2b/X-A2c/X-A3/X-R1/X-F1. |
| G7 | Compare content, sequences, revision, constraints, indexes, ownership/ACLs and jobs. Refuse unexplained drift, require successful decryption and prove post-migration integrity. | Fingerprint and negative probes below; Task 4; X-A1/X-A4/X-E1. |
| G8 | Keep images, client, pin accounting and CI coherent at each transition. Same-major round trip retains its equal-major assertion. | Tasks 2/5 pin and CI contracts, settings smoke. |
| G9 | Archives in the promised matrix have a safe restore procedure; prepared-server path must pass the separate F1 proof before Tasks 4–6. | D4; F1 pre-gate; X-A1/X-H/X-H2 later. |
| G10 | Return requires the bound run's state or verified recovery evidence and invalidates the target first. No return once the `released` marker commits. | Task 4; X-A4/X-R1/X-F1/X-F1b/X-F2. |
| G11 | Every repeated mode has a defined result; unclear state refuses with a named cause. | State and mode tables; Task 4; X-F1/X-F2. |
| G12 | Only one run per installation, independent of work-dir choice. | Installation-local `flock`, current-run pointer and physical-volume labels; Task 4 two-work-dir test. |

### F1 — prepared-server restore and separate pre-gate

The chosen procedure for platform-owned extensions is **targeted `-L`**.
Before executing any restore, verify the full `pg_restore --list` against
the expected archive objects. Require one `COMMENT - EXTENSION` entry each for
`pg_trgm`, `unaccent`, `vector` and no other comment or unexpected object.
Refuse on a missing, duplicate, malformed or unknown entry, or on an
unverified inventory. Remove exactly those three entries; keep all other
verified entries unchanged and in order. Pass the resulting list via
`pg_restore -L` with `--exit-on-error --single-transaction --no-owner`. Do not
retry by dropping more entries. `--no-comments` is a historical comparator,
not an operator alternative: it suppresses object comments wholesale.

**Still due before Tasks 4–6:** amend the prepared-server instructions in
`docs/user/install.md` and the matching documentation test, and record a
separate F1 proof on disposable resources. Use the specified 17-made
historical-shaped app dump and identically prepared empty 19 targets with
platform-owned extensions and non-superuser `app`. Witness the raw command fail
at `pg_trgm` with 0 tables and the filtered restore succeed on its own target
with equal content, expected ownership mapping and actual effective privileges.
The source plan's `--no-comments` control uses another fresh target and the same
TOC precondition; it does not qualify as the chosen path. On a separate fresh
target and archive, prove that an unexpected comment or object refuses before
restore and leaves the target empty. Record commands, outcomes and comparisons.
Task 6 X-H2 is the later regression proof and cannot lift its own start gate.

### F2/F3 — fingerprint and mandatory negative probes

Collect per-table counts and host-streamed digests of ordered row text (`COPY
… TO STDOUT`), sequence `last_value` and `is_called`, `alembic_version`, index
definitions, relation owners/ACLs, job status counts, locale/encoding, and the
sample chapter/scenes. Fix session representation: `TimeZone='UTC'`,
`DateStyle='ISO, YMD'`, `extra_float_digits=3`, `bytea_output='hex'`. Check
extensions against the target's supported versions and check provider keys
by decryption without exposing the key. After migration fingerprint again
and verify the representative data through the application.

- Compare NOT NULL structurally by schema, table and column identity with
  `pg_attribute.attnotnull`; `pg_constraint.contype='n'` (18/19, not 17) is
  not a second equality requirement for that same nullability. This is not a
  blanket exclusion for other constraint types or unexpected objects.
- Compare CHECK predicates as definitions (`pg_get_constraintdef`) with table
  and constraint identity plus relevant enforcement/validation attributes.
  Raw definitions are authoritative. The IN-list differences on
  `notes.ck_notes_ck_notes_note_type` and
  `voice_profiles.ck_voice_profiles_subject_kind` were observed; their names,
  presence and reduced diff do not prove semantic equality. No CHECK rewrite
  is approved here. Until narrowly demonstrated and explicitly approved,
  refuse differing definitions, including suspected deparse-only differences.
- Require separate red probes for a changed column's nullability, a changed
  CHECK predicate, changed allowed values under the same name, and an
  unexpected added or removed object. Require the otherwise equivalent
  fixture to compare green before claiming restore equivalence. These
  comparator probes and the equivalent control are open.

## Procedure

The separate tool's planned entry point is `scripts/upgrade_postgres_17_to_19.sh`
from the installation directory. Modes are `upgrade`, `status`, `release` and
`return-to-17`; all take `--work-dir` (default `./pg19-upgrade`) and may use
`--evidence-dir` (required for `upgrade`, outside the installation).
`upgrade` requires the previous Compose file and previous/app image digests;
it accepts an explicit legacy volume and minimum free-byte thresholds for both
filesystems. Validate resolved Compose, physical mounts and image IDs, not
just `.env`. Refusal is exit 1 with `refused: <cause>`; exit 0 is done and
exit 2 is usage. No credentials in arguments, reports or state.

| Phase | Result and boundary |
| --- | --- |
| A — identify | Resolve both files to the same project and retain volume bindings (database, backups, models, archives); bind the exact old file, app digest, physical 17 volume, version and system identifier without starting a server, using a read-only mount. Check free space and refuse ambiguity. |
| B — quiesce/dump | Check 17, installed extensions, `standard_conforming_strings=on` and no queued/running jobs before stopping and again under exclusive maintenance. Abort transactions on stop; reject other mounts/backends. `--network none`, label `narrare.pg19-upgrade.legacy`, local socket via `docker exec`. Set reversible read-only default, make and validate the custom dump and source fingerprint, stop cleanly and bind the hash to the control record. |
| C — switch/admit | New `pgdata19` at `/var/lib/postgresql`, image default `/var/lib/postgresql/19/docker`. Admit by the phase C admission rule below and refuse foreign or released targets. |
| D — restore | Create/reuse only bound, tool-owned scratch with matching locale/encoding; no other active restore. Use the ordinary restore for the authorized Compose role or the chosen F1 procedure for a prepared server. Verify source/target fingerprints and decryption; rebuild scratch once after comparison failure, then refuse with both fingerprints retained. |
| M — migrate | Run the bound one-shot migration service in the target namespace against scratch, with its separate migration/runtime roles and service mounts. Write state/file evidence first and `migrating`/`migrated` markers last with revision, target OID and digest. Incomplete M rebuilds only the bound scratch via D. |
| E — promote | Recheck target ID/OID, app stopped, exclusive mounts, revision and fresh fingerprint; require the word `promote`. In one transaction set the read-only default, rename any previous DB aside and stamp it, rename scratch to live and stamp `promoted`. Drift discards the tool's scratch and refuses. |
| F — verify | Bound verification container, promoted DB, separate unprivileged runtime role, update check off, no published port. `/api/ready` returns 200, compare representative reads and full before/after fingerprint, prove no jobs or outbound provider/update requests and no route from the project network. Stop verifier, store bound report; wait for explicit `release` or `return-to-17`. |

Catalog markers share literal `narrare-pg19-upgrade ` with the startup guard.
Validate rather than source `state.env`; write files atomically, set markers
last. Serialize by installation lock. At the start of every run the
installation's pointer records the current work dir and `RUN_ID`; a second
work dir is refused while a run exists.

### Recovery package and offline refusal

After every phase that changes the work dir, and after **each** `release` and
`return-to-17` step, refresh the mode-0600
`<evidence-dir>/narrare-pg19-<project>-<run>.tar`: state, bindings, copy of
the previous Compose file, available `source.txt`, `target.txt`,
`target-migrated.txt` and report, with a `SHA256SUMS` manifest. Exclude
`recovery.env`, secrets and `narrare.dump`; phase B cannot start without the
evidence directory. Loss of the dump before promotion repeats phase B.

If the work dir is lost, each mutating mode restores it from the unique
matching package before continuing (`upgrade` before any phase). A readable
catalog selects the run its marker names; an unreadable catalog selects by
the installation pointer's `RUN_ID` **and** the actual offline bindings:
physical volumes by label, legacy system identifier from read-only
`pg_controldata`, target identifier from `pg_controldata` through a root
container, Compose file hashes and bound images. Verify manifest and bindings
before use. Refuse a missing, ambiguous, untrusted or foreign package,
including admission evidence of another run. A catalog marker alone never
authorizes a change; another 17 volume is never unlocked.

With an unreadable catalog the only mutating paths are `upgrade` completing
an interrupted phase C transfer under the admission rule below, and `release`
resuming under the release resume rule with verified offline release evidence;
every other mutating invocation, `return-to-17` included, refuses. `status`
only reports volume owners and whether offline evidence exists. With a
recovered work dir and a readable catalog, continue from catalog state:
before `promoted` repeat B (the dump is absent), at `promoted` run F again,
at `app verified` recheck the source and issue a new report, and a return
interrupted at its initial `returned` marker resumes at step 2.

### Phase C admission rule

Admission never touches the legacy volume and never undoes a release: a
readable `released` marker rules it out. For an absent target or one without
`19/docker`, prepare the parent for uid 1999 in mode `0700`. For an
initialized regular target, inspect from a private network namespace with no
network access as uid 999: prove the project and `pgdata19` labels, major 19
and emptiness — only the system databases and at most an empty `$DB`, no
marker, no further schema or role. Stop the inspection; record and package
the labels, emptiness, `TARGET_SYSTEM_ID` and `TARGET_ADMITTED` before any
ownership change. Transfer offline, only with no attached container and no
`postmaster.pid`: parent first — verify mode `0700` and uid 1999 — then the
cluster.

1. **Parent and cluster wholly 999:** identity and emptiness are never taken
   from a record; re-inspect as 999, refresh the record and package, then
   transfer as above. This also covers an abort between record and parent.
2. **Parent 1999 at `0700`, cluster not wholly 1999** (mixed ownership,
   catalog unreadable for both uids): the only admission case an unreadable
   catalog permits. Require a verified `TARGET_ADMITTED` of the currently
   selected run, an offline `TARGET_SYSTEM_ID` equal to the target's
   identifier, and no offline release evidence; complete only the cluster
   transfer, then prove emptiness again as 1999 before the target container
   starts. Without those checks refuse; nothing is transferred further.
3. **Wholly 1999:** verify parent owner and mode, then admit an empty
   unmarked target anew as 1999 or reuse a target with our marker or a
   matching record. Foreign ownership, unexpected data or a `released`
   marker refuses.

### State table

| State | Durable evidence | Continuation / refusal |
| --- | --- | --- |
| `identified` | Validated work dir only | Repeat A; never create a source volume. |
| `stopped` | Stack stopped, source control record | Resume B in isolated maintenance; don't lift read-only protection. |
| `dumped` | Accepted dump hash and stopped control record | Reuse only with both equal; otherwise discard and repeat B. |
| `switched` | 19 server and matching `TARGET_SYSTEM_ID` | Admit/validate target and continue D; don't switch back implicitly. |
| `scratch` | Own scratch comment or provably bound empty `TARGET` | Reuse, compare or rebuild own scratch only. |
| `restored` | Restore and full comparison | Green → M; red → one rebuild then refuse. |
| `migrating` | Marker, `REVISION_RESTORED`, `TARGET_OID` | Rebuild via D if interrupted; no partial scratch promotion. |
| `migrated` | Marker, `REVISION_MIGRATED`, hash of `target-migrated.txt` | Recheck and promote via E; refuse inconsistent evidence. |
| `promoted` | Bound live marker, uid 1999 still holds target | F; no second rename and no regular service access. |
| `app verified` | Report matching run and target system ID | Explicit decision; repeated `upgrade` checks source before reporting. |
| `stale` | Bound stale marker | New `upgrade` run or return; never release. |
| `releasing` | Committed `released` marker, then `RELEASED_UTC` and verified offline package | Complete offline evidence before removing maintenance; finish handover only when authorized; never return. |
| `returning` | `returned` marker, `RETURN_STEP` 1–4 | Continue from recorded step; reset source default before old stack starts. |
| `returned` | `RETURN_STEP=5` | New run permitted; cannot release returned run. |
| `released` | `released` marker or bound offline proof; target handed to uid 999 | `release` can complete handover/start idempotently; return refused. |

### Mode table

| Mode | Found | Result |
| --- | --- | --- |
| `upgrade` | Intermediate state | Continue by state table; incomplete target takeover resumes only with current admission evidence. |
| `upgrade` | `app verified` | Recheck source like release; same → report, changed → mark `stale`, exit 1. |
| `upgrade` | `stale` or `returned` | Start a new bound run. |
| `upgrade` | `released`, conflicting state, or an open run without recoverable evidence | Refuse by cause. |
| `status` | Any | Read-only: report bound marker/state or `unclear: <reason>` (exit 1). If catalog unreadable report owners and offline evidence. |
| `release` | `promoted` with matching report | Follow release sequence below. |
| `release` | `released` evidence exists offline | Resume only cleanup/handover/start, with no catalog access required. |
| `release` | Readable `released` marker, no offline evidence | Re-create bound offline evidence first while maintenance still serves it. |
| `release` | Unreadable catalog without offline proof, or any other state | Refuse. |
| `return-to-17` | Bound `promoted` or `stale`, or interrupted `returned` | Follow/resume return; completed return repeats safely. |
| `return-to-17` | `released`, unknown or mismatched bindings | Refuse. |

### Release resume rule

`release` checks the source offline and again while holding it exclusively in
maintenance. A changed record marks the target stale. While holding source
exclusivity, commit the target default reset and `released` comment together.
Before removing either maintenance container, validate and package the
released marker evidence from run ID and `RELEASED_UTC`. An interruption before
commit repeats the source checks. After commit, never return to 17. On
every retry, including after a second interruption, use the evidence:

- With verified `RELEASED_UTC` in bound state or in the selected recovery
  package, complete only cleanup, handover and startup without catalog access.
  This includes a lost work dir with cluster already 999 and parent still 1999.
- Without that evidence, require a readable `released` marker for this run.
  Keep or restart the target under maintenance and rebuild the offline
  evidence first. Otherwise refuse and leave both volumes unchanged.

Stop and remove any remaining maintenance containers. Verify no other mounts or
`postmaster.pid`; hand ownership to uid 999 **cluster first, parent last**,
then verify mode `0700`, start the regular stack and confirm the sample read.

`return-to-17` stamps `returned` on 19 first; stop target maintenance and the
new stack; recheck the original system identifier and reset the original
database default in isolated legacy maintenance. Stop maintenance, then start
the validated previous Compose file and exact app digest and read the sample
scenes. Record each step before the next. Preserve both volumes.

## Decisions

- **Owner, 2026-12-23:** after the switch require `190000 ≤ server_version_num
  < 200000` for Compose and external servers alike. 17 is a migration source;
  an external old server transitions before switching the app. No new schema
  revision, model change or change to `backup.py`; retain `vector`, `pg_trgm`
  and `unaccent`.
- **P2/P3:** `NARRE_LEGACY_PGDATA` is set by Compose and points at the read-only
  legacy mount. Compose alone requires `NARRE_NEW_INSTALLATION=true` for a
  deliberate empty first start; remove it afterward. The single-container,
  Unraid and `docker run` paths keep their existing first-start interface.
  `NARRE_MIGRATION_VERIFY=<run>` is only for tool-bound one-off participants.
- **P4/P5:** lossless return only before release; thereafter back up and restore
  on 19. Keep the 17 volume at least until independent restore on 19 succeeds;
  no automatic deletion. Tool, guide and switch ship in one version after
  system proof. Tasks 5/6 are one PR.
- **Coordination, 2026-12-23:** A5 stays same-major until both L1 proofs; verify
  the actual separated roles; use the existing container-upgrade gate for the
  cross-major probe and keep the `settings` smoke. Prove the full promised
  matrix once and again on toolchain changes; continuously prove the tool's
  path, regular 19 backup/restore and the historical 17/18 combination.
  Isolate disposable proof resources, derive the Compose floor from features,
  and measure gate wall time before reducing duplicate setup or adjusting
  budget. No new standing rule, registry, check script, hook, required field
  or mandatory document.
- **Task 1 disposition:** F1 selects the verified targeted list path, with
  proof and documentation/test gate still open. F2–F4 use structural
  nullability, definition-based CHECK comparison and the corrected catalog
  query; the negative probes remain owed. No CHECK equivalence exception
  is recorded.
- **F5 — class P, accepted:** The logged candidate-image pytest run
  (`76 passed in 58.27s`) satisfies only the historical D5 requirement for
  Task 2. It used `NARRE_TEST_DATABASE_URL` for the detached test run and
  invoked pytest directly in the candidate. The original `just test-file`
  instruction described a local wrapper. This evidence does not establish
  full CI, D7, results for later candidates or operational migration readiness.

## Alternatives weighed

- **`pg_upgrade`:** both majors' binaries in one container; `--link` ends the
  lossless return path. Use the same logical archive format as daily backups.
- **Official entrypoint as migration guard:** distinguishes old mount layout,
  but the 19 server needs a first boot and a fresh mount may start empty (D3).
  Use explicit guarded installation and an isolated promotion.
- **Reusing the volume in place:** 19 cannot open a 17 cluster. Retain the old
  volume and a separate target with an explicit handover.
- **`pg_stat_database` or `xmax` as data evidence:** statistics and snapshot
  bounds cannot prove row equality or that a source did not run. Use the
  control record and streamed content/catalog evidence.
- **Read-only default as the only lock:** sessions can override it, including
  non-superusers (D10). Use ownership, private network namespace and exclusive
  maintenance; keep the default only as added protection.

## Supported data volume

No supported database size has been established. D13 measured one synthetic
sample with `work_mem='512MB'`, not Task-4 defaults. The 19.91 MiB peak is
reader-only (`RUSAGE_SELF`, excludes Docker CLI/psql); server temp use went
from 14,000,000 to 1,052,925,824 B. Do not extrapolate a size or memory limit
from it. Check free space on the work/dump and target filesystems; any size
claim needs measurement with Task-4 defaults, CLI-inclusive memory and measured
disk use before a limit is documented or enforced.

## Compose floor

**v2.26.0**, derived in D11 from the Compose release notes: `up --wait` is
from v2.1.1; the `config` naming dates to v2.16.0; `config --format json`
was broken in v2.25.0 and fixed in v2.26.0. Compare the detected version at
tool start and refuse lower. This floor is a feature derivation; the candidate
ownership probe with ports omitted did not verify delivered Compose.
D11 must exercise both transfers and attempts to start the real regular
service while maintenance is running and stopped. D14 must use the delivered
dev file and actual `just db-init`.

## Evaluation conditions

Pin PostgreSQL version, pgvector version and schema revision within any
comparison; a database state change (including restore) establishes a new
baseline and both sides must be measured again, never compared to a previous
state's result. The offline NumPy ranking path in `scripts/embedding_eval`
is separate from actual application retrieval. The plan records changed
HNSW/IVFFlat defaults in pgvector 1.0; Narrare's exact cosine ordering does not
use those ANN indexes. D6 establishes only the SQL sample result; application
cosine and word-similarity paths with representative embeddings and gold cases
are open. No model measurement is part of this documentation delivery.
