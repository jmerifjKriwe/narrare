# Regeneration Trigger Unification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Video- und Screenshot-Regeneration lösen nur aus, wenn sich ihr Output ändern kann, entscheiden mit einem gemeinsamen Kern — und Screenshots wählen dabei pro Shot statt alles-oder-nichts.

**Architecture:** Ein neues gemeinsames Modul `scripts/regeneration_decide.py` übernimmt Footer-Scan, Diff-/Message-Lesen, Range-Validierung und BEFORE-Aufweitung. Beide `*_decide.py` behalten ihre Pfadtabelle als dünne Schicht darüber. Screenshots bekommt ein Per-Shot-Mapping aus dem Manifest und eine `--shots`-Teilmenge im Capture; die Workflows bleiben getrennt und bekommen Parität bei BEFORE-Aufweitung und hartem `ref: main`.

**Tech Stack:** Python 3.14, GitHub Actions YAML, just, pytest über die bestehenden Decide-Tests.

**Spec:** Chat-Design vom 2026-12-13 in der Plan-Session, auf Owner-Wunsch direkt in den Plan übergegangen; Entscheidungen: A+B-Kombination, Wochenlauf bleibt, Screenshot-Fallback alle Frames, manueller Screenshot-Dispatch hart auf main.

## Global Constraints

- Kein `paths:`-Filter auf `push`, keine PR-Events, Wochen-Cron bleibt (Screenshots So 06:00, Video So 07:00) — der billige Decide-Job läuft weiter bei jedem Push auf `main`.
- Footer-Semantik unverändert: `Demo videos:` / `Screenshots:` mit `regenerate` / `skip`, `regenerate` gewinnt immer, `--no-merges`-Scan, Bot-Commits ohne Footer, Pending-PR-Suppression unberührt.
- Capture ist en-US: Nur en-i18n-Dateien lösen aus; de/fr allein löst nie aus.
- Screenshot-Fallback: Geteilte oder unzugeordnete Pfade bedeuten immer alle 30 Shots — nie raten, was ein Pfad nicht trifft.
- Manueller Screenshot-Dispatch läuft hart ab `main` mit sichtbarem Hinweis im Lauf-Log; Video-Capture-vom-Ref mit Publish ab `main` bleibt unverändert.
- Keine neuen User-Oberflächen, keine Schema-Änderung; Routing vor erstem Dispatch ist Lane A, weil gemeinsames Modul plus Per-Shot den Lane-B-Rahmen sprengen.
- Commits erst nach grünem Review-Gate des Tasks, typ `chore(tooling)`, Trailer `Assisted-by` setzt der commitende Agent; Push nach jeder grünen Task-Gruppe.

## Review Focus

- Verdrängter Push bei Screenshots: UI-Pfad aus einem übersprungenen Push muss im aufgeweiteten Bereich auftauchen und auslösen.
- de/fr-Only-Änderung löst in keiner Pipeline aus; en-i18n löst bei Video alle Recipes und bei Screenshots die betroffenen bzw. alle Shots aus.
- Geteilte Datei (`web/globals.css`, Tokens, Layout, Fonts) fällt bei Screenshots auf alle 30 Shots zurück, bei Video auf alle Recipes.
- Umbenannte/gelöschte Recipe-, Package- oder Shot-Datei darf weder crashen noch fälschlich alles oder nichts auswählen.
- Manueller Screenshot-Dispatch von einem Feature-Branch mit abweichenden Assets erzeugt einen PR, dessen Diff nur Assets und Index gegen `main` enthält — keine Feature-Commits.

## File Structure

- Create: `scripts/regeneration_decide.py` — gemeinsamer Kern: `footer_action(messages, keyword)`, `commit_messages(before, sha)`, `changed_files(before, sha)`, `validate_range(before, sha)`, `resolve_before(before, sha, workflow_file, repository, token)`.
- Modify: `scripts/demo_video_decide.py`, `scripts/screenshots_decide.py` — nur noch Pfadtabellen und Auswahl; rufen den Kern.
- Modify: `scripts/screenshot_manifest.py` — Shot-Zuordnung zu Pfaden (`shots_for_paths(changed) -> list[str] | None`, `None` = alle).
- Modify: `scripts/screenshots.py` — Capture-Teilmenge per `--shots`, Index immer vollständig aus dem Manifest.
- Modify: `.github/workflows/demo-videos.yml`, `.github/workflows/screenshots.yml` — gemeinsamer Widening-Aufruf, Screenshot-Parität, hartes `ref: main`.
- Modify: `CONTRIBUTING.md:216-254` — Policy-Texte für eingeengte Muster, Per-Shot und Dispatch-Verhalten, je im Task, der das Verhalten ändert.
- Test: bestehende Decide-Tests beider Pipelines unter `app/kernel/tests/` plus neue Tests für Kern, Tabellen und Mapping im selben Testmodul-Verbund.

