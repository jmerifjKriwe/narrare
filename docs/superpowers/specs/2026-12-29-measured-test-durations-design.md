# Measured test sharding for E2E and Python suites — design

Date: 2026-12-29
Status: approved in chat (2026-12-29)

## Intent

CI wall clock is dominated by the slowest job. Two jobs carry fixed hand policy or
no split at all:

- **E2E** splits `writing` (4 shards) and `knowledge` (2 shards) by measured
  per-spec seconds stored as `SPEC_WEIGHTS` in `scripts/e2e_matrix.py`. The
  values are hand-summed from one Nightly, a new spec in a sharded capability
  fails closed with a `ValueError`, and drift is noticed only later by the
  every-other-Monday audit.
- **Python** runs as one `tests` job (4 xdist workers, 337 s of pytest time in
  run 52595991878, 384 s total). `ci-required` waits on it; every other job is
  faster (`frontend` 173–192 s).

The reference implementation is Speicherstadt/haben#3471: measured per-file
durations stored in a committed JSON, refreshed by a script that reads the job
logs of the last three green runs (`gh`), and a partition by greedy LPT. A file
without a measurement gets the existing estimate scaled by the measured
seconds-per-estimate ratio instead of failing.

## Goals

- E2E shard weights come from a committed JSON refreshed from Nightly logs, and
  a new spec is estimated instead of failing the matrix.
- Python tests split into two file-level shards balanced by measured seconds;
  coverage stays whole through a merge job that enforces the 90 % ratchet and
  produces the unchanged `backend-coverage` artifact for Sonar.
- The `ci-required` contract stays: the caller job `tests` aggregates the
  shards and the merge, and no new required check is introduced.

## Non-goals

- No splitting of the Vitest suite: it is 168 files in one 173–192 s job, off
  the critical path; four runners would cost more than they save.
- No node-level sharding, no `pytest-split`, no change to xdist worker count or
  distribution mode.
- No automatic per-PR re-partitioning: the JSON is refreshed deliberately from
  CI logs and reviewed as a diff.
- No coverage-policy change: the ratchet stays 90 % on the combined report, and
  Sonar keeps reading `backend-coverage`.

## Constraints

- `docs/_shared/CONSTRAINTS.md` rule 5: code, tests, comments and developer
  docs are English. Rule 2: CI tooling has no user-reachable E2E; a change to
  `.github/workflows/` owes the `settings` smoke suite.
- Workflows keep expressions out of shell text (zizmor): shard values reach
  commands through `env:`.
- `scripts/e2e_matrix.py` runs by path under the runner's `python3` before
  `uv sync`; it stays stdlib-only.
- pytest 9 hides durations under 5 ms unless `--durations-min=0` is passed with
  `--durations=0` (verified locally).
- upload-artifact treats dotfiles specially; shard coverage data uses a
  non-hidden `COVERAGE_FILE` (`coverage.shard-<n>`).

## Approaches considered

1. **Vitest sharding after haben's pattern.** Rejected: Vitest is not on the
   critical path (173–192 s versus 384 s for Python), four jobs add runner setup
   and coverage merge cost, and `frontend` would need to shrink too.
2. **Measured JSON + refresh script + estimate fallback (chosen).** Reuse one
   pytest duration parser and one deterministic JSON shape for both suites; E2E
   swaps `SPEC_WEIGHTS` for the JSON, Python gains a two-shard matrix and a
   coverage merge. Values are visible in review; refresh reads CI logs via
   `gh`.
3. **Pytest `--dist worksteal` / more xdist workers only.** Cheap, but no
   evidence it moves 337 s materially; the split removes ~150 s of wall clock.
4. **Drop coverage from PR runs.** Largest single lever (coverage roughly
   doubles suite time per the justfile measurements) but loses the 90 % ratchet
   and Sonar PR coverage on every PR. Rejected.
5. **Keep fail-closed for unknown E2E specs.** Rejected: measuring a new spec
   first requires a Nightly run, so the fallback estimate keeps the matrix
   green and is replaced by the next refresh.

## Design

### Shared duration format and parser

