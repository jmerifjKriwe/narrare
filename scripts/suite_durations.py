"""Refresh scripts/test_durations.json from successful ci.yml test job logs.

Without arguments the CLI resolves the last three successful ci.yml push
runs on main that actually ran successful test jobs through `gh api` (paging
past docs-only or unchanged runs that skipped tests), fetches every successful
`tests / tests...` matrix job's log, parses pytest's `--durations` lines with
``scripts.pytest_durations``, keeps the slowest observed seconds per test file
across all jobs and runs, rounds to integer seconds (at least 1) and writes
``scripts/test_durations.json``. Passing explicit run ids reads those runs
instead of querying the latest ci.yml history.
"""

import sys
from pathlib import Path
from typing import TYPE_CHECKING

ROOT = Path(__file__).resolve().parents[1]
repo_root = str(ROOT)
if repo_root not in sys.path:
    sys.path.insert(0, repo_root)

from scripts import durations_refresh  # noqa: E402

__getattr__ = durations_refresh.module_getattr

DURATIONS_PATH = ROOT / "scripts" / "test_durations.json"
WORKFLOW_FILE = "ci.yml"
_TEST_JOB_NAME = durations_refresh.compile_pattern(r"^tests / tests(?: \(.+\))?$")

POLICY = durations_refresh.RefreshPolicy(
    module_name="scripts.suite_durations",
    job_label="test",
    job_error_label="test",
    event="push",
    workflow_file=WORKFLOW_FILE,
    durations_path=DURATIONS_PATH,
    job_pattern=_TEST_JOB_NAME,
    run_ids_help=(
        "ci.yml run ids to read; default: latest 3 successful push runs on main with test jobs"
    ),
    description=(
        "Measure per-file Python test durations from ci.yml test job logs and write "
        "scripts/test_durations.json."
    ),
    source_label="Measured from successful test jobs of ci.yml run(s)",
    runs_error="no successful ci.yml push runs on main with test jobs",
    jobs_error="no successful test jobs found for the selected ci.yml run(s)",
)

if TYPE_CHECKING:
    from scripts.durations_refresh import FetchJobIds, FetchRunIds, GatherDurations

    gather_durations: GatherDurations
    fetch_job_ids: FetchJobIds
    fetch_run_ids: FetchRunIds

durations_refresh.bind(globals(), POLICY)

if __name__ == "__main__":
    raise SystemExit(durations_refresh.main(POLICY))
