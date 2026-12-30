"""Read-only GitHub REST access for evaluation submissions."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, cast
from urllib.parse import quote

import httpx

from .validate import MAX_EXPORT_BYTES

if TYPE_CHECKING:
    from collections.abc import Mapping

API_ROOT = "https://api.github.com"
TIMEOUT_S = 10.0
MAX_OPEN_PAGES = 5
MAX_FILE_PAGES = 5
_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_HTTPS_REMOTE = re.compile(r"^https?://(?:[^@/]+@)?github\.com/([^/]+)/([^/@?#]+?)(?:\.git)?/?$")
_SSH_REMOTE = re.compile(r"^ssh://(?:[^@/]+@)?github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$")
_SCP_REMOTE = re.compile(r"^git@github\.com:([^/]+)/([^/]+?)(?:\.git)?$")


class GitHubError(Exception):
    """GitHub could not answer; the message is safe to display."""


@dataclass(frozen=True)
class OpenPullRequest:
    number: int
    title: str
    author: str
    head_repository: str
    head_sha: str
    submissions: tuple[str, ...]


class GitHubSource(Protocol):
    def clear_cache(self) -> None: ...
    def open_submission_pull_requests(self, report_prefix: str) -> list[OpenPullRequest]: ...
    def file_at(self, repository: str, path: str, ref: str) -> bytes: ...
    def pull_request_for_path(self, path: str) -> int | None: ...
    def close(self) -> None: ...


def github_token(environ: Mapping[str, str] | None = None) -> str | None:
    """Return the operator's GitHub token; never log or embed it."""
    values = environ if environ is not None else os.environ
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = values.get(name, "")
        if value:
            return value
    return None


def parse_github_remote(url: str) -> str | None:
    """Return ``owner/repo`` for a GitHub remote URL, else ``None``."""
    for pattern in (_HTTPS_REMOTE, _SSH_REMOTE, _SCP_REMOTE):
        match = pattern.match(url)
        if match and _REPOSITORY.fullmatch(f"{match[1]}/{match[2]}"):
            return f"{match[1]}/{match[2]}"
    return None


def remote_repository(remotes: Mapping[str, str]) -> str | None:
    """Pick the GitHub repository from the remotes; prefer the ``narrare`` remote."""
    candidates = sorted(
        (name, value) for name, value in remotes.items() if parse_github_remote(value)
    )
    for name, value in candidates:
        if name == "narrare":
            return parse_github_remote(value)
    for _name, value in candidates:
        return parse_github_remote(value)
    return None


def git_remotes() -> dict[str, str]:
    """Read the working tree's fetch remotes; failures yield no remotes."""
    try:
        result = subprocess.run(
            ["git", "remote", "-v"],  # noqa: S607
            check=True,
            capture_output=True,
            text=True,
        )
    except OSError, subprocess.CalledProcessError:
        return {}
    remotes: dict[str, str] = {}
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[2] == "(fetch)":
            remotes[parts[0]] = parts[1]
    return remotes


def detect_repository() -> str | None:
    """Resolve the GitHub repository of this working tree, if any."""
    return remote_repository(git_remotes())


