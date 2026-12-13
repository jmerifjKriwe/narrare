"""Find an open demo-video update PR so a repeated run defers to it.

A repeated run can reproduce a film diff that is already awaiting review, so
opening a second PR adds review work and render minutes. That PR may be stale
after newer UI changes. This module only detects that one exists; it never
updates, closes or force-pushes it. The workflow defers to it, and a human
closes or replaces the old PR when the newer films matter.

The lookup itself is the shared one in `scripts/screenshots_pr.py` (fixed
``gh`` argv, token through the environment, ``owner/name`` validation); this
module binds it to the ``chore/demo-videos-`` branch prefix and keeps the
``pending=<number>|none`` CLI shape the workflow consumes.
"""

from __future__ import annotations

import argparse
import os
from typing import TYPE_CHECKING

from scripts.screenshots_pr import InvalidRepositoryError, pending_pr_for_prefix

if TYPE_CHECKING:
    from collections.abc import Sequence

DEMO_VIDEO_BRANCH_PREFIX = "chore/demo-videos-"
NONE = "pending=none"


def pending_demo_video_pr(repository: str, token: str) -> int | None:
    """The oldest open same-repository ``chore/demo-videos-*`` PR against main.

    Existence only: the PR may be stale and is never updated or closed here.
    """
    return pending_pr_for_prefix(repository, token, DEMO_VIDEO_BRANCH_PREFIX)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report an open demo-video update pull request, if one exists."
    )
    parser.add_argument("--repository", required=True, help="owner/name of the repository")
    parser.add_argument(
        "--token",
        default="",
        help="token for the GitHub query; defaults to $GH_TOKEN, which keeps it out of argv",
    )
    args = parser.parse_args(argv)
    token = args.token or os.environ.get("GH_TOKEN", "")
    if not token:
        parser.error("--token or GH_TOKEN is required")
    try:
        number = pending_demo_video_pr(args.repository, token)
    except InvalidRepositoryError as exc:
        parser.error(str(exc))
    print(NONE if number is None else f"pending={number}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
