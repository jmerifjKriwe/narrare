"""CI contracts the workflow surface promises to its callers.

These are static assertions on the workflow definitions, not a simulator: each
one pins a contract that previously broke silently — a fork PR asking for a
token it cannot receive, an empty capability handoff expanding a matrix, a
step id naming an output it no longer writes, a skipped matrix showing its
unexpanded template, and a Sonar checkout too shallow to tell an old smell
from a new one.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, cast

import yaml  # pyright: ignore[reportMissingTypeStubs]

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
CI = WORKFLOWS / "ci.yml"
E2E = WORKFLOWS / "_e2e.yml"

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
    """`fromJSON('')` dies; the aggregator alone must diagnose the empty handoff."""
    workflow = _load_yaml(CI)
    e2e_suites = workflow["jobs"]["e2e-suites"]
    condition = str(e2e_suites["if"])

    assert "needs.changes.outputs.capabilities != '[]'" in condition
    assert "needs.changes.outputs.capabilities != ''" in condition
    assert "needs.changes.outputs.release_pr != 'true'" in condition

    # The one diagnosis for it stays in `ci-required`, not in a second red.
    verdict = str(_steps(workflow["jobs"]["ci-required"])[0]["run"])
    assert '-z "$CAPABILITIES"' in verdict
    assert "handed over no capabilities" in verdict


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


def test_the_changes_comment_names_every_way_the_step_can_redden() -> None:
    """The comment is the contract for a reader of a red `changes` job."""
    changes = _load_yaml(CI)["jobs"]["changes"]
    step = next(step for step in _steps(changes) if "affected.py" in str(step.get("run", "")))
    run = str(step["run"])

    assert "bad usage" in run
    assert "import" in run
    assert "no nameable suite" in run
    assert "GITHUB_OUTPUT" in run
    # The fetch is guarded; only the output write may still fail on its own.
    assert "if ! git fetch origin main" in run
    assert not re.search(r"^\s*git fetch origin main\s*$", run, re.MULTILINE)
    # An unreadable range is fail-open, never a red of its own (#469).
    normalized = " ".join(run.split())
    assert "a range that is still unreadable answers with every suite" in normalized
    assert "reddens affected.py by name" not in run
