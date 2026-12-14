# Local E2E Overload — Design

Date: 2026-12-13
Status: Approved by the product owner in chat on 2026-12-13 ("Passt" on the
design sketch). Routing: Lane A protocol (design doc, plan, one implementer
and one reviewer per task, whole-branch review). It is not Lane B: it edits
shared test infrastructure (`scripts/`, `app/kernel/testing/`) that every
capability's E2E leg runs on, which the test-only exception explicitly
excludes ("no test configuration that other capabilities share").

## Problem

Local E2E runs regularly overload the owner's 9 GB / 4-core machine and die
mid-run, especially when parallel OpenChamber sessions work in the same
checkout. Evidence from the audit of `justfile`, `scripts/e2e_run.py`,
`scripts/worker_count.py`, `app/kernel/testing/stack.py` and CI:

1. There is no Playwright config; E2E is pytest-playwright under
   pytest-xdist. `just test-e2e` runs one pytest call with `-n <N>`
   (`scripts/e2e_run.py:97-111,182`).
2. Worker sizing is a start-of-run snapshot: 2 workers at >= 6000 MB
   `MemAvailable`, else 1 (`scripts/worker_count.py:66-69,161-185`). It says
   nothing about sessions that start heavy work afterwards. The documented
   failure is OOM-killed Chromium while other sessions held 5-6 GB
   (`docs/superpowers/specs/2026-11-11-e2e-parallel-design.md:64-70`).
3. Each worker owns a full process set: one Vite dev server per pytest
   worker process (`stack.py:389-419`), one uvicorn per capability module
   (`stack.py:270-282,660-697`), one Chromium per test. Two workers are
   worth only ~1.5-1.7x (`2026-11-11-e2e-parallel-design.md:139-141`).
4. Port slots derive from the checkout path (`stack.py:100-130`), so two
   sessions in the same checkout get identical 8000/3100 bases and collide;
   a busy port fails after 30 s (`stack.py:285-301`).
5. Two complete stacks do not fit in RAM at all (owner memory, 2026-11-11),
   independent of Playwright/xdist workers.
6. Cleanup exists only on the graceful path (`app/conftest.py:105-118`).
   A worker killed without teardown leaves its Vite/uvicorn running; today
   the fix is manual `kill` by PID from `ss -ltnp`
   (`2026-11-11-e2e-parallel-design.md:151-155`).
7. `justfile` has no trap/lock; `openchamber-heavy` appears only as session
   guidance in plans/reports, never in a recipe. Protection depends on
   every agent remembering it.
8. CI is unaffected: each capability gets its own runner with roughly
   twice the RAM and an explicit worker count of 2
   (`.github/workflows/_e2e.yml:117-126`).

Live measurement at design time (no heavy command run): 3,379 MB
`MemAvailable` of 9,423 MB, swap full at 1,943/1,943 MB.

## Approaches considered

- **A. Serialize and harden the local run.** A machine-wide lock, per-run
  ports, orphan reaping. Fixes deaths and collisions; runs stay long and
  contenders wait or fail. Chosen as the core.
- **B. Make each run leaner/faster** (1 worker default, one Vite per run,
  fewer API restarts, production build + preview). Rejected as the primary
  lever: preview was already rejected (#634 cache/304 behaviour,
  StrictMode double-effects off = silent coverage loss, stale `dist`
  trap), and a faster run still collides with a parallel one.
- **C. Move the full suite off the local machine.** CI already runs the
  full suite per capability. Chosen only in its lite form: locally the
  owed leg stays `scope=affected` / single file (already the defaults,
  `justfile:88,149`); `verify all` remains an explicit, guarded heavy run,
  not a routine. No governance change beyond that.

Chosen: **A + C-lite**, owner-approved 2026-12-13. Worker sizing
(2 at >= 6000 MB, else 1) is unchanged in this change.

## Design

### 1. Machine lock in the parent process

New stdlib-only module `app/kernel/testing/e2e_guard.py` (same package as
`stack.py`, so `stack.py` imports a sibling and `scripts/e2e_run.py`
imports the kernel testing package, as `scripts/screenshots.py:60`
already does).

- `run_lock()` context manager: `fcntl.flock(LOCK_EX | LOCK_NB)` on
  `<guard_dir>/e2e.lock`, following the existing precedent in
  `scripts/check_secrets.py:264-286`. On acquire it writes
  `{"pid": ..., "started_at": <iso>}` into the lock file.
