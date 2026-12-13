"""A repeated screenshot run updates the update PR that is already open.

A pending screenshot PR may already carry an earlier run's result, so opening
a second PR adds review work. Discarding the newest captures would strand
frames the pending PR captured earlier only if a later subset run recaptures
them, so the workflow instead updates the pending PR's branch with the
newest captures, stacked as a normal commit on its fetched tip. The lookup asks GitHub for
open ``chore/screenshots-*`` PRs against ``main`` and returns the
oldest one with its branch name, and the workflow checks it after a real
staged diff exists but before it commits. The fake ``gh`` records its
latest arguments and token, so the final query/creation call is asserted.

The publish step is executed for real against a throwaway repository. The
``pending=none`` case pushes to a local bare remote, so the branch, commit,
push and PR creation path is proven without network access. Malformed lookup
output cases run the same step and prove it stops before any branch exists.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # nosec B404 - fixed argv invocations of git, bash and this module, no shell
from pathlib import Path
from typing import Any

import pytest
import yaml  # pyright: ignore[reportMissingTypeStubs]

from scripts.screenshot_manifest import SHOTS
from scripts.screenshots_decide import decide, pending_open_from_lookup
from scripts.screenshots_pr import main, pending_screenshot_pr, pending_screenshot_pr_detailed

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "screenshots.yml"
PUSH_URL = "https://github.com/acme/narrare.git"
BRANCH = "chore/screenshots-777"


@pytest.fixture(autouse=True)
def _no_ambient_git_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a leaked ``GIT_DIR`` from pointing fixture commits at another repo."""
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)