- `scripts/pytest_durations.py`: `parse_durations(log)` strips ANSI, matches
  pytest's `<seconds>s <setup|call|teardown> <nodeid>` lines, sums seconds per
  file; `summarize(source, files)` renders deterministic JSON
  (`source` first, sorted `files`, `indent=2`).
- JSON shape: `{"source": "...", "files": {"<repo-relative path>": <int seconds>}}`.

### E2E durations

- `scripts/e2e_durations.json` holds the measured seconds; it is seeded from
  the current 30 hand-measured `SPEC_WEIGHTS` values with a source note and is
  refreshed from Nightly logs once the duration flags have run there.
- `scripts/e2e_durations.py [run-id ...]` reads the last three successful
  scheduled Nightly runs on main (or the given run ids), selects successful
  `e2e-suites (...) / e2e` jobs, parses their logs, keeps the maximum per file,
  rounds to integer seconds and writes the JSON. Errors exit 2.
- `scripts/e2e_run.py`'s full command adds `--durations=0 --durations-min=0`
  so every full E2E run logs per-test durations.
- `scripts/e2e_matrix.py` loads `SPEC_WEIGHTS` from the JSON. A spec in a
  sharded capability without a measurement gets
  `count_test_functions(path) * factor`, where `factor` is total measured
  seconds divided by total test functions over the measured files that exist
  (1 when none). Unsharded capabilities keep the test-count fallback.

### Python shards and coverage merge

The production modules use the `suite_*` prefix rather than `test_*`, keeping
them clear of the `**/test_*.py` coverage exclusion in `pyproject.toml` and
the matching Sonar test-file exclusion pattern; their unit tests live in
`scripts/tests/test_suite_durations.py`, `scripts/tests/test_suite_shards.py`
and `scripts/tests/test_suite_run.py`.

- `scripts/test_durations.json` holds measured seconds per test file; it starts
  empty so the first partition estimates by test-function count and is refreshed
  from the PR's own green CI run before merge.
- `scripts/suite_durations.py [run-id ...]` reads the last three successful
  `ci.yml` push runs on main (or given ids), selects successful jobs whose
  name starts with `tests / tests`, parses logs and keeps the maximum per file.
- `scripts/suite_shards.py` discovers test files from `pyproject.toml`
  (`testpaths`, `norecursedirs`, `python_files`), applies the same measured /
  estimated weights and greedy LPT partition as E2E, and prints the files of a
  shard (`python -m scripts.suite_shards K/N`).
- `scripts/suite_run.py` runs pytest on the selected files with the usual
  xdist worker count (`scripts.worker_count`, mode `test`); `--coverage` adds
  `--cov --cov-branch` without XML and without the ratchet. Recipes
  `just test-shard K/N` and `just test-cov-shard K/N` wrap it.
- `.github/workflows/_test.yml`: the `tests` job gets matrix `shard: [1, 2]`;
  each shard runs `just test-shard` (no coverage) or `just test-cov-shard`
  with `COVERAGE_FILE=coverage.shard-<n>`, `PYTEST_ADDOPTS` carrying the
  duration flags, and uploads `backend-coverage-<n>`. A `merge-coverage` job
  (only when `inputs.coverage`) downloads both via pattern, runs
  `coverage combine coverage.shard-*`, `coverage report --fail-under=90`,
  `coverage xml -o coverage.xml` and uploads `backend-coverage`.
- `ci.yml` changes only its comment above `tests`; `sonar` and
  `ci-required` keep their dependencies and artifact names. Nightly calls
  `_test.yml` with `coverage: false` and gets the two shards without a merge.
- `TESTING.md` documents the JSONs, the refresh commands, the estimate fallback,
  the shard recipes and the merge.

## Consequences

- E2E weights are reviewable and refreshable; adding a spec no longer reddens
  `e2e-suites` before a Nightly has measured it.
- Python test feedback is expected to drop from ~384 s to ~210 s per run; the
  merge job adds one short runner, and Nightly gains one extra test runner.
- Two JSON files become part of the diff whenever they are refreshed; stale
  entries for deleted files are ignored by the partition.
