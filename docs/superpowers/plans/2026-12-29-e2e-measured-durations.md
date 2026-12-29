# E2E measured durations from CI logs — implementation plan

Date: 2026-12-29
Status: approved in chat (owner picked JSON + script + estimate fallback; English naming)
Lane: A (re-routed from B when the hand-edited diff exceeded the 400-line Lane B ceiling; tooling, no user-visible surface, no workflow file change)
Design: docs/superpowers/specs/2026-12-29-measured-test-durations-design.md

## Goal
Replace the hand-maintained SPEC_WEIGHTS in scripts/e2e_matrix.py with durations measured from Nightly E2E logs, stored in scripts/e2e_durations.json, refreshed by scripts/e2e_durations.py; a spec without a measurement is estimated instead of failing closed.

## Decisions (approved design; all code, tests, docs in English — CONSTRAINTS rule 5)
- JSON: scripts/e2e_durations.json with {"source": "...", "files": {"<repo-relative path>": <int seconds>}}; sorted files, one entry per line (json.dumps(indent=2) keeps that).
- Shared pytest duration parser in scripts/pytest_durations.py, reused by PR 2:
  - parse_durations(log: str) -> dict[str, float]: strip ANSI, match lines like "<number>s <setup|call|teardown> <nodeid>", sum seconds per file (part before "::") across phases and tests.
  - summarize(source: str, files: Mapping[str, int]) -> str: deterministic JSON text with source first, files sorted.
- scripts/e2e_durations.py: CLI "[run-id ...]". Without ids read the last 3 successful scheduled nightly.yml runs on main through gh api (repos/{owner}/{repo}/actions/...); collect every job whose name matches ^e2e-suites \(.+\) / e2e$ and conclusion success; read each job log; parse with parse_durations; merge by max seconds per file across jobs/runs; round to int seconds (>=1); write scripts/e2e_durations.json. Pure helpers (parse, job filter, merge, json) unit-tested; no gh in tests.
- scripts/e2e_run.py build_full_command: add "--durations=0", "--durations-min=0" (pytest 9 needs min=0 to print all; verified locally) so every full E2E run (CI + local) logs per-test durations. Update pinned command test in scripts/tests/test_e2e_run.py.
- scripts/e2e_matrix.py: load SPEC_WEIGHTS from scripts/e2e_durations.json (function load_measured_weights(path=...) validating str -> int; SPEC_WEIGHTS kept module-level so existing monkeypatch tests work). spec_weight: measured when present; for a spec in a sharded capability without measurement return estimated weight count_test_functions(path) * factor, factor = sum(measured seconds of existing measured files) / sum(count_test_functions of those files), fallback factor 1 (returns count). Unsharded capabilities keep count_test_functions. No ValueError for a missing spec.
- Initial JSON seed: existing 30 hand-measured values from SPEC_WEIGHTS (source notes: 2026-12-28 Nightly logs, hand-summed; refresh with the script). The real refresh from durations-enabled Nightly runs follows automatically once the flag has run in Nightly; the parser is tested on synthetic logs shaped like pytest's output.
- TESTING.md: update the E2E shard paragraph (measured seconds live in scripts/e2e_durations.json; refresh: uv run python -m scripts.e2e_durations [run-id ...]; new specs are estimated until measured).

## Files
- Create scripts/pytest_durations.py, scripts/e2e_durations.py, scripts/e2e_durations.json
- Create scripts/tests/test_pytest_durations.py, scripts/tests/test_e2e_durations.py
- Modify scripts/e2e_matrix.py, scripts/e2e_run.py, TESTING.md
- Modify scripts/tests/test_e2e_matrix.py (missing weight now estimated; keep balance/completeness tests), scripts/tests/test_e2e_run.py (pinned full command)

## Verification
- just test-file scripts/tests/test_pytest_durations.py
- just test-file scripts/tests/test_e2e_durations.py
- just test-file scripts/tests/test_e2e_matrix.py
- just test-file scripts/tests/test_e2e_run.py
- heavy-slot run "just check" -- just check
- python3 scripts/e2e_matrix.py '["writing"]' (by path, runner python3) prints 4 entries
- Commit: chore(ci): measure E2E shard durations from CI logs
