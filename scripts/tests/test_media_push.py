"""The media direct-push helper, driven against real throwaway repositories.

``scripts/media_push.py`` owns the whole publish step of the screenshots and
demo-film workflows: commit the staged assets, fetch main, stale guard,
rebase, trailer-advancing empty commit, push, retry. The tests build real
bare remotes and work clones in ``tmp_path`` and drive the module through its
``runner`` seam with a recording wrapper around ``subprocess.run`` — real git
executes every command, nothing about git's behavior is stubbed, and the
recorded argv list makes the commit/fetch/rebase/push sequence observable.
The wrapper refuses force flags and ``--no-verify`` outright, so no
arrangement of the module under test can push history away or skip hooks,
and a post-fetch hook simulates the one thing a test cannot schedule
otherwise: a concurrent run landing on main between our fetch and our push.
"""

from __future__ import annotations

import shutil
import subprocess  # nosec B404 - fixed argv git invocations, no shell
from typing import TYPE_CHECKING, Any, cast

import pytest

from scripts import media_push
from scripts.media_push import is_superseded, parse_captured_from, push

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

IDENTITY_EMAIL = "media-push@example.test"
IDENTITY_NAME = "Media Push Tests"
MEDIA_MESSAGE = "chore(screenshots): regenerate README images"
FORBIDDEN_FLAGS = ("--force", "--force-with-lease", "--no-verify", "-f")


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """One real git call for setup and assertions; any failure fails the test."""
    executable = shutil.which("git")
    assert executable is not None, "git is required for the media push tests"
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [executable, *args],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
    )
    assert completed.returncode == 0, f"git {' '.join(args)} failed: {completed.stderr}"
    return completed


def _configure(repo: Path) -> None:
    _git(repo, "config", "user.email", IDENTITY_EMAIL)
    _git(repo, "config", "user.name", IDENTITY_NAME)
    _git(repo, "config", "commit.gpgsign", "false")


def _rev(root: Path, rev: str = "HEAD") -> str:
    return _git(root, "rev-parse", rev).stdout.strip()


