# Testing

Narrare's test strategy. The authoritative gate is the end-to-end suite;
unit and integration tests exist to make failures cheap to find and fix.

## Philosophy

- **E2E is the gate for what a user can reach.** A capability is done when a
  green E2E drives the real UI, the real backend and the real database. A
  maintainer- or developer-only tool has no user-reachable path and is tested at
  its own layer instead (Owner:
  [docs/_shared/CONSTRAINTS.md#the-nine-rules](docs/_shared/CONSTRAINTS.md#the-nine-rules),
  rule 2). Nothing else counts as "done" for a capability.
- **Unit and integration tests are leverage, not gates.** They exist to catch
  regressions in logic cheaply and to document intent. They do not replace E2E.
  For a maintainer-only tool they are the proof, because the E2E gate does not
  apply.
- **No coverage percentage target, but a floor.** Coverage is a diagnostic,
  not a goal; the 90 % floor in the `test-cov` recipe is a ratchet against
  regression, not a number to chase. New logic with state or parsing ships with
  a test in the same commit; review checks that critical logic is not left
  untested. Measure coverage one run at a time: two concurrent `pytest-cov`
  processes in the same checkout both write `.coverage` and the totals come out
  arbitrary — re-check a suspicious total with a single scoped run.
- **No mocks of the database.** Backend tests run against a real Postgres.
  In-memory fakes drift from production behavior and are not permitted.
  This forbids standing in for the database, not testing logic without one:
  pure functions and type guards the schema makes unreachable are exercised
  with directly constructed inputs, never through a fake session. It covers
  everything that talks to Postgres, the scripts under `scripts/` included.

## Layers

| Layer | Tool | Scope | Database |
|---|---|---|---|
| Backend unit/integration | pytest (async) | Repositories, services, providers, parsing | Real Postgres (per-run database) |
| Frontend unit | vitest | Logic with state or parsing (stream parser, autosave, i18n pluralization, routing params, pub/sub seams) | None (API client mocked) |
| End-to-end | pytest + Playwright | One spec per capability, real browser + API + DB | Real Postgres (per-suite database) |

## What is tested where

| Concern | Layer | Rationale |
|---|---|---|
| Stream-frame parsing, autosave debounce, i18n pluralization | Frontend unit | Pure logic; E2E covers it only indirectly and slowly |
| Routing params and validation | Frontend unit | Type-level plus runtime checks |
| Pub/sub seams (proposal bus, active chapter) | Frontend unit | Stateful, easy to regress, hard to observe in E2E |
| Repository queries, service logic, provider streaming | Backend integration | Needs real SQL and real HTTP shapes |
| User flows (writing, setup, extraction, review) | E2E | The gate; covers wiring across all layers |
| Built shell, source upload, retrieval and SSE answer (chat) | E2E | Proves the image's shell, API, database and streaming contract; chat has no screen of its own |

## What is not tested

- Render-only components with no logic.
- Layout and visual styling. The UI token gates in `just check-ui-tokens`
  (`web/lib/tokens.test.ts`) do check token values, contrast, cover aliases and
  corpus-wide call-site bans over `web/globals.css` and the web corpus; layout
  and rendering are not covered.
- Code already covered by E2E where a unit test would only duplicate it.

E2E covers these sufficiently; adding unit tests would add maintenance cost
without catching new failures.

Maintainer- and developer-only tools owe no E2E — Owner:
[docs/_shared/CONSTRAINTS.md#the-nine-rules](docs/_shared/CONSTRAINTS.md#the-nine-rules)
(rule 2). Test such a tool at its own layer — `scripts/tests/` for a script; a
`.github/workflows/` or `.github/actions/` change is proved by the smoke suite
`settings` (`scripts/affected.py` encodes the narrowing).

## Mandatory unit tests

Logic with state or parsing **must** ship with a unit test. Concretely:

- A stream reader, parser, or frame decoder.
- An autosave, debounce, or retry mechanism.
- A pluralization, formatting, or locale rule.
- A pub/sub bus, state store, or reducer.
- A routing param parser or validator.

Pure rendering and wiring do not require unit tests.

## Gates and CI

### Local feedback

Before requesting review, run `just check` and the checks that exercise the
change, and record the commands and results in the PR's Verification table
(Lane B: in its evidence folder). Use `just test-file <path>` for a Python
test file or node, `just test-frontend-changed` for affected web tests, and
`just test-docs` for documentation. For shared code, also run one
representative E2E path (`just test-e2e-local <node>`) beside the affected
tests; CI runs every E2E suite the change owes. The evidence names the
explicit tested paths and marks partial or not-run results as such.

On a developer machine that uses it, the heavy gates are additionally
serialized by the machine-local `heavy-slot` wrapper
(`~/.local/bin/heavy-slot`; it lives outside the repository and CI):
`heavy-slot run "<label>" -- <command>` waits for the one machine-wide slot,
`heavy-slot status` shows the holder and queue, and a slot wait timeout exits
75 — that means blocked, never run the gated command directly. Which commands
are gated is local and listed in [AGENTS.md](AGENTS.md#verify).

Capability work still owes the green E2E proof its lane demands: a new E2E leg
for Lane A, and the capability's existing E2E leg for Lane B. PR CI runs every
owed suite; locally, `just test-e2e-local <node>…` is the standard path for
bounded work. It runs exactly named proof nodes under a five-minute wall clock
(selection, setup, run and cleanup included) and reports unfinished proofs as
incomplete; the answer arrives within the
budget plus a supervisor-startup allowance of up to six seconds, so a hung
supervisor is never waited on indefinitely. With `NARRE_E2E_ATTACH` set - the
attached-image workflow - the bounded entry refuses with exit 2, and the
attached workflow keeps using `just test-e2e-file <node>`. Exit codes: 0 every
named proof passed, 1 a named proof or optional candidate failed, 2 invalid
selection or runner error (a failed collection names the child's own error), 3
the machine guard is busy, 4 the budget expired or cleanup could not be verified. On unverified cleanup
the command answers 4 with the evidence collected so far while a
supervisor process keeps the machine guard and finishes the kills, so a
follow-up run exits 3 until the owned groups are gone. Failing or
incomplete runs keep their per-run failure artifacts - the per-node report,
the runner output and, for a failed collection, its stderr - and print the
retained path; a clean success leaves nothing behind. On a failed run,
traces, screenshots and error-context.md are retained as well when
Playwright tracing is armed with `NARRE_E2E_TRACE=1`; the local entry
forwards the flag through `trace_flags` into its runner command. It never
replaces the lane's proof. `just test-e2e-file <path-or-node>` remains the
inner loop while developing; after the bounded command times out, a standalone
targeted green run may resolve an open mandatory path, but it is never
described as a green full suite.
See [AGENTS.md](AGENTS.md#frontend--ui) for the lane rules. Workflow and
composite action changes still owe the `settings` smoke suite.

The measurement pilot behind `test-e2e-local` is strictly opt-in and adds
candidates, never requirements. With `NARRE_E2E_LOCAL_MAP=1` the local entry
reads the previously imported map at `NARRE_E2E_LOCAL_MAP_PATH` (default
`~/.cache/narrare/e2e-map.json`), ranks recorded candidates against the
current change set and appends what fits the budget the named proofs leave
over; candidates run after the proofs, a candidate failure is red, and a
candidate that does not run is not. The map exists only after a manual
`E2E map pilot` workflow run (`workflow_dispatch` on the default branch —
the workflow is manual-only and no required check) was stamped with
`python -m scripts.e2e_map import --run-id <id>`, which pins both `gh`
calls to this repository and validates repository, workflow, event, default
branch, head SHA and conclusion from the forge's run metadata before the
stamped copy is installed. A missing, stale or unusable map — and a resolver
or candidate-collection failure — degrades to the named proofs alone and
says why on stderr. Nothing here changes what CI owes.

`just verify affected` and `just verify all` are available when you need broad
local verification. A full local run is optional before review or PR
submission; the PR checks are required before merge.

### Commands and CI runs

- `just check` — lint, types, the brand invariants, the UI token gates, the
  portable design tokens and the flake baseline (ruff and Biome for lint,
  pyright and tsc for types; the private legs are `check-brand`,
  `check-ui-tokens`, `check-design-tokens` and `check-flake-baseline`).
  `check-ui-tokens` runs `web/lib/tokens.test.ts` over the token definitions,
  contrast, cover aliases and corpus call-site bans; `check-design-tokens`
  compares the portable `docs/design/system/tokens.css` with
  `web/globals.css`; `check-flake-baseline` ratchets test wall-clock
  workarounds against `scripts/flake_baseline.json` and the trusted
  target-branch baseline; see
  [Test hardening and shared helpers](#test-hardening-and-shared-helpers).
- `just check-generated` — guards the generated paths (`app/generated`,
  `web/lib/generated`, `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`,
  `docs/user/INDEX.md`, `docs/user/help-coverage.md`). If any of them is
  already dirty it prints them and fails with
  `generated paths are dirty: commit or stash them first`, without running
  generation, so existing changes are left untouched. On a clean state it runs
  `just generate` and checks again; if generation changed anything it fails
  with `committed generated files are stale: commit the regenerated files, or
  revert the input change` (CI only: the full generation run is not sub-second).
- `just test` — backend integration suite, including the script tests under
  `scripts/tests/`. It runs on xdist workers by default — four at 4 GB or
  more available, two at 2 GB or more, else one, capped at the core count;
  `just test N` overrides (`0` is serial) and an attached run is always serial.
- `just test-shard K/N` and `just test-cov-shard K/N` — one shard of the
  Python suite, run through `scripts/suite_run.py`. CI runs two measured
  shards per suite (`_test.yml`); the partition uses measured per-file
  seconds from `scripts/test_durations.json`, refreshed from successful
  `ci.yml` push runs on main with
  `uv run python -m scripts.suite_durations [run-id ...]` (the latest three
  runs with successful test jobs when no ids are given). A new test file
  without a measurement is estimated from its test-function count scaled by
  the measured seconds per test, so it needs no refresh before landing.
  `test-cov-shard` adds `--cov --cov-branch` without XML or the ratchet.
  CI's `merge-coverage` job combines both shard data files, applies the 90 %
  ratchet (`coverage report --fail-under=90`) to the combined report and
  uploads the unchanged `backend-coverage` artifact for SonarCloud. Locally
  reproduce one shard by giving each run its own data file:
  `COVERAGE_FILE=coverage.shard-1 just test-cov-shard 1/2` and
  `COVERAGE_FILE=coverage.shard-2 just test-cov-shard 2/2`, then
  `uv run coverage combine coverage.shard-1 coverage.shard-2` and
  `uv run coverage report --fail-under=90`; the `coverage.shard-*` data
  files are temporary and any leftovers can be removed afterwards.
- `just test-docs` — the documentation gates over its three files with
  `--noconftest`, so no database is needed. It is not part of `verify`: the
  `test` leg already collects those files under `app/` and `scripts/tests/`
  (also the `testpaths` roots), so a separate leg would only duplicate them;
  the recipe exists for the docs-only CI path and for running just those
  files without the DB-bearing conftest.
- `just test-pure` — fixture-free pure-logic unit tests with `--noconftest`,
  so no database is needed: `uv run pytest --noconftest
  app/capabilities/knowledge/tests/test_chunking_properties.py -q`. List only
  fixture-free modules here; integration tests keep the DB fixtures.
- `just test-frontend` — vitest unit suite. One isolated worker per file, but a
  local run runs at most half the machine's available parallelism at once (CI:
  two), so the runner's main process and foreign work keep the other half;
  `NARRE_WEB_TEST_WORKERS` lowers the cap further. See #1072.
- `just test-e2e` — the E2E suites the change touches (`all`, or a capability name, for more).
  Two workers when the machine has 6 GB available, one below that; the second argument
  overrides. An attached run always uses `-n 0` because one image has one database.
  A CI-harness change owes only the smoke suite `settings` — Owner:
  [docs/_shared/CONSTRAINTS.md#the-nine-rules](docs/_shared/CONSTRAINTS.md#the-nine-rules)
  (rule 2), because it can break the harness, not a capability's code.
  A third argument selects one shard of whole spec files for reproduction,
  e.g. `just test-e2e writing 2 1/4`. The local guard still allows one run at
  a time, and a shard is a reproduction aid, never a reduced proof.
  Shards are partitioned by measured per-file seconds in
  `scripts/e2e_durations.json` (refresh from successful Nightly E2E logs with
  `uv run python -m scripts.e2e_durations [run-id ...]`, which reads the latest
  three scheduled runs when no ids are given); a new spec file in a sharded
  capability is estimated from its capability's measured seconds per test until
  measured. The every-other-Monday `E2E shard audit`
  workflow reports leg drift and unsharded split candidates in its run log,
  step summary and `ci/e2e-shards` issue.
  The writing suite's built-delivery nodes prove `web/dist` and need
  `just build` first; a missing build fails those nodes loudly naming the
  command, never skips them (CI builds the web app before the writing E2E).
- `just test-e2e-file <path|node>` — one E2E file or node, with the suite's marker and
  timeout and no resolver: the inner loop for a browser test (`--lf` passes through;
  `[positional-arguments]` and `"$@"` pass each argument separately to
  `scripts.e2e_run --passthrough`, so a multi-word `-k` expression quoted as one
  shell argument arrives intact).
- `just fuzz [seconds]` — a bounded Atheris run over the interchange parser
  (advisory; weekly in CI via `fuzz.yml`, not part of `verify`).
- `just flake-report` — advisory first-attempt CI job failure report over
  recent `ci.yml` runs (`--json` for machine output); not a gate. See
  [Test hardening and shared helpers](#test-hardening-and-shared-helpers).
- `just verify affected` — full check, Python suite, web suite and production build. Only
  the E2E leg is narrowed by the affected scope. `just verify all` runs every
  E2E suite too. Both omit the CI-only `check-generated`.
- `just test-frontend-changed` — the web tests affected by the change
  (`vitest run --changed HEAD` follows the dependency graph, so unchanged
  importing tests can run too); the inner loop for frontend work. Full suite via
  `test-frontend`.

On a code PR, CI runs one `just check` step in `_lint.yml` (all five legs),
plus `just check-generated` on every lint run; the backend and frontend (web)
suites run in their coverage variants, and the production build runs. Suite
jobs are skipped on docs-only PRs: there the lint job substitutes the
standalone portable-design-token check and `just test-docs` for `just check`,
while `check-generated` still runs. The E2E narrows to the capabilities a
change touches and runs in parallel, one runner per capability. A push to
`main` owes no E2E. Submit product code and test infrastructure changes
through a PR so the E2E checks can run before merge. Documentation-only
changes, as `scripts/affected.py --docs-only` classifies them, may be pushed
directly by a maintainer, and the nightly runs every suite, covering direct
pushes too, when `main` moved.

**Suite discovery.** All eight capability suites are back: `chat`, `knowledge`,
`notes`, `planning`, `prompts`, `settings`, `setup` and `writing`. Chat's suite is not a
chat screen; it proves the built shell, API, database, retrieval and SSE
contract. The writing suite carries the chat dock UI leg
(`app/capabilities/writing/e2e/test_chat_dock_e2e.py`). The shell suite
`shell` joins this set when its `e2e/shell/`
directory exists — `scripts/affected.py` discovers it the same way a
capability's `e2e/` directory is discovered. The zero-suite interim answer
remains only for a checkout that holds no capability E2E suite at all. The
suites choose both fake providers under the
development switch `NARRE_ALLOW_FAKE=1` (`app/conftest.py`); a stack without the
switch is the honest-state leg, where every AI surface reports that no model is
configured.

**Phantom suites after a branch switch.** Suite discovery counts directories:
an empty `app/capabilities/<cap>/e2e/` still counts as a suite. Switching away
from a branch that tracked a suite the target branch lacks deletes the tracked
files, but the ignored `__pycache__` keeps the directory alive, and the
real-checkout discovery test in `app/kernel/tests/test_affected.py` goes red in
`just test` and CI with one suite too many. Remove the leftover with
`rm -rf app/capabilities/<cap>/e2e`.

Local E2E runs are one at a time per machine: a second start exits 3 naming
the holder (wait for it or stop it first), ports are allocated per run, and
orphans from a killed run are reaped by the next run; attach mode is exempt.
The guard lives in the fixed per-account `/tmp/narrare-e2e-<uid>`
(independent of `TMPDIR` and `XDG_RUNTIME_DIR`; every session of the same
account on the machine shares one lock and record set there, different
accounts are separate), or in `$NARRE_E2E_GUARD_DIR` when that is set.

**Attributing a red E2E run.** Attribute before you suspect the branch: rerun
the same suites on a clean baseline worktree with the same `--randomly-seed`
and a fresh database, or run the failed test from `git archive <merge-base>`
unpacked elsewhere with the main checkout's `.venv` Python — if it fails there
too, the branch is not the cause. The a11y finding `label-content-name-mismatch`
on settings pages does not reproduce deterministically across seeds; attribute
it before treating it as the branch's fault. The stack serves the app from the
dev server with `NARRE_E2E_NO_HTTP_CACHE=1` (`Cache-Control: no-store`,
`web/vite.config.ts`) rather than a production build with `vite preview`; the
reasoning is recorded in the
[E2E parallel design](docs/superpowers/specs/2026-11-11-e2e-parallel-design.md)
and `app/kernel/testing/stack.py`.

Every gate that is owed must pass: the targeted local checks and the lane's
E2E proof before review, the required PR checks before merge. No new gate or
tool is introduced here: it states expectations, not mechanisms. Adding a gate
is governed by
[docs/_shared/CONSTRAINTS.md#changing-a-rule](docs/_shared/CONSTRAINTS.md#changing-a-rule).

## Test hardening and shared helpers

The code docstrings hold the mechanics; this section states the rules a test
change is reviewed against.

- **Wall-clock workarounds are frozen.** `check-flake-baseline` scans tracked
  test and harness sources for explicit waits and timeouts (`pytest.mark.timeout`,
  `time.sleep`/`asyncio.sleep`, Playwright `wait_for_timeout`, suite-level
  `asyncUtilTimeout`/`testTimeout`) against `scripts/flake_baseline.json` and
  the trusted target-branch baseline. Only existing entries are allowed: new or
  increased waits/timeouts fail, and the worktree baseline may only shrink
  relative to the target branch (no self-raise or pre-seeding an entry for a
  later change). CI fails closed when the base ref cannot be resolved; locally,
  only when no base-ref candidate resolves and no explicit `--base-ref` was
  given does the check warn and still compare against the worktree baseline. An
  explicit `--base-ref` that is invalid or unresolvable, or a resolved ref whose
  baseline is missing or invalid, fails with exit 1 locally too.
  A flake is fixed, never delayed by a blanket timeout increase — see
  [CONSTRAINTS.md#Flakes](docs/_shared/CONSTRAINTS.md#flakes).
- **First-attempt CI failures are measured, not gated.** `just flake-report`
  (advisory) reads recent `ci.yml` runs and classifies each job's attempt 1:
  pass, recovered (attempt 1 failed, latest later result success), fail_final
  (attempt 1 failed and the latest later result is not success, or the job
  never reappeared) or excluded (cancelled/skipped, not in the denominator).
  Aggregate/collection jobs (`ci-required`, `release-gates-required`,
  `nightly-result`) are excluded; real check jobs (`merge-coverage`, `sonar`,
  `lint-types`) stay. Per job, `attempts = pass + recovered + fail_final`;
  `first_attempt_failure_rate = (recovered + fail_final) / attempts` includes
  persistent failures, while `first_attempt_recovered_rate = recovered /
  attempts` isolates rerun-resolved ones. `fail_final` is not a proven flake:
  job-level data cannot distinguish a flake from a real failure.
- **Write-path frontend tests must use `strictReply`.** For a write request
  with domain effect, use `strictReply` from `web/lib/test/api.ts`
  (`mockImplementation(strictReply(answer, …))`) so the call must match the
  reply's path template and every expected `params.path`/`params.query`/`body`
  field (deep subset; extra client fields pass, missing or wrong fields fail).
  Error, refusal and busy tests also assert the mock returned
  (`mock.results[i].type === "return"` and the expected `response.status`): a
  `strictReply` throw can be caught and rendered in the same error UI, hiding
  a broken expectation. Do not add new blind default handlers for writes or
  weaken assertions to make a strict mock pass.
- **Shared E2E helpers live in kernel testing.** `app/kernel/testing/fixtures.py`
  provides `api_client`, the `complete_setup`/`delete_novel` adapters around
  `seed.py`, `install_empty`, `acquire_bare_stack`, `session_model_dir`,
  `staged_catalog_vendor`, `set_theme` and `assign_continuation_to_standin`.
  Capability E2E conftests and helpers use or wrap them while keeping their
  existing fixture/export names; database names, stack fixtures and
  env-specific faces stay capability-local. That deliberately includes
  writing's stream chunk delay, the local `release_vendor` fixture in settings
  and shell (the `ReleaseVendor` class lives in
  `app/kernel/testing/release_vendor.py`), setup's keyring-off connection stack
  and `chat_vendor`/`embed_vendor` stand-ins, and writing's
  `installed_with_atelier`/`uninstalled` faces.
- **`scripts/` is inert for E2E selection.** By owner decision,
  `scripts/affected.py` owes no E2E suite for `scripts/` paths, including no
  `settings` smoke; the smoke is only for `.github/workflows/` and
  `.github/actions/` harness changes. Script tests still run in the backend
  suite under `scripts/tests/`.

## Data and fixtures

- Backend tests get the real test database named per run — worktree token plus
  a per-run token, so two pytest runs never share tables — reset per session. No
  in-memory substitutes.
- The test server defaults to the compose stack (`localhost:5433`); when
  another checkout holds that port, `NARRE_TEST_DATABASE_URL` re-aims every
  suite and every E2E stack at its own Postgres; the per-run names are minted
  on whichever server that door opens.
- Frontend tests mock only the API client; the logic under test runs unmocked.
- **E2E locale is pinned per context.** `app/capabilities/conftest.py` sets
  `locale="de-DE"` in `browser_context_args`, so the Playwright `page`/`context`
  fixtures are stable. A hand-made `browser.new_context(...)` inherits the host
  locale instead (de on this machine, en-US on the CI runner); the app follows
  the browser while the seeded user row has no locale, and German selectors
  (`nav[aria-label="Hauptnavigation"]`) miss only in CI. Reproduce locally with
  `LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8`, and always pass `locale="de-DE"` to
  extra contexts, as `test_setup_e2e.py` and `test_mobile_e2e.py` do.
- **Frontend wait budgets.** A test file that renders a heavy surface (page
  chrome, router, TipTap) must either call `configure({ asyncUtilTimeout: 5000 })`
  with a one-line reason, or contain no timing-sensitive `findBy`/`waitFor` calls.
  The default 1 s budget is a load allowance only for light components; relying
  on it for a heavy render is a flake source under the full suite. See
  `docs/superpowers/plans/2026-11-22-web-unit-flakes.md`.
- Each capability conftest owns its database name, stack fixtures and
  env-specific faces; the spawned port pair and shared stack plumbing live in
  `app/kernel/testing/stack.py`, and shared helpers in
  `app/kernel/testing/fixtures.py` (see
  [Test hardening and shared helpers](#test-hardening-and-shared-helpers)).
  A spawned stack resets on a lock-bounded fast path while the API stays up and
  falls back to stop/drain/restart on a lock conflict or dead API; a refused
  drain/reset leaves the API stopped and refuses reuse of that database for the
  run. Chat can also attach to a running image through
  `NARRE_E2E_ATTACH`, where it uses the image's one database and no spawned
  API or Vite process. The attached instance must be started with
  `NARRE_ALLOWED_ORIGINS` naming that exact attach origin — the suite cannot
  change a process's environment; the container gate passes
  `http://127.0.0.1:8080`. Path-mode suites also need a host directory
  bind-mounted at the attached API's interchange root (`/archives` in the
  packaged image): the runner names the host side in
  `NARRE_E2E_INTERCHANGE_HOST_ROOT` and, when the mount sits elsewhere,
  `NARRE_E2E_INTERCHANGE_CONTAINER_ROOT`; without it attached path-mode tests
  skip rather than pass against a path the API never sees.

## Naming and structure

- Backend: `test_*.py` beside the code it tests, under the capability or
  kernel folder.
- Frontend: `*.test.ts` / `*.test.tsx` beside the source file.
- E2E: `app/capabilities/<name>/e2e/test_*_e2e.py`.

## Review checklist

When reviewing a change, check:

- [ ] New logic with state or parsing has a unit test.
- [ ] No database mock was introduced.
- [ ] E2E still passes for touched capabilities.
- [ ] Frontend changes that add state have corresponding vitest coverage.
- [ ] No new or increased wall-clock wait/timeout; a flake is fixed, not
      delayed.
- [ ] Write-path frontend tests keep `strictReply` (with `mock.results`
      checks on error/refusal/busy tests) and do not weaken assertions.
- [ ] Maintainer-tool proof follows rule 2 — Owner:
      [docs/_shared/CONSTRAINTS.md#the-nine-rules](docs/_shared/CONSTRAINTS.md#the-nine-rules)
      (no E2E for such a tool; smoke suite `settings` only for a CI-harness change).
- [ ] A suite that serves a fake sets `NARRE_ALLOW_FAKE=1`; a stack without
      the switch is the honest-state leg.

## Related

- `AGENTS.md` — capability rules and the E2E gate.
- `CONTRIBUTING.md` — branch model, commit convention, PR process.
- `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md` — structure and boundaries.
