# Python test suite in two measured shards with merged coverage — implementation plan

Date: 2026-12-29
Status: approved in chat (two shards + coverage merge; English naming)
Lane: A (re-routed with the design; tooling/CI, changes .github/workflows so the settings E2E smoke is owed by rule 2)
Design: docs/superpowers/specs/2026-12-29-measured-test-durations-design.md

## Goal
Split the single CI Python test job into two file-level shards balanced by measured per-file durations, keep coverage whole via a merge job that produces the same backend-coverage artifact and enforces the 90% ratchet.

## Decisions
- Shared measurement: scripts/pytest_durations.py from PR 1 (parse_durations, summarize). PR 2 branches from main after PR 1 merges, or from PR 1's branch and is retargeted; coordinate at dispatch.
- scripts/suite_durations.py "[run-id ...]": default last 3 successful ci.yml push runs on main; jobs whose name starts with "tests / tests" and conclusion success; parse job logs; max per file; round int >=1; write scripts/test_durations.json {"source","files"} sorted.
- scripts/suite_shards.py:
  - discover_test_files(root=ROOT): read pyproject [tool.pytest.ini_options] testpaths, norecursedirs, python_files; walk roots, prune dirs whose basename fnmatch-es any norecursedirs pattern, include files matching python_files patterns; sorted relative posix paths.
  - load_durations(path) validation; weights(files, durations): measured seconds when present, else count_test_functions * factor; factor = sum(measured seconds for discovered measured files) / sum(count_test_functions of those files), fallback 1; reuse count_test_functions and partition_spec_files (and parse_shard_spec) from scripts.e2e_matrix.
  - select_files(shard_spec, files=None, durations=None) -> list[str] (greedy-LPT via partition_spec_files; ValueError if total > files).
  - CLI: python -m scripts.suite_shards K/N prints selected repo-relative file paths one per line.
- scripts/suite_run.py: CLI --shard K/N [--coverage] [--workers N]; builds pytest argv: sys.executable -m pytest <selected files> -v -n <workers>; coverage adds --cov --cov-branch (no xml, no fail-under; COVERAGE_FILE inherited from env); workers resolve via scripts.worker_count.resolve_workers("test", workers) and echo like recipes; returns subprocess exit code. Unit tests pin build_command pure function.
- justfile: add test-shard shard: uv run python -m scripts.suite_run --shard "{{shard}}"; test-cov-shard shard: uv run python -m scripts.suite_run --shard "{{shard}}" --coverage. Existing test/test-cov/test-file unchanged. Seed scripts/test_durations.json with empty files {} and source "estimated by test-function count; refresh with uv run python -m scripts.suite_durations"; after the PR's first green CI run, refresh from that run id before merge.
- .github/workflows/_test.yml:
  - jobs.tests gets strategy matrix shard [1, 2], fail-fast false.
  - test steps get env SHARD/SHARD_TOTAL via matrix, PYTEST_ADDOPTS "--durations=0 --durations-min=0", COVERAGE_FILE coverage.shard-${{ matrix.shard }}; commands: just test-shard "$SHARD/$SHARD_TOTAL" (no coverage), just test-cov-shard "$SHARD/$SHARD_TOTAL" (coverage). No expressions pasted into run text (zizmor).
  - each shard uploads artifact backend-coverage-${{ matrix.shard }} from coverage.shard-${{ matrix.shard }} (retention 1 day, if !cancelled() && inputs.coverage).
  - new job merge-coverage needs tests, if inputs.coverage: checkout, ./.github/actions/setup with node "false", actions/download-artifact with pattern backend-coverage-* and merge-multiple true, then uv run coverage combine coverage.shard-*, uv run coverage report --fail-under=90, uv run coverage xml -o coverage.xml, upload-artifact name backend-coverage path coverage.xml retention 1 day. Reuses zizmor ignore comment like other ./-actions.
  - ci.yml: update comment above tests job (now two shards + merge inside _test.yml; caller job tests result is what ci-required waits on; sonar still gets backend-coverage). No logic change to ci-required.
- Contract/unit tests:
  - scripts/tests/test_suite_durations.py: parse output fixtures, max across jobs/runs, JSON validity/sorting.
  - scripts/tests/test_suite_shards.py: discovery respects testpaths/norecursedirs; measured durations used; unmeasured file estimated by ratio; empty durations falls back to counts; partition complete/disjoint/balanced; invalid shard raises.
  - scripts/tests/test_suite_run.py: build_command includes selected files, -n workers, coverage flags only when asked.
  - app/kernel/tests/test_ci_contracts.py: _test.yml matrix [1,2], env indirection for SHARD/SHARD_TOTAL, PYTEST_ADDOPTS durations, merge job needs/if/download pattern/combine/fail-under 90/artifact backend-coverage upload, ci.yml tests caller; scripts/tests/test_coverage_scope.py still passes.
- TESTING.md: Tests section — CI runs two measured shards; durations file and refresh command; new files estimated; local shard reproduction just test-cov-shard 1/2; merge job combines coverage and applies 90% ratchet to the whole.
- Proof: run PR CI on the branch; confirm both tests / tests (...) shards and tests / merge-coverage green, sonar receives backend-coverage; run scripts/suite_durations.py with that run id and commit refreshed JSON; workflow change owes settings E2E smoke (affected settings runs in ci e2e-suites).

## Files
- Create scripts/suite_durations.py, scripts/suite_shards.py, scripts/suite_run.py, scripts/test_durations.json
- Create scripts/tests/test_suite_durations.py, scripts/tests/test_suite_shards.py, scripts/tests/test_suite_run.py
- Modify .github/workflows/_test.yml, .github/workflows/ci.yml (comment), justfile, TESTING.md, app/kernel/tests/test_ci_contracts.py

## Verification
- just test-file scripts/tests/test_suite_durations.py; test_suite_shards.py; test_suite_run.py; app/kernel/tests/test_ci_contracts.py; scripts/tests/test_coverage_scope.py
- heavy-slot run "just check" -- just check
- CI on branch: tests / tests (1), tests / tests (2), tests / merge-coverage green, sonar green; e2e settings green
- Refresh scripts/test_durations.json from the branch CI run id and confirm the two shard loads are close
- Commit: chore(ci): split Python tests into two measured shards and merge coverage
