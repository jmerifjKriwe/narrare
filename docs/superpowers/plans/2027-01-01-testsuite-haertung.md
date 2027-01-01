# Testsuite-Härtung – Umsetzungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans. Steps use checkbox syntax. Implementer und Reviewer sind getrennt; der Reviewer bearbeitet nichts. Jeder Dispatch nennt das Modell aus der lokalen Zuordnung. Vor dem Commit liegt ein grünes Review vor; gemergt wird nur vom Owner.

**Ziel:** Testzerstörung trifft nur nachweisbar eigene Wegwerf-Datenbanken; belegte Testrennen und Diagnoselücken werden an ihrer Ursache geschlossen; unbekannte Ursachen bleiben mit Beleg offen.

**Spec:** Die Architektur ist `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`. Bezugsspecs sind `docs/superpowers/specs/2026-11-06-release-process-design.md` (kein Reset gegen Container; offene Grenze), `docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md` (Chat-Attach), `docs/superpowers/specs/2026-12-01-test-suite-hardening-design.md` (bisherige Härtung) und `docs/superpowers/specs/2026-12-29-measured-test-durations-design.md` (Dauern). §2 ist die Entwurfsgrundlage für die neue Schutzarbeit, keine zusätzliche Spec. Nach Freigabe verschiebt die Build-Sitzung genau diese Plan-Datei nach `docs/superpowers/plans/2027-01-01-testsuite-haertung.md`, kopiert sie nicht und committet erst nach Review.

**Stack:** Python 3.14, pytest/pytest-asyncio/pytest-xdist, SQLAlchemy async, echtes PostgreSQL 19, Playwright, Vitest/jsdom, React/TanStack Router.

## 0. Ausgangsmessung und Befundmatrix

Zwei überlappende bewegliche Fenster von je 60 nicht abgebrochenen, abgeschlossenen `ci.yml`-Läufen, branchübergreifend und ohne Aggregate:

- Audit auf `aa18ef82d`: 735 Jobs, 729 sofort grün, 0 recovered, 6 fail_final.
- Unabhängiger Abruf am 01.01.2027 für den Plan: 744 Jobs, 738 pass, 0 recovered, 6 fail_final = 0,81 %; 10 cancelled Runs, 1 laufend, 139 übersprungene Jobs ausgeschlossen, 0 Abruffehler.
- Beobachtete Schieflagen: beide Writing-Shards je 1/22 Ausfälle (Shard 2 und 4); Frontend- und Backend-Shard 2 je 2/48 Ausfälle.

Das sind Momentaufnahmen, keine Kausalität und keine Flake-Rate. Die Job-IDs stammen aus dem ersten Fenster.

| Job-ID | Befund | Status auf `bd682fd8f` | Aufgabe |
| --- | --- | --- | --- |
| 164521837910 | #1697 Recovery-Schalter; Editor-PUT blockiert | behoben durch `5cd503a9b`; Regression absichern | T10 |
| 164489148066 | #1682 Kommentar-Restore, gespeicherten Body nicht abgewartet | behoben durch `d230c970c`; Regression absichern | T10 |
| 164532121295 | `AiRulesStep.test.tsx`, main: Soll 4, Ist 3; nur Zustand, kein Ursachengrund bewiesen | offen | T4, T5 |
| 164517312982 | in #1685: AiRules Soll 5, Ist 3 und `LoreGraphPage` Resize-Timeout | offen; fremder Strang | T6, T4 |
| 164499769767 | Sentinel-Job endet `failed` statt `done`; HTTP 200 ist kein Nachweis | offen | T7 |
| 164488962488 | Deadline-Test, gw1: „Not properly terminated“ | offen | T8 |

## 1. Grenzen, Lanes und Arbeitsweise

- **Keine Auswahl-, Gate- oder Abhängigkeitsänderung.** `scripts/` bleibt in `scripts/affected.py` inert. Keine festen Wartezeiten, Timeout-Erhöhungen, Retries, gelockerten Baselines oder neuen Gates. Schwere Gates laufen als `heavy-slot run "Label" -- just check`, `... -- just test`, `... -- just verify affected`; Exit 75 ist blockiert. `just test-file datei` ist genau ein Dateilauf. E2E: `just test-e2e-local 'exakte::node'`. `just test-e2e-file` erwartet einen DATEIPFAD, keinen `::node`; Chat-Attach nur nach dem vorhandenen Verfahren in `.github/workflows/_container-gates.yml` in einem eigens präparierten Wegwerfcontainer. Ein Teillauf ist kein Suite-Pass.
- **Lane vor Dispatch.** Lane A verlangt vorab geprüftes Design und Plan, zusätzliches E2E-Bein sowie Review je Task und Branchreview. Lane B gilt nur in einer Capability, ≤15 Dateien, ≤400 Zeilen, ohne neue Fläche/Route/Schema, und nur mit vorhandener grüner E2E-Abdeckung; Nachweise begrenzen sich auf die tatsächlich geprüften Pfade. Reine Teständerungen dürfen mehrere Capability-Ordner berühren, aber keine gemeinsamen Helfer oder Testkonfiguration. T1, T3, T5, T10, T11 und T12 (sobald gemeinsame Helfer entstehen) sind Lane A. T1 braucht auch die neue echte PG-Integrationsgegenprobe. Tooling ohne Frontend-Lane, insbesondere T7, T8 und T13, behauptet keine Lane B.
- **Attach.** `stack.py:19-23` sagt „nothing is reset“; `Stack.reset_database` truncatet unter Attach, und ein Writing-Test kodiert das. Diese Kollision wird in Code und Tests bereinigt. Destruktive Testhelfer verweigern Attach als sichere Abwehr innerhalb der Testinfrastruktur; das ist keine öffentliche Produkt-API. Der aktive Chat-Attach bleibt nutzbar. Eine Produkt- oder sonstige Vertragsänderung über Testhelfer hinaus wird vorher geklärt.
- **Öffentliche API bleibt.** Kein neues Produktmodul, keine Endpunkte; Schutz liegt in der Testinfrastruktur. Bestehende öffentliche Funktionen behalten Signatur und Verhalten außerhalb von Tests.
- **Ursache vor Fix.** Diagnose mit beobachtbarem Zustand, echter Datenbank und kontrollierten Barrieren. Ein bestätigter Produktfehler wird als eigener Lane-A-Fix mit Test und E2E-Nachweis geplant, nicht als Symptomfix. Keine DB-Mocks, keine fremden Datenbanken, kein Cleanup fremder Prozesse.
- **Abschluss.** Kleine PRs sequenziell; vor Commit Review, `Assisted-by`, kein Hook-Bypass; CI grün und alle Threads nach letztem Push gelöst; Merges und Auto-Merge nur durch den Owner; danach frischer `main`. Kein `gh pr merge`; #1681 ignorieren; #1685 nicht übernehmen. Ungeklärte Ursachen blockieren den betroffenen Abschluss.
- **Codeblöcke.** Alle folgenden Codeblöcke sind schematische Testorakel mit lokalen Beobachtungsgrößen und neuen Testnamen. Hilfsnamen bezeichnen zu beobachtende Werte oder noch zu schreibende Testhilfen, keine bereits vorhandenen Bibliotheks- oder Projekt-APIs.

## 2. Entwurfsgrundlage: kleinster sicherer Besitzschutz

**Lücke:** Der Reset-Pfad erlaubt unter Attach `TRUNCATE`; `drop_every_table`, `drop_database`, `db_rows.reset`, `Stack`-Vorbereitung und Sweep sind einzeln ungeschützt. `test_database` liefert unter Attach den Live-Namen, `url_for` denselben Server, und URLs können auf eine andere Datenbank zeigen. Vorhanden sind bereits `require_unattached`, `_NAMES`, `_RUN_DATABASES` und der Marker `host/boot/pid`.

