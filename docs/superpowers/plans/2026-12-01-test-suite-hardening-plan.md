# Test suite hardening (Implementation Plan)

**Date:** 2026-12-01. The owner's decisions of 2026-12-01 and 2026-12-09 are recorded
in the spec; every open question of this plan is decided.

**Evidence:** unversioned, in `.superpowers/sdd/lane-b-test-suite-hardening/` of the main
checkout — reports, review packages, logs.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the test suite tell the truth: the mutation sweep checks its mutants on isolated workers, a red E2E leaves diagnostics, no API state crosses a module boundary, the frontend tests lose their hand-maintained cleanup and their hand-built API responses, and the E2E names UI texts by catalog key.

**Architecture:** Bounded PRs in a fixed order, each with one implementer and one independent review of the whole diff. Tasks 1 and 2 share PR 1 (CI); Tasks 3, 4 and 5 are PRs 2, 3 and 4; Task 6 starts the mock wave with a helper and a pilot; Task 8 starts the text wave with a helper and a pilot and Task 9 carries it per capability; Task 7 is a measurement that runs in parallel. Each task ends at a green gate and an uncommitted tree; the commit follows a green review.

**Tech Stack:** Python 3.14, FastAPI, pytest, pytest-xdist, pytest-playwright 0.10.0, mutmut 3.10.0, GitHub Actions, just, Vite, Vitest 5.1.1, TypeScript 7.0.2, openapi-fetch 0.17.0, pnpm.

**Spec:** `docs/superpowers/specs/2026-12-01-test-suite-hardening-design.md`. State of
2026-12-09; the build started from `narrare/main@9c5b7342a`.

## Global Constraints

- Repo `/home/kiesow/projects/narrare`, remote `narrare` (not `origin`), base `main`.
- Hidden commit types only: `ci`, `chore`, `refactor`, `test`. No `User-visible:` line. The commit trailer is `Assisted-by: OpenCode (<model>)`; author and committer stay the human.
- **Do not commit.** A Lane B change commits only after the review is green. Leave the tree uncommitted and report the files, the gates and their exact output.
- No `--no-verify`, no force push.
- English in code, tests and developer documentation (`docs/_shared/CONSTRAINTS.md:24`).
- Never fix a flake by re-rolling, skipping or raising a timeout without understanding why (`docs/_shared/CONSTRAINTS.md:57-63`).
- Quality is measured before adoption (`docs/_shared/CONSTRAINTS.md:39`): every number this plan asks for is written down before the step that depends on it runs.
- No new checker, hook, registry or required field; no test-only branch or test-only setting in production code.
- Gate claims come from a read log and its exit code. `just check` is the fast gate; `just verify` runs the suites; `just test-file <path>` and `just test-e2e-file <path>` are the inner loops; `just dev-services` starts both Postgres servers.
- The machine is shared (9 GB): never kill another session's processes or stacks; E2E clean-up touches only this run's own.
- Frontend gates run with `CI=true` in the shared checkout.
- Each PR is one implementer and, after the tree is ready, one independent reviewer of the whole diff against `main`. Both run on `zai-coding-plan/glm-5.3-flash` (owner decision 2026-12-09 for the implementer: OpenCode Go's monthly window is nearly spent; owner decision 2026-12-07: plans, reviews, research and implementation on Z.ai, Go only in an emergency). The pins live in the local config, never in the shared `AGENTS.md`.

## Owner decisions of 2026-12-09, taken on the re-measured numbers

- Topic 16, UI text lookup: done — Tasks 8 and 9.
- Topic 15, typed API responses: the helper and the pilot first (Task 6); the rest of the wave (M2…Mn) is dispatched only after the owner has seen the pilot's numbers.

## Review Focus

1. **A mutation job that is green while checking nothing** — the 2026-12-02 run is this failure. Test: Task 1 Step 5 (the guard's exit codes on crafted reports); the first real run on the PR branch (Step 8) is the PR's merge gate.
2. **Mutation verdicts that are noise because workers share one test database.** Test: Task 1 Step 1 fixes `spawn`; the first build's cell run showed 197 mutants on 197 distinct run databases.
3. **An E2E artifact that a second xdist worker deletes.** Test: Task 2 Step 4 fails one file per worker and asserts both artifact folders.
4. **A reused stack that starts the next module on an environment a test mutated.** Test: Task 3 Step 1.
5. **`unstubGlobals` undoing a stub a file made in `beforeEach`.** Pinned by the installed runner's order (cleanup first); the full web suite is the proof (Task 4 Step 4).
6. **A response helper that accepts a body the server never sends.** Test: Task 6 Step 1's three `@ts-expect-error` lines, each confirmed in Step 3.
7. **A text helper that answers a message the app does not show** — a second renderer, or a parameterized message returned raw. Test: Task 8 Step 1 pins that only parameter-free messages resolve and that an unknown key raises.

---

### Task 1: The mutation sweep checks its mutants, isolated, in a measured budget

**Files:**
- Modify: `pyproject.toml` (`[tool.mutmut]`, lines 179-186)
- Modify: `.github/workflows/mutation.yml` (whole file, 39 lines)

**Interfaces:**
- Consumes: the test Postgres service block of `.github/workflows/_test.yml:34-46`; the default test port 5433 (`app/kernel/db/testsupport.py`).
- Produces: artifact `mutation-report`; nothing later tasks import.

- [ ] **Step 1: Change the configuration**

In `pyproject.toml`, `[tool.mutmut]` becomes:

```toml
source_paths = ["app/", "scripts/"]
also_copy = [
  # every other repository path the four folders read, one per line,
  # each with a comment naming the tests that read it (a sandbox probe decides)
]
only_mutate = ["app/kernel/**/*.py"]
do_not_mutate = ["app/kernel/**/tests/**", "app/kernel/testing/**"]
pytest_add_cli_args_test_selection = [
  "app/kernel/tests",
  "app/kernel/db/tests",
  "app/kernel/updates/tests",
  "app/kernel/content/tests",
]
pytest_add_cli_args = ["-q"]
process_isolation = "spawn"
```

with the comment rewritten to say why: tests and test infrastructure are 79 % of the mutants and earn nothing; `spawn` gives every mutant a fresh interpreter, and so a test database of its own, where a forked worker would share the run token's database (`testsupport.py:82-90`) with its siblings.

The sandbox is why the configuration needs more than the exclusion. mutmut copies
`source_paths` and `also_copy` into `mutants/` and runs pytest there with
`--rootdir=.`; the 2026-12-02 run aborted at collection because `scripts` was
not importable there and the contract tests' artifacts were absent. Everything
the four folders read is copied, and every selected test has to pass in the
sandbox — the statistics run requires exit code 0 and aborts the sweep before
the first mutant otherwise. A sandbox probe decides the set: run the four
folders once in a copied sandbox and read what fails to import or to open.

Two tests start a child interpreter with `uv run python`; inside the sandbox
that child lacks mutmut and cannot import the mutated `app`. They start
`sys.executable` instead — the interpreter pytest itself runs on — when that
preserves what the test proves; the report names file, line, the proof and the
normal-run result for each. A test whose meaning the change would not keep is
deselected for the sweep by node id (`--deselect`, with a comment), never
weakened.

- [ ] **Step 2: Take the local facts from the build of 2026-12-09; run nothing more locally**

Owner's decisions of 2026-12-09: the sweep is measured in CI, not on the local
machine; and no job runs for hours — the sweep is a monthly rotation in which
every job stays under 60 minutes. The first build's local runs stand as facts
(PR 1's report): about 8 minutes fixed cost per fresh job; 17,423 mutants,
10,233 of them with tests; under `spawn` about 1.85 s per mutant at four
children, whatever its tests' own duration. One job cannot run the sweep, and
no further local mutmut run is made.

- [ ] **Step 3: Cut the rotation from the estimates already on disk**

`pr1/logs/mutation-estimates.txt` (one line per mutant with tests: its
estimate in ms and its name) is the only input; nothing is run. Per prefix
`app.kernel.<entry>[.<second entry>]`: the number of mutants with tests `N`
and the sum of the estimates `S` in seconds. A slice's predicted minutes are
`N × 1.85 / 60 + S / 4 / 60` — the measured overhead per mutant at four
children plus a quarter of the serial estimate. Build an ordered list of
slices that together cover every top-level entry of `app/kernel` (every
directory but `tests`, `testing` and `__pycache__`, and every root module),
each predicted at 40 minutes or less; cut an entry by its second-level
entries, and by fnmatch character classes where one file family is too big
(`app.kernel.db.migrations.versions.[0-4a]*`). Record mutants and predicted
minutes as a comment on every slice.

- [ ] **Step 4: Write the rotation workflow**

`.github/workflows/mutation.yml`:

- `on`: the unchanged schedule `17 4 1 * *`, and `workflow_dispatch` with an
  optional string input `slice` — the name of a slice to run out of turn.
- Two independent jobs with the same trigger, each `permissions: { contents:
  read }` and `timeout-minutes: 60`, each with the Postgres service copied
  verbatim from `_test.yml:34-46` and `_test.yml`'s PGDG client 17 step:
  `mutation` runs the slice, `untested` writes the map of functions without
  tests. Two jobs, because one job carrying both lands at 59 of its 60
  minutes for the largest slice.
- The rotation is a JSON file, `.github/mutation-rotation.json`: an object per
  slice — `name`, `patterns`, `mutants`, `predicted_minutes`. The pick step
  reads it with the standard library; nothing of it is expanded into the
  shell (zizmor's template-injection audit).
- Steps: checkout with `persist-credentials: false`;
  `./.github/actions/setup` with `node: "false"`;
  - pick: the named slice, or this month's — a counter of months since
    December 2026, modulo the number of slices, so it advances across years;
    and a completeness check that reads the top-level entries of
    `app/kernel` from the checked-out tree and fails the job when one of them
    is in no slice's patterns ("add it to the rotation");
  - run: `mutmut run <the slice's patterns, each as app.kernel.<pattern>>
    --max-children 4` — no `|| true`. A slice without mutants passes
    visibly: its run names mutmut's nothing-matches assert in its log,
    records the confirmed-empty result, and the guard passes the slice only
    on that marker plus an empty slice report — and no slice of the rotation
    is empty, every slice carries at least one mutant;
  - report, `if: always()`: `mutmut results --all true` into
    `mutation-report.txt` (`--all` takes a value in 3.10.0), plus a summary
    with one count per status for the slice's own mutants — the lines whose
    name matches one of the slice's patterns, because `results` prints every
    other mutant as `not checked`;
  - the second job, `untested`, independent of the first: generation and
    statistics without a mutant — the no-match `mutmut run` the first build
    used, its expected non-zero exit asserted, never swallowed; then the
    statistics file removed first (a stale one wipes the test associations),
    then `mutmut print-time-estimates`; its `<no tests>` lines counted per
    top-level entry into `no-tests.txt` and the step summary — the whole
    kernel, every month, without running a mutant;
  - a guard that fails the job when the report is missing, when the slice has
    mutants and none was checked, or when one of its own lines is
    `not checked`;
  - `actions/upload-artifact` at the pinned SHA the repo uses, name
    `mutation-report-<slice>` in the first job, `mutation-untested` with
    `no-tests.txt` in the second, `if-no-files-found: error`,
    `retention-days: 30`.
- Remove the `mutants/` upload. Align the header comment with what runs: a
  monthly rotation, advisory; the whole kernel takes as many months as there
  are slices — eighteen with today's numbers.

- [ ] **Step 5: Prove the guard locally**

The guard's two shell lines run against three crafted files in `/tmp/opencode`: a report with the slice's `killed` and `survived` lines beside other slices' `not checked` lines (exit 0), the same with one `: not checked` line (non-zero), and an empty file (non-zero). Record the three exit codes.

- [ ] **Step 6: Gate**

`just check` and `just test-e2e settings` (the workflow change owes the smoke suite); record both outputs.

- [ ] **Step 7: Stop**

Report: the files, the guard's exit codes, the gate output. Do not commit.
- [ ] **Step 8: The run on GitHub — after the green review, on the PR branch**

Nothing is committed before the review is green, so the first real run is the PR's merge gate, not the implementer's proof: once the reviewed change is committed and pushed, `gh workflow run mutation.yml --ref <pr-branch>` twice, with `slice` set to the smallest slice and then to the largest; the PR stays open until both runs' reports exist, have no `not checked` of their own, and the jobs' conclusions follow them. Both durations are written on the PR beside their slices' predictions; a slice that takes more than 45 minutes is split before the merge.

---

### Task 2: E2E diagnostics that survive two workers, one effective timeout, strict markers

**Files:**
- Modify: `justfile` (`test-e2e` line 139, `test-e2e-file` line 164)
- Modify: `app/conftest.py`
- Modify: `.github/workflows/_e2e.yml` (after the E2E step, line 121)
- Modify (only if Step 7 needs it): `pyproject.toml`

**Interfaces:**
- Consumes: pytest-playwright 0.10.0's `--tracing`, `--screenshot`, `--output` (default `test-results`) and its session fixture `delete_output_dir` (`pytest_playwright/pytest_playwright.py:95-111`).
- Produces: artifact `e2e-artifacts-<capability>`; nothing later tasks import.

- [ ] **Step 1: Make the artifact folder belong to the run, not to a worker**

In `app/conftest.py` add a fixture with the plugin's name, which overrides it (the repo already overrides `browser_context_args` this way, `app/capabilities/conftest.py:13`):

```python
@pytest.fixture(scope="session", autouse=True)
def delete_output_dir() -> None:
    """pytest-playwright's own session fixture removes the whole artifact
    folder at session start — once per xdist worker, so a late worker would
    delete the failures an early one already wrote. The E2E recipes clear the
    folder before pytest starts: one deletion per run, before any worker exists.
    """
```

- [ ] **Step 2: Change the recipes**

`test-e2e`: after `set -euo pipefail`, `rm -rf test-results`; the pytest line becomes `uv run pytest $paths -v -m e2e --timeout=240 --tracing=retain-on-failure --screenshot=only-on-failure -n "$workers"`. `test-e2e-file`: becomes a bash recipe (`#!/usr/bin/env bash`, `set -euo pipefail`, `rm -rf test-results`) with the same flags. One comment line per recipe: the per-test timeout is the module's marker (31 modules at 240 s, 3 at 120 s), the CLI value is the floor for a module without one; the flags keep a trace and a screenshot of every failure in `test-results/`.

- [ ] **Step 3: Prove one failure leaves its files**

Add a temporary failing assertion after a page interaction in `app/capabilities/settings/e2e/test_settings_e2e.py`, run `just test-e2e-file app/capabilities/settings/e2e/test_settings_e2e.py`, confirm `test-results/<test>/trace.zip` and a PNG exist under that test's folder, remove the assertion.

- [ ] **Step 4: Prove two workers keep both**

Add a temporary failing assertion to one test each in two E2E files of the `settings` capability, run `just test-e2e settings 2`, confirm both tests' folders hold a trace and a screenshot, remove both assertions.

- [ ] **Step 5: Read what tracing costs from CI**

The PR's own CI run carries the flags; the last run on `main` does not. After
the commit, compare the `e2e-suites (<capability>)` job durations of the PR's
run with `main`'s and record the table on the PR. Up to 15 % more and no new
timeout: done. Above 15 %, or with a new timeout: a fix commit moves the two
flags behind `NARRE_E2E_TRACE=1` in both recipes, set only in `_e2e.yml`'s
- [ ] **Step 6: Upload on failure**

In `_e2e.yml`, after the E2E step: `actions/upload-artifact` at the pinned SHA the repo uses, `if: failure()`, `name: e2e-artifacts-${{ inputs.capability }}`, `path: test-results/`, `if-no-files-found: warn`, `retention-days: 7`. (`warn`, because a failure before the browser starts has nothing to upload.)

- [ ] **Step 7: The artifact on GitHub — after the green review**

A red CI run needs a failing test, and no commit exists before the review is green, so the coordinator produces it on an evidence branch, never on the PR branch: one commit with this task's diff plus the planted failing test, a draft PR for the CI run, the artifact `e2e-artifacts-settings` seen on the red run, then the PR closed and the branch deleted. That commit carries the trailer like any other. The real PR stays open until the artifact was seen.

- [ ] **Step 8: Settle strict markers by experiment**

```bash
uv run pytest app/kernel/tests/test_justfile_contracts.py -m definitely_not_a_marker -q
```

Non-zero exit with `PytestUnknownMarkWarning` raised as an error: `filterwarnings = ["error"]` already covers it; record the exit code, change nothing. Exit code zero: add `strict = true` under `[tool.pytest.ini_options]` and repeat.

- [ ] **Step 9: Gate**

`just check`; `just test-e2e settings`; record both outputs.

- [ ] **Step 10: Stop**

Report: the local artifact paths of Steps 3 and 4, the tracing numbers and the choice, the strict experiment's exit code, the gate output. Do not commit. The evidence run of Step 7 is reported on the PR by the coordinator.

---

### Task 3: No API process and no mutated environment crosses a module boundary

**Files:**
- Modify: `app/kernel/testing/stack.py` (`_CAPABILITY_STACKS` line 587, `_start_capability_stack` 590, `_reset_cached_stack` 641, `acquire_stack` 653)
- Modify: `app/kernel/tests/test_stack_reset.py`
- Modify: `app/capabilities/{settings,writing,knowledge,setup}/e2e/conftest.py`
- Modify: `app/capabilities/prompts/e2e/test_prompts_e2e.py`
- Modify: `docs/superpowers/specs/2026-11-11-e2e-parallel-design.md`
- Test: `app/kernel/tests/test_stack_reset.py`

No production file.

**Interfaces:**
- Consumes: `Stack.stop_api()` and `Stack.start_api()` (`stack.py:452-468`).
- Produces: `_cache_key(capability: str, env: Mapping[str, str] | None, seed_user: bool) -> tuple[str, frozenset[tuple[str, str]], bool]`; `_CAPABILITY_STACKS: dict[that tuple, Stack]`. `acquire_stack(capability, *, database, seed_user, env=None)` keeps its signature.

- [ ] **Step 1: Write the failing restart test**

Add a helper above the tests:

```python
def _no_processes(monkeypatch: pytest.MonkeyPatch) -> mock.MagicMock:
    """Keep a cache hit off the real process calls: `_stop` and `_wait_for`
    record, `_spawn_api` returns a fresh fake process."""
    stop_mock = mock.MagicMock()
    spawn_mock = mock.MagicMock(side_effect=lambda _environment: mock.MagicMock())
    monkeypatch.setattr(stack, "_stop", stop_mock)
    monkeypatch.setattr(stack, "_spawn_api", spawn_mock)
    monkeypatch.setattr(stack, "_wait_for", mock.MagicMock())
    return stop_mock
```

Extend `_fake_stack` with `environment: Mapping[str, str] | None = None`. Then:

```python
def test_a_cache_hit_starts_a_fresh_api_on_the_requested_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cached = _fake_stack(environment={"NARRE_EMBEDDING_MODEL": "named-by-a-test"})
    stack._CAPABILITY_STACKS[stack._cache_key("cap", {"A": "1"}, True)] = cached
    old_api = cached.api
    reset_mock = mock.MagicMock()
    monkeypatch.setattr(stack, "_reset_cached_stack", reset_mock)
    stop_mock = _no_processes(monkeypatch)

    result = stack.acquire_stack("cap", database="testdb", seed_user=True, env={"A": "1"})

    assert result is cached
    assert result.api is not old_api
    stop_mock.assert_called_once_with(old_api)
    assert result.environment == stack._environment("testdb", {"A": "1"})
    reset_mock.assert_called_once_with("testdb", True)
```

- [ ] **Step 2: Run it and see it fail**

`just test-file app/kernel/tests/test_stack_reset.py` — expected: `AttributeError: module 'app.kernel.testing.stack' has no attribute '_cache_key'`.

- [ ] **Step 3: Write the failing key test**

```python
def test_two_environments_of_one_capability_keep_separate_stacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one = _fake_stack(environment={"A": "1"})
    two = _fake_stack(environment={"A": "2"})
    stack._CAPABILITY_STACKS[stack._cache_key("cap", {"A": "1"}, True)] = one
    stack._CAPABILITY_STACKS[stack._cache_key("cap", {"A": "2"}, True)] = two
    one_old, two_old = one.api, two.api
    monkeypatch.setattr(stack, "_reset_cached_stack", mock.MagicMock())
    stop_mock = _no_processes(monkeypatch)

    result = stack.acquire_stack("cap", database="testdb", seed_user=True, env={"A": "1"})

    assert result is one
    assert stop_mock.call_args_list == [mock.call(two_old), mock.call(one_old)]
```

- [ ] **Step 4: Implement**

In `stack.py`:

- `_cache_key` returns `(capability, frozenset((env or {}).items()), seed_user)`.
- `acquire_stack`: compute the key; remove every cached stack whose key differs and stop its API if it has one (the port handover, now across environments of one capability too); on a live hit, reset the database as today unless `ATTACH`, then — when the stack has an API — set `cached.environment = _environment(database, env)`, `cached.stop_api()`, `cached.start_api()`, and return it; on a dead hit, delete and start fresh. An attached stack (`api is None`) is neither reset nor restarted. `_start_capability_stack` writes the cache under `_cache_key(capability, env, seed_user)` in both of its branches, attached and spawned — `acquire_stack` is not the only writer.
- Update the four existing tests to `stack._cache_key("cap", None, True)` and give the three that hit the cache a `_no_processes(monkeypatch)` line.

- [ ] **Step 5: Run the stack tests**

`just test-file app/kernel/tests/test_stack_reset.py` — expected: six tests green.

- [ ] **Step 6: Collapse the six fake capability names**

Each becomes its real capability with the `env` it already passes: `knowledge-bare` and `knowledge-catalog` → `"knowledge"`; `settings-bare` and `settings-catalog` → `"settings"`; `writing-bare` → `"writing"`; `setup-connection` → `"setup"`. Delete the normalisation block (`settings/e2e/conftest.py:475-485`) and the docstring sentences that explain the gap (`settings/…:447`, `knowledge/…:352`).

- [ ] **Step 7: Take the cooldown wait out of the prompts leg**

`_run_live_test(page: Page, editor: Locator, stack: Stack)`: first `stack.stop_api()` and `stack.start_api()` — an empty ledger, as 22 sites in the writing and settings legs already do — then one click and `expect(editor.get_by_test_id("live-done")).to_be_visible()`. Delete `COOLDOWN_TEXT`, the retry branch and the comment about the sibling leg's window (`test_prompts_e2e.py:97-101`); the four call sites pass `installed`. The rate-limit test's second click (`:373-375`) is not edited.

- [ ] **Step 8: Rename "Hebel 2"**

The five comments and docstrings in `stack.py` (`:447, :580, :642, :670, :672`) and the module docstring of `test_stack_reset.py:1` say "stack reuse" / "the reuse pilot's risk" — no literal translation of "Hebel".

- [ ] **Step 9: State the decision in the spec**

In `docs/superpowers/specs/2026-11-11-e2e-parallel-design.md`, the paragraph at `:90-94` gains the decision: the API process is never reused across test modules and every module starts on the environment its fixture asked for; the database and the web server are reused.

- [ ] **Step 10: Prove it end to end**

`just test-e2e prompts` — green, and `rg wait_for_timeout app/capabilities/prompts/e2e` prints nothing. Wall time of the `prompts`, `writing`, `settings` and `knowledge` legs before and after (the before numbers from a stash or a second worktree at `main`), all four in the PR body.

- [ ] **Step 11: Gate**

`just verify` for the affected scope once, before the review; record the command and its output.

- [ ] **Step 12: Stop**

Report: the files, the four before/after timings, the gate output. Do not commit.

---

### Task 4: vitest restores stubbed globals

**Files:**
- Modify: `web/vite.config.ts` (`test` block, line 44)
- Create: `web/lib/test/globals.test.ts`

**Interfaces:**
- Consumes: Vitest 5.1.1's `test.unstubGlobals` — it calls `vi.unstubAllGlobals()` before each test and before the file's `beforeEach` hooks (`dist/chunks/run.zBhXlcZQ.js`, `runTest`).
- Produces: the config contract test; nothing later tasks import.

- [ ] **Step 1: Write the failing contract test**

`web/lib/test/globals.test.ts`:

```ts
import { describe, expect, it, vi } from "vitest";

describe("unstubGlobals", () => {
  it("lets a test stub a global", () => {
    vi.stubGlobal("__narrareProbe", 1);
    expect((globalThis as unknown as { __narrareProbe?: number }).__narrareProbe).toBe(1);
  });

  it("has restored it before the next test", () => {
    expect("__narrareProbe" in globalThis).toBe(false);
  });
});
```

- [ ] **Step 2: Run it and see it fail**

`CI=true pnpm --dir web exec vitest run lib/test/globals.test.ts` — expected: the second test fails because the global survived.

- [ ] **Step 3: Add the configuration**

In `web/vite.config.ts`, inside `test`, add `unstubGlobals: true`.

- [ ] **Step 4: Run the file and the full suite**

The file, then `CI=true pnpm --dir web test`. Both green. The suite is the proof that the 31 files stubbing in `beforeEach` and the 11 fake-timer files are unaffected; the suite has no concurrent tests.

- [ ] **Step 5: Try the two neighbours, keep what stays green**

Add `restoreMocks: true`, run the full suite; then `unstubEnvs: true`. Keep a flag only if the suite is green; revert it and record the failing files otherwise.

- [ ] **Step 6: Gate**

`CI=true pnpm --dir web test` and `pnpm --dir web typecheck`; record both outputs.

- [ ] **Step 7: Stop**

Report: the flag(s) kept, the failing files for any reverted flag, the gate output. Do not commit.

---

### Task 5: E2E helpers leave `conftest.py`

One PR per capability, largest first. Files that import from conftest: knowledge 10, writing 8, planning 4, settings 6, setup 4, chat 1, prompts 1 — 34 in all.

**Files (writing as the template):**
- Create: `app/capabilities/writing/e2e/helpers.py`
- Modify: `app/capabilities/writing/e2e/conftest.py` and the 8 importing files
- Same shape for the other six capabilities

**Interfaces:**
- Produces: `app.capabilities.<name>.e2e.helpers` holding the non-fixture names the tests import; fixtures stay in `conftest.py`. Nothing else imports the module.

- [ ] **Step 1: List what the tests import**

`grep -rn "conftest import" app/capabilities/<name>/e2e`. Writing today imports, among others, `await_stored_body`, `create_chapter`, `create_novel`, `set_daily_goal`, `set_theme`, `write_scene`, `DATABASE`, `SETUP_ANSWERS`. The moved set is the transitive closure of those names: a private helper they call (`_client`, `_patch_settings`) moves with them, because a helper must not import back from `conftest.py`.

- [ ] **Step 2: Move the non-fixture names**

Create `helpers.py` with exactly those names, moved unchanged. Leave every `@pytest.fixture` in `conftest.py`; import from `helpers` inside `conftest.py` where a fixture uses a moved helper.

- [ ] **Step 3: Point the test files at the module**

`from app.capabilities.<name>.e2e.conftest import (…)` becomes `from app.capabilities.<name>.e2e.helpers import (…)`; `from .conftest import DATABASE` (`test_chat_e2e.py:18`) becomes the absolute import of `helpers`.

- [ ] **Step 4: Prove the direction**

`rg "conftest import" app/capabilities/<name>/e2e` names fixtures only. After the last PR: `rg "conftest import" app/*/e2e` names fixtures only.

- [ ] **Step 5: Gate**

`just test-e2e <name>`; green.

- [ ] **Step 6: Stop**

Report: the moved names, the files changed, the E2E result. Do not commit.

---

### Task 6: Typed API responses — the helper and the pilot

**Files (M0, one PR):**
- Create: `web/lib/test/api.ts`
- Create: `web/lib/test/fixtures.ts`
- Create: `web/lib/test/api.test.ts`

**Files (M1, the pilot, its own PR):**
- Modify: the two prompts test files that hold the client mock (`app/capabilities/prompts/web/`), 23 response sites

**Interfaces:**
- Produces (M0):
  - `apiMock(): Record<"GET" | "POST" | "PATCH" | "PUT" | "DELETE", Mock>` — the one cast, documented as untyped plumbing;
  - `reply.get`, `reply.post`, `reply.put`, `reply.patch`, `reply.delete`, each `(path, status, body)` → `{ data, response }` for a 2xx status and `{ error, response }` otherwise, `response` a `Response` with that status;
  - `novel(overrides: Partial<Novel> = {}): Novel`.
- Consumes: `paths` from `web/lib/api/schema.d.ts`.

- [ ] **Step 1 (M0): Write the helper's test first**

`web/lib/test/api.test.ts` pins, by type check and at runtime:

```ts
import { describe, expect, it } from "vitest";

import { novel } from "./fixtures";
import { reply } from "./api";

describe("reply", () => {
  it("builds a success answer for a path's own response", () => {
    const answer = reply.get("/api/writing/novels", 200, [novel()]);
    expect(answer.response.status).toBe(200);
    expect(answer.data).toEqual([novel()]);
  });

  it("refuses what the schema does not send", () => {
    // @ts-expect-error — this path does not answer 201
    reply.get("/api/writing/novels", 201, [novel()]);
    // @ts-expect-error — no 200 of this path has that body
    reply.get("/api/writing/novels", 200, { notAField: true });
    // @ts-expect-error — GET does not serve this path
    reply.get("/api/definitely/not/a/path", 200, {});
    expect(true).toBe(true);
  });
});
```

`pnpm --dir web typecheck` — expected: the file fails because `./api` and `./fixtures` do not exist.

- [ ] **Step 2 (M0): Write `api.ts` and `fixtures.ts`**

`api.ts`: `apiMock()`; `reply` as an object of five functions whose `path`, `status` and `body` parameters are resolved from `paths` — the paths a method serves, the statuses that path answers with, and the JSON content the schema names for that status. `fixtures.ts`: `novel()` with every required field of `NovelRead` (today `author`, `blurb`, `chapter_count`, `created_at`, `genre`, `id`, `language`, `last_exported_at`, `title`, `updated_at`, `word_count`) and `overrides` spread last; read `schema.d.ts` before writing it.

- [ ] **Step 3 (M0): Prove the types bite**

`CI=true pnpm --dir web exec vitest run lib/test/api.test.ts` and `pnpm --dir web typecheck`; both green. Then remove each `@ts-expect-error` in turn and confirm `tsc` reports an error on that line — an unused directive would fail the type check, so green means each line is refused for real. Record the three messages.

If `tsc` reports an unused directive (a call is not refused), stop and report which one with the smallest example.

- [ ] **Step 4 (M0): Gate**

`CI=true pnpm --dir web test`, `pnpm --dir web typecheck`, `just check`; record all three. Report; do not commit.

- [ ] **Step 5 (M1): Convert the pilot**

In the two prompts test files: `const api = apiMock();` replaces the cast; every `{ data: …, response: … }` and `{ error: …, response: … }` literal becomes a `reply.<method>(path, status, body)` call. A literal that `tsc` refuses is written down before it is resolved: test-side drift (fix the literal) or a real mismatch between UI and schema (stop and report it).

- [ ] **Step 6 (M1): Prove and gate**

No hand-built response literal remains in the two files (`rg "^\s*(data|error):"`), the vitest suite and the type check are green. Report: sites converted, time, every refused literal and its resolution. Do not commit.

- [ ] **Step 7: Stop before any further PR**

The coordinator takes the pilot's numbers to the owner: cost per site, drift found, and the order for planning (17 sites), setup (18), settings (34), the shell (34), writing (82), knowledge (115).

---

### Task 8: UI texts by catalog key — the helper and the pilot

**Files (D0, one PR, Lane B protocol):**
- Create: `app/kernel/testing/texts.py`
- Create: `app/kernel/tests/test_texts.py`

**Files (D1, the pilot, its own PR):**
- Modify: `app/capabilities/prompts/e2e/test_prompts_e2e.py` — 16 module constants and one role query

**Interfaces:**
- Produces: `t(key: str, locale: str = "de") -> str` — the message the app ships for `key`, read once per locale from `i18n/<locale>.json` and every `app/capabilities/*/web/i18n/<locale>.json`. Raises `KeyError` naming an unknown key and `ValueError` naming a message that takes parameters.
- Consumes: nothing. The app renders a parameter-free message as its own text (`web/lib/i18n.ts:34-35`), so there is no formatting to mirror.

- [ ] **Step 1: Write the failing helper tests**

`app/kernel/tests/test_texts.py`:

```python
import pytest

from app.kernel.testing import texts


def test_a_key_resolves_to_the_shipped_message() -> None:
    assert texts.t("prompts.live.test") == "Prompt testen"
    assert texts.t("prompts.live.done") == "Antwort erhalten"


def test_an_unknown_key_raises_and_names_itself() -> None:
    with pytest.raises(KeyError, match="no catalog message for 'not.a.key'"):
        texts.t("not.a.key")


def test_a_message_with_parameters_is_refused() -> None:
    with pytest.raises(ValueError, match="shell.rail.switcher.named"):
        texts.t("shell.rail.switcher.named")
```

The first test pins two catalog values on purpose: it is the one place that proves the helper reads the shipped file, and it is updated with the catalog when those two texts change.

- [ ] **Step 2: Run and see them fail**

`just test-file app/kernel/tests/test_texts.py` — expected: `ModuleNotFoundError: No module named 'app.kernel.testing.texts'`.

- [ ] **Step 3: Implement `app/kernel/testing/texts.py`**

Module docstring: what it reads, that the frontend build refuses a key in two catalogs (so the merge is unambiguous), that it answers the base register (the German formality overlay is empty), and why a parameterized message is refused — a second ICU renderer in Python would drift. `_messages(locale)` is `functools.cache`d and merges the shared catalog with the capability catalogs in sorted order. `t` raises `KeyError("no catalog message for '…' in '…'")` and `ValueError("'…' takes parameters; build the expectation in the test")`.

- [ ] **Step 4: Run and see them pass**

`just test-file app/kernel/tests/test_texts.py` — three green. `just check`.

- [ ] **Step 5: Convert the pilot**

In `test_prompts_e2e.py`: `LIVE_TEST = t("prompts.live.test")`, `LIVE_DONE = t("prompts.live.done")`, `SAVED = t("prompts.saved")`, `RATE_LIMITED = t("prompts.live.error.rateLimited")`, and the other twelve constants by their single key (`grep -n '"<value>"' i18n/de.json app/capabilities/*/web/i18n/de.json`). The one role query, `name="Prompts"`, sits under two keys (`shell.hub.prompts`, `prompts.heading`): take the key of the element it queries, read from the component, and write that decision in the PR.

- [ ] **Step 6: Prove the folder is converted**

```bash
uv run python - app/capabilities/prompts/e2e <<'PY'
import glob, json, re, sys
messages = json.load(open("i18n/de.json", encoding="utf-8"))
for path in glob.glob("app/capabilities/*/web/i18n/de.json"):
    messages.update(json.load(open(path, encoding="utf-8")))
values = set(messages.values())
left = 0
for path in glob.glob(f"{sys.argv[1]}/*.py"):
    source = open(path, encoding="utf-8").read()
    left += sum(1 for m in re.finditer(r'name="([^"\\]+)"', source) if m.group(1) in values)
    left += sum(1 for m in re.finditer(r'^[A-Z_]+ = "([^"]+)"', source, re.M) if m.group(1) in values)
print(left)
PY
```

Expected: `0`. Then `just test-e2e prompts` — green.

- [ ] **Step 7: Stop**

Report: the helper tests' output, the sites converted, the one ambiguous value and its decision, the time the conversion took, the E2E result. Do not commit.

---

### Task 9: UI texts by catalog key — the wave

One PR per capability, in this order: planning (41 sites, 4 files), knowledge (31, 7 files), settings (84, 6), setup (87, 4), writing (236, 8 files — two PRs, split by file, so each stays under 400 changed lines). `chat` has no site and gets no PR. The coordinator confirms the order from the pilot's time per site.

**Files per capability:**
- Modify: the E2E test files under `app/capabilities/<name>/e2e/`

**Interfaces:**
- Consumes: `t` from Task 8.
- Produces: nothing later tasks import.

- [ ] **Step 1: Count the folder**

The command of Task 8 Step 6 on `app/capabilities/<name>/e2e`. Expected: the count above.

- [ ] **Step 2: Convert**

Each module constant and each role query whose string is exactly a catalog value becomes `t("<key>")` (`name=t("…")` where the query is inline). A value that sits under several keys — 174 of the 1,623 do, "KI-Regeln" among them — takes the key of the element under test, read from its component; each decision is one line in the PR body. What stays and is listed in the PR: test data, regular expressions, names built by f-string, names composed from several messages, parameterized messages.

- [ ] **Step 3: Prove and gate**

The count prints `0` for the folder; `just test-e2e <name>` is green; `just check`.

- [ ] **Step 4: Stop**

Report: sites converted, the ambiguous values and their decisions, what stayed and why, the E2E result. Do not commit.

---

### Task 7: Measure xdist on the unit suite

**Files:**
- Read: `justfile:116`, `justfile:87` (`verify`), `.github/workflows/_test.yml:88, 91`
- Modify (only if adopted): `justfile`

**Interfaces:**
- Produces: a decision and a log; no code depends on it.

- [ ] **Step 1: Baseline**

On the quiet machine (`uptime` load under 1, `MemAvailable` over 6000 MB), `time just test` twice; record both wall clocks and the log tail. Keep the lower.

- [ ] **Step 2: Candidate**

`time uv run pytest app scripts/tests -n 2` twice under the same conditions; record both. A red run stops the measurement: the answer is "does not work", with the failing test named.

- [ ] **Step 3: Decide**

Adopt only if green and at least 30 % faster than the baseline. Otherwise record the numbers and close the topic.

- [ ] **Step 4: If adopted, change the justfile**

`just test` becomes `uv run pytest app scripts/tests -v -n "${NARRE_TEST_WORKERS:-2}"`; `test-cov` gets the same workers. CI inherits it through `_test.yml`. Confirm `just test-cov` produces `coverage.xml` under xdist before proposing the change.

- [ ] **Step 5: Stop**

Report: the four wall clocks, the load, the decision and, if adopted, the changed lines. Do not commit.

---

### Follow-up issue (no PR)

File one `bug` + `severity: minor` + `area: kernel` issue after the program lands, with an English title and body (`AGENTS.md:55-61`):

> **The nine unit conftests repeat the same TRUNCATE list.**
> `app/kernel/testing/db_rows.py:49` already has a generic `reset()` reading `pg_tables`. The nine capability conftests and `app/kernel/tests/conftest.py` each carry a hand-written table list. Additionally decide whether `app/api/conftest.py` needs a per-test reset (it has none) and whether `app/kernel/tests`' `schema`/`empty_tables` fixtures should be autouse. No table can retain rows today: every table but `users` cascades from `users.id`, and `users` is in every list.

The body names the trigger: the first time a table without a `user_id` cascade is added.

## Closing steps (build session, after the last PR)

- The design and this plan are in the repository since PR 1 (`chore(docs)`); the
  copies outside it were deleted.
- Add one sentence to the design record that owns the daily goal's day: the day
  is the UTC day and the switch at 01:00 MEZ is intended (owner decision
  2026-12-01). Today it is only visible in
  `app/capabilities/writing/service.py:427`.
- File the conftest follow-up issue.

## Self-review notes

- Spec coverage: G1 → Task 1; G2 → Task 2; G3 → Task 3; G4 → Task 2; G5 → Tasks 4, 5, 6; G6 → Task 7; G7 → Tasks 8, 9.
- Tasks 1 and 2 share PR 1; each is its own seam and its own gate, but the review reads one diff.
- The fake names collapse inside Task 3 because they need the key from the same commit.
- The prompts leg's restart-before-ask needs no new stack primitive: `Stack.start_api()` already spawns from `stack.environment`.
- Task 6 stops after the pilot by decision of the owner: the wave's size is decided on the pilot's numbers.
- The text wave (Task 9) runs after PR 4 (Task 5): both edit the same E2E files, and the wave should find them in their moved shape. Its count covers `conftest.py` and `helpers.py`, because a few catalog-valued constants live there.
- Task 8's pilot and Task 3 both edit `test_prompts_e2e.py`; PR 2 lands first.

