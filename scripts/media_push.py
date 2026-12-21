"""Commit staged media assets and push them straight to ``main``.

The screenshots and demo-film workflows used to end in a bot pull request,
which cost a manual merge on every run although its payload is generated,
deterministic output with no review value (spec:
docs/superpowers/specs/2026-12-20-media-direct-push-design.md). This module is
the whole publish step those workflows now call. It commits the staged assets
with the caller's message (the workflow only stages), fetches ``main`` from
the push URL (completing the shallow checkout the workflows create first),
refuses to overwrite a newer capture, rebases onto ``main``, reports a
capture main already records, turns a moved-base no-op capture into a
trailer-advancing empty commit, pushes ``HEAD:main`` and, when the push is
rejected because ``main`` moved, repeats fetch through push up to
``--retries`` times, each on a fresh fetch.

The stale guard reads the ``Captured-from`` trailer of main's last commit
touching the pushed paths. Main wins when its capture base is a strict
descendant of ours — a newer capture run got there first — and the run exits
0 with a stdout notice instead of pushing. An equal trailer is *not*
superseded: the run reaches the identical-tree step, which exits 0 as
"already current", or advances the trailer with ``--allow-empty`` when the
capture base moved but no byte did. The workflows' steady state exits even
earlier: nothing staged, main still at the captured commit and an identical
tree mean the run is already current before the guard runs, so a scheduled
no-op never stacks an empty commit — and a retry never stacks a second one.
(Empty commits change no path, so they
never shadow the last real capture in a later ``git log -- <paths>``; the
comparison point stays the last content capture, the only commit an
overwrite could destroy.)

Nothing here forces anything: a rejected push is retried, a conflicting
rebase is aborted and the run fails with exit 1, and the two
exit-0-without-push outcomes print a notice instead. The commit never passes
``--no-verify``: the workflow checkout carries no hooks, and a local
user's hooks are that user's own to run.

git runs as fixed argv lists with no shell. Values that reach an option
position are validated at the boundary — the push URL may not start with a
dash and the capture base must be a 40-character commit id — so a crafted
value cannot be read as a git option, and the paths travel after ``--``.
The push URL must not embed the token: the workflow passes a plain URL and
lets its credential helper supply the App token, which also keeps secrets
out of this module's captured stderr. ``runner`` is the injection seam the
tests use: a recording wrapper around ``subprocess.run`` observes the git
sequence while real git does the work against throwaway repositories.
"""

from __future__ import annotations

import argparse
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