**Alternativen:** Nur Aufrufer prüfen scheitert an vergessenen Pfaden. Namenspräfix-Checks scheitern an Attach und beliebigen Namen. Eine neue Token-/OID-Plattform wäre größer als die belegte Lücke. Gewählt wird ein zentraler Wächter an den destruktiven Grundelementen mit den vorhandenen Besitzdaten und einer Sperre nur bei konkreter Konkurrenz.

**Regeln:**
1. Vor jeder Verbindung steht die direkte Verwendung des vorhandenen `require_unattached(context)` und die Prüfung auf einen in diesem Prozess erzeugten Namen. Name allein oder `_NAMES` allein sind kein Besitznachweis. Bei Tabellenmutationen prüft die tatsächlich ändernde Zielverbindung `current_database()` und den vorhandenen Prozessmarker und führt die Mutation auf derselben Verbindung aus.
2. Anlage, normaler Drop und Sweep bleiben getrennte Rechte. Anlage erzeugt und registriert nur eine neue Datenbank; ein vorhandener unregistrierter Name wird weder kommentiert noch übernommen. Der normale Drop verlangt die laufende Registrierung. Der Sweep darf nur bei Marker zu Host/Boot, nachweislich totem PID und erzeugtem Namensmuster handeln; er prüft Marker und OID unter der Admin-Sperre und löscht die beobachtete Datenbank. Kein Präfix allein genügt.
3. Eine Advisory-Sperre wird nur genommen, wo eine konkrete Konkurrenz zwischen Anlage, Drop und Reset sie verlangt. Alle namensbasierten Operationen nehmen sie **einmal pro Vorgang** auf einer Admin-Verbindung an `postgres`, nicht auf der Zieldatenbank, und reichen Sperre/Kontext an innere Helfer weiter; diese nehmen dieselbe Sperre nicht auf einer zweiten Verbindung erneut. Ein konkurrierender Prozess nutzt eine eigene Verbindung zu derselben Admin-Datenbank. Für `DROP DATABASE` besteht keine aktive Prüfverbindung zum Ziel; die Ziel-ID wird in der Admin-Verbindung geprüft und unter derselben Sperre gelöscht. Ein Tabellen-Reset hält die Namenssperre über die Admin-Verbindung und prüft die Zielverbindung vor der Mutation.
4. Geschützt werden alle Grundelemente einschließlich Admin und `reset_tables`: `ensure_database`, `drop_database`, `_drop`, `drop_every_table`, `drop_run_databases`, `sweep`, `reset_schema`, `db_rows.reset`, `reset_tables`, `Stack._prepare`/`reset_database`, `install_empty` und Setup-Conftest. Produktive `prepare_database` und Bootstrap bleiben unberührt. Ein Engine-Patch ist kein Schutz; direkte SQL-Aufrufe müssen durch die Grundelemente oder denselben Wächter gehen.
5. Grenze: Getestet wird ausschließlich in eigener isolierter Sandbox. Ein externer Superuser außerhalb des Testprotokolls ist kein Absicherungsziel; die Zielverbindung bleibt bei Tabellenmutationen an ihre Datenbank gebunden.

**Test-Lebensdauer, unabhängig von `app/conftest.py`:** Es gibt heute keinen Root-Conftest und keinen gemeinsamen Skript-Conftest. Neu kommt `conftest.py` im Repo-Root hinzu; pytest lädt ihn für `app` und `scripts/tests`. Eine Session-Fixture registriert den gemeinsamen Schema-Eigentümer **bevor** die erste Fixture Reset ausführt, und ihr Finalizer räumt erst am Sessionende über die geschützten Admin-Wege auf. App- und Skriptfixtures hängen ausdrücklich davon ab; `normalizer_schema`, `measure_writing_schema` und die `_created`-Logik in `app/conftest.py` werden darauf umgestellt. Fehler vor dem ersten Reset oder beim Reset machen kein gültiges Schema; der ursprüngliche Fehler bleibt sichtbar. Nach dem Testprozess wird per Admin geprüft, bevor irgendein Sweep läuft.

## 3. Fünf Review-Risiken und ihre Tests

| Risiko | Erwartung | Test |
| --- | --- | --- |
| direkter Admin-/Truncate-Weg umgeht den Wächter | auch `_drop`, Sweep, `reset_tables` und Setup verweigern unregistrierten Besitz | T1 `test_each_destructive_entry_refuses_unregistered_scratch` |
| Sperre auf Zieldatenbank wirkt nicht gegen Admin-Drop | alle Namensoperationen nutzen dieselbe Admin-Datenbank; Zielbindung hält | T1 `test_drop_and_reset_share_the_admin_name_lock` |
| Schema-Cleanup hängt an nicht geladenem `app/conftest.py` | Root-Session-Eigentümer räumt vor Sweep, auch bei `-k` und xdist | T2 `test_session_owner_cleans_when_app_conftest_is_not_loaded` |
| Test wartet auf Ziel-URL und verdeckt verlorene Eingabe | Rolle und Kanon bleiben nach echtem Rückweg bis Schritt 5 | T4 `test_two_controls_stay_in_url_before_activation`, T5 `test_ai_rules_back_to_structure_preserves_role_and_canon` |
| Trace enthält Geheimnisse oder verspricht Artefakte ohne Kontext | Artefakte nur bei vorhandenem Kontext und Fehler mit Flag; scrubbing belegt | T11 `test_failure_matrix_before_and_after_context_close` |

## 4. Aufgaben

### T1 – Destruktive Test-SQL auf eigenen Besitz begrenzen

**Lane:** A. **Dateien:** `app/kernel/db/testsupport.py`, `app/kernel/db/init.py`, `app/kernel/testing/db_rows.py`, `app/kernel/testing/db_fixtures.py`, `app/kernel/testing/stack.py`, `app/kernel/testing/fixtures.py`, `app/capabilities/setup/e2e/conftest.py`; neu `app/kernel/db/tests/test_destructive_ownership.py`; bestehende Tests `app/kernel/db/tests/test_testsupport.py`, `app/kernel/tests/test_stack_reset.py`, `app/capabilities/writing/tests/test_e2e_fixture_reset.py`.

**Vorgeschlagene interne Schnittstellen:** Vorhandenes `require_unattached(context)` wird direkt aufgerufen, ohne redundanten Wrapper. `verify_registered_target(connection, name, operation)` prüft Registrierung, `current_database()` und Marker; `admin_name_lock(name)` wird nur bei konkretem Bedarf einmal pro Vorgang genommen und weitergereicht. Keine öffentliche API, kein neues Token ohne belegte Lücke.

