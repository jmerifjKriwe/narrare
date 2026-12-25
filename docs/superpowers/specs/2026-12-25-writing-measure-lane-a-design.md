# Writing measurement — Lane A reroute design

**Finding:** 13 medium, Section D of the overall report plan (2026-12-18).
**Why Lane A:** The approved Lane B change (PR #1557) stayed within the 400-line
bound at 383 lines: a production metadata projection in
`SceneVersionRepository.list_for_scene`, its test, a maintainer measurement
script and its tests. SonarCloud's quality gate then failed on new-code coverage
(31.7%): the production line is 100% covered, but `scripts/measure_writing.py`
is analysed as product code and needs >=80% coverage. Reaching that needs a
substantial test suite for the measurement harness, crossing Lane B's cap.
Per AGENTS.md the finding is rerouted on a fresh branch from main (base
4759369b4) as Lane A instead of patching the lane boundary. PR #1557 is closed
unmerged with a reference to the replacement PR once that PR exists.

## Unchanged product behavior

- `SceneVersionRepository.list_for_scene` still defers `SceneVersion.text`;
  detail/diff/restore still load the body. The API, OpenAPI, schema, route and
  UI are unchanged. No new endpoint, schema, route or user-visible surface is
  introduced, so Lane A's new UI E2E leg does not apply; the existing writing
  E2E legs (shelf, editor, versions) remain the proof and must run green.
- The deterministic before/after measurement series and evidence from #1557
  remain the basis: 3 demo books + 10k/50k/100k synthetic books, cold + 5 warm,
  shelf/chapter switch/version list/typing with and without Zen; requests,
  bytes, loaded text fields, latency medians/spread; network values identical,
  repository-loaded version text fields/bytes drop to zero, content hash and
  observations/cursors unchanged. The measurement script stays byte-identical
  so its recorded script hash (`049f6e84...`) and raw runs retain provenance;
  the runs record #1557's original test-file hash (`4ee3255c...`), while the
  expanded test file has a different hash that does not affect the
  measurements. If a script change becomes unavoidable it must be minimal and
  the before/after series rerun with the final script hashes.

## Test additions (only new work beyond #1557)

Extend `scripts/tests/test_measure_writing.py` to exercise
`scripts/measure_writing.py` (the script itself remains the production surface
for coverage):
- Pure data/measurement helpers: word_band boundaries, structured_body exact
  words/paragraphs, text_fields nested JSON counting and UTF-8 bytes, digest
  stability, variant_dir refusal/validation, demo_raw_stats on bundled demos.
- Capture/settle: fake Playwright page/request/response doubles cover request
  tracking, response body reading, JSON field counting, API request rows,
  settle deadline/quiet/idle paths, wait_js argument forwarding.
- Flow/seed/measure orchestration without starting the stack: monkeypatched
  HTTP/helpers/page doubles cover seed_data, load_book_state, seed_versions,
  dataset_snapshot, repo_version_measures (fake engine/session/rows), open
  workspace, each run_flow branch (shelf, chapter switch, version list, typing
  with/without Zen), environment hashes, measure/main argument and refusal
  paths.
- Target: >=80% new-code coverage on the whole PR (production 100%, script
  >=80%); no duplicated blocks (Sonar new duplication <=3%); tests deterministic
  and fast, no network/browser/DB required.
- Red proof: before accepting the suite, temporarily mutate core measurement
  functions (e.g. mis-count text fields or digest) on a scratch copy, run the
  tests, save the failure log, restore the script byte-identically (same
  sha256) and rerun green.

## Acceptance

1. New PR from a fresh branch off current main carries #1557's production
   projection, measurement script, preserved measurement evidence and the
   expanded tests; #1557 is closed unmerged with a comment linking the new PR.
2. Tests cover >=80% of `scripts/measure_writing.py` and keep production new
   lines at 100%; SonarCloud Quality Gate passes (new coverage >=80%, new
   duplication <=3%).
3. Tests run 3x green, red-proof log recorded, `just lint`, `heavy-slot just
   check`, docs test if docs changed, and existing shelf/editor/versions E2E
   nodes green locally; full owed suites pass in PR CI.
4. Independent reviewer and whole-branch review approve; no new UI E2E is owed
   because no visible surface or endpoint was added.

## Non-goals

No change to scene overview, editor state, API/OpenAPI/schema, or production
behavior; no Sonar exclusion for the maintainer script; no merge/release.
