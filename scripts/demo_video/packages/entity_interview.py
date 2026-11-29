"""Capture the live entity interview, from lore graph to saved canon entry."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, TypedDict

from playwright.sync_api import Page, expect

from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import CaptureError, Clip, entity_suggestion, paint_marker

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    import httpx

NAME = "Resonance Transponder LC-89"
DESCRIPTION = "Ein Relais, das auf den Druckverlauf der Station reagiert."
RELATION_TARGET = "Dr. Maya Chen"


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


class InterviewCopy(TypedDict):
    """Visible strings and the fake provider's key-line syntax for one locale."""

    name_line: str
    description_line: str
    relation_line: str
    description: str
    chapters: dict[str, tuple[str, str]]


def interview_copy(locale: str) -> InterviewCopy:
    """The package's visible copy and key-line syntax for one UI language."""
    copies: dict[str, InterviewCopy] = {
        "de": {
            "name_line": f"Name: {NAME}",
            "description_line": f"Beschreibung: {DESCRIPTION}",
            "description": DESCRIPTION,
            "relation_line": f"Beziehung: {RELATION_TARGET} | verbunden mit",
            "chapters": {
                "graph": (
                    "Der Lore-Graph",
                    "Der Demo-Roman bringt Figuren, Orte und Beziehungen mit.",
                ),
                "start": ("Interview starten", "Der Entitätstyp gibt die erste Frage vor."),
                "answers": (
                    "Vorschlag aufbauen",
                    "Name, Beschreibung und Beziehung werden zu einer prüfbaren Entität.",
                ),
                "review": (
                    "Vorschlag prüfen",
                    "Noch ist nichts gespeichert — die Kontrolle bleibt beim Autor.",
                ),
                "handover": (
                    "Formular übernehmen",
                    "Das Interview füllt das echte Entitätsformular vor.",
                ),
                "saved": (
                    "Entität speichern",
                    "Entität und Beziehung stehen jetzt im Lore-Graph.",
                ),
            },
        },
        "en": {
            "name_line": f"Entity name: {NAME}",
            "description_line": (
                "Description: A relay that responds to the station's pressure curve."
            ),
            "description": "A relay that responds to the station's pressure curve.",
            "relation_line": f"Relation: {RELATION_TARGET} | connected to",
            "chapters": {
                "graph": (
                    "Open the lore graph",
                    "Dead Signal already connects its characters, places, and systems.",
                ),
                "start": (
                    "Start an entity interview",
                    "Choose Object and answer the assistant's first question.",
                ),
                "answers": (
                    "Build the proposal",
                    "A name, description, and relation to Dr. Maya Chen become one "
                    "reviewable entity.",
                ),
                "review": (
                    "Review before saving",
                    "Nothing reaches the knowledge base until you approve the proposal.",
                ),
                "handover": (
                    "Check the prefilled form",
                    "The interview hands its answers to the normal entity form.",
                ),
                "saved": (
                    "Save to the knowledge graph",
                    "The relay and its relation to Dr. Maya Chen join Dead Signal.",
                ),
            },
        },
        "fr": {
            "name_line": f"Nom : {NAME}",
            "description_line": (
                "Description : Un relais qui réagit à la courbe de pression de la station."
            ),
            "description": "Un relais qui réagit à la courbe de pression de la station.",
            "relation_line": f"Relation : {RELATION_TARGET} | reliée à",
            "chapters": {
                "graph": (
                    "Ouvrir le graphe du lore",
                    "Dead Signal contient déjà des personnages, des lieux et des systèmes reliés.",
                ),
                "start": (
                    "Démarrer un entretien d'entité",
                    "Choisissez Objet et répondez à la première question de l'assistant.",
                ),
                "answers": (
                    "Construire la proposition",
                    "Un nom, une description et un lien avec Dr. Maya Chen forment une "
                    "entité à vérifier.",
                ),
                "review": (
                    "Vérifier avant d'enregistrer",
                    "Rien n'atteint la base de connaissances avant votre approbation.",
                ),
                "handover": (
                    "Vérifier le formulaire prérempli",
                    "L'entretien transmet ses réponses au formulaire d'entité habituel.",
                ),
                "saved": (
                    "Enregistrer dans le graphe",
                    "Le nouveau relais et son lien avec Dr. Maya Chen font maintenant "
                    "partie de Dead Signal.",
                ),
            },
        },
    }
    return copies[locale]


def capture(page: Page, api: httpx.Client, novel_id: str, locale: str) -> Clip:
    """Drive the real interview UI and return one recording's chapter map."""
    copy = interview_copy(locale)
    existing = api.get(f"/api/knowledge/novels/{novel_id}/entities")
    existing.raise_for_status()
    ensure_demo_entities(existing.json())
    recorder = Recorder(page, copy["chapters"])

    page.goto(f"/novels/{novel_id}/knowledge/graph")
    graph_page = page.get_by_test_id("graph-page")
    expect(graph_page).to_be_visible()
    expect(page.get_by_test_id("graph-node").first).to_be_visible()
    recorder.hold(0.3)
    recorder.start()

    with recorder.chapter("graph", keep_clear=page.get_by_test_id("graph-canvas")) as handle:
        handle.hold(3.8)

    # Opening the panel stays outside the chapters: the click runs in the never-shown
    # tail without the recorder's filmed pointer glide, so only the page's own click and
    # the panel's render delay sit between the chapters.
    page.get_by_test_id("graph-new-entity").click()

    panel = page.get_by_test_id("entity-interview")
    proposal = page.get_by_test_id("entity-interview-proposal")
    with recorder.chapter("start", proposal, ready=panel) as handle:
        handle.click(page.get_by_test_id("entity-interview-type-object"))
        handle.hold(0.8)
        handle.hold(1.2)
        handle.click(page.get_by_test_id("entity-interview-start"))
        expect(proposal).to_be_visible()

    composer = page.get_by_test_id("entity-interview-composer").locator("textarea")
    send = page.get_by_test_id("entity-interview-send")
    # Frame the whole panel, not the proposal card: the composer and the Send control
    # are the interaction this chapter records, and the card's slice crops them away.
    with recorder.chapter("answers", panel, ready=proposal) as handle:
        for line, expected in (
            (copy["name_line"], NAME),
            (copy["description_line"], copy["description"]),
            (copy["relation_line"], RELATION_TARGET),
        ):
            composer.fill(line)
            handle.hold(1.6)
            handle.click(send)
            expect(proposal).to_contain_text(expected)

    transcript = page.get_by_test_id("entity-interview-transcript")
    save = page.get_by_test_id("entity-interview-save")
    with recorder.chapter("review", transcript) as handle:
        page.get_by_test_id("entity-interview-proposal-body").evaluate(
            "element => { element.scrollTop = element.scrollHeight; }"
        )
        transcript.evaluate("element => { element.scrollTop = element.scrollHeight; }")
        expect(save).to_be_enabled()
        handle.hold(4.0)

    dialog = page.get_by_test_id("entity-create-dialog")
    with recorder.chapter("handover", dialog, ready=save) as handle:
        handle.click(save)
        expect(dialog).to_be_visible()
        expect(dialog.get_by_test_id("entity-create-name")).to_have_value(NAME)
        expect(dialog.get_by_test_id("entity-create-relation-0-entity")).to_have_value(
            RELATION_TARGET
        )
        handle.hold(3.75)
        handover_out = paint_marker(
            page.screenshot(),
            dialog.bounding_box(),
            "handover",
            edge="outgoing",
            min_live=3.6,
        )
        # Saving closes the dialog, so its focus is measured before this click.
        handle.click(page.get_by_test_id("entity-create-save"), leaves=True)

    dossier = page.get_by_test_id("entity-dossier")
    relation_list = dossier.locator("#dossier-relations")
    with recorder.chapter("saved", relation_list, ready=graph_page) as handle:
        expect(dialog).not_to_be_visible()
        expect(dossier).to_be_visible()
        expect(dossier).to_contain_text(NAME)
        expect(dossier).to_contain_text(RELATION_TARGET)
        expect(relation_list).to_be_visible()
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
    return replace(clip, paint_markers=(handover_out,))