def _run(runner: Runner, args: Sequence[str], root: Path) -> subprocess.CompletedProcess[str]:
    """One git invocation: fixed argv, captured output, no shell."""
    return runner(
        [_git_binary(), *args],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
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
    such commit carries no trailer. Empty commits touch no path and are
    skipped by the pathspec, so a trailer-advancing empty commit never
    shadows the last real capture.
    """
    args = ["log", "-1", "--format=%B", rev, "--", *paths]
    completed = _require(runner if runner is not None else subprocess.run, args, root)
    return parse_captured_from(completed.stdout)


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
    """
    if latest is None or capture.lower() == latest.lower():
        return False
    run: Runner = runner if runner is not None else subprocess.run
    return _is_ancestor(capture, latest, root=root, runner=run)


def push(
    *,
    push_url: str,
    message: str,
    capture_base: str,
    paths: Sequence[str],
    retries: int = 3,
    root: Path = Path(),
    runner: Runner | None = None,
) -> int:
    """Commit, guard, rebase, push; 0 on success or a superseded run, 1 on failure.

    Returns 0 after a push, and 0 with a stdout notice when a newer capture
    on main won, when the run is already current, or when the trailer is
    already current. Returns 1 when a git call
    fails, when the rebase conflicts (it is aborted first) or when the push
    is still rejected after ``retries`` retries on fresh fetches. Raises
    ``ValueError`` for malformed arguments, before any git call.
    """
    if not COMMIT_ID.fullmatch(capture_base):
        raise ValueError(
            f"--capture-base must be a 40-character hex commit id, got {capture_base!r}"
        )
    if not push_url or push_url.startswith("-"):
        raise ValueError(f"--push-url must be a URL or path, not a git option, got {push_url!r}")
    if retries < 0:
        raise ValueError(f"--retries must be 0 or greater, got {retries}")
    run: Runner = runner if runner is not None else subprocess.run
    try:
        return _push(
            run,
            push_url=push_url,
            message=message,
            capture_base=capture_base,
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


def _already_current(runner: Runner, *, capture_base: str, root: Path) -> bool:
    """True when main is still at the capture base with an identical tree.

    The caller asks only for an unchanged, locally clean checkout: nothing
    sits ahead of ``FETCH_HEAD`` and the two trees agree. The workflows'
    steady state after a landed capture looks exactly like this, and the
    run must report it instead of stacking a trailer-advancing empty
    commit on every scheduled run.
    """
    tip = _require(runner, ["rev-parse", "FETCH_HEAD"], root).stdout.strip()
    if tip.lower() != capture_base.lower():
        return False
    ahead = _require(runner, ["rev-list", "--count", "FETCH_HEAD..HEAD"], root)
    if (ahead.stdout or "0").strip() != "0":
        return False
    identical = _run(runner, ["diff", "--quiet", "FETCH_HEAD", "HEAD"], root)
    if identical.returncode not in (0, 1):
        detail = f"git diff --quiet FETCH_HEAD HEAD failed ({identical.returncode})"
        raise RuntimeError(f"{detail}: {_stderr(identical)}")
    return identical.returncode == 0


def _push(
    runner: Runner,
    *,
    push_url: str,
    message: str,
    capture_base: str,
    paths: Sequence[str],
    retries: int,
    root: Path,
) -> int:
    """The commit-push-retry loop; ``push`` owns validation and error mapping."""
    # Step 1: the workflow only stages; the commit happens here. Nothing
    # staged skips it — guard, rebase and push still run.
    staged = _run(runner, ["diff", "--cached", "--quiet"], root)
    if staged.returncode not in (0, 1):
        raise RuntimeError(
            f"git diff --cached --quiet failed ({staged.returncode}): {_stderr(staged)}"
        )
    committed = False
    if staged.returncode == 1:
        _require(runner, ["commit", "-m", message], root)
        committed = True
    for attempt in range(retries + 1):
        # Step 2: read main from the push URL itself, not from origin; a
        # shallow checkout is completed first.
        _fetch_main(runner, push_url, root)
        # Step 3: the workflow's steady state — main is still at the commit
        # this run captured from, nothing local is ahead of it and the
        # trees agree: already current, push nothing.
        if not committed and _already_current(runner, capture_base=capture_base, root=root):
            print(f"{NOTICE_PREFIX} main already records this capture; nothing pushed")
            return 0
        # Step 4: the stale guard — a newer capture on main wins.
        latest = latest_capture("FETCH_HEAD", paths, root=root, runner=runner)
        if is_superseded(capture_base, latest, root=root, runner=runner):
            print(f"{NOTICE_PREFIX} main holds a newer capture; nothing pushed")
            return 0
        # Step 5: rebase onto fetched main. A conflict aborts the rebase and
        # fails the run; it is never resolved by hand or by force.
        rebased = _run(runner, ["rebase", "FETCH_HEAD"], root)
        if rebased.returncode != 0:
            _run(runner, ["rebase", "--abort"], root)  # best effort: restore the branch
            print(
                f"{NOTICE_PREFIX} rebase onto fetched main failed; aborted: {_stderr(rebased)}",
                file=sys.stderr,
            )
            return 1
        # Step 6: when the capture reproduced main's bytes exactly, advance
        # only the trailer or bow out — never push a duplicate tree.
        tree_diff = _run(runner, ["diff", "--quiet", "FETCH_HEAD", "HEAD"], root)
        if tree_diff.returncode not in (0, 1):
            detail = f"git diff --quiet FETCH_HEAD HEAD failed ({tree_diff.returncode})"
            raise RuntimeError(f"{detail}: {_stderr(tree_diff)}")
        if tree_diff.returncode == 0:
            last = latest_capture("HEAD", paths, root=root, runner=runner)
            if last is not None and last.lower() == capture_base.lower():
                print(f"{NOTICE_PREFIX} main already records this capture; nothing pushed")
                return 0
            if committed:
                counted = _require(runner, ["rev-list", "--count", "FETCH_HEAD..HEAD"], root)
                ahead = int((counted.stdout or "0").strip() or "0")
                if ahead > 1:
                    print(
                        f"{NOTICE_PREFIX} refusing to replace {ahead} unexpected",
                        " local commits with one empty commit",
                        file=sys.stderr,
                    )
                    return 1
                if ahead == 1:
                    # Exactly our own no-op commit sits on main's tip: undo
                    # it and let the empty commit take its place.
                    _require(runner, ["reset", "--soft", "FETCH_HEAD"], root)
            # A retry lands here with the identical empty commit already on
            # HEAD (git stores the message with one trailing newline):
            # committing again would stack one duplicate per rejected push.
            head_body = _require(runner, ["log", "-1", "--format=%B", "HEAD"], root).stdout
            if head_body.rstrip("\n") != message.rstrip("\n"):
                _require(runner, ["commit", "--allow-empty", "-m", message], root)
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
            paths=args.paths,
            retries=args.retries,
        )
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
