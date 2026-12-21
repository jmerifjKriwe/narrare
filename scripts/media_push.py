"""Commit staged media assets and push them straight to ``main``.

The screenshots and demo-film workflows used to end in a bot pull request,
which cost a manual merge on every run although its payload is generated,
deterministic output with no review value (spec:
docs/superpowers/specs/2026-12-20-media-direct-push-design.md). This module is
the whole publish step those workflows now call. It commits the staged assets
with the caller's message (the workflow only stages), fetches ``main`` from
the push URL (completing the shallow checkout the workflows create first),
refuses to overwrite a newer capture, rebases onto ``main``, reports a
capture main already records, pushes ``HEAD:main`` and, when the push is
rejected because ``main`` moved, repeats fetch through push up to
``--retries`` times, each on a fresh fetch.

Every capture family records its base in a record file (``--record``, a
repository-relative path inside one of the ``--paths`` trees; the workflows
use ``docs/screenshots/.captured-from`` and ``assets/video/.captured-from``).
Its content is the commit id of the family's last validated capture, and
every publication writes it: a landing content commit carries it, and a
capture that reproduced main's bytes at a newer base pushes it as the only
change of its own record commit. The stale guard reads that record - falling
back to the ``Captured-from`` trailer of main's last commit touching the
paths until the first record has landed - and main wins when its recorded
capture is a strict descendant of ours, so the run exits 0 with a stdout
notice instead of publishing older bytes over a newer capture. The record is
what makes a no-op capture visible to the guard: a capture that changes no
byte would otherwise leave nothing behind for a later run to read, and a
retried older run could slip past the trailer log and overwrite the newer
validated state.

The workflows' steady state exits even earlier: nothing was committed,
main's tip is the last commit that touched the record and nothing sits ahead
of it - main already records this capture - so a scheduled no-op pushes
nothing and stays loop-free.

Nothing here forces anything: a rejected push is retried, a conflicting
rebase is aborted and the run fails with exit 1, except a conflict confined
to the record file, which resolves with this run's capture base and
continues; the two exit-0-without-push outcomes print a notice instead. The commit never passes
``--no-verify``: the workflow checkout carries no hooks, and a local
user's hooks are that user's own to run.

git runs as fixed argv lists with no shell. Values that reach an option
position are validated at the boundary - the push URL may not start with a
dash, the capture base must be a 40-character commit id and the record must
be a repository-relative path - so a crafted value cannot be read as a git
option, and the paths travel after ``--``. The push URL must not embed the
token: the workflow passes a plain URL and lets its credential helper supply
the App token, which also keeps secrets out of this module's captured
stderr. ``runner`` is the injection seam the tests use: a recording wrapper
around ``subprocess.run`` observes the git sequence while real git does the
work against throwaway repositories.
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


def _require(runner: Runner, args: Sequence[str], root: Path) -> subprocess.CompletedProcess[str]:
    """Run one git call that must succeed, or raise with its stderr."""
    completed = _run(runner, args, root)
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
    the run is the current one, and the identical-tree step reports it as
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


def push(
    *,
    push_url: str,
    message: str,
    capture_base: str,
    record: str,
    paths: Sequence[str],
    retries: int = 3,
    root: Path = Path(),
    runner: Runner | None = None,
) -> int:
    """Commit, guard, rebase, push; 0 on success or a superseded run, 1 on failure.

    Returns 0 after a push, and 0 with a stdout notice when a newer capture
    on main won, when the run is already current, or when the record already
    names the capture base. Returns 1 when a git call fails, when the rebase
    conflicts on anything but the record file (aborted first), when a
    record-only conflict cannot be resolved and continued (aborted), or when
    the push is still rejected after ``retries`` retries on fresh fetches.
    Raises ``ValueError`` for malformed arguments, before any git call.
    """
    if not COMMIT_ID.fullmatch(capture_base):
        raise ValueError(
            f"--capture-base must be a 40-character hex commit id, got {capture_base!r}"
        )
    if not push_url or push_url.startswith("-"):
        raise ValueError(f"--push-url must be a URL or path, not a git option, got {push_url!r}")
    if not record or record.startswith("-") or Path(record).is_absolute():
        raise ValueError(
            f"--record must be a repository-relative path and not a git option, got {record!r}"
        )
    record_path = Path(record)
    if ".." in record_path.parts:
        raise ValueError(f"--record must not contain '..' path components, got {record!r}")
    normalized = record_path.as_posix()
    if not any(
        normalized == path.rstrip("/") or normalized.startswith(path.rstrip("/") + "/")
        for path in paths
    ):
        raise ValueError(
            f"--record must sit inside one of the --paths trees, got {record!r} for {list(paths)!r}"
        )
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
    retries: int,
    root: Path,
) -> int:
    """The commit-push-retry loop; ``push`` owns validation and error mapping."""
    # Step 1: the workflow only stages; the commit happens here. Nothing
    # staged skips it - guard, rebase and push still run.
    staged = _run(runner, ["diff", "--cached", "--quiet"], root)
    if staged.returncode not in (0, 1):
        raise RuntimeError(
            f"git diff --cached --quiet failed ({staged.returncode}): {_stderr(staged)}"
        )
    committed = False
    if staged.returncode == 1:
        # Every publication records its base: the content commit carries the
        # record file, so the family's last validated capture stays visible
        # to the guard even when the capture reproduced main's bytes.
        _write_record(record, capture_base, root=root)
        _require(runner, ["add", "--", record], root)
        _require(runner, ["commit", "-m", message], root)
        committed = True
    for attempt in range(retries + 1):
        # Step 2: read main from the push URL itself, not from origin; a
        # shallow checkout is completed first.
        _fetch_main(runner, push_url, root)
        # Step 3: the workflow's steady state - nothing was committed, main's
        # tip is the last commit that touched the record and nothing local
        # sits ahead of it: main already records this capture, push nothing.
        if not committed and _record_at_tip(runner, record=record, root=root):
            ahead = _require(runner, ["rev-list", "--count", "FETCH_HEAD..HEAD"], root)
            if (ahead.stdout or "0").strip() == "0":
                print(f"{NOTICE_PREFIX} main already records this capture; nothing pushed")
                return 0
        # Step 4: the stale guard - a newer capture on main wins.
        recorded = _read_record("FETCH_HEAD", record, root=root, runner=runner)
        if recorded is None:
            # Older history has no record file yet: the trailer of main's
            # last commit touching the paths keeps the guard correct until
            # the first record lands.
            recorded = latest_capture("FETCH_HEAD", paths, root=root, runner=runner)
        if is_superseded(capture_base, recorded, root=root, runner=runner):
            print(f"{NOTICE_PREFIX} main holds a newer capture; nothing pushed")
            return 0
        # Step 5: rebase onto fetched main. A conflict confined to the record
        # file resolves with this run's capture base (the other side is a
        # newer record-only commit); any other conflict aborts the rebase and
        # fails the run, never resolved by hand or by force.
        rebased = _run(runner, ["rebase", "FETCH_HEAD"], root)
        if rebased.returncode != 0:
            unmerged = _run(runner, ["diff", "--name-only", "--diff-filter=U"], root)
            conflicts = {
                line.strip() for line in (unmerged.stdout or "").splitlines() if line.strip()
            }
            if unmerged.returncode == 0 and conflicts == {Path(record).as_posix()}:
                _write_record(record, capture_base, root=root)
                added = _run(runner, ["add", "--", record], root)
                continue_env = os.environ.copy()
                continue_env["GIT_EDITOR"] = "true"
                continued = (
                    _run(runner, ["rebase", "--continue"], root, env=continue_env)
                    if added.returncode == 0
                    else None
                )
                if continued is not None and continued.returncode == 0:
                    print(
                        f"{NOTICE_PREFIX} record-only rebase conflict "
                        "resolved with this capture base"
                    )
                else:
                    _run(runner, ["rebase", "--abort"], root)  # best effort: restore the branch
                    detail = _stderr(continued if continued is not None else added)
                    print(
                        f"{NOTICE_PREFIX} record conflict resolution failed; aborted: {detail}",
                        file=sys.stderr,
                    )
                    return 1
            else:
                _run(runner, ["rebase", "--abort"], root)  # best effort: restore the branch
                print(
                    f"{NOTICE_PREFIX} rebase onto fetched main failed; aborted: {_stderr(rebased)}",
                    file=sys.stderr,
                )
                return 1
        # Step 6: when the capture reproduced main's bytes exactly, the
        # record is the whole story - bow out or write it, never push a
        # duplicate tree or an empty commit.
        tree_diff = _run(runner, ["diff", "--quiet", "FETCH_HEAD", "HEAD"], root)
        if tree_diff.returncode not in (0, 1):
            detail = f"git diff --quiet FETCH_HEAD HEAD failed ({tree_diff.returncode})"
            raise RuntimeError(f"{detail}: {_stderr(tree_diff)}")
        if tree_diff.returncode == 0:
            recorded = _read_record("FETCH_HEAD", record, root=root, runner=runner)
            if recorded is not None and recorded.lower() == capture_base.lower():
                print(f"{NOTICE_PREFIX} main already records this capture; nothing pushed")
                return 0
            # The capture base moved but no byte did: the record commit is
            # the whole push - a real path change, never an empty commit.
            _write_record(record, capture_base, root=root)
            _require(runner, ["add", "--", record], root)
            _require(runner, ["commit", "-m", message], root)
        # Step 7: the plain push. A rejection is retried on a fresh fetch and
        # never resolved with force.
        pushed = _run(runner, ["push", push_url, "HEAD:main"], root)
        if pushed.returncode == 0:
            print(f"{NOTICE_PREFIX} pushed HEAD:main")
            return 0
        if attempt < retries:
            print(f"{NOTICE_PREFIX} push rejected; retrying ({attempt + 2} of {retries + 1})")
    print(
        f"{NOTICE_PREFIX} push still rejected after {retries + 1} attempts; giving up",
        file=sys.stderr,
    )
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="scripts.media_push",
        description="Commit staged media assets and push them straight to main.",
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
            retries=args.retries,
        )
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