---

### Task 1: Gemeinsamer Decide-Kern, verhaltensgleich

**Files:**
- Create: `scripts/regeneration_decide.py`
- Modify: `scripts/demo_video_decide.py:59-66,159-190`, `scripts/screenshots_decide.py:45-52,78-106`
- Test: `app/kernel/tests/test_demo_video_decide.py`, Screenshot-Decide-Testmodul

**Interfaces:**
- Consumes: nichts.
- Produces: `footer_action(messages: str, keyword: str) -> str | None` (`"regenerate"`/`"skip"`), `commit_messages(before: str, sha: str) -> str`, `changed_files(before: str, sha: str) -> list[str]`, `validate_range(before: str, sha: str) -> None`, `resolve_before(before: str, sha: str, workflow_file: str, repository: str, token: str) -> str` — liefert `before`, oder die SHA des letzten erfolgreichen Laufs desselben Workflows, wenn diese Ancestor von `sha` ist. Beide Decider und beide Workflows ab Task 4 konsumieren genau diese Signaturen.

- [ ] **Step 1: Failing test für einen Kern-Ablauf schreiben** — verdrängter Bereich: `footer_action` erkennt `regenerate` auch, wenn es nicht im letzten Commit steht; `resolve_before` gibt bei nicht-ancestor SHA den übergebenen `before` unverändert zurück (subprocess für `gh api` im Test gemockt).
- [ ] **Step 2: Tests laufen lassen, FAIL bestätigt** — Run: `just test-file app/kernel/tests/test_demo_video_decide.py` (plus Screenshot-Testmodul). Expected: Import-/Attributfehler auf dem neuen Modul.
- [ ] **Step 3: Kern implementieren, beide Decider darauf umstellen** — Bestehende Logik 1:1 verschieben, Fehlermeldungen und Exit-Verhalten der bisherigen Scripte erhalten, keine Pfadmuster ändern.
- [ ] **Step 4: Tests grün** — Run: beide Decide-Testmodule plus `just check`. Expected: PASS, bestehende Assertions unverändert grün.
- [ ] **Step 5: Review-Gate, dann Commit** — `chore(tooling): extract shared regeneration decision core`.

### Task 2: Pfadtabelen einengen, beide Pipelines

**Files:**
- Modify: `scripts/demo_video_decide.py:50-57`, `scripts/screenshots_decide.py:40-43`
- Modify: `CONTRIBUTING.md:216-254` (nur die Pfadlisten-Abschnitte)
- Test: beide Decide-Testmodule

**Interfaces:**
- Consumes: Kern aus Task 1 unverändert.
- Produces: eingeengte Tabellen — `i18n/` nur en-Lokale, `web/` ohne Test-/Config-Muster, `video/` ohne Test-/Doc-Muster, `scripts/demo_video/*.py` ohne reine Review-/Shutdown-Pfade, Demo-Archiv nur der genutzte `dead-signal`-Teil. Der Implementer verifiziert die exakten Muster gegen den tatsächlichen Baum (`i18n/`-Layout, `web/`-Testdateien), bevor er codiert, und pinnt sie in den Tests.

- [ ] **Step 1: Failing tests schreiben** — de-i18n-Datei in `changed_files` ergibt bei beiden Decidern `run=False`; en-i18n ergibt `run=True`; `web/**/*.test.*` ergibt False; `video/`-Testdatei ergibt bei Video False; ungenutzter Demo-Archivpfad ergibt False, `dead-signal` True.
- [ ] **Step 2: FAIL bestätigen** — Run: beide Decide-Tests. Expected: FAIL an den neuen Assertions, bestehende grün.
- [ ] **Step 3: Muster einengen und CONTRIBUTING-Pfadlisten angleichen** — Keine Änderung an Footer-, Prioritäts- oder Auswahl-Logik.
- [ ] **Step 4: Tests grün** — Run: beide Decide-Tests plus `just check`. Expected: PASS.
- [ ] **Step 5: Review-Gate, dann Commit** — `chore(tooling): narrow regeneration path tables to output-changing inputs`.

### Task 3: Screenshots Per-Shot plus Capture-Teilmenge

**Files:**
- Modify: `scripts/screenshot_manifest.py` (nach `SHOTS`, `:141-362`)
- Modify: `scripts/screenshots_decide.py` (Auswahl statt Boolean)
- Modify: `scripts/screenshots.py` (CLI-Filter, Publish)
- Modify: `.github/workflows/screenshots.yml:52-55,96-97` (Outputs `shots`/`shots_json` durchreichen)
- Test: Screenshot-Decide-Testmodul, Manifest-Tests

**Interfaces:**
- Consumes: `changed_files` aus Task 1; Shot-Identifikation ist das bestehende Feld der `SHOTS`-Einträge — der Implementer nutzt den vorhandenen Schlüssel, erfindet keinen zweiten.
- Produces: `shots_for_paths(changed: Iterable[str]) -> list[str] | None` im Manifest (`None` = alle Shots, Fallback für geteilte/unzugeordnete Pfade); Decider-Outputs `shots`, `shots_json` analog Video `recipes/recipes_json`; `scripts/screenshots.py --shots <csv>` capturet nur diese Shots, der Index wird immer vollständig gerendert.

- [ ] **Step 1: Failing tests schreiben** — Routen-/Komponentenpfad eines Shots wählt nur dessen Shot(s); `web/globals.css` und ein unzugeordneter `web/`-Pfad ergeben `None`/alle; `--shots` mit einem Shot schreibt nur dessen PNG, Index enthält alle Einträge.
- [ ] **Step 2: FAIL bestätigen** — Run: Screenshot-Tests. Expected: FAIL, Mapping-Funktion existiert nicht.
- [ ] **Step 3: Mapping, Decider-Auswahl, CLI-Filter, Workflow-Durchreichung implementieren** — `skip`-Footer greift nur bei leerer Auswahl ohne globalen Pfad; `regenerate` und erster Push wählen alle Shots wie bisher.
- [ ] **Step 4: Tests grün** — Run: Screenshot-Tests plus `just check`. Expected: PASS, Voll-Capture ohne `--shots` unverändert.
- [ ] **Step 5: Review-Gate, dann Commit** — `chore(tooling): select screenshots per shot instead of all-or-nothing`.

### Task 4: Workflow-Parität — BEFORE-Aufweitung und hartes `main`

**Files:**
- Modify: `.github/workflows/screenshots.yml` (Decide-Job `:30-55`, Checkout `:81-83`)
- Modify: `.github/workflows/demo-videos.yml:60-68` (Inline-`gh api` durch Kern-Aufruf ersetzen, Verhalten gleich)
- Modify: `CONTRIBUTING.md:216-231` (Dispatch-Verhalten Screenshots)
- Test: Kern-Tests aus Task 1 decken `resolve_before` ab; Workflow-Syntax über `just check`, falls dort verankert, sonst dokumentierter lokaler YAML-Check des Implementers

**Interfaces:**
- Consumes: `resolve_before` aus Task 1.
- Produces: Screenshot-Decide mit `actions: read` plus `REPOSITORY`/`GH_TOKEN`-Env und demselben Widening-Schritt wie Video; Screenshot-Checkout mit `ref: main`, erklärendem Kommentar und Log-Hinweis, von welchem Ref und welcher SHA capturet wurde.

- [ ] **Step 1: Failing test für den Screenshot-Widening-Pfad schreiben** — Auf Decider-Ebene: übergebener aufgeweiteter `before` enthält den UI-Pfad des verdrängten Pushes und ergibt `run=True`. (Der YAML-Schritt selbst wird durch den Kern-Test aus Task 1 gepinnt, nicht durch einen Workflow-Test.)
- [ ] **Step 2: FAIL bestätigen** — Run: Screenshot-Decide-Tests. Expected: FAIL, weil der Workflow den weiten Bereich noch nicht übergibt.
- [ ] **Step 3: Beide Workflows auf den Kern-Aufruf umstellen; Screenshot-Checkout hart auf `main` mit Kommentar und Hinweis-Log** — Video-Publish-Checkout und sein Kommentar bleiben unverändert.
- [ ] **Step 4: Tests grün** — Run: beide Decide-Tests plus `just check`. Expected: PASS.
- [ ] **Step 5: Review-Gate, dann Commit** — `chore(tooling): widen screenshot diff range and pin dispatch to main`.

### Task 5: Gesamtverifikation und Whole-Branch-Review

**Files:** keine neuen Änderungen außer Review-Fixes in den Task-Dateien oben.

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces: grüner Branch mit Beleg, dass kein Trigger-Verhalten außerhalb der Global Constraints abweicht.

- [ ] **Step 1: Volle Gates lesen** — Run: `just check`, beide Decide-Testmodule, Manifest-Tests. Expected: PASS mit gelesener Ausgabe.
- [ ] **Step 2: Manuelle Dispatch-Probe dokumentieren** — Screenshot-Workflow von einem Feature-Branch auslösen; erwarteter Beleg: Log-Hinweis nennt `main`, entstehender PR-Diff enthält nur Assets/Index. Kein Merge dieser Probe.
- [ ] **Step 3: Whole-Branch-Review gegen Review Focus** — Jeder der fünf Punkte mit Task und Test benannt oder als Fix im Task nachgezogen.
- [ ] **Step 4: Commit der Review-Fixes, falls welche fallen** — kein leerer Abschluss-Commit.