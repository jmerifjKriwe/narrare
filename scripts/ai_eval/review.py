"""Maintainer review state and curated manifest writes for the AI-eval dashboard."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, replace
from datetime import date
from typing import TYPE_CHECKING, cast

from . import contract as c
from . import report
from .github import GitHubError, GitHubSource
from .validate import Validation, check_bytes

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from .report import CuratedEntry

REPORT_PREFIX = "docs/superpowers/reports/ai-eval"


class ReviewError(Exception):
    """The review action was refused; ``problems`` holds the refusal codes."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__(", ".join(problems))
        self.problems = tuple(problems)


@dataclass(frozen=True)
class RecordSummary:
    reference: str
    channel: str
    key: str
    created: str
    task: str
    dataset_id: str
    split: str
    form: str
    model: str
    is_proof: bool
    metrics: tuple[tuple[str, float | None, int], ...]
    counts: tuple[tuple[str, int], ...]
    input_tokens: int | None
    output_tokens: int | None
    cost_known_sum: float
    cost_complete: bool


@dataclass(frozen=True)
class LocalRecord:
    reference: str
    channel: str
    problems: tuple[str, ...]
    summary: RecordSummary | None
    promoted: CuratedEntry | None
    detected_pr: int | None


@dataclass(frozen=True)
class OpenSubmission:
    pull_request: int
    title: str
    author: str
    reference: str
    validation: Validation
    summary: RecordSummary | None


@dataclass(frozen=True)
class DashboardState:
    root: Path
    github_status: str
    github_message: str | None
    scan_problem: str | None
    local_records: tuple[LocalRecord, ...]
    open_submissions: tuple[OpenSubmission, ...]
    curated: tuple[CuratedEntry, ...]
    manifest_problem: str | None


@dataclass(frozen=True)
class RecordDetail:
    reference: str
    record: LocalRecord | None
    preview: OpenSubmission | None
    candidates: tuple[LocalRecord, ...]


def summarize(reference: str, channel: str, data: c.RunRecord) -> RecordSummary:
    """Project the record fields the review page displays."""
    totals = data["totals"]
    metrics = tuple(
        (name, values["mean"], values["n_defined"])
        for name, values in sorted(totals["metrics"].items())
    )
    counts = (
        ("total", totals["n_total"]),
        ("ok", totals["n_ok"]),
        ("error", totals["n_error"]),
        ("abstain", totals["n_abstain"]),
        ("unchanged", totals["n_unchanged"]),
        ("task_success", totals["n_task_success"]),
    )
    form = data["execution"]["form"]
    return RecordSummary(
        reference=reference,
        channel=channel,
        key=cast(
            "str",
            cast("dict[str, object]", data).get(
                "public_key" if channel != "local" else "compatibility_key"
            ),
        ),
        created=data["created"],
        task=data["task"],
        dataset_id=data["dataset"]["id"],
        split=data["dataset"]["split"],
        form=form,
        model=data["model"]["id"],
        is_proof=form in c.PROOF_FORMS,
        metrics=metrics,
        counts=counts,
        input_tokens=totals["input_tokens"],
        output_tokens=totals["output_tokens"],
        cost_known_sum=totals["cost_known_sum"],
        cost_complete=totals["cost_complete"],
    )


def build_state(
    root: Path,
    *,
    client: GitHubSource | None = None,
    offline: bool = False,
    datasets_root: Path = report.FIXTURES,
) -> DashboardState:
    """Collect the manifest, local projections and open PR submissions."""
    manifest = root / "curated.json"
    curated: tuple[CuratedEntry, ...] = ()
    manifest_problem: str | None = None
    if manifest.is_symlink() or (manifest.exists() and not stat.S_ISREG(manifest.lstat().st_mode)):
        manifest_problem = "invalid_curated"
    elif manifest.exists():
        try:
            curated = tuple(report.load_curated(manifest, datasets_root=datasets_root))
        except ValueError:
            manifest_problem = "invalid_curated"
    promoted = {entry.record: entry for entry in curated}

    local: list[LocalRecord] = []
    scan_problem: str | None = None
    for channel in ("published", "submissions"):
        directory = root / channel
        try:
            mode = directory.lstat().st_mode
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(mode) or directory.is_symlink():
            scan_problem = "unsafe_report_directory"
            continue
        for path in sorted(directory.iterdir()):
            if not path.name.endswith(".json"):
                continue
            reference = f"{channel}/{path.name}"
            row, problems = report.read_record(path, channel, datasets_root)
            local.append(
                LocalRecord(
                    reference,
                    channel,
                    problems,
                    summarize(reference, channel, row.data) if row is not None else None,
                    promoted.get(reference),
                    None,
                )
            )
    local.sort(key=lambda row: (row.channel, row.reference))

    status, message = "ok", None
    if offline:
        status = "offline"
    elif client is None:
        status, message = "no_repository", "no GitHub repository configured"

    open_submissions: list[OpenSubmission] = []
    if client is not None and status == "ok":
        try:
            for pull in client.open_submission_pull_requests(REPORT_PREFIX):
                for reference in pull.submissions:
                    if not pull.head_repository:
                        open_submissions.append(
                            OpenSubmission(
                                pull.number,
                                pull.title,
                                pull.author,
                                reference,
                                Validation("inconsistent", ("content_unavailable:",)),
                                None,
                            )
                        )
                        continue
                    raw = client.file_at(
                        pull.head_repository,
                        f"{REPORT_PREFIX}/{reference}",
                        pull.head_sha,
                    )
                    validation, parsed = check_bytes(
                        raw, datasets_root=datasets_root, channel="submissions"
                    )
                    summary = (
                        summarize(reference, "submissions", cast("c.RunRecord", parsed))
                        if validation.verdict == "consistent"
                        else None
                    )
                    open_submissions.append(
                        OpenSubmission(
                            pull.number, pull.title, pull.author, reference, validation, summary
                        )
                    )
        except GitHubError as exc:
            status, message = "unavailable", str(exc)
        if status == "ok":
            for index, row in enumerate(local):
                if row.summary is None:
                    continue
                try:
                    number = client.pull_request_for_path(f"{REPORT_PREFIX}/{row.reference}")
                except GitHubError as exc:
                    status, message = "unavailable", str(exc)
                    break
                local[index] = replace(row, detected_pr=number)
    open_submissions.sort(key=lambda submission: (submission.pull_request, submission.reference))
    return DashboardState(
        root,
        status,
        message,
        scan_problem,
        tuple(local),
        tuple(open_submissions),
        curated,
        manifest_problem,
    )


def detail_for(
    state: DashboardState, reference: str, *, pull_request: int | None = None
) -> RecordDetail | None:
    """Describe one reference; the local record wins over an open PR preview.

    With ``pull_request`` given, only that PR's preview of the reference is
    selected, because several open PRs can add the same submission path.
    """
    record = next((row for row in state.local_records if row.reference == reference), None)
    if pull_request is not None:
        # An explicit PR selection is a preview of that PR's content; it must
        # not silently fall back to a different local projection.
        preview = next(
            (
                submission
                for submission in state.open_submissions
                if submission.reference == reference and submission.pull_request == pull_request
            ),
            None,
        )
        if preview is None:
            return None
        return RecordDetail(reference, None, preview, ())
    preview = (
        None
        if record is not None
        else next(
            (
                submission
                for submission in state.open_submissions
                if submission.reference == reference
            ),
            None,
        )
    )
    if record is None and preview is None:
        return None
    candidates: list[LocalRecord] = []
    if record is not None and record.summary is not None and not record.summary.is_proof:
        key = record.summary.key
        pairs: list[tuple[bool, str, LocalRecord]] = []
        for row in state.local_records:
            summary = row.summary
            if summary is None or summary.is_proof or row.reference == reference:
                continue
            pairs.append((summary.key != key, row.reference, row))
        pairs.sort()
        candidates = [row for _same_key, _reference, row in pairs]
    return RecordDetail(reference, record, preview, tuple(candidates))


def initial_form(detail: RecordDetail, *, basis: str | None = None) -> dict[str, str]:
    """Build the promotion form values for one detail."""
    promoted = detail.record.promoted if detail.record is not None else None
    if promoted is not None:
        form = {
            "record": detail.reference,
            "level": promoted.level,
            "by": promoted.by,
            "on": promoted.on.isoformat(),
            "basis_record": promoted.basis.record,
            "basis_pull_request": str(promoted.basis.pull_request),
            "record_pull_request": str(promoted.basis.record_pull_request),
        }
    else:
        detected = (
            str(detail.record.detected_pr)
            if detail.record is not None and detail.record.detected_pr is not None
            else ""
        )
        form = {
            "record": detail.reference,
            "level": "curated",
            "by": "",
            "on": date.today().isoformat(),
            "basis_record": "",
            "basis_pull_request": "",
            "record_pull_request": detected,
        }
    if basis is not None:
        candidate = next((row for row in detail.candidates if row.reference == basis), None)
        if candidate is not None:
            form["basis_record"] = candidate.reference
            form["basis_pull_request"] = (
                str(candidate.detected_pr) if candidate.detected_pr is not None else ""
            )
    return form


def promote(
    root: Path,
    *,
    record: str,
    level: str,
    by: str,
    on: str,
    basis_record: str,
    basis_pull_request: int,
    record_pull_request: int,
    datasets_root: Path = report.FIXTURES,
) -> list[CuratedEntry]:
    """Validate and write one maintainer decision, replacing an existing entry."""
    raw: dict[str, object] = {
        "record": record,
        "level": level,
        "by": by,
        "on": on,
        "basis": {
            "record": basis_record,
            "pull_request": basis_pull_request,
            "record_pull_request": record_pull_request,
        },
    }
    try:
        entry = report.parse_curated(raw)
    except ValueError:
        raise ReviewError(("invalid_curated",)) from None
    entries = _load_manifest(root / "curated.json", datasets_root)
    subject_path = root / entry.record
    if not subject_path.exists():
        raise ReviewError(("record_not_local",))
    subject, _ = report.read_record(subject_path, entry.record.split("/", 1)[0], datasets_root)
    if subject is None:
        raise ReviewError(("invalid_record",))
    if subject.is_proof:
        raise ReviewError(("proof_record",))
    basis_path = root / entry.basis.record
    if not basis_path.exists():
        raise ReviewError(("basis_missing",))
    basis, _ = report.read_record(basis_path, entry.basis.record.split("/", 1)[0], datasets_root)
    if basis is None:
        raise ReviewError(("basis_invalid",))
    if basis.is_proof:
        raise ReviewError(("basis_proof",))
    if entry.record == entry.basis.record:
        raise ReviewError(("invalid_curated",))
    if entry.level == "reproduced":
        if subject.key != basis.key:
            raise ReviewError(("reproduced_key_mismatch",))
        if entry.basis.pull_request == entry.basis.record_pull_request:
            raise ReviewError(("reproduced_same_pull_request",))
    candidate = [entry if row.record == entry.record else row for row in entries]
    if not any(row.record == entry.record for row in entries):
        candidate.append(entry)
    try:
        report.check_curated(candidate, root, datasets_root=datasets_root)
    except ValueError:
        raise ReviewError(("invalid_curated",)) from None
    _write(root, candidate, datasets_root)
    return candidate


def remove(root: Path, *, record: str, datasets_root: Path = report.FIXTURES) -> list[CuratedEntry]:
    """Drop one maintainer decision and rewrite manifest and report."""
    try:
        reference = report.record_ref(record)
    except ValueError:
        raise ReviewError(("invalid_curated",)) from None
    entries = _load_manifest(root / "curated.json", datasets_root)
    if not any(entry.record == reference for entry in entries):
        raise ReviewError(("not_promoted",))
    remaining = [entry for entry in entries if entry.record != reference]
    try:
        report.check_curated(remaining, root, datasets_root=datasets_root)
    except ValueError:
        raise ReviewError(("invalid_curated",)) from None
    _write(root, remaining, datasets_root)
    return remaining


def _load_manifest(manifest: Path, datasets_root: Path) -> list[CuratedEntry]:
    if manifest.is_symlink():
        raise ReviewError(("unsafe_manifest",))
    if not manifest.exists():
        return []
    try:
        return report.load_curated(manifest, datasets_root=datasets_root)
    except ValueError:
        raise ReviewError(("invalid_manifest",)) from None


def _write(root: Path, entries: Sequence[CuratedEntry], datasets_root: Path) -> None:
    manifest = root / "curated.json"
    results = root / "RESULTS.md"
    if manifest.is_symlink() or (manifest.exists() and not stat.S_ISREG(manifest.lstat().st_mode)):
        raise ReviewError(("unsafe_manifest",))
    if results.is_symlink() or (results.exists() and not stat.S_ISREG(results.lstat().st_mode)):
        raise ReviewError(("write_failed",))
    for destination in (manifest, results):
        if destination.exists() and not os.access(destination, os.W_OK):
            raise ReviewError(("write_failed",))
    try:
        markdown = report.build_report(
            root / "published", root / "submissions", entries, datasets_root=datasets_root
        )
    except ValueError:
        raise ReviewError(("invalid_report",)) from None
    previous = manifest.read_bytes() if manifest.exists() else None
    try:
        report.write_curated(entries, manifest)
        report.write_report(markdown, results)
    except OSError:
        _restore(manifest, previous)
        raise ReviewError(("write_failed",)) from None


def _restore(manifest: Path, previous: bytes | None) -> None:
    """Roll the manifest back so a failed report write leaves it unchanged."""
    try:
        if previous is None:
            manifest.unlink(missing_ok=True)
        else:
            manifest.write_bytes(previous)
    except OSError:
        pass
