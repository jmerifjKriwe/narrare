# Local E2E Overload Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Guarantee that only one local E2E run uses this machine at a time, on ports it allocated itself, and that a killed run's orphaned Vite/uvicorn processes are reaped by the next run — so parallel sessions can no longer collide into OOM and port failures.

**Architecture:** A new stdlib-only module `app/kernel/testing/e2e_guard.py` owns the machine lock (`fcntl.flock`, fail-fast), per-run port-pair allocation, JSON process records, and orphan reaping. The `scripts/e2e_run.py` parent acquires the guard (lock -> reap -> allocate), exports run identity and ports via env to its pytest child, and returns exit 3 when busy. `stack.py` only records/forgets the processes it already spawns when a run identity is present in its env.

**Tech Stack:** Python 3.14 (pyproject `requires-python >=3.14`), pytest + pytest-xdist, stdlib `fcntl`/`socket`/`signal`/`json` (precedent: `scripts/check_secrets.py:264-286`). No new dependency: `filelock` exists in `uv.lock` only transitively and must not be adopted.

**Spec:** `docs/superpowers/specs/2026-12-13-local-e2e-overload-design.md`

## Global Constraints

- Lane A protocol (owner-approved design 2026-12-13): one implementer and one independent reviewer per task, whole-branch review at the end. This edits shared test infrastructure, so the Lane B test-only exception does not apply.
- Worker sizing is unchanged: 2 workers at >= 6000 MB `MemAvailable`, else 1 (`scripts/worker_count.py:66-69`). Do not touch thresholds.
- Busy exit code is **3**, matching `scripts/check_secrets.py` (`EXIT_LOCK_BUSY = 3`, line 62).
- Never kill by name pattern. The gate test `app/kernel/tests/test_stack_ports.py:156-178` (`test_cleanup_never_kills_processes_by_a_global_name`) scans `justfile`, `scripts/*.py`, `app/kernel/testing/*.py` for `pkill`/`killall` and must stay green. Terminating a recorded process group by pid/pgid is the only mechanism.
- Attach mode (`NARRE_E2E_ATTACH` non-empty) bypasses lock, reaping, and allocation entirely; env passes through unchanged (container gate, `.github/workflows/_container-gates.yml:137-141`).
- Explicit `NARRE_E2E_API_PORT` / `NARRE_E2E_WEB_PORT` win per pair, independently; worker offsets (`WORKER_PORT_SPACING = 10`, `stack.py:81`) still apply on top in `stack.py`, unchanged.
- No workflow changes. CI keeps `just test-e2e "$CAPABILITY" 2` (`.github/workflows/_e2e.yml:117-126`) and must see no behaviour change.
- No timeout raises, no skips, no re-rolls (`docs/_shared/CONSTRAINTS.md:56-65`).
- Guard files live in one per-account machine-wide dir: `/tmp/narrare-e2e-<uid>` (POSIX; plain `narrare-e2e` when uid unknown), independent of `TMPDIR` and `XDG_RUNTIME_DIR`; `NARRE_E2E_GUARD_DIR` overrides. Not per-worktree.
- Commit types for tasks are hidden (`test(...)`, `chore(docs)`); each agent commit ends with trailer `Assisted-by: OpenCode (<model>)` via `git commit --trailer`. Nothing is committed before its reviewer gate is green.

## Review Focus

1. **A second run starts while the first is active (same checkout or another worktree):** expected exit 3 with holder pid/start, no runner invoked, no port bound by the second run, first run unaffected. Pinned in Task 3 tests.
2. **Parent killed with SIGKILL mid-run:** `flock` releases automatically; the next run reaps only records whose owner is dead *and* whose cmdline/pgid still match, and a foreign `just dev` Vite started by a human is never touched. Pinned in Task 1 (reap matrix) and Task 4 (integration).
3. **Attach mode (container gate):** no lock held, no allocation, no reap, serial one-origin behaviour unchanged. Pinned in Task 3 tests.
4. **Explicit port env set by the user:** each explicit pair wins verbatim, the other pair is allocated avoiding the explicit pair's whole reserved range. Pinned in Task 1 tests.
5. **PID reuse / stale record:** owner dead, but the pid now belongs to an unrelated process (cmdline or pgid mismatch) — record is forgotten, process untouched, run proceeds. Pinned in Task 1 reap tests.

## File Structure

- Create: `app/kernel/testing/e2e_guard.py` — lock, port allocation, record IO, reaping. Stdlib-only, no app imports, so both `stack.py` (sibling) and `scripts/e2e_run.py` can import it.
- Create: `app/kernel/tests/test_e2e_guard.py` — unit tests for the guard (stack tests live under `app/kernel/tests/`, per existing layout).
- Modify: `app/kernel/testing/stack.py` — record/forget in `_spawn_api` (`:270`), `_spawn_web` (`:371`), `_stop` (`:327`).
- Modify: `app/kernel/tests/test_stack_process_cleanup.py` — spawn/stop recording tests.
- Modify: `scripts/e2e_run.py` — `_run_guard` context manager wrapping the subprocess calls at `:182` and `:195`; busy -> stderr + return 3.
- Modify: `scripts/tests/test_e2e_run.py` — env/busy/attach/passthrough-worker tests (extend `FakeRunner`, lines 34-50, to capture `env=`).
- Modify: `justfile` — comments at `:141-147` and the `test-file` comment at `:123` only; no recipe changes.
- Modify: `TESTING.md` — E2E section (near `:121-128`) documents the guard.

---

### Task 1: E2E guard module (lock, ports, records, reap)

**Files:**
- Create: `app/kernel/testing/e2e_guard.py`
- Test: `app/kernel/tests/test_e2e_guard.py`

**Interfaces:**
- Consumes: nothing. Stdlib only; follow the lock shape of `scripts/check_secrets.py:264-286` (`_machine_lock`, `_LockBusyError`).
- Produces (exact names Task 2 and Task 3 import):
  - `RUN_ID_ENV = "NARRE_E2E_RUN_ID"`, `RUN_OWNER_ENV = "NARRE_E2E_RUN_OWNER_PID"`
  - `class E2eRunBusyError(RuntimeError)` with attributes `holder_pid: int | None`, `holder_started_at: str | None`
  - `def guard_dir(environ: Mapping[str, str] | None = None) -> Path` — creates and returns the guard dir
  - `def new_run_id(owner_pid: int, *, now_ns: int | None = None) -> str` — `f"{owner_pid}-{now_ns or time.time_ns()}"`
  - `run_lock(environ: Mapping[str, str] | None = None) -> Iterator[None]` — context manager
  - `def port_is_free(port: int, *, host: str = "127.0.0.1") -> bool`
  - `def allocate_port_pair(worker_count: int, *, environ: Mapping[str, str] | None = None, is_free: Callable[[int], bool] | None = None) -> tuple[int, int]` — returns `(api_base, web_base)`
  - `@dataclass(frozen=True) class ProcessRecord` fields: `run_id: str`, `owner_pid: int`, `pid: int`, `pgid: int`, `port: int`, `kind: str`, `marker: str`
  - `def record_process(record: ProcessRecord, *, environ: Mapping[str, str] | None = None) -> Path | None`
  - `def forget_process(run_id: str, pid: int, *, environ: Mapping[str, str] | None = None) -> None`
  - `def read_records(*, environ: Mapping[str, str] | None = None) -> list[ProcessRecord]`
  - `def reap_orphaned_stacks(current_run_id: str, *, environ: Mapping[str, str] | None = None, shutdown_timeout: float = 15.0) -> int` — returns number of process groups terminated; internal seams (`pid_alive`, `read_cmdline`, `kill_group`, `group_alive`, `monotonic`, `sleep`) are keyword parameters with real defaults so tests inject fakes instead of signalling real processes.

Behaviour pinned by these tasks:

