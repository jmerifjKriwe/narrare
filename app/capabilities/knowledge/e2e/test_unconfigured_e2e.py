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

from app.capabilities.knowledge.e2e.conftest import (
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

if TYPE_CHECKING:
    from pathlib import Path

    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

# The shared catalogs' de-DE text (i18n/de.json).
EMBEDDING_NOT_CONFIGURED = (
    "Für diese Aufgabe ist noch kein Embedding-Modell eingerichtet. "
    "Der Weg führt über Einstellungen → KI-Regeln."
)
LLM_NOT_CONFIGURED = (
    "Für diese Aufgabe ist noch kein Textmodell eingerichtet. "
    "Der Weg führt über Einstellungen → KI-Regeln."
)
AI_SETUP = "KI-Regeln öffnen"

UPLOAD_PROSE = "Mira und Kavic im Hafen. Der Leuchtturm schwieg."
EXTRACTION_PROSE = "Mira ist 34. Mira trifft Kavic."


def _goto_sources(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}/knowledge/sources")
    expect(page.get_by_test_id("sources-page")).to_be_visible(timeout=BOOT_TIMEOUT)


def _open_dock(page: Page, novel_id: str) -> None:
    """The workspace's Wissen tab — the dock registry's own door."""
    page.goto(f"{BASE}/novels/{novel_id}")
    page.get_by_role("group", name="Dock-Ansichten").get_by_role("button", name="Wissen").click()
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

    upload_alert = page.get_by_test_id("sources-upload-error")
    expect(upload_alert).to_contain_text(EMBEDDING_NOT_CONFIGURED)
    expect(upload_alert.get_by_role("link", name=AI_SETUP)).to_have_attribute(
        "href", "/settings/ai-regeln"
    )

    _open_dock(page, novel_id)
    page.get_by_role("button", name="Kapitel extrahieren").click()
    dock = page.get_by_test_id("knowledge-dock")
    alert = dock.get_by_role("alert")
    expect(alert).to_contain_text(LLM_NOT_CONFIGURED)
    expect(alert.get_by_role("link", name=AI_SETUP)).to_have_attribute(
        "href", "/settings/ai-regeln"
    )
