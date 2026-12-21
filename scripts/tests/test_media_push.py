"""The media direct-push helper, driven against real throwaway repositories.

``scripts/media_push.py`` owns the whole publish step of the screenshots and
demo-film workflows: fetch main, stale guard, build the publication from the
capture output left in the worktree, push, retry. The tests build real
bare remotes and work clones in ``tmp_path`` and drive the module through its
``runner`` seam with a recording wrapper around ``subprocess.run`` — real git
executes every command, nothing about git's behavior is stubbed, and the
recorded argv list makes the fetch/guard/build/push sequence observable.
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


def _assert_no_temp_index(root: Path) -> None:
    """The throwaway index never survives the run."""
    assert not (root / ".git" / "media-push-index").exists(), (
        "the throwaway media-push-index was left behind"
    )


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
    """Leave one regenerated frame in the worktree, as the capture does.

    Nothing is staged: ``media_push`` publishes the capture output straight
    from the worktree.
    """
    assets = work / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "shots.txt").write_text(f"{content}\n")


def _message(trailer: str) -> str:
    """The workflow's commit message: subject plus the ``Captured-from`` trailer."""
    return f"{MEDIA_MESSAGE}\n\nCaptured-from: {trailer}"


def _push_first_capture(work: Path, base: str) -> str:
    """One capture round on main: assets v1 committed from ``base``, pushed.

    Mirrors a landed publication: the commit carries the family's record
    file, so main's tip is also the record's last touch.
    """
    _write_assets(work, "v1")
    (work / "assets" / ".captured-from").write_text(f"{base}\n", encoding="utf-8")
    _git(work, "add", "assets/.captured-from", "assets/shots.txt")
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

    # An equal record means the run is the current one; the publication step
    # reports it as already current, the guard does not call it superseded.
    assert is_superseded(newest, newest, root=repo) is False


def test_is_superseded_false_without_a_trailer_on_main(linear: tuple[Path, list[str]]) -> None:
    repo, (oldest, _middle, _newest) = linear

    assert is_superseded(oldest, None, root=repo) is False


def test_is_superseded_false_when_the_capture_is_not_in_the_repository(
    linear: tuple[Path, list[str]],
) -> None:
    repo, (_oldest, _middle, newest) = linear
    foreign = "d" * 40

    # A capture base absent from the clone (a feature-branch preview) cannot
    # be ordered against main's record; the run publishes instead of crashing.
    assert is_superseded(foreign, newest, root=repo) is False


def test_is_superseded_false_when_main_records_an_unresolvable_commit(
    linear: tuple[Path, list[str]],
) -> None:
    repo, (oldest, _middle, _newest) = linear
    foreign = "d" * 40

    # A record naming a commit the clone does not know cannot be shown to be
    # newer; last-writer-wins applies until a main publication heals it.
    assert is_superseded(oldest, foreign, root=repo) is False


# --- the push loop ------------------------------------------------------------


def test_push_publishes_the_worktree_and_pushes(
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
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    # The publication is committed on fetched main, never a staged commit.
    assert not any(argv[1] == "commit" for argv in calls)
    commits = [argv for argv in calls if argv[1] == "commit-tree"]
    assert len(commits) == 1
    assert commits[0][3:5] == ["-p", "FETCH_HEAD"]
    assert commits[0][5:7] == ["-m", _message(base)]
    assert not any("--allow-empty" in argv for argv in calls)
    assert any(argv[1] == "fetch" for argv in calls)
    assert any(argv[1:4] == ["push", str(remote), "HEAD:main"] for argv in calls)
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "v2\n"
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == base
    tip_subject = _git(remote, "log", "-1", "--format=%s", "main").stdout.strip()
    assert tip_subject == MEDIA_MESSAGE
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {base}" in tip_body
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    _assert_no_temp_index(work)


def test_publication_carries_frames_that_match_the_checkout(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """THE wave-5 regression, carried through the ``--assert`` flag.

    Main holds A's stale frame X1 from an older-base capture (record A1). The
    run at newer base B1 is a push based on A, not on A1: its checkout still
    holds X0, so the capture's X0 matches its checkout while main's X is X1.
    The capture also changes Y to Y1. The workflow passes its selected frames
    as ``--assert``, so the publication stages X0 even though it does not
    differ from the checkout - a diff-only staging would keep main's stale
    X1 while the record claimed B1. The publication carries X0 and Y1 and
    records B1.
    """
    work, remote, _writer = repos
    # The seed commit A carries the pre-capture frame X0.
    assets = work / "assets"
    assets.mkdir()
    (assets / "shots.txt").write_text("X0\n")
    _git(work, "add", "assets/shots.txt")
    _git(work, "commit", "-m", "seed: the frame X0")
    _git(work, "push", "origin", "main")
    a = _rev(work)
    # An older capture from A lands on main: X becomes X1, record says A.
    a1 = _push_first_capture(work, a)
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "v1\n"
    # The push at B1 is based on A, not on the media commit A1, so its
    # checkout still holds X0; the UI reverted and the capture reproduces it.
    _git(work, "reset", "--hard", a)
    (work / "docs" / "notes.md").write_text("B1: the UI reverted\n")
    _git(work, "add", "docs/notes.md")
    _git(work, "commit", "-m", "feat: the UI reverted")
    b1 = _rev(work)
    assert b1 != a1
    assert (work / "assets" / "shots.txt").read_text(encoding="utf-8") == "X0\n"
    # The capture at B1 writes X0 (identical to its checkout, so only the
    # selection puts it in the assert set) and the changed frame Y1.
    (work / "assets" / "shots.txt").write_text("X0\n")
    (work / "assets" / "promo.txt").write_text("Y1\n")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(b1),
        capture_base=b1,
        paths=("assets",),
        record="assets/.captured-from",
        assert_paths=("assets/shots.txt",),
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1:4] == ["push", str(remote), "HEAD:main"] for argv in calls)
    # Main now carries the full capture: X0, not the stale X1, plus Y1.
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "X0\n"
    assert _git(remote, "show", "main:assets/promo.txt").stdout == "Y1\n"
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == b1
    body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert body.count(f"Captured-from: {b1}") == 1
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    _assert_no_temp_index(work)


def test_partial_capture_keeps_mains_unselected_frames(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """THE regression: a partial capture must not revert main's fresher frames.

    An older-base capture (record A) landed refreshed bytes for both frames
    on main. The run at descendant base B checked out A - its worktree still
    holds the frames' pre-capture bytes - and regenerates only its selected
    frame. A publication that replaced the whole family reverted main's
    refreshed unselected frame to the stale checkout bytes while the record
    claimed the newer base B; the publication must stage only the assert set
    - the capture's changes plus its selected frames - and keep fetched
    main's bytes for the unselected frame exactly.
    """
    work, remote, _writer = repos
    # Seed commit A carries both frames at their pre-capture bytes.
    assets = work / "assets"
    assets.mkdir()
    (assets / "alpha.txt").write_text("A0\n")
    (assets / "beta.txt").write_text("B0\n")
    _git(work, "add", "assets")
    _git(work, "commit", "-m", "seed: two frames")
    _git(work, "push", "origin", "main")
    a = _rev(work)
    # An older-base capture (record A) lands on main and refreshes both.
    (assets / "alpha.txt").write_text("A1\n")
    (assets / "beta.txt").write_text("B1\n")
    (assets / ".captured-from").write_text(f"{a}\n", encoding="utf-8")
    _git(work, "add", "assets")
    _git(work, "commit", "-m", MEDIA_MESSAGE, "-m", f"Captured-from: {a}")
    _git(work, "push", "origin", "main")
    assert _git(remote, "show", "main:assets/alpha.txt").stdout == "A1\n"
    # The run's base B descends from A, not from the media commit: the
    # checkout still holds the pre-capture bytes.
    _git(work, "reset", "--hard", a)
    _git(work, "commit", "--allow-empty", "-m", "feat: B moves the base")
    b = _rev(work)
    assert (work / "assets" / "alpha.txt").read_text(encoding="utf-8") == "A0\n"
    # The partial capture regenerates only the selected beta; the unselected
    # alpha stays at its stale checkout bytes in the worktree.
    (work / "assets" / "beta.txt").write_text("B2\n")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(b),
        capture_base=b,
        paths=("assets",),
        record="assets/.captured-from",
        assert_paths=("assets/beta.txt",),
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1:4] == ["push", str(remote), "HEAD:main"] for argv in calls)
    # Main's refreshed unselected frame survives byte for byte; the selected
    # frame carries the capture's new bytes; the record claims B.
    assert _git(remote, "show", "main:assets/alpha.txt").stdout == "A1\n"
    assert _git(remote, "show", "main:assets/beta.txt").stdout == "B2\n"
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == b
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    _assert_no_temp_index(work)


def test_selected_frame_matching_the_checkout_is_still_asserted(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A selected frame whose bytes equal the checkout's is staged regardless.

    The wave-5 race, now through the flag: the capture's selected frame
    reproduces its checkout byte for byte, so it appears in no diff - only
    the ``--assert`` selection puts it in the assert set. Main holds an older
    capture's different bytes for that frame; the publication must stage the
    worktree bytes (one ``update-index --add`` for the asserted name) so main
    ends with what this capture owns, not with the stale byte.
    """
    work, remote, _writer = repos
    # Seed commit A carries the frame F0.
    assets = work / "assets"
    assets.mkdir()
    (assets / "frame.txt").write_text("F0\n")
    _git(work, "add", "assets/frame.txt")
    _git(work, "commit", "-m", "seed: the frame F0")
    _git(work, "push", "origin", "main")
    a = _rev(work)
    # An older capture from A lands on main: F becomes F1, record says A.
    (assets / "frame.txt").write_text("F1\n")
    (assets / ".captured-from").write_text(f"{a}\n", encoding="utf-8")
    _git(work, "add", "assets")
    _git(work, "commit", "-m", MEDIA_MESSAGE, "-m", f"Captured-from: {a}")
    _git(work, "push", "origin", "main")
    assert _git(remote, "show", "main:assets/frame.txt").stdout == "F1\n"
    # The run at B is based on A: its checkout still holds F0, and the
    # capture reproduces it byte for byte.
    _git(work, "reset", "--hard", a)
    _git(work, "commit", "--allow-empty", "-m", "feat: B moves the base")
    b = _rev(work)
    (assets / "frame.txt").write_text("F0\n")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(b),
        capture_base=b,
        paths=("assets",),
        record="assets/.captured-from",
        assert_paths=("assets/frame.txt",),
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    adds = [argv for argv in calls if argv[1:3] == ["update-index", "--add"]]
    assert any(argv[-1] == "assets/frame.txt" for argv in adds), calls
    assert any(argv[1] == "push" for argv in calls)
    # Main ends with the worktree bytes, not the older capture's stale F1.
    assert _git(remote, "show", "main:assets/frame.txt").stdout == "F0\n"
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == b
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    _assert_no_temp_index(work)


def test_assert_paths_must_sit_inside_the_paths_trees(
    repos: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An ``--assert`` path is validated exactly like ``--record``."""
    work, remote, _writer = repos
    base = _rev(work)
    calls: list[list[str]] = []

    for bad in (
        "/abs/frame.png",
        "-leading-dash",
        "../escape.png",
        "assets/../escape.png",
        "docs/screenshots/README.md",
        "assets-evil/frame.png",
        "",
    ):
        with pytest.raises(ValueError):
            push(
                push_url=str(remote),
                message=_message(base),
                capture_base=base,
                paths=("assets",),
                record="assets/.captured-from",
                assert_paths=(bad,),
                root=work,
                runner=_recording_runner(calls),
            )
    # Validation runs before any git call.
    assert calls == []

    monkeypatch.chdir(work)
    with pytest.raises(SystemExit):
        media_push.main(
            [
                "--push-url",
                str(remote),
                "--message",
                "m",
                "--capture-base",
                "a" * 40,
                "--record",
                "assets/.captured-from",
                "--paths",
                "assets",
                "--assert",
                "../escape.png",
            ]
        )


def test_assert_file_missing_from_the_worktree_fails(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """An asserted file the capture never produced fails the run.

    ``update-index --add`` on a file missing from the worktree is an error
    that ``_require`` surfaces: silently force-removing the name instead
    would delete main's file behind a publication that claims the capture
    owns it. The run exits 1, pushes nothing and leaves no temp index.
    """
    work, remote, _writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    # A real change keeps the run out of the steady state; the ghost frame
    # the worktree never held must fail the publication, not remove a file.
    _write_assets(work, "v2")
    main_tip = _rev(remote, "main")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        record="assets/.captured-from",
        assert_paths=("assets/ghost.txt",),
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 1
    assert not any(argv[1] == "push" for argv in calls)
    assert "ghost.txt" in capsys.readouterr().err
    assert _rev(remote, "main") == main_tip
    _assert_no_temp_index(work)


def test_main_only_files_are_preserved(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A family file only fetched main has survives the publication unchanged."""
    work, remote, writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    # Main gains a family file the checkout never saw.
    _git(writer, "pull", "--ff-only", "origin", "main")
    (writer / "assets" / "main-only.txt").write_text("theirs\n")
    _git(writer, "add", "assets/main-only.txt")
    _git(writer, "commit", "-m", "chore(screenshots): a family file only on main")
    _git(writer, "push", "origin", "main")
    _write_assets(work, "v2")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1] == "push" for argv in calls)
    assert _git(remote, "show", "main:assets/main-only.txt").stdout == "theirs\n"
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "v2\n"
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == base
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    _assert_no_temp_index(work)


def test_frames_removed_by_the_capture_are_removed(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A family file the capture no longer produces is removed from main."""
    work, remote, _writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    # The capture produced no frame for shots.txt: the worktree lost it.
    (work / "assets" / "shots.txt").unlink()
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1] == "push" for argv in calls)
    listed = _git(remote, "ls-tree", "-r", "--name-only", "main", "--", "assets").stdout.split()
    assert listed == ["assets/.captured-from"]
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == base
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    _assert_no_temp_index(work)


def test_untracked_new_frames_are_published(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A brand-new file the capture wrote into the worktree lands on main."""
    work, remote, _writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    # Main's bytes are reproduced and the record is at the tip: the fast
    # path must still see the brand-new untracked frame and publish it.
    (work / "assets" / "brand-new.txt").write_text("new frame\n")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1] == "push" for argv in calls)
    assert _git(remote, "show", "main:assets/brand-new.txt").stdout == "new frame\n"
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "v1\n"
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == base
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    _assert_no_temp_index(work)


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
    (work / "assets" / ".captured-from").write_text(f"{newer_base}\n", encoding="utf-8")
    _git(work, "add", "assets/shots.txt", "assets/.captured-from")
    _git(work, "commit", "-m", MEDIA_MESSAGE, "-m", f"Captured-from: {newer_base}")
    _git(work, "push", "origin", "main")
    main_tip = _rev(remote, "main")
    # our run, captured from the older base, left its output in the worktree.
    _write_assets(work, "our-run")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert _rev(remote, "main") == main_tip
    assert any(argv[1:4] == ["fetch", str(remote), "main"] for argv in calls)
    assert not any(argv[1] == "push" for argv in calls)
    assert "nothing pushed" in capsys.readouterr().out
    _assert_no_temp_index(work)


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
        record="assets/.captured-from",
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
    _assert_no_temp_index(work)


def test_retry_rebuilds_on_the_moved_main(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The retry builds on the fresh fetch: main's moved non-family content stays.

    A rejected push where main moved with a non-family change is retried from
    a fresh fetch; the second publication is rebuilt on the moved main, so
    main keeps its new non-family content next to the capture's output.
    """
    work, remote, writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    _write_assets(work, "v2")
    calls: list[list[str]] = []
    advanced = False
    advanced_to = ""

    def hook(argv: list[str]) -> None:
        nonlocal advanced, advanced_to
        if not advanced and argv[1:4] == ["fetch", str(remote), "main"]:
            advanced = True
            advanced_to = _advance_remote(writer, "lands during the first push attempt")

    code = push(
        push_url=str(remote),
        message=_message(base),
        capture_base=base,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls, hook),
    )

    assert code == 0
    assert advanced
    assert len([argv for argv in calls if argv[1] == "fetch"]) == 2
    assert len([argv for argv in calls if argv[1] == "push"]) == 2
    assert len([argv for argv in calls if argv[1] == "commit-tree"]) == 2
    # Main keeps the moved main's non-family change and carries the capture.
    notes = _git(remote, "show", "main:docs/notes.md").stdout
    assert notes == "lands during the first push attempt\n"
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "v2\n"
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == base
    subjects = _git(remote, "log", "--format=%s", f"{advanced_to}..main").stdout.splitlines()
    assert subjects == [MEDIA_MESSAGE]
    assert "retrying" in capsys.readouterr().out
    _assert_no_temp_index(work)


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
        record="assets/.captured-from",
        retries=1,
        root=work,
        runner=_recording_runner(calls, hook),
    )

    assert code == 1
    assert len([argv for argv in calls if argv[1] == "fetch"]) == 2
    assert len([argv for argv in calls if argv[1] == "push"]) == 2
    assert "giving up" in capsys.readouterr().err
    assert "docs: move" in _git(remote, "log", "-1", "--format=%s", "main").stdout
    _assert_no_temp_index(work)


