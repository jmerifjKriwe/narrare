"""Publish the capture's output straight to ``main``, on top of fetched main.

The screenshots and demo-film workflows used to end in a bot pull request,
which cost a manual merge on every run although its payload is generated,
deterministic output with no review value (spec:
docs/superpowers/specs/2026-12-20-media-direct-push-design.md). This module is
the whole publish step those workflows now call. The capture has already left
its output in the worktree; this module fetches ``main`` from the push URL
(completing the shallow checkout the workflows create first), refuses to
overwrite a newer capture, builds the publication on top of fetched ``main``,
pushes ``HEAD:main`` and, when the push is rejected because ``main`` moved,
repeats fetch through push up to ``--retries`` times, each on a fresh fetch.

The publication is built, not rebased. It stages exactly what this capture
owns - the worktree's changes and deletions under the family paths, the
brand-new files, the frames the caller asserts with ``--assert`` (a partial
capture's selected frames, staged whether or not their bytes differ from the
checkout) and the record - and leaves fetched main's bytes for everything
else in place: an unselected frame keeps main's version even when the run's
older checkout holds a stale byte for it, and main-side files the capture
never had are left alone. Two races shaped this. Committing only what
differed from its own checkout used to lose a frame whenever a concurrent
publication had already landed a different byte for a path this run's capture
reproduced unchanged - the stale byte stayed on main while the record claimed
this capture - and replacing the whole family instead used to revert the
frames a queued earlier publication had landed fresher bytes for, because a
partial capture's unselected worktree frames are its checkout's old bytes.
Asserting the capture's own selection closes both, and a rebase - with its
conflicts - does not exist at all.

Every capture family records its base in a record file (``--record``, a
repository-relative path inside one of the ``--paths`` trees; the workflows
use ``docs/screenshots/.captured-from`` and ``assets/video/.captured-from``).
Its content is the commit id of the family's last validated capture, and every
publication writes it, so a capture that changed no byte still leaves a real
path change behind. The stale guard reads that record - falling back to the
``Captured-from`` trailer of main's last commit touching the paths until the
first record has landed - and main wins when its recorded capture is a strict
descendant of ours, so the run exits 0 with a stdout notice instead of
publishing older bytes over a newer capture. The record is what makes a no-op
capture visible to the guard: a capture that changes no byte would otherwise
leave nothing behind for a later run to read, and a retried older run could
slip past the trailer log and overwrite the newer validated state.

The workflows' steady state exits even earlier: the worktree reproduces main's
bytes for the family, the capture added no file, main's tip is the last commit
that touched the record, and the capture base sits on main's side of the
comparison - main already records this capture - so a scheduled no-op pushes
nothing and stays loop-free. A capture base ahead of fetched main is not
recorded there and publishes its record commit instead.

Nothing here forces anything: a rejected push is retried, and the run fails
with exit 1 only when every attempt is rejected; the exit-0-without-push
outcomes print a notice instead. The commit never passes ``--no-verify``:
the workflow checkout carries no hooks, and a local user's hooks are that
user's own to run.

git runs as fixed argv lists with no shell. Values that reach an option
position are validated at the boundary - the push URL may not start with a
dash, the capture base must be a 40-character commit id and the record must
be a repository-relative path - so a crafted value cannot be read as a git
option, and the paths travel after ``--``. The publication is assembled in a
throwaway index (``.git/media-push-index``, removed after every outcome), so
the checkout's own index is never staged into. The push URL must not embed the
token: the workflow passes a plain URL and lets its credential helper supply
the App token, which also keeps secrets out of this module's captured stderr.
``runner`` is the injection seam the tests use: a recording wrapper around
``subprocess.run`` observes the git sequence while real git does the work
against throwaway repositories.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argv git invocations, no shell
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

Runner = Callable[..., subprocess.CompletedProcess[str]]

COMMIT_ID = re.compile(r"[0-9a-f]{40}", re.IGNORECASE)
CAPTURED_FROM = re.compile(
    r"^captured-from:[ \t]*([0-9a-f]{40})[ \t]*$", re.IGNORECASE | re.MULTILINE
)

GIT_REQUIRED = "git is required to push generated media assets"
NOTICE_PREFIX = "media-push:"
INDEX_NAME = "media-push-index"


def _git_binary() -> str:
    """Resolve ``git`` to an absolute path; the runners always have it."""
    resolved = shutil.which("git")
    if resolved is None:
        raise RuntimeError(GIT_REQUIRED)
    return resolved


def _stderr(completed: subprocess.CompletedProcess[str]) -> str:
    """The command's stderr for error messages, or its exit code when empty."""
    text = (completed.stderr or "").strip()
    return text or f"exit code {completed.returncode}"


