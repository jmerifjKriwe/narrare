"""Find an open screenshot update PR and its branch for a repeated run.

A repeated run can reproduce a diff that is already awaiting review, so opening
a second PR adds review work and another branch. Discarding the newest
captures would strand frames only a later subset run might recapture, so the
workflow updates the pending PR's branch with the newest captures instead of
deferring to it untouched. This module detects the oldest such PR and names
its head branch; it never updates, closes or force-pushes anything itself.

Only a same-repository PR counts: a fork may use the same branch name without
being the workflow's branch. ``gh`` is invoked with a fixed argv and no shell,
and the token is passed through its environment. The repository is accepted
only as ``owner/name``: GitHub supplies exactly that, and checking before the
call keeps a crafted CLI value from being read as a ``gh`` option. The CLI prints
``pending=<positive number> branch=<head branch>`` or ``pending=none`` for the
workflow; finding a PR is a successful outcome, not a failure. The workflow
treats any other output, including ``pending=0``, as a broken lookup and fails
before creating a branch.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argv gh query, no shell
from dataclasses import dataclass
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


@dataclass(frozen=True)
class PendingPullRequest:
    """An open update PR: its number and the branch the workflow updates."""

    number: int
    head_ref_name: str


def _gh_binary() -> str:
    """Resolve ``gh`` to an absolute path; the workflow runner always has it."""
    resolved = shutil.which("gh")
    if resolved is None:
        raise RuntimeError("gh is required to look up pending screenshot pull requests")
    return resolved


def pending_pr_for_prefix_detailed(
    repository: str, token: str, prefix: str
) -> PendingPullRequest | None:
    """The oldest open same-repository PR with ``prefix`` branches against main.

    The branch travels with the number so the workflow can update that
    PR's branch in place; this lookup itself never updates or closes it.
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
    # Only the workflow's own branches count: <prefix><run id> exactly. A
    # human branch that merely shares the prefix (chore/screenshots-docs)
    # must never be mistaken for a pending update PR.
    branch_pattern = re.compile(re.escape(prefix) + r"[0-9]+")
    pending = [
        PendingPullRequest(
            number=int(str(pull_request["number"])),
            head_ref_name=str(pull_request.get("headRefName", "")),
        )
        for pull_request in pull_requests
        if branch_pattern.fullmatch(str(pull_request.get("headRefName", "")))
        and not pull_request.get("isCrossRepository", False)
    ]
    return min(pending, key=lambda pull_request: pull_request.number) if pending else None


def pending_pr_for_prefix(repository: str, token: str, prefix: str) -> int | None:
    """The number of the oldest open same-repository PR with `prefix` branches."""
    pending = pending_pr_for_prefix_detailed(repository, token, prefix)
    return pending.number if pending is not None else None


def pending_screenshot_pr(repository: str, token: str) -> int | None:
    """The oldest open same-repository ``chore/screenshots-*`` PR against main."""
    return pending_pr_for_prefix(repository, token, SCREENSHOT_BRANCH_PREFIX)


def pending_screenshot_pr_detailed(repository: str, token: str) -> PendingPullRequest | None:
    """The oldest open screenshot update PR, with the branch to update."""
    return pending_pr_for_prefix_detailed(repository, token, SCREENSHOT_BRANCH_PREFIX)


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
        pending = pending_screenshot_pr_detailed(args.repository, token)
    except InvalidRepositoryError as exc:
        parser.error(str(exc))
    print(NONE if pending is None else f"pending={pending.number} branch={pending.head_ref_name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
