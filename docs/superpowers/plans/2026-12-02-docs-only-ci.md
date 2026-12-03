# Docs-only CI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Documentation-only PRs pass only the static docs gates and skip the heavy code, build and E2E jobs.

**Architecture:** `scripts/affected.py` gains an explicit docs allowlist and a `--docs-only` mode. The `changes` job passes on `docs_only`. `_lint.yml` runs the docs tests for docs-only and skips code lint/typecheck. `ci-required` accepts the heavy skips only when `docs_only == true`; otherwise a skip remains an error.

**Tech Stack:** GitHub Actions, Python 3.14, pytest, `just`, `scripts/affected.py`.

**Spec:** `docs/superpowers/specs/2026-12-02-docs-only-ci-design.md`

## Global Constraints

- Docs-only allowlist: `docs/` **without** `docs/demos/`, the top-level prose names (`README*` plus the exact `DOCS_TOP_LEVEL` names: `CHANGELOG.md`, `LICENSE`, `AGENTS.md`, `CONTRIBUTING.md`, `TESTING.md`, `SECURITY.md`, `ROADMAP.md`, `REVIEW.md`, `THIRD-PARTY-NOTICES.md`), `.github/*.md`, `.github/ISSUE_TEMPLATE/*.md`.
- Top-level docs match only files at the repository root: `README*` does not cover a `README-runner/` directory, `AGENTS.md` does not cover `AGENTS.md.bak`, `LICENSE` does not cover `LICENSES/app.py`.
- Demo and fuzz Markdown are **not** docs: `app/kernel/interchange/demos/**/*.md`, `fuzz/corpus/*.md`, `docs/demos/**`.
- `--docs-only` falls back to `false` on an unreadable diff (fail closed).
- Required checks stay `ci-required` and `release-gates-required`; no new required context is added.
- `CodeQL` stays unchanged on PRs.
- `just test-docs` runs without a database (`--noconftest`).
- Every commit ends with `Assisted-by: OpenCode (<model>)` via `git commit --trailer`.

## Review Focus

1. `docs/demos/*.json` and demo/fuzz Markdown must **not** become docs-only; otherwise `tests`/`video-check` drop away, and they read these files.
2. An unreadable base/diff case must never yield `docs_only=true`.
3. `docs_only=true` with `capabilities != []` must make `ci-required` red (the resolver and the flag contradict each other).
4. A skipped heavy job on a non-docs PR must stay red.
5. A docs-only PR must pass `lint-types`; a skip there must be red.

---

### Task 1: Docs classification in the resolver

**Files:**
- Modify: `scripts/affected.py`
- Test: `app/kernel/tests/test_affected.py`

**Interfaces:**
- `DOCS: tuple[str, ...]`
- `DOCS_TOP_LEVEL: frozenset[str]`
- `DOCS_EXCLUDE: tuple[str, ...]`
- `_is_docs(path: str) -> bool`
- `docs_only(paths: Sequence[str]) -> bool`
- CLI `--docs-only` prints `true` or `false`
- `resolve()` returns `[]` for docs-only

- [ ] **Step 1: Write failing tests**

In `app/kernel/tests/test_affected.py`, extend the import with `docs_only` and add:

```python
def test_docs_only_paths_owe_nothing():
    assert resolve([
        "docs/x.md", "README.md", "CHANGELOG.md", "LICENSE",
        "AGENTS.md", "CONTRIBUTING.md", "TESTING.md", "SECURITY.md",
        "ROADMAP.md", "REVIEW.md", "THIRD-PARTY-NOTICES.md",
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/ISSUE_TEMPLATE/bug_report.md",
    ]).capabilities == []


def test_demo_and_fuzz_markdown_are_not_docs():
    assert docs_only(["docs/demos/keep-the-plot-honest.json"]) is False
    assert docs_only([
        "app/kernel/interchange/demos/echoes-of-the-thornwall/"
        "chapters/01-the-compass-points.md"
    ]) is False
    assert docs_only(["fuzz/corpus/plain.md"]) is False
    assert resolve([
        "app/kernel/interchange/demos/echoes-of-the-thornwall/"
        "chapters/01-the-compass-points.md"
    ]).capabilities is None
    assert resolve(["fuzz/corpus/plain.md"]).capabilities is None


def test_docs_only_requires_every_path():
    assert docs_only(["docs/x.md"]) is True
    assert docs_only(["docs/x.md", "app/kernel/x.py"]) is False
    assert docs_only([]) is False


@pytest.mark.parametrize("path", ["README-runner/main.py", "LICENSES/app.py", "AGENTS.md.bak"])
def test_a_top_level_lookalike_is_not_docs(path: str):
    """A path prefix matched a directory and a backup file; neither is prose."""
    assert docs_only([path]) is False


@pytest.mark.parametrize("path", ["README.md", "LICENSE"])
def test_a_top_level_document_is_docs(path: str):
    assert docs_only([path]) is True


def test_docs_only_cli_true(repo_clean: Path):
    (repo_clean / "docs").mkdir(exist_ok=True)
    (repo_clean / "docs" / "x.md").write_text("x\n", encoding="utf-8")
    _git(repo_clean, "add", "-A")
    _git(repo_clean, "commit", "-m", "docs: add x")
    assert run(["--base", "narrare/main", "--docs-only"]).strip() == "true"


def test_docs_only_cli_false(repo: Path):
    assert run(["--base", "narrare/main", "--docs-only"]).strip() == "false"


def test_docs_only_cli_fails_closed_on_unreadable_base(repo_without_remote: Path):
    assert run(["--base", "no-such-ref", "--docs-only"]).strip() == "false"
```

- [ ] **Step 2: Run the tests and confirm the failure**

Run: `just test-file app/kernel/tests/test_affected.py -k "docs_only or demo_and_fuzz"`
Expected: FAIL, including `THIRD-PARTY-NOTICES.md is not recognized`.

- [ ] **Step 3: Implement the resolver**

In `scripts/affected.py`:

```python
DOCS: tuple[str, ...] = (
    "docs/",
    ".github/*.md",
    ".github/ISSUE_TEMPLATE/*.md",
)
DOCS_TOP_LEVEL: frozenset[str] = frozenset(
    {
        "CHANGELOG.md",
        "LICENSE",
        "AGENTS.md",
        "CONTRIBUTING.md",
        "TESTING.md",
        "SECURITY.md",
        "ROADMAP.md",
        "REVIEW.md",
        "THIRD-PARTY-NOTICES.md",
    }
)
DOCS_EXCLUDE: tuple[str, ...] = ("docs/demos/",)


def _is_docs(path: str) -> bool:
    if any(path.startswith(prefix) for prefix in DOCS_EXCLUDE):
        return False
    if "/" not in path:
        # Top-level prose is an exact name; a glob here matched a directory
        # whose name merely starts with README.
        return path.startswith("README") or path in DOCS_TOP_LEVEL
    return any(_matches(path, entry) for entry in DOCS)


def docs_only(paths: Sequence[str]) -> bool:
    return bool(paths) and all(_is_docs(path.removeprefix("./")) for path in paths)
```

The path patterns are `docs/`, `.github/*.md` and `.github/ISSUE_TEMPLATE/*.md`. Top-level prose is checked separately: a path with no `/` is a top-level file, so only `README*` variants and the exact `DOCS_TOP_LEVEL` names count — `README-runner/main.py`, `AGENTS.md.bak` and `LICENSES/app.py` stay code.

In `resolve()`, place the docs check **before** `_is_harness`, `TOOLING`, `SHARED` and capability: docs paths land in `inert`. A mixed change of docs and code stays code.

In `_build_parser()`, add `--docs-only` to the `output` group. In `main()`, handle it before capability discovery:

```python
if args.docs_only:
    if args.all or args.none:
        print("false")
        return 0
    base = args.base or default_base()
    paths = changed(base, worktree=bool(args.worktree))
    print("true" if paths is not None and docs_only(paths) else "false")
    return 0
```

- [ ] **Step 4: Run the tests green**

Run: `just test-file app/kernel/tests/test_affected.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/affected.py app/kernel/tests/test_affected.py
git commit --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)" \
  -m "chore(ci): teach the affected resolver which paths are documentation"
```

---

### Task 2: `changes` job outputs `docs_only`

