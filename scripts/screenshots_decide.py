"""Decide whether a Screenshots push should regenerate the README's images.

The workflow asks one question on every push to ``main``: did a UI-relevant
path change, or did a commit ask for a run explicitly? This module answers it
from git history so the decision is testable without GitHub.

Two details are deliberate, both in the shared core
`scripts/regeneration_decide.py`. Footer scanning uses ``git log --no-merges``:
GitHub writes an editable pull request title into the merge commit's body, and
a title is not a footer the pushed commits' author wrote, so it must not force
or suppress a capture. Changed paths are copied out whole and matched in
process: a ``grep -q`` pipeline closes its producer early, and under
``pipefail`` the producer's SIGPIPE would turn a real UI change into a "no UI
path" answer once the path list outgrows the pipe buffer (#982).

The CLI prints ``run=true|false`` and ``reason=...``; the workflow appends both
lines to ``$GITHUB_OUTPUT``. Manual dispatch and the schedule always run, a
first push treats everything as changed, and the explicit commit footers keep
their precedence: ``Screenshots: regenerate`` wins over everything, ``skip``
suppresses only when no UI path changed.

Push revisions are accepted only as plain 40-character commit ids. GitHub
supplies exactly that; checking before any git call keeps a crafted CLI value
from being read as a git option instead of a revision.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import TYPE_CHECKING

from scripts.regeneration_decide import (
    changed_files,
    commit_messages,
    footer_action,
    validate_range,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

# A path whose change can alter a captured frame. The list is the contract
# the workflow documents in CONTRIBUTING.md. The negative lookaheads drop
# the paths under the web prefixes that provably cannot change a frame:
# test/spec files and test helpers, typecheck-only config, and
# non-English catalogs (capture runs en-US). `vite.config.ts`,
# `package.json` and `postcss.config.mjs` stay triggering: they shape
# the served bundle.
UI_PATH = re.compile(
    r"^(?:web/(?!.*\.(?:test|spec)\.[^/]+$|lib/test/"
    r"|lib/generated/catalogs/(?!en\.ts$)[^/]+\.ts$"
    r"|lib/generated/overlays\.ts$"
    r"|tsconfig(?:\.json|\.tsbuildinfo)$|\.gitignore$"
    r"|public/fonts/[^/]+\.txt$)"
    r"|app/capabilities/[^/]+/web/(?!.*\.(?:test|spec)\.[^/]+$"
    r"|i18n/(?!en\.json$)[^/]+\.json$)"
    r"|i18n/en\.json$"
    r"|scripts/screenshots\.py$|scripts/screenshot_manifest\.py$)"
)

SKIP_REASON = "no UI path changed and no regenerate override; skipping"
_GIT_REQUIRED = "git is required to decide whether to regenerate screenshots"


def decide(event: str, before: str, sha: str, root: Path) -> tuple[bool, str]:
    """Whether this event regenerates the images, and the reason in one line."""
    if event != "push":
        return True, f"{event}: always regenerate"
    if not before or not before.strip("0"):
        return True, "first push: regenerate"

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
        return True, "override: regenerate requested"

    changed = changed_files(before, sha, root, git_required_message=_GIT_REQUIRED)
    if any(UI_PATH.match(path) for path in changed):
        return True, "UI path changed: regenerate"

    if action == "skip":
        return False, "override: skip requested and no UI path changed"
    return False, SKIP_REASON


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
        run, reason = decide(args.event, args.before, args.sha, args.root)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"run={'true' if run else 'false'}")
    print(f"reason={reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