- `run_lock`: opens `<guard_dir>/e2e.lock`, `flock(LOCK_EX | LOCK_NB)`; on `BlockingIOError` reads the JSON holder line best-effort and raises `E2eRunBusyError(holder_pid=..., holder_started_at=...)`; on acquire writes `{"pid": os.getpid(), "started_at": datetime.now(timezone.utc).isoformat()}` and truncates first; unlock + close on exit. `environ=None` means `os.environ`.
- `allocate_port_pair`: candidate indexes 0..19, api base `8000 + i*100`, web base `3100 + i*100`. Reserved offsets for a candidate: `range(max(1, worker_count))` times 10 on **both** bases; candidate passes only if every reserved port `is_free` and none equals a reserved port of an explicit pair. Explicit `NARRE_E2E_API_PORT`/`NARRE_E2E_WEB_PORT` in environ are returned verbatim per pair and exclude their reserved range from the other pair's candidates. No candidate -> `RuntimeError("no free E2E port pair")`.
- `record_process`: writes `<guard_dir>/records/<run_id>-<pid>.json` via `dataclasses.asdict`. `read_records` skips files that fail JSON/shape parsing. `forget_process` unlinks with `missing_ok=True`.
- `reap_orphaned_stacks`, per record where `run_id != current_run_id`: owner alive -> keep; owner dead and group gone -> `forget_process`; owner dead but matching fails -> forget only (`marker not in cmdline`, or for `kind == "api"` also `str(port) not in cmdline`, or readable `os.getpgid(pid) != record.pgid`); owner dead, group alive, matches -> `kill_group(pgid, SIGTERM)`; then poll exactly: `deadline = monotonic() + shutdown_timeout`; `while group_alive(pgid) and monotonic() < deadline: sleep(0.05)`; after the loop, if `group_alive(pgid)` is still true, `kill_group(pgid, SIGKILL)`; forget, count += 1. Current-run records are never touched. Default `read_cmdline` reads `/proc/<pid>/cmdline` (NUL-joined, decoded with errors="replace"); on `OSError` returns `""` (no match, no kill).

- [ ] **Step 1: Write the failing tests**

```python
def test_run_lock_second_acquire_raises_busy_with_holder(env):
    with run_lock(environ=env):
        with pytest.raises(E2eRunBusyError) as caught:
            with run_lock(environ=env):
                pass
    assert caught.value.holder_pid == os.getpid()

def test_allocate_skips_occupied_candidate(env):
    occupied = {8000, 8010}
    assert allocate_port_pair(2, environ=env, is_free=lambda p: p not in occupied) == (8100, 3200)

def test_allocate_explicit_api_wins_and_web_avoids_it(env):
    env2 = {**env, "NARRE_E2E_API_PORT": "3100"}  # explicit range 3100/3110 overlaps first web candidate
    assert allocate_port_pair(2, environ=env2, is_free=lambda p: True) == (3100, 3200)

def test_reap_kills_only_dead_owner_matching_records(env):
    # records injected via record_process; seams: pid_alive, read_cmdline, kill_group, group_alive fakes
    # 1. dead owner + cmdline "uvicorn ... --port 8100" + pgid match -> kill_group called TERM then (group_alive False) no KILL... assert signals == [SIGTERM]
    # 2. live owner -> no kill, record kept
    # 3. dead owner + cmdline "/usr/bin/python unrelated" -> no kill, record forgotten
    # 4. record with run_id == current -> kept untouched
    ...
```

Use a local `env` fixture: `{"NARRE_E2E_GUARD_DIR": str(tmp_path)}` passed as `environ=` everywhere (never real env). The lock test relies on Linux flock semantics across separate open file descriptions in one process.

- [ ] **Step 2: Run tests to verify they fail**

Run: `just test-file app/kernel/tests/test_e2e_guard.py`
Expected: FAIL — `ModuleNotFoundError` / import error for `app.kernel.testing.e2e_guard`.

- [ ] **Step 3: Implement `app/kernel/testing/e2e_guard.py`**

Stdlib-only module with the interfaces above. Follow `scripts/check_secrets.py:264-286` for the flock shape; `# nosec B404`-style annotations only where ruff demands them (match neighbouring files). `port_is_free`: `socket.bind` probe, close immediately, `OSError` -> False.

- [ ] **Step 4: Run tests to verify they pass**

Run: `just test-file app/kernel/tests/test_e2e_guard.py`
Expected: PASS (all tests in the file).

- [ ] **Step 5: Commit**

```bash
git add app/kernel/testing/e2e_guard.py app/kernel/tests/test_e2e_guard.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "test(e2e): add machine guard with lock, ports and orphan records"
```

---

### Task 2: Record spawned stack processes in `stack.py`

**Files:**
- Modify: `app/kernel/testing/stack.py` — `_spawn_api` (`:270-282`), `_spawn_web` (`:371-385`), `_stop` (`:327-352`)
- Test: `app/kernel/tests/test_stack_process_cleanup.py`

**Interfaces:**
- Consumes: `ProcessRecord`, `record_process`, `forget_process`, `RUN_ID_ENV`, `RUN_OWNER_ENV` from Task 1's `app/kernel/testing/e2e_guard.py`.
- Produces: unchanged public stack API; side effect only — records exist for processes spawned while a run identity is in env.

Behaviour:

