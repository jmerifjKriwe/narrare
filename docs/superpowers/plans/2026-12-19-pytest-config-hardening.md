# pytest-Konfiguration härten – Implementierungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Die elf Punkte aus dem pytest-Audit vom 2026-12-19 abarbeiten: jede Änderung zuerst belegen, dann entweder umsetzen oder den bewussten Tradeoff mit Grund dokumentieren.

**Architecture:** Beleggetrieben, in Audit-Reihenfolge. Kleine Konfig-Fixes laufen sofort; verhaltensändernde Einstellungen (Loop-Scope, Timeouts, Ausführungs-Parität) werden per A/B-Messung entschieden; strukturelle Punkte (conftest-Seiteneffekte, E2E-Guard) als eigene Tasks; die Coverage-Untergrenze als ratchet aus der gemessenen Zahl. Jede Aufgabe endet in einem eigenen Commit, damit ein Rot nur einen Punkt trifft.

**Tech Stack:** Python 3.14 · uv · pytest 9.2 · pytest-asyncio 1.5 · pytest-xdist · pytest-timeout · pytest-randomly · hypothesis · coverage.py · just · GitHub Actions

**Spec:** Kein separates Design-Dokument. Grundlage sind der Audit-Bericht vom 2026-12-19 (11 Punkte) und der vom Owner bestätigte Design-Schnitt („erst belegen, dann entscheiden“). Die Build-Session verschiebt diesen Plan nach `docs/superpowers/plans/2026-12-19-pytest-config-hardening.md`.

## Global Constraints

- Python 3.14; Plugin-Floors stehen in `pyproject.toml:37-56`, `uv.lock` pinnt pytest 9.2.0 und pytest-asyncio 1.5.0.
- Git-Remote heißt `narrare`, nicht `origin`.
- Lane B: reine Test-/Tooling-Änderung. Kein Produktivcode, keine neue Route/Endpoint/Schema/Oberfläche; ≤15 hand-edited Dateien und ≤400 geänderte Zeilen pro Change.
- Kein `--no-verify`, kein Force-Push. Commits konventionell mit Hidden-Type (`test(...)`/`chore(...)`) und Trailer `Assisted-by: OpenCode (SubQ Savant 1.4 Free)` via `git commit --trailer`.
- Schwere Gates nur über `heavy-slot run "<label>" -- <command>`. Exit 75 heißt geblockt: melden, nie direkt laufen. Nicht gegatede, scoped Läufe (`just test-file`, `just test-docs`, einzelne E2E-Dateien) laufen direkt.
- Jede Entscheidung „ändern vs. dokumentieren“ braucht einen Beleg: Messwert oder Logauszug als Kommentar an der Einstellung bzw. in der Commit-Nachricht.
- Vollläufe werden wiederverwendet: der Baseline-Volllauf aus Task 1 ist die Vergleichsbasis für Task 2.

## Approaches (Design-Schnitt, bestätigt)

- **A – alle 11 in einem Zug:** ein großer Commit, ein Gate. Verworfen: bei Rot ist die Ursache nicht zuzuordnen.
- **B – beleggetrieben, in Gruppen (gewählt):** pro Punkt eine billige Probe, dann Fix oder Doku; Gates gruppenweise.
- **C – nur die sicheren Fixes:** 1, 6, 7, 11 umsetzen, Rest liegen lassen. Verworfen: der Owner will 1–11.

## Review Focus

Diese fünf Fehlerklassen sind am wahrscheinlichsten, wenn die Änderungen schiefgehen – jede wird im zuständigen Task gepinnt:

1. `--strict-config` bricht an einem unbekannten ini-Key eines Plugins – auch in `test-docs`- und mutmut-Pfaden. (Task 1)
2. Loop-Scope-Wechsel: ein Test leakt eine Task/Verbindung und ein fremder, unabhängiger Test scheitert order-abhängig. (Task 2)
3. Entferntes `timeout_func_only`: Fixture-Hänger (DB-Setup, E2E-Stack, Playwright) ohne Timeout oder falscher 30-s-Timeout. (Task 3)
4. Coverage-Ausschluss-Regex: Protocol-Stub-Zeilen werden plötzlich „missing“ oder echte Zeilen bleiben unsichtbar. (Task 7)
5. `scripts/tests` als Package: Import-Mismatch durch Top-Level-Duplikate beim Sammeln. (Task 11)

