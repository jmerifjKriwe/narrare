# Generic E2E CI sharding — design

Date: 2026-12-19
Status: approved (2026-12-19)

## Intent

The CI E2E gate is dominated by the writing suite. In recent completed `ci.yml` runs (e.g. run 50501115965, 50495826403), the writing job took 662–893 s (11.0–14.9 min), with about 757 s inside the E2E step. The next slowest suite (knowledge) took 208–229 s. The roughly 320 s figure in `docs/superpowers/specs/2026-11-11-e2e-parallel-design.md` is stale.

We want a generic way to shard a capability's E2E suite across parallel CI legs, while keeping the set of executed tests, markers, timeouts, stack isolation and required-check contract unchanged. The first policy entry is `writing`.

## Goals

- Split one capability E2E suite across multiple CI runners at whole-file granularity, deterministically and balanced by test-function count.
- Make the mechanism reusable for any capability through an explicit shard-count policy; unlisted capabilities keep exactly today's single run.
- Apply an initial policy of 4 shards for `writing`, bringing its expected wall clock to roughly 4 minutes (near the next slowest suites) with modest total runner-minute overhead.
- Preserve local behavior: the machine-wide E2E guard still allows one run at a time; `--shard k/n` is available for reproducing a leg locally.
- Keep the required-check handoff and `ci-required` aggregator contract intact.

## Non-goals

- No change to what the E2E suites prove, no skipped/removed tests, no retry/re-roll, no timeout increase.
- No third xdist worker per job, no `--dist loadscope`, no production build for Vite.
- No splitting of individual test nodes within a spec file; no node-level sharding dependency such as `pytest-split`.
- No new gate, required check, registry or required capability-manifest field.
- No automatic runtime-history-based shard sizing; shard counts are an explicit small policy map tuned from measurements.
- No application code changes.

## Constraints

- `docs/_shared/CONSTRAINTS.md` rule 2: this is a CI-harness change. Its E2E proof is the smoke suite `settings`, not every capability suite. Unit and contract tests carry the sharding logic.
- Flake rule: a failing or flaky test is fixed, never hidden by sharding, skipped or given a larger timeout.
- Governance budget: reuse the existing gate; do not add required fields/checks. A small pure policy/helper module is not a new check script.
- E2E spec files are flat `test_*.py` files directly in each capability's `e2e/` directory. Each file already owns a module-scoped API + DB stack; a shard must therefore contain whole files.
- CI uses 2 xdist workers per job. Every shard keeps 2 workers and the same `--timeout=240`, `-m e2e`, config and trace behavior.
- Workflow conventions: job name `e2e` in `_e2e.yml` stays static; expressions from matrix inputs reach shell commands only through `env:` (zizmor template-injection rule); workflow contract tests in `app/kernel/tests/test_ci_contracts.py` pin exact handoff output and guards.
- `scripts/affected.py --json` stays a flat JSON array of suite names. It is the `ci-required` handoff and is pinned by `test_affected.py` and `test_ci_contracts.py`.
- Required ruleset checks are `ci-required` (and `release-gates-required` for the release pipeline), not individual matrix leg names. Only the static reusable job name `e2e` is contract-tested; automatic leg names with shard values are display-only.

## Approaches considered

1. **Hardcode a writing split in the workflows.** Put the 14 writing files into two or more matrix entries just for writing. Cheapest change, but not reusable and duplicates the split across `ci.yml` and `nightly.yml`. Rejected after the owner chose a generic mechanism.
2. **Generic file-level sharding selected in `e2e_run.py` (chosen).** Add `--shard k/n` to the full E2E entry, partition discovered spec files by a deterministic static test-function count, and expand the CI matrix from a small per-capability shard-count policy. Reusable, deterministic, preserves stacks/timeouts, no new dependency.
3. **Generic node-level sharding** (node-id slicing or `pytest-split`). More even on suites with one large file, but splits module-scoped stacks across jobs, adds a dependency or pytest-internal selection, and increases stack startup cost. Rejected.
4. **More xdist workers.** Previously tried with 3 workers: exposed real races (#775) and an unresolved cold-import failure (#776), plus OOM history. Rejected; not sharding.

## Design

### Shard selection in `scripts/e2e_run.py`

- Full mode accepts `--shard K/N` (1-based, default `1/1`). Existing calls without it behave as today. Invalid syntax or `N < 1` / `K` outside `1..N` exits 2 with a clear message. `--shard` is not a new passthrough mechanism; `just test-e2e-file` is unchanged.
- After affected-scope resolution yields the suite director(ies), `e2e_run.py` discovers the flat `test_*.py` files beneath them (the same files pytest would collect). If `N` exceeds the number of discovered files, fail with a clear error instead of producing an empty runner.
- Balancing weight is a deterministic static count of test functions per file, obtained from Python's standard-library `ast` (top-level and class `test_*` functions, sync or async). This avoids a `pytest --collect-only` subprocess, import side effects and any risk of different legs computing different partitions from the same commit. Parametrization affects balance only approximately; it can never change completeness because whole files are assigned and all tests in them run.
- Partition whole files deterministically:
  1. order files by test-function count descending, then by path ascending;
  2. assign each file to the shard with the smallest running total; ties to the bin with fewer assigned files, then the lower shard index.
  This gives a stable, disjoint, complete partition (e.g. writing's 14 files across 4 shards balance at 33–36 test functions per shard with 3–4 files each). Log the shard spec and selected files/counts.
- The full pytest command receives only the selected file paths and keeps the existing flags: `-v -m e2e --timeout=240`, trace flags, `-n <workers>`. Each shard still starts its own stacks for its files and uses the existing worker port ladder/guard. Local guard behavior is unchanged.
- `just test-e2e` gains an optional third named parameter `shard=""`, forwarded as `--shard`; existing two-argument calls remain valid. The CI workflow can call e.g. `just test-e2e "$CAPABILITY" "$WORKERS" "$SHARD/$SHARD_TOTAL"`.

### CI matrix policy and expansion

- Add a small pure module, `scripts/e2e_matrix.py`, holding the explicit policy `SHARD_COUNTS = {"writing": 4}` (default 1). It takes the affected suite names as JSON input and emits the matrix include entries: objects with integer `capability`, `shard` and `shard_total`. It validates that a configured shard count is at least 1 and does not exceed the suite's spec-file count.
- `affected.py --json` and its `capabilities` handoff stay byte-identical. In both `ci.yml` (changes job) and `nightly.yml` (gate job), the resolve step additionally computes and outputs `e2e_matrix` from the resolved capabilities, using the same failure-capture/re-raise pattern as `affected.py` (a planning failure must fail the step, not hand an empty matrix forward).
- `e2e-suites` uses `matrix.include: ${{ fromJSON(needs.changes.outputs.e2e_matrix) }}` (nightly uses the gate output) and keeps its `fail-fast: false`. The `if:` conditions keep the existing `capabilities` checks and add a non-empty `e2e_matrix` guard so `fromJSON` cannot fail on an empty string.
- `_e2e.yml` gains `shard` and `shard_total` workflow-call inputs (integers/strings, required with defaults safe for callers), passed from `matrix.*` by both callers. Inside the E2E step they reach the shell through `env:` (`SHARD`, `SHARD_TOTAL`) like `CAPABILITY`.
- Artifact names get a per-leg suffix: `e2e-artifacts-${{ inputs.capability }}-shard-${{ inputs.shard }}-of-${{ inputs.shard_total }}`. Unsharded suites still produce exactly one artifact and one leg.
- The check-name composition stays automatic (`e2e-suites (...)` from the matrix plus the static `e2e` job name). `ci-required` needs no logic change: it still compares the flat `capabilities` array with the aggregate `needs.e2e-suites.result`, and any failed shard makes that result non-success. Nightly's `nightly-result` likewise already treats any non-success e2e job result as red.

### Initial policy and tuning

- Initial `SHARD_COUNTS = {"writing": 4}`. Current writing job 662–893 s with about 50 s fixed leg setup: 4 shards project to roughly 215–275 s per leg (about 4 min wall clock), close to the next slowest suites (~208–229 s). Three shards would still leave roughly 5–6 min and remain the pacemaker.
- The map is the tuning knob. After the first measured CI runs, adjust the number if leg balance differs due to file startup cost; the partition algorithm and workflow stay untouched. No time-based auto-tuning is introduced.
- Local developer use stays optional: one shard can be reproduced through `just test-e2e <scope> <workers> <k>/<n>`; parallel local shards are not added because the E2E guard remains machine-wide serial.

### Proof and test plan

- `scripts/tests/test_e2e_run.py`: `--shard` parsing/validation; deterministic partition with synthetic weights (complete, disjoint, balanced, stable tie-break); too many shards rejected; selected paths feed `build_full_command` with existing flags/workers; existing full/passthrough/guard tests stay green.
- New unit tests for `scripts/e2e_matrix.py`: policy expansion default 1 and writing 4, shape of matrix entries, validation against file counts.
- `app/kernel/tests/test_ci_contracts.py`: update exact changes-output expectations for the added `e2e_matrix` line; assert matrix guard, static `e2e` job name, no template injection, artifact suffix, and preservation of `capabilities` handoff/ci-required behavior. Any affected/nightly contract tests follow.
- CI-harness proof owed by rule 2: the `settings` smoke suite. Unit/contract tests cover selection and handoff logic; no new E2E leg or gate is added.
- Real sharded execution proof before completion: because this PR's CI resolves through the harness rule to unsharded `settings` only, run `settings` locally as two serial shards (`just test-e2e settings 2 1/2` and `just test-e2e settings 2 2/2`). Together they are the smoke suite and exercise real file selection, stacks and per-worker ports; the PR's normal `settings` CI leg still exercises the unsharded path. In addition, inspect one real CI run of the sharded writing matrix (a `workflow_dispatch` on the PR branch, or the first nightly after merge) to confirm workflow wiring, artifact names and leg balance before considering the shard count tuned.

## Decisions and open items left to the builder

- Which concrete helper functions own discovery/counting/partition and how `e2e_matrix.py` exposes them is an implementation detail; keep the logic stdlib-only, pure and free of import side effects.
- Whether matrix values are declared as number or string workflow-call inputs follows existing YAML/zizmor conventions; shell interpolation must go through `env:`.
- Whether artifact naming always includes the shard suffix (proposed) or keeps the old name for `shard_total == 1` is minor; prefer unambiguous per-leg names.
- Exact workflow expression layout for `matrix.include` is validated by the workflow contract tests and actionlint/zizmor; do not add matrix expressions to job names.