- New helper in `stack.py`: `def _run_identity() -> tuple[str, int] | None` — reads `RUN_ID_ENV`/`RUN_OWNER_ENV` from `os.environ`; returns `None` when either is missing or the owner is not an int.
- In `_spawn_api`, after the existing `proc._log_file = log_file` line: if identity, `record_process(ProcessRecord(run_id=..., owner_pid=..., pid=proc.pid, pgid=proc.pid, port=API_PORT, kind="api", marker="uvicorn"))`.
- In `_spawn_web`, same with `kind="web"`, `port=WEB_PORT`, `marker="vite"`.
- In `_stop`, after the existing log-file close: if identity, `forget_process(run_id, process.pid)`. `_stop` is also called for `Stack.api` restarts via `start_api` (`:460-466`), which re-spawns through `_spawn_api` and re-records — correct.
- Without identity (screenshots, direct pytest): no record written, no forget attempted, behaviour byte-identical to today.

- [ ] **Step 1: Write the failing tests**

Extend `app/kernel/tests/test_stack_process_cleanup.py` (existing style: `tmp_path`, real `Popen(start_new_session=True)` helpers at `:37-64`):

```python
def test_spawn_api_records_process_when_run_identity_present(monkeypatch, tmp_path):
    recorded = []
    monkeypatch.setattr(stack, "record_process", recorded.append)
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    # fake Popen via monkeypatch on stack.subprocess.Popen returning an object with pid and poll()
    proc = stack._spawn_api({})
    assert recorded[0].kind == "api" and recorded[0].port == stack.API_PORT
    assert recorded[0].marker == "uvicorn" and recorded[0].pgid == proc.pid

def test_spawn_api_without_identity_records_nothing(monkeypatch):
    recorded = []
    monkeypatch.setattr(stack, "record_process", recorded.append)
    monkeypatch.delenv("NARRE_E2E_RUN_ID", raising=False)
    monkeypatch.delenv("NARRE_E2E_RUN_OWNER_PID", raising=False)
    stack._spawn_api({})
    assert recorded == []

def test_stop_forgets_record(monkeypatch):
    forgotten = []
    monkeypatch.setattr(stack, "forget_process", lambda run_id, pid: forgotten.append((run_id, pid)))
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    leader = _spawn_with_child(tmp_path)  # existing helper
    stack._stop(leader)
    assert forgotten == [("4242-1", leader.pid)]
```

Match the existing file's fake-process approach (`:49-53`); if `_spawn_api` makes real `sys.executable -m uvicorn` calls hard to fake cleanly, monkeypatch `stack.subprocess.Popen` — do not weaken the assertions to fit the fake.

- [ ] **Step 2: Run tests to verify they fail**

Run: `just test-file app/kernel/tests/test_stack_process_cleanup.py`
Expected: FAIL — no `record_process` attribute/call on `stack`, records list empty.

- [ ] **Step 3: Implement recording in `stack.py`**