def _run(
    runner: Runner, args: Sequence[str], root: Path, *, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """One git invocation: fixed argv, captured output, no shell."""
    kwargs: dict[str, object] = {}
    if env is not None:
        kwargs["env"] = env
    return runner(
        [_git_binary(), *args],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
        **kwargs,
    )


def _require(
    runner: Runner, args: Sequence[str], root: Path, *, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run one git call that must succeed, or raise with its stderr."""
    completed = _run(runner, args, root, env=env)
    if completed.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed ({completed.returncode}): {_stderr(completed)}"
        )
    return completed


def parse_captured_from(message: str) -> str | None:
    """The ``Captured-from`` trailer's commit id in ``message``, or None.

    The workflows pass the trailer inside their single ``--message``; it is
    matched case-insensitively on its own line and the first occurrence wins.
    """
    match = CAPTURED_FROM.search(message)
    return match.group(1) if match else None


def latest_capture(
    rev: str,
    paths: Sequence[str],
    *,
    root: Path = Path(),
    runner: Runner | None = None,
) -> str | None:
    """The ``Captured-from`` trailer of the last commit on ``rev`` touching ``paths``.

    None when no commit under ``rev`` touches the paths, or when the last
    such commit carries no trailer. The stale guard reads the record file
    first and uses this trailer as its fallback while main's history has no
    record yet.
    """
    args = ["log", "-1", "--format=%B", rev, "--", *paths]
    completed = _require(runner if runner is not None else subprocess.run, args, root)
    return parse_captured_from(completed.stdout)


def _is_known_commit(commit: str, *, root: Path, runner: Runner) -> bool:
    """True when ``commit`` names a commit object present in the local clone."""
    completed = _run(runner, ["cat-file", "-e", f"{commit}^{{commit}}"], root)
    return completed.returncode == 0


def _is_ancestor(older: str, newer: str, *, root: Path, runner: Runner) -> bool:
    completed = _run(runner, ["merge-base", "--is-ancestor", older, newer], root)
    if completed.returncode == 0:
        return True
    if completed.returncode == 1:
        return False
    detail = f"git merge-base --is-ancestor {older} {newer} failed ({completed.returncode})"
    raise RuntimeError(f"{detail}: {_stderr(completed)}")


def is_superseded(
    capture: str,
    latest: str | None,
    *,
    root: Path = Path(),
    runner: Runner | None = None,
) -> bool:
    """True when main's last capture is newer than ``capture``.

    A newer capture on main wins (spec): main's capture base ``latest`` is
    a strict descendant of ours, so pushing would overwrite a fresher set of
    assets and the run must bow out. An equal trailer is not superseded —
    the run is the current one, and the publication step reports it as
    such. Without a trailer on main there is nothing to lose.

    Both ids must be commit objects present in the clone to be ordered.
    When either is unknown — a feature-branch preview whose capture base
    is absent from the main publish clone, or a record naming such a
    foreign commit — the guard returns False and the run publishes
    (last-writer-wins among manual previews): an unresolvable capture base
    cannot be an ancestor of main's record, and an unresolvable record
    cannot be shown to be newer; the next main publication rewrites the
    record with a main commit and self-heals.
    """
    if latest is None or capture.lower() == latest.lower():
        return False
    run: Runner = runner if runner is not None else subprocess.run
    if not _is_known_commit(capture, root=root, runner=run):
        return False
    if not _is_known_commit(latest, root=root, runner=run):
        return False
    return _is_ancestor(capture, latest, root=root, runner=run)


def _read_record(rev: str, record: str, *, root: Path, runner: Runner) -> str | None:
    """The record file's content on ``rev``, stripped; None when it is absent.

    A missing file means history older than the record: the caller falls
    back to the ``Captured-from`` trailer so the first run after the record
    exists still guards correctly.
    """
    completed = _run(runner, ["show", f"{rev}:{record}"], root)
    if completed.returncode != 0:
        return None
    return (completed.stdout or "").strip() or None


def _write_record(record: str, capture_base: str, *, root: Path) -> None:
    """Write the record file: the capture base commit id plus one newline."""
    path = root / record
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{capture_base}\n", encoding="utf-8")


def _record_at_tip(runner: Runner, *, record: str, root: Path) -> bool:
    """True when main's tip is the last commit that touched the record file.

    An empty stdout means no commit under ``rev`` touched the record yet -
    no fast path until the first record has landed.
    """
    tip = _require(runner, ["rev-parse", "FETCH_HEAD"], root).stdout.strip()
    last = _require(
        runner, ["log", "-1", "--format=%H", "FETCH_HEAD", "--", record], root
    ).stdout.strip()
    return bool(last) and last.lower() == tip.lower()


def _recorded_on_main(capture: str, *, root: Path, runner: Runner) -> bool:
    """True when ``capture`` is a commit on fetched main's side of the comparison.

    A capture base ahead of fetched main - the checkout is newer than main -
    cannot already be recorded there, so the steady state must not bow out:
    the run publishes the record instead. A foreign base (a feature-branch
    preview) is equally unrecorded and takes the build path.
    """
    if not _is_known_commit(capture, root=root, runner=runner):
        return False
    return _is_ancestor(capture, "FETCH_HEAD", root=root, runner=runner)


def _checkout_files(runner: Runner, paths: Sequence[str], root: Path) -> set[str]:
    """Every path the checkout's ``HEAD`` tracks under ``paths``.

    ``-z`` and a split on NUL keep a filename with an odd character intact.
    """
    listed = _require(runner, ["ls-tree", "-r", "--name-only", "-z", "HEAD", "--", *paths], root)
    return {name for name in (listed.stdout or "").split("\0") if name}


def _worktree_files(paths: Sequence[str], root: Path) -> set[str]:
    """Every file the worktree holds under ``paths``; a path may be a file or a directory."""
    files: set[str] = set()
    for path in paths:
        candidate = root / path
        if candidate.is_file():
            files.add(Path(path).as_posix())
        elif candidate.is_dir():
            for entry in candidate.rglob("*"):
                if entry.is_file():
                    files.add(entry.relative_to(root).as_posix())
    return files


def _drop_index(index: Path) -> None:
    """Remove the throwaway index; absent is the steady state."""
    index.unlink(missing_ok=True)


def _worktree_changes(runner: Runner, paths: Sequence[str], root: Path) -> set[str]:
    """Paths under ``paths`` whose worktree bytes differ from the checkout.

    ``git diff --name-only`` lists modifications and deletions; untracked
    files are invisible to it, and ``_worktree_files`` minus
    ``_checkout_files`` supplies those. ``-z`` and a split on NUL keep a
    filename with an odd character intact.
    """
    listed = _require(runner, ["diff", "--name-only", "-z", "HEAD", "--", *paths], root)
    return {name for name in (listed.stdout or "").split("\0") if name}


def _capture_assert_set(
    runner: Runner,
    *,
    root: Path,
    record: str,
    paths: Sequence[str],
    asserts: Sequence[str],
) -> set[str]:
    """What this capture owns, computed against the untouched checkout.

    The union of the worktree's changes under the paths (modifications and
    deletions against ``HEAD``), the brand-new untracked files under the
    paths, the caller's ``--assert`` selection and the record. A retry must
    not recompute this: the publication's ``reset --hard`` has moved HEAD
    onto the publication commit by then, and a diff against that would find
    nothing left to assert.
    """
    return (
        _worktree_changes(runner, paths, root)
        | (_worktree_files(paths, root) - _checkout_files(runner, paths, root))
        | set(asserts)
        | {record}
    )


def _publication_tree(
    runner: Runner,
    *,
    root: Path,
    record: str,
    capture_base: str,
    capture_set: set[str],
    asserts: Sequence[str],
    index: Path,
) -> str:
    """Write the record, stage the capture's assert set, return its tree.

    The publication asserts exactly what this capture owns - the files it
    changed or removed plus its selected frames, whether or not their bytes
    differ from the checkout - and leaves fetched main's versions of
    everything else in place. The index starts as fetched main's tree, so a
    path outside the assert set keeps main's bytes: an unselected frame, a
    main-only file. Each name of the set (``capture_set`` plus the caller's
    ``asserts``) is staged from the worktree; a name the worktree lost is
    dropped from the index - a deletion the capture made - and an explicitly
    asserted name must exist: ``update-index --add`` on a file missing from
    the worktree fails the run instead of silently removing main's file.
    """
    _write_record(record, capture_base, root=root)
    assert_set = capture_set | set(asserts)
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = str(index)
    env["GIT_WORK_TREE"] = str(root)
    _require(runner, ["read-tree", "FETCH_HEAD"], root, env=env)
    for name in sorted(assert_set):
        if name not in asserts and not (root / name).is_file():
            # A deletion the capture made: the file is gone from the
            # worktree, so the index loses it too.
            _require(runner, ["update-index", "--force-remove", "--", name], root, env=env)
            continue
        _require(runner, ["update-index", "--add", "--", name], root, env=env)
    return _require(runner, ["write-tree"], root, env=env).stdout.strip()


def _checked_path(value: str, flag: str, trees: Sequence[str]) -> str:
    """Validate one repository-relative path option; return its posix form.

    A path option must not be empty, start with a dash (which git would read
    as an option), be absolute or escape through ``..``, and it must sit
    inside one of the ``--paths`` trees - equal to the tree or under
    ``tree/`` - so a crafted value can neither become a git option nor stage
    a file outside the family.
    """
    if not value or value.startswith("-") or Path(value).is_absolute():
        raise ValueError(
            f"{flag} must be a repository-relative path and not a git option, got {value!r}"
        )
    if ".." in Path(value).parts:
        raise ValueError(f"{flag} must not contain '..' path components, got {value!r}")
    normalized = Path(value).as_posix()
    if not any(
        normalized == tree.rstrip("/") or normalized.startswith(tree.rstrip("/") + "/")
        for tree in trees
    ):
        raise ValueError(
            f"{flag} must sit inside one of the --paths trees, got {value!r} for {list(trees)!r}"
        )
    return normalized


def push(
    *,
    push_url: str,
    message: str,
    capture_base: str,
    record: str,
    paths: Sequence[str],
    assert_paths: Sequence[str] = (),
    retries: int = 3,
    root: Path = Path(),
    runner: Runner | None = None,
) -> int:
    """Fetch, guard, build the publication, push; 0 on success or a bow-out, 1 on failure.

    Returns 0 after a push, and 0 with a stdout notice when a newer capture
    on main won or when main already records this capture. Returns 1 when a
    git call fails or when the push is still rejected after ``retries``
    retries on fresh fetches. Raises ``ValueError`` for malformed arguments,
    before any git call. ``assert_paths`` names the files this capture owns
    beyond its worktree diff - a partial capture's selected frames, staged
    whether or not their bytes differ from the checkout - and is validated
    like ``record``.
    """
    if not COMMIT_ID.fullmatch(capture_base):
        raise ValueError(
            f"--capture-base must be a 40-character hex commit id, got {capture_base!r}"
        )
    if not push_url or push_url.startswith("-"):
        raise ValueError(f"--push-url must be a URL or path, not a git option, got {push_url!r}")
    record = _checked_path(record, "--record", paths)
    assert_set = sorted({_checked_path(value, "--assert", paths) for value in assert_paths})
    if retries < 0:
        raise ValueError(f"--retries must be 0 or greater, got {retries}")
    run: Runner = runner if runner is not None else subprocess.run
    try:
        return _push(
            run,
            push_url=push_url,
            message=message,
            capture_base=capture_base,
            record=record,
            paths=paths,
            assert_paths=assert_set,
            retries=retries,
            root=root,
        )
    except RuntimeError as error:
        print(f"{NOTICE_PREFIX} {error}", file=sys.stderr)
        return 1


def _fetch_main(runner: Runner, push_url: str, root: Path) -> None:
    """Fetch ``main`` from the push URL, completing a shallow checkout first.

    The workflows check out without ``fetch-depth``, so the repository can
    be a depth-1 clone whose history lacks the commits the stale guard
    compares — ``merge-base --is-ancestor`` would fail with exit 128 on
    the first steady-state run after a capture landed. ``--unshallow``
    completes the history once; a complete clone keeps the plain fetch.
    """
    shallow = _require(runner, ["rev-parse", "--is-shallow-repository"], root)
    if (shallow.stdout or "").strip() == "true":
        _require(runner, ["fetch", "--unshallow", push_url, "main"], root)
        return
    _require(runner, ["fetch", push_url, "main"], root)


def _push(
    runner: Runner,
    *,
    push_url: str,
    message: str,
    capture_base: str,
    record: str,
    paths: Sequence[str],
    assert_paths: Sequence[str],
    retries: int,
    root: Path,
) -> int:
    """The fetch-guard-build-push loop; ``push`` owns validation and error mapping."""
    index = root / ".git" / INDEX_NAME
    capture_set: set[str] | None = None
    try:
        for attempt in range(retries + 1):
            # Step 1: read main from the push URL itself, not from origin; a
            # shallow checkout is completed first.
            _fetch_main(runner, push_url, root)
            # Step 2: the workflow's steady state - the worktree reproduces
            # main's bytes for the family, the capture added no file, main's
            # tip is the last commit that touched the record, and the capture
            # base sits on main's side of it: main already records this
            # capture, push nothing. A brand-new frame is untracked and
            # invisible to `git diff`, so the worktree's family files must all
            # sit inside the checkout's.
            diff = _run(runner, ["diff", "--quiet", "FETCH_HEAD", "--", *paths], root)
            if diff.returncode not in (0, 1):
                detail = f"git diff --quiet FETCH_HEAD failed ({diff.returncode})"
                raise RuntimeError(f"{detail}: {_stderr(diff)}")
            recorded = _read_record("FETCH_HEAD", record, root=root, runner=runner)
            if recorded is None:
                # Older history has no record file yet: the trailer of main's
                # last commit touching the paths keeps the guard correct until
                # the first record lands.
                recorded = latest_capture("FETCH_HEAD", paths, root=root, runner=runner)
            if (
                diff.returncode == 0
                and _recorded_on_main(capture_base, root=root, runner=runner)
                and _worktree_files(paths, root) <= _checkout_files(runner, paths, root)
                and _record_at_tip(runner, record=record, root=root)
            ):
                print(f"{NOTICE_PREFIX} main already records this capture; nothing pushed")
                return 0
            # Step 3: the stale guard - a newer capture on main wins.
            if is_superseded(capture_base, recorded, root=root, runner=runner):
                print(f"{NOTICE_PREFIX} main holds a newer capture; nothing pushed")
                return 0
            # Step 4: build the publication on fetched main - the capture's
            # assert set, the record included - and commit it there. The
            # detached checkout follows; the push stays plain.
            _drop_index(index)
            if capture_set is None:
                # Computed once, from the untouched capture checkout: step
                # 4's reset --hard moves HEAD onto the publication commit,
                # so a retry recomputing against HEAD would find nothing
                # left to assert and silently bow out while main still
                # lacks the capture.
                capture_set = _capture_assert_set(
                    runner, root=root, record=record, paths=paths, asserts=assert_paths
                )
            tree = _publication_tree(
                runner,
                root=root,
                record=record,
                capture_base=capture_base,
                capture_set=capture_set,
                asserts=assert_paths,
                index=index,
            )
            head_tree = _require(runner, ["rev-parse", "FETCH_HEAD^{tree}"], root).stdout.strip()
            if tree.lower() == head_tree.lower():
                print(f"{NOTICE_PREFIX} main already records this capture; nothing pushed")
                return 0
            commit = _require(
                runner, ["commit-tree", tree, "-p", "FETCH_HEAD", "-m", message], root
            ).stdout.strip()
            _require(runner, ["reset", "--hard", commit], root)
            # Step 5: the plain push. A rejection is retried on a fresh fetch
            # and never resolved with force.
            pushed = _run(runner, ["push", push_url, "HEAD:main"], root)
            if pushed.returncode == 0:
                print(f"{NOTICE_PREFIX} pushed HEAD:main")
                return 0
            if attempt < retries:
                print(f"{NOTICE_PREFIX} push rejected; retrying ({attempt + 2} of {retries + 1})")
    finally:
        _drop_index(index)
    print(
        f"{NOTICE_PREFIX} push still rejected after {retries + 1} attempts; giving up",
        file=sys.stderr,
    )
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="scripts.media_push",
        description="Publish the capture's output straight to main.",
    )
    parser.add_argument(
        "--push-url",
        required=True,
        help="URL or path to fetch main from and push to (token comes from the credential helper)",
    )
    parser.add_argument(
        "--message", required=True, help="commit message, including the Captured-from trailer"
    )
    parser.add_argument(
        "--capture-base",
        required=True,
        help="the 40-character commit id the capture started from",
    )
    parser.add_argument(
        "--record",
        required=True,
        help=(
            "repository-relative record file inside one of the --paths trees; "
            "its content is the capture base of the family's last validated capture"
        ),
    )
    parser.add_argument(
        "--paths",
        action="append",
        required=True,
        metavar="PATH",
        help="path the capture owns; repeat for more",
    )
    parser.add_argument(
        "--assert",
        action="append",
        dest="assert_paths",
        default=[],
        metavar="PATH",
        help=(
            "repository-relative file this capture asserts, inside one of the --paths "
            "trees; repeat for more (a partial capture passes its selected frames, staged "
            "whether or not their bytes differ from the checkout)"
        ),
    )
    parser.add_argument(
        "--retries", type=int, default=3, help="retries after the first push attempt (default: 3)"
    )
    args = parser.parse_args(argv)
    try:
        return push(
            push_url=args.push_url,
            message=args.message,
            capture_base=args.capture_base,
            record=args.record,
            paths=args.paths,
            assert_paths=args.assert_paths,
            retries=args.retries,
        )
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
