# Coverage reporting consolidation: SonarCloud as the single source

> **Date:** 2026-11-29
> **Owner decision:** `scripts/**` is inside the analysed scope; Codecov is removed.
> **Status:** Accepted in conversation; implementation follows
> [`../plans/2026-11-29-coverage-reporting-consolidation.md`](../plans/2026-11-29-coverage-reporting-consolidation.md).

## Intent and why

Coverage is a diagnostic the owner considers important; it must be a whole truth,
not a partial one. The repo currently reports two partial truths: Codecov shows a
Python-only number that includes tooling and the test modules themselves, while
SonarCloud imports both languages but excludes `scripts/**` from analysis and only
checks new code. Codecov's differentiating features (flags, carryforward, patch
comments) are either disabled here — its uploads are main-push only — or paid.
SonarCloud can show a badge, imports both reports and already gates new code. Two
services therefore add configuration and drift without adding information.

## Goals

- One complete, honest coverage source: SonarCloud, with Python and TypeScript and
  all maintained tooling under `scripts/`.
- A coverage badge in the README backed by that source.
- Test modules stop counting as 100 %-covered production source.
- No new gate in `just check` or CI; the quality gate stays non-required, as today.

## Non-goals / anti-goals

- No new E2E leg: no screen, route or runtime surface changes.
- No change to the 80 % new-code threshold, no required GitHub check.
- No rewrite of historical specs, plans, reports or the changelog.
- No attempt to raise the reported percentage by omitting code.

## Constraints

- `TESTING.md:16`: "No coverage percentage target. Coverage is a diagnostic, not a
  goal." The number may go down; honesty wins.
- `pyproject.toml:159`: `source = ["app", "scripts"]` stays — dropping `scripts/`
  from measurement is explicitly rejected.
- `sonar-project.properties:51,71,73`: `sonar.sources=.`; both report paths stay.
- CI keeps producing `coverage.xml` and `web/coverage/lcov.info` as artifacts for
  the Sonar scan; `just test-frontend-cov` and `scripts/sonar_lcov.py` stay.
- Action pins remain SHA-pinned and named in comments in every workflow.

## Approaches considered

**A — Full scope (chosen).** Remove `scripts/**` from `sonar.exclusions`; exclude
`scripts/tests/**` and `scripts/local/**` explicitly so test and private files stay
out of main-code analysis. Add a coverage `omit` for test modules. Consolidate on SonarCloud, swap the badge,
remove all Codecov wiring. Cost: changes to tooling files now trigger the 80 %
new-code condition; one-off scripts may produce new code-smell issues. Accepted
knowingly — a narrower scope would reintroduce the partial truth being removed.

**B — Only load-bearing tooling.** Keep generators and gates in scope, leave
one-offs (`stitch_download.py`, `side_by_side.py`, `screenshots.py`) out. Less gate
friction, but a second scope list to maintain and an explicit carve-out from the
whole-truth goal. Rejected.

**C — Keep both services, align scopes.** Codecov as the overall badge, SonarCloud
as the gate. No new information, two tokens, two upload paths, two dashboards, and
a dead PR-comment configuration. Rejected.

## Decisions

1. `scripts/**` is analysed product tooling. `scripts/tests/**` and
   `scripts/local/**` are excluded; the existing SAST/secrets ignores stay.
2. Coverage measurement keeps `scripts` in `source` and omits test modules from
   the report. The reported number is allowed to fall.
3. SonarCloud is the only coverage reporter. Its coverage badge replaces the
   Codecov badge in `README.md`.
4. Codecov uploads, token plumbing, config file and the JUnit report they alone
   consumed are removed. The quality gate is not made required.
5. A short ADR records the decision; historical specs/plans/reports stay as the
   record of what they decided at the time.

## What is left to the builder

Exact edits, the config-gate test, the affected pin checks and the verification
commands are in the implementation plan.
