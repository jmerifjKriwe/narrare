# Generic E2E CI Sharding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split slow capability E2E suites across parallel CI legs with a generic, deterministic file-level shard mechanism, starting with four shards for `writing`, preserving the executed test set, timeouts, isolation and required-check contract.

**Architecture:** A new stdlib-only helper module `scripts/e2e_matrix.py` owns shard policy, flat spec-file discovery, AST test-function counting, deterministic greedy partitioning and matrix expansion. `scripts/e2e_run.py --shard K/N` applies the same partition when building the full pytest command. CI workflows retain the flat `capabilities` handoff and add a separate `e2e_matrix` output consumed as `matrix.include`, passing shard numbers into the reusable `_e2e.yml` through `env:`.

**Tech Stack:** Python 3.14 stdlib (ast/pathlib/json/argparse), pytest, pytest-xdist, GitHub Actions YAML, just, bash. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-19-e2e-ci-sharding-design.md`

## Global Constraints

- Shard spec is 1-based `K/N`; default `1/1`; invalid specs exit 2.
- Partition whole `test_*.py` files only (flat, directly under each suite's `e2e/` directory); never split test nodes inside a file.
- Weight = deterministic AST count of `test_*` functions (sync/async, top-level/class); order descending weight then ascending path; greedy assignment to lowest load, ties to the bin with fewer assigned files, then the lower shard index.
- Each shard keeps existing flags: `-v -m e2e --timeout=240`, trace flags, `-n <workers>`; CI keeps 2 workers, 30-minute job timeout, `fail-fast: false`.
- Initial policy: `SHARD_COUNTS = {"writing": 4}`; every other capability defaults to 1.
- `scripts/affected.py --json` stays a flat JSON array of suite names; `ci-required` logic does not change.
- Required ruleset checks are `ci-required` / `release-gates-required`; matrix leg display names must not be relied on. `_e2e.yml` job `name: e2e` stays static.
- Workflow job names must not contain `${{ matrix.* }}`; matrix values reach shell commands only through `env:` (zizmor).
- Do not loosen or skip tests, add retries, or raise timeouts. A flake in scope blocks completion.
- Repo rules: no `--no-verify` / force push; conventional hidden-type commits for CI/tooling (e.g. `chore(ci): ...`); commit only after the task's review is green; add the agent trailer via `git commit --trailer`. Heavy local gates run only via `heavy-slot run "<label>" -- <command>`; targeted `just test-file` runs are not slot-gated.
- CI-harness proof owed: `settings` smoke suite (CONSTRAINTS rule 2); no new E2E leg/gate.

## Review Focus

1. **Empty / skipped handoff:** docs-only, release-PR and empty-capability runs must emit `e2e_matrix=[]`, skip the matrix safely, and never call `fromJSON` with empty or missing output; `ci-required` verdicts stay green/red as today.
2. **Invalid or oversized shards:** malformed specs, `N < 1`, `K > N` and `N > discovered files` fail exit 2 before touching the local E2E guard or starting a stack; existing 1/1 behavior is byte-identical.
3. **Partition completeness and determinism:** every discovered flat `test_*.py` file is in exactly one shard, independent of input order; helper files and nested dirs are excluded; files with zero test functions still land somewhere; repeated runs on different legs agree.
4. **Workflow wiring / artifact collisions:** `changes`/`gate` re-raise `e2e_matrix.py` failures, workflow callers pass shard numbers, `_e2e.yml` uses env indirection and unique artifact names, and static job names still satisfy contract tests.
5. **Real sharded execution:** both local `settings` shards together run the full smoke suite through real stacks/ports, and a dispatched CI run produces four writing legs with distinct artifacts and balanced wall times.

---

### Task 1: Pure shard policy and selection module

**Files:**
- Create: `scripts/e2e_matrix.py`
- Create: `scripts/tests/test_e2e_matrix.py`

**Interfaces:**
- Consumes: `scripts.affected.suite_dir(name: str) -> str` (stdlib-only, import-inert; public since the Task 1 rename), repo root `Path(__file__).resolve().parents[1]`.
- Produces:
  - `SHARD_COUNTS: dict[str, int] = {"writing": 4}`
  - `parse_shard_spec(value: str) -> tuple[int, int]`
  - `discover_spec_files(roots: Sequence[Path]) -> list[Path]`
  - `count_test_functions(path: Path) -> int`
  - `partition_spec_files(files: Sequence[Path], weights: Mapping[Path, int], shard: int, total: int) -> list[Path]`
  - `shard_paths(paths: Sequence[str], shard_spec: str) -> list[str]`
  - `matrix_entries(capabilities: Sequence[str]) -> list[dict[str, int | str]]`
  - `main(argv: Sequence[str] | None = None) -> int` (one positional arg: JSON array of capability names; stdout compact JSON array of entries with key order `capability`, `shard`, `shard_total`; plan/input errors print to stderr and return 2).

**Implementation notes:**
- `discover_spec_files` uses top-level `root.glob("test_*.py")` only, filters files, deduplicates, sorts by `as_posix()`. No `rglob`.
- `count_test_functions` parses with `ast.parse(path.read_text(encoding="utf-8"))` and counts every `ast.FunctionDef` / `ast.AsyncFunctionDef` whose name starts with `test_`.
- `partition_spec_files` validates `1 <= shard <= total`, sorts by `(-weights.get(f, 0), f.as_posix())`, assigns to lowest running-load bin (ties: fewest assigned files, then lower index), returns the chosen shard's files sorted by `as_posix()`.
- `shard_paths` parses the spec; when `total == 1` returns `list(paths)` unchanged without discovery/AST (preserves current command lines). For `total > 1`, discovers files under `[Path(p) for p in paths]`, raises `ValueError` if none or if `total > len(files)`, counts weights, returns selected paths as posix strings.
- `matrix_entries`: for each capability, `total = SHARD_COUNTS.get(capability, 1)`; validate `total >= 1`; when `total > 1`, discover files under `ROOT / suite_dir(capability)` and require `total <= len(files)`; emit entries for shards `1..total` in order.
- CLI accepts exactly one argument, validates it is a JSON list of strings; prints `json.dumps(entries, separators=(",", ":"))`.

- [x] **Step 1: Write failing tests in `scripts/tests/test_e2e_matrix.py`**

Cover:
- `test_parse_shard_spec_accepts_and_rejects`: accepts `"1/1"`, `"2/4"`; rejects `""`, `"0/2"`, `"3/2"`, `"1/0"`, `"x/2"` with `pytest.raises(ValueError)`.
- `test_discover_spec_files_is_flat_sorted_and_excludes_helpers(tmp_path)`: create `test_b_e2e.py`, `test_a_e2e.py`, `conftest.py`, `helpers.py`, `nested/test_nested_e2e.py`; assert exactly `[test_a_e2e.py, test_b_e2e.py]` and empty roots give `[]`.
- `test_count_test_functions_counts_sync_async_and_class_methods(tmp_path)`: source with `def test_one`, `async def test_two`, `class TestX: def test_three`, `def helper`; assert 3.
- `test_partition_spec_files_is_complete_disjoint_deterministic_and_balanced()`: use 14 synthetic files with weights `[22,20,18,16,14,11,9,8,7,4,3,2,1,1]` and `total=4`; for each shard assert union equals all files, pairwise disjoint, same result when input order reversed, and each shard total weight is 33..36.
- `test_partition_ties_prefer_lower_shard_and_keep_zero_weight_files()`: equal weights assign deterministically by ascending path; weight-0 file still appears in exactly one shard.
- `test_shard_paths_single_shard_returns_original_paths_without_discovery(tmp_path)`: non-existent paths with `"1/1"` return unchanged list.
- `test_shard_paths_rejects_more_shards_than_files(tmp_path)`: suite dir with one spec file, `"1/2"` raises `ValueError`.
- `test_matrix_entries_expands_policy_and_defaults(monkeypatch)`: `matrix_entries(["writing", "chat"])` yields four writing entries `shard=1..4`, `shard_total=4` plus one chat entry `1/1`; monkeypatched `SHARD_COUNTS={"writing": 99}` raises `ValueError`.
- `test_main_cli_contract(capsys)`: `main(['["chat"]'])` returns 0 and stdout is exactly `'[{"capability":"chat","shard":1,"shard_total":1}]\n'`; missing/malformed/non-list input returns 2.

- [x] **Step 2: Run tests to verify they fail**

Run: `just test-file scripts/tests/test_e2e_matrix.py`
Expected: import failure because `scripts.e2e_matrix` does not exist.

- [x] **Step 3: Implement `scripts/e2e_matrix.py`** using the Interfaces and implementation notes above; keep it stdlib-only and importable before `uv sync` (no third-party or app runtime imports).

- [x] **Step 4: Run tests to verify they pass**

Run: `just test-file scripts/tests/test_e2e_matrix.py`
Expected: all pass.

- [x] **Step 5: Commit after review is green**

```bash
git add scripts/e2e_matrix.py scripts/tests/test_e2e_matrix.py
git commit -m "chore(ci): add generic E2E shard selection helpers"
```

---

### Task 2: Wire `--shard` into `e2e_run.py`, local recipe and docs

**Files:**
- Modify: `scripts/e2e_run.py` (imports; `run_full`; `main`)
- Modify: `justfile` (`test-e2e` recipe near line 167)
- Modify: `scripts/tests/test_e2e_run.py`
- Modify: `TESTING.md` (local feedback/recipe notes near line 133-141)

**Interfaces:**
- Consumes: Task 1 `shard_paths(paths: Sequence[str], shard_spec: str) -> list[str]`.
- Produces: `run_full(scope: str, workers: str = "", shard: str = "1/1", *, ...) -> int`; CLI flag `--shard SHARD` default `"1/1"`; just recipe `test-e2e scope="affected" workers="" shard="1/1"` forwarding `--shard`.

**Implementation notes:**
- In `run_full`, after empty-affected early return and before resolving workers/entering `_run_guard`, replace paths with `shard_paths(paths, shard)`; `ValueError` propagates to `main`'s existing `try/except ValueError` (exit 2, prints `e2e_run: ...`). `build_full_command` keeps its exact shape and flags.
- In `main`, add `--shard` with default `"1/1"` and pass it to `run_full`; keep local/passthrough dispatch untouched.
- In `justfile`, add the third defaulted param and forward `--shard "{{shard}}"`.
- Update `TESTING.md` to document reproducing one shard with `just test-e2e <scope> <workers> <k>/<n>`, noting local guard remains serial and shards are not a reduced proof.

- [x] **Step 1: Write failing tests in `scripts/tests/test_e2e_run.py`**

Add/adjust:
- `test_main_full_form`: update fake `run_full` signature to `(scope: str, workers: str = "", shard: str = "1/1") -> int` and assert default shard `"1/1"`.
- `test_main_forwards_shard_to_run_full`: `main(["--scope","settings","--workers","2","--shard","1/2"])` records `("settings","2","1/2")`.
- `test_run_full_shard_selects_spec_files_with_same_pytest_flags(tmp_path, monkeypatch, capsys)`: create a suite dir with two `test_*_e2e.py` files (equal test-function counts), call `run_full("settings","2","1/2", results_dir=tmp_path/"results", runner=FakeRunner(), path_resolver=lambda scope: [str(suite)], worker_resolver=_explicit(2), now=FIXED_NOW)`; assert exit 0, exactly one selected file path (not the directory) appears in the recorded `uv run pytest` argv, and `-v -m e2e --timeout=240 ... -n 2` remains; the other shard `"2/2"` selects the other file.
- `test_run_full_single_shard_keeps_resolved_directory_paths`: with `"1/1"` the command receives the resolved suite dir(s) unchanged (no spec-file expansion).
- `test_run_full_invalid_shard_raises_before_guard(tmp_path, monkeypatch)`: monkeypatch `e2e_run._run_guard` to raise `AssertionError`; one-file suite with `"0/1"` or `"1/2"` raises `ValueError`.
- `test_main_invalid_shard_exits_two`: monkeypatch `e2e_run.resolve_affected` to return one path and `e2e_run._run_guard` to fail; `main(["--scope","settings","--shard","0/1"])` returns 2 and stderr contains `e2e_run:`.

- [x] **Step 2: Run tests to verify they fail**

Run: `just test-file scripts/tests/test_e2e_run.py`
Expected: new shard tests fail because `--shard`/`shard_paths` handling is missing.

- [x] **Step 3: Implement the `e2e_run.py`, `justfile` and `TESTING.md` changes** as described.

- [x] **Step 4: Run tests to verify they pass**

Run: `just test-file scripts/tests/test_e2e_run.py`
Expected: all pass.

- [x] **Step 5: Commit after review is green**

```bash
git add scripts/e2e_run.py justfile TESTING.md scripts/tests/test_e2e_run.py
git commit -m "chore(ci): support sharded local E2E runs"
```

---

### Task 3: Expand the CI matrix and update workflow contracts

**Files:**
- Modify: `.github/workflows/ci.yml` (`changes` outputs/step, `e2e-suites` if/matrix/with)
- Modify: `.github/workflows/nightly.yml` (`gate` outputs/step, `e2e-suites` if/matrix/with)
- Modify: `.github/workflows/_e2e.yml` (workflow_call inputs, E2E env/run, artifact name)
- Modify: `app/kernel/tests/test_ci_contracts.py`

**Interfaces:**
- Consumes: Task 1 CLI `python3 scripts/e2e_matrix.py '<capabilities-json>'`; Task 2 recipe `just test-e2e "$CAPABILITY" "$WORKERS" "$SHARD/$SHARD_TOTAL"`.
- Produces: `changes.outputs.e2e_matrix` and `gate.outputs.e2e_matrix` (compact JSON array of `{capability, shard, shard_total}`); `_e2e.yml` inputs `shard` and `shard_total` (number, required).

**Implementation notes:**
- `ci.yml` `changes`: add output mapping `e2e_matrix: ${{ steps.resolve.outputs.e2e_matrix }}`. In the resolve step, after `capabilities` resolves (and `docs_only` is probed so existing stdout order stays `capabilities`, `docs_only`), run `e2e_matrix=$(python3 scripts/e2e_matrix.py "$capabilities")` with stderr captured to a notice; on non-zero echo the failure and exit with that status (same failure semantics as `affected.py`); echo `e2e_matrix=$e2e_matrix` and append to `$GITHUB_OUTPUT`.
- `nightly.yml` `gate`: same output and step logic using the nightly resolver result.
- `e2e-suites` in both workflows: keep existing `if` conditions and add `needs.changes.outputs.e2e_matrix != ''` and `needs.changes.outputs.e2e_matrix != '[]'` (nightly uses `needs.gate`); use `matrix: include: ${{ fromJSON(...e2e_matrix) }}`; pass `capability`, `shard`, `shard_total` via `with:`.
- `_e2e.yml`: declare `shard` and `shard_total` as required `number` workflow_call inputs; in the E2E step add env `SHARD: ${{ inputs.shard }}`, `SHARD_TOTAL: ${{ inputs.shard_total }}` and run `just test-e2e "$CAPABILITY" 2 "$SHARD/$SHARD_TOTAL"`; change artifact name to `e2e-artifacts-${{ inputs.capability }}-shard-${{ inputs.shard }}-of-${{ inputs.shard_total }}`. Keep job `name: e2e` static and no direct expressions in `run`.
- `test_ci_contracts.py`: extend `_run_changes_step` to also write a stand-in `scripts/e2e_matrix.py` (accept optional matrix stub output, default `"[]"`, so existing empty-handoff tests keep working) and update exact `$GITHUB_OUTPUT` assertions to include the new `e2e_matrix=...` line. Update helpers/tests where non-empty capabilities now need matching matrix output. Do not weaken existing assertions on capabilities/docs_only/ci-required.

- [x] **Step 1: Update contract tests first**

In `app/kernel/tests/test_ci_contracts.py`:
- Update `_run_changes_step` helper to stub both `scripts/affected.py` and `scripts/e2e_matrix.py` (new optional arg for stub output).
- Update exact output assertions (all previously `"capabilities=...\ndocs_only=...\n"`) to include the expected `e2e_matrix=...` line.
- Add tests asserting:
  - changes step sends the capabilities JSON to `scripts/e2e_matrix.py` and writes its stdout to `e2e_matrix`;
  - a failing `e2e_matrix.py` fails the step with its status (mirroring the affected resolver failure tests);
  - ci.yml and nightly.yml `e2e-suites` use `fromJSON(...e2e_matrix)` via matrix include, guard non-empty output, and pass `shard`/`shard_total`;
  - `_e2e.yml` declares both inputs, routes `SHARD`/`SHARD_TOTAL` through env, keeps `name: e2e` static, passes `"$SHARD/$SHARD_TOTAL"` to `just test-e2e`, and uses the per-shard artifact suffix.

- [x] **Step 2: Run contract tests to verify they fail**

Run: `just test-file app/kernel/tests/test_ci_contracts.py`
Expected: new/updated assertions fail against the old workflows.

- [x] **Step 3: Implement workflow changes** in `ci.yml`, `nightly.yml`, `_e2e.yml`.

- [x] **Step 4: Run contract tests to verify they pass**

Run: `just test-file app/kernel/tests/test_ci_contracts.py`
Expected: all pass; existing `ci-required` verdict tests stay green.

- [x] **Step 5: Run the other CI-script/affected contract tests**

Run: `just test-file app/kernel/tests/test_affected.py` and `just test-file app/kernel/tests/test_release_pipeline.py`
Expected: all pass unchanged.

- [x] **Step 6: Commit after review is green**

```bash
git add .github/workflows/ci.yml .github/workflows/nightly.yml .github/workflows/_e2e.yml app/kernel/tests/test_ci_contracts.py
git commit -m "chore(ci): shard writing E2E suite across CI runners"
```

---

### Task 4: End-to-end proof and finish

**Files:** no new product files expected; adjust `SHARD_COUNTS`/tests only if measured shard balance requires tuning.

- [x] **Step 1: Run all touched focused suites**

Run:
```bash
just test-file scripts/tests/test_e2e_matrix.py
just test-file scripts/tests/test_e2e_run.py
just test-file app/kernel/tests/test_ci_contracts.py
```
Expected: all green.

- [x] **Step 2: Prove the real sharded path locally with the smoke suite**

Run serially (the local E2E guard allows one run at a time):
```bash
just test-e2e settings 2 1/2
just test-e2e settings 2 2/2
```
Expected: both exit 0; logs show disjoint selected `test_*_e2e.py` files whose union is the settings suite; together they are the required `settings` smoke proof while exercising real stacks/ports/shards.

- [x] **Step 3: Run the fast gate via heavy-slot**

Run: `heavy-slot run "just check" -- just check`
Expected: exit 0. If the slot wait exits 75, report blocked and do not run `just check` directly.

- [x] **Step 4: Whole-branch review, commit and PR**

After review is green, commit any remaining docs/tests, push the branch and open the PR. PR body names the spec/plan and states the `settings` smoke proof + local sharded proof.

- [x] **Step 5: Verify real CI writing shards**

On the pushed branch, trigger a full CI run (e.g. `gh workflow run ci.yml --ref <branch>`) or wait for the branch's run to include writing via dispatch; read the run:
- four writing matrix legs exist with distinct artifact names `e2e-artifacts-writing-shard-<k>-of-4`;
- all writing legs pass, `ci-required` is green;
- recorded leg durations are balanced and near the projected ~3.5–4.5 min; if balance is clearly off, adjust only `SHARD_COUNTS`/weights, rerun focused tests and update the PR.
