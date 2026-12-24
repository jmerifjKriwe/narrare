"""CI contracts the workflow surface promises to its callers.

Most assertions read the workflow definitions statically; the `changes` and
`ci-required` steps are also executed as bash scripts with stand-in inputs, so
their failure handling is covered as behavior rather than prose. Each contract
previously broke silently — a fork PR asking for a token it cannot receive, an
empty capability handoff expanding a matrix or drawing a second diagnosis, a
step id naming an output it no longer writes, a skipped matrix showing its
unexpanded template, and a Sonar checkout too shallow to tell an old smell
from a new one. The executed cases need `bash`, and the resolver cases also
`python3`.
"""

from __future__ import annotations

import hashlib
import io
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
    }
    values.update(overrides)
    return values


def test_docs_only_accepts_the_heavy_skips() -> None:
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
    script = (f"#!/bin/sh\ntouch '{marker}'\necho \"just 1.58.0\"\n").encode()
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
    version = "1.58.0"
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
    assert "just 1.58.0" in version_run.stdout
    assert marker.exists()


def test_the_just_install_step_refuses_a_checksum_mismatch_before_tar(tmp_path: Path) -> None:
    script = str(_setup_step("Install just")["run"])
    marker = tmp_path / "executed"
    archive, _digest = _just_fixture_archive(tmp_path, marker)
    tar_marker = tmp_path / "tar-ran"
    completed, home, calls = _run_just_install_step(
        tmp_path,
        version="1.58.0",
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
    version = "1.58.0"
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
