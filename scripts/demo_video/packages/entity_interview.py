"""Capture the live entity interview, from lore graph to saved canon entry."""

from __future__ import annotations

import time
from dataclasses import replace
from typing import TYPE_CHECKING, TypedDict

from playwright.sync_api import Locator, Page, expect

from scripts.demo_video.focus import focus_for_locator
from scripts.demo_video_manifest import CaptureError, Chapter, Clip, entity_suggestion

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    import httpx

NAME = "Resonance Transponder LC-89"
DESCRIPTION = "Ein Relais, das auf den Druckverlauf der Station reagiert."
RELATION_TARGET = "Dr. Maya Chen"
CHAPTER_CLOCK_PRECONDITION = (
    "entity_interview chapter timing started before the lore graph was ready"
)


def _chapter_elapsed(chapter_started: float | None) -> float:
    """The chapter clock's elapsed time; a clock that never started fails by name."""
    if chapter_started is None:
        raise CaptureError(CHAPTER_CLOCK_PRECONDITION)
    return time.monotonic() - chapter_started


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


def _say(page: Page, text: str) -> None:
    composer = page.get_by_test_id("entity-interview-composer").locator("textarea")
    composer.fill(text)
    page.get_by_test_id("entity-interview-send").click()


def capture(page: Page, api: httpx.Client, novel_id: str, locale: str) -> Clip:
    """Drive the real interview UI and return one recording's chapter map."""
    copy = interview_copy(locale)
    existing = api.get(f"/api/knowledge/novels/{novel_id}/entities")
    existing.raise_for_status()
    ensure_demo_entities(existing.json())
    recording_started = time.monotonic()
    chapter_started: float | None = None
    chapters: list[Chapter] = []

    def elapsed() -> float:
        return _chapter_elapsed(chapter_started)

    def begin() -> float:
        now = elapsed()
        if chapters:
            chapters[-1] = replace(chapters[-1], end=now)
        return now

    def end(start: float, identifier: str, locator: Locator | None = None) -> None:
        title, caption = copy["chapters"][identifier]
        chapters.append(
            Chapter(
                id=identifier,
                title=title,
                caption=caption,
                start=start,
                end=elapsed(),
                focus=focus_for_locator(locator) if locator is not None else None,
            )
        )

    def hold(seconds: float) -> None:
        page.wait_for_timeout(int(seconds * 1000))

    page.goto(f"/novels/{novel_id}/knowledge/graph")
    expect(page.get_by_test_id("graph-page")).to_be_visible()
    expect(page.get_by_test_id("graph-node").first).to_be_visible()
    hold(0.3)
    trim_before = time.monotonic() - recording_started
    chapter_started = time.monotonic()

    start = 0.0
    hold(2.8)
    end(start, "graph")

    start = begin()
    page.get_by_test_id("graph-new-entity").click()
    panel = page.get_by_test_id("entity-interview")
    expect(panel).to_be_visible()
    hold(0.8)
    page.get_by_test_id("entity-interview-type-object").click()
    page.get_by_test_id("entity-interview-start").click()
    proposal = page.get_by_test_id("entity-interview-proposal")
    expect(proposal).to_be_visible()
    hold(1.0)
    end(start, "start", proposal)

    start = begin()
    _say(page, copy["name_line"])
    expect(proposal).to_contain_text(NAME)
    hold(0.8)
    _say(page, copy["description_line"])
    expect(proposal).to_contain_text(copy["description"])
    hold(0.8)
    _say(page, copy["relation_line"])
    expect(proposal).to_contain_text(RELATION_TARGET)
    hold(1.2)
    end(start, "answers", proposal)

    start = begin()
    page.get_by_test_id("entity-interview-proposal-body").evaluate(
        "element => { element.scrollTop = element.scrollHeight; }"
    )
    transcript = page.get_by_test_id("entity-interview-transcript")
    transcript.evaluate("element => { element.scrollTop = element.scrollHeight; }")
    expect(page.get_by_test_id("entity-interview-save")).to_be_enabled()
    hold(3.0)
    end(start, "review", transcript)

    start = begin()
    page.get_by_test_id("entity-interview-save").click()
    dialog = page.get_by_test_id("entity-create-dialog")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_test_id("entity-create-name")).to_have_value(NAME)
    expect(dialog.get_by_test_id("entity-create-relation-0-entity")).to_have_value(RELATION_TARGET)
    hold(2.5)
    end(start, "handover", dialog)

    page.get_by_test_id("entity-create-save").click()
    expect(dialog).not_to_be_visible()
    dossier = page.get_by_test_id("entity-dossier")
    expect(dossier).to_be_visible()
    expect(dossier).to_contain_text(NAME)
    expect(dossier).to_contain_text(RELATION_TARGET)
    relation_list = dossier.locator("#dossier-relations")
    expect(relation_list).to_be_visible()
    start = begin()
    hold(3.2)
    end(start, "saved", relation_list)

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

    duration = elapsed() + 0.4
    chapters[-1] = replace(chapters[-1], end=duration)
    return Clip(
        id="entity_interview",
        src="captures/entity_interview.webm",
        duration=duration,
        chapters=tuple(chapters),
        suggestions=(suggestion,),
        trim_before=trim_before,
    )
