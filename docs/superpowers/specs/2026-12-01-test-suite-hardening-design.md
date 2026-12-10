# Test suite hardening — design

> **Status:** Accepted — owner decisions 2026-12-01 and 2026-12-09
> **Date:** 2026-12-01; verified against `narrare/main` on 2026-12-03 and 2026-12-09
> **Source:** external review of the test suite (2026-11-30), 17 findings, each verified by
> reading code, the installed libraries' sources, the run lists and the job logs
> **Type:** Design record (decisions and their reasons)
> **Implementation plan:** `docs/superpowers/plans/2026-12-01-test-suite-hardening-plan.md`

Verified three times, because `main` moves fast: 2026-12-01 (first pass),
2026-12-03 against `91550d20a`, and 2026-12-09 against `b494e694b` (128 commits
after the second check). While this text was written, the 0.8.0 release merge
moved `main` to `803f307e6`; it changed no file of this program. This text is
the state of 2026-12-09.

What the re-checks changed:

- The mutation workflow ran on 2026-12-02 and was green while checking nothing
  (first check: it had never run).
- Two findings are resolved: pyright covers `scripts/` (`#460` closed) and the
  update leg's fixed sleep is gone (`#963` closed).
- The stack cache's ignored `env` is no longer a trap for a future caller: four
  capabilities pass `env`, six fake capability names work around the gap, and
  one fixture carries a normalisation block for an environment a test mutated.
- My count of the mutation sweep's source mutants was wrong: 11,646, not 16,036.
  I had counted the nested test folders `db/tests` and `updates/tests` as source.
- My evidence for topic 16 was wrong (section 4, strand D). The owner took the
  decision again on the corrected numbers: the lookup is done.
- My choice of `forkserver` isolation for the mutation run was wrong on the fact
  that matters (strand A): forked workers share this suite's test database.
- The typed mocks are a different piece of work than "replace 55 casts"
  (strand C): `vi.mocked` types nothing here, and the typing has to reach the
  323 hand-built response literals.
- The cooldown wait goes away without a production knob (strand B): the E2E
  restarts the API before a live ask, as 22 sites already do.

Calls marked "(coordinator's call)" were settled without the owner so that the
document can be planned from; the owner checks them while reading.

## 1. Intent and why

An external reviewer read the test suite and named three weaknesses that matter:
a monthly mutation sweep that reports success without checking a mutant, no
diagnostic material when an E2E run goes red in CI, and reused E2E stacks that
keep process state across test modules. The review also proposed a set of
hygiene changes. Every claim was verified; this design covers what is worth
doing and names what is not.

Owner decisions (2026-12-01):

- Known risks are mitigated, not documented and carried (topic 4).
- E2E helpers move out of `conftest.py` now (topic 12).
- API mocks become typed now (topic 15).
- The daily goal's day is the UTC day; the switch at 01:00 MEZ is intended
  (topic 13).

Owner decisions (2026-12-09), taken on the re-measured numbers:

- Topic 16 is done: the E2E looks a UI text up by its catalog key (strand D).
- Topic 15 ships a helper and a pilot first; the pilot's numbers decide the
  rest of the wave (strand C).
- The mutation sweep is a monthly rotation whose every job stays under 60
  minutes, measured in CI; no job runs for hours (strand A).

## 2. Goals, non-goals, anti-goals

Goals:

- G1 — The mutation workflow never reports success without having checked its
  mutants, each worker runs on a database of its own, the artifact is a
  report, and no job runs longer than an hour.
- G2 — A red E2E run in CI leaves a trace and a screenshot, downloadable as an
  artifact, with two xdist workers too.
- G3 — No API process state and no mutated environment crosses a module boundary
  in a reused E2E stack.
- G4 — The E2E timeout in the justfile is the effective one, and the level has a
  stated reason.
- G5 — Test hygiene: vitest cleanup enforced by configuration, E2E helpers in
  their own module, API responses typed against the schema in every capability
  and the shell.
- G6 — A measured answer to "does xdist speed up the unit suite?".
- G7 — An E2E names a UI text by its catalog key, so a text change edits the
  catalog and no test (strand D).

Non-goals:

- A lint rule for `wait_for_timeout`. The frontend lints with Biome, not ESLint;
  a new checker is forbidden by default (spec §8). Two fixed waits remain, both
  proving that nothing happens (a paused clock in `test_zen_e2e.py:258`, a silent
  wire in `test_settings_e2e.py:153`), which a condition cannot express; both
  state their reason at the site. The 50 ms in `test_mobile_e2e.py:91` is a
  bounded poll, not a wait. No action.
- Moving the older script tests: resolved. `pyright` includes `scripts`
  (`pyproject.toml:85`) and `#460` is closed.
- Deduplicating the nine unit conftests (→ follow-up issue, minor). No table can
  keep rows today: every table but `users` carries
  `user_id → users.id ON DELETE CASCADE` (`app/kernel/db/base.py:40`) and `users`
  is in every TRUNCATE list.
- Changing the UTC day boundary of the daily goal.
- Removing the 55 unit timeout markers, even if they turn out redundant.
- Splitting large test files, reducing comment density: no effect on behavior,
  quality or gates; discarded without an issue.
- Extracting the shared start sequence of `run_stack` and
  `_start_capability_stack` (`stack.py:518` and `:590`). A pure duplication nit
  with no behavior, and the two bodies have already diverged (one yields, one
  caches). Discarded; `#449`, which would have carried it, is closed.

- Looking up a message that takes parameters, or an accessible name the app
  composes from several messages: those expectations stay as the test builds
  them (strand D says why).

Anti-goals (a failure even if the work "succeeds"):

- A new checker, hook, registry or required field (governance budget, spec §8).
- A test-only branch or reset hook in production code.
- Raising a timeout, loosening an assertion, skipping or re-rolling a test
  (`docs/_shared/CONSTRAINTS.md:57-63`).
- A hand-maintained list of process states to reset.
- A production setting or reset hook whose only customer is a test — the
  cooldown window stays a constant; an install option or a settings-UI entry
  for it would be a new surface on top.
- A mutation sweep that silently checks a subset because the job ran out of
  time.
- A CI job that runs for hours.
- Mutation workers that share one test database: their verdicts would be noise.

## 3. Constraints

- `docs/_shared/CONSTRAINTS.md`: rule 5, English in code, tests, developer
  documentation and GitHub issues (`:24`); a flaky test is fixed at the root,
  never re-rolled, and raising a timeout without understanding why is a review
  finding (`:57-63`); a change to `.github/workflows/` or `.github/actions/`
  owes the smoke suite `settings` (`:11-17`); rule 9, quality is measured before
  adoption (`:39`).
- Lanes (`AGENTS.md:118-161`): the test-only exception spans several capability
  folders only up to 15 hand-edited files and 400 changed lines per PR, test
  files only, no shared test configuration. Larger sets are split per capability.
- Routing (coordinator's call, made before the first dispatch): PR 1, PR 2, PR 3
  and the two shared helpers (M0, D0) run under the Lane B protocol — one
  implementer, one independent review of the whole diff, the gates listed per
  PR. None of them changes a surface, a schema, a route or an endpoint, and
  none is a capability folder. PR 4, the mock wave and the text wave use the
  test-only exception. No Lane A wave is opened.
- Hidden commit types for all of this work: `ci`, `chore`, `refactor`, `test`. No
  `User-visible:` line is owed. Agent-made commits end with the
  `Assisted-by: OpenCode (<model>)` trailer.
- One implementer and one independent reviewer per PR, both
  `zai-coding-plan/glm-5.3-flash` (owner decision 2026-12-09: OpenCode Go's
  monthly window is nearly spent; owner decision 2026-12-07: Z.ai, Go only in
  an emergency). `--no-verify` and force push are forbidden.
- The machine is shared (9 GB, other sessions may run stacks): E2E clean-up only
  ever touches this run's own processes; worker counts follow free memory.
- Gate status is claimed only from a read log and its exit code.

## 4. Approaches considered

### Strand A — CI tells the truth (topics 1, 2, 9, 10)

Mutation workflow (`.github/workflows/mutation.yml`, 39 lines, unchanged since
the first check; two runs, both on 2026-12-02). A scheduled run failed in 35 s on
the configuration of that commit's parent. A `workflow_dispatch` run
(`46854155524`) was **green in 2 m 28 s** and checked nothing:

- `[tool.mutmut]` (`pyproject.toml:179-186`) copies `app/` and mutates
  `app/kernel/**/*.py`: 170 files mutated, 176 ignored.
- pytest's statistics run aborted (`BadTestExecutionCommandsException`), so
  `mutmut results` printed 54,363 × `not checked`. The job stayed green because
  of `mutmut run || true` (`:31`), the tolerated missing report
  (`if-no-files-found: ignore`, `:39`) and `if: always()` (`:34`).
- The artifact "mutation-report" is the `mutants/` sandbox: 928 files, 6.0 MB of
  mutated source copies.
- No Postgres service. The abort's cause was elsewhere, as the build's sandbox
  probe showed on 2026-12-09: mutmut copies only `source_paths` into its
  sandbox, so `scripts` was not importable and the contract tests' artifacts
  were absent — pytest failed at collection, before any database was opened.
- `timeout-minutes: 60`.

Where the 54,363 mutants sit (2026-12-02, counted from the job log):

| Mutants | Where |
| --- | --- |
| 36,673 | `app/kernel/tests/` |
| 4,392 | nested test folders: `db/tests` 3,944, `updates/tests` 448 |
| 1,652 | `app/kernel/testing/` |
| 11,646 | kernel source — 21 % |

Of the source mutants, `app/kernel/db` held 6,488 (56 %; its `migrations/` are
2,531 of today's 18,038 kernel source lines), `interchange` 2,017, `llm` 2,012,
`prompts` 418, `jobs` 275, `updates` 197, `embeddings` 184, `contracts` 52. The
kernel's source grew 14 % in lines since that run; today's count is measured,
not guessed (section 5).

Library facts, read from the mutmut 3.10.0 sources (`src/mutmut/__main__.py`,
`configuration.py`, `workers/isolation.py`, `stats.py`; the workflow's
`mutmut>=3,<4` resolves to 3.10.0 today, to 3.9.0 on 2026-12-02):

- `only_mutate` and `do_not_mutate` are `fnmatch` patterns in which `*` spans
  path separators; a pattern must end in `*` or `.py`.
- `mutmut run` copies the sources, generates every mutant and collects test
  statistics on each invocation, before it tests anything. Splitting a sweep
  over several invocations pays that fixed cost per cell. It copies
  `source_paths` and `also_copy` into `mutants/` and runs pytest there with
  `--rootdir=.` — nothing else of the repository exists in the sandbox.
- `mutmut print-time-estimates` prints one worst-case estimate per mutant from
  the statistics a previous `mutmut run` collected; it neither copies nor
  generates, and exits 1 on a fresh tree.
- With `fork` (the default on Linux) and `forkserver`, a worker is an
  `os.fork()` child that runs pytest in process (`isolation.py:643-663`), and
  up to `os.cpu_count()` children run at once. This suite's test database is
  named by a run token minted once per process (`app/kernel/db/testsupport.py:82-90`),
  so every child would use one database while the suites truncate tables and
  reset schemas. With `spawn` every mutant gets a fresh interpreter and so a
  database of its own.

- A1 Make the existing sweep honest, isolated and measured — chosen:
  - `do_not_mutate` for every kernel `tests/` folder and for `app/kernel/testing/`;
  - the test selection names the nested kernel test folders too
    (`app/kernel/tests`, `db/tests`, `updates/tests`, `content/tests`), so a
    mutant is not reported `no tests` while its own suite exists;
  - `process_isolation = "spawn"`, and `--max-children 4` written into the
    workflow so a local measurement transfers to the runner;
  - the Postgres service; `|| true` removed; a missing or `not checked` report
    fails the job; the text report is uploaded instead of the sandbox;
  - the time budget is measured before the workflow shape is chosen, rule by
    rule (section 5).
- A2 Delete the workflow — rejected. The owner decided on 2026-11-09 on an
  advisory monthly sweep with an uploaded report
  (`docs/superpowers/specs/2026-11-05-github-platform-design.md:503-510`).
- A3 Keep one 60-minute job and trust it — rejected: the 2026-12-02 run is what
  trusting it looks like.
- A4 Split into a matrix over the top-level entries — considered on
  2026-12-09 after the measurement ruled out one job, and rejected the same
  day: it only parallelises the hours (`app/kernel/db` alone held 434 of the
  622 estimated minutes), and the owner wants no job that runs for hours.
  What it leaves behind is the cut: slices by entry, each small enough to
  finish.
- A5 Narrow the scope below `app/kernel` (drop the migrations, say) — not mine
  to decide: the owner's decision of 2026-11-09 names `app/kernel`. The sweep
  mutates it; the report shows where the survivors are.
- A6 A monthly rotation under sixty minutes — chosen on 2026-12-09, after the
  measurement ruled out one job and on the owner's two words: CI measures, and
  no job runs for hours. The kernel is cut into slices of at most 40 predicted
  minutes; each month's job runs one, in order, on a counter that advances
  across years, under a hard limit of 60 minutes and
  writes the map of functions without tests for the whole kernel. No slice
  is empty, and a slice without mutants passes visibly: its job names
  mutmut's nothing-matches assert and records that in the summary, and the
  confirmed-empty marker is what lets the guard pass such a slice.

E2E diagnostics:

- A1 Trace and screenshot on failure, uploaded on failure — chosen. Library
  facts, read from the installed pytest-playwright 0.10.0
  (`pytest_playwright/pytest_playwright.py`): `--tracing` takes
  `on|off|retain-on-failure`, `--screenshot` takes `on|off|only-on-failure`, the
  output folder defaults to `test-results` (already ignored, `.gitignore:70`)
  and holds one sub-folder per test. Its session-scoped `delete_output_dir`
  fixture (`:95-111`) removes that whole folder at session start — once per
  xdist worker, so a late worker would delete the failures an early one already
  wrote. The recipes clear the folder before pytest starts and a same-named
  fixture in `app/conftest.py` makes the plugin's deletion a no-op: one deletion
  per run, by construction.
- Tracing records on passing tests too, and this suite has had load-sensitive
  legs (#776, #908, #1072). Its cost is read from CI, where the legs run
  anyway: the PR's job durations against `main`'s. Up to 15 % more and no new
  timeout: the flags stay. Above that: the flags move behind
  `NARRE_E2E_TRACE=1`, set only in `_e2e.yml` (coordinator's call).
- A2 Always-on recording — rejected: size and time on every green run.
- A3 Console log only (status quo) — rejected: it contradicts the flake rule,
  which starts from a trace. `_e2e.yml` has no `upload-artifact` step at all.

Timeouts:

- A1 `--timeout=240` in the two E2E recipes plus a one-line reason — chosen. All
  34 E2E modules carry a marker (31 × 240 s, 3 × 120 s) and the marker always
  wins over the CLI value, so the recipes' 60 s (`justfile:158`, `:165`) is dead.
  None of the 89 markers carries a reason.
- A2 Rewrite all 89 markers — rejected: more than 15 files for no behavior
  change.
- A3 Do nothing — rejected: rule.

Strict markers:

- Experiment first. `filterwarnings = ["error"]` (`pyproject.toml:153`)
  probably turns an unknown marker into a collection error. `strict = true` is
  added only if a deliberate typo marker stays green; either way the outcome is
  recorded in the PR body.

### Strand B — Stack state (topics 4, 5, 7)

In-process state in a reused API process (topic 4):

- B1 A fresh API process for every module; database and web server stay shared
  — chosen. It removes the state by construction, present and future, and is
  what `docs/superpowers/specs/2026-11-11-e2e-parallel-design.md:90-94` already
  says: the API is owned per capability module, the web server is reused. The
  "Hebel 2" pilot (`stack.py:580-676`) went further and wrote its own
  consequence down: "a crashed test can poison later modules of the same
  capability; that is the pilot's known risk" (`stack.py:580-585`).
- The restart primitive exists: `Stack.stop_api()` and `Stack.start_api()`
  (`stack.py:452-468`); 22 call sites in the writing and settings legs use them
  to restart the API inside a module.
- B2 Reset each state individually — rejected: a hand-maintained list. Today it
  would be the live-test ledger (`app/capabilities/prompts/service.py:86`), the
  update-check cache (`app/kernel/updates/service.py`), the prompt registry
  (`app/kernel/prompts/registry.py`) and the jobs task
  (`app/kernel/jobs/runtime.py`).
- B3 A test-only reset hook in the API — rejected: a test branch in production
  code.
- B4 Document the risks — rejected by the owner.

Live-test cooldown (the wait at `test_prompts_e2e.py:119`):

- The wait goes away in the E2E, and production keeps its constant
  (coordinator's call; it replaces the environment knob of the earlier drafts).
  The cooldown's ledger lives in the API's memory (`app/capabilities/prompts/service.py:86`).
  The E2E already restarts the API through `Stack.stop_api()` and
  `Stack.start_api()` at 22 sites; `_run_live_test` does the same before its
  ask, so every live ask meets an empty ledger and `COOLDOWN_TEXT` and its
  retry branch are deleted. Nothing in production changes, no knob exists whose
  only customer is a test, and no short window can race the cooldown test.
  Today four tests make five live asks per module (`:337`, `:378`, `:402`
  twice, `:438`), so the wait can occur up to four times — two minutes at the
  30 s window.
- The rate-limit test itself (`test_prompts_e2e.py:337-375`) is untouched: its
  two immediate clicks still meet the 30 s window.
- An environment knob for the window (`NARRE_LIVE_TEST_COOLDOWN_SECONDS`) —
  not chosen: a production setting whose only customer is a test, a malformed
  value to refuse by name, a measured gap to keep the cooldown test
  deterministic, and up to four waits of window plus 1.5 s per module where a
  restart leaves none.
- A restart per test for the whole stack, so that no test ever meets any
  cooldown — rejected: it multiplies the start-up cost and goes beyond what
  the spec says. Four restarts inside the prompts module are the price of the
  four later live asks; the implementer records the leg's wall time before and
  after.

`env` on a cache hit (topic 5) — a live defect now, not a trap:

- `_CAPABILITY_STACKS` is keyed by capability name only (`stack.py:587`), while
  four capabilities pass `env`: settings, writing, knowledge, setup.
- Six fake capability names work around it: `knowledge-bare`, `knowledge-catalog`,
  `settings-bare`, `settings-catalog`, `writing-bare`, `setup-connection`. Two
  docstrings state the reason in so many words: "``acquire_stack`` caches per
  key and ignores ``env`` on reuse" (`settings/e2e/conftest.py:447`,
  `knowledge/e2e/conftest.py:352`).
- Tests mutate `stack.environment` and restart
  (`settings/e2e/test_embedding_catalog_e2e.py`, `test_embedding_profiles_e2e.py`,
  `setup/e2e/test_connection_e2e.py`). The cached object keeps that mutation, so
  the next module on the same key inherits it; `settings/e2e/conftest.py:475-485`
  carries a block that detects a deviation and restarts the API to normalise it.
- Two things change, not one: the key becomes capability, `env` and
  `seed_user`; and on a hit the environment is rebuilt from the key's `env`
  (`_environment(database, env)`), so every module starts on the environment its
  fixture asked for. The six fake names and the normalisation block retire.

Naming: "Hebel 2" at six places (five in `stack.py`: `:447, :580, :642, :670,
:672`; one in `app/kernel/tests/test_stack_reset.py:1`) becomes English (rule 5).

### Strand C — Test hygiene (topics 12, 14, 15)

vitest cleanup:

- C1 `unstubGlobals: true` in the `test` block of `web/vite.config.ts:44` —
  chosen. Library facts, read from the installed Vitest 5.1.1
  (`dist/chunks/run.zBhXlcZQ.js`, `runTest`): the cleanup runs before each test
  and before the file's own `beforeEach` hooks. So the 31 files that stub a
  global in `beforeEach` keep working, and only a stub made at module scope or
  in `beforeAll` would be undone — no file does either. The suite has no
  concurrent tests, the case the option's warning is about. `restoreMocks` and
  `unstubEnvs` follow only if the 11 fake-timer files stay green.
- C2 A shared `afterEach` in the setup file — rejected: weaker than
  configuration.
- C3 Keep the manual cleanup — rejected: 45 manual unstub or restore calls, all
  inside test bodies or hooks, and one leak exists:
  `web/routes/__root.boot.test.tsx:1131` stubs `navigator` and never unstubs it;
  the file's `afterEach` (`:156`) calls `vi.restoreAllMocks()`, which does not
  restore a stubbed global.

E2E helpers:

- C1 One helper module per capability next to its `e2e/conftest.py`; fixtures
  stay in `conftest.py` — chosen. 34 E2E files import helpers or constants that
  are defined in conftest (knowledge 10, writing 8, planning 4, settings 6,
  setup 4, chat 1, prompts 1); the unit suites do not import from conftest.
- C2 One kernel-wide helper module — rejected: the helpers are
  capability-specific HTTP steps, and imports point one way anyway.

Typed API mocks:

- What is untyped, measured on 2026-12-09: 55 test files cast the mocked
  client — `client as unknown as Record<"GET" | …, ReturnType<typeof vi.fn>>`;
  in them 323 response literals are built by hand, 207 with `data:` and 116
  with `error:`. The other 31 `as unknown as` casts are DOM and editor stubs.
  The cast itself is plumbing; the response literals are where a test can pin a
  shape the server never sends.
- `vi.mocked(client.GET)` is not the answer. Checked with the project's own
  compiler (TypeScript 7.0.2, Vitest 5.1.1, openapi-fetch 0.17.0): it accepts
  `{ data: { notAField: true }, response }` and even a reply without `response`.
  The method is generic over every path, and the mock's resolved value collapses
  to an unconstrained type. It would look typed and check nothing — worse than
  the honest cast.
- C1 Type the responses where they are built — chosen. A helper in
  `web/lib/test/`: `apiMock()` holds the one cast and says so; `reply.get(path,
  status, body)` (and `post`, `put`, `patch`, `delete`) builds
  `{ data | error, response }` with the body checked against that path's
  response for that status in `web/lib/api/schema.d.ts`; `novel()` is the first
  fixture builder. Test files are part of `tsc --noEmit` (`web/tsconfig.json`
  includes `**/*.ts(x)`), so an `@ts-expect-error` line in the helper's own
  test pins what is refused. Each of the 323 sites becomes a `reply.*` call;
  the conversion is type-check-guided and will surface drift as errors, which
  are then fixed in the same PR.
- The size is not the cast count: the sites are knowledge 115, writing 82,
  settings 34, shell 34, prompts 23, setup 18, planning 17. So the wave starts
  with the helper and a pilot on the smallest capability (prompts, 2 files, 23
  sites); the pilot's numbers — sites converted, drift found, time — decide
  the order and the size of the rest (coordinator's call; the owner is told if
  the drift is more than test-side).
- C2 Generate mocks from the OpenAPI document — rejected: new tooling.
- C3 Leave it as an issue — overruled by the owner.
- C4 Replace the 55 casts by one helper and stop — rejected: no response would
  be typed; the work would only hide the cast.

### Strand D — UI texts by catalog key (topic 16)

Measured on 2026-12-09 for 2026-10-10 to 2026-12-09, without merges, by
`git show --name-status`: 253 commits modify an existing `de.json`; 108 of them
also modify an existing E2E test file; in 20 the E2E diff removes a
`name="…"` literal, an existing text assertion changed; in 11 that happens
together with a removed catalog value line. Both last counts are upper bounds.

- The E2E role queries and their module constants hold 332 distinct string
  literals in 646 places. 230 distinct ones — 496 places in 30 files — are
  exactly a catalog value. Per capability: writing 236, setup 87, settings 84,
  planning 41, knowledge 31, prompts 17, chat 0. The other places are test
  data (book titles, names), regular expressions and composed names.
- The catalogs: `i18n/de.json` (141 keys) and
  `app/capabilities/<id>/web/i18n/de.json` (writing 475, knowledge 335,
  settings 334, setup 286, planning 177, prompts 131) — 1,879 keys, every
  value a string, no key in two catalogs, 217 messages with ICU parameters.
  The formality overlay for German is empty; the register defaults to
  informal (`web/lib/formality.ts:21`).
- How the app renders (`web/lib/i18n.ts:34-35`): a message without parameters
  is its own rendering, no parser involved. A message with parameters goes
  through `IntlMessageFormat`.

- D1 Look parameter-free messages up by key — chosen. A kernel testing
  helper, `app/kernel/testing/texts.py`, loads the catalogs the app ships and
  returns the message of a key: `t("settings.actions.save")`. It raises for an
  unknown key — at collection, as loud as the frontend's compile error for a
  typo'd `MessageKey` — and for a message that takes parameters, which the
  test builds itself. What the lookup keeps: the proof that the element shows
  the message its key names — a button bound to the wrong key still fails.
  What it gives up: the value itself is no longer pinned, which is the edit
  the owner chose to stop making.
- D2 Look up parameterized messages too — rejected: it would re-implement ICU
  plural, select and number formatting in Python, a second renderer that can
  drift from the first.
- D3 Replace role-and-name queries by `data-testid` — rejected: the accessible
  name is part of what the E2E proves.
- D4 Keep literals and assert at collection that each is still a catalog value
  — rejected: it fails loudly but keeps the edit.
- 174 of the 1,623 distinct values sit under more than one key ("KI-Regeln" is
  `shell.hub.aiRules` and `settings.ai.pageTitle`). A site's key is the one
  the element under test uses; the implementer reads the component where the
  literal alone does not decide it.

### Measurement (topic 11)

`just test` (`justfile:116`), `test-file`, `test-cov`, `verify` and CI
(`_test.yml:88`, `:91`) run the unit suite serially although `pytest-xdist>=3.8`
is declared (`pyproject.toml:56`) and the infrastructure is xdist-aware: the run
token is minted once per process (`testsupport.py:82-90`), so every worker gets
its own database. No decision against xdist exists for the unit suite, only a
design-time note ("no xdist",
`docs/superpowers/specs/2026-10-30-schema-migrations-design.md:67`). Whether it
works and helps is unmeasured; the measurement decides.

## 5. The work, as decided

Order: PR 1 → PR 2 → PR 3 → PR 4 → text wave → mock wave. The measurement runs
in parallel, on a quiet machine. The two waves each start with a helper and a
pilot; a pilot's numbers are on the table before the next PR of its wave is
dispatched. Each strand is complete on its own; the program can stop after any
strand. A PR merges before the next one starts.

### PR 1 — CI (`ci`)

Files: `.github/workflows/mutation.yml`, `pyproject.toml`, `justfile`,
`.github/workflows/_e2e.yml`, `app/conftest.py`.

Mutation, configuration:

- `do_not_mutate = ["app/kernel/**/tests/**", "app/kernel/testing/**"]`.
- `pytest_add_cli_args_test_selection` names `app/kernel/tests`,
  `app/kernel/db/tests`, `app/kernel/updates/tests`, `app/kernel/content/tests`.
- `process_isolation = "spawn"`.
- `source_paths = ["app/", "scripts/"]` and an `also_copy` array: mutmut copies
  only those into its sandbox and runs the tests there, so `scripts` has to be
  importable and the contract tests' artifacts present — each entry with a
  comment naming the tests that read it; a sandbox probe decides the set.
- Two tests that start a child with `uv run python` start `sys.executable`
  instead, where that keeps what they prove; one that it would not keep is
  deselected for the sweep by node id, never weakened.

Mutation, shape — a monthly rotation under sixty minutes, measured in CI
(owner's decisions of 2026-12-09: the sweep is measured in CI, not on the local
machine, and no job runs for hours). The first build's local runs showed why
one job cannot do it: about 8 minutes fixed cost per fresh job, 10,233
mutants with tests, and about 1.85 s per mutant under `spawn` at four
children — about 5.4 hours against GitHub's six-hour cap. So the kernel is
cut into slices of at most 40 predicted minutes, cut from the estimates the
first build took — eighteen slices with today's numbers — and each month's job
runs one slice under a hard limit of 60 minutes: the whole kernel in eighteen
months. The slices live in `.github/mutation-rotation.json`, one object per
slice with its mutants and its predicted minutes. A second, independent job
writes the map of functions without tests for the whole kernel, from the
statistics alone — so the slice job keeps its margin under the hour. The
first runs' durations stand on the PR beside the predictions and re-cut the
slices where they were wrong.

Mutation, honesty:

- The Postgres service and the PGDG client 17 step, copied from `_test.yml`: a
  dump round-trip test asserts the client's version.
- `mutmut run … --max-children 4` without `|| true`.
- A collect step with `if: always()` writes `mutmut results --all` to a text
  file and a summary with one count per status.
- A guard fails the job when the file is missing or empty, or when the count of
  `not checked` is not zero. `survived`, `no tests`, `suspicious`, `timeout`,
  `skipped` and `segfault` are findings in the report, not failures: the sweep is
  advisory.
- The text report and the summary are uploaded, `if-no-files-found: error`;
  the sandbox is not.

E2E diagnostics:

- The two E2E recipes (`justfile:139`, `:164`) clear `test-results/`, then run
  with `--tracing=retain-on-failure --screenshot=only-on-failure`.
- `app/conftest.py` defines a `delete_output_dir` fixture that does nothing,
  with the reason in its docstring.
- `_e2e.yml` uploads `test-results/` when the job fails, seven-day retention.
- Tracing cost is read from CI after the commit: the PR's `e2e-suites` job
  durations against `main`'s last run, as a table on the PR. Up to 15 % more
  and no new timeout: the flags stay. Above that: a fix commit moves them
  behind `NARRE_E2E_TRACE=1`, set only in `_e2e.yml` (coordinator's call).

Timeouts: `--timeout=240` in the E2E recipes, one comment line stating that the
markers decide. Whether the 55 unit markers are redundant is checked and
recorded in the PR body; they are not removed here (coordinator's call —
harmless, and a removal would be a separate mechanical PR).

Strict: the experiment from strand A; a one-line change only if it is needed.

Proof before the review: the guard's
exit codes on three crafted reports (a clean one, one with `not checked`, an
empty one); a deliberately red local E2E test leaves trace and screenshot; the
same with two files failing on two xdist workers leaves both. Proof after the
green review, because no commit exists before it: the first `workflow_dispatch`
run on the PR branch — one slice — names killed and survived counts and no
`not checked` among the slice's own mutants; it is the PR's merge gate; a red CI run that offers the artifact comes from an
evidence branch with a planted failure — one commit, a draft PR, then both
deleted — never from the PR branch.

Gates: `just check`; the `settings` E2E leg (workflow change); the E2E recipe
change is proven by the diagnostics legs above.

### PR 2 — Stack (`chore`/`refactor`)

Files: `app/kernel/testing/stack.py`, `app/kernel/tests/test_stack_reset.py`, the
E2E conftests of settings, writing, knowledge and setup,
`app/capabilities/prompts/e2e/test_prompts_e2e.py`,
`docs/superpowers/specs/2026-11-11-e2e-parallel-design.md`. No production file.

- At every module boundary the cached stack's API is stopped and a fresh one
  started (`Stack.stop_api()`, `Stack.start_api()`) on the same database, port
  pair and web server. `_terminate_other_backends` and `_reset` stay as they are.
- On a hit the environment is rebuilt from the key's `env` before the API starts.
- The cache key is capability, `env` and `seed_user`. Any other cached stack
  with a live API gives up the port, whatever its capability.
- The six fake capability names become the real capability with its own `env`;
  the normalisation block and the two docstring sentences that explain the gap
  go.
- `_run_live_test` (`test_prompts_e2e.py:109-123`) restarts the API before its
  ask and loses `COOLDOWN_TEXT` and the retry branch; the comment that explains
  the sibling leg's window (`:97-101`) goes with it. The rate-limit test
  (`:337-375`) is not edited.
- "Hebel 2" becomes English at the six places.
- The spec gets a section on stack reuse that states the decision — the API is
  never reused across modules — in place of the pilot's risk note.

Proof: RED→GREEN — a test calls `acquire_stack` twice across a module boundary
and asserts a different API process, built from the key's environment; a test
passes two different `env` mappings for one capability and gets the matching
process. The prompts E2E leg is green and contains no `wait_for_timeout`. Wall
time of the `writing`, `settings`, `knowledge` and `prompts` legs before and
after is in the PR body — the first three carry the catalog legs that already
restart the API, the last gains four restarts and loses up to four waits.

Gates: `just verify` for the affected scope once before the first review; the
prompts E2E leg; kernel tests.

Routing call: eight files, and the diff may pass 400 lines. If it does, the
coordinator splits the PR before the first dispatch: stack semantics with the
fake names and the spec in one, the prompts leg in the other.

### PR 3 — vitest (`test`)

File: `web/vite.config.ts`.

- `unstubGlobals: true`; `restoreMocks` and `unstubEnvs` only when the 11
  fake-timer files stay green.

Proof: RED→GREEN — a test stubs a global without restoring it and a second test
asserts the global is gone; the vitest suite is green. The 45 manual unstub calls
stay for now; they are removed when a file is touched anyway.

Gate: the frontend test gate (`pnpm --dir web test`, `CI=true` in the shared
checkout).

### PR 4 — E2E helpers (`test`), one PR per capability

Files per capability: a new `app/capabilities/<name>/e2e/helpers.py`, its
`e2e/conftest.py`, the importing test files.

- Helper functions and constants move to the module, with the private helpers
  they call; fixtures stay in `conftest.py`.

Proof: `rg "conftest import" app/*/e2e` names fixtures only; the capability's
E2E leg is green.

Gate: the capability's E2E leg. Routing: test-only exception, at most 15 files
per PR (largest: knowledge, 12 files).

### Mock wave (`test`)

Sites are response literals built by hand; one capability above the test-only
limits is split by route folder.

- M0, the helper (Lane B protocol): `web/lib/test/api.ts` with `apiMock()` — the
  one cast, documented as untyped plumbing — and `reply.get|post|put|patch|delete(path,
  status, body)`; `web/lib/test/fixtures.ts` with `novel()`;
  `web/lib/test/api.test.ts` with the runtime proof and three `@ts-expect-error`
  lines: a status the path does not answer with, a body no response of the path
  has, and a path the method does not serve.
- M1, the pilot: prompts, 2 files, 23 sites. Every `{ data: …, response: …}`
  and `{ error: …, response: … }` literal becomes a `reply.*` call. The PR body
  records the sites converted, every type error the conversion surfaced and
  what it was (test-side drift or a real mismatch), and the time it took.
- M2…Mn: one PR per capability, smallest measured cost first — planning (17
  sites), setup (18), settings (34), shell (34), writing (82), knowledge (115).
  They are dispatched only after the owner has seen the pilot's numbers (owner
  decision 2026-12-09).
- Casts on DOM or editor objects stay and are listed in the PR.

Proof per PR: no hand-built `{ data:` or `{ error:` response literal remains in
the PR's test files (`rg "^\s*(data|error):"` on the files that hold the
client mock); the vitest suite is green; the type check is green.

Gates: the frontend test gate and type check. Routing: M0 under the Lane B
protocol; M1…Mn and the shell under the test-only exception.

### Text wave (`test`) — strand D

Sites are catalog-valued literals; one capability above the test-only limits is
split by file.

- D0, the helper (Lane B protocol): `app/kernel/testing/texts.py` with
  `t(key: str, locale: str = "de") -> str`, loading `i18n/<locale>.json` and
  every `app/capabilities/*/web/i18n/<locale>.json` once; and
  `app/kernel/tests/test_texts.py` with three tests: a key resolves to the
  catalog's message; an unknown key raises and names the key; a message with
  parameters raises and names the key.
- D1, the pilot: prompts, one file, 16 constants and one role query. Each
  literal that is exactly a catalog value becomes `t("<key>")`; where more than
  one key carries the value, the key is the one the element uses. The PR body
  records the sites converted, the ambiguous values and how each was decided,
  and the time.
- D2…Dn: one PR per capability, smallest measured cost first — planning (41
  sites, 4 files), knowledge (31, 7), settings (84, 6), setup (87, 4), writing
  (236, 8 files, at most 400 changed lines per PR, so two PRs). The
  coordinator fixes the order from the pilot's numbers.
- Literals that are test data, regular expressions, composed accessible names
  or parameterized messages stay, and are listed in the PR.

Proof per PR: no literal that is exactly a catalog value remains among the
capability's role queries and module constants (the count of strand D, re-run
on the capability's E2E folder, prints zero); the capability's E2E leg is
green. Proof of D0: its three tests, RED→GREEN.

Gates: the capability's E2E leg; `just check`. Routing: D0 under the Lane B
protocol; D1…Dn under the test-only exception.

### Measurement

- Baseline: `just test` serial. Candidate: the same with xdist, worker count by
  free memory (two workers from 6000 MB available, as the E2E recipes do).
- Recorded: duration, result, machine load, on a quiet machine.
- If adopted, the justfile change applies wherever `just test` runs, CI included
  — intended; the worker count follows free memory there too, with an override
  variable, as the E2E recipes do. Coverage under xdist (`just test-cov`) is
  checked by the implementer.
- Decision (coordinator's default, owner may override): green and at least 30 %
  faster → a one-line change in the justfile as its own PR; otherwise the
  numbers close the topic.

### Issues and records

- Follow-up, `severity: minor`, `area: kernel`, English title and body
  (`AGENTS.md:55-61`): deduplicate the nine `reset_schema` conftests onto
  `app.kernel.testing.db_rows.reset` (`app/kernel/testing/db_rows.py:49-75`);
  decide whether `app/api/conftest.py` needs a reset per test (it has none;
  `app/kernel/tests` fixtures are not autouse). Standalone, no epic: this is not
  a Lane A wave.
- No new issue for the mutation scope, the E2E artifacts, xdist or the typed
  mocks; they are this program's work. `#932` (open) is unrelated.
- One sentence in the design record: the daily goal's day is the UTC day; the
  switch at 01:00 MEZ is intended (owner decision 2026-12-01). Today it is only
  visible in code, `app/capabilities/writing/service.py:427`.
- This design lives in `docs/superpowers/specs/` since PR 1, its plan in
  `docs/superpowers/plans/`.

## 6. Left to the builder

- The rotation's slices, and each run's duration against its prediction.
- The exact form of the summary and the guard step.
- The completeness check of the rotation, and the guard filtered to a
  slice's own mutants (`mutmut results` prints every other mutant as
  `not checked`).
- The tracing cost table from CI durations.
- How the per-module restart and the environment rebuild are placed inside
  `acquire_stack`, and the tests that prove them.
- The generic types behind `reply.*` (path, status and body resolved from
  `paths` in `web/lib/api/schema.d.ts`), and the three refused calls its test
  pins.
- Where in strand D an ambiguous value's key comes from (the component), and
  the script that counts catalog-valued literals in an E2E folder.
- Names of the helper modules.
- The measurement protocol and its log.

## 7. Findings behind this design

Verified on 2026-12-09 against `narrare/main@b494e694b`.

| # | Finding | Verdict | Evidence |
| --- | --- | --- | --- |
| 1 | Mutation workflow never checks mutants | confirmed; a green run proves it | 2026-12-02 dispatch `46854155524`: 54,363 `not checked`, job green via `\|\| true`; artifact = 928 sandbox files |
| 2 | No E2E diagnostics in CI | confirmed | `justfile:158, :165`; `_e2e.yml` has no artifact step |
| 3 | Unit isolation hangs on table lists | partly | nine conftests; no table keeps rows today; `app/api/conftest.py` has no reset |
| 4 | Reused stack keeps process state | confirmed | `stack.py:580-585`; `prompts/service.py:74, :86` |
| 5 | `env` ignored on cache hit | confirmed; six fake names and one normalisation block | `stack.py:587, :653`; `settings/e2e/conftest.py:447, :475-485` |
| 6 | `run_stack` dead | refuted | `scripts/screenshots.py:1214`, `scripts/new_capability.py:67`, `scripts/demo_video_cli.py:339` |
| 7 | "Hebel 2" in code | confirmed | five in `stack.py`, one in `test_stack_reset.py` |
| 8 | Script tests misplaced | resolved | pyright `include = ["app", "scripts"]`; `#460` closed |
| 9 | pytest not strict | partly | no `strict`; no unregistered marker in use |
| 10 | justfile timeout ineffective | confirmed | 34 E2E modules, 31 × 240 s, 3 × 120 s; recipes say 60 |
| 11 | Unit suite serial | confirmed, benefit unmeasured | `justfile:116`; `testsupport.py:82-90` |
| 12 | Imports from `conftest.py` | confirmed | 34 E2E files |
| 13 | No fixed timezone | decided | API uses UTC, `writing/service.py:427`; 01:00 MEZ intended |
| 14 | vitest cleanup manual | confirmed | no cleanup option; leak at `__root.boot.test.tsx:1131` |
| 15 | API mocks untyped | confirmed; larger than the cast count | 55 casts in 55 files; 323 hand-built response literals (207 `data:`, 116 `error:`); `vi.mocked` types none of them |
| 16 | UI texts hard-wired | confirmed; to be done (owner 2026-12-09) | 20 of 253 catalog commits changed a text assertion, 11 together with a catalog value; 496 of 646 literals are catalog values |
| 17 | Fixed waits | resolved except two justified | update leg proves via response and `networkidle`; two absence waits keep their reason |

