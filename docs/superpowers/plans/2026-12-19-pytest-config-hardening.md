# Harden pytest Configuration – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Work through the eleven points from the pytest audit of 2026-12-19: prove every change first, then either implement it or document the deliberate tradeoff with its reason.

**Architecture:** Evidence-driven, in audit order. Small config fixes run immediately; behavior-changing settings (loop scope, timeouts, execution parity) are decided by A/B measurement; structural points (conftest side effects, E2E guard) as their own tasks; the coverage lower bound as a ratchet from the measured number. Each task ends in its own commit, so a red run hits only one point.

**Tech Stack:** Python 3.14 · uv · pytest 9.2 · pytest-asyncio 1.5 · pytest-xdist · pytest-timeout · pytest-randomly · hypothesis · coverage.py · just · GitHub Actions

**Spec:** No separate design document. The basis is the audit report of 2026-12-19 (11 points) and the design decision confirmed by the owner ("prove first, then decide"). The build session moves this plan to `docs/superpowers/plans/2026-12-19-pytest-config-hardening.md`.

## Global Constraints

- Python 3.14; plugin floors are in `pyproject.toml:37-56`, `uv.lock` pins pytest 9.2.0 and pytest-asyncio 1.5.0.
- The Git remote is named `narrare`, not `origin`.
- Bounded tooling change: pure test/tooling change, no production code, no new route/endpoint/schema/surface. Shared test config does not formally fall under Lane B's test-only exception; review ran like Lane B (one whole-branch review) plus full verify. ≤15 hand-edited files and ≤400 changed lines per change (the plan does not count as code).
- No `--no-verify`, no force push. Conventional commits with a hidden type (`test(...)`/`chore(...)`) and the trailer `Assisted-by: OpenCode (SubQ Savant 1.4 Free)` via `git commit --trailer`.
- Heavy gates only via `heavy-slot run "<label>" -- <command>`. Exit 75 means blocked: report it, never run directly. Non-gated, scoped runs (`just test-file`, `just test-docs`, single E2E files) run directly.
- Every "change vs. document" decision needs evidence: a measured value or log excerpt as a comment at the setting or in the commit message.
- Full runs are reused: the baseline full run from Task 1 is the comparison basis for Task 2.

## Approaches (design decision, confirmed)

- **A – all 11 in one go:** one big commit, one gate. Rejected: on red, the cause cannot be attributed.
- **B – evidence-driven, in groups (chosen):** a cheap probe per point, then fix or documentation; gates group by group.
- **C – only the safe fixes:** implement 1, 6, 7, 11, leave the rest. Rejected: the owner wants 1–11.

## Review Focus

These five failure classes are the most likely if the changes go wrong – each is pinned in the responsible task:

1. `--strict-config` breaks on an unknown ini key of a plugin – also in `test-docs` and mutmut paths. (Task 1)
2. Loop scope switch: a test leaks a task/connection and an unrelated, independent test fails order-dependently. (Task 2)
3. Removed `timeout_func_only`: fixture hangs (DB setup, E2E stack, Playwright) without a timeout or a wrong 30 s timeout. (Task 3)
4. Coverage exclusion regex: protocol stub lines suddenly become "missing" or real lines stay invisible. (Task 7)
5. `scripts/tests` as a package: import mismatch from top-level duplicates during collection. (Task 11)

---

## Task 0: Prepare the worktree (owner requirement)

No commit – one-time preparation of the build session.

**Files:** none.

- [ ] **Step 1: Update the main checkout and create the worktree from main**

```bash
cd /home/kiesow/projects/narrare
git fetch narrare
git worktree add ../narrare-pytest-hardening -b test/pytest-hardening narrare/main
cd ../narrare-pytest-hardening
git status --short --branch   # clean, on test/pytest-hardening, based on narrare/main
```

- [ ] **Step 2: Move the session into the worktree** (Agent: `tools.opencode.session.move` with the target directory) and check `uv sync` there (`uv run pytest --version`).

---

## Task 1: Sharpen pytest defaults (audit point 1; `_scratch` and mutmut note from point 11)

