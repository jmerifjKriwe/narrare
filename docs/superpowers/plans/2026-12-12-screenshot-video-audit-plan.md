# Screenshot- und Video-Audit — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Audit aller Screenshot-/Video-Assets, ihrer Erzeugung und ihres Prozesses gegen die Zwecke Nutzerhilfe und Aussenpraesentation, mit entscheidungsreifem Zielprozess-Entwurf (Weg B, Greenfield-Tor 1).

**Architecture:** Coordinator-gefuehrtes Audit: explore-Subagenten liefern die Evidence (Inventar, visuelle Pruefung, Methoden-Tests), der Coordinator synthetisiert Befunde mit Pfad:Zeile-Evidence, ein unabhaengiger Reviewer-Subagent prueft den Report, dann landet der Report als Doku-Aenderung. Kein Produktionscode wird angefasst; die Umsetzung eines Zielprozesses ist eine separate Lane-A-Entscheidung nach Tor 2.

**Tech Stack:** Python Playwright (scripts/screenshots.py), Remotion + System-ffmpeg/Pillow (scripts/demo_video_cli.py, video/), Stitch REST-Download (scripts/stitch_download.py), ffprobe, GitHub Actions Advisory-Workflows.

**Spec:** docs/superpowers/specs/2026-12-12-screenshot-video-audit-design.md

## Global Constraints

- Sprache der Assets: Englisch (en-US Captures, en Filme sind Soll).
- Keine Umsetzung im Audit; Tor 1 (behalten vs. Greenfield) und Tor 2 (Zielprozess-Freigabe) entscheidet der Owner.
- Stehende Entscheidung gegen Visual-Regression/Pixelvergleich nur mit Begruendung angreifen.
- Research geht an explore-Subagenten; Coordinator entscheidet und reviewed, sucht nicht selbst (AGENTS.md Research).
- Marken-/Favicon-Pipeline ist vom Greenfield-Schnitt ausgenommen.
- Nichts wird committed, bevor das Review gruen ist; Commits enden mit Assisted-by-Trailer.

## Review Focus

- Ein Asset zeigt veraltete UI oder falsche Features — Guide-/README-Aussage wird falsch (Hero- und Guide-Assets zuerst visuell gegen aktuelle UI pruefen).
- Englische Terminologie driftet zwischen UI-Text, Alt-Text, Captions und Doku — in jedem Befund die betroffene Kette nennen.
- Demo-Daten in Captures/Filmen enthalten Geheimnisse oder realistische Fremddaten — Fundstellen mit Pfad melden, nichts davon im Report abdrucken.
- Ein Verbraucher verlinkt ein totes oder nie erzeugtes Asset (README, Guide, docs/screenshots/README.md, Demo-Seite, Social-OG) — tote Referenzen sind Major-Befunde.
- Mobile/GitHub-Kleinansicht macht Hero-Bilder und Captions unlesbar — Lesbarkeit bei verkleinerten Dimensionen pruefen, nicht nur bei 1600x1000 nativ.

---

### Task 1: Inventar formalisieren

- [ ] **Step 1:** explore-Subagent re-verifiziert Zaehhlung und Verbraucher-Links (README, Guide, Index, Demo-Seite, web/index.html, Unraid-XML) mit Pfad:Zeile; Abweichungen zum Recon markieren.
- [ ] **Step 2:** Ergebnis als Tabelle in den Audit-Report (Task 6) uebernehmen.

### Task 2: Visuelles Inhalts-Audit Screenshots

- [ ] **Step 1:** explore-Subagent liest alle 26 PNGs als Bilder und bewertet je Asset: aktuelle UI (Abgleich mit Code/Routen wo noetig), Hell/Dunkel-Paarung, englische Terminologie, Demo-Daten ohne Geheimnisse, Lesbarkeit verkleinert.
- [ ] **Step 2:** Hero-8 und Guide-7 strenger bewerten als Restinventar; Luecken (fehlende Flaechen, fehlende Dunkel-Variante, keine Mobile-Ansicht) als Befunde mit Schwere fuer den jeweiligen Zweck.
- [ ] **Step 3:** Social-OG gegen die Hero-Aussage pruefen.

### Task 3: Visuelles Inhalts-Audit Videos

- [ ] **Step 1:** explore-Subagent extrahiert Kontaktboegen (ffmpeg select/tile wie in scripts/demo_video/review.py, Ausgabe unter /tmp/opencode/) und liest sie als Bilder; ffprobe-Daten re-verifizieren.
- [ ] **Step 2:** Captions gegen Manifest-Limits (scripts/demo_video_manifest.py:26-45) und gegen UI-Terminologie aus Task 2 pruefen; suggestions-Dateien einbeziehen.

### Task 4: Methoden- und Reproduzierbarkeits-Audit

- [ ] **Step 1:** Statische Pruefung per explore: Pinning (Python-Deps, video/package.json Remotion 4.0.548 vs. Doku 4.0.540, System-ffmpeg), Determinismus-Hebel (Fonts, srgb, Uhrzeit, Locale, animations=disabled) gegen Specs 2026-11-26/27.
- [ ] **Step 2:** Ausfuehrbare Stichprobe durch Coordinator: just test-file app/kernel/tests/test_screenshot_assets.py ausfuehren und Output lesen; just video-check ausfuehren und Output lesen. Keine Regenerierung in den Baum schreiben.
- [ ] **Step 3:** Drift-Liste fortschreiben: SCREENSHOT-COMPARISON.md tote Paare, fehlende recording-demo-videos-Skill, dc check nur in Plaenen, Remotion-Skill beschreibt falsche Methode.

### Task 5: Prozess-, Ort- und Governance-Audit

- [ ] **Step 1:** explore-Subagent kartiert je Pipeline: Ausloeser, Erzeugung, Ablage, Verbraucher, Gate mit Pfad:Zeile; Luecken (kein Trigger bei reiner Textaenderung, kein Besitzer) als Befunde.
- [ ] **Step 2:** Abgleich gegen stehende Entscheidungen (kein Visual-Regression, Tooling ohne E2E) und gegen die Specs 2026-11-26, 2026-11-27, 2026-11-30, 2026-12-10; Abweichung Spec/Baum je Stelle benennen.

### Task 6: Synthese — Audit-Report und Zielprozess-Entwurf

**Files:** Create: docs/superpowers/specs/2026-12-12-screenshot-video-audit.md

- [ ] **Step 1:** Report schreiben: je Klasse ein Abschnitt (Inhalt, Methode, Ort/Prozess), danach Befundtabelle, danach Zielprozess, danach offene Owner-Entscheidungen.
- [ ] **Step 2:** Jeder Befund nennt Pfad:Zeile oder Asset; Behauptungen ohne Evidence streichen.
- [ ] **Step 3:** Gate-Pruefung: just check ausfuehren, Output lesen.

### Task 7: Unabhaengiges Review und Abschluss

- [ ] **Step 1:** Reviewer-Subagent (read-only) prueft den Report gegen Tasks 1-5 und die Spec: fehlende Assets, unbelegte Behauptungen, verwechselte Klassen, falsche Schwere.
- [ ] **Step 2:** Fixrunde einarbeiten, Review-Ausgabe erneut lesen.
- [ ] **Step 3:** git diff --stat pruefen (nur Doku), Commit chore(docs) mit Assisted-by-Trailer, pushen auf docs/screenshot-video-audit. PR nur auf Owner-Wunsch.

## Self-Review

- Spec-Abdeckung: Ziele (Inhalt/Methode/Ort je Klasse, Weg B, Tore, Greenfield-Reihenfolge) zu Task 2/3 (Inhalt), Task 4 (Methode), Task 5 (Ort/Prozess), Task 6 (Synthese + Tore). Nicht-Ziele (keine Umsetzung, keine neuen Kanaele, kein Visual-Regression ohne Begruendung, Brand ausgenommen) in Global Constraints und Task 6.
- Review Focus zu eigenen Tasks: veraltete UI zu Task 2; Sprachdrift zu Task 2+3; Geheimnisse in Demo-Daten zu Task 2 Step 1; tote Links zu Task 1; Kleinansicht zu Task 2 Step 1.
- Proportion: Der Plan beschreibt Pruefschritte, keine Code-Bodies.