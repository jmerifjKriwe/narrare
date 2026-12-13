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
from typing import TYPE_CHECKING, Any

from scripts.regeneration_decide import footer_action, main, resolve_before

if TYPE_CHECKING:
    import pytest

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
) -> dict[str, Any]:
    """Stand in for ``gh api`` (last successful run) and ``git merge-base``."""
    calls: dict[str, Any] = {}

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.setdefault("argv", []).append(argv)
        calls.setdefault("kwargs", []).append(kwargs)
        if "api" in argv:
            return subprocess.CompletedProcess(
                args=argv, returncode=0, stdout=f"{previous_run}\n", stderr=""
            )
        if "merge-base" in argv:
            return subprocess.CompletedProcess(
                args=argv, returncode=0 if is_ancestor else 1, stdout="", stderr=""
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
