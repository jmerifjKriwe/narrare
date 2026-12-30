"""Tests for the eval review dashboard renderer, server and CLI wiring."""

from __future__ import annotations

import http.client
import json
import socket
import threading
import time
from collections.abc import Iterator
from typing import TYPE_CHECKING, cast
from urllib.parse import urlencode

import httpx
import pytest

from scripts.ai_eval import __main__ as cli
from scripts.ai_eval.dashboard import (
    CSP,
    MAX_FORM_BYTES,
    DashboardConfig,
    DashboardServer,
    create_server,
)
from scripts.ai_eval.dashboard_page import render_detail, render_index
from scripts.ai_eval.github import OpenPullRequest
from scripts.ai_eval.report import REPORTS
from scripts.ai_eval.review import (
    REPORT_PREFIX,
    build_state,
    detail_for,
    initial_form,
    promote,
)
from scripts.tests.test_ai_eval_report import Records
from scripts.tests.test_ai_eval_report import records as records
from scripts.tests.test_ai_eval_review import FakeGitHub
from scripts.tests.test_ai_eval_runner import tree as tree

if TYPE_CHECKING:
    from collections.abc import Iterator

    from scripts.tests.test_ai_eval_report import Records


@pytest.fixture
def running(records: Records) -> Iterator[tuple[str, str, DashboardServer]]:
    records.publish(records.record(), "subject", channel="submissions")
    records.publish(records.record(), "basis", channel="published")
    server = create_server(
        DashboardConfig(root=records.reports, port=0, offline=False),
        token="test-token",
        client=FakeGitHub(),
        datasets_root=records.root,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", server.context.token, server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _local_state(records: Records, *, client: FakeGitHub | None = None):
    return build_state(
        records.reports, client=client, offline=client is None, datasets_root=records.root
    )


def test_index_escapes_untrusted_text_and_shows_banners(records: Records) -> None:
    subject = records.record()
    subject_path = records.publish(subject, "subject", channel="submissions")
    records.publish(subject, "basis", channel="published")
    fake = FakeGitHub(
        path_prs={f"{REPORT_PREFIX}/submissions/subject.public.json": 102},
        open_prs=(
            OpenPullRequest(
                7,
                "<script>alert(1)</script>",
                "m",
                "acme/narrare",
                "abc",
                ("submissions/new.public.json",),
            ),
        ),
        files={
            (
                "acme/narrare",
                f"{REPORT_PREFIX}/submissions/new.public.json",
                "abc",
            ): subject_path.read_bytes()
        },
    )
    state = build_state(records.reports, client=fake, datasets_root=records.root)
    document = render_index(state)
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in document
    assert "<script" not in document.lower()
    assert 'href="/?record=submissions%2Fsubject.public.json"' in document
    assert "PR #102" in document
    assert 'href="/?refresh=1"' in document


def test_detail_valid_local_prefills_promotion_form(records: Records) -> None:
    records.publish(records.record(), "subject", channel="submissions")
    records.publish(records.record(), "basis", channel="published")
    fake = FakeGitHub(
        path_prs={
            f"{REPORT_PREFIX}/submissions/subject.public.json": 102,
            f"{REPORT_PREFIX}/published/basis.public.json": 101,
        }
    )
    state = _local_state(records, client=fake)
    detail = detail_for(state, "submissions/subject.public.json")
    assert detail is not None
    document = render_detail(state, detail, token="tok", form=initial_form(detail))
    assert 'action="/promote"' in document
    assert 'name="token" value="tok"' in document
    assert 'name="record_pull_request" value="102"' in document
    assert "detected" in document
    assert (
        'href="/?record=submissions%2Fsubject.public.json&amp;basis=published%2Fbasis.public.json"'
    ) in document
    assert "<table" in document and "n=" in document
    assert "<script" not in document.lower()


def test_detail_preview_and_invalid_have_no_promotion_form(records: Records) -> None:
    subject = records.record()
    basis_path = records.publish(subject, "basis", channel="published")
    submissions = records.reports / "submissions"
    submissions.mkdir(exist_ok=True)
    (submissions / "broken.public.json").write_text("{")
    fake = FakeGitHub(
        open_prs=(
            OpenPullRequest(7, "T", "m", "acme/narrare", "abc", ("submissions/new.public.json",)),
        ),
        files={
            (
                "acme/narrare",
                f"{REPORT_PREFIX}/submissions/new.public.json",
                "abc",
            ): basis_path.read_bytes()
        },
    )
    state = _local_state(records, client=fake)
    preview = detail_for(state, "submissions/new.public.json")
    assert preview is not None
    invalid = detail_for(state, "submissions/broken.public.json")
    assert invalid is not None
    preview_document = render_detail(
        state, preview, token="t", form={"record": "submissions/new.public.json"}
    )
    assert 'action="/promote"' not in preview_document
    assert "only in an open pull request" in preview_document
    invalid_document = render_detail(
        state, invalid, token="t", form={"record": "submissions/broken.public.json"}
    )
    assert 'action="/promote"' not in invalid_document
    assert "invalid_json" in invalid_document


def test_detail_without_a_record_shows_not_found(records: Records) -> None:
    state = _local_state(records)
    document = render_detail(
        state,
        None,
        token="t",
        form={"record": "submissions/nothing.public.json"},
        errors=("invalid_curated",),
        notice=None,
    )
    assert "not found" in document.lower()
    assert "invalid_curated" in document
    assert 'action="/promote"' not in document


def test_detail_promoted_shows_removal_and_prefill(records: Records) -> None:
    records.publish(records.record(), "subject", channel="submissions")
    records.publish(records.record(), "basis", channel="published")
    promote(
        records.reports,
        datasets_root=records.root,
        record="submissions/subject.public.json",
        level="curated",
        by="Maintainer",
        on="2026-12-29",
        basis_record="published/basis.public.json",
        basis_pull_request=101,
        record_pull_request=102,
    )
    state = _local_state(records)
    detail = detail_for(state, "submissions/subject.public.json")
    assert detail is not None
    document = render_detail(state, detail, token="tok", form=initial_form(detail))
    assert 'action="/remove"' in document
    assert "Remove promotion" in document
    assert 'name="by" value="Maintainer"' in document
    assert 'value="curated" selected' in document
    assert "curated by Maintainer on 2026-12-29" in document


def test_errors_and_notices_are_escaped(records: Records) -> None:
    state = _local_state(records)
    detail = None
    document = render_detail(
        state,
        detail,
        token="t",
        form={"record": "submissions/x.public.json"},
        errors=("<b>bad</b>",),
        notice="<script>x</script>",
    )
    assert "&lt;b&gt;bad&lt;/b&gt;" in document
    assert "&lt;script&gt;x&lt;/script&gt;" in document
    assert "<b>bad</b>" not in document


def test_promote_via_post_updates_manifest_report_and_redirects(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, token, _server = running
    with httpx.Client(base_url=base, trust_env=False) as client:
        response = client.post(
            "/promote",
            data={
                "token": token,
                "record": "submissions/subject.public.json",
                "level": "curated",
                "by": "Maintainer",
                "on": "2026-12-29",
                "basis_record": "published/basis.public.json",
                "basis_pull_request": "101",
                "record_pull_request": "102",
            },
            headers={"Origin": base},
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert response.headers["location"].endswith(
            "?record=submissions%2Fsubject.public.json&saved=1"
        )
        detail = client.get("/?record=submissions%2Fsubject.public.json&saved=1")
        assert detail.status_code == 200
        assert "Promotion saved." in detail.text
    assert json.loads(records.manifest.read_text())[0]["by"] == "Maintainer"
    assert (
        "curated by Maintainer on 2026-12-29; PR #102; basis "
        "`published/basis.public.json` (PR #101)"
    ) in (records.reports / "RESULTS.md").read_text()


def test_invalid_promotion_returns_422_and_keeps_files(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, token, _server = running
    with httpx.Client(base_url=base, trust_env=False) as client:
        response = client.post(
            "/promote",
            data={
                "token": token,
                "record": "submissions/subject.public.json",
                "level": "curated",
                "by": "bad label!",
                "on": "2026-12-29",
                "basis_record": "published/basis.public.json",
                "basis_pull_request": "101",
                "record_pull_request": "102",
            },
            headers={"Origin": base},
        )
    assert response.status_code == 422
    assert "invalid_curated" in response.text
    assert not records.manifest.exists()
    assert not (records.reports / "RESULTS.md").exists()


def test_post_requires_host_origin_token_and_content_type(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, token, _server = running
    host, port_text = base.removeprefix("http://").split(":")
    port = int(port_text)
    form = {
        "token": token,
        "record": "submissions/subject.public.json",
        "level": "curated",
        "by": "Maintainer",
        "on": "2026-12-29",
        "basis_record": "published/basis.public.json",
        "basis_pull_request": "101",
        "record_pull_request": "102",
    }
    body = urlencode(form).encode()
    connection = http.client.HTTPConnection(host, port, timeout=5)
    connection.putrequest("POST", "/promote", skip_host=True)
    connection.putheader("Host", "evil.test")
    connection.putheader("Content-Type", "application/x-www-form-urlencoded")
    connection.putheader("Content-Length", str(len(body)))
    connection.endheaders(body)
    response = connection.getresponse()
    response.read()
    assert response.status == 403
    connection.close()
    with httpx.Client(base_url=base, trust_env=False) as client:
        data = {**form, "token": "wrong"}
        wrong_origin = client.post("/promote", data=form, headers={"Origin": "http://evil.example"})
        wrong_token = client.post("/promote", data=data, headers={"Origin": base})
        json_body = client.post("/promote", content=json.dumps(form), headers={"Origin": base})
        oversized = client.post(
            "/promote",
            content=b"x" * (MAX_FORM_BYTES + 1),
            headers={"Origin": base, "Content-Type": "application/x-www-form-urlencoded"},
        )
        missing = client.post("/promote", data={"token": token}, headers={"Origin": base})
    assert wrong_origin.status_code == 403
    assert wrong_token.status_code == 403
    assert json_body.status_code == 403
    assert oversized.status_code == 413
    assert missing.status_code == 422
    assert "invalid_curated" in missing.text
    assert not records.manifest.exists()


def test_get_detail_prefills_and_unknown_record_is_404(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, _token, server = running
    fake = cast("FakeGitHub", server.context.client)
    fake.path_prs = cast(
        "dict[str, int | None]",
        {
            f"{REPORT_PREFIX}/submissions/subject.public.json": 102,
            f"{REPORT_PREFIX}/published/basis.public.json": 101,
        },
    )
    with httpx.Client(base_url=base, trust_env=False) as client:
        detail = client.get("/?record=submissions%2Fsubject.public.json")
        assert detail.status_code == 200
        assert 'name="record_pull_request" value="102"' in detail.text
        assert (
            "/?record=submissions%2Fsubject.public.json&amp;basis=published%2Fbasis.public.json"
            in detail.text
        )
        unknown = client.get("/?record=submissions%2Fnothing.public.json")
        assert unknown.status_code == 404
        assert 'action="/promote"' not in unknown.text
        index = client.get("/")
        assert index.status_code == 200
        headers = index.headers
    assert headers["Content-Security-Policy"] == CSP
    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "same-origin"
    assert "Access-Control" not in str(headers)


def test_remove_via_post_updates_manifest_and_redirects(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, token, _server = running
    with httpx.Client(base_url=base, trust_env=False) as client:
        promoted = client.post(
            "/promote",
            data={
                "token": token,
                "record": "submissions/subject.public.json",
                "level": "curated",
                "by": "Maintainer",
                "on": "2026-12-29",
                "basis_record": "published/basis.public.json",
                "basis_pull_request": "101",
                "record_pull_request": "102",
            },
            headers={"Origin": base},
            follow_redirects=False,
        )
        assert promoted.status_code == 303
        removed = client.post(
            "/remove",
            data={"token": token, "record": "submissions/subject.public.json"},
            headers={"Origin": base},
            follow_redirects=False,
        )
        assert removed.status_code == 303
        assert removed.headers["location"].endswith(
            "?record=submissions%2Fsubject.public.json&removed=1"
        )
    assert json.loads(records.manifest.read_text()) == []
    assert "curated by Maintainer" not in (records.reports / "RESULTS.md").read_text()


def test_refresh_clears_the_github_cache(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, _token, server = running
    fake = cast("FakeGitHub", server.context.client)
    before = fake.cleared
    with httpx.Client(base_url=base, trust_env=False) as client:
        assert client.get("/?refresh=1").status_code == 200
    assert fake.cleared == before + 1


def test_create_server_refuses_an_invalid_port(records: Records) -> None:
    with pytest.raises(ValueError, match="invalid_arguments"):
        create_server(
            DashboardConfig(root=records.reports, port=70_000, offline=True),
            datasets_root=records.root,
        )


def test_the_cli_dashboard_validates_its_arguments() -> None:
    assert cli.main(["dashboard", "--port", "70000"]) == 2
    arguments = cli._arguments(["dashboard"])  # pyright: ignore[reportPrivateUsage]
    assert arguments.root == REPORTS
    assert arguments.port == 8765
    assert arguments.offline is False
    assert arguments.repo is None


def test_a_failed_post_never_calls_github(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, token, server = running
    fake = cast("FakeGitHub", server.context.client)
    before = fake.github_calls
    with httpx.Client(base_url=base, trust_env=False) as client:
        failed = client.post(
            "/promote",
            data={
                "token": token,
                "record": "submissions/subject.public.json",
                "level": "curated",
                "by": "bad label!",
                "on": "2026-12-29",
                "basis_record": "published/basis.public.json",
                "basis_pull_request": "101",
                "record_pull_request": "102",
            },
            headers={"Origin": base},
        )
        refused = client.post(
            "/remove",
            data={"token": token, "record": "submissions/missing.public.json"},
            headers={"Origin": base},
        )
    assert failed.status_code == 422
    assert refused.status_code == 422
    assert fake.github_calls == before


def test_a_non_ascii_token_is_refused(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, _token, _server = running
    with httpx.Client(base_url=base, trust_env=False) as client:
        response = client.post(
            "/promote",
            data={
                "token": "t\u00f6k\u00e9n",
                "record": "submissions/subject.public.json",
                "level": "curated",
                "by": "Maintainer",
                "on": "2026-12-29",
                "basis_record": "published/basis.public.json",
                "basis_pull_request": "101",
                "record_pull_request": "102",
            },
            headers={"Origin": base},
        )
    assert response.status_code == 403


def test_a_superscript_pr_number_is_refused(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, token, _server = running
    with httpx.Client(base_url=base, trust_env=False) as client:
        response = client.post(
            "/promote",
            data={
                "token": token,
                "record": "submissions/subject.public.json",
                "level": "curated",
                "by": "Maintainer",
                "on": "2026-12-29",
                "basis_record": "published/basis.public.json",
                "basis_pull_request": "\u00b2",
                "record_pull_request": "102",
            },
            headers={"Origin": base},
        )
    assert response.status_code == 422
    assert "invalid_curated" in response.text
    assert not records.manifest.exists()


def test_an_idle_connection_does_not_block_the_server(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, _token, server = running
    server.handler_timeout_s = 1.0
    host, port_text = base.removeprefix("http://").split(":")
    idle = socket.create_connection((host, int(port_text)), timeout=5)
    try:
        time.sleep(1.4)
        with httpx.Client(base_url=base, trust_env=False, timeout=5) as client:
            assert client.get("/").status_code == 200
    finally:
        idle.close()


def test_detail_preview_selection_by_pull_request(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, _token, server = running
    fake = cast("FakeGitHub", server.context.client)
    fake.open_prs = [
        OpenPullRequest(7, "Seven", "m", "acme/narrare", "sha7", ("submissions/new.public.json",)),
        OpenPullRequest(8, "Eight", "m", "acme/narrare", "sha8", ("submissions/new.public.json",)),
    ]
    fake.files = {
        (
            "acme/narrare",
            f"{REPORT_PREFIX}/submissions/new.public.json",
            "sha7",
        ): (records.reports / "published" / "basis.public.json").read_bytes(),
        (
            "acme/narrare",
            f"{REPORT_PREFIX}/submissions/new.public.json",
            "sha8",
        ): (records.reports / "published" / "basis.public.json").read_bytes(),
    }
    with httpx.Client(base_url=base, trust_env=False) as client:
        index = client.get("/?refresh=1")
        assert "/?record=submissions%2Fnew.public.json&amp;pr=7" in index.text
        assert "/?record=submissions%2Fnew.public.json&amp;pr=8" in index.text
        eight = client.get("/?record=submissions%2Fnew.public.json&pr=8")
        assert eight.status_code == 200
        assert "Eight" in eight.text
        assert "Seven" not in eight.text
        missing = client.get("/?record=submissions%2Fnew.public.json&pr=999")
        assert missing.status_code == 404


def test_an_explicit_pr_detail_shows_the_preview_not_the_local_record(
    running: tuple[str, str, DashboardServer], records: Records
) -> None:
    base, _token, server = running
    fake = cast("FakeGitHub", server.context.client)
    fake.open_prs = [
        OpenPullRequest(
            7,
            "Seven",
            "m",
            "acme/narrare",
            "sha7",
            ("submissions/subject.public.json",),
        )
    ]
    fake.files = {
        (
            "acme/narrare",
            f"{REPORT_PREFIX}/submissions/subject.public.json",
            "sha7",
        ): (records.reports / "published" / "basis.public.json").read_bytes()
    }
    with httpx.Client(base_url=base, trust_env=False) as client:
        preview = client.get("/?refresh=1")
        assert preview.status_code == 200
        explicit = client.get("/?record=submissions%2Fsubject.public.json&pr=7")
        assert explicit.status_code == 200
        assert "Seven" in explicit.text
        assert 'action="/promote"' not in explicit.text
        local_view = client.get("/?record=submissions%2Fsubject.public.json")
        assert 'action="/promote"' in local_view.text


def test_a_newly_detected_basis_pr_is_labelled_after_a_promotion(
    records: Records,
) -> None:
    records.publish(records.record(), "subject", channel="submissions")
    records.publish(records.record(), "basis", channel="published")
    records.publish(records.record(), "other", channel="published")
    promote(
        records.reports,
        datasets_root=records.root,
        record="submissions/subject.public.json",
        level="curated",
        by="Maintainer",
        on="2026-12-29",
        basis_record="published/basis.public.json",
        basis_pull_request=101,
        record_pull_request=102,
    )
    fake = FakeGitHub(
        path_prs={
            f"{REPORT_PREFIX}/published/other.public.json": 103,
            f"{REPORT_PREFIX}/published/basis.public.json": 101,
        }
    )
    state = build_state(records.reports, client=fake, datasets_root=records.root)
    detail = detail_for(state, "submissions/subject.public.json")
    assert detail is not None
    changed = render_detail(
        state,
        detail,
        token="tok",
        form=initial_form(detail, basis="published/other.public.json"),
    )
    assert 'name="basis_pull_request" value="103"' in changed
    assert ">detected<" in changed
    saved = render_detail(state, detail, token="tok", form=initial_form(detail))
    assert 'name="basis_pull_request" value="101"' in saved
    assert ">detected<" not in saved
