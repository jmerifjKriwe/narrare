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

from scripts import release_compose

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
DRAFT_PUBLISH = 'gh release edit "$TAG" --draft=false --latest=false'
SIGN_STEP = "Sign the tested digest (keyless, Sigstore)"
SBOM_STEP = "Generate the SBOM for the tested digest (Syft)"
SBOM_CHECK_STEP = "Check the SBOM is non-empty"
SBOM_ATTEST_STEP = "Attest the SBOM for the tested digest"
PROVENANCE_ATTEST_STEP = "Attest the build provenance of the tested digest"
VERIFY_SIGNATURE_STEP = "Verify the tested digest signature"
VERIFY_SBOM_STEP = "Verify the SBOM attestation of the tested digest"
VERIFY_PROVENANCE_STEP = "Verify the build provenance attestation of the tested digest"
PROMOTE_STEP = "Promote the tested digest to the version tag"
PUBLISH_STEP = "Publish the draft"
COMPOSE_ASSET_STEP = "Attach the digest-pinned compose file to the draft release"
COMPOSE_DIGEST = "sha256:" + "0123456789abcdef" * 4
SHARED_DECIDE_STEP = "Choose the shared tags to move"
SHARED_MOVE_STEP = "Move the shared tags and mark the newest release Latest"
SHARED_IMAGE = "ghcr.io/owner/repo"
HEAD_SHA = "a" * 40
NEXT_HEAD_SHA = "b" * 40
CANDIDATE_DIGEST = "sha256:" + "c" * 64
OTHER_DIGEST = "sha256:" + "d" * 64
INDEX_WRAPPED_DIGEST = "sha256:" + "e" * 64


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
    assert release["on"]["pull_request_review"]["types"] == ["submitted", "dismissed"]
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

    approval_step = _step(changes_job, "Bind the approval to the current head")
    assert (
        approval_step["env"]["REVIEW_ASSOCIATION"]
        == "${{ github.event.review.author_association }}"
    )
    run = str(approval_step["run"])
    assert run.index('[ "$REVIEW_STATE" != approved ]') < run.index(
        '[ "$REVIEW_ASSOCIATION" != OWNER ]'
    )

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


def _review(
    login: str,
    state: str,
    commit: str = HEAD_SHA,
    ident: int = 1,
    association: str = "OWNER",
) -> dict[str, Any]:
    return {
        "user": {"login": login},
        "state": state,
        "commit_id": commit,
        "id": ident,
        "author_association": association,
    }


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
    association: str = "OWNER",
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    step = _step(
        _load_yaml(RELEASE_GATES)["jobs"]["changes"], "Bind the approval to the current head"
    )
    extra = {
        "PR_NUMBER": "7",
        "EVENT": "pull_request_review",
        "REVIEW_STATE": state,
        "REVIEW_COMMIT": commit,
        "REVIEW_ASSOCIATION": association,
    }
    return _gh_step(tmp_path, str(step["run"]), head=head, status=status, extra=extra)


def test_approval_binds_the_review_commit_to_the_current_head(tmp_path: Path) -> None:
    cases: list[tuple[str, dict[str, Any], str, str]] = [
        ("current", {}, "true", HEAD_SHA),
        ("comment", {"state": "commented"}, "false", ""),
        ("older-commit", {"commit": HEAD_SHA, "head": NEXT_HEAD_SHA}, "false", NEXT_HEAD_SHA),
        ("read-error", {"status": 1}, "false", ""),
        ("dismissed", {"state": "dismissed"}, "false", ""),
        ("non-owner", {"association": "CONTRIBUTOR"}, "false", ""),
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
    after_comment = _run_aggregator(
        tmp_path / "comment-after-approval",
        REVIEWS=[_review("alice", "APPROVED"), _review("alice", "COMMENTED", ident=2)],
    )
    assert after_comment.returncode == 0, after_comment.stdout + after_comment.stderr
    dismissed_ordinary = _run_aggregator(
        tmp_path / "dismissed-ordinary",
        RELEASE_PR="false",
        EVENT="pull_request_review",
        REVIEW_STATE="dismissed",
        APPROVED="",
        APPROVED_HEAD="",
        CONTAINER="skipped",
        CONTAINER_GATES="skipped",
    )
    assert dismissed_ordinary.returncode == 0, dismissed_ordinary.stdout + dismissed_ordinary.stderr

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
        (
            "non-owner-approval",
            {"REVIEWS": [_review("stranger", "APPROVED", association="NONE")]},
        ),
        (
            "review-without-association",
            {
                "REVIEWS": [
                    {
                        "user": {"login": "alice"},
                        "state": "APPROVED",
                        "commit_id": HEAD_SHA,
                        "id": 1,
                    }
                ]
            },
        ),
        (
            "dismissed-despite-standing-approval",
            {
                "REVIEW_STATE": "dismissed",
                "REVIEWS": [_review("bob", "APPROVED")],
            },
        ),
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
    # run and a comment run never share a group, while two owner approvals do.
    # Only a `pull_request` run or a newer owner approval cancels a run: the
    # `always()` aggregator of a cancelled comment run reports red on the very
    # head it can no longer judge.
    group = str(workflow["concurrency"]["group"])
    assert "-approved" in group and "'-review'" in group
    assert (
        "github.event.review.state == 'approved' && "
        "github.event.review.author_association == 'OWNER'" in group
    )
    assert workflow["concurrency"]["cancel-in-progress"] == (
        "${{ github.event_name != 'pull_request_review' || (github.event.review.state"
        " == 'approved' && github.event.review.author_association == 'OWNER') }}"
    )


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


def test_every_gate_pulls_the_one_candidate_digest() -> None:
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
    assert container["outputs"]["digest"] == "${{ steps.digest.outputs.digest }}"

    # The four artefact gates live in the one reusable definition; both
    # callers feed them the digest their own `container` job pushed.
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
    assert publish_gates["with"]["image"] == (
        "${{ needs.resolve.outputs.image }}@${{ needs.container.outputs.digest }}"
    )
    assert publish_gates["with"]["checkout-ref"] == "${{ needs.resolve.outputs.commit }}"
    assert publish_gates["with"]["previous-mode"] == "walk"
    assert publish_gates["with"]["image-base"] == "${{ needs.resolve.outputs.image }}"
    release_gates = _load_yaml(RELEASE_GATES)["jobs"]["container-gates"]
    assert str(release_gates["uses"]).startswith("./.github/workflows/_container-gates.yml")
    assert release_gates["with"]["image"] == (
        "${{ needs.container.outputs.repository }}@${{ needs.container.outputs.digest }}"
    )
    assert release_gates["with"]["previous-mode"] == "latest"
    release_container = _load_yaml(RELEASE_GATES)["jobs"]["container"]
    assert release_container["outputs"]["repository"] == ("${{ steps.push.outputs.repository }}")
    assert release_container["outputs"]["digest"] == "${{ steps.digest.outputs.digest }}"
    release_push = str(_step(release_container, "Push the tested image under its commit")["run"])
    assert 'echo "repository=$image" >> "$GITHUB_OUTPUT"' in release_push
    assert 'echo "source=$image:sha-$SHA" >> "$GITHUB_OUTPUT"' in release_push

    promote = _step(jobs["publish"], PROMOTE_STEP)
    assert promote["env"]["DIGEST"] == "${{ needs.container.outputs.digest }}"
    assert "SOURCE" not in promote["env"]

    assert "pull_request" not in PUBLISH.read_text(encoding="utf-8")


def _digest_fakes(
    tmp_path: Path,
    *,
    manifest_digest: str = "",
    digest_status: int = 0,
    repo_digests: list[str] | None = None,
    repo_digest_status: int = 0,
) -> tuple[Path, Path, Path]:
    """A PATH holding a ``docker`` that answers pushes, pulls and inspections."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    log = tmp_path / "docker-log"
    log.write_text("", encoding="utf-8")
    digests = tmp_path / "repo-digests"
    digests.write_text("".join(f"{digest}\n" for digest in repo_digests or []), encoding="utf-8")
    docker = bin_dir / "docker"
    docker.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'printf \'%s\\n\' "$*" >> "$FAKE_DOCKER_LOG"\n'
        'case "${1:-}" in\n'
        "  login)\n"
        "    cat >/dev/null\n"
        "    exit 0\n"
        "    ;;\n"
        "  tag|push|pull)\n"
        "    exit 0\n"
        "    ;;\n"
        "  buildx)\n"
        '    if [ "${2:-}" = imagetools ] && [ "${3:-}" = inspect ]; then\n'
        '      if [ "${FAKE_DIGEST_STATUS:-0}" != 0 ]; then\n'
        "        printf 'registry unavailable\\n' >&2\n"
        '        exit "${FAKE_DIGEST_STATUS}"\n'
        "      fi\n"
        "      printf '%s\\n' \"${FAKE_MANIFEST_DIGEST:-}\"\n"
        "      exit 0\n"
        "    fi\n"
        "    exit 1\n"
        "    ;;\n"
        "  image)\n"
        '    if [ "${2:-}" = inspect ]; then\n'
        '      if [ "${FAKE_REPO_DIGEST_STATUS:-0}" != 0 ]; then\n'
        "        printf 'image inspect failed\\n' >&2\n"
        '        exit "${FAKE_REPO_DIGEST_STATUS}"\n'
        "      fi\n"
        '      cat "${FAKE_REPO_DIGESTS:?}"\n'
        "      exit 0\n"
        "    fi\n"
        "    exit 1\n"
        "    ;;\n"
        "esac\n"
        "exit 1\n",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    return bin_dir, log, digests


def _digest_env(
    bin_dir: Path,
    log: Path,
    digests: Path,
    output: Path,
    **extra: str,
) -> dict[str, str]:
    return {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GITHUB_OUTPUT": str(output),
        "FAKE_DOCKER_LOG": str(log),
        "FAKE_REPO_DIGESTS": str(digests),
        "TOKEN": "token-123",
        "ACTOR": "tester",
        **extra,
    }


def _run_workflow_script(
    tmp_path: Path, run: str, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"
    return subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


@pytest.mark.parametrize(
    ("workflow_path", "push_source"),
    [
        (PUBLISH, f"ghcr.io/owner/repo:sha-{HEAD_SHA}"),
        (RELEASE_GATES, None),
    ],
    ids=["publish", "release-gates"],
)
def test_the_container_job_reads_and_emits_the_pushed_digest(
    tmp_path: Path,
    workflow_path: Path,
    push_source: str | None,
) -> None:
    container = _load_yaml(workflow_path)["jobs"]["container"]
    assert container["outputs"]["digest"] == "${{ steps.digest.outputs.digest }}"
    names = [str(step.get("name", "")) for step in _steps(container)]
    assert names.index("Push the tested image under its commit") < names.index(
        "Read the pushed digest"
    )
    push = _step(container, "Push the tested image under its commit")
    read = _step(container, "Read the pushed digest")
    assert read.get("id") == "digest"
    script = str(read.get("run", ""))
    assert (
        "docker image inspect \"$SOURCE\" --format '{{range .RepoDigests}}{{println .}}{{end}}'"
        in script
    )
    assert "buildx imagetools inspect" not in script, (
        "the digest must not be read back from the shared mutable tag"
    )
    assert "=~ ^sha256:[0-9a-f]{64}$" in script
    assert 'echo "digest=$digest" >> "$GITHUB_OUTPUT"' in script
    if workflow_path == PUBLISH:
        assert push["env"]["SOURCE"] == "${{ needs.resolve.outputs.source }}"
        assert read["env"]["SOURCE"] == "${{ needs.resolve.outputs.source }}"
    else:
        assert push.get("id") == "push"
        assert read["env"]["SOURCE"] == "${{ steps.push.outputs.source }}"

    bin_dir, log, digests = _digest_fakes(
        tmp_path, repo_digests=[f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}"]
    )
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    env = _digest_env(
        bin_dir,
        log,
        digests,
        output,
        GITHUB_REPOSITORY="Owner/Repo",
        SHA=HEAD_SHA,
    )
    push_env = dict(env)
    if push_source is not None:
        push_env["SOURCE"] = push_source
    pushed = _run_workflow_script(tmp_path, str(push["run"]), push_env)
    assert pushed.returncode == 0, pushed.stdout + pushed.stderr
    pushed_outputs = _outputs(output)
    source = push_source or pushed_outputs["source"]
    assert source == f"ghcr.io/owner/repo:sha-{HEAD_SHA}"
    if push_source is None:
        assert pushed_outputs["repository"] == "ghcr.io/owner/repo"
    read_result = _run_workflow_script(tmp_path, script, {**env, "SOURCE": source})
    assert read_result.returncode == 0, read_result.stdout + read_result.stderr
    assert _outputs(output)["digest"] == CANDIDATE_DIGEST
    calls = log.read_text(encoding="utf-8").splitlines()
    push_index = next(index for index, call in enumerate(calls) if call.startswith("push "))
    inspect_index = next(
        index for index, call in enumerate(calls) if call.startswith("image inspect ")
    )
    assert push_index < inspect_index, calls


@pytest.mark.parametrize(
    ("repo_digests", "digest_status"),
    [
        ([], 0),
        (["ghcr.io/owner/repo@sha256:abc"], 0),
        ([f"ghcr.io/owner/repo@sha256:{'A' * 64}"], 0),
        ([f"ghcr.io/owner/repo@sha512:{'a' * 128}"], 0),
        ([f"ghcr.io/other/repo@{CANDIDATE_DIGEST}"], 0),
        (
            [
                f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}",
                f"ghcr.io/owner/repo@{OTHER_DIGEST}",
            ],
            0,
        ),
        ([], 1),
    ],
    ids=[
        "empty",
        "short",
        "uppercase",
        "other-algorithm",
        "other-repository",
        "multiple",
        "inspect-error",
    ],
)
def test_the_container_digest_must_be_the_one_sha256_of_64_hex_this_push_recorded(
    tmp_path: Path, repo_digests: list[str], digest_status: int
) -> None:
    for workflow_path in (PUBLISH, RELEASE_GATES):
        case_tmp = tmp_path / workflow_path.stem
        case_tmp.mkdir(parents=True)
        read = _step(_load_yaml(workflow_path)["jobs"]["container"], "Read the pushed digest")
        bin_dir, log, digests = _digest_fakes(
            case_tmp, repo_digests=repo_digests, repo_digest_status=digest_status
        )
        output = case_tmp / "github-output"
        output.write_text("", encoding="utf-8")
        completed = _run_workflow_script(
            case_tmp,
            str(read.get("run", "")),
            _digest_env(
                bin_dir,
                log,
                digests,
                output,
                SOURCE=f"ghcr.io/owner/repo:sha-{HEAD_SHA}",
                FAKE_REPO_DIGEST_STATUS=str(digest_status),
            ),
        )
        assert completed.returncode != 0, (workflow_path.name, repo_digests)
        assert _outputs(output) == {}, workflow_path.name


@pytest.mark.parametrize("job", INNER_GATE_JOBS)
@pytest.mark.parametrize(
    "image",
    [
        f"ghcr.io/owner/repo:sha-{HEAD_SHA}",
        "ghcr.io/owner/repo",
        "ghcr.io/owner/repo@sha256:abc",
        "ghcr.io/owner/repo@sha256:" + "A" * 64,
        f"ghcr.io/owner/repo:1.2.3@{CANDIDATE_DIGEST}",
        "",
    ],
    ids=[
        "tag-only",
        "repository-only",
        "short-digest",
        "uppercase-digest",
        "tag-and-digest",
        "empty",
    ],
)
def test_the_gate_refuses_an_image_that_is_not_digest_pinned(
    tmp_path: Path, job: str, image: str
) -> None:
    pull = _step(_load_yaml(CONTAINER_GATES)["jobs"][job], "Pull the image the smoke passed")
    assert pull["env"]["SOURCE"] == "${{ inputs.image }}"
    bin_dir, log, digests = _digest_fakes(tmp_path)
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    completed = _run_workflow_script(
        tmp_path,
        str(pull.get("run", "")),
        _digest_env(bin_dir, log, digests, output, SOURCE=image),
    )
    assert completed.returncode != 0, job
    assert log.read_text(encoding="utf-8") == "", "the gate touched docker before validating"
    assert "digest" in completed.stdout + completed.stderr


@pytest.mark.parametrize("job", INNER_GATE_JOBS)
def test_the_gate_verifies_the_pulled_repo_digest(tmp_path: Path, job: str) -> None:
    source = f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}"
    pull = _step(_load_yaml(CONTAINER_GATES)["jobs"][job], "Pull the image the smoke passed")
    bin_dir, log, digests = _digest_fakes(
        tmp_path,
        repo_digests=[f"ghcr.io/other/repo@{OTHER_DIGEST}", source],
    )
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    completed = _run_workflow_script(
        tmp_path,
        str(pull.get("run", "")),
        _digest_env(bin_dir, log, digests, output, SOURCE=source),
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    assert calls[0] == "login ghcr.io -u tester --password-stdin"
    assert calls[1] == f"pull {source}"
    assert calls[2].startswith(f"image inspect {source} --format ")
    assert calls[3] == f"tag {source} narrare:candidate"


@pytest.mark.parametrize("job", INNER_GATE_JOBS)
@pytest.mark.parametrize(
    "repo_digests",
    [
        [],
        [f"ghcr.io/owner/repo@{OTHER_DIGEST}"],
        [f"ghcr.io/other/repo@{CANDIDATE_DIGEST}"],
    ],
    ids=["no-repo-digest", "other-digest", "other-repository"],
)
def test_the_gate_refuses_an_image_whose_pulled_digest_differs(
    tmp_path: Path, job: str, repo_digests: list[str]
) -> None:
    source = f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}"
    pull = _step(_load_yaml(CONTAINER_GATES)["jobs"][job], "Pull the image the smoke passed")
    bin_dir, log, digests = _digest_fakes(tmp_path, repo_digests=repo_digests)
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    completed = _run_workflow_script(
        tmp_path,
        str(pull.get("run", "")),
        _digest_env(bin_dir, log, digests, output, SOURCE=source),
    )
    assert completed.returncode != 0, job
    assert "does not match" in completed.stdout + completed.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    assert any(call == f"pull {source}" for call in calls)
    assert not any(call.startswith("tag ") for call in calls), "retagged an unverified image"


_WORKFLOW_EXPRESSION = re.compile(r"\$\{\{\s*([^}]+?)\s*\}\}")


def _expand_expression(
    expression: str,
    *,
    needs: dict[str, dict[str, str]] | None = None,
    steps: dict[str, dict[str, str]] | None = None,
    outcomes: dict[str, str] | None = None,
) -> str:
    def resolve(match: re.Match[str]) -> str:
        body = match.group(1).strip()
        needs_match = re.fullmatch(r"needs\.([^.]+)\.outputs\.([^.]+)", body)
        if needs_match is not None:
            job, key = needs_match.groups()
            assert needs is not None and job in needs and key in needs[job], body
            return needs[job][key]
        outcome_match = re.fullmatch(r"steps\.([^.]+)\.outcome", body)
        if outcome_match is not None:
            step = outcome_match.group(1)
            assert outcomes is not None and step in outcomes, body
            return outcomes[step]
        step_match = re.fullmatch(r"steps\.([^.]+)\.outputs\.([^.]+)", body)
        assert step_match is not None, f"unhandled expression {body!r}"
        step, key = step_match.groups()
        assert steps is not None and step in steps and key in steps[step], body
        return steps[step][key]

    expanded = _WORKFLOW_EXPRESSION.sub(resolve, expression)
    assert "${{" not in expanded, f"unresolved expression in {expression!r}"
    return expanded


def _job_output(
    workflow: dict[str, Any], job: str, key: str, steps: dict[str, dict[str, str]]
) -> str:
    expression = str(workflow["jobs"][job]["outputs"][key])
    return _expand_expression(expression, steps=steps)


def test_both_callers_compose_a_digest_pinned_gate_image(tmp_path: Path) -> None:
    publish = _load_yaml(PUBLISH)
    resolve_tmp = tmp_path / "publish" / "resolve"
    resolve_tmp.mkdir(parents=True)
    resolved, resolve_out, resolve_sha = _run_resolve(resolve_tmp)
    assert resolved.returncode == 0, resolved.stdout + resolved.stderr
    resolve_outputs = _outputs(resolve_out)
    publish_container_tmp = tmp_path / "publish" / "container"
    container = publish["jobs"]["container"]
    push = _step(container, "Push the tested image under its commit")
    read = _step(container, "Read the pushed digest")
    bin_dir, log, digests = _digest_fakes(
        publish_container_tmp, repo_digests=[f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}"]
    )
    output = publish_container_tmp / "github-output"
    output.write_text("", encoding="utf-8")
    env = _digest_env(
        bin_dir,
        log,
        digests,
        output,
        GITHUB_REPOSITORY="Owner/Repo",
        SHA=resolve_sha,
        FAKE_MANIFEST_DIGEST=CANDIDATE_DIGEST,
    )
    push_source = _expand_expression(str(push["env"]["SOURCE"]), needs={"resolve": resolve_outputs})
    pushed = _run_workflow_script(
        publish_container_tmp, str(push["run"]), {**env, "SOURCE": push_source}
    )
    assert pushed.returncode == 0, pushed.stdout + pushed.stderr
    output.write_text("", encoding="utf-8")
    read_source = _expand_expression(str(read["env"]["SOURCE"]), needs={"resolve": resolve_outputs})
    read_result = _run_workflow_script(
        publish_container_tmp,
        str(read.get("run", "")),
        {**env, "SOURCE": read_source},
    )
    assert read_result.returncode == 0, read_result.stdout + read_result.stderr
    publish_steps = {"digest": _outputs(output)}
    publish_expr = str(publish["jobs"]["container-gates"]["with"]["image"])
    publish_needs: dict[str, dict[str, str]] = {"resolve": resolve_outputs}
    for key in re.findall(r"needs\.container\.outputs\.([^.}\s]+)", publish_expr):
        publish_needs.setdefault("container", {})[key] = _job_output(
            publish, "container", key, publish_steps
        )
    publish_image = _expand_expression(publish_expr, needs=publish_needs)

    release = _load_yaml(RELEASE_GATES)
    release_container_tmp = tmp_path / "release" / "container"
    container = release["jobs"]["container"]
    push = _step(container, "Push the tested image under its commit")
    read = _step(container, "Read the pushed digest")
    bin_dir, log, digests = _digest_fakes(
        release_container_tmp, repo_digests=[f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}"]
    )
    output = release_container_tmp / "github-output"
    output.write_text("", encoding="utf-8")
    env = _digest_env(
        bin_dir,
        log,
        digests,
        output,
        GITHUB_REPOSITORY="Owner/Repo",
        SHA=HEAD_SHA,
        FAKE_MANIFEST_DIGEST=CANDIDATE_DIGEST,
    )
    pushed = _run_workflow_script(release_container_tmp, str(push["run"]), env)
    assert pushed.returncode == 0, pushed.stdout + pushed.stderr
    push_outputs = _outputs(output)
    output.write_text("", encoding="utf-8")
    read_source = _expand_expression(str(read["env"]["SOURCE"]), steps={"push": push_outputs})
    read_result = _run_workflow_script(
        release_container_tmp,
        str(read.get("run", "")),
        {**env, "SOURCE": read_source},
    )
    assert read_result.returncode == 0, read_result.stdout + read_result.stderr
    release_steps = {"push": push_outputs, "digest": _outputs(output)}
    release_expr = str(release["jobs"]["container-gates"]["with"]["image"])
    release_needs: dict[str, dict[str, str]] = {}
    for key in re.findall(r"needs\.container\.outputs\.([^.}\s]+)", release_expr):
        release_needs.setdefault("container", {})[key] = _job_output(
            release, "container", key, release_steps
        )
    release_image = _expand_expression(release_expr, needs=release_needs)

    expected = f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}"
    assert publish_image == expected, publish_image
    assert release_image == expected, release_image

    for job in INNER_GATE_JOBS:
        pull = _step(_load_yaml(CONTAINER_GATES)["jobs"][job], "Pull the image the smoke passed")
        for label, image in (("publish", publish_image), ("release-gates", release_image)):
            case_tmp = tmp_path / "gates" / label / job
            bin_dir, log, digests = _digest_fakes(case_tmp, repo_digests=[image])
            output = case_tmp / "github-output"
            output.write_text("", encoding="utf-8")
            completed = _run_workflow_script(
                case_tmp,
                str(pull.get("run", "")),
                _digest_env(bin_dir, log, digests, output, SOURCE=image),
            )
            assert completed.returncode == 0, (
                label,
                job,
                completed.stdout + completed.stderr,
            )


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
        # The upgrade action names its app per run from its token.
        CONTAINER_UPGRADE: {'"$app"'},
    }[workflow]
    if workflow == CONTAINER_UPGRADE:
        assert '"$pg"' not in names, "the pgvector server is not an app container"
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
        'if [ "${1:-}" = release ] && [ "${2:-}" = upload ]; then\n'
        '  if [ "${FAKE_UPLOAD_STATUS:-0}" != 0 ]; then exit "${FAKE_UPLOAD_STATUS}"; fi\n'
        '  cp "${4:?}" "${FAKE_UPLOAD_OUT:?}"\n'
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
        'if [ "${1:-}" = image ] && [ "${2:-}" = inspect ]; then\n'
        "  printf '%s\\n' \"${FAKE_REPO_DIGEST:-}\"\n"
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
        "FAKE_UPLOAD_STATUS": "0",
        "FAKE_UPLOAD_OUT": str(tmp_path / "uploaded-asset"),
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


@pytest.mark.parametrize("tag", ["v1.2", "v1.2.3-rc.1", "v01.2.3", "v1.2.3.4"])
def test_resolve_refuses_a_version_that_is_not_strict_semver(tmp_path: Path, tag: str) -> None:
    # A prerelease or malformed version must fail before the build and before
    # any tag moves or the draft becomes public; shared-tags keeps its own
    # check as a safeguard.
    completed, output, _sha = _run_resolve(tmp_path, ref_name=tag)

    assert completed.returncode != 0
    assert "not strict MAJOR.MINOR.PATCH" in completed.stdout + completed.stderr
    assert _outputs(output) == {}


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


def test_publish_signs_attests_and_verifies_the_tested_digest() -> None:
    publish = _load_yaml(PUBLISH)["jobs"]["publish"]
    steps = _steps(publish)
    names = [str(step.get("name", "")) for step in steps]

    login = _step(publish, "Log in to GHCR")
    assert login["env"]["TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    install = _step(publish, "Install Cosign (keyless signing)")
    assert str(install.get("uses", "")).startswith("sigstore/cosign-installer@")
    installer_pin = str(install["uses"]).split("@", 1)[1]
    assert re.fullmatch(r"[0-9a-f]{40}", installer_pin), "cosign installer is not SHA-pinned"

    sign = _step(publish, SIGN_STEP)
    assert sign.get("id") == "sign"
    assert sign["env"] == {
        "IMAGE": "${{ needs.resolve.outputs.image }}",
        "DIGEST": "${{ needs.container.outputs.digest }}",
    }
    sign_run = str(sign.get("run", ""))
    assert 'cosign sign --yes "$IMAGE@$DIGEST"' in sign_run
    assert "imagetools inspect" not in sign_run, "signing must not resolve the version tag"
    assert "GITHUB_OUTPUT" not in sign_run, "the digest is not re-resolved"

    syft = _step(publish, SBOM_STEP)
    assert str(syft.get("uses", "")).startswith("anchore/sbom-action@")
    syft_pinned = str(syft["uses"]).split("@", 1)[1]
    assert re.fullmatch(r"[0-9a-f]{40}", syft_pinned), "syft action is not SHA-pinned"
    syft_with = syft["with"]
    assert syft_with["image"] == (
        "${{ needs.resolve.outputs.image }}@${{ needs.container.outputs.digest }}"
    )
    assert str(syft_with["syft-version"]).startswith("v"), "Syft must be version-pinned"
    assert syft_with["upload-artifact"] == "false"
    assert syft_with["upload-release-assets"] == "false"
    assert syft_with["output-file"] == "sbom.spdx.json"

    guard = _step(publish, SBOM_CHECK_STEP)
    guard_run = str(guard.get("run", ""))
    assert "[ ! -s sbom.spdx.json ]" in guard_run
    assert "exit 1" in guard_run

    for name, prefix in (
        (SBOM_ATTEST_STEP, "actions/attest@"),
        (PROVENANCE_ATTEST_STEP, "actions/attest-build-provenance@"),
    ):
        step = _step(publish, name)
        assert str(step.get("uses", "")).startswith(prefix), name
        pinned = str(step["uses"]).split("@", 1)[1]
        assert re.fullmatch(r"[0-9a-f]{40}", pinned), f"{name}: action is not SHA-pinned"
        assert step["with"]["subject-name"] == "${{ needs.resolve.outputs.image }}"
        assert step["with"]["subject-digest"] == "${{ needs.container.outputs.digest }}"
        assert step["with"]["push-to-registry"] == "true"

    assert _step(publish, SBOM_ATTEST_STEP)["with"]["sbom-path"] == "sbom.spdx.json"

    verify_specs = (
        (VERIFY_SIGNATURE_STEP, "cosign verify \\", None),
        (VERIFY_SBOM_STEP, "cosign verify-attestation \\", "https://spdx.dev/Document/v2.3"),
        (
            VERIFY_PROVENANCE_STEP,
            "cosign verify-attestation \\",
            "https://slsa.dev/provenance/v1",
        ),
    )
    for name, command, predicate_type in verify_specs:
        step = _step(publish, name)
        assert step["env"] == {
            "IMAGE": "${{ needs.resolve.outputs.image }}",
            "DIGEST": "${{ needs.container.outputs.digest }}",
        }
        run = str(step.get("run", ""))
        assert command in run, name
        assert '--certificate-identity-regexp "$identity_regexp"' in run, name
        assert '--certificate-oidc-issuer "https://token.actions.githubusercontent.com"' in run, (
            name
        )
        assert '"$IMAGE@$DIGEST"' in run, name
        if predicate_type is None:
            assert "--type" not in run, name
        else:
            assert f"--type {predicate_type}" in run, name

    expected = [
        "Log in to GHCR",
        "Install Cosign (keyless signing)",
        SIGN_STEP,
        SBOM_STEP,
        SBOM_CHECK_STEP,
        SBOM_ATTEST_STEP,
        PROVENANCE_ATTEST_STEP,
        VERIFY_SIGNATURE_STEP,
        VERIFY_SBOM_STEP,
        VERIFY_PROVENANCE_STEP,
        PROMOTE_STEP,
        "Remove stale workflow blocks from the draft notes",
        "Record the digest and the size in the draft notes",
        "Record the internal-commit count in the draft notes",
        "",
        COMPOSE_ASSET_STEP,
        "Say so when the promotion did not happen",
        PUBLISH_STEP,
    ]
    assert names == expected, "the publish job steps are out of order"


def test_publish_uses_only_the_tested_digest_and_never_resolves_a_candidate_tag() -> None:
    publish = _load_yaml(PUBLISH)["jobs"]["publish"]
    text = json.dumps(publish)

    for forbidden in (
        "needs.container.outputs.source",
        "needs.resolve.outputs.source",
        "steps.sign.outputs.digest",
        "SOURCE",
        'imagetools inspect "$IMAGE:$VERSION"',
    ):
        assert forbidden not in text, forbidden

    promote = _step(publish, PROMOTE_STEP)
    assert promote.get("id") == "promote"
    assert (
        'docker buildx imagetools create --prefer-index=false --tag "$target" "$source_ref"'
        in str(promote.get("run", ""))
    ), "promotion must preserve the single manifest digest instead of wrapping it in an index"
    assert promote["env"] == {
        "IMAGE": "${{ needs.resolve.outputs.image }}",
        "DIGEST": "${{ needs.container.outputs.digest }}",
        "VERSION": "${{ needs.resolve.outputs.version }}",
    }
    warning = _step(publish, "Say so when the promotion did not happen")
    assert warning["env"]["PROMOTED"] == "${{ steps.promote.outcome }}"
    record = _step(publish, "Record the digest and the size in the draft notes")
    assert record["env"]["DIGEST"] == "${{ needs.container.outputs.digest }}"
    assert "imagetools" not in str(record["run"])

    final = _step(publish, PUBLISH_STEP)
    assert "LATEST" not in final["env"]
    assert DRAFT_PUBLISH in str(final.get("run", ""))


def test_publish_does_not_decide_or_move_shared_tags() -> None:
    publish = _load_yaml(PUBLISH)["jobs"]["publish"]
    text = json.dumps(publish)

    assert "Choose the shared tags this release may move" not in text
    assert SHARED_DECIDE_STEP not in text
    assert SHARED_MOVE_STEP not in text
    assert "steps.shared" not in text
    assert "MAJOR_MINOR" not in text
    assert "PROMOTE_MINOR" not in text
    assert "PROMOTE_LATEST" not in text
    assert "$IMAGE:latest" not in text
    assert "$IMAGE:$MAJOR_MINOR" not in text
    assert "latest=true" not in text


def test_shared_tags_job_owns_the_global_serialized_lane() -> None:
    workflow = _load_yaml(PUBLISH)
    jobs = workflow["jobs"]

    assert "shared-tags" in jobs, "publish.yml is missing the shared-tags job"
    shared = jobs["shared-tags"]
    assert set(_needs(shared)) == {"publish"}
    assert shared["concurrency"] == {
        "group": "publish-promote",
        "cancel-in-progress": "false",
    }
    # The immutable publication and the draft must not wait behind another
    # release's shared tags; only shared-tags owns the global lane.
    assert "concurrency" not in jobs["publish"]
    for name, job in jobs.items():
        if name == "shared-tags":
            continue
        assert "publish-promote" not in json.dumps(job), name
    assert shared["permissions"] == {"contents": "write", "packages": "write"}


def test_shared_tags_job_chooses_moves_and_marks_the_latest_release() -> None:
    shared = _load_yaml(PUBLISH)["jobs"]["shared-tags"]

    assert shared["env"]["TAG"] == "${{ inputs.tag || github.ref_name }}"
    names = [str(step.get("name", "")) for step in _steps(shared)]
    assert names == ["Log in to GHCR", SHARED_DECIDE_STEP, SHARED_MOVE_STEP]

    decide = _step(shared, SHARED_DECIDE_STEP)
    assert decide.get("id") == "shared"
    assert decide["env"] == {
        "GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}",
        "GH_REPO": "${{ github.repository }}",
    }
    decide_run = str(decide.get("run", ""))
    assert "--paginate" in decide_run
    assert '"$scope/$owner/packages/container/$package/versions$filter"' in decide_run
    assert "scope=orgs" in decide_run
    assert "scope=users" in decide_run
    assert "latest_version=" in decide_run
    assert "latest_release_version=" in decide_run
    assert "line_tags=" in decide_run
    assert "gh release list --exclude-drafts --limit 100 --json tagName" in decide_run

    move = _step(shared, SHARED_MOVE_STEP)
    assert move.get("id") == "move"
    assert move["env"] == {
        "GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}",
        "GH_REPO": "${{ github.repository }}",
        "IMAGE": "${{ steps.shared.outputs.image }}",
        "LATEST_VERSION": "${{ steps.shared.outputs.latest_version }}",
        "LATEST_RELEASE_VERSION": "${{ steps.shared.outputs.latest_release_version }}",
        "LINE_TAGS": "${{ steps.shared.outputs.line_tags }}",
    }
    move_run = str(move.get("run", ""))
    assert "docker buildx imagetools create --prefer-index=false" in move_run
    assert '--tag "$target" "$IMAGE@$digest"' in move_run
    assert 'gh release edit "v$LATEST_RELEASE_VERSION" --latest=true' in move_run


def test_notify_failure_reports_shared_tags_failures() -> None:
    jobs = _load_yaml(PUBLISH)["jobs"]
    notify = jobs["notify-failure"]

    assert "shared-tags" in _needs(notify)
    collect = _step(notify, "Collect publish result")
    assert collect["env"]["SHARED_TAGS_RESULT"] == "${{ needs.shared-tags.result }}"
    assert 'note "shared-tags" "$SHARED_TAGS_RESULT"' in str(collect.get("run", ""))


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
        COMPOSE_ASSET_STEP
    )
    assert names.index(COMPOSE_ASSET_STEP) < names.index("Say so when the promotion did not happen")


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


def _install_publish_fakes(
    tmp_path: Path,
    *,
    tags: dict[str, str] | None = None,
    body: str = "## What's Changed\n\n* a real change by @someone in #1\n",
    active_tags: list[str] | None = None,
    published_releases: list[str] | None = None,
    owner_type: str = "Organization",
) -> Path:
    """Stub docker, cosign and gh with a local fake registry; no network."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (tmp_path / "docker-log").write_text("", encoding="utf-8")
    (tmp_path / "cosign-log").write_text("", encoding="utf-8")
    (tmp_path / "gh-log").write_text("", encoding="utf-8")
    (tmp_path / "registry").write_text(
        "".join(f"{ref} {digest}\n" for ref, digest in (tags or {}).items()),
        encoding="utf-8",
    )
    (tmp_path / "active-tags").write_text(
        "".join(f"{tag}\n" for tag in (active_tags or [])),
        encoding="utf-8",
    )
    if published_releases is None:
        published_releases = [
            f"v{tag}"
            for tag in (active_tags or [])
            if re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", tag)
        ]
    (tmp_path / "releases").write_text(
        "".join(f"{tag}\n" for tag in published_releases),
        encoding="utf-8",
    )
    (tmp_path / "owner-type").write_text(f"{owner_type}\n", encoding="utf-8")
    (tmp_path / "draft-body").write_text(body, encoding="utf-8")
    docker = bin_dir / "docker"
    docker.write_text(
        r"""#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >> "$FAKE_DOCKER_LOG"
if [ "${1:-}" = login ]; then
  cat >/dev/null
  exit 0
fi
if [ "${1:-}" = buildx ] && [ "${2:-}" = imagetools ]; then
  if [ "${3:-}" = inspect ]; then
    ref="${4:-}"
    digest=$(awk -v ref="$ref" '$1 == ref { print $2; exit }' "$FAKE_REGISTRY")
    if [ -n "$digest" ]; then
      printf '%s\n' "$digest"
      exit 0
    fi
    if [ -n "${FAKE_INSPECT_ERROR:-}" ]; then
      printf '%s\n' "$FAKE_INSPECT_ERROR" >&2
    else
      printf 'ERROR: %s: not found\n' "$ref" >&2
    fi
    exit 1
  fi
  if [ "${3:-}" = create ]; then
    if [ "${FAKE_CREATE_FAIL:-0}" = 1 ]; then
      printf 'create failed\n' >&2
      exit 1
    fi
    target=""
    prefer_index=true
    shift 3
    while [ "$#" -gt 0 ]; do
      case "$1" in
        --prefer-index=false) prefer_index=false; shift ;;
        --prefer-index=true|--prefer-index) prefer_index=true; shift ;;
        --tag) target="$2"; shift 2 ;;
        --*) printf 'unsupported imagetools create flag %s\n' "$1" >&2; exit 2 ;;
        *) source="$1"; shift ;;
      esac
    done
    digest="${source#*@}"
    if [ -n "${FAKE_CREATE_STORE_DIGEST:-}" ]; then
      stored="$FAKE_CREATE_STORE_DIGEST"
    elif [ "$prefer_index" = false ]; then
      # --prefer-index=false copies a single manifest byte-for-byte, keeping
      # the digest. The default wraps it in a new manifest list with a new
      # digest, exactly as buildx does for a single non-index source.
      stored="$digest"
    else
      stored="$FAKE_INDEX_WRAPPED_DIGEST"
    fi
    awk -v ref="$target" -v d="$stored" '$1 != ref { print } END { print ref, d }' \
      "$FAKE_REGISTRY" > "$FAKE_REGISTRY.tmp"
    mv "$FAKE_REGISTRY.tmp" "$FAKE_REGISTRY"
    exit 0
  fi
fi
exit 1
""",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    cosign = bin_dir / "cosign"
    cosign.write_text(
        r"""#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >> "$FAKE_COSIGN_LOG"
fail="${FAKE_COSIGN_FAIL:-}"
if [ "${1:-}" = sign ] && [ "$fail" = sign ]; then
  echo "cosign sign failed" >&2
  exit 1
fi
if [ "${1:-}" = verify ] && [ "$fail" = verify-signature ]; then
  echo "signature verify failed" >&2
  exit 1
fi
if [ "${1:-}" = verify-attestation ]; then
  if [ "$fail" = verify-sbom ] \
    && [[ " $* " == *" --type https://spdx.dev/Document/v2.3 "* ]]; then
    echo "sbom verify failed" >&2
    exit 1
  fi
  if [ "$fail" = verify-provenance ] \
    && [[ " $* " == *" --type https://slsa.dev/provenance/v1 "* ]]; then
    echo "provenance verify failed" >&2
    exit 1
  fi
fi
exit 0
""",
        encoding="utf-8",
    )
    cosign.chmod(0o755)
    gh = bin_dir / "gh"
    gh.write_text(
        r"""#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >> "$FAKE_GH_LOG"
if [ "${1:-}" = api ]; then
  case "$*" in
    *" --paginate "*)
      if [ "${FAKE_TAGS_STATUS:-0}" != 0 ]; then exit "${FAKE_TAGS_STATUS}"; fi
      cat "$FAKE_ACTIVE_TAGS"
      exit 0
      ;;
    *" --jq .owner.type"*)
      if [ "${FAKE_OWNER_STATUS:-0}" != 0 ]; then exit "${FAKE_OWNER_STATUS}"; fi
      cat "$FAKE_OWNER_TYPE"
      exit 0
      ;;
  esac
  exit 1
fi
if [ "${1:-}" = release ] && [ "${2:-}" = view ]; then
  case " $* " in
    *" --json body "*) cat "$FAKE_BODY"; exit 0 ;;
  esac
  printf 'true\n'
  exit 0
fi
if [ "${1:-}" = release ] && [ "${2:-}" = upload ]; then
  if [ "${FAKE_UPLOAD_STATUS:-0}" != 0 ]; then exit "${FAKE_UPLOAD_STATUS}"; fi
  cp "${4:?}" "${FAKE_UPLOAD_OUT:?}"
  exit 0
fi
if [ "${1:-}" = release ] && [ "${2:-}" = edit ]; then
  previous=""
  for argument in "$@"; do
    if [ "$previous" = --notes-file ]; then
      cp "$argument" "$FAKE_NOTES_OUT"
    fi
    previous="$argument"
  done
  exit 0
fi
if [ "${1:-}" = release ] && [ "${2:-}" = list ]; then
  cat "$FAKE_RELEASES"
  exit 0
fi
exit 1
""",
        encoding="utf-8",
    )
    gh.chmod(0o755)
    return bin_dir


def _workflow_fake_env(
    tmp_path: Path,
    bin_dir: Path,
    output: Path,
    extra: dict[str, str] | None,
) -> dict[str, str]:
    return {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GITHUB_OUTPUT": str(output),
        "GITHUB_REPOSITORY": "Owner/Repo",
        "GH_TOKEN": "token-123",
        "GH_REPO": "Owner/Repo",
        "FAKE_DOCKER_LOG": str(tmp_path / "docker-log"),
        "FAKE_COSIGN_LOG": str(tmp_path / "cosign-log"),
        "FAKE_GH_LOG": str(tmp_path / "gh-log"),
        "FAKE_REGISTRY": str(tmp_path / "registry"),
        "FAKE_RELEASES": str(tmp_path / "releases"),
        "FAKE_BODY": str(tmp_path / "draft-body"),
        "FAKE_NOTES_OUT": str(tmp_path / "edited-notes"),
        "FAKE_ACTIVE_TAGS": str(tmp_path / "active-tags"),
        "FAKE_OWNER_TYPE": str(tmp_path / "owner-type"),
        "FAKE_COSIGN_FAIL": "",
        "FAKE_CREATE_FAIL": "0",
        "FAKE_INSPECT_ERROR": "",
        "FAKE_CREATE_STORE_DIGEST": "",
        "FAKE_INDEX_WRAPPED_DIGEST": INDEX_WRAPPED_DIGEST,
        "FAKE_TAGS_STATUS": "0",
        "FAKE_OWNER_STATUS": "0",
        "FAKE_UPLOAD_STATUS": "0",
        "FAKE_UPLOAD_OUT": str(tmp_path / "uploaded-asset"),
        "RUNNER_TEMP": str(tmp_path / "runner-temp"),
        **(extra or {}),
    }


def _run_workflow_step(
    tmp_path: Path,
    job_name: str,
    step_name: str,
    bin_dir: Path,
    output: Path,
    extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    jobs = _load_yaml(PUBLISH)["jobs"]
    assert job_name in jobs, f"publish.yml is missing the {job_name!r} job"
    step = _step(jobs[job_name], step_name)
    run = step.get("run")
    assert isinstance(run, str), f"{step_name!r} has no shell script"
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"
    if job_name == "publish":
        scripts = tmp_path / "scripts"
        scripts.mkdir(exist_ok=True)
        shutil.copy2(ROOT / "scripts" / "release_compose.py", scripts / "release_compose.py")
        shutil.copy2(ROOT / "docker-compose.release.yml", tmp_path / "docker-compose.release.yml")
    return subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_workflow_fake_env(tmp_path, bin_dir, output, extra),
    )


def _run_publish_step(
    tmp_path: Path,
    step_name: str,
    *,
    tags: dict[str, str] | None = None,
    body: str = "## What's Changed\n\n* a real change by @someone in #1\n",
    extra: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    bin_dir = _install_publish_fakes(tmp_path, tags=tags, body=body)
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    completed = _run_workflow_step(tmp_path, "publish", step_name, bin_dir, output, extra)
    return completed, _outputs(output)


def _run_shared_tags_in_place(
    tmp_path: Path,
    bin_dir: Path,
    *,
    tag: str,
    extra: dict[str, str] | None = None,
) -> tuple[
    subprocess.CompletedProcess[str],
    subprocess.CompletedProcess[str] | None,
    dict[str, str],
]:
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    base_extra = {"TAG": tag, **(extra or {})}
    decision = _run_workflow_step(
        tmp_path, "shared-tags", SHARED_DECIDE_STEP, bin_dir, output, base_extra
    )
    outputs = _outputs(output)
    if decision.returncode != 0:
        return decision, None, outputs
    output.write_text("", encoding="utf-8")
    move = _run_workflow_step(
        tmp_path,
        "shared-tags",
        SHARED_MOVE_STEP,
        bin_dir,
        output,
        {
            **base_extra,
            "IMAGE": outputs["image"],
            "LATEST_VERSION": outputs["latest_version"],
            "LATEST_RELEASE_VERSION": outputs["latest_release_version"],
            "LINE_TAGS": outputs["line_tags"],
        },
    )
    return decision, move, outputs


def _run_shared_tags(
    tmp_path: Path,
    *,
    tag: str,
    tags: dict[str, str],
    active_tags: list[str],
    published_releases: list[str] | None = None,
    owner_type: str = "Organization",
    extra: dict[str, str] | None = None,
) -> tuple[
    subprocess.CompletedProcess[str],
    subprocess.CompletedProcess[str] | None,
    dict[str, str],
]:
    bin_dir = _install_publish_fakes(
        tmp_path,
        tags=tags,
        active_tags=active_tags,
        published_releases=published_releases,
        owner_type=owner_type,
    )
    return _run_shared_tags_in_place(tmp_path, bin_dir, tag=tag, extra=extra)


def _tool_lines(path: Path) -> list[list[str]]:
    return [line.split() for line in path.read_text(encoding="utf-8").splitlines()]


def _registry_tags(tmp_path: Path) -> dict[str, str]:
    registry = tmp_path / "registry"
    return {
        ref: digest
        for line in registry.read_text(encoding="utf-8").splitlines()
        if line.strip()
        for ref, digest in [line.split()]
    }


def _docker_creates(tmp_path: Path) -> list[list[str]]:
    return [
        line
        for line in _tool_lines(tmp_path / "docker-log")
        if line[:3] == ["buildx", "imagetools", "create"]
    ]


class _ConcurrencyGroup:
    """GitHub Actions concurrency: one running and one pending run at most.

    A new run queued while another is pending cancels that pending run; the
    running run completes unaffected (cancel-in-progress: false).
    """

    def __init__(self) -> None:
        self.running: str | None = None
        self.pending: str | None = None
        self.cancelled: list[str] = []
        self.executed: list[str] = []

    def submit(self, name: str) -> None:
        if self.running is None:
            self.running = name
            return
        if self.pending is not None:
            self.cancelled.append(self.pending)
        self.pending = name

    def finish(self) -> str:
        assert self.running is not None, "no run is active"
        finished = self.running
        self.executed.append(finished)
        self.running = self.pending
        self.pending = None
        return finished


def _sync_active_tags(tmp_path: Path) -> None:
    """Make the fake package listing name every tag now in the fake registry."""
    tags = sorted(ref.rsplit(":", 1)[1] for ref in _registry_tags(tmp_path))
    (tmp_path / "active-tags").write_text("".join(f"{tag}\n" for tag in tags), encoding="utf-8")


def _publish_needs(version: str, digest: str, *, sha: str = HEAD_SHA) -> dict[str, dict[str, str]]:
    source = f"{SHARED_IMAGE}:sha-{sha}"
    return {
        "resolve": {
            "tag": f"v{version}",
            "version": version,
            "commit": sha,
            "image": SHARED_IMAGE,
            "major_minor": version.rsplit(".", 1)[0],
            "source": source,
            "internal_commits": "",
            "previous_tag": "",
        },
        "container": {
            "source": source,
            "size": "300000000",
            "digest": digest,
        },
    }


def _expand_step_value(
    value: str,
    *,
    needs: dict[str, dict[str, str]],
    steps: dict[str, dict[str, str]],
    outcomes: dict[str, str],
) -> str:
    for literal, replacement in (
        ("${{ secrets.GITHUB_TOKEN }}", "token-123"),
        ("${{ github.repository }}", "Owner/Repo"),
        ("${{ github.actor }}", "tester"),
    ):
        value = value.replace(literal, replacement)
    return _expand_expression(value, needs=needs, steps=steps, outcomes=outcomes)


def _run_publish_job(
    tmp_path: Path,
    bin_dir: Path,
    *,
    needs: dict[str, dict[str, str]],
    extra_env: dict[str, str] | None = None,
) -> tuple[
    bool,
    dict[str, subprocess.CompletedProcess[str]],
    dict[str, str],
]:
    """Run the publish job's shell steps with Actions' step conditions.

    Steps that use an action have no shell and are treated as succeeded; the
    structure tests pin their inputs and order. Every shell step runs against
    the shared fake tools in ``tmp_path``.
    """
    steps = _steps(_load_yaml(PUBLISH)["jobs"]["publish"])
    output = tmp_path / "github-output"
    failed = False
    results: dict[str, subprocess.CompletedProcess[str]] = {}
    outcomes: dict[str, str] = {}
    step_outputs: dict[str, dict[str, str]] = {}
    for step in steps:
        name = str(step.get("name", ""))
        step_id = str(step["id"]) if step.get("id") is not None else ""
        condition = step.get("if")
        assert condition in (None, "failure()"), (
            f"{name!r} has unsupported if condition {condition!r}; extend the simulator"
        )
        if condition == "failure()":
            if not failed:
                if step_id:
                    outcomes[step_id] = "skipped"
                continue
        elif failed:
            if step_id:
                outcomes[step_id] = "skipped"
            continue
        if "run" not in step:
            if step_id:
                outcomes[step_id] = "success"
            continue
        raw_env = cast("dict[str, Any]", step.get("env") or {})
        env = {
            str(key): _expand_step_value(
                str(value), needs=needs, steps=step_outputs, outcomes=outcomes
            )
            for key, value in raw_env.items()
        }
        output.write_text("", encoding="utf-8")
        completed = _run_workflow_step(
            tmp_path,
            "publish",
            name,
            bin_dir,
            output,
            {**env, **(extra_env or {})},
        )
        results[name] = completed
        produced = _outputs(output)
        if step_id and produced:
            step_outputs[step_id] = produced
        if completed.returncode != 0:
            failed = True
            if step_id:
                outcomes[step_id] = "failure"
        elif step_id:
            outcomes[step_id] = "success"
    return not failed, results, outcomes


def test_the_shared_tags_job_serializes_every_tag_globally() -> None:
    shared = _load_yaml(PUBLISH)["jobs"]["shared-tags"]
    concurrency = shared["concurrency"]
    publish = _load_yaml(PUBLISH)["jobs"]["publish"]

    group = str(concurrency["group"])
    assert group.strip(), "the promotion lane needs a name"
    assert "${{" not in group, "the promotion lane must be a constant shared by every tag"
    assert concurrency["cancel-in-progress"] == "false"
    assert "concurrency" not in publish, "publication must not wait behind shared tags"


def test_shared_tags_moves_latest_and_every_line_tag_to_the_newest_digests(
    tmp_path: Path,
) -> None:
    tags = {
        f"{SHARED_IMAGE}:2.0.0": CANDIDATE_DIGEST,
        f"{SHARED_IMAGE}:1.2.3": OTHER_DIGEST,
        f"{SHARED_IMAGE}:1.2.1": INDEX_WRAPPED_DIGEST,
    }

    decision, move, outputs = _run_shared_tags(
        tmp_path,
        tag="v1.2.3",
        tags=tags,
        active_tags=[
            "2.0.0",
            "1.2.1",
            "1.2.3",
            "latest",
            "1.2",
            "sha-deadbeef",
            "1.2.3-rc.1",
            "01.2.3",
            "1.2.3.4",
        ],
    )

    assert decision.returncode == 0, decision.stdout + decision.stderr
    assert move is not None, decision.stdout + decision.stderr
    assert move.returncode == 0, move.stdout + move.stderr
    assert outputs == {
        "image": SHARED_IMAGE,
        "latest_version": "2.0.0",
        "latest_release_version": "2.0.0",
        "line_tags": "1.2=1.2.3 2.0=2.0.0",
    }
    assert _registry_tags(tmp_path) == {
        f"{SHARED_IMAGE}:2.0.0": CANDIDATE_DIGEST,
        f"{SHARED_IMAGE}:1.2.3": OTHER_DIGEST,
        f"{SHARED_IMAGE}:1.2.1": INDEX_WRAPPED_DIGEST,
        f"{SHARED_IMAGE}:latest": CANDIDATE_DIGEST,
        f"{SHARED_IMAGE}:1.2": OTHER_DIGEST,
        f"{SHARED_IMAGE}:2.0": CANDIDATE_DIGEST,
    }
    assert _docker_creates(tmp_path) == [
        [
            "buildx",
            "imagetools",
            "create",
            "--prefer-index=false",
            "--tag",
            f"{SHARED_IMAGE}:latest",
            f"{SHARED_IMAGE}@{CANDIDATE_DIGEST}",
        ],
        [
            "buildx",
            "imagetools",
            "create",
            "--prefer-index=false",
            "--tag",
            f"{SHARED_IMAGE}:1.2",
            f"{SHARED_IMAGE}@{OTHER_DIGEST}",
        ],
        [
            "buildx",
            "imagetools",
            "create",
            "--prefer-index=false",
            "--tag",
            f"{SHARED_IMAGE}:2.0",
            f"{SHARED_IMAGE}@{CANDIDATE_DIGEST}",
        ],
    ]
    gh_log = (tmp_path / "gh-log").read_text(encoding="utf-8")
    assert (
        "api --paginate orgs/Owner/packages/container/repo/versions?per_page=100&state=active"
        in gh_log
    )
    assert "release edit v2.0.0 --latest=true" in gh_log
    assert "release edit v1.2.3" not in gh_log


def test_shared_tags_skips_moves_when_the_shared_tags_already_match(tmp_path: Path) -> None:
    tags = {
        f"{SHARED_IMAGE}:1.3.0": CANDIDATE_DIGEST,
        f"{SHARED_IMAGE}:1.2.0": OTHER_DIGEST,
        f"{SHARED_IMAGE}:latest": CANDIDATE_DIGEST,
        f"{SHARED_IMAGE}:1.3": CANDIDATE_DIGEST,
        f"{SHARED_IMAGE}:1.2": OTHER_DIGEST,
    }

    decision, move, outputs = _run_shared_tags(
        tmp_path,
        tag="v1.3.0",
        tags=tags,
        active_tags=["1.3.0", "1.2.0"],
    )

    assert decision.returncode == 0, decision.stdout + decision.stderr
    assert move is not None, decision.stdout + decision.stderr
    assert move.returncode == 0, move.stdout + move.stderr
    assert outputs["latest_version"] == "1.3.0"
    assert outputs["line_tags"] == "1.2=1.2.0 1.3=1.3.0"
    assert _docker_creates(tmp_path) == [], "a matching shared tag must not be re-created"
    assert _registry_tags(tmp_path) == tags
    gh_log = (tmp_path / "gh-log").read_text(encoding="utf-8")
    assert "release edit v1.3.0 --latest=true" in gh_log


def test_an_older_run_never_downgrades_latest(tmp_path: Path) -> None:
    tags = {
        f"{SHARED_IMAGE}:1.3.0": CANDIDATE_DIGEST,
        f"{SHARED_IMAGE}:1.2.3": OTHER_DIGEST,
        f"{SHARED_IMAGE}:latest": CANDIDATE_DIGEST,
    }

    decision, move, outputs = _run_shared_tags(
        tmp_path,
        tag="v1.2.3",
        tags=tags,
        active_tags=["1.3.0", "1.2.3"],
    )

    assert decision.returncode == 0, decision.stdout + decision.stderr
    assert move is not None, decision.stdout + decision.stderr
    assert move.returncode == 0, move.stdout + move.stderr
    assert outputs["latest_version"] == "1.3.0"
    assert outputs["line_tags"] == "1.2=1.2.3 1.3=1.3.0"
    assert _registry_tags(tmp_path)[f"{SHARED_IMAGE}:latest"] == CANDIDATE_DIGEST
    assert _registry_tags(tmp_path)[f"{SHARED_IMAGE}:1.2"] == OTHER_DIGEST
    assert _registry_tags(tmp_path)[f"{SHARED_IMAGE}:1.3"] == CANDIDATE_DIGEST
    assert _docker_creates(tmp_path) == [
        [
            "buildx",
            "imagetools",
            "create",
            "--prefer-index=false",
            "--tag",
            f"{SHARED_IMAGE}:1.2",
            f"{SHARED_IMAGE}@{OTHER_DIGEST}",
        ],
        [
            "buildx",
            "imagetools",
            "create",
            "--prefer-index=false",
            "--tag",
            f"{SHARED_IMAGE}:1.3",
            f"{SHARED_IMAGE}@{CANDIDATE_DIGEST}",
        ],
    ]
    gh_log = (tmp_path / "gh-log").read_text(encoding="utf-8")
    assert "release edit v1.3.0 --latest=true" in gh_log
    assert "release edit v1.2.3" not in gh_log


def test_github_latest_ignores_a_newer_draft_release(tmp_path: Path) -> None:
    # v1.3.0 moved its version tag before recording draft notes failed, so the
    # package has 1.3.0 active while its Release is still a draft. An older job
    # still moves the registry aliases to 1.3.0 (anti-downgrade) but must not
    # request GitHub Latest on the draft: Latest goes to the newest PUBLISHED
    # release instead.
    tags = {
        f"{SHARED_IMAGE}:1.3.0": CANDIDATE_DIGEST,
        f"{SHARED_IMAGE}:1.2.3": OTHER_DIGEST,
    }

    decision, move, outputs = _run_shared_tags(
        tmp_path,
        tag="v1.2.3",
        tags=tags,
        active_tags=["1.3.0", "1.2.3"],
        published_releases=["v1.2.3"],
    )

    assert decision.returncode == 0, decision.stdout + decision.stderr
    assert move is not None, decision.stdout + decision.stderr
    assert move.returncode == 0, move.stdout + move.stderr
    assert outputs["latest_version"] == "1.3.0"
    assert outputs["latest_release_version"] == "1.2.3"
    assert outputs["line_tags"] == "1.2=1.2.3 1.3=1.3.0"
    assert _registry_tags(tmp_path)[f"{SHARED_IMAGE}:latest"] == CANDIDATE_DIGEST
    assert _registry_tags(tmp_path)[f"{SHARED_IMAGE}:1.2"] == OTHER_DIGEST
    assert _registry_tags(tmp_path)[f"{SHARED_IMAGE}:1.3"] == CANDIDATE_DIGEST
    gh_log = (tmp_path / "gh-log").read_text(encoding="utf-8")
    assert "release list --exclude-drafts --limit 100 --json tagName" in gh_log
    assert "release edit v1.2.3 --latest=true" in gh_log
    assert "release edit v1.3.0" not in gh_log


def test_a_shared_tag_read_back_mismatch_fails_the_job(tmp_path: Path) -> None:
    tags = {f"{SHARED_IMAGE}:1.3.0": CANDIDATE_DIGEST}

    decision, move, _outputs = _run_shared_tags(
        tmp_path,
        tag="v1.3.0",
        tags=tags,
        active_tags=["1.3.0"],
        extra={"FAKE_CREATE_STORE_DIGEST": OTHER_DIGEST},
    )

    assert decision.returncode == 0, decision.stdout + decision.stderr
    assert move is not None, decision.stdout + decision.stderr
    assert move.returncode != 0
    combined = move.stdout + move.stderr
    assert "after the move" in combined
    assert CANDIDATE_DIGEST in combined
    assert OTHER_DIGEST in combined
    assert _registry_tags(tmp_path)[f"{SHARED_IMAGE}:latest"] == OTHER_DIGEST
    gh_log = (tmp_path / "gh-log").read_text(encoding="utf-8")
    assert "release edit" not in gh_log


@pytest.mark.parametrize("tag", ["v1.2", "v1.2.3-rc.1", "v01.2.3", "v1.2.3.4"])
def test_a_malformed_candidate_version_fails_closed(tmp_path: Path, tag: str) -> None:
    decision, move, outputs = _run_shared_tags(tmp_path, tag=tag, tags={}, active_tags=["1.2.3"])

    assert decision.returncode != 0
    assert move is None
    assert outputs == {}
    combined = decision.stdout + decision.stderr
    assert "not strict MAJOR.MINOR.PATCH" in combined
    assert (tmp_path / "docker-log").read_text(encoding="utf-8") == ""


def test_shared_tags_fails_closed_when_the_package_api_fails(tmp_path: Path) -> None:
    decision, move, outputs = _run_shared_tags(
        tmp_path,
        tag="v1.3.0",
        tags={f"{SHARED_IMAGE}:1.3.0": CANDIDATE_DIGEST},
        active_tags=["1.3.0"],
        extra={"FAKE_TAGS_STATUS": "1"},
    )

    assert decision.returncode != 0
    assert move is None
    assert outputs == {}
    assert "release edit" not in (tmp_path / "gh-log").read_text(encoding="utf-8")


def test_shared_tags_fails_closed_on_an_unknown_owner_type(tmp_path: Path) -> None:
    decision, move, outputs = _run_shared_tags(
        tmp_path,
        tag="v1.3.0",
        tags={f"{SHARED_IMAGE}:1.3.0": CANDIDATE_DIGEST},
        active_tags=["1.3.0"],
        owner_type="Enterprise",
    )

    assert decision.returncode != 0
    assert move is None
    assert outputs == {}
    assert "neither User nor Organization" in decision.stdout + decision.stderr


def test_shared_tags_uses_the_user_package_endpoint_for_a_user_owner(tmp_path: Path) -> None:
    decision, move, outputs = _run_shared_tags(
        tmp_path,
        tag="v1.3.0",
        tags={f"{SHARED_IMAGE}:1.3.0": CANDIDATE_DIGEST},
        active_tags=["1.3.0"],
        owner_type="User",
    )

    assert decision.returncode == 0, decision.stdout + decision.stderr
    assert move is not None, decision.stdout + decision.stderr
    assert move.returncode == 0, move.stdout + move.stderr
    assert outputs["latest_version"] == "1.3.0"
    assert outputs["line_tags"] == "1.3=1.3.0"
    gh_log = (tmp_path / "gh-log").read_text(encoding="utf-8")
    assert "api --paginate users/Owner/packages/container/repo/versions --jq" in gh_log
    assert "state=active" not in gh_log
    assert "release edit v1.3.0 --latest=true" in gh_log


def test_shared_tags_fails_closed_when_a_newest_digest_cannot_be_resolved(tmp_path: Path) -> None:
    decision, move, _outputs = _run_shared_tags(
        tmp_path,
        tag="v1.3.0",
        tags={},
        active_tags=["1.3.0"],
    )

    assert decision.returncode == 0, decision.stdout + decision.stderr
    assert move is not None, decision.stdout + decision.stderr
    assert move.returncode != 0
    assert "could not read version tag" in move.stdout + move.stderr
    assert _docker_creates(tmp_path) == []
    assert "release edit" not in (tmp_path / "gh-log").read_text(encoding="utf-8")


@pytest.mark.parametrize("digest", ["not-a-digest", "sha256:short"])
def test_shared_tags_fails_closed_on_an_invalid_version_digest(tmp_path: Path, digest: str) -> None:
    decision, move, _outputs = _run_shared_tags(
        tmp_path,
        tag="v1.3.0",
        tags={f"{SHARED_IMAGE}:1.3.0": digest},
        active_tags=["1.3.0"],
    )

    assert decision.returncode == 0, decision.stdout + decision.stderr
    assert move is not None, decision.stdout + decision.stderr
    assert move.returncode != 0
    assert "invalid digest" in move.stdout + move.stderr
    assert _docker_creates(tmp_path) == []
    assert "release edit" not in (tmp_path / "gh-log").read_text(encoding="utf-8")


def test_sign_step_signs_the_digest_without_resolving_a_tag(tmp_path: Path) -> None:
    completed, outputs = _run_publish_step(
        tmp_path,
        SIGN_STEP,
        extra={
            "IMAGE": "ghcr.io/owner/repo",
            "DIGEST": CANDIDATE_DIGEST,
            "VERSION": "1.2.3",
        },
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert outputs == {}, "signing must not re-export a resolved digest"
    assert _tool_lines(tmp_path / "cosign-log") == [
        ["sign", "--yes", f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}"]
    ]
    assert (tmp_path / "docker-log").read_text(encoding="utf-8") == ""


@pytest.mark.parametrize(
    ("step_name", "command", "predicate_type"),
    [
        (VERIFY_SIGNATURE_STEP, "verify", None),
        (VERIFY_SBOM_STEP, "verify-attestation", "https://spdx.dev/Document/v2.3"),
        (VERIFY_PROVENANCE_STEP, "verify-attestation", "https://slsa.dev/provenance/v1"),
    ],
    ids=["signature", "sbom", "provenance"],
)
@pytest.mark.parametrize(
    ("repository", "identity"),
    [
        ("Owner/Repo", r"^https://github\.com/Owner/Repo/\.github/workflows/publish\.yml@"),
        (
            "Owner/Repo.name",
            r"^https://github\.com/Owner/Repo\.name/\.github/workflows/publish\.yml@",
        ),
    ],
    ids=["plain", "dotted-repo"],
)
def test_cosign_verify_pins_the_workflow_identity_and_predicate_type(
    tmp_path: Path,
    step_name: str,
    command: str,
    predicate_type: str | None,
    repository: str,
    identity: str,
) -> None:
    completed, _outputs = _run_publish_step(
        tmp_path,
        step_name,
        extra={
            "IMAGE": "ghcr.io/owner/repo",
            "DIGEST": CANDIDATE_DIGEST,
            "GITHUB_REPOSITORY": repository,
        },
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    calls = _tool_lines(tmp_path / "cosign-log")
    assert len(calls) == 1, calls
    arguments = calls[0]
    assert arguments[0] == command
    if predicate_type is None:
        assert "--type" not in arguments
    else:
        assert arguments[arguments.index("--type") + 1] == predicate_type
    assert arguments[arguments.index("--certificate-identity-regexp") + 1] == identity
    assert (
        arguments[arguments.index("--certificate-oidc-issuer") + 1]
        == "https://token.actions.githubusercontent.com"
    )
    assert arguments[-1] == f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}"


@pytest.mark.parametrize(
    "failed_step",
    [
        SIGN_STEP,
        SBOM_STEP,
        SBOM_CHECK_STEP,
        SBOM_ATTEST_STEP,
        PROVENANCE_ATTEST_STEP,
        VERIFY_SIGNATURE_STEP,
        VERIFY_SBOM_STEP,
        VERIFY_PROVENANCE_STEP,
    ],
)
def test_a_failure_before_promotion_leaves_the_version_tag_untouched(failed_step: str) -> None:
    steps = _steps(_load_yaml(PUBLISH)["jobs"]["publish"])
    names = [str(step.get("name", "")) for step in steps]
    failure_index = names.index(failed_step)
    promote_index = names.index(PROMOTE_STEP)
    assert failure_index < promote_index

    promote = steps[promote_index]
    assert "if" not in promote, "promotion must keep the default success condition"
    assert "continue-on-error" not in promote
    for step in steps[failure_index:promote_index]:
        assert not step.get("if"), f"{step.get('name')} can run after {failed_step} failed"
        assert not step.get("continue-on-error"), f"{step.get('name')} ignores failure"


@pytest.mark.parametrize(
    ("step_name", "cosign_fail"),
    [
        (SIGN_STEP, "sign"),
        (VERIFY_SIGNATURE_STEP, "verify-signature"),
        (VERIFY_SBOM_STEP, "verify-sbom"),
        (VERIFY_PROVENANCE_STEP, "verify-provenance"),
    ],
    ids=["sign", "verify-signature", "verify-sbom", "verify-provenance"],
)
def test_a_failed_cosign_step_stops_before_any_promotion(
    tmp_path: Path, step_name: str, cosign_fail: str
) -> None:
    completed, _outputs = _run_publish_step(
        tmp_path,
        step_name,
        extra={
            "IMAGE": "ghcr.io/owner/repo",
            "DIGEST": CANDIDATE_DIGEST,
            "VERSION": "1.2.3",
            "FAKE_COSIGN_FAIL": cosign_fail,
        },
    )

    assert completed.returncode != 0
    assert (tmp_path / "docker-log").read_text(encoding="utf-8") == ""


def test_the_sbom_must_be_present_and_non_empty(tmp_path: Path) -> None:
    for name, content in (("missing", None), ("empty", "")):
        case = tmp_path / name
        case.mkdir()
        if content is not None:
            (case / "sbom.spdx.json").write_text(content, encoding="utf-8")
        completed, _outputs = _run_publish_step(case, SBOM_CHECK_STEP)
        assert completed.returncode != 0, name
        assert "sbom.spdx.json" in completed.stdout + completed.stderr
        assert (case / "docker-log").read_text(encoding="utf-8") == ""

    present = tmp_path / "present"
    present.mkdir()
    (present / "sbom.spdx.json").write_text('{"spdxVersion": "SPDX-2.3"}\n', encoding="utf-8")
    completed, _outputs = _run_publish_step(present, SBOM_CHECK_STEP)
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_promotion_creates_the_version_tag_from_the_digest_and_reads_it_back(
    tmp_path: Path,
) -> None:
    version_ref = "ghcr.io/owner/repo:1.2.3"
    digest_ref = f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}"

    completed, _outputs = _run_publish_step(
        tmp_path,
        PROMOTE_STEP,
        extra={
            "IMAGE": "ghcr.io/owner/repo",
            "DIGEST": CANDIDATE_DIGEST,
            "VERSION": "1.2.3",
        },
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    inspect = ["buildx", "imagetools", "inspect", version_ref, "--format", "{{.Manifest.Digest}}"]
    assert _tool_lines(tmp_path / "docker-log") == [
        inspect,
        [
            "buildx",
            "imagetools",
            "create",
            "--prefer-index=false",
            "--tag",
            version_ref,
            digest_ref,
        ],
        inspect,
    ]
    assert (tmp_path / "registry").read_text(encoding="utf-8") == (
        f"{version_ref} {CANDIDATE_DIGEST}\n"
    )


def test_an_existing_version_tag_with_the_same_digest_resumes_idempotently(
    tmp_path: Path,
) -> None:
    version_ref = "ghcr.io/owner/repo:1.2.3"

    completed, _outputs = _run_publish_step(
        tmp_path,
        PROMOTE_STEP,
        tags={version_ref: CANDIDATE_DIGEST},
        extra={
            "IMAGE": "ghcr.io/owner/repo",
            "DIGEST": CANDIDATE_DIGEST,
            "VERSION": "1.2.3",
        },
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "already names" in completed.stdout + completed.stderr
    calls = _tool_lines(tmp_path / "docker-log")
    assert not any("create" in call for call in calls), calls
    assert (tmp_path / "registry").read_text(encoding="utf-8") == (
        f"{version_ref} {CANDIDATE_DIGEST}\n"
    )


def test_an_existing_version_tag_with_another_digest_is_refused_not_overwritten(
    tmp_path: Path,
) -> None:
    version_ref = "ghcr.io/owner/repo:1.2.3"

    completed, _outputs = _run_publish_step(
        tmp_path,
        PROMOTE_STEP,
        tags={version_ref: OTHER_DIGEST},
        extra={
            "IMAGE": "ghcr.io/owner/repo",
            "DIGEST": CANDIDATE_DIGEST,
            "VERSION": "1.2.3",
        },
    )

    assert completed.returncode != 0
    output = completed.stdout + completed.stderr
    assert OTHER_DIGEST in output
    assert CANDIDATE_DIGEST in output
    calls = _tool_lines(tmp_path / "docker-log")
    assert calls == [
        ["buildx", "imagetools", "inspect", version_ref, "--format", "{{.Manifest.Digest}}"]
    ]
    assert (tmp_path / "registry").read_text(encoding="utf-8") == (
        f"{version_ref} {OTHER_DIGEST}\n"
    )


def test_a_version_tag_read_back_mismatch_fails_the_promotion(tmp_path: Path) -> None:
    version_ref = "ghcr.io/owner/repo:1.2.3"

    completed, _outputs = _run_publish_step(
        tmp_path,
        PROMOTE_STEP,
        extra={
            "IMAGE": "ghcr.io/owner/repo",
            "DIGEST": CANDIDATE_DIGEST,
            "VERSION": "1.2.3",
            "FAKE_CREATE_STORE_DIGEST": OTHER_DIGEST,
        },
    )

    assert completed.returncode != 0
    output = completed.stdout + completed.stderr
    assert OTHER_DIGEST in output
    assert CANDIDATE_DIGEST in output
    calls = _tool_lines(tmp_path / "docker-log")
    assert len(calls) == 3, calls
    assert calls[1] == [
        "buildx",
        "imagetools",
        "create",
        "--prefer-index=false",
        "--tag",
        version_ref,
        f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}",
    ]
    assert calls[2] == [
        "buildx",
        "imagetools",
        "inspect",
        version_ref,
        "--format",
        "{{.Manifest.Digest}}",
    ]


def test_a_version_tag_inspect_error_fails_closed_without_moving(tmp_path: Path) -> None:
    completed, _outputs = _run_publish_step(
        tmp_path,
        PROMOTE_STEP,
        extra={
            "IMAGE": "ghcr.io/owner/repo",
            "DIGEST": CANDIDATE_DIGEST,
            "VERSION": "1.2.3",
            "FAKE_INSPECT_ERROR": "unauthorized: authentication required",
        },
    )

    assert completed.returncode != 0
    assert "unauthorized" in completed.stdout + completed.stderr
    calls = _tool_lines(tmp_path / "docker-log")
    assert len(calls) == 1 and "create" not in calls[0], calls


def test_a_failed_version_tag_create_does_not_read_back(tmp_path: Path) -> None:
    completed, _outputs = _run_publish_step(
        tmp_path,
        PROMOTE_STEP,
        extra={
            "IMAGE": "ghcr.io/owner/repo",
            "DIGEST": CANDIDATE_DIGEST,
            "VERSION": "1.2.3",
            "FAKE_CREATE_FAIL": "1",
        },
    )

    assert completed.returncode != 0
    calls = _tool_lines(tmp_path / "docker-log")
    assert len(calls) == 2 and calls[1][2] == "create", calls


def test_the_digest_block_is_written_from_the_tested_digest(tmp_path: Path) -> None:
    completed, _outputs = _run_publish_step(
        tmp_path,
        "Record the digest and the size in the draft notes",
        extra={
            "TAG": "v1.2.3",
            "IMAGE": "ghcr.io/owner/repo",
            "VERSION": "1.2.3",
            "DIGEST": CANDIDATE_DIGEST,
            "SIZE": "300000000",
        },
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert (tmp_path / "docker-log").read_text(encoding="utf-8") == ""
    notes = (tmp_path / "edited-notes").read_text(encoding="utf-8")
    assert "**Image:** `ghcr.io/owner/repo:1.2.3`" in notes
    assert f"digest `{CANDIDATE_DIGEST}`" in notes
    assert "candidate size 300000000 bytes" in notes


def test_publish_publishes_the_draft_with_latest_false(tmp_path: Path) -> None:
    completed, _outputs = _run_publish_step(tmp_path, PUBLISH_STEP, extra={"TAG": "v1.2.3"})

    assert completed.returncode == 0, completed.stdout + completed.stderr
    gh_log = (tmp_path / "gh-log").read_text(encoding="utf-8")
    assert "release edit v1.2.3 --draft=false --latest=false" in gh_log
    assert "latest=true" not in gh_log


@pytest.mark.parametrize(
    ("outcome", "expected", "forbidden"),
    [
        ("skipped", "No image was published", "moved"),
        ("failure", "The image promotion did not complete", "No image was published"),
        ("success", "The version tag moved", "No image was published"),
    ],
    ids=["before-promotion", "during-promotion", "after-version-tag"],
)
def test_the_failure_warning_matches_the_promotion_outcome(
    tmp_path: Path, outcome: str, expected: str, forbidden: str
) -> None:
    completed, _outputs = _run_publish_step(
        tmp_path,
        "Say so when the promotion did not happen",
        extra={
            "TAG": "v1.2.3",
            "IMAGE": "ghcr.io/owner/repo",
            "PROMOTED": outcome,
        },
    )

    assert completed.returncode != 0
    notes = (tmp_path / "edited-notes").read_text(encoding="utf-8")
    assert expected in notes
    assert forbidden not in notes


def test_three_overlapping_releases_keep_every_version_and_never_downgrade_latest(
    tmp_path: Path,
) -> None:
    digests = {
        "1.2.0": "sha256:" + "1" * 64,
        "1.3.0": "sha256:" + "2" * 64,
        "1.2.1": "sha256:" + "3" * 64,
    }
    bin_dir = _install_publish_fakes(tmp_path, tags={}, active_tags=[])
    (tmp_path / "sbom.spdx.json").write_text('{"spdxVersion": "SPDX-2.3"}\n', encoding="utf-8")
    group = _ConcurrencyGroup()

    def publish_release(version: str) -> None:
        succeeded, results, _outcomes = _run_publish_job(
            tmp_path, bin_dir, needs=_publish_needs(version, digests[version])
        )
        assert succeeded, {
            name: result.stdout + result.stderr
            for name, result in results.items()
            if result.returncode != 0
        }
        assert results[PUBLISH_STEP].returncode == 0
        _sync_active_tags(tmp_path)
        with (tmp_path / "releases").open("a", encoding="utf-8") as handle:
            handle.write(f"v{version}\n")

    def run_shared(version: str) -> dict[str, str]:
        _sync_active_tags(tmp_path)
        decision, move, outputs = _run_shared_tags_in_place(tmp_path, bin_dir, tag=f"v{version}")
        assert decision.returncode == 0, decision.stdout + decision.stderr
        assert move is not None, decision.stdout + decision.stderr
        assert move.returncode == 0, move.stdout + move.stderr
        return outputs

    # Release 1.2.0 publishes and its shared-tags job takes the lane.
    publish_release("1.2.0")
    group.submit("1.2.0")
    assert run_shared("1.2.0") == {
        "image": SHARED_IMAGE,
        "latest_version": "1.2.0",
        "latest_release_version": "1.2.0",
        "line_tags": "1.2=1.2.0",
    }
    assert _registry_tags(tmp_path)[f"{SHARED_IMAGE}:latest"] == digests["1.2.0"]

    # While that job runs, 1.3.0 and 1.2.1 complete their immutable
    # publications independently and queue for the shared-tags lane. 1.3.0
    # becomes pending; 1.2.1 then cancels the pending 1.3.0 and takes its slot.
    publish_release("1.3.0")
    group.submit("1.3.0")
    publish_release("1.2.1")
    group.submit("1.2.1")
    assert group.running == "1.2.0"
    assert group.pending == "1.2.1"
    assert group.cancelled == ["1.3.0"]

    # The running job finishes; the cancelled pending run never executes.
    assert group.finish() == "1.2.0"
    assert group.running == "1.2.1"
    assert run_shared("1.2.1") == {
        "image": SHARED_IMAGE,
        "latest_version": "1.3.0",
        "latest_release_version": "1.3.0",
        "line_tags": "1.2=1.2.1 1.3=1.3.0",
    }
    assert group.finish() == "1.2.1"
    assert group.executed == ["1.2.0", "1.2.1"]
    assert "1.3.0" not in group.executed

    versions = {f"{SHARED_IMAGE}:{version}": digest for version, digest in digests.items()}
    expected_registry = {
        **versions,
        f"{SHARED_IMAGE}:latest": digests["1.3.0"],
        f"{SHARED_IMAGE}:1.2": digests["1.2.1"],
        f"{SHARED_IMAGE}:1.3": digests["1.3.0"],
    }
    assert _registry_tags(tmp_path)[f"{SHARED_IMAGE}:latest"] == digests["1.3.0"]
    assert _registry_tags(tmp_path)[f"{SHARED_IMAGE}:1.2"] == digests["1.2.1"]
    assert _registry_tags(tmp_path)[f"{SHARED_IMAGE}:1.3"] == digests["1.3.0"]
    assert _registry_tags(tmp_path) == expected_registry
    gh_log = (tmp_path / "gh-log").read_text(encoding="utf-8")
    assert "release edit v1.3.0 --latest=true" in gh_log
    for version in digests:
        assert f"release edit v{version} --draft=false --latest=false" in gh_log
    cosign_calls = _tool_lines(tmp_path / "cosign-log")
    assert len(cosign_calls) == 4 * len(digests)
    for digest in digests.values():
        assert sum(1 for call in cosign_calls if call[-1] == f"{SHARED_IMAGE}@{digest}") == 4
    assert not any(":sha-" in call for call in cosign_calls)

    # Late retry of the older release's shared-tags job recomputes from all
    # active version tags: :latest and every line tag stay on their winners.
    creates = _docker_creates(tmp_path)
    assert run_shared("1.2.0") == {
        "image": SHARED_IMAGE,
        "latest_version": "1.3.0",
        "latest_release_version": "1.3.0",
        "line_tags": "1.2=1.2.1 1.3=1.3.0",
    }
    assert _docker_creates(tmp_path) == creates, "the late run moved a shared tag"
    assert _registry_tags(tmp_path) == expected_registry


def test_an_interruption_between_version_tag_and_shared_tags_resumes_idempotently(
    tmp_path: Path,
) -> None:
    version = "1.2.0"
    version_ref = f"{SHARED_IMAGE}:{version}"
    bin_dir = _install_publish_fakes(tmp_path, tags={}, active_tags=[])
    (tmp_path / "sbom.spdx.json").write_text('{"spdxVersion": "SPDX-2.3"}\n', encoding="utf-8")
    needs = _publish_needs(version, CANDIDATE_DIGEST)

    # First attempt stops after the version tag moved: the draft is not
    # recorded/published and shared-tags never ran.
    promote_output = tmp_path / "github-output"
    promote_output.write_text("", encoding="utf-8")
    promote = _step(_load_yaml(PUBLISH)["jobs"]["publish"], PROMOTE_STEP)
    raw_env = cast("dict[str, Any]", promote.get("env") or {})
    env = {
        str(key): _expand_step_value(str(value), needs=needs, steps={}, outcomes={})
        for key, value in raw_env.items()
    }
    interrupted = _run_workflow_step(
        tmp_path, "publish", PROMOTE_STEP, bin_dir, promote_output, env
    )
    assert interrupted.returncode == 0, interrupted.stdout + interrupted.stderr
    assert _registry_tags(tmp_path) == {version_ref: CANDIDATE_DIGEST}
    assert f"{SHARED_IMAGE}:latest" not in _registry_tags(tmp_path)
    assert f"{SHARED_IMAGE}:1.2" not in _registry_tags(tmp_path)

    # Retry of the publish job with the same digest resumes idempotently: the
    # existing version tag names the tested digest, so it is not re-created.
    succeeded, results, _outcomes = _run_publish_job(tmp_path, bin_dir, needs=needs)
    assert succeeded, {
        name: result.stdout + result.stderr
        for name, result in results.items()
        if result.returncode != 0
    }
    assert PROMOTE_STEP in results
    assert "already names" in results[PROMOTE_STEP].stdout + results[PROMOTE_STEP].stderr
    created_targets = [line[5] for line in _docker_creates(tmp_path)]
    assert created_targets.count(version_ref) == 1, created_targets
    assert _registry_tags(tmp_path) == {version_ref: CANDIDATE_DIGEST}
    gh_log = (tmp_path / "gh-log").read_text(encoding="utf-8")
    assert f"release edit v{version} --draft=false --latest=false" in gh_log

    # shared-tags runs after the retry and lands the shared tags.
    _sync_active_tags(tmp_path)
    (tmp_path / "releases").write_text(f"v{version}\n", encoding="utf-8")
    decision, move, outputs = _run_shared_tags_in_place(tmp_path, bin_dir, tag=f"v{version}")
    assert decision.returncode == 0, decision.stdout + decision.stderr
    assert move is not None, decision.stdout + decision.stderr
    assert move.returncode == 0, move.stdout + move.stderr
    assert outputs == {
        "image": SHARED_IMAGE,
        "latest_version": "1.2.0",
        "latest_release_version": "1.2.0",
        "line_tags": "1.2=1.2.0",
    }
    shared_registry = {
        version_ref: CANDIDATE_DIGEST,
        f"{SHARED_IMAGE}:latest": CANDIDATE_DIGEST,
        f"{SHARED_IMAGE}:1.2": CANDIDATE_DIGEST,
    }
    assert _registry_tags(tmp_path) == shared_registry
    creates_after_first_shared = _docker_creates(tmp_path)

    # Re-running shared-tags recomputes the same decision and moves nothing.
    _sync_active_tags(tmp_path)
    decision, move, outputs = _run_shared_tags_in_place(tmp_path, bin_dir, tag=f"v{version}")
    assert decision.returncode == 0, decision.stdout + decision.stderr
    assert move is not None, decision.stdout + decision.stderr
    assert move.returncode == 0, move.stdout + move.stderr
    assert outputs == {
        "image": SHARED_IMAGE,
        "latest_version": "1.2.0",
        "latest_release_version": "1.2.0",
        "line_tags": "1.2=1.2.0",
    }
    assert _docker_creates(tmp_path) == creates_after_first_shared
    assert _registry_tags(tmp_path) == shared_registry


def test_a_tampered_candidate_tag_after_the_build_is_never_used(tmp_path: Path) -> None:
    publish = _load_yaml(PUBLISH)
    resolve_tmp = tmp_path / "resolve"
    resolve_tmp.mkdir()
    resolved, resolve_out, resolve_sha = _run_resolve(resolve_tmp)
    assert resolved.returncode == 0, resolved.stdout + resolved.stderr
    resolve_outputs = _outputs(resolve_out)
    candidate_source = resolve_outputs["source"]
    assert candidate_source == f"{SHARED_IMAGE}:sha-{resolve_sha}"

    container_tmp = tmp_path / "container"
    container_tmp.mkdir()
    container = publish["jobs"]["container"]
    push = _step(container, "Push the tested image under its commit")
    read = _step(container, "Read the pushed digest")
    bin_dir, log, digests = _digest_fakes(
        container_tmp, repo_digests=[f"ghcr.io/owner/repo@{CANDIDATE_DIGEST}"]
    )
    output = container_tmp / "github-output"
    output.write_text("", encoding="utf-8")
    env = _digest_env(
        bin_dir,
        log,
        digests,
        output,
        GITHUB_REPOSITORY="Owner/Repo",
        SHA=resolve_sha,
        FAKE_MANIFEST_DIGEST=CANDIDATE_DIGEST,
    )
    push_source = _expand_expression(str(push["env"]["SOURCE"]), needs={"resolve": resolve_outputs})
    pushed = _run_workflow_script(container_tmp, str(push["run"]), {**env, "SOURCE": push_source})
    assert pushed.returncode == 0, pushed.stdout + pushed.stderr
    output.write_text("", encoding="utf-8")
    read_source = _expand_expression(str(read["env"]["SOURCE"]), needs={"resolve": resolve_outputs})
    read_result = _run_workflow_script(
        container_tmp, str(read.get("run", "")), {**env, "SOURCE": read_source}
    )
    assert read_result.returncode == 0, read_result.stdout + read_result.stderr
    container_outputs = {
        "source": push_source,
        "size": "300000000",
        "digest": _outputs(output)["digest"],
    }
    assert container_outputs["digest"] == CANDIDATE_DIGEST

    # After the build, the mutable candidate tag is tampered to name other
    # bytes. The gate image composed from the job outputs names the digest.
    tampered_candidate = {candidate_source: OTHER_DIGEST}
    gate_image = _expand_expression(
        str(publish["jobs"]["container-gates"]["with"]["image"]),
        needs={"resolve": resolve_outputs, "container": container_outputs},
    )
    assert gate_image == f"{SHARED_IMAGE}@{CANDIDATE_DIGEST}"
    for job in INNER_GATE_JOBS:
        case_tmp = tmp_path / "gates" / job
        pull = _step(_load_yaml(CONTAINER_GATES)["jobs"][job], "Pull the image the smoke passed")
        gate_bin, gate_log, gate_digests = _digest_fakes(case_tmp, repo_digests=[gate_image])
        gate_output = case_tmp / "github-output"
        gate_output.write_text("", encoding="utf-8")
        completed = _run_workflow_script(
            case_tmp,
            str(pull.get("run", "")),
            _digest_env(gate_bin, gate_log, gate_digests, gate_output, SOURCE=gate_image),
        )
        assert completed.returncode == 0, (job, completed.stdout + completed.stderr)
        calls = gate_log.read_text(encoding="utf-8").splitlines()
        assert f"pull {gate_image}" in calls
        assert not any(candidate_source in call for call in calls), (job, calls)

    # The publish job receives the same digest output; its sign, attestation
    # and promotion references name the digest, never the moved sha tag.
    publish_tmp = tmp_path / "publish"
    publish_tmp.mkdir()
    publish_bin = _install_publish_fakes(publish_tmp, tags=tampered_candidate, active_tags=[])
    (publish_tmp / "sbom.spdx.json").write_text('{"spdxVersion": "SPDX-2.3"}\n', encoding="utf-8")
    publish_needs = {
        "resolve": {**resolve_outputs, "internal_commits": "", "previous_tag": ""},
        "container": container_outputs,
    }
    succeeded, results, _outcomes = _run_publish_job(publish_tmp, publish_bin, needs=publish_needs)
    assert succeeded, {
        name: result.stdout + result.stderr
        for name, result in results.items()
        if result.returncode != 0
    }
    assert _registry_tags(publish_tmp) == {
        candidate_source: OTHER_DIGEST,
        f"{SHARED_IMAGE}:1.2.3": CANDIDATE_DIGEST,
    }
    docker_log = (publish_tmp / "docker-log").read_text(encoding="utf-8")
    assert candidate_source not in docker_log
    cosign_calls = _tool_lines(publish_tmp / "cosign-log")
    assert len(cosign_calls) == 4
    for call in cosign_calls:
        assert call[-1] == f"{SHARED_IMAGE}@{CANDIDATE_DIGEST}"
    publish_job = publish["jobs"]["publish"]
    sbom_image = _step(publish_job, SBOM_STEP)["with"]["image"]
    assert _expand_expression(str(sbom_image), needs=publish_needs) == gate_image
    for step_name in (SBOM_ATTEST_STEP, PROVENANCE_ATTEST_STEP):
        subject = _step(publish_job, step_name)["with"]["subject-digest"]
        assert _expand_expression(str(subject), needs=publish_needs) == CANDIDATE_DIGEST


@pytest.mark.parametrize(
    ("case", "extra_env", "sbom"),
    [
        ("sign-error", {"FAKE_COSIGN_FAIL": "sign"}, "present"),
        ("signature", {"FAKE_COSIGN_FAIL": "verify-signature"}, "present"),
        ("sbom-verify", {"FAKE_COSIGN_FAIL": "verify-sbom"}, "present"),
        ("sbom-missing", {}, "missing"),
        ("provenance", {"FAKE_COSIGN_FAIL": "verify-provenance"}, "present"),
    ],
    ids=["sign-error", "signature", "sbom-verify", "sbom-missing", "provenance"],
)
def test_a_signature_sbom_or_provenance_failure_leaves_every_tag_and_the_draft_unchanged(
    tmp_path: Path, case: str, extra_env: dict[str, str], sbom: str
) -> None:
    pre_existing = {
        f"{SHARED_IMAGE}:1.2.0": OTHER_DIGEST,
        f"{SHARED_IMAGE}:latest": OTHER_DIGEST,
        f"{SHARED_IMAGE}:1.2": OTHER_DIGEST,
        f"{SHARED_IMAGE}:sha-{HEAD_SHA}": INDEX_WRAPPED_DIGEST,
    }
    bin_dir = _install_publish_fakes(
        tmp_path,
        tags=pre_existing,
        active_tags=["1.2.0", "latest", "1.2", f"sha-{HEAD_SHA}"],
    )
    if sbom == "present":
        (tmp_path / "sbom.spdx.json").write_text('{"spdxVersion": "SPDX-2.3"}\n', encoding="utf-8")
    before = _registry_tags(tmp_path)
    succeeded, results, _outcomes = _run_publish_job(
        tmp_path,
        bin_dir,
        needs=_publish_needs("1.2.3", CANDIDATE_DIGEST),
        extra_env=extra_env,
    )

    assert not succeeded, case
    assert PROMOTE_STEP not in results, case
    assert PUBLISH_STEP not in results, case
    assert "Say so when the promotion did not happen" in results, case
    assert any(result.returncode != 0 for result in results.values()), case
    assert _registry_tags(tmp_path) == before, case
    assert f"{SHARED_IMAGE}:1.2.3" not in _registry_tags(tmp_path), case
    docker_log = (tmp_path / "docker-log").read_text(encoding="utf-8")
    assert "imagetools" not in docker_log, (case, docker_log)
    gh_log = (tmp_path / "gh-log").read_text(encoding="utf-8")
    assert "--draft=false" not in gh_log, case
    assert "latest=true" not in gh_log, case
    notes = (tmp_path / "edited-notes").read_text(encoding="utf-8")
    assert "No image was published" in notes, (case, notes)


def test_the_compose_asset_is_rendered_from_the_build_digest_before_publication() -> None:
    jobs = _load_yaml(PUBLISH)["jobs"]
    publish = jobs["publish"]
    steps = _steps(publish)
    names = [str(step.get("name", "")) for step in steps]

    assert COMPOSE_ASSET_STEP in names
    asset_index = names.index(COMPOSE_ASSET_STEP)
    assert names.index(PROMOTE_STEP) < asset_index
    assert names.index(SIGN_STEP) < asset_index
    assert names.index("Record the internal-commit count in the draft notes") < asset_index
    assert asset_index < names.index("Say so when the promotion did not happen")
    assert asset_index < names.index(PUBLISH_STEP)

    step = _step(publish, COMPOSE_ASSET_STEP)
    env = step["env"]
    assert env["DIGEST"] == "${{ needs.container.outputs.digest }}"
    assert env["TAG"] == "${{ needs.resolve.outputs.tag }}"
    assert env["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    assert env["GH_REPO"] == "${{ github.repository }}"

    run = str(step["run"])
    assert "scripts/release_compose.py" in run
    assert "--template docker-compose.release.yml" in run
    assert '--digest "$DIGEST"' in run
    assert "docker-compose.release.yml" in run
    assert 'gh release upload "$TAG" "$asset" --clobber' in run
    assert "imagetools" not in run, "the compose asset must never be built from a tag lookup"

    # The renderer reads the template from the commit resolve bound, not a
    # mutable checkout and never a resolved version tag.
    checkout_index = next(
        index
        for index, candidate in enumerate(steps)
        if str(candidate.get("uses", "")).startswith("actions/checkout@")
    )
    assert checkout_index < asset_index
    checkout = steps[checkout_index]
    assert checkout["with"]["ref"] == "${{ needs.resolve.outputs.commit }}"
    assert checkout["with"]["persist-credentials"] == "false"
    assert re.fullmatch(r"[0-9a-f]{40}", str(checkout["uses"]).split("@", 1)[1])

    notes = _step(publish, "Record the digest and the size in the draft notes")
    assert "docker-compose.release.yml" in str(notes["run"]), (
        "the digest block in the draft notes must name the attached compose asset"
    )


def _run_compose_asset(
    tmp_path: Path,
    digest: str,
    *,
    upload_status: int = 0,
    upload_out: Path | None = None,
) -> tuple[subprocess.CompletedProcess[str], str, Path]:
    step = _step(_load_yaml(PUBLISH)["jobs"]["publish"], COMPOSE_ASSET_STEP)
    run = step.get("run")
    assert isinstance(run, str), "the compose asset step has no shell script"

    bin_dir, gh_log, _docker_log = _fake_tools(tmp_path, [], set())
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    uploaded = upload_out if upload_out is not None else tmp_path / "uploaded-asset"
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "TAG": "v1.2.3",
        "DIGEST": digest,
        "RUNNER_TEMP": str(tmp_path / "runner-temp"),
        "FAKE_UPLOAD_STATUS": str(upload_status),
        "FAKE_UPLOAD_OUT": str(uploaded),
    }
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", run],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return completed, gh_log.read_text(encoding="utf-8"), uploaded


def test_the_compose_asset_equals_the_renderer_output_for_the_digest(tmp_path: Path) -> None:
    completed, gh_log, uploaded = _run_compose_asset(tmp_path, COMPOSE_DIGEST)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert uploaded.exists(), "the rendered compose file was not uploaded"
    template = (ROOT / "docker-compose.release.yml").read_text(encoding="utf-8")
    expected = release_compose.render(template, COMPOSE_DIGEST)
    assert uploaded.read_bytes() == expected.encode("utf-8")
    rendered = uploaded.read_text(encoding="utf-8")
    assert f"${{NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare@{COMPOSE_DIGEST}}}" in rendered
    assert "ghcr.io/jmerifjkriwe/narrare:latest" not in rendered, (
        "the release asset must pin the digest, never the moving tag"
    )
    expected_path = tmp_path / "runner-temp" / "narrare-release" / "docker-compose.release.yml"
    assert gh_log.strip() == f"release upload v1.2.3 {expected_path} --clobber"


def test_a_retry_with_the_same_digest_uploads_identical_bytes_with_clobber(
    tmp_path: Path,
) -> None:
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    first, first_log, first_asset = _run_compose_asset(
        first_dir, COMPOSE_DIGEST, upload_out=first_dir / "asset"
    )
    second, second_log, second_asset = _run_compose_asset(
        second_dir, COMPOSE_DIGEST, upload_out=second_dir / "asset"
    )

    assert first.returncode == 0, first.stdout + first.stderr
    assert second.returncode == 0, second.stdout + second.stderr
    assert first_asset.read_bytes() == second_asset.read_bytes()
    assert "--clobber" in first_log
    assert "--clobber" in second_log


def test_a_failed_compose_upload_fails_before_the_draft_is_published(tmp_path: Path) -> None:
    completed, gh_log, uploaded = _run_compose_asset(tmp_path, COMPOSE_DIGEST, upload_status=1)

    assert completed.returncode != 0
    assert "release upload v1.2.3" in gh_log
    assert not uploaded.exists(), "a failed upload must not leave an uploaded asset"
    rendered = tmp_path / "runner-temp" / "narrare-release" / "docker-compose.release.yml"
    assert rendered.exists(), "the render succeeded before the upload failed"
    publish = _step(_load_yaml(PUBLISH)["jobs"]["publish"], PUBLISH_STEP)
    assert "if" not in publish, "a failed upload must skip the unconditional draft publication"


def test_a_refused_digest_fails_before_any_upload_or_publication(tmp_path: Path) -> None:
    completed, gh_log, uploaded = _run_compose_asset(tmp_path, "v1.2.3")

    assert completed.returncode != 0
    rendered = tmp_path / "runner-temp" / "narrare-release" / "docker-compose.release.yml"
    assert not rendered.exists(), "a refused digest must not write the rendered asset"
    assert not uploaded.exists(), "a refused digest must not upload an asset"
    assert "release upload" not in gh_log


def _run_failure_warning(
    tmp_path: Path,
    promoted: str,
) -> tuple[subprocess.CompletedProcess[str], Path, str]:
    step = _step(_load_yaml(PUBLISH)["jobs"]["publish"], "Say so when the promotion did not happen")
    run = step.get("run")
    assert isinstance(run, str), "the warning step has no shell script"

    bin_dir, gh_log, _docker_log = _fake_tools(tmp_path, [], set())
    body_path = tmp_path / "draft-body"
    body_path.write_text(
        "## What's Changed\n\n* a real change by @someone in #1\n", encoding="utf-8"
    )
    notes_out = tmp_path / "edited-notes"
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"

    env = {
        **_base_env(bin_dir, tmp_path, output),
        "TAG": "v1.2.3",
        "IMAGE": "ghcr.io/owner/repo",
        "PROMOTED": promoted,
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
    return completed, notes_out, gh_log.read_text(encoding="utf-8")


def test_a_post_promotion_failure_warns_truthfully_and_leaves_the_draft_unpublished(
    tmp_path: Path,
) -> None:
    completed, notes_out, gh_log = _run_failure_warning(tmp_path, "success")

    assert completed.returncode != 0, "the warning step must fail the run"
    notes = notes_out.read_text(encoding="utf-8")
    assert "The version tag moved" in notes
    assert "did not finish" in notes
    assert "Release stays a draft" in notes
    assert "could not record the digest" not in notes
    assert "release edit v1.2.3 --notes-file" in gh_log
    assert "--draft=false" not in gh_log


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
                if os.environ.get("FAKE_SNAPSHOT_FAIL") == "1":
                    sys.stderr.write(
                        "error: could not write snapshot snapshot.json: simulated failure\\n"
                    )
                    return 1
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
    snapshot_fail: bool = False,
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
        "FAKE_SNAPSHOT_FAIL": "1" if snapshot_fail else "0",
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
    snapshot_fail: bool = False,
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
        snapshot_fail=snapshot_fail,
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


def test_the_upgrade_keeps_the_snapshot_private_and_pipes_it_to_the_verifiers(
    tmp_path: Path,
) -> None:
    completed = _run_upgrade_seed(tmp_path, previous_api="new", run_id="private-snapshot")

    assert completed.returncode == 0, _upgrade_failure(completed)
    snapshot = next(tmp_path.glob("upgrade-*/snapshot.json"))
    assert (snapshot.parent / "snapshot.json.tmp").exists() is False
    assert (snapshot.stat().st_mode & 0o777) == 0o600
    assert json.loads(snapshot.read_text(encoding="utf-8"))["revision"] == "ff57b3d53f67"
    calls = [
        json.loads(line)
        for line in (tmp_path / "docker-calls").read_text(encoding="utf-8").splitlines()
    ]
    for name in ("verify-key", "verify-restore"):
        matching = [call for call in calls if name in call]
        assert matching, name
        for call in matching:
            assert "-i" in call, call
            snapshot_at = call.index("--snapshot")
            assert call[snapshot_at + 1] == "-", call
            assert not any("snapshot.json" in argument for argument in call), call
    script = _upgrade_step_script(UPGRADE_SEED_STEP)
    assert 'chmod 644 "$workdir/snapshot.json"' not in script
    assert 'snapshot_tmp="$workdir/snapshot.json.tmp"' in script
    assert 'rm -f "$snapshot_tmp"' in script
    assert 'echo "::error::could not snapshot the pre-upgrade database"' in script
    assert 'mv "$snapshot_tmp" "$workdir/snapshot.json"' in script
    assert script.count('--snapshot - < "$workdir/snapshot.json"') == 2


def test_the_upgrade_fails_without_a_snapshot_when_the_capture_fails(
    tmp_path: Path,
) -> None:
    completed = _run_upgrade_seed(
        tmp_path, previous_api="new", snapshot_fail=True, run_id="failed-snapshot"
    )

    assert completed.returncode != 0, _upgrade_failure(completed)
    output = completed.stdout + completed.stderr
    assert "could not snapshot the pre-upgrade database" in output
    assert "::error::could not snapshot" in output
    workdirs = list(tmp_path.glob("upgrade-*"))
    assert workdirs, _upgrade_failure(completed)
    for workdir in workdirs:
        assert list(workdir.rglob("snapshot.json")) == []
        assert list(workdir.rglob("snapshot.json.tmp")) == []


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
