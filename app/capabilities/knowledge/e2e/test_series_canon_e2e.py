"""Shared series canon on the real stack (Contract 2.6 Task 3): browser,
API and Postgres.

A character born in Volume 1 is promoted to series canon from the
dossiers, stands badged in Volume 2's dossiers and lore graph, takes a
volume overlay that leaves Volume 1 reading the base canon, refuses a
demote while the overlay stands, refuses the series delete the same way
on the canvas - and once the overlay is removed, the series deletes
with the canon demoted into Volume 2. The character's voice survives
deleting the original volume.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import pytest
from playwright.sync_api import Page, expect

from app.capabilities.knowledge.e2e.helpers import (
    BOOT_TIMEOUT,
    DATABASE,
    assign_continuation_to_standin,
    create_chapter,
    create_entity,
    create_novel,
    list_entities,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.fixtures import api_client
from app.kernel.testing.jobs import wait_for_job
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t
from app.kernel.testing.vendor import ChatVendor, chat_vendor

if TYPE_CHECKING:
    import httpx

    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL
NAME = "Mira Kanon"
BASE_TEXT = "Die ursprüngliche Kanon-Fassung."
OVERLAY_TEXT = "Die Band-zwei-Fassung."
SERIES_BADGE = t("knowledge.canon.seriesBadge")
OVERLAY_BADGE = t("knowledge.canon.overlayBadge")
CHARACTER = t("knowledge.type.character")
SETTLE_TIMEOUT = 20_000


def _api(method: str, path: str, **kwargs: Any) -> httpx.Response:
    with api_client() as client:
        return client.request(method, path, **kwargs)


def _standin_prompt(vendor: ChatVendor) -> str:
    """The prompt text the configured stand-in received in its latest call."""
    body = cast("dict[str, object] | None", vendor.last["body"])
    if body is None:
        return ""
    contents: list[str] = []
    for message in cast("list[object]", body.get("messages", [])):
        if isinstance(message, dict):
            content = cast("dict[str, object]", message).get("content")
            if isinstance(content, str):
                contents.append(content)
    return "\n".join(contents)


def _series_with_volumes() -> tuple[str, str, str]:
    """One series and its two novels, linked through the writing API."""
    created = _api("POST", "/api/writing/series", json={"title": "Echo-Chroniken"})
    created.raise_for_status()
    series_id = str(created.json()["id"])
    vol1_id = str(create_novel("Band Eins")["id"])
    vol2_id = str(create_novel("Band Zwei")["id"])
    for novel_id, number in ((vol1_id, 1), (vol2_id, 2)):
        linked = _api(
            "PATCH",
            f"/api/writing/novels/{novel_id}",
            json={"series_id": series_id, "series_volume": number},
        )
        linked.raise_for_status()
    return series_id, vol1_id, vol2_id


def _goto_dossiers(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}/knowledge/dossiers")
    expect(page.get_by_test_id("dossiers-page")).to_be_visible(timeout=BOOT_TIMEOUT)


def _select_card(page: Page, name: str) -> None:
    page.get_by_role("button", name=f"{name}, {CHARACTER}", exact=True).click()
    expect(page.get_by_test_id("entity-dossier")).to_be_visible(timeout=BOOT_TIMEOUT)


def test_shared_series_canon_promote_override_demote_and_safe_delete(
    page: Page, installed: Stack
) -> None:
    series_id, vol1_id, vol2_id = _series_with_volumes()
    hero = create_entity(vol1_id, name=NAME, entity_type="character", content=BASE_TEXT)
    hero_id = str(hero["id"])

    # Save the voice in Volume 1 before promoting its character.
    _goto_dossiers(page, vol1_id)
    _select_card(page, NAME)
    voice = page.get_by_test_id("entity-dossier").get_by_label(t("knowledge.voiceProfile.want"))
    voice.fill("Den Weg nach Hause finden")
    with page.expect_response(
        lambda response: (
            response.request.method == "PATCH" and response.url.endswith("/voice-profile")
        )
    ) as saved:
        page.get_by_test_id("dossier-voice-profile-save").click()
    assert saved.value.ok

    # Promote from Volume 1's dossiers: the row stands as series canon.
    page.get_by_test_id("dossier-promote").click()
    expect(page.get_by_test_id("dossier-series-badge")).to_contain_text(SERIES_BADGE)

    # Volume 2 sees the same row badged, in the dossiers and the graph.
    _goto_dossiers(page, vol2_id)
    _select_card(page, NAME)
    card = page.get_by_test_id("dossier-card").filter(has_text=NAME)
    expect(card).to_contain_text(SERIES_BADGE)
    page.goto(f"{BASE}/novels/{vol2_id}/knowledge/graph")
    expect(page.get_by_test_id("graph-page")).to_be_visible(timeout=BOOT_TIMEOUT)
    node = page.get_by_test_id("graph-node").filter(has_text=NAME)
    expect(node).to_contain_text(SERIES_BADGE)

    # The Volume 2 overlay shadows the canon there only.
    overlay = _api(
        "POST",
        f"/api/knowledge/novels/{vol2_id}/entities/{hero_id}/override",
        json={"content": OVERLAY_TEXT},
    )
    overlay.raise_for_status()
    overlay_id = str(overlay.json()["id"])

    # Demoting into the overlaying target is refused naming that volume
    # (Greptile F2), through the real API and database.
    target_blocked = _api(
        "POST",
        f"/api/knowledge/entities/{hero_id}/demote",
        json={"target_novel_id": vol2_id},
    )
    assert target_blocked.status_code == 409, target_blocked.text
    assert target_blocked.json()["blockers"] == [
        {"novel_id": vol2_id, "count": 1, "overlay_count": 1, "relation_count": 0}
    ]

    _goto_dossiers(page, vol2_id)
    _select_card(page, NAME)
    expect(page.get_by_test_id("entity-dossier")).to_contain_text(OVERLAY_TEXT)
    expect(page.get_by_test_id("dossier-overlay-badge")).to_contain_text(OVERLAY_BADGE)

    _goto_dossiers(page, vol1_id)
    _select_card(page, NAME)
    expect(page.get_by_test_id("entity-dossier")).to_contain_text(BASE_TEXT)

    # The dossier's own demote door surfaces the refusal in the UI
    # (fix round 1): the conflict sentence stands under the canon row.
    page.get_by_test_id("dossier-demote").click()
    conflict = page.get_by_test_id("dossier-canon-conflict")
    expect(conflict).to_be_visible()
    expect(conflict).to_contain_text("Herabstufen blockiert")

    # Demote while the overlay stands: the typed 409, nothing moved.
    blocked = _api(
        "POST",
        f"/api/knowledge/entities/{hero_id}/demote",
        json={"target_novel_id": vol1_id},
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["blockers"][0]["novel_id"] == vol2_id

    # The canvas refuses the same demote on series delete, with its
    # blocked sentence in the open and the series untouched.
    page.goto(f"{BASE}/series/{series_id}")
    expect(page.get_by_test_id("series-canon-row")).to_contain_text(NAME)
    assert_accessible(page)
    page.get_by_role("button", name=t("writing.series.delete"), exact=True).click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog.get_by_test_id("series-delete-canon-demote")).to_be_visible()
    dialog.get_by_role("button", name=t("writing.series.deleteConfirm"), exact=True).click()
    expect(page.get_by_test_id("series-delete-blocked")).to_be_visible()
    still_there = _api("GET", f"/api/writing/series/{series_id}")
    assert still_there.status_code == 200, still_there.text

    # Clear the overlay, then delete the series and move the canon to Volume 2.
    removed = _api("DELETE", f"/api/knowledge/entities/{overlay_id}")
    removed.raise_for_status()

    page.goto(f"{BASE}/series/{series_id}")
    page.get_by_role("button", name=t("writing.series.delete"), exact=True).click()
    dialog = page.get_by_role("alertdialog")
    dialog.get_by_test_id("series-delete-demote-target").select_option(vol2_id)
    dialog.get_by_role("button", name=t("writing.series.deleteConfirm"), exact=True).click()
    page.wait_for_url(f"{BASE}/", timeout=BOOT_TIMEOUT)

    gone = _api("GET", f"/api/writing/series/{series_id}")
    assert gone.status_code == 404
    vol1 = _api("GET", f"/api/writing/novels/{vol1_id}")
    vol1.raise_for_status()
    assert vol1.json()["series_id"] is None
    preserved = [row for row in list_entities(vol2_id) if row["name"] == NAME]
    assert len(preserved) == 1
    assert preserved[0]["scope"] == "volume"
    assert preserved[0]["novel_id"] == vol2_id

    _api("DELETE", f"/api/writing/novels/{vol1_id}").raise_for_status()
    _goto_dossiers(page, vol2_id)
    _select_card(page, NAME)
    expect(voice).to_have_value("Den Weg nach Hause finden")


def test_cross_volume_continuation_and_consistency_check_against_series_canon(
    page: Page, installed: Stack
) -> None:
    """Task 4 (Decision 5 = A): a character promoted in Volume 1 rides into
    Volume 2's continuation prompt as labelled series canon, Volume 1's
    blurb rides as a prior-volume entry, and Volume 2's consistency check —
    grounded on the same effective canon — files its finding with evidence
    and a full run record."""
    _series_id, vol1_id, vol2_id = _series_with_volumes()

    blurbed = _api(
        "PATCH", f"/api/writing/novels/{vol1_id}", json={"blurb": "Der erste Band endet am Hafen."}
    )
    blurbed.raise_for_status()

    hero = create_entity(
        vol1_id, name="Mira", entity_type="character", content="Kanon aus Band eins."
    )
    promoted = _api("POST", f"/api/knowledge/entities/{hero['id']}/promote")
    promoted.raise_for_status()
    assert promoted.json()["scope"] == "series"

    chapter1 = create_chapter(vol2_id, "Ankunft")
    scene1 = write_scene(str(chapter1["id"]), "Mira blickt auf den Hafen. Mira ist 34 Jahre alt.")
    chapter2 = create_chapter(vol2_id, "Später")
    write_scene(str(chapter2["id"]), "Mira ist 37 und will fort.")

    # The continuation stream in Volume 2 completes against the real
    # backend, and the provider-boundary request carries the shared canon
    # and the earlier volume's blurb.
    with chat_vendor() as vendor:
        assign_continuation_to_standin(vendor.base_url)
        streamed = _api("POST", f"/api/writing/scenes/{scene1['id']}/continue")
        assert streamed.status_code == 200, streamed.text
        assert "event: done" in streamed.text
        assert "event: error" not in streamed.text
        prompt = _standin_prompt(vendor)
        assert "Mira (character · Series Canon)" in prompt
        assert "Prior volumes:" in prompt
        assert "Der erste Band endet am Hafen." in prompt
    assert rows(
        DATABASE,
        "SELECT calls, errors FROM llm_usage_daily WHERE task_key = 'writing.continuation'",
    ) == [(1, 0)]

    # The dock's check on Volume 2: one job, one run, one finding — with
    # its evidence spans resolved against the Volume 2 scenes it read.
    page.goto(f"{BASE}/novels/{vol2_id}")
    page.get_by_role("group", name=t("writing.workspace.dock.tabs")).get_by_role(
        "button", name=t("knowledge.dockTitle")
    ).click()
    expect(page.get_by_test_id("knowledge-dock")).to_be_visible(timeout=BOOT_TIMEOUT)
    with page.expect_response(
        lambda r: "/api/knowledge/consistency/" in r.url and r.request.method == "POST"
    ) as accepted:
        page.get_by_role("button", name=t("knowledge.check-consistency.title")).click()
    job_id = str(accepted.value.json()["job_id"])
    with api_client() as client:
        job = wait_for_job(client, job_id)
    assert job["status"] == "done", job

    finding_card = page.get_by_test_id("knowledge-finding")
    expect(finding_card).to_have_count(1, timeout=SETTLE_TIMEOUT)
    expect(finding_card).to_contain_text("Mira: 34 vs. 37")
    assert_accessible(page)

    [(prompt_version, schema_version, run_novel_id)] = rows(
        DATABASE,
        "SELECT prompt_version, schema_version, novel_id FROM analysis_runs"
        " WHERE novel_id = :novel_id",
        {"novel_id": vol2_id},
    )
    assert prompt_version and schema_version
    assert str(run_novel_id) == vol2_id
    assert rows(DATABASE, "SELECT count(*) FROM evidence_spans") == [(2,)]
    assert rows(DATABASE, "SELECT count(*) FROM finding_evidence") == [(2,)]

    findings = _api("GET", f"/api/knowledge/novels/{vol2_id}/findings")
    findings.raise_for_status()
    [finding_row] = findings.json()
    assert [entry["quote"] for entry in finding_row["evidence"]] == [
        "Mira ist 34",
        "Mira ist 37",
    ]