- [ ] **A – Roter Beweis ohne I/O:** In einem separaten Prozess wird vor dem Import die Attach-Konfiguration gesetzt, mit einer synthetischen Sentinell-URL, die kein erreichbarer DSN ist. Alle DB-Verbindungswege einschließlich Admin sowie sync und async werden vor dem Aufruf abgefangen und lassen jeden Verbindungsversuch als `UnexpectedDatabaseIO` fehlschlagen. Jeder destruktive Einstieg muss `DestructiveTestDatabaseRefused` liefern, der I/O-Rekorder leer bleiben. Kein SQL-Mock, keine Verbindung, kein realer DSN.
- [ ] **B – Nur private Sandbox:** Danach ausschließlich in einem eigens für diese Probe frisch und kurzlebig gestarteten PostgreSQL-19-Cluster mit zwei synthetischen Testdatenbanken. Eine ist im Kindprozess registriert, die andere `unregistered_scratch_db` simuliert unregistriert. Die Testrollen erreichen nichts außerhalb dieses Clusters. Ein Aufruf gegen die unregistrierte Sandbox-Datenbank muss verweigern und deren Sentineltabelle unverändert lassen. Danach Mapping-Fälle zwischen den zwei Sandbox-Datenbanken, `reset_tables` und der eigene Positivfall. Keine Live-Mutation, keine `WITH FORCE`-Probe; Entsorgung nur des eigenen Clusters.
- [ ] **Sperre und Sonderrechte:** Halte die Admin-Namenssperre und starte Anlage, Drop und Reset. Konkurrierende Prozesse warten mit eigener Verbindung zur selben Admin-Datenbank nachweisbar in `pg_locks`; innere Helfer nehmen die Sperre nicht erneut. Für Drop ist keine Verbindung zur Zieldatenbank offen. Toter Marker eines eigenen Laufs wird gesweept; lebender Besitzer, fremder Host und unregistrierte Sandbox bleiben. `drop_database` entfernt die Registrierung erst nach Erfolg.
- [ ] **Attach-Vertrag bereinigen:** `Stack.reset_database` und `db_rows.reset` verweigern Attach selbst; nicht-destruktive Helfer bleiben. Der Writing-Test behauptet die Verweigerung; ein positiver Reset auf eigener Datenbank bleibt grün. Die Verweigerung ist sichere Abwehr in der Testinfrastruktur, keine Produktänderung.

```python
# Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen).
def test_each_destructive_entry_refuses_unregistered_scratch(unregistered_scratch_db):
    seed_sentinel(unregistered_scratch_db, "keep")  # nur eigene kurzlebige Sandbox
    for operation in DESTRUCTIVE_ENTRIES:          # enthält reset_tables
        with pytest.raises(DestructiveTestDatabaseRefused):
            operation(unregistered_scratch_db)
    assert sentinel_rows(unregistered_scratch_db) == [("keep",)]
```

**Beweis:** Entferne testweise die Marker-/Registrierungsprüfung im isolierten Cluster: die unregistrierte Sandbox-Sentineltabelle wird verändert, der Test rot. Ohne die konkrete Sperre wird die beobachtete Konkurrenz zwischen Anlage/Drop/Reset rot. Zurücknehmen.

**Befehle:** `just test-file app/kernel/db/tests/test_testsupport.py`; `just test-file app/kernel/db/tests/test_destructive_ownership.py`; `just test-file app/kernel/tests/test_stack_reset.py`; `just test-file app/capabilities/writing/tests/test_e2e_fixture_reset.py`; `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_blank_path_binds_every_answer_into_the_novel_row[chromium]'`. Chat-Attach nur im eigenen vorbereiteten Wegwerfcontainer nach `.github/workflows/_container-gates.yml:216-224`; die aktiven Knoten `test_the_image_shell_retrieves_and_streams_a_sourced_answer` und `test_an_over_budget_ask_answers_budget_refused_and_books_nothing` bleiben grün.

**Stop:** Ein direkter SQL-Pfad lässt sich nicht durch ein Grundelement führen; Sperre wäre datenbanklokal oder würde doppelt genommen; Chat-Attach verlangt Produktänderung.

### T2 – Gemeinsamer Schema-Eigentümer bis Sessionende

**Lane:** A wegen gemeinsamer Testkonfiguration. **Dateien:** neu `conftest.py` im Repo-Root; `app/conftest.py` (`_created`, Cleanup), `app/kernel/testing/db_fixtures.py`, alle sieben Capability-`tests/conftest.py`, `app/api/conftest.py`, `app/kernel/tests/conftest.py`, `app/kernel/db/tests/conftest.py`, `app/kernel/updates/tests/conftest.py`, `scripts/tests/test_normalize_content.py`, `scripts/tests/test_measure_writing.py`; neu `scripts/tests/test_schema_owner.py`.

- [ ] **Pfad festlegen:** Die Root-Session-Fixture wird nur bei Bedarf aktiviert, bevor die erste Reset-Fixture sie anfordert, und finalisiert über Admin. Unbeteiligte Skript- und E2E-Läufe erhalten keine Datenbank. Ein fehlendes Laden des Wächters lässt den Reset mit `SchemaOwnerNotLoaded` scheitern, statt ungeschützt zu laufen.
- [ ] **Fixtures umstellen:** Die Skriptfixtures erhalten `try/finally` nur für ihren Nutzerzähler; gelöscht wird ausschließlich im Session-Finalizer. `sys.modules` ist keine Lebensdauer. Ein Fehler beim Setup/Reset bleibt der Hauptfehler, Cleanup wird als Zusatz gemeldet.
- [ ] **Echte Läufe:** Vorher die Namen/IDs der im Unterprozess erzeugten DBs mitschreiben; die Nachabfrage per Admin prüft genau diese disjunkten IDs vor jedem Sweep. Fremde Prozesse behalten ihre DBs. Test-Subprozess ohne App und ein Lauf, bei dem die App beim Collect geladen, ihre Tests aber deaktiviert sind: `uv run pytest scripts/tests/test_normalize_content.py app/api/test_operation_execution.py -k test_the_write_lands_every_planned_change_and_commits_once`, außerdem derselbe Lauf mit `-n 2`. Fehler vor dem ersten `yield` und Resetfehler werden getrennt geprüft.

```python
# Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; Hilfsnamen sind keine vorhandenen APIs).
def test_session_owner_cleans_when_app_conftest_is_not_loaded(tmp_path):
    result = run_pytest(tmp_path, ["scripts/tests/test_normalize_content.py", "app/api/test_operation_execution.py", "-k", "test_the_write_lands_every_planned_change_and_commits_once"])
    created = own_created_database_ids(result)  # vor dem Lauf/Unterprozess mitgeschrieben
    assert result.returncode == 0
    assert admin_database_ids() & created == set()  # disjunkt, vor jedem Sweep; fremde IDs bleiben
```

**Beweis:** Entferne die Abhängigkeit aus `normalizer_schema`: der Lauf endet mit `SchemaOwnerNotLoaded`, nicht grün. Entferne den Finalizer: die Nachabfrage findet genau eine der zuvor mitgeschriebenen IDs nach Prozessende; rot. Fremde IDs werden dabei weder erwartet noch verändert. Zurücknehmen.

**Befehle:** `just test-file scripts/tests/test_schema_owner.py`; `just test-file scripts/tests/test_normalize_content.py`; `just test-file scripts/tests/test_measure_writing.py`; `uv run pytest scripts/tests/test_normalize_content.py app/api/test_operation_execution.py -k test_the_write_lands_every_planned_change_and_commits_once`; `uv run pytest -n 2 scripts/tests/test_normalize_content.py app/api/test_operation_execution.py -k test_the_write_lands_every_planned_change_and_commits_once`; die sieben Conftest-Dateien über je einen repräsentativen Knoten der Capability mit `just test-e2e-local` oder `just test-file`, nicht per Verzeichnislauf.

**Stop:** Ein Fixture erzeugt vor dem Root-Eigentümer eine DB; Admin-Cleanup kann nicht zwischen Testende und Sweep beobachtet werden.

### T3 – PG-19-Werkzeuge real nutzen; Snapshot-Verhalten nur belegen

**Lane:** A. **Dateien:** `app/kernel/db/tests/test_migrations.py`, `app/kernel/db/tests/test_roles.py`, `.github/actions/container-upgrade/verify_restore.py` und vorhandene Tests in `test_migrations.py`. Keine Verhaltensänderung an `capture_snapshot`, solange kein Fehler belegt ist.