class GitHubClient:
    """A read-only REST client; every call is a GET with no local data attached."""

    def __init__(
        self,
        repository: str,
        *,
        token: str | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout_s: float = TIMEOUT_S,
    ) -> None:
        if not _REPOSITORY.fullmatch(repository):
            raise ValueError("invalid_repository")
        self._repository = repository
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "narrare-ai-eval-dashboard",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._client = httpx.Client(
            base_url=API_ROOT,
            timeout=timeout_s,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            headers=headers,
        )
        self._open_prs: dict[str, list[OpenPullRequest]] = {}
        self._path_prs: dict[str, int | None] = {}
        self._files: dict[tuple[str, str, str], bytes] = {}

    def close(self) -> None:
        self._client.close()

    def clear_cache(self) -> None:
        self._open_prs.clear()
        self._path_prs.clear()
        self._files.clear()

    def _get_json(self, path: str, *, params: dict[str, str] | None = None) -> object:
        try:
            response = self._client.get(path, params=params)
        except httpx.HTTPError:
            raise GitHubError("github unreachable") from None
        _raise_for_status(response)
        try:
            data: object = response.json()
        except ValueError:
            raise GitHubError("github invalid response") from None
        return data

    def open_submission_pull_requests(self, report_prefix: str) -> list[OpenPullRequest]:
        cached = self._open_prs.get(report_prefix)
        if cached is not None:
            return list(cached)
        pattern = re.compile(r"^" + re.escape(report_prefix) + r"/submissions/[^/]+\.json$")
        pulls: list[OpenPullRequest] = []
        page = 1
        while page <= MAX_OPEN_PAGES:
            items = self._get_json(
                f"/repos/{self._repository}/pulls",
                params={"state": "open", "per_page": "100", "page": str(page)},
            )
            if not isinstance(items, list):
                raise GitHubError("github invalid response")
            rows = cast("list[object]", items)
            for item in rows:
                parsed = self._submission_pull(item, pattern, report_prefix)
                if parsed is not None:
                    pulls.append(parsed)
            if len(rows) < 100:
                break
            page += 1
        self._open_prs[report_prefix] = pulls
        return list(pulls)

    def _submission_pull(
        self, item: object, pattern: re.Pattern[str], report_prefix: str
    ) -> OpenPullRequest | None:
        if not isinstance(item, dict):
            return None
        data = cast("dict[str, object]", item)
        number, head, title = data.get("number"), data.get("head"), data.get("title")
        if not isinstance(number, int) or isinstance(number, bool):
            return None
        head_repository, head_sha = "", ""
        if isinstance(head, dict):
            head_row = cast("dict[str, object]", head)
            sha = head_row.get("sha")
            repository_row = head_row.get("repo")
            if isinstance(sha, str):
                head_sha = sha
            if isinstance(repository_row, dict):
                repository_head = cast("dict[str, object]", repository_row)
                repository = repository_head.get("full_name")
                if isinstance(repository, str):
                    head_repository = repository
        user = data.get("user")
        user_row = cast("dict[str, object]", user) if isinstance(user, dict) else None
        login = user_row.get("login") if user_row is not None else None
        author = login if isinstance(login, str) else "ghost"
        submissions: list[str] = []
        page = 1
        while page <= MAX_FILE_PAGES:
            files = self._get_json(
                f"/repos/{self._repository}/pulls/{number}/files",
                params={"per_page": "100", "page": str(page)},
            )
            if not isinstance(files, list):
                raise GitHubError("github invalid response")
            rows = cast("list[object]", files)
            for row in rows:
                entry = cast("dict[str, object]", row) if isinstance(row, dict) else None
                path = entry.get("filename") if entry is not None else None
                status = entry.get("status") if entry is not None else None
                if isinstance(path, str) and status != "removed" and pattern.fullmatch(path):
                    submissions.append(path[len(report_prefix) + 1 :])
            if len(rows) < 100:
                break
            page += 1
        if not submissions:
            return None
        return OpenPullRequest(
            number,
            title if isinstance(title, str) else "",
            author,
            head_repository,
            head_sha,
            tuple(submissions),
        )

    def file_at(self, repository: str, path: str, ref: str) -> bytes:
        """Read a projection from ``ref``; returns at most MAX_EXPORT_BYTES + 1 bytes."""
        key = (repository, path, ref)
        cached = self._files.get(key)
        if cached is not None:
            return cached
        try:
            with self._client.stream(
                "GET",
                f"/repos/{repository}/contents/{quote(path, safe='/')}",
                params={"ref": ref},
                headers={"Accept": "application/vnd.github.raw+json"},
            ) as response:
                _raise_for_status(response)
                data = b""
                for chunk in response.iter_bytes(65536):
                    data += chunk
                    if len(data) > MAX_EXPORT_BYTES:
                        break
        except httpx.HTTPError:
            raise GitHubError("github unreachable") from None
        content = data[: MAX_EXPORT_BYTES + 1]
        self._files[key] = content
        return content

    def pull_request_for_path(self, path: str) -> int | None:
        """Return the pull request that last touched ``path``, if GitHub knows one."""
        if path in self._path_prs:
            return self._path_prs[path]
        try:
            commits = self._get_json(
                f"/repos/{self._repository}/commits",
                params={"path": path, "per_page": "5"},
            )
        except GitHubError as exc:
            if str(exc) == "github status 404":
                self._path_prs[path] = None
                return None
            raise
        if not isinstance(commits, list):
            raise GitHubError("github invalid response")
        history = cast("list[object]", commits)
        number: int | None = None
        for commit in history:
            sha = cast("dict[str, object]", commit).get("sha") if isinstance(commit, dict) else None
            if not isinstance(sha, str):
                continue
            pulls = self._get_json(f"/repos/{self._repository}/commits/{sha}/pulls")
            if not isinstance(pulls, list):
                raise GitHubError("github invalid response")
            for pull in cast("list[object]", pulls):
                value = (
                    cast("dict[str, object]", pull).get("number")
                    if isinstance(pull, dict)
                    else None
                )
                if isinstance(value, int) and not isinstance(value, bool):
                    number = value
                    break
            if number is not None:
                break
        self._path_prs[path] = number
        return number


def _raise_for_status(response: httpx.Response) -> None:
    if response.status_code >= 300:
        raise GitHubError(f"github status {response.status_code}")
