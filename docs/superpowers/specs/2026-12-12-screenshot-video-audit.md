# Screenshot- und Video-Audit

**Datum:** 2026-12-12
**Auftrag:** Weg B — Ist-Audit aller Screenshot-/Video-Assets, ihrer Erzeugung und ihres Prozesses plus entscheidungsreifer Zielprozess-Entwurf. Keine Umsetzung.
**Maßstab:** Englisch („en-US"-Captures, „en"-Filme sind Soll). Zwecke: Hilfe für Nutzer in Doku und Onboarding sowie Außenpräsentation, erster Eindruck für Interessierte. Interne E2E-Nachweise sind Sekundärprüfungen.
**Design-Grundlage:** docs/superpowers/specs/2026-12-12-screenshot-video-audit-design.md

## Urteil in Kürze

**Tor 1: Behalten und härten — kein Greenfield jetzt.** Die Screenshot-Pipeline läuft deterministisch und ist getestet gegated (Asset-Tests 48 passed), der Video-Renderer in CI (`just video-check` 37 passed, Exit 0) — die Film-Aufnahme selbst hat keinen Auslöser (siehe F1), alle 26 Screenshots und 4 Filme wurden visuell gelesen: durchgehend Englisch, keine Geheimnisse, keine erfundenen Features, Stand-in-Nutzung im Bild offengelegt. Greenfield würde Manifest, Publish-Atomarität, Asset-Tests und den Renderer-Gate neu bauen, um am Ende denselben Methoden zu landen. Major-Befunde: F1 (prozessual) — für Demo-Videos existiert keinerlei Regenerierungs-Auslöser, sodass ein UI- oder Copy-Change die vier Filme im README still veralten lassen kann. Dazu F10 gegen den HEAD-Film `first-start` (geschnittene Kante, Caption nennt eine nicht sichtbare Tür); die neu gerahmte Fassung liegt uncommittet im Baum und war nicht auditiert. Greenfield bliebe richtig, wenn die Reproduzierbarkeit zweimal scheitert, das ffmpeg-Pinning nicht herstellbar ist oder der Wartungsaufwand der Werkzeuge den Nutzen übersteigt — Kriterien, die heute kein Befund erfüllt.

## Baseline

Geprüft wurde HEAD `d94cc4613` zuzüglich der im Baum committeten Assets. Im Arbeitsbaum lagen zum Auditzeitpunkt 15 uncommittete Dateien einer laufenden `first-start`-Neufassung (`introSubtitle`, Kamera, neu gerahmter Film) — sie sind nicht Teil dieses Audits; wo ein Befund nur den HEAD-Stand betrifft, ist das markiert (F10, F17).

## Inventar (verifiziert)

| Klasse | Bestand | Erzeugung | Verbraucher |
|---|---|---|---|
| Produktscreenshots | 26 PNG, 1600×1000, je <1 MB, zusammen 3,5 MB, in assets/screenshots/ | Python-Playwright, scripts/screenshots.py + Manifest scripts/screenshot_manifest.py; `just screenshots` | README-Hero (8), User Guide (7), Sammlungsindex docs/screenshots/README.md (alle 26) |
| Demo-Videos | 4 MP4, 1920×1080@30 H.264, faststart, stumm, 3,2–6,0 MiB, plus 4 suggestions.json | Playwright-Aufnahme + Remotion-Render + System-ffmpeg/Pillow; `just demo-video` (manuell) | README.md:69,91,105,125,138; docs/demos/README.md |
| Stitch-Entwürfe | 105 WebP + HTML/PDF, 35,2 MB in docs/design/stitch/ | einmaliger manueller Export 2026-11-11, scripts/stitch_download.py | Design-Vergleich, Gap-Ledger; keine Produktcaptures |
| E2E-Artefakte | nichts committet | pytest-playwright; Tracing nur mit `NARRE_E2E_TRACE=1`, Screenshots bei jedem Fehler (Rezepte `_e2e.yml:123-127`) | CI-Upload nur bei Fehler, Retention 7 Tage |
| Brand-Assets | 3 SVG + PNGs, web/public-Favicons | scripts/brand_assets.py aus glyphs.json | web/index.html:7-10 (Favicons), deploy/unraid/narrare.xml:26 (Icon), Social-OG (manuell in GitHub hochgeladen) |

Alle 26 gezeigten Screens existieren als Routen (Stichprobe über web/router.tsx und die Capability-`routes.tsx`). Keine JPG/GIF/WebM/MOV/AVIF committet, kein JS-Playwright, keine playwright.config, kein Visual-Regression-Tooling — Letzteres ist stehende Entscheidung und wird durch die Befunde nicht gekippt (die Asset-Tests pinnen sogar das Fehlen eines Pixelvergleichs).

## Methoden-Befund je Pipeline

**Screenshots — behalten.** Determinismus ist ernst gebaut: gebündelte gepinnte Fonts mit SHA-256-Verträgen (`app/kernel/tests/test_screenshot_assets.py:515-530`), sRGB/Charakter-Hints deaktiviert, Locale/Zeitzone/Uhrzeit fixiert, Animationen aus, Pointer geparkt, Caret versteckt (scripts/screenshots.py:1201-1231). Ablage über Manifest als Single Source mit Namens-Regex, atomisches Publizieren mit Rollback (scripts/screenshots_publish.py). Auslöser: Push auf main über Pfad-Decide (web/, Capability-Web, i18n/, die beiden Skripte), Sonntags-Cron, manuell; Ergebnis ist eine beratende PR, nie ein Gate; Selbstauslösung verhindert der UI-Pfad-Filter des Decide-Schritts (der Bot-Commit berührt nur `assets/` und `docs/`), die Footer wirken nur force/suppress. Asset-Tests laufen in `just test`, nicht in `just check` — 48 passed in 1,45 s (eigene Ausführung 2026-12-12).

**Videos — behalten, Prozess härten.** Aufnahme per postuliertem Playwright mit Overlay-Pointer/Keycaps, Paint-Ausrichtung über markierte Frames mit System-ffmpeg, Render über festes Remotion-argv, Publish erst nach ffprobe-Validierung (Maße/Fps/Frames/Dauer), Fehlschlag lässt den alten Film stehen. Captions aller 4 Filme innerhalb der Manifest-Limits (Titel ≤28 von 32, Captions ≤67 von 90). `just video-check` prüft nur den Renderer (pyright, biome, tsc, 37 vitest-Tests), nie die committeten Filme — ausgeführt: Exit 0, mit Biome-Schema-Warnung (F13). Ungepinnt bleibt System-ffmpeg; Remotion ist über pnpm-lock gepinnt.

**Stitch — behalten als Design-Archiv, nicht als Capture-Quelle.** SCREENSHOT-COMPARISON.md beschreibt tote Paare; der lebende Vergleich ist das getrackte `scripts/side_by_side.py` (sein Artefakt ist uncommittet). `dc check` steht nur in Plänen/Gap-Docs, nirgends verdrahtet. Eine Inhaltsprüfung der 105 Entwürfe gegen die heutige UI fand nicht statt (Export 2026-11-11, Ordner selbstdeklariert nicht-autoritativ) — als benannte Lücke geführt, siehe F20.

**E2E-Artefakte — unverändert.** Tracing und Screenshots nur bei Fehler, 7 Tage Retention, kein Video. Für die beiden Zwecke des Audits ist das folgenlos; es ist Nachweis-, nicht Präsentationsmaterial.

## Befunde

Schwere bemisst sich an den Zwecken (Onboarding-Hilfe, erster Eindruck), nicht an interner Wichtigkeit. Major = irreführend oder still veraltend für einen der beiden Zwecke.

| ID | Schwere | Befund | Evidence |
|---|---|---|---|
| F1 | **major** | Kein Regenerierungs-Auslöser für Demo-Videos: keine Pfad-Decide, kein Footer, keine Regel „wann neu aufnehmen". README.md:69-138 verlinkt die Filme dauerhaft; UI-/Copy-Änderungen veralten sie still. CONTRIBUTING.md dokumentiert nur den Screenshot-Vertrag. | .github/workflows/ ohne demo-video (0 Treffer); justfile:244-246; docs/demos/README.md ohne Re-Record-Regel |
| F2 | minor | Fixture-Titel-Drift: Sechs verschiedene Roman-Titel im Kopfbereich für denselben Demo-Plot (The Glass Harbor, The Signal, The Chained Bay, The Still Bay, The Planned Bay, The Staged Bay); Shelf zeigt Dead Signal/Winter House/The Salt Road. README erzählt die Galerie als einen Arbeitsablauf. | 20/21/26/35/36 vs. 25 vs. 27 vs. 31–34/39/40 vs. 41/42 vs. 43/44; README.md:27-57 |
| F3 | minor | „Ctrl+3 · AI Assistant — NOT AVAILABLE YET"-Pille in 20, 21, 35, 36 — im README-Hero (bei w=800 sichtbar, nur auf HiDPI lesbar) und im writing-continuation-Film im Footer sichtbar, während der Film AI-Continuation demonstriert. Ehrlich, aber Fleck im ersten Eindruck. | assets/screenshots/20,21,35,36; assets/video/writing-continuation.mp4 ab 0:32 |
| F4 | minor (grenzwertig major für Onboarding) | Welcome-Importkarte (24, Guide) verspricht automatische Extraktion mit Dropzone und Format-Chips, direkt darunter „Not available yet." Disclaimer steht im Bild daneben, geht aber erst nach der Zusage. | assets/screenshots/24-welcome-setup.png; docs/user/guide.md:42 |
| F5 | minor | Sieben von acht Hero-Frames rendern mit width=400; 30-prompts und 33-entity-interview fallen dann unter Lesbarkeit, 22-zen wirkt fast leer. Keine Bild-, eine Präsentationsentscheidung. | README.md:35-47 |
| F6 | minor | 10 Screens nur hell, ohne Dunkel-Zwilling — darunter vier Hero-Bilder (25, 27, 28, 30). Paare existieren für 8 Screens; kein Dunkel-only. | Manifest-Vergleich 20–45 |
| F7 | minor | 30-prompts: Variablen-Chips nutzen deutsche Anführungszeichen „…". (Der Panel-Text „Override template (Jinja2)" ist korrekt — Jinja2 ist die Template-Engine; ein Audit-Entwurf las ihn falsch, im Review korrigiert.) Bei Soll-Sprache Englisch Konsistenzfehler in den Chip-Texten. | assets/screenshots/30-prompts.png |
| F8 | minor | Datums-/Versionsmarker im Bild, die altern: „Causality engine v2.4 active", „Writing year 2026 · Edition Prima" (24, 45 — beides Guide-Bilder). | 24/45 im Bild |
| F9 | minor | Planungstabellen-Titel driftet im Bild: „Storyboard" (27, 41) vs. „Storyboard & story structure" (43), auch Tab-Reihenfolge abweichend — mögliches Capture-Alter, In-Image-Evidence. | 27/41 vs. 43 |
| F10 | **major** (HEAD-Film; die neu gerahmte Fassung liegt uncommittet im Baum und ist nicht auditiert) | first-start.mp4 (HEAD): linke Kante abgeschnitten („RARY CONFIGURATION", „amaturgic framework"), CAPTION verspricht „a demo or a blank book", aber der Blank-Weg („Open a new work") ist im gehaltenen Frame aus dem Bild geschnitten; Kapitelzähler 04/05 divergiert sichtbar zum Assistenten-Schritt 3/5. | assets/video/first-start.mp4 0:10-0:26; docs/demos/packages/first_start.py:28-50 |
| F11 | minor | plot-Film: Causality-Caption deckt den linken Teil der Karte ab, die sie beschreibt („idling" kommt aus der Caption, nicht aus dem Frame). entity-Film: vierte Interviewfrage „Where did it begin?" bleibt unbeantwortet vor dem Speichern. | keep-the-plot-honest.mp4 0:40-0:46; entity-interview.mp4 0:33-0:45 |
| F12 | minor | Intro-Karten fix 4 s bei 42-Zeichen-Eyebrow plus Titel — nach der 15-Zeichen/s-Regel wären ~4,8–5,3 s nötig. Gedokumentetes Kartendesign, kein Gate-Verstoß; Beobachtung. | docs/demos/README.md:158; video/src/copy.ts; scripts/demo_video_manifest.py:40,61 |
| F13 | minor | Versionsdrift: Doku sagt Remotion 4.0.540, installiert ist 4.0.548; Biome-Config-Schema 2.6.6 vs. CLI 2.6.8 (eigene Ausführung von just video-check, Exit 0 mit Warnung). | docs/demos/README.md:67; video/package.json; video-check-Output |
| F14 | minor | SCREENSHOT-COMPARISON.md verweist auf Paare, die kein Werkzeug im Baum erzeugt; der lebende side_by_side.py wird nicht erwähnt. Nur minor, weil das Dokument seinen suspendierten Zustand selbst deklariert — anders als ein still toter Link. | SCREENSHOT-COMPARISON.md:48-54, :9-30 |
| F15 | minor | .agents/skills/remotion beschreibt eine fremde Methode (Stitch-MCP → npm-Walkthrough, assets/screens/ existiert nicht) — für einen Agenten, der „remotion" lädt, der einzige vorhandene Skill und inhaltlich falsch. Die in zwei Specs geplante recording-demo-videos-Skill existiert nicht. | .agents/skills/remotion/SKILL.md:13-30,64,152,161,371; .agents/skills/ ohne recording-demo-videos |
| F16 | minor | Review-Sheets: frisches mkdtemp pro Lauf, Vorläufer werden nie gelöscht (Spec 2026-11-27 §A8 versprach das Gegenteil); kein Archiv, kein Verweis auf den letzten Lauf. | scripts/demo_video_cli.py:513-528 |
| F17 | gestrichen | Frühere Fassung: Intro-Subtitle-Widerspruch. Im Review gegen HEAD widerlegt — `introSubtitle` existiert nur im uncommitteten Baum, der die Doku zugleich aktualisiert. Befund entfernt; Baseline siehe oben. | — |
| F18 | minor | Kein Owner für Assets: CODEOWNERS deckt nur .github/; Regenerierungs-PRs bekommen keinen automatischen Reviewer; Film- und Stitch-Änderungen haben gar keine Review-Spur. | .github/CODEOWNERS:1-2; screenshots.yml:153 |
| F19 | minor | Guide-Captions sind Handprosa ohne Pin und ohne Auslöser: Decide deckt i18n/ ab, nicht docs/; README-Alt-Texte sind gepinnt, Guide-Texte nicht. Eine Textänderung im Guide kann vom Bild entkoppeln, ohne dass ein Test oder Workflow es merkt. | screenshots_decide.py:40-43; test_screenshot_assets.py:143-149 |
| F20 | minor | Stitch-Ordner: ein Export von 2026-11-11, kein Staleness-Signal; dc check nirgends verdrahtet. Durch Selbstdeklaration als nicht-autoritativ abgefedert. | docs/design/stitch/README.md:3-7 |
| F21 | minor | social-og.png zeigt nur Marke (Icon + Wortmarke), keine Produktbotschaft und keinen Claim — sauber als Markenbild, verschenkte Außenfläche gegenüber dem Hero-Versprechen „Local-first, AI-assisted writing. Bring your own model." | assets/logo/social-og.png; README-Claim |

Positiv belegt: Englisch durchgehend in allen 26 Frames und 4 Filmen (deutsche Eigennamen im Demo-Universum sind Weltinhalt, nicht UI-Sprache); keine Secrets, Keys oder echten Personen; FAKE-/Stand-in-Kennzeichnung ist im Bild sichtbar und in den Verbrauchern offengelegt — Bild und Offenlegung stimmen überein; Film-Captions durchgehend in den Manifest-Limits; alle Film-Links und Demo-Tabellen stimmen mit den Dateien überein; suggestions.json ohne Zugangsdaten.

## Zielprozess (Tor-2-Vorlage)

**Behalten:** Python-Playwright-Capture mit Manifest und atomischem Publish; advisory Regenerierungs-PR für Screenshots; Playwright+Remotion-Filmstrecke mit ffprobe-Validierung; Ablageorte und Namenskonventionen; Asset-Tests; die Entscheidung gegen Visual-Regression (die Befunde zeigen Inhaltsdrift, die ein Inhalts-Audit pflegt — kein Pixelvergleich würde F2/F5/F10 fangen).

**Inhalte:** Hero-Auswahl an Lesbarkeit bei 400 px messen (F5); für die vier Hero-Screens ohne Dunkel-Zwilling Dunkel-Frames ergänzen oder die Galerie bewusst hell halten (F6); einen Fixture-Roman-Titel je Erzählstrang oder explizit mehrere Romane deklarieren (F2); Seed-Daten statt Bildbearbeitung bereinigen — englische Anführungszeichen in Chip-Texten, Versions-/Jahresmarker aus Seed-Texten entfernen oder als flüchtig akzeptieren (F7, F8); die „NOT AVAILABLE YET"-Pille nicht wegretuschieren, sondern Frames/Screens ohne Pille oder als bewusste Ehrlichkeitsstelle im Review der Regenerierungs-PR abwägen (F3, F4); Social-OG über `scripts/brand_assets.py` (Gate `just check-brand`, nicht von Hand) um Produktbehauptung gegenüber dem Hero-Claim prüfen (F21).

**Capture-Spezifikation (verbindlich für jeden neuen Capture):** Sprache `en-US`; Theme-Politik — Hero-Screens mit Hell- und Dunkel-Zwilling, Guide-Screens mindestens hell; Viewport 1600×1000, Scale 1, <1 MB; Fixture mit einem Roman-Titel je Erzählstrang, ohne Versions-/Jahres-Seedtexte und ohne Test-Eigennamen; der Zustand muss über eine echte Route erreichbar sein (Mock nur an der Modellgrenze); Hero-Frames lesbar bei ihrer README-Breite (400/800 px), Guide-Frames aufgabenvollständig; neue Frames ausschließlich über Manifest und Regenerierungs-PR, nie als Handbild.

**Filme:** first-start-Framing auf Vollbild-Fokusblöcke korrigieren (F10); Causality-Caption-Position für den Plot-Film neu verhandeln (F11); die unbeantwortete Interviewfrage entweder beantworten oder den Schnitt kenntlich machen (F11). Intro-Karten-Länge als bewusste Ausnahme dokumentieren oder an reading_frames angleichen (F12).

**Auslöser/Gates:** Die Lücke F1 schließen, ohne die Advisory-Philosophie zu brechen: eine Decide-Logik für Film-Pfade (web/, Capability-Web, i18n/, demo_video-Pakete/-Manifest, video/-Renderer) analog zu screenshots_decide.py, die eine beratende PR mit neu gerendertem Film plus Review-Sheets als angehängtem Artefakt öffnet; mindestens eine dokumentierte Re-Record-Regel in docs/demos/README.md und CONTRIBUTING.md. ffmpeg versionieren: Mindestversion prüfen und im Runbook festschreiben oder in eine gepinnte Umgebung überführen (siehe Methoden-Befund Videos oben). Review-Sheets wie in der Spec versprochen pro Rezept ersetzen und den letzten Lauf verlinkbar machen (F16).

**Ordnung:** CODEOWNERS für assets/ und docs/demos/ ergänzen (F18); Guide-Captions in einen gepinnten Test oder in die PR-Prüfung aufnehmen (F19); Drift-Stellen einzeln berichtigen — Remotion-Version, Biome-Schema (F13); SCREENSHOT-COMPARISON.md auf den lebenden side_by_side.py zeigen oder bis zur Wiederbelebung als suspendiert markieren (F14); .agents/skills/remotion als Nicht-Repo-Methode kennzeichnen oder die geplante recording-demo-videos-Skill aus den Specs endlich schreiben bzw. die Spec-Stages superseden (F15); Stitch-Freshness als Datumszeile im README ohne Gate führen (F20).

**Greenfield-Reihenfolge, falls Tor 1 je kippt:** 1) Erzeugung deaktivieren (just-Kommandos und Workflows stoppen, committete Assets bleiben lesbar), 2) Verbraucher umstellen (README, Guide, Demo-Seite, Index, Social-OG), 3) ersetzen und erst dann löschen (Skripte, Manifeste, Workflows, Binärdateien; betroffene Specs superseden statt editieren). Die Marken-Pipeline bleibt außen vor.

## Offene Owner-Entscheidungen

1. Tor 1: Empfehlung *behalten und härten* annehmen oder Greenfield anordnen (mit Reihenfolge oben).
2. Tor 2: Zielprozess wie oben freigeben, kürzen oder verwerfen.
3. F1-Auslöser: beratende Film-PR analog zum Screenshot-Workflow bauen oder bewusst bei manueller Regel belassen.
4. Social-OG: Markenbild behalten oder Produkt-Claim aufnehmen (F21).