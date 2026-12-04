# The German face's own button text is the product these tests drive —
# intentional characters, not confusable typos.
"""The evidence foundation's E2E leg (steps 1-2, PR 1): the run record.

A check clicked in the dock leaves its durable record on the real stack: one
`analysis_runs` row naming the job that drove it, the prompt, schema and
configuration fingerprints and the fake provider it ran under; one
`source_versions` row per read scene whose hash is exactly the scene's
`body_version`; one `run_sources` link per version; and an audit row that
names the job, the run and the prompt key. The re-run leg pins content
deduplication on unchanged text: a second check adds a second run and links
the versions it already holds — no third version, no stacked finding (the
pending-summary dedup).

The seeding goes through the writing API's own doors (novel, chapter, scene),
the check is clicked in the dock, and the database reads at the end are the
server's own truth — the flow suite's proof style. The fake provider is the
one permitted boundary fake: its check derives the contradiction from a name
carrying two numbers, so the seeded prose alone steers the finding.
"""

from typing import TYPE_CHECKING, Any
from uuid import UUID

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.knowledge.e2e.conftest import (
    DATABASE,
    create_chapter,
    create_novel,
    write_scene,
)
from app.capabilities.knowledge.e2e.test_knowledge_flow_e2e import (
    SETTLE_TIMEOUT,
    _open_dock,  # pyright: ignore[reportPrivateUsage]  the flow test's own dock door
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.jobs import wait_for_job
from app.kernel.testing.stack import API_URL

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

CHAPTER_TITLES = ("Ankunft", "Später")


def _settle(job_id: str) -> None:
    """Wait for the enqueued check through the suite's own poll."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        wait_for_job(client, job_id)


def _seed_two_chapter_novel(*bodies: str) -> tuple[str, list[dict[str, Any]]]:
    """Two chapters, one scene each, through the writing API's own doors.

    Returns the novel id and the two scene answers — each carries the scene's
    `id` and its stored body's `body_version`, the stamp a materialised
    version must cite."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    scenes: list[dict[str, Any]] = []
    for position, body in enumerate(bodies):
        chapter = create_chapter(novel_id, CHAPTER_TITLES[position % len(CHAPTER_TITLES)])
        scenes.append(write_scene(str(chapter["id"]), body))
    return novel_id, scenes


def _run_check(page: Page) -> str:
    """Click „Konsistenz prüfen", capture the enqueued job's id, return it."""
    with page.expect_response(
        lambda r: "/api/knowledge/consistency/" in r.url and r.request.method == "POST"
    ) as accepted:
        page.get_by_role("button", name="Konsistenz prüfen").click()
    job_id: str = accepted.value.json()["job_id"]
    return job_id


def test_a_check_leaves_its_run_and_its_input(page: Page, installed: Stack) -> None:
    """The dock's check produces the run record: the run row, one version per
    read scene stamped with its own body_version, the links, the audit's."""
    novel_id, scenes = _seed_two_chapter_novel("Mira ist 34.", "Mira ist 37.")
    stamps = [scene["body_version"] for scene in scenes]
    _open_dock(page, novel_id)
    # The axe floor on the dock's own empty faces — the state the flow suite
    # proves. The finding card's badge is pre-existing ink this PR does not
    # change; its axe verdict is the flow suite's, not this leg's.
    assert_accessible(page)
    job_id = _run_check(page)
    _settle(job_id)
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)

    [
        (
            run_id,
            run_job,
            kind,
            prompt_version,
            schema_version,
            config_hash,
            revision,
        )
    ] = rows(
        DATABASE,
        "SELECT id, job_id, provider_kind, prompt_version, schema_version,"
        " model_config_hash, model_revision FROM analysis_runs",
    )
    assert run_job == UUID(job_id) and kind == "fake" and revision is None
    assert all(len(value) == 64 for value in (prompt_version, schema_version, config_hash))
    # The versions cite the scenes' stored texts — each stamp exactly what the
    # scene's own read carried, markers and all.
    stored_stamps = sorted(
        row[0] for row in rows(DATABASE, "SELECT content_hash FROM source_versions")
    )
    assert stored_stamps == sorted(stamps)
    assert rows(DATABASE, "SELECT count(*) FROM run_sources") == [(2,)]
    [(audit_job, audit_run, audit_key)] = rows(
        DATABASE, "SELECT job_id, run_id, prompt_key FROM llm_calls"
    )
    assert (str(audit_job), str(audit_run), audit_key) == (
        job_id,
        str(run_id),
        "knowledge.check-consistency",
    )


def test_a_rerun_on_unchanged_text_adds_no_version(page: Page, installed: Stack) -> None:
    """A second check on the same text: a second run, the same two versions
    linked again, the finding not stacked behind its pending row."""
    novel_id, _ = _seed_two_chapter_novel("Mira ist 34.", "Mira ist 37.")
    _open_dock(page, novel_id)
    assert_accessible(page)
    for _ in range(2):
        _settle(_run_check(page))
        expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)
    assert rows(DATABASE, "SELECT count(*) FROM analysis_runs") == [(2,)]
    assert rows(DATABASE, "SELECT count(*) FROM source_versions") == [(2,)]
    assert rows(DATABASE, "SELECT count(*) FROM run_sources") == [(4,)]
    assert rows(DATABASE, "SELECT count(*) FROM consistency_findings") == [(1,)]
