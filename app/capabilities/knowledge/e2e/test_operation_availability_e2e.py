"""The dock's check pre-check on the real stack (U2, C13/C14).

The consistency check control runs only while the availability route says
"ready"; missing setup keeps its existing sentence and link; a failed request
keeps the start locked and the retry re-asks only availability; a ready answer
does not outlive an AI switch — the window-focus refetch catches it up. The
bare instance leg proves the persistent reason is not an alert, so the
extraction's own alert remains the card's one live announcement.
"""

import re
import threading
from contextlib import suppress

import httpx
import pytest
from playwright.sync_api import Page, Route, expect

from app.capabilities.knowledge.e2e.helpers import (
    DATABASE,
    complete_setup,
    create_chapter,
    create_novel,
    delete_novel,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.stack import API_URL, ATTACH, WEB_URL, Stack, acquire_stack
from app.kernel.testing.texts import t

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL
SETTLE_TIMEOUT = 20_000
AVAILABILITY_ROUTE = "**/api/operations/*/availability*"
CHECK_TITLE = t("knowledge.check-consistency.title")
AI_SETUP = t("errors.aiSetup")


def _bare_env() -> dict[str, str]:
    return {
        "NARRE_ALLOW_FAKE": "",
        "NARRE_EMBEDDING_PROVIDER": "",
        "NARRE_LLM_PROVIDER": "",
    }


@pytest.fixture
def installed() -> Stack:
    """A freshly installed stack for this leg.

    The module carries both the configured and the bare stack; acquiring per
    test keeps the one API port on the environment the leg needs instead of
    handing it over from a module-scoped neighbour.
    """
    running = acquire_stack("knowledge", database=DATABASE, seed_user=False)
    running.reset_database()
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    return running


@pytest.fixture
def bare_stack() -> Stack:
    if ATTACH:
        pytest.skip("a bare instance needs a spawned stack")
    return acquire_stack("knowledge", database=DATABASE, seed_user=False, env=_bare_env())


def _open_dock(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}/knowledge")
    expect(page.get_by_test_id("knowledge-dock")).to_be_visible()


def _seed_check_novel(prefix: str = "") -> str:
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    write_scene(str(chapter["id"]), prefix + "Mira ist 34. Mira ist 35.")
    return novel_id


def _set_ai(disabled: bool) -> None:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.patch("/api/settings", json={"ai_disabled": disabled})
    response.raise_for_status()


def _run_count(novel_id: str) -> int:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/knowledge/novels/{novel_id}/runs")
    response.raise_for_status()
    return len(response.json())


def _enqueue_requests(page: Page) -> list[str]:
    seen: list[str] = []

    def record(request: object) -> None:
        url = getattr(request, "url", "")
        method = getattr(request, "method", "")
        if method == "POST" and "/api/knowledge/consistency/" in str(url):
            seen.append(str(url))

    page.on("request", record)
    return seen


def test_the_check_control_runs_only_after_a_ready_answer(page: Page, installed: Stack) -> None:
    """Hold the availability answer: the control stays locked. Release it
    ready: the control enables and the click starts the check."""
    novel_id = _seed_check_novel()
    held: list[Route] = []
    reached = threading.Event()

    def hold(route: Route) -> None:
        reached.set()
        held.append(route)

    page.route(AVAILABILITY_ROUTE, hold)
    try:
        _open_dock(page, novel_id)
        control = page.get_by_role("button", name=CHECK_TITLE)
        expect(control).to_be_visible()
        expect(control).to_be_disabled()
        assert reached.wait(timeout=10), "the availability request never reached the route"
        held.pop(0).continue_()
        expect(control).to_be_enabled(timeout=SETTLE_TIMEOUT)
        control.click()
        expect(page.get_by_test_id("knowledge-finding")).to_have_count(1, timeout=SETTLE_TIMEOUT)
        assert_accessible(page)
    finally:
        page.unroute(AVAILABILITY_ROUTE, hold)
        for route in held:
            with suppress(Exception):
                route.continue_()


def test_the_check_control_is_disabled_with_the_setup_sentence_when_ai_is_switched_off(
    page: Page, installed: Stack
) -> None:
    """AI switched off: the control stays disabled with the existing setup
    sentence and link, associated to the control, and no enqueue is sent."""
    novel = create_novel("KI aus")
    novel_id = str(novel["id"])
    _set_ai(True)
    enqueues = _enqueue_requests(page)
    try:
        _open_dock(page, novel_id)
        dock = page.get_by_test_id("knowledge-dock")
        control = dock.get_by_role("button", name=CHECK_TITLE)
        expect(control).to_be_disabled()
        sentence = t("errors.aiDisabled")
        reason = dock.get_by_text(sentence)
        expect(reason).to_be_visible()
        expect(dock.get_by_role("link", name=AI_SETUP)).to_have_attribute(
            "href", "/settings/ai-regeln"
        )
        expect(control).to_have_accessible_description(re.compile(re.escape(sentence)))
        expect(dock.get_by_role("alert")).to_have_count(0)
        control.evaluate("(element) => element.click()")
        page.wait_for_timeout(300)
        assert enqueues == [], "a disabled check control sent an enqueue"
        assert_accessible(page)
    finally:
        _set_ai(False)


def test_the_check_control_is_disabled_with_the_setup_notice_on_a_bare_instance(
    page: Page, bare_stack: Stack
) -> None:
    """A bare instance has no model: the control is disabled with the
    persistent no-model sentence and link, and the notice is not an alert."""
    bare_stack.reset_database()
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    novel = create_novel("Ohne Modell")
    novel_id = str(novel["id"])

    _open_dock(page, novel_id)
    dock = page.get_by_test_id("knowledge-dock")
    control = dock.get_by_role("button", name=CHECK_TITLE)
    expect(control).to_be_disabled()
    sentence = t("errors.llmNotConfigured")
    expect(dock.get_by_text(sentence)).to_be_visible()
    expect(dock.get_by_role("link", name=AI_SETUP)).to_have_attribute("href", "/settings/ai-regeln")
    expect(control).to_have_accessible_description(re.compile(re.escape(sentence)))
    expect(dock.get_by_role("alert")).to_have_count(0)
    assert_accessible(page)


def test_a_failed_check_request_keeps_the_start_locked_and_check_again_only_asks(
    page: Page, installed: Stack
) -> None:
    """Abort the availability request: the start stays locked and the
    sentence shows. Release the route, click Check again: availability asks
    again, the control enables, and no job or run is created."""
    novel = create_novel("Abgebrochen")
    novel_id = str(novel["id"])
    calls = 0

    def fail_first(route: Route) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            route.abort()
        else:
            route.continue_()

    enqueues = _enqueue_requests(page)
    runs_before = _run_count(novel_id)
    jobs_before = rows(DATABASE, "SELECT count(*) FROM jobs")
    page.route(AVAILABILITY_ROUTE, fail_first)
    try:
        _open_dock(page, novel_id)
        dock = page.get_by_test_id("knowledge-dock")
        control = dock.get_by_role("button", name=CHECK_TITLE)
        expect(control).to_be_disabled()
        failure = t("knowledge.dock.checkUnevaluated")
        expect(dock.get_by_role("alert")).to_have_text(failure)
        expect(control).to_have_accessible_description(re.compile(re.escape(failure)))
        retry = dock.get_by_role("button", name=t("knowledge.dock.checkAgain"))
        control.focus()
        page.keyboard.press("Enter")
        expect(control).to_be_focused()
        page.keyboard.press("Tab")
        expect(retry).to_be_focused()
        assert_accessible(page)
        page.keyboard.press("Enter")
        expect(control).to_be_enabled(timeout=SETTLE_TIMEOUT)
        expect(dock.get_by_text(t("knowledge.dock.checkUnevaluated"))).to_have_count(0)
        expect(control).to_be_focused()
        assert calls >= 2, "Check again did not ask the availability route"
        assert enqueues == [], "the retry enqueued the check"
        assert _run_count(novel_id) == runs_before
        assert rows(DATABASE, "SELECT count(*) FROM jobs") == jobs_before
        assert_accessible(page)
    finally:
        page.unroute(AVAILABILITY_ROUTE, fail_first)


def _retry_after_failure(page: Page, outcome: str) -> None:
    novel_id = _seed_check_novel()
    held: list[Route] = []
    enqueues = _enqueue_requests(page)

    first = True

    def hold(route: Route) -> None:
        nonlocal first
        if first:
            first = False
            route.abort()
        else:
            held.append(route)

    page.route(AVAILABILITY_ROUTE, hold)
    try:
        _open_dock(page, novel_id)
        dock = page.get_by_test_id("knowledge-dock")
        control = dock.get_by_role("button", name=CHECK_TITLE)
        retry = dock.get_by_role("button", name=t("knowledge.dock.checkAgain"))
        expect(control).to_be_disabled()
        retry.focus()
        page.keyboard.press("Enter")
        expect(retry).to_have_count(0)
        assert len(held) == 1
        if outcome == "error":
            held.pop().abort()
            expect(retry).to_be_focused()
            expect(control).to_be_disabled()
        elif outcome == "unavailable":
            _set_ai(True)
            held.pop().continue_()
            expect(control).to_have_accessible_description(
                re.compile(re.escape(t("errors.aiDisabled")))
            )
            expect(control).to_be_disabled()
            expect(control).to_be_focused()
        else:
            delete_novel(novel_id)
            held.pop().continue_()
            expect(control).to_have_count(0)
            expect(dock.get_by_test_id("knowledge-diagnosis-heading")).to_be_focused()
        assert_accessible(page)
        assert enqueues == []
    finally:
        page.unroute(AVAILABILITY_ROUTE, hold)
        for route in held:
            with suppress(Exception):
                route.continue_()
        if outcome == "unavailable":
            _set_ai(False)


def test_failed_retry_returns_focus_to_retry(page: Page, installed: Stack) -> None:
    _retry_after_failure(page, "error")


def test_unavailable_retry_focuses_the_disabled_check(page: Page, installed: Stack) -> None:
    _retry_after_failure(page, "unavailable")


def test_forbidden_retry_focuses_the_diagnosis_heading(page: Page, installed: Stack) -> None:
    _retry_after_failure(page, "forbidden")


def test_a_ready_answer_does_not_outlive_a_switched_off_ai(page: Page, installed: Stack) -> None:
    """A ready answer stands while AI is on; switching AI off and focusing
    the window refetches the answer, which disables the control with its
    persistent sentence."""
    novel = create_novel("Umschaltung")
    novel_id = str(novel["id"])
    availability_requests: list[str] = []

    def record(request: object) -> None:
        url = str(getattr(request, "url", ""))
        if "/api/operations/" in url and "/availability" in url:
            availability_requests.append(url)

    page.on("request", record)
    _open_dock(page, novel_id)
    dock = page.get_by_test_id("knowledge-dock")
    control = dock.get_by_role("button", name=CHECK_TITLE)
    expect(control).to_be_enabled(timeout=SETTLE_TIMEOUT)
    before = len(availability_requests)
    try:
        _set_ai(True)
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(control).to_be_disabled(timeout=SETTLE_TIMEOUT)
        sentence = t("errors.aiDisabled")
        expect(dock.get_by_text(sentence)).to_be_visible()
        expect(control).to_have_accessible_description(re.compile(re.escape(sentence)))
        expect(dock.get_by_role("link", name=AI_SETUP)).to_have_attribute(
            "href", "/settings/ai-regeln"
        )
        expect(dock.get_by_role("alert")).to_have_count(0)
        assert len(availability_requests) > before, "the focus did not re-ask availability"
        assert_accessible(page)
    finally:
        _set_ai(False)


def _assert_delayed_refetch_focus(page: Page, final_state: str, *, focus: str = "trigger") -> None:
    novel_id = _seed_check_novel("über uns " * 2600) if focus == "dialog" else _seed_check_novel()
    _open_dock(page, novel_id)
    control = page.get_by_role("button", name=CHECK_TITLE)
    expect(control).to_be_enabled(timeout=SETTLE_TIMEOUT)
    finding = page.get_by_test_id("knowledge-finding")
    action = finding.get_by_role("button", name=t("knowledge.dock.dismiss"))
    if focus == "finding":
        control.click()
        expect(finding).to_have_count(1, timeout=SETTLE_TIMEOUT)
        expect(control).to_be_enabled(timeout=SETTLE_TIMEOUT)
    control.focus()
    expect(control).to_be_focused()
    dialog = page.get_by_role("alertdialog")
    if focus == "dialog":
        page.keyboard.press("Enter")
        expect(dialog.get_by_role("button", name=t("knowledge.crud.cancel"))).to_be_focused()
        assert_accessible(page)

    held: list[Route] = []

    def hold(route: Route) -> None:
        held.append(route)

    page.route(AVAILABILITY_ROUTE, hold)
    enqueues = _enqueue_requests(page)
    try:
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        if focus == "dialog":
            expect(
                dialog.get_by_role("button", name=t("knowledge.dock.planConfirm"))
            ).to_be_disabled()
        else:
            expect(control).to_be_disabled()
            expect(control).to_be_focused()
            page.keyboard.press("Enter")
            if focus == "finding":
                page.keyboard.press("Tab")
                expect(
                    finding.get_by_role("button", name=t("knowledge.dock.acknowledge"))
                ).to_be_focused()
                page.keyboard.press("Tab")
                expect(action).to_be_focused()
        assert len(held) == 1
        if final_state == "forbidden":
            delete_novel(novel_id)
        held.pop().continue_()
        if final_state == "ready":
            expect(control).to_be_enabled()
            expect(control).to_be_focused()
        else:
            expect(dialog).to_have_count(0)
            expect(control).to_have_count(0)
            if focus == "finding":
                expect(action).to_be_focused()
            else:
                expect(page.get_by_test_id("knowledge-diagnosis-heading")).to_be_focused()
        assert_accessible(page)
        assert enqueues == []
    finally:
        page.unroute(AVAILABILITY_ROUTE, hold)
        for route in held:
            with suppress(Exception):
                route.continue_()


def test_a_delayed_ready_refetch_keeps_browser_focus(page: Page, installed: Stack) -> None:
    _assert_delayed_refetch_focus(page, "ready")


def test_a_delayed_forbidden_refetch_hands_off_browser_focus(page: Page, installed: Stack) -> None:
    _assert_delayed_refetch_focus(page, "forbidden")


def test_a_delayed_forbidden_refetch_preserves_finding_focus(page: Page, installed: Stack) -> None:
    _assert_delayed_refetch_focus(page, "forbidden", focus="finding")


def test_a_delayed_forbidden_refetch_hands_off_dialog_focus(page: Page, installed: Stack) -> None:
    _assert_delayed_refetch_focus(page, "forbidden", focus="dialog")