**Files:**
- Modify: `.github/workflows/ci.yml`
- Test: `app/kernel/tests/test_ci_contracts.py`

**Interfaces:**
- `changes.outputs.docs_only` is `true` or `false`
- The probe runs only when `EVENT=pull_request` and `RELEASE_PR != true`
- The `resolve` step writes `docs_only=...` to `GITHUB_OUTPUT`

- [ ] **Step 1: Write failing contract tests**

Extend `_run_changes_step` with `event: str = "push"` and `release_pr: str = "false"`, and set `EVENT=event`, `RELEASE_PR=release_pr`. Adjust the push test to the new output:

```python
assert output == "capabilities=[]\ndocs_only=false\n"
```

New tests:

```python
def test_the_changes_step_marks_a_docs_only_pull_request(tmp_path: Path):
    resolver = (
        "import sys\n"
        "print('true' if '--docs-only' in sys.argv else '[]')\n"
    )
    completed, output = _run_changes_step(tmp_path, resolver, event="pull_request")
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "capabilities=[]" in output
    assert "docs_only=true" in output


def test_the_changes_step_marks_a_code_pull_request(tmp_path: Path):
    resolver = (
        "import sys\n"
        "print('false' if '--docs-only' in sys.argv else '[]')\n"
    )
    completed, output = _run_changes_step(tmp_path, resolver, event="pull_request")
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "docs_only=false" in output


def test_the_changes_step_never_probes_a_release_pr_for_docs_only(tmp_path: Path):
    resolver = "import sys\nprint('true' if '--docs-only' in sys.argv else '[]')\n"
    completed, output = _run_changes_step(
        tmp_path, resolver, event="pull_request", release_pr="true"
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert output == "capabilities=[]\ndocs_only=false\n"
```

- [ ] **Step 2: Run the tests and confirm the failure**

Run: `just test-file app/kernel/tests/test_ci_contracts.py -k "changes_step"`
Expected: FAIL because `docs_only` is missing.

- [ ] **Step 3: Adjust `ci.yml`**

Extend `changes.outputs`:

```yaml
outputs:
  capabilities: ${{ steps.resolve.outputs.capabilities }}
  release_pr: ${{ steps.release.outputs.release_pr }}
  docs_only: ${{ steps.resolve.outputs.docs_only }}
```

In the `resolve` step, after the capabilities output:

```bash
docs_only=false
if [ "$EVENT" = pull_request ] && [ "$RELEASE_PR" != true ]; then
  # $mode splits deliberately, as it does above.
  # shellcheck disable=SC2086
  if ! docs_only=$(python3 scripts/affected.py $mode --docs-only 2>/dev/null); then
    docs_only=false
  elif [ "$docs_only" != true ]; then
    docs_only=false
  fi
fi
echo "docs_only=$docs_only"
echo "docs_only=$docs_only" >> "$GITHUB_OUTPUT"
```

A release PR is not probed even when its diff is prose alone: otherwise `dependency-review` would drop away on exactly the PR that changes dependencies. A push owes nothing and a dispatch is a sweep, so both report `false`. The probe fails closed: a resolver error or an answer other than an explicit `true` stays `false`.

- [ ] **Step 4: Run the tests green**

Run: `just test-file app/kernel/tests/test_ci_contracts.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/ci.yml app/kernel/tests/test_ci_contracts.py
git commit --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)" \
  -m "chore(ci): report docs-only changes from the changes job"
```

---

### Task 3: Database-free docs gate

**Files:**
- Modify: `justfile`
- Modify: `scripts/tests/test_doc_paths.py`

**Interfaces:**
- `just test-docs` runs the three documentation test files without a DB; `--noconftest`
  keeps the DB-loading `app/kernel/tests/conftest.py` out
- `EXPLICIT` covers the top-level docs; `GLOBS` covers `docs/features/*.md`

- [ ] **Step 1: Add the `just test-docs` recipe**

```make
# Documentation gates: relative links, documented trees, screenshot README links,
# the feature inventory. No database: --noconftest keeps the DB-bearing
# app/kernel/tests/conftest.py out — these file-only tests need no fixtures.
test-docs:
    uv run pytest --noconftest scripts/tests/test_doc_paths.py app/kernel/tests/test_screenshot_assets.py app/kernel/tests/test_feature_inventory.py -q
```

- [ ] **Step 2: Extend `EXPLICIT` and `GLOBS`**

In `scripts/tests/test_doc_paths.py`:

```python
EXPLICIT = (
    "README.md",
    "CONTRIBUTING.md",
    "TESTING.md",
    "AGENTS.md",
    "SECURITY.md",
    "ROADMAP.md",
    "REVIEW.md",
    "THIRD-PARTY-NOTICES.md",
    "CHANGELOG.md",
    SPEC.as_posix(),
    "docs/superpowers/follow-ups.md",
)
```

Extend `GLOBS`:

```python
GLOBS = (
    "docs/_shared/*.md",
    "docs/architecture/**/*.md",
    "docs/features/*.md",
    "docs/user/*.md",
)
```

- [ ] **Step 3: Run the docs gate**

Run: `just test-docs`
Expected: PASS, all parametrized docs tests green.

- [ ] **Step 4: Commit**

```bash
git add justfile scripts/tests/test_doc_paths.py
git commit --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)" \
  -m "chore(ci): add a database-free documentation gate"
```

---

### Task 4: Docs-only jobs and aggregator

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `.github/workflows/_lint.yml`
- Test: `app/kernel/tests/test_ci_contracts.py`

**Interfaces:**
- `_lint.yml` input: `docs_only: boolean` (default `false`)
- `ci-required` env: `DOCS_ONLY`
- Docs-only skip set: `tests`, `frontend`, `build`, `video-check`, `workflow-lint`, `dependency-review`, `e2e-suites`
- Docs-only requirement: `lint-types=success`, `capabilities=[]`, every skip job `skipped`

- [ ] **Step 1: Write failing tests**

Extend `_run_ci_required` with `docs_only`, `lint_types`, `tests`, `frontend`, `build`, `video_check`, `workflow_lint` parameters (defaults such that existing tests stay unchanged). Helper for docs-only cases:

```python
def _docs_only(**overrides: str) -> dict[str, str]:
    values = {
        "docs_only": "true",
        "lint_types": "success",
        "tests": "skipped",
        "frontend": "skipped",
        "build": "skipped",
        "video_check": "skipped",
        "workflow_lint": "skipped",
        "dependency_review": "skipped",
        "capabilities": "[]",
        "suites": "skipped",
    }
    values.update(overrides)
    return values
```

Tests:

```python
def test_docs_only_accepts_the_heavy_skips():
    completed = _run_ci_required(**_docs_only())
    assert completed.returncode == 0, completed.stdout


@pytest.mark.parametrize(
    "gate",
    [
        "tests",
        "frontend",
        "build",
        "video_check",
        "workflow_lint",
        "dependency_review",
        "suites",
    ],
)
def test_docs_only_requires_every_heavy_gate_skipped(gate: str):
    """A heavy gate that ran on a docs-only PR is a broken handoff, not a pass."""
    completed = _run_ci_required(**_docs_only(**{gate: "success"}))
    assert completed.returncode == 1, completed.stdout
    assert f"{gate.replace('_', '-')}=success" in completed.stdout


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"lint_types": "skipped"}, "lint-types=skipped"),
        ({"capabilities": "['chat']"}, "capabilities=['chat']"),
        ({"docs_only": ""}, "no docs_only"),
    ],
)
def test_docs_only_rejects_a_broken_handoff(overrides, message):
    completed = _run_ci_required(**_docs_only(**overrides))
    assert completed.returncode == 1
    assert message in completed.stdout


def test_a_non_docs_pr_cannot_skip_a_heavy_job():
    completed = _run_ci_required(docs_only="false", tests="skipped")
    assert completed.returncode == 1
```

Static tests:

```python
def test_the_heavy_jobs_skip_only_for_docs_only():
    workflow = _load_yaml(CI)
    for job in ("tests", "frontend", "build", "video-check", "workflow-lint"):
        assert "needs.changes.outputs.docs_only != 'true'" in str(
            workflow["jobs"][job]["if"]
        )
    assert "needs.changes.outputs.docs_only != 'true'" in str(
        workflow["jobs"]["e2e-suites"]["if"]
    )
    assert "needs.changes.outputs.docs_only != 'true'" in str(
        workflow["jobs"]["dependency-review"]["if"]
    )


def test_the_lint_job_runs_the_docs_gate_only_for_docs_only():
    lint = _load_yaml(WORKFLOWS / "_lint.yml")["jobs"]["lint-types"]
    by_run = {str(step.get("run")): step for step in _steps(lint) if step.get("run")}
    assert "inputs.docs_only" in str(by_run["just lint"]["if"])
    assert "inputs.docs_only" in str(by_run["just typecheck"]["if"])
    assert "inputs.docs_only" in str(by_run["just test-docs"]["if"])
```

- [ ] **Step 2: Run the tests and confirm the failure**

Run: `just test-file app/kernel/tests/test_ci_contracts.py -k "docs_only or heavy_jobs or lint_job"`
Expected: FAIL.

- [ ] **Step 3: Adjust `_lint.yml`**

Add the input:

```yaml
docs_only:
  description: >-
    Only documentation changed: skip code lint and typecheck, run the docs gate.
  type: boolean
  required: false
  default: false
```

Steps:

```yaml
- run: just lint
  if: ${{ !inputs.docs_only }}
- run: just typecheck
  if: ${{ !inputs.docs_only }}
- name: Docs gate
  if: ${{ inputs.docs_only }}
  run: just test-docs
```

`check-generated` and `gitleaks` stay unchanged.

- [ ] **Step 4: Adjust `ci.yml`**

`lint-types` call:

```yaml
with:
  python-version: "3.14"
  pnpm-version: "11.5.2"
  just-version: "1.58.0"
  docs_only: ${{ needs.changes.outputs.docs_only == 'true' }}
```

`tests`, `frontend`, `build`, `video-check`, `workflow-lint`:

```yaml
if: >-
  needs.changes.outputs.release_pr != 'true'
  && needs.changes.outputs.docs_only != 'true'
```

`e2e-suites` additionally:

```yaml
if: >-
  needs.changes.outputs.release_pr != 'true'
  && needs.changes.outputs.docs_only != 'true'
  && needs.changes.outputs.capabilities != '[]'
  && needs.changes.outputs.capabilities != ''
```

`dependency-review`:

```yaml
needs: changes
if: >-
  github.event_name == 'pull_request'
  && needs.changes.outputs.docs_only != 'true'
```

Add the `ci-required` env:

```yaml
DOCS_ONLY: ${{ needs.changes.outputs.docs_only }}
```

Add to the initial check:

```bash
elif [ -z "$DOCS_ONLY" ]; then
  echo "::error::changes succeeded but handed over no docs_only; broken, not false"
  note "changes.docs_only=(empty)"
fi
```

Insert after the release branch:

```bash
if [ "$DOCS_ONLY" = true ]; then
  if [ "$LINT_TYPES" != success ]; then
    echo "::error::lint-types ended $LINT_TYPES; docs-only owes the static checks"
    note "lint-types=$LINT_TYPES"
  fi
  for gate in "tests=$TESTS" "frontend=$FRONTEND" "build=$BUILD" \
      "video-check=$VIDEO_CHECK" "workflow-lint=$WORKFLOW_LINT" \
      "dependency-review=$DEPENDENCY_REVIEW" "e2e-suites=$SUITES"; do
    result=${gate#*=}
    [ "$result" = skipped ] || note "$gate (docs-only owes a skip)"
  done
  if [ "$CAPABILITIES" != '[]' ]; then
    note "capabilities=$CAPABILITIES (docs-only must owe no suite)"
  fi
  if [ -n "$red" ]; then
    echo "::error::ci-required red; not at success: $red"
    exit 1
  fi
  echo "::notice::docs-only change; heavy gates skipped, static checks green"
  exit 0
fi
```

- [ ] **Step 5: Run the focused tests green**

Run:

```bash
just test-file app/kernel/tests/test_ci_contracts.py
just test-file app/kernel/tests/test_affected.py
just test-docs
just check
```

Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add .github/workflows/ci.yml .github/workflows/_lint.yml \
  app/kernel/tests/test_ci_contracts.py
git commit --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)" \
  -m "chore(ci): skip heavy jobs for docs-only pull requests"
```
