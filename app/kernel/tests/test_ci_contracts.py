"""CI contracts the workflow surface promises to its callers.

Most assertions read the workflow definitions statically; the `changes` and
`ci-required` steps are also executed as bash scripts with stand-in inputs, so
their failure handling is covered as behavior rather than prose. Each contract
previously broke silently — a fork PR asking for a token it cannot receive, an
empty capability handoff expanding a matrix or drawing a second diagnosis, a
step id naming an output it no longer writes, a skipped matrix showing its
unexpanded template, and a Sonar checkout too shallow to tell an old smell
from a new one. The executed cases need `bash`; the resolver cases also
`python3`, and the nightly-guard cases `python3` and `jq`.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argv invocations of bash, no shell
import tarfile
from pathlib import Path
from typing import Any, cast

import pytest
import yaml  # pyright: ignore[reportMissingTypeStubs]

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
CI = WORKFLOWS / "ci.yml"
E2E = WORKFLOWS / "_e2e.yml"
SETUP = ROOT / ".github" / "actions" / "setup" / "action.yml"
# The action hardcodes this download path; helper-run scripts rewrite it to a
# test-owned tmp_path so parallel xdist workers do not overwrite each other.
ACTION_ARCHIVE_PATH = "/tmp/just.tar.gz"  # noqa: S108 — literal path being rewritten

STEP_OUTPUT_REFERENCE = re.compile(r"\$\{\{\s*steps\.([A-Za-z0-9_-]+)\.outputs\.")
MATRIX_NAME_EXPRESSION = re.compile(r"\$\{\{\s*matrix\.")


def _load_yaml(path: Path) -> dict[str, Any]:
    # BaseLoader keeps `on` a string key and every scalar a string, like the
    # release-pipeline tests: these assertions read text, not types.
    data: Any = yaml.load(
        path.read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,  # noqa: S506 — scalars, lists and maps only
    )
    assert isinstance(data, dict), f"{path.name} is not a mapping"
    return cast("dict[str, Any]", data)


@pytest.mark.parametrize("ready", ["ready", "unavailable"])
def test_pg17_refusal_waits_for_the_runtime_tcp_endpoint(tmp_path: Path, ready: str) -> None:
    workflow = _load_yaml(WORKFLOWS / "_container-gates.yml")
    steps = _steps(workflow["jobs"]["container-external"])
    step = next(
        entry["run"]
        for entry in steps
        if entry.get("name") == "A PostgreSQL 17 server is refused by name"
    )
    (tmp_path / "narrare-container-external").mkdir()
    fake_docker = """
docker() {
    case "$1 $2" in
        'run -d') return 0 ;;
        'exec ext-pg17')
            [[ "$*" == *"pg_isready -h ext-pg17 -p 5432"* ]] || return 1
            touch "$RUNNER_TEMP/tcp-probed"
            [[ "$AVAILABILITY" == ready ]] ;;
        'run --rm')
            touch "$RUNNER_TEMP/probe-ran"
            echo 'PostgreSQL 19 is required'
            return 1 ;;
        *) return 2 ;;
    esac
}
sleep() { :; }
"""
    bash = shutil.which("bash")
    assert bash is not None
    result = subprocess.run(  # noqa: S603 — fixed bash and a checked-in workflow step
        [bash, "-c", fake_docker + step],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "RUNNER_TEMP": str(tmp_path), "AVAILABILITY": ready},
    )
    assert (tmp_path / "tcp-probed").exists()
    if ready == "ready":
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "probe-ran").exists()
    else:
        assert result.returncode != 0
        assert "ext-pg17:5432" in result.stderr
        assert not (tmp_path / "probe-ran").exists()


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    steps: Any = job.get("steps", [])
    assert isinstance(steps, list), "steps is not a list"
    return cast("list[dict[str, Any]]", steps)


def _step_with_id(job: dict[str, Any], step_id: str) -> dict[str, Any]:
    for step in _steps(job):
        if step.get("id") == step_id:
            return step
    raise AssertionError(f"no step with id {step_id!r}")


def _job_strings(value: Any) -> list[str]:
    """Every string inside a job definition, nested maps and lists included."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        found: list[str] = []
        for item in cast("dict[str, Any]", value).values():
            found.extend(_job_strings(item))
        return found
    if isinstance(value, list):
        found = []
        for item in cast("list[Any]", value):
            found.extend(_job_strings(item))
        return found
    return []


def test_a_fork_pull_request_skips_sonar_before_the_empty_token_reaches_the_scan() -> None:
    """GitHub withholds secrets from fork PRs; the scan must not ask for them.

    `head.repo.fork != true` is deliberately not `== false`: on a push or a
    manual dispatch the `pull_request` payload is absent, the property is
    null, and the `!= true` form keeps the scan running there.
    """
    sonar = _load_yaml(CI)["jobs"]["sonar"]
    condition = str(sonar["if"])

    assert "github.event.pull_request.head.repo.fork != true" in condition
    assert "github.event.pull_request.user.login != 'dependabot[bot]'" in condition
    assert "needs.changes.outputs.release_pr != 'true'" in condition


def test_the_sonar_scan_checks_out_enough_history_to_classify_an_old_smell() -> None:
    """A shallow checkout makes a touched file's pre-existing smells new code."""
    sonar = _load_yaml(CI)["jobs"]["sonar"]
    checkout = next(
        step for step in _steps(sonar) if str(step.get("uses", "")).startswith("actions/checkout@")
    )

    assert checkout["with"]["fetch-depth"] == "0"


def test_an_empty_capability_handoff_leaves_the_matrix_skipped() -> None:
    """`fromJSON('')` dies; the matrix must not be asked to expand it."""
    workflow = _load_yaml(CI)
    e2e_suites = workflow["jobs"]["e2e-suites"]
    condition = str(e2e_suites["if"])

    assert "needs.changes.outputs.capabilities != '[]'" in condition
    assert "needs.changes.outputs.capabilities != ''" in condition
    assert "needs.changes.outputs.release_pr != 'true'" in condition


def test_the_capabilities_output_names_the_step_that_writes_it() -> None:
    """#468: the step id names what it produces; `suites` was the residue."""
    changes = _load_yaml(CI)["jobs"]["changes"]
    reference = str(changes["outputs"]["capabilities"])
    match = re.fullmatch(r"\$\{\{ steps\.([A-Za-z0-9_-]+)\.outputs\.capabilities \}\}", reference)
    assert match is not None, reference

    step = _step_with_id(changes, match.group(1))
    assert "capabilities=" in str(step.get("run", ""))
    assert match.group(1) == "resolve"


def test_every_step_output_reference_resolves_to_a_step_in_the_same_job() -> None:
    """A renamed or deleted step id must not leave a dangling output read."""
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = _load_yaml(path)
        jobs: Any = workflow.get("jobs", {})
        assert isinstance(jobs, dict), f"{path.name} has no jobs mapping"
        for job_id, job in cast("dict[str, Any]", jobs).items():
            assert isinstance(job, dict), f"{path.name}:{job_id} is not a mapping"
            known = {
                str(step["id"]) for step in _steps(cast("dict[str, Any]", job)) if step.get("id")
            }
            for text in _job_strings(job):
                for reference in STEP_OUTPUT_REFERENCE.findall(text):
                    assert reference in known, (
                        f"{path.name}:{job_id} reads steps.{reference}.outputs, "
                        f"but no step carries that id"
                    )


def test_a_skippable_matrix_job_never_puts_its_matrix_in_the_name() -> None:
    """A skip happens before matrix expansion, so its name stays raw.

    The unexpanded template is then posted as the check name (visible in the
    run's job list); a static name avoids it. GitHub appends the matrix values
    to an expanded job on its own. A matrix job with neither `if` nor `needs`
    always expands, so its name may carry the expression.
    """
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = _load_yaml(path)
        jobs: Any = workflow.get("jobs", {})
        assert isinstance(jobs, dict), f"{path.name} has no jobs mapping"
        for job_id, raw_job in cast("dict[str, Any]", jobs).items():
            assert isinstance(raw_job, dict), f"{path.name}:{job_id} is not a mapping"
            job = cast("dict[str, Any]", raw_job)
            if "if" not in job and "needs" not in job:
                continue
            assert not MATRIX_NAME_EXPRESSION.search(str(job.get("name", ""))), (
                f"{path.name}:{job_id} puts a matrix expression in its name; "
                "a skipped matrix would show the literal template"
            )


