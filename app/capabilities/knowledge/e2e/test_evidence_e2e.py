# The German face's own button text is the product these tests drive —
# intentional characters, not confusable typos.
"""The evidence foundation's E2E legs: the run record (steps 1-2, PR 1) and
the quoted passages (steps 3-7, PR 2).

A check clicked in the dock leaves its durable record on the real stack: one
`analysis_runs` row naming the job that drove it, the prompt, schema and
configuration fingerprints and the fake provider it ran under; one
`source_versions` row per read scene whose hash is exactly the scene's
`body_version`; one `run_sources` link per version; and an audit row that
names the job, the run and the prompt key. The re-run leg pins content
deduplication on unchanged text: a second check adds a second run and links
the versions it already holds — no third version, no stacked finding (the
pending-summary dedup).

PR 2's legs drive the quotes: the finding's evidence holds each reading with
its scene, its source stamp and its re-check verdict — `current` at the
cited offsets, `shifted` after a new version, `stale` when the reading or
its whole scene is gone; a reading that appears twice resolves nothing, and
the outcome's two counters name the quotes that made no evidence.

The seeding goes through the writing API's own doors (novel, chapter, scene,
the autosave's PUT and the delete), the check is clicked in the dock, and the
database reads at the end are the server's own truth — the flow suite's
proof style. The fake provider is the one permitted boundary fake: its check
derives the contradiction from a name carrying two numbers, so the seeded
prose alone steers the finding.
"""

from typing import TYPE_CHECKING, Any
from uuid import UUID

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.knowledge.e2e.helpers import (
    DATABASE,
    create_chapter,
    create_novel,
    delete_scene,
    update_scene,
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
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

CHAPTER_TITLES = ("Ankunft", "Später")


def _settle(job_id: str) -> None:
    """Wait for the enqueued check through the suite's own poll."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        wait_for_job(client, job_id)


def _job_result(job_id: str) -> dict[str, Any]:
    """The settled check's outcome — the same settle, with the result back."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        job = wait_for_job(client, job_id)
    assert job["status"] == "done", job
    result: dict[str, Any] = job["result"]
    return result


def _findings(novel_id: str) -> list[dict[str, Any]]:
    """The dock's own findings read, through the API: each with its evidence."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/knowledge/novels/{novel_id}/findings")
    response.raise_for_status()
    findings: list[dict[str, Any]] = response.json()
    return findings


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
        page.get_by_role("button", name=t("knowledge.check-consistency.title")).click()
    job_id: str = accepted.value.json()["job_id"]
    return job_id


def test_a_check_leaves_its_run_and_its_input(page: Page, installed: Stack) -> None:
    """The dock's check produces the run record: the run row, one version per
    read scene stamped with its own body_version, the links, the audit's."""
    novel_id, scenes = _seed_two_chapter_novel("Mira ist 34.", "Mira ist 37.")
    stamps = [scene["body_version"] for scene in scenes]
    _open_dock(page, novel_id)
    # The axe floor on the dock's own empty faces — the state the flow suite
    # proves. The finding card's badge is #1192's fixed ink; its axe verdict
    # is the flow suite's live-card moment, not this leg's.
    assert_accessible(page)
    job_id = _run_check(page)
    _settle(job_id)
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)

    [
        (
            _run_id,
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
    assert rows(
        DATABASE,
        "SELECT task_key, provider_kind, model, calls, errors FROM llm_usage_daily"
        " WHERE task_key = 'knowledge.check-consistency'",
    ) == [("knowledge.check-consistency", "fake", "fake", 1, 0)]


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


def test_the_quotes_resolve(page: Page, installed: Stack) -> None:
    """Step 3: the check's finding quotes its passages — each reading one
    span, both `current`, each on the scene that carries it."""
    novel_id, scenes = _seed_two_chapter_novel("Mira ist 34.", "Mira ist 37.")
    _open_dock(page, novel_id)
    assert_accessible(page)
    _settle(_run_check(page))
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)
    # The card face stays the flow suite's convention: the badge chip's axe
    # verdict rides that suite's live-card moment (#1192 fixed its ink); the
    # evidence the card carries changes no face the dock renders.

    [finding] = _findings(novel_id)
    evidence = finding["evidence"]
    assert [entry["quote"] for entry in evidence] == ["Mira ist 34", "Mira ist 37"]
    assert all(entry["resolution"] == "current" for entry in evidence)
    assert {entry["scene_id"] for entry in evidence} == {str(scene["id"]) for scene in scenes}
    assert rows(DATABASE, "SELECT count(*) FROM evidence_spans") == [(2,)]


def test_a_new_version_shifts_and_nothing_is_carried_over(page: Page, installed: Stack) -> None:
    """Step 4: a new version shifts the moved reading — `shifted` with the
    new offsets, the cited half of the row untouched, and the re-click's
    outcome reports the pending summary's quotes as both unresolved and
    deduplicated. Nothing is carried over: no new span, no new link."""
    novel_id, scenes = _seed_two_chapter_novel("Mira ist 34.", "Mira ist 37.")
    first = str(scenes[0]["id"])
    stamps = [scene["body_version"] for scene in scenes]
    _open_dock(page, novel_id)
    assert_accessible(page)
    _settle(_run_check(page))
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)

    moved = update_scene(first, "Am Morgen. Mira ist 34.", stamps[0])
    result = _job_result(_run_check(page))
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)

    [finding] = _findings(novel_id)
    assert finding["status"] == "pending"
    by_quote = {entry["quote"]: entry for entry in finding["evidence"]}
    assert by_quote["Mira ist 34"]["resolution"] == "shifted"
    assert by_quote["Mira ist 37"]["resolution"] == "current"
    # The shifted span still cites the read it was attached to: its source
    # hash is the old stamp, never the moved scene's new one.
    assert by_quote["Mira ist 34"]["source_hash"] != moved["body_version"]
    # Three versions — the two originals unchanged, one new row — and the
    # evidence counts exactly as the first click left them, none unlinked.
    assert sorted(
        row[0] for row in rows(DATABASE, "SELECT content_hash FROM source_versions")
    ) == sorted([stamps[0], stamps[1], moved["body_version"]])
    assert rows(DATABASE, "SELECT count(*) FROM evidence_spans") == [(2,)]
    assert rows(DATABASE, "SELECT count(*) FROM finding_evidence") == [(2,)]
    assert result["findings"] == 0
    assert result["unresolved_quotes"] == 2
    assert result["deduplicated_quotes"] == 2


def test_a_deleted_reading_goes_stale(page: Page, installed: Stack) -> None:
    """Step 5: the reading's text gone from its scene — the fake files
    nothing new, the finding stays, and its span reads `stale` while the
    other stays `current`."""
    novel_id, scenes = _seed_two_chapter_novel("Mira ist 34.", "Mira ist 37.")
    first = str(scenes[0]["id"])
    stamps = [scene["body_version"] for scene in scenes]
    _open_dock(page, novel_id)
    assert_accessible(page)
    _settle(_run_check(page))
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)

    update_scene(first, "Mira trifft Kavic.", stamps[0])
    _settle(_run_check(page))
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)

    [finding] = _findings(novel_id)
    assert finding["status"] == "pending"
    resolutions = {entry["quote"]: entry["resolution"] for entry in finding["evidence"]}
    assert resolutions == {"Mira ist 34": "stale", "Mira ist 37": "current"}
    # The second run filed nothing: the scene no longer carries a second
    # reading, so the fake derives no contradiction to stack behind the one.
    assert rows(DATABASE, "SELECT count(*) FROM consistency_findings") == [(1,)]
    assert rows(DATABASE, "SELECT count(*) FROM analysis_runs") == [(2,)]


def test_a_repeated_quote_creates_no_evidence(page: Page, installed: Stack) -> None:
    """Step 6: a reading that appears twice in its scene resolves nothing —
    one span for the other reading, and the outcome names the one quote that
    made no evidence."""
    novel_id, _ = _seed_two_chapter_novel("Mira ist 34. Mira ist 34.", "Mira ist 37.")
    _open_dock(page, novel_id)
    assert_accessible(page)
    result = _job_result(_run_check(page))
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)

    [finding] = _findings(novel_id)
    evidence = finding["evidence"]
    assert [entry["quote"] for entry in evidence] == ["Mira ist 37"]
    assert evidence[0]["resolution"] == "current"
    assert result["findings"] == 1
    assert result["unresolved_quotes"] == 1
    assert result["deduplicated_quotes"] == 0
    assert rows(DATABASE, "SELECT count(*) FROM evidence_spans") == [(1,)]


def test_a_deleted_scene_reads_stale(page: Page, installed: Stack) -> None:
    """Step 7: the scene deleted through the product's own door — its span
    reads `stale` at the read model, and the version and span rows survive
    (Q2: the scene is a value on the version)."""
    novel_id, scenes = _seed_two_chapter_novel("Mira ist 34.", "Mira ist 37.")
    _open_dock(page, novel_id)
    assert_accessible(page)
    _settle(_run_check(page))
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)

    delete_scene(str(scenes[1]["id"]))
    [finding] = _findings(novel_id)
    resolutions = {entry["quote"]: entry["resolution"] for entry in finding["evidence"]}
    assert resolutions == {"Mira ist 34": "current", "Mira ist 37": "stale"}
    assert rows(DATABASE, "SELECT count(*) FROM source_versions") == [(2,)]
    assert rows(DATABASE, "SELECT count(*) FROM evidence_spans") == [(2,)]


def _run_detail(run_id: str) -> dict[str, Any]:
    """One run through the runs read (contract 2.1), over HTTP."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/knowledge/runs/{run_id}")
    response.raise_for_status()
    detail: dict[str, Any] = response.json()
    return detail


def _runs_of(novel_id: str) -> list[dict[str, Any]]:
    """The novel's runs list (contract 2.1), over HTTP."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/knowledge/novels/{novel_id}/runs")
    response.raise_for_status()
    runs: list[dict[str, Any]] = response.json()
    return runs


def test_the_check_run_is_readable_through_the_runs_read(page: Page, installed: Stack) -> None:
    """Contract 2.1: the dock's check leaves a run that one query reads —
    list and detail over HTTP, with the one usage record cross-checked
    against the audit rows in SQL."""
    novel_id, _scenes = _seed_two_chapter_novel("Mira ist 34.", "Mira ist 37.")
    _open_dock(page, novel_id)
    assert_accessible(page)
    result = _job_result(_run_check(page))
    run_id = result["run_id"]
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)

    runs = _runs_of(novel_id)
    assert [run["id"] for run in runs] == [run_id]
    assert runs[0]["analysis"] == "knowledge.check-consistency"
    assert runs[0]["status"] == "done"
    assert len(runs[0]["prompt_version"]) == 64
    assert runs[0]["findings_count"] == 1

    detail = _run_detail(str(run_id))
    assert detail["sources_count"] == 2 and len(detail["sources"]) == 2
    assert all(
        set(source) == {"scene_id", "content_hash", "char_count"} for source in detail["sources"]
    )
    [finding] = _findings(novel_id)
    assert [ref["id"] for ref in detail["findings"]] == [finding["id"]]
    (
        snapshot_calls,
        snapshot_errors,
        snapshot_in,
        snapshot_out,
        snapshot_cost,
        snapshot_latency,
    ) = rows(
        DATABASE,
        "SELECT usage_calls, usage_errors, usage_input_tokens, usage_output_tokens,"
        " usage_cost_usd, usage_latency_ms FROM analysis_runs WHERE id = :run_id",
        {"run_id": UUID(str(run_id))},
    )[0]
    usage = detail["usage"]
    assert usage["calls"] == snapshot_calls
    assert usage["errors"] == snapshot_errors == 0
    assert usage["input_tokens"] == snapshot_in
    assert usage["output_tokens"] == snapshot_out
    assert usage["cost_usd"] == snapshot_cost
    assert usage["latency_ms"] == snapshot_latency
    assert "calls" not in detail
