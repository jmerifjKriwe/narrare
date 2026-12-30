"""Offline GitHub REST client behavior with a mocked transport."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest

from scripts.ai_eval.github import (
    GitHubClient,
    GitHubError,
    github_token,
    parse_github_remote,
    remote_repository,
)
from scripts.ai_eval.validate import MAX_EXPORT_BYTES

if TYPE_CHECKING:
    from collections.abc import Callable

PREFIX = "docs/superpowers/reports/ai-eval"
PR_ITEM: dict[str, object] = {
    "number": 7,
    "title": "T",
    "user": {"login": "m"},
    "head": {"sha": "abc", "repo": {"full_name": "acme/narrare"}},
}


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> GitHubClient:
    return GitHubClient(
        "acme/narrare",
        token="secret-token",
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/acme/narrare.git", "acme/narrare"),
        ("git@github.com:acme/narrare.git", "acme/narrare"),
        ("ssh://git@github.com/acme/narrare", "acme/narrare"),
        ("https://gitlab.com/acme/narrare.git", None),
        ("https://github.com/acme/narrare/tree/main", None),
    ],
)
def test_parse_github_remote(url: str, expected: str | None) -> None:
    assert parse_github_remote(url) == expected


def test_remote_repository_prefers_narrare_and_avoids_origin_assumption() -> None:
    remotes = {
        "upstream": "git@github.com:other/repo.git",
        "narrare": "https://github.com/acme/narrare.git",
    }
    assert remote_repository(remotes) == "acme/narrare"
    assert (
        remote_repository(
            {"zeta": "https://github.com/z/z.git", "alpha": "https://github.com/a/a.git"}
        )
        == "a/a"
    )
    assert remote_repository({}) is None


def test_github_token_prefers_gh_token_then_github_token() -> None:
    assert github_token({"GH_TOKEN": "a", "GITHUB_TOKEN": "b"}) == "a"
    assert github_token({"GH_TOKEN": "", "GITHUB_TOKEN": "b"}) == "b"
    assert github_token({}) is None


def test_a_malformed_repository_is_refused() -> None:
    with pytest.raises(ValueError, match="invalid_repository"):
        GitHubClient("bad name")


def test_open_submission_pull_requests_filters_files() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/files"):
            number = int(request.url.path.rsplit("/", 2)[-2])
            if number == 9:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "filename": f"{PREFIX}/submissions/removed.public.json",
                            "status": "removed",
                        }
                    ],
                )
            return httpx.Response(
                200,
                json=[
                    {"filename": f"{PREFIX}/submissions/ok.public.json", "status": "added"},
                    {
                        "filename": f"{PREFIX}/submissions/removed.public.json",
                        "status": "removed",
                    },
                    {
                        "filename": f"{PREFIX}/submissions/nested/x.public.json",
                        "status": "added",
                    },
                    {"filename": "other/file.json", "status": "added"},
                ],
            )
        return httpx.Response(
            200,
            json=[
                PR_ITEM,
                {"number": 8, "head": {"sha": "d", "repo": None}},
                {"number": 9, "head": {"sha": "e", "repo": {"full_name": "acme/narrare"}}},
            ],
        )

    client = _client(handler)
    try:
        prs = client.open_submission_pull_requests(PREFIX)
    finally:
        client.close()
    assert [(p.number, p.author, p.head_repository, p.head_sha, p.submissions) for p in prs] == [
        (7, "m", "acme/narrare", "abc", ("submissions/ok.public.json",)),
        (8, "ghost", "", "d", ("submissions/ok.public.json",)),
    ]


def test_open_submission_pull_requests_follows_pages() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/files"):
            return httpx.Response(
                200,
                json=[{"filename": f"{PREFIX}/submissions/ok.public.json", "status": "added"}],
            )
        page = int(cast("Any", request.url.params)["page"])
        if page == 1:
            return httpx.Response(200, json=[dict(PR_ITEM, number=n) for n in range(100)])
        return httpx.Response(200, json=[dict(PR_ITEM, number=100)])

    client = _client(handler)
    try:
        prs = client.open_submission_pull_requests(PREFIX)
    finally:
        client.close()
    assert [p.number for p in prs] == [*range(100), 100]


def test_file_at_streams_the_head_repository_and_caps_the_bytes() -> None:
    seen: list[httpx.Request] = []
    payload = b"x" * (MAX_EXPORT_BYTES + 5)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=payload)

    client = _client(handler)
    try:
        data = client.file_at("fork/repo", f"{PREFIX}/submissions/x.public.json", "abc")
    finally:
        client.close()
    assert len(data) == MAX_EXPORT_BYTES + 1
    request = seen[0]
    assert request.url.path == (
        "/repos/fork/repo/contents/docs/superpowers/reports/ai-eval/submissions/x.public.json"
    )
    assert cast("Any", request.url.params)["ref"] == "abc"
    assert request.headers["Accept"] == "application/vnd.github.raw+json"


def test_file_at_refuses_without_leaking_details() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    client = _client(handler)
    try:
        with pytest.raises(GitHubError) as err:
            client.file_at("acme/narrare", f"{PREFIX}/submissions/x.public.json", "abc")
    finally:
        client.close()
    assert str(err.value) == "github status 404"
    assert "secret-token" not in str(err.value)
    assert "x.public.json" not in str(err.value)


def test_a_transport_failure_is_sanitized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    client = _client(handler)
    try:
        with pytest.raises(GitHubError, match="github unreachable"):
            client.open_submission_pull_requests(PREFIX)
    finally:
        client.close()


def test_pull_request_for_path_resolves_and_caches() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/pulls"):
            return httpx.Response(200, json=[{"number": 12}])
        return httpx.Response(200, json=[{"sha": "s1"}])

    client = _client(handler)
    try:
        assert client.pull_request_for_path(f"{PREFIX}/submissions/x.public.json") == 12
        calls = len(seen)
        assert client.pull_request_for_path(f"{PREFIX}/submissions/x.public.json") == 12
        assert len(seen) == calls
    finally:
        client.close()


def test_pull_request_for_path_returns_none_without_history() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    client = _client(handler)
    try:
        assert client.pull_request_for_path(f"{PREFIX}/submissions/x.public.json") is None
    finally:
        client.close()


def test_file_at_caches_by_repository_path_and_ref() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    client = _client(handler)
    try:
        path = f"{PREFIX}/submissions/x.public.json"
        assert client.file_at("acme/narrare", path, "abc") == b"{}"
        assert client.file_at("acme/narrare", path, "abc") == b"{}"
        assert len(seen) == 1
        assert client.file_at("acme/narrare", path, "def") == b"{}"
        assert len(seen) == 2
        client.clear_cache()
        assert client.file_at("acme/narrare", path, "abc") == b"{}"
        assert len(seen) == 3
    finally:
        client.close()
