"""Find an open demo-video update PR so a run can build on it.

A repeated run can reproduce a film diff that is already awaiting review, so
opening a second PR adds review work and render minutes. This module stays a
read-only lookup: it only detects that one exists, never updates, closes or
force-pushes anything. What happens with the number is the publish step's
call, in `.github/workflows/demo-videos.yml`: with none open it opens a fresh
PR; with one open it adopts that PR's branch — fetching it, pushing the
freshly rendered films onto it under an explicit lease, and commenting with
the new run's link. (Until 2026-12-14 the workflow deferred to an open PR and
left it untouched, so a human closed or replaced it when the newer films
mattered.)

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

    Existence only: this lookup never updates, closes or force-pushes the PR.
    It may be stale; the publishing workflow step that consumes the number
    decides what happens — today it adopts the branch and pushes newer films
    onto it.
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