def test_the_reusable_e2e_job_name_is_static() -> None:
    """The called job keeps a fixed name; the caller's matrix adds the value."""
    job = _load_yaml(E2E)["jobs"]["e2e"]

    assert "${{" not in str(job["name"])


def _run_step(script: str, *, env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run a workflow script under the runner's default shell (`bash -e`)."""
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run a workflow step"
    return subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-e", "-c", script],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def _changes_step() -> dict[str, Any]:
    changes = _load_yaml(CI)["jobs"]["changes"]
    return next(step for step in _steps(changes) if "affected.py" in str(step.get("run", "")))


def _run_changes_step(
    tmp_path: Path,
    resolver: str,
    event: str = "push",
    release_pr: str = "false",
    matrix_output: str = "[]",
    matrix_status: int = 0,
    matrix_script: str | None = None,
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Run the changes step with stand-in ``affected.py`` and ``e2e_matrix.py``."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "affected.py").write_text(resolver, encoding="utf-8")
    if matrix_script is None:
        matrix_script = (
            "import sys\n"
            f"if {matrix_status}:\n"
            "    sys.stderr.write('matrix failed\\n')\n"
            f"    raise SystemExit({matrix_status})\n"
            f"print({matrix_output!r})\n"
        )
    (tmp_path / "scripts" / "e2e_matrix.py").write_text(matrix_script, encoding="utf-8")
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "EVENT": event,
        "RELEASE_PR": release_pr,
        "PR_BASE_SHA": "",
        "GITHUB_OUTPUT": str(output),
    }
    completed = _run_step(str(_changes_step()["run"]), env=env, cwd=tmp_path)
    return completed, output.read_text(encoding="utf-8")


def test_the_changes_step_never_runs_an_unguarded_fetch() -> None:
    run = str(_changes_step()["run"])

    assert "if ! git fetch origin main" in run
    assert not re.search(r"^\s*git fetch origin main\s*$", run, re.MULTILINE)


@pytest.mark.parametrize(
    ("resolver", "expected_status"),
    [
        ("print('[]')\n", 0),
        ("import sys\nsys.stderr.write('bad usage\\n')\nraise SystemExit(2)\n", 2),
        (
            "import sys\nprint('[]')\nsys.stderr.write('no nameable suite\\n')\n"
            "raise SystemExit(3)\n",
            3,
        ),
        # An import error is any other Python-level failure; the step must not
        # swallow it or pretend the resolver answered.
        ("import not_a_real_module_for_this_test\n", 1),
    ],
)
def test_the_changes_step_passes_every_resolver_failure_through(
    tmp_path: Path, resolver: str, expected_status: int
) -> None:
    completed, output = _run_changes_step(tmp_path, resolver)

    assert completed.returncode == expected_status, completed.stdout + completed.stderr
    if expected_status == 0:
        assert output == "capabilities=[]\ndocs_only=false\ne2e_matrix=[]\n"
    else:
        assert f"affected.py failed with status {expected_status}" in completed.stdout


def test_the_changes_step_marks_a_docs_only_pull_request(tmp_path: Path) -> None:
    resolver = "import sys\nprint('true' if '--docs-only' in sys.argv else '[]')\n"
    completed, output = _run_changes_step(tmp_path, resolver, event="pull_request")
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert output == "capabilities=[]\ndocs_only=true\ne2e_matrix=[]\n"


def test_the_changes_step_marks_a_code_pull_request(tmp_path: Path) -> None:
    resolver = "import sys\nprint('false' if '--docs-only' in sys.argv else '[]')\n"
    completed, output = _run_changes_step(tmp_path, resolver, event="pull_request")
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert output == "capabilities=[]\ndocs_only=false\ne2e_matrix=[]\n"


def test_the_changes_step_fails_closed_when_the_docs_only_probe_fails(tmp_path: Path) -> None:
    resolver = (
        "import sys\n"
        "if '--docs-only' in sys.argv:\n"
        "    print('true')\n"
        "    raise SystemExit(1)\n"
        "print('[]')\n"
    )
    completed, output = _run_changes_step(tmp_path, resolver, event="pull_request")
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert output == "capabilities=[]\ndocs_only=false\ne2e_matrix=[]\n"


def test_a_workflow_dispatch_never_probes_for_docs_only(tmp_path: Path) -> None:
    resolver = "import sys\nprint('true' if '--docs-only' in sys.argv else '[]')\n"
    completed, output = _run_changes_step(tmp_path, resolver, event="workflow_dispatch")
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert output == "capabilities=[]\ndocs_only=false\ne2e_matrix=[]\n"


def test_the_changes_step_never_probes_a_release_pr_for_docs_only(tmp_path: Path) -> None:
    """A release PR touches dependencies; its dependency-review must run.

    A release PR whose range is prose alone would otherwise report
    `docs_only=true`, skip `dependency-review`, and leave the job red in the
    aggregator's eyes — or worse, green without reviewing the bump.
    """
    resolver = "import sys\nprint('true' if '--docs-only' in sys.argv else '[]')\n"
    completed, output = _run_changes_step(
        tmp_path, resolver, event="pull_request", release_pr="true"
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert output == "capabilities=[]\ndocs_only=false\ne2e_matrix=[]\n"


def test_the_changes_step_sends_capabilities_to_the_matrix_expander(tmp_path: Path) -> None:
    completed, output = _run_changes_step(
        tmp_path,
        "print('[\"writing\"]')\n",
        matrix_script="import sys\nprint('ARG=' + sys.argv[1])\n",
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert output == ('capabilities=["writing"]\ndocs_only=false\ne2e_matrix=ARG=["writing"]\n')


@pytest.mark.parametrize("status", [1, 2, 3])
def test_the_changes_step_passes_matrix_expander_failures_through(
    tmp_path: Path, status: int
) -> None:
    completed, output = _run_changes_step(tmp_path, "print('[]')\n", matrix_status=status)

    assert completed.returncode == status, completed.stdout + completed.stderr
    assert f"e2e_matrix.py failed with status {status}" in completed.stdout
    assert output == "capabilities=[]\ndocs_only=false\n"


def _run_ci_required(
    *,
    changes: str = "success",
    release_pr: str = "false",
    capabilities: str = "[]",
    suites: str = "skipped",
    event: str = "pull_request",
    dependency_review: str = "success",
    docs_only: str = "false",
    lint_types: str = "success",
    tests: str = "success",
    frontend: str = "success",
    build: str = "success",
    video_check: str = "success",
    workflow_lint: str = "success",
    sonar: str = "success",
    pr_author: str = "",
    pr_fork: str = "",
) -> subprocess.CompletedProcess[str]:
    step = _steps(_load_yaml(CI)["jobs"]["ci-required"])[0]
    env = {
        **os.environ,
        "CHANGES": changes,
        "RELEASE_PR": release_pr,
        "CAPABILITIES": capabilities,
        "SUITES": suites,
        "LINT_TYPES": lint_types,
        "TESTS": tests,
        "FRONTEND": frontend,
        "BUILD": build,
        "VIDEO_CHECK": video_check,
        "WORKFLOW_LINT": workflow_lint,
        "EVENT": event,
        "DEPENDENCY_REVIEW": dependency_review,
        "DOCS_ONLY": docs_only,
        "SONAR": sonar,
        "PR_AUTHOR": pr_author,
        "PR_FORK": pr_fork,
    }
    return _run_step(str(step["run"]), env=env, cwd=ROOT)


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
        "sonar": "skipped",
    }
    values.update(overrides)
    return values


def test_docs_only_accepts_the_heavy_skips() -> None:
    completed = _run_ci_required(**_docs_only())
    assert completed.returncode == 0, completed.stdout


def test_docs_only_accepts_the_sonar_skip() -> None:
    """Docs-only passes even though the skipped needs cascade into sonar."""
    completed = _run_ci_required(**_docs_only(sonar="skipped"))
    assert completed.returncode == 0, completed.stdout


def test_release_pr_accepts_the_sonar_skip() -> None:
    """A release PR skips sonar by its if; the release gates live elsewhere."""
    completed = _run_ci_required(
        release_pr="true",
        docs_only="false",
        capabilities="[]",
        lint_types="skipped",
        tests="skipped",
        frontend="skipped",
        build="skipped",
        video_check="skipped",
        workflow_lint="skipped",
        suites="skipped",
        sonar="skipped",
        dependency_review="success",
    )
    assert completed.returncode == 0, completed.stdout


@pytest.mark.parametrize(
    "exception",
    [
        pytest.param({"pr_author": "dependabot[bot]"}, id="dependabot-authored-pr"),
        pytest.param({"pr_fork": "true"}, id="fork-pr"),
    ],
)
def test_sonar_skip_is_owed_for_the_job_if_exceptions(exception: dict[str, str]) -> None:
    completed = _run_ci_required(docs_only="false", sonar="skipped", **exception)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_a_failed_sonar_quality_gate_reddens_ci_required() -> None:
    completed = _run_ci_required(docs_only="false", sonar="failure")
    assert completed.returncode == 1, completed.stdout
    assert "sonar=failure" in completed.stdout


def test_sonar_skipped_without_an_if_exception_reddens_ci_required() -> None:
    completed = _run_ci_required(docs_only="false", sonar="skipped")
    assert completed.returncode == 1, completed.stdout
    assert "sonar=skipped" in completed.stdout


def test_ci_required_judges_the_sonar_job_result() -> None:
    workflow = _load_yaml(CI)
    needs = workflow["jobs"]["ci-required"]["needs"]
    assert "sonar" in (needs if isinstance(needs, list) else [needs])
    step = _steps(workflow["jobs"]["ci-required"])[0]
    assert step["env"]["SONAR"] == "${{ needs.sonar.result }}"
    assert step["env"]["PR_AUTHOR"] == "${{ github.event.pull_request.user.login }}"
    assert step["env"]["PR_FORK"] == "${{ github.event.pull_request.head.repo.fork }}"


def test_ci_required_sonar_guards_mirror_the_sonar_job_if() -> None:
    """The verdict's skip exceptions are the scan job's own `if` conditions."""
    workflow = _load_yaml(CI)
    condition = str(workflow["jobs"]["sonar"]["if"])
    step = _steps(workflow["jobs"]["ci-required"])[0]
    env = step["env"]
    script = str(step["run"])

    assert "needs.changes.outputs.release_pr != 'true'" in condition
    assert env["RELEASE_PR"] == "${{ needs.changes.outputs.release_pr }}"
    assert '[ "$RELEASE_PR" != true ]' in script

    assert "github.event.pull_request.user.login != 'dependabot[bot]'" in condition
    assert env["PR_AUTHOR"] == "${{ github.event.pull_request.user.login }}"
    assert "[ \"$PR_AUTHOR\" != 'dependabot[bot]' ]" in script

    assert "github.event.pull_request.head.repo.fork != true" in condition
    assert env["PR_FORK"] == "${{ github.event.pull_request.head.repo.fork }}"
    assert '[ "$PR_FORK" != true ]' in script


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
def test_docs_only_requires_every_heavy_gate_skipped(gate: str) -> None:
    """A heavy gate that ran on a docs-only PR is a broken handoff, not a pass."""
    completed = _run_ci_required(**_docs_only(**{gate: "success"}))
    assert completed.returncode == 1, completed.stdout
    assert f"{gate.replace('_', '-')}=success" in completed.stdout


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"tests": "success"}, "tests=success"),
        ({"lint_types": "skipped"}, "lint-types=skipped"),
        ({"capabilities": "['chat']"}, "capabilities=['chat']"),
        ({"docs_only": ""}, "no docs_only"),
    ],
)
def test_docs_only_rejects_a_broken_handoff(overrides: dict[str, str], message: str) -> None:
    completed = _run_ci_required(**_docs_only(**overrides))
    assert completed.returncode == 1
    assert message in completed.stdout