def _fake_gh(tmp_path: Path, payload: list[dict[str, Any]]) -> tuple[Path, Path, Path]:
    """A ``gh`` that answers every call and records the latest argv and token."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    args_file = tmp_path / "gh-args"
    token_file = tmp_path / "gh-token"
    script = bin_dir / "gh"
    script.write_text(
        "#!/bin/sh\n"
        'printf \'%s\\n\' "$@" > "$FAKE_GH_ARGS"\n'
        'printf \'%s\' "${GH_TOKEN-}" > "$FAKE_GH_TOKEN"\n'
        "cat <<'JSON'\n"
        f"{json.dumps(payload)}\n"
        "JSON\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return bin_dir, args_file, token_file


def _use_fake_gh(
    monkeypatch: pytest.MonkeyPatch,
    bin_dir: Path,
    args_file: Path,
    token_file: Path,
) -> None:
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_GH_ARGS", str(args_file))
    monkeypatch.setenv("FAKE_GH_TOKEN", str(token_file))


def _args(args_file: Path) -> list[str]:
    return args_file.read_text(encoding="utf-8").splitlines()


def test_no_open_screenshot_pr_returns_none(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir, args_file, token_file = _fake_gh(tmp_path, [])
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)

    assert pending_screenshot_pr("acme/narrare", "token-123") is None

    args = _args(args_file)
    assert args[:2] == ["pr", "list"]
    assert args[args.index("--repo") + 1] == "acme/narrare"
    assert args[args.index("--base") + 1] == "main"
    assert args[args.index("--state") + 1] == "open"
    assert "headRefName" in args[args.index("--json") + 1]
    assert token_file.read_text(encoding="utf-8") == "token-123"
    assert all("token-123" not in arg for arg in args), "the token must stay out of argv"


@pytest.mark.parametrize(
    "repository",
    ["acme/.github", "acme/_private", "a/b", "acme/narrare.py"],
    ids=["dot-name", "underscore-name", "single-chars", "dotted-name"],
)
def test_plain_owner_name_repositories_are_accepted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    repository: str,
) -> None:
    bin_dir, args_file, token_file = _fake_gh(tmp_path, [])
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)

    assert pending_screenshot_pr(repository, "token-123") is None
    args = _args(args_file)
    assert args[args.index("--repo") + 1] == repository


def test_one_open_screenshot_pr_returns_its_number(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = [{"number": 42, "headRefName": "chore/screenshots-1234", "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)

    assert pending_screenshot_pr("acme/narrare", "token-123") == 42


def test_multiple_open_screenshot_prs_return_the_oldest_number(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = [
        {"number": 57, "headRefName": "chore/screenshots-222", "isCrossRepository": False},
        {"number": 9, "headRefName": "feature/unrelated", "isCrossRepository": False},
        {"number": 42, "headRefName": "chore/screenshots-111", "isCrossRepository": False},
        {"number": 3, "headRefName": "chore/screenshots-fork", "isCrossRepository": True},
    ]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)

    assert pending_screenshot_pr("acme/narrare", "token-123") == 42


def test_a_human_screenshots_docs_branch_is_not_a_pending_screenshot_pr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    payload = [{"number": 5, "headRefName": "chore/screenshots-docs", "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    monkeypatch.setenv("GH_TOKEN", "token-123")

    assert pending_screenshot_pr("acme/narrare", "token-123") is None
    assert pending_screenshot_pr_detailed("acme/narrare", "token-123") is None
    assert main(["--repository", "acme/narrare"]) == 0
    assert capsys.readouterr().out.splitlines() == ["pending=none"]


def test_a_human_screenshots_docs_branch_does_not_shadow_a_real_pending_pr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = [
        {"number": 3, "headRefName": "chore/screenshots-docs", "isCrossRepository": False},
        {"number": 42, "headRefName": "chore/screenshots-111", "isCrossRepository": False},
    ]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)

    pending = pending_screenshot_pr_detailed("acme/narrare", "token-123")

    assert pending is not None
    assert pending.number == 42
    assert pending.head_ref_name == "chore/screenshots-111"


def test_a_docs_branch_pr_cannot_block_a_docs_only_skip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = [{"number": 5, "headRefName": "chore/screenshots-docs", "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)

    assert pending_screenshot_pr_detailed("acme/narrare", "token-123") is None
    lookup = "pending=none"
    assert pending_open_from_lookup(lookup) is False

    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    before = _commit_touch(repo, "README.md", "chore: base")
    after = _commit_touch(repo, "docs/guide.md", "docs: add a guide")

    assert decide("push", before, after, repo, pending_open=pending_open_from_lookup(lookup)) == (
        False,
        "no UI path changed and no regenerate override; skipping",
        (),
    )


def test_the_detailed_lookup_returns_the_oldest_pr_number_and_branch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = [
        {"number": 57, "headRefName": "chore/screenshots-222", "isCrossRepository": False},
        {"number": 42, "headRefName": "chore/screenshots-111", "isCrossRepository": False},
        {"number": 3, "headRefName": "chore/screenshots-fork", "isCrossRepository": True},
    ]
    bin_dir, _args_file, _token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, _args_file, _token_file)

    pending = pending_screenshot_pr_detailed("acme/narrare", "token-123")

    assert pending is not None
    assert pending.number == 42
    assert pending.head_ref_name == "chore/screenshots-111"


def test_the_cli_reports_the_pending_number_and_branch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    payload = [{"number": 42, "headRefName": "chore/screenshots-111", "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    monkeypatch.setenv("GH_TOKEN", "token-123")

    assert main(["--repository", "acme/narrare"]) == 0

    assert capsys.readouterr().out.splitlines() == ["pending=42 branch=chore/screenshots-111"]


@pytest.mark.parametrize(
    "repository",
    [
        "--hostname evil.example",
        "-x/acme",
        "acme/narrare --verbose",
        "acme",
        "acme/narrare/extra",
        "acme/narrare with space",
        "acme/-repo",
    ],
    ids=[
        "option",
        "leading-dash",
        "extra-arg",
        "no-slash",
        "extra-slash",
        "space",
        "repo-leading-dash",
    ],
)
def test_a_malformed_repository_is_refused_before_gh_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    repository: str,
) -> None:
    bin_dir, args_file, token_file = _fake_gh(tmp_path, [])
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)

    with pytest.raises(ValueError, match=r"--repository must be owner/name"):
        pending_screenshot_pr(repository, "token-123")
    assert not args_file.exists(), "gh must not run for a malformed repository"


def test_the_cli_reports_a_malformed_repository(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--repository", "acme/narrare extra", "--token", "token-123"])

    assert exit_info.value.code == 2
    assert "--repository must be owner/name" in capsys.readouterr().err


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


def _step_script(job: str, name: str) -> str:
    workflow: Any = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps: list[dict[str, Any]] = workflow["jobs"][job]["steps"]
    for step in steps:
        if step.get("name") == name:
            script = step.get("run")
            assert isinstance(script, str), f"step {name!r} has no shell script"
            return script
    raise AssertionError(f"no step {name!r} in job {job!r}")


def _publish_repo(tmp_path: Path, *, remote: Path | None = None) -> Path:
    """A repository with a staged screenshot diff, as the step receives it."""
    repo = tmp_path / "repo"
    (repo / "assets" / "screenshots").mkdir(parents=True)
    (repo / "docs" / "screenshots").mkdir(parents=True)
    (repo / "assets" / "screenshots" / "20-workspace.png").write_bytes(b"old")
    (repo / "docs" / "screenshots" / "README.md").write_text("old\n", encoding="utf-8")
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: base")
    (repo / "assets" / "screenshots" / "20-workspace.png").write_bytes(b"new")
    (repo / "docs" / "screenshots" / "README.md").write_text("new\n", encoding="utf-8")
    if remote is not None:
        remote.mkdir()
        _git(remote, "init", "--bare", "-b", "main")
        _git(repo, "config", "--add", f"url.file://{remote}.insteadOf", PUSH_URL)
        configured = _git(repo, "config", "--get", f"url.file://{remote}.insteadOf")
        assert configured.stdout.strip() == PUSH_URL
        _git(repo, "push", str(remote), "HEAD:refs/heads/main")
    return repo


def _publish_env(
    *,
    args_file: Path,
    token_file: Path,
    pythonpath: str = str(ROOT),
    event: str = "workflow_dispatch",
    shots: str | None = None,
) -> dict[str, str]:
    return {
        **os.environ,
        "GITHUB_TOKEN": "token-123",
        "GH_TOKEN": "token-123",
        "REPOSITORY": "acme/narrare",
        "RUN_ID": "777",
        "EVENT": event,
        "SHOTS": shots if shots is not None else ",".join(shot.name for shot in SHOTS),
        "PYTHONPATH": pythonpath,
        "FAKE_GH_ARGS": str(args_file),
        "FAKE_GH_TOKEN": str(token_file),
        "GIT_TERMINAL_PROMPT": "0",
    }


def _run_publish_step(
    repo: Path,
    env: dict[str, str],
    *,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    script = _step_script("screenshots", "Open pull request if images changed")
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the workflow step"
    return subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-c", script],
        cwd=repo,
        check=check,
        capture_output=True,
        text=True,
        env=env,
    )


def _assert_publish_script_order() -> None:
    script = _step_script("screenshots", "Open pull request if images changed")
    pending_at = script.index("python3 -m scripts.screenshots_pr")
    # Staging comes first, then the pending lookup, then any
    # no-changes exit: a capture matching main may still need to stack
    # a revert onto the pending branch.
    assert script.index("git add assets/screenshots") < pending_at
    assert pending_at < script.index("git diff --cached --quiet")
    assert pending_at < script.index("git checkout -b")
    assert pending_at < script.index("git push")
    # Updating the pending branch stacks a normal commit on its fetched
    # tip and pushes fast-forward; force pushes are forbidden here.
    assert "--force" not in script
    # The stale-run guard compares the capture checkout with the pending
    # tip's Captured-from trailer (merge-base fallback for pre-trailer
    # tips) before mirroring anything, and every bot commit is stamped
    # with the capture head. A subset capture that discovers the pending
    # PR at publish time must leave it untouched.
    assert "git merge-base" in script
    assert "--is-ancestor" in script
    assert "stale screenshot run" in script
    assert script.count("Captured-from: $capture_head") == 3
    assert "grep '^Captured-from: '" in script
    assert "selection_is_full" in script
    assert "subset screenshot capture" in script
    assert "no Captured-from trailer" in script
    assert script.index("subset screenshot capture") < script.index(
        'git checkout -b "$pending_branch"'
    )
    assert script.index("git merge-base") < script.index('git checkout -b "$pending_branch"')
    assert "${GITHUB_TOKEN}@" not in script, (
        "the push token must ride the credential helper, not the URL"
    )


def _assert_no_branch(repo: Path, remote: Path) -> None:
    assert _git(repo, "branch", "--show-current").stdout.strip() == "main"
    assert _git(repo, "rev-list", "--count", "HEAD").stdout.strip() == "1"
    assert _git(repo, "config", "user.name").stdout.strip() == "Test"
    assert BRANCH not in _git(repo, "branch", "--list").stdout
    assert BRANCH not in _git(repo, "--git-dir", str(remote), "branch", "--list").stdout


def _seed_pending_branch(
    repo: Path,
    remote: Path,
    branch: str,
    *,
    png: bytes = b"pending-old",
    index_text: str = "pending\n",
    message: str = "chore(screenshots): regenerate README images",
    extra_files: dict[str, bytes] | None = None,
) -> str:
    """Put an older capture commit on the pending PR's branch on the remote.

    The new captures stay uncommitted on main, exactly as the capture step
    leaves them; the local pending branch is deleted afterwards, as a
    fresh runner would not have it.
    """
    _git(repo, "stash", "push", "-m", "new captures")
    _git(repo, "checkout", "-b", branch)
    (repo / "assets" / "screenshots" / "20-workspace.png").write_bytes(png)
    for shot_name, content in (extra_files or {}).items():
        (repo / "assets" / "screenshots" / f"{shot_name}.png").write_bytes(content)
    (repo / "docs" / "screenshots" / "README.md").write_text(index_text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", message)
    _git(repo, "push", str(remote), f"HEAD:refs/heads/{branch}")
    previous = _git(
        repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{branch}"
    ).stdout.strip()
    _git(repo, "checkout", "main")
    _git(repo, "branch", "-D", branch)
    _git(repo, "stash", "pop")
    return previous


@pytest.mark.parametrize(
    "pr_number",
    [1, 42],
    ids=["single-digit-one", "multi-digit"],
)
def test_the_workflow_updates_the_open_pr_branch_with_the_newest_captures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pr_number: int,
) -> None:
    payload = [
        {"number": pr_number, "headRefName": "chore/screenshots-1234", "isCrossRepository": False}
    ]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _assert_publish_script_order()

    remote = tmp_path / "remote.git"
    repo = _publish_repo(tmp_path, remote=remote)
    previous = _seed_pending_branch(repo, remote, "chore/screenshots-1234")
    completed = _run_publish_step(
        repo,
        _publish_env(args_file=args_file, token_file=token_file),
    )

    assert "already open" in completed.stdout
    assert "stacking" in completed.stdout
    assert f"#{pr_number}" in completed.stdout
    # The pending branch moved to a new commit carrying the newest
    # captures, and no duplicate branch or PR was created.
    updated = _git(
        repo, "--git-dir", str(remote), "rev-parse", "refs/heads/chore/screenshots-1234"
    ).stdout.strip()
    assert updated != previous
    # The update stacks one normal commit on the seeded tip (fast-forward),
    # it does not rewrite the branch.
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", "refs/heads/chore/screenshots-1234^"
    ).stdout.strip()
    assert parent == previous
    shown = _git(
        repo,
        "--git-dir",
        str(remote),
        "show",
        "refs/heads/chore/screenshots-1234:assets/screenshots/20-workspace.png",
    ).stdout
    assert shown == "new"
    subject = _git(
        repo,
        "--git-dir",
        str(remote),
        "log",
        "-1",
        "--format=%s",
        "refs/heads/chore/screenshots-1234",
    ).stdout.strip()
    assert subject == "chore(screenshots): regenerate README images"
    remote_branches = _git(repo, "--git-dir", str(remote), "branch", "--list").stdout
    assert "chore/screenshots-777" not in remote_branches
    args = _args(args_file)
    assert args[:2] == ["pr", "list"], "no PR creation call may follow the lookup"
    assert args[args.index("--base") + 1] == "main"
    assert token_file.read_text(encoding="utf-8") == "token-123"


CAUSALITY_PAGE = "app/capabilities/planning/web/CausalityPage.tsx"
TIMELINE_PAGE = "app/capabilities/planning/web/TimelinePage.tsx"
PENDING_BRANCH = "chore/screenshots-777"


def _commit_touch(repo: Path, relpath: str, message: str) -> str:
    path = repo / relpath
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("changed\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _scenario_repo(tmp_path: Path, remote: Path) -> tuple[Path, str, str]:
    """Main history base -> M1 (causality), stale masters, bare remote wired."""
    repo = tmp_path / "repo"
    (repo / "assets" / "screenshots").mkdir(parents=True)
    (repo / "docs" / "screenshots").mkdir(parents=True)
    for shot in SHOTS:
        (repo / "assets" / "screenshots" / shot.filename).write_bytes(
            b"stale-" + shot.name.encode()
        )
    (repo / "docs" / "screenshots" / "README.md").write_text("old index\n", encoding="utf-8")
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: base")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    m1 = _commit_touch(repo, CAUSALITY_PAGE, "chore: touch causality")
    remote.mkdir()
    _git(remote, "init", "--bare", "-b", "main")
    _git(repo, "config", "--add", f"url.file://{remote}.insteadOf", PUSH_URL)
    _git(repo, "push", str(remote), "HEAD:refs/heads/main")
    return repo, base, m1


def _remote_file(repo: Path, remote: Path, branch: str, relpath: str) -> str:
    return _git(repo, "--git-dir", str(remote), "show", f"refs/heads/{branch}:{relpath}").stdout


def test_two_runs_with_a_pending_pr_never_revert_each_others_frames(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Run 1 (push M1, subset A) opens the pending PR. Run 2 (push M2,
    # subset B, PR still open) must not push a B-only tree based on M2
    # over the pending branch: main's A frames there are stale, so A
    # would silently revert and resolve_before would strand it. The
    # decider therefore forces ALL shots while a PR is pending, and the
    # full recapture supersedes run 1's frames instead of reverting them.
    _assert_publish_script_order()
    remote = tmp_path / "remote.git"
    repo, base, m1 = _scenario_repo(tmp_path, remote)
    assets = repo / "assets" / "screenshots"
    index_file = repo / "docs" / "screenshots" / "README.md"

    run, _reason, shots_a = decide("push", base, m1, repo)
    assert run is True
    assert shots_a == ("27-causality", "47-causality-dark")
    for name in shots_a:
        (assets / f"{name}.png").write_bytes(b"new1-" + name.encode())
    index_file.write_text("new1 index\n", encoding="utf-8")

    bin_dir, args_file, token_file = _fake_gh(tmp_path, [])
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))
    assert _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/27-causality.png") == (
        "new1-27-causality"
    )
    run1_tip = _git(
        repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{PENDING_BRANCH}"
    ).stdout.strip()

    _git(repo, "checkout", "main")
    _git(repo, "branch", "-D", PENDING_BRANCH)
    m2 = _commit_touch(repo, TIMELINE_PAGE, "chore: touch timeline")

    _run2, _reason2, shots_b = decide("push", m1, m2, repo)
    assert shots_b == ("41-timeline", "42-timeline-dark")
    run_open, reason_open, shots_all = decide("push", m1, m2, repo, pending_open=True)
    assert run_open is True
    assert "update PR open" in reason_open
    assert shots_all == tuple(shot.name for shot in SHOTS)

    for name in shots_all:
        (assets / f"{name}.png").write_bytes(b"new2-" + name.encode())
    index_file.write_text("new2 index\n", encoding="utf-8")

    payload = [{"number": 42, "headRefName": PENDING_BRANCH, "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    completed = _run_publish_step(
        repo,
        _publish_env(args_file=args_file, token_file=token_file),
    )

    assert "stacking" in completed.stdout
    # Both frames carry run 2's full recapture: A is superseded, not
    # reverted to the stale main bytes run 1 had replaced.
    assert _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/27-causality.png") == (
        "new2-27-causality"
    )
    assert _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/41-timeline.png") == (
        "new2-41-timeline"
    )
    # Run 2 stacked exactly one normal commit on run 1's tip: the branch
    # was never rewritten, only extended fast-forward.
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{PENDING_BRANCH}^"
    ).stdout.strip()
    assert parent == run1_tip
    added = _git(
        repo,
        "--git-dir",
        str(remote),
        "rev-list",
        "--count",
        f"{run1_tip}..refs/heads/{PENDING_BRANCH}",
    ).stdout.strip()
    assert added == "1"


def test_a_stacked_update_mirrors_reverts_and_removals_onto_the_pending_tip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Run 1 updates frame A (stale -> new1) and adds a pending-only extra
    # PNG. Run 2's full capture on M2 writes A back at its stale main
    # bytes (a UI revert: identical to M2, so A never enters a
    # changed-files list) and has no extra PNG. Restoring only changed
    # files onto the pending tip would leave A at stale new1 and orphan
    # the extra PNG; mirroring the whole captured output replaces both.
    _assert_publish_script_order()
    remote = tmp_path / "remote.git"
    repo, base, m1 = _scenario_repo(tmp_path, remote)
    assets = repo / "assets" / "screenshots"
    index_file = repo / "docs" / "screenshots" / "README.md"

    _run, _reason, shots_a = decide("push", base, m1, repo)
    for name in shots_a:
        (assets / f"{name}.png").write_bytes(b"new1-" + name.encode())
    (assets / "50-new.png").write_bytes(b"pending-only")
    index_file.write_text("new1 index\n", encoding="utf-8")

    bin_dir, args_file, token_file = _fake_gh(tmp_path, [])
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))
    assert _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/27-causality.png") == (
        "new1-27-causality"
    )
    assert _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/50-new.png") == (
        "pending-only"
    )

    _git(repo, "checkout", "main")
    _git(repo, "branch", "-D", PENDING_BRANCH)
    m2 = _commit_touch(repo, TIMELINE_PAGE, "chore: touch timeline")

    # Full recapture on M2: A reverts to the stale main bytes already in
    # the working tree, everything else is freshly captured.
    run_open, _reason_open, shots_all = decide("push", m1, m2, repo, pending_open=True)
    assert run_open is True
    for name in shots_all:
        if name not in shots_a:
            (assets / f"{name}.png").write_bytes(b"new2-" + name.encode())
    index_file.write_text("new2 index\n", encoding="utf-8")

    payload = [{"number": 42, "headRefName": PENDING_BRANCH, "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))

    # The revert landed (A is back at the stale main bytes, not new1),
    # the untouched frames carry run 2 captures, and the pending-only
    # extra PNG is gone from the branch tree.
    assert _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/27-causality.png") == (
        "stale-27-causality"
    )
    assert _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/41-timeline.png") == (
        "new2-41-timeline"
    )
    tree = _git(
        repo,
        "--git-dir",
        str(remote),
        "ls-tree",
        "--name-only",
        f"refs/heads/{PENDING_BRANCH}",
        "assets/screenshots/",
    ).stdout
    assert "assets/screenshots/50-new.png" not in tree.splitlines()
    assert "assets/screenshots/27-causality.png" in tree.splitlines()


def test_a_revert_to_main_bytes_still_stacks_onto_the_pending_branch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Run 1 opens the pending PR with frame A updated (stale -> new1).
    # Run 2 reverts that UI change: the full capture byte-matches main,
    # so the staged diff against main is empty. The publish step must
    # still stack a commit restoring main bytes onto the pending
    # branch instead of exiting early and leaving v1 ready to merge.
    _assert_publish_script_order()
    remote = tmp_path / "remote.git"
    repo, base, m1 = _scenario_repo(tmp_path, remote)
    assets = repo / "assets" / "screenshots"
    index_file = repo / "docs" / "screenshots" / "README.md"

    _run, _reason, shots_a = decide("push", base, m1, repo)
    for name in shots_a:
        (assets / f"{name}.png").write_bytes(b"new1-" + name.encode())
    index_file.write_text("new1 index\n", encoding="utf-8")

    bin_dir, args_file, token_file = _fake_gh(tmp_path, [])
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))
    run1_tip = _git(
        repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{PENDING_BRANCH}"
    ).stdout.strip()
    assert _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/27-causality.png") == (
        "new1-27-causality"
    )

    # Back on main the capture tree is exactly main's bytes again: the
    # staged diff against main is empty, yet the pending PR is stale.
    _git(repo, "checkout", "main")
    _git(repo, "branch", "-D", PENDING_BRANCH)

    payload = [{"number": 42, "headRefName": PENDING_BRANCH, "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    completed = _run_publish_step(
        repo,
        _publish_env(args_file=args_file, token_file=token_file),
    )

    assert "stacking" in completed.stdout
    assert _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/27-causality.png") == (
        "stale-27-causality"
    )
    assert _remote_file(repo, remote, PENDING_BRANCH, "docs/screenshots/README.md") == (
        "old index\n"
    )
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{PENDING_BRANCH}^"
    ).stdout.strip()
    assert parent == run1_tip


def test_the_workflow_exits_without_a_branch_when_captures_match_main_and_no_pr_is_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The no-pending quiet exit stays: captures byte-match main and no
    # update PR is open, so there is nothing to publish or stack.
    bin_dir, args_file, token_file = _fake_gh(tmp_path, [])
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _assert_publish_script_order()

    remote = tmp_path / "remote.git"
    repo = _publish_repo(tmp_path, remote=remote)
    (repo / "assets" / "screenshots" / "20-workspace.png").write_bytes(b"old")
    (repo / "docs" / "screenshots" / "README.md").write_text("old\n", encoding="utf-8")

    completed = _run_publish_step(
        repo,
        _publish_env(args_file=args_file, token_file=token_file),
    )

    assert "no screenshot changes" in completed.stdout
    _assert_no_branch(repo, remote)


def test_the_workflow_stacks_nothing_when_captures_match_the_pending_tip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The pending tip already carries exactly the captured files: the
    # stacked commit would be empty, so the step succeeds without
    # creating one and the branch stays where it was.
    payload = [{"number": 42, "headRefName": "chore/screenshots-1234", "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _assert_publish_script_order()

    remote = tmp_path / "remote.git"
    repo = _publish_repo(tmp_path, remote=remote)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    previous = _seed_pending_branch(
        repo,
        remote,
        "chore/screenshots-1234",
        png=b"new",
        index_text="new\n",
        message=(f"chore(screenshots): regenerate README images\n\nCaptured-from: {base}"),
    )
    completed = _run_publish_step(
        repo,
        _publish_env(args_file=args_file, token_file=token_file),
    )

    assert "already match" in completed.stdout
    current = _git(
        repo, "--git-dir", str(remote), "rev-parse", "refs/heads/chore/screenshots-1234"
    ).stdout.strip()
    assert current == previous


def test_the_workflow_publishes_when_no_screenshot_pr_is_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir, args_file, token_file = _fake_gh(tmp_path, [])
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _assert_publish_script_order()

    remote = tmp_path / "remote.git"
    repo = _publish_repo(tmp_path, remote=remote)
    _run_publish_step(
        repo,
        _publish_env(args_file=args_file, token_file=token_file),
    )

    assert _git(repo, "branch", "--show-current").stdout.strip() == BRANCH
    assert _git(repo, "rev-list", "--count", "HEAD").stdout.strip() == "2"
    pushed = _git(repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{BRANCH}")
    assert pushed.stdout.strip() == _git(repo, "rev-parse", "HEAD").stdout.strip()
    subject = _git(repo, "--git-dir", str(remote), "log", "-1", "--format=%s", BRANCH)
    assert subject.stdout.strip() == "chore(screenshots): regenerate README images"

    # The final call is PR creation: the step passed the lookup and published.
    args = _args(args_file)
    assert args[:2] == ["pr", "create"]
    assert args[args.index("--base") + 1] == "main"
    assert args[args.index("--head") + 1] == BRANCH
    assert token_file.read_text(encoding="utf-8") == "token-123"


@pytest.mark.parametrize(
    "lookup_output",
    [
        "",
        "warning: gh printed a warning on stdout\n",
        "pending=abc\n",
        "pending=\n",
        "pending=12abc\n",
        "pending=0\n",
    ],
    ids=[
        "empty-stdout",
        "warning-text",
        "non-numeric-value",
        "empty-value",
        "trailing-text",
        "zero-number",
    ],
)
def test_the_workflow_fails_before_branching_on_malformed_lookup_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lookup_output: str,
) -> None:
    bin_dir, args_file, token_file = _fake_gh(tmp_path, [])
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)

    # Shadow the real CLI with one that emits the malformed sentinel; the
    # workflow step itself is the real one from screenshots.yml.
    lookup = tmp_path / "lookup"
    (lookup / "scripts").mkdir(parents=True)
    (lookup / "scripts" / "__init__.py").write_text("", encoding="utf-8")
    (lookup / "scripts" / "screenshots_pr.py").write_text(
        f"import sys\nsys.stdout.write({lookup_output!r})\n",
        encoding="utf-8",
    )

    remote = tmp_path / "remote.git"
    repo = _publish_repo(tmp_path, remote=remote)
    completed = _run_publish_step(
        repo,
        _publish_env(
            args_file=args_file,
            token_file=token_file,
            pythonpath=f"{lookup}{os.pathsep}{ROOT}",
        ),
        check=False,
    )

    output = completed.stdout + completed.stderr
    assert completed.returncode != 0
    assert "::error::" in output
    assert "unexpected value" in output
    assert "pending=none" in output
    assert "pending=<positive number> branch=chore/screenshots-" in output
    if lookup_output:
        assert lookup_output.strip() in output
    _assert_no_branch(repo, remote)
    assert not args_file.exists(), "the workflow must fail before calling gh"


def _stub_lookup(tmp_path: Path, lookup_output: str) -> Path:
    lookup = tmp_path / "lookup"
    (lookup / "scripts").mkdir(parents=True)
    (lookup / "scripts" / "__init__.py").write_text("", encoding="utf-8")
    (lookup / "scripts" / "screenshots_pr.py").write_text(
        f"import sys\nsys.stdout.write({lookup_output!r})\n",
        encoding="utf-8",
    )
    return lookup


def _fake_gh_pr_view(tmp_path: Path, branch: str) -> tuple[Path, Path, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    args_file = tmp_path / "gh-args"
    token_file = tmp_path / "gh-token"
    script = bin_dir / "gh"
    script.write_text(
        "#!/bin/sh\n"
        'printf \'%s\\n\' "$@" > "$FAKE_GH_ARGS"\n'
        'printf \'%s\' "${GH_TOKEN-}" > "$FAKE_GH_TOKEN"\n'
        'if [ "$1" = "pr" ] && [ "$2" = "view" ]; then\n'
        f"  printf '%s\\n' '{branch}'\n"
        "  exit 0\n"
        "fi\n"
        "printf '[]\\n'\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return bin_dir, args_file, token_file


def test_the_workflow_resolves_a_branchless_pending_lookup_through_pr_view(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A feature-branch dispatch checks out main's older screenshots_pr CLI,
    # which prints only the number. The publish parser accepts that shape
    # and resolves the branch through gh pr view before validating it.
    _assert_publish_script_order()
    bin_dir, args_file, token_file = _fake_gh_pr_view(tmp_path, "chore/screenshots-1234")
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    lookup = _stub_lookup(tmp_path, "pending=42\n")

    remote = tmp_path / "remote.git"
    repo = _publish_repo(tmp_path, remote=remote)
    previous = _seed_pending_branch(repo, remote, "chore/screenshots-1234")
    completed = _run_publish_step(
        repo,
        _publish_env(
            args_file=args_file,
            token_file=token_file,
            pythonpath=f"{lookup}{os.pathsep}{ROOT}",
        ),
    )

    assert "already open" in completed.stdout
    assert "stacking" in completed.stdout
    assert "#42" in completed.stdout
    updated = _git(
        repo, "--git-dir", str(remote), "rev-parse", "refs/heads/chore/screenshots-1234"
    ).stdout.strip()
    assert updated != previous
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", "refs/heads/chore/screenshots-1234^"
    ).stdout.strip()
    assert parent == previous
    shown = _git(
        repo,
        "--git-dir",
        str(remote),
        "show",
        "refs/heads/chore/screenshots-1234:assets/screenshots/20-workspace.png",
    ).stdout
    assert shown == "new"
    args = _args(args_file)
    assert args[:2] == ["pr", "view"]
    assert "42" in args
    assert args[args.index("--json") + 1] == "headRefName"
    assert token_file.read_text(encoding="utf-8") == "token-123"
    assert all("token-123" not in arg for arg in args), "the token must stay out of argv"


def test_the_workflow_rejects_a_branchless_lookup_resolving_to_an_unrelated_branch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir, args_file, token_file = _fake_gh_pr_view(tmp_path, "chore/screenshots-docs")
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    lookup = _stub_lookup(tmp_path, "pending=42\n")

    remote = tmp_path / "remote.git"
    repo = _publish_repo(tmp_path, remote=remote)
    previous = _seed_pending_branch(repo, remote, "chore/screenshots-1234")
    completed = _run_publish_step(
        repo,
        _publish_env(
            args_file=args_file,
            token_file=token_file,
            pythonpath=f"{lookup}{os.pathsep}{ROOT}",
        ),
        check=False,
    )

    output = completed.stdout + completed.stderr
    assert completed.returncode != 0
    assert "::error::" in output
    assert "unexpected value" in output
    assert "pending_branch=chore/screenshots-docs" in output
    current = _git(
        repo, "--git-dir", str(remote), "rev-parse", "refs/heads/chore/screenshots-1234"
    ).stdout.strip()
    assert current == previous
    args = _args(args_file)
    assert args[:2] == ["pr", "view"]


def test_a_stale_retry_does_not_overwrite_newer_pending_captures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The pending branch was captured from M2 and already carries newer
    # frames. A retried run whose capture checkout is the older M1 must
    # not mirror its older frames over them.
    _assert_publish_script_order()
    remote = tmp_path / "remote.git"
    repo, _base, m1 = _scenario_repo(tmp_path, remote)
    assets = repo / "assets" / "screenshots"
    index_file = repo / "docs" / "screenshots" / "README.md"

    m2 = _commit_touch(repo, TIMELINE_PAGE, "chore: touch timeline")
    _git(repo, "push", str(remote), "HEAD:refs/heads/main")
    (assets / "20-workspace.png").write_bytes(b"stale-draft")
    index_file.write_text("stale draft\n", encoding="utf-8")
    previous = _seed_pending_branch(
        repo, remote, "chore/screenshots-1234", png=b"newer-frame", index_text="newer index\n"
    )

    _git(repo, "checkout", m1)
    (assets / "20-workspace.png").write_bytes(b"stale-retry-frame")
    index_file.write_text("stale retry index\n", encoding="utf-8")

    payload = [{"number": 42, "headRefName": "chore/screenshots-1234", "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    completed = _run_publish_step(
        repo,
        _publish_env(args_file=args_file, token_file=token_file),
    )

    assert completed.returncode == 0
    assert "stale" in completed.stdout.lower()
    current = _git(
        repo, "--git-dir", str(remote), "rev-parse", "refs/heads/chore/screenshots-1234"
    ).stdout.strip()
    assert current == previous
    shown = _git(
        repo,
        "--git-dir",
        str(remote),
        "show",
        "refs/heads/chore/screenshots-1234:assets/screenshots/20-workspace.png",
    ).stdout
    assert shown == "newer-frame"
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == m1
    assert m2 != m1


def _remote_tip(repo: Path, remote: Path, branch: str) -> str:
    return _git(repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{branch}").stdout.strip()


def _remote_body(repo: Path, remote: Path, ref: str) -> str:
    return _git(repo, "--git-dir", str(remote), "log", "-1", "--format=%B", ref).stdout


def _captured_from(body: str) -> str | None:
    for line in body.splitlines():
        if line.startswith("Captured-from: "):
            return line.removeprefix("Captured-from: ").strip()
    return None


def _stack_two_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, Path, str, str, str]:
    """Creation at M1 (C1) then stacking at M2 (C2) through the real publish step."""
    remote = tmp_path / "remote.git"
    repo, _base, m1 = _scenario_repo(tmp_path, remote)
    assets = repo / "assets" / "screenshots"
    index_file = repo / "docs" / "screenshots" / "README.md"
    frame = assets / "27-causality.png"

    frame.write_bytes(b"c1-frame")
    index_file.write_text("c1 index\n", encoding="utf-8")
    bin_dir, args_file, token_file = _fake_gh(tmp_path, [])
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))
    c1 = _remote_tip(repo, remote, PENDING_BRANCH)
    assert _captured_from(_remote_body(repo, remote, PENDING_BRANCH)) == m1
    _git(repo, "checkout", "main")
    _git(repo, "branch", "-D", PENDING_BRANCH)

    m2 = _commit_touch(repo, TIMELINE_PAGE, "chore: touch timeline")
    _git(repo, "push", str(remote), "HEAD:refs/heads/main")
    frame.write_bytes(b"c2-frame")
    index_file.write_text("c2 index\n", encoding="utf-8")
    payload = [{"number": 42, "headRefName": PENDING_BRANCH, "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))
    c2 = _remote_tip(repo, remote, PENDING_BRANCH)
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{PENDING_BRANCH}^"
    ).stdout.strip()
    assert parent == c1
    assert _captured_from(_remote_body(repo, remote, PENDING_BRANCH)) == m2
    _git(repo, "checkout", "main")
    _git(repo, "branch", "-D", PENDING_BRANCH)
    return repo, remote, m1, m2, c2


def test_stacked_retry_at_older_main_does_not_overwrite_newer_pending_frames(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # C1 was captured from M1 and C2 stacked from M2, so the pending tip
    # carries trailer M2 even though its branch was created at M1. A retry
    # captured at M1 is a strict ancestor of that trailer base and must
    # skip without touching the pending tip or its C2 frames.
    _assert_publish_script_order()
    repo, remote, m1, _m2, c2 = _stack_two_runs(tmp_path, monkeypatch)
    assets = repo / "assets" / "screenshots"
    index_file = repo / "docs" / "screenshots" / "README.md"

    _git(repo, "checkout", m1)
    (assets / "27-causality.png").write_bytes(b"retry-frame")
    index_file.write_text("retry index\n", encoding="utf-8")
    payload = [{"number": 42, "headRefName": PENDING_BRANCH, "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    completed = _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))

    assert completed.returncode == 0
    assert "stale" in completed.stdout.lower()
    assert _remote_tip(repo, remote, PENDING_BRANCH) == c2
    assert (
        _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/27-causality.png")
        == "c2-frame"
    )
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == m1


def test_newer_descendant_capture_still_stacks_on_a_stacked_pending_branch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_publish_script_order()
    repo, remote, _m1, _m2, c2 = _stack_two_runs(tmp_path, monkeypatch)
    assets = repo / "assets" / "screenshots"
    index_file = repo / "docs" / "screenshots" / "README.md"

    m3 = _commit_touch(repo, "docs/m3.md", "docs: m3")
    _git(repo, "push", str(remote), "HEAD:refs/heads/main")
    (assets / "27-causality.png").write_bytes(b"c3-frame")
    index_file.write_text("c3 index\n", encoding="utf-8")
    payload = [{"number": 42, "headRefName": PENDING_BRANCH, "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    completed = _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))

    assert "stacking" in completed.stdout
    c3 = _remote_tip(repo, remote, PENDING_BRANCH)
    assert c3 != c2
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{PENDING_BRANCH}^"
    ).stdout.strip()
    assert parent == c2
    assert (
        _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/27-causality.png")
        == "c3-frame"
    )
    assert _captured_from(_remote_body(repo, remote, PENDING_BRANCH)) == m3


def test_bot_commits_carry_captured_from_on_creation_and_stacking(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_publish_script_order()
    remote = tmp_path / "remote.git"
    repo = _publish_repo(tmp_path, remote=remote)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()

    bin_dir, args_file, token_file = _fake_gh(tmp_path, [])
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))
    created_body = _remote_body(repo, remote, BRANCH)
    assert created_body.splitlines()[0] == "chore(screenshots): regenerate README images"
    assert _captured_from(created_body) == base
    created = _remote_tip(repo, remote, BRANCH)

    _git(repo, "checkout", "main")
    _git(repo, "branch", "-D", BRANCH)
    (repo / "assets" / "screenshots" / "20-workspace.png").write_bytes(b"newer")
    (repo / "docs" / "screenshots" / "README.md").write_text("newer\n", encoding="utf-8")
    payload = [{"number": 42, "headRefName": BRANCH, "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))

    stacked_body = _remote_body(repo, remote, BRANCH)
    assert _captured_from(stacked_body) == base
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{BRANCH}^"
    ).stdout.strip()
    assert parent == created


def test_an_unmarked_pending_tip_stacks_from_the_main_tip_and_stamps_the_trailer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A pending tip seeded without a trailer has unknown provenance, so
    # it stacks only from the current main tip; here the capture
    # checkout is that tip (the fixture pushed it as main), so the run
    # stacks and stamps its own trailer.
    _assert_publish_script_order()
    remote = tmp_path / "remote.git"
    repo = _publish_repo(tmp_path, remote=remote)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    previous = _seed_pending_branch(repo, remote, "chore/screenshots-1234")
    assert _captured_from(_remote_body(repo, remote, "chore/screenshots-1234")) is None

    payload = [{"number": 42, "headRefName": "chore/screenshots-1234", "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    completed = _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))

    assert "stacking" in completed.stdout
    updated = _remote_tip(repo, remote, "chore/screenshots-1234")
    assert updated != previous
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", "refs/heads/chore/screenshots-1234^"
    ).stdout.strip()
    assert parent == previous
    assert _captured_from(_remote_body(repo, remote, "chore/screenshots-1234")) == base


def test_a_full_push_selection_stacks_on_pending_found_at_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_publish_script_order()
    remote = tmp_path / "remote.git"
    repo = _publish_repo(tmp_path, remote=remote)
    previous = _seed_pending_branch(repo, remote, "chore/screenshots-1234")

    payload = [{"number": 42, "headRefName": "chore/screenshots-1234", "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    completed = _run_publish_step(
        repo,
        _publish_env(args_file=args_file, token_file=token_file, event="push"),
    )

    assert "stacking" in completed.stdout
    updated = _remote_tip(repo, remote, "chore/screenshots-1234")
    assert updated != previous
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", "refs/heads/chore/screenshots-1234^"
    ).stdout.strip()
    assert parent == previous


def test_selection_is_full_compares_against_the_manifest_set() -> None:
    from scripts.screenshot_manifest import selection_is_full

    all_names = ",".join(shot.name for shot in SHOTS)
    reversed_names = ",".join(shot.name for shot in reversed(SHOTS))

    assert selection_is_full(all_names) is True
    assert selection_is_full(reversed_names) is True
    assert selection_is_full("27-causality,47-causality-dark") is False
    assert selection_is_full("") is False
    assert selection_is_full(all_names + ",99-unknown") is False


def test_captured_from_trailer_is_not_a_screenshots_footer() -> None:
    from scripts.regeneration_decide import footer_action

    bot_message = f"chore(screenshots): regenerate README images\n\nCaptured-from: {'a' * 40}\n"

    assert footer_action(bot_message, "Screenshots") is None


def test_a_malformed_captured_from_trailer_fails_loud_without_touching_pending(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_publish_script_order()
    remote = tmp_path / "remote.git"
    repo = _publish_repo(tmp_path, remote=remote)
    previous = _seed_pending_branch(
        repo,
        remote,
        "chore/screenshots-1234",
        message="chore(screenshots): regenerate README images\n\nCaptured-from: not-a-sha",
    )

    payload = [{"number": 42, "headRefName": "chore/screenshots-1234", "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    completed = _run_publish_step(
        repo, _publish_env(args_file=args_file, token_file=token_file), check=False
    )

    output = completed.stdout + completed.stderr
    assert completed.returncode != 0
    assert "Malformed Captured-from trailer" in output
    assert _remote_tip(repo, remote, "chore/screenshots-1234") == previous


def test_unchanged_newer_capture_advances_captured_from_and_stale_retry_skips(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # C1 captured from M1 carries tree T. An identical capture at M1
    # stacks nothing (equal base). An identical capture at descendant M3
    # must still advance the recorded source with an empty commit
    # (trailer M3, tree unchanged), or a later retry at M2 -- descendant
    # of M1 but ancestor of M3 -- would pass the stale guard and
    # overwrite the pending frames.
    _assert_publish_script_order()
    remote = tmp_path / "remote.git"
    repo, _base, m1 = _scenario_repo(tmp_path, remote)
    assets = repo / "assets" / "screenshots"
    index_file = repo / "docs" / "screenshots" / "README.md"
    frame = assets / "27-causality.png"

    def write_tree(frame_bytes: bytes, index_text: str) -> None:
        frame.write_bytes(frame_bytes)
        index_file.write_text(index_text, encoding="utf-8")

    def run_publish(payload: list[dict[str, object]]) -> subprocess.CompletedProcess[str]:
        bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)  # type: ignore[arg-type]
        _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
        return _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))

    pending_payload = [{"number": 42, "headRefName": PENDING_BRANCH, "isCrossRepository": False}]
    write_tree(b"same-frame", "same index\n")
    run_publish([])
    c1 = _remote_tip(repo, remote, PENDING_BRANCH)
    assert _captured_from(_remote_body(repo, remote, PENDING_BRANCH)) == m1
    _git(repo, "checkout", "main")
    _git(repo, "branch", "-D", PENDING_BRANCH)

    # Identical capture at the recorded base: no commit at all.
    write_tree(b"same-frame", "same index\n")
    completed = run_publish(pending_payload)  # type: ignore[arg-type]
    assert "already match" in completed.stdout
    assert _remote_tip(repo, remote, PENDING_BRANCH) == c1
    _git(repo, "checkout", "main")
    _git(repo, "branch", "-D", PENDING_BRANCH)

    # Identical capture at a descendant: empty commit advancing the trailer.
    _commit_touch(repo, TIMELINE_PAGE, "chore: touch timeline")
    m3 = _commit_touch(repo, "docs/m3.md", "docs: m3")
    _git(repo, "push", str(remote), "HEAD:refs/heads/main")
    write_tree(b"same-frame", "same index\n")
    completed = run_publish(pending_payload)  # type: ignore[arg-type]
    advanced = _remote_tip(repo, remote, PENDING_BRANCH)
    assert advanced != c1
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{PENDING_BRANCH}^"
    ).stdout.strip()
    assert parent == c1
    assert _captured_from(_remote_body(repo, remote, PENDING_BRANCH)) == m3
    assert (
        _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/27-causality.png")
        == "same-frame"
    )
    changed = _git(
        repo, "--git-dir", str(remote), "diff", "--name-only", c1, advanced
    ).stdout.strip()
    assert changed == ""
    _git(repo, "checkout", "main")
    _git(repo, "branch", "-D", PENDING_BRANCH)

    # Retry at M2 (between M1 and M3): strict ancestor of the recorded
    # base M3, so the stale guard skips and the tip/tree stay untouched.
    m2 = _git(repo, "rev-parse", "HEAD^").stdout.strip()
    _git(repo, "checkout", m2)
    write_tree(b"retry-frame", "retry index\n")
    completed = run_publish(pending_payload)  # type: ignore[arg-type]
    assert completed.returncode == 0
    assert "stale" in completed.stdout.lower()
    assert _remote_tip(repo, remote, PENDING_BRANCH) == advanced
    assert (
        _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/27-causality.png")
        == "same-frame"
    )


def test_a_subset_capture_discovered_at_publish_stacks_selected_frames_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Decide saw no pending PR, so it selected only the causality shots;
    # the pending PR appeared at publish carrying a newer timeline frame.
    # The subset stacks instead of discarding: selected frames come from
    # the capture, unselected frames keep their pending versions, orphan
    # PNGs absent from the capture manifest drop out, and the capture
    # index (rendered from the capture manifest) replaces the pending one.
    _assert_publish_script_order()
    remote = tmp_path / "remote.git"
    repo, _base, m1 = _scenario_repo(tmp_path, remote)
    assets = repo / "assets" / "screenshots"
    index_file = repo / "docs" / "screenshots" / "README.md"

    (assets / "27-causality.png").write_bytes(b"draft")
    index_file.write_text("draft\n", encoding="utf-8")
    previous = _seed_pending_branch(
        repo,
        remote,
        PENDING_BRANCH,
        message=(f"chore(screenshots): regenerate README images\n\nCaptured-from: {m1}"),
        extra_files={
            "27-causality": b"pending-causality",
            "41-timeline": b"pending-timeline",
            "50-orphan": b"orphan",
        },
    )

    (assets / "27-causality.png").write_bytes(b"capture-causality")
    (assets / "47-causality-dark.png").write_bytes(b"capture-causality-dark")
    index_file.write_text("capture index\n", encoding="utf-8")
    payload = [{"number": 42, "headRefName": PENDING_BRANCH, "isCrossRepository": False}]
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    completed = _run_publish_step(
        repo,
        _publish_env(
            args_file=args_file,
            token_file=token_file,
            event="push",
            shots="27-causality,47-causality-dark",
        ),
    )

    assert completed.returncode == 0
    assert "subset" in completed.stdout.lower()
    updated = _remote_tip(repo, remote, PENDING_BRANCH)
    assert updated != previous
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{PENDING_BRANCH}^"
    ).stdout.strip()
    assert parent == previous
    assert (
        _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/27-causality.png")
        == "capture-causality"
    )
    assert (
        _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/47-causality-dark.png")
        == "capture-causality-dark"
    )
    assert (
        _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/41-timeline.png")
        == "pending-timeline"
    )
    assert (
        _remote_file(repo, remote, PENDING_BRANCH, "docs/screenshots/README.md")
        == "capture index\n"
    )
    tree = _git(
        repo,
        "--git-dir",
        str(remote),
        "ls-tree",
        "--name-only",
        f"refs/heads/{PENDING_BRANCH}",
        "assets/screenshots/",
    ).stdout
    assert "assets/screenshots/50-orphan.png" not in tree.splitlines()
    assert _captured_from(_remote_body(repo, remote, PENDING_BRANCH)) == m1


def test_an_unmarked_stacked_pending_tip_only_stacks_from_the_main_tip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two stacked bot commits without trailers (pre-trailer era): their
    # merge-base against main is the branch creation M1 forever, so it
    # cannot prove provenance. A retry at intermediate M2 must skip; only
    # a capture at the current main tip (M3) supersedes and stamps.
    _assert_publish_script_order()
    remote = tmp_path / "remote.git"
    repo, _base, _m1 = _scenario_repo(tmp_path, remote)
    assets = repo / "assets" / "screenshots"
    index_file = repo / "docs" / "screenshots" / "README.md"
    frame = assets / "41-timeline.png"

    frame.write_bytes(b"draft")
    index_file.write_text("draft\n", encoding="utf-8")
    _git(repo, "stash", "push", "-m", "new captures")
    _git(repo, "checkout", "-b", PENDING_BRANCH)
    frame.write_bytes(b"unmarked-c1")
    index_file.write_text("c1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore(screenshots): regenerate README images")
    frame.write_bytes(b"unmarked-c2-newer")
    index_file.write_text("c2\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore(screenshots): regenerate README images")
    _git(repo, "push", str(remote), f"HEAD:refs/heads/{PENDING_BRANCH}")
    previous = _remote_tip(repo, remote, PENDING_BRANCH)
    assert _captured_from(_remote_body(repo, remote, PENDING_BRANCH)) is None
    _git(repo, "checkout", "main")
    _git(repo, "branch", "-D", PENDING_BRANCH)
    _git(repo, "stash", "pop")

    m2 = _commit_touch(repo, TIMELINE_PAGE, "chore: touch timeline")
    m3 = _commit_touch(repo, "docs/m3.md", "docs: m3")
    _git(repo, "push", str(remote), "HEAD:refs/heads/main")
    payload = [{"number": 42, "headRefName": PENDING_BRANCH, "isCrossRepository": False}]

    _git(repo, "checkout", m2)
    frame.write_bytes(b"retry-frame")
    index_file.write_text("retry\n", encoding="utf-8")
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    completed = _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))

    assert completed.returncode == 0
    assert "no Captured-from trailer" in completed.stdout
    assert _remote_tip(repo, remote, PENDING_BRANCH) == previous
    assert (
        _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/41-timeline.png")
        == "unmarked-c2-newer"
    )

    _git(repo, "checkout", "main")
    frame.write_bytes(b"tip-frame")
    index_file.write_text("tip\n", encoding="utf-8")
    bin_dir, args_file, token_file = _fake_gh(tmp_path, payload)
    _use_fake_gh(monkeypatch, bin_dir, args_file, token_file)
    completed = _run_publish_step(repo, _publish_env(args_file=args_file, token_file=token_file))

    assert "stacking" in completed.stdout
    updated = _remote_tip(repo, remote, PENDING_BRANCH)
    assert updated != previous
    parent = _git(
        repo, "--git-dir", str(remote), "rev-parse", f"refs/heads/{PENDING_BRANCH}^"
    ).stdout.strip()
    assert parent == previous
    assert (
        _remote_file(repo, remote, PENDING_BRANCH, "assets/screenshots/41-timeline.png")
        == "tip-frame"
    )
    assert _captured_from(_remote_body(repo, remote, PENDING_BRANCH)) == m3
