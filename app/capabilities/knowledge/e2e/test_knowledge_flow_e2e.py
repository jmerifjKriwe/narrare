# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The knowledge flow on the real stack (W5 Task 7): the wave's gate.

Seed a novel → upload a document on the sources page → extraction runs →
suggestions appear in the dock → accept → the entity stands in the graph and
as a dock chip → the chip opens its dossier → the consistency check files a
finding → acknowledge. The fake provider is the one permitted boundary fake
(rule 2): its extraction derives the proposals from the seeded prose's
capitalized names, its check derives a contradiction from a name carrying two
numbers — so the prose alone steers every answer the legs assert on. The
document upload rides the real multipart door and the real chunking; the
extraction reads the MANUSCRIPT (the chapter's scenes), never the archive —
the two are the capability's separate real paths, and the flow drives both.

The transient busy faces („Extraktion läuft…", „Prüfung läuft…") are pinned
race-free by the vitest suite's controllable job answers; on the real lane the
job can settle before a browser assertion lands, so these legs pin the
settled truth the busy face promises — the refetched queue — never the
transient ink itself (a timing assertion here would be a flake by
construction). The database reads at the end are the server's own truth:
entities, edges, consumed suggestions, the acknowledged finding, the audit.
"""

import re
from itertools import pairwise
from typing import TYPE_CHECKING, Any
from uuid import UUID

import httpx
import pytest
from playwright.sync_api import Page, Request, Response, expect

from app.capabilities.knowledge.e2e.helpers import (
    DATABASE,
    api_client,
    create_chapter,
    create_novel,
    seed_canon,
    set_theme,
    update_scene,
    write_scene,
)
from app.capabilities.knowledge.prompts import BODY_LIMIT
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.jobs import wait_for_job
from app.kernel.testing.stack import API_URL, WEB_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

# One chapter, one scene: the extraction's target is unambiguous, and the
# check's contradiction lives in the same passage. The fake's capitalized-word
# rule names exactly Mira and Kavic (ist/trifft/wartet are lowercase); its
# (name, number) rule reads „Mira ist 34" against „Mira ist 35".
FLOW_PROSE = "Mira ist 34. Mira trifft Kavic. Mira ist 35. Kavic wartet."
FINDING_SUMMARY = "Mira: 34 vs. 35"
FINDING_DETAIL = '"Mira ist 34" vs. "Mira ist 35"'

# §11.3a: the marked scene. The stored bytes stay 32; the join reads the
# 26-character normal form, so the fake's two names arrive from marked prose.
MARKED_PROSE = "*Mira* ist 34. **Kavic** wartet."
assert len(MARKED_PROSE) == 32

# The job lane's settle: the worker's idle sleep is 0.5 s, the dock's poll
# 1 s, and the settle refetches the queue before the busy face lifts. The
# ceiling bounds the whole chain under load — it waits on the async contract,
# it does not paper over a race.
SETTLE_TIMEOUT = 20_000


def _seed_flow_novel() -> tuple[str, str]:
    """The book, its one chapter and the prose both jobs read."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    chapter_id = str(chapter["id"])
    write_scene(chapter_id, FLOW_PROSE)
    return novel_id, chapter_id


def _seed_marked_novel() -> tuple[str, str]:
    """One book, one chapter, exactly one marked scene — the §11.3 fixture.

    One scene per chapter keeps the extraction's joined prose unambiguous:
    the `chars` fact is the join's length (the normal form, 26), never the
    stored bytes (32)."""
    novel = create_novel("Das Malbuch")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    chapter_id = str(chapter["id"])
    write_scene(chapter_id, MARKED_PROSE)
    return novel_id, chapter_id


def _open_dock(page: Page, novel_id: str) -> None:
    """The workspace's Wissen tab — the dock registry's own door."""
    page.goto(f"{BASE}/novels/{novel_id}")
    page.get_by_role("group", name=t("writing.workspace.dock.tabs")).get_by_role(
        "button", name=t("knowledge.dockTitle")
    ).click()
    expect(page.get_by_test_id("knowledge-dock")).to_be_visible()


def test_the_knowledge_flow_runs_end_to_end(page: Page, installed: Stack) -> None:
    """Upload → extraction → accept → graph + chip → check → acknowledge,
    on the real UI, the real API and the real Postgres — and the database
    carries exactly what the faces claimed."""
    novel_id, _chapter_id = _seed_flow_novel()

    # --- The sources leg: the archive takes the document -------------------
    page.goto(f"{BASE}/novels/{novel_id}/knowledge/sources")
    expect(page.get_by_test_id("sources-page")).to_be_visible()
    expect(page.get_by_test_id("sources-empty")).to_be_visible()
    page.get_by_test_id("sources-file-input").set_input_files(
        {"name": "Notizen.md", "mimeType": "text/markdown", "buffer": b"Mira und Kavic im Hafen."}
    )
    document = page.get_by_test_id("sources-document")
    expect(document).to_be_visible(timeout=SETTLE_TIMEOUT)
    expect(document).to_contain_text("Notizen.md")
    expect(document).to_contain_text("1 Chunk")
    assert rows(DATABASE, "SELECT title FROM documents") == [("Notizen.md",)]
    assert rows(DATABASE, "SELECT count(*) FROM chunks") == [(1,)]

    # --- The dock's honest empty faces --------------------------------------
    _open_dock(page, novel_id)
    expect(page.get_by_test_id("knowledge-entities-empty")).to_be_visible()
    expect(page.get_by_test_id("knowledge-suggestions-empty")).to_be_visible()
    expect(page.get_by_test_id("knowledge-empty")).to_be_visible()
    # The extraction's target note names the chapter the job will read.
    expect(page.get_by_text("Durchsucht: Ankunft")).to_be_visible()

    # --- Extraction: the fake's proposals arrive for review -----------------
    page.get_by_role("button", name=t("knowledge.dock.extract")).click()
    cards = page.get_by_test_id("knowledge-suggestion")
    expect(cards).to_have_count(2, timeout=SETTLE_TIMEOUT)
    # The card's anchor is its h3 — a proposal's relation lines name the
    # OTHER entity, so a text filter alone matches both cards.
    mira_card = cards.filter(has=page.get_by_role("heading", name="Mira", exact=True, level=3))
    expect(mira_card).to_contain_text(t("knowledge.dock.suggestion"))
    expect(mira_card).to_contain_text(t("knowledge.type.character"))
    expect(mira_card).to_contain_text("Mira appears in the chapter.")
    expect(mira_card).to_contain_text("→ Kavic · Verbunden mit")
    # The card's type badge is measured while the card stands; the pass at
    # the flow's end runs on the settled empty queue (#1192).
    assert_accessible(page)

    # --- Accept: the entity is born, the skipped relation announced once ----
    mira_card.get_by_role("button", name=t("knowledge.dock.accept")).click()
    chips = page.get_by_test_id("knowledge-entity-chip")
    expect(chips.filter(has_text="Mira")).to_be_visible(timeout=SETTLE_TIMEOUT)
    expect(page.get_by_text("Eine Beziehung konnte nicht gesetzt werden: Kavic")).to_be_visible()
    # The consumed proposal leaves the queue; its sibling stays live.
    expect(cards).to_have_count(1)
    expect(cards.get_by_role("heading", name="Kavic", level=3)).to_be_visible()

    kavic_card = cards.filter(has=page.get_by_role("heading", name="Kavic", exact=True, level=3))
    kavic_card.get_by_role("button", name=t("knowledge.dock.accept")).click()
    expect(chips.filter(has_text="Kavic")).to_be_visible(timeout=SETTLE_TIMEOUT)
    # The clean accept clears the standing note — it belonged to the one
    # decision that earned it (D8: announced once, persisted nowhere).
    expect(page.get_by_text("Eine Beziehung konnte nicht gesetzt werden: Kavic")).to_have_count(0)
    expect(page.get_by_test_id("knowledge-suggestions-empty")).to_be_visible()
    expect(page.get_by_text("2 Entitäten")).to_be_visible()

    # --- The chip is a door: the graph opens on the entity's dossier --------
    chips.filter(has_text="Mira").click()
    expect(page).to_have_url(re.compile(r"/knowledge/graph\?entity="))
    expect(page.get_by_test_id("graph-page")).to_be_visible()
    dossier = page.get_by_test_id("entity-dossier")
    expect(dossier).to_be_visible()
    expect(dossier.get_by_role("heading", name="Mira")).to_be_visible()
    expect(dossier).to_contain_text("Mira appears in the chapter.")
    # The accepted canon: two nodes, the one edge whose target stood at
    # accept time (Kavic → Mira; Mira's own proposal skipped while Kavic
    # was still pending).
    expect(page.get_by_test_id("graph-node")).to_have_count(2)
    expect(page.get_by_test_id("graph-edge")).to_have_count(1)
    expect(page.get_by_test_id("graph-edge")).to_have_attribute(
        "aria-label", "Kavic → Mira, Verbunden mit"
    )

    # --- The check: a finding reads the manuscript's truth ------------------
    _open_dock(page, novel_id)
    page.get_by_role("button", name=t("knowledge.check-consistency.title")).click()
    finding = page.get_by_test_id("knowledge-finding")
    expect(finding).to_have_count(1, timeout=SETTLE_TIMEOUT)
    expect(finding).to_contain_text(FINDING_SUMMARY)
    expect(finding).to_contain_text(FINDING_DETAIL)
    expect(finding).to_contain_text(t("knowledge.dock.conflict"))
    expect(page.get_by_text("1 offener Befund")).to_be_visible()
    # The workspace header's badge reads the same queue (the #866 family).
    expect(page.get_by_test_id("dock-findings-badge")).to_have_attribute(
        "aria-label", "1 offener Befund"
    )
    # The finding's status badge is measured while the card stands, before
    # the acknowledge consumes it (#1192).
    assert_accessible(page)

    # --- Acknowledge: consumed, the text stays as it is ---------------------
    finding.get_by_role("button", name=t("knowledge.dock.acknowledge")).click()
    expect(page.get_by_test_id("knowledge-empty")).to_be_visible(timeout=SETTLE_TIMEOUT)
    expect(page.get_by_text("0 offene Befunde")).to_be_visible()
    expect(page.get_by_test_id("dock-findings-badge")).to_have_attribute(
        "aria-label", "0 offene Befunde"
    )
    assert_accessible(page)

    # --- The server's truth --------------------------------------------------
    assert rows(DATABASE, "SELECT name, type FROM entities ORDER BY created_at") == [
        ("Mira", "character"),
        ("Kavic", "location"),
    ]
    assert rows(
        DATABASE,
        "SELECT f.name, t.name, r.relation_type FROM entity_relations r"
        " JOIN entities f ON f.id = r.from_entity_id"
        " JOIN entities t ON t.id = r.to_entity_id",
    ) == [("Kavic", "Mira", "related_to")]
    assert rows(DATABASE, "SELECT name, status FROM entity_suggestions ORDER BY created_at") == [
        ("Mira", "accepted"),
        ("Kavic", "accepted"),
    ]
    assert rows(DATABASE, "SELECT summary, status FROM consistency_findings") == [
        (FINDING_SUMMARY, "acknowledged")
    ]
    # Both jobs booked anonymously: the fake tier, free, named for the tasks.
    assert rows(
        DATABASE,
        "SELECT task_key, provider_kind, errors, cost_usd FROM llm_usage_daily"
        " WHERE task_key IN ('knowledge.extract-entities', 'knowledge.check-consistency')"
        " ORDER BY task_key",
    ) == [
        ("knowledge.check-consistency", "fake", 0, 0.0),
        ("knowledge.extract-entities", "fake", 0, 0.0),
    ]


def test_an_extraction_survives_a_marked_scene(page: Page, installed: Stack) -> None:
    """§11.3a: the job reads the normal form, so a marked scene feeds it —
    both suggestions arrive, and the marked bytes stay stored untouched."""
    novel_id, _chapter_id = _seed_marked_novel()
    page.goto(f"{BASE}/novels/{novel_id}/knowledge")
    expect(page.get_by_test_id("knowledge-dock")).to_be_visible()
    # The settled empty dock face clears the floor with the marked scene
    # seeded; the type badge chip is measured in the flow leg while the
    # suggestion card stands, and on the dark tokens in the dark dock leg.
    assert_accessible(page)
    page.get_by_role("button", name=t("knowledge.dock.extract")).click()
    cards = page.get_by_test_id("knowledge-suggestion")
    expect(cards).to_have_count(2, timeout=SETTLE_TIMEOUT)
    mira = cards.filter(has=page.get_by_role("heading", name="Mira", exact=True, level=3))
    kavic = cards.filter(has=page.get_by_role("heading", name="Kavic", exact=True, level=3))
    expect(mira).to_contain_text(t("knowledge.dock.suggestion"))
    expect(kavic).to_contain_text(t("knowledge.dock.suggestion"))
    # The job's reading never touched the stored bytes: both pairs stay.
    assert rows(DATABASE, "SELECT body FROM scenes") == [(MARKED_PROSE,)]

    # Contract 2.1: the extraction run is readable like a check run — one
    # usage record, its outcome, and no findings (suggestions are its result).
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        listed = client.get(
            f"/api/knowledge/novels/{novel_id}/runs",
            params={"analysis": "knowledge.extract-entities"},
        )
    listed.raise_for_status()
    [run] = listed.json()
    assert run["status"] == "done"
    assert run["prompt_key"] == "knowledge.extract-entities"
    assert run["outcome"]["suggestions"] == 2
    assert run["usage"]["calls"] == 1 and run["usage"]["errors"] == 0
    assert run["sources_count"] == 1
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        detail = client.get(f"/api/knowledge/runs/{run['id']}")
    detail.raise_for_status()
    body = detail.json()
    assert body["findings"] == []
    assert "calls" not in body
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
        {"run_id": UUID(str(run["id"]))},
    )[0]
    assert body["usage"] == {
        "calls": snapshot_calls,
        "errors": snapshot_errors,
        "input_tokens": snapshot_in,
        "output_tokens": snapshot_out,
        "cost_usd": snapshot_cost,
        "latency_ms": snapshot_latency,
    }


def test_a_discarded_suggestion_creates_nothing(page: Page, installed: Stack) -> None:
    """Discard consumes the proposal without creating an entity — the queue
    shrinks, the canon stays empty, and the row records the decision."""
    novel_id, _chapter_id = _seed_flow_novel()
    page.goto(f"{BASE}/novels/{novel_id}/knowledge")
    expect(page.get_by_test_id("knowledge-dock")).to_be_visible()
    page.get_by_role("button", name=t("knowledge.dock.extract")).click()
    cards = page.get_by_test_id("knowledge-suggestion")
    expect(cards).to_have_count(2, timeout=SETTLE_TIMEOUT)

    # The card's anchor is its h3 — a proposal's relation lines name the
    # other entity, so a text filter alone matches both cards.
    mira = cards.filter(has=page.get_by_role("heading", name="Mira", exact=True, level=3))
    mira.get_by_role("button", name=t("knowledge.dock.discard")).click()
    expect(cards).to_have_count(1, timeout=SETTLE_TIMEOUT)
    expect(page.get_by_test_id("knowledge-entities-empty")).to_be_visible()
    assert rows(DATABASE, "SELECT count(*) FROM entities") == [(0,)]
    assert rows(DATABASE, "SELECT name, status FROM entity_suggestions ORDER BY created_at") == [
        ("Mira", "discarded"),
        ("Kavic", "pending"),
    ]


def test_a_book_without_chapters_offers_no_extraction(page: Page, installed: Stack) -> None:
    """No chapter, no trigger: the honest note stands instead of a button
    that would enqueue nothing."""
    novel = create_novel("Ein unbeschriebenes Werk")
    page.goto(f"{BASE}/novels/{novel['id']}/knowledge")
    expect(page.get_by_test_id("knowledge-dock")).to_be_visible()
    expect(page.get_by_text(t("knowledge.dock.noChapters"))).to_be_visible()
    expect(page.get_by_role("button", name=t("knowledge.dock.extract"))).to_have_count(0)


LONG_PROSE = "über uns " * 2600 + " Mira ist 34. Mira ist 35. Zephir wartet."
assert LONG_PROSE.index("Zephir") > BODY_LIMIT

# The German face's own one-call dialog sentence (knowledge.dock.planBody, count 1).
ONE_CALL_BODY = "1 Modellaufruf liest den Text vollständig."


def _extraction_plan(novel_id: str, chapter_id: str) -> dict[str, Any]:
    """The server's current extraction preview — the plan the dock will refresh to."""
    with api_client() as client:
        response = client.get(
            f"/api/knowledge/extraction/{novel_id}/plan", params={"chapter_id": chapter_id}
        )
    response.raise_for_status()
    plan: dict[str, Any] = response.json()
    return plan


def _extraction_plan_runs(novel_id: str) -> list[dict[str, Any]]:
    """The novel's extraction runs, as the dock's history reads them."""
    with api_client() as client:
        listed = client.get(
            f"/api/knowledge/novels/{novel_id}/runs",
            params={"analysis": "knowledge.extract-entities"},
        )
    listed.raise_for_status()
    runs: list[dict[str, Any]] = listed.json()
    return runs


def _extraction_usage_calls() -> int:
    """Every audited extraction attempt counts, even without a finished run."""
    [(calls,)] = rows(
        DATABASE,
        "SELECT COALESCE(SUM(calls), 0) FROM llm_usage_daily"
        " WHERE task_key = 'knowledge.extract-entities'",
    )
    return int(calls)


def _assert_extraction_completed(novel_id: str, job_id: str, *, calls: int) -> None:
    """Wait for this exact job and verify its own committed successful run."""
    with api_client() as client:
        job = wait_for_job(client, job_id, timeout=30)
    assert job["status"] == "done", job
    assert job["result"]["calls"] == calls
    [run] = [run for run in _extraction_plan_runs(novel_id) if run["id"] == job["result"]["run_id"]]
    assert run["status"] == "done"
    assert run["outcome"]["calls"] == calls


def test_a_long_chapter_confirms_and_runs_extraction(page: Page, installed: Stack) -> None:
    """A chapter past the old bound opens the confirmation dialog first.

    Cancel enqueues nothing and makes zero provider calls; confirm starts the
    job, whose outcome covers the whole prose gap-free and whose proposal
    derives from the marker behind the old 20 000 bound.
    """
    novel = create_novel("Der lange Atem")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    chapter_id = str(chapter["id"])
    scene = write_scene(chapter_id, LONG_PROSE)
    _open_dock(page, novel_id)

    page.get_by_role("button", name=t("knowledge.dock.extract")).click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_be_visible(timeout=SETTLE_TIMEOUT)
    expect(dialog).to_contain_text(t("knowledge.dock.planExtractTitle"))
    expect(dialog).to_contain_text(t("knowledge.dock.planSegments"))
    expect(dialog).to_contain_text(t("knowledge.dock.planConfirm"))
    assert_accessible(page)
    assert rows(DATABASE, "SELECT count(*) FROM jobs") == [(0,)]
    assert rows(DATABASE, "SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows(DATABASE, "SELECT count(*) FROM llm_usage_daily") == [(0,)]

    dialog.get_by_role("button", name=t("knowledge.crud.cancel")).click()
    expect(dialog).to_have_count(0, timeout=SETTLE_TIMEOUT)
    assert rows(DATABASE, "SELECT count(*) FROM jobs") == [(0,)]
    assert rows(DATABASE, "SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows(DATABASE, "SELECT count(*) FROM llm_usage_daily") == [(0,)]

    page.get_by_role("button", name=t("knowledge.dock.extract")).click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_be_visible(timeout=SETTLE_TIMEOUT)
    dialog.get_by_role("button", name=t("knowledge.dock.planConfirm")).click()
    cards = page.get_by_test_id("knowledge-suggestion")
    expect(cards).to_have_count(2, timeout=SETTLE_TIMEOUT)
    expect(
        cards.filter(has=page.get_by_role("heading", name="Zephir", exact=True, level=3))
    ).to_be_visible()
    assert_accessible(page)

    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        listed = client.get(
            f"/api/knowledge/novels/{novel_id}/runs",
            params={"analysis": "knowledge.extract-entities"},
        )
    listed.raise_for_status()
    [run] = listed.json()
    assert run["status"] == "done"
    outcome = run["outcome"]
    assert outcome["calls"] >= 2
    assert outcome["suggestions"] == 2
    segments = outcome["segments"]
    assert segments[0]["start"] == 0
    assert segments[-1]["end"] == len(LONG_PROSE)
    for previous, current in pairwise(segments):
        assert previous["end"] == current["start"]
    assert "".join(LONG_PROSE[s["start"] : s["end"]] for s in segments) == LONG_PROSE
    marker = LONG_PROSE.index("Zephir")
    assert any(segment["start"] <= marker < segment["end"] for segment in segments)
    assert "truncated" not in outcome and "skipped_chapters" not in outcome

    # The stale-preview path through the real dock: the plan changes behind the
    # open dialog, the enqueue refuses the old confirmation before any job
    # exists, the dock refreshes the preview and shows the confirmation again,
    # and only the explicit click starts the refreshed plan. The request count
    # is the proof that nothing was resent on its own — at one pass either.
    enqueues: list[str] = []

    def record(request: Request) -> None:
        if request.url.endswith(f"/api/knowledge/extraction/{novel_id}"):
            enqueues.append(request.method)

    page.on("request", record)
    [jobs_before] = rows(DATABASE, "SELECT count(*) FROM jobs")[0]
    [runs_before] = rows(DATABASE, "SELECT count(*) FROM analysis_runs")[0]

    def extraction_post(response: Response) -> bool:
        return response.request.method == "POST" and response.url.endswith(
            f"/api/knowledge/extraction/{novel_id}"
        )

    # Another long text behind the dialog: a different multi-call plan.
    page.get_by_role("button", name=t("knowledge.dock.extract")).click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_be_visible(timeout=SETTLE_TIMEOUT)
    scene = update_scene(scene["id"], LONG_PROSE + " Noch ein Satz.", scene["body_version"])
    calls_before = _extraction_usage_calls()
    assert calls_before > 0
    with page.expect_response(extraction_post) as stale:
        dialog.get_by_role("button", name=t("knowledge.dock.planConfirm")).click()
    assert stale.value.status == 409
    assert stale.value.json()["detail"]["code"] == "proposal-stale"
    fresh = _extraction_plan(novel_id, chapter_id)
    assert fresh["planned_calls"] >= 2
    last = fresh["segments"][-1]
    # knowledge.dock.planSegment's German face, built here because the key takes parameters.
    last_segment = f"Kapitel 1: Ankunft · Zeichen {last['start']}–{last['end']}"  # noqa: RUF001 — the catalog's own dash
    expect(dialog).to_contain_text(f"{last_segment} · Aufruf {last['call'] + 1}")
    assert enqueues == ["POST"]
    assert rows(DATABASE, "SELECT count(*) FROM jobs") == [(jobs_before,)]
    assert rows(DATABASE, "SELECT count(*) FROM analysis_runs") == [(runs_before,)]
    assert _extraction_usage_calls() == calls_before
    assert_accessible(page)
    with page.expect_response(extraction_post) as confirmed:
        dialog.get_by_role("button", name=t("knowledge.dock.planConfirm")).click()
    assert confirmed.value.status == 202
    _assert_extraction_completed(
        novel_id, confirmed.value.json()["job_id"], calls=fresh["planned_calls"]
    )
    assert _extraction_usage_calls() == calls_before + fresh["planned_calls"]
    assert enqueues == ["POST", "POST"]

    # The scope shrank to one pass behind the dialog: the refreshed one-call
    # plan is shown for confirmation too, never sent on its own.
    page.get_by_role("button", name=t("knowledge.dock.extract")).click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_be_visible(timeout=SETTLE_TIMEOUT)
    scene = update_scene(scene["id"], FLOW_PROSE, scene["body_version"])
    calls_before = _extraction_usage_calls()
    with page.expect_response(extraction_post) as stale:
        dialog.get_by_role("button", name=t("knowledge.dock.planConfirm")).click()
    assert stale.value.status == 409
    assert stale.value.json()["detail"]["code"] == "proposal-stale"
    expect(dialog).to_contain_text(ONE_CALL_BODY)
    # The third POST is the refused stale click itself: nothing followed it.
    assert enqueues == ["POST", "POST", "POST"]
    assert rows(DATABASE, "SELECT count(*) FROM jobs") == [(jobs_before + 1,)]
    assert rows(DATABASE, "SELECT count(*) FROM analysis_runs") == [(runs_before + 1,)]
    assert _extraction_usage_calls() == calls_before
    assert_accessible(page)
    with page.expect_response(extraction_post) as confirmed:
        dialog.get_by_role("button", name=t("knowledge.dock.planConfirm")).click()
    assert confirmed.value.status == 202
    _assert_extraction_completed(novel_id, confirmed.value.json()["job_id"], calls=1)
    assert _extraction_usage_calls() == calls_before + 1
    assert enqueues == ["POST", "POST", "POST", "POST"]


def test_the_dark_dock_face_clears_the_axe_floor(page: Page, installed: Stack) -> None:
    """The settings row's dark theme, adopted at boot: the dock's chips,
    queues and the suggestion card's type badge render on the tokens' dark
    halves and clear the axe floor."""
    set_theme("dark")
    novel_id, chapter_id = _seed_flow_novel()
    seed_canon(novel_id, chapter_id)
    page.goto(f"{BASE}/novels/{novel_id}/knowledge")
    expect(page.get_by_test_id("knowledge-dock")).to_be_visible()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    expect(page.get_by_test_id("knowledge-entity-chip")).to_have_count(2)
    # The settled empty queue's own pass: the chips and empty faces stand
    # here, before the extraction files the cards the live pass measures.
    assert_accessible(page)
    # The type badge's pair fails in both themes (#1192): file the proposals
    # again and measure them while the cards stand. The accept consumed the
    # seeded queue, so this run files fresh rows.
    page.get_by_role("button", name=t("knowledge.dock.extract")).click()
    cards = page.get_by_test_id("knowledge-suggestion")
    expect(cards).to_have_count(2, timeout=SETTLE_TIMEOUT)
    expect(
        cards.filter(has=page.get_by_role("heading", name="Mira", exact=True, level=3))
    ).to_contain_text(t("knowledge.type.character"))
    assert_accessible(page)


def test_the_check_control_is_named_and_described_from_the_operation(
    page: Page, installed: Stack
) -> None:
    """The check control is named by the operation's title and described by
    its purpose and limits through the real browser's accessible description;
    the click starts the check and the dock card clears the axe floor."""
    novel_id, _chapter_id = _seed_flow_novel()
    _open_dock(page, novel_id)
    dock = page.get_by_test_id("knowledge-dock")
    control = dock.get_by_role("button", name=t("knowledge.check-consistency.title"))
    expect(control).to_be_visible()
    expect(control).to_have_accessible_name(t("knowledge.check-consistency.title"))
    expect(control).to_have_accessible_description(
        f"{t('knowledge.check-consistency.purpose')} {t('knowledge.check-consistency.limits')}"
    )
    expect(control).to_be_enabled()
    control.click()
    expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)
    assert_accessible(page)
