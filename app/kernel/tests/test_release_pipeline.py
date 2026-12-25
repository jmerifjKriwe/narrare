"""The release pipeline: the tag is the only source of the released image.

release-please creates a tag and a draft Release; ``publish.yml`` builds and
gates the image from that tag and publishes the draft only in its final step.
The Stage-2 approval-triggered candidate remains a separate pre-merge gate in
``release-gates.yml``; it is not the image the tag-driven release promotes.

The tag resolution, the draft wait and the previous-release lookup are shell
verdicts, so they are executed for real against fake ``gh`` and ``docker``
executables rather than read as text.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argv invocations of bash, git and fakes, no shell
import sys
from pathlib import Path
from typing import Any, cast

import pytest
import yaml  # pyright: ignore[reportMissingTypeStubs]

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
PUBLISH = WORKFLOWS / "publish.yml"
CI = WORKFLOWS / "ci.yml"
RELEASE_GATES = WORKFLOWS / "release-gates.yml"
RELEASE_PR_ACTION = ROOT / ".github" / "actions" / "release-pr" / "action.yml"
CONTAINER_SMOKE = ROOT / ".github" / "actions" / "container-smoke" / "action.yml"
CONTAINER_UPGRADE = ROOT / ".github" / "actions" / "container-upgrade" / "action.yml"
CONTAINER_GATES = WORKFLOWS / "_container-gates.yml"
CONFIG = ROOT / "release-please-config.json"

# The caller-side gate jobs: the build/smoke job and the one reusable
# call that runs the four artefact gates defined in _container-gates.yml.
GATE_JOBS = ("container", "container-gates")
INNER_GATE_JOBS = (
    "container-e2e",
    "container-upgrade",
    "container-external",
    "container-readiness",
)
DRAFT_PUBLISH = 'gh release edit "$TAG" --draft=false --latest="$LATEST"'
HEAD_SHA = "a" * 40
NEXT_HEAD_SHA = "b" * 40


@pytest.fixture(autouse=True)
def _no_ambient_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a leaked ``GIT_DIR`` from pointing fixture commits at another repo."""
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)


def _load_yaml(path: Path) -> dict[str, Any]:
    # BaseLoader keeps `on` a string key: YAML 1.1 reads an unquoted `on` as
    # the boolean true, which hides the trigger from `workflow["on"]`. Every
    # scalar is a string here, so a workflow `true` is asserted as "true";
    # release-please-config.json keeps real JSON booleans.
    data: Any = yaml.load(
        path.read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,  # noqa: S506 — scalars, lists and maps only
    )
    assert isinstance(data, dict), f"{path.name} is not a mapping"
    return cast("dict[str, Any]", data)


