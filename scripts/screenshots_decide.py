"""Decide whether a Screenshots push should regenerate the README's images.

The workflow asks one question on every push to ``main``: which shots can the
changed paths alter, or did a commit ask for a run explicitly? This module
answers it from git history so the decision is testable without GitHub, and
it names the affected shots so a surface-only change recaptures its frames
instead of the whole set.

Two details are deliberate, both in the shared core
`scripts/regeneration_decide.py`. Footer scanning uses ``git log --no-merges``:
GitHub writes an editable pull request title into the merge commit's body, and
a title is not a footer the pushed commits' author wrote, so it must not
force or suppress a capture. Changed paths are copied out whole and matched
in process: a ``grep -q`` pipeline closes its producer early, and under
``pipefail`` the producer's SIGPIPE would turn a real UI change into a "no UI
path" answer once the path list outgrows the pipe buffer (#982).

The path table and the per-shot selection live in
scripts.screenshot_manifest: shots_for_paths maps a demonstrably
surface-specific path to its shots, and any other path that can change a
frame selects every shot. The CLI prints run=, reason=, shots= (comma
separated) and shots_json= (a JSON list); the workflow appends all four
lines to ``$GITHUB_OUTPUT`` and hands shots to the capture step. Manual dispatch
and the schedule always run every shot, a first push treats everything as
changed, and the explicit commit footers keep their precedence:
``Screenshots: regenerate`` wins over everything, ``skip`` suppresses only when
no shot was selected and no global path fired. While a screenshot update PR is open, a
subset capture would revert that PR's earlier frames to stale main bytes
when its branch is updated from a newer tree, so a pending PR forces every
shot whenever the push would capture at all. The workflow passes the
`screenshots_pr` lookup's printed shape through `--pending`; anything but
`pending=none` or `pending=<number> branch=chore/screenshots-<run id>`
is refused before any git read.

Push revisions are accepted only as plain 40-character commit ids. GitHub
supplies exactly that; checking before any git call keeps a crafted CLI
value from being read as a git option instead of a revision.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from scripts.regeneration_decide import (
    changed_files,
    commit_messages,
    footer_action,
    validate_range,
)
from scripts.screenshot_manifest import SHOTS, shots_for_paths

if TYPE_CHECKING:
    from collections.abc import Sequence

SKIP_REASON = "no UI path changed and no regenerate override; skipping"
PENDING_REASON = "UI path changed: regenerate all shots (screenshot update PR open)"
_GIT_REQUIRED = "git is required to decide whether to regenerate screenshots"
_PENDING = re.compile(r"pending=[1-9][0-9]* branch=chore/screenshots-[0-9]+")


def pending_open_from_lookup(value: str) -> bool:
    """Whether a ``--pending`` lookup shape reports an open update PR.

    The only valid shapes are the ones ``scripts.screenshots_pr``
    prints: ``pending=none``, or ``pending=<positive number>
    branch=chore/screenshots-<run id>``. Anything else is a broken
    lookup and raises, so it can never be misread as "no PR open" and
    let a subset capture revert the pending branch's frames.
    """
    if value == "pending=none":
        return False
    if not _PENDING.fullmatch(value):
        raise ValueError(
            "--pending must be pending=none or "
            f"pending=<positive number> branch=chore/screenshots-<run id>, got {value!r}"
        )
    return True


def decide(
    event: str,
    before: str,
    sha: str,
    root: Path,
    pending_open: bool = False,
) -> tuple[bool, str, tuple[str, ...]]:
    """Whether this event regenerates images, why, and which shots.

    With ``pending_open``, a push that would capture anything captures
    every shot: updating the pending PR's branch from a subset tree
    would revert its earlier frames to stale main bytes. A push with
    no frame-changing path still skips, leaving the pending branch
    untouched.
    """
    all_shots = tuple(shot.name for shot in SHOTS)
    if event != "push":
        return True, f"{event}: always regenerate", all_shots
    if not before or not before.strip("0"):
        return True, "first push: regenerate", all_shots

    # Validate at the boundary before the values reach argv: a leading dash or
    # option text in a revision would otherwise become a git option, not a ref.
    validate_range(before, sha)

    # A merge commit's body carries GitHub's editable PR title; only commits
    # an author wrote may override the path decision. The shared core scans
    # with --no-merges; the changed paths are NUL-separated there so a
    # filename containing a newline stays one path, and they are read to
    # completion instead of through an early-closing reader.
    commits = commit_messages(before, sha, root, git_required_message=_GIT_REQUIRED)
    action = footer_action(commits, "Screenshots")
    if action == "regenerate":
        return True, "override: regenerate requested", all_shots

    changed = changed_files(before, sha, root, git_required_message=_GIT_REQUIRED)
    selected = shots_for_paths(changed)
    if pending_open and (selected is None or selected):
        return True, PENDING_REASON, all_shots
    if selected is None:
        return True, "UI path changed: regenerate", all_shots
    if selected:
        return True, "UI path changed: regenerate", tuple(selected)

    if action == "skip":
        return False, "override: skip requested and no UI path changed", ()
    return False, SKIP_REASON, ()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Decide whether the Screenshots workflow should regenerate."
    )
    parser.add_argument("--event", required=True, help="the GitHub event name")
    parser.add_argument("--before", required=True, help="the push's previous commit")
    parser.add_argument("--sha", required=True, help="the pushed commit")
    parser.add_argument("--root", type=Path, default=Path(), help="the repository root")
    parser.add_argument(
        "--pending",
        default="pending=none",
        help="the screenshots_pr lookup shape: pending=none or pending=<number> branch=<head>",
    )
    args = parser.parse_args(argv)
    try:
        pending_open = pending_open_from_lookup(args.pending)
        run, reason, shots = decide(
            args.event, args.before, args.sha, args.root, pending_open=pending_open
        )
    except ValueError as exc:
        parser.error(str(exc))
    print(f"run={'true' if run else 'false'}")
    print(f"reason={reason}")
    print(f"shots={','.join(shots)}")
    print(f"shots_json={json.dumps(list(shots))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