@pytest.mark.parametrize(
    "gate",
    [
        "tests",
        "frontend",
        "build",
        "video_check",
        "workflow_lint",
        "dependency_review",
    ],
)
def test_a_non_docs_pr_cannot_skip_a_heavy_job(gate: str) -> None:
    completed = _run_ci_required(docs_only="false", **{gate: "skipped"})
    assert completed.returncode == 1


def test_the_heavy_jobs_skip_only_for_docs_only() -> None:
    workflow = _load_yaml(CI)
    for job in ("tests", "frontend", "build", "video-check", "workflow-lint"):
        assert "needs.changes.outputs.docs_only != 'true'" in str(workflow["jobs"][job]["if"])
    assert "needs.changes.outputs.docs_only != 'true'" in str(workflow["jobs"]["e2e-suites"]["if"])
    assert "needs.changes.outputs.docs_only != 'true'" in str(
        workflow["jobs"]["dependency-review"]["if"]
    )
    # The output is only available if the job actually waits on `changes`.
    needs = workflow["jobs"]["dependency-review"]["needs"]
    assert "changes" in ([needs] if isinstance(needs, str) else needs)


def test_the_lint_job_runs_the_docs_gate_only_for_docs_only() -> None:
    lint = _load_yaml(WORKFLOWS / "_lint.yml")["jobs"]["lint-types"]
    run_steps = [step for step in _steps(lint) if step.get("run")]
    by_run = {str(step.get("run")): step for step in run_steps}
    assert len(run_steps) == len(by_run)
    # P-02: the fast gate is single-sourced — one 'just check' step carries
    # the lint/typecheck/brand/token legs on the code path; the replicated
    # per-leg run lines must not return.
    for run in ("just lint", "just typecheck", "just check-brand"):
        assert run not in by_run, f"{run!r} replicates a 'just check' leg in _lint.yml"
    assert "!inputs.docs_only" in str(by_run["just check"]["if"])
    # The token leg still runs exactly once per path: standalone here on the
    # docs-only path, inside 'just check' on the code path.
    tokens = str(by_run["just check-design-tokens"]["if"])
    assert "inputs.docs_only" in tokens
    assert "!inputs.docs_only" not in tokens
    docs_gate = str(by_run["just test-docs"]["if"])
    assert "inputs.docs_only" in docs_gate
    assert "!inputs.docs_only" not in docs_gate
    # Unchanged by P-02: generated-files freshness runs on every path.
    assert "if" not in by_run["just check-generated"]


def test_the_lint_input_defaults_off_so_existing_callers_stay_whole() -> None:
    """Nightly calls `_lint.yml` without the input: it must lint and typecheck."""
    inputs = _load_yaml(WORKFLOWS / "_lint.yml")["on"]["workflow_call"]["inputs"]
    assert inputs["docs_only"]["default"] == "false"


def _justfile_recipe(name: str) -> str:
    """One recipe body, without its header comment."""
    lines = (ROOT / "justfile").read_text(encoding="utf-8").splitlines()
    try:
        start = next(index for index, line in enumerate(lines) if line.startswith(f"{name}:"))
    except StopIteration:
        raise AssertionError(f"justfile has no {name} recipe") from None
    body: list[str] = []
    for line in lines[start + 1 :]:
        if line.strip() and not line.startswith((" ", "\t")):
            break
        body.append(line)
    return "\n".join(body)


