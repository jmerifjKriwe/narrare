# Demo-Video Präsentation Stufe 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Die vier Filme so aufnehmen, dass jede Caption noch die laufende Handlung beschreibt, der Fokusblock vollständig im Bild ist und der Beweis bei 800 px lesbar bleibt — ohne Gesamtlängen-Zielwerte.

**Architecture:** Beat-Schnitt über zusätzliche Recorder-Kapitel (kein neues Caption-Format), Keep-clear als Vereinigung mehrerer Blöcke auf der Capture-Seite (der Renderer bekommt weiterhin genau ein Rechteck), Kamera-Randpuffer im Renderer, Lesesignal statt Gate in der Timing-Tabelle.

**Tech Stack:** Python (Recorder/Manifest/Packages unter `scripts/demo_video/`), TypeScript/Remotion 4 (`video/src/`), Playwright-Capture, `just demo-video`, `just video-check`.

**Spec:** `docs/superpowers/specs/2026-12-10-demo-videos-presentation-design.md` (approved 2026-12-10) und `docs/superpowers/specs/2026-11-27-narrare-demo-videos-first-time-viewers-design.md` (Part A/B).

## Global Constraints

- Lesetempo unverändert: `READING_CHARS_PER_SECOND = 15`, `LOOK_SECONDS = 0.8`, `MAX_HOLD_SECONDS = 3.0`, Titel ≤ 32, Caption ≤ 90 Zeichen (`scripts/demo_video_manifest.py:40-44`, `reading_frames()` Z. 57).
- Format unverändert: 1920×1080, 30 fps, Intro/Outro je 120 Frames, `MAX_CAMERA_SCALE = 1.75`, `EDGE_SNAP_FRACTION = 0.06`, Caption-Margin 40 px, Padding 16 px, max. 600 px breit.
- **Keine Gesamtlängen-Obergrenze als Abnahme** (Owner-Entscheidung 2026-12-10); die Timing-Tabelle meldet ein Verhältnis, sie blockiert nichts.
- Beweis-Kapitel bleibt ≥ 2 s live; Captions behaupten nur, was das Bild zeigt; Stand-in-Offenlegung im Outro bleibt.
- Commits ohne User-visible-Zwang (Tooling/Doku nach AGENTS.md, z. B. `chore(tooling): …`), Trailer `Assisted-by: OpenCode (<model>)`, nichts vor grünem Review committen.

## Review Focus

- Beat-Split auf derselben Seite: Kamera muss ease statt cut wählen und die Caption darf der Handlung nicht vorauseilen — Boundary-Sheets je neuem Kapitel prüfen (Tasks 4–5).
- Mehrere Keep-clear-Locatoren: Beim Leaving-Click muss der Snapshot **vor** dem Klick stehen, sonst ist ein Locator detached (Task 2).
- Fokusblock höher als der Viewport: Randpuffer darf nicht stillschweigend auf Unleserlichkeit herunterskalieren; die dokumentierte Kopf-Ausnahme bleibt explizit und sichtbar (Task 3).
- Vereinigungs-Keep-clear blockiert alle Ecken: `captionCorner` fällt auf bottom-left zurück — der Overview-Sheet muss den Overlap zeigen, das Package nennt ihn als akzeptiert (Tasks 4–5, bekannte Fälle Entity-Review und Plot-Storyboard).
- Mehr Kapitel = mehr Pace-Holds (je 0,8 s Look): Gesamtzeit darf wachsen, wenn sie verdient ist; geprüft wird kapitelweise über `live_over_need`, nicht über die Summe (Tasks 1, 6).

---

### Task 1: Timing-Signal `need_s` / `live_over_need`

**Files:** Modify `scripts/demo_video/review.py:68-105` (`timing_table`); Test: der Test, der `timing_table` heute pinnt (per Grep finden, voraussichtlich `app/kernel/tests/test_demo_video_cli.py`).

**Interfaces:** Consumes `reading_frames(title, caption, fps)` aus `scripts/demo_video_manifest.py:57`. Produces zwei neue Spalten `need_s` und `live_over_need` in der Ausgabe von `timing_table(props: VideoProps) -> str`; kein Gate, keine neue Konstante.

- [ ] **Step 1:** Test schreiben: Für ein Kapitel mit bekannten `live_frames`/Titel/Caption steht `need_s = reading_frames(...)/fps` und `live_over_need` auf eine Nachkommastelle formatiert in der Zeile.
- [ ] **Step 2:** `just test-file <timing_table-Testdatei>` — FAIL (Spalten fehlen).
- [ ] **Step 3:** In `review.py` `reading_frames` zur Laufzeit importieren (heute nur `TYPE_CHECKING`-Import Z. 20) und die Spalten nach `output_s` einfügen.
- [ ] **Step 4:** Test PASS; `just video-check`.
- [ ] **Step 5:** Commit `chore(tooling): show reading need beside live time in the demo timing table`.

### Task 2: Mehrere Keep-clear-Blöcke im Recorder

**Files:** Modify `scripts/demo_video/recorder.py:137-145` (`chapter()`), Snapshot-/Close-Pfad derselben Datei; Consumes `union_focus` aus `scripts/demo_video/focus.py`. Test: Fake-Page-Tests der Packages (`app/kernel/tests/test_demo_video_package.py` u. a.).

**Interfaces:** Produces `Recorder.chapter(identifier, focus=None, *, ready=None, keep_clear: Locator | Sequence[Locator] | None = None, scroll=True)` — abwärtskompatibel zum einzelnen Locator. Die Vereinigung wird an exakt den Stellen gemessen, an denen heute der einzelne `keep_clear` gemessen wird, inklusive Pre-Click-Snapshot beim Leaving-Click. Der Renderer sieht weiterhin ein Rechteck (`DemoChapter.keepClear`), keine Typänderung in `video/src/types.ts`.

- [ ] **Step 1:** Tests: (a) Kapitel mit zwei Keep-clear-Locatoren ergibt die Vereinigungsfläche als `keep_clear`; (b) Leaving-Click mit zwei Locatoren, von denen einer nach dem Klick detached ist, liefert trotzdem beide Flächen.
- [ ] **Step 2:** Tests ausführen — FAIL (Signatur/Union fehlt).
- [ ] **Step 3:** Normalisierung auf Tupel einführen, Snapshot vor dem Leaving-Click über alle Locatoren, Union beim Close mit `union_focus`.
- [ ] **Step 4:** Alle vier Package-Testdateien + `just video-check` PASS.
- [ ] **Step 5:** Commit `chore(tooling): let demo chapters keep several blocks clear of captions`.

### Task 3: Kamera-Randpuffer um den Fokusblock

**Files:** Modify `video/src/camera.ts` (`chapterCamera`, `snapToPageEdges`), neue Konstante `FOCUS_EDGE_PADDING_PX = 48`; Test `video/src/camera.test.ts`.

**Interfaces:** Produces die Invariante: Ist der Fokusblock bei gewähltem Scale im Bild (≤ Rahmen minus 2×48 px), liegt sein On-Screen-Rechtecht nach dem Pre-roll vollständig innerhalb des Puffers. Passt er nicht (höher als der Viewport, oder durch `zoom` wie der Causality-Strip mit 1.23× bewusst breiter), bleibt das heutige Verhalten unverändert — kein stilles Herunterskalieren.

- [ ] **Step 1:** Tests: (a) Fokussierter Block, der passt, endet mit ≥ 48 px Abstand an allen vier Seiten; (b) Block höher als der Viewport: Scale unverändert; (c) Zoom-Kapitel (Causality-zoom): bisheriges Verhalten pinnt.
- [ ] **Step 2:** `just video-check` — FAIL in (a).
- [ ] **Step 3:** Pan-Anpassung nach Clamp/Snap in `chapterCamera`; Scale nur senken, wenn der Block bei kleinerem Scale in den Puffer passt.
- [ ] **Step 4:** `just video-check` PASS (inkl. Vitest, Typecheck, Lint).
- [ ] **Step 5:** Commit `chore(tooling): keep the focused block inside a padded camera frame`.

### Task 4: Beat-Split Writing + Plot, Nachbar-Keep-clears

**Files:** Modify `scripts/demo_video/packages/writing_continuation.py`, `scripts/demo_video/packages/plot_planning.py`; Test `app/kernel/tests/test_demo_video_writing_continuation.py`, `app/kernel/tests/test_demo_video_plot_planning.py`.

**Interfaces:** Consumes Task 2 (Listen-`keep_clear`). Produces je Film zusätzliche Kapitel-IDs mit eigener Copy (Titel ≤ 32, Caption ≤ 90, exakte Copy wird wie bisher von den Tests gepinnt). Plot: `scene_plan` wird zu *Add* (zwei Szenen im Drill-in anlegen) und *Write* (Dialog: Konflikt/Resolution tippen, speichern) — die Kausalität zum Gap-Beweis bleibt. Writing: das Ask-Kapitel wird an der Continue-Handlung geschnitten (Tippen vs. Senden/Ghost-Ankunft wird separates Review-Kapitel, wie heute). Nachbar-Keep-clears: Writing review/accept zusätzlich die Instruktionsleiste, Plot remap zusätzlich den Dialog (heute schon Post-hoc-Union — auf Task-2-API umstellen).

- [ ] **Step 1:** Tests auf neue Kapitelliste, Copy, Live-Minima und Keep-clear-Vereinigungen umschreiben — FAIL.
- [ ] **Step 2:** `just test-file` je Datei — FAIL wie erwartet.
- [ ] **Step 3:** Packages umbauen; Beweis-Kapitel (Saved bzw. Causality) unverändert ≥ 2 s live.
- [ ] **Step 4:** Beide Testdateien + `just video-check` PASS.
- [ ] **Step 5:** Commit `chore(tooling): split the long demo chapters at their action beats`.

### Task 5: Beat-Split Entity + First-start, Nachbar-Keep-clears aller Filme

**Files:** Modify `scripts/demo_video/packages/entity_interview.py`, `scripts/demo_video/packages/first_start.py`; Test `app/kernel/tests/test_demo_video_package.py`, `app/kernel/tests/test_demo_video_first_start.py`.

**Interfaces:** Wie Task 4. Entity: `answers` wird an den Antworten geschnitten (erste Antwort + Rückfrage, dann Rest bis zur kompletten Proposal); der Proposal-Stand bleibt je Beat sichtbar. First-start: Kapitel an echten Bildschirmwechseln schneiden (der Structure-Ablauf besteht aus zwei Schritten), Library-Hold auf das Lesemaß bringen statt pauschal 5 s — die Caption bestimmt die Ausgabe, nicht eine weitere Zahl. Nachbar-Keep-clears: Entity saved (das Dossier allein als Fokus **und** Keep-clear; es gibt keine Dossier+Knotenpaar-Vereinigung) und First-start ai_rules (Rollenfinder **plus** Strictness-Block via Task 2).

- [ ] **Step 1:** Tests umschreiben (Kapitelliste, Copy, Minima, Keep-clear) — FAIL.
- [ ] **Step 2:** Bestehende Testdateien laufen lassen — FAIL wie erwartet.
- [ ] **Step 3:** Packages umbauen.
- [ ] **Step 4:** Beide Testdateien + `just video-check` PASS.
- [ ] **Step 5:** Commit `chore(tooling): split the interview and first-start chapters at their beats`.

### Task 6: Neu aufnehmen, sichten, dokumentieren

**Files:** Create/Regenerate `assets/video/*.mp4` + `*.suggestions.json`; Modify `docs/demos/README.md` (Beat-Modell, Timing-Signal, Keep-clear-Vereinigungen).

- [ ] **Step 1:** `just dev-services` (falls nötig), je Rezept `just demo-video --recipe docs/demos/<film>.json`; Timing-Tabelle je Lauf lesen und `live_over_need` je Kapitel notieren.
- [ ] **Step 2:** Overview-, Action- und Boundary-Sheets öffnen; Abnahme je Film: Caption zum Handlungszeitpunkt aktuell, kein Overlap an benannten Blöcken (bekannte Alle-Ecken-Fälle explizit im Sheet sichtbar), nichts Halbes im Fokus, Beweis bei 800-px-Thumbnail im Overview lesbar.
- [ ] **Step 3:** Jeden MP4 einmal in Echtzeit sehen (Motion war bisher ungeprüft).
- [ ] **Step 4:** `just video-check` + `just check` + `git diff --check` grün; Entity-`suggestions.json` enthält weiterhin genau die eine `review-required`-Entität.
- [ ] **Step 5:** Commit `chore(tooling): re-record the demo films on the beat model` (Trailer wie üblich).

---

## Folgepläne (eigene Pläne nach Stufe 1)

- **Stufe 2 — Skill:** Create `.agents/skills/recording-demo-videos/SKILL.md` (< 500 Wörter, nur Urteil), Zeiger in `docs/demos/README.md` („Add a feature“, Schritt 1). RED/GREEN mit uncommitteten Testläufen (Zen-Film als Teststück eines frischen Agents nur mit README+Skill).
- **Stufe 3a — Zen-Film:** Neues Package `scripts/demo_video/packages/zen_mode.py` + Rezept + Film; braucht F9-Aufnahme über den Recorder.
- **Stufe 3b — Consistency-Check:** Zuerst Stand-in-Fix in `app/kernel/llm/fake.py` (`_findings_answer` ignoriert `Scene:`/`Level:`-Token, reagiert nur auf eingetippten Widerspruch) mit Tests in `test_fake_provider.py`; dann Package + Film. Reject-per-Esc optional als Zusatzkapitel im Writing-Film.
- **Stufe 4 — de/fr:** Copy-Dicts in `writing_continuation.py`, `first_start.py`, `plot_planning.py` (Entity hat sie schon), Locale wird nicht mehr verweigert; Rezepte `locale: de`/`fr`, Ausgaben `assets/video/<id>-de.mp4` bzw. `-fr.mp4`, Links in beiden READMEs. Deutsch zuerst.