**Files:**
- Modify: `pyproject.toml:144-162` (`addopts`, `norecursedirs`)
- Modify: `pyproject.toml:179` (comment at the `[tool.mutmut]` header)

**Interfaces:** Consumes: – · Produces: – (no code is shared here).

- [ ] **Step 1: Record the negative evidence – an unknown ini key stays silent today**

```bash
uv run pytest --collect-only -q --noconftest -o this_key_does_not_exist=1
```

Expected: runs through (exit 0, possibly an empty collection).

- [ ] **Step 2: Change – extend `addopts`, add `_scratch` to `norecursedirs`**

In `pyproject.toml` under `[tool.pytest.ini_options]`:

```toml
addopts = "-ra --strict-markers --strict-config"
```

and add the `_scratch` entry to `norecursedirs`.

- [ ] **Step 3: Positive evidence – the same command now fails loudly**

Same command as Step 1. Expected: exit != 0 with "unknown config option: this_key_does_not_exist".

- [ ] **Step 4: Quick gate without a database**

```bash
just test-docs
```

Expected: green.

- [ ] **Step 5: Full run with timing (baseline for Task 2)**

```bash
heavy-slot run "pytest-hardening: full suite baseline" -- /usr/bin/time -v just test
```

Expected: green; collection count unchanged (~5131 node IDs per the cache); note the wall-clock time.

- [ ] **Step 6: Document the mutmut cross-check**

Comment at `[tool.mutmut]` in `pyproject.toml`:

```toml
# Note: the pytest config (addopts, filterwarnings) also applies in the mutation sandbox run
# (mutation.yml:175). Re-read the mutation run after every ini change.
```

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml
git commit -m "test(pytest): tighten defaults with strict markers and config" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 2: Loop scope A/B (audit point 2)

