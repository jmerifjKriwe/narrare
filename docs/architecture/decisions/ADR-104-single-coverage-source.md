# ADR-104 — SonarCloud is the single coverage source

> **Status:** ✅ Accepted
> **Date:** 2026-11-29
> **Deciders:** Product owner
> **Supersedes:** — (updates the reporting surface, not a prior ADR)

---

## Context

Coverage is a diagnostic the owner considers important; it must be a whole
truth, not a partial one. The repo reported two partial truths. Codecov received
only `coverage.xml` from pytest, on `main` pushes only: its number included
`scripts/**` (7k LOC of maintained tooling) and the test modules themselves,
which execute at 100 %, while TypeScript coverage never reached it at all. Its
PR features — comments, patch coverage, line annotations — were disabled by the
main-push guard, and `codecov.yml` set both statuses `informational: true`.
SonarCloud imported both reports and checked `new_coverage >= 80` on new code,
but `sonar-project.properties:14-40` excluded `scripts/**`, tests and generated
files from analysis, so tooling changes were invisible to that gate.

Codecov's genuinely distinct capabilities — flags, carryforward, components,
project checks and flaky-test detection — are not in its free OSS tier; both
services are free for this public repository. For a repo whose CI always
produces both reports, carryforward solves a problem it does not have. The full
design is
[`2026-11-29-coverage-reporting-consolidation-design.md`](../../superpowers/specs/2026-11-29-coverage-reporting-consolidation-design.md);
the implementation is
[`2026-11-29-coverage-reporting-consolidation.md`](../../superpowers/plans/2026-11-29-coverage-reporting-consolidation.md).

---

## Decision Drivers

- Coverage must describe all maintained code honestly, including developer
  tooling and both languages; hiding code to improve a percentage is rejected.
- Test modules must not count as 100 %-covered production source.
- A second reporting service must earn its keep with a capability the first
  cannot provide; duplication of a badge and a trend is not enough.
- No new required gate: `TESTING.md:16` says coverage is a diagnostic, not a
  goal, and the Sonar quality-gate check stays non-required.
- The monthly tool-pin check and the live GitHub map must stay truthful.

> **Amendment (2026-12-31):** the Sonar quality gate became required through
> `ci-required`, superseding this ADR's non-required statements.

---

## Options Considered

### Option A — SonarCloud alone, full scope (chosen)

Analyse `scripts/**` as product code, exclude its tests and local files, omit
test modules from the coverage report, consume both language reports in
SonarCloud, add its badge to the README, remove Codecov entirely.

**Pros:** one complete picture; one token and one upload path; the existing
`new_coverage` gate covers tooling too; no paid tier needed.

**Cons:** every tooling change can now trip the 80 % new-code condition; new
code-smell findings may appear in `scripts/**`; the reported percentage falls
when test modules stop counting.

### Option B — SonarCloud alone, narrow tooling scope

Include only generators and gates; leave one-offs such as `stitch_download.py`,
`side_by_side.py` and `screenshots.py` outside the analysed scope.

**Pros:** less gate friction.

**Cons:** a second scope list to maintain and an explicit carve-out from the
whole-truth goal. Rejected.

### Option C — Keep both services, align scopes

Codecov as the overall badge, SonarCloud as the gate.

**Pros:** preserves both dashboards.

**Cons:** no new information; two tokens, two upload paths, two dashboards and
a dead PR-comment configuration. Rejected.

---

## Decision

**We choose Option A.** SonarCloud is the only coverage reporter. `scripts/**`
is in its analysed scope; `scripts/tests/**` and `scripts/local/**` stay
excluded; pytest-cov keeps `source = ["app", "scripts"]` and omits test modules
from the report. The README shows the SonarCloud coverage badge. Codecov
uploads, token, config file and the JUnit report they alone consumed are
removed; the quality gate is not made required.

---

## Rationale

The distinguishing question was whether Codecov adds a capability SonarCloud
cannot provide. Its unique coverage features are paid and solve a partial-upload
problem this CI does not have; its line annotations are deprecated upstream;
its PR features were already off. SonarCloud already imports both reports,
gates new code and can serve a badge. Consolidating removes two independent
configurations that could disagree about what "coverage" means — the exact
partial truth this decision set out to end. The lower number after omitting test
modules is the intended, honest effect, not a regression.

---

## Consequences

**Positive:**
- One source of truth for coverage in a public repository, free on both sides.
- Tooling changes are measured and gated like product code.
- The README badge and the analysed scope cannot drift apart.

**Negative / Tradeoffs:**
- Changes to `scripts/screenshots.py` or a generator can fail the new-code gate.
- New issue findings in `scripts/**` are possible; the existing SAST/secrets
  ignores remain.
- The overall percentage drops once test modules stop counting as source.

**Constraints introduced:**
- Every future coverage reporter must import both `coverage.xml` and
  `web/coverage/lcov.info`; a PR report read as 0.0 fails the quality gate.
- `scripts/tests/**` and `scripts/local/**` must stay out of main-code analysis.

---

## Implementation Notes

- `sonar-project.properties` — `scripts/**` removed from `sonar.exclusions`;
  `scripts/tests/**`, `scripts/local/**`, `app/**/test_*.py` and
  `**/conftest.py` added; both report paths unchanged. Beside-source tests
  and conftest files are deliberately outside Sonar analysis, not reclassified
  as tests.
- `pyproject.toml` — `[tool.coverage.report] omit = ["**/tests/**", "**/test_*.py", "**/conftest.py"]`.
- `scripts/tests/test_coverage_scope.py` — regression test for those invariants.
- `.github/workflows/_test.yml`, `ci.yml` — Codecov upload steps and token
  plumbing removed; the `backend-coverage` artifact stays for the Sonar scan.
- `scripts/check_pins.py`, `app/kernel/tests/test_check_pins.py`, `pins.yml` —
  the Codecov CLI pin and its documentation removed.
- `justfile` — `test-cov` no longer writes `junit.xml`.
- `README.md`, `.bestpractices.json`, `docs/architecture/github.md` — badge and
  live descriptions updated.
- GitHub settings outside the repo: remove `codecov` from `allowed_actions` and
  delete the `CODECOV_TOKEN` secret.

**ADR status:** ✅ Accepted — the decision is in force.

---

## Review Trigger

- When Codecov gains a free capability SonarCloud genuinely lacks, or SonarCloud
  loses the badge or PR coverage for this repository.
- When the new-code gate on tooling proves too noisy in practice — measured by
  repeated failures on one-off maintenance scripts, not by discomfort.
