# Writing measurement Lane A reroute — implementation plan

**Design:** docs/superpowers/specs/2026-12-25-writing-measure-lane-a-design.md
**Finding:** 13 medium, Section D (2026-12-18).
**Lane:** A (rerouted from Lane B #1557 per Lead decision 2026-12-25 because
the required script tests cross the 400-line cap; no new UI surface/endpoint,
so no new UI E2E leg). Implementer + fresh reviewer opencode-go/deepseek-v4.1-flash;
whole-branch review; then commit/push/PR, close #1557 with reference.

## Task 1 — Measurement script test suite and evidence

Base: fresh branch from main 4759369b4 carrying cherry-picked #1557 commit
(9d767c0cb) with production projection, script and measurement evidence.

Files: `scripts/tests/test_measure_writing.py` (expanded),
`scripts/measure_writing.py` only if a real defect requires a minimal fix
(then rerun both measurement variants and update evidence), this design/plan.

- [ ] Add red proof for core measurement logic: temporarily break a core
  function (e.g. text_fields or digest) on a scratch copy/mutation, run the new
  tests to see failure, save log, restore script byte-identically (verify
  the final script hash c5f77312...), and confirm tests green.
- [ ] Expand `scripts/tests/test_measure_writing.py` to cover all helper,
  capture, settle, seeding, dataset, repository, flow and measure/main paths
  with deterministic fakes/monkeypatching; no stack/browser/DB startup. Aim for
  margin above 80% on `scripts/measure_writing.py` with no duplicated blocks,
  and keep production new-line coverage 100%.
- [ ] Run the script tests 3x green, coverage report for the script >=80%
  (`--cov=scripts/measure_writing` or equivalent), `just lint`, `just
  test-docs` (design/plan added), existing shelf/editor/versions E2E nodes via
  `just test-e2e-local`, and `heavy-slot run "lane7-13-la" -- just check`;
  save logs under `.superpowers/sdd/lane7-13-la/`.
- [ ] Fresh reviewer verifies tests/coverage/red proof/evidence and that
  production projection, script hash and measurement data are unchanged; then
  whole-branch review.

## Landing

- [ ] After green reviews, commit tests/design/plan on the fresh branch (hooks,
  hidden type for tests/docs; trailer); push to narrare; open a new PR
  referencing #1557 and the Lane B reroute, with the measurement summary and
  coverage/red-proof evidence. Then close #1557 unmerged with a comment linking
  the new PR. Verify CI green, Sonar Quality Gate green (new coverage >=80%,
  duplication <=3%), 0 unresolved threads, 0 red checks, rollup SUCCESS; report
  head SHA. No merge/release/tag.
