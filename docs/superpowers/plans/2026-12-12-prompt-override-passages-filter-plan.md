# Prompt override filtered passages_section — plan

Issue #1326. Design: docs/superpowers/specs/2026-12-12-prompt-override-passages-filter-design.md
Lane A on reroute ruling (see .superpowers/sdd/issue-1326/progress.md). BASE 69af3eb91.

## Global constraints

- Helper: verbatim -> len(value); else non-empty stripped value in text -> len(stripped); else 0; verbatim precedence, counted once.
- Refusal error text unchanged; empty-passages guard preserved; only verbatim/whitespace-trimmed placement accepted.
- No commit before the whole-branch review is green; no --no-verify, no force push.
- Commits carry Assisted-by trailer with the committing model; the fix commit carries a real User-visible line and Closes #1326 in its body.

## Tasks

### Task 1 — placement seam (done, tree A)

Shared helper in app/capabilities/writing/prompts.py used by the refusal check and _rendered_sections; integration tests for trimmed passages acceptance and trimmed-section frame measurement. Independent review: spec compliant, quality good.

Gate evidence: just test-file app/capabilities/writing/tests/test_continuation.py; just test-file app/capabilities/writing/tests/test_prompts_writing.py; just check.

### Task 2 — review fix round (F2, F3)

F2: helper docstring wording — transforms that do not preserve the stripped value are no placement. F3: pinning test that passages_section|upper still refuses with the unchanged error.

Gate evidence: the covering continuation test file; just check.

### Task 3 — E2E leg (Lane A)

In app/capabilities/writing/e2e/test_continuation_e2e.py add a real-stack leg: saved override placing passages_section|trim with an attached passage renders the continuation with the passage placed; saved override omitting passages_section with an attached passage surfaces prompt-refused. Watch it fail on the unfixed production file, then pass.

Gate evidence: just test-e2e-file app/capabilities/writing/e2e/test_continuation_e2e.py (new test selection); just check.

### Task 4 — whole-branch review, gates, commits

Independent whole-branch review against main; address findings; run just check, both integration test files, the E2E file selection; commit docs and fix (docs chore(docs), fix with User-visible line, Closes #1326, Assisted-by trailer); remove status:in-progress on merge per issue workflow; stop before merging for owner.
