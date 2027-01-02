# Snapshot write contract: atomic, private, one error line — design

Date: 2027-01-02
Status: Approved by the Owner in chat (scope and approach); implementation follows the plan
Issues: #1717, #1718, #1719
Plan: `docs/superpowers/plans/2027-01-02-snapshot-write-contract.md`
Predecessor: `docs/superpowers/specs/2027-01-02-pg19-toolchain-and-snapshot-proof-design.md`
Architecture: `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`

## Intent

The pre-upgrade snapshot is the helper's record of the database revision and the
synthetic provider ciphertext. Today the `--out <file>` branch truncates an
existing target before the new JSON is durable, and the release action writes
the file with a shell redirect and then makes it world-readable. Three defects
share one contract:

- **#1717** — a failed write loses the previous snapshot content and escapes as
  a raw `OSError` traceback instead of the script's `error: …` line.
- **#1718** — an unusable `--out` path (`FileExistsError`, `IsADirectoryError`)
  escapes as a raw traceback instead of the script's `error: …` line.
- **#1719** — the action captures via `--out -` into a redirect and runs
  `chmod 644`, so the snapshot is world-readable on the release path.

The three are fixed in one Lane A change because the atomic write in
`capture_snapshot` rewrites the exact operations whose errors #1718 reports, and
because fixing the release path requires changing how the action both writes
and delivers the snapshot.

## Goals

- A failed snapshot write leaves the previous target content intact, removes
  any temporary file, and reports one `error: …` line on stderr with exit 1.
- A successful `--out <file>` write replaces the target atomically: new inode,
  mode `0600`, no temporary file left behind.
- Path errors at the `--out` file surface like every other refusal of the
  script: one `error: …` line, exit 1, no traceback, nothing created beyond
  what already existed.
- The release action keeps the snapshot at mode `0600` on the runner, and
  `verify-key` / `verify-restore` read it inside the candidate container via
  stdin (`--snapshot -`), not through a readable mounted file.

## Non-goals

- No error-handling change for `verify-key` / `verify-restore` file reads
  (missing snapshot file, missing synthetic key file, invalid JSON keep their
  current behaviour).
- No `O_NOFOLLOW`, no fsync durability contract beyond the snapshot write
  itself, no snapshot format change.
- No change to the `--out -` stdout contract (one JSON document on stdout, no
  file touched).
- No schema, migration, route, API or capability change.

## Constraints

- `docs/_shared/CONSTRAINTS.md` rule 2: a `.github/actions/` change owes the
  `settings` smoke suite as its E2E proof; the helper's own tests are real
  database integration tests, not E2E.
- Rule 5: English in code, tests and docs.
- No new waits, retries, skips or baseline changes; a failing test is fixed.
- Heavy gates run only through `heavy-slot run "<label>" -- <command>`;
  inner-loop `just test-file` runs are not slot-gated.
- One PR closes #1717, #1718 and #1719; commits use hidden types (`ci`,
  `chore`) because this is pipeline/tooling work, with the
  `Assisted-by: OpenCode (…)` trailer and no issue numbers in subjects.

## Decision

### `capture_snapshot --out <file>`

1. Read the revision and provider key first, unchanged. A database read failure
   leaves the filesystem untouched.
2. Create the parent directory (`parents=True, exist_ok=True`), then write the
   JSON to a temporary file in the target's directory created by
   `tempfile.mkstemp` (mode `0600`), using `os.fdopen`, `json.dump`, flush
   and `os.fsync`, then `os.replace(temporary, target)`.
3. Any `OSError` from `mkdir`, temporary creation, writing, flushing,
   `fsync` or `os.replace` removes the temporary file (best effort),
   and calls `fail(f"could not write snapshot {target}: {exc}")`. The target's
   previous content and mode are untouched unless `os.replace` succeeded.
4. On success the target has a new inode and mode `0600`, regardless of the
   mode an existing target had, and stdout carries only the revision.
5. `--out -` is unchanged.

The same `try` covers path errors (#1718): a parent component that is a file
raises `FileExistsError`, a target that is a directory raises
`IsADirectoryError` from `os.replace`, and both become the same
`VerificationFailedError` → `error: …` line.

### Readers

`verify-key` and `verify-restore` share one helper:
`read_snapshot_text(source: str) -> str`. When `source == "-"`, it reads
`sys.stdin.read()`; otherwise it reads `Path(source).read_text(encoding="utf-8")`.
Both commands keep accepting a file path.

### Action

The candidate container runs as uid 99 (`Dockerfile:146`) and mounts
`$workdir` read-only; a `0600` file owned by the runner is therefore unreadable
inside it. Passing the snapshot through stdin avoids changing ownership or
mounting the snapshot file readable.

- Capture: run the helper's `--out -` inside a `umask 077` subshell redirected
  to `$workdir/snapshot.json.tmp`; on failure remove the temp and keep the
  existing `$workdir/snapshot.json`, then exit 1; on success `mv` the temp
  over `$workdir/snapshot.json`. No `chmod 644` on the snapshot.
- `verify-key` and `verify-restore`: call `helper -i` and pass
  `--snapshot - < "$workdir/snapshot.json"`, keeping the `$workdir:/upgrade-work:ro`
  mount for `upgrade-synthetic-key` and the dumps only.
- `chmod 644 "$workdir/upgrade-synthetic-key"` stays: the synthetic-key file
  holds a non-secret constant that the container must read from the mount.

### Alternatives considered

- **Serialize first, then truncate in place:** rejected — the JSON is built
  before opening, but a write failure after `O_TRUNC` still destroys the
  previous content.
- **Keep `chmod 644` and leave the action redirect:** rejected by the Owner;
  it leaves #1719 unfixed and leaves the release redirect truncating an
  existing snapshot on a failed capture.
- **Action writes `--out /upgrade-work/snapshot.json` through the mount:**
  rejected — container uid 99 would create a host file owned by uid 99 with
  mode `0600`, which the runner could not read.
- **Change ownership or use ACLs:** rejected — extra host setup and still
  exposes the file to the container mount; stdin is simpler and keeps the
  host file private.

## Consequences

- Replacing an existing snapshot now changes its inode and sets its mode to
  `0600` (previously the inode was kept and an existing mode such as `0644`
  survived). The #1716 characterization tests pinning the old contract are
  rewritten.
- A symlink at the target is replaced as a directory entry instead of being
  followed; the symlink's old target is left untouched.
- The action's previous `snapshot.json`, if present, survives a failed capture;
  on a fresh workdir no target file is created by a failed capture.
- The release snapshot exists only at `0600` on the runner; container readers
  receive the same JSON on stdin.

## Proof

- `app/kernel/db/tests/test_migrations.py`: rewritten `--out` contract tests
  (atomic replacement with mode `0600`, failed write keeps old content, path
  errors become `error: …`, no temporary leftovers) and stdin reader tests for
  both `verify-key` and `verify-restore`.
- `app/kernel/tests/test_release_pipeline.py`: action test proving the snapshot
  file is `0600`, verify calls carry `-i` and `--snapshot -`, no snapshot
  mount path is passed and no `chmod 644` snapshot step remains.
- `just check` through `heavy-slot`; `settings` smoke suite via
  `just test-e2e-local` on
  `app/capabilities/settings/e2e/test_settings_e2e.py::test_the_profile_round_trip_lands_on_the_row[chromium]`.

## Out of scope

The sibling findings written into the T3 design but not owned by these three
issues stay as recorded: symlink following (now changed by atomic replace as a
documented consequence), fsync durability beyond this write, and the
world-readable dump backups and synthetic-key file.
