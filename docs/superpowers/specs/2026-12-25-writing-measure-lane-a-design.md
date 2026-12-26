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
  bytes, loaded text fields, latency medians/spread; repository-loaded version
  text fields/bytes drop to zero, content hash and observations/cursors
  unchanged. Review fixes changed only the maintainer measurement script: (a)
  synthetic scenes carry deterministic distinct per-scene prefixes while
  preserving exact word counts and paragraph structure, so chapter-switch waits
  prove the destination scene; (b) each flow cold-starts in one fresh browser
  context and reuses that same context/page for five warm repetitions; (c)
  workspace drain uses the request-counter settle before each capture window;
  and (d) a measurement whose workspace network does not drain before a capture
  window or at the end of a flow is refused (`DrainTimeoutError`, one stderr
  line, exit code 2, no `measurements.json`, no variant directory; commit
  3080e85d18). The final script hash is
  `0b048d05e8b96a8327f5bdb43a8fee063b99775e5713693e146521184954e6f8`, the
  test-file hash
  `4a682950a3adb77c8e47a80ddb865e8a4de42b21cfd47deee72a4c18211cba15`
  (43 tests, 98% coverage); the before/after pair was rerun with this final
  script after the fix. The selected pair is
  `.superpowers/sdd/lane7-13-la/remeasure3-run1/` (recorded in
  `.superpowers/sdd/lane7-13-la/remeasure3-evidence.md`): start load 1.47
  (before) and 4.26 (after, the one-minute average still decaying from the
  before run), no foreign test runner in either run, load 1.86 at the end;
  content hash
  `8e1756f4087367d464d91728f171425a0dfaf65edf9f316a193754d27e33400c`
  identical; API metrics identical; raw network metrics identical except 4
  bytes of shelf response volume lower after in every book and repetition, in
  responses outside the recorded API requests (cause not investigated); server
  version-list text 3 -> 0. Its worst median degradation is +21% = 1.25σ
  combined spread (dead-signal version list 78.3 -> 94.8 ms); max |z| is 1.58
  and the smallest ratio 0.86 (im-stillen-wald typing without Zen 523.4 ->
  449.7 ms), so every median shift stays within measurement spread.
  `remeasure2-run2/` is the superseded pair, measured with the pre-fix script
  (`c5f77312...` / `8ca80399...`). Other reruns (remeasure-contended/,
  remeasure2-run1/, remeasure2-run3/ and latest remeasure2/) are preserved as
  contaminated evidence and the systematic-offset latest run is not used.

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
