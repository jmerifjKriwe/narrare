"""The shared regeneration decision core, proven without GitHub.

Both decide workflows read the same history shape: commit messages that
may carry a footer anywhere in the pushed range, and a possibly widened
base revision. These tests pin the two behaviours the extraction must
keep: a footer in an earlier commit of the range still wins, and a
last-successful-run SHA that is not an ancestor of the pushed commit
leaves the supplied ``before`` untouched.
"""

from __future__ import annotations

import subprocess  # nosec B404 - CompletedProcess type for the mocked gh/git runs
from typing import Any

import pytest

from scripts.regeneration_decide import footer_action, main, resolve_before

BEFORE = "1" * 40
SHA = "2" * 40
PREVIOUS_RUN = "3" * 40


def test_footer_action_finds_regenerate_outside_the_last_commit() -> None:
    messages = "docs: first\n\nDemo videos: regenerate\n\nui: later\n\nScreenshots: skip\n"

    assert footer_action(messages, "Demo videos") == "regenerate"
    assert footer_action(messages, "Screenshots") == "skip"


def test_footer_action_lets_regenerate_win_and_reports_no_footer() -> None:
    messages = "Screenshots: skip\n\nScreenshots: REGENERATE\n"

    assert footer_action(messages, "Screenshots") == "regenerate"
    assert footer_action("docs: nothing asked for\n", "Screenshots") is None


def _mock_gh_and_git(
    monkeypatch: pytest.MonkeyPatch,
    *,
    previous_run: str,
    is_ancestor: bool,
    foreign_run: str | None = None,
    ancestor_sha: str | None = None,
) -> dict[str, Any]:
    """Stand in for ``gh api`` (last successful run) and ``git merge-base``.

    The fake ``gh`` answers per branch: a query carrying ``branch=main``
    gets ``previous_run``; any other query gets ``foreign_run`` (or
    ``previous_run`` when no foreign run is modelled), so a lookup that
    forgets the branch filter is poisoned by the foreign head SHA.
    ``ancestor_sha`` names the one commit ``merge-base`` accepts as an
    ancestor, which lets the foreign run stay a non-ancestor.
    """
    calls: dict[str, Any] = {}

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.setdefault("argv", []).append(argv)
        calls.setdefault("kwargs", []).append(kwargs)
        if "api" in argv:
            value = previous_run if "branch=main" in argv[2] else (foreign_run or previous_run)
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout=f"{value}\n", stderr=""
            )
        if "merge-base" in argv:
            ancestor = (ancestor_sha in argv) if ancestor_sha is not None else is_ancestor
            return subprocess.CompletedProcess(
                args=argv, returncode=0 if ancestor else 1, stdout="", stderr=""
            )
        raise AssertionError(f"unexpected argv: {argv!r}")

    def fake_which(_name: str) -> str:
        return "/usr/bin/fake"

    monkeypatch.setattr("scripts.regeneration_decide.subprocess.run", fake_run)
    monkeypatch.setattr("scripts.regeneration_decide.shutil.which", fake_which)
    return calls


def test_resolve_before_keeps_before_when_previous_run_is_no_ancestor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _mock_gh_and_git(monkeypatch, previous_run=PREVIOUS_RUN, is_ancestor=False)

    resolved = resolve_before(BEFORE, SHA, "demo-videos.yml", "owner/repo", "secret-token")

    assert resolved == BEFORE
    gh_argv = calls["argv"][0]
    assert "repos/owner/repo/actions/workflows/demo-videos.yml/runs" in gh_argv[2]
    assert "status=success" in gh_argv[2]
    assert "branch=main" in gh_argv[2]
    assert "secret-token" not in " ".join(gh_argv)
    assert calls["kwargs"][0]["env"]["GH_TOKEN"] == "secret-token"
    assert calls["argv"][1] == ["/usr/bin/fake", "merge-base", "--is-ancestor", PREVIOUS_RUN, SHA]


def test_resolve_before_widens_to_an_ancestor_previous_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _mock_gh_and_git(monkeypatch, previous_run=PREVIOUS_RUN, is_ancestor=True)

    resolved = resolve_before(BEFORE, SHA, "screenshots.yml", "owner/repo", "secret-token")

    assert resolved == PREVIOUS_RUN
    assert calls["argv"][1] == ["/usr/bin/fake", "merge-base", "--is-ancestor", PREVIOUS_RUN, SHA]


def test_resolve_before_uses_the_main_run_when_the_latest_success_is_foreign(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The latest successful run overall sits on a feature branch: its head
    # is no ancestor of this main push, so an unfiltered lookup would keep
    # the narrow before and lose a displaced push. Filtering to branch
    # main finds the older main run, which is an ancestor and widens.
    calls = _mock_gh_and_git(
        monkeypatch,
        previous_run=PREVIOUS_RUN,
        is_ancestor=False,
        foreign_run="4" * 40,
        ancestor_sha=PREVIOUS_RUN,
    )

    resolved = resolve_before(BEFORE, SHA, "screenshots.yml", "owner/repo", "secret-token")

    assert resolved == PREVIOUS_RUN
    assert "branch=main" in calls["argv"][0][2]


def test_resolve_before_keeps_before_when_previous_run_is_this_push(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_gh_and_git(monkeypatch, previous_run=SHA, is_ancestor=True)

    resolved = resolve_before(BEFORE, SHA, "demo-videos.yml", "owner/repo", "secret-token")

    assert resolved == BEFORE


def test_widen_cli_prints_the_resolved_before(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _mock_gh_and_git(monkeypatch, previous_run=PREVIOUS_RUN, is_ancestor=True)
    monkeypatch.setenv("GH_TOKEN", "secret-token")

    assert (
        main(
            [
                "widen",
                "--before",
                BEFORE,
                "--sha",
                SHA,
                "--workflow-file",
                "screenshots.yml",
                "--repository",
                "owner/repo",
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.splitlines() == [PREVIOUS_RUN]


# --- resolve_before guards and widen CLI ---


def test_resolve_before_keeps_before_when_previous_run_is_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _mock_gh_and_git(monkeypatch, previous_run="", is_ancestor=True)

    resolved = resolve_before(BEFORE, SHA, "screenshots.yml", "owner/repo", "secret-token")

    assert resolved == BEFORE
    assert len(calls["argv"]) == 1


def test_resolve_before_keeps_before_when_previous_run_is_malformed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _mock_gh_and_git(monkeypatch, previous_run="not-a-sha", is_ancestor=True)

    resolved = resolve_before(BEFORE, SHA, "screenshots.yml", "owner/repo", "secret-token")

    assert resolved == BEFORE
    assert len(calls["argv"]) == 1


def test_resolve_before_keeps_before_when_sha_is_malformed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _mock_gh_and_git(monkeypatch, previous_run=PREVIOUS_RUN, is_ancestor=True)

    resolved = resolve_before(BEFORE, "not-a-sha", "screenshots.yml", "owner/repo", "secret-token")

    assert resolved == BEFORE
    assert len(calls["argv"]) == 1


def test_resolve_before_raises_when_gh_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise AssertionError(f"subprocess must not run without gh: {argv!r}")

    def fake_which(_name: str) -> str | None:
        return None

    monkeypatch.setattr("scripts.regeneration_decide.subprocess.run", fake_run)
    monkeypatch.setattr("scripts.regeneration_decide.shutil.which", fake_which)

    with pytest.raises(RuntimeError, match="gh is required"):
        resolve_before(BEFORE, SHA, "screenshots.yml", "owner/repo", "secret-token")


def test_resolve_before_raises_when_gh_api_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "api" in argv:
            return subprocess.CompletedProcess(args=argv, returncode=1, stdout="", stderr="boom\n")
        raise AssertionError(f"unexpected argv: {argv!r}")

    def fake_which(_name: str) -> str:
        return "/usr/bin/fake"

    monkeypatch.setattr("scripts.regeneration_decide.subprocess.run", fake_run)
    monkeypatch.setattr("scripts.regeneration_decide.shutil.which", fake_which)

    with pytest.raises(RuntimeError, match=r"gh api .* failed \(1\): boom"):
        resolve_before(BEFORE, SHA, "screenshots.yml", "owner/repo", "secret-token")


def test_resolve_before_keeps_before_when_git_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.setdefault("argv", []).append(argv)
        if "api" in argv:
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout=f"{PREVIOUS_RUN}\n", stderr=""
            )
        raise AssertionError(f"merge-base must not run without git: {argv!r}")

    def fake_which(name: str) -> str | None:
        return "/usr/bin/fake" if name == "gh" else None

    monkeypatch.setattr("scripts.regeneration_decide.subprocess.run", fake_run)
    monkeypatch.setattr("scripts.regeneration_decide.shutil.which", fake_which)

    resolved = resolve_before(BEFORE, SHA, "screenshots.yml", "owner/repo", "secret-token")

    assert resolved == BEFORE
    assert len(calls["argv"]) == 1


@pytest.mark.parametrize(
    "repository",
    [
        "-x/repo",
        "owner/repo/extra",
        "owner//repo",
        "owner/repo?x=1",
        "owner",
        "owner/..",
        "owner/.repo",
        "./repo",
    ],
    ids=[
        "leading-dash-owner",
        "extra-segment",
        "empty-name",
        "query-text",
        "no-slash",
        "dot-dot-name",
        "leading-dot-name",
        "dot-owner",
    ],
)
def test_resolve_before_rejects_a_malformed_repository_before_gh_runs(
    monkeypatch: pytest.MonkeyPatch, repository: str
) -> None:
    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise AssertionError(f"subprocess must not run for a malformed repository: {argv!r}")

    monkeypatch.setattr("scripts.regeneration_decide.subprocess.run", fake_run)

    resolved = resolve_before(BEFORE, SHA, "screenshots.yml", repository, "secret-token")

    assert resolved == BEFORE


@pytest.mark.parametrize(
    "workflow_file",
    ["../evil.yml", "-x.yml", "sub/dir.yml", "x.yml?status=success", "no-extension", ""],
    ids=["dot-dot", "leading-dash", "slash", "query-text", "no-extension", "empty"],
)
def test_resolve_before_rejects_a_malformed_workflow_file_before_gh_runs(
    monkeypatch: pytest.MonkeyPatch, workflow_file: str
) -> None:
    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise AssertionError(f"subprocess must not run for a malformed workflow file: {argv!r}")

    monkeypatch.setattr("scripts.regeneration_decide.subprocess.run", fake_run)

    resolved = resolve_before(BEFORE, SHA, workflow_file, "owner/repo", "secret-token")

    assert resolved == BEFORE


def test_widen_cli_requires_a_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("GH_TOKEN", raising=False)

    with pytest.raises(SystemExit) as exit_info:
        main(
            [
                "widen",
                "--before",
                BEFORE,
                "--sha",
                SHA,
                "--workflow-file",
                "screenshots.yml",
                "--repository",
                "owner/repo",
            ]
        )

    assert exit_info.value.code == 2
    assert "token" in capsys.readouterr().err.lower()


def test_widen_cli_accepts_an_empty_before(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _mock_gh_and_git(monkeypatch, previous_run=PREVIOUS_RUN, is_ancestor=True)
    monkeypatch.setenv("GH_TOKEN", "secret-token")

    assert (
        main(
            [
                "widen",
                "--before",
                "",
                "--sha",
                SHA,
                "--workflow-file",
                "screenshots.yml",
                "--repository",
                "owner/repo",
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.splitlines() == [PREVIOUS_RUN]