def _load_config() -> dict[str, Any]:
    data: Any = json.loads(CONFIG.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "release-please-config.json is not an object"
    return cast("dict[str, Any]", data)


def _needs(job: dict[str, Any]) -> list[str]:
    needs: Any = job.get("needs", [])
    if isinstance(needs, str):
        return [needs]
    assert isinstance(needs, list), "needs is neither a string nor a list"
    return [str(item) for item in cast("list[Any]", needs)]


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    steps: Any = job.get("steps", [])
    assert isinstance(steps, list), "steps is not a list"
    return cast("list[dict[str, Any]]", steps)


def _step(job: dict[str, Any], name: str) -> dict[str, Any]:
    for step in _steps(job):
        if step.get("name") == name:
            return step
    raise AssertionError(f"no step {name!r}")


def _outputs(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        values[key] = value
    return values


def test_release_please_keeps_the_release_draft_and_creates_the_tag() -> None:
    config = _load_config()

    assert config["draft"] is True
    assert config["force-tag-creation"] is True


def test_publish_runs_on_release_tags_and_manual_dispatch_only() -> None:
    workflow = _load_yaml(PUBLISH)
    trigger = workflow["on"]

    assert trigger["push"]["tags"] == ["v*"]
    assert "release" not in trigger
    assert trigger["workflow_dispatch"]["inputs"]["tag"]["required"] == "true"


def test_ci_and_release_gates_split_the_stage2_approval_gates() -> None:
    ci = _load_yaml(CI)
    release = _load_yaml(RELEASE_GATES)
    ci_jobs = ci["jobs"]
    release_jobs = release["jobs"]
    required = ci_jobs["ci-required"]
    assert required["name"] == "ci-required"

    # ci.yml is the PR/push/dispatch gate only: a review starts no second
    # run full of skips, and the release gates have moved out.
    assert "pull_request_review" not in ci["on"]
    assert "pull_request" in ci["on"]
    assert ci["on"]["push"]["branches"] == ["main"]
    assert "workflow_dispatch" in ci["on"]
    for job in ("version-bump", *GATE_JOBS):
        assert job not in ci_jobs, f"ci.yml still carries the release gate {job!r}"

    # video-check stays a normal PR gate and is judged by ci-required.
    assert "video-check" in ci_jobs
    assert "video-check" in _needs(required)
    assert "needs.changes.outputs.release_pr != 'true'" in str(ci_jobs["video-check"]["if"])

    # The review workflow owns the approval-triggered artefact gates.
    assert release["on"]["pull_request_review"]["types"] == ["submitted"]
    assert "pull_request" in release["on"]
    version_guard = str(release_jobs["version-bump"]["if"])
    assert "github.event_name == 'pull_request'" in version_guard
    assert "needs.changes.outputs.release_pr == 'true'" in version_guard
    for job in GATE_JOBS:
        assert job in release_jobs, f"release-gates.yml is missing the {job!r} gate"
        condition = str(release_jobs[job]["if"])
        assert "github.event_name == 'pull_request_review'" in condition
        assert "github.event.review.state == 'approved'" in condition
        assert "needs.changes.outputs.release_pr == 'true'" in condition
        assert "needs.changes.outputs.approved == 'true'" in condition

    changes_job = release_jobs["changes"]
    assert changes_job["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert changes_job["outputs"]["approved"] == "${{ steps.approval.outputs.approved }}"
    assert changes_job["outputs"]["head_sha"] == "${{ steps.approval.outputs.head_sha }}"

    # Both workflows take the release-PR verdict from the same composite.
    for workflow in (ci, release):
        changes = workflow["jobs"]["changes"]
        release_step = next(step for step in _steps(changes) if step.get("id") == "release")
        assert str(release_step["uses"]).startswith("./.github/actions/release-pr")
        assert set(release_step["with"]) == {
            "event",
            "base_sha",
            "head_sha",
            "head_repo",
            "head_ref",
            "repo",
        }
        assert release_step["with"]["event"] == "${{ github.event_name }}"
        assert changes["outputs"]["release_pr"] == "${{ steps.release.outputs.release_pr }}"

    # Each aggregator judges only the gates it owns, while publish.yml owns
    # the independent tag-driven release path. Both run `always()`: a skipped
    # required check passes, which is the hole the aggregators close.
    assert required["if"] == "always()"
    assert release_jobs["release-gates-required"]["if"] == "always()"
    required_env = _steps(required)[0]["env"]
    assert isinstance(required_env, dict), "ci-required has no gate-result environment"
    for variable in (
        "VERSION_BUMP",
        "CONTAINER",
        "CONTAINER_GATES",
    ):
        assert variable not in required_env
    assert required_env["VIDEO_CHECK"] == "${{ needs.video-check.result }}"
    ci_verdict = str(_steps(required)[0].get("run", ""))
    # The release branch still owes the dependency review (the normal branch
    # carries the same note, so the line appears twice).
    assert (
        ci_verdict.count('"dependency-review=$DEPENDENCY_REVIEW (a pull request owes the review)"')
        == 2
    )
    # Every heavy gate is named in the release-PR skip loop: dropping one from
    # the loop must fail here, not slip through a single count.
    release_loop = next(
        line
        for line in ci_verdict.splitlines()
        if line.strip().startswith('for gate in "lint-types=$LINT_TYPES"')
        and '"e2e-suites=$SUITES"' in line
    )
    for gate in (
        "lint-types",
        "tests",
        "frontend",
        "build",
        "video-check",
        "workflow-lint",
        "e2e-suites",
    ):
        assert f'"{gate}=' in release_loop, f"{gate} is missing from the release-PR skip guard"

    release_required = release_jobs["release-gates-required"]
    assert release_required["name"] == "release-gates-required"
    assert release_required["permissions"] == {"pull-requests": "read"}
    assert set(_needs(release_required)) == {"changes", "version-bump", *GATE_JOBS}
    release_env = _steps(release_required)[0]["env"]
    assert isinstance(release_env, dict), "release-gates-required has no gate-result environment"
    assert release_env["APPROVED"] == "${{ needs.changes.outputs.approved }}"
    assert release_env["APPROVED_HEAD"] == "${{ needs.changes.outputs.head_sha }}"
    release_verdict = str(_steps(release_required)[0].get("run", ""))
    for job, variable in zip(
        GATE_JOBS,
        ("CONTAINER", "CONTAINER_GATES"),
        strict=True,
    ):
        assert release_env[variable] == "${{ needs." + job + ".result }}"
        assert f'"{job}=${variable}"' in release_verdict


def _release_pr_step() -> dict[str, Any]:
    action = _load_yaml(RELEASE_PR_ACTION)
    return next(step for step in action["runs"]["steps"] if step.get("id") == "detect")


def _action_input_env(step: dict[str, Any], inputs: dict[str, str]) -> dict[str, str]:
    """Resolve the action's ``env:`` block from its ``${{ inputs.* }}`` values."""
    env: dict[str, str] = {}
    for key, value in step["env"].items():
        text = str(value)
        prefix, suffix = "${{ inputs.", " }}"
        assert text.startswith(prefix) and text.endswith(suffix), text
        env[key] = inputs[text[len(prefix) : -len(suffix)]]
    return env


def _release_repo(tmp_path: Path) -> tuple[Path, str, str, str]:
    """A repo with the real resolver: base, release-only and mixed commits."""
    repo = tmp_path / "release-repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts" / "affected.py", repo / "scripts" / "affected.py")
    (repo / "CHANGELOG.md").write_text("1.0.0\n", encoding="utf-8")
    (repo / "other.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: fixture")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    (repo / "CHANGELOG.md").write_text("1.0.1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: release")
    release = _git(repo, "rev-parse", "HEAD").stdout.strip()
    (repo / "other.txt").write_text("changed\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: other")
    other = _git(repo, "rev-parse", "HEAD").stdout.strip()
    return repo, base, release, other


def _run_release_pr(
    tmp_path: Path,
    repo: Path,
    *,
    base: str,
    head: str,
    event: str = "pull_request",
    head_repo: str = "Owner/Repo",
    head_ref: str = "release-please--branches--main--components--narrare",
    repo_name: str = "Owner/Repo",
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    step = _release_pr_step()
    run = step.get("run")
    assert isinstance(run, str), "the release-pr action has no shell script"
    output = tmp_path / "release-pr-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the action"
    inputs = {
        "event": event,
        "base_sha": base,
        "head_sha": head,
        "head_repo": head_repo,
        "head_ref": head_ref,
        "repo": repo_name,
    }
    env = {
        **os.environ,
        **_action_input_env(step, inputs),
        "GITHUB_OUTPUT": str(output),
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted action script
        [bash, "-c", run],
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, _outputs(output)


def test_the_release_pr_action_classifies_the_release_branch(tmp_path: Path) -> None:
    repo, base, release, other = _release_repo(tmp_path)

    completed, outputs = _run_release_pr(tmp_path, repo, base=base, head=release)
    assert completed.returncode == 0, completed.stderr
    assert outputs == {"release_pr": "true"}

    # A fork may reuse the branch name; only this repository's head counts.
    completed, outputs = _run_release_pr(
        tmp_path, repo, base=base, head=release, head_repo="Fork/Repo"
    )
    assert completed.returncode == 0, completed.stderr
    assert outputs == {"release_pr": "false"}

    # Only a pull request can be a release PR.
    completed, outputs = _run_release_pr(tmp_path, repo, event="push", base="", head="")
    assert completed.returncode == 0, completed.stderr
    assert outputs == {"release_pr": "false"}

    # An empty diff is a broken handoff, not "nothing changed".
    completed, _empty_outputs = _run_release_pr(tmp_path, repo, base=base, head=base)
    assert completed.returncode != 0
    assert "empty change set" in completed.stdout + completed.stderr

    # The release branch carrying a non-release file is refused, not judged.
    completed, _mixed_outputs = _run_release_pr(tmp_path, repo, base=base, head=other)
    assert completed.returncode != 0
    assert "non-release diff" in completed.stdout + completed.stderr


def _review(login: str, state: str, commit: str = HEAD_SHA, ident: int = 1) -> dict[str, Any]:
    return {"user": {"login": login}, "state": state, "commit_id": commit, "id": ident}


def _gh_step(
    tmp_path: Path,
    run: str,
    *,
    head: str,
    reviews: list[dict[str, Any]] | None = None,
    status: int = 0,
    extra: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (tmp_path / "reviews.json").write_text(json.dumps(reviews or []), encoding="utf-8")
    log = tmp_path / "gh-log"
    log.write_text("", encoding="utf-8")
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        'printf "%s\\n" "$*" >> "$FAKE_GH_LOG"\n'
        '[ "${FAKE_API_STATUS:-0}" = 0 ] || exit "$FAKE_API_STATUS"\n'
        'case "$*" in *--jq*.head.sha*) printf "%s\\n" "$FAKE_HEAD";; '
        '*/reviews*) cat "$FAKE_REVIEWS";; *) exit 1;; esac\n',
        encoding="utf-8",
    )
    gh.chmod(0o755)
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"
    env = {
        **os.environ,
        **(extra or {}),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GH_TOKEN": "token-123",
        "GH_REPO": "Owner/Repo",
        "FAKE_GH_LOG": str(log),
        "FAKE_HEAD": head,
        "FAKE_REVIEWS": str(tmp_path / "reviews.json"),
        "FAKE_API_STATUS": str(status),
        "GITHUB_OUTPUT": str(output),
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, _outputs(output)


def _run_approval(
    tmp_path: Path,
    *,
    state: str = "approved",
    commit: str = HEAD_SHA,
    head: str = HEAD_SHA,
    status: int = 0,
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    step = _step(
        _load_yaml(RELEASE_GATES)["jobs"]["changes"], "Bind the approval to the current head"
    )
    extra = {
        "PR_NUMBER": "7",
        "EVENT": "pull_request_review",
        "REVIEW_STATE": state,
        "REVIEW_COMMIT": commit,
    }
    return _gh_step(tmp_path, str(step["run"]), head=head, status=status, extra=extra)


def test_approval_binds_the_review_commit_to_the_current_head(tmp_path: Path) -> None:
    cases: list[tuple[str, dict[str, Any], str, str]] = [
        ("current", {}, "true", HEAD_SHA),
        ("comment", {"state": "commented"}, "false", ""),
        ("older-commit", {"commit": HEAD_SHA, "head": NEXT_HEAD_SHA}, "false", NEXT_HEAD_SHA),
        ("read-error", {"status": 1}, "false", ""),
    ]
    for name, overrides, approved, head in cases:
        completed, outputs = _run_approval(tmp_path / name, **overrides)
        assert completed.returncode == 0, completed.stdout + completed.stderr
        assert outputs == {"approved": approved, "head_sha": head}, name


def _run_aggregator(tmp_path: Path, **overrides: Any) -> subprocess.CompletedProcess[str]:
    step = _steps(_load_yaml(RELEASE_GATES)["jobs"]["release-gates-required"])[0]
    config: dict[str, Any] = {
        "CHANGES": "success",
        "RELEASE_PR": "true",
        "VERSION_BUMP": "skipped",
        "CONTAINER": "success",
        "CONTAINER_GATES": "success",
        "APPROVED": "true",
        "APPROVED_HEAD": HEAD_SHA,
        "EVENT": "pull_request_review",
        "REVIEW_STATE": "approved",
        "PR_NUMBER": "7",
        **overrides,
    }
    head = str(config.pop("API_HEAD", config["APPROVED_HEAD"]))
    status = int(config.pop("API_STATUS", 0))
    reviews: Any = config.pop("REVIEWS", [_review("alice", "APPROVED", head)])
    extra = {key: str(value) for key, value in config.items()}
    completed, _ = _gh_step(
        tmp_path, str(step["run"]), head=head, reviews=reviews, status=status, extra=extra
    )
    return completed


def test_release_gates_aggregator_judges_the_current_head(tmp_path: Path) -> None:
    ordinary = _run_aggregator(
        tmp_path / "ordinary",
        RELEASE_PR="false",
        EVENT="pull_request",
        CONTAINER="skipped",
        CONTAINER_GATES="skipped",
        APPROVED="",
        APPROVED_HEAD="",
    )
    assert ordinary.returncode == 0, ordinary.stdout + ordinary.stderr
    positive = _run_aggregator(tmp_path / "positive")
    assert positive.returncode == 0, positive.stdout + positive.stderr

    red_cases: list[tuple[str, dict[str, Any]]] = [
        (
            "release-pr-pull-request",
            {
                "EVENT": "pull_request",
                "VERSION_BUMP": "success",
                "CONTAINER": "skipped",
                "CONTAINER_GATES": "skipped",
                "APPROVED": "",
                "APPROVED_HEAD": "",
                "REVIEW_STATE": "",
            },
        ),
        (
            "comment-review",
            {
                "REVIEW_STATE": "commented",
                "APPROVED": "false",
                "APPROVED_HEAD": "",
                "CONTAINER": "skipped",
                "CONTAINER_GATES": "skipped",
            },
        ),
        (
            "approval-of-older-commit",
            {
                "APPROVED": "false",
                "APPROVED_HEAD": NEXT_HEAD_SHA,
                "CONTAINER": "skipped",
                "CONTAINER_GATES": "skipped",
                "API_HEAD": NEXT_HEAD_SHA,
                "REVIEWS": [_review("alice", "APPROVED", HEAD_SHA)],
            },
        ),
        (
            "head-changed-before-aggregator",
            {
                "APPROVED_HEAD": HEAD_SHA,
                "API_HEAD": NEXT_HEAD_SHA,
                "REVIEWS": [_review("alice", "APPROVED", NEXT_HEAD_SHA)],
            },
        ),
        ("api-read-error", {"API_STATUS": 1}),
        ("changes-failed", {"CHANGES": "failure"}),
        ("release-pr-empty", {"RELEASE_PR": ""}),
    ]
    for name, overrides in red_cases:
        completed = _run_aggregator(tmp_path / name, **overrides)
        assert completed.returncode != 0, f"{name} went green: {completed.stdout}{completed.stderr}"
    for late in ("CHANGES_REQUESTED", "DISMISSED"):
        reviews = [_review("alice", "APPROVED"), _review("alice", late, ident=2)]
        completed = _run_aggregator(tmp_path / late.lower(), REVIEWS=reviews)
        assert completed.returncode != 0, f"{late} approval went green"

    for field in ("CONTAINER", "CONTAINER_GATES"):
        for value in ("skipped", "cancelled", "failure", ""):
            completed = _run_aggregator(tmp_path / f"{field}-{value or 'empty'}", **{field: value})
            assert completed.returncode != 0, f"{field}={value!r} went green"
    for value in ("false", "", "true-ish"):
        completed = _run_aggregator(tmp_path / f"approved-{value or 'empty'}", APPROVED=value)
        assert completed.returncode != 0, f"APPROVED={value!r} went green"


def test_release_gates_checks_out_the_approved_head_and_keeps_comments_apart() -> None:
    workflow = _load_yaml(RELEASE_GATES)
    jobs = workflow["jobs"]

    def checkout(job: str) -> dict[str, Any]:
        return next(
            step
            for step in _steps(jobs[job])
            if str(step.get("uses", "")).startswith("actions/checkout@")
        )

    for job in ("changes", "version-bump"):
        assert checkout(job)["with"]["ref"] == "${{ github.event.pull_request.head.sha }}"
    container = jobs["container"]
    assert checkout("container")["with"]["ref"] == "${{ needs.changes.outputs.head_sha }}"
    build = next(
        step
        for step in _steps(container)
        if str(step.get("uses", "")).startswith("docker/build-push")
    )
    assert build["with"]["build-args"].strip() == "REVISION=${{ needs.changes.outputs.head_sha }}"
    push = _step(container, "Push the tested image under its commit")
    assert push["env"]["SHA"] == "${{ needs.changes.outputs.head_sha }}"
    gates = jobs["container-gates"]
    assert set(_needs(gates)) == {"changes", "container"}
    assert gates["with"]["checkout-ref"] == "${{ needs.changes.outputs.head_sha }}"

    # Concurrency is a static assertion on the grouping expression: an approval
    # run and a comment run never share a group, while two approvals do.
    group = str(workflow["concurrency"]["group"])
    assert "-approved" in group and "'-review'" in group
    assert "github.event.review.state == 'approved'" in group
    assert workflow["concurrency"]["cancel-in-progress"] == "true"


def test_publish_owns_the_container_gates_and_publishes_the_draft_last() -> None:
    workflow = _load_yaml(PUBLISH)
    jobs = workflow["jobs"]

    assert "resolve" in jobs, "publish.yml is missing the resolve job"
    for job in GATE_JOBS:
        assert job in jobs, f"publish.yml is missing the {job!r} gate"
    assert "publish" in jobs
    assert set(_needs(jobs["publish"])) == set(GATE_JOBS) | {"resolve"}
    assert set(_needs(jobs["container"])) == {"resolve"}
    for job in GATE_JOBS[1:]:
        assert {"container", "resolve"} <= set(_needs(jobs[job]))

    publish = jobs["publish"]
    assert "if" not in publish, "publish must keep the default success condition"
    steps = _steps(publish)
    assert "if" not in steps[-1], "the final publish step must not be conditional"
    assert steps[-2].get("if") == "failure()"
    assert steps[-2].get("name") == "Say so when the promotion did not happen"

    runs = [str(step.get("run", "")) for step in steps]
    assert DRAFT_PUBLISH in runs[-1], "the draft is not published by the final step"
    assert all(DRAFT_PUBLISH not in run for run in runs[:-1]), (
        "a step before the final one publishes the draft"
    )


def test_draft_visibility_write_stays_out_of_the_build_job() -> None:
    jobs = _load_yaml(PUBLISH)["jobs"]

    # A draft Release is visible only with push access, so the resolve job
    # needs contents: write; the build job only reads the checked-out tag.
    assert jobs["resolve"]["permissions"]["contents"] == "write"
    assert jobs["container"]["permissions"]["contents"] == "read"
    assert jobs["container"]["permissions"]["packages"] == "write"


def test_every_gate_pulls_the_one_candidate_and_the_tag() -> None:
    workflow = _load_yaml(PUBLISH)
    jobs = workflow["jobs"]

    _step(jobs["resolve"], "Resolve the tag and wait for its draft")

    container = jobs["container"]
    build = next(
        step
        for step in _steps(container)
        if str(step.get("uses", "")).startswith("docker/build-push")
    )
    assert build["with"]["build-args"].strip() == "REVISION=${{ needs.resolve.outputs.commit }}"
    push = _step(container, "Push the tested image under its commit")
    assert push["env"]["SOURCE"] == "${{ needs.resolve.outputs.source }}"
    assert container["outputs"]["source"] == "${{ needs.resolve.outputs.source }}"

    # The four artefact gates live in the one reusable definition; both
    # callers feed them the candidate their own `container` job pushed.
    gates = _load_yaml(CONTAINER_GATES)["jobs"]
    for job in INNER_GATE_JOBS:
        steps = _steps(gates[job])
        checkout = next(
            step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@")
        )
        assert checkout["with"]["ref"] == "${{ steps.ref.outputs.ref }}"
        resolve_ref = _step(gates[job], "Resolve the checkout ref")
        assert resolve_ref.get("id") == "ref"
        assert r"^([0-9a-f]{40}|v[0-9]+\.[0-9]+\.[0-9]+)$" in str(resolve_ref["run"])
        assert resolve_ref["env"]["REF_INPUT"] == "${{ inputs.checkout-ref }}"
        assert 'echo "ref=$REF_INPUT" >> "$GITHUB_OUTPUT"' in str(resolve_ref["run"])
        pull = _step(gates[job], "Pull the image the smoke passed")
        assert pull["env"]["SOURCE"] == "${{ inputs.image }}"
    publish_gates = jobs["container-gates"]
    assert str(publish_gates["uses"]).startswith("./.github/workflows/_container-gates.yml")
    assert publish_gates["with"]["image"] == "${{ needs.resolve.outputs.source }}"
    assert publish_gates["with"]["checkout-ref"] == "${{ needs.resolve.outputs.commit }}"
    assert publish_gates["with"]["previous-mode"] == "walk"
    assert publish_gates["with"]["image-base"] == "${{ needs.resolve.outputs.image }}"
    release_gates = _load_yaml(RELEASE_GATES)["jobs"]["container-gates"]
    assert str(release_gates["uses"]).startswith("./.github/workflows/_container-gates.yml")
    assert release_gates["with"]["image"] == "${{ needs.container.outputs.image }}"
    assert release_gates["with"]["previous-mode"] == "latest"
    release_container = _load_yaml(RELEASE_GATES)["jobs"]["container"]
    assert release_container["outputs"]["image"] == "${{ steps.push.outputs.image }}"
    push_step = _step(release_container, "Push the tested image under its commit")
    assert push_step.get("id") == "push"
    assert 'echo "image=$image:sha-$SHA" >> "$GITHUB_OUTPUT"' in str(push_step["run"])

    promote = _step(jobs["publish"], "Promote the tested digest to the version tags")
    assert promote["env"]["SOURCE"] == "${{ needs.container.outputs.source }}"

    assert "pull_request" not in PUBLISH.read_text(encoding="utf-8")


# A gate starts the app image to prove the release boots. A run that names the
# ``fake`` provider is the development stand-in, so it must carry the switch
# that allows it; a separate run names no provider at all and proves the bare
# start. The DB parts (NARRE_DB_*) are left out of ``ext-incomplete`` on
# purpose: it proves the app refuses an incomplete database configuration.
FAKE_PROVIDER = re.compile(r"(?:-e|--env)\s+NARRE_(?:LLM|EMBEDDING)_PROVIDER=fake\b")
ALLOW_FAKE = re.compile(r"(?:-e|--env)\s+NARRE_ALLOW_FAKE=1\b")
BARE_RUN = "smoke-bare"
PROVIDER_ENV = ("NARRE_ALLOW_FAKE", "NARRE_LLM_PROVIDER", "NARRE_EMBEDDING_PROVIDER")

# The database containers are the other `docker run -d` in these gate jobs.
DATABASE_IMAGES = ("postgres:", "pgvector/")


def _detached_app_runs(path: Path) -> list[tuple[str, str]]:
    """Every detached app container ``path`` starts, with its job/step source."""
    data = _load_yaml(path)
    # Workflows keep steps under jobs.<name>.steps; composite actions under
    # runs.steps. Scanning both keeps the container gate's smoke action in the
    # same guard as the gates that inline their docker commands.
    jobs: dict[str, Any] = data.get("jobs") or {"action": data.get("runs", {})}
    runs: list[tuple[str, str]] = []
    for job_name, job in jobs.items():
        for step in _steps(job):
            # The shell splits a command over continuations; the image is the
            # last word, and an inline comment may follow it. Only the literal
            # `docker run -d ` form is used in these gates.
            shell = str(step.get("run", "")).replace("\\\n", " ")
            for command in shell.splitlines():
                if "docker run -d " not in command:
                    continue
                image = command.split(" # ")[0].split()[-1]
                if image.startswith(DATABASE_IMAGES):
                    continue
                runs.append((str(job_name), command))
    return runs


@pytest.mark.parametrize(
    "workflow",
    [CONTAINER_GATES, CONTAINER_SMOKE, CONTAINER_UPGRADE],
    ids=["container-gates", "container-smoke", "container-upgrade"],
)
def test_every_fake_app_container_carries_the_development_switch(workflow: Path) -> None:
    app_runs = _detached_app_runs(workflow)
    assert app_runs, f"{workflow.name}: no detached app containers found"

    names = {
        command.split("--name ", 1)[1].split()[0] for _, command in app_runs if "--name " in command
    }
    expected = {
        CONTAINER_GATES: {
            "e2e-app",
            "readiness-app",
            "ext-user",
            "ext-incomplete",
        },
        CONTAINER_SMOKE: {"smoke-app", BARE_RUN},
        # The upgrade action names both containers per run from its token.
        CONTAINER_UPGRADE: {'"$app"', '"$pg"'},
    }[workflow]
    assert expected <= names, (
        f"{workflow.name}: detached app containers changed; "
        f"update the guard if intentional: {names}"
    )

    fake_runs = [(job, command) for job, command in app_runs if FAKE_PROVIDER.search(command)]
    assert fake_runs, f"{workflow.name}: no fake-provider run found"

    missing = [
        f"{workflow.name} {job}: {command.strip()}"
        for job, command in fake_runs
        if not ALLOW_FAKE.search(command)
    ]
    assert not missing, "these fake app containers would refuse to start:\n" + "\n".join(missing)


def test_the_plain_gate_passes_the_database_credentials_to_the_migration_command() -> None:
    # The plain-PostgreSQL step must fail on the missing extension in the
    # migration command's own logs, not on authentication: the migrate run
    # gets the privileged URL and runtime role through a private env file,
    # with no password in argv.
    plain = _step(
        _load_yaml(CONTAINER_GATES)["jobs"]["container-external"],
        "A plain PostgreSQL is refused by name",
    )
    run = str(plain.get("run", ""))
    assert "NARRE_MIGRATION_DATABASE_URL=postgresql+asyncpg://narrare:narrare@ext-plain" in run
    assert "NARRE_DB_USER=narrare_app" in run
    assert "NARRE_DB_PASSWORD=" in run
    assert "--env-file" in run
    assert "-m app.kernel.db.migrate" in run
    assert "-e NARRE_DB_PASSWORD=" not in run
    assert "-e NARRE_SECRET_KEY=" not in run
    assert "cannot provide the extension" in run
    assert "'vector'" in run


def test_the_smoke_starts_a_bare_container_without_a_provider_or_switch() -> None:
    bare = [command for _, command in _detached_app_runs(CONTAINER_SMOKE) if BARE_RUN in command]
    assert len(bare) == 1, f"expected one {BARE_RUN} run, found {len(bare)}"
    command = bare[0]
    for name in PROVIDER_ENV:
        assert not re.search(rf"(?:-e|--env)\s+{name}=", command), (
            f"{BARE_RUN} names {name}, so it does not prove a bare start: {command.strip()}"
        )


def test_the_smoke_configures_both_fake_providers() -> None:
    smoke = [
        command for _, command in _detached_app_runs(CONTAINER_SMOKE) if "smoke-app" in command
    ]
    assert len(smoke) == 1, f"expected one smoke-app run, found {len(smoke)}"
    command = smoke[0]
    for name in ("NARRE_LLM_PROVIDER", "NARRE_EMBEDDING_PROVIDER"):
        assert re.search(rf"(?:-e|--env)\s+{name}=fake\b", command), (
            f"the configured smoke does not name {name}=fake: {command.strip()}"
        )


def test_the_bare_start_step_asserts_the_driver_response() -> None:
    action = _load_yaml(CONTAINER_SMOKE)
    bare_steps = [
        step
        for step in _steps(action["runs"])
        if "docker run -d --name smoke-bare" in str(step.get("run", ""))
    ]
    assert len(bare_steps) == 1, f"expected one {BARE_RUN} start step, found {len(bare_steps)}"
    run = str(bare_steps[0]["run"])
    assert 'driver=$(curl -sf "http://127.0.0.1:$bare_port/api/settings/driver")' in run
    assert 'if [ "$driver" != \'{"kind":"unconfigured","fakeAllowed":false}\' ]; then' in run
    assert "exit 1" in run


def test_release_notes_are_read_before_they_are_edited() -> None:
    jobs = _load_yaml(PUBLISH)["jobs"]

    for step in _steps(jobs["publish"]):
        run = str(step.get("run", ""))
        if "--notes-file" not in run:
            continue
        assert "<(" not in run, f"{step.get('name')!r} uses process substitution"
        assert run.index("gh release view") < run.index("gh release edit")


def _fake_tools(
    tmp_path: Path,
    releases: list[str],
    existing: set[str],
    inspect_error: str = "",
    draft: str = "true",
    view_status: int = 0,
    *,
    owner_type: str = "Organization",
    active_tags: list[str] | None = None,
) -> tuple[Path, Path, Path]:
    """A PATH holding a ``gh`` that answers releases and packages, and a ``docker``."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "releases").write_text("".join(f"{tag}\n" for tag in releases), encoding="utf-8")
    (tmp_path / "active-tags").write_text(
        "".join(f"{tag}\n" for tag in active_tags or []), encoding="utf-8"
    )
    (tmp_path / "owner-type").write_text(f"{owner_type}\n", encoding="utf-8")
    (tmp_path / "existing").write_text(
        "".join(f"{image}\n" for image in sorted(existing)), encoding="utf-8"
    )
    gh_log = tmp_path / "gh-log"
    gh_log.write_text("", encoding="utf-8")
    docker_log = tmp_path / "docker-log"
    docker_log.write_text("", encoding="utf-8")

    gh = bin_dir / "gh"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'printf \'%s\\n\' "$*" >> "$FAKE_GH_LOG"\n'
        'if [ "${1:-}" = api ]; then\n'
        '  case "$*" in\n'
        '    *" --paginate "*)\n'
        '      if [ "${FAKE_TAGS_STATUS:-0}" != 0 ]; then exit "${FAKE_TAGS_STATUS}"; fi\n'
        '      cat "$FAKE_ACTIVE_TAGS"\n'
        "      exit 0\n"
        "      ;;\n"
        '    *" --jq .owner.type"*)\n'
        '      if [ "${FAKE_OWNER_STATUS:-0}" != 0 ]; then exit "${FAKE_OWNER_STATUS}"; fi\n'
        '      cat "$FAKE_OWNER_TYPE"\n'
        "      exit 0\n"
        "      ;;\n"
        "  esac\n"
        "  exit 1\n"
        "fi\n"
        'if [ "${1:-}" = release ] && [ "${2:-}" = view ]; then\n'
        '  if [ "${FAKE_VIEW_STATUS:-0}" != 0 ]; then exit "${FAKE_VIEW_STATUS}"; fi\n'
        '  case " $* " in\n'
        '    *" --json body "*) cat "${FAKE_BODY:?}"; exit 0 ;;\n'
        "  esac\n"
        "  printf '%s\\n' \"${FAKE_DRAFT:-true}\"\n"
        "  exit 0\n"
        "fi\n"
        'if [ "${1:-}" = release ] && [ "${2:-}" = edit ]; then\n'
        '  if [ "${FAKE_EDIT_STATUS:-0}" != 0 ]; then exit "${FAKE_EDIT_STATUS}"; fi\n'
        '  previous=""\n'
        '  for argument in "$@"; do\n'
        '    if [ "$previous" = --notes-file ]; then\n'
        '      cp "$argument" "${FAKE_NOTES_OUT:?}"; exit 0\n'
        "    fi\n"
        '    previous="$argument"\n'
        "  done\n"
        "  exit 0\n"
        "fi\n"
        'if [ "${1:-}" = release ] && [ "${2:-}" = list ]; then\n'
        '  cat "$FAKE_RELEASES"\n'
        "  exit 0\n"
        "fi\n"
        "exit 1\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)

    docker = bin_dir / "docker"
    docker.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'printf \'%s\\n\' "$*" >> "$FAKE_DOCKER_LOG"\n'
        'if [ "${1:-}" = buildx ] && [ "${2:-}" = imagetools ] && [ "${3:-}" = create ]; then\n'
        "  count=0\n"
        '  if [ -f "${FAKE_DOCKER_COUNTER:?}" ]; then count=$(cat "${FAKE_DOCKER_COUNTER:?}"); fi\n'
        "  count=$((count + 1))\n"
        '  printf \'%s\\n\' "$count" > "${FAKE_DOCKER_COUNTER:?}"\n'
        '  if [ "${FAKE_CREATE_FAIL_ON:-0}" = "$count" ]; then exit 1; fi\n'
        "  exit 0\n"
        "fi\n"
        'if [ "${1:-}" = buildx ] && [ "${2:-}" = imagetools ] && [ "${3:-}" = inspect ]; then\n'
        '  image="${4:-}"\n'
        '  if grep -qxF "$image" "$FAKE_EXISTING"; then exit 0; fi\n'
        '  if [ -n "${FAKE_INSPECT_ERROR:-}" ]; then\n'
        "    printf '%s\\n' \"$FAKE_INSPECT_ERROR\" >&2\n"
        "  else\n"
        "    printf 'ERROR: %s: not found\\n' \"$image\" >&2\n"
        "  fi\n"
        "  exit 1\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    return bin_dir, gh_log, docker_log


def _base_env(bin_dir: Path, tmp_path: Path, output: Path) -> dict[str, str]:
    return {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GH_TOKEN": "token-123",
        "GH_REPO": "Owner/Repo",
        "GITHUB_OUTPUT": str(output),
        "FAKE_GH_LOG": str(tmp_path / "gh-log"),
        "FAKE_DOCKER_LOG": str(tmp_path / "docker-log"),
        "FAKE_RELEASES": str(tmp_path / "releases"),
        "FAKE_ACTIVE_TAGS": str(tmp_path / "active-tags"),
        "FAKE_OWNER_TYPE": str(tmp_path / "owner-type"),
        "FAKE_EXISTING": str(tmp_path / "existing"),
        "FAKE_INSPECT_ERROR": "",
        "FAKE_OWNER_STATUS": "0",
        "FAKE_TAGS_STATUS": "0",
        "FAKE_CREATE_FAIL_ON": "0",
        "FAKE_DOCKER_COUNTER": str(tmp_path / "docker-count"),
    }


def _run_previous_lookup(
    tmp_path: Path,
    releases: list[str],
    existing: set[str],
    inspect_error: str = "",
    mode: str = "walk",
) -> tuple[subprocess.CompletedProcess[str], Path, Path, Path]:
    step = _step(
        _load_yaml(CONTAINER_GATES)["jobs"]["container-upgrade"],
        "Find the previous release's image",
    )
    run = step.get("run")
    assert isinstance(run, str), "the previous-release step has no shell script"

    bin_dir, gh_log, docker_log = _fake_tools(tmp_path, releases, existing, inspect_error)
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "MODE": mode,
        "IMAGE_BASE": "ghcr.io/owner/repo",
        "GITHUB_REPOSITORY": "Owner/Repo",
        "FAKE_INSPECT_ERROR": inspect_error,
        "FAKE_VIEW_STATUS": "0",
        "FAKE_DRAFT": "true",
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, output, docker_log, gh_log


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("git")
    assert executable is not None, "git is required to build the fixture repository"
    return subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [executable, *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _resolve_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("fixture\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: fixture")
    return repo, _git(repo, "rev-parse", "HEAD").stdout.strip()


def _run_resolve(
    tmp_path: Path,
    *,
    draft: str = "true",
    view_status: int = 0,
    attempts: int = 2,
    tag_input: str = "",
    ref_name: str = "v1.2.3",
    event_sha: str | None = None,
) -> tuple[subprocess.CompletedProcess[str], Path, str]:
    step = _step(_load_yaml(PUBLISH)["jobs"]["resolve"], "Resolve the tag and wait for its draft")
    run = step.get("run")
    assert isinstance(run, str), "the resolve step has no shell script"

    repo, sha = _resolve_repo(tmp_path)
    bin_dir, _gh_log, _docker_log = _fake_tools(
        tmp_path, [], set(), draft=draft, view_status=view_status
    )
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "GITHUB_REPOSITORY": "Owner/Repo",
        "TAG_INPUT": tag_input,
        "REF_NAME": ref_name,
        "DRAFT_WAIT_ATTEMPTS": str(attempts),
        "DRAFT_WAIT_INTERVAL_SECONDS": "0",
        "FAKE_VIEW_STATUS": str(view_status),
        "FAKE_DRAFT": draft,
        "GITHUB_SHA": sha if event_sha is None else event_sha,
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, output, sha


def test_previous_release_falls_back_to_an_older_existing_image(tmp_path: Path) -> None:
    completed, output, docker_log, gh_log = _run_previous_lookup(
        tmp_path,
        releases=["v0.6.1", "v0.6.0", "v0.3.1"],
        existing={"ghcr.io/owner/repo:0.3.1"},
    )

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {"image": "ghcr.io/owner/repo:0.3.1"}
    calls = docker_log.read_text(encoding="utf-8")
    assert "pull ghcr.io/owner/repo:0.3.1" in calls
    assert "pull ghcr.io/owner/repo:0.6.1" not in calls
    gh_calls = gh_log.read_text(encoding="utf-8")
    assert "--exclude-drafts" in gh_calls
    assert "--limit 100" in gh_calls


def test_no_releases_skips_the_upgrade(tmp_path: Path) -> None:
    completed, output, docker_log, _gh_log = _run_previous_lookup(
        tmp_path, releases=[], existing=set()
    )

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {}
    assert "pull" not in docker_log.read_text(encoding="utf-8")
    assert "first container release" in completed.stdout


def test_no_release_with_an_image_skips_the_upgrade(tmp_path: Path) -> None:
    completed, output, docker_log, _gh_log = _run_previous_lookup(
        tmp_path, releases=["v0.6.1", "v0.6.0"], existing=set()
    )

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {}
    assert "pull" not in docker_log.read_text(encoding="utf-8")


def test_an_inspect_error_other_than_not_found_fails(tmp_path: Path) -> None:
    completed, output, _docker_log, _gh_log = _run_previous_lookup(
        tmp_path,
        releases=["v0.6.1"],
        existing=set(),
        inspect_error="unauthorized: authentication required",
    )

    assert completed.returncode != 0
    assert _outputs(output) == {}
    assert "unauthorized" in completed.stdout + completed.stderr


def test_latest_previous_release_resolves_its_image(tmp_path: Path) -> None:
    completed, output, docker_log, gh_log = _run_previous_lookup(
        tmp_path,
        releases=["v1.2.3"],
        existing={"ghcr.io/owner/repo:1.2.3"},
        mode="latest",
    )

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {"image": "ghcr.io/owner/repo:1.2.3"}
    assert "pull ghcr.io/owner/repo:1.2.3" in docker_log.read_text(encoding="utf-8")
    gh_calls = gh_log.read_text(encoding="utf-8")
    assert "--limit 1" in gh_calls
    assert "--limit 100" not in gh_calls


def test_latest_previous_release_skips_when_there_is_none(tmp_path: Path) -> None:
    completed, output, docker_log, _gh_log = _run_previous_lookup(
        tmp_path, releases=[], existing=set(), mode="latest"
    )

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {}
    assert "pull" not in docker_log.read_text(encoding="utf-8")
    assert "first container release" in completed.stdout


def test_latest_previous_release_skips_when_its_image_is_absent(tmp_path: Path) -> None:
    completed, output, docker_log, _gh_log = _run_previous_lookup(
        tmp_path, releases=["v1.2.3"], existing=set(), mode="latest"
    )

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {}
    assert "pull" not in docker_log.read_text(encoding="utf-8")
    assert "no image for v1.2.3" in completed.stdout


def test_latest_previous_release_fails_on_a_registry_error(tmp_path: Path) -> None:
    completed, output, _docker_log, _gh_log = _run_previous_lookup(
        tmp_path,
        releases=["v1.2.3"],
        existing=set(),
        inspect_error="unauthorized: authentication required",
        mode="latest",
    )

    assert completed.returncode != 0
    assert _outputs(output) == {}


def test_an_unknown_previous_mode_fails_closed(tmp_path: Path) -> None:
    completed, output, _docker_log, _gh_log = _run_previous_lookup(
        tmp_path, releases=["v1.2.3"], existing=set(), mode="bogus"
    )

    assert completed.returncode != 0
    assert _outputs(output) == {}
    assert "unknown previous-mode" in completed.stdout + completed.stderr


def test_resolve_waits_for_the_draft_and_exports_the_tag_identity(tmp_path: Path) -> None:
    completed, output, sha = _run_resolve(tmp_path)

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {
        "tag": "v1.2.3",
        "version": "1.2.3",
        "commit": sha,
        "image": "ghcr.io/owner/repo",
        "major_minor": "1.2",
        "source": f"ghcr.io/owner/repo:sha-{sha}",
    }


def test_resolve_refuses_an_already_published_release(tmp_path: Path) -> None:
    completed, output, _sha = _run_resolve(tmp_path, draft="false")

    assert completed.returncode != 0
    assert "already published" in completed.stdout
    assert _outputs(output) == {}


def test_resolve_fails_when_the_draft_never_appears(tmp_path: Path) -> None:
    completed, output, _sha = _run_resolve(tmp_path, view_status=1, attempts=2)

    assert completed.returncode != 0
    assert "no GitHub Release" in completed.stdout
    assert _outputs(output) == {}


def test_publish_keeps_the_release_security_envelope() -> None:
    workflow = _load_yaml(PUBLISH)
    publish = workflow["jobs"]["publish"]

    assert workflow["concurrency"]["cancel-in-progress"] == "false"
    assert publish["environment"] == "release"
    assert publish["permissions"]["id-token"] == "write"
    # Deliberate since the SBOM/provenance attestation landed: the grant is
    # pinned to this job, whose attestation steps the test below names.
    assert publish["permissions"]["attestations"] == "write"


def test_publish_attests_the_promoted_digest() -> None:
    publish = _load_yaml(PUBLISH)["jobs"]["publish"]
    steps = _steps(publish)
    names = [str(step.get("name", "")) for step in steps]

    sign = _step(publish, "Sign the promoted image (keyless, Sigstore)")
    assert sign.get("id") == "sign"
    assert 'echo "digest=$digest" >> "$GITHUB_OUTPUT"' in str(sign.get("run", ""))

    syft = _step(publish, "Generate the SBOM for the promoted digest (Syft)")
    assert str(syft.get("uses", "")).startswith("anchore/sbom-action@")
    syft_pinned = str(syft["uses"]).split("@", 1)[1]
    assert re.fullmatch(r"[0-9a-f]{40}", syft_pinned), "syft action is not SHA-pinned"
    syft_with = syft["with"]
    assert syft_with["image"] == (
        "${{ needs.resolve.outputs.image }}@${{ steps.sign.outputs.digest }}"
    )
    assert str(syft_with["syft-version"]).startswith("v"), "Syft must be version-pinned"
    assert syft_with["upload-artifact"] == "false"
    assert syft_with["upload-release-assets"] == "false"
    assert syft_with["output-file"] == "sbom.spdx.json"

    for name, prefix in (
        ("Attest the SBOM for the promoted digest", "actions/attest@"),
        ("Attest the build provenance of the promoted digest", "actions/attest-build-provenance@"),
    ):
        step = _step(publish, name)
        assert str(step.get("uses", "")).startswith(prefix), name
        pinned = str(step["uses"]).split("@", 1)[1]
        assert re.fullmatch(r"[0-9a-f]{40}", pinned), f"{name}: action is not SHA-pinned"
        assert step["with"]["subject-name"] == "${{ needs.resolve.outputs.image }}"
        assert step["with"]["subject-digest"] == "${{ steps.sign.outputs.digest }}"
        assert step["with"]["push-to-registry"] == "true"

    sbom_attest = _step(publish, "Attest the SBOM for the promoted digest")
    assert sbom_attest["with"]["sbom-path"] == "sbom.spdx.json"

    order = [
        names.index("Sign the promoted image (keyless, Sigstore)"),
        names.index("Generate the SBOM for the promoted digest (Syft)"),
        names.index("Attest the SBOM for the promoted digest"),
        names.index("Attest the build provenance of the promoted digest"),
        names.index("Remove stale workflow blocks from the draft notes"),
    ]
    assert order == sorted(order), "attestations must sit between signing and the notes"


def test_resolve_refuses_an_event_commit_that_is_not_the_tag_commit() -> None:
    # attest-build-provenance records github.sha as the source commit; an
    # event whose sha is not the tag's commit would attest a source that
    # did not produce the image. Resolve refuses before anything builds.
    resolve = _load_yaml(PUBLISH)["jobs"]["resolve"]
    run = str(_step(resolve, "Resolve the tag and wait for its draft").get("run", ""))
    assert '"$GITHUB_SHA" != "$commit"' in run
    assert "refusing to publish a provenance that would name the wrong source" in run


def test_a_moved_tag_fails_resolve_before_any_build(tmp_path: Path) -> None:
    completed, _output, _sha = _run_resolve(tmp_path, event_sha="0" * 40)
    assert completed.returncode != 0
    assert "event commit" in completed.stdout + completed.stderr


def test_a_successful_retry_drops_stale_workflow_blocks_first() -> None:
    publish = _load_yaml(PUBLISH)["jobs"]["publish"]
    names = [step.get("name") for step in _steps(publish)]

    assert "Remove stale workflow blocks from the draft notes" in names
    assert names.index("Remove stale workflow blocks from the draft notes") < names.index(
        "Record the digest and the size in the draft notes"
    )
    assert names.index("Record the digest and the size in the draft notes") < names.index(
        "Record the internal-commit count in the draft notes"
    )
    assert names.index("Record the internal-commit count in the draft notes") < names.index(
        "Say so when the promotion did not happen"
    )


def _run_notes_cleanup(tmp_path: Path, body: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    steps = _steps(_load_yaml(PUBLISH)["jobs"]["publish"])
    cleanup = next(
        (
            step
            for step in steps
            if step.get("name") == "Remove stale workflow blocks from the draft notes"
        ),
        None,
    )
    assert cleanup is not None, "publish has no stale-notes cleanup step"
    run = cleanup.get("run")
    assert isinstance(run, str), "the stale-warning cleanup step has no shell script"

    bin_dir, _gh_log, _docker_log = _fake_tools(tmp_path, [], set())
    body_path = tmp_path / "draft-body"
    body_path.write_text(body, encoding="utf-8")
    notes_out = tmp_path / "edited-notes"
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "TAG": "v1.2.3",
        "FAKE_BODY": str(body_path),
        "FAKE_NOTES_OUT": str(notes_out),
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, notes_out


def test_warning_cleanup_removes_only_the_workflow_block(tmp_path: Path) -> None:
    body = (
        "## What's Changed\n"
        "\n"
        "* a real change by @someone in #1\n"
        "\n"
        "---\n"
        "**⚠ No image was published.** ghcr.io/owner/repo was not promoted; "
        "the Release stays a draft. See the Publish workflow run for the failing step.\n"
    )

    completed, notes_out = _run_notes_cleanup(tmp_path, body)

    assert completed.returncode == 0, completed.stderr
    assert notes_out.exists(), "the successful retry did not rewrite the draft notes"
    assert notes_out.read_text(encoding="utf-8") == (
        "## What's Changed\n\n* a real change by @someone in #1\n"
    )


def test_cleanup_removes_an_old_digest_block(tmp_path: Path) -> None:
    body = (
        "## What's Changed\n"
        "\n"
        "* a real change by @someone in #1\n"
        "\n"
        "---\n"
        "**Image:** `ghcr.io/owner/repo:0.5.0` · digest `sha256:old` · "
        "candidate size 100 bytes · pull by digest for production.\n"
        "The image was built from tag `v0.5.0` and gated by the tag workflow; "
        "every tag this run promoted names this digest.\n"
    )

    completed, notes_out = _run_notes_cleanup(tmp_path, body)

    assert completed.returncode == 0, completed.stderr
    assert notes_out.exists(), "the successful retry did not rewrite the draft notes"
    assert notes_out.read_text(encoding="utf-8") == (
        "## What's Changed\n\n* a real change by @someone in #1\n"
    )


def test_cleanup_removes_an_old_internal_commits_block(tmp_path: Path) -> None:
    body = (
        "## What's Changed\n"
        "\n"
        "* a real change by @someone in #1\n"
        "\n"
        "---\n"
        "**Internal commits:** 2 additional internal commits are not listed above "
        "— see the [full comparison](https://github.com/Owner/Repo/compare/v0.9.0...v1.2.3).\n"
    )

    completed, notes_out = _run_notes_cleanup(tmp_path, body)

    assert completed.returncode == 0, completed.stderr
    assert notes_out.exists(), "the successful retry did not rewrite the draft notes"
    assert notes_out.read_text(encoding="utf-8") == (
        "## What's Changed\n\n* a real change by @someone in #1\n"
    )


def _run_internal_count(
    tmp_path: Path, predecessor: str, subjects: list[str]
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    step = _step(
        _load_yaml(PUBLISH)["jobs"]["resolve"],
        "Count internal commits since the previous tag",
    )
    run = step.get("run")
    assert isinstance(run, str), "the internal-commit count step has no shell script"

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    git = bin_dir / "git"
    git.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'if [ "${1:-}" = describe ]; then\n'
        '  if [ -z "${FAKE_PREV:-}" ]; then exit 128; fi\n'
        "  printf '%s\\n' \"$FAKE_PREV\"\n"
        "  exit 0\n"
        "fi\n"
        'if [ "${1:-}" = log ]; then\n'
        '  cat "$FAKE_SUBJECTS"\n'
        "  exit 0\n"
        "fi\n"
        "exit 1\n",
        encoding="utf-8",
    )
    git.chmod(0o755)
    subjects_path = tmp_path / "subjects"
    subjects_path.write_text("".join(f"{subject}\n" for subject in subjects), encoding="utf-8")
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GITHUB_OUTPUT": str(output),
        "TAG": "v1.0.0",
        "FAKE_PREV": predecessor,
        "FAKE_SUBJECTS": str(subjects_path),
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, _outputs(output)


def test_internal_commit_count_counts_only_internal_subjects(tmp_path: Path) -> None:
    completed, outputs = _run_internal_count(
        tmp_path,
        "v0.9.0",
        [
            "feat(writing): x",
            "chore(ci): y",
            "refactor!: z",
            "fix: w",
            "docs: v",
            "revert: u",
        ],
    )

    assert completed.returncode == 0, completed.stderr
    assert outputs == {"internal_commits": "2", "previous_tag": "v0.9.0"}


def test_internal_commit_count_is_empty_without_a_predecessor(tmp_path: Path) -> None:
    completed, outputs = _run_internal_count(tmp_path, "", ["chore: y"])

    assert completed.returncode == 0, completed.stderr
    assert outputs == {"internal_commits": "", "previous_tag": ""}


def test_internal_commit_count_is_zero_when_no_subject_matches(tmp_path: Path) -> None:
    completed, outputs = _run_internal_count(
        tmp_path, "v0.9.0", ["feat(writing): x", "fix: w", "revert: u"]
    )

    assert completed.returncode == 0, completed.stderr
    assert outputs == {"internal_commits": "0", "previous_tag": "v0.9.0"}


def test_the_internal_commit_count_uses_real_git_history(tmp_path: Path) -> None:
    repo = tmp_path / "history-repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")

    def commit(name: str, message: str) -> None:
        (repo / name).write_text(f"{name}\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", message)

    # Before the first tag: outside the counted range.
    commit("a.txt", "chore: before the first tag")
    _git(repo, "tag", "v0.9.0")
    _git(repo, "checkout", "-b", "side")
    commit("side.txt", "feat(writing): side work")
    _git(repo, "checkout", "main")
    commit("b.txt", "feat(writing): main work")
    commit("c.txt", "chore(ci): tidy")
    # The merge subject is internal-shaped: only --no-merges keeps it out.
    _git(repo, "merge", "--no-ff", "-m", "chore: merge the side branch", "side")
    commit("d.txt", "refactor!: reshape the plugin")
    _git(repo, "tag", "v0.10.0")

    step = _step(
        _load_yaml(PUBLISH)["jobs"]["resolve"],
        "Count internal commits since the previous tag",
    )
    run = step.get("run")
    assert isinstance(run, str), "the internal-commit count step has no shell script"
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "GITHUB_OUTPUT": str(output), "TAG": "v0.10.0"},
    )

    assert completed.returncode == 0, completed.stderr
    assert _outputs(output) == {"internal_commits": "2", "previous_tag": "v0.9.0"}


def _run_internal_note(
    tmp_path: Path,
    body: str,
    count: str,
    previous_tag: str,
    *,
    view_status: int = 0,
    edit_status: int = 0,
) -> tuple[subprocess.CompletedProcess[str], Path]:
    step = _step(
        _load_yaml(PUBLISH)["jobs"]["publish"],
        "Record the internal-commit count in the draft notes",
    )
    run = step.get("run")
    assert isinstance(run, str), "the internal-commit note step has no shell script"

    bin_dir, _gh_log, _docker_log = _fake_tools(tmp_path, [], set())
    body_path = tmp_path / "draft-body"
    body_path.write_text(body, encoding="utf-8")
    notes_out = tmp_path / "edited-notes"
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "TAG": "v1.0.0",
        "INTERNAL_COMMITS": count,
        "PREVIOUS_TAG": previous_tag,
        "GITHUB_REPOSITORY": "Owner/Repo",
        "FAKE_BODY": str(body_path),
        "FAKE_NOTES_OUT": str(notes_out),
        "FAKE_VIEW_STATUS": str(view_status),
        "FAKE_EDIT_STATUS": str(edit_status),
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, notes_out


@pytest.mark.parametrize(
    ("count", "sentence"),
    [
        ("2", "2 additional internal commits are not listed above"),
        ("1", "1 additional internal commit is not listed above"),
    ],
)
def test_the_internal_commit_footnote_is_appended(
    tmp_path: Path, count: str, sentence: str
) -> None:
    body = "## What's Changed\n\n* a real change by @someone in #1\n"

    completed, notes_out = _run_internal_note(tmp_path, body, count, "v0.9.0")

    assert completed.returncode == 0, completed.stderr
    assert notes_out.exists(), "the internal-commit footnote was not recorded"
    assert notes_out.read_text(encoding="utf-8") == (
        body
        + "\n---\n"
        + f"**Internal commits:** {sentence} — see the [full comparison]"
        + "(https://github.com/Owner/Repo/compare/v0.9.0...v1.0.0).\n"
    )


@pytest.mark.parametrize("count", ["", "0"])
def test_no_internal_commit_footnote_without_a_count(tmp_path: Path, count: str) -> None:
    body = "## What's Changed\n\n* a real change by @someone in #1\n"

    completed, notes_out = _run_internal_note(tmp_path, body, count, "v0.9.0")

    assert completed.returncode == 0, completed.stderr
    assert not notes_out.exists(), "notes were edited without internal commits"


def test_the_internal_commit_footnote_ignores_a_failed_notes_read(tmp_path: Path) -> None:
    body = "## What's Changed\n\n* a real change by @someone in #1\n"

    completed, notes_out = _run_internal_note(tmp_path, body, "2", "v0.9.0", view_status=1)

    assert completed.returncode == 0, completed.stderr
    assert "::warning::" in completed.stdout + completed.stderr
    assert not notes_out.exists(), "notes were edited after a failed read"


def test_the_internal_commit_footnote_ignores_a_failed_notes_edit(tmp_path: Path) -> None:
    body = "## What's Changed\n\n* a real change by @someone in #1\n"

    completed, notes_out = _run_internal_note(tmp_path, body, "2", "v0.9.0", edit_status=1)

    assert completed.returncode == 0, completed.stderr
    assert "::warning::" in completed.stdout + completed.stderr
    assert not notes_out.exists(), "notes were edited after a failed edit"


def test_the_internal_commit_count_flows_from_resolve_to_the_notes() -> None:
    jobs = _load_yaml(PUBLISH)["jobs"]
    count_step = _step(jobs["resolve"], "Count internal commits since the previous tag")

    assert count_step["id"] == "internal"
    assert count_step["env"]["TAG"] == "${{ steps.resolve.outputs.tag }}"
    outputs = jobs["resolve"]["outputs"]
    assert outputs["internal_commits"] == "${{ steps.internal.outputs.internal_commits }}"
    assert outputs["previous_tag"] == "${{ steps.internal.outputs.previous_tag }}"
    checkout = _steps(jobs["resolve"])[0]
    assert checkout["with"]["fetch-depth"] == "0"
    note = _step(jobs["publish"], "Record the internal-commit count in the draft notes")
    assert note["env"]["INTERNAL_COMMITS"] == "${{ needs.resolve.outputs.internal_commits }}"
    assert note["env"]["PREVIOUS_TAG"] == "${{ needs.resolve.outputs.previous_tag }}"


def test_warning_cleanup_leaves_clean_notes_unedited(tmp_path: Path) -> None:
    body = "## What's Changed\n\n* a real change by @someone in #1\n"

    completed, notes_out = _run_notes_cleanup(tmp_path, body)

    assert completed.returncode == 0, completed.stderr
    assert not notes_out.exists(), "clean notes were rewritten without a stale block"
    assert "no stale workflow block" in completed.stdout


SHARED_TAG_STEP = "Choose the shared tags this release may move"
PROMOTE_STEP = "Promote the tested digest to the version tags"
PUBLISH_STEP = "Publish the draft"


def _publish_steps() -> list[dict[str, Any]]:
    return _steps(_load_yaml(PUBLISH)["jobs"]["publish"])


def _run_shared_tags(
    tmp_path: Path,
    active: list[str],
    *,
    version: str = "0.6.2",
    owner_type: str = "Organization",
    owner_status: int = 0,
    tags_status: int = 0,
    repository: str = "Owner/Repo",
) -> tuple[subprocess.CompletedProcess[str], dict[str, str], str]:
    step = _step(_load_yaml(PUBLISH)["jobs"]["publish"], SHARED_TAG_STEP)
    run = step.get("run")
    assert isinstance(run, str), "the shared-tag step has no shell script"

    bin_dir, gh_log, _docker_log = _fake_tools(
        tmp_path, [], set(), owner_type=owner_type, active_tags=active
    )
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "VERSION": version,
        "GITHUB_REPOSITORY": repository,
        "FAKE_OWNER_STATUS": str(owner_status),
        "FAKE_TAGS_STATUS": str(tags_status),
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, _outputs(output), gh_log.read_text(encoding="utf-8")


def test_the_shared_tags_decision_wiring_is_exact() -> None:
    publish = _load_yaml(PUBLISH)["jobs"]["publish"]
    decision = _step(publish, SHARED_TAG_STEP)
    promote = _step(publish, PROMOTE_STEP)
    final = _step(publish, PUBLISH_STEP)

    assert decision["id"] == "shared"
    assert decision["env"]["VERSION"] == "${{ needs.resolve.outputs.version }}"
    assert promote["env"]["PROMOTE_MINOR"] == "${{ steps.shared.outputs.promote_minor }}"
    assert promote["env"]["PROMOTE_LATEST"] == "${{ steps.shared.outputs.promote_latest }}"
    assert final["env"]["LATEST"] == "${{ steps.shared.outputs.promote_latest }}"


@pytest.mark.parametrize(
    ("active", "version", "promote_minor", "promote_latest"),
    [
        # Nothing promoted yet: both shared tags may move.
        ([], "0.6.2", "true", "true"),
        # The candidate is newer than its line and overall.
        (["0.6.1"], "0.6.2", "true", "true"),
        # A newer promotion is already active, even if its Release is a draft.
        (["0.6.3"], "0.6.2", "false", "false"),
        # A newer line blocks only latest; the candidate tops its own line.
        (["0.7.0", "0.6.1"], "0.6.2", "true", "false"),
        # A newer version in both the line and overall blocks both.
        (["0.6.3", "0.7.0"], "0.6.2", "false", "false"),
        # Equality is not backward: a re-run may republish its own version.
        (["0.6.2"], "0.6.2", "true", "true"),
        # Patch numbers compare as numbers, not strings: 10 is newer than 9.
        (["0.6.9"], "0.6.10", "true", "true"),
        # Only strict MAJOR.MINOR.PATCH images count; aliases and sha tags do not.
        (
            ["latest", "0.6", "sha-abc123", "0.6.3-rc1", "nightly", "0.6.1"],
            "0.6.2",
            "true",
            "true",
        ),
    ],
)
def test_shared_tags_move_only_forward(
    tmp_path: Path,
    active: list[str],
    version: str,
    promote_minor: str,
    promote_latest: str,
) -> None:
    completed, outputs, _gh_log = _run_shared_tags(tmp_path, active, version=version)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert outputs == {
        "promote_minor": promote_minor,
        "promote_latest": promote_latest,
    }


def test_a_promoted_newer_draft_blocks_an_older_release(tmp_path: Path) -> None:
    # Its Release may still be a draft, but its promotion already moved tags.
    completed, outputs, _gh_log = _run_shared_tags(tmp_path, ["0.6.3"], version="0.6.2")

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert outputs == {"promote_minor": "false", "promote_latest": "false"}


def test_an_unpromoted_newer_draft_does_not_block_an_older_release(tmp_path: Path) -> None:
    # Its promotion never ran, so the package carries no 0.6.3 tag yet.
    completed, outputs, _gh_log = _run_shared_tags(tmp_path, ["0.6.1"], version="0.6.2")

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert outputs == {"promote_minor": "true", "promote_latest": "true"}


def test_the_decision_reads_active_package_tags(tmp_path: Path) -> None:
    completed, _decision_outputs, gh_log = _run_shared_tags(tmp_path, ["0.6.1"])

    assert completed.returncode == 0, completed.stdout + completed.stderr
    calls = [line.split() for line in gh_log.splitlines()]
    assert ["api", "repos/Owner/Repo", "--jq", ".owner.type"] in calls
    assert [
        "api",
        "--paginate",
        "orgs/Owner/packages/container/repo/versions?per_page=100&state=active",
        "--jq",
        ".[].metadata.container.tags[]?",
    ] in calls
    # The active package tags are the only version source: the draft-release
    # list is no longer consulted, under either spelling (`list`/`ls`).
    assert "release list" not in gh_log
    assert "release ls" not in gh_log
    assert not any(call[:2] in (["release", "list"], ["release", "ls"]) for call in calls)


def test_a_user_owner_reads_the_public_user_package_scope(tmp_path: Path) -> None:
    completed, _decision_outputs, gh_log = _run_shared_tags(tmp_path, ["0.6.1"], owner_type="User")

    assert completed.returncode == 0, completed.stdout + completed.stderr
    calls = [line.split() for line in gh_log.splitlines()]
    assert [
        "api",
        "--paginate",
        "users/Owner/packages/container/repo/versions",
        "--jq",
        ".[].metadata.container.tags[]?",
    ] in calls
    # The user endpoint documents no query at all: `--paginate` discovers the
    # pages, and the listing is public packages only.
    assert "users/Owner/packages/container/repo/versions?" not in gh_log


def test_an_unknown_owner_type_fails_closed(tmp_path: Path) -> None:
    completed, outputs, _gh_log = _run_shared_tags(tmp_path, [], owner_type="Enterprise")

    assert completed.returncode != 0
    assert outputs == {}, "an unknown owner type must not promote anything"


def test_an_empty_owner_type_fails_closed(tmp_path: Path) -> None:
    completed, outputs, _gh_log = _run_shared_tags(tmp_path, [], owner_type="")

    assert completed.returncode != 0
    assert outputs == {}, "an empty owner type must not promote anything"


def test_a_failed_owner_lookup_decides_nothing(tmp_path: Path) -> None:
    completed, outputs, _gh_log = _run_shared_tags(tmp_path, ["0.6.1"], owner_status=1)

    assert completed.returncode != 0
    assert outputs == {}, "a failed owner lookup must not promote anything"


def test_a_failed_package_listing_decides_nothing(tmp_path: Path) -> None:
    completed, outputs, _gh_log = _run_shared_tags(tmp_path, ["0.6.1"], tags_status=1)

    assert completed.returncode != 0
    assert outputs == {}, "a failed package listing must not promote anything"


def test_an_invalid_candidate_version_fails_closed(tmp_path: Path) -> None:
    completed, outputs, _gh_log = _run_shared_tags(tmp_path, ["0.6.1"], version="0.6.2-rc1")

    assert completed.returncode != 0
    assert outputs == {}, "a failed decision must not promote anything"
    assert "MAJOR.MINOR.PATCH" in completed.stdout + completed.stderr


def test_the_shared_tag_decision_runs_before_promotion() -> None:
    names = [step.get("name") for step in _publish_steps()]

    assert names.index(SHARED_TAG_STEP) < names.index(PROMOTE_STEP)
    assert names.index(SHARED_TAG_STEP) < names.index(PUBLISH_STEP)


def test_the_final_publish_job_serializes_every_tag_globally() -> None:
    publish = _load_yaml(PUBLISH)["jobs"]["publish"]
    concurrency = publish["concurrency"]

    group = str(concurrency["group"])
    assert group.strip(), "the promotion lane needs a name"
    assert "${{" not in group, "the promotion lane must be a constant shared by every tag"
    assert concurrency["cancel-in-progress"] == "false"


def _run_promotion(
    tmp_path: Path,
    promote_minor: str,
    promote_latest: str,
    *,
    fail_on: int = 0,
) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    step = _step(_load_yaml(PUBLISH)["jobs"]["publish"], PROMOTE_STEP)
    run = step.get("run")
    assert isinstance(run, str), "the promotion step has no shell script"

    bin_dir, _gh_log, docker_log = _fake_tools(tmp_path, [], set())
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "IMAGE": "ghcr.io/owner/repo",
        "SOURCE": "ghcr.io/owner/repo:sha-abc123",
        "VERSION": "0.6.2",
        "MAJOR_MINOR": "0.6",
        "PROMOTE_MINOR": promote_minor,
        "PROMOTE_LATEST": promote_latest,
        "FAKE_CREATE_FAIL_ON": str(fail_on),
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    calls = [line.split() for line in docker_log.read_text(encoding="utf-8").splitlines()]
    return completed, calls


@pytest.mark.parametrize(
    ("promote_minor", "promote_latest", "shared"),
    [
        ("false", "false", []),
        ("true", "false", ["ghcr.io/owner/repo:0.6"]),
        ("false", "true", ["ghcr.io/owner/repo:latest"]),
        (
            "true",
            "true",
            ["ghcr.io/owner/repo:0.6", "ghcr.io/owner/repo:latest"],
        ),
    ],
)
def test_promotion_creates_the_version_tag_then_the_allowed_shared_tags(
    tmp_path: Path,
    promote_minor: str,
    promote_latest: str,
    shared: list[str],
) -> None:
    completed, calls = _run_promotion(tmp_path, promote_minor, promote_latest)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert calls[0] == [
        "buildx",
        "imagetools",
        "create",
        "--tag",
        "ghcr.io/owner/repo:0.6.2",
        "ghcr.io/owner/repo:sha-abc123",
    ], "the release's own version tag always moves, first, from the candidate"
    if not shared:
        assert len(calls) == 1, "no shared tag was allowed, so there is no second call"
        return
    assert len(calls) == 2, "the shared tags move in one call after the version tag"
    expected_arguments = [value for tag in shared for value in ("--tag", tag)]
    assert calls[1] == [
        "buildx",
        "imagetools",
        "create",
        *expected_arguments,
        "ghcr.io/owner/repo:0.6.2",
    ], "the shared tags copy the version tag, so the version marker must already exist"


def test_a_failed_version_promotion_stops_before_any_shared_tag(tmp_path: Path) -> None:
    completed, calls = _run_promotion(tmp_path, "true", "true", fail_on=1)

    assert completed.returncode != 0
    assert len(calls) == 1, "a failed version tag must not start the shared-tag call"


def test_a_failed_shared_promotion_fails_the_step(tmp_path: Path) -> None:
    completed, calls = _run_promotion(tmp_path, "true", "false", fail_on=2)

    assert completed.returncode != 0
    assert len(calls) == 2


def _run_publish(tmp_path: Path, latest: str) -> tuple[subprocess.CompletedProcess[str], str]:
    step = _step(_load_yaml(PUBLISH)["jobs"]["publish"], PUBLISH_STEP)
    run = step.get("run")
    assert isinstance(run, str), "the publish step has no shell script"

    bin_dir, gh_log, _docker_log = _fake_tools(tmp_path, [], set())
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "TAG": "v0.6.2",
        "LATEST": latest,
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, gh_log.read_text(encoding="utf-8")


@pytest.mark.parametrize("latest", ["true", "false"])
def test_publish_uses_the_computed_latest_flag(tmp_path: Path, latest: str) -> None:
    completed, gh_log = _run_publish(tmp_path, latest)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert f"release edit v0.6.2 --draft=false --latest={latest}" in gh_log


def test_publish_refuses_an_undecided_latest_flag(tmp_path: Path) -> None:
    completed, gh_log = _run_publish(tmp_path, "")

    assert completed.returncode != 0
    assert "did not decide" in completed.stdout + completed.stderr
    assert "release edit" not in gh_log, "an undecided release must never publish"


FIRST_BOOT_STEP = "Assert the first boot"
CURL_REQUESTS_LOG = "curl-requests"

# The two fakes the container smoke talks to. The docker one matters most: it
# writes its log in chunks and dies of SIGPIPE when the reader leaves early,
# exactly like the real client, so the old `docker logs | grep -q` loses the
# race here instead of only on a runner.
_FAKE_DOCKER = """#!@PYTHON@
import os
import signal
import sys
import time

# Python ignores SIGPIPE; docker does not. A write after the reader left must
# kill this process (exit 141), not raise a swallowed BrokenPipeError.
signal.signal(signal.SIGPIPE, signal.SIG_DFL)

STARTUP = "database NARRE_DB_* → narrare_app@smoke-pg:5432/narrare"


def startup_log():
    lines = []
    for index in range(1, 37):
        lines.append(
            "2026-11-30T12:00:%02dZ INFO     boot stage %02d %s" % (index, index, "x" * 140)
        )
    if os.environ.get("FAKE_LOG_WITHOUT_STARTUP") == "1":
        lines[3] = "2026-11-30T12:00:04Z INFO     startup line withheld"
    else:
        lines[3] = STARTUP
    return lines


def psql(sql):
    if "alembic_version" in sql:
        return "" if os.environ.get("FAKE_ALEMBIC_EMPTY") == "1" else "0001_init"
    if "pg_extension" in sql:
        return "2" if os.environ.get("FAKE_EXTENSIONS") == "2" else "3"
    sys.stderr.write("fake docker: unexpected sql %r\\n" % sql)
    raise SystemExit(2)


def main(arguments):
    if arguments[:2] == ["logs", "smoke-app"]:
        lines = startup_log()
        # Three chunks, the startup line inside the first one, 0.3 s apart.
        for number, start in enumerate((0, 12, 24)):
            if number:
                time.sleep(0.3)
            for line in lines[start : start + 12]:
                sys.stdout.write(line + "\\n")
            sys.stdout.flush()
        return 0
    if arguments[:2] == ["exec", "smoke-pg"]:
        command = arguments[2:]
        if command[:5] == ["psql", "-U", "narrare", "-d", "narrare"]:
            if command[5:6] == ["-tAc"] and len(command) == 7:
                sys.stdout.write(psql(command[6]) + "\\n")
                return 0
    sys.stderr.write("fake docker: unexpected invocation %r\\n" % (arguments,))
    return 2


raise SystemExit(main(sys.argv[1:]))
"""

_FAKE_CURL = """#!@PYTHON@
import os
import sys

ASSET = "/assets/index-abc123.js"
STATIC = ("/THIRD-PARTY-NOTICES.txt", "/favicon.svg", "/fonts/eb-garamond-latin.woff2")
CURL_LOG = os.environ["FAKE_CURL_LOG"]

output = None
url = ""
arguments = sys.argv[1:]
index = 0
while index < len(arguments):
    argument = arguments[index]
    if argument == "-o":
        output = arguments[index + 1]
        index += 2
    elif argument.startswith("-"):
        index += 1
    else:
        url = argument
        index += 1
with open(CURL_LOG, "a", encoding="utf-8") as handle:
    handle.write(url + "\\n")
body = None
if url.endswith("/"):
    if os.environ.get("FAKE_SHELL_WITHOUT_ASSET") == "1":
        body = '<!doctype html><title>Narrare</title><div id="root"></div>\\n'
    else:
        body = (
            '<!doctype html><html><head>'
            '<script type="module" src="/assets/index-abc123.js"></script>'
            '</head><body><div id="root"></div></body></html>\\n'
        )
elif url.endswith(ASSET):
    body = "console.log('narrare');\\n"
elif any(url.endswith(path) for path in STATIC):
    body = "static asset\\n"
if body is None:
    sys.stderr.write("fake curl: unexpected path %r\\n" % url)
    raise SystemExit(22)
# `curl -s` prints the body; `curl -s -o <file>` writes it to the file instead.
if output is None:
    sys.stdout.write(body)
    sys.stdout.flush()
else:
    with open(output, "w", encoding="utf-8") as handle:
        handle.write(body)
raise SystemExit(0)
"""


def _install_fakes(tmp_path: Path, docker: str, curl: str) -> Path:
    """A PATH holding the ``docker`` and ``curl`` scripts a step talks to."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, script in (("docker", docker), ("curl", curl)):
        executable = bin_dir / name
        executable.write_text(script.replace("@PYTHON@", sys.executable), encoding="utf-8")
        executable.chmod(0o755)
    return bin_dir


def _run_first_boot(
    tmp_path: Path,
    *,
    without_startup: bool = False,
    alembic_empty: bool = False,
    extensions: str = "3",
    without_asset: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run the container smoke's "Assert the first boot" script against fakes."""
    action = _load_yaml(CONTAINER_SMOKE)
    step = _step(action["runs"], FIRST_BOOT_STEP)
    run = step.get("run")
    assert isinstance(run, str), "the first-boot step has no shell script"

    bin_dir = _install_fakes(tmp_path, _FAKE_DOCKER, _FAKE_CURL)
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the action"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "PORT": "8080",
        "FAKE_LOG_WITHOUT_STARTUP": "1" if without_startup else "0",
        "FAKE_ALEMBIC_EMPTY": "1" if alembic_empty else "0",
        "FAKE_EXTENSIONS": extensions,
        "FAKE_SHELL_WITHOUT_ASSET": "1" if without_asset else "0",
        "FAKE_CURL_LOG": str(tmp_path / CURL_REQUESTS_LOG),
    }
    return subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted action script
        [bash, "-c", run],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def _smoke_failure(completed: subprocess.CompletedProcess[str]) -> str:
    return (
        f"exit {completed.returncode}\n"
        f"--- stdout ---\n{completed.stdout}\n"
        f"--- stderr ---\n{completed.stderr}"
    )


def test_the_first_boot_survives_a_log_reader_that_leaves_early(tmp_path: Path) -> None:
    """The 0.3 s delay only shapes the RED; the green path does not depend on timing."""
    # The fake docker dies of SIGPIPE on the write after its reader left, as
    # the real one does: piping its log into `grep -q` loses that race under
    # `pipefail` (publish run 46469290808 ended in exit 141 this way).
    completed = _run_first_boot(tmp_path)

    assert completed.returncode == 0, _smoke_failure(completed)
    requests = (tmp_path / CURL_REQUESTS_LOG).read_text(encoding="utf-8").splitlines()
    for path in (
        "/",
        "/assets/index-abc123.js",
        "/THIRD-PARTY-NOTICES.txt",
        "/favicon.svg",
        "/fonts/eb-garamond-latin.woff2",
    ):
        assert any(url.endswith(path) for url in requests), (
            f"{path} was never requested:\n" + "\n".join(requests)
        )


def test_the_first_boot_refuses_a_log_without_the_startup_line(tmp_path: Path) -> None:
    completed = _run_first_boot(tmp_path, without_startup=True)

    assert completed.returncode != 0, _smoke_failure(completed)


def test_the_first_boot_refuses_an_empty_alembic_version(tmp_path: Path) -> None:
    completed = _run_first_boot(tmp_path, alembic_empty=True)

    assert completed.returncode != 0, _smoke_failure(completed)


def test_the_first_boot_refuses_an_extension_count_below_three(tmp_path: Path) -> None:
    completed = _run_first_boot(tmp_path, extensions="2")

    assert completed.returncode != 0, _smoke_failure(completed)


def test_the_first_boot_refuses_a_shell_without_an_asset(tmp_path: Path) -> None:
    completed = _run_first_boot(tmp_path, without_asset=True)

    assert completed.returncode != 0, _smoke_failure(completed)


UPGRADE_SEED_STEP = "Seed a book on the previous version, then upgrade it"

# The two fakes the upgrade step talks to. The docker one only tracks which
# image is running; the curl one answers from a JSON "database" shared by the
# two images, so data seeded on the previous image is still there after the
# swap — and it models the wrap migration that moved chapter prose into a
# scene.
_FAKE_UPGRADE_DOCKER = """#!@PYTHON@
import base64
import json
import os
import re
import shutil
import sys
from pathlib import Path

STATE = os.environ["FAKE_DOCKER_STATE"]
DATABASE = os.environ["FAKE_UPGRADE_DB"]
SNAPSHOT = os.environ["FAKE_PRE_SNAPSHOT"]
VOLUME_ROOT = os.environ["FAKE_VOLUME_ROOT"]
CANDIDATE = "narrare:candidate"
KEY = base64.urlsafe_b64encode(b"0" * 32).decode()


def default_state():
    return {
        "key_calls": 0,
        "env_files": [],
        "image": "",
        "networks": {},
        "volumes": {},
        "containers": {},
        "databases": {},
        "runtime_password": "",
        "former_password": "",
        "former_login": True,
        "migrations": [],
        "previous_migrations": [],
        "retires": [],
    }


def load_state():
    try:
        with open(STATE, encoding="utf-8") as handle:
            state = json.load(handle)
    except FileNotFoundError:
        state = {}
    for key, value in default_state().items():
        state.setdefault(key, value)
    return state


def save_state(state):
    with open(STATE, "w", encoding="utf-8") as handle:
        json.dump(state, handle)


def load_database():
    try:
        with open(DATABASE, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return {
            "chapter_body": "",
            "scenes": [],
            "has_scenes": False,
            "provider": None,
            "revision": "",
        }


def save_database(database):
    with open(DATABASE, "w", encoding="utf-8") as handle:
        json.dump(database, handle)


def option(arguments, name):
    if name in arguments:
        index = arguments.index(name)
        if index + 1 < len(arguments):
            return arguments[index + 1]
    return ""


def env_values(path):
    values = {}
    if not path:
        return values
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key] = value
    return values


def app_volume_name(arguments):
    for index, argument in enumerate(arguments):
        if argument == "-v" and index + 1 < len(arguments):
            parts = arguments[index + 1].split(":")
            if len(parts) >= 2 and parts[1] == "/backups":
                return parts[0]
    return ""


def start_app(arguments, state):
    name = option(arguments, "--name")
    if name in state["containers"]:
        sys.stderr.write("fake docker: container %s exists\\n" % name)
        return 1
    image = arguments[-1]
    volume = app_volume_name(arguments)
    state["containers"][name] = {"kind": "app", "image": image, "volume": volume}
    state["image"] = image
    env_file = option(arguments, "--env-file")
    if env_file:
        state["env_files"].append(env_file)
    database = load_database()
    if image == CANDIDATE:
        head = os.environ.get("FAKE_CANDIDATE_HEAD", "dd4b8de714ac")
        if database.get("revision") != head:
            sys.stderr.write("DatabaseNotReady: run the migration command first\\n")
            return 1
    else:
        if os.environ.get("FAKE_PREVIOUS_SPLIT") == "1":
            expected = os.environ.get("FAKE_PREVIOUS_REVISION", "ff57b3d53f67")
            if database.get("revision") != expected:
                sys.stderr.write("DatabaseNotReady: run the migration command first\\n")
                return 1
        else:
            database["revision"] = os.environ.get("FAKE_PREVIOUS_REVISION", "ff57b3d53f67")
        database["has_scenes"] = os.environ.get("FAKE_PREVIOUS_API") == "new"
    save_database(database)
    save_state(state)
    print("app-container-id")
    return 0


def start_pg(arguments, state):
    name = option(arguments, "--name")
    if name in state["containers"]:
        sys.stderr.write("fake docker: container %s exists\\n" % name)
        return 1
    state["containers"][name] = {"kind": "pg"}
    env = env_values(option(arguments, "--env-file"))
    if env.get("POSTGRES_PASSWORD"):
        state["former_password"] = env["POSTGRES_PASSWORD"]
        state["former_login"] = True
    save_state(state)
    print("pg-container-id")
    return 0


def ephemeral(arguments, state):
    if "-c" in arguments:
        index = arguments.index("-c")
        script = arguments[index + 1] if index + 1 < len(arguments) else ""
        if "Fernet.generate_key" in script:
            state["key_calls"] = state.get("key_calls", 0) + 1
            save_state(state)
            print(KEY)
            return 0
        if "head_revision" in script:
            print(os.environ.get("FAKE_CANDIDATE_HEAD", "dd4b8de714ac"))
            return 0
        if "app.kernel.db.roles" in script or "app.kernel.db.migrate" in script:
            if os.environ.get("FAKE_PREVIOUS_SPLIT") == "1":
                return 0
            sys.stderr.write("ModuleNotFoundError: No module named 'app.kernel.db.roles'\\n")
            return 1
    for index, argument in enumerate(arguments):
        if argument.endswith("/verify_restore.py"):
            subcommand = arguments[index + 1] if index + 1 < len(arguments) else ""
            if subcommand == "snapshot":
                revision = os.environ.get("FAKE_PREVIOUS_REVISION", "ff57b3d53f67")
                print(json.dumps({"revision": revision, "api_key": "fake-encrypted-provider-key"}))
                return 0
            if subcommand == "revision":
                print(os.environ.get("FAKE_CANDIDATE_HEAD", "dd4b8de714ac"))
                return 0
            if subcommand == "verify-key":
                if os.environ.get("FAKE_KEY_VERIFY_FAIL") == "1":
                    sys.stderr.write("error: simulated provider key verification failure\\n")
                    return 1
                print("provider key decrypted")
                print("provider key verified against pre-upgrade snapshot")
                return 0
            if subcommand == "verify-restore":
                if os.environ.get("FAKE_VERIFY_FAIL") == "1":
                    sys.stderr.write("error: simulated restore verification failure\\n")
                    return 1
                dump = option(arguments, "--dump")
                target = option(arguments, "--target-db")
                previous = os.environ.get("FAKE_PREVIOUS_REVISION", "ff57b3d53f67")
                head = os.environ.get("FAKE_CANDIDATE_HEAD", "dd4b8de714ac")
                print("provider key decrypted")
                print(
                    "restore verified: %s restored into %s at %s with book, chapter, "
                    "prose and synthetic provider key" % (Path(dump).name, target, previous)
                )
                print("source database unchanged at %s" % head)
                return 0
    if "app.kernel.db.migrate" in arguments:
        values = env_values(option(arguments, "--env-file"))
        database = load_database()
        head = os.environ.get("FAKE_CANDIDATE_HEAD", "dd4b8de714ac")
        image = ""
        if "-m" in arguments:
            position = arguments.index("-m")
            if position > 0:
                image = arguments[position - 1]
        if image != CANDIDATE:
            if os.environ.get("FAKE_PREVIOUS_MIGRATE_FAIL") == "1":
                sys.stderr.write("previous migration failed\\n")
                return 1
            if not database.get("revision"):
                database["revision"] = os.environ.get(
                    "FAKE_PREVIOUS_REVISION", "ff57b3d53f67"
                )
                save_database(database)
            state.setdefault("previous_migrations", []).append(values)
            save_state(state)
            print(
                "database narrare at %s; runtime role %s ready"
                % (database["revision"], values.get("NARRE_DB_USER", ""))
            )
            return 0
        if "retire" in arguments:
            if values.get("NARRE_DB_USER") != "narrare_app":
                sys.stderr.write("retire: wrong runtime role\\n")
                return 1
            if values.get("NARRE_DB_PASSWORD") != state.get("runtime_password"):
                sys.stderr.write("retire: runtime probe failed\\n")
                return 1
            if database.get("revision") != head:
                sys.stderr.write("retire: runtime schema is behind head\\n")
                return 1
            state["former_login"] = False
            state.setdefault("retires", []).append("retire")
            save_state(state)
            print("retired former role narrare (NOLOGIN)")
            return 0
        former = values.get("NARRE_FORMER_DB_USER", "")
        if database.get("revision") != head:
            if former:
                Path(SNAPSHOT).write_text(json.dumps(database), encoding="utf-8")
                if os.environ.get("FAKE_MISSING_DUMP") != "1":
                    volume = app_volume_name(arguments)
                    target_dir = Path(VOLUME_ROOT) / volume
                    target_dir.mkdir(parents=True, exist_ok=True)
                    (target_dir / "narrare-fake.dump").write_bytes(b"PGDMP fake archive")
            database["revision"] = head
        state["runtime_password"] = values.get("NARRE_DB_PASSWORD", "")
        state.setdefault("migrations", []).append(
            {"password": state["runtime_password"], "former": former}
        )
        save_database(database)
        save_state(state)
        print("database narrare at %s; runtime role narrare_app ready" % head)
        return 0
    sys.stderr.write("fake docker: unexpected ephemeral invocation %r\\n" % (arguments,))
    return 2


def exec_command(arguments, state):
    for index, argument in enumerate(arguments):
        if argument not in ("psql", "pg_isready") or index == 0:
            continue
        container = arguments[index - 1]
        entry = state["containers"].get(container)
        if not entry or entry.get("kind") != "pg":
            sys.stderr.write("fake docker: no such pg container %s\\n" % container)
            return 1
        if argument == "pg_isready":
            print("accepting connections")
            return 0
        user = option(arguments, "-U")
        sql = ""
        if "-c" in arguments[index + 1 :]:
            command_index = arguments.index("-c", index + 1)
            if command_index + 1 < len(arguments):
                sql = arguments[command_index + 1]
        elif "-tAc" in arguments[index + 1 :]:
            sql = option(arguments, "-tAc")
        else:
            try:
                sql = sys.stdin.read()
            except Exception:
                sql = ""
        if "CREATE ROLE" in sql:
            save_state(state)
            return 0
        if "ALTER ROLE" in sql:
            state["former_login"] = "LOGIN" in sql.upper().replace("NOLOGIN", "")
            save_state(state)
            return 0
        if sql.strip() in ("SELECT 1", "SELECT 1;"):
            password = os.environ.get("PGPASSWORD", "")
            # The pinned image trusts local sockets and loopback TCP, and asks
            # for scram-sha-256 on every other address. A login probe over
            # 127.0.0.1 therefore proves no password.
            host = option(arguments, "-h")
            trust = host in ("", "localhost", "127.0.0.1", "::1")
            if user == "narrare_app":
                if not trust and password != state.get("runtime_password"):
                    sys.stderr.write("psql: password authentication failed for narrare_app\\n")
                    return 2
                print("1")
                return 0
            if user == "narrare":
                if not state.get("former_login", True):
                    sys.stderr.write("psql: role narrare is not permitted to log in\\n")
                    return 2
                if not trust and password != state.get("former_password"):
                    sys.stderr.write("psql: password authentication failed for narrare\\n")
                    return 2
                print("1")
                return 0
            print("1")
            return 0
        match = re.search(r'CREATE DATABASE "([^"]+)"', sql)
        if match:
            database = match.group(1)
            if database in state["databases"]:
                sys.stderr.write("fake docker: database %s exists\\n" % database)
                return 1
            state["databases"][database] = container
            save_state(state)
            return 0
        match = re.search(r'DROP DATABASE IF EXISTS "([^"]+)"', sql)
        if match:
            state["databases"].pop(match.group(1), None)
            save_state(state)
            return 0
        sys.stderr.write("fake docker: unexpected psql sql %r\\n" % sql)
        return 2
    return None


def main(arguments):
    calls = os.environ.get("FAKE_DOCKER_CALLS")
    if calls:
        with open(calls, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(arguments) + "\\n")
    state = load_state()
    if arguments[:1] == ["inspect"]:
        name = arguments[-1]
        entry = state["containers"].get(name)
        if not entry or entry.get("kind") != "pg":
            sys.stderr.write("fake docker: no such container %s\\n" % name)
            return 1
        print("172.18.0.2")
        return 0
    if arguments[:2] == ["network", "create"]:
        name = arguments[2] if len(arguments) > 2 else ""
        if name in state["networks"]:
            sys.stderr.write("fake docker: network %s exists\\n" % name)
            return 1
        state["networks"][name] = True
        save_state(state)
        print("network-id")
        return 0
    if arguments[:2] == ["network", "rm"]:
        if len(arguments) > 2:
            state["networks"].pop(arguments[2], None)
        save_state(state)
        return 0
    if arguments[:2] == ["volume", "create"]:
        name = arguments[2] if len(arguments) > 2 else ""
        (Path(VOLUME_ROOT) / name).mkdir(parents=True, exist_ok=True)
        state["volumes"][name] = True
        save_state(state)
        print(name)
        return 0
    if arguments[:2] == ["volume", "rm"]:
        if len(arguments) > 2:
            state["volumes"].pop(arguments[2], None)
            shutil.rmtree(Path(VOLUME_ROOT) / arguments[2], ignore_errors=True)
        save_state(state)
        return 0
    if arguments[:1] == ["run"] and "--rm" in arguments:
        return ephemeral(arguments, state)
    if arguments[:1] == ["run"]:
        name = option(arguments, "--name")
        if name.startswith("upgrade-pg-"):
            return start_pg(arguments, state)
        if name.startswith("upgrade-app-"):
            return start_app(arguments, state)
        sys.stderr.write("fake docker: unexpected run name %r\\n" % name)
        return 2
    if arguments[:1] == ["exec"]:
        result = exec_command(arguments, state)
        if result is not None:
            return result
    if arguments[:1] == ["cp"]:
        source, destination = arguments[1], Path(arguments[2])
        container = source.split(":", 1)[0]
        entry = state["containers"].get(container, {})
        volume = entry.get("volume", "")
        volume_dir = Path(VOLUME_ROOT) / volume if volume else None
        destination.mkdir(parents=True, exist_ok=True)
        if volume_dir and volume_dir.is_dir():
            for child in volume_dir.iterdir():
                if child.is_file():
                    shutil.copy2(child, destination / child.name)
        return 0
    if arguments[:1] == ["rm"] and "-f" in arguments:
        for name in arguments[2:]:
            if name.startswith("-"):
                continue
            entry = state["containers"].pop(name, None)
            if entry and entry.get("kind") == "app":
                state["image"] = ""
            if entry and entry.get("kind") == "pg":
                for database, owner in list(state["databases"].items()):
                    if owner == name:
                        state["databases"].pop(database, None)
        save_state(state)
        return 0
    if arguments[:1] == ["logs"]:
        return 0
    sys.stderr.write("fake docker: unexpected invocation %r\\n" % (arguments,))
    return 2


raise SystemExit(main(sys.argv[1:]))
"""

_FAKE_UPGRADE_CURL = """#!@PYTHON@
import json
import os
import sys
from pathlib import Path

from cryptography.fernet import Fernet

NOVEL = "11111111-1111-4111-8111-111111111111"
CHAPTER = "22222222-2222-4222-8222-222222222222"
SCENE = "33333333-3333-4333-8333-333333333333"
PROVIDER = "44444444-4444-4444-8444-444444444444"
CANDIDATE = "narrare:candidate"
NOVEL_CHAPTERS = "/api/writing/novels/%s/chapters" % NOVEL
CHAPTER_URL = "/api/writing/chapters/%s" % CHAPTER
CHAPTER_SCENES = CHAPTER_URL + "/scenes"

DATABASE = os.environ["FAKE_UPGRADE_DB"]
STATE = os.environ["FAKE_DOCKER_STATE"]


def load_state():
    try:
        with open(STATE, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return {}


def load():
    try:
        with open(DATABASE, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return {
            "chapter_body": "",
            "scenes": [],
            "has_scenes": False,
            "provider": None,
            "revision": "",
        }


def save(database):
    with open(DATABASE, "w", encoding="utf-8") as handle:
        json.dump(database, handle)


def running_image():
    return load_state().get("image", "")


def secret_key():
    files = load_state().get("env_files") or []
    if not files:
        raise RuntimeError("no env file recorded for the app")
    path = Path(files[-1])
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("NARRE_SECRET_KEY="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("no synthetic key in upgrade.env")


def wrap_migration(database):
    # The candidate's migration chain wraps every chapter body into one
    # untitled scene; the previous image kept it on the chapter. Modelled
    # here so the candidate is asked for scenes, as the real one is.
    if database.get("chapter_body"):
        database["scenes"] = [
            {
                "id": SCENE,
                "chapter_id": CHAPTER,
                "position": 1,
                "title": "",
                "body": database["chapter_body"],
                "setting": None,
                "story_time": None,
            }
        ]
        database["chapter_body"] = ""
    database["has_scenes"] = True
    save(database)


def chapter_read(database):
    bodies = [scene["body"] for scene in database.get("scenes", [])]
    return {
        "id": CHAPTER,
        "novel_id": NOVEL,
        "title": database.get("chapter_title", "First"),
        "position": 1,
        "word_count": sum(len(body.split()) for body in bodies),
        "scene_count": len(bodies),
    }


def parse(arguments):
    output = "/dev/null"
    method = "GET"
    data = None
    url = ""
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == "-o":
            output = arguments[index + 1]
            index += 2
        elif argument == "-X":
            method = arguments[index + 1]
            index += 2
        elif argument == "-d":
            data = arguments[index + 1]
            index += 2
        elif argument == "--data-binary":
            value = arguments[index + 1]
            data = Path(value[1:]).read_text(encoding="utf-8") if value.startswith("@") else value
            index += 2
        elif argument == "-H":
            index += 2
        elif argument.startswith("-"):
            index += 1
        else:
            url = argument
            index += 1
    return output, method, data, url


def answer(status, payload, output):
    # curl -s -o <file> writes the body to the file and nothing to stdout.
    with open(output, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
    return 0 if status < 400 else 22


def main(arguments):
    output, method, data, url = parse(arguments)
    database = load()
    image = running_image()
    new_api = image == CANDIDATE or os.environ.get("FAKE_PREVIOUS_API") == "new"
    if image == CANDIDATE:
        wrap_migration(database)
    body = json.loads(data).get("body", "") if data else ""
    if method == "GET" and url.endswith("/"):
        return 0
    if method == "POST" and url.endswith("/api/setup"):
        if new_api:
            payload = json.loads(data) if data else {}
            has_connection = payload.get("connection") is not None
            if (payload.get("ai_disabled") is True) == has_connection:
                return answer(422, {"detail": "exactly one of connection or ai_disabled"}, output)
        payload = json.loads(data) if data else {}
        return answer(
            201,
            {
                "novel_id": NOVEL,
                "novel_title": payload.get("novel_title", "Upgrade"),
            },
            output,
        )
    if method == "POST" and url.endswith(NOVEL_CHAPTERS):
        payload = json.loads(data) if data else {}
        title = payload.get("title", "First")
        database["novel_title"] = "Upgrade"
        database["chapter_title"] = title
        save(database)
        return answer(
            201,
            {"id": CHAPTER, "novel_id": NOVEL, "title": title, "position": 1},
            output,
        )
    if method == "POST" and url.endswith("/api/settings/providers"):
        payload = json.loads(data) if data else {}
        plaintext = payload.get("api_key", "")
        if not plaintext:
            return answer(422, {"detail": "api_key missing"}, output)
        encrypted = Fernet(secret_key().encode()).encrypt(plaintext.encode()).decode()
        database["provider"] = {
            "id": PROVIDER,
            "api_key": encrypted,
            "hint": plaintext[-4:],
        }
        save(database)
        return answer(
            201,
            {"id": PROVIDER, "name": payload.get("name", "Synthetic"), "api_key_mask": "sk-..."},
            output,
        )
    if method == "PUT" and url.endswith(CHAPTER_URL):
        if new_api:
            return answer(200, chapter_read(database), output)
        database["chapter_body"] = body
        save(database)
        payload = chapter_read(database)
        payload["body"] = body
        return answer(200, payload, output)
    if method == "POST" and url.endswith(CHAPTER_SCENES):
        if not new_api:
            return answer(404, {"detail": "Not Found"}, output)
        database.setdefault("scenes", []).append(
            {
                "id": SCENE,
                "chapter_id": CHAPTER,
                "position": len(database.get("scenes", [])) + 1,
                "title": "",
                "body": body,
                "setting": None,
                "story_time": None,
            }
        )
        database["has_scenes"] = True
        save(database)
        return answer(201, database["scenes"][-1], output)
    if method == "GET" and url.endswith(CHAPTER_SCENES):
        if not new_api:
            return answer(404, {"detail": "Not Found"}, output)
        scenes = [] if os.environ.get("FAKE_PROSE_LOST") == "1" else database.get("scenes", [])
        return answer(200, scenes, output)
    if method == "GET" and url.endswith(CHAPTER_URL):
        payload = chapter_read(database)
        if not new_api and database.get("chapter_body"):
            payload["body"] = database["chapter_body"]
        return answer(200, payload, output)
    sys.stderr.write("fake curl: unexpected invocation %r\\n" % (arguments,))
    return 22


raise SystemExit(main(sys.argv[1:]))
"""


def _upgrade_env(
    tmp_path: Path,
    *,
    previous_api: str,
    prose_lost: bool = False,
    missing_dump: bool = False,
    verify_fail: bool = False,
    key_verify_fail: bool = False,
    previous_split: bool = False,
    previous_migrate_fail: bool = False,
    migration_pending: bool = True,
    run_id: str | None = "upgrade-test",
    github_env: Path | None = None,
    github_env_enabled: bool = True,
    install_fakes: bool = True,
) -> dict[str, str]:
    """The environment the upgrade fakes and both action steps share."""
    bin_dir = tmp_path / "bin"
    if install_fakes:
        bin_dir = _install_fakes(tmp_path, _FAKE_UPGRADE_DOCKER, _FAKE_UPGRADE_CURL)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "PREVIOUS": "ghcr.io/owner/repo:0.3.1",
        "ACTION_PATH": str(CONTAINER_UPGRADE.parent),
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_JOB": "container-upgrade",
        "FAKE_DOCKER_STATE": str(tmp_path / "docker-state"),
        "FAKE_UPGRADE_DB": str(tmp_path / "fake-upgrade-database.json"),
        "FAKE_VOLUME_ROOT": str(tmp_path / "volumes"),
        "FAKE_DOCKER_CALLS": str(tmp_path / "docker-calls"),
        "FAKE_PRE_SNAPSHOT": str(tmp_path / "fake-pre-migration.json"),
        "FAKE_PREVIOUS_API": previous_api,
        "FAKE_PROSE_LOST": "1" if prose_lost else "0",
        "FAKE_MISSING_DUMP": "1" if missing_dump else "0",
        "FAKE_VERIFY_FAIL": "1" if verify_fail else "0",
        "FAKE_KEY_VERIFY_FAIL": "1" if key_verify_fail else "0",
        "FAKE_PREVIOUS_SPLIT": "1" if previous_split else "0",
        "FAKE_PREVIOUS_MIGRATE_FAIL": "1" if previous_migrate_fail else "0",
        "FAKE_PREVIOUS_REVISION": "dd4b8de714ac" if not migration_pending else "ff57b3d53f67",
        "FAKE_CANDIDATE_HEAD": "dd4b8de714ac",
    }
    for inherited in (
        "UPGRADE_RUN_KEY",
        "UPGRADE_STATE_OWNER",
        "GITHUB_RUN_ID",
        "GITHUB_RUN_ATTEMPT",
        "GITHUB_ENV",
        "GITHUB_OUTPUT",
    ):
        env.pop(inherited, None)
    if run_id is not None:
        env["GITHUB_RUN_ID"] = run_id
        env["GITHUB_RUN_ATTEMPT"] = "1"
    if github_env_enabled:
        env["GITHUB_ENV"] = str(github_env if github_env is not None else tmp_path / "github-env")
    return env


def _github_env_updates(path: Path | None) -> dict[str, str]:
    if path is None or not path.exists():
        return {}
    updates: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            updates[key] = value
    return updates


def _cleanup_env(
    tmp_path: Path,
    *,
    previous_api: str = "new",
    run_id: str | None = "upgrade-test",
    github_env: Path | None = None,
) -> dict[str, str]:
    env = _upgrade_env(
        tmp_path,
        previous_api=previous_api,
        run_id=run_id,
        install_fakes=False,
    )
    env.update(_github_env_updates(github_env))
    return env


def _upgrade_step_script(step_name: str) -> str:
    action = _load_yaml(CONTAINER_UPGRADE)
    step = _step({"steps": action["runs"]["steps"]}, step_name)
    run = step.get("run")
    assert isinstance(run, str), f"the upgrade step {step_name!r} has no shell script"
    return run


def _run_upgrade_step(
    tmp_path: Path,
    step_name: str,
    env: dict[str, str],
    *,
    different_parent: bool = False,
) -> subprocess.CompletedProcess[str]:
    run = _upgrade_step_script(step_name)
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"
    command = (
        [bash, "-c", 'bash -c "$1"; status=$?; exit $status', "_", run]
        if different_parent
        else [bash, "-c", run]
    )
    return subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        command,
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def _run_upgrade_seed(
    tmp_path: Path,
    *,
    previous_api: str,
    prose_lost: bool = False,
    missing_dump: bool = False,
    verify_fail: bool = False,
    key_verify_fail: bool = False,
    previous_split: bool = False,
    previous_migrate_fail: bool = False,
    migration_pending: bool = True,
    run_id: str | None = "upgrade-test",
    github_env: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the upgrade step against fakes for the previous and candidate images."""
    env = _upgrade_env(
        tmp_path,
        previous_api=previous_api,
        prose_lost=prose_lost,
        missing_dump=missing_dump,
        verify_fail=verify_fail,
        key_verify_fail=key_verify_fail,
        previous_split=previous_split,
        previous_migrate_fail=previous_migrate_fail,
        migration_pending=migration_pending,
        run_id=run_id,
        github_env=github_env,
    )
    return _run_upgrade_step(tmp_path, UPGRADE_SEED_STEP, env)


def _upgrade_failure(completed: subprocess.CompletedProcess[str]) -> str:
    return (
        f"exit {completed.returncode}\n"
        f"--- stdout ---\n{completed.stdout}\n"
        f"--- stderr ---\n{completed.stderr}"
    )


def test_the_upgrade_seeds_prose_on_a_chapter_before_the_wrap_migration(
    tmp_path: Path,
) -> None:
    # v0.6.2's case: the previous image is 0.3.1, which keeps prose on the
    # chapter; the wrap migration turns it into a scene on the candidate.
    completed = _run_upgrade_seed(tmp_path, previous_api="old")

    assert completed.returncode == 0, _upgrade_failure(completed)
    assert "upgraded" in completed.stdout, _upgrade_failure(completed)


def test_the_upgrade_seeds_prose_as_a_scene_on_a_newer_previous_image(
    tmp_path: Path,
) -> None:
    # Every release after v0.6.2: the previous image ignores `body` on a
    # chapter, so the prose must be posted as a scene.
    completed = _run_upgrade_seed(tmp_path, previous_api="new")

    assert completed.returncode == 0, _upgrade_failure(completed)


def test_the_upgrade_migrates_a_split_previous_image_before_seeding_it(
    tmp_path: Path,
) -> None:
    completed = _run_upgrade_seed(tmp_path, previous_api="new", previous_split=True)

    assert completed.returncode == 0, _upgrade_failure(completed)
    state = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert len(state["previous_migrations"]) == 1
    previous_env = state["previous_migrations"][0]
    assert previous_env["NARRE_MIGRATION_DATABASE_URL"].startswith("postgresql+asyncpg://")
    assert previous_env["NARRE_DB_USER"] == "narrare_app"
    calls = [
        json.loads(line)
        for line in (tmp_path / "docker-calls").read_text(encoding="utf-8").splitlines()
    ]
    previous = "ghcr.io/owner/repo:0.3.1"
    migrated_at = next(
        index
        for index, call in enumerate(calls)
        if "-m" in call and "app.kernel.db.migrate" in call and previous in call
    )
    started_at = next(
        index for index, call in enumerate(calls) if "--name" in call and call[-1] == previous
    )
    assert migrated_at < started_at


def test_the_upgrade_stops_before_seeding_when_the_previous_migration_fails(
    tmp_path: Path,
) -> None:
    completed = _run_upgrade_seed(
        tmp_path,
        previous_api="new",
        previous_split=True,
        previous_migrate_fail=True,
    )

    assert completed.returncode != 0, _upgrade_failure(completed)
    assert "previous image's migration command failed" in completed.stdout + completed.stderr
    state = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert not any(entry.get("kind") == "app" for entry in state["containers"].values())


def test_the_upgrade_fails_when_no_scene_carries_the_prose(tmp_path: Path) -> None:
    completed = _run_upgrade_seed(tmp_path, previous_api="old", prose_lost=True)

    assert completed.returncode != 0, _upgrade_failure(completed)
    assert "no scene carries" in completed.stdout + completed.stderr, _upgrade_failure(completed)


def test_the_upgrade_proves_the_backup_restore_when_a_migration_is_pending(
    tmp_path: Path,
) -> None:
    completed = _run_upgrade_seed(tmp_path, previous_api="new")

    assert completed.returncode == 0, _upgrade_failure(completed)
    output = completed.stdout + completed.stderr
    assert "migration pending" in output, _upgrade_failure(completed)
    assert "restore verified" in output, _upgrade_failure(completed)
    assert "source database unchanged" in output, _upgrade_failure(completed)
    state = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert state["key_calls"] == 1
    assert len(state["env_files"]) == 2
    assert state["env_files"][0] == state["env_files"][1]


def test_the_upgrade_fails_when_the_expected_dump_is_missing(tmp_path: Path) -> None:
    completed = _run_upgrade_seed(tmp_path, previous_api="new", missing_dump=True)

    assert completed.returncode != 0, _upgrade_failure(completed)
    output = completed.stdout + completed.stderr
    assert "expected pre-migration dump" in output, _upgrade_failure(completed)
    assert "restore verified" not in output, _upgrade_failure(completed)


def test_the_upgrade_fails_when_restore_verification_fails(tmp_path: Path) -> None:
    completed = _run_upgrade_seed(tmp_path, previous_api="new", verify_fail=True)

    assert completed.returncode != 0, _upgrade_failure(completed)
    output = completed.stdout + completed.stderr
    assert "restore verification failed" in output, _upgrade_failure(completed)
    assert "restore verified" not in output, _upgrade_failure(completed)


def test_the_upgrade_cleanup_removes_only_owned_resources(tmp_path: Path) -> None:
    github_env = tmp_path / "github-env"
    seeded = _run_upgrade_seed(
        tmp_path, previous_api="new", run_id="owned-clean", github_env=github_env
    )
    assert seeded.returncode == 0, _upgrade_failure(seeded)
    assert "UPGRADE_STATE_OWNER=" in github_env.read_text(encoding="utf-8")
    state_before = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert state_before["networks"]
    assert state_before["volumes"]
    assert state_before["containers"]
    assert state_before["databases"]
    assert list(tmp_path.glob("upgrade-state-*"))
    workdirs_before = [
        path
        for path in tmp_path.glob("upgrade-*")
        if path.is_dir() and path.name != "upgrade-backup"
    ]
    assert workdirs_before
    unrelated_env = tmp_path / "other.env"
    unrelated_env.write_text("KEEP=1\n", encoding="utf-8")
    unrelated_json = tmp_path / "other.json"
    unrelated_json.write_text("{}\n", encoding="utf-8")

    env = _cleanup_env(tmp_path, run_id="owned-clean", github_env=github_env)
    cleaned = _run_upgrade_step(tmp_path, "Clean up", env)

    assert cleaned.returncode == 0, _upgrade_failure(cleaned)
    state_after = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert state_after["networks"] == {}
    assert state_after["volumes"] == {}
    assert state_after["containers"] == {}
    assert state_after["databases"] == {}
    assert not list(tmp_path.glob("upgrade-state-*"))
    assert not any(path.exists() for path in workdirs_before)
    assert unrelated_env.exists() and unrelated_json.exists()


def test_the_upgrade_reports_no_dump_expected_without_a_migration(tmp_path: Path) -> None:
    completed = _run_upgrade_seed(
        tmp_path, previous_api="new", migration_pending=False, run_id="no-migration"
    )

    assert completed.returncode == 0, _upgrade_failure(completed)
    output = completed.stdout + completed.stderr
    assert "no dump expected" in output, _upgrade_failure(completed)
    assert "migration pending" not in output, _upgrade_failure(completed)
    assert "restore verified" not in output, _upgrade_failure(completed)
    assert "upgraded: chapter intact, the prose is in a scene" in output, _upgrade_failure(
        completed
    )
    calls = (tmp_path / "docker-calls").read_text(encoding="utf-8").splitlines()
    assert not any("verify-restore" in line for line in calls)
    assert any("verify-key" in line for line in calls)


def test_the_upgrade_verifies_the_stored_key_without_pending_revisions(
    tmp_path: Path,
) -> None:
    completed = _run_upgrade_seed(
        tmp_path, previous_api="new", migration_pending=False, run_id="key-check"
    )

    assert completed.returncode == 0, _upgrade_failure(completed)
    output = completed.stdout + completed.stderr
    assert "no dump expected" in output, _upgrade_failure(completed)
    assert "provider key verified against pre-upgrade snapshot" in output, _upgrade_failure(
        completed
    )
    calls = (tmp_path / "docker-calls").read_text(encoding="utf-8").splitlines()
    assert any("verify-key" in line for line in calls)
    assert not any("verify-restore" in line for line in calls)


def test_the_upgrade_fails_when_the_stored_key_check_fails_without_pending_revisions(
    tmp_path: Path,
) -> None:
    completed = _run_upgrade_seed(
        tmp_path,
        previous_api="new",
        migration_pending=False,
        key_verify_fail=True,
        run_id="key-check-fail",
    )

    assert completed.returncode != 0, _upgrade_failure(completed)
    assert "stored provider key verification failed" in completed.stdout + completed.stderr


def _stale_resources() -> dict[str, Any]:
    return {
        "networks": {"upgrade": True, "upgrade-net-stale": True},
        "volumes": {"upgrade-backup": True, "upgrade-backup-stale": True},
        "containers": {
            "upgrade-app": {"kind": "app", "image": "ghcr.io/owner/repo:old", "volume": ""},
            "upgrade-pg": {"kind": "pg"},
            "upgrade-app-stale": {"kind": "app", "image": "old", "volume": ""},
        },
        "databases": {"upgrade_restore_target": "upgrade-pg"},
    }


def test_cleanup_without_seed_is_a_safe_noop_and_keeps_stale_resources(
    tmp_path: Path,
) -> None:
    stale = _stale_resources()
    state_path = tmp_path / "docker-state"
    state_path.write_text(json.dumps(stale), encoding="utf-8")
    env = _upgrade_env(tmp_path, previous_api="new", run_id="skipped", install_fakes=True)

    cleaned = _run_upgrade_step(tmp_path, "Clean up", env)

    assert cleaned.returncode == 0, _upgrade_failure(cleaned)
    assert "no state ownership" in cleaned.stdout, _upgrade_failure(cleaned)
    assert json.loads(state_path.read_text(encoding="utf-8")) == stale
    assert not (tmp_path / "docker-calls").exists()


def test_cleanup_leaves_stale_resources_from_other_runs_untouched(tmp_path: Path) -> None:
    stale = _stale_resources()
    state_path = tmp_path / "docker-state"
    state_path.write_text(json.dumps(stale), encoding="utf-8")
    github_env = tmp_path / "github-env"
    seeded = _run_upgrade_seed(
        tmp_path, previous_api="new", run_id="owned-stale", github_env=github_env
    )
    assert seeded.returncode == 0, _upgrade_failure(seeded)
    state_before = json.loads(state_path.read_text(encoding="utf-8"))
    assert len(state_before["networks"]) == len(stale["networks"]) + 1
    assert len(state_before["volumes"]) == len(stale["volumes"]) + 1
    assert len(state_before["databases"]) == len(stale["databases"]) + 1

    env = _cleanup_env(tmp_path, run_id="owned-stale", github_env=github_env)
    cleaned = _run_upgrade_step(tmp_path, "Clean up", env)

    assert cleaned.returncode == 0, _upgrade_failure(cleaned)
    state_after = json.loads(state_path.read_text(encoding="utf-8"))
    for category in ("networks", "volumes", "containers", "databases"):
        assert state_after[category] == stale[category], category


def test_cleanup_after_seed_failure_removes_the_failed_run_resources(tmp_path: Path) -> None:
    github_env = tmp_path / "github-env"
    failed = _run_upgrade_seed(
        tmp_path,
        previous_api="new",
        missing_dump=True,
        run_id="failed-run",
        github_env=github_env,
    )
    assert failed.returncode != 0, _upgrade_failure(failed)
    assert "UPGRADE_STATE_OWNER=" in github_env.read_text(encoding="utf-8")
    state_before = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert state_before["networks"] and state_before["volumes"] and state_before["containers"]
    env = _cleanup_env(tmp_path, run_id="failed-run", github_env=github_env)
    cleaned = _run_upgrade_step(tmp_path, "Clean up", env)

    assert cleaned.returncode == 0, _upgrade_failure(cleaned)
    state_after = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert state_after["networks"] == {}
    assert state_after["volumes"] == {}
    assert state_after["containers"] == {}
    assert state_after["databases"] == {}
    assert not list(tmp_path.glob("upgrade-state-*"))


def test_concurrent_upgrade_runs_use_distinct_owned_resources(tmp_path: Path) -> None:
    github_env_a = tmp_path / "github-env-a"
    github_env_b = tmp_path / "github-env-b"
    first = _run_upgrade_seed(tmp_path, previous_api="new", run_id="run-a", github_env=github_env_a)
    second = _run_upgrade_seed(
        tmp_path, previous_api="new", run_id="run-b", github_env=github_env_b
    )
    assert first.returncode == 0, _upgrade_failure(first)
    assert second.returncode == 0, _upgrade_failure(second)
    state_files = list(tmp_path.glob("upgrade-state-*"))
    assert len(state_files) == 2
    tokens = sorted(
        line.split("=", 1)[1]
        for path in state_files
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith("TOKEN=")
    )
    assert len(tokens) == 2 and len(set(tokens)) == 2
    state = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert {f"upgrade-net-{token}" for token in tokens} <= set(state["networks"])
    assert {f"upgrade-backup-{token}" for token in tokens} <= set(state["volumes"])
    assert {f"upgrade-pg-{token}" for token in tokens} <= set(state["containers"])
    assert {f"upgrade-app-{token}" for token in tokens} <= set(state["containers"])
    assert {f"upgrade_restore_{token}" for token in tokens} <= set(state["databases"])

    env_a = _cleanup_env(tmp_path, run_id="run-a", github_env=github_env_a)
    cleaned_a = _run_upgrade_step(tmp_path, "Clean up", env_a)
    assert cleaned_a.returncode == 0, _upgrade_failure(cleaned_a)
    state_after_a = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    remaining_tokens = [
        token
        for token in tokens
        if f"upgrade-net-{token}" in state_after_a["networks"]
        or f"upgrade-backup-{token}" in state_after_a["volumes"]
        or f"upgrade-pg-{token}" in state_after_a["containers"]
        or f"upgrade-app-{token}" in state_after_a["containers"]
        or f"upgrade_restore_{token}" in state_after_a["databases"]
    ]
    assert len(remaining_tokens) == 1
    assert len(state_after_a["networks"]) == 1
    assert len(state_after_a["volumes"]) == 1
    assert len(state_after_a["databases"]) == 1

    env_b = _cleanup_env(tmp_path, run_id="run-b", github_env=github_env_b)
    cleaned_b = _run_upgrade_step(tmp_path, "Clean up", env_b)
    assert cleaned_b.returncode == 0, _upgrade_failure(cleaned_b)
    state_after_b = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert state_after_b["networks"] == {}
    assert state_after_b["volumes"] == {}
    assert state_after_b["containers"] == {}
    assert state_after_b["databases"] == {}


def test_colliding_seed_cleanup_leaves_owner_resources_untouched(tmp_path: Path) -> None:
    github_env_a = tmp_path / "github-env-a"
    github_env_b = tmp_path / "github-env-b"
    owner = _run_upgrade_seed(
        tmp_path, previous_api="new", run_id="same-key", github_env=github_env_a
    )
    assert owner.returncode == 0, _upgrade_failure(owner)
    assert "UPGRADE_STATE_OWNER=" in github_env_a.read_text(encoding="utf-8")
    state_files = list(tmp_path.glob("upgrade-state-*"))
    assert len(state_files) == 1
    state_text = state_files[0].read_text(encoding="utf-8")
    docker_state = (tmp_path / "docker-state").read_text(encoding="utf-8")
    workdirs = sorted(
        path.name
        for path in tmp_path.glob("upgrade-*")
        if path.is_dir() and path.name != "upgrade-backup"
    )
    assert workdirs

    collider = _run_upgrade_seed(
        tmp_path, previous_api="new", run_id="same-key", github_env=github_env_b
    )
    assert collider.returncode != 0, _upgrade_failure(collider)
    assert "already exists" in collider.stdout + collider.stderr, _upgrade_failure(collider)
    assert not github_env_b.exists() or "UPGRADE_STATE_OWNER" not in github_env_b.read_text(
        encoding="utf-8"
    )
    assert [path.read_text(encoding="utf-8") for path in tmp_path.glob("upgrade-state-*")] == [
        state_text
    ]
    assert (tmp_path / "docker-state").read_text(encoding="utf-8") == docker_state
    assert (
        sorted(
            path.name
            for path in tmp_path.glob("upgrade-*")
            if path.is_dir() and path.name != "upgrade-backup"
        )
        == workdirs
    )

    collider_env = _cleanup_env(tmp_path, run_id="same-key", github_env=github_env_b)
    assert "UPGRADE_STATE_OWNER" not in collider_env
    collider_cleanup = _run_upgrade_step(tmp_path, "Clean up", collider_env)
    assert collider_cleanup.returncode == 0, _upgrade_failure(collider_cleanup)
    assert "no state ownership" in collider_cleanup.stdout, _upgrade_failure(collider_cleanup)
    assert [path.read_text(encoding="utf-8") for path in tmp_path.glob("upgrade-state-*")] == [
        state_text
    ]
    assert (tmp_path / "docker-state").read_text(encoding="utf-8") == docker_state
    assert all((tmp_path / name).exists() for name in workdirs)

    owner_env = _cleanup_env(tmp_path, run_id="same-key", github_env=github_env_a)
    owner_cleanup = _run_upgrade_step(tmp_path, "Clean up", owner_env)
    assert owner_cleanup.returncode == 0, _upgrade_failure(owner_cleanup)
    state_after = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert state_after["networks"] == {}
    assert state_after["volumes"] == {}
    assert state_after["containers"] == {}
    assert state_after["databases"] == {}
    assert not list(tmp_path.glob("upgrade-state-*"))


def test_two_seeds_same_run_key_claim_state_atomically(tmp_path: Path) -> None:
    run = _upgrade_step_script(UPGRADE_SEED_STEP)
    bash = shutil.which("bash")
    assert bash is not None
    env_a = _upgrade_env(
        tmp_path,
        previous_api="new",
        run_id="race-key",
        github_env=tmp_path / "github-env-race-a",
    )
    env_b = _upgrade_env(
        tmp_path,
        previous_api="new",
        run_id="race-key",
        github_env=tmp_path / "github-env-race-b",
    )
    processes = [
        subprocess.Popen(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
            [bash, "-c", run],
            cwd=tmp_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )
        for env in (env_a, env_b)
    ]
    outputs = [process.communicate(timeout=120) for process in processes]
    results = [
        (process.returncode, stdout + stderr)
        for process, (stdout, stderr) in zip(processes, outputs, strict=True)
    ]
    winners = [result for result in results if result[0] == 0]
    losers = [result for result in results if result[0] != 0]
    assert len(winners) == 1, results
    assert len(losers) == 1, results
    assert "already exists" in losers[0][1], results
    assert len(list(tmp_path.glob("upgrade-state-*"))) == 1
    workdirs = [
        path
        for path in tmp_path.glob("upgrade-*")
        if path.is_dir() and path.name != "upgrade-backup"
    ]
    assert len(workdirs) == 1
    state = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert len(state["networks"]) == 1
    assert len(state["volumes"]) == 1
    assert len(state["databases"]) == 1
    for env_file in (tmp_path / "github-env-race-a", tmp_path / "github-env-race-b"):
        if env_file.exists() and "UPGRADE_STATE_OWNER=" in env_file.read_text(encoding="utf-8"):
            winner_env = env_file
            break
    else:
        raise AssertionError("no winning run recorded its ownership marker")
    winner_run_id = "race-key"
    cleanup_env = _cleanup_env(tmp_path, run_id=winner_run_id, github_env=winner_env)
    cleaned = _run_upgrade_step(tmp_path, "Clean up", cleanup_env)
    assert cleaned.returncode == 0, _upgrade_failure(cleaned)
    state_after = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert state_after["networks"] == {}
    assert state_after["volumes"] == {}
    assert state_after["containers"] == {}
    assert state_after["databases"] == {}


def test_github_run_key_ignores_parent_process(tmp_path: Path) -> None:
    github_env = tmp_path / "github-env"
    seeded = _run_upgrade_seed(
        tmp_path, previous_api="new", run_id="github-identity", github_env=github_env
    )
    assert seeded.returncode == 0, _upgrade_failure(seeded)
    env = _cleanup_env(tmp_path, run_id="github-identity", github_env=github_env)
    cleaned = _run_upgrade_step(tmp_path, "Clean up", env, different_parent=True)
    assert cleaned.returncode == 0, _upgrade_failure(cleaned)
    state_after = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert state_after["networks"] == {}
    assert state_after["volumes"] == {}
    assert state_after["containers"] == {}
    assert state_after["databases"] == {}


def test_local_run_key_includes_parent_process(tmp_path: Path) -> None:
    github_env = tmp_path / "github-env-local"
    seeded = _run_upgrade_seed(tmp_path, previous_api="new", run_id=None, github_env=github_env)
    assert seeded.returncode == 0, _upgrade_failure(seeded)
    env = _cleanup_env(tmp_path, run_id=None, github_env=github_env)
    different = _run_upgrade_step(tmp_path, "Clean up", env, different_parent=True)
    assert different.returncode == 0, _upgrade_failure(different)
    assert "no resources owned" in different.stdout, _upgrade_failure(different)
    state_after = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert state_after["networks"]
    assert state_after["volumes"]
    assert state_after["databases"]

    cleaned = _run_upgrade_step(tmp_path, "Clean up", env)
    assert cleaned.returncode == 0, _upgrade_failure(cleaned)
    state_final = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    assert state_final["networks"] == {}
    assert state_final["volumes"] == {}
    assert state_final["containers"] == {}
    assert state_final["databases"] == {}


def test_seed_refuses_without_github_env_before_creating_resources(tmp_path: Path) -> None:
    env = _upgrade_env(
        tmp_path,
        previous_api="new",
        run_id="no-github-env",
        github_env_enabled=False,
    )
    seeded = _run_upgrade_step(tmp_path, UPGRADE_SEED_STEP, env)

    assert seeded.returncode != 0, _upgrade_failure(seeded)
    assert "GITHUB_ENV is not set" in seeded.stdout + seeded.stderr, _upgrade_failure(seeded)
    assert not list(tmp_path.glob("upgrade-state-*"))
    assert not [
        path
        for path in tmp_path.glob("upgrade-*")
        if path.is_dir() and path.name != "upgrade-backup"
    ]
    assert not (tmp_path / "docker-calls").exists()
    assert not (tmp_path / "docker-state").exists()


def test_partial_state_claim_failure_is_cleaned_after_owner_publication(
    tmp_path: Path,
) -> None:
    github_env = tmp_path / "github-env-partial"
    env = _upgrade_env(tmp_path, previous_api="new", run_id="partial-state", github_env=github_env)
    real_chmod = shutil.which("chmod")
    assert real_chmod is not None
    wrapper = tmp_path / "bin" / "chmod"
    wrapper.write_text(
        f'#!/bin/sh\ncase "$*" in *upgrade-state-*) exit 1 ;; esac\nexec {real_chmod} "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)

    seeded = _run_upgrade_step(tmp_path, UPGRADE_SEED_STEP, env)

    assert seeded.returncode != 0, _upgrade_failure(seeded)
    assert "UPGRADE_STATE_OWNER=" in github_env.read_text(encoding="utf-8")
    assert len(list(tmp_path.glob("upgrade-state-*"))) == 1
    assert not (tmp_path / "docker-calls").exists()
    assert not [
        path
        for path in tmp_path.glob("upgrade-*")
        if path.is_dir() and path.name != "upgrade-backup"
    ]
    cleanup_env = _cleanup_env(tmp_path, run_id="partial-state", github_env=github_env)
    cleaned = _run_upgrade_step(tmp_path, "Clean up", cleanup_env)
    assert cleaned.returncode == 0, _upgrade_failure(cleaned)
    assert not list(tmp_path.glob("upgrade-state-*"))
    assert not (tmp_path / "docker-calls").exists()


def test_the_upgrade_runs_migrate_first_uses_env_files_and_retires_after_readiness() -> None:
    action = _load_yaml(CONTAINER_UPGRADE)
    seed = _step({"steps": action["runs"]["steps"]}, UPGRADE_SEED_STEP)
    cleanup = _step({"steps": action["runs"]["steps"]}, "Clean up")
    seed_run = str(seed.get("run", ""))
    cleanup_run = str(cleanup.get("run", ""))
    assert "former_role='narrare'" in seed_run
    assert "privileged_role='narrare_migrator'" in seed_run
    assert "runtime_role='narrare_app'" in seed_run
    assert "NARRE_FORMER_DB_USER=$former_role" in seed_run
    assert "NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1" in seed_run
    assert '-e PGUSER="$privileged_role" -e PGPASSWORD' in seed_run
    assert "-e PGPASSWORD=" not in seed_run
    assert "-e PGPASSWORD=" not in cleanup_run
    assert "-e NARRE_DB_PASSWORD=" not in seed_run
    assert "-e POSTGRES_PASSWORD=" not in seed_run
    assert "PGPASSWORD=narrare" not in seed_run
    assert seed_run.index('run_migrate "$workdir/migrate.env"') < seed_run.index(
        'start "$candidate"'
    )
    assert "import app.kernel.db.migrate, app.kernel.db.roles" in seed_run
    assert seed_run.index('run_migrate_image "$PREVIOUS" "$workdir/migrate.env"') < (
        seed_run.index('start "$PREVIOUS"')
    )
    assert seed_run.index("/action/verify_restore.py verify-key") < seed_run.index(
        'if [ "$before_revision" != "$head_revision" ]'
    )
    assert seed_run.index('printf \'%s\' "$synthetic_key" > "$workdir/upgrade-synthetic-key"') < (
        seed_run.index("/action/verify_restore.py verify-key")
    )
    assert seed_run.index('if [ "$before_revision" != "$head_revision" ]') < seed_run.index(
        "/action/verify_restore.py verify-restore"
    )
    assert seed_run.index("upgrade-scenes.json") < seed_run.index(
        'run_migrate "$workdir/retire.env"'
    )
    assert seed_run.index('run_migrate "$workdir/rotate.env"') < seed_run.index(
        'run_migrate "$workdir/rollback.env"'
    )
    assert seed_run.index('run_migrate "$workdir/rollback.env"') < seed_run.index(
        'retire --former "$former_role"'
    )
    assert "ALTER ROLE narrare LOGIN PASSWORD" in seed_run
    assert "retire --former" in seed_run
    assert "PGPASSWORD=" not in cleanup_run
    # Password probes must leave loopback: the pinned image trusts it.
    assert (
        "docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' \"$pg\""
        in seed_run
    )
    assert 'psql -h "$pg_ip" -U "$runtime_role"' in seed_run
    assert 'psql -h "$pg_ip" -U "$former_role"' in seed_run
    assert "psql -h 127.0.0.1" not in seed_run
    # Cleanup relies on removing the container's volume, not a NOLOGIN login.
    assert "DROP DATABASE" not in cleanup_run
    assert "psql -U narrare" not in cleanup_run


def test_the_upgrade_rotates_the_runtime_password_with_rollback_and_retires(
    tmp_path: Path,
) -> None:
    completed = _run_upgrade_seed(tmp_path, previous_api="new")
    assert completed.returncode == 0, _upgrade_failure(completed)
    output = completed.stdout + completed.stderr
    assert "runtime role rotated and former role retired" in output, _upgrade_failure(completed)
    state = json.loads((tmp_path / "docker-state").read_text(encoding="utf-8"))
    migrations = state["migrations"]
    assert len(migrations) == 3
    assert migrations[0]["former"] == "narrare"
    assert migrations[1]["former"] == ""
    assert migrations[2]["former"] == ""
    first_password = migrations[0]["password"]
    rotated_password = migrations[1]["password"]
    rolled_back_password = migrations[2]["password"]
    assert first_password
    assert rotated_password
    assert first_password != rotated_password
    assert rolled_back_password == first_password
    assert state["retires"] == ["retire", "retire"]
    assert state["former_login"] is False
    calls = [
        json.loads(line)
        for line in (tmp_path / "docker-calls").read_text(encoding="utf-8").splitlines()
    ]
    joined = "\n".join(" ".join(str(part) for part in call) for call in calls)
    for secret_marker in (
        "PGPASSWORD=",
        "NARRE_DB_PASSWORD=",
        "POSTGRES_PASSWORD=",
        "NARRE_MIGRATION_DATABASE_URL=",
    ):
        assert secret_marker not in joined
    env_files = list(tmp_path.glob("upgrade-*/upgrade.env"))
    assert env_files
    app_env = env_files[0].read_text(encoding="utf-8")
    assert "NARRE_DB_USER=narrare_app" in app_env
    assert "NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1" in app_env
    assert "NARRE_MIGRATION_DATABASE_URL" not in app_env


def test_container_e2e_chat_suite_uses_the_generated_database_password() -> None:
    job = _load_yaml(CONTAINER_GATES)["jobs"]["container-e2e"]
    start = str(_step(job, "Start the image and its database").get("run", ""))
    suite = str(_step(job, "Drive the image with the chat suite").get("run", ""))
    assert "pg_pw=$(python3 -c 'import secrets; print(secrets.token_hex(16))')" in start
    assert 'cat > "$work/pg-url" <<EOF' in start
    assert "postgresql+asyncpg://narrare:$pg_pw@127.0.0.1:5439/narrare" in start
    assert "narrare:narrare@127.0.0.1:5439" not in start
    assert "narrare:narrare@127.0.0.1:5439" not in suite
    assert 'url=$(cat "$work/pg-url")' in suite
    assert 'NARRE_DATABASE_URL="$url"' in suite
    assert "NARRE_E2E_ATTACH=http://127.0.0.1:8080" in suite
    assert "umask 077" in start


def test_container_gates_start_migrate_before_app_and_probe_runtime_rights() -> None:
    jobs = _load_yaml(CONTAINER_GATES)["jobs"]
    e2e = _step(jobs["container-e2e"], "Start the image and its database")
    e2e_run = str(e2e.get("run", ""))
    assert "app.kernel.db.migrate" in e2e_run
    assert "NARRE_MIGRATION_DATABASE_URL=" in e2e_run
    assert "NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1" in e2e_run
    assert e2e_run.index("app.kernel.db.migrate") < e2e_run.index("docker run -d --name e2e-app")
    assert e2e_run.index("pg_isready") < e2e_run.index("app.kernel.db.migrate")
    plain = _step(jobs["container-external"], "A plain PostgreSQL is refused by name")
    plain_run = str(plain.get("run", ""))
    assert "app.kernel.db.migrate" in plain_run
    assert "cannot provide the extension" in plain_run
    assert "docker run -d --name ext-app" not in plain_run
    prepared = _step(
        jobs["container-external"], "An unprivileged user on a prepared server is served"
    )
    prepared_run = str(prepared.get("run", ""))
    assert "GRANT ALL" not in prepared_run
    assert "GRANT CREATE" not in prepared_run
    assert "app.kernel.db.migrate" in prepared_run
    assert "NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1" in prepared_run
    assert "has_schema_privilege" in prepared_run
    for statement in (
        "CREATE TABLE",
        "CREATE EXTENSION",
        "CREATE ROLE",
        "CREATE DATABASE",
    ):
        assert statement in prepared_run
    assert "-e NARRE_DB_PASSWORD=" not in prepared_run


def test_verify_restore_requires_pguser_from_the_environment() -> None:
    script = ROOT / ".github/actions/container-upgrade/verify_restore.py"
    env = {key: value for key, value in os.environ.items() if key not in ("PGUSER", "PGPASSWORD")}
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted helper script
        [sys.executable, str(script), "revision", "--database", "narrare"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert completed.returncode != 0
    assert "PGUSER is not set" in completed.stderr


def test_the_upgrade_gate_uses_the_shared_upgrade_action() -> None:
    # One definition: the reusable gate is the only carrier of the seed
    # script now, so the two callers cannot drift apart again.
    job = _load_yaml(CONTAINER_GATES)["jobs"]["container-upgrade"]
    calls = [
        step
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("./.github/actions/container-upgrade")
    ]
    assert len(calls) == 1
    assert calls[0]["with"]["previous-image"] == "${{ steps.previous.outputs.image }}"
    for path in (PUBLISH, RELEASE_GATES, CONTAINER_GATES):
        assert "upgrade-setup.json" not in path.read_text(encoding="utf-8"), path.name

    action = _load_yaml(CONTAINER_UPGRADE)
    steps = action["runs"]["steps"]
    seed = _step({"steps": steps}, UPGRADE_SEED_STEP)
    assert seed["env"]["PREVIOUS"] == "${{ inputs.previous-image }}"
    assert seed["env"]["ACTION_PATH"] == "${{ github.action_path }}"
    assert "inputs.previous-image" in str(seed["if"])
    cleanup = _step({"steps": steps}, "Clean up")
    assert cleanup["if"] == "always()"
    seed_run = str(seed.get("run", ""))
    cleanup_run = str(cleanup.get("run", ""))
    assert "token=$(python3 -c 'import secrets; print(secrets.token_hex(6))')" in seed_run
    assert "upgrade-net-$token" in seed_run
    assert "upgrade-backup-$token" in seed_run
    assert "upgrade-pg-$token" in seed_run
    assert "upgrade-app-$token" in seed_run
    assert "upgrade_restore_$token" in seed_run
    assert 'workdir="$work/upgrade-$token"' in seed_run
    assert "verify_restore.py" in seed_run
    assert 'if [ -z "${GITHUB_ENV:-}" ]; then' in seed_run
    assert "GITHUB_ENV is not set" in seed_run
    assert "set -o noclobber" in seed_run
    assert "UPGRADE_STATE_OWNER" in seed_run
    assert "could not publish upgrade ownership marker to GITHUB_ENV" in seed_run
    assert seed_run.index("set -o noclobber") < seed_run.index("UPGRADE_STATE_OWNER")
    assert seed_run.index("UPGRADE_STATE_OWNER") < seed_run.index('chmod 600 "$state"')
    assert '-p "$app_port:8000"' in seed_run
    assert "db_port" not in seed_run
    assert 'elif [ -n "${GITHUB_RUN_ID:-}" ]; then' in seed_run
    assert 'run_source="${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT:-0}-${GITHUB_JOB:-job}"' in seed_run
    assert "UPGRADE_STATE_OWNER" in cleanup_run
    assert 'elif [ -n "${GITHUB_RUN_ID:-}" ]; then' in cleanup_run
    assert (
        'run_source="${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT:-0}-${GITHUB_JOB:-job}"' in cleanup_run
    )
    assert "state belongs to another invocation" in cleanup_run
    assert "no resources owned by this run" in cleanup_run
    assert "upgrade-state-$run_key" in cleanup_run
    assert "OWN_TARGET_DB" not in cleanup_run
    assert "DROP DATABASE" not in cleanup_run
    assert "$target_db" not in cleanup_run
    assert 'docker rm -f -v "$pg"' in cleanup_run
    assert 'docker volume rm "$volume"' in cleanup_run
    assert 'docker network rm "$network"' in cleanup_run