def _recording_runner(
    calls: list[list[str]],
    hook: Callable[[list[str]], None] | None = None,
) -> media_push.Runner:
    """Record every git argv around a real ``subprocess.run``; refuse force flags."""

    def runner(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        for flag in FORBIDDEN_FLAGS:
            assert flag not in argv, f"the helper must never pass {flag}: {argv}"
        calls.append(list(argv))
        completed = cast(
            "subprocess.CompletedProcess[str]",
            subprocess.run(argv, **kwargs),  # noqa: S603  # nosec  # fixed argv, no shell
        )
        if hook is not None:
            hook(argv)
        return completed

    return runner


@pytest.fixture()
def repos(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A bare remote, the repository the helper pushes from, and a second clone.

    The remote's ``main`` starts at one seed commit that also seeds
    ``docs/notes.md`` — the unrelated file the writer clone edits to move
    main without touching the assets path the helper pushes.
    """
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    writer = tmp_path / "writer"
    _git(tmp_path, "init", "--bare", "-b", "main", str(remote))
    _git(tmp_path, "init", "-b", "main", str(work))
    _configure(work)
    _git(work, "remote", "add", "origin", str(remote))
    (work / "README.md").write_text("seed\n")
    docs = work / "docs"
    docs.mkdir()
    (docs / "notes.md").write_text("seed\n")
    _git(work, "add", "README.md", "docs/notes.md")
    _git(work, "commit", "-m", "seed: start main")
    _git(work, "push", "origin", "main")
    _git(tmp_path, "clone", str(remote), str(writer))
    _configure(writer)
    return work, remote, writer


def _write_assets(work: Path, content: str) -> None:
    """Stage one regenerated asset under the ``assets`` path the tests push."""
    assets = work / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "shots.txt").write_text(f"{content}\n")
    _git(work, "add", "assets/shots.txt")


def _message(trailer: str) -> str:
    """The workflow's commit message: subject plus the ``Captured-from`` trailer."""
    return f"{MEDIA_MESSAGE}\n\nCaptured-from: {trailer}"


def _push_first_capture(work: Path, base: str) -> str:
    """One capture round on main: assets v1 committed from ``base``, pushed."""
    _write_assets(work, "v1")
    _git(work, "commit", "-m", MEDIA_MESSAGE, "-m", f"Captured-from: {base}")
    _git(work, "push", "origin", "main")
    return _rev(work)


def _advance_remote(writer: Path, marker: str) -> str:
    """Move main forward from the writer clone with an unrelated edit."""
    _git(writer, "pull", "--ff-only", "origin", "main")
    (writer / "docs" / "notes.md").write_text(f"{marker}\n")
    _git(writer, "add", "docs/notes.md")
    _git(writer, "commit", "-m", f"docs: {marker}")
    _git(writer, "push", "origin", "main")
    return _rev(writer)


# --- trailer parsing ---------------------------------------------------------


def test_parse_captured_from_reads_trailer() -> None:
    sha = "a" * 40
    message = f"{MEDIA_MESSAGE}\n\nCaptured-from: {sha}\n"

    assert parse_captured_from(message) == sha


def test_parse_captured_from_is_case_insensitive_and_takes_the_first_trailer() -> None:
    first = "b" * 40
    message = f"{MEDIA_MESSAGE}\n\ncaptured-from: {first}\nCaptured-from: {'c' * 40}\n"

    assert parse_captured_from(message) == first


def test_parse_captured_from_returns_none_without_trailer() -> None:
    assert parse_captured_from(f"{MEDIA_MESSAGE}\n\na body line\n") is None


# --- the stale guard's ancestry direction -------------------------------------


@pytest.fixture()
def linear(tmp_path: Path) -> tuple[Path, list[str]]:
    """A three-commit linear history, oldest first."""
    repo = tmp_path / "linear"
    _git(tmp_path, "init", "-b", "main", str(repo))
    _configure(repo)
    shas: list[str] = []
    for step in range(3):
        (repo / "file.txt").write_text(f"step {step}\n")
        _git(repo, "add", "file.txt")
        _git(repo, "commit", "-m", f"step {step}")
        shas.append(_rev(repo))
    return repo, shas


def test_is_superseded_true_when_main_captured_from_a_newer_base(
    linear: tuple[Path, list[str]],
) -> None:
    repo, (oldest, _middle, newest) = linear

    # Main's capture started from a descendant of ours: ours would overwrite
    # a fresher set of assets, so the guard must treat the run as superseded.
    assert is_superseded(oldest, newest, root=repo) is True


def test_is_superseded_false_when_the_capture_is_newest(linear: tuple[Path, list[str]]) -> None:
    repo, (oldest, _middle, newest) = linear

    assert is_superseded(newest, oldest, root=repo) is False


def test_is_superseded_false_when_the_trailer_is_already_current(
    linear: tuple[Path, list[str]],
) -> None:
    repo, (_oldest, _middle, newest) = linear

    # An equal trailer means the run is the current one; the identical-tree
    # step reports that, the guard does not call it superseded.
    assert is_superseded(newest, newest, root=repo) is False


def test_is_superseded_false_without_a_trailer_on_main(linear: tuple[Path, list[str]]) -> None:
    repo, (oldest, _middle, _newest) = linear

    assert is_superseded(oldest, None, root=repo) is False


# --- the push loop ------------------------------------------------------------


def test_push_commits_staged_changes_and_pushes(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    work, remote, _writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    _write_assets(work, "v2")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1:4] == ["commit", "-m", _message(base)] for argv in calls)
    assert any(argv[1] == "fetch" for argv in calls)
    assert any(argv[1:4] == ["push", str(remote), "HEAD:main"] for argv in calls)
    tip_subject = _git(remote, "log", "-1", "--format=%s", "main").stdout.strip()
    assert tip_subject == MEDIA_MESSAGE
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {base}" in tip_body
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out


def test_superseded_capture_exits_zero_without_push(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    work, remote, _writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    # main's newest capture started from a base strictly newer than ours.
    _git(work, "commit", "--allow-empty", "-m", "docs: the tree moved on")
    newer_base = _rev(work)
    _write_assets(work, "v2")
    _git(work, "commit", "-m", MEDIA_MESSAGE, "-m", f"Captured-from: {newer_base}")
    _git(work, "push", "origin", "main")
    main_tip = _rev(remote, "main")
    # our run, captured from the older base and staged for publishing.
    _write_assets(work, "our-run")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert _rev(remote, "main") == main_tip
    assert any(argv[1:4] == ["fetch", str(remote), "main"] for argv in calls)
    assert not any(argv[1] == "push" for argv in calls)
    assert "nothing pushed" in capsys.readouterr().out


def test_push_retries_after_remote_moved(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    work, remote, writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    _write_assets(work, "v2")
    calls: list[list[str]] = []
    advanced = False

    def hook(argv: list[str]) -> None:
        nonlocal advanced
        # Simulate the race: main moves right after our first fetch, so the
        # first push is rejected and the retry must start from a fresh fetch.
        if not advanced and argv[1:4] == ["fetch", str(remote), "main"]:
            advanced = True
            _advance_remote(writer, "lands during the first push attempt")

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        root=work,
        runner=_recording_runner(calls, hook),
    )

    assert code == 0
    assert advanced
    assert len([argv for argv in calls if argv[1] == "fetch"]) == 2
    assert len([argv for argv in calls if argv[1] == "push"]) == 2
    subjects = _git(remote, "log", "--format=%s", "main").stdout.splitlines()
    assert subjects[0] == MEDIA_MESSAGE
    assert subjects[1] == "docs: lands during the first push attempt"
    assert "retrying" in capsys.readouterr().out


def test_retries_exhausted_returns_one(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    work, remote, writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    _write_assets(work, "v2")
    calls: list[list[str]] = []

    def hook(argv: list[str]) -> None:
        # main keeps moving; every push attempt must be rejected.
        if argv[1:4] == ["fetch", str(remote), "main"]:
            rounds = len([call for call in calls if call[1] == "fetch"])
            _advance_remote(writer, f"move {rounds}")

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        retries=1,
        root=work,
        runner=_recording_runner(calls, hook),
    )

    assert code == 1
    assert len([argv for argv in calls if argv[1] == "fetch"]) == 2
    assert len([argv for argv in calls if argv[1] == "push"]) == 2
    assert "giving up" in capsys.readouterr().err
    assert "docs: move" in _git(remote, "log", "-1", "--format=%s", "main").stdout


def test_conflict_aborts_and_returns_one(repos: tuple[Path, Path, Path]) -> None:
    work, remote, writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    # A concurrent capture edits the same asset on main while we work from
    # the old tree.
    _git(writer, "pull", "--ff-only", "origin", "main")
    (writer / "assets" / "shots.txt").write_text("theirs\n")
    _git(writer, "add", "assets/shots.txt")
    _git(writer, "commit", "-m", "chore(screenshots): concurrent capture")
    _git(writer, "push", "origin", "main")
    theirs = _rev(remote, "main")
    _write_assets(work, "ours")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        retries=0,
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 1
    assert any(argv[1:3] == ["rebase", "--abort"] for argv in calls)
    assert not (work / ".git" / "rebase-merge").exists()
    assert not (work / ".git" / "rebase-apply").exists()
    assert _rev(remote, "main") == theirs
    assert _git(work, "log", "-1", "--format=%s").stdout.strip() == MEDIA_MESSAGE
    assert _git(work, "status", "--porcelain").stdout == ""


def test_identical_tree_advances_trailer_with_empty_commit(repos: tuple[Path, Path, Path]) -> None:
    work, remote, _writer = repos
    base = _rev(work)
    capture1 = _push_first_capture(work, base)
    capture1_tree = _git(remote, "rev-parse", capture1 + "^{tree}").stdout.strip()
    # Our run started from a newer base and regenerated byte-identical assets.
    _git(work, "reset", "--hard", base)
    _git(work, "commit", "--allow-empty", "-m", "docs: the capture base moved")
    moved = _rev(work)
    _write_assets(work, "v1")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(moved),
        capture_base=moved,
        paths=("assets",),
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {moved}" in tip_body
    tip_tree = _git(remote, "rev-parse", "main^{tree}").stdout.strip()
    assert tip_tree == capture1_tree
    commits = [argv for argv in calls if argv[1] == "commit"]
    assert len(commits) == 2
    assert "--allow-empty" in commits[-1]
    assert "--allow-empty" not in commits[0]
    first_fetch = next(index for index, argv in enumerate(calls) if argv[1] == "fetch")
    assert calls.index(commits[-1]) > first_fetch


def test_identical_tree_with_current_trailer_exits_zero(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    work, remote, _writer = repos
    base = _rev(work)
    main_tip = _push_first_capture(work, base)
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert _rev(remote, "main") == main_tip
    assert not any(argv[1] == "push" for argv in calls)
    assert not any(argv[1] == "commit" for argv in calls)
    assert "nothing pushed" in capsys.readouterr().out


def test_nothing_staged_skips_commit(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    work, remote, _writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    # A newer capture base exists locally, but nothing is staged: the commit
    # is skipped, and guard, rebase and the trailer-advancing push still run.
    _git(work, "commit", "--allow-empty", "-m", "docs: the capture base moved")
    moved = _rev(work)
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(moved),
        capture_base=moved,
        paths=("assets",),
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    commits = [argv for argv in calls if argv[1] == "commit"]
    assert len(commits) == 1
    assert "--allow-empty" in commits[0]
    first_fetch = next(index for index, argv in enumerate(calls) if argv[1] == "fetch")
    assert calls.index(commits[0]) > first_fetch
    assert any(argv[1] == "fetch" for argv in calls)
    assert any(argv[1:4] == ["push", str(remote), "HEAD:main"] for argv in calls)
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {moved}" in tip_body
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out


# --- the workflow-shaped no-op and shallow checkouts --------------------------


def test_workflow_shaped_noop_exits_zero_without_pushing(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The steady state after a capture landed: nothing to do, push nothing.

    The workflows call with ``--capture-base`` set to the checkout tip.
    Once the first media push has landed, main's tip is that media commit,
    nothing is staged and the tree is identical: the run is already
    current and must exit 0 without the empty commit the trailer advance
    would otherwise stack on main at every scheduled run.
    """
    work, remote, _writer = repos
    base = _rev(work)
    tip = _push_first_capture(work, base)
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(tip),
        capture_base=tip,
        paths=("assets",),
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert _rev(remote, "main") == tip
    assert not any(argv[1] == "push" for argv in calls)
    assert not any(argv[1] == "commit" for argv in calls)
    assert "nothing pushed" in capsys.readouterr().out


def test_shallow_steady_state_exits_zero_after_unshallowing(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A depth-1 workflow checkout survives the landed steady state.

    The workflows check out without ``fetch-depth``, so the second media
    run works from a clone holding only main's tip - exactly the commits
    the stale guard must compare. The fetch step has to complete the
    history first (``--unshallow``); without it the guard's ``merge-base``
    dies on commits it cannot name and every steady-state run exits 1.
    """
    work, remote, _writer = repos
    base = _rev(work)
    tip = _push_first_capture(work, base)
    # A workflow checkout after the first media push landed: depth 1 at
    # the media commit itself, nothing staged.
    shallow = work.parent / "shallow"
    # file:// is the point: --depth is ignored on a local-path clone, and
    # the fixture wants the real depth-1 checkout the workflows run on.
    _git(work.parent, "clone", "--depth", "1", f"file://{remote}", str(shallow))
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(tip),
        capture_base=tip,
        paths=("assets",),
        root=shallow,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1:5] == ["fetch", "--unshallow", str(remote), "main"] for argv in calls)
    assert not any(argv[1] == "push" for argv in calls)
    assert _rev(remote, "main") == tip
    assert "nothing pushed" in capsys.readouterr().out


def test_shallow_checkout_survives_a_moved_main(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The stale guard evaluates on the completed history, not the shallow cut.

    Main moved since the capture (an unrelated commit landed), so the
    guard really compares commits: the depth-1 clone must have grown the
    history to name them, and the trailer-advancing push must still run.
    """
    work, remote, writer = repos
    base = _rev(work)
    tip = _push_first_capture(work, base)
    shallow = work.parent / "shallow"
    # file:// is the point: --depth is ignored on a local-path clone, and
    # the fixture wants the real depth-1 checkout the workflows run on.
    _git(work.parent, "clone", "--depth", "1", f"file://{remote}", str(shallow))
    _configure(shallow)
    _advance_remote(writer, "docs moved after the capture")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(tip),
        capture_base=tip,
        paths=("assets",),
        root=shallow,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1:5] == ["fetch", "--unshallow", str(remote), "main"] for argv in calls)
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {tip}" in tip_body
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out


def test_a_retry_does_not_stack_a_second_empty_commit(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    work, remote, writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    # Nothing staged, tree identical, capture base moved: the run heads
    # for the trailer-advancing empty commit.
    _git(work, "commit", "--allow-empty", "-m", "docs: the capture base moved")
    moved = _rev(work)
    calls: list[list[str]] = []
    advanced = False
    advanced_to = ""

    def hook(argv: list[str]) -> None:
        nonlocal advanced, advanced_to
        # main moves right after the first fetch, so the first push is
        # rejected and the retry re-enters the empty-commit step with the
        # first identical commit already on HEAD.
        if not advanced and argv[1:4] == ["fetch", str(remote), "main"]:
            advanced = True
            advanced_to = _advance_remote(writer, "lands during the first push attempt")

    code = push(
        push_url=str(remote),
        message=_message(moved),
        capture_base=moved,
        paths=("assets",),
        root=work,
        runner=_recording_runner(calls, hook),
    )

    assert code == 0
    on_top = _git(remote, "log", "--format=%s", f"{advanced_to}..main").stdout.splitlines()
    # Our local moved-base commit rides along on the rebase; the empty
    # commit with the media message exists exactly once, despite the retry.
    assert on_top == [MEDIA_MESSAGE, "docs: the capture base moved"]
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {moved}" in tip_body
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out


# --- the CLI the workflows call -------------------------------------------------


def test_cli_accepts_the_documented_flags(
    repos: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    work, remote, _writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    _write_assets(work, "v2")
    monkeypatch.chdir(work)

    code = media_push.main(
        [
            "--push-url",
            str(remote),
            "--message",
            _message(base),
            "--capture-base",
            base,
            "--paths",
            "assets",
            "--retries",
            "1",
        ]
    )

    assert code == 0
    assert MEDIA_MESSAGE in _git(remote, "log", "-1", "--format=%s", "main").stdout


def test_cli_refuses_a_capture_base_that_is_not_a_full_commit_id(
    repos: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    work, remote, _writer = repos
    monkeypatch.chdir(work)

    with pytest.raises(SystemExit):
        media_push.main(
            [
                "--push-url",
                str(remote),
                "--message",
                "m",
                "--capture-base",
                "not-a-sha",
                "--paths",
                "assets",
            ]
        )
