"""Renderer tests for the eval review dashboard."""

from __future__ import annotations

from typing import TYPE_CHECKING

from scripts.ai_eval.dashboard_page import render_detail, render_index
from scripts.ai_eval.github import OpenPullRequest
from scripts.ai_eval.review import (
    REPORT_PREFIX,
    build_state,
    detail_for,
    initial_form,
    promote,
)
from scripts.tests.test_ai_eval_report import records as records
from scripts.tests.test_ai_eval_review import FakeGitHub
from scripts.tests.test_ai_eval_runner import tree as tree

if TYPE_CHECKING:
    from scripts.tests.test_ai_eval_report import Records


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