Add the sibling import (`from app.kernel.testing.e2e_guard import ...`, matching the file's existing import style), `_run_identity()`, and the three call sites above. No other behaviour change; `test_stack_ports.py` and the `pkill` gate must stay green untouched.

- [ ] **Step 4: Run tests to verify they pass**

Run: `just test-file app/kernel/tests/test_stack_process_cleanup.py` then `just test-file app/kernel/tests/test_stack_ports.py`
Expected: PASS both.

- [ ] **Step 5: Commit**

```bash
git add app/kernel/testing/stack.py app/kernel/tests/test_stack_process_cleanup.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "test(e2e): record spawned stack processes for orphan reaping"
```

---

### Task 3: Wire the guard into `scripts/e2e_run.py`

**Files:**
- Modify: `scripts/e2e_run.py` — new `_run_guard` context manager and `_passthrough_workers`; wrap calls at `:182` (full) and `:195` (passthrough)
- Test: `scripts/tests/test_e2e_run.py`

**Interfaces:**
- Consumes: Task 1's `E2eRunBusyError`, `run_lock`, `reap_orphaned_stacks`, `allocate_port_pair`, `new_run_id`, `RUN_ID_ENV`, `RUN_OWNER_ENV` from `app.kernel.testing.e2e_guard`.
- Produces: unchanged CLI (`--scope`, `--workers`, `--passthrough`); new exit code 3 on busy; child env gains `NARRE_E2E_RUN_ID`, `NARRE_E2E_RUN_OWNER_PID`, `NARRE_E2E_API_PORT`, `NARRE_E2E_WEB_PORT`.

Behaviour:

- `def _attached(environ: Mapping[str, str]) -> bool` — `bool(environ.get("NARRE_E2E_ATTACH", "").strip())`, mirroring `stack.py:132` / `worker_count.resolve_workers` (`:215-222`).
- `@contextmanager def _run_guard(workers: int, *, environ: Mapping[str, str] | None = None) -> Iterator[dict[str, str]]`:
  - attached -> `yield dict(environ or os.environ)` and return (no lock/reap/allocate);
  - else `with run_lock(environ=env):` then `run_id = new_run_id(os.getpid())`, `reap_orphaned_stacks(run_id, environ=env)`, `api, web = allocate_port_pair(workers, environ=env)`, `yield {**env, RUN_ID_ENV: run_id, RUN_OWNER_ENV: str(os.getpid()), "NARRE_E2E_API_PORT": str(api), "NARRE_E2E_WEB_PORT": str(web)}`.
- `def _passthrough_workers(args: Sequence[str]) -> int` — scan for `-n`/`--numprocesses` in both `-n 3` and `--numprocesses=3` forms; parse int; default 1; invalid value -> 1 (pytest will error itself).
- `run_full`: wrap the `:182` call:
  ```python
  try:
      with _run_guard(decision.workers) as env:
          return run(build_full_command(...), env=env).returncode
  except E2eRunBusyError as exc:
      print(_busy_message(exc), file=sys.stderr)
      return 3
  ```
  Worker echo at `:181` and empty-scope early return at `:175-177` stay before/outside the guard.
- `run_passthrough`: same wrap around `:195` with `_passthrough_workers(args)`.
- `def _busy_message(exc: E2eRunBusyError) -> str` — `"e2e_run: another local E2E run is active (pid <pid>, since <started_at>); wait for it or stop it first"`, dropping the parenthetical parts that are `None`.

- [ ] **Step 1: Write the failing tests**

Extend `scripts/tests/test_e2e_run.py`; extend `FakeRunner` (`:34-50`) to capture `env` kwarg (default `None`). Reuse existing `monkeypatch`/`capsys` style. Cases:

```python
def test_full_run_exports_guard_env(monkeypatch, tmp_path):
    # NARRE_E2E_GUARD_DIR=tmp_path; monkeypatch e2e_run.allocate_port_pair -> (8100, 3200)
    # run_full("all", "1", runner=fake, path_resolver=lambda s: ["e2e/shell"], worker_resolver=...)
    # assert fake.env["NARRE_E2E_API_PORT"] == "8100" and fake.env["NARRE_E2E_RUN_OWNER_PID"] == str(os.getpid())
    # assert fake.env["NARRE_E2E_RUN_ID"].startswith(str(os.getpid()) + "-")

def test_busy_run_returns_3_without_invoking_runner(monkeypatch, tmp_path, capsys):
    # hold run_lock(environ={"NARRE_E2E_GUARD_DIR": str(tmp_path)}) in the test, setenv NARRE_E2E_GUARD_DIR likewise
    # run_full(...) -> 3, fake.calls == [], "another local E2E run is active" in capsys.readouterr().err

def test_attach_mode_bypasses_guard(monkeypatch):
    # setenv NARRE_E2E_ATTACH=http://127.0.0.1:8080
    # monkeypatch e2e_run.allocate_port_pair to raise AssertionError
    # run_full -> runner called, "NARRE_E2E_RUN_ID" not in fake.env

@pytest.mark.parametrize("args,expected", [(["-n", "3"], 3), (["--numprocesses=2"], 2), ([], 1), (["-k", "x"], 1)])
def test_passthrough_workers(args, expected):
    assert e2e_run._passthrough_workers(args) == expected

def test_passthrough_run_exports_guard_env(monkeypatch, tmp_path):
    # args ["some_test.py"], allocate stub -> assert env ports in fake.env
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `just test-file scripts/tests/test_e2e_run.py`
Expected: FAIL — `_run_guard`/`_passthrough_workers` missing, runner receives no `env=`, busy case raises instead of returning 3.

- [ ] **Step 3: Implement the wiring in `scripts/e2e_run.py`**

As specified above. Keep `run_full`'s existing signature (`:147-156`) and `run_passthrough`'s (`:185-191`) unchanged; the runner stays injectable. Do not move worker resolution: `decision` is computed before the guard, as today.

- [ ] **Step 4: Run tests to verify they pass**

Run: `just test-file scripts/tests/test_e2e_run.py`
Expected: PASS. Also run the neighbouring suite to catch import fallout: `just test-file scripts/tests/test_worker_count.py` — PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/e2e_run.py scripts/tests/test_e2e_run.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "test(e2e): run local suites under the machine guard"
```

---

### Task 4: Document the rule and prove it on the machine

**Files:**
- Modify: `justfile` — comment block `:141-147`, `test-file` comment `:123`
- Modify: `TESTING.md` — E2E section near `:121-128`
- No code changes.

**Interfaces:**
- Consumes: Tasks 1-3 as implemented (busy exit 3, guard dir, env names).
- Produces: accurate operator docs; integration evidence recorded in the task report (not committed).

Content:

- `justfile` E2E comment gains, in the existing voice: local runs are one at a time per machine; a second start exits 3 naming the holder; ports are allocated per run; orphans from a killed run are reaped by the next run; attach mode is exempt.
- `test-file` comment gains: E2E files go through `just test-e2e-file` so the machine guard applies.
- `TESTING.md` E2E section gains a short paragraph with the same facts plus guard-dir location (per-uid `/tmp/narrare-e2e-<uid>`, TMPDIR-independent; `NARRE_E2E_GUARD_DIR` overrides) and the "wait for it or stop it first" remedy.

- [ ] **Step 1: Edit the docs**

Apply the three edits above. Keep each addition tight; this is operator documentation, not a redesign.

- [ ] **Step 2: Run the fast gate**

Run: `just check`
Expected: PASS (lint/type checks over `app scripts e2e`; the `pkill` gate test is *not* in `check` — it runs in Step 4).

- [ ] **Step 3: Integration proof on a quiet machine**

First the admission check (heavy jobs queue here, per session guidance): `run openchamber-heavy wait "e2e guard integration proof"` in the foreground with a short timeout, then claim with the ticket. Confirm quiet: `uptime` 1-min load < 2 and `free -m` shows >= 6000 MB available; otherwise stop and report, do not force it.

Then, using the smallest suite (`e2e/shell`, 3 tests):

```bash
just test-e2e-file e2e/shell/<file>.py &   # first run, backgrounded in this shell only
sleep 20; ss -ltnp | grep -E ':(8[0-9]{3}|3[1-9][0-9]{2}) '   # exactly one vite + one uvicorn pair
just test-e2e-file e2e/shell/<file>.py; echo "second exit: $?"  # must print busy message, exit 3
wait $!; echo "first exit: $?"                                   # must be 0 ($! still names the first run)
```

Expected: second run exits 3 naming the first run's pid, binds no ports, first run finishes green.

Orphan proof: start the same file run again, `kill -9` the `scripts.e2e_run` parent pid (take it from the lock file's `pid` field, never from a broad pattern), confirm `ss -ltnp` still shows its Vite/uvicorn, then run once more — it must start (orphans reaped: the orphan ports are free in `ss` before its own stack binds) and finish green.

Record both outcomes verbatim in the task report. A red result here is a finding, not a re-roll (`CONSTRAINTS.md:56-65`): diagnose before any rerun.

- [ ] **Step 4: Run the touched gates**

Run: `just test-file app/kernel/tests/test_e2e_guard.py && just test-file app/kernel/tests/test_stack_process_cleanup.py && just test-file app/kernel/tests/test_stack_ports.py && just test-file scripts/tests/test_e2e_run.py && just test-e2e shell`
Expected: PASS all (the shell leg is the capability E2E leg for this change per `CONSTRAINTS.md:11-20`; no workflow was touched, so no `settings` smoke is owed).

- [ ] **Step 5: Commit**

```bash
git add justfile TESTING.md
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(docs): document one local E2E run at a time"
```

---

## Self-review notes

- Spec coverage: lock (T1+T3), per-run ports with explicit/attach bypasses (T1+T3), registry + reap with PID-reuse guard (T1+T2), wiring order lock->reap->allocate (T3), recipes/docs (T4), CI unchanged (global constraint, no file), integration proof incl. SIGKILL orphan case (T4). Worker sizing untouched (global constraint).
- No step decides an open design question: names, signatures, exit code, locations, and bypass rules are all pinned above; bodies are left to implementers only where behaviour is fully specified.
- Residual accepted risks are recorded in the spec (single-run load, foreign non-E2E load, screenshots unlocked).