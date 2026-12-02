# Docs-only CI design

## Intent

A pull request that changes only prose documentation should not pay for the
application's code, build and browser gates. It should still run the checks
that documentation can break: relative links, documented directory trees,
the screenshot README contract, generated documentation freshness and the
secret scan.

PR #1176 (`THIRD-PARTY-NOTICES.md`, one file) ran the full CI surface: the
five-minute Python suite, the frontend and build jobs, all seven E2E suites,
Sonar and the dependency review. The E2E resolver failed open because a
top-level Markdown file was not a known path.

## Goals

- A docs-only pull request runs only the static/docs gates and `ci-required`.
- The required checks remain `ci-required` and `release-gates-required`; no
  new required context is introduced.
- Unknown or unreadable changes fail closed: they are not docs-only.
- Documentation that tests read is still checked.

## Non-goals

- Reducing the checks on code pull requests.
- Changing CodeQL's deliberate unfiltered pull-request trigger.
- Adding a general path-filter to a required workflow.
- Replacing the `affected.py` E2E resolver with a second path mapping.

## Docs-only definition

Docs-only is an explicit allowlist, not every Markdown file:

- `docs/` except `docs/demos/`
- `README*`, `CHANGELOG.md`, `LICENSE`, `AGENTS.md`, `CONTRIBUTING.md`,
  `TESTING.md`, `SECURITY.md`, `ROADMAP.md`, `REVIEW.md`,
  `THIRD-PARTY-NOTICES.md`
- `.github/*.md`, `.github/ISSUE_TEMPLATE/*.md`

The exclusions are deliberate. `docs/demos/*.json` are demo recipes read by
the video and manifest tests. `app/kernel/interchange/demos/**/*.md` are
demo content read by interchange tests. `fuzz/corpus/*.md` are fuzz inputs.
Treating them as docs would skip the jobs that validate them.

The top-level names match only files at the repository root: `README*` does
not cover a `README-runner/` directory and `AGENTS.md` does not cover
`AGENTS.md.bak`. The `docs/` and `.github/` entries are path patterns.

## Approaches considered

- **A: only fix the E2E resolver.** Add Markdown to the inert set. Small and
  safe, but saves only the E2E matrix; the Python, frontend, build and video
  jobs still run.
- **B: a docs-only signal plus job skips.** The `changes` job reports
  `docs_only`; heavy jobs skip; `ci-required` accepts those skips only when
  the flag is true. Chosen.
- **C: split the workflows and path-filter the heavy ones.** Cleanest
  long-term separation, but a larger restructure with the pending-check trap
  for required contexts. Rejected for this change.

## Decided behavior

- `scripts/affected.py` owns the docs classification. `docs_only(paths)`
  answers the CI question; `resolve()` uses the same allowlist so docs owe
  no E2E suite. A new `--docs-only` CLI mode prints `true` or `false` and
  fails closed.
- The `changes` job adds `docs_only` to its outputs. It asks
  `affected.py --docs-only` only on pull requests that are not release PRs;
  push and dispatch report `false`.
- A docs-only pull request skips `tests`, `frontend`, `build`, `video-check`,
  `workflow-lint`, `dependency-review` and `e2e-suites`. `sonar` follows
  through its `needs`.
- `lint-types` still runs. It carries `check-generated`, `gitleaks` and, for
  docs-only, a new `just test-docs` gate. It skips `just lint` and
  `just typecheck`, which a prose-only change cannot need.
- `just test-docs` runs `scripts/tests/test_doc_paths.py`,
  `app/kernel/tests/test_screenshot_assets.py` and
  `app/kernel/tests/test_feature_inventory.py` without the database
  (`--noconftest`). The gate is verified with a closed `NARRE_TEST_DATABASE_URL`
  (139 passed), so the DB-less `lint-types` job is proven, not assumed.
  `test_doc_paths.py` explicitly covers the top-level docs.
- `ci-required` treats a skipped heavy job as legitimate only when
  `docs_only` is true. It requires `lint-types` to succeed, requires
  `capabilities` to be `[]`, and reddens when a docs-only flag disagrees with
  the resolver.
- CodeQL stays on every pull request. It is advisory and intentionally
  unfiltered for Scorecard's SAST check.

## Risks and mitigations

- **A demo or fuzz Markdown file is classified as docs.** The allowlist is
  explicit and excludes the data directories; tests pin the difference.
- **An unreadable base skips a gate.** `--docs-only` prints `false` when the
  range cannot be read; the heavy jobs run.
- **A resolver bug hides behind the flag.** `ci-required` cross-checks
  `docs_only=true` against `capabilities=[]` and against `e2e-suites=skipped`.
- **A required check silently disappears.** No workflow is path-filtered and
  no required context is added or removed; the aggregator stays always-on.
