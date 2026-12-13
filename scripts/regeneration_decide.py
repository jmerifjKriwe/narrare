"""Shared history reads for the regeneration decide workflows.

Both regeneration workflows ask the same questions of a push before
their own path tables decide anything: which commits an author wrote,
which footer (if any) they carry, which paths changed, and whether the
base revision is a plain full commit id. This module owns those reads
once, so the demo-video and screenshot deciders differ only in their
path tables and selection rules.

Three details are deliberate and mirror what the workflows relied on
when each decider carried its own copy. Footer scanning uses
``git log --no-merges``: GitHub writes an editable pull request title
into a merge commit's body, and a title must not force or suppress a
regeneration. Changed paths are read NUL-separated and consumed whole
in process, so a long path list cannot die of SIGPIPE under
``pipefail``, and rename detection is off (``--no-renames``) so both
sides of a rename reach the selectors: with detection on, only the
destination survives, and a rename across a trigger boundary could
hide the source side's effect. Every externally derived value that
reaches an argv is validated first — revisions as plain commit ids,
the repository as plain ``owner/name``, and the workflow file as a
plain workflow filename — so a crafted value cannot be read as a git
or `gh` option or smuggled into the request path; a malformed
repository or workflow file leaves `before` unchanged, like a
malformed previous run.

``resolve_before`` is the Python form of the widening the demo-videos
workflow used to perform inline: a queued push can be displaced by a newer
one, shrinking its decide range to the surviving push alone, so the
range widens to the last successful run of the same workflow when that
run's commit is an ancestor of the pushed commit. A failed ``gh``
lookup is loud, like the shell step under ``set -e``; a previous run
that is empty, is this push, or is not an ancestor leaves ``before``
unchanged.

The repository root defaults to the current directory, which is how
the workflows call these functions; the deciders pass their ``--root``
explicitly. ``git_required_message`` lets each decider keep the exact
wording its callers have always seen when git is missing.

The ``widen`` subcommand is the workflow entry point: it prints the
resolved ``before`` for one decide step, taking the token from
``$GH_TOKEN`` when none is passed, so both workflows widen through
this one core instead of carrying a shell copy of the lookup.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argv git/gh queries, no shell
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

COMMIT_ID = re.compile(r"[0-9a-fA-F]{40}")
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9_.][A-Za-z0-9_.-]*")
_WORKFLOW_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.(?:yml|yaml)")
_DEFAULT_GIT_REQUIRED = "git is required to decide whether to regenerate"


def footer_action(messages: str, keyword: str) -> str | None:
    """The override requested in ``messages`` for ``keyword``, if any.

    ``keyword`` is the footer name before the colon (``Demo videos`` or
    ``Screenshots``). ``regenerate`` wins over ``skip`` wherever either
    appears in the range, not only in the newest commit, matching the
    precedence both deciders applied to the whole log output.
    """
    prefix = re.escape(keyword)
    if re.search(
        rf"^{prefix}:[ \t]*regenerate[ \t\r]*$",
        messages,
        re.IGNORECASE | re.MULTILINE,
    ):
        return "regenerate"
    if re.search(
        rf"^{prefix}:[ \t]*skip[ \t\r]*$",
        messages,
        re.IGNORECASE | re.MULTILINE,
    ):
        return "skip"
    return None


def validate_range(before: str, sha: str) -> None:
    """Refuse anything but plain 40-character commit ids as revisions.

    Validating at the boundary, before the values reach an argv, keeps
    a leading dash or option text in a revision from becoming a git
    option instead of a ref.
    """
    if not COMMIT_ID.fullmatch(before):
        raise ValueError(f"--before must be a 40-character hex commit id, got {before!r}")
    if not COMMIT_ID.fullmatch(sha):
        raise ValueError(f"--sha must be a 40-character hex commit id, got {sha!r}")


def _git(root: Path, *args: str, git_required_message: str) -> str:
    """Run one git query in ``root`` and return its complete output."""
    executable = shutil.which("git")
    if executable is None:
        raise RuntimeError(git_required_message)
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [executable, *args],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip()
        raise RuntimeError(f"git {' '.join(args)} failed ({completed.returncode}): {detail}")
    return completed.stdout


def commit_messages(
    before: str,
    sha: str,
    root: Path = Path(),
    *,
    git_required_message: str = _DEFAULT_GIT_REQUIRED,
) -> str:
    """The messages of the non-merge commits in ``before..sha``, verbatim."""
    return _git(
        root,
        "log",
        "--no-merges",
        "--format=%B",
        f"{before}..{sha}",
        git_required_message=git_required_message,
    )


def changed_files(
    before: str,
    sha: str,
    root: Path = Path(),
    *,
    git_required_message: str = _DEFAULT_GIT_REQUIRED,
) -> list[str]:
    """The paths changed between ``before`` and ``sha``, in diff order.

    NUL-separated so a filename containing a newline stays one path.
    Rename detection is off: both sides of a rename are reported, so a
    rename across a trigger boundary cannot hide the side that fires.
    """
    changed = _git(
        root,
        "diff",
        "--name-only",
        "--no-renames",
        "-z",
        before,
        sha,
        git_required_message=git_required_message,
    )
    return [path for path in changed.split("\0") if path]


def _gh_binary() -> str:
    """Resolve ``gh`` to an absolute path; the workflow runner always has it."""
    resolved = shutil.which("gh")
    if resolved is None:
        raise RuntimeError("gh is required to look up the last successful workflow run")
    return resolved


def resolve_before(
    before: str,
    sha: str,
    workflow_file: str,
    repository: str,
    token: str,
    root: Path = Path(),
) -> str:
    """``before``, widened to the last successful run of the same workflow.

    Returns the head SHA of the most recent successful run of
    ``workflow_file`` on branch `main` in ``repository`` when it exists,
    differs from ``sha``, and is an ancestor of ``sha``; otherwise
    returns ``before`` unchanged, including when git itself is
    unavailable, matching the shell ``if git merge-base ...`` guard
    this replaces. The branch filter keeps a successful dispatch from a
    feature branch — whose head is no ancestor of a main push — from
    poisoning the widening. ``repository`` and ``workflow_file`` are
    validated as plain `owner/name`` and plain workflow filename
    before either reaches the `gh` argv; a malformed value returns
    ``before`` unchanged without any subprocess call. The token
    travels in ``GH_TOKEN``'s environment, never in argv.
    """
    if not _REPOSITORY.fullmatch(repository) or not _WORKFLOW_FILE.fullmatch(workflow_file):
        return before
    endpoint = (
        f"repos/{repository}/actions/workflows/{workflow_file}/runs"
        "?status=success&branch=main&per_page=1"
    )
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [_gh_binary(), "api", endpoint, "--jq", '.workflow_runs[0].head_sha // ""'],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
        env={**os.environ, "GH_TOKEN": token},
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip()
        raise RuntimeError(f"gh api {endpoint} failed ({completed.returncode}): {detail}")
    previous = completed.stdout.strip()
    if not previous or previous == sha:
        return before
    if not COMMIT_ID.fullmatch(previous) or not COMMIT_ID.fullmatch(sha):
        return before
    executable = shutil.which("git")
    if executable is None:
        return before
    ancestor = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [executable, "merge-base", "--is-ancestor", previous, sha],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
    )
    return previous if ancestor.returncode == 0 else before


def main(argv: Sequence[str] | None = None) -> int:
    """Print the widened ``before`` for a workflow decide step.

    ``widen`` is the entry point both regeneration workflows call in
    place of the shell ``gh api`` lookup the demo-videos workflow used
    to carry inline. The token defaults to ``$GH_TOKEN``, which the
    workflow binds through ``env:``, so it never travels in argv. A
    failed ``gh`` lookup raises, like the shell step under ``set -e``
    did.
    """
    parser = argparse.ArgumentParser(
        description="Shared decision core for the regeneration workflows."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    widen = subparsers.add_parser(
        "widen", help="print before, widened to the last successful workflow run"
    )
    widen.add_argument("--before", required=True, help="the push's previous commit")
    widen.add_argument("--sha", required=True, help="the pushed commit")
    widen.add_argument(
        "--workflow-file",
        required=True,
        help="this workflow's file name, such as screenshots.yml",
    )
    widen.add_argument("--repository", required=True, help="owner/name of the repository")
    widen.add_argument(
        "--token",
        default="",
        help="token for the GitHub query; defaults to $GH_TOKEN, which keeps it out of argv",
    )
    widen.add_argument("--root", type=Path, default=Path(), help="the repository root")
    args = parser.parse_args(argv)
    token = args.token or os.environ.get("GH_TOKEN", "")
    if not token:
        parser.error("--token or GH_TOKEN is required")
    print(
        resolve_before(
            args.before,
            args.sha,
            args.workflow_file,
            args.repository,
            token,
            args.root,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