def test_the_docs_gate_recipe_stays_database_free_and_covers_the_inventory() -> None:
    """`lint-types` has no Postgres; loading a DB conftest reddens every docs PR.

    `--confcutdir=app/kernel/tests` still loaded the kernel conftest, whose
    module-level `test_database()` opened and swept Postgres (since then naming
    touches no server, but the session fixture still creates a database).
    `--noconftest` is what keeps those file-only tests fixture-free, and the
    feature inventory reads docs/ and ROADMAP.md, so it belongs in the gate.
    """
    recipe = _justfile_recipe("test-docs")
    assert "--noconftest" in recipe
    assert "--confcutdir" not in recipe
    assert "app/kernel/tests/test_feature_inventory.py" in recipe


def test_an_empty_handoff_is_the_only_diagnosis() -> None:
    completed = _run_ci_required(capabilities="", suites="skipped")

    assert completed.returncode == 1, completed.stdout
    assert "handed over no capabilities" in completed.stdout
    # The skip it forces is not a second failure with its own diagnosis.
    assert "e2e suites ended" not in completed.stdout
    assert "e2e-suites=skipped" not in completed.stdout


@pytest.mark.parametrize(
    ("capabilities", "suites", "expected_status"),
    [
        ("[]", "skipped", 0),
        ("[]", "success", 1),
        ("['chat']", "skipped", 1),
        ("['chat']", "success", 0),
    ],
)
def test_ci_required_judges_the_matrix_against_the_handoff(
    capabilities: str, suites: str, expected_status: int
) -> None:
    completed = _run_ci_required(capabilities=capabilities, suites=suites)

    assert completed.returncode == expected_status, completed.stdout + completed.stderr


@pytest.mark.parametrize(
    ("workflow_path", "needs", "output_job", "output_step", "existing_guard"),
    [
        (
            CI,
            "changes",
            "changes",
            "resolve",
            "needs.changes.outputs.capabilities != '[]'",
        ),
        (
            WORKFLOWS / "nightly.yml",
            "gate",
            "gate",
            "capabilities",
            "needs.gate.outputs.proceed == 'true'",
        ),
    ],
)
def test_the_e2e_matrix_output_expands_into_sharded_matrix_entries(
    workflow_path: Path,
    needs: str,
    output_job: str,
    output_step: str,
    existing_guard: str,
) -> None:
    workflow = _load_yaml(workflow_path)
    job = workflow["jobs"][output_job]
    assert job["outputs"]["e2e_matrix"] == f"${{{{ steps.{output_step}.outputs.e2e_matrix }}}}"
    step_run = str(_step_with_id(job, output_step).get("run", ""))
    assert "scripts/e2e_matrix.py" in step_run
    assert "e2e_matrix=$e2e_matrix" in step_run
    assert '>> "$GITHUB_OUTPUT"' in step_run

    e2e_suites = workflow["jobs"]["e2e-suites"]
    condition = str(e2e_suites["if"])
    assert existing_guard in condition
    assert f"needs.{needs}.outputs.e2e_matrix != '[]'" in condition
    assert f"needs.{needs}.outputs.e2e_matrix != ''" in condition
    matrix = e2e_suites["strategy"]["matrix"]
    assert matrix["include"] == f"${{{{ fromJSON(needs.{needs}.outputs.e2e_matrix) }}}}"
    assert "capability" not in matrix
    assert e2e_suites["with"] == {
        "capability": "${{ matrix.capability }}",
        "shard": "${{ matrix.shard }}",
        "shard_total": "${{ matrix.shard_total }}",
    }


def test_the_reusable_e2e_job_runs_one_shard_through_env_and_labels_artifacts() -> None:
    workflow = _load_yaml(E2E)
    inputs = workflow["on"]["workflow_call"]["inputs"]
    for name in ("shard", "shard_total"):
        assert inputs[name]["type"] == "number"
        assert inputs[name]["required"] == "true"

    job = workflow["jobs"]["e2e"]
    e2e_step = next(step for step in _steps(job) if "just test-e2e" in str(step.get("run", "")))
    env = e2e_step["env"]
    assert env["CAPABILITY"] == "${{ inputs.capability }}"
    assert env["SHARD"] == "${{ inputs.shard }}"
    assert env["SHARD_TOTAL"] == "${{ inputs.shard_total }}"
    assert e2e_step["run"] == 'just test-e2e "$CAPABILITY" 2 "$SHARD/$SHARD_TOTAL"'
    assert "${{" not in str(e2e_step["run"])

    upload = next(
        step
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    )
    assert upload["with"]["name"] == (
        "e2e-artifacts-${{ inputs.capability }}"
        "-shard-${{ inputs.shard }}-of-${{ inputs.shard_total }}"
    )


def _literal_pnpm_inputs(value: Any) -> list[str]:
    """Every literal `pnpm-version` input nested in a loaded workflow."""
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in cast("dict[str, Any]", value).items():
            if key == "pnpm-version":
                if isinstance(item, str) and "${{" not in item:
                    found.append(item)
                elif isinstance(item, dict):
                    default = cast("dict[str, Any]", item).get("default")
                    if isinstance(default, str) and "${{" not in default:
                        found.append(default)
            else:
                found.extend(_literal_pnpm_inputs(item))
    elif isinstance(value, list):
        for item in cast("list[Any]", value):
            found.extend(_literal_pnpm_inputs(item))
    return found


def test_every_pnpm_pin_names_one_version_with_a_digested_image() -> None:
    """A half-bumped pnpm pin makes pnpm switch versions on first run.

    package.json's `packageManager` and the container tag move together:
    pnpm switches itself to the version `packageManager` names, so diverging
    pins silently download a second version and the image digest becomes
    decoration. The manifests, CI inputs and Docker image must agree.
    """
    manifest_versions: list[str] = []
    for manifest in (ROOT / "package.json", ROOT / "video" / "package.json"):
        manager = json.loads(manifest.read_text(encoding="utf-8"))["packageManager"]
        match = re.fullmatch(r"pnpm@(\d+\.\d+\.\d+)", str(manager))
        assert match is not None, f"{manifest.relative_to(ROOT)} names {manager!r}"
        manifest_versions.append(match.group(1))
    assert manifest_versions[0] == manifest_versions[1]
    version = manifest_versions[0]

    setup = _load_yaml(ROOT / ".github" / "actions" / "setup" / "action.yml")
    assert setup["inputs"]["pnpm-version"]["default"] == version

    literal_inputs: list[str] = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        literal_inputs.extend(_literal_pnpm_inputs(_load_yaml(path)))
    assert literal_inputs, "no workflow carries a literal pnpm-version input"
    assert set(literal_inputs) == {version}

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    references = re.findall(r"ghcr\.io/pnpm/pnpm:([^\s@]+)@(sha256:[0-9a-f]{64})\b", dockerfile)
    assert len(references) == 1, f"expected one digested pnpm image ref, found {references}"
    assert dockerfile.count("ghcr.io/pnpm/pnpm") == 1, "a second pnpm image ref has no digest"
    image_version, digest = references[0]
    assert image_version == version
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest)


# --- setup action: just download checksum ------------------------------------

JUST_CHECKSUM_ENTRY = re.compile(
    r'^\s*(\d+\.\d+\.\d+)\)\s+(?:sha256|expected_sha256)="([0-9a-f]{64})"\s*;;\s*$',
    re.MULTILINE,
)


def _setup_steps() -> list[dict[str, Any]]:
    action = _load_yaml(SETUP)
    runs = action["runs"]
    assert isinstance(runs, dict), "setup action has no runs mapping"
    return _steps(cast("dict[str, Any]", runs))


def _setup_step(fragment: str) -> dict[str, Any]:
    matches = [step for step in _setup_steps() if fragment in str(step.get("name", ""))]
    assert len(matches) == 1, f"expected one setup step matching {fragment!r}, got {len(matches)}"
    return matches[0]


def _checksum_table(script: str) -> dict[str, str]:
    return dict(JUST_CHECKSUM_ENTRY.findall(script))


def test_the_setup_action_pins_the_just_checksum_before_install() -> None:
    """The checksum is the contract: lookup before download, compare before tar."""
    action = _load_yaml(SETUP)
    inputs = action["inputs"]
    version = str(inputs["just-version"]["default"])

    resolve = _setup_step("Resolve just checksum")
    install = _setup_step("Install just")
    resolve_table = _checksum_table(str(resolve["run"]))
    install_table = _checksum_table(str(install["run"]))

    assert resolve_table == install_table, "resolve and install checksum tables drifted"
    assert version in install_table
    assert re.fullmatch(r"[0-9a-f]{64}", install_table[version])

    run = str(install["run"])
    lookup = run.index("expected_sha256")
    download = run.index("curl ")
    verify = run.index("sha256sum")
    unpack = run.index("tar -xzf")
    assert lookup < download < verify < unpack
    assert "checksum mismatch" in run
    assert "exit 1" in run[verify:unpack]


def test_the_just_cache_key_is_bound_to_the_pinned_checksum() -> None:
    steps = _setup_steps()
    names = [str(step.get("name", "")) for step in steps]
    resolve = _setup_step("Resolve just checksum")
    cache = _setup_step("Cache just binary")
    install = _setup_step("Install just")

    assert resolve.get("id") == "just-checksum"
    assert "sha256=${sha256}" in str(resolve["run"])
    key = str(cache["with"]["key"])
    assert "${{ steps.just-checksum.outputs.sha256 }}" in key
    assert "${{ inputs.just-version }}" in key
    assert names.index(str(resolve["name"])) < names.index(str(cache["name"]))
    assert names.index(str(cache["name"])) < names.index(str(install["name"]))


def _stub_executable(bin_dir: Path, name: str, body: str) -> None:
    stub = bin_dir / name
    stub.write_text(body, encoding="utf-8")
    stub.chmod(0o755)


def _just_fixture_archive(tmp_path: Path, marker: Path) -> tuple[Path, str]:
    """A minimal tar.gz shaped like the upstream release, with real sha256."""
    archive = tmp_path / "just-fixture.tar.gz"
    script = (f"#!/bin/sh\ntouch '{marker}'\necho \"just 1.60.0\"\n").encode()
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo("just")
        info.size = len(script)
        info.mode = 0o755
        tar.addfile(info, io.BytesIO(script))
    return archive, hashlib.sha256(archive.read_bytes()).hexdigest()


def _run_just_install_step(
    tmp_path: Path,
    *,
    version: str,
    script: str,
    archive: Path,
    extra_stubs: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    calls = tmp_path / "curl-calls"
    _stub_executable(
        bin_dir,
        "curl",
        "#!/usr/bin/env bash\n"
        'printf \'%s\\n\' "$*" >> "$CURL_CALLS"\n'
        'out=""\n'
        'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in\n'
        '    -o) out="$2"; shift 2 ;;\n'
        "    *) shift ;;\n"
        "  esac\n"
        "done\n"
        'cp "$STUB_ARCHIVE" "$out"\n',
    )
    for name, body in (extra_stubs or {}).items():
        _stub_executable(bin_dir, name, body)
    env = {
        **os.environ,
        "HOME": str(home),
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "JUST_VERSION": version,
        "STUB_ARCHIVE": str(archive),
        "CURL_CALLS": str(calls),
    }
    # The action downloads, hashes and removes a fixed /tmp path. Rewrite it to
    # a test-owned path so parallel xdist workers cannot overwrite or delete
    # each other's archive; lookup, checksum and unpack logic stay unchanged.
    isolated_script = script.replace(ACTION_ARCHIVE_PATH, str(tmp_path / "just.tar.gz"))
    assert ACTION_ARCHIVE_PATH not in isolated_script, "fixed /tmp path leaked into the run script"
    completed = _run_step(isolated_script, env=env, cwd=tmp_path)
    return completed, home, calls


def test_the_just_install_step_unpacks_only_a_matching_archive(tmp_path: Path) -> None:
    script = str(_setup_step("Install just")["run"])
    table = _checksum_table(script)
    version = "1.60.0"
    assert version in table
    marker = tmp_path / "executed"
    archive, digest = _just_fixture_archive(tmp_path, marker)
    script = script.replace(table[version], digest)

    completed, home, calls = _run_just_install_step(
        tmp_path, version=version, script=script, archive=archive
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    binary = home / ".local" / "share" / "just" / "just"
    assert binary.is_file()
    assert os.access(binary, os.X_OK)
    link = home / ".local" / "bin" / "just"
    assert link.is_symlink()
    assert link.resolve() == binary.resolve()
    assert calls.exists()
    assert str(tmp_path / "just.tar.gz") in calls.read_text(encoding="utf-8")
    assert ACTION_ARCHIVE_PATH not in calls.read_text(encoding="utf-8")
    assert not (tmp_path / "just.tar.gz").exists(), "archive should be removed after unpack"
    assert not marker.exists(), "fixture script must not run during installation"
    version_run = subprocess.run(  # noqa: S603  # nosec  # fixed argv, test-owned script
        [str(binary), "--version"],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert version_run.returncode == 0
    assert "just 1.60.0" in version_run.stdout
    assert marker.exists()


def test_the_just_install_step_refuses_a_checksum_mismatch_before_tar(tmp_path: Path) -> None:
    script = str(_setup_step("Install just")["run"])
    marker = tmp_path / "executed"
    archive, _digest = _just_fixture_archive(tmp_path, marker)
    tar_marker = tmp_path / "tar-ran"
    completed, home, calls = _run_just_install_step(
        tmp_path,
        version="1.60.0",
        script=script,
        archive=archive,
        extra_stubs={"tar": (f"#!/usr/bin/env bash\ntouch '{tar_marker}'\nexit 99\n")},
    )

    assert completed.returncode != 0
    assert "checksum mismatch" in completed.stderr, completed.stdout + completed.stderr
    assert calls.exists(), "curl should have run before the checksum check"
    assert not tar_marker.exists(), "tar must not run on a checksum mismatch"
    assert not (home / ".local" / "share" / "just" / "just").exists()
    assert not marker.exists()


def test_the_just_install_step_refuses_a_version_without_a_pinned_checksum(
    tmp_path: Path,
) -> None:
    script = str(_setup_step("Install just")["run"])
    marker = tmp_path / "executed"
    archive, _digest = _just_fixture_archive(tmp_path, marker)
    completed, home, calls = _run_just_install_step(
        tmp_path, version="9.9.9", script=script, archive=archive
    )

    assert completed.returncode != 0
    assert "no pinned checksum" in completed.stderr, completed.stdout + completed.stderr
    assert not calls.exists(), "curl must not run for an unpinned version"
    assert not (home / ".local" / "share" / "just" / "just").exists()
    assert not marker.exists()


def _run_just_checksum_step(
    tmp_path: Path, version: str
) -> tuple[subprocess.CompletedProcess[str], str]:
    step = _setup_step("Resolve just checksum")
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    env = {**os.environ, "JUST_VERSION": version, "GITHUB_OUTPUT": str(output)}
    completed = _run_step(str(step["run"]), env=env, cwd=tmp_path)
    return completed, output.read_text(encoding="utf-8")


def test_the_just_checksum_step_emits_the_pinned_digest_and_rejects_unknown_versions(
    tmp_path: Path,
) -> None:
    table = _checksum_table(str(_setup_step("Resolve just checksum")["run"]))
    version = "1.60.0"
    assert version in table

    ok, output = _run_just_checksum_step(tmp_path, version)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert output == f"sha256={table[version]}\n"

    missing, missing_output = _run_just_checksum_step(tmp_path, "9.9.9")
    assert missing.returncode != 0
    assert "no pinned checksum" in missing.stderr, missing.stdout + missing.stderr
    assert missing_output == ""


def test_a_changed_just_checksum_changes_the_cache_key() -> None:
    cache = _setup_step("Cache just binary")
    template = str(cache["with"]["key"])
    expression = "${{ steps.just-checksum.outputs.sha256 }}"
    assert expression in template

    first = template.replace(expression, "a" * 64)
    second = template.replace(expression, "b" * 64)
    assert first != second


def _nightly_guard_step() -> dict[str, Any]:
    gate = _load_yaml(WORKFLOWS / "nightly.yml")["jobs"]["gate"]
    return _step_with_id(gate, "guard")


GUARD_GH_STUB = """#!/usr/bin/env python3
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse
args = sys.argv[1:]
with Path(os.environ["FAKE_GH_LOG"]).open("a", encoding="utf-8") as log:
    log.write(" ".join(args) + "\\n")
if not args or args[0] != "api":
    raise SystemExit(1)
endpoint = None
jq_expr = None
paginate = False
index = 1
while index < len(args):
    arg = args[index]
    if arg == "--jq":
        jq_expr = args[index + 1]
        index += 2
    elif arg == "--paginate":
        paginate = True
        index += 1
    elif not arg.startswith("--"):
        endpoint = arg
        index += 1
    else:
        index += 1
if endpoint is None:
    raise SystemExit(1)
parsed = urlparse(endpoint)
query = parse_qs(parsed.query)
def emit(payload):
    text = json.dumps(payload)
    if jq_expr is None:
        sys.stdout.write(text + "\\n")
        return
    result = subprocess.run(["jq", "-r", jq_expr], input=text, text=True, capture_output=True)
    if result.returncode != 0:
        sys.stderr.write(result.stderr)
        raise SystemExit(result.returncode)
    sys.stdout.write(result.stdout)
if parsed.path.endswith("/actions/workflows/nightly.yml/runs"):
    data = json.loads(Path(os.environ["FAKE_RUNS"]).read_text(encoding="utf-8"))
    runs = list(data["workflow_runs"])
    if "event" in query:
        runs = [run for run in runs if run.get("event") == query["event"][0]]
    if "status" in query:
        status = query["status"][0]
        if status in ("completed", "in_progress"):
            runs = [run for run in runs if run.get("status") == status]
        else:
            runs = [run for run in runs if run.get("conclusion") == status]
    per_page = int(query.get("per_page", ["30"])[0])
    emit({"total_count": len(runs), "workflow_runs": runs[:per_page]})
    raise SystemExit(0)
if "/actions/runs/" in parsed.path and parsed.path.endswith("/jobs"):
    if os.environ.get("FAKE_JOBS_ERROR") == "1": raise SystemExit(2)
    pages = json.loads(Path(os.environ["FAKE_JOBS"]).read_text(encoding="utf-8"))
    if not paginate:
        pages = pages[:1]
    total = sum(len(page) for page in pages)
    for page in pages:
        emit({"total_count": total, "jobs": page})
    raise SystemExit(0)
raise SystemExit(1)
"""


def _workflow_run(
    run_id: int, sha: str, conclusion: str | None, *, status: str = "completed"
) -> dict[str, Any]:
    return {
        "id": run_id,
        "head_sha": sha,
        "conclusion": conclusion,
        "status": status,
        "event": "schedule",
    }


def _job(name: str, conclusion: str) -> dict[str, Any]:
    return {"name": name, "conclusion": conclusion}


def _run_nightly_guard(
    tmp_path: Path,
    *,
    event: str = "schedule",
    sha: str = "abc123",
    runs: list[dict[str, Any]] | None = None,
    jobs_pages: list[list[dict[str, Any]]] | None = None,
    jobs_error: bool = False,
) -> tuple[subprocess.CompletedProcess[str], str, Path]:
    """Run the guard with a stand-in gh that serves JSON and applies jq."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh_log = tmp_path / "gh-log"
    gh_log.write_text("", encoding="utf-8")
    runs_path = tmp_path / "runs.json"
    runs_path.write_text(
        json.dumps({"total_count": len(runs or []), "workflow_runs": runs or []}), encoding="utf-8"
    )
    jobs_path = tmp_path / "jobs.json"
    jobs_path.write_text(json.dumps(jobs_pages or [[]]), encoding="utf-8")
    gh = bin_dir / "gh"
    gh.write_text(GUARD_GH_STUB, encoding="utf-8")
    gh.chmod(0o755)
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GITHUB_EVENT_NAME": event,
        "GITHUB_SHA": sha,
        "GITHUB_OUTPUT": str(output),
        "GH_TOKEN": "token-123",
        "GH_REPO": "Owner/Repo",
        "FAKE_GH_LOG": str(gh_log),
        "FAKE_RUNS": str(runs_path),
        "FAKE_JOBS": str(jobs_path),
        "FAKE_JOBS_ERROR": str(int(jobs_error)),
    }
    completed = _run_step(str(_nightly_guard_step()["run"]), env=env, cwd=tmp_path)
    return completed, output.read_text(encoding="utf-8"), gh_log


_HEALTHY_JOBS = [
    _job("gate", "success"),
    _job("audit", "success"),
    _job("tests", "success"),
    _job("frontend", "skipped"),
]

_NO_JOBS: list[list[dict[str, Any]]] = [[]]


@pytest.mark.parametrize(
    ("event", "runs", "jobs_pages", "expected"),
    [
        pytest.param("schedule", [], _NO_JOBS, "true", id="no-previous-scheduled-run"),
        pytest.param(
            "schedule",
            [_workflow_run(101, "abc123", "success")],
            [_HEALTHY_JOBS],
            "false",
            id="unchanged-main-all-success",
        ),
        pytest.param(
            "schedule",
            [_workflow_run(102, "abc123", "failure")],
            [[_job("gate", "success"), _job("audit", "failure"), _job("frontend", "skipped")]],
            "false",
            id="unchanged-main-only-audit-failed",
        ),
        pytest.param(
            "schedule",
            [_workflow_run(103, "abc123", "failure")],
            [[_job("gate", "success"), _job("audit", "success"), _job("tests", "failure")]],
            "true",
            id="unchanged-main-another-job-failed",
        ),
        pytest.param(
            "workflow_dispatch",
            [_workflow_run(104, "abc123", "success")],
            [_HEALTHY_JOBS],
            "true",
            id="manual-dispatch-never-skips",
        ),
        pytest.param(
            "schedule",
            [
                _workflow_run(200, "abc123", None, status="in_progress"),
                _workflow_run(101, "abc123", "success"),
            ],
            [_HEALTHY_JOBS],
            "false",
            id="current-in-progress-run-is-ignored",
        ),
        pytest.param(
            "schedule",
            [_workflow_run(200, "abc123", None, status="in_progress")],
            _NO_JOBS,
            "true",
            id="only-in-progress-run-is-unusable",
        ),
        pytest.param(
            "schedule",
            [_workflow_run(105, "abc123", "timed_out")],
            [[_job("gate", "success"), _job("audit", "timed_out"), _job("tests", "success")]],
            "false",
            id="unchanged-main-audit-only-timed-out",
        ),
        ("schedule", [_workflow_run(107, "abc123", "startup_failure")], _NO_JOBS, "true"),
        pytest.param(
            "schedule",
            [_workflow_run(106, "abc123", "failure")],
            [
                [_job("gate", "success"), _job("audit", "success")]
                + [_job(f"suite-{index}", "success") for index in range(98)],
                [_job("e2e-overflow", "failure")],
            ],
            "true",
            id="failure-beyond-first-hundred-jobs",
        ),
    ],
)
def test_the_nightly_guard_does_not_let_a_red_audit_keep_the_expensive_jobs_running(
    tmp_path: Path,
    event: str,
    runs: list[dict[str, Any]],
    jobs_pages: list[list[dict[str, Any]]],
    expected: str,
) -> None:
    """A healthy completed scheduled run at this SHA skips the expensive jobs."""
    completed, output, gh_log = _run_nightly_guard(
        tmp_path, event=event, runs=runs, jobs_pages=jobs_pages
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert output.strip() == f"proceed={expected}"
    calls = gh_log.read_text(encoding="utf-8").splitlines()
    if expected == "false":
        assert (
            "::notice::Nightly skipped: main is unchanged since the last successful nightly."
            in completed.stdout
        )
    if event == "workflow_dispatch":
        assert calls == [], "a manual dispatch must not look up scheduled runs"
        return
    assert any("/runs?event=schedule" in call for call in calls)
    completed_runs = [run for run in runs if run.get("status") == "completed"]
    if completed_runs and completed_runs[0]["conclusion"] != "success":
        job_calls = [call for call in calls if "/jobs" in call]
        assert len(job_calls) == 1
        assert "--paginate" in job_calls[0]
    else:
        assert not any("/jobs" in call for call in calls)


def test_a_failed_jobs_lookup_fails_the_guard(tmp_path: Path) -> None:
    completed, output, _ = _run_nightly_guard(
        tmp_path,
        runs=[_workflow_run(108, "abc123", "failure")],
        jobs_pages=[[_job("gate", "success"), _job("audit", "failure")]],
        jobs_error=True,
    )
    assert completed.returncode != 0, completed.stdout + completed.stderr
    assert "proceed=false" not in output


def test_the_nightly_audit_is_not_filtered_while_the_expensive_jobs_keep_the_gate() -> None:
    workflow = _load_yaml(WORKFLOWS / "nightly.yml")
    audit = workflow["jobs"]["audit"]
    assert audit["needs"] == "gate"
    assert "if" not in audit
    run_steps = [str(step.get("run", "")) for step in _steps(audit) if step.get("run")]
    joined = "\n".join(run_steps)
    assert "uv export --locked" in joined
    assert "pip-audit" in joined
    assert "pnpm audit --audit-level high" in joined
    assert "pnpm --dir video audit --audit-level high" in joined

    for job_id in ("lint-types", "tests", "frontend", "build", "container", "e2e-suites"):
        condition = str(workflow["jobs"][job_id]["if"])
        assert "needs.gate.outputs.proceed == 'true'" in condition, job_id
    assert str(workflow["jobs"]["nightly-result"]["if"]) == (
        "always() && github.event_name == 'schedule' && (needs.gate.result != 'success' "
        "|| needs.gate.outputs.proceed == 'true' || needs.audit.result != 'skipped')"
    )

    result = workflow["jobs"]["nightly-result"]
    needs = result["needs"]
    assert "audit" in (needs if isinstance(needs, list) else [needs])
    result_step = next(
        step for step in _steps(result) if "AUDIT_RESULT" in str(step.get("env", {}))
    )
    assert result_step["env"]["AUDIT_RESULT"] == "${{ needs.audit.result }}"
    assert result_step["env"]["PROCEED"] == "${{ needs.gate.outputs.proceed }}"
    assert 'note "audit" "$AUDIT_RESULT"' in str(result_step["run"])


def _run_nightly_result(
    tmp_path: Path,
    *,
    proceed: str,
    audit: str,
    tests: str,
) -> str:
    result = _load_yaml(WORKFLOWS / "nightly.yml")["jobs"]["nightly-result"]
    step = next(step for step in _steps(result) if "AUDIT_RESULT" in str(step.get("env", {})))
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "GITHUB_OUTPUT": str(output),
        "RUN_URL": "https://example.invalid/run/1",
        "GATE_RESULT": "success",
        "PROCEED": proceed,
        "AUDIT_RESULT": audit,
        "LINT_TYPES_RESULT": "success" if proceed == "true" else "skipped",
        "TESTS_RESULT": tests,
        "FRONTEND_RESULT": "success" if proceed == "true" else "skipped",
        "BUILD_RESULT": "success" if proceed == "true" else "skipped",
        "CONTAINER_RESULT": "success" if proceed == "true" else "skipped",
        "E2E_SUITES_RESULT": "success" if proceed == "true" else "skipped",
    }
    completed = _run_step(str(step["run"]), env=env, cwd=tmp_path)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return output.read_text(encoding="utf-8")


def test_a_red_audit_on_an_unchanged_main_is_the_only_reported_failure(tmp_path: Path) -> None:
    """The expensive skips are expected there; the audit failure is red news."""
    output = _run_nightly_result(tmp_path, proceed="false", audit="failure", tests="skipped")

    assert "failed=true" in output
    assert "Not green jobs: audit (failure)" in output
    assert "tests (skipped)" not in output


def test_a_green_audit_on_an_unchanged_main_reports_no_failures(tmp_path: Path) -> None:
    output = _run_nightly_result(tmp_path, proceed="false", audit="success", tests="skipped")
    assert "failed=false" in output and "Not green jobs" not in output
    assert "close_comment=Nightly green:" in output


def test_a_skipped_expensive_job_is_still_red_when_the_run_owes_the_suite(tmp_path: Path) -> None:
    output = _run_nightly_result(tmp_path, proceed="true", audit="success", tests="skipped")

    assert "failed=true" in output
    assert "tests (skipped)" in output


def _audit_workflow() -> dict[str, Any]:
    return _load_yaml(WORKFLOWS / "e2e-shard-audit.yml")


def test_the_e2e_shard_audit_workflow_is_advisory_and_issues_its_report() -> None:
    workflow = _audit_workflow()
    schedule = workflow["on"]["schedule"]
    assert schedule == [{"cron": "37 8 * * 1"}]
    assert "workflow_dispatch" in workflow["on"]

    job = workflow["jobs"]["audit"]
    assert job["permissions"] == {
        "actions": "read",
        "contents": "read",
        "issues": "write",
    }
    checkout = next(
        step for step in _steps(job) if str(step.get("uses", "")).startswith("actions/checkout@")
    )
    assert checkout["if"] == "steps.guard.outputs.run == 'true'"
    assert checkout["with"]["ref"] == "${{ github.event.repository.default_branch }}"
    assert checkout["with"]["persist-credentials"] == "false"

    audit_step = _step_with_id(job, "audit")
    assert audit_step["if"] == "steps.guard.outputs.run == 'true'"
    assert audit_step["env"]["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    assert audit_step["env"]["GH_REPO"] == "${{ github.repository }}"
    run = str(audit_step["run"])
    assert "python3 scripts/e2e_shard_audit.py --json" in run
    assert "GITHUB_STEP_SUMMARY" in run
    assert "body<<BODY" in run

    issue_step = next(step for step in _steps(job) if "failure-issue" in str(step.get("uses", "")))
    assert issue_step["if"] == "steps.guard.outputs.run == 'true'"
    assert issue_step["with"]["label"] == "ci/e2e-shards"
    assert issue_step["with"]["body"] == "${{ steps.audit.outputs.body }}"
    assert issue_step["with"]["failed"] == "${{ steps.audit.outputs.failed }}"


@pytest.mark.parametrize(
    ("event", "week_parity", "expected"),
    [
        ("schedule", 0, "true"),
        ("schedule", 1, "false"),
        ("workflow_dispatch", 1, "true"),
    ],
)
def test_the_e2e_shard_audit_guard_runs_every_other_week_and_on_dispatch(
    tmp_path: Path,
    event: str,
    week_parity: int,
    expected: str,
) -> None:
    guard = _step_with_id(_audit_workflow()["jobs"]["audit"], "guard")
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_date = fake_bin / "date"
    fake_date.write_text("#!/bin/sh\nprintf '%s\\n' \"$FAKE_NOW\"\n", encoding="utf-8")
    fake_date.chmod(0o755)
    week = 100 + week_parity
    env = {
        **os.environ,
        "GITHUB_EVENT_NAME": event,
        "GITHUB_OUTPUT": str(output),
        "FAKE_NOW": str(week * 604800),
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
    }

    completed = _run_step(str(guard["run"]), env=env, cwd=tmp_path)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert f"run={expected}" in output.read_text(encoding="utf-8")
    if event == "schedule" and week_parity == 1:
        assert "skipping this week" in completed.stdout


PLAYWRIGHT_JOBS: tuple[tuple[str, str], ...] = (
    ("_e2e.yml", "e2e"),
    ("_container-gates.yml", "container-e2e"),
    ("e2e-map-pilot.yml", "record"),
    ("screenshots.yml", "screenshots"),
    ("demo-videos.yml", "render"),
)

PLAYWRIGHT_BROWSER_CACHE_WITH: dict[str, str] = {
    "path": "~/.cache/ms-playwright",
    "key": "${{ runner.os }}-playwright-${{ hashFiles('uv.lock') }}",
    "restore-keys": "${{ runner.os }}-playwright-",
}


@pytest.mark.parametrize(("workflow_file", "job_id"), PLAYWRIGHT_JOBS)
def test_every_playwright_job_sets_the_utf8_locale(workflow_file: str, job_id: str) -> None:
    job = _load_yaml(WORKFLOWS / workflow_file)["jobs"][job_id]
    env = job["env"]
    assert env["LANG"] == "C.UTF-8"
    assert env["LC_ALL"] == "C.UTF-8"


def test_the_demo_render_job_keeps_its_existing_env_beside_the_locale() -> None:
    env = _load_yaml(WORKFLOWS / "demo-videos.yml")["jobs"]["render"]["env"]
    assert env["RECIPE"] == "${{ matrix.recipe }}"
    assert env["TMPDIR"] == "${{ github.workspace }}/demo-sheets-tmp"


def test_the_reusable_e2e_job_caches_browsers_by_the_lockfile_key() -> None:
    job = _load_yaml(E2E)["jobs"]["e2e"]
    cache = next(step for step in _steps(job) if step.get("name") == "Cache Playwright browsers")
    assert cache["uses"] == "actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9"
    assert cache["with"] == PLAYWRIGHT_BROWSER_CACHE_WITH


@pytest.mark.parametrize(
    ("workflow_file", "job_id"),
    [
        ("_container-gates.yml", "container-e2e"),
        ("e2e-map-pilot.yml", "record"),
    ],
)
def test_every_playwright_job_caches_browsers_immediately_before_the_install(
    workflow_file: str, job_id: str
) -> None:
    canonical = next(
        step
        for step in _steps(_load_yaml(E2E)["jobs"]["e2e"])
        if step.get("name") == "Cache Playwright browsers"
    )
    steps = _steps(_load_yaml(WORKFLOWS / workflow_file)["jobs"][job_id])
    install_index = next(
        index
        for index, step in enumerate(steps)
        if step.get("run") == "uv run playwright install chromium"
    )
    assert "if" not in steps[install_index]
    cache = steps[install_index - 1]
    assert cache["uses"] == canonical["uses"]
    assert cache["with"] == PLAYWRIGHT_BROWSER_CACHE_WITH


def test_the_reusable_test_job_runs_two_measured_shards_through_env() -> None:
    workflow = _load_yaml(WORKFLOWS / "_test.yml")
    job = workflow["jobs"]["tests"]
    strategy = job["strategy"]
    assert strategy["fail-fast"] == "false"
    assert strategy["matrix"] == {"shard": ["1", "2"]}

    plain = next(step for step in _steps(job) if step.get("name") == "Test shard")
    assert plain["if"] == "${{ !inputs.coverage }}"
    assert plain["env"] == {
        "SHARD": "${{ matrix.shard }}",
        "SHARD_TOTAL": "2",
        "PYTEST_ADDOPTS": "--durations=0 --durations-min=0",
    }
    assert plain["run"] == 'just test-shard "$SHARD/$SHARD_TOTAL"'
    assert "${{" not in plain["run"]

    covered = next(step for step in _steps(job) if step.get("name") == "Test shard with coverage")
    assert covered["if"] == "${{ inputs.coverage }}"
    assert covered["env"] == {
        "SHARD": "${{ matrix.shard }}",
        "SHARD_TOTAL": "2",
        "PYTEST_ADDOPTS": "--durations=0 --durations-min=0",
        "COVERAGE_FILE": "coverage.shard-${{ matrix.shard }}",
    }
    assert covered["run"] == 'just test-cov-shard "$SHARD/$SHARD_TOTAL"'
    assert "${{" not in covered["run"]

    runs = [str(step.get("run", "")) for step in _steps(job)]
    assert "just test" not in runs
    assert "just test-cov" not in runs


def test_each_test_shard_uploads_its_coverage_fragment() -> None:
    job = _load_yaml(WORKFLOWS / "_test.yml")["jobs"]["tests"]
    uploads = [
        step
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    ]
    assert len(uploads) == 1
    upload = uploads[0]
    assert upload["if"] == "${{ !cancelled() && inputs.coverage }}"
    assert upload["uses"] == "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
    assert upload["with"] == {
        "name": "backend-coverage-${{ matrix.shard }}",
        "path": "coverage.shard-${{ matrix.shard }}",
        "retention-days": "1",
    }


def test_merge_coverage_combines_shards_and_uploads_the_round_trip_artifact() -> None:
    workflow = _load_yaml(WORKFLOWS / "_test.yml")
    merge = workflow["jobs"]["merge-coverage"]
    assert merge["needs"] == "tests"
    assert merge["if"] == "${{ inputs.coverage }}"
    assert merge["runs-on"] == "ubuntu-24.04"
    assert merge["permissions"] == {"contents": "read"}
    assert merge["timeout-minutes"] == "10"

    steps = _steps(merge)
    checkout = next(
        step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@")
    )
    assert checkout["with"]["persist-credentials"] == "false"

    setup = next(step for step in steps if step.get("uses") == "./.github/actions/setup")
    assert setup["with"] == {"node": "false"}

    download = next(
        step for step in steps if str(step.get("uses", "")).startswith("actions/download-artifact@")
    )
    assert download["uses"] == "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333"
    assert download["with"] == {"pattern": "backend-coverage-*", "merge-multiple": "true"}

    run_step = next(step for step in steps if "coverage combine" in str(step.get("run", "")))
    run = str(run_step["run"])
    combine = "uv run coverage combine coverage.shard-1 coverage.shard-2"
    report = "uv run coverage report --fail-under=90"
    xml = "uv run coverage xml -o coverage.xml"
    assert [line.strip() for line in run.splitlines() if line.strip()] == [combine, report, xml]
    assert "${{" not in run

    upload = next(step for step in steps if step.get("name") == "Upload coverage.xml artifact")
    assert upload["uses"] == "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
    assert upload["with"] == {
        "name": "backend-coverage",
        "path": "coverage.xml",
        "retention-days": "1",
    }


def test_the_merge_coverage_setup_keeps_the_self_repository_ignore_comment() -> None:
    text = (WORKFLOWS / "_test.yml").read_text(encoding="utf-8")
    assert text.count("./.github/actions/setup # zizmor: ignore[self-repository]") == 2


def test_ci_calls_the_reusable_test_workflow_with_coverage_and_gates_on_it() -> None:
    workflow = _load_yaml(CI)
    tests = workflow["jobs"]["tests"]
    assert tests["uses"] == "./.github/workflows/_test.yml"
    assert tests["with"] == {"coverage": "true"}
    needs = workflow["jobs"]["ci-required"]["needs"]
    assert "tests" in (needs if isinstance(needs, list) else [needs])
    assert "merge-coverage" not in workflow["jobs"]


def test_the_uv_minor_patch_group_excludes_the_pinned_surface_bumps() -> None:
    """The four bumps that rewrite a pinned surface land alone.

    `fastapi` changes the generated OpenAPI document, `python-multipart`
    renames the dist-info the container notices pin, `ruff` can flag code
    it did not touch, and `openai` moves async surface the chat adapter
    leans on. Grouped, one bump's failure reads as another's (PR #1690
    carried all four failures at once); excluded, Dependabot raises one
    pull request per package and each failure names its own bump.
    """
    config = _load_yaml(ROOT / ".github" / "dependabot.yml")
    uv = next(update for update in config["updates"] if update["package-ecosystem"] == "uv")
    group = uv["groups"]["minor-patch"]
    assert group["update-types"] == ["minor", "patch"]
    assert set(group["exclude-patterns"]) == {
        "fastapi",
        "openai",
        "python-multipart",
        "ruff",
    }
