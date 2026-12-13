"""Find an open screenshot update PR so a repeated run defers to it.

A repeated run can reproduce a diff that is already awaiting review, so opening
a second PR adds review work and another branch. That is not guaranteed: a
pending PR may be stale after newer UI changes. This module only detects that
one exists; it never updates, closes or force-pushes it. The workflow defers so
it does not publish a duplicate, and a human closes or replaces the old PR when
the newer captured diff matters.

Only a same-repository PR counts: a fork may use the same branch name without
being the workflow's branch. ``gh`` is invoked with a fixed argv and no shell,
and the token is passed through its environment. The repository is accepted
only as ``owner/name``: GitHub supplies exactly that, and checking before the
call keeps a crafted CLI value from being read as a ``gh`` option. The CLI prints
``pending=<positive number>`` or ``pending=none`` for the workflow; finding a PR
is a successful outcome, not a failure. The workflow treats any other output,
including ``pending=0``, as a broken lookup and fails before creating a branch.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argv gh query, no shell
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

SCREENSHOT_BRANCH_PREFIX = "chore/screenshots-"
BASE_BRANCH = "main"
JSON_FIELDS = "number,headRefName,isCrossRepository"
NONE = "pending=none"
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9_.][A-Za-z0-9_.-]*")


class InvalidRepositoryError(ValueError):
    """The repository argument is not a plain ``owner/name``."""


def _gh_binary() -> str:
    """Resolve ``gh`` to an absolute path; the workflow runner always has it."""
    resolved = shutil.which("gh")
    if resolved is None:
        raise RuntimeError("gh is required to look up pending screenshot pull requests")
    return resolved


def pending_pr_for_prefix(repository: str, token: str, prefix: str) -> int | None:
    """The oldest open same-repository PR with ``prefix`` branches against main.

    Existence only: the PR may be stale and is never updated or closed here.
    """
    if not REPOSITORY.fullmatch(repository):
        raise InvalidRepositoryError(f"--repository must be owner/name, got {repository!r}")
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [
            _gh_binary(),
            "pr",
            "list",
            "--repo",
            repository,
            "--base",
            BASE_BRANCH,
            "--state",
            "open",
            "--limit",
            "100",
            "--json",
            JSON_FIELDS,
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "GH_TOKEN": token},
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip()
        raise RuntimeError(f"gh pr list failed ({completed.returncode}): {detail}")
    pull_requests: list[dict[str, object]] = json.loads(completed.stdout)
    numbers = [
        int(str(pull_request["number"]))
        for pull_request in pull_requests
        if str(pull_request.get("headRefName", "")).startswith(prefix)
        and not pull_request.get("isCrossRepository", False)
    ]
    return min(numbers) if numbers else None


def pending_screenshot_pr(repository: str, token: str) -> int | None:
    """The oldest open same-repository ``chore/screenshots-*`` PR against main."""
    return pending_pr_for_prefix(repository, token, SCREENSHOT_BRANCH_PREFIX)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report an open screenshot update pull request, if one exists."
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
        number = pending_screenshot_pr(args.repository, token)
    except InvalidRepositoryError as exc:
        parser.error(str(exc))
    print(NONE if number is None else f"pending={number}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