---

## Task 0: Worktree vorbereiten (Owner-Vorgabe)

Kein Commit – einmalige Vorbereitung der Build-Session.

**Files:** keine.

- [ ] **Step 1: Haupt-Checkout aktualisieren und Worktree aus main anlegen**

```bash
cd /home/kiesow/projects/narrare
git fetch narrare
git worktree add ../narrare-pytest-hardening -b test/pytest-hardening narrare/main
cd ../narrare-pytest-hardening
git status --short --branch   # sauber, auf test/pytest-hardening, Basis narrare/main
```

- [ ] **Step 2: Session in den Worktree verschieben** (Agent: `tools.opencode.session.move` mit Zielverzeichnis) und dort `uv sync` prüfen (`uv run pytest --version`).

---

## Task 1: pytest-Defaults schärfen (Audit-Punkt 1; `_scratch` und mutmut-Hinweis aus Punkt 11)

**Files:**
- Modify: `pyproject.toml:144-162` (`addopts`, `norecursedirs`)
- Modify: `pyproject.toml:179` (Kommentar am `[tool.mutmut]`-Kopf)

**Interfaces:** Consumes: – · Produces: – (kein Code teilt sich hier etwas).

- [ ] **Step 1: Negativ-Beleg aufnehmen – unbekannter ini-Key bleibt heute still**

```bash
uv run pytest --collect-only -q --noconftest -o this_key_does_not_exist=1
```

Erwartet: Läuft durch (Exit 0, ggf. leere Sammlung).

- [ ] **Step 2: Ändern – `addopts` ergänzen, `_scratch` in `norecursedirs`**

In `pyproject.toml` unter `[tool.pytest.ini_options]`:

```toml
addopts = "-ra --strict-markers --strict-config"
```

und in `norecursedirs` den Eintrag `_scratch` ergänzen.

- [ ] **Step 3: Positiv-Beleg – derselbe Befehl schlägt jetzt laut fehl**

Gleicher Befehl wie Step 1. Erwartet: Exit != 0 mit „unknown config option: this_key_does_not_exist“.

- [ ] **Step 4: Schnelles Gate ohne Datenbank**

```bash
just test-docs
```

Erwartet: grün.

- [ ] **Step 5: Volllauf mit Zeitmessung (Baseline für Task 2)**

```bash
heavy-slot run "pytest-hardening: full suite baseline" -- /usr/bin/time -v just test
```

Erwartet: grün; Sammelzahl unverändert (~5131 Node-IDs laut Cache); Wall-Clock-Zeit notieren.

- [ ] **Step 6: mutmut-Abgleich dokumentieren**

Kommentar an `[tool.mutmut]` in `pyproject.toml`:

```toml
# Hinweis: pytest-Config (addopts, filterwarnings) gilt auch im Mutationssandbox-Lauf
# (mutation.yml:175). Nach jeder ini-Änderung den Mutationslauf gegenlesen.
```

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml
git commit -m "test(pytest): tighten defaults with strict markers and config" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 2: Loop-Scope A/B (Audit-Punkt 2)