- Busy contender raises `E2eRunBusyError` carrying holder pid/start when
  readable. `scripts/e2e_run.py` catches it, prints one stderr line
  ("another local E2E run is active (pid ..., since ...); wait for it or
  stop it first") and returns exit code **3**, the same busy code
  `check_secrets` uses. Fail-fast, not queued: the queue is
  `openchamber-heavy` at session level; the recipe-level lock is the
  safety net underneath it and also protects human terminal runs.
- The lock is held by the `e2e_run` parent for the whole pytest
  subprocess, never per worker, so xdist workers never lock each other
  out. The lock fd is inheritable and passed to the pytest child
  (`pass_fds`), so the flock survives the parent's death — including
  SIGKILL — for the suite's lifetime; no stale lockfile state.
- Guard dir: `$NARRE_E2E_GUARD_DIR` when set (it is the guard directory
  itself), else the fixed per-account `/tmp/narrare-e2e-<uid>` (POSIX;
  independent of `TMPDIR` and `XDG_RUNTIME_DIR`). One canonical
  per-account machine-wide location, not per-checkout and not per-session
  (`XDG_RUNTIME_DIR` is not consulted): parallel sessions of the same
  account in worktrees share the machine and one lock; different accounts
  get separate dirs (their stacks are uncoordinated — accepted residual,
  the supported shape is a single-account dev/CI machine). The directory
  and records are trust-checked (no symlinks, current owner, not
  group/other-writable).

### 2. Per-run port allocation

The parent allocates one free API/web port pair and exports it to the
pytest child through the existing `NARRE_E2E_API_PORT` /
`NARRE_E2E_WEB_PORT` variables, which `stack.py:116-130` already honours
(explicit base plus worker offset of 10 per worker index).

- Candidates step by 100 from the historical bases (8000/3100, the old
  slot range 0-19). A candidate is usable only when every reserved port
  is free: offsets `0..max(1, workers)-1` times 10 on both bases. Probe
  is a bind attempt on 127.0.0.1.
- Explicit env wins per pair, independently: an explicit
  `NARRE_E2E_API_PORT` is kept verbatim and only the web pair is
  allocated (and vice versa); allocated candidates must also avoid the
  explicit pair's reserved range.
- Worker count for the reservation: the resolved decision in the full
  leg; in the passthrough leg, `-n`/`--numprocesses` parsed from the
  caller args (both `-n 3` and `--numprocesses=3` forms), else 1.
- Allocation alone also protects against `just dev` and `just
  screenshots` holding the historical ports: their ports simply read as
  occupied.

### 3. Orphan registry and reaping

`stack.py` records every process it spawns, but only when the parent
exported a run identity (`NARRE_E2E_RUN_ID`, `NARRE_E2E_RUN_OWNER_PID`);
without one (screenshots, direct pytest) recording is a no-op and
behaviour is unchanged.

- Record (one JSON file per process under `<guard_dir>/records/`):
  `run_id`, `owner_pid`, `pid`, `pgid`, `port`, `kind` (`api`/`web`),
  `marker` (`uvicorn`/`vite`). Written in `_spawn_api`/`_spawn_web`
  after the Popen exists (`pgid == pid` due to `start_new_session=True`);
  forgotten in `_stop`.
- After acquiring the lock and before allocating ports, the parent calls
  `reap_orphaned_stacks(current_run_id)`. For each record not belonging
  to the current run:
  - owner pid alive -> keep (a live foreign run; the lock should already
    have excluded it, but defence in depth);
  - owner dead and process group gone -> forget the record;
  - owner dead but no member of the recorded group carries the
    record's run id in its environ (boundary-aware exact match; api
    also needs marker and port on the same member's cmdline — web
    needs the environ match alone, which also covers the pnpm startup
    window) -> forget only, never kill (PID-reuse guard);
  - otherwise SIGTERM the recorded process group, wait up to the stack's
    shutdown timeout (default 15 s), SIGKILL survivors, forget, count.
- Termination uses only recorded pid/pgid. No name-pattern killing
  anywhere; the existing gate
  `test_stack_ports.py:156-178` scans for `pkill`/`killall` and must stay
  green.

### 4. Wiring and bypasses

In `scripts/e2e_run.py`, `run_full` and `run_passthrough` wrap their
existing subprocess call (lines 182 and 195) in a `_run_guard(workers)`
context manager that yields the child env (current env plus run
identity and allocated ports) and passes it as `env=` to the runner.
Order inside the guard: lock -> reap -> allocate -> run.

Bypasses, all deliberate:

- **Attach mode** (`NARRE_E2E_ATTACH` non-empty, the container gate):
  no lock, no reap, no allocation, env passed through unchanged. The
  attached stack is external, pinned to one origin, and already serial
  (`stack.py:132-145`; `.github/workflows/_container-gates.yml:137-141`).
- **Empty affected scope**: exits 0 before the guard; no browser stack
  is owed, nothing to lock.
- **Direct `just test-file` on an E2E file** bypasses `e2e_run.py`
  entirely. That stays unsupported for E2E files; the recipe comments
  will say E2E files belong to `just test-e2e-file` so the guard
  applies. `just test` never collects E2E (`norecursedirs`).

### 5. Recipes and docs

No recipe signature changes. Comments in `justfile` (lines 141-147)
gain the one-run rule and busy exit 3; the `test-file` comment gains
the `test-e2e-file` pointer. `TESTING.md`'s E2E section documents the
guard, busy behaviour, and where records/lock live. CI
(`_e2e.yml`) is unchanged: on its own runner the lock is uncontended
and `just test-e2e "$CAPABILITY" 2` behaves as today.

## Files

- Create: `app/kernel/testing/e2e_guard.py`,
  `app/kernel/tests/test_e2e_guard.py`
- Modify: `app/kernel/testing/stack.py` (record/forget in spawn/stop),
  `scripts/e2e_run.py` (guard wiring, busy exit 3),
  `scripts/tests/test_e2e_run.py`, `app/kernel/tests/test_stack_process_cleanup.py`,
  `justfile` (comments), `TESTING.md`
- This design and its plan under `docs/superpowers/`.
- No workflow, schema, dependency, or capability-code changes.
  `filelock` in `uv.lock` is transitive only and is not adopted; the
  `fcntl` pattern follows `scripts/check_secrets.py`.

## Constraints and review notes

- `docs/_shared/CONSTRAINTS.md:101-106` forbids new registries by
  default. This registry is test infrastructure, not a product store;
  the owner approved the design on 2026-12-13, which is the approval the
  clause asks for. The design record is this file.
- Rule 2 (`CONSTRAINTS.md:11-20`): test-infra changes owe unit or
  integration tests, never an E2E leg of their own. The integration
  proof below uses the existing smallest suite (`e2e/shell`) as the
  vehicle; no new capability E2E is created.
- Flake rule (`CONSTRAINTS.md:56-65`): no timeouts are raised, nothing
  is skipped or re-rolled to get green.
- POSIX only: `fcntl.flock` and `os.killpg` match the existing stack
  assumptions (`stack.py:304-352`); Windows was never supported by the
  spawned-stack path.

## Verification

1. Unit: lock contention (second acquire raises with holder pid),
   allocation (occupied candidates skipped, explicit env wins per pair,
   reservation covers worker offsets), record round-trip and corrupt
   records skipped, reap matrix (live owner untouched; dead owner +
   matching cmdline terminated; dead owner + mismatched cmdline or pgid
   forgotten without a kill; current-run records kept).
2. Wiring: full and passthrough runs receive run identity and allocated
   ports in `env=`; busy run returns 3 without invoking the runner;
   attach mode passes env through and never allocates.
3. Spawn recording: `_spawn_api`/`_spawn_web` record with the exported
   identity, `_stop` forgets; without identity nothing is recorded.
4. Integration on a quiet machine (via `openchamber-heavy`, load < 2):
   start one `e2e/shell` file run; while it runs, start a second —
   it must exit 3 naming the holder, `ss -ltnp` shows exactly one
   Vite/uvicorn pair, the first run finishes green. Then kill the
   parent with SIGKILL mid-run; the next run must reap the orphans
   (ports free in `ss`) and finish green.
5. Gates: `just check`, the touched unit files via `just test-file`,
   and the capability leg the change touches (`just test-e2e shell`).
   Full `verify all` stays an explicit heavy run, not part of this
   validation.

## Residual risks (accepted, recorded)

- A single run can still load the machine, and foreign non-E2E load
  (video renders, other sessions' builds) can still make one run slow
  or OOM. The lock removes run-vs-run collisions and orphan pile-up,
  not physics. If a lone run still OOMs, that is a separate bug with
  its own evidence.
- `just screenshots` is not locked; the allocation probe protects the
  E2E side, and screenshots keep their historical ports when running
  alone.
- Records live in the guard dir until reaped or forgotten; corrupt or
  partial JSON is skipped, never fatal.