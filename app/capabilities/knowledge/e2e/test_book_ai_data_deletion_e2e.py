"""Book deletion removes its AI data while anonymous usage totals stay.

Two books are seeded with real consistency runs through the writing and
knowledge APIs; the anonymous usage buckets carry both books' attempts. Book A
is deleted (the product's delete door; the shelf UI has no delete control yet),
then: no job, run, snapshot or book row remains for A, book B's job, run,
snapshot and content stay intact, the anonymous bucket rows are byte-equal to
before deletion, the per-call ``llm_calls`` table is absent, and the Usage
page still renders the totals without any prompt or answer text. The fake
provider is the one permitted boundary fake.
"""

from typing import TYPE_CHECKING
from uuid import UUID

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.knowledge.e2e.helpers import (
    DATABASE,
    create_chapter,
    create_novel,
    delete_novel,
    enqueue_consistency,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.jobs import wait_for_job
from app.kernel.testing.stack import API_URL, WEB_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL
SHELF_TITLE = t("writing.shelf.title")
PROSE_ONE = "Mira ist 34 und kennt das Dorf."
PROSE_TWO = "Später steht geschrieben: Mira ist 37 und will fort."
PROMPT_MARKER = "PURPOSE: check-consistency"


def _seed_book(title: str) -> tuple[str, str, str]:
    """One book, two contradicting chapters, a settled check run.

    Returns (novel_id, job_id, run_id) through the real API doors."""
    novel = create_novel(title)
    novel_id = str(novel["id"])
    first = create_chapter(novel_id, "Ankunft")
    write_scene(str(first["id"]), PROSE_ONE)
    second = create_chapter(novel_id, "Später")
    write_scene(str(second["id"]), PROSE_TWO)
    job_id = enqueue_consistency(novel_id)
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        job = wait_for_job(client, job_id)
    assert job["status"] == "done", job
    run_id = str(job["result"]["run_id"])
    return novel_id, job_id, run_id


def _buckets() -> list[tuple[object, ...]]:
    return rows(
        DATABASE,
        "SELECT user_id, day, task_key, provider_kind, model, calls, errors,"
        " input_tokens, input_tokens_unknown, output_tokens, output_tokens_unknown,"
        " cost_usd, priced_calls FROM llm_usage_daily"
        " ORDER BY user_id, day, task_key, provider_kind, model",
    )


def test_deleting_a_book_removes_its_ai_data_and_keeps_anonymous_totals(
    page: Page, installed: Stack
) -> None:
    novel_a, job_a, run_a = _seed_book("Buch Alpha")
    novel_b, job_b, run_b = _seed_book("Buch Beta")

    # Both books and their runs exist before deletion.
    page.goto(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    expect(page.get_by_role("heading", name="Buch Alpha", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Buch Beta", exact=True)).to_be_visible()

    buckets_before = _buckets()
    assert buckets_before
    assert rows(
        DATABASE,
        "SELECT count(*) FROM jobs WHERE payload->>'novel_id' = :novel_id",
        {"novel_id": novel_a},
    ) == [(1,)]
    assert rows(
        DATABASE,
        "SELECT count(*) FROM jobs WHERE payload->>'novel_id' = :novel_id",
        {"novel_id": novel_b},
    ) == [(1,)]
    [b_snapshot] = rows(
        DATABASE,
        "SELECT usage_calls, usage_errors, usage_input_tokens, usage_output_tokens,"
        " usage_cost_usd, usage_latency_ms FROM analysis_runs WHERE id = :run_id",
        {"run_id": UUID(run_b)},
    )
    assert b_snapshot[0] >= 1

    # Delete book A through the product's delete door.
    delete_novel(novel_a)

    # No per-call table and no book-A AI rows remain; book B's rows survive.
    assert rows(DATABASE, "SELECT to_regclass('public.llm_calls')") == [(None,)]
    assert rows(
        DATABASE,
        "SELECT count(*) FROM analysis_runs WHERE novel_id = :novel_id",
        {"novel_id": UUID(novel_a)},
    ) == [(0,)]
    assert rows(
        DATABASE,
        "SELECT count(*) FROM jobs WHERE payload->>'novel_id' = :novel_id",
        {"novel_id": novel_a},
    ) == [(0,)]
    assert rows(
        DATABASE, "SELECT count(*) FROM novels WHERE id = :novel_id", {"novel_id": UUID(novel_a)}
    ) == [(0,)]
    assert rows(
        DATABASE,
        "SELECT count(*) FROM jobs WHERE payload->>'novel_id' = :novel_id",
        {"novel_id": novel_b},
    ) == [(1,)]
    assert rows(
        DATABASE,
        "SELECT usage_calls, usage_errors, usage_input_tokens, usage_output_tokens,"
        " usage_cost_usd, usage_latency_ms FROM analysis_runs WHERE id = :run_id",
        {"run_id": UUID(run_b)},
    ) == [b_snapshot]
    assert rows(
        DATABASE,
        "SELECT count(*) FROM analysis_runs WHERE id = :run_id",
        {"run_id": UUID(run_a)},
    ) == [(0,)]

    # Anonymous totals are unchanged; no prompt/answer/subject column exists.
    assert _buckets() == buckets_before
    forbidden = {
        row[0]
        for row in rows(
            DATABASE,
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_schema = 'public'"
            " AND table_name IN ('llm_usage_daily', 'llm_attempt_keys')",
        )
    } & {
        "prompt_text",
        "response_text",
        "prompt_key",
        "novel_id",
        "run_id",
        "job_id",
        "profile_id",
        "error",
        "truncated",
    }
    assert forbidden == set()

    # No surviving table's text or JSON column carries prompt text either.
    # Book B's prose legitimately remains, so only the prompt marker is banned.
    text_columns = rows(
        DATABASE,
        "SELECT table_name, column_name FROM information_schema.columns"
        " WHERE table_schema = 'public'"
        " AND table_name IN (SELECT table_name FROM information_schema.tables"
        "   WHERE table_schema = 'public' AND table_type = 'BASE TABLE')"
        " AND data_type IN ('text', 'character varying', 'json', 'jsonb')"
        " ORDER BY table_name, column_name",
    )
    for table, column in text_columns:
        query = f'SELECT count(*) FROM "{table}" WHERE CAST("{column}" AS text) LIKE :marker'  # noqa: S608
        assert rows(DATABASE, query, {"marker": f"%{PROMPT_MARKER}%"}) == [(0,)], (
            table,
            column,
        )

    # The shelf shows book B and no book A.
    page.goto(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    expect(page.get_by_role("heading", name="Buch Beta", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Buch Alpha", exact=True)).to_have_count(0)
    assert_accessible(page)

    # Book B's run still reads its snapshot and carries no per-call list.
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        detail = client.get(f"/api/knowledge/runs/{run_b}")
        runs_b = client.get(f"/api/knowledge/novels/{novel_b}/runs")
    assert detail.status_code == 200 and runs_b.status_code == 200
    body = detail.json()
    assert "calls" not in body
    assert body["usage"]["calls"] >= 1
    assert len(runs_b.json()) == 1

    # UsagePage renders the anonymous totals without prompt/answer text.
    page.goto(f"{BASE}/settings/usage")
    expect(page.get_by_test_id("usage-page")).to_be_visible()
    expect(page.get_by_test_id("usage-total-row")).to_be_visible()
    task_row = page.locator(
        '[data-testid="usage-task-row"][data-task-key="knowledge.check-consistency"]'
    )
    expect(task_row).to_be_visible()
    content = page.content()
    assert PROSE_ONE not in content and PROSE_TWO not in content
    assert PROMPT_MARKER not in content
    assert_accessible(page)

    # Both settled jobs were real jobs before deletion; the kept B job still exists.
    assert job_a != job_b
    assert rows(
        DATABASE, "SELECT count(*) FROM jobs WHERE id = :job_id", {"job_id": UUID(job_b)}
    ) == [(1,)]
