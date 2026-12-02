# Docs-only CI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reine Doku-PRs laufen nur noch durch die statischen Docs-Gates und überspringen die schweren Code-, Build- und E2E-Jobs.

**Architecture:** `scripts/affected.py` bekommt eine explizite Docs-Allowlist und einen `--docs-only`-Modus. Der `changes`-Job gibt `docs_only` weiter. `_lint.yml` führt bei Docs-only die Doku-Tests aus und überspringt Code-Lint/Typecheck. `ci-required` akzeptiert die schweren Skips nur bei `docs_only == true`; sonst bleibt ein Skip ein Fehler.

**Tech Stack:** GitHub Actions, Python 3.14, pytest, `just`, `scripts/affected.py`.

**Spec:** `docs/superpowers/specs/2026-12-02-docs-only-ci-design.md`

## Global Constraints

- Docs-only-Allowlist: `docs/` **ohne** `docs/demos/`, `README*`, `CHANGELOG.md`, `LICENSE`, `AGENTS.md`, `CONTRIBUTING.md`, `TESTING.md`, `SECURITY.md`, `ROADMAP.md`, `REVIEW.md`, `THIRD-PARTY-NOTICES.md`, `.github/*.md`, `.github/ISSUE_TEMPLATE/*.md`.
- Top-Level-Docs matchen nur Dateien auf Repo-Ebene: `README*` deckt kein `README-runner/`-Verzeichnis, `AGENTS.md` kein `AGENTS.md.bak`, `LICENSE` kein `LICENSES/app.py`.
- Demo- und Fuzz-Markdown sind **keine** Docs: `app/kernel/interchange/demos/**/*.md`, `fuzz/corpus/*.md`, `docs/demos/**`.
- `--docs-only` fällt bei unlesbarem Diff auf `false` zurück (fail closed).
- Required Checks bleiben `ci-required` und `release-gates-required`; es kommt kein neuer Required-Context hinzu.
- `CodeQL` bleibt auf PRs unverändert.
- `just test-docs` läuft ohne Datenbank (`--noconftest`).
- Jeder Commit endet mit `Assisted-by: OpenCode (<model>)` über `git commit --trailer`.

## Review Focus

1. `docs/demos/*.json` und Demo-/Fuzz-Markdown dürfen **nicht** docs-only werden; sonst fallen `tests`/`video-check` weg, die diese Dateien lesen.
2. Ein unlesbarer Base-/Diff-Fall darf niemals `docs_only=true` liefern.
3. `docs_only=true` mit `capabilities != []` muss `ci-required` rot machen (Resolver und Flag widersprechen sich).
4. Ein übersprungener schwerer Job bei einem Nicht-Docs-PR muss rot bleiben.
5. Ein Docs-only-PR muss `lint-types` bestehen; ein Skip dort muss rot sein.

---

### Task 1: Docs-Klassifikation im Resolver

**Files:**
- Modify: `scripts/affected.py`
- Test: `app/kernel/tests/test_affected.py`

**Interfaces:**
- `DOCS: tuple[str, ...]`
- `DOCS_EXCLUDE: tuple[str, ...]`
- `_is_docs(path: str) -> bool`
- `docs_only(paths: Sequence[str]) -> bool`
- CLI `--docs-only` prints `true` oder `false`
- `resolve()` liefert für Docs-only `[]`

- [ ] **Step 1: Failing Tests schreiben**

In `app/kernel/tests/test_affected.py` den Import um `docs_only` erweitern und ergänzen:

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

- [ ] **Step 2: Tests laufen lassen und Fehlschlag prüfen**

Run: `just test-file app/kernel/tests/test_affected.py -k "docs_only or demo_and_fuzz"`
Expected: FAIL, u. a. `THIRD-PARTY-NOTICES.md is not recognized`.

- [ ] **Step 3: Resolver implementieren**

In `scripts/affected.py`:

