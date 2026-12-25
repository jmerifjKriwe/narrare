"""The free chat in the workspace dock on the real stack (stage 1, spec §8.12).

The browser drives the real dock: the ⌘J door, a sourced answer streaming
sources-above then landing sources-below, stop with its restored question,
background running across tab switches and hides, one question with two
answers under regenerate, the conversations list with lazy rows and an
ended read-only face, the ai-disabled failure face and its retry, mode
isolation on the chat side, and the long answer scrolling under a pinned
composer. The fake providers are the one permitted boundary fake; every
face clears the axe WCAG A/AA floor, light and dark.
"""

import re
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import Locator, Page, Request, Response, Route, expect

from app.capabilities.writing.e2e.helpers import (
    DATABASE,
    await_stored_body,
    create_chapter,
    create_novel,
    set_ai_disabled,
    set_theme,
    upload_passage,
    workspace_url,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.stack import API_URL, ATTACH
from app.kernel.testing.texts import t
from app.kernel.testing.vendor import chat_vendor

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(180)]

PROSE = t("writing.workspace.editor.proseLabel")
PLACEHOLDER = t("writing.chat.placeholder")
LOG = "chat-transcript"

# Mirrors AUTOSAVE_DELAY_MS in app/capabilities/writing/web/useAutosave.ts
# (800 ms): the Python E2E cannot import the TypeScript constant, so this named
# copy is the one debounce window the controlled browser clock advances.
AUTOSAVE_DELAY_MS = 800


def _seed() -> str:
    """One book with one scene; return the novel id."""
    novel = create_novel("Das Dock-Buch")
    chapter = create_chapter(str(novel["id"]), "Ankunft")
    write_scene(str(chapter["id"]), "Der Nebel kam von See.", title="Die Szene")
    return str(novel["id"])


def _passage(token: str, words: int = 16) -> str:
    """One corpus passage of at least ``words`` words, single-line, carrying
    the token the question shares with it (the fake answers the first
    source line, in four-word pieces)."""
    base = (
        "Der Leuchtturmwaerter zaehlte " + token + " Boote im Hafen und notierte "
        "jede Ankunft sorgfaeltig im Logbuch der Station"
    )
    text = base
    filler = " und pruefte die Liste gegen das Schichtbuch"
    while len(text.split()) < words:
        text += filler
    return text + "."


def _question(token: str) -> str:
    return f"Wo zaehlte der Leuchtturmwaerter die {token} Boote?"


def _assign_chat_to_standin(
    base_url: str, *, request_timeout: float | None = None
) -> tuple[str, str]:
    """Point chat.ask at the local stand-in; a fake default keeps other tasks answering."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        fake_provider = client.post(
            "/api/settings/providers", json={"name": "E2E Fake", "kind": "fake"}
        )
        assert fake_provider.status_code == 201, fake_provider.text
        fake_model = client.post(
            "/api/settings/models",
            json={
                "name": "E2E Fake Default",
                "provider_id": fake_provider.json()["id"],
                "model": "fake",
            },
        )
        assert fake_model.status_code == 201, fake_model.text
        standin = client.post(
            "/api/settings/providers",
            json={
                "name": "E2E Stand-in",
                "kind": "openai-chat",
                "base_url": base_url,
                "api_key": "sk-e2e-standin",
            },
        )
        assert standin.status_code == 201, standin.text
        payload: dict[str, object] = {
            "name": "E2E Stand-in Model",
            "provider_id": standin.json()["id"],
            "model": "vendor-max",
        }
        if request_timeout is not None:
            payload["request_timeout"] = request_timeout
        model = client.post("/api/settings/models", json=payload)
        assert model.status_code == 201, model.text
        assigned = client.put(
            "/api/settings/assignments/chat.ask",
            json={"profile_id": model.json()["id"]},
        )
        assert assigned.status_code == 200, assigned.text
        return str(model.json()["id"]), str(standin.json()["id"])


def _standin_rows(
    model_id: str,
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    audit = rows(
        DATABASE,
        "SELECT calls, errors FROM llm_usage_daily WHERE task_key = 'chat.ask'",
    )
    marks = rows(
        DATABASE,
        "SELECT last_error_code FROM provider_profiles WHERE id = :id",
        {"id": model_id},
    )
    return audit, marks


def _stored_free_chat_turns(novel_id: str) -> list[Any]:
    """Read every free-chat session's turns through the public chat detail API."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        listed = client.get("/api/chat/sessions", params={"novel_id": novel_id})
        listed.raise_for_status()
        sessions = [
            item
            for item in cast("list[dict[str, Any]]", listed.json()["items"])
            if item["mode"] == "chat.free"
        ]
        assert sessions, "the failed turn's free-chat session is listed"
        turns: list[Any] = []
        for item in sessions:
            detail = client.get(f"/api/chat/sessions/{item['id']}")
            detail.raise_for_status()
            turns.extend(cast("list[Any]", detail.json()["turns"]))
        return turns


def _open_workspace(page: Page, novel_id: str) -> None:
    page.goto(workspace_url(novel_id))
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()


def _open_chat(page: Page) -> Locator:
    chip = page.get_by_role("button", name=re.compile(t("writing.workspace.dock.assistant")))
    expect(chip).to_be_visible()
    chip.click()
    log = page.get_by_test_id(LOG)
    expect(log).to_be_visible()
    return log


def _send(page: Page, question: str) -> Locator:
    composer = page.get_by_label(PLACEHOLDER, exact=True)
    composer.fill(question)
    page.get_by_role("button", name=t("writing.chat.send")).click()
    return composer


def _first_words(text: str) -> str:
    return " ".join(text.split()[:3])


def _bubble(page: Page, text: str) -> Locator:
    return page.get_by_test_id(LOG).locator("[role='status']", has_text=text).last


def _box(locator: Locator):
    # A synchronous bounding_box() read races the re-render that lands
    # a stream's finish (the node is replaced mid-flight and reads
    # box-less under whole-file load): wait natively until the locator
    # stands visible with a layout box, then hand that box to the
    # order assertion. The bounded retry covers a replacement landing
    # between the wait and the read.
    expect(locator).to_be_visible(timeout=15_000)
    for _ in range(50):
        box = locator.bounding_box()
        if box is not None:
            return box
        expect(locator).to_be_visible(timeout=15_000)
    raise AssertionError("locator never gained a layout box")


def _above(upper: Locator, lower: Locator) -> None:
    assert _box(upper)["y"] < _box(lower)["y"]


def _below(upper: Locator, lower: Locator) -> None:
    assert _box(upper)["y"] > _box(lower)["y"]


def _question_count(page: Page, question: str) -> int:
    return page.get_by_test_id(LOG).inner_text().count(question)


def test_the_door_streams_sources_above_then_lands_them_below(page: Page, installed: Stack) -> None:
    """Items 1, 2, 6, 9 (+ dark): tabs and the real door, sources above the
    streaming answer and below the finished one, the conversation
    surviving a reload, and the audit row committed before done."""
    novel_id = _seed()
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    expect(page.get_by_role("button", name=t("knowledge.dockTitle"))).to_be_visible()
    expect(page.get_by_role("button", name=t("writing.narratrixDockTitle"))).to_be_visible()
    expect(page.get_by_test_id("dock-soon-badge")).to_have_count(0)

    log = _open_chat(page)
    expect(log).to_contain_text(t("writing.chat.empty"))
    assert_accessible(page)

    # The keybinding hides and reopens the same face.
    page.keyboard.press("Control+j")
    expect(page.get_by_test_id(LOG)).to_have_count(0)
    page.keyboard.press("Control+j")
    expect(page.get_by_test_id(LOG)).to_be_visible()

    _send(page, question)
    sources = page.get_by_test_id("chat-sources")
    expect(sources).to_be_visible(timeout=15_000)
    # Item 2's pre-delta moment: the sources block stands while the answer
    # is still thinking — no status bubble carries answer text yet.
    expect(page.get_by_text(t("writing.chat.thinking"))).to_be_visible()
    expect(
        page.get_by_test_id(LOG).locator("[role='status']", has_text=_first_words(passage))
    ).to_have_count(0)
    expect(page.get_by_role("button", name=re.compile(t("writing.chat.stop")))).to_be_visible()
    expect(log).to_contain_text(_first_words(passage), timeout=15_000)
    _above(sources, _bubble(page, _first_words(passage)))
    assert_accessible(page)

    # Item 8 (stage 2): no sink doors — and no regenerate — ride the
    # streaming bubble; the actions row exists only on the finished,
    # stored last answer.
    expect(page.get_by_test_id("chat-insert-at-cursor")).to_have_count(0)
    expect(page.get_by_test_id("chat-replace-selection")).to_have_count(0)
    expect(page.get_by_test_id("chat-regenerate")).to_have_count(0)

    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)
    _below(sources, _bubble(page, passage))
    assert_accessible(page)

    audit = rows(
        DATABASE,
        "SELECT COALESCE(SUM(calls), 0), COALESCE(SUM(errors), 0)"
        " FROM llm_usage_daily WHERE task_key = 'chat.ask'",
    )
    assert audit == [(1, 0)]

    page.reload()
    expect(page.get_by_test_id(LOG)).to_contain_text(passage, timeout=15_000)
    assert _question_count(page, question) == 1
    assert_accessible(page)

    # The dark faces ride the same contract.
    set_theme("dark")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark", timeout=15_000)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible()
    assert_accessible(page)
    _send(page, f"Und wo notierte er die {token} Boote laut Logbuch?")
    expect(page.get_by_test_id("chat-sources")).to_be_visible(timeout=15_000)
    assert_accessible(page)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=60_000)
    assert_accessible(page)


def test_stop_keeps_the_partial_and_the_reload_restores_only_the_question(
    page: Page, installed: Stack
) -> None:
    """Item 3 (+ the reload half of 4): stop leaves the marked partial and
    the question; after a reload the partial is gone, the question stands
    in the composer, and nothing was stored. A reload mid-stream behaves
    the same."""
    novel_id = _seed()
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    log = _open_chat(page)
    composer = _send(page, question)
    expect(page.get_by_test_id("chat-sources")).to_be_visible(timeout=15_000)
    expect(log).to_contain_text(_first_words(passage), timeout=15_000)

    page.get_by_role("button", name=re.compile(t("writing.chat.stop"))).click()
    expect(page.get_by_test_id("chat-stopped-mark")).to_contain_text(t("writing.chat.stoppedMark"))
    expect(composer).to_have_value(question)
    # Item 8 (stage 2): the stopped partial carries no sink doors (and no
    # regenerate) — there is no finished answer to sink from.
    expect(page.get_by_test_id("chat-insert-at-cursor")).to_have_count(0)
    expect(page.get_by_test_id("chat-replace-selection")).to_have_count(0)
    expect(page.get_by_test_id("chat-regenerate")).to_have_count(0)
    assert_accessible(page)
    assert rows(DATABASE, "SELECT count(*) FROM assistant_turns") == [(0,)]

    page.reload()
    expect(page.get_by_test_id("chat-stopped-mark")).to_have_count(0)
    expect(page.get_by_label(PLACEHOLDER, exact=True)).to_have_value(question, timeout=15_000)
    assert _first_words(passage) not in page.get_by_test_id(LOG).inner_text()
    assert rows(DATABASE, "SELECT count(*) FROM assistant_turns") == [(0,)]

    # Reload mid-stream: the unfinished answer vanishes from the transcript;
    # the question waits in the composer.
    page.get_by_role("button", name=t("writing.chat.send")).click()
    expect(page.get_by_test_id(LOG)).to_contain_text(_first_words(passage), timeout=15_000)
    page.reload()
    assert _first_words(passage) not in page.get_by_test_id(LOG).inner_text()
    expect(page.get_by_label(PLACEHOLDER, exact=True)).to_have_value(question, timeout=15_000)
    assert rows(DATABASE, "SELECT count(*) FROM assistant_turns") == [(0,)]

    # The stopped face under the dark theme (porting note 12): same flow.
    set_theme("dark")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark", timeout=15_000)
    expect(page.get_by_label(PLACEHOLDER, exact=True)).to_have_value(question, timeout=15_000)
    page.get_by_role("button", name=t("writing.chat.send")).click()
    expect(page.get_by_test_id(LOG)).to_contain_text(_first_words(passage), timeout=15_000)
    page.get_by_role("button", name=re.compile(t("writing.chat.stop"))).click()
    expect(page.get_by_test_id("chat-stopped-mark")).to_contain_text(t("writing.chat.stoppedMark"))
    assert_accessible(page)


def test_background_tab_switch_and_hide_keep_the_stream_running(
    page: Page, installed: Stack
) -> None:
    """Item 4: switching dock tabs or hiding with the keybinding mid-stream
    never unmounts the reader; returning shows it running, then landed."""
    novel_id = _seed()
    token = uuid4().hex[:8]
    passage = _passage(token, 24)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    log = _open_chat(page)
    _send(page, question)
    expect(log).to_contain_text(_first_words(passage), timeout=15_000)

    page.get_by_role("button", name=t("knowledge.dockTitle")).click()
    expect(page.get_by_test_id(LOG)).to_have_count(0)
    page.get_by_role("button", name=t("writing.narratrixDockTitle")).click()
    expect(page.get_by_test_id(LOG)).to_be_visible()
    expect(page.get_by_role("button", name=re.compile(t("writing.chat.stop")))).to_be_visible(
        timeout=15_000
    )
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)

    # Hiding with the keybinding likewise.
    _send(page, f"Welche Boote zaehlte er noch, ausser Antwort {token}?")
    expect(page.get_by_test_id(LOG)).to_contain_text(_first_words(passage), timeout=15_000)
    page.keyboard.press("Control+j")
    expect(page.get_by_test_id(LOG)).to_have_count(0)
    page.keyboard.press("Control+j")
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)
    assert_accessible(page)


def test_regenerate_appends_a_second_answer_under_one_question(
    page: Page, installed: Stack
) -> None:
    """Item 5 (+ audit): the question occurs exactly once during the second
    stream and after a reload; two answers stand, the old untouched; the
    new answer carries its sources above, then below."""
    novel_id = _seed()
    token = uuid4().hex[:8]
    passage = _passage(token, 24)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    _open_chat(page)
    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)

    page.get_by_test_id("chat-regenerate").click()
    expect(page.get_by_role("button", name=re.compile(t("writing.chat.stop")))).to_be_visible(
        timeout=15_000
    )
    # During the second stream the one question bubble stands once, and the
    # new answer streams below the old one under its own sources block.
    # Native locator waits only: polling inner_text through a stream aborts
    # the fetch on this stack (net::ERR_ABORTED + document reload, observed
    # while diagnosing this leg) — locator waits ride the injected driver.
    expect(page.get_by_test_id("chat-user-bubble")).to_have_count(1)
    streaming = page.get_by_test_id(LOG).locator("[role='status']", has_text=_first_words(passage))
    expect(streaming).to_have_count(2, timeout=15_000)
    expect(page.get_by_test_id("chat-sources").last).to_be_visible()
    _above(page.get_by_test_id("chat-sources").last, streaming.last)
    assert_accessible(page)

    finished = page.get_by_test_id(LOG).locator("[role='status']", has_text=passage)
    expect(finished).to_have_count(2, timeout=30_000)
    # Item 5's finished placement: the new answer's block stands below it.
    new_sources = page.get_by_test_id("chat-sources").last
    expect(new_sources).to_be_visible()
    _below(new_sources, finished.last)

    page.reload()
    expect(page.get_by_test_id("chat-user-bubble")).to_have_count(1, timeout=15_000)
    expect(page.get_by_test_id(LOG).locator("[role='status']", has_text=passage)).to_have_count(
        2, timeout=15_000
    )

    audit = rows(
        DATABASE,
        "SELECT COALESCE(SUM(calls), 0), COALESCE(SUM(errors), 0)"
        " FROM llm_usage_daily WHERE task_key = 'chat.ask'",
    )
    assert audit[0][0] >= 1 and audit[0][1] == 0


def test_the_list_is_lazy_labelled_and_ends_mid_stream(page: Page, installed: Stack) -> None:
    """Items 7 and the chat side of 10: no row before the first send, the
    first-question label after it, ending mid-stream aborts first, and the
    ended conversation reads read-only. An entity interview never appears."""
    novel_id = _seed()
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        interview = client.post(
            "/api/chat/sessions",
            json={"mode": "knowledge.entity", "novel_id": novel_id, "entity_type": "character"},
        )
        assert interview.status_code == 201, interview.text
        interview_id = str(interview.json()["id"])
        # A real user turn through the interview lane (the knowledge leg's
        # pattern): the interview is then listable in its own mode, so its
        # absence from the chat list below cannot pass vacuously.
        turn = client.post(
            f"/api/chat/sessions/{interview_id}/turns",
            json={"text": "Name: Mira Solberg ist Leuchtturmwaerterin."},
        )
        assert turn.status_code == 200, turn.text
        control = client.get(
            "/api/chat/sessions", params={"novel_id": novel_id, "mode": "knowledge.entity"}
        )
        assert control.status_code == 200, control.text
        assert interview_id in {row["id"] for row in control.json()["items"]}

    _open_workspace(page, novel_id)
    _open_chat(page)
    page.get_by_test_id("chat-history").click()
    expect(page.get_by_test_id("chat-new-conversation")).to_be_visible()
    expect(page.locator("[data-testid^='chat-row-']")).to_have_count(0)
    assert_accessible(page)
    page.get_by_role("button", name=t("writing.chat.backToChat")).click()

    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)

    page.get_by_test_id("chat-history").click()
    rows_locator = page.locator("[data-testid^='chat-row-']")
    expect(rows_locator).to_have_count(1)
    row = rows_locator.first
    expect(row).to_contain_text(question)
    expect(row).to_contain_text(t("writing.chat.openState"))
    expect(row.get_by_role("button", name=t("writing.chat.resume"))).to_be_visible()
    expect(row.get_by_role("button", name=t("writing.chat.endConversation"))).to_be_visible()
    assert_accessible(page)

    page.get_by_test_id("chat-new-conversation").click()
    expect(page.get_by_test_id(LOG)).to_contain_text(t("writing.chat.empty"))

    page.get_by_test_id("chat-history").click()
    page.locator("[data-testid^='chat-row-']").first.get_by_role(
        "button", name=t("writing.chat.resume")
    ).click()
    expect(page.get_by_test_id(LOG)).to_contain_text(passage)

    # End mid-stream: abort first, then the row stands ended, no error face.
    follow_up = f"Und die zweite Ankunft im Logbuch {token}?"
    _send(page, follow_up)
    expect(page.get_by_test_id(LOG)).to_contain_text(_first_words(passage), timeout=15_000)
    page.get_by_test_id("chat-history").click()
    page.locator("[data-testid^='chat-row-']").first.get_by_role(
        "button", name=t("writing.chat.endConversation")
    ).click()
    row = page.locator("[data-testid^='chat-row-']").first
    expect(row).to_contain_text(t("writing.chat.closedState"), timeout=15_000)
    expect(page.get_by_test_id("chat-failure")).to_have_count(0)

    row.get_by_role("button", name=t("writing.chat.view")).click()
    expect(page.get_by_test_id("chat-composer")).to_contain_text(t("writing.chat.ended"))
    expect(page.get_by_label(PLACEHOLDER, exact=True)).to_be_disabled()
    assert follow_up not in page.get_by_test_id(LOG).inner_text()
    assert rows(
        DATABASE,
        "SELECT count(*) FROM assistant_turns WHERE session_id IN "
        "(SELECT id FROM assistant_sessions WHERE mode = 'chat.free')",
    ) == [(2,)]
    assert_accessible(page)


def test_the_ai_disabled_face_and_the_restored_question_lands_the_answer(
    page: Page, installed: Stack
) -> None:
    """Item 8: AI off names the ai-disabled face (tile 7c: door only, no
    retry drawn); the question stands in the composer; switching back on
    and re-sending it lands the answer."""
    novel_id = _seed()
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    set_ai_disabled(True)
    _open_workspace(page, novel_id)
    log = _open_chat(page)
    composer = _send(page, question)

    alert = page.get_by_role("alert")
    expect(alert).to_contain_text(t("writing.chat.failedAiDisabled"), timeout=15_000)
    door = alert.get_by_role("link", name=t("writing.chat.settingsDoor"))
    expect(door).to_have_attribute("href", "/settings/ai-regeln")
    # Tile 7c is door-only: no retry button stands on this face.
    expect(alert.get_by_role("button", name=t("writing.chat.retry"))).to_have_count(0)
    expect(composer).to_have_value(question)
    assert_accessible(page)

    # The same face under the dark theme (fresh send; draft restored).
    set_theme("dark")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark", timeout=15_000)
    expect(page.get_by_label(PLACEHOLDER, exact=True)).to_have_value(question, timeout=15_000)
    page.get_by_role("button", name=t("writing.chat.send")).click()
    dark_alert = page.get_by_role("alert")
    expect(dark_alert).to_contain_text(t("writing.chat.failedAiDisabled"), timeout=15_000)
    expect(dark_alert.get_by_role("button", name=t("writing.chat.retry"))).to_have_count(0)
    assert_accessible(page)

    # Switching back on and re-sending the restored question lands it.
    set_ai_disabled(False)
    page.get_by_role("button", name=t("writing.chat.send")).click()
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)
    expect(log).to_contain_text(passage)
    assert_accessible(page)


def test_the_long_answer_scrolls_under_a_pinned_composer(page: Page, installed: Stack) -> None:
    """Tile 10: a long answer (regenerated, so two stand) scrolls inside the
    log while the composer stays pinned and visible at the foot."""
    novel_id = _seed()
    token = uuid4().hex[:8]
    passage = _passage(token, 64)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    _open_chat(page)
    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=60_000)
    page.get_by_test_id("chat-regenerate").click()
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=60_000)

    composer_box = page.get_by_test_id("chat-composer").bounding_box()
    assert composer_box is not None
    viewport = page.evaluate("() => ({ h: window.innerHeight })")
    assert composer_box["y"] + composer_box["height"] <= viewport["h"] + 1
    scrolled = page.evaluate(
        "() => { const el = document.querySelector('[data-testid=\"chat-transcript\"]');"
        " return el !== null && el.scrollHeight > el.clientHeight; }"
    )
    assert scrolled
    assert_accessible(page)


def test_the_finished_answer_offers_the_sink_doors(page: Page, installed: Stack) -> None:
    """Stage 2, Task 1 leg: the finished answer offers the two drawn sink
    doors beside Neu generieren; replace stands disabled at an empty caret
    (tile 5) and enables once prose is selected; after a regenerate only
    the newest answer carries doors; clicking insert hides the whole
    actions row while the proposal stands, and a reload (the proposal is
    in-memory) brings the doors back. Light and dark clear axe."""
    novel_id = _seed()
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    _open_chat(page)
    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)

    insert = page.get_by_test_id("chat-insert-at-cursor")
    replace = page.get_by_test_id("chat-replace-selection")
    regenerate = page.get_by_test_id("chat-regenerate")
    expect(insert).to_be_visible()
    expect(replace).to_be_visible()
    expect(insert).to_contain_text(t("writing.chat.insertAtCursor"))
    expect(replace).to_contain_text(t("writing.chat.replaceSelection"))
    expect(regenerate).to_contain_text(t("writing.chat.regenerate"))
    # Drawn order in the row: insert, replace, regenerate (spec 8.1).
    transcript = page.get_by_test_id(LOG).inner_text()
    insert_at = transcript.index(t("writing.chat.insertAtCursor"))
    replace_at = transcript.index(t("writing.chat.replaceSelection"))
    regenerate_at = transcript.index(t("writing.chat.regenerate"))
    assert insert_at < replace_at < regenerate_at
    # Tile 5: an empty caret disables replace and leaves insert live.
    expect(replace).to_be_disabled()
    expect(insert).to_be_enabled()
    assert_accessible(page)

    # Selecting scene prose enables replace; collapsing the selection
    # closes it again — the mirror follows the live editor selection.
    prose = page.get_by_role("textbox", name=PROSE)
    prose.click()
    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    expect(replace).to_be_enabled(timeout=15_000)
    page.keyboard.press("ArrowRight")
    expect(replace).to_be_disabled(timeout=15_000)
    assert_accessible(page)

    # A regenerate leaves the doors on the newest answer only.
    regenerate.click()
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=60_000)
    expect(page.get_by_test_id("chat-insert-at-cursor")).to_have_count(1)
    expect(page.get_by_test_id("chat-replace-selection")).to_have_count(1)

    # Clicking a door stands the proposal: the whole row (regenerate
    # included) stands down while it stands (spec 8.1).
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(page.get_by_test_id("chat-regenerate")).to_have_count(0)
    expect(page.get_by_test_id("chat-insert-at-cursor")).to_have_count(0)
    expect(page.get_by_test_id("chat-replace-selection")).to_have_count(0)

    # The proposal is in-memory: a reload brings the doors back.
    page.reload()
    expect(page.get_by_test_id(LOG)).to_contain_text(passage, timeout=15_000)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)
    expect(page.get_by_test_id("chat-insert-at-cursor")).to_be_visible()
    assert_accessible(page)

    # The dark face carries the same doors and clears the same floor.
    set_theme("dark")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark", timeout=15_000)
    expect(page.get_by_test_id("chat-insert-at-cursor")).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("chat-replace-selection")).to_be_visible()
    assert_accessible(page)


def _seeded_scene(body: str) -> tuple[str, str]:
    """One book with one scene of known prose; return (novel id, scene id)."""
    novel = create_novel("Das Sink-Buch")
    chapter = create_chapter(str(novel["id"]), "Ankunft")
    scene = write_scene(str(chapter["id"]), body, title="Die Szene")
    return str(novel["id"]), str(scene["id"])


def _scene_body(scene_id: str) -> str:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/writing/scenes/{scene_id}")
    response.raise_for_status()
    return str(response.json()["body"])


def _watch_scene_puts(page: Page) -> list[dict[str, Any]]:
    """Every scene PUT the page sends, payloads included — the zero-PUT
    oracle of spec 8.3 (an identical-body PUT would advance body_version).
    Callers clear the list only after seeding/typing PUTs have settled, or
    the negative assertions below are vacuous (spec 8.11)."""
    writes: list[dict[str, Any]] = []

    def record(request: Request) -> None:
        if request.method == "PUT" and "/api/writing/scenes/" in request.url:
            try:
                payload = request.post_data_json
            except Exception:
                payload = None
            writes.append({"url": request.url, "payload": payload})

    page.on("request", record)
    return writes


def _is_scene_put(response: Response) -> bool:
    """The scene PUT answer the positive write legs synchronize on."""
    return response.request.method == "PUT" and "/api/writing/scenes/" in response.url


def _caret_after(page: Page, steps: int) -> None:
    """Place the caret inside the prose: click in, document start, walk
    right. (Line-start Home lands a character past the drop cap's first
    letter in this editor — doc-start is the deterministic door.)"""
    page.get_by_role("textbox", name=PROSE).click()
    page.keyboard.press("Control+Home")
    for _ in range(steps):
        page.keyboard.press("ArrowRight")


def _install_controlled_clock(page: Page) -> None:
    """Put the browser's timers under test control before the interaction.
    The fake clock keeps flowing in real time until an explicit advance, so
    React and editor animation frames stay live."""
    page.clock.install()


def _advance_autosave_cycles(page: Page, cycles: int = 2) -> None:
    """Advance the controlled browser clock through whole debounce windows
    without waiting in real time: a save scheduled by the change would fire in
    the first window, a deliberately delayed second write in the next."""
    for _ in range(cycles):
        page.clock.run_for(AUTOSAVE_DELAY_MS)


def _pause_controlled_clock(page: Page) -> None:
    """Freeze the controlled clock at a known instant so a multi-action
    sequence cannot let a debounce timer fire in real time between steps."""
    page.clock.install(time=0)
    page.clock.pause_at(60)


def test_the_sink_preview_ghosts_and_rejects_exactly(page: Page, installed: Stack) -> None:
    """Stage 2, Task 2 leg (spec 8.3/8.5.1-2/8.6, 8.11 items 2/3/5/7):
    an insert proposal ghosts inline at the caret and a replace ghosts over
    the struck original — with ZERO scene PUTs while either stands (past
    the real debounce window and a further full cycle of controlled browser
    time) and the DB body byte-identical. Esc and the
    Verwerfen button each reject exactly: no PUT, body untouched, selection
    restored (replace: the original range; insert: the collapsed caret) and
    — the button path's refocus pin — DOM focus back in the prose. Typing
    dismisses the ghost and lands only the typed character. Light and dark
    clear axe with the proposal standing. Acceptance is Task 3's leg."""
    body = "Der Nebel kam von See."
    novel_id, scene_id = _seeded_scene(body)
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    writes = _watch_scene_puts(page)
    _open_chat(page)
    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)
    prose = page.get_by_role("textbox", name=PROSE)
    ghost_words = _first_words(passage)

    def _prose_focused() -> None:
        page.wait_for_function(
            "() => document.activeElement?.getAttribute('role') === 'textbox'",
            timeout=15_000,
        )

    def _selection_text() -> str | None:
        return page.evaluate("() => window.getSelection()?.toString() ?? null")

    _install_controlled_clock(page)

    # --- Insert preview: ghost inline at the caret, zero PUTs. ---
    _caret_after(page, 4)
    writes.clear()
    assert _scene_body(scene_id) == body
    page.get_by_test_id("chat-insert-at-cursor").click()
    ghost = prose.get_by_test_id("sink-ghost")
    expect(ghost).to_be_visible(timeout=15_000)
    expect(ghost).to_contain_text(ghost_words)
    expect(page.get_by_test_id("sink-accept")).to_be_visible()
    expect(page.get_by_test_id("sink-accept")).to_contain_text(t("writing.chat.acceptProposal"))
    expect(page.get_by_test_id("sink-reject")).to_contain_text(t("writing.workspace.ghost.discard"))
    # The whole dock actions row stands down while the proposal stands.
    expect(page.get_by_test_id("chat-regenerate")).to_have_count(0)
    _prose_focused()
    _advance_autosave_cycles(page)
    assert writes == []
    assert _scene_body(scene_id) == body
    assert_accessible(page)

    # --- Esc reject (insert): exact body, collapsed caret restored. ---
    page.keyboard.press("Escape")
    expect(page.get_by_test_id("sink-ghost")).to_have_count(0)
    expect(page.get_by_test_id("sink-accept")).to_have_count(0)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=15_000)
    collapsed_in_prose = page.evaluate(
        "() => { const s = window.getSelection();"
        " const box = document.querySelector('[role=\"textbox\"]');"
        " return !!(s && s.isCollapsed && s.anchorNode && box && box.contains(s.anchorNode)); }"
    )
    assert collapsed_in_prose
    _advance_autosave_cycles(page)
    assert writes == []
    assert _scene_body(scene_id) == body

    # --- Replace preview: ghost over struck, zero PUTs. ---
    _caret_after(page, 4)
    for _ in range(5):
        page.keyboard.press("Shift+ArrowRight")
    # The selection the door will freeze is exactly the word under strike.
    page.wait_for_function("() => window.getSelection()?.toString() === 'Nebel'", timeout=15_000)
    expect(page.get_by_test_id("chat-replace-selection")).to_be_enabled(timeout=15_000)
    writes.clear()
    page.get_by_test_id("chat-replace-selection").click()
    ghost = prose.get_by_test_id("sink-ghost")
    expect(ghost).to_be_visible(timeout=15_000)
    expect(ghost).to_contain_text(ghost_words)
    struck = prose.locator(".sink-struck")
    expect(struck).to_be_visible()
    expect(struck).to_have_text("Nebel")
    _prose_focused()
    _advance_autosave_cycles(page)
    assert writes == []
    assert _scene_body(scene_id) == body
    assert_accessible(page)

    # --- Button reject (replace): selection + focus restored exactly. ---
    page.get_by_test_id("sink-reject").click()
    expect(page.get_by_test_id("sink-ghost")).to_have_count(0)
    expect(page.get_by_test_id("sink-bar")).to_have_count(0)
    page.wait_for_function("() => window.getSelection()?.toString() === 'Nebel'", timeout=15_000)
    assert _selection_text() == "Nebel"
    _prose_focused()
    _advance_autosave_cycles(page)
    assert writes == []
    assert _scene_body(scene_id) == body
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=15_000)

    # --- Backward-selection reject: the direction restores exactly. ---
    _caret_after(page, 9)
    for _ in range(5):
        page.keyboard.press("Shift+ArrowLeft")
    page.wait_for_function("() => window.getSelection()?.toString() === 'Nebel'", timeout=15_000)
    expect(page.get_by_test_id("chat-replace-selection")).to_be_enabled(timeout=15_000)
    writes.clear()
    page.get_by_test_id("chat-replace-selection").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    page.get_by_test_id("sink-reject").click()
    expect(page.get_by_test_id("sink-ghost")).to_have_count(0)
    expect(page.get_by_test_id("sink-bar")).to_have_count(0)
    # Backward means the DOM anchor stands past the focus (the writer
    # selected right-to-left); a flipped restore would read forward.
    backward = page.evaluate(
        "() => { const s = window.getSelection();"
        " const box = document.querySelector('[role=\"textbox\"]');"
        " return !!(s && s.anchorNode && s.focusNode && box && box.contains(s.anchorNode)"
        " && s.anchorOffset > s.focusOffset && s.toString() === 'Nebel'); }"
    )
    assert backward
    _prose_focused()
    _advance_autosave_cycles(page)
    assert writes == []
    assert _scene_body(scene_id) == body

    # --- Typing dismisses: only the typed character lands. ---
    # The restored backward selection's head stands before "Nebel";
    # re-seat the caret after it, the spot the typing leg types at.
    _caret_after(page, 9)
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    _prose_focused()
    # The insert anchor was the selection head (after "Nebel"): the typed
    # character splices there and the autosave lands exactly that body.
    # The response listener stands before the keystroke, so a debounce timer
    # that fires while the expects below run cannot answer unobserved.
    # writes is empty: every preview/reject leg above asserted zero PUTs.
    with page.expect_response(_is_scene_put) as typed_put:
        page.keyboard.type("!")
        expect(page.get_by_test_id("sink-ghost")).to_have_count(0, timeout=15_000)
        expect(page.get_by_test_id("sink-accept")).to_have_count(0)
        _advance_autosave_cycles(page, cycles=1)
    assert typed_put.value.ok
    await_stored_body(scene_id, "Der Nebel! kam von See.")
    _advance_autosave_cycles(page)
    _single_scene_put(writes, "Der Nebel! kam von See.")
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=15_000)

    # --- Dark: the standing proposal clears the same floor. ---
    typed_body = _scene_body(scene_id)
    set_theme("dark")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark", timeout=15_000)
    if page.get_by_test_id(LOG).count() == 0:
        _open_chat(page)
    expect(page.get_by_test_id("chat-insert-at-cursor")).to_be_visible(timeout=15_000)
    _install_controlled_clock(page)
    _caret_after(page, 4)
    writes.clear()
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("sink-accept")).to_be_visible()
    _advance_autosave_cycles(page)
    assert writes == []
    assert _scene_body(scene_id) == typed_body
    assert_accessible(page)
    _prose_focused()
    page.keyboard.press("Escape")
    expect(page.get_by_test_id("sink-ghost")).to_have_count(0)
    assert _scene_body(scene_id) == typed_body


def _single_scene_put(writes: list[dict[str, Any]], expected_body: str) -> None:
    """Exactly one scene PUT landed, carrying exactly the expected body."""
    assert len(writes) == 1, writes
    payload = writes[0]["payload"]
    assert isinstance(payload, dict)
    assert payload["body"] == expected_body


def _caret_reading(page: Page) -> dict[str, Any]:
    """The DOM caret's reading at the prose: collapsed inside the textbox,
    with the prose text either side of it (the accept receipt's instrument,
    spec 8.11 item 4) — ranges, not the anchor text node, so the reading
    holds across the text nodes an accepted splice leaves behind."""
    reading = page.evaluate(
        """() => {
          const selection = window.getSelection();
          const box = document.querySelector('[role="textbox"]');
          if (!selection || !box || !selection.anchorNode || !box.contains(selection.anchorNode)) {
            return { inside: false, collapsed: false, beforeTail: "", afterHead: "" };
          }
          const before = selection.getRangeAt(0).cloneRange();
          before.selectNodeContents(box);
          before.setEnd(selection.anchorNode, selection.anchorOffset);
          const beforeText = before.toString();
          const after = selection.getRangeAt(0).cloneRange();
          after.selectNodeContents(box);
          after.setStart(selection.anchorNode, selection.anchorOffset);
          const afterText = after.toString();
          return {
            inside: true,
            collapsed: selection.isCollapsed,
            beforeTail: beforeText.slice(-40),
            afterHead: afterText.slice(0, 40),
          };
        }"""
    )
    assert isinstance(reading, dict)
    return cast("dict[str, Any]", reading)


def _prose_focused(page: Page) -> None:
    page.wait_for_function(
        "() => document.activeElement?.getAttribute('role') === 'textbox'",
        timeout=15_000,
    )


def _standing_answer(page: Page) -> str:
    """The exact answer text the standing ghost previews — the splice's
    expected payload is computed from it, never from the seed passage."""
    return page.get_by_test_id("sink-ghost").inner_text()


def test_the_sink_accepts_by_tab_and_persists(page: Page, installed: Stack) -> None:
    """Stage 2, Task 3 leg (spec 8.11 item 4) — Tab path: Tab accepts the
    standing insert proposal; exactly one scene PUT carries the spliced
    body, the DOM caret stands collapsed right after the inserted text,
    and a reload reads the accepted body back. The sink voice speaks
    ready standing and accepted after (spec 8.6)."""
    body = "Der Nebel kam von See."
    novel_id, scene_id = _seeded_scene(body)
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    writes = _watch_scene_puts(page)
    _open_chat(page)
    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)
    prose = page.get_by_role("textbox", name=PROSE)

    _caret_after(page, 4)
    writes.clear()
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("sink-announcement")).to_have_text(t("writing.chat.sinkReady"))
    answer = _standing_answer(page)
    expected = "Der " + answer + "Nebel kam von See."
    _prose_focused(page)
    _install_controlled_clock(page)
    with page.expect_response(_is_scene_put) as accepted_put:
        page.keyboard.press("Tab")
        _advance_autosave_cycles(page, cycles=1)
    assert accepted_put.value.ok
    await_stored_body(scene_id, expected)
    _advance_autosave_cycles(page)
    _single_scene_put(writes, expected)
    expect(page.get_by_test_id("sink-ghost")).to_have_count(0)
    expect(page.get_by_test_id("sink-accept")).to_have_count(0)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("sink-announcement")).to_have_text(t("writing.chat.sinkAccepted"))
    reading = _caret_reading(page)
    assert reading["inside"] and reading["collapsed"], reading
    assert reading["beforeTail"].endswith("im Logbuch der Station."), reading
    assert reading["afterHead"].startswith("Nebel kam von See."), reading

    page.reload()
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text(answer, timeout=15_000)
    assert _scene_body(scene_id) == expected


def test_the_sink_accepts_by_mod_enter(page: Page, installed: Stack) -> None:
    """Stage 2, Task 3 leg (spec 8.11 item 4) — Mod+Enter path: a replace
    proposal accepted by Control+Enter lands exactly one PUT with the
    original gone and the caret after the inserted text."""
    body = "Der Nebel kam von See."
    novel_id, scene_id = _seeded_scene(body)
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    writes = _watch_scene_puts(page)
    _open_chat(page)
    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)
    prose = page.get_by_role("textbox", name=PROSE)

    _caret_after(page, 4)
    for _ in range(5):
        page.keyboard.press("Shift+ArrowRight")
    page.wait_for_function("() => window.getSelection()?.toString() === 'Nebel'", timeout=15_000)
    expect(page.get_by_test_id("chat-replace-selection")).to_be_enabled(timeout=15_000)
    writes.clear()
    page.get_by_test_id("chat-replace-selection").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    answer = _standing_answer(page)
    expected = "Der " + answer + " kam von See."
    _prose_focused(page)
    _install_controlled_clock(page)
    with page.expect_response(_is_scene_put) as accepted_put:
        page.keyboard.press("Control+Enter")
        _advance_autosave_cycles(page, cycles=1)
    assert accepted_put.value.ok
    await_stored_body(scene_id, expected)
    _advance_autosave_cycles(page)
    _single_scene_put(writes, expected)
    expect(page.get_by_test_id("sink-ghost")).to_have_count(0)
    expect(page.get_by_test_id("sink-announcement")).to_have_text(t("writing.chat.sinkAccepted"))
    reading = _caret_reading(page)
    assert reading["inside"] and reading["collapsed"], reading
    assert reading["beforeTail"].endswith("der Station."), reading
    assert reading["afterHead"].startswith(" kam von See."), reading
    assert _scene_body(scene_id) == expected


def test_the_sink_accepts_by_button(page: Page, installed: Stack) -> None:
    """Stage 2, Task 3 leg (spec 8.11 item 4) — button path: clicking
    «Übernehmen» accepts exactly like Tab (one PUT, caret after), the
    path a pointer or touch writer takes."""
    body = "Der Nebel kam von See."
    novel_id, scene_id = _seeded_scene(body)
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    writes = _watch_scene_puts(page)
    _open_chat(page)
    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)
    prose = page.get_by_role("textbox", name=PROSE)

    _caret_after(page, 4)
    writes.clear()
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    answer = _standing_answer(page)
    expected = "Der " + answer + "Nebel kam von See."
    _install_controlled_clock(page)
    with page.expect_response(_is_scene_put) as accepted_put:
        page.get_by_test_id("sink-accept").click()
        _advance_autosave_cycles(page, cycles=1)
    assert accepted_put.value.ok
    await_stored_body(scene_id, expected)
    _advance_autosave_cycles(page)
    _single_scene_put(writes, expected)
    expect(page.get_by_test_id("sink-ghost")).to_have_count(0)
    expect(page.get_by_test_id("sink-bar")).to_have_count(0)
    reading = _caret_reading(page)
    assert reading["inside"] and reading["collapsed"], reading
    assert reading["beforeTail"].endswith("im Logbuch der Station."), reading
    assert reading["afterHead"].startswith("Nebel kam von See."), reading
    assert _scene_body(scene_id) == expected


def test_the_sink_undo_reverts_only_the_accept(page: Page, installed: Stack) -> None:
    """Stage 2, Task 3 leg (spec 8.11 item 6): one Ctrl+Z after an accept
    reverts the acceptance wholly and the autosave lands the reverted
    body — including back-to-back after typing a character, where the
    history grouping must not fuse typing and acceptance (closeHistory;
    the deterministic <500 ms clock pin is the unit leg). A second undo
    then reverts the typed character itself."""
    body = "Der Nebel kam von See."
    novel_id, scene_id = _seeded_scene(body)
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    writes = _watch_scene_puts(page)
    _open_chat(page)
    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)
    prose = page.get_by_role("textbox", name=PROSE)
    _install_controlled_clock(page)

    # Plain accept, then a single undo reverts it wholly.
    _caret_after(page, 4)
    writes.clear()
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    answer = _standing_answer(page)
    accepted = "Der " + answer + "Nebel kam von See."
    _prose_focused(page)
    with page.expect_response(_is_scene_put) as accepted_put:
        page.keyboard.press("Tab")
        _advance_autosave_cycles(page, cycles=1)
    assert accepted_put.value.ok
    await_stored_body(scene_id, accepted)
    _advance_autosave_cycles(page)
    _single_scene_put(writes, accepted)

    writes.clear()
    with page.expect_response(_is_scene_put) as undo_put:
        page.keyboard.press("Control+z")
        _advance_autosave_cycles(page, cycles=1)
    assert undo_put.value.ok
    await_stored_body(scene_id, body)
    _advance_autosave_cycles(page)
    _single_scene_put(writes, body)
    expect(prose).to_have_text(body)
    writes.clear()

    # Back-to-back variant: type a character, take the door and accept
    # without pause — one undo must revert only the acceptance. The clock
    # is frozen from the keystroke through Tab so the typed character's
    # debounce cannot fire in real time while the door is clicked; a small
    # forward step lets the creation-focus effect run below the debounce.
    _caret_after(page, 4)
    _pause_controlled_clock(page)
    page.keyboard.type("!")
    page.get_by_test_id("chat-insert-at-cursor").click()
    page.clock.run_for(16)
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    answer2 = _standing_answer(page)
    typed_accepted = "Der !" + answer2 + "Nebel kam von See."
    with page.expect_response(_is_scene_put) as accepted_put2:
        page.keyboard.press("Tab")
        _advance_autosave_cycles(page, cycles=1)
    page.clock.resume()
    _install_controlled_clock(page)
    assert accepted_put2.value.ok
    await_stored_body(scene_id, typed_accepted)
    # Advance another debounce cycle BEFORE resetting the watcher: a delayed
    # second write would land here, and request events queue in the driver
    # while this thread polls the row over httpx (spec 8.11's
    # reset-after-settling discipline).
    _advance_autosave_cycles(page)
    _single_scene_put(writes, typed_accepted)

    writes.clear()
    with page.expect_response(_is_scene_put) as undo_put2:
        page.keyboard.press("Control+z")
        _advance_autosave_cycles(page, cycles=1)
    assert undo_put2.value.ok
    await_stored_body(scene_id, "Der !Nebel kam von See.")
    _advance_autosave_cycles(page)
    _single_scene_put(writes, "Der !Nebel kam von See.")
    expect(prose).to_have_text("Der !Nebel kam von See.")

    # The second undo reverts the typed character itself.
    writes.clear()
    with page.expect_response(_is_scene_put) as undo_put3:
        page.keyboard.press("Control+z")
        _advance_autosave_cycles(page, cycles=1)
    assert undo_put3.value.ok
    await_stored_body(scene_id, body)
    _advance_autosave_cycles(page)
    _single_scene_put(writes, body)
    expect(prose).to_have_text(body)

    # Replace-kind receipt (spec 8.11 item 6's literal shape): selecting
    # prose, accepting «Auswahl ersetzen» by Tab, then one undo reverts
    # the replace wholly — original back, autosave lands the reverted
    # body in exactly one PUT.
    _caret_after(page, 4)
    for _ in range(5):
        page.keyboard.press("Shift+ArrowRight")
    page.wait_for_function("() => window.getSelection()?.toString() === 'Nebel'", timeout=15_000)
    expect(page.get_by_test_id("chat-replace-selection")).to_be_enabled(timeout=15_000)
    writes.clear()
    page.get_by_test_id("chat-replace-selection").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    replace_answer = _standing_answer(page)
    replaced = "Der " + replace_answer + " kam von See."
    _prose_focused(page)
    with page.expect_response(_is_scene_put) as replace_put:
        page.keyboard.press("Tab")
        _advance_autosave_cycles(page, cycles=1)
    assert replace_put.value.ok
    await_stored_body(scene_id, replaced)
    _advance_autosave_cycles(page)
    _single_scene_put(writes, replaced)

    writes.clear()
    with page.expect_response(_is_scene_put) as replace_undo_put:
        page.keyboard.press("Control+z")
        _advance_autosave_cycles(page, cycles=1)
    assert replace_undo_put.value.ok
    await_stored_body(scene_id, body)
    _advance_autosave_cycles(page)
    _single_scene_put(writes, body)
    expect(prose).to_have_text(body)


def test_the_sink_retires_when_zen_stands(page: Page, installed: Stack) -> None:
    """Stage 2, Task 3 leg (spec 8.5.4): a standing proposal is retired
    when zen actually stands — enter zen, exit, and the desk carries no
    ghost and no bar, the doors are back, the body is byte-identical and
    zero PUTs landed throughout (every flush wrote only clean state). A
    refused entry flush (zen never stands) leaves a standing proposal
    untouched — retirement happens at the zen commit, never at the request."""
    body = "Der Nebel kam von See."
    novel_id, scene_id = _seeded_scene(body)
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    writes = _watch_scene_puts(page)
    _open_chat(page)
    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)
    prose = page.get_by_role("textbox", name=PROSE)
    _install_controlled_clock(page)

    _caret_after(page, 4)
    writes.clear()
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)

    page.keyboard.press("F9")
    expect(page.get_by_test_id("zen-mode")).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("sink-ghost")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.get_by_test_id("zen-mode")).to_have_count(0)
    expect(page.get_by_test_id("explorer-tree")).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("sink-ghost")).to_have_count(0)
    expect(page.get_by_test_id("sink-accept")).to_have_count(0)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=15_000)
    _advance_autosave_cycles(page)
    assert writes == []
    assert _scene_body(scene_id) == body

    # A failed zen entry never stands zen — and a standing proposal
    # survives it untouched (spec 8.5.4): the dirty "!" makes the entry
    # flush attempt a real PUT, which the route refuses, so no commit
    # ever stands to retire the proposal. The route stays installed with
    # the page (teardown owns it); the sink is rejected at the end.
    def refuse_puts(route: Route) -> None:
        if route.request.method == "PUT" and "/api/writing/scenes/" in route.request.url:
            route.fulfill(status=500, content_type="application/json", body='{"detail": "refused"}')
        else:
            route.continue_()

    page.route("**/api/writing/scenes/*", refuse_puts)
    _caret_after(page, 4)
    page.keyboard.type("!")
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    with page.expect_response(_is_scene_put) as refused_put:
        page.keyboard.press("F9")
    assert refused_put.value.status == 500
    # The response headers land before useAutosave parses the error body and
    # sets the failed status; WorkspacePage decides to refuse the zen entry
    # only after that status. Wait for the editor's failed-save face first.
    expect(page.get_by_text(t("writing.workspace.foot.failed"))).to_be_visible(timeout=15_000)
    expect(page.get_by_text(t("writing.workspace.foot.retry"))).to_be_visible()
    expect(page.get_by_test_id("zen-mode")).to_have_count(0)
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible()
    expect(page.get_by_test_id("sink-accept")).to_be_visible()
    assert _scene_body(scene_id) == body
    # Reject from the prose: the failed entry's lock window dropped the
    # editor's focus, and Esc outside the prose is chrome's press (8.6).
    prose.click()
    page.keyboard.press("Escape")
    expect(prose.get_by_test_id("sink-ghost")).to_have_count(0)
    # Repeat the refusal's consequences after the row read and cleanup: a
    # regression entering zen late cannot hide behind the earlier snapshot.
    expect(page.get_by_test_id("zen-mode")).to_have_count(0)
    expect(page.get_by_test_id("sink-accept")).to_have_count(0)
    assert _scene_body(scene_id) == body


def test_the_sink_and_the_continuation_never_share_the_floor(page: Page, installed: Stack) -> None:
    """Stage 2, Task 3 leg (spec 8.8): a sink door-click kills a standing
    continuation ghost at once; a continuation ask kills the sink only
    when streaming begins; a failed save-first flush (the scene PUT
    refused) sends no ask at all and leaves the sink standing untouched.
    Exactly one provisional holds the prose floor at any moment."""
    body = "Der Nebel kam von See."
    novel_id, scene_id = _seeded_scene(body)
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, novel_id)
    writes = _watch_scene_puts(page)
    _open_chat(page)
    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)
    prose = page.get_by_role("textbox", name=PROSE)
    pill = page.get_by_role(
        "button", name=re.compile(re.escape(t("writing.workspace.ghost.accept")))
    )
    continue_button = page.get_by_role("button", name=t("writing.workspace.promptBar.continue"))
    _install_controlled_clock(page)

    # A sink door-click kills the standing continuation ghost at once.
    continue_button.click()
    expect(pill).to_be_visible(timeout=15_000)
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    expect(pill).to_have_count(0)
    expect(page.get_by_test_id("ghost-preview")).to_have_count(0)

    # A successful ask kills the sink as streaming begins — no PUT owed
    # (the flush wrote only clean state), the body untouched.
    writes.clear()
    continue_button.click()
    expect(prose.get_by_test_id("sink-ghost")).to_have_count(0, timeout=15_000)
    expect(pill).to_be_visible(timeout=15_000)
    _advance_autosave_cycles(page)
    assert writes == []
    assert _scene_body(scene_id) == body
    page.keyboard.press("Escape")
    expect(pill).to_have_count(0)

    # A failed save-first flush: no ask reaches the wire, and the sink
    # proposal survives untouched.
    continues: list[Request] = []

    def record_continue(request: Request) -> None:
        if request.method == "POST" and "/continue" in request.url:
            continues.append(request)

    page.on("request", record_continue)

    def refuse_puts(route: Route) -> None:
        if route.request.method == "PUT" and "/api/writing/scenes/" in route.request.url:
            route.fulfill(status=500, content_type="application/json", body='{"detail": "refused"}')
        else:
            route.continue_()

    page.route("**/api/writing/scenes/*", refuse_puts)
    _caret_after(page, 4)
    page.keyboard.type("!")
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    continues.clear()
    with page.expect_response(_is_scene_put) as refused_put:
        continue_button.click()
    assert refused_put.value.status == 500
    # The response headers land before useAutosave parses the error body and
    # sets the failed status; the save-first continuation decides only after
    # that status. Wait for the editor's failed-save face first.
    expect(page.get_by_text(t("writing.workspace.foot.failed"))).to_be_visible(timeout=15_000)
    expect(page.get_by_text(t("writing.workspace.foot.retry"))).to_be_visible()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible()
    expect(page.get_by_test_id("ghost-preview")).to_have_count(0)
    assert continues == []
    assert _scene_body(scene_id) == body
    # The refusal stands with the page (teardown owns it). Reject the sink
    # from the prose: Esc outside it is the chrome's own press (spec 8.6),
    # and focus stands on the PromptBar button that asked.
    prose.click()
    page.keyboard.press("Escape")
    expect(prose.get_by_test_id("sink-ghost")).to_have_count(0)
    # Repeat the refusal's consequences after the row read and cleanup: a
    # regression starting the continuation late cannot hide behind the
    # earlier snapshot.
    expect(page.get_by_test_id("ghost-preview")).to_have_count(0)
    assert continues == []
    assert _scene_body(scene_id) == body


def test_the_sink_dismisses_on_scene_switch(page: Page, installed: Stack) -> None:
    """Stage 2 spec 8.11 item 7 (scene-switch half): a proposal standing
    in scene A dies at the switch — scene B renders no ghost or bar and
    its body is untouched; back in A the proposal is gone (dismissed, not
    restored), A's body is byte-identical to before the door click, and
    zero scene PUTs came from the proposal in either scene."""
    novel = create_novel("Das Wechsel-Buch")
    chapter = create_chapter(str(novel["id"]), "Ankunft")
    body_b = "Die Sonne stand über dem See."
    body_a = "Der Nebel kam von See."
    beta = write_scene(str(chapter["id"]), body_b, title="Beta Szene")
    alpha = write_scene(str(chapter["id"]), body_a, title="Alpha Szene")
    scene_a_id, scene_b_id = str(alpha["id"]), str(beta["id"])
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    _open_workspace(page, str(novel["id"]))
    _install_controlled_clock(page)
    # The last-created scene leads — "Alpha Szene".
    expect(page.get_by_role("heading", name="Alpha Szene", exact=True)).to_be_visible()
    prose = page.get_by_role("textbox", name=PROSE)
    expect(prose).to_have_text(body_a)
    writes = _watch_scene_puts(page)
    _open_chat(page)
    _send(page, question)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)

    _caret_after(page, 4)
    writes.clear()
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)

    # Switch to Beta through the real tree row: no ghost, no bar, Beta's
    # own words stand, and the proposal wrote nothing anywhere.
    page.get_by_role("button", name=re.compile("Szene 1 · Beta Szene")).click()
    expect(page.get_by_role("heading", name="Beta Szene", exact=True)).to_be_visible()
    expect(prose).to_have_text(body_b)
    expect(page.get_by_test_id("sink-ghost")).to_have_count(0)
    expect(page.get_by_test_id("sink-accept")).to_have_count(0)
    expect(page.get_by_test_id("sink-bar")).to_have_count(0)
    _advance_autosave_cycles(page)
    assert writes == []
    assert _scene_body(scene_b_id) == body_b
    assert _scene_body(scene_a_id) == body_a

    # Back in Alpha the proposal is gone — dismissed by the switch, not
    # restored — the doors are back and Alpha's bytes never moved.
    page.get_by_role("button", name=re.compile("Szene 2 · Alpha Szene")).click()
    expect(page.get_by_role("heading", name="Alpha Szene", exact=True)).to_be_visible()
    expect(prose).to_have_text(body_a)
    expect(page.get_by_test_id("sink-ghost")).to_have_count(0)
    expect(page.get_by_test_id("sink-accept")).to_have_count(0)
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=15_000)
    _advance_autosave_cycles(page)
    assert writes == []
    assert _scene_body(scene_a_id) == body_a


@pytest.mark.skipif(ATTACH, reason="the local stand-in vendor needs a spawned stack")
def test_a_markerless_stream_keeps_its_partial_visible_as_a_failure_and_stores_nothing(
    page: Page, installed: Stack
) -> None:
    """A stand-in closing without [DONE]: partial text stays visible, marked, nothing stored."""
    novel_id = _seed()
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)
    prose = "Der Nebel hob sich langsam ueber den See."

    with chat_vendor() as vendor:
        vendor.omit_done_marker()
        vendor.set_answer(prose)
        model_id, _provider_id = _assign_chat_to_standin(vendor.base_url)

        _open_workspace(page, novel_id)
        _open_chat(page)
        composer = _send(page, question)

        expect(page.get_by_test_id("chat-failure")).to_contain_text(
            t("writing.chat.failedProviderError"), timeout=15_000
        )
        expect(page.get_by_test_id("chat-partial")).to_contain_text(prose)
        expect(page.get_by_test_id("chat-partial-mark")).to_have_text(t("writing.chat.partialMark"))
        expect(composer).to_have_value(question)
        audit, marks = _standin_rows(model_id)
        assert audit == [(1, 1)]
        assert _stored_free_chat_turns(novel_id) == []
        assert marks == [("provider-error",)]
        assert_accessible(page)


@pytest.mark.skipif(ATTACH, reason="the local stand-in vendor needs a spawned stack")
def test_an_endless_stream_times_out_coded_and_keeps_its_partial_visible(
    page: Page, installed: Stack
) -> None:
    """An endless stand-in hits the budget: coded failure, partial visible, nothing stored."""
    novel_id = _seed()
    token = uuid4().hex[:8]
    passage = _passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = _question(token)

    with chat_vendor() as vendor:
        vendor.stream_endlessly(interval=0.03)
        model_id, _provider_id = _assign_chat_to_standin(vendor.base_url, request_timeout=0.6)

        _open_workspace(page, novel_id)
        _open_chat(page)
        composer = _send(page, question)

        expect(page.get_by_test_id("chat-failure")).to_contain_text(
            t("writing.chat.failedProviderError"), timeout=15_000
        )
        expect(page.get_by_test_id("chat-partial")).to_contain_text("Teil 0")
        expect(page.get_by_test_id("chat-partial-mark")).to_have_text(t("writing.chat.partialMark"))
        expect(composer).to_have_value(question)
        assert vendor.client_closed.wait(timeout=3.0)
        audit, marks = _standin_rows(model_id)
        assert audit == [(1, 1)]
        assert _stored_free_chat_turns(novel_id) == []
        assert marks == [("provider-error",)]
        assert_accessible(page)
