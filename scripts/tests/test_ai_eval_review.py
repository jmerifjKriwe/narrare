"""Offline review state, promotion and removal for the eval dashboard."""

from __future__ import annotations

import json
from datetime import date
from typing import TYPE_CHECKING, Any, cast

import pytest

from scripts.ai_eval import contract as c
from scripts.ai_eval import report as report_module
from scripts.ai_eval.github import GitHubError, OpenPullRequest
from scripts.ai_eval.report import CuratedBasis, CuratedEntry
from scripts.ai_eval.review import (
    REPORT_PREFIX,
    ReviewError,
    build_state,
    detail_for,
    initial_form,
    promote,
    remove,
)
from scripts.tests.test_ai_eval_report import Records
from scripts.tests.test_ai_eval_report import records as records
from scripts.tests.test_ai_eval_runner import tree as tree

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from scripts.tests.test_ai_eval_report import Records


def _fail_only_the_report_write(
    records: Records, observed: list[bytes | None]
) -> Callable[[str, object], None]:
    """Fail only the RESULTS.md write, recording the manifest seen at that moment."""
    original = report_module.write_report

    def write_report(markdown: str, path: object) -> None:
        if str(path).endswith("RESULTS.md"):
            manifest = records.manifest
            observed.append(manifest.read_bytes() if manifest.exists() else None)
            raise OSError("disk full")
        original(markdown, cast("Path", path))

    return write_report


KWARGS: dict[str, object] = {
    "record": "submissions/subject.public.json",
    "level": "curated",
    "by": "Maintainer",
    "on": "2026-12-29",
    "basis_record": "published/basis.public.json",
    "basis_pull_request": 101,
    "record_pull_request": 102,
}


class FakeGitHub:
    def __init__(
        self,
        open_prs: tuple[OpenPullRequest, ...] = (),
        files: dict[tuple[str, str, str], bytes] | None = None,
        path_prs: dict[str, int | None] | None = None,
        error: GitHubError | None = None,
    ) -> None:
        self.open_prs = list(open_prs)
        self.files = files if files is not None else {}
        self.path_prs = path_prs if path_prs is not None else {}
        self.error = error
        self.cleared = 0
        self.github_calls = 0

    def clear_cache(self) -> None:
        self.cleared += 1

    def open_submission_pull_requests(self, report_prefix: str) -> list[OpenPullRequest]:
        self.github_calls += 1
        if self.error is not None:
            raise self.error
        return list(self.open_prs)

    def file_at(self, repository: str, path: str, ref: str) -> bytes:
        self.github_calls += 1
        try:
            return self.files[(repository, path, ref)]
        except KeyError:
            raise GitHubError("github status 404") from None

    def pull_request_for_path(self, path: str) -> int | None:
        self.github_calls += 1
        return self.path_prs.get(path)

    def close(self) -> None:
        return None


def _published(records: Records) -> tuple[Path, Path]:
    subject = records.record()
    subject_path = records.publish(subject, "subject", channel="submissions")
    basis_path = records.publish(subject, "basis", channel="published")
    return subject_path, basis_path


def _promote(records: Records, **overrides: object) -> list[CuratedEntry]:
    values = cast("dict[str, Any]", {**KWARGS, **overrides})
    return promote(records.reports, datasets_root=records.root, **values)


def _snapshot(records: Records) -> tuple[bytes | None, bytes | None]:
    manifest = records.manifest.read_bytes() if records.manifest.exists() else None
    results = records.reports / "RESULTS.md"
    return manifest, results.read_bytes() if results.exists() else None


def test_build_state_reports_valid_invalid_and_promoted(records: Records) -> None:
    subject_path, basis_path = _published(records)
    records.curate(subject_path, basis_path)
    (records.reports / "published" / "broken.json").write_text("{")
    state = build_state(records.reports, offline=True, datasets_root=records.root)
    by_ref = {row.reference: row for row in state.local_records}
    assert by_ref["submissions/subject.public.json"].summary is not None
    assert by_ref["published/broken.json"].summary is None
    assert by_ref["published/broken.json"].problems
    assert by_ref["submissions/subject.public.json"].promoted is not None
    assert state.github_status == "offline"
    assert state.manifest_problem is None


def test_a_manifest_problem_disables_the_state(records: Records) -> None:
    _published(records)
    records.manifest.write_text("nope")
    state = build_state(records.reports, offline=True, datasets_root=records.root)
    assert state.manifest_problem == "invalid_curated"
    assert state.curated == ()


def test_without_github_the_state_reports_no_repository(records: Records) -> None:
    _published(records)
    state = build_state(records.reports, datasets_root=records.root)
    assert state.github_status == "no_repository"
    assert state.github_message == "no GitHub repository configured"


def test_github_failure_degrades_to_unavailable(records: Records) -> None:
    _published(records)
    fake = FakeGitHub(error=GitHubError("github status 403"))
    state = build_state(records.reports, client=fake, datasets_root=records.root)
    assert state.github_status == "unavailable"
    assert state.github_message == "github status 403"
    assert state.local_records


def test_open_pr_submissions_are_preview_only(records: Records) -> None:
    subject_path, basis_path = _published(records)
    del subject_path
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
    state = build_state(records.reports, client=fake, datasets_root=records.root)
    assert state.github_status == "ok"
    sub = state.open_submissions[0]
    assert sub.validation.verdict == "consistent" and sub.summary is not None
    detail = detail_for(state, sub.reference)
    assert detail is not None
    assert detail.preview is not None and detail.record is None
    with pytest.raises(ReviewError) as caught:
        promote(
            records.reports,
            record=sub.reference,
            level="curated",
            by="Maintainer",
            on="2026-12-29",
            basis_record="published/basis.public.json",
            basis_pull_request=101,
            record_pull_request=7,
            datasets_root=records.root,
        )
    assert caught.value.problems == ("record_not_local",)


def test_promote_writes_manifest_and_report(records: Records) -> None:
    _published(records)
    entries = _promote(records)
    assert entries == [
        CuratedEntry(
            "submissions/subject.public.json",
            "curated",
            "Maintainer",
            date(2026, 12, 29),
            CuratedBasis("published/basis.public.json", 101, 102),
        )
    ]
    assert json.loads(records.manifest.read_text()) == [
        {
            "record": "submissions/subject.public.json",
            "level": "curated",
            "by": "Maintainer",
            "on": "2026-12-29",
            "basis": {
                "record": "published/basis.public.json",
                "pull_request": 101,
                "record_pull_request": 102,
            },
        }
    ]
    report = (records.reports / "RESULTS.md").read_text()
    assert (
        "curated by Maintainer on 2026-12-29; PR #102; basis "
        "`published/basis.public.json` (PR #101)"
    ) in report


def test_promote_replaces_the_existing_entry(records: Records) -> None:
    _published(records)
    _promote(records)
    updated = _promote(records, by="Second", on="2026-12-30")
    assert [entry.by for entry in updated] == ["Second"]
    assert json.loads(records.manifest.read_text())[0]["on"] == "2026-12-30"
    assert "by Second" in (records.reports / "RESULTS.md").read_text()


def test_remove_deletes_and_rewrites(records: Records) -> None:
    _published(records)
    _promote(records)
    entries = remove(
        records.reports,
        record="submissions/subject.public.json",
        datasets_root=records.root,
    )
    assert entries == []
    assert json.loads(records.manifest.read_text()) == []
    assert "curated by Maintainer" not in (records.reports / "RESULTS.md").read_text()


def test_remove_without_a_promotion_is_refused(records: Records) -> None:
    _published(records)
    with pytest.raises(ReviewError) as caught:
        remove(
            records.reports,
            record="submissions/subject.public.json",
            datasets_root=records.root,
        )
    assert caught.value.problems == ("not_promoted",)


REJECTIONS = (
    ({"by": "bad label!"}, ("invalid_curated",)),
    ({"on": "2026-13-01"}, ("invalid_curated",)),
    ({"basis_pull_request": 0}, ("invalid_curated",)),
    ({"record": "published/basis.public.json"}, ("invalid_curated",)),
    ({"record": "../x"}, ("invalid_curated",)),
    ({"record": "submissions/missing.public.json"}, ("record_not_local",)),
    ({"record": "published/broken.json"}, ("invalid_record",)),
    ({"basis_record": "submissions/missing.public.json"}, ("basis_missing",)),
    ({"basis_record": "published/broken.json"}, ("basis_invalid",)),
    ({"basis_record": "published/proof.public.json"}, ("basis_proof",)),
    ({"record": "published/proof.public.json"}, ("proof_record",)),
    (
        {"level": "reproduced", "basis_record": "published/different.public.json"},
        ("reproduced_key_mismatch",),
    ),
    (
        {"level": "reproduced", "basis_pull_request": 101, "record_pull_request": 101},
        ("reproduced_same_pull_request",),
    ),
)


@pytest.mark.parametrize(("overrides", "expected"), REJECTIONS)
def test_promote_rejections_leave_the_files_unchanged(
    records: Records, overrides: dict[str, object], expected: tuple[str, ...]
) -> None:
    _published(records)
    (records.reports / "published" / "broken.json").write_text("{")
    records.publish(records.record(form="harness"), "proof", channel="published")
    different = records.record()
    different["settings"]["temperature"] = 0.9
    different["compatibility_key"] = c.compatibility_key(different)
    records.publish(different, "different", channel="published")
    before = _snapshot(records)
    with pytest.raises(ReviewError) as caught:
        _promote(records, **overrides)
    assert caught.value.problems == expected
    assert _snapshot(records) == before


def test_a_manifest_symlink_and_garbage_are_refused(records: Records) -> None:
    subject_path, basis_path = _published(records)
    other = records.reports / "elsewhere.json"
    other.write_text("{}")
    records.manifest.unlink(missing_ok=True)
    records.manifest.symlink_to(other)
    with pytest.raises(ReviewError) as caught:
        _promote(records)
    assert caught.value.problems == ("unsafe_manifest",)
    records.manifest.unlink()
    records.manifest.write_text("garbage")
    with pytest.raises(ReviewError) as caught:
        _promote(records)
    assert caught.value.problems == ("invalid_manifest",)
    del subject_path, basis_path


def test_promote_preflight_fails_before_writing(records: Records) -> None:
    _published(records)
    (records.reports / "RESULTS.md").mkdir()
    with pytest.raises(ReviewError) as caught:
        _promote(records)
    assert caught.value.problems == ("write_failed",)
    assert not records.manifest.exists()


def test_detail_for_prefers_same_key_candidates(records: Records) -> None:
    _published(records)
    different = records.record()
    different["settings"]["temperature"] = 0.9
    different["compatibility_key"] = c.compatibility_key(different)
    records.publish(different, "different", channel="published")
    state = build_state(records.reports, offline=True, datasets_root=records.root)
    detail = detail_for(state, "submissions/subject.public.json")
    assert detail is not None
    assert [candidate.reference for candidate in detail.candidates] == [
        "published/basis.public.json",
        "published/different.public.json",
    ]


def test_initial_form_prefills_detected_and_promotion(records: Records) -> None:
    subject_path, _ = _published(records)
    del subject_path
    fake = FakeGitHub(
        path_prs={
            f"{REPORT_PREFIX}/submissions/subject.public.json": 102,
            f"{REPORT_PREFIX}/published/basis.public.json": 101,
        }
    )
    state = build_state(records.reports, client=fake, datasets_root=records.root)
    detail = detail_for(state, "submissions/subject.public.json")
    assert detail is not None
    form = initial_form(detail)
    assert form == {
        "record": "submissions/subject.public.json",
        "level": "curated",
        "by": "",
        "on": date.today().isoformat(),
        "basis_record": "",
        "basis_pull_request": "",
        "record_pull_request": "102",
    }
    linked = initial_form(detail, basis="published/basis.public.json")
    assert linked["basis_record"] == "published/basis.public.json"
    assert linked["basis_pull_request"] == "101"
    _promote(records)
    state = build_state(records.reports, offline=True, datasets_root=records.root)
    detail = detail_for(state, "submissions/subject.public.json")
    assert detail is not None
    form = initial_form(detail)
    assert form["level"] == "curated"
    assert form["by"] == "Maintainer"
    assert form["record_pull_request"] == "102"
    assert form["basis_pull_request"] == "101"


def test_an_unknown_reference_has_no_detail(records: Records) -> None:
    state = build_state(records.reports, offline=True, datasets_root=records.root)
    assert detail_for(state, "submissions/nothing.public.json") is None


def test_a_fork_pull_request_without_head_repository_degrades(records: Records) -> None:
    _published(records)
    fake = FakeGitHub(
        open_prs=(OpenPullRequest(7, "T", "m", "", "abc", ("submissions/new.public.json",)),),
    )
    state = build_state(records.reports, client=fake, datasets_root=records.root)
    sub = state.open_submissions[0]
    assert sub.validation.problems == ("content_unavailable:",)
    assert sub.summary is None
    assert state.github_status == "ok"
    assert state.local_records


def test_a_failed_report_write_rolls_back_the_manifest(
    records: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    _published(records)
    _promote(records)
    before = records.manifest.read_bytes()
    observed: list[bytes | None] = []
    monkeypatch.setattr(
        report_module, "write_report", _fail_only_the_report_write(records, observed)
    )
    with pytest.raises(ReviewError) as caught:
        _promote(records, by="Second", on="2026-12-30")
    assert caught.value.problems == ("write_failed",)
    assert observed and observed[0] is not None and observed[0] != before
    assert records.manifest.read_bytes() == before


def test_a_failed_report_write_leaves_no_manifest(
    records: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    _published(records)
    observed: list[bytes | None] = []
    monkeypatch.setattr(
        report_module, "write_report", _fail_only_the_report_write(records, observed)
    )
    with pytest.raises(ReviewError) as caught:
        _promote(records)
    assert caught.value.problems == ("write_failed",)
    assert observed and observed[0] is not None
    assert not records.manifest.exists()


def test_detail_for_selects_a_preview_by_pull_request(records: Records) -> None:
    _published(records)
    fake = FakeGitHub(
        open_prs=(
            OpenPullRequest(
                7, "Seven", "m", "acme/narrare", "sha7", ("submissions/new.public.json",)
            ),
            OpenPullRequest(
                8, "Eight", "m", "acme/narrare", "sha8", ("submissions/new.public.json",)
            ),
        ),
        files={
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
        },
    )
    state = build_state(records.reports, client=fake, datasets_root=records.root)
    eight = detail_for(state, "submissions/new.public.json", pull_request=8)
    assert eight is not None and eight.preview is not None
    assert eight.preview.pull_request == 8
    assert detail_for(state, "submissions/new.public.json", pull_request=999) is None


def test_an_explicit_preview_wins_over_the_local_record(records: Records) -> None:
    subject_path, basis_path = _published(records)
    fake = FakeGitHub(
        open_prs=(
            OpenPullRequest(
                7, "Seven", "m", "acme/narrare", "sha7", ("submissions/subject.public.json",)
            ),
        ),
        files={
            (
                "acme/narrare",
                f"{REPORT_PREFIX}/submissions/subject.public.json",
                "sha7",
            ): basis_path.read_bytes()
        },
    )
    del subject_path
    state = build_state(records.reports, client=fake, datasets_root=records.root)
    explicit = detail_for(state, "submissions/subject.public.json", pull_request=7)
    assert explicit is not None
    assert explicit.record is None
    assert explicit.preview is not None and explicit.preview.pull_request == 7
    default = detail_for(state, "submissions/subject.public.json")
    assert default is not None and default.record is not None
    assert detail_for(state, "submissions/subject.public.json", pull_request=999) is None


@pytest.mark.parametrize("target", ["manifest", "results"])
def test_a_read_only_destination_is_refused_before_writing(records: Records, target: str) -> None:
    _published(records)
    _promote(records)
    destination = records.manifest if target == "manifest" else records.reports / "RESULTS.md"
    before = destination.read_bytes()
    destination.chmod(0o444)
    try:
        with pytest.raises(ReviewError) as caught:
            _promote(records, by="Second", on="2026-12-30")
        assert caught.value.problems == ("write_failed",)
        assert destination.read_bytes() == before
        manifest_before = (records.reports / "curated.json").read_bytes()
        assert b"Second" not in manifest_before
    finally:
        destination.chmod(0o644)
