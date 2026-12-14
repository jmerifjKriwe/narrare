# The German face's own arrow is the catalog text these tests assert
# literally — an intentional character, not a confusable typo.
"""A bare knowledge instance says what is missing and shows the way.

The stack carries no fake switch, no LLM provider and no embedding provider
(``bare_stack``). The sources archive's upload and search answer
``embedding-not-configured`` and the workspace dock's extraction enqueue
answers ``llm-not-configured``. Each existing alert must name the missing
model and link to the AI rules. Search's own notice is unit-tested.
"""

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, expect

from app.capabilities.knowledge.e2e.helpers import (
    BOOT_TIMEOUT,
    DATABASE,
    complete_setup,
    create_chapter,
    create_novel,
    delete_novel,
    write_scene,
)
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from pathlib import Path

    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

# The shared catalogs' de-DE text (i18n/de.json).
EMBEDDING_NOT_CONFIGURED = t("errors.embeddingNotConfigured")
LLM_NOT_CONFIGURED = t("errors.llmNotConfigured")
AI_SETUP = t("errors.aiSetup")

UPLOAD_PROSE = "Mira und Kavic im Hafen. Der Leuchtturm schwieg."
EXTRACTION_PROSE = "Mira ist 34. Mira trifft Kavic."


def _goto_sources(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}/knowledge/sources")
    expect(page.get_by_test_id("sources-page")).to_be_visible(timeout=BOOT_TIMEOUT)


def _open_dock(page: Page, novel_id: str) -> None:
    """The workspace's Wissen tab — the dock registry's own door."""
    page.goto(f"{BASE}/novels/{novel_id}")
    page.get_by_role("group", name=t("writing.workspace.dock.tabs")).get_by_role(
        "button", name=t("knowledge.dockTitle")
    ).click()
    expect(page.get_by_test_id("knowledge-dock")).to_be_visible()


def test_an_upload_and_an_extraction_on_a_bare_instance_show_the_notice(
    bare_stack: Stack, page: Page, tmp_path: Path
) -> None:
    """The upload names the missing embedding model and links to AI rules;
    the dock's extraction enqueue names the missing text model the same way."""
    reset(DATABASE)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))

    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    write_scene(str(chapter["id"]), EXTRACTION_PROSE)

    _goto_sources(page, novel_id)
    file = tmp_path / "notiz.txt"
    file.write_text(UPLOAD_PROSE, encoding="utf-8")
    page.get_by_test_id("sources-file-input").set_input_files(str(file))

    # Task 7 fix round 1 (D3 rendered proof, Task 6 precedent): the
    # catalogue door on the not-configured face measures at least 24px.
    choose = page.get_by_role("link", name=t("knowledge.sources.embedding.chooseModel"))
    expect(choose).to_be_visible()
    chosen_box = choose.bounding_box()
    assert chosen_box is not None, "choose-model link"
    assert chosen_box["width"] >= 24 and chosen_box["height"] >= 24, chosen_box

    upload_alert = page.get_by_test_id("sources-upload-error")
    expect(upload_alert).to_contain_text(EMBEDDING_NOT_CONFIGURED)
    expect(upload_alert.get_by_role("link", name=AI_SETUP)).to_have_attribute(
        "href", "/settings/ai-regeln"
    )

    _open_dock(page, novel_id)
    page.get_by_role("button", name=t("knowledge.dock.extract")).click()
    dock = page.get_by_test_id("knowledge-dock")
    alert = dock.get_by_role("alert")
    expect(alert).to_contain_text(LLM_NOT_CONFIGURED)
    expect(alert.get_by_role("link", name=AI_SETUP)).to_have_attribute(
        "href", "/settings/ai-regeln"
    )
