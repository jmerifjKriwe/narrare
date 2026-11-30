# Coverage Reporting Consolidation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make SonarCloud the single, complete coverage reporter — Python and TypeScript, including `scripts/` — and remove Codecov from code, CI and docs.

**Architecture:** Coverage is measured by pytest-cov/V8 into `coverage.xml` and `web/coverage/lcov.info`, uploaded as CI artifacts and imported by the SonarCloud scan. The analysis scope includes tooling but excludes test modules; the quality gate stays informational. No new gate or E2E leg.

**Tech Stack:** Python 3.14, pytest-cov/coverage.py, Vitest V8, SonarCloud, GitHub Actions, TOML/properties config.

**Spec:** [`../specs/2026-11-29-coverage-reporting-consolidation-design.md`](../specs/2026-11-29-coverage-reporting-consolidation-design.md)

## Global Constraints

- `TESTING.md:16`: "No coverage percentage target. Coverage is a diagnostic, not a goal." The reported number may fall; do not tune it upward.
- `pyproject.toml:159`: `source = ["app", "scripts"]` stays. Removing `scripts/` from measurement is explicitly rejected.
- `sonar-project.properties:51,71,73`: `sonar.sources=.` and both report paths stay. `just test-frontend-cov` and `scripts/sonar_lcov.py` stay.
- No new gate in `just check` or CI; the SonarCloud quality gate stays non-required.
- Actions stay SHA-pinned with the release named in a trailing comment.
- No E2E work: no screen, route or runtime surface changes.
- Historical records (`CHANGELOG.md`, `docs/superpowers/{specs,plans,reports}/**`, `docs/archive/**`) are not edited. Live docs are.

## Review Focus

- A test module counted as production source inflates the number → Task 1's `test_test_modules_are_not_coverage_source` and `test_tooling_is_in_sonar_scope`.
- A hardcoded pin count of two breaks the monthly pin check after the upload steps disappear → Task 2's `test_reads_every_pin_from_the_tree` plus `python3 scripts/check_pins.py --tree`.
- Deleting the Codecov block takes the `backend-coverage` artifact with it, blinding the Sonar scan → Task 2's `test_no_codecov_upload_and_sonar_artifact_stays` plus actionlint.
- A malformed workflow after step deletion reddens the blocking `workflow-lint` job → Task 2's actionlint and zizmor commands.
- Live docs keep advertising a service that no longer receives data → Task 3's `grep` over live files.

---

### Task 1: Whole-truth coverage scope

**Files:**
- Modify: `sonar-project.properties:9-13,33`
- Modify: `pyproject.toml:162-170`
- Create: `scripts/tests/test_coverage_scope.py`

**Interfaces:**
- Consumes: the two config files verbatim.
- Produces: `coverage.xml` that lists `scripts/*.py` and no `test_*.py` or `tests/` files; a Sonar scope that includes tooling and excludes its tests and local files. Task 3 asserts these invariants in CI-adjacent docs only; no code depends on them.

- [ ] **Step 1: Write the failing config test**

Create `scripts/tests/test_coverage_scope.py`:

```python
"""Coverage is whole: tooling is measured, test modules are not."""

from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[2]


def _sonar_exclusions() -> list[str]:
    text = (ROOT / "sonar-project.properties").read_text(encoding="utf-8")
    block = text.split("sonar.exclusions=\\", 1)[1].split("\n\n", 1)[0]
    entries = (
        line.strip().removesuffix("\\").removesuffix(",").strip()
        for line in block.splitlines()
    )
    return [entry for entry in entries if entry]


def test_tooling_is_in_sonar_scope() -> None:
    exclusions = _sonar_exclusions()
    assert "scripts/**" not in exclusions
    assert {"scripts/tests/**", "scripts/local/**"} <= set(exclusions)


def test_test_modules_are_not_coverage_source() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    omit = config["tool"]["coverage"]["report"]["omit"]
    assert "**/tests/**" in omit
    assert "**/test_*.py" in omit
```

- [ ] **Step 2: Run it and see it fail**

Run: `just test-file scripts/tests/test_coverage_scope.py`
Expected: FAIL on `assert "scripts/**" not in exclusions`.

- [ ] **Step 3: Open the Sonar scope for tooling**

In `sonar-project.properties`, replace the single `  scripts/**,` entry at line 33 with:

```
  scripts/tests/**,\
  scripts/local/**,\
```

Rewrite the comment at lines 9-13 to say that documentation, generated/vendored artefacts and test/private files are excluded, while maintained tooling under `scripts/` is analysed as product code. Leave lines 75-97 (the SAST/secrets ignores) untouched.

- [ ] **Step 4: Omit test modules from coverage reporting**

In `pyproject.toml`, under `[tool.coverage.report]` (line 162), add:

```toml
omit = ["**/tests/**", "**/test_*.py"]
```

Leave `source = ["app", "scripts"]` unchanged.

- [ ] **Step 5: Run the test again**

Run: `just test-file scripts/tests/test_coverage_scope.py`
Expected: PASS (2 tests).

- [ ] **Step 6: Prove the report shape**

Run: `uv run pytest scripts/tests --cov --cov-branch --cov-report=xml -q`
Then: `grep -c 'filename="scripts/' coverage.xml` must be > 0, and `grep -c 'filename="[^"]*test_' coverage.xml` must be 0.

- [ ] **Step 7: Run the full coverage gate**

Run: `just test-cov` (dev services up).
Expected: PASS; `coverage.xml` regenerated with the same shape as step 6.

- [ ] **Step 8: Commit**

```bash
git add sonar-project.properties pyproject.toml scripts/tests/test_coverage_scope.py
git commit -m "chore(coverage): measure scripts and omit test modules" --trailer "Assisted-by: OpenCode (hy4-flash-free)"
```

### Task 2: Remove Codecov from CI and the pin checker

**Files:**
- Modify: `app/kernel/tests/test_check_pins.py:22-39,212-222`
- Modify: `scripts/check_pins.py:95-100`
- Modify: `.github/workflows/_test.yml:9-25,99-161` (keep `:137-149`)
- Modify: `.github/workflows/ci.yml:227-234,249-252`
- Modify: `justfile:99-102`
- Modify: `.github/workflows/pins.yml:4`
- Delete: `codecov.yml`

**Interfaces:**
- Consumes: Task 1's `scripts/tests/test_coverage_scope.py` (extend it).
- Produces: no Codecov reference in live CI files; `backend-coverage` artifact unchanged; `check_pins.py` reads five pins, not six.

- [ ] **Step 1: Write the failing expectations**

In `scripts/tests/test_coverage_scope.py`, add:

```python
def test_no_codecov_upload_and_sonar_artifact_stays() -> None:
    workflow = (ROOT / ".github/workflows/_test.yml").read_text(encoding="utf-8")
    assert "codecov/codecov-action" not in workflow
    assert "CODECOV_TOKEN" not in workflow
    assert "name: Upload coverage.xml artifact" in workflow
    assert not (ROOT / "codecov.yml").exists()
```

In `app/kernel/tests/test_check_pins.py::test_reads_every_pin_from_the_tree`, remove `"codecov-cli"` from the expected set (line 30) and its assertion (line 37). In the parametrization at line 216, replace `("v11.3.2", "11.3.2", False)` with `("2.0.0", "v2.0.0", False)`.

- [ ] **Step 2: Run the tests and see them fail**

Run: `just test-file scripts/tests/test_coverage_scope.py` and `just test-file app/kernel/tests/test_check_pins.py::test_reads_every_pin_from_the_tree`
Expected: both FAIL — the workflow still contains Codecov, and the pin-name assertion fails because `read_pins()` still returns `codecov-cli` alongside the five expected names.

- [ ] **Step 3: Remove the Codecov pin**

Delete the `Pin(name="codecov-cli", ...)` block at `scripts/check_pins.py:95-100`. Leave all other pins and `read_pins()` unchanged.

- [ ] **Step 4: Remove the Codecov steps and token plumbing**

In `.github/workflows/_test.yml`: delete the `secrets:` block (lines 20-25); edit the `coverage` input description (lines 11-16) to drop the Codecov sentence and say the report is staged for the caller's SonarCloud scan; replace the comments at lines 99-128 with a short note on the `!cancelled()` guard for the artifact; delete both Codecov upload steps (lines 129-136 and 150-161). Keep the `Upload coverage.xml artifact` step (lines 137-149) byte-for-byte.

In `.github/workflows/ci.yml`: remove the Codecov sentences from the comment at lines 227-234 and delete the `secrets:` block at lines 251-252.

In `justfile:102`, change the recipe body to `uv run pytest app scripts/tests --cov --cov-branch --cov-report=xml`; update the comment at lines 99-100 to drop "for the main-push report".

In `.github/workflows/pins.yml:4`, remove ", the Codecov CLI" from the comment.

Delete `codecov.yml`.

- [ ] **Step 5: Run the pin and config tests**

Run: `just test-file app/kernel/tests/test_check_pins.py` and `just test-file scripts/tests/test_coverage_scope.py`
Expected: PASS.

- [ ] **Step 6: Check the pins offline**

Run: `python3 scripts/check_pins.py --tree`
Expected: exit 0, five pin names, no `codecov-cli`.

- [ ] **Step 7: Validate the workflows exactly as CI does**

Run: `docker run --rm -v "$PWD:/repo:ro" -w /repo rhysd/actionlint@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667 -color # rhysd/actionlint:1.7.12`
Run: `zizmor .github/workflows .github/actions` (local 1.30.1 vs CI's 1.32.0 — treat any finding as real).
Expected: no findings.

- [ ] **Step 8: Commit**

```bash
git add -A .github/workflows/_test.yml .github/workflows/ci.yml .github/workflows/pins.yml justfile scripts/check_pins.py app/kernel/tests/test_check_pins.py scripts/tests/test_coverage_scope.py codecov.yml
git commit -m "ci: remove Codecov uploads and pin" --trailer "Assisted-by: OpenCode (hy4-flash-free)"
```

### Task 3: Badge, live docs and the decision record

**Files:**
- Modify: `README.md:15`
- Modify: `.bestpractices.json:109`
- Modify: `docs/architecture/github.md:3,59,135`
- Create: `docs/architecture/decisions/ADR-104-single-coverage-source.md`
- Modify: `docs/architecture/decisions/INDEX.md:8-13`
- Out of repo: GitHub `allowed_actions` allowlist and the `CODECOV_TOKEN` secret.

**Interfaces:**
- Consumes: the completed Task 1 and 2 state.
- Produces: a README badge backed by SonarCloud; no live doc claiming Codecov is active; ADR-104 linked from the index.

- [ ] **Step 1: Swap the badge**

Replace `README.md:15` with:

```markdown
[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=jmerifjKriwe_narrare&metric=coverage)](https://sonarcloud.io/summary/new_code?id=jmerifjKriwe_narrare)
```

- [ ] **Step 2: Correct the live submissions and map**

In `.bestpractices.json:109`, replace "coverage reported on Codecov" with "coverage reported on SonarCloud".
In `docs/architecture/github.md`: update the status date at line 3 to 2026-11-29; remove "the Codecov CLI," from line 59; remove "`codecov`, " from the allowlist at line 135.

- [ ] **Step 3: Write ADR-104**

Create `docs/architecture/decisions/ADR-104-single-coverage-source.md` following `_TEMPLATE.md`: **Status** ✅ Accepted, **Date** 2026-11-29, **Deciders** product owner, **Supersedes** —. Context: two partial coverage truths and Codecov's disabled/paid differentiators. Options: A full Sonar-only scope (chosen), B narrow tooling scope, C keep both services. Decision: SonarCloud is the single reporter; `scripts/**` is in scope; test modules are omitted from coverage; Codecov removed. Consequences: tooling changes can trip `new_coverage >= 80`; the reported number falls because test modules stop counting. Implementation notes: link the design doc and this plan; name the config files. Review trigger: when Codecov gains a free capability SonarCloud lacks, or when the tooling gate proves too noisy.

Add the new row above ADR-103 in `docs/architecture/decisions/INDEX.md`, with status ✅ and date 2026-11-29.

- [ ] **Step 4: Prove no live reference is left**

Run: `grep -RIn -i codecov README.md docs/architecture .bestpractices.json .github scripts justfile pyproject.toml sonar-project.properties`
Expected: no matches. Historical `docs/superpowers/**` and `CHANGELOG.md` are deliberately not searched.

- [ ] **Step 5: Remove the out-of-repo remnants**

In GitHub repository settings, remove `codecov` from the third-party action allowlist and delete the `CODECOV_TOKEN` secret. Expected: both gone; record the completion in the task report (this step has no local command).

- [ ] **Step 6: Commit**

```bash
git add README.md .bestpractices.json docs/architecture/github.md docs/architecture/decisions/ADR-104-single-coverage-source.md docs/architecture/decisions/INDEX.md
git commit -m "docs: report coverage on SonarCloud instead of Codecov" -m "User-visible: The README now shows a SonarCloud coverage badge." --trailer "Assisted-by: OpenCode (hy4-flash-free)"
```

## Final verification (after all three tasks)

- `just check` — lint and types.
- `just test-cov` — full Python suite with the new report shape.
- `just test-frontend-cov` — the LCOV report SonarCloud still consumes.
- `docker run --rm -v "$PWD:/repo:ro" -w /repo rhysd/actionlint@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667 -color # rhysd/actionlint:1.7.12` and `zizmor .github/workflows .github/actions`.
- Confirm on the next `main` push that the `sonar` job imports both artifacts and the README badge resolves to a number.