```python
DOCS: tuple[str, ...] = (
    "docs/",
    "README*",
    "CHANGELOG.md",
    "LICENSE",
    "AGENTS.md",
    "CONTRIBUTING.md",
    "TESTING.md",
    "SECURITY.md",
    "ROADMAP.md",
    "REVIEW.md",
    "THIRD-PARTY-NOTICES.md",
    ".github/*.md",
    ".github/ISSUE_TEMPLATE/*.md",
)
DOCS_EXCLUDE: tuple[str, ...] = ("docs/demos/",)


def _is_docs(path: str) -> bool:
    if any(path.startswith(prefix) for prefix in DOCS_EXCLUDE):
        return False
    return any(_matches(path, entry) for entry in DOCS)


def docs_only(paths: Sequence[str]) -> bool:
    return bool(paths) and all(_is_docs(path.removeprefix("./")) for path in paths)
```

In `resolve()` den Docs-Check **vor** `_is_harness`, `TOOLING`, `SHARED` und Capability einordnen: Docs-Pfade landen in `inert`. Ein gemischter Change aus Docs und Code bleibt Code.

In `_build_parser()` `--docs-only` in die `output`-Gruppe aufnehmen. In `main()` vor der Capability-Discovery behandeln:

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

- [ ] **Step 4: Tests grün laufen lassen**

Run: `just test-file app/kernel/tests/test_affected.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/affected.py app/kernel/tests/test_affected.py
git commit --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)" \
  -m "chore(ci): teach the affected resolver which paths are documentation"
```

---

### Task 2: `changes` job gibt `docs_only` aus

**Files:**
- Modify: `.github/workflows/ci.yml`
- Test: `app/kernel/tests/test_ci_contracts.py`

**Interfaces:**
- `changes.outputs.docs_only` ist `true` oder `false`
- Der `resolve`-Step schreibt `docs_only=...` nach `GITHUB_OUTPUT`

- [ ] **Step 1: Failing Contract-Tests schreiben**

`_run_changes_step` um `event: str = "push"` erweitern und `EVENT=event` setzen. Den Push-Test auf den neuen Output anpassen:

```python
assert output == "capabilities=[]\ndocs_only=false\n"
```

Neue Tests:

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
```

- [ ] **Step 2: Tests laufen lassen und Fehlschlag prüfen**

Run: `just test-file app/kernel/tests/test_ci_contracts.py -k "changes_step"`
Expected: FAIL, weil `docs_only` fehlt.

- [ ] **Step 3: `ci.yml` anpassen**

`changes.outputs` ergänzen:

```yaml
outputs:
  capabilities: ${{ steps.resolve.outputs.capabilities }}
  release_pr: ${{ steps.release.outputs.release_pr }}
  docs_only: ${{ steps.resolve.outputs.docs_only }}
```

Im `resolve`-Step nach dem Capabilities-Output:

```bash
docs_only=false
if [ "$EVENT" = pull_request ] && [ "$RELEASE_PR" != true ]; then
  docs_only=$(python3 scripts/affected.py $mode --docs-only 2>/dev/null || true)
  if [ "$docs_only" != true ]; then
    docs_only=false
  fi
fi
echo "docs_only=$docs_only"
echo "docs_only=$docs_only" >> "$GITHUB_OUTPUT"
```

Ein Release-PR wird nicht geprobt, auch wenn sein Diff nur Prosa ist: sonst
fiele `dependency-review` auf genau dem PR weg, der Abhängigkeiten ändert.

- [ ] **Step 4: Tests grün laufen lassen**

Run: `just test-file app/kernel/tests/test_ci_contracts.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/ci.yml app/kernel/tests/test_ci_contracts.py
git commit --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)" \
  -m "chore(ci): report docs-only changes from the changes job"
