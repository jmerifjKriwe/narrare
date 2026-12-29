"""Refresh scripts/e2e_durations.json from successful Nightly E2E job logs.

Without arguments the CLI resolves the last three successful scheduled
Nightly runs on main that actually ran successful E2E legs through
`gh api` (paging past runs that skipped E2E on unchanged main), fetches
every successful `e2e-suites (...) / e2e` matrix job's log, parses pytest's
`--durations` lines with ``scripts.pytest_durations``, keeps the slowest
observed seconds per spec file across all jobs and runs, rounds to integer
seconds (at least 1) and writes ``scripts/e2e_durations.json``. Passing
explicit run ids reads those runs instead of querying the latest Nightly
history.
"""

import sys
from pathlib import Path
from typing import TYPE_CHECKING

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import durations_refresh  # noqa: E402

__getattr__ = durations_refresh.module_getattr

DURATIONS_PATH = ROOT / "scripts" / "e2e_durations.json"
WORKFLOW_FILE = "nightly.yml"
_E2E_JOB_NAME = durations_refresh.compile_pattern(r"^e2e-suites \(.+\) / e2e$")

POLICY = durations_refresh.RefreshPolicy(
    module_name="scripts.e2e_durations",
    workflow_file=WORKFLOW_FILE,
    event="schedule",
    job_pattern=_E2E_JOB_NAME,
    job_label="e2e",
    job_error_label="E2E",
    source_label="Measured from successful e2e jobs of Nightly run(s)",
    runs_error="no successful scheduled Nightly runs on main with E2E jobs",
    jobs_error="no successful e2e jobs found for the selected Nightly run(s)",
    description=(
        "Measure per-spec E2E durations from Nightly e2e job logs and write "
        "scripts/e2e_durations.json."
    ),
    run_ids_help="Nightly run ids to read; default: latest 3 scheduled runs on main with E2E jobs",
    durations_path=DURATIONS_PATH,
)

if TYPE_CHECKING:
    from scripts.durations_refresh import FetchJobIds, FetchRunIds, GatherDurations

    fetch_run_ids: FetchRunIds
    fetch_job_ids: FetchJobIds
    gather_durations: GatherDurations

durations_refresh.bind(globals(), POLICY)

if __name__ == "__main__":
    raise SystemExit(durations_refresh.main(POLICY))