**Files:**
- Modify: `pyproject.toml:147` (`asyncio_default_test_loop_scope`)
- Ggf. Modify: `app/conftest.py:61-94` nur als Kommentar (Referenz #966, #1296)

**Interfaces:** Consumes: – · Produces: Entscheidung + ggf. Kommentar, keine API.

**Entscheidungsregel:** `function` bleibt nur, wenn der Volllauf grün ist **und** die Wall-Clock-Zeit höchstens 10 % über der Baseline aus Task 1 liegt. Sonst `session` lassen und den Tradeoff an Zeile 147 kommentieren.

- [ ] **Step 1: Baseline prüfen** – Zeit aus Task 1 Step 5 liegt vor; sonst dort nachholen.
- [ ] **Step 2: Ändern**

```toml
asyncio_default_test_loop_scope = "function"
```

- [ ] **Step 3: Volllauf**

```bash
heavy-slot run "pytest-hardening: loop-scope experiment" -- /usr/bin/time -v just test
```

Erwartet grün: Zahl der Fehlschläge 0, Zeit notieren.
Erwartet rot (ebenfalls ein gültiges Ergebnis): Fehler wie „attached to a different loop“ – dann Step 5 direkt.

- [ ] **Step 4: Order-Probe mit festem Seed (nur wenn Step 3 grün)**

```bash
uv run pytest app -q -n 4 -p randomly --randomly-seed=12345
```

Erwartet: grün.

- [ ] **Step 5: Entscheiden**

Grün und Zeitstrafe ≤10 % → Änderung behalten, Commit-Nachricht mit beiden Zeiten.
Sonst: Zeile zurück auf `"session"` und Kommentar ergänzen:

```toml
# Bewusst session-scoped (#966, #1296): function-scoped Tests mit session-scoped
# Fixtures kosten X % Laufzeit / erzeugen Loop-Mismatches (Messung 2026-12-19).
```

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml
git commit -m "test(pytest): document session loop scope decision" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 3: Fixture-Timeouts (Audit-Punkt 3)

**Files:**
- Modify: `pyproject.toml:157-158` (`timeout_func_only`)
- Ggf. Modify: `scripts/e2e_run.py:123-137` (Subprocess-Timeout für den E2E-Stack, falls der Volllauf Fixture-Hänger zeigt)

**Interfaces:** Consumes: – · Produces: –.

**Entscheidungsregel:** Flag entfällt nur, wenn der Volllauf und ein E2E-Leg grün sind. Bei Fixture-Timeout: Flag behalten und den E2E-Stack-Start in `e2e_run.py` mit einem expliziten Subprocess-Timeout absichern.

- [ ] **Step 1: Beleg, was heute ungebunden ist**

`pyproject.toml:158` (`timeout_func_only = true`) lesen und notieren, dass Fixtures damit keinen Timeout haben; die E2E-Rezepte setzen `--timeout=240` global (`scripts/e2e_run.py:133`), Unit-Tests nur 30 s.

- [ ] **Step 2: Ändern** – Zeile `timeout_func_only = true` entfernen.
- [ ] **Step 3: Volllauf**

```bash
heavy-slot run "pytest-hardening: fixture timeout check" -- just test
```

Erwartet: grün.

- [ ] **Step 4: E2E-Leg (eine Datei, nicht gegated)**

```bash
just test-e2e-file app/capabilities/chat/e2e/<datei> -x
```

Erwartet: grün.

- [ ] **Step 5: Entscheiden** – beide grün → behalten. Rot mit Fixture-Timeout → Zeile zurück, Subprocess-Timeout in `e2e_run.py` um den Stack-Start ergänzen (Wert aus dem Log des Fehlschlags ableiten, ca. 120–180 s), Kommentar an Zeile 158.
- [ ] **Step 6: Commit**

```bash
git add pyproject.toml scripts/e2e_run.py
git commit -m "test(pytest): bound fixture time as well" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 4: Timeout-Methode unter xdist (Audit-Punkt 4)

**Files:**
- Modify: `pyproject.toml:157` – nur wenn der Beleg für `signal` spricht, sonst Kommentar ergänzen.
- Temp, nicht committen: `~/.tmp/opencode/pytest-hang/test_hang.py`

**Interfaces:** Consumes: – · Produces: –.

- [ ] **Step 1: Hänger-Datei anlegen**

```python
# ~/.tmp/opencode/pytest-hang/test_hang.py
import time
import pytest

@pytest.mark.timeout(2)
def test_hang():
    time.sleep(60)

def test_after():
    assert True
```

- [ ] **Step 2: Heutige Methode (`thread`) beobachten**

```bash
uv run pytest ~/.tmp/opencode/pytest-hang -q -n 2 --timeout-method=thread
```

Notieren: Exit-Code, ob `test_after` noch berichtet wird, ob ein Worker stirbt.

- [ ] **Step 3: `signal` beobachten**

```bash
uv run pytest ~/.tmp/opencode/pytest-hang -q -n 2 --timeout-method=signal
```

- [ ] **Step 4: Entscheiden** – `signal` funktioniert unter xdist und verliert weniger Tests → Einstellung ändern. Sonst `thread` behalten und kommentieren:

```toml
# thread: unter xdist einzige funktionierende Methode; bei Timeout stirbt der
# Worker samt Queue (bewusst, CI-Job-Timeout ist die zweite Sicherung).
```

- [ ] **Step 5: Temp-Datei löschen** (`rm -rf ~/.tmp/opencode/pytest-hang`) **und Commit**

```bash
git add pyproject.toml
git commit -m "test(pytest): document timeout method under xdist" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 5: Lokale/CI-Parität (Audit-Punkt 5)

**Files:**
- Modify: `justfile:141,146-147` (`test-cov`)

**Interfaces:** Consumes: – · Produces: –.

**Entscheidungsregel:** `-n` immer, wenn `CI=true just test-cov` mindestens 30 % schneller ist als seriell und beide grün sind. Sonst bleibt die Bedingung und eine Kommentarzeile erklärt die Divergenz.

- [ ] **Step 1: Seriell messen**

```bash
/usr/bin/time -v just test-cov
```

- [ ] **Step 2: Mit CI-Pfad messen**

```bash
CI=true /usr/bin/time -v just test-cov
```

(Die Rezeptzeile `:141` schaltet `-n` nur bei `CI=true` ein – das ist genau der CI-Pfad.)

- [ ] **Step 3: Entscheiden und ggf. `justfile` anpassen** – `-n` unbedingt setzen oder Kommentar an Z. 141.
- [ ] **Step 4: Commit**

```bash
git add justfile
git commit -m "test(gates): align local coverage run with CI parallelism" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 6: Hypothesis-Profil (Audit-Punkt 6)

**Files:**
- Modify: `app/conftest.py` (Profil-Registrierung neben dem DB-Setup)

**Interfaces:** Consumes: – · Produces: geladenes Hypothesis-Profil `loaded` für Property-Tests.

- [ ] **Step 1: Prüfen, ob Hypothesis pyproject-Config liest** – context7 zur aktuellen Hypothesis-Doku abfragen. Wenn ja: dort konfigurieren und Steps 2–3 anpassen; sonst weiter.
- [ ] **Step 2: Beleg – Property-Tests laufen mit Default-Deadline**

```bash
just test-file app/capabilities/knowledge/tests/test_chunking_properties.py
```

`--durations` ergänzen oder Log prüfen: DeadlineHealthCheck ist heute nur zufällig unkritisch.

- [ ] **Step 3: Profil registrieren** – in `app/conftest.py`:

```python
import os

from hypothesis import settings

settings.register_profile("loaded", deadline=None)
settings.load_profile(
    os.environ.get(
        "HYPOTHESIS_PROFILE",
        "loaded" if os.environ.get("CI") or os.environ.get("PYTEST_XDIST_WORKER") else "default",
    )
)
```

- [ ] **Step 4: Beleg – Profil greift**

```bash
PYTEST_XDIST_WORKER=gw0 uv run python -c "from hypothesis import settings; print(settings.default.deadline)"
uv run python -c "from hypothesis import settings; print(settings.default.deadline)"
```

Erwartet: `None` unter gesetzter Variable, `timedelta(...)` sonst. Danach beide Property-Testdateien via `just test-file` grün.

- [ ] **Step 5: Commit**

```bash
git add app/conftest.py
git commit -m "test(pytest): drop hypothesis deadline under xdist and CI" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 7: Coverage-Ausschlüsse präzisieren (Audit-Punkt 7; E2E-Helper aus Punkt 11)

**Files:**
- Modify: `pyproject.toml:164-177` (`exclude_lines`, `omit`)

**Interfaces:** Consumes: – · Produces: messbare Zeilen in `serialize.py:55`, `quotes.py:43`, `rendering.py:249`.

- [ ] **Step 1: Negativ-Beleg – der heutige Ausschluss frisst echte Zeilen**

```bash
uv run python - <<'EOF'
import re
old = re.compile(r"\.\.\.")
new = re.compile(r"^\s*\.\.\.\s*(#.*)?$")
for line in ["    ...", "list[tuple[object, ...]] = []", "    def bar(self) -> None: ...", "    ...  # stub"]:
    print(repr(line), bool(old.search(line)), bool(new.search(line)))
EOF
```

Erwartet: `old` matcht alle vier Zeilen – auch die ausführbare Typzeile.

- [ ] **Step 2: Ändern**

```toml
exclude_lines = [
  "pragma: no cover",
  "if TYPE_CHECKING:",
  "raise NotImplementedError",
  "@abstractmethod",
  "^\\s*\\.\\.\\.\\s*(#.*)?$",  # Stub-Rumpf: Zeile besteht nur aus ...
]
```

und in `[tool.coverage.report] omit` ergänzen: `"**/e2e/**"` (E2E-Helper sind Testcode, tauchen sonst mit 0 % auf).

- [ ] **Step 3: Positiv-Beleg – derselbe Snippet-Lauf** zeigt für die Typzeile `False`, für die beiden Stub-Zeilen `True`.
- [ ] **Step 4: Scoped Coverage-Lauf (nicht gegated)**

```bash
uv run pytest app/kernel -q --cov=app --cov-branch --cov-report=term-missing
```

Erwartet: die drei zitierten Zeilen sind messbar; **diff** der Missing-Zeilen gegen den Lauf von Step 1 (vorher/selbst notiert): wenn Protocol-Einzeiler wie `def bar(self) -> None: ...` jetzt als missing auftauchen, zweiten engen Ausschluss ergänzen: `"^\\s*(async\\s+)?def\\s+.*:\\s*\\.\\.\\.\\s*$"`, erneut prüfen.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml
git commit -m "test(coverage): exclude only real ellipsis stubs" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 8: Coverage-Untergrenze als Ratchet (Audit-Punkt 8)

**Files:**
- Modify: `pyproject.toml:164-177` (`fail_under`)

**Interfaces:** Consumes: – · Produces: Gate, das Abdeckungs-Regression bricht.

- [ ] **Step 1: Zahl messen** (nach Task 7, damit die Zahl auf der korrigierten Messung basiert)

```bash
heavy-slot run "pytest-hardening: coverage total" -- just test-cov
```

Total aus `coverage.xml` lesen, notieren.

- [ ] **Step 2: Ratchet setzen**

```toml
fail_under = <floor(Total) - 1>
```

- [ ] **Step 3: Beleg – Gate greift**

`just test-cov` → grün. Gegenprobe: `just test-cov` mit `--cov-fail-under=99` als zusätzlichem Argument → Exit != 0.

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml
git commit -m "test(coverage): ratchet a minimum coverage" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 9: conftest-Import-Seiteneffekte (Audit-Punkt 9)

**Files:**
- Modify: `app/conftest.py:32-34` (DB-Anlage) und `:121` (sessionfinish)
- Read/ggf. Modify: `app/kernel/db/testsupport.py`

**Interfaces:** Consumes: `testsupport`-Funktionen zur DB-Anlage (exakte Namen beim Lesen übernehmen). Produces: `NARRE_DATABASE_URL` bleibt zur Importzeit gesetzt; physische DB-Anlage erst in einer session-autouse-Fixture.

- [ ] **Step 1: Negativ-Beleg – Collection braucht heute Postgres**

```bash
NARRE_DATABASE_URL=postgresql://x@127.0.0.1:1/x uv run pytest --collect-only -q
```

Erwartet heute: Fehler schon beim Import/Setup.

- [ ] **Step 2: Refactor** – Env-Var weiter beim Import setzen (Settings lesen sie früh), DB-Anlage in eine session-autouse-Fixture verschieben; der Drop in `pytest_sessionfinish` bleibt, wird aber nur ausgeführt, wenn die Fixture die DB angelegt hat.
- [ ] **Step 3: Positiv-Beleg** – derselbe Befehl wie Step 1 sammelt jetzt ohne erreichbare DB durch.
- [ ] **Step 4: Volllauf**

```bash
heavy-slot run "pytest-hardening: conftest refactor" -- just test
```

Erwartet: grün.
- [ ] **Step 5: Commit**

```bash
git add app/conftest.py app/kernel/db/testsupport.py
git commit -m "test(pytest): create the test database in a fixture" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 10: E2E-Guard in `just test-file` (Audit-Punkt 10)

**Files:**
- Modify: `justfile:133-137` (`test-file`)

**Interfaces:** Consumes: – · Produces: Abbruch mit Hinweis für E2E-Pfade.

- [ ] **Step 1: Ändern** – vor dem pytest-Aufruf:

```bash
    @case "{{file}}" in e2e/*|*/e2e/*) echo "E2E-Datei: just test-e2e-file {{file}}"; exit 1;; esac
```

- [ ] **Step 2: Beleg beidseitig**

```bash
just test-file e2e/shell/<datei>            # erwartet: Abbruch mit Hinweis
just test-file app/kernel/tests/test_context.py   # erwartet: läuft
```

- [ ] **Step 3: Commit**

```bash
git add justfile
git commit -m "test(gates): refuse e2e files in the generic test recipe" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 11: `scripts/tests` als Package (Audit-Punkt 11)

**Files:**
- Create: `scripts/__init__.py`, `scripts/tests/__init__.py` (leer)
- Modify: nur, falls Importe in `scripts/tests` angepasst werden müssen.

**Interfaces:** Consumes: – · Produces: `scripts.tests.*` als Modulnamen.

- [ ] **Step 1: Beleg – heutige Importe auflisten**

```bash
grep -rn "^import \|^from " scripts/tests scripts | grep -v "scripts\." | sort -u
```

Notieren, welche Top-Level-Namen (z. B. `testsupport`) die Tests importieren.
- [ ] **Step 2: Package anlegen** – beide `__init__.py` leer.
- [ ] **Step 3: Regel durchsetzen – Sammel-Lauf**

```bash
just test-file scripts/tests
```

Erwartet: grün, keine Import-Mismatch-Fehler. Schlägt ein Import fehl, den Import auf den Package-Pfad umstellen (`from scripts.x import ...`) und erneut laufen.
- [ ] **Step 4: Commit**

```bash
git add scripts/__init__.py scripts/tests/__init__.py
git commit -m "test(scripts): make the test tree a package" --trailer "Assisted-by: OpenCode (SubQ Savant 1.4 Free)"
```

---

## Task 12: Abschluss-Gate und Whole-Branch-Review

**Files:** keine.

- [ ] **Step 1: Volle Gates**

```bash
heavy-slot run "pytest-hardening: verify" -- just verify
heavy-slot run "pytest-hardening: e2e chat" -- just test-e2e chat
```

Erwartet: beide grün.
- [ ] **Step 2: Whole-Branch-Review** durch unabhängigen Reviewer (Lane-B-Pflicht, `REVIEW.md`), Findings abarbeiten.
- [ ] **Step 3: Branch-Report** – je Audit-Punkt eine Zeile: geändert / dokumentiert / verworfen, mit Beleg.

---

## Selbst-Check des Plans

- Punkte 1–11 sind je genau einem Task zugeordnet: 1→T1, 2→T2, 3→T3, 4→T4, 5→T5, 6→T6, 7→T7, 8→T8, 9→T9, 10→T10, 11→T1 (scratch/mutmut) + T7 (e2e omit) + T11 (scripts).
- Jeder Review-Focus-Punkt hat seinen Pin-Schritt im zuständigen Task.
- Keine Task teilt Code mit einer anderen; Interfaces-Blöcke sind leer, die Typkonsistenz-Prüfung entfällt.