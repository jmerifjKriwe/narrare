# Snapshot Write Contract Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A failed snapshot capture keeps the previous snapshot intact and reports one `error: …` line, and the release action leaves the snapshot at mode `0600` while both verifiers read it over stdin.

**Architecture:** `verify_restore.py` writes `--out <file>` through a same-directory temporary file, `fsync` and `os.replace`, converts every filesystem `OSError` in that path to `VerificationFailedError`, and reads `--snapshot -` from stdin through one helper. The composite action captures through a `umask 077` temp file and `mv`, passes the snapshot to `verify-key`/`verify-restore` with `-i --snapshot - < "$workdir/snapshot.json"`, and drops the snapshot's `chmod 644`.

**Tech Stack:** Python 3.14, pytest via `just test-file`, bash composite action, Docker, PostgreSQL integration tests.

**Spec:** `docs/superpowers/specs/2027-01-02-snapshot-write-contract-design.md`

## Global Constraints

- Issues #1717, #1718, #1719 are fixed in one Lane A change and one PR with `Closes #1717`, `Closes #1718`, `Closes #1719`.
- `capture_snapshot --out <file>`: parent creation, temp write (`0600`), `fsync`, `os.replace`; any `OSError` removes the temp and raises `VerificationFailedError` with `could not write snapshot {target}: {exc}`; the target's previous content/mode survive failures; success leaves new inode, mode `0600`, no temp.
- `--out -` stays one JSON document on stdout, no file touched.
- `verify-key` and `verify-restore` accept `--snapshot -` (read `sys.stdin.read()`) and keep accepting a file path; other file-read error handling is unchanged.
- Action: snapshot capture uses `umask 077` into `$workdir/snapshot.json.tmp`, removes the temp on failure, `mv` on success; no `chmod 644` for the snapshot; verifiers use `helper -i` and `--snapshot - < "$workdir/snapshot.json"`; the `$workdir:/upgrade-work:ro` mount stays for the synthetic key and dumps; `chmod 644 "$workdir/upgrade-synthetic-key"` stays.
- English in code, tests and docs (CONSTRAINTS rule 5); no schema, migration, route or API change; no new waits/retries/skips/baselines.
- Gates: `just test-file <path>[::node]` for inner loops; `just check` only via `heavy-slot run "snapshot write contract check" -- just check`; E2E via `just test-e2e-local 'app/capabilities/settings/e2e/test_settings_e2e.py::test_the_profile_round_trip_lands_on_the_row[chromium]'`; exit 75 means blocked, report it and never run the gated command directly.
- Commits use hidden types (`ci(container-upgrade): …`), end with `--trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)"`, carry no issue numbers in the subject, and are made only after the task's checks are green.
- Claim the three issues with `gh issue edit <N> --add-label "status: in-progress" --add-assignee jmerifjKriwe` and an English triage comment before implementation; remove the label when the PR opens with the closing lines.

## Review Focus

- A write that fails after the target was opened (the #1716 fault injection wraps the target handle and raises `OSError(28, "No space left on device")`): expect the previous target text and mode untouched, no temp file, `VerificationFailedError` with the error text. Pinned in Task 1.
- An unusable `--out` path (parent component is a file; target is a directory): expect exit 1, `stderr` exactly one `error: …` line, no `Traceback`, nothing created. Pinned in Task 1.
- Replacing an existing `0644` snapshot: expect new inode, mode `0600`, exact JSON, no tail bytes or temp file. Pinned in Task 1.
- `verify-key` and `verify-restore` with `--snapshot -`: expect the same result as the file path, including negative cases (tampered snapshot, wrong Fernet key, corrupt dump). Pinned in Task 1.
- The action's release path: expect the workdir `snapshot.json` at mode `0600`, `docker-calls` entries for `verify-key` and `verify-restore` carrying `-i` and `--snapshot -`, no `snapshot.json` path argument, and no snapshot `chmod 644`. Pinned in Task 2.

---

### Task 1: Atomic, private snapshot file and stdin readers in `verify_restore.py`

**Files:**
- Modify: `.github/actions/container-upgrade/verify_restore.py` (`capture_snapshot`; `verify_key`; `verify_restore`; imports)
- Test: `app/kernel/db/tests/test_migrations.py` (the `--out` tests around the `_snapshot_source`/`_run_snapshot` helpers, and `_run_verify_restore`/`_prove_upgrade_dump_restore`)

**Interfaces:**
- Consumes: nothing new.
- Produces: `read_snapshot_text(source: str) -> str` in `verify_restore.py` — `"-"` returns `sys.stdin.read()`, otherwise `Path(source).read_text(encoding="utf-8")`; both readers call it. `write_snapshot(target: Path, snapshot: dict[str, Any]) -> None` raises `VerificationFailedError` via `fail(...)` on any `OSError` and performs the temp/`fsync`/`os.replace` sequence; `capture_snapshot` calls it after the database reads. Task 2 consumes the CLI form `--snapshot -`.

- [ ] **Step 1: Rewrite and add the failing tests in `app/kernel/db/tests/test_migrations.py`**

Rewrite the three #1716 characterization tests:

- `test_capture_snapshot_replaces_an_existing_file_atomically_with_mode_0600`: keep the existing 512-byte `0644` target; assert content equals `json.dumps({"revision": revision_value, "api_key": encrypted})`, `target.stat().st_ino != inode_before`, `(target.stat().st_mode & 0o777) == 0o600`, `list(tmp_path.glob(".existing.json.*.tmp")) == []`, and stdout is the revision.
- `test_capture_snapshot_path_errors_are_error_lines_and_create_nothing`: keep both shapes (parent is a file; target is a directory); assert `result.returncode == 1`, `result.stderr.startswith("error: ")`, `"Traceback" not in result.stderr`, `"could not write snapshot" in result.stderr`, `result.stderr.count("\n") == 1`, the blocked/target paths do not exist as files, and no `.tmp` files remain.
- `test_capture_snapshot_failed_write_keeps_the_previous_content`: keep the handle-only `_WriteFails` fault injection; replace the raw `OSError` expectation with `pytest.raises(module.VerificationFailedError)`, assert `"could not write snapshot" in str(failed.value)` and `"No space left on device" in str(failed.value)`, `target.read_text(encoding="utf-8") == "previous content"`, `(target.stat().st_mode & 0o777) == 0o644`, and no `.before.json.*.tmp` files.

In `_run_verify_restore`, add `stdin: str | None = None` and pass `input=stdin` to `subprocess.run`. Add:

```python
async def test_verify_key_reads_snapshot_from_stdin(...):
    # create the file with _run_snapshot, then call verify-key with
    # --snapshot - and stdin=target.read_text(encoding="utf-8")
    # assert returncode == 0 and the two provider-key messages on stdout
```

In `_prove_upgrade_dump_restore`, add keyword `snapshot_stdin: bool = False`. Add a local async `run_verify(arguments, **kwargs)` wrapper: when `snapshot_stdin` and `"--snapshot"` is in `arguments`, copy the list, read the path currently after `--snapshot`, replace that value with `"-"`, set `kwargs["stdin"]` to the read text, and call `_run_verify_restore`; otherwise call `_run_verify_restore` unchanged. Route every `verify-key` and `verify-restore` invocation in that helper through `run_verify`. Add `test_upgrade_dump_restores_with_snapshot_on_stdin` using the reference pair (`_history_config_through(tmp_path, REFERENCE_TARGET)`, `target=REFERENCE_TARGET`, `label="stdin"`, `snapshot_stdin=True`).

- [ ] **Step 2: Run the tests to verify they fail**

Run:
```bash
just test-file app/kernel/db/tests/test_migrations.py::test_capture_snapshot_replaces_an_existing_file_atomically_with_mode_0600
just test-file app/kernel/db/tests/test_migrations.py::test_capture_snapshot_path_errors_are_error_lines_and_create_nothing
just test-file app/kernel/db/tests/test_migrations.py::test_capture_snapshot_failed_write_keeps_the_previous_content
just test-file app/kernel/db/tests/test_migrations.py::test_verify_key_reads_snapshot_from_stdin
just test-file app/kernel/db/tests/test_migrations.py::test_upgrade_dump_restores_with_snapshot_on_stdin
```
Expected: each FAIL — inode stays the same, traceback/OSError escapes, stdin snapshot is not accepted or the new test names are missing.

- [ ] **Step 3: Implement `read_snapshot_text` and `write_snapshot` in `verify_restore.py`**

Add `import tempfile`. Define `read_snapshot_text(source: str) -> str` and use it in place of `Path(args.snapshot).read_text(encoding="utf-8")` in `verify_key` and `verify_restore`.

Define `write_snapshot(target: Path, snapshot: dict[str, Any]) -> None`: inside one `try`, `target.parent.mkdir(parents=True, exist_ok=True)`, `descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")`, then `os.fdopen(descriptor, "w", encoding="utf-8")` → `json.dump(snapshot, handle)` → `handle.flush()` → `os.fsync(handle.fileno())`, then `os.replace(temporary, target)`. On `BaseException` inside that block, close the descriptor if still open (or let the context manager close it), unlink `temporary` ignoring `FileNotFoundError`, and re-raise. The outer `except OSError as exc` calls `fail(f"could not write snapshot {target}: {exc}")`. In `capture_snapshot`, after the `--out -` branch, compute `target = Path(args.out)` and call `write_snapshot(target, snapshot)`; then print the revision and return 0.

- [ ] **Step 4: Run the task's tests to verify they pass**

Run the five commands from Step 2 again, then:
```bash
just test-file app/kernel/db/tests/test_migrations.py
```
Expected: PASS (rewritten `--out` tests, stdin reader tests, existing verify/restore tests).

- [ ] **Step 5: Commit**

```bash
git add .github/actions/container-upgrade/verify_restore.py app/kernel/db/tests/test_migrations.py
git commit -m "ci(container-upgrade): write snapshots atomically and read them from stdin" -m "A failed snapshot write keeps the previous file intact and reports one error line; path errors share the same refusal; verify-key and verify-restore accept --snapshot -." --trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)"
```

---

### Task 2: Private snapshot delivery in the container-upgrade action

**Files:**
- Modify: `.github/actions/container-upgrade/action.yml` (snapshot capture around `:294-300`; `verify-key` and `verify-restore` invocations around `:351-381`)
- Test: `app/kernel/tests/test_release_pipeline.py` (the upgrade-action tests using `_run_upgrade_seed` / `_upgrade_env` around the upgrade seed tests)

**Interfaces:**
- Consumes: `verify-key --snapshot -` and `verify-restore --snapshot -` from Task 1; the existing `helper` docker wrapper.
- Produces: action seed step that writes `$workdir/snapshot.json` at mode `0600` from `$workdir/snapshot.json.tmp` under `umask 077`, removes the temp and exits 1 with `could not snapshot the pre-upgrade database` on failure, and invokes both verifiers with `helper -i` and `--snapshot - < "$workdir/snapshot.json"`.

- [ ] **Step 1: Write the failing action test**

Add `test_the_upgrade_keeps_the_snapshot_private_and_pipes_it_to_the_verifiers` in `app/kernel/tests/test_release_pipeline.py`:

- run `_run_upgrade_seed(tmp_path, previous_api="new", run_id="private-snapshot")` and assert returncode 0;
- find the snapshot with `snapshot = next(tmp_path.glob("upgrade-*/snapshot.json"))`, assert `(snapshot.stat().st_mode & 0o777) == 0o600` and `json.loads(snapshot.read_text(encoding="utf-8"))["revision"] == "ff57b3d53f67"`;
- read `docker-calls` JSON lines; take the calls containing `verify-key` and `verify-restore`, assert for each `"-i" in call`, the argument after `--snapshot` is `"-"`, and no argument contains `snapshot.json`;
- read the seed step script with `_upgrade_step_script(UPGRADE_SEED_STEP)`; assert `'chmod 644 "$workdir/snapshot.json"' not in script`, `'snapshot.json.tmp' in script`, `'mv "$snapshot_tmp" "$workdir/snapshot.json"' in script`, and `script.count('--snapshot - < "$workdir/snapshot.json"') == 2`.

- [ ] **Step 2: Run the test to verify it fails**

Run:
```bash
just test-file app/kernel/tests/test_release_pipeline.py::test_the_upgrade_keeps_the_snapshot_private_and_pipes_it_to_the_verifiers
```
Expected: FAIL — snapshot is 0644 from the shell redirect/chmod, verifier calls lack `-i` and receive `/upgrade-work/snapshot.json`.

- [ ] **Step 3: Implement the action capture and verifier delivery**

Replace the snapshot block in `action.yml` with:

```bash
        snapshot_tmp="$workdir/snapshot.json.tmp"
        if ! (umask 077
              helper --entrypoint .venv/bin/python "$candidate" /action/verify_restore.py \
                snapshot --database narrare --provider "$provider" --out - \
                > "$snapshot_tmp"); then
          rm -f "$snapshot_tmp"
          echo "::error::could not snapshot the pre-upgrade database"
          exit 1
        fi
        mv "$snapshot_tmp" "$workdir/snapshot.json"
```

Remove `chmod 644 "$workdir/snapshot.json"`; keep the following `before_revision` Python read and the `head_revision` block unchanged.

In the `verify-key` and `verify-restore` invocations change `helper -v` to `helper -i -v`, change `--snapshot /upgrade-work/snapshot.json` to `--snapshot -`, and append `< "$workdir/snapshot.json"` to each command (before the `; then` of the `if ! …; then`). Keep the `-v "$workdir:/upgrade-work:ro"` mount and `chmod 644 "$workdir/upgrade-synthetic-key"` unchanged.

- [ ] **Step 4: Run the tests to verify they pass**

Run the command from Step 2, then:
```bash
just test-file app/kernel/tests/test_release_pipeline.py
```
Expected: PASS — the new test and the existing upgrade seed/cleanup/action tests.

- [ ] **Step 5: Commit**

```bash
git add .github/actions/container-upgrade/action.yml app/kernel/tests/test_release_pipeline.py
git commit -m "ci(container-upgrade): keep the release snapshot private and pipe it to the verifiers" -m "The action captures through a 0600 temp file and a move, and verify-key and verify-restore read the snapshot from stdin instead of the world-readable mount." --trailer "Assisted-by: OpenCode (opencode-go/deepseek-v4.1-flash)"
```

---

### Final verification and close-out (lead)

- [ ] Whole-branch review by a fresh reviewer on the full diff after both tasks; fix every finding in the owning task and re-run its tests.
- [ ] Run `just test-e2e-local 'app/capabilities/settings/e2e/test_settings_e2e.py::test_the_profile_round_trip_lands_on_the_row[chromium]'` and read the output.
- [ ] Run `heavy-slot run "snapshot write contract check" -- just check`; if it exits 75, report blocked rather than running the gate directly.
- [ ] Push the branch, open one PR with plain-language title (no conventional prefix), body naming the three issues, the contract, the evidence commands and their results, and `Closes #1717`, `Closes #1718`, `Closes #1719`; remove `status: in-progress` from the three issues. Do not merge.
