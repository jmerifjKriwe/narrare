"""Capture the live entity interview, from lore graph to saved canon entry."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from playwright.sync_api import expect

from scripts.demo_video.focus import union_focus
from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import (
    CaptureError,
    Clip,
    Focus,
    entity_suggestion,
    paint_marker,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    import httpx
    from playwright.sync_api import Locator, Page

NAME = "Resonance Transponder LC-89"
DESCRIPTION = "A relay that responds to the station's pressure curve."
RELATION_TARGET = "Dr. Maya Chen"
# The three sentences the author types. The provider stand-in matches each whole
# line exactly; the product UI never needs a marked syntax.
ANSWERS: tuple[tuple[str, str, str], ...] = (
    (
        "A resonance transponder, an LC-89.",
        NAME,
        "Noted. What does it do or open?",
    ),
    (
        "A relay for the station's pressure curve.",
        DESCRIPTION,
        "Noted. Who made or owns it?",
    ),
    (
        "It belongs to Dr. Maya Chen.",
        RELATION_TARGET,
        "Noted. Where did it begin?",
    ),
)
# The one-hop cluster around Dr. Maya Chen in the bundled Dead Signal graph.
CLUSTER = (
    "ARIA (Autonomous Response and Intelligence Algorithm)",
    "Director Kavic",
    "Dr. Lila Chen",
    "Nevada Tiefraumarray",
)
THINKING = "The assistant is thinking ..."
THINKING_BY_LOCALE = {
    "de": "Der Assistent überlegt ...",
    "en": THINKING,
    "fr": "L'assistant réfléchit ...",
}


def _one[Row](rows: Iterable[Row], predicate: Callable[[Row], bool], message: str) -> Row:
    """The one row a postcondition requires; a missing row is a named failure."""
    for row in rows:
        if predicate(row):
            return row
    raise CaptureError(message)


def ensure_demo_entities(rows: Sequence[Mapping[str, object]]) -> None:
    """Fail clearly when the canonical demo changes under the capture."""
    if not any(row.get("name") == RELATION_TARGET for row in rows):
        raise CaptureError(f"dead-signal is missing the relation target {RELATION_TARGET!r}")
    if any(row.get("name") == NAME for row in rows):
        raise CaptureError(f"dead-signal already exists with the new entity name {NAME!r}")


def interview_copy(locale: str) -> dict[str, tuple[str, str]]:
    """The bundled English narrative and its German/French UI translations."""
    copies: dict[str, dict[str, tuple[str, str]]] = {
        "de": {
            "graph": (
                "Der Lore-Graph des Romans",
                "Dead Signals Figuren, Orte und Systeme, verbunden.",
            ),
            "start": (
                "Eine neue Entität anlegen",
                "Neue Entität, Typ Objekt: Der Assistent führt weiter.",
            ),
            "name": (
                "Das Objekt benennen",
                "Name eintippen; der Assistent fragt nach seiner Funktion.",
            ),
            "complete": (
                "Vorschlag vervollständigen",
                "Zweck und Besitzer folgen; der Vorschlag füllt sich.",
            ),
            "review": (
                "Ein Vorschlag, kein Kanon",
                "Speichern öffnet das vorausgefüllte Formular. Nichts wird vorher gespeichert.",
            ),
            "saved": (
                "Sie wird Teil des Lore-Graph",
                "Das neue Objekt, verknüpft mit Dr. Maya Chen.",
            ),
        },
        "en": {
            "graph": (
                "The lore graph of your novel",
                "Dead Signal's people, places and systems, connected.",
            ),
            "start": (
                "Start a new entity",
                "New entity, type Object: the assistant takes it from there.",
            ),
            "name": (
                "Name the object",
                "Type its name; the assistant asks its purpose.",
            ),
            "complete": (
                "Complete the proposal",
                "Purpose and owner follow; the proposal fills in.",
            ),
            "review": (
                "A proposal, not canon yet",
                "Save opens the prefilled form. Nothing is stored until you confirm.",
            ),
            "saved": (
                "It joins the lore graph",
                "The new object, linked to Dr. Maya Chen.",
            ),
        },
        "fr": {
            "graph": (
                "Le graphe du lore de votre roman",
                "Les personnages, lieux et systèmes de Dead Signal, reliés.",
            ),
            "start": (
                "Créer une nouvelle entité",
                "Nouvelle entité, type Objet : l'assistant prend le relais.",
            ),
            "name": (
                "Nommer l'objet",
                "Tapez son nom ; l'assistant demande à quoi il sert.",
            ),
            "complete": (
                "Compléter la proposition",
                "Destination et propriétaire suivent ; la proposition se remplit.",
            ),
            "review": (
                "Une proposition, pas le canon",
                "Enregistrer ouvre le formulaire prérempli. Rien n'est stocké avant votre accord.",
            ),
            "saved": (
                "Elle rejoint le graphe du lore",
                "Le nouvel objet, relié à Dr. Maya Chen.",
            ),
        },
    }
    return copies[locale]


def _node(page: Page, name: str) -> Locator:
    """One lore-graph node card, addressed by the entity name it shows.

    The card also shows a content snippet, and other entities' snippets name
    this one in prose — a substring filter matches those cards too. The exact
    name span inside the card is the one address only the named card carries.
    """
    return page.get_by_test_id("graph-node").filter(has=page.get_by_text(name, exact=True))


def _union_focus(locators: Sequence[Locator], *, subject: str = "lore-graph node") -> Focus:
    """The normalized union of measured boxes for one named kind of element."""
    boxes = [box for locator in locators if (box := locator.bounding_box()) is not None]
    if len(boxes) != len(locators):
        article = "an" if subject[0].lower() in "aeiou" else "a"
        raise CaptureError(f"{article} {subject} the capture frames is not on the page")
    focus = union_focus(boxes)
    if focus is None:
        framed_subject = subject if len(locators) == 1 else f"{subject}s"
        verb = "has" if len(locators) == 1 else "have"
        raise CaptureError(f"the framed {framed_subject} {verb} no visible area")
    return focus


def _replace_focus(clip: Clip, chapter_id: str, focus: Focus) -> Clip:
    """Apply what the package measured once its locators were still mounted."""
    return replace(
        clip,
        chapters=tuple(
            replace(chapter, focus=focus, keep_clear=focus) if chapter.id == chapter_id else chapter
            for chapter in clip.chapters
        ),
    )


def capture(page: Page, api: httpx.Client, novel_id: str, locale: str) -> Clip:
    """Drive the real interview UI and return one recording's chapter map."""
    copy = interview_copy(locale)
    existing = api.get(f"/api/knowledge/novels/{novel_id}/entities")
    existing.raise_for_status()
    ensure_demo_entities(existing.json())
    recorder = Recorder(page, copy)

    page.goto(f"/novels/{novel_id}/knowledge/graph")
    graph_page = page.get_by_test_id("graph-page")
    expect(graph_page).to_be_visible()
    expect(page.get_by_test_id("graph-node").first).to_be_visible()
    cluster_nodes = [_node(page, name) for name in CLUSTER]
    for node in cluster_nodes:
        expect(node).to_be_visible()
    # The camera target is measured before the interview; the graph layout the
    # first chapter shows is the imported one.
    cluster_focus = _union_focus(cluster_nodes)
    recorder.hold(0.3)
    recorder.start()

    with recorder.chapter("graph") as handle:
        handle.hold(3.8)

    new_entity = page.get_by_test_id("graph-new-entity")
    panel = page.get_by_test_id("entity-interview")
    proposal = page.get_by_test_id("entity-interview-proposal")
    # The chapter opens full frame so the filmed New entity click is visible; the
    # panel becomes its keep-clear once it opens, and Object/Start follow there.
    with recorder.chapter("start", keep_clear=panel, ready=new_entity) as handle:
        handle.click(new_entity)
        expect(panel).to_be_visible()
        handle.click(page.get_by_test_id("entity-interview-type-object"))
        handle.hold(0.8)
        handle.hold(1.2)
        handle.click(page.get_by_test_id("entity-interview-start"))
        expect(proposal).to_be_visible()

    composer = page.get_by_test_id("entity-interview-composer").locator("textarea")
    send = page.get_by_test_id("entity-interview-send")
    transcript = page.get_by_test_id("entity-interview-transcript")

    def answer_beat(
        identifier: str, answers: Sequence[tuple[str, str, str]], rest_seconds: float
    ) -> None:
        """Type and send one beat's answers; the proposal build stays in frame."""
        with recorder.chapter(identifier, panel, ready=proposal) as handle:
            for answer, expected, reply in answers:
                handle.type_text(composer, answer)
                expect(composer).to_have_value(answer)
                handle.click(send)
                expect(transcript).to_contain_text(THINKING_BY_LOCALE[locale])
                expect(transcript).to_contain_text(reply)
                expect(proposal).to_contain_text(expected)
                # Keep the newest exchange in the transcript's viewport: the panel is
                # short and the log scrolls, or the reply below the composer is unseen.
                transcript.evaluate("element => { element.scrollTop = element.scrollHeight; }")
            # Rest on the reply the beat ends on, so its proposal state is the
            # chapter's last live frame rather than the thinking latency before it.
            handle.hold(rest_seconds)

    # The first answer names the entity and draws the assistant's next question;
    # the remaining answers complete the proposal. Both beats frame the panel.
    answer_beat("name", ANSWERS[:1], 0.8)
    answer_beat("complete", ANSWERS[1:], 0.5)

    save = page.get_by_test_id("entity-interview-save")
    dialog = page.get_by_test_id("entity-create-dialog")
    # Full frame: the proof is the proposal turning into the real entity form.
    with recorder.chapter("review", keep_clear=dialog) as handle:
        page.get_by_test_id("entity-interview-proposal-body").evaluate(
            "element => { element.scrollTop = element.scrollHeight; }"
        )
        transcript.evaluate("element => { element.scrollTop = element.scrollHeight; }")
        expect(save).to_be_enabled()
        handle.click(save)
        expect(dialog).to_be_visible()
        expect(dialog.get_by_test_id("entity-create-name")).to_have_value(NAME)
        expect(dialog.get_by_test_id("entity-create-relation-0-entity")).to_have_value(
            RELATION_TARGET
        )
        handle.hold(3.75)
        review_out = paint_marker(
            page.screenshot(),
            dialog.bounding_box(),
            "review",
            edge="outgoing",
            min_live=3.5,
        )
        # Saving closes the dialog, so its focus is measured before this click.
        handle.click(page.get_by_test_id("entity-create-save"), leaves=True)

    dossier = page.get_by_test_id("entity-dossier")
    expect(dialog).not_to_be_visible()
    expect(dossier).to_be_visible()
    expect(dossier).to_contain_text(NAME)
    expect(dossier).to_contain_text(DESCRIPTION)
    expect(dossier).to_contain_text(RELATION_TARGET)
    saved_focus = _union_focus([dossier], subject="entity dossier")

    with recorder.chapter("saved", ready=dossier) as handle:
        handle.hold(4.0)

    entities = api.get(f"/api/knowledge/novels/{novel_id}/entities")
    entities.raise_for_status()
    rows = entities.json()
    saved = _one(rows, lambda row: row["name"] == NAME, f"saved entity {NAME!r} is missing")
    target = _one(
        rows,
        lambda row: row["name"] == RELATION_TARGET,
        f"relation target {RELATION_TARGET!r} is missing",
    )
    relations = api.get(f"/api/knowledge/novels/{novel_id}/relations")
    relations.raise_for_status()
    relation = _one(
        relations.json(),
        lambda row: row["from_entity_id"] == saved["id"] and row["to_entity_id"] == target["id"],
        f"saved relation from {NAME!r} to {RELATION_TARGET!r} is missing",
    )
    suggestion = entity_suggestion(saved, target, relation)

    clip = recorder.clip("entity_interview", (suggestion,))
    clip = _replace_focus(clip, "graph", cluster_focus)
    clip = _replace_focus(clip, "saved", saved_focus)
    return replace(clip, paint_markers=(review_out,))