**Files:**
- Modify: `pyproject.toml:147` (`asyncio_default_test_loop_scope`)
- Maybe modify: `app/conftest.py:61-94` only as a comment (reference #966, #1296)

**Interfaces:** Consumes: – · Produces: decision + possibly a comment, no API.

**Decision rule:** `function` stays only if the full run is green **and** the wall-clock time is at most 10 % above the baseline from Task 1. Otherwise leave `session` and comment the tradeoff at line 147.

- [ ] **Step 1: Check the baseline** – the time from Task 1 Step 5 is available; otherwise catch up there.
- [ ] **Step 2: Change**

```toml
asyncio_default_test_loop_scope = "function"
```

- [ ] **Step 3: Full run**

```bash
heavy-slot run "pytest-hardening: loop-scope experiment" -- /usr/bin/time -v just test
```

Expected green: number of failures 0, note the time.
Expected red (also a valid result): errors like "attached to a different loop" – then Step 5 directly.

- [ ] **Step 4: Order probe with a fixed seed (only if Step 3 is green)**

```bash
heavy-slot run "pytest-hardening: order probe" -- uv run pytest app -q -n 4 -p randomly --randomly-seed=12345
```

Expected: green.

- [ ] **Step 5: Decide**

Green and time penalty ≤10 % → keep the change, commit message with both times.
Otherwise: set the line back to `"session"` and add a comment:

```toml
# Deliberately session-scoped (#966, #1296): function-scoped tests with session-scoped
# fixtures cost X % runtime / produce loop mismatches (measurement 2026-12-19).
```

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml
git commit -m "test(pytest): document session loop scope decision" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 3: Fixture timeouts (audit point 3)

**Files:**
- Modify: `pyproject.toml:157-158` (`timeout_func_only`)
- Maybe modify: `scripts/e2e_run.py:123-137` (subprocess timeout for the E2E stack if the full run shows fixture hangs)

**Interfaces:** Consumes: – · Produces: –.

**Decision rule:** the flag is dropped only if the full run and an E2E leg are green. On a fixture timeout: keep the flag and protect the E2E stack start in `e2e_run.py` with an explicit subprocess timeout.

- [ ] **Step 1: Establish what is unbounded today**

Read `pyproject.toml:158` (`timeout_func_only = true`) and note that fixtures have no timeout with it; the E2E recipes set `--timeout=240` globally (`scripts/e2e_run.py:133`), unit tests only 30 s.

- [ ] **Step 2: Change** – remove the line `timeout_func_only = true`.
- [ ] **Step 3: Full run**

```bash
heavy-slot run "pytest-hardening: fixture timeout check" -- just test
```

Expected: green.

- [ ] **Step 4: E2E leg (one file, not gated)**

```bash
just test-e2e-file app/capabilities/chat/e2e/<datei> -x
```

Expected: green.

- [ ] **Step 5: Decide** – both green → keep. Red with fixture timeout → revert the line, add a subprocess timeout around the stack start in `e2e_run.py` (derive the value from the failure log, about 120–180 s), comment at line 158.
- [ ] **Step 6: Commit**

```bash
git add pyproject.toml scripts/e2e_run.py
git commit -m "test(pytest): bound fixture time as well" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 4: Timeout method under xdist (audit point 4)

**Files:**
- Modify: `pyproject.toml:157` – only if the evidence favors `signal`, otherwise add a comment.
- Temp, do not commit: `~/.tmp/opencode/pytest-hang/test_hang.py`

**Interfaces:** Consumes: – · Produces: –.

- [ ] **Step 1: Create the hang file**

```python
# ~/.tmp/opencode/pytest-hang/test_hang.py
import time
import pytest

@pytest.mark.timeout(2)
def test_hang():
    time.sleep(60)

def test_after():
    assert True
```

- [ ] **Step 2: Observe today's method (`thread`)**

```bash
uv run pytest ~/.tmp/opencode/pytest-hang -q -n 2 --timeout-method=thread
```

Note: exit code, whether `test_after` is still reported, whether a worker dies.

- [ ] **Step 3: Observe `signal`**

```bash
uv run pytest ~/.tmp/opencode/pytest-hang -q -n 2 --timeout-method=signal
```

- [ ] **Step 4: Decide** – `signal` works under xdist and loses fewer tests → change the setting. Otherwise keep `thread` and comment:

```toml
# thread: the only working method under xdist; on timeout the worker dies
# together with the queue (deliberate, the CI job timeout is the second safeguard).
```

- [ ] **Step 5: Delete the temp file** (`rm -rf ~/.tmp/opencode/pytest-hang`) **and commit**

```bash
git add pyproject.toml
git commit -m "test(pytest): document timeout method under xdist" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 5: Local/CI parity (audit point 5)

**Files:**
- Modify: `justfile:141,146-147` (`test-cov`)

**Interfaces:** Consumes: – · Produces: –.

**Decision rule:** `-n` always if `CI=true just test-cov` is at least 30 % faster than serial and both are green. Otherwise the condition stays and a comment line explains the divergence.

- [ ] **Step 1: Measure serially**

```bash
heavy-slot run "pytest-hardening: coverage serial" -- /usr/bin/time -v just test-cov
```

- [ ] **Step 2: Measure with the CI path**

```bash
heavy-slot run "pytest-hardening: coverage parallel" -- env CI=true /usr/bin/time -v just test-cov
```

(The recipe line `:141` enables `-n` only with `CI=true` – that is exactly the CI path.)

- [ ] **Step 3: Decide and adjust `justfile` if needed** – set `-n` unconditionally or add a comment at line 141.
- [ ] **Step 4: Commit**

```bash
git add justfile
git commit -m "test(gates): align local coverage run with CI parallelism" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 6: Hypothesis profile (audit point 6)

**Files:**
- Modify: `app/conftest.py` (profile registration next to the DB setup)

**Interfaces:** Consumes: – · Produces: loaded Hypothesis profile `loaded` for property tests.

- [ ] **Step 1: Check whether Hypothesis reads pyproject config** – query context7 for the current Hypothesis docs. If yes: configure it there and adjust Steps 2–3; otherwise continue.
- [ ] **Step 2: Evidence – property tests run with the default deadline**

```bash
just test-file app/capabilities/knowledge/tests/test_chunking_properties.py
```

Add `--durations` or check the log: DeadlineHealthCheck is only incidentally uncritical today.

- [ ] **Step 3: Register the profile** – in `app/conftest.py`:

```python
import os

from hypothesis import settings

settings.register_profile("loaded", deadline=None)
settings.load_profile(
    os.environ.get(
        "HYPOTHESIS_PROFILE",
        "loaded" if os.environ.get("CI") or os.environ.get("PYTEST_XDIST_WORKER") else "default",
    )
)
```

- [ ] **Step 4: Evidence – the profile takes effect**

```bash
# Probe as a throwaway test under app/: the conftest loads only under pytest.
# app/kernel/tests/test_zz_deadline_probe.py asserts settings.default.deadline is None.
uv run pytest app/kernel/tests/test_zz_deadline_probe.py -q -n 1 -s
rm app/kernel/tests/test_zz_deadline_probe.py
```

Expected: `None` with the variable set, `timedelta(...)` otherwise. Then both property test files green via `just test-file`.

- [ ] **Step 5: Commit**

```bash
git add app/conftest.py
git commit -m "test(pytest): drop hypothesis deadline under xdist and CI" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 7: Refine coverage exclusions (audit point 7; E2E helpers from point 11)

**Files:**
- Modify: `pyproject.toml:164-177` (`exclude_lines`, `omit`)

**Interfaces:** Consumes: – · Produces: measurable lines in `serialize.py:55`, `quotes.py:43`, `rendering.py:249`.

- [ ] **Step 1: Negative evidence – today's exclusion eats real lines**

```bash
uv run python - <<'EOF'
import re
old = re.compile(r"\.\.\.")
new = re.compile(r"^\s*\.\.\.\s*(#.*)?$")
for line in ["    ...", "list[tuple[object, ...]] = []", "    def bar(self) -> None: ...", "    ...  # stub"]:
    print(repr(line), bool(old.search(line)), bool(new.search(line)))
EOF
```

Expected: `old` matches all four lines – including the executable type line.

- [ ] **Step 2: Change**

```toml
exclude_lines = [
  "pragma: no cover",
  "if TYPE_CHECKING:",
  "raise NotImplementedError",
  "@abstractmethod",
  "^\\s*\\.\\.\\.\\s*(#.*)?$",  # stub body: the line consists only of ...
]
```

and add to `[tool.coverage.report] omit`: `"**/e2e/**"` (E2E helpers are test code, otherwise they show up at 0 %).

- [ ] **Step 3: Positive evidence – the same snippet run** shows `False` for the type line, `True` for the two stub lines.
- [ ] **Step 4: Scoped coverage run (not gated)**

```bash
uv run pytest app/kernel -q --cov=app --cov-branch --cov-report=term-missing
```

Expected: the three cited lines are measurable; **diff** the missing lines against the run from Step 1 (noted before/yourself): if protocol one-liners like `def bar(self) -> None: ...` now show up as missing, add a second narrow exclusion: `"^\\s*(async\\s+)?def\\s+.*:\\s*\\.\\.\\.\\s*$"`, check again.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml
git commit -m "test(coverage): exclude only real ellipsis stubs" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 8: Coverage lower bound as a ratchet (audit point 8)

**Files:**
- Modify: `pyproject.toml:164-177` (`fail_under`)

**Interfaces:** Consumes: – · Produces: gate that breaks on coverage regression.

- [ ] **Step 1: Measure the number** (after Task 7, so the number is based on the corrected measurement)

```bash
heavy-slot run "pytest-hardening: coverage total" -- just test-cov
```

Read the total from `coverage.xml`, note it.

- [ ] **Step 2: Set the ratchet**

```toml
--cov-fail-under=<floor(Total) - 1> in the test-cov recipe line (justfile) - not [tool.coverage.report] fail_under, which would redden every partial --cov run.
```

- [ ] **Step 3: Evidence – the gate bites**

`just test-cov` → green. Counter-check on the same data state: `uv run coverage report --fail-under=99` → exit != 0 (the recipe takes no arguments).

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml
git commit -m "test(coverage): ratchet a minimum coverage" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 9: conftest import side effects (audit point 9)

**Files:**
- Modify: `app/conftest.py:32-34` (DB creation) and `:121` (sessionfinish)
- Read/maybe modify: `app/kernel/db/testsupport.py`

**Interfaces:** Consumes: `testsupport` functions for DB creation (take the exact names when reading). Produces: `NARRE_DATABASE_URL` stays set at import time; physical DB creation only in a session-autouse fixture.

- [ ] **Step 1: Negative evidence – collection needs Postgres today**

```bash
NARRE_TEST_DATABASE_URL=postgresql+asyncpg://narrare:narrare@127.0.0.1:1/narrare uv run pytest --collect-only -q
```

Expected today: an error already at import/setup.

- [ ] **Step 2: Refactor** – keep setting the env var at import (settings read it early), move the sweep from `test_database` into `ensure_database` (once per prefix), move DB creation into the session-autouse fixture; the drop in `pytest_sessionfinish` stays but runs only if the fixture created the DB.
- [ ] **Step 3: Positive evidence** – the same command as Step 1 now collects through without a reachable DB.
- [ ] **Step 4: Full run**

```bash
heavy-slot run "pytest-hardening: conftest refactor" -- just test
```

Expected: green.
- [ ] **Step 5: Commit**

```bash
git add app/conftest.py app/kernel/db/testsupport.py
git commit -m "test(pytest): create the test database in a fixture" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 10: E2E guard in `just test-file` (audit point 10)

**Files:**
- Modify: `justfile:133-137` (`test-file`)

**Interfaces:** Consumes: – · Produces: abort with a hint for E2E paths.

- [ ] **Step 1: Change** – before the pytest call:

```bash
    @case "{{file}}" in e2e/*|*/e2e/*) echo "E2E-Datei: just test-e2e-file {{file}}"; exit 1;; esac
```

- [ ] **Step 2: Evidence on both sides**

```bash
just test-file e2e/shell/<datei>            # expected: abort with a hint
just test-file app/kernel/tests/test_context.py   # expected: runs
```

- [ ] **Step 3: Commit**

```bash
git add justfile
git commit -m "test(gates): refuse e2e files in the generic test recipe" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 11: `scripts/tests` as a package (audit point 11)

**Files:**
- Create: `scripts/__init__.py`, `scripts/tests/__init__.py` (empty)
- Modify: only if imports in `scripts/tests` need adjusting.

**Interfaces:** Consumes: – · Produces: `scripts.tests.*` as module names.

- [ ] **Step 1: Evidence – list today's imports**

```bash
grep -rn "^import \|^from " scripts/tests scripts | grep -v "scripts\." | sort -u
```

Note which top-level names (e.g. `testsupport`) the tests import.
- [ ] **Step 2: Create the package** – both `__init__.py` empty.
- [ ] **Step 3: Enforce the rule – collection run**

```bash
just test-file scripts/tests
```

Expected: green, no import mismatch errors. If an import fails, switch the import to the package path (`from scripts.x import ...`) and run again.
- [ ] **Step 4: Commit**

```bash
git add scripts/__init__.py scripts/tests/__init__.py
git commit -m "test(scripts): make the test tree a package" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 12: Final gate and whole-branch review

**Files:** none.

- [ ] **Step 1: Full gates**

```bash
heavy-slot run "pytest-hardening: verify" -- just verify
heavy-slot run "pytest-hardening: e2e chat" -- just test-e2e chat
```

Expected: both green.
- [ ] **Step 2: Whole-branch review** by an independent reviewer (Lane B requirement, `REVIEW.md`), work through the findings.
- [ ] **Step 3: Branch report** – one line per audit point: changed / documented / discarded, with evidence.

---

## Self-check of the plan

- Points 1–11 are each assigned to exactly one task: 1→T1, 2→T2, 3→T3, 4→T4, 5→T5, 6→T6, 7→T7, 8→T8, 9→T9, 10→T10, 11→T1 (scratch/mutmut) + T7 (e2e omit) + T11 (scripts).
- Each review focus point has its pin step in the responsible task.
- No task shares code with another; interface blocks are empty, the type consistency check is dropped.