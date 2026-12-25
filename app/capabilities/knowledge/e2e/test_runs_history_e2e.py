"""The run history's E2E legs (issue #1417): the surface over contract 2.1.

A check clicked in the dock settles, and the history section lists its
run — findings count and usage line against the API's own read, the cost
against the anonymous usage bucket sum. Opening the row shows the detail the
read carries (outcome, sources, snapshot usage, findings references) and no
prompt text; the findings reference jumps to its card; and, with the detail
closed, the card's own door opens the same run even with the extraction
filter hiding check runs. A second leg pins the honest outcome: a check
over chapters too long to read files nothing, and the history says so.

The fake provider is the one permitted boundary fake, as in the evidence
leg whose seeding this suite reuses.
"""

from typing import TYPE_CHECKING, Any

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.knowledge.e2e.helpers import DATABASE
from app.capabilities.knowledge.e2e.test_evidence_e2e import (
    CHAPTER_TITLES,
    _run_check,  # pyright: ignore[reportPrivateUsage]  the evidence leg's own check door
    _seed_two_chapter_novel,  # pyright: ignore[reportPrivateUsage]  the evidence leg's seed
    _settle,  # pyright: ignore[reportPrivateUsage]  the evidence leg's settle
)
from app.capabilities.knowledge.e2e.test_knowledge_flow_e2e import (
    SETTLE_TIMEOUT,
    _open_dock,  # pyright: ignore[reportPrivateUsage]  the flow test's own dock door
)
from app.capabilities.knowledge.prompts import BODY_LIMIT
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.stack import API_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]


def _runs(novel_id: str) -> list[dict[str, Any]]:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/knowledge/novels/{novel_id}/runs")
    response.raise_for_status()
    runs: list[dict[str, Any]] = response.json()
    return runs


def _run_detail(run_id: str) -> dict[str, Any]:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/knowledge/runs/{run_id}")
    response.raise_for_status()
    detail: dict[str, Any] = response.json()
    return detail


def _de_number(value: int) -> str:
    """The de-DE grouping the face formats counts with (12.480)."""
    return f"{value:,}".replace(",", ".")


def test_the_history_lists_the_run_and_the_finding_opens_it(page: Page, installed: Stack) -> None:
    """Check → settle → history row → detail → card jump → close → door."""
    novel_id, _scenes = _seed_two_chapter_novel("Mira ist 34.", "Mira ist 37.")
    _open_dock(page, novel_id)
    job_id = _run_check(page)
    _settle(job_id)
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)

    # The API's own read is the expectation: one check run, its findings
    # reference, its snapshot usage and no per-call list, with the cost the
    # anonymous buckets sum to (where the provider reported one).
    [run] = [r for r in _runs(novel_id) if r["analysis"] == "knowledge.check-consistency"]
    assert run["findings_count"] == 1
    detail = _run_detail(str(run["id"]))
    assert detail["findings"] and "calls" not in detail and len(detail["sources"]) == 2
    cost = detail["usage"]["cost_usd"]
    if cost is not None:
        [(sql_cost,)] = rows(
            DATABASE,
            "SELECT COALESCE(SUM(cost_usd), 0) FROM llm_usage_daily"
            " WHERE task_key = 'knowledge.check-consistency'",
        )
        assert cost == pytest.approx(float(sql_cost))

    befunde = "1 Befund" if run["findings_count"] == 1 else f"{run['findings_count']} Befunde"

    # The history lists the settled run with its kind, count and cost.
    section = page.get_by_test_id("knowledge-runs")
    expect(section).to_be_visible()
    rows_ui = section.get_by_test_id("knowledge-run")
    expect(rows_ui).to_have_count(1, timeout=SETTLE_TIMEOUT)
    row = rows_ui.first
    expect(row).to_contain_text(t("knowledge.dock.runCheck"))
    expect(row).to_contain_text(befunde)
    if cost is not None:
        expect(row).to_contain_text(f"${cost:.4f}")

    # Opening the row shows the detail: outcome, sources, snapshot usage, findings.
    row.click()
    detail_box = section.get_by_test_id("knowledge-run-detail")
    expect(detail_box).to_be_visible()
    expect(detail_box).to_contain_text(befunde)
    expect(detail_box).to_contain_text(t("knowledge.dock.runSources"))
    expect(detail_box).to_contain_text(detail["sources"][0]["scene_id"][:8])
    expect(detail_box).to_contain_text(_de_number(detail["sources"][0]["char_count"]))
    expect(detail_box).to_contain_text(t("knowledge.dock.runUsage"))
    expect(detail_box).to_contain_text(t("knowledge.dock.runFindingsHeading"))
    reference = detail_box.get_by_role("button", name=detail["findings"][0]["summary"])
    expect(reference).to_be_visible()
    # The read carries no prompt or response text, and the face shows none.
    assert "SECRET" not in detail_box.inner_text()
    assert_accessible(page)

    # The reference jumps to its card and highlights it.
    reference.click()
    card = page.get_by_test_id("knowledge-finding").first
    expect(card).to_have_attribute("data-highlighted", "true")

    # The detail closes; the door's effect below is then its own.
    detail_box.get_by_role("button", name=t("knowledge.dock.runClose")).click()
    expect(section.get_by_test_id("knowledge-run-detail")).to_have_count(0)

    # The filter hides check runs; the card's door still opens this run,
    # and the filter stands where the writer left it.
    chip = section.get_by_role("button", name=t("knowledge.dock.runExtract"))
    chip.click()
    expect(chip).to_have_attribute("aria-pressed", "true")
    expect(section.get_by_text(t("knowledge.dock.runsEmpty"))).to_be_visible()
    card.get_by_role("button", name=t("knowledge.dock.viewRun")).click()
    expect(detail_box).to_be_visible()
    expect(detail_box).to_contain_text(befunde)
    expect(chip).to_have_attribute("aria-pressed", "true")


def test_a_check_that_skipped_chapters_says_so(page: Page, installed: Stack) -> None:
    """A check over chapters too long to read files nothing — and the history
    names the unchecked chapters instead of reading as a clean book."""
    over = "x" * (BODY_LIMIT + 1)
    novel_id, _scenes = _seed_two_chapter_novel(over, "y" * (BODY_LIMIT + 1))
    _open_dock(page, novel_id)
    _settle(_run_check(page))

    section = page.get_by_test_id("knowledge-runs")
    row = section.get_by_test_id("knowledge-run")
    expect(row).to_have_count(1, timeout=SETTLE_TIMEOUT)
    expect(row).to_contain_text("0 Befunde")
    expect(row).to_contain_text(f"{len(CHAPTER_TITLES)} Kapitel nicht geprüft")
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(0)

    row.click()
    detail = section.get_by_test_id("knowledge-run-detail")
    expect(detail).to_be_visible()
    expect(detail).to_contain_text(t("knowledge.dock.runSkippedHeading"))
    for position, title in enumerate(CHAPTER_TITLES):
        expect(detail).to_contain_text(f"Kapitel {position + 1}: {title}")
    # The axe floor runs with the warning ink on the page.
    assert_accessible(page)
