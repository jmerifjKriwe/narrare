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
no shot was selected and no global path fired.

Push revisions are accepted only as plain 40-character commit ids. GitHub
supplies exactly that; checking before any git call keeps a crafted CLI
value from being read as a git option instead of a revision.
"""

from __future__ import annotations

import argparse
import json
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
_GIT_REQUIRED = "git is required to decide whether to regenerate screenshots"


def decide(event: str, before: str, sha: str, root: Path) -> tuple[bool, str, tuple[str, ...]]:
    """Whether this event regenerates images, why, and which shots."""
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
    args = parser.parse_args(argv)
    try:
        run, reason, shots = decide(args.event, args.before, args.sha, args.root)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"run={'true' if run else 'false'}")
    print(f"reason={reason}")
    print(f"shots={','.join(shots)}")
    print(f"shots_json={json.dumps(list(shots))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
