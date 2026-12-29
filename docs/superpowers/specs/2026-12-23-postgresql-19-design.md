# PostgreSQL 19 migration design

**Historical design — superseded on 2026-12-28.** The automated migration
tool, promotion machinery and Task 6 were withdrawn. This document retains
the original design and evidence; it does not describe the shipped workflow.
See [the manual installation guide](../../user/install.md#moving-an-existing-installation-from-postgresql-17).

**Original status:** Proposed; Task 1 documentation for review. The 2026-12-23 owner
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
- The coordinator accepted the separate F1 proof after the guide and tests
  landed locally at `e630dc1b`. This lifts the implementation stop. Task 5
  still needs Task 4 and both A5/D7 logs; Task 6 proves the integrated path
  alongside A5 and keeps the workflow `settings` smoke. Task 7 needs all task
  evidence and independent whole-branch review.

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

The accepted separate pre-gate proof used the historical sample
(`dd4b8de714ac`, 39 tables) on disposable 17.12 → 19.0 servers. The raw
command as `app` failed at `pg_trgm` with zero tables; selective restoration
retained 288 of 291 entries and reproduced content, ownership mapping and
effective privileges. An unexpected object or comment blocked restoration.
Task 6 X-H2 supplies the regression proof.

For the split-role Compose path, Task 4 also passes `--no-acl` with the
verified list, restores as the database owner, recreates the standard
runtime relation grants and compares raw owners and ACLs before migration.
The migration command then provisions the runtime login and grants.
The opt-in `prepared_restore_matrix` in
`scripts/tests/test_upgrade_postgres_17_to_19.py` exercises this path with
a six-table synthetic fixture (182 → 179 entries) and separately exercises
prepared-server restoration as `app` on 17 → 17, 17 → 19 and 19 → 19
(one table, 9 → 6 entries). These small fixtures do not prove the full
application upgrade.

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
  presence and reduced diff do not prove semantic equality.

#### Task 4 coordinator amendment

The only exception to raw comparison is the pair of measured grammars below.
Match the table, constraint, column (`notes.note_type` or
`voice_profiles.subject_kind`), CHECK type, validation and enforcement flags.
Parse a nonempty array of single-quoted strings with doubled quote escapes,
wrapped exactly in the fixed varchar and text casts shown for 17 or 19.
Compare the sets of SQL-unquoted strings. Empty lists, E-strings, dollar
quoting, extra casts, functions, expressions, other columns or constraints
and trailing tokens all fall back to raw equality. A changed predicate,
added, removed or replaced literal, changed column nullability or unexpected
catalog object must fail comparison.

##### Measured E3 deparse

```bash
set -euo pipefail
p=pg19t4-$(cut -c1-12 /proc/sys/kernel/random/uuid)
echo "$p"
ids=()
cleanup() {
 for id in "${ids[@]}"; do docker rm -fv "$id"; done
 for kind in container volume network; do echo "$kind remaining:"; docker "$kind" ls $([[ $kind != container ]] || echo -a) --filter name="$p" -q; done
}
trap cleanup EXIT
sql(){ docker exec -i "$p-$1" psql -XqAt -v ON_ERROR_STOP=1 -U postgres -d postgres -c "$2"; }
for v in 17 19; do
 mount=/var/lib/postgresql
 digest=982950097fbc56a7e66f3e2a064d767c7421bd58cf879d9ea1e4be403e2bb837
 if [[ $v = 17 ]]; then mount+=/data; digest=b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd; fi
 id=$(docker run --pull never --network none --tmpfs "$mount:size=256m" --name "$p-$v" -e POSTGRES_HOST_AUTH_METHOD=trust -d pgvector/pgvector@sha256:"$digest")
 ids+=("$id")
 docker inspect --format '{{.Id}} {{.HostConfig.NetworkMode}} {{json .NetworkSettings.Ports}} {{json .Mounts}}' "$id"
 for i in {1..45}; do docker exec "$id" pg_isready -h 127.0.0.1 -U postgres -q && break; sleep 1; done
 sql "$v" "show server_version"
done
sql 17 "create table notes(note_type varchar(16) not null constraint ck_notes_ck_notes_note_type check(note_type IN ('idea','concept','question','other'))); create table voice_profiles(subject_kind varchar(16) not null constraint ck_voice_profiles_subject_kind check(subject_kind IN ('author','character')))"
docker exec "$p-17" pg_dump -U postgres -Fc --no-owner postgres | docker exec -i "$p-19" pg_restore -U postgres --no-owner --exit-on-error --single-transaction -d postgres
for v in 17 19; do echo "$v"; sql "$v" "select conrelid::regclass,conname,pg_get_constraintdef(oid) from pg_constraint where contype='c' and connamespace='public'::regnamespace order by conname"; done
```

Exit 0

```text
pg19t4-813d7426-eac
12bf29482d1bb41ac1e04148742a56399b36f6f2825051db3f55e5b37d7266fd none {} []
17.12 (Debian 17.12-1.pgdg12+1)
1cd94b61d8b36622ac1d1257de9a0c17579f356d9356cc63d126bcd860faa81d none {} []
19.0 (Debian 19.0-2.pgdg13+1)
17
notes|ck_notes_ck_notes_note_type|CHECK (((note_type)::text = ANY ((ARRAY['idea'::character varying, 'concept'::character varying, 'question'::character varying, 'other'::character varying])::text[])))
voice_profiles|ck_voice_profiles_subject_kind|CHECK (((subject_kind)::text = ANY ((ARRAY['author'::character varying, 'character'::character varying])::text[])))
19
notes|ck_notes_ck_notes_note_type|CHECK (((note_type)::text = ANY (ARRAY[('idea'::character varying)::text, ('concept'::character varying)::text, ('question'::character varying)::text, ('other'::character varying)::text])))
voice_profiles|ck_voice_profiles_subject_kind|CHECK (((subject_kind)::text = ANY (ARRAY[('author'::character varying)::text, ('character'::character varying)::text])))
12bf29482d1bb41ac1e04148742a56399b36f6f2825051db3f55e5b37d7266fd
1cd94b61d8b36622ac1d1257de9a0c17579f356d9356cc63d126bcd860faa81d
container remaining:
volume remaining:
network remaining:

```

## Procedure

The separate tool's entry point is `scripts/upgrade_postgres_17_to_19.sh`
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
| D — restore | Create/reuse only bound, tool-owned scratch with matching locale/encoding; no other active restore. Use the verified list and split-role restore described above. Verify source/target fingerprints and decryption; rebuild scratch once after comparison failure, then refuse with both fingerprints retained. |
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

For lost work, an explicit external `--evidence-dir` may locate a moved
archive. Check the regular, non-symlink tar against the selected package
hash, validate its members, manifest, state and previous Compose copy in
private staging, and match the run, project and state and manifest hashes.
Only then journal the resolved location with the same bindings. Replay uses
that location even after a partial installation of work files. Relocating
again during replay requires the exact tar selected by the journal. The
live installation checks still precede any database decision.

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
maintenance. A changed control record marks the target stale without asserting
that user data changed. While holding source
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

If an interruption leaves only the live `promoted` marker, validate its
timestamp, run, bound target identifier and database OID and publish the
promotion evidence before replacing that marker. `return-to-17` then stamps
`returned` on 19; stop target maintenance and the
new stack; recheck the original system identifier and reset the original
database default in isolated legacy maintenance. Stop maintenance, then start
the validated previous Compose file and exact app digest and read the sample
scenes. Record each step before the next. Preserve both volumes.

### Task 4 process-interruption matrix

The CLI tests in `scripts/tests/test_upgrade_postgres_17_to_19.py` use a private
Docker command double and a filesystem write interceptor. Each scenario
traces the writes the CLI actually reaches. A matrix cell starts from the
same fixture and exits the CLI immediately **before** or **after** the named
operation, bypassing normal cleanup. Name each occurrence separately, even
when successive publications replace the same file. Archive boundaries use
stable names independent of the run UUID. Bounded shards partition every
before/after pair without changing the per-test timeout. The rerun checks
the state, manifest and recovery package hashes. For release and return
(including lost work), the double records every Compose start across both
invocations. At each start and at completion, check the exact catalog
marker with run and decision time, parent and cluster owners, both database
read-only defaults, the selected stack and absence of maintenance containers.
Release requires the recorded release time before startup, both owners 999,
and only 19 writable. Return requires step 3 at startup, both owners 1999,
only 17 writable, and step 5 at completion. The double models database
defaults through SET, RESET and rename; it does not exercise PostgreSQL
sessions, role overrides or filesystem permissions. A missing required write
or an unreached cut fails the matrix; an expected refusal needs a tested exit.

| Transition | Persistent write boundaries | Expected continuation; non-applicable boundaries |
| --- | --- | --- |
| Identify / fresh run | Previous Compose copy, initial state and its publication (below); cleanup of a verified leftover container | Re-evaluate resolved bindings; no catalog write, ownership transfer, or volume creation during identify. |
| Quiesce / dump | Previous Compose stop, legacy start, read-only default, dump to partial and final rename, source fingerprint and TOC, legacy stop/remove | Recheck exclusivity; only a published and matching dump can be reused. A stopped Compose source has no Compose stop to repeat. |
| Target switch / admission inspection | Volume creation and target directory setup if absent; for an existing empty cluster, inspector start/stop/remove, admission publication, parent and cluster ownership changes; maintenance start/restart and target binding publication | For an interrupted inspector, require the current run's label, image, mount, user, restart policy, volume labels and offline ownership, and exclusive attachment. Remove only that inspector and repeat admission from disk. No UID 999 exception for normal maintenance or release/return. Rebuild admission evidence only through the admission rule. |
| Restore / fingerprint | Scratch create/drop, scratch/restored/discarded comments, temporary restore list, restore transaction, ACL/role writes where needed, target fingerprint publication | An uncommitted restore may be rebuilt; a committed restore still marked `scratch` is also rebuilt, through the same bound scratch path. Sampling and COPY itself do not persist a fingerprint. |
| Migration / promotion / verification | Migration state and comments, migration participant, migrated fingerprint; atomic promotion transaction and evidence; verification participant start/stop/remove and report publication | State, marker and fingerprint must agree before promotion. The promotion transaction contains all renames and comments: intermediate statements are not durable boundaries, and absent `book` omits the previous database rename. Resume a committed promotion without renaming again. |
| Phase publication | Pending archive replacement, journal replacement, archive replacement, all extracted phase files and `state.env`, manifest, pointer, journal retirement; predecessor artifacts are removed only while publishing the successor | The journal selects an entire bound package for replay until the pointer is published. Unjournaled staging files have no authority. The dump (possibly retained across a crash) has its own acceptance record. |
| Release | Legacy hold, atomic release transaction, release evidence, both maintenance stops/removals, handover cluster then parent, Compose start | Step 5 before removal; later writes replay from bound offline evidence. A subsequent source control-record mismatch before the transaction can mark the run stale; run `upgrade` again. |
| Return 1–5 | (1) `returned` comment and evidence; (2) target stop/remove and new Compose stop; (3) legacy start, reset and stop/remove; (4) previous Compose start; (5) completion after the sample read. Each step publishes state. | Repeat only the permitted continuation. A sample read is not a write. Neither release evidence nor ownership handover belongs to return. |
| Lost-work package restoration | Prepare journal from the bound pointer and verified package before installing any work files; work files, state and manifest, pointer and journal retirement | A second invocation replays even if `state.env` was already installed. An unjournaled pending archive cannot replace the bound package. No dump is recovered. Status uses private preview files only. |
| Size refusal with stopped Compose source | Measure inside isolated maintenance; stop/remove only that exclusive, verified holder on oversize | No Compose stop, protection change or dump. Maintenance cleanup is repeatable after an interruption; the stopped source remains available for manual backup and restore. |

The matrix covers observable process exits with the fake, not device
power loss, internal PostgreSQL transaction boundaries or a live daemon
still executing a command when its client disappears. Disposable staging
files and read-only inspections do not establish state. Physical writes
inside `pg_dump`, tar extraction and recursive `chown` are not individually
intercepted; mixed ownership exercises the documented admission and release
paths. Source ACL and runtime-role writes are inapplicable to the default
fixture and are cut separately with an explicit source grant. The test
report records any other writes not reached by the fake.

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
- **Task 4 amendment, 2026-12-28:** F1 pre-gate accepted. F2 compares
  column nullability structurally. F3 permits only the measured CHECK
  grammars above, with negative probes. F4 retains the corrected catalog
  query. The 5 GiB policy and D13 limits are recorded below.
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

The automated path supports **at most 5 GiB (5,368,709,120 bytes)** of
`pg_database_size` on the source. Refuse larger databases before stopping
the old stack. For larger sources, keep 17 serving while rehearsing a
[manual backup and restore](../../user/install.md#restoring) into a separate
19 server. Budget disk and downtime from that rehearsal. For cutover, stop
writers, take a fresh backup and repeat the verified restore, role checks,
migration and content checks in isolation. Keep 17 intact and prevent
concurrent writes; after writes on 19 begin, recover on 19 only.

If the source stack is already stopped, measure in isolated maintenance.
When the database exceeds the limit, stop and remove only the verified,
exclusive maintenance holder. Leave the old stack stopped and the source
available for the manual path.

This limit governs upgrade admission. If the source grew after promotion,
an authorized return from a stale run still completes. After verifying the
bound returned marker and step 2, measure and close the exclusive legacy
holder even on a retry, finish the reset and cleanup, then record step 3
before starting the old stack. A later upgrade must pass the size check anew.

**Measured** (Task 4, `pg19t4-d7ff25b9-329`, PostgreSQL 19.0, default
`work_mem=4MB`, UTC, ISO YMD, `extra_float_digits=3`, hex bytea):
one million synthetic rows, database 1,178,671,647 B before COPY, table
1,170,751,488 B. Ordered COPY of 1,029,888,896 B to host `sha256sum` took
10.79 s. Server cumulative temp bytes rose from 14,000,000 to 1,053,179,776
(+1,039,179,776 B). Peak sampled combined host RSS was 53,604 KiB
(25 ms sampling of driver, Docker CLI and sha256sum; excludes Docker daemon,
container-side psql and server). The pilot's 19.91 MiB was reader-only
at `work_mem=512MB`.

**Extrapolated policy:** the fivefold scale from the roughly 1 GB stream
to the 5 GiB cutoff is a planning choice. Neither a 5 GiB run nor end-to-end
migration costs were measured. Temp bytes are cumulative writes, not peak
occupancy. Check free space separately for dump and target filesystems.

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