```

---

### Task 3: Datenbankfreies Docs-Gate

**Files:**
- Modify: `justfile`
- Modify: `scripts/tests/test_doc_paths.py`

**Interfaces:**
- `just test-docs` führt die drei Doku-Testdateien ohne DB aus; `--noconftest`
  hält das DB-ladende `app/kernel/tests/conftest.py` heraus
- `EXPLICIT` deckt die Top-Level-Docs ab; `GLOBS` deckt `docs/features/*.md` ab

- [ ] **Step 1: `just test-docs` Rezept ergänzen**

```make
# Documentation gates: relative links, documented trees, screenshot README links,
# the feature inventory. No database: --noconftest keeps the DB-bearing
# app/kernel/tests/conftest.py out — these file-only tests need no fixtures.
test-docs:
    uv run pytest --noconftest scripts/tests/test_doc_paths.py app/kernel/tests/test_screenshot_assets.py app/kernel/tests/test_feature_inventory.py -q
```

- [ ] **Step 2: `EXPLICIT` und `GLOBS` erweitern**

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

`GLOBS` ergänzen:

```python
GLOBS = (
    "docs/_shared/*.md",
    "docs/architecture/**/*.md",
    "docs/features/*.md",
    "docs/user/*.md",
)
```

- [ ] **Step 3: Docs-Gate laufen lassen**

Run: `just test-docs`
Expected: PASS, alle parametrisierten Doku-Tests grün.

- [ ] **Step 4: Commit**

```bash
git add justfile scripts/tests/test_doc_paths.py
git commit --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)" \
  -m "chore(ci): add a database-free documentation gate"
```

---

### Task 4: Docs-only-Jobs und Aggregator

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `.github/workflows/_lint.yml`
- Test: `app/kernel/tests/test_ci_contracts.py`

**Interfaces:**
- `_lint.yml` Input: `docs_only: boolean` (Default `false`)
- `ci-required` Env: `DOCS_ONLY`
- Docs-only-Skip-Menge: `tests`, `frontend`, `build`, `video-check`, `workflow-lint`, `dependency-review`, `e2e-suites`
- Docs-only-Pflicht: `lint-types=success`, `capabilities=[]`, alle Skip-Jobs `skipped`

- [ ] **Step 1: Failing Tests schreiben**

`_run_ci_required` um `docs_only`, `lint_types`, `tests`, `frontend`, `build`, `video_check`, `workflow_lint` Parameter erweitern (Defaults so, dass bestehende Tests unverändert bleiben). Helper für Docs-only-Fälle:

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
    ("overrides", "message"),
    [
        ({"tests": "success"}, "tests=success"),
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

Statische Tests:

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

- [ ] **Step 2: Tests laufen lassen und Fehlschlag prüfen**

Run: `just test-file app/kernel/tests/test_ci_contracts.py -k "docs_only or heavy_jobs or lint_job"`
Expected: FAIL.

- [ ] **Step 3: `_lint.yml` anpassen**

Input ergänzen:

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

`check-generated` und `gitleaks` bleiben unverändert.

- [ ] **Step 4: `ci.yml` anpassen**

`lint-types`-Call:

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

`e2e-suites` zusätzlich:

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

`ci-required` Env ergänzen:

```yaml
DOCS_ONLY: ${{ needs.changes.outputs.docs_only }}
```

Initialcheck ergänzen:

```bash
elif [ -z "$DOCS_ONLY" ]; then
  echo "::error::changes succeeded but handed over no docs_only; broken, not false"
  note "changes.docs_only=(empty)"
fi
```

Nach dem Release-Branch einfügen:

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

- [ ] **Step 5: Fokussierte Tests grün laufen lassen**

Run:

```bash
just test-file app/kernel/tests/test_ci_contracts.py
just test-file app/kernel/tests/test_affected.py
just test-docs
just check
```

Expected: alle PASS.

- [ ] **Step 6: Commit**

```bash
git add .github/workflows/ci.yml .github/workflows/_lint.yml \
  app/kernel/tests/test_ci_contracts.py
git commit --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)" \
  -m "chore(ci): skip heavy jobs for docs-only pull requests"
```
