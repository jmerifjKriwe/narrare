# Screenshot- und Video-Audit — Design

**Datum:** 2026-12-12
**Status:** freigegeben (Zweck, Sprache, Weg B und Greenfield-Klausel im Plan-Gespraech bestaetigt)
**Zweck der Screenshots/Videos:** Hilfe fuer Nutzer in Doku und Onboarding sowie Aussenpraesentation — erster Eindruck fuer Interessierte. Interne E2E-Nachweise sind Sekundaerpruefungen, nicht der Massstab.

## Ziele

- Alle vier Klassen getrennt bewerten: Produktscreenshots (assets/screenshots/, 26 PNG), Demo-Videos (assets/video/, 4 MP4), Stitch-Entwuerfe (docs/design/stitch/, 105 WebP, Design-Vorlagen keine Captures), fluechtige E2E-Traces/Screenshots-on-Failure.
- Inhalte an ihrem Verbraucher messen: README-Hero (8 Bilder) und Filme an Wirkung fuer Erstbetrachter, User-Guide-Einbettungen (7) und Gesamtinventar an Ausfuehrbarkeit und Aktualitaet gegenueber der echten UI.
- Tools und Methode an Reproduzierbarkeit messen (Python-Playwright, Remotion, System-ffmpeg/Pillow, Stitch-Download): gepinnte vs. Systemabhaengigkeiten, Versionsdrift, manuelle Schritte.
- Prozess und Ort messen: Ausloeser (manuell, advisory CI-PR, Gate), Ablage/Namen/Manifest, fluechtige Review-Artefakte, Repo-Kosten.
- Weg B: Befunde nach Zweckwirkung priorisieren und einen entscheidungsreifen Zielprozess entwerfen (behalten/ersetzen je Schicht, Inhaltsauswahl, Capture-Spezifikation, Ablage, Ausloeser). Keine Umsetzung im Audit.

## Nicht-Ziele

- Keine Umsetzung von Befunden, keine neuen Kanaele (Website, Store, Social ausser bestehender Social-OG-Pruefung), kein de/fr, kein Voice-over.
- Keine Einfuehrung von Visual-Regression/Pixelvergleich ohne gesonderte Begruendung gegen die stehende Entscheidung in AGENTS.md und den Specs von 2026-10-22, 2026-10-30 und 2026-10-31.
- Die Marken-/Favicon-Pipeline (scripts/brand_assets.py, Gate in just check) ist nicht Teil eines etwaigen Greenfield-Schnitts.

## Randbedingungen

- Sprache der Assets: Englisch. en-US-Captures und en-Filme sind Soll; zu pruefen ist Konsistenz (UI-Texte, Alt-Texte, Captions, Doku-Terminologie).
- Stehende Entscheidungen bleiben Ausgangslage, bis ein Befund sie kippt: kein dediziertes Visual-Regression-Tooling, Screenshot-/Demo-Tooling ohne E2E (Constraint 2 in docs/_shared/CONSTRAINTS.md), Advisory-Workflows statt Gates fuer Regenerierung.
- Greenfield-Klausel: Das Audit darf Greenfield empfehlen, wenn Determinismus oder Wartbarkeit grundsaetzlich scheitern. Dann feste Reihenfolge: erst deaktivieren (Erzeugung/Workflows stoppen, Assets lesbar lassen), Verbraucher umstellen (README, Guide, Demo-Seite, Index), erst danach loeschen (Skripte, Manifeste, Workflows, Binaerdateien; Specs superseden). Die Umsetzung waere ein eigenes Lane-A-Vorhaben mit eigenem Design und Plan.

## Ansaetze

- **A — Nur Ist-Audit:** Befundliste ohne Zielprozess. Verworfen: Der Auftrag umfasst ausdruecklich die Frage, wo und wie etwas entsteht.
- **B — Ist-Audit plus Zielprozess (gewaehlt):** Bewertung plus entscheidungsreifer Zielprozess inklusive Greenfield-Tor 1. Empfehlung folgt aus der Inventur: Es gibt bereits deterministische Pipelines; ein Greenfield ohne deren Pruefung wuerde sie duplizieren.
- **C — Reines Greenfield:** Bestands-Pipelines ignorieren und neu entwerfen. Verworfen: widerspricht der vorhandenen, teils gegateten Realitaet (Manifest, Asset-Tests, video-check).

## Tore

- **Tor 1** nach dem Ist-Audit: *behalten und haerten* vs. *Greenfield* (deaktivieren, umstellen, loeschen). Entscheidung beim Owner auf Basis der Befundliste.
- **Tor 2** nach dem Zielprozess-Entwurf: Freigabe oder Verwerfen der Empfehlung, bevor irgendetwas umgesetzt wird.

## Bekannte Drift aus der Inventur (Ausgangslage, zu verifizieren)

- Remotion-Version: Doku 4.0.540 (docs/demos/README.md:67) vs. installiert 4.0.548 (video/package.json).
- docs/design/stitch/SCREENSHOT-COMPARISON.md verweist auf nicht existente Capture-Dateien.
- Die kopierte Remotion-Skill unter .agents/skills/remotion/ beschreibt eine Stitch-Slideshow, nicht die reale Live-Aufnahme; die geplante recording-demo-videos-Skill existiert nicht im Baum.
- Kein JS-Playwright, kein playwright.config.*, keine de/fr-Filme; E2E ohne Video-Flag.