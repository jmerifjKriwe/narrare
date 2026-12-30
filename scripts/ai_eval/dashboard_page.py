"""Server-rendered HTML for the loopback AI-eval review dashboard."""

from __future__ import annotations

import html
from typing import TYPE_CHECKING
from urllib.parse import quote

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from .report import CuratedEntry
    from .review import DashboardState, LocalRecord, RecordDetail, RecordSummary

_STYLE = (
    "body{font:14px/1.5 system-ui,sans-serif;color:#1a1a1a;margin:2rem auto;max-width:60rem;"
    "padding:0 1rem}h1{font-size:1.4rem}h2{font-size:1.1rem;margin-top:1.6rem}"
    "table{border-collapse:collapse;margin:.6rem 0}th,td{border:1px solid #ddd;"
    "padding:.25rem .6rem;text-align:left;vertical-align:top}th{background:#f5f5f5}"
    "code{background:#f5f5f5;padding:0 .2rem}.banner{background:#fff8e1;border:1px solid "
    "#e6c200;padding:.4rem .6rem;border-radius:4px}.notice{background:#e8f5e9;border:1px "
    "solid #2e7d32;padding:.4rem .6rem;border-radius:4px}.errors ul{color:#b3261e}"
    ".detected{color:#555;font-size:.85rem}form{margin:.8rem 0;display:grid;gap:.5rem;"
    "max-width:26rem}label{display:flex;gap:.5rem;align-items:center}input,select,button"
    "{font:inherit;padding:.25rem .4rem}ul{padding-left:1.2rem}.muted{color:#666}"
)


def _escape(value: object) -> str:
    return html.escape(str(value), quote=True)


def _reference_link(reference: str) -> str:
    return f'<a href="/?record={quote(reference, safe="")}">{_escape(reference)}</a>'


def _page(title: str, body: str) -> str:
    return "\n".join(
        (
            "<!doctype html>",
            '<html lang="en">',
            "<head>",
            '<meta charset="utf-8">',
            f"<title>{_escape(title)}</title>",
            f"<style>{_STYLE}</style>",
            "</head>",
            "<body>",
            body,
            "</body>",
            "</html>",
        )
    )


def _promotion_text(entry: CuratedEntry) -> str:
    return (
        f"{_escape(entry.level)} by {_escape(entry.by)} on {entry.on.isoformat()}; "
        f"PR #{entry.basis.record_pull_request}; basis {_escape(entry.basis.record)} "
        f"(PR #{entry.basis.pull_request})"
    )


def _summary_block(summary: RecordSummary) -> str:
    rows = (
        ("Run date", summary.created),
        ("Task", summary.task),
        ("Dataset", f"{summary.dataset_id} ({summary.split})"),
        ("Model", summary.model),
        ("Execution form", summary.form + (" (proof)" if summary.is_proof else "")),
        ("Public key", summary.key),
    )
    body = "".join(
        f"<tr><th>{_escape(label)}</th><td>{_escape(value)}</td></tr>" for label, value in rows
    )
    metrics = "".join(
        "<tr><th>{}</th><td>{} (n={})</td></tr>".format(
            _escape(name),
            "—" if mean is None else _number(mean),
            n_defined,
        )
        for name, mean, n_defined in summary.metrics
    )
    counts = ", ".join(f"{label} {value}" for label, value in summary.counts)
    tokens = (
        f"tokens: input {summary.input_tokens if summary.input_tokens is not None else '—'}, "
        f"output {summary.output_tokens if summary.output_tokens is not None else '—'}"
    )
    cost = (
        f"known cost {summary.cost_known_sum:.6f} "
        f"({'complete' if summary.cost_complete else 'incomplete'})"
    )
    return (
        "<table><tbody>"
        + body
        + metrics
        + "</tbody></table>"
        + f"<p>{_escape(counts)} · {_escape(tokens)} · {_escape(cost)}</p>"
    )


def _number(value: float) -> str:
    return f"{value:.4g}"


def render_index(state: DashboardState) -> str:
    """Render the review index for one state snapshot."""
    parts = ["<h1>AI-eval review</h1>"]
    message = f": {_escape(state.github_message)}" if state.github_message else ""
    parts.append(f'<p class="banner">GitHub: {_escape(state.github_status)}{message}</p>')
    if state.scan_problem:
        parts.append(f'<p class="banner">Report directory: {_escape(state.scan_problem)}</p>')
    if state.manifest_problem:
        parts.append(
            '<p class="banner">curated.json is invalid; promotion and removal are '
            "disabled until the manifest is fixed.</p>"
        )
    parts.append('<p><a href="/?refresh=1">Refresh GitHub data</a></p>')
    if state.open_submissions:
        parts.append("<h2>Open pull request submissions</h2>")
        parts.append("<ul>")
        for submission in state.open_submissions:
            verdict = _escape(submission.validation.verdict)
            problems = _escape(", ".join(submission.validation.problems))
            parts.append(
                "<li>"
                f"PR #{submission.pull_request} by {_escape(submission.author)}: "
                f"{_escape(submission.title)} — "
                f'<a href="/?record={quote(submission.reference, safe="")}'
                f'&amp;pr={submission.pull_request} ">{_escape(submission.reference)}</a> '
                f"[{verdict}{' · ' + problems if problems else ''}]"
                "</li>"
            )
        parts.append("</ul>")
    else:
        parts.append("<h2>Open pull request submissions</h2><p class='muted'>none</p>")
    parts.append("<h2>Local records</h2>")
    rows: list[str] = []
    for record in state.local_records:
        if record.summary is None:
            status = "invalid: " + _escape(", ".join(record.problems))
        else:
            status = "consistent"
        promotion = _promotion_text(record.promoted) if record.promoted is not None else "—"
        detected = f"PR #{record.detected_pr}" if record.detected_pr is not None else "—"
        rows.append(
            "<tr>"
            f"<td>{_reference_link(record.reference)}</td>"
            f"<td>{_escape(record.channel)}</td>"
            f"<td>{status}</td>"
            f"<td>{promotion}</td>"
            f"<td>{detected}</td>"
            "</tr>"
        )
    parts.append(
        "<table><thead><tr><th>Reference</th><th>Channel</th><th>Validation</th>"
        "<th>Promotion</th><th>Detected PR</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table>"
    )
    return _page("AI-eval review", "\n".join(parts))


def render_detail(
    state: DashboardState,
    detail: RecordDetail | None,
    *,
    token: str,
    form: Mapping[str, str],
    errors: Sequence[str] = (),
    notice: str | None = None,
) -> str:
    """Render one record's detail page with the promotion form."""
    reference = detail.reference if detail is not None else form.get("record", "")
    title = f"Record {_escape(reference)}" if detail is not None else "Record not found"
    parts = ['<p><a href="/">Back to the review index</a></p>']
    if notice is not None:
        parts.append(f'<p class="notice">{_escape(notice)}</p>')
    if errors:
        items = "".join(f"<li>{_escape(code)}</li>" for code in errors)
        parts.append(f'<div class="errors"><ul>{items}</ul></div>')
    if detail is None:
        shown = reference or "the requested record"
        parts.append("<h1>Record not found</h1>")
        parts.append(f"<p>{_escape(shown)} was not found.</p>")
        return _page(title, "\n".join(parts))
    parts.append(f"<h1>{_escape(reference)}</h1>")
    record, preview = detail.record, detail.preview
    if record is not None:
        if record.summary is None:
            parts.append(
                f'<p class="banner">Invalid record: {_escape(", ".join(record.problems))}</p>'
            )
        else:
            parts.append(_summary_block(record.summary))
            if record.promoted is not None:
                parts.append(f"<p>Promotion: {_promotion_text(record.promoted)}</p>")
    if preview is not None:
        parts.append(
            f"<p>Open pull request #{preview.pull_request} by "
            f"{_escape(preview.author)}: {_escape(preview.title)}</p>"
        )
        problems = _escape(", ".join(preview.validation.problems))
        parts.append(
            f"<p>Validation: {_escape(preview.validation.verdict)}"
            f"{' · ' + problems if problems else ''}</p>"
        )
        if preview.summary is not None:
            parts.append(_summary_block(preview.summary))
        parts.append(
            '<p class="banner">This record is only in an open pull request; merge or '
            "check it out locally before promoting it.</p>"
        )
    if record is not None and record.summary is not None and not record.summary.is_proof:
        if state.manifest_problem is None:
            parts.append(_promotion_form(detail, token, form, record))
        if record.promoted is not None and state.manifest_problem is None:
            parts.append(_removal_form(record, token))
        if detail.candidates:
            parts.append("<h2>Basis candidates</h2>")
            parts.append("<ul>")
            for candidate in detail.candidates:
                summary = candidate.summary
                if summary is None:
                    continue
                same = (
                    "same public key"
                    if summary.key == record.summary.key
                    else "different public key"
                )
                detected = (
                    f"PR #{candidate.detected_pr}"
                    if candidate.detected_pr is not None
                    else "no PR detected"
                )
                link = (
                    f'<a href="/?record={quote(detail.reference, safe="")}'
                    f'&amp;basis={quote(candidate.reference, safe="")}">use as basis</a>'
                )
                parts.append(
                    "<li>"
                    f"{_reference_link(candidate.reference)} ({_escape(same)}, "
                    f"{_escape(detected)}) {link}</li>"
                )
            parts.append("</ul>")
    return _page(title, "\n".join(parts))


def _promotion_form(
    detail: RecordDetail, token: str, form: Mapping[str, str], record: LocalRecord
) -> str:
    def value(name: str) -> str:
        return _escape(form.get(name, ""))

    level = form.get("level", "curated")
    selected = {name: " selected" if level == name else "" for name in ("curated", "reproduced")}
    detected_record = ""
    if (
        record.promoted is None
        and record.detected_pr is not None
        and form.get("record_pull_request") == str(record.detected_pr)
    ):
        detected_record = '<span class="detected">detected</span>'
    detected_basis = ""
    candidate = next(
        (row for row in detail.candidates if row.reference == form.get("basis_record", "")),
        None,
    )
    promoted_basis = record.promoted.basis.record if record.promoted is not None else None
    if (
        candidate is not None
        and candidate.detected_pr is not None
        and form.get("basis_pull_request", "") == str(candidate.detected_pr)
        and form.get("basis_record", "") != promoted_basis
    ):
        detected_basis = '<span class="detected">detected</span>'
    return "\n".join(
        (
            "<h2>Promote to curated.json</h2>",
            '<form method="post" action="/promote">',
            f'<input type="hidden" name="token" value="{_escape(token)}">',
            f'<input type="hidden" name="record" value="{_escape(detail.reference)}">',
            '<label>Level <select name="level">'
            f'<option value="curated"{selected["curated"]}>curated</option>'
            f'<option value="reproduced"{selected["reproduced"]}>reproduced</option>'
            "</select></label>",
            '<label>Maintainer <input type="text" name="by" value="'
            f'{value("by")}" required></label>',
            f'<label>Date <input type="text" name="on" value="{value("on")}"></label>',
            '<label>Basis record <input type="text" name="basis_record" value="'
            f'{value("basis_record")}"></label>',
            '<label>Basis pull request <input type="number" '
            f'name="basis_pull_request" value="{value("basis_pull_request")}"> '
            f"{detected_basis}</label>",
            '<label>Record pull request <input type="number" '
            f'name="record_pull_request" value="{value("record_pull_request")}"> '
            f"{detected_record}</label>",
            '<button type="submit">Save promotion</button>',
            "</form>",
        )
    )


def _removal_form(record: LocalRecord, token: str) -> str:
    return "\n".join(
        (
            "<h2>Remove promotion</h2>",
            '<form method="post" action="/remove">',
            f'<input type="hidden" name="token" value="{_escape(token)}">',
            f'<input type="hidden" name="record" value="{_escape(record.reference)}">',
            '<button type="submit">Remove promotion</button>',
            "</form>",
        )
    )