def test_identical_tree_writes_the_record(repos: tuple[Path, Path, Path]) -> None:
    """A capture that reproduces main's bytes from a newer base records it.

    Main's last landing predates the record file (the migration window this
    helper meets on its first run against an old-world main), and the run
    regenerates byte-identical assets from a newer base. The publication
    differs from main only by the record: the bytes do not move, and no empty
    commit is pushed.
    """
    work, remote, _writer = repos
    base = _rev(work)
    _write_assets(work, "v1")
    _git(work, "add", "assets/shots.txt")
    _git(work, "commit", "-m", MEDIA_MESSAGE, "-m", f"Captured-from: {base}")
    _git(work, "push", "origin", "main")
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
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {moved}" in tip_body
    # The asset bytes did not move; the record did - a real path change,
    # never an empty commit.
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "v1\n"
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == moved
    changed = _git(remote, "diff", "--name-only", "main^", "main").stdout.split()
    assert changed == ["assets/.captured-from"]
    assert len([argv for argv in calls if argv[1] == "commit-tree"]) == 1
    assert not any(argv[1] == "commit" for argv in calls)
    assert not any("--allow-empty" in argv for argv in calls)
    _assert_no_temp_index(work)


def test_identical_tree_with_current_record_exits_zero(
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
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert _rev(remote, "main") == main_tip
    assert not any(argv[1] == "push" for argv in calls)
    assert not any(argv[1] in ("commit", "commit-tree") for argv in calls)
    assert "nothing pushed" in capsys.readouterr().out
    _assert_no_temp_index(work)


def test_noop_at_a_moved_base_writes_only_the_record_commit(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A no-op capture at a moved base publishes the record as the whole change."""
    work, remote, _writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    # A newer capture base exists locally, no frame changed.
    _git(work, "commit", "--allow-empty", "-m", "docs: the capture base moved")
    moved = _rev(work)
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(moved),
        capture_base=moved,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    commits = [argv for argv in calls if argv[1] == "commit-tree"]
    assert len(commits) == 1
    assert not any(argv[1] == "commit" for argv in calls)
    assert not any("--allow-empty" in argv for argv in calls)
    first_fetch = next(index for index, argv in enumerate(calls) if argv[1] == "fetch")
    assert calls.index(commits[0]) > first_fetch
    assert any(argv[1] == "fetch" for argv in calls)
    assert any(argv[1:4] == ["push", str(remote), "HEAD:main"] for argv in calls)
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {moved}" in tip_body
    # The record commit is the whole push: one commit, one path.
    changed = _git(remote, "diff", "--name-only", "main^", "main").stdout.split()
    assert changed == ["assets/.captured-from"]
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == moved
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    _assert_no_temp_index(work)


# --- the workflow-shaped no-op and shallow checkouts --------------------------


def test_workflow_shaped_noop_exits_zero_without_pushing(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The steady state after a capture landed: nothing to do, push nothing.

    The workflows call with ``--capture-base`` set to the checkout tip.
    Once the first media push has landed, main's tip is the publication that
    carries the family's ``.captured-from`` record, the worktree reproduces
    main's frames and nothing new exists: the run is already current and
    must exit 0 without pushing, on this tick and on every tick after it.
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
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert _rev(remote, "main") == tip
    assert not any(argv[1] == "push" for argv in calls)
    assert not any(argv[1] in ("commit", "commit-tree") for argv in calls)
    assert "nothing pushed" in capsys.readouterr().out
    _assert_no_temp_index(work)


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
    # the media commit itself.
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
        record="assets/.captured-from",
        root=shallow,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1:5] == ["fetch", "--unshallow", str(remote), "main"] for argv in calls)
    assert not any(argv[1] == "push" for argv in calls)
    assert _rev(remote, "main") == tip
    assert "nothing pushed" in capsys.readouterr().out
    _assert_no_temp_index(shallow)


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
        record="assets/.captured-from",
        root=shallow,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1:5] == ["fetch", "--unshallow", str(remote), "main"] for argv in calls)
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {tip}" in tip_body
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == tip
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    _assert_no_temp_index(shallow)


def test_a_retry_leaves_exactly_one_record_commit(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    work, remote, writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    # Nothing changed in the worktree, the capture base moved: the run heads
    # for the record commit.
    _git(work, "commit", "--allow-empty", "-m", "docs: the capture base moved")
    moved = _rev(work)
    calls: list[list[str]] = []
    advanced = False
    advanced_to = ""

    def hook(argv: list[str]) -> None:
        nonlocal advanced, advanced_to
        # main moves right after the first fetch, so the first push is
        # rejected and the retry rebuilds the publication on the moved main.
        if not advanced and argv[1:4] == ["fetch", str(remote), "main"]:
            advanced = True
            advanced_to = _advance_remote(writer, "lands during the first push attempt")

    code = push(
        push_url=str(remote),
        message=_message(moved),
        capture_base=moved,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls, hook),
    )

    assert code == 0
    on_top = _git(remote, "log", "--format=%s", f"{advanced_to}..main").stdout.splitlines()
    # The record commit with the media message exists exactly once, despite
    # the retry, and the local checkout's commits never reach main.
    assert on_top == [MEDIA_MESSAGE]
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {moved}" in tip_body
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == moved
    # The retry stacked no second record commit, and the record commit is a
    # real path change.
    assert on_top.count(MEDIA_MESSAGE) == 1
    changed = _git(remote, "diff", "--name-only", "main^", "main").stdout.split()
    assert changed == ["assets/.captured-from"]
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    _assert_no_temp_index(work)


def test_temp_index_is_removed_after_every_outcome(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The throwaway index never survives - no-op, superseded, success or failure."""
    work, remote, writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    index = work / ".git" / "media-push-index"

    # Fast-path no-op: no index is created.
    assert (
        push(
            push_url=str(remote),
            message=_message(base),
            capture_base=base,
            paths=("assets",),
            record="assets/.captured-from",
            root=work,
            runner=_recording_runner([]),
        )
        == 0
    )
    assert not index.exists()

    # A superseded run leaves none: the worktree carries stale bytes.
    _advance_remote(writer, "code moved, frames did not")
    c = _rev(writer)
    _write_assets(work, "stale")
    assert (
        push(
            push_url=str(remote),
            message=_message(c),
            capture_base=c,
            paths=("assets",),
            record="assets/.captured-from",
            root=writer,
            runner=_recording_runner([]),
        )
        == 0
    )
    assert (
        push(
            push_url=str(remote),
            message=_message(base),
            capture_base=base,
            paths=("assets",),
            record="assets/.captured-from",
            root=work,
            runner=_recording_runner([]),
        )
        == 0
    )
    assert "main holds a newer capture" in capsys.readouterr().out
    assert not index.exists()

    # A real publication uses the throwaway index and removes it afterwards.
    _write_assets(work, "v2")
    seen: list[bool] = []

    def hook(argv: list[str]) -> None:
        if len(argv) > 1 and argv[1] == "write-tree":
            seen.append(index.exists())

    assert (
        push(
            push_url=str(remote),
            message=_message(c),
            capture_base=c,
            paths=("assets",),
            record="assets/.captured-from",
            root=work,
            runner=_recording_runner([], hook),
        )
        == 0
    )
    assert seen == [True]
    assert not index.exists()
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "v2\n"
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == c

    # Exhausted retries fail the run and still remove the index.
    _write_assets(work, "v3")

    def keep_moving(argv: list[str]) -> None:
        if argv[1:4] == ["fetch", str(remote), "main"]:
            _advance_remote(writer, "keeps moving")

    assert (
        push(
            push_url=str(remote),
            message=_message(c),
            capture_base=c,
            paths=("assets",),
            record="assets/.captured-from",
            retries=0,
            root=work,
            runner=_recording_runner([], keep_moving),
        )
        == 1
    )
    assert not index.exists()
    capsys.readouterr()


# --- the record file ----------------------------------------------------------


def test_unchanged_newer_capture_blocks_an_older_retry(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The F2 regression: a retried older run cannot overwrite a newer no-op.

    A capture landed at ``A``; main moved and a no-op capture at ``C``
    validated main's bytes and recorded ``C``; then the older run - carrying
    different bytes rendered at ``B`` in its worktree - is retried. The no-op
    changed no asset byte, so only the record can tell the guard that ``C``
    got there first; the retry must bow out and the remote stay unchanged.
    """
    work, remote, writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    # The failed run at B: main moved, its bytes are left in the worktree,
    # the push never landed.
    _advance_remote(writer, "the capture base moved")
    _git(work, "pull", "--ff-only", "origin", "main")
    b = _rev(work)
    _write_assets(work, "v2")
    # The no-op capture at C lands and records C while B's run is down.
    _advance_remote(writer, "code moved, frames did not")
    c = _rev(writer)
    noop_calls: list[list[str]] = []
    assert (
        push(
            push_url=str(remote),
            message=_message(c),
            capture_base=c,
            paths=("assets",),
            record="assets/.captured-from",
            root=writer,
            runner=_recording_runner(noop_calls),
        )
        == 0
    )
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == c
    main_tip = _rev(remote, "main")
    # B is retried.
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(b),
        capture_base=b,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert "main holds a newer capture" in capsys.readouterr().out
    assert not any(argv[1] == "push" for argv in calls)
    assert _rev(remote, "main") == main_tip
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "v1\n"
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == c
    _assert_no_temp_index(work)


def test_steady_state_ticks_push_nothing(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """Two scheduled no-op ticks at the record tip push nothing, twice.

    After a landing capture the record's last touch is main's tip itself, so
    each tick exits at the record fast path - no commit, no push, and main
    never moves. That is the loop-free steady state.
    """
    work, remote, _writer = repos
    base = _rev(work)
    tip = _push_first_capture(work, base)
    # The landing carries the record: main's tip is the record's last touch.
    assert _git(remote, "show", f"{tip}:assets/.captured-from").stdout.strip() == base

    for _tick in range(2):
        calls: list[list[str]] = []

        code = push(
            push_url=str(remote),
            message=_message(tip),
            capture_base=tip,
            paths=("assets",),
            record="assets/.captured-from",
            root=work,
            runner=_recording_runner(calls),
        )

        assert code == 0
        assert _rev(remote, "main") == tip
        assert not any(argv[1] == "push" for argv in calls)
        assert not any(argv[1] in ("commit", "commit-tree") for argv in calls)
        assert "nothing pushed" in capsys.readouterr().out
        _assert_no_temp_index(work)


def test_noop_at_a_new_base_writes_one_record_commit(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A no-op at a new code tip pushes exactly one commit: the record.

    The scheduled run checked out the new tip, regenerated nothing and must
    not push an empty commit: the record file is the whole change, and the
    following tick pushes nothing.
    """
    work, remote, writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    advanced = _advance_remote(writer, "code moved, frames did not")
    _git(work, "pull", "--ff-only", "origin", "main")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(advanced),
        capture_base=advanced,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    record_tip = _rev(remote, "main")
    assert record_tip != advanced
    # The record commit is the whole change: one commit, one path.
    changed = _git(remote, "diff", "--name-only", f"{advanced}..main").stdout.split()
    assert changed == ["assets/.captured-from"]
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == advanced
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {advanced}" in tip_body
    commits = [argv for argv in calls if argv[1] == "commit-tree"]
    assert len(commits) == 1
    assert not any(argv[1] == "commit" for argv in calls)
    first_fetch = next(index for index, argv in enumerate(calls) if argv[1] == "fetch")
    assert calls.index(commits[0]) > first_fetch
    assert not any("--allow-empty" in argv for argv in calls)
    # The following tick pushes nothing.
    second_calls: list[list[str]] = []
    _git(work, "pull", "--ff-only", "origin", "main")

    second = push(
        push_url=str(remote),
        message=_message(_rev(work)),
        capture_base=_rev(work),
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(second_calls),
    )

    assert second == 0
    assert _rev(remote, "main") == record_tip
    assert not any(argv[1] == "push" for argv in second_calls)
    assert "nothing pushed" in capsys.readouterr().out
    _assert_no_temp_index(work)


def test_record_falls_back_to_the_trailer_when_main_has_none(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """Until the first record lands, the trailer log keeps the guard correct.

    Main holds an old-world capture with a ``Captured-from`` trailer and no
    record file anywhere; the guard falls back to the trailer, lets the
    genuinely newer run through, and the landing writes the first record.
    """
    work, remote, _writer = repos
    base = _rev(work)
    _write_assets(work, "v1")
    _git(work, "add", "assets/shots.txt")
    _git(work, "commit", "-m", MEDIA_MESSAGE, "-m", f"Captured-from: {base}")
    _git(work, "push", "origin", "main")
    landing = _rev(work)
    _write_assets(work, "v2")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(landing),
        capture_base=landing,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {landing}" in tip_body
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "v2\n"
    # The first record: main's last validated capture is machine-readable.
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == landing
    _assert_no_temp_index(work)


def test_foreign_capture_base_publishes_instead_of_crashing(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A preview rendered from a feature branch publishes (last-writer-wins).

    The demo-videos publish checkout is ``main`` (depth-1) while a manual
    dispatch renders at ``github.sha``, a feature commit absent from the
    clone. The guard cannot order it against main's record; it must not die
    on merge-base exit 128 - the run publishes and records the foreign sha.
    """
    work, remote, _writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    foreign = "e" * 40
    _write_assets(work, "preview")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(foreign),
        capture_base=foreign,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1] == "push" for argv in calls)
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {foreign}" in tip_body
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == foreign
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "preview\n"
    _assert_no_temp_index(work)


def test_foreign_record_does_not_block_a_later_main_publish(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A later main publication heals a record naming a foreign commit."""
    work, remote, _writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    foreign = "f" * 40
    _write_assets(work, "preview")
    assert (
        push(
            push_url=str(remote),
            message=_message(foreign),
            capture_base=foreign,
            paths=("assets",),
            record="assets/.captured-from",
            root=work,
            runner=_recording_runner([]),
        )
        == 0
    )
    main_tip = _rev(remote, "main")
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == foreign
    _write_assets(work, "v3")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(main_tip),
        capture_base=main_tip,
        paths=("assets",),
        record="assets/.captured-from",
        root=work,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1] == "push" for argv in calls)
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    assert _rev(remote, "main") != main_tip
    tip_body = _git(remote, "log", "-1", "--format=%B", "main").stdout
    assert f"Captured-from: {main_tip}" in tip_body
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == main_tip
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "v3\n"
    _assert_no_temp_index(work)


def test_shallow_publish_with_a_foreign_record_still_succeeds(
    repos: tuple[Path, Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The depth-1 publish clone survives a foreign capture base and record."""
    work, remote, _writer = repos
    base = _rev(work)
    _push_first_capture(work, base)
    foreign = "2" * 40
    _write_assets(work, "preview")
    assert (
        push(
            push_url=str(remote),
            message=_message(foreign),
            capture_base=foreign,
            paths=("assets",),
            record="assets/.captured-from",
            root=work,
            runner=_recording_runner([]),
        )
        == 0
    )
    shallow = work.parent / "shallow"
    # file:// is the point: --depth is ignored on a local-path clone, and
    # the fixture wants the real depth-1 checkout the workflows run on.
    _git(work.parent, "clone", "--depth", "1", f"file://{remote}", str(shallow))
    _configure(shallow)
    main_tip = _rev(remote, "main")
    assets = shallow / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "shots.txt").write_text("after preview\n")
    calls: list[list[str]] = []

    code = push(
        push_url=str(remote),
        message=_message(main_tip),
        capture_base=main_tip,
        paths=("assets",),
        record="assets/.captured-from",
        root=shallow,
        runner=_recording_runner(calls),
    )

    assert code == 0
    assert any(argv[1:5] == ["fetch", "--unshallow", str(remote), "main"] for argv in calls)
    assert any(argv[1] == "push" for argv in calls)
    assert _git(remote, "show", "main:assets/.captured-from").stdout.strip() == main_tip
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "after preview\n"
    assert "media-push: pushed HEAD:main" in capsys.readouterr().out
    _assert_no_temp_index(shallow)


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
            "--record",
            "assets/.captured-from",
            "--paths",
            "assets",
            "--retries",
            "1",
        ]
    )

    assert code == 0
    assert MEDIA_MESSAGE in _git(remote, "log", "-1", "--format=%s", "main").stdout
    assert _git(remote, "show", "main:assets/shots.txt").stdout == "v2\n"
    _assert_no_temp_index(work)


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


def test_cli_refuses_a_record_outside_the_repository(
    repos: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    work, remote, _writer = repos
    monkeypatch.chdir(work)

    for bad in (
        "/abs/record",
        "-leading-dash",
        "../escape",
        "assets/../escape",
        "elsewhere/.captured-from",
        "assets-evil/.captured-from",
    ):
        with pytest.raises(SystemExit):
            media_push.main(
                [
                    "--push-url",
                    str(remote),
                    "--message",
                    "m",
                    "--capture-base",
                    "a" * 40,
                    "--record",
                    bad,
                    "--paths",
                    "assets",
                ]
            )


def test_push_refuses_a_record_outside_the_paths_trees(
    repos: tuple[Path, Path, Path],
) -> None:
    work, remote, _writer = repos
    base = _rev(work)
    calls: list[list[str]] = []

    for bad in (
        "/abs/record",
        "../escape",
        "assets/../escape",
        "elsewhere/.captured-from",
        "assets-evil/.captured-from",
    ):
        with pytest.raises(ValueError):
            push(
                push_url=str(remote),
                message=_message(base),
                capture_base=base,
                paths=("assets",),
                record=bad,
                root=work,
                runner=_recording_runner(calls),
            )
    # Validation runs before any git call.
    assert calls == []