- [ ] Servermajor und Versionen von `pg_dump`/`pg_restore` ausgeben; nur ein Paar mit demselben Major wie PG 19 wird verwendet. Die vorhandene Versionsdiagnose bleibt; ein 17.10-Paar wird vor dem Dump abgelehnt. Fehlt das 19er-Paar lokal oder im Image, wird die externe Installation mit Angabe des Orts und ohne Repo-Abhängigkeit freigegeben eingeholt. Keine Fake-Programme, kein PATH-Ersatz, kein Skip.
- [ ] Echte Dumps/Restore mit synthetischen Daten und passenden Rollen ausführen; Referenz- und Head-Migration bleiben. Fehlerrollen werden nicht durch privilegierten Fallback maskiert.
- [ ] `capture_snapshot`: Tests für Neuanlage in einem nicht vorhandenen Elternordner (Ordner wird angelegt), Dateimodus `0600` bei Neuanlage, `--out -` schreibt nur JSON auf stdout und keine Datei. Vorhandene Datei wird **charakterisiert**: `O_TRUNC` ersetzt sie; dieses Ergebnis wird berichtet, nicht still in ein Überschreibverbot geändert. Gleiches gilt für Fehlerpfade; eine Vertragsänderung wäre gesondert zu klären.
- [ ] `verify_restore` liest den Dateipfad unverändert; ein Test mit dieser Datei prüft Revision und synthetischen Key. Keine echten Daten.

```python
# Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; Hilfsnamen sind keine vorhandenen APIs).
def test_capture_snapshot_creates_parent_and_mode_0600(tmp_path, snapshot_args):
    target = tmp_path / "missing" / "before.json"
    result = run_snapshot_cli(snapshot_args(out=target))
    assert result.returncode == 0
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["revision"] == expected_revision
    assert target.parent.is_dir()
    assert (target.stat().st_mode & 0o777) == 0o600
```

**Beweis:** Entferne testweise die Majorprüfung: der 17/19-Test wird rot. Entferne testweise `parent.mkdir`: der Neuanlage-Test wird rot. Eine Änderung von `O_TRUNC` wird nur nach separater Entscheidung getestet, nicht als erfundener Fix.

**Befehle:** `just test-file app/kernel/db/tests/test_migrations.py`; `just test-file app/kernel/db/tests/test_roles.py`. Bei externem Werkzeugbedarf ist die Installation ein freizugebender Umgebungsschritt, kein Gate.

**Stop:** Kein PG-19-Paar verfügbar; Rollenprüfung verlangt Privilegien, die der Lauf nicht hat; Dateisemantik müsste ohne Entscheidung geändert werden.

### T4 – AiRules: zwei echte Änderungen vor Aktivierung

**Lane:** B als Setup-Teständerung, solange kein Produktfehler bestätigt ist; sonst A. **Dateien:** `app/capabilities/setup/web/steps/AiRulesStep.test.tsx`, lesend `AiRulesStep.tsx` und `app/capabilities/setup/web/wizardState.ts`. Keine jsdom-Abhängigkeit ändern; #1685 bleibt separat.

- [ ] Test steuert Navigation verzögert, ändert **Rolle und Kanon** (z. B. `lektor` und 4 bzw. 5) unmittelbar nacheinander und wartet erst dann auf beide beobachtbaren Zielwerte. Aktivierung darf nicht als Ersatz für gespeicherten Zustand gelten.
- [ ] Bestätigt der Test eine verlorene Änderung, bleibt er rot und beschreibt die Reihenfolge; Fix nur als Lane A. Ist der Test zu früh, wartet er auf Zustand, ohne die schnelle Folge zu entschärfen.
- [ ] Auf jsdom 30/31 nur in einer isolierten Wegwerfumgebung wiederholen, ohne Projektlock zu ändern; Version und Ergebnis als externe Beobachtung notieren, nicht als reproduzierten Fix.

```ts
// Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; Hilfsnamen sind keine vorhandenen APIs).
it("test_two_controls_stay_in_url_before_activation", async () => {
  changeRole("lektor")
  changeCanon(4)
  await settledLocation()
  expect(searchParams().get("role")).toBe("lektor")
  expect(searchParams().get("canon")).toBe("4")
  expect(nextButton()).toBeEnabled()
})
```

**Beweis:** Lasse testweise nur das Kanon-Update aus, während die Rolle korrekt bleibt: die neue URL-Prüfung wird rot mit 3 statt 4/5. Die zweite Mutation lässt analog nur das Rollen-Update aus. Keine zeitliche Zufallsbehauptung; Zurücknehmen.

**Befehle:** `pnpm --dir web exec vitest run ../app/capabilities/setup/web/steps/AiRulesStep.test.tsx`; für den betroffenen vorhandenen E2E-Knoten `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_blank_path_binds_every_answer_into_the_novel_row[chromium]'`.

**Stop:** jsdom-Version nicht verfügbar; verlorener Zustand liegt nachweislich im Produkt, dann getrennter Lane-A-Fix.

### T5 – Echter Rückweg von AI Rules zu Structure, Werte bis Schritt 5

**Lane:** A (neue Browserabdeckung). **Datei:** `app/capabilities/setup/e2e/test_setup_e2e.py`; bei bestätigtem Produktfehler die Wizard-/Router-Dateien. Bestehende Diagnose des Setup-Laufs verwenden, nicht T11.

- [ ] Neuer Test: `test_ai_rules_back_to_structure_preserves_role_and_canon` (Name vor Start per Collect bestätigen). Auf der KI-Regelseite `AiRulesStep` `role=lektor` und `canon=4` im Demo-Pfad bzw. `canon=5` im zweiten Pfad wählen. Dann deren echten Zurück-Link zu `/setup/structure` (Schritt 2) klicken, dort die echte Weiter-Aktion zurück zu `AiRulesStep`, Auswahl und URL prüfen, anschließend Weiter auf `/setup/connection` und das Setup abschließen. Nicht Connection→AI Rules als geprüften Rückweg verwenden.
- [ ] Demo `dead-signal`, `form=three-act`, `typology=plotter`; `role=lektor`, `canon=4` (Demo) bzw. `5` (zweiter Pfad). Nach Abschluss POST-Feld `canon_strictness` und die Persistenz in `users`/`novels` sowie die bestehenden Bindungen aus Schritt 5 prüfen. Sichtbare Auswahl und URL dürfen nicht auf Default 3 zurückfallen. Kein `goto` als Rückweg, keine feste Wartezeit.
- [ ] Bei Abweichung zuerst Wizard-Zustand, URL oder Persistenz unterscheiden. Fix nur mit diesem Beleg als Lane A.

```python
# Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; Hilfsnamen sind keine vorhandenen APIs).
def test_ai_rules_back_to_structure_preserves_role_and_canon(page, stack, api, ...):
    choose_ai_rules(role="lektor", canon=4)           # Start auf AiRulesStep, Demo-Pfad
    activate_the_real_back_link_to_structure(page)     # sichtbarer Link, kein goto
    page.wait_for_url(lambda url: urlparse(url).path == "/setup/structure")
    params = parse_qs(urlparse(page.url).query)        # Reihenfolge-unabhängig
    assert params["role"] == ["lektor"] and params["canon"] == ["4"]
    activate_the_real_continue_from_structure(page)    # zurück zu AiRulesStep
    assert selected_ai_rules(page) == ("lektor", 4)
    activate_the_real_continue_to_connection(page)
    assert urlparse(page.url).path == "/setup/connection"
    finish_setup(page)
    assert read_user_and_novel(stack)["canon_strictness"] == 4
    assert api_saved_bindings(api) == expected_demo_bindings(form="three-act", typology="plotter")
```

**Beweis:** Lasse testweise nur einen Suchparameter im Zurück-Link fallen, während die Auswahl erhalten bleibt: die URL-Prüfung nach dem Rückweg wird rot. Teste denselben Verlust nicht durch eine Teständerung auf `goto` um. Zurücknehmen.

**Befehle:** `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_ai_rules_back_to_structure_preserves_role_and_canon[chromium]'`; danach einzeln: `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_blank_path_binds_every_answer_into_the_novel_row[chromium]'`; `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_demo_path_keeps_the_archives_identity_and_binds_the_settings[chromium]'`; `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_language_contract_rides_one_home_and_the_chrome_frames_only_the_shelf[chromium]'`; `just test-e2e-local 'app/capabilities/setup/e2e/test_setup_e2e.py::test_the_wizard_state_survives_deep_links_and_a_returning_visit_shows_the_shelf[chromium]'`.

**Stop:** Rückweg nur per History-API; neue Fläche nötig; Ursache nicht belegt.

### T6 – #1685: Versionsbedingte jsdom-Rundung eng prüfen

**Eigentum:** fremder Dependabot-Strang. Vor Beginn Status/SHA prüfen; offen heißt Diagnose an dessen Eigentümer, keine Übernahme. **Datei:** `app/capabilities/knowledge/web/LoreGraphPage.test.tsx`.

- [ ] Externe Hinweise sind keine eigenen Ergebnisse: auf den tatsächlich installierten jsdom-Ständen nachmessen, ob **nur 31** rundet und 30 nicht. Reproduziere 501.7611259→501.761 und 1.3070991→1.3071 mit Version, Seed und Probe.
- [ ] Nur wenn belegt und der Fehler ausschließlich DOM gegen rohe Sollwerte betrifft: x/y mit `toBeCloseTo(rawX, 2)` und `toBeCloseTo(rawY, 2)`, k mit `toBeCloseTo(rawK, 4)` vergleichen. Keine 5e-5-Toleranz für x/y. DOM gegen DOM und Zoom/Reset bleiben exakt (`toBe`).
- [ ] Gegenprobe gegen die Schwelle: ein Wert knapp außerhalb der zulässigen Rundung muss rot werden, einer innerhalb grün; vertauschte DOM-Rechtecke müssen an der strengen Prüfung rot werden. Keine Ausweitung auf andere Geometrietests.

```ts
// Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; Hilfsnamen sind keine vorhandenen APIs).
expect(domX).toBeCloseTo(rawX, 2)
expect(domY).toBeCloseTo(rawY, 2)
expect(domK).toBeCloseTo(rawK, 4)
expect(domX).not.toBeCloseTo(rawX + 0.006, 2)
expect(domRectA.left).toBe(domRectB.left)
```

**Beweis:** Setze testweise x/y auf vier Nachkommastellen zurück: die belegte jsdom-31-Rundung schlägt fehl; die Gegenprobe deckt die zu breite Toleranz auf. Ein Produktfehler an Transformwerten wäre kein Testfix.

**Befehle:** `pnpm --dir web exec vitest run ../app/capabilities/knowledge/web/LoreGraphPage.test.tsx`; `just test-e2e-local 'app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py::test_the_knowledge_flow_runs_end_to_end[chromium]'`. Kein Befehl ändert #1685.

**Stop:** Rundet 30 ebenfalls oder nur 30, gilt die Toleranz nicht ohne neue Begründung. Abweichung an DOM-DOM, Zoom oder Reset ist kein Rundungsfall; Änderungen am fremden Strang sind ausgeschlossen.

### T7 – Sentinel: Jobstatus und Zuordnung; #1636 getrennt

**Lane:** Tooling-Diagnose ohne Lane-B-Behauptung; Produktfix A. **Datei:** `app/api/test_operation_execution.py`, Test `app/api/test_operation_execution.py::test_cleanup_removes_a_leftover_job_before_a_sentinel_job_runs`. **Ursprünglicher Ausfall:** Job 164499769767, endgültig `failed` statt `done`; HTTP 200 belegt keinen Jobstatus.

- [ ] Direkt aus PostgreSQL Job, Run-Zuordnung, Statusfolge, Versuchszahl und Fehlerklasse lesen; Phasen Rest vorhanden, Cleanup beendet, Sentinel eingereiht, beansprucht, beendet. Keine Payloads/Geheimnisse. Ein HTTP-Status ist nur Kontext.
- [ ] Erst den Sentinel allein mit kontrollierter Barriere zwischen Cleanup und Beanspruchung reproduzieren, dann mit einem zweiten ausdrücklich gestarteten Worker. Prüfe genau einen Sentinel-Job, einen Versuch und keinen Rest; bei `failed` die Fehlerklasse. Cleanup-Wirkung testweise entfernen: der Test muss an Status/Zuordnung rot werden, nicht an HTTP.
- [ ] **#1636 separat:** `scripts/tests/test_ai_eval_app_adapter.py::test_an_early_worker_exit_leaves_no_database_behind`. Vorher/nachher Prozess Exit, Klassifikation `worker_failed` vs `worker_exited` und Admin-Datenbanken zählen; kein gemeinsamer Ursachenanspruch mit Sentinel. Nur wenn dort ein Fehler reproduziert wird, eigener kleiner Fix.

```python
# Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; Hilfsnamen sind keine vorhandenen APIs).
assert observed.status == "done"
assert observed.attempts == 1
assert observed.other_jobs == []
assert admin_databases(prefix=run_prefix) == []
```

**Beweis:** Ersetze die Statusprüfung durch HTTP 200: der Test bleibt bei `failed` grün und ist damit nachweislich unzureichend; die echte Assertion muss rot werden, wenn Cleanup entfernt wird.

**Befehle:** `just test-file app/api/test_operation_execution.py`; `just test-file scripts/tests/test_ai_eval_app_adapter.py`. Keine vorgespielten Läufe, kein Retry.

**Stop:** Fehler nur mit fremden Prozessen/DBs; Ursache nur durch längere Wartezeit verdeckt.

### T8 – Deadline-Ausfall: bestehende No-Launch-Prüfung erhalten, Umgebung untersuchen

**Lane:** Tooling-Diagnose ohne Lane-B-Behauptung; Produktfix A. **Datei:** `scripts/tests/test_e2e_local.py`, exakter Ausfallknoten `scripts/tests/test_e2e_local.py::test_a_deadline_hit_between_planning_and_launch_answers_4`. Ursprünglich Job 164488962488, gw1: „Not properly terminated“. `test_local_deadline_includes_selection_and_setup` :425 ist **nicht** der Ausfallknoten.

- [ ] Bestehende Steuerung nicht neu bauen: `in_process=True`, `FakeClock`, `_fake_planner` mit `spending_collect`, `clock.advance(500.0)`, `budget_s=300.0`, Exit 4, `launches == []`, stderr „budget expired before the run“. Die Prüfung in `scripts/e2e_local.py:1692-1697` liegt vor `spawn` :1704-1706.
- [ ] Isoliert denselben Knoten mit und ohne `pytest-xdist` ausführen und Setup-, Test-, Teardown- und Prozessende getrennt erfassen. Ursprünglichen Fehlertext und Exit-Code des Workers erhalten; nicht `gw1` als Ursache setzen. Beobachte eigene Kindprozesse/Gruppen, Zeitquelle und ob ein Teardown-Fehler den Testfehler verdeckt. Keine zusätzliche Wartezeit, kein Rerun.
- [ ] Tritt der Fehler nur im Runner-/Teardownpfad auf, dort mit reproduzierendem minimalen Prozessaufbau beheben. Tritt nur Speicher-/OS-Druck auf, Ressourcenmessung dokumentieren und blockieren. #1636 bleibt bei T7.

```python
# Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; Hilfsnamen sind keine vorhandenen APIs).
assert result.returncode == 4
assert launches == []
assert "budget expired before the run" in capsys.readouterr().err
assert not any(group_is_owned_by_this_run(pid) for pid in remaining_groups)
```

**Beweis:** Entferne testweise die Uhrbewegung im Planner: Exit 4 wird nicht mehr deterministisch getroffen; Test rot. Entferne die Freigabe des Guards: bestehender Guard-Test wird rot. Die Umgebungsdiagnose muss den ursprünglichen Workerfehler zeigen, nicht nur einen neuen Fehler.

**Befehle:** `just test-file scripts/tests/test_e2e_local.py`; für die Gegenprobe `uv run pytest -n 2 'scripts/tests/test_e2e_local.py::test_a_deadline_hit_between_planning_and_launch_answers_4' 'scripts/tests/test_e2e_local.py::test_local_deadline_includes_selection_and_setup'`, danach den Ausfallknoten allein mit `uv run pytest 'scripts/tests/test_e2e_local.py::test_a_deadline_hit_between_planning_and_launch_answers_4'`. Kein vorgespielter Lauf.

**Stop:** Ursache bleibt nach isolierter Beobachtung unklar oder nur durch mehr Zeit verdeckbar.

### T9 – Worker-Besitz: getrennte Fälle für Retry, alter Besitzer und Löschung

**Lane:** Testdiagnose ohne Lane-B-Behauptung; Worker-/Schemafix A. **Dateien:** `app/kernel/tests/test_jobs.py`, `app/capabilities/writing/tests/test_novel_management.py`, `app/kernel/jobs/worker.py` nur nach Diagnose.

- [ ] **Fall A:** Vorübergehender Fehler mit `retry_count=1` endet als `JobFailed`; die späte Rückgabe darf keinen neuen Versuch oder Erfolg schreiben. Getrennt von Requeue.
- [ ] **Fall B:** Worker A pausiert vor spätem Schreiben; Sweep stellt den Job nachweislich wieder ein, Worker B beansprucht und schreibt. Eine erneuerte Anspruchskennung, nicht `RUNNING`, beweist Besitz. A darf B nicht überschreiben; erneute Prüfung für gelöschten und abgeschlossenen Job getrennt.
- [ ] **Fall C:** Laufender Handler hält die vorhandene Buchsperre; nach Freigabe der Sperre wird das Buch gelöscht. Erst danach versucht derselbe Worker den verspäteten `_write`/`_report_progress`. Das Buch bleibt gelöscht, kein Strand-Eintrag. Kein kombinierter Ablauf aus A/B/C.
- [ ] Barriere ist beobachtbarer Zustand; ein Test, der nur per Timing verzahnt, gilt nicht als Nachweis. Fehlt die Anspruchskennung, ist das ein Entwurfsbefund.

```python
# Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; APIs nicht als vorhanden).
before = read_job_snapshot(worker_b_claim_id)   # Status, Versuch, Fortschritt, Ergebnis für B
run_late_worker_a_return_stranded_and_write()
after = read_job_snapshot(worker_b_claim_id)
assert after == before                           # B bleibt unverändert
assert read_job_snapshot(deleted_id) is None    # Löschfall separat
```

**Beweis:** Prüfe testweise nur `status == RUNNING`: A gilt fälschlich als Besitzer, der Vergleich des B-Snapshots wird rot. Entferne die Besitzprüfung beim späten Schreiben: Status/Versuch/Fortschritt/Ergebnis von B ändern sich, Test rot. Entferne die Barriere: kein deterministischer Nachweis. Im Löschfall wird der Snapshot nach Buchlöschung und spätem Write desselben Workers erneut gelesen.

**Befehle:** `just test-file app/kernel/tests/test_jobs.py`; `just test-file app/capabilities/writing/tests/test_novel_management.py`; bei Schemaänderung zusätzlich die vorhandene Writing-E2E-Leg mit exakten Knoten.

**Stop:** Eindeutiger Besitz ohne Vertrags-/Schemaänderung nicht möglich; öffentliche Job-Semantik betroffen.

### T10 – Recovery und Kommentar-Restore: positive Regressionen neben den Schutzschaltern

**Lane:** A (neue E2E-Abdeckung), unabhängig von T9. **Datei:** `app/capabilities/writing/e2e/test_editor_e2e.py`; vorhandene Knoten `test_the_protection_switch_round_trips`, `test_the_reader_owns_the_protection_switch`, `test_zen_names_the_degraded_local_protection`. Kein Writing-Diagnoserekorder aus T11 vorausgesetzt.

- [ ] Neuer positiver Test `test_confirmed_save_stays_out_of_recovery_after_off_on_reload` neben dem Schutzschalter-Roundtrip. Echter Online-Save: Solange die Antwort aussteht, ist ein Draft vorhanden. Dann die erfolgreiche echte PUT-Antwort freigeben und abwarten, den gespeicherten Body per API belegen und erst danach die ACK-Wirkung beobachten: IndexedDB und ein neu geladener Reader sind leer **vor** OFF. OFF bestätigen, wieder ON, sichtbaren Zustand abwarten, Reload; Text bleibt erhalten und Recovery ist leer. ACK im positiven Test nicht unterdrücken.
- [ ] Kontrollierte Mutation nur im Negativnachweis: ACK testweise auslassen, dann bleibt der Draft; der Test wird **vor** OFF rot. Negativtest aus #1697, ungespeicherter Draft und alte Session mit Fencing bleiben erhalten. Kommentar-Regression aus #1682: gespeicherten Body abwarten; der restaurierte Kommentar kommt aus Persistenz. Der bereits behobene Fehler bleibt Regressionsfall.
- [ ] Kein Produktfix ohne fehlschlagenden neuen Fall. Bestätigter Fehler bleibt Lane A.

```python
# Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; APIs nicht als vorhanden).
def test_confirmed_save_stays_out_of_recovery_after_off_on_reload(page, stack, api):
    hold_real_put_response()
    assert recovery_draft_present(page)                 # Antwort noch ausstehend
    release_successful_real_put_and_await(page)
    assert api_get_saved_body(stack) == saved_text     # echte Persistenz
    assert indexeddb_drafts(page) == []                 # ACK-Wirkung, vor OFF
    reload_reader(page)
    assert reader_text_has_no_recovery(page)
    switch_protection_off_and_confirm(page)
    switch_protection_on_and_wait_visible(page)
    page.reload()
    assert editor_text(page) == saved_text
    assert recovery_draft_present(page) is False
```

**Beweis:** Lasse testweise nur den ACK aus, während der echte Save gespeichert wird: der Draft bleibt, der positive Test wird bereits vor OFF rot. Entferne Fencing: alte Session überschreibt, der getrennte Negativfall wird rot. Die Steuerung gibt die erfolgreiche Antwort frei; ein zu frühes ACK ist keine Testmutation.

**Befehle:** `just test-e2e-local 'app/capabilities/writing/e2e/test_editor_e2e.py::test_confirmed_save_stays_out_of_recovery_after_off_on_reload[chromium]'`; `just test-e2e-local 'app/capabilities/writing/e2e/test_editor_e2e.py::test_the_protection_switch_round_trips[chromium]'`; `just test-e2e-local 'app/capabilities/writing/e2e/test_editor_e2e.py::test_the_reader_owns_the_protection_switch[chromium]'`; `just test-e2e-local 'app/capabilities/writing/e2e/test_editor_e2e.py::test_zen_names_the_degraded_local_protection[chromium]'`; Kommentar-Restore `just test-e2e-local 'app/capabilities/writing/e2e/test_comments_e2e.py::test_anchor_drift_shift_stale_restore_roundtrip[chromium]'`. Kein Attach für lokale Recovery-Zustände.

**Stop:** Bestätigung nicht vom Senden unterscheidbar; Test müsste internen Speicher setzen; neue UI-Fläche nötig.

### T11 – Bestehenden Playwright-Recorder erweitern

**Lane:** B innerhalb Writing, solange das Modul dort bleibt und ein weiterer echter Verbraucher fehlt; eine Verschiebung wäre neu zu routen. **Dateien:** `app/capabilities/writing/e2e/persistent_context_diagnostics.py` (Klasse `PersistentContextRecorder`), `app/capabilities/writing/e2e/conftest.py` (:41-97), `app/capabilities/writing/tests/test_persistent_context_diagnostics.py`, `app/capabilities/writing/e2e/test_recovery_delivery_e2e.py` (Direktkontext-Fälle). Setup nutzt weiterhin seine vorhandene Diagnose.

- [ ] Recorder zunächst im bisherigen Writing-Modul wiederverwenden und erweitern, ohne Duplikat. Verschiebung in den Kernel erst bei einem weiteren echten Verbraucher. Echte Playwright-Trace-ZIPs, Screenshots und Notizen zu Console-, Pageerror- und requestfailed-Ereignissen nach `test-results`. Jede sichtbare Seite und jeder Kontext wird registriert, auch die drei direkten LAN-Kontexte; nicht registrierte Kontexte werden nicht versprochen.
- [ ] Fehlermatrix vor/nach `close`: Fehler bei offenem Kontext → ZIP, Screenshot, Notizen; Setupfehler vor Kontexterzeugung → Notizen, keine erfundenen Dateien; Teardownfehler nach geschlossenem Kontext → nur bereits gesicherte Notizen; Teardown vor Close → Artefakte. Erfolg erzeugt keine Dateien; ein Fehler ohne Flag erzeugt keine Dateien. Ein Fehler im Recorder ersetzt nicht den Testfehler.
- [ ] Dateinamen sicher bereinigen; keine Header, Cookies, Storage, URLs mit Query oder freien Fehlertext. Trace/Screenshot vor Ablage gegen synthetische Geheimnisse prüfen; bei Treffer kein Artefakt, die Notiz nennt nur die Redaction-Phase. Getrennte Prozesse mit echtem Plugin und absichtlich fehlschlagenden Testfällen.

```python
# Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; APIs nicht als vorhanden).
assert set(path.suffix for path in artifacts) == {".zip", ".png", ".txt"}
assert "Bearer plan-secret" not in all_text_and_trace_entries(artifacts)
assert artifacts_for("success_with_flag") == []
assert artifacts_for("failure_without_flag") == []
assert artifacts_for("setup_failure_before_context") == notes_only()
assert artifacts_for("teardown_failure_after_close") == notes_only()
```

**Beweis:** Entferne die Flag-Prüfung: ein Fehler ohne Flag erzeugt Artefakte, der zugehörige Vergleich wird rot. Entferne einen registrierten Kontext: Screenshot-/ZIP-Zahl rot. Schreibe testweise eine Ausnahme mit Geheimnis hinein: der Scrub-Test rot. Entferne die Close-Reihenfolge: die Matrix ordnet den Fehler falsch zu.

**Befehle:** `just test-file app/capabilities/writing/tests/test_persistent_context_diagnostics.py`; beide tmp_path-only-Knoten ohne Browser-Suffix: `just test-e2e-local 'app/capabilities/writing/e2e/test_recovery_delivery_e2e.py::test_recovery_lan_https_trust_boundary'` und `just test-e2e-local 'app/capabilities/writing/e2e/test_recovery_delivery_e2e.py::test_recovery_built_delivery_and_worker_upgrades'`, jeweils einmal mit `NARRE_E2E_TRACE=1` und einmal ohne. Setup-Tests bleiben bei ihrer vorhandenen Diagnose.

**Stop:** Trace enthält ein Geheimnis trotz Scrub; Kontext ist bereits geschlossen und Artefakt wird dennoch erwartet; Produktcode müsste Instrumentierung erhalten.

### T12 – Gleiche Testverträge zusammenführen

**Lane:** B nur für reine Testdateien ohne gemeinsame Helfer; neue geteilte Testmodule sind A. **Umfang:** Ausgangsbefund 169 `*.test.ts(x)`, 473 Funktionsdeklarationen, 33 Gruppen gleicher normalisierter Rümpfe; nur Kandidaten. Geprüft werden die Paare `rectOf`/`stubViewport` in `web/ui/menu.test.tsx` und `app/capabilities/writing/web/TreeMenu.test.tsx`; `stubMotion` in `web/ui/feedback.test.tsx` und `web/ui/spinner.test.tsx`; `scriptSettings` in `web/routes/__root.test.tsx` und `web/routes/__root.boot.test.tsx`; `watchSettingsFetches` in `web/lib/language.test.tsx` und `web/routes/__root.boot.test.tsx`; `renderWithOpener` in `app/capabilities/writing/web/passageDialogs.test.tsx` und `TreeDialogs.test.tsx`.

- [ ] Nur identische Verträge teilen: Setup, Rückgabe, Mock-Restauration, DOM-Cleanup, Fehlerfall. Abweichende `novel`, `sceneRow`, `scriptStatus` bleiben lokal. #1700-Helfer `expectReturned`, `returnedStatus`, `novelRow`, `deadSignalNovel` nur bei passendem Vertrag nutzen. Keine universelle Mock-Schicht.
- [ ] Wird ein Helfer geteilt, entsteht ein klar benanntes Testmodul (Vorschlag) und die Lane wird anhand Dateizahl/Test-only-Grenze neu bestimmt. Jeder Helfer stellt Spies/Globals in `finally`/`afterEach` wieder her. Tests in umgekehrter Dateireihenfolge und mit zufälliger Testreihenfolge dürfen nicht voneinander abhängen.
- [ ] Nur die belegten Paare, nicht alle 33 Gruppen.

```ts
// Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; Hilfsnamen sind keine vorhandenen APIs).
afterEach(() => { vi.restoreAllMocks(); cleanup(); })
expect(secondFileRenderedWithoutSetupFromFirst()).toBeVisible()
```

**Beweis:** Entferne eine Wiederherstellung: der zweite Lauf wird rot. Mache einen fachlich abweichenden Vertrag gleich: die vorhandene fachliche Assertion wird rot. Entferne eine erwartete `watchSettingsFetches`-Beobachtung: der zugehörige Test wird rot.

**Befehle:** `pnpm --dir web exec vitest run ui/menu.test.tsx ../app/capabilities/writing/web/TreeMenu.test.tsx ui/feedback.test.tsx ui/spinner.test.tsx routes/__root.test.tsx routes/__root.boot.test.tsx lib/language.test.tsx ../app/capabilities/writing/web/passageDialogs.test.tsx ../app/capabilities/writing/web/TreeDialogs.test.tsx`; danach dieselben Dateien in umgekehrter Reihenfolge. Bei Writing-Teständerung die Writing-E2E-Leg exakt.

**Stop:** Verträge weichen fachlich ab; Shared Helper würde Produktionscode oder gemeinsame Konfiguration ändern, ohne Lane A.

### T13 – Dauern, Doppelkosten und ehrliche Datenherkunft

**Lane:** Tooling/Testdaten ohne Lane-B-Behauptung; keine Auswahländerung. **Dateien:** `scripts/test_durations.json` (247 von 248 Testdateien, fehlt `app/capabilities/writing/tests/test_persistent_context_diagnostics.py`), `scripts/e2e_durations.json` (51 Dateien plus 5 separate E2E-Messungen), `web/lib/tokens.test.ts` und Aufrufer in `justfile:85-86,237-258` nur lesen.

- [ ] Kosten: `tokens.test.ts` läuft beabsichtigt im Fast Gate und in Coverage. Laufzeiten getrennt messen und als Kosten festhalten; keine Auswahl-, Coverage- oder Gate-Änderung, kein Cache-Trick. `just test-frontend` und Coverage nur über Heavy-Slot.
- [ ] Generator-Standardmodus verwenden: `uv run python -m scripts.suite_durations` und `uv run python -m scripts.e2e_durations` (letzte drei passende erfolgreiche Läufe) oder numerische IDs anhängen. Keine erfundenen Flags. Exit 2 bedeutet fehlende Quelle und wird berichtet; dann kein Wert von Hand. Die fehlende Datei nur aufnehmen, wenn der Generator sie aus passenden Läufen zuordnet. Atomaren Write nicht ändern.
- [ ] Herkunft prüfen: erzeugte Datei mit denselben Quellen in einer Wegwerfkopie reproduzieren; jeder Eintrag muss zu Datei und Job passen. Fehlende Zuordnung wird nicht durch Schätzung ersetzt.

```python
# Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; Hilfsnamen sind keine vorhandenen APIs).
assert set(json.loads(durations_path.read_text())) >= {
    "app/capabilities/writing/tests/test_persistent_context_diagnostics.py"
} or generator_reported_missing_source
assert manual_estimates_added == 0
```

**Beweis:** Mutiere in einer Kopie einen generierten Wert: der Bytevergleich gegen einen erneuten Lauf mit denselben IDs wird rot. Eine fehlende Zuordnung wird als fehlende Quelle berichtet und nicht durch einen erfundenen Eintrag oder manuell geänderte Datei ersetzt.

**Befehle:** `uv run python -m scripts.suite_durations`; `uv run python -m scripts.e2e_durations`; `pnpm --dir web exec vitest run lib/tokens.test.ts`; Coverage über `heavy-slot run "coverage web" -- pnpm --dir web test:coverage`. Kein neues Gate.

**Stop:** Keine passenden Läufe; Generator kann ohne Auswahländerung nicht zuordnen; Optimierung verlangt Gate-Änderung.

### T14 – Abschlussmessung, Matrix und Owner-Übergabe

**Abhängigkeit:** T1–T13 abgeschlossen oder ausdrücklich blockiert. Kein neues Dokument/Gate im Repo; Bericht im Abschluss-PR.

- [ ] Exakter Befehl: `uv run python -m scripts.flake_report --repo jmerifjKriwe/narrare --runs 60 --json`. Läufe und Abrufe sichern; cancelled, laufende und übersprungene Jobs getrennt zählen, `runs_errored == 0` und `errors == []` prüfen. Vorher audit 735/729/0/6, Planabruf 744/738/0/6/0,81 %, Ausschlüsse wie §0 festhalten. Bewegliche überlappende Fenster: keine Kausalität, keine Flake-Rate.
- [ ] Abschlussmatrix mit allen sechs Job-IDs, Ursache/Status, Aufgabe, exaktem Test oder CI-Lauf und Restunsicherheit. Bereits behobene #1682 und #1697 stehen als Regressionsnachweis, nicht als offener Fehler. Neue Endfehler einzeln klassifizieren; ungeklärte blockieren den betroffenen Strang. Anteile nur mit Nenner und Ausschlüssen.
- [ ] Repräsentative Dauer und Shard-Schiefe vor/nach für dieselben Jobarten vergleichen; keine Aggregate mischen. Gezielte Rot-Grün-Mutationen in Wegwerfkopie/isolierter DB, jede zurückgenommen. Ein grüner Lauf ohne passende Gegenprobe belegt die Wirksamkeit nicht.
- [ ] Owner-Handoff: gemergte PRs, nicht geänderte Gates/Auswahl, bestätigte Attach-Entscheidung, Blocker und nächste Befehle. Merges und Auto-Merge nur durch den Owner, kein fremder PR.

```python
# Testorakel (schematisch; lokale Beobachtungsgrößen, neue Testnamen; APIs nicht als vorhanden).
report = json.loads(flake_report_json)
assert report["runs_errored"] == 0 and report["errors"] == []
total = report["total"]
assert total["attempts"] == total["first_attempt_pass"] + total["first_attempt_fail_recovered"] + total["first_attempt_fail_final"]
assert all(row["evidence"] for row in closure_matrix)
```

**Beweis:** Entferne testweise die Ausschlusszählung: Summe aus Jobs und Ausschlüssen passt nicht; Matrixprüfung wird rot. Ordne einen offenen Job einer „behoben“-Zeile zu, obwohl kein Fix vorliegt: Evidenzprüfung rot. Zurücknehmen.

**Befehle:** `uv run python -m scripts.flake_report --repo jmerifjKriwe/narrare --runs 60 --json`; für lokale Gates ausschließlich `heavy-slot run "verify" -- just verify affected`, Schweregrad gemäß AGENTS. Kein Suite-Pass aus Teilläufen.

**Stop:** Nicht reproduzierbarer Lauf, ungeklärter Produktfehler, fremde DB oder nicht gemergter Vorgänger.

## 5. PR-Schnitte

1. T1 allein (Lane A), danach T2 allein. T1 lässt die vorhandene Fixture-Aufräumung unverändert; T2 führt Root-Eigentümer und Abhängigkeiten ein und entfernt die alte Löschung erst im selben PR. Kein Zwischenstand mit entfernter Aufräumung.
2. T3 getrennt (Werkzeuge/Snapshot); keine Dateivertragsänderung ohne Entscheidung.
3. T4 (nur Test, falls kein Produktfehler), T5 (Setup, neue E2E-Abdeckung) und T6 (#1685 nur nach Eigentum/Abgleich) in aufsteigender Reihenfolge. T11 ist weder Voraussetzung für T4 noch für T5.
4. T7, T8, T9 und T10 getrennt; #1636 nur als eigener Check, T9 in drei getrennten Fällen, T10 unabhängig als Lane A.
5. T11 im Writing-Modul, T12 nur nach Vertragsgleichheit und erneuter Lane-Prüfung, T13 über Generator, T14 nach Owner-Merges auf frischem `main`.

## 6. Abschlussdefinition

Abgeschlossen ist ein Strang nur mit grünem unabhängigem Review vor Commit, grüner verlangter CI, gelösten Threads, Owner-Merge und frischem `main`: destruktive Testpfade respektieren Besitz und Attach; Cleanup läuft auch ohne `app/conftest.py`; PG-19-Dump/Restore und Snapshot sind belegt; AiRules-Rückweg zu Schritt 2 erhält Rolle/Kanon bis Schritt 5; jsdom-Toleranz ist versionsbasiert und eng; Sentinel/Deadline/Worker haben Ursache oder Blocker; Recovery inklusive Kommentar-Restore ist positiv und negativ geprüft; Trace-Artefakte sind sicher und vollständig gemäß Fehlermatrix; nur gleiche Testverträge sind geteilt; Dauern haben Quelle; die Abschlussmatrix nennt jede Zahl und Unsicherheit.