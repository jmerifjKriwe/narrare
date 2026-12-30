"""Offline evaluation reports and commit-to-commit comparison evidence."""

from __future__ import annotations

import json
import re
import stat
import subprocess
import tomllib
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, cast
from urllib.parse import quote

from . import contract as c
from .validate import MAX_EXPORT_BYTES, SECRET_PATTERNS, publish_label, read_checked

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .describe import Comparison, Summary

FIXTURES = Path(__file__).resolve().parent / "fixtures"
REPORTS = Path("docs/superpowers/reports/ai-eval")
_INTRO = (
    "Numbers are comparable only within one compatibility key; rows under other keys "
    "stay listed, never ranked against these.\n\n"
    "These results hold for the published cases; they do not generalise to unknown manuscripts."
)
_SECTIONS = (
    "Technical proof",
    "Local quality runs",
    "Published portable evidence",
    "Community self-reports — validated for consistency only",
    "Reproduced and curated — maintainer decisions",
)
_REVISION = re.compile(r"[0-9a-fA-F]{7,40}")
_NEUTRAL_METRICS = {"answer_chars", "claim_term_hits"}


def _git(*args: str) -> bytes:
    try:
        return subprocess.run(  # noqa: S603
            ["git", "--no-lazy-fetch", "--no-replace-objects", *args],  # noqa: S607
            check=True,
            capture_output=True,
        ).stdout
    except OSError, subprocess.CalledProcessError:
        raise ValueError("git_history_unavailable") from None


def _commit(value: str) -> str:
    if not _REVISION.fullmatch(value):
        raise ValueError("git_history_unavailable")
    return _git("rev-parse", "--verify", "--end-of-options", value + "^{commit}").decode().strip()


def changed_paths(code_a: str, code_b: str) -> dict[str, list[str]]:
    """List historical paths, not changes in the current checkout."""
    raw = _git(
        "diff",
        "--name-only",
        "-z",
        "--no-relative",
        "--no-renames",
        "--no-ext-diff",
        "--no-textconv",
        _commit(code_a),
        _commit(code_b),
        "--",
    )
    groups: dict[str, list[str]] = {"execution_layer": [], "other": []}
    for path in raw.decode(errors="surrogateescape").split("\0"):
        if path:
            group = "execution_layer" if path.startswith("app/kernel/llm/") else "other"
            groups[group].append(path)
    return groups


def _packages(commit: str) -> dict[str, list[bytes]]:
    if not _git("ls-tree", "--full-tree", "--name-only", commit, "--", "uv.lock"):
        return {}
    raw = _git("cat-file", "blob", f"{commit}:uv.lock")
    try:
        packages: dict[str, list[bytes]] = defaultdict(list)
        for package in tomllib.loads(raw.decode()).get("package", []):
            packages[package["name"]].append(c.canonical_json(package))
        return {name: sorted(variants) for name, variants in packages.items()}
    except ValueError, TypeError, KeyError:
        raise ValueError("invalid_lock_history") from None


def dependency_changes(code_a: str, code_b: str) -> dict[str, int]:
    """Count changed lines and distinct names with added, removed or changed entries."""
    a, b = _commit(code_a), _commit(code_b)
    stats = _git(
        "diff",
        "--numstat",
        "--no-relative",
        "--no-ext-diff",
        "--no-textconv",
        a,
        b,
        "--",
        ":/uv.lock",
    )
    changed_lines = 0
    if stats:
        added, removed, _ = stats.split(b"\t", 2)
        if not (added.isdigit() and removed.isdigit()):
            raise ValueError("invalid_lock_history")
        changed_lines = int(added) + int(removed)
    left, right = _packages(a), _packages(b)
    return {
        "changed_lines": changed_lines,
        "changed_dependencies": sum(
            left.get(name) != right.get(name) for name in left.keys() | right.keys()
        ),
    }


def _number(value: float | int | None) -> str:
    return "unknown" if value is None else format(value, ".6g")


def _comparison_row(metric: str, lang: str, summary: Summary) -> str:
    signs = (
        "increases / equal / decreases" if metric in _NEUTRAL_METRICS else "better / equal / worse"
    )
    interval = summary.interval
    spread = (
        f"{_number(interval.low)} to {_number(interval.high)} (exploratory)"
        if interval is not None
        else summary.interval_reason
    )
    return (
        f"| {metric} | {lang} | {summary.n_pairs_evaluable}/{summary.n_cases} | "
        f"{_number(summary.mean_difference)} | "
        f"{_number(summary.lowest_difference)} to {_number(summary.highest_difference)} | "
        f"{summary.better} / {summary.equal} / {summary.worse} ({signs}) | "
        f"{summary.errors_a} / {summary.errors_b} | {summary.n_pairs_blocked_by_error} | "
        f"{_number(summary.sign_probability)} | {spread} |"
    )


def comparison_table(result: Comparison, *, consistency: bool, calls_incomplete: bool) -> str:
    rows = [
        f"Independent cases: {result.n_cases}",
        "",
        "| Metric | Language | Evaluable pairs | Mean (B-A) | Range (B-A) | Signs | "
        "Errors (A / B) | Pairs blocked by errors | Sign probability | Interval |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    rows.extend(
        _comparison_row(metric, lang, summary)
        for metric, languages in result.metrics.items()
        for lang, summary in languages.items()
    )
    if consistency:
        rows.append("\ncontradictions not automatically verified")
    if calls_incomplete:
        rows.append("\ncalls incomplete")
    rows.extend(("", result.notice))
    return "\n".join(rows)


def comparison_json(
    result: Comparison, *, allow: tuple[str, ...], uncontrolled: dict[str, object]
) -> str:
    payload = asdict(result)
    metrics = cast("dict[str, dict[str, dict[str, object]]]", payload["metrics"])
    for metric in _NEUTRAL_METRICS & metrics.keys():
        for summary in metrics[metric].values():
            summary["increases"] = summary.pop("better")
            summary["decreases"] = summary.pop("worse")
    payload.update(allowed_differences=sorted(set(allow)), uncontrolled_changes=uncontrolled)
    return json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n"


@dataclass(frozen=True)
class CuratedBasis:
    record: str
    pull_request: int
    record_pull_request: int


@dataclass(frozen=True)
class CuratedEntry:
    record: str
    level: str
    by: str
    on: date
    basis: CuratedBasis


@dataclass(frozen=True)
class Record:
    path: Path
    channel: str
    key: str
    created: datetime
    data: c.RunRecord

    @property
    def reference(self) -> str:
        return f"{self.channel}/{self.path.name}"

    @property
    def is_proof(self) -> bool:
        return self.data["execution"]["form"] in c.PROOF_FORMS


def read_record(
    path: Path, channel: str, datasets_root: Path
) -> tuple[Record | None, tuple[str, ...]]:
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return None, ("unsafe_file",)
    except OSError:
        return None, ("invalid_json",)
    # This is the single-read implementation of validate_file. The rendered
    # values must come from the same bytes whose channel and schema were checked.
    validation, raw = read_checked(path, datasets_root=datasets_root, channel=channel)
    if validation.problems:
        return None, tuple(sorted({problem.split(":", 1)[0] for problem in validation.problems}))
    key_name = "compatibility_key" if channel == "local" else "public_key"
    data = cast("c.RunRecord", raw)
    key = cast("dict[str, str]", raw)[key_name]
    try:
        created = datetime.fromisoformat(data["created"])
        if created.utcoffset() is None:
            raise ValueError
    except ValueError:
        return None, ("invalid_date",)
    if channel == "published" and data["execution"]["form"] not in (
        *c.PROOF_FORMS,
        "product",
        "portable-raw",
    ):
        return None, ("wrong_publication_form",)
    return Record(path, channel, key, created, data), ()


def record_ref(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:published|submissions)/[a-zA-Z0-9][a-zA-Z0-9._-]*\.json", value
    ):
        raise ValueError("invalid_curated")
    return value


def parse_curated(raw: object) -> CuratedEntry:
    if not isinstance(raw, dict) or raw.keys() != {"record", "level", "by", "on", "basis"}:
        raise ValueError("invalid_curated")
    fields = cast("dict[str,object]", raw)
    level, by, on, basis = (fields[k] for k in ("level", "by", "on", "basis"))
    if (
        not isinstance(level, str)
        or level not in ("reproduced", "curated")
        or not isinstance(by, str)
        or not publish_label(by)
        or any(pattern.search(by) for pattern in SECRET_PATTERNS)
        or not isinstance(on, str)
        or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", on)
        or not isinstance(basis, dict)
        or basis.keys() != {"record", "pull_request", "record_pull_request"}
    ):
        raise ValueError("invalid_curated")
    evidence = cast("dict[str,object]", basis)
    pr, subject_pr = evidence["pull_request"], evidence["record_pull_request"]
    if (
        not isinstance(pr, int)
        or isinstance(pr, bool)
        or pr <= 0
        or not isinstance(subject_pr, int)
        or isinstance(subject_pr, bool)
        or subject_pr <= 0
    ):
        raise ValueError("invalid_curated")
    return CuratedEntry(
        record_ref(fields["record"]),
        level,
        by,
        date.fromisoformat(on),
        CuratedBasis(record_ref(evidence["record"]), pr, subject_pr),
    )


def _check_decision(entry: CuratedEntry, records: dict[str, Record]) -> Record:
    if entry.record == entry.basis.record:
        raise ValueError("invalid_curated")
    subject, basis = records.get(entry.record), records.get(entry.basis.record)
    if subject is None or basis is None or subject.is_proof or basis.is_proof:
        raise ValueError("invalid_curated")
    if entry.level == "reproduced" and (
        entry.basis.pull_request == entry.basis.record_pull_request or subject.key != basis.key
    ):
        raise ValueError("invalid_curated")
    return subject


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("invalid_curated")
    return result


def check_curated(
    entries: Sequence[CuratedEntry], root: Path, *, datasets_root: Path = FIXTURES
) -> None:
    """Verify maintainer decisions against the public projections under ``root``."""
    try:
        if len({entry.record for entry in entries}) != len(entries):
            raise ValueError("invalid_curated")
        references = {ref for entry in entries for ref in (entry.record, entry.basis.record)}
        records: dict[str, Record] = {}
        for ref in references:
            channel, _ = ref.split("/", 1)
            if (root / channel).is_symlink():
                raise ValueError("invalid_curated")
            row, _ = read_record(root / ref, channel, datasets_root)
            if row is not None:
                records[ref] = row
        for entry in entries:
            _check_decision(entry, records)
    except OSError, ValueError, RecursionError:
        raise ValueError("invalid_curated") from None


def load_curated(path: Path, *, datasets_root: Path = FIXTURES) -> list[CuratedEntry]:
    """Read maintainers' decisions and verify their referenced public projections."""
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError
        with path.open("rb") as stream:
            raw = stream.read(MAX_EXPORT_BYTES + 1)
        if len(raw) > MAX_EXPORT_BYTES:
            raise ValueError
        document: object = json.loads(raw, object_pairs_hook=_unique_pairs)
        if not isinstance(document, list):
            raise ValueError
        entries = [parse_curated(item) for item in cast("list[object]", document)]
    except OSError, ValueError, RecursionError:
        raise ValueError("invalid_curated") from None
    check_curated(entries, path.parent, datasets_root=datasets_root)
    return entries


def dump_curated(entries: Sequence[CuratedEntry]) -> str:
    """Render maintainer decisions as the canonical curated manifest JSON."""
    payload = [
        {
            "record": entry.record,
            "level": entry.level,
            "by": entry.by,
            "on": entry.on.isoformat(),
            "basis": asdict(entry.basis),
        }
        for entry in entries
    ]
    return json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n"


def write_curated(entries: Sequence[CuratedEntry], path: Path) -> None:
    """Replace the curated manifest atomically."""
    write_report(dump_curated(entries), path)


def _filename(name: str) -> str:
    if any(pattern.search(name) for pattern in SECRET_PATTERNS):
        return "redacted filename"
    return quote(name, safe="._-", errors="surrogateescape")


def _decision_label(entry: CuratedEntry) -> str:
    channel, _, filename = entry.basis.record.partition("/")
    return (
        f"{entry.level} by {entry.by} on {entry.on}; "
        f"PR #{entry.basis.record_pull_request}; basis "
        f"`{channel}/{_filename(filename)}` (PR #{entry.basis.pull_request})"
    )


def _record_row(record: Record, decision: CuratedEntry | None) -> str:
    data = record.data
    totals = data["totals"]
    notes: list[str] = []
    if data["task"] == c.CONSISTENCY:
        notes.append("contradictions not automatically verified")
    if any(not case["calls_complete"] for case in data["cases"]):
        notes.append("calls incomplete")
    if decision is not None:
        notes.append(_decision_label(decision))
    metrics = ", ".join(
        f"{metric}: {_number(stats['mean'])} (n={stats['n_defined']})"
        for metric, stats in sorted(totals["metrics"].items())
        if stats["n_defined"]
    )
    cost = _number(totals["cost_known_sum"]) if totals["cost_complete"] else "unknown"
    return (
        f"| `{_filename(record.path.name)}` | {record.channel} | {record.created.isoformat()} | "
        f"{data['task']} | {data['execution']['form']} | "
        f"{totals['n_ok']} / {totals['n_abstain']} / "
        f"{totals['n_unchanged']} / {totals['n_error']} | "
        f"{metrics or '—'} | {totals['calls_listed']} | "
        f"{_number(totals['input_tokens'])} / {_number(totals['output_tokens'])} | "
        f"{cost} | {'; '.join(notes) or '—'} |"
    )


def _render_section(title: str, rows: list[tuple[Record, CuratedEntry | None]]) -> list[str]:
    parts = ["", f"## {title}", ""]
    if not rows:
        return [*parts, "No records."]
    groups: dict[str, list[tuple[Record, CuratedEntry | None]]] = defaultdict(list)
    for row in rows:
        groups[row[0].key].append(row)
    for key, group in sorted(groups.items()):
        parts.extend(
            [
                f"### {key}",
                "",
                "| File | Source | Run date | Task | Form | OK / Abstain / Unchanged / Error | "
                "Defined metric means | Calls listed | Tokens (in / out) | Cost (USD) | Notes |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for record, entry in sorted(group, key=lambda row: (row[0].created, row[0].reference)):
            parts.append(_record_row(record, entry))
        parts.append("")
    return parts


def _build(
    directories: dict[str, Path], curated: Sequence[CuratedEntry], datasets_root: Path
) -> str:
    sections: dict[str, list[tuple[Record, CuratedEntry | None]]] = {
        title: [] for title in _SECTIONS
    }
    rejected: list[tuple[str, tuple[str, ...]]] = []
    records: dict[str, Record] = {}
    if "local" in directories:
        sections["Unpublished local runs"] = []
    for channel, directory in directories.items():
        try:
            mode = directory.lstat().st_mode
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(mode):
            raise ValueError("unsafe_report_directory")
        for path in sorted(directory.iterdir()):
            if not path.name.endswith(".json"):
                continue
            row, problems = read_record(path, channel, datasets_root)
            if row is None:
                rejected.append((path.name, problems))
                continue
            records[row.reference] = row
            if row.is_proof:
                section = _SECTIONS[0]
            elif channel == "local":
                section = "Unpublished local runs"
            elif channel == "published":
                form = row.data["execution"]["form"]
                section = _SECTIONS[2] if form == "portable-raw" else _SECTIONS[1]
            else:
                section = _SECTIONS[3]
            sections[section].append((row, None))
    for entry in curated:
        sections[_SECTIONS[4]].append((_check_decision(entry, records), entry))
    parts = [_INTRO]
    for title, rows in sections.items():
        parts.extend(_render_section(title, rows))
    if rejected:
        parts.extend(("", "## Rejected files", ""))
        parts.extend(f"- `{_filename(name)}`: {', '.join(codes)}" for name, codes in rejected)
    return "\n".join(parts).rstrip() + "\n"


def build_report(
    published_dir: Path,
    submissions_dir: Path,
    curated: Sequence[CuratedEntry],
    *,
    datasets_root: Path = FIXTURES,
) -> str:
    return _build(
        {"published": published_dir, "submissions": submissions_dir}, curated, datasets_root
    )


def build_local_report(
    runs_dir: Path,
    published_dir: Path,
    submissions_dir: Path,
    curated: Sequence[CuratedEntry],
    *,
    datasets_root: Path = FIXTURES,
) -> str:
    return _build(
        {"published": published_dir, "submissions": submissions_dir, "local": runs_dir},
        curated,
        datasets_root,
    )


def write_report(markdown: str, path: Path) -> None:
    """Replace the named report atomically after rendering succeeds."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as stream:
        stream.write(markdown.encode("utf-8"))
        stream.close()
        try:
            Path(stream.name).replace(path)
        except OSError:
            Path(stream.name).unlink(missing_ok=True)
            raise
