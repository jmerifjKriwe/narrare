"""Parse pytest duration output and render deterministic duration files.

Shared by the Nightly duration refresh scripts: ``parse_durations`` sums the
setup, call and teardown seconds pytest prints for each test node per spec
file, and ``summarize`` writes the source-first JSON shape stored in
``scripts/e2e_durations.json``.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

_ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_BOM = "\ufeff"
# GitHub Actions job logs prefix each line with an RFC3339 UTC timestamp.
_LOG_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s+")
# The node id tail is captured greedily to the line end: the old lazy
# ".+?" plus trailing "\s*" gave the regex engine overlapping whitespace
# quantifiers (SonarCloud python:S8786). Only the spec file before the first
# "::" is read, so the tail's exact shape is irrelevant to the caller.
_DURATION_LINE = re.compile(
    r"^\s*(?P<seconds>\d+(?:\.\d+)?)s\s+(?:setup|call|teardown)\s+(?P<nodeid>\S+::\S.*)$"
)


def parse_durations(log: str) -> dict[str, float]:
    """Sum setup/call/teardown seconds per spec file from a pytest durations log.

    Accepts plain pytest output as well as raw GitHub Actions job logs, whose
    lines may start with a UTF-8 BOM and an RFC3339 UTC timestamp and carry
    ANSI escape codes.
    """
    totals: dict[str, float] = {}
    for raw_line in log.splitlines():
        line = _ANSI_ESCAPE.sub("", raw_line).lstrip(_BOM)
        line = _LOG_TIMESTAMP.sub("", line, count=1)
        match = _DURATION_LINE.match(line)
        if match is None:
            continue
        path = match.group("nodeid").split("::", 1)[0]
        totals[path] = totals.get(path, 0.0) + float(match.group("seconds"))
    return dict(sorted(totals.items()))


def summarize(source: str, files: Mapping[str, int]) -> str:
    """Render the deterministic durations JSON text: source first, sorted files."""
    return json.dumps({"source": source, "files": dict(sorted(files.items()))}, indent=2) + "\n"
