# The German face's own arrow is the catalog text these tests assert
# literally — an intentional character, not a confusable typo.
"""A bare writing instance says no model is configured and shows the way.

The stack carries no fake switch, no LLM provider and no embedding provider
(``bare_stack``), so the continuation's SSE door answers the honest
``llm-not-configured`` frame instead of a stand-in's prose. The ghost's error
face at the scene tail is the surface: it must name what is missing and link
to the AI rules. The retry may stay — the requirement is the notice and the
link.
"""

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, expect

from app.capabilities.writing.e2e.conftest import (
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
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(120)]

BASE = WEB_URL
PROSE = "Szenenprosa"
CONTINUE_LABEL = "Weiterschreiben"
SEED_BODY = "Der Nebel kam von See."

# The shared catalogs' de-DE text (i18n/de.json).
LLM_NOT_CONFIGURED = (
    "Für diese Aufgabe ist noch kein Textmodell eingerichtet. "
    "Der Weg führt über Einstellungen → KI-Regeln."
)
AI_SETUP = "KI-Regeln öffnen"


def test_a_continuation_on_a_bare_instance_shows_the_notice(bare_stack: Stack, page: Page) -> None:
    """Install, seed one scene, ask for prose: the real SSE door refuses by
    name and the ghost's alert carries the notice and the AI-rules link."""
    reset(DATABASE)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))

    novel = create_novel("Das Ghost-Buch")
    chapter = create_chapter(str(novel["id"]), "Ankunft")
    write_scene(str(chapter["id"]), SEED_BODY, title="Die Szene")

    page.goto(f"{BASE}/novels/{novel['id']}")
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()
    page.get_by_role("button", name=CONTINUE_LABEL).click()

    alert = page.get_by_test_id("ghost-error")
    expect(alert).to_contain_text(LLM_NOT_CONFIGURED)
    expect(alert.get_by_role("link", name=AI_SETUP)).to_have_attribute(
        "href", "/settings/ai-regeln"
    )
