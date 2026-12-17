# Stitch design drafts — narrare

The design exploration for the Narrare shell, exported from the Stitch project
`narrare` (`projects/15314899202287259920`) on 2026-11-11. It is the design
record of a proposal, not a decision and not a specification: the implemented UI
lives in `app/` and `web/`, and where this folder and the
[frontend design](../../superpowers/specs/2026-10-22-frontend-design.md) disagree,
the specification and the
[architecture design](../../superpowers/specs/2026-10-21-narrare-v2-architecture-design.md)
decide.

## How to read it

Each screen is a pair in `screens/<area>/`:

- `<name>.webp` — the rendered draft, WebP quality 82, at its native export size.
  Opens offline and in the browser. The 2026-11-14 harmonized drafts supersede
  the 2026-11-13 first drafts; git history keeps the earlier versions.
  The 2026-11-15 settings and prompt-override redesign supersedes the earlier
  `settings-ai-rules` and `ai-prompts-overrides` drafts, which depicted fictional
  models and an eight-module prompt cascade; git history keeps them.
  The 2026-11-16 W4 round supersedes the chapter-centric base `workspace` draft
  with `workspace-scene-centric` (the scene-centric authority, with states and
  book settings), `zen-focus` with `zen-focus-2` (sepia cut, decision D18), and
  the chrome parts of `integrated-suite` with `chrome-rail-topbar` (the suite
  stays reference for the dock). Light drafts win; the dark faces ride the
  shell's token ladder. The round's checkpoint decisions and the wave's gap
  ledger: [`gaps/2026-11-16-w4.md`](gaps/2026-11-16-w4.md).
  The 2026-11-24 entity-interview round supersedes the `entity-genesis-ai-dialog`
  draft — it drew the interview on the writing workspace, with a completion
  percentage and a chat persona — with `entity-interview`, its states reference
  and `entity-create-dialog`, each light and dark; git history keeps it. The
  brief with the round's screen records:
  `docs/superpowers/specs/2026-11-24-entity-interview-stitch-brief.md`.
  The 2026-12-03 formatting round adds the formatting control's drafts — the
  selection-floating toolbar, its states reference, the prose faces and the
  ghost preview, each light and dark; `workspace-scene-centric` (plus dark) and
  `workspace-states` remain the workspace's own authority. The round's
  checkpoint decisions and the wave's gap ledger:
  [`gaps/2026-12-03-formatting-wave.md`](gaps/2026-12-03-formatting-wave.md).
  The 2026-12-07 connection round — the wizard's fifth step,
  `/setup/connection`, nine faces each light and dark — remains on the Design
  Chamber canvas; its record and gap ledger:
  [`gaps/2026-12-07-connection-setup.md`](gaps/2026-12-07-connection-setup.md).
  The 2026-12-11 free-chat round supersedes the AI-dock faces of the older dock
  drafts — `workspace-ai-dock`, `knowledge-ai-dock` and `integrated-suite` drew
  the dock with an invented persona («ARIA», «Narrare Muse 4.5»), model badges,
  completion percentages and «verifiziert» marks — with `writing-chat-dock`,
  `writing-chat-dock-states` and `writing-chat-prose-sink-states`, each light and
  dark; git history keeps them. The assistant carries the owner-set name
  Narratrix (2026-12-11). The round's checkpoint decisions and gap ledger:
  [`gaps/2026-12-11-free-chat.md`](gaps/2026-12-11-free-chat.md).
  The 2026-12-16 notes round adds the global scratchpad draft — `scratchpad`,
  each light and dark (`screens/notes/`): a novel-free home for thoughts
  (list, type/tag filters, Markdown editor with Write/Preview toggle). The
  draft's invented top-bar badge is not part of the production shell (screens
  `3632fb91781946fdba3517c78fc7c06b` light, `4aaef4ee1a7c43bb8a9694f73a468f0c`
  dark, after the type-select clip fix; owner checkpoint outstanding). Spec:
  [`2026-12-12-notes-scratchpad-design.md`](../../superpowers/specs/2026-12-12-notes-scratchpad-design.md).
  The 2026-12-16 interchange correction round adds the import door's state
  faces (`shelf-import-door-states`, incl. report with named loss lines and
  the error line) and the export menu's format choices
  (`shelf-quick-menu-export-formats`, incl. DOCX and busy), light only; the
  audit ledger: [`gaps/2026-12-12-import-export-states.md`](gaps/2026-12-12-import-export-states.md).
  The 2026-11-14 `cover-system` sheet is a clarification of the cover object, not
  a screen template: Stitch offers it only as a downscaled export (412×1600 of a
  2560×9934 desktop canvas), so its preview is a thumbnail and the HTML is the
  authoritative detail. Lyrik is deliberately left out of the genre matrix and
  falls to the neutral fallback.
- `<name>.html` — the generated source, as Stitch produced it. It loads Tailwind
  and Google Fonts from CDNs, so it needs a network connection to render; the
  preview is the offline view. The source is the editable form: change it in
  Stitch and re-export, or copy structures out of it — never edit it here.

Visual comparison against the drafts needs a populated instance: see
[`SCREENSHOT-COMPARISON.md`](SCREENSHOT-COMPARISON.md).

The design system behind every screen is in [`DESIGN.md`](DESIGN.md)
(`Literary Modernism`: EB Garamond for prose, Plus Jakarta Sans for chrome,
parchment and terracotta, light and dark tokens). It is the Stitch design-system
file unchanged — YAML front matter with all tokens, then the rationale — so it
can be uploaded back through Stitch's `upload_design_md` or read by any agent as
plain markdown. Its dark half is completed by [`dark-tokens.md`](dark-tokens.md):
the S0 round's Midnight-Ink values with measured contrasts and the divergences
between its two generated screens.

Documents from the same project are under [`documents/`](documents/):

- [`design-tokens.md`](documents/design-tokens.md) — the token specification:
  palette, typography, spacing, component tokens, light and dark.
- [`screen-architecture.md`](documents/screen-architecture.md) — the functional
  and conceptual screen architecture (backend and AI blueprint).
- [`style-directions.pdf`](documents/style-directions.pdf) — the uploaded style
  directions.
- [`midnight-ink-swatches.html`](documents/midnight-ink-swatches.html) — the S0
  round's dark token reference card (area hues and state colours, with contrast
  figures).
- [`midnight-ink-surface-ladder.html`](documents/midnight-ink-surface-ladder.html)
  — the second S0 card: the dark surface ladder, outline pair, secondary pairs
  and inverse pairs.
- [`parity-audit-shelf.html`](documents/parity-audit-shelf.html) — Stitch's
  own parity audit of the implemented shelf against its draft (26 findings,
  triaged; the real ones fixed in the branch, the artifacts documented in the
  wave's reports).

## Screens

| Area | Screen | Original label (German) | Height |
|---|---|---|---|
| Library and entry | [`shelf`](screens/library/shelf.webp) | Bücherregal | 2474 px |
|  | [`shelf-dark`](screens/library/shelf-dark.webp) | Bücherregal — Midnight Ink (S0, dark) | 2492 px |
|  | [`shelf-empty`](screens/library/shelf-empty.webp) | Bücherregal — Leerstand (G-4) | 2048 px |
|  | [`shelf-states`](screens/library/shelf-states.webp) | Bücherregal — Zustände: laden, Fehler, viele Bücher, langer Titel (G-4) | 2048 px |
|  | [`welcome-onboarding`](screens/library/welcome-onboarding.webp) | Willkommen & Autoren-Onboarding | 2570 px |
|  | [`integrated-suite`](screens/library/integrated-suite.webp) | Narrare — Integrierte Gesamtsuite (Regal, Workspace & KI-Dock) — Chrome-Teile überholt durch `chrome-rail-topbar`, Dock-Teile überholt durch `writing-chat-dock` | 3664 px |
|  | [`welcome-atelier`](screens/library/welcome-atelier.webp) | Willkommen im Atelier (Überarbeitet) | 1600 px |
|  | [`setup-step1-basis-vorlage`](screens/library/setup-step1-basis-vorlage.webp) | Projekt-Setup: Start oder Demo-Vorlage wählen | 1600 px |
|  | [`setup-step2-dramaturgie-struktur`](screens/library/setup-step2-dramaturgie-struktur.webp) | Projekt-Setup: Dramaturgie & Struktur (5 Paradigmen) | 1600 px |
|  | [`setup-step3-ki-regeln-tonalitaet`](screens/library/setup-step3-ki-regeln-tonalitaet.webp) | Projekt-Setup: KI-Partner & Kausalitätsregeln | 1280 px |
|  | [`setup-step4-bereitstellung-start`](screens/library/setup-step4-bereitstellung-start.webp) | Projekt-Setup: Bereitstellung & Start (Überarbeitet) | 1280 px |
|  | [`shelf-filter-open`](screens/library/shelf-filter-open.webp) | Bücherregal — Filter geöffnet | 1546 px |
|  | [`landing-atelier`](screens/library/landing-atelier.webp) | Bücherregal: Dein Atelier | 1600 px |
|  | [`welcome-atelier-dark`](screens/library/welcome-atelier-dark.webp) | Willkommen im Atelier (Midnight Ink Dark Mode) | 1600 px |
|  | [`setup-step1-basis-vorlage-dark`](screens/library/setup-step1-basis-vorlage-dark.webp) | Projekt-Setup: Start oder Demo-Vorlage wählen (Midnight Ink) | 1600 px |
|  | [`landing-atelier-dark`](screens/library/landing-atelier-dark.webp) | Bücherregal: Dein Atelier (Midnight Ink Dark Mode) | 1600 px |
|  | [`setup-states-reference`](screens/library/setup-states-reference.webp) | Zustands-Referenz: Projekt-Setup (Korrigiert) | 1280 px |
|  | [`cover-system`](screens/library/cover-system.webp) | Prozedurales Buchcover-System (Spezifikation) | 1600 px |
|  | [`new-book-dialog`](screens/library/new-book-dialog.webp) | Neues Buch anlegen — Der schnelle Weg (Dialog) | 1280 px |
|  | [`shelf-quick-menu`](screens/library/shelf-quick-menu.webp) | Zustands-Referenz: Schnellmenü im Bücherregal | 2672 px |
|  | [`shelf-quick-menu-export-formats`](screens/library/shelf-quick-menu-export-formats.webp) | Zustands-Referenz: Schnellmenü Export mit Formatwahl — Narrare | 2420 px |
|  | [`shelf-hero-menu`](screens/library/shelf-hero-menu.webp) | Zustands-Referenz: Schnellmenü der Hero-Karte | 3128 px |
| Writing | [`workspace`](screens/writing/workspace.webp) | Schreib-Workspace (kapitelzentrierte Basis — überholt durch `workspace-scene-centric`) | 3434 px |
|  | [`workspace-ai-dock`](screens/writing/workspace-ai-dock.webp) | Schreib-Workspace & KI-Dock (überholt durch `writing-chat-dock`) | 4410 px |
|  | [`workspace-lore-dock`](screens/writing/workspace-lore-dock.webp) | Schreib-Workspace & Lore-Dock (Kausalitäts-Konflikt gelöst) | 4104 px |
|  | [`workspace-continued-manuscript`](screens/writing/workspace-continued-manuscript.webp) | Schreib-Workspace — Manuskript fortgeführt | 5154 px |
|  | [`workspace-aria-dialogue`](screens/writing/workspace-aria-dialogue.webp) | Schreib-Workspace — ARIAs Dialogreaktion eingefügt | 5814 px |
|  | [`workspace-chapter-2-nevada-echoes`](screens/writing/workspace-chapter-2-nevada-echoes.webp) | Schreib-Workspace (Kapitel 2, Szene 2: Nevada Echoes) | 3600 px |
|  | [`zen-focus`](screens/writing/zen-focus.webp) | Zen-Fokus & Atmosphärischer Schreibmodus (überholt durch `zen-focus-2`) | 2648 px |
|  | [`workspace-scene-centric`](screens/writing/workspace-scene-centric.webp) | Schreib-Workspace — szenenzentriert, maßgeblich W4 | 2048 px |
|  | [`workspace-scene-centric-dark`](screens/writing/workspace-scene-centric-dark.webp) | Schreib-Workspace — szenenzentriert (Midnight Ink, maßgeblich W4) | 2048 px |
|  | [`workspace-states`](screens/writing/workspace-states.webp) | Zustands-Referenz Schreib-Workspace (Korrektur 2026-11-16: 10 Kacheln inkl. „Fortsetzung fehlgeschlagen") | 4076 px |
|  | [`workspace-book-settings`](screens/writing/workspace-book-settings.webp) | Buch-Einstellungen, Modal | 2048 px |
|  | [`zen-focus-2`](screens/writing/zen-focus-2.webp) | Zen-Fokus V2, ohne Sepia | 2048 px |
|  | [`zen-focus-2-dark`](screens/writing/zen-focus-2-dark.webp) | Zen-Fokus V2 (Midnight Ink, ohne Sepia) | 2540 px |
|  | [`a-floating-light`](screens/writing/a-floating-light.webp) | Schreib-Workspace — Auswahl-Leiste (Kursiv & Fett) — Narrare, maßgeblich Formatierungswelle | 2048 px |
|  | [`a-floating-dark`](screens/writing/a-floating-dark.webp) | Schreib-Workspace — Auswahl-Leiste (Kursiv & Fett, Midnight Ink) — Narrare, maßgeblich Formatierungswelle | 2048 px |
|  | [`states-light`](screens/writing/states-light.webp) | Formatierung — Zustände (Narrare), maßgeblich Formatierungswelle | 2162 px |
|  | [`states-dark`](screens/writing/states-dark.webp) | Formatierung — Zustände (Midnight Ink) — Narrare, maßgeblich Formatierungswelle | 2604 px |
|  | [`faces-light`](screens/writing/faces-light.webp) | Kursiv und Fett — die Text-Gesichter (Schriftmuster) — Narrare, maßgeblich Formatierungswelle | 2844 px |
|  | [`faces-dark`](screens/writing/faces-dark.webp) | Kursiv und Fett — die Text-Gesichter (Midnight Ink) — Narrare, maßgeblich Formatierungswelle | 2508 px |
|  | [`ghost-light`](screens/writing/ghost-light.webp) | Vorschau mit Betonung — Narrare, maßgeblich Formatierungswelle | 2048 px |
|  | [`ghost-dark`](screens/writing/ghost-dark.webp) | Vorschau mit Betonung (Midnight Ink) — Narrare, maßgeblich Formatierungswelle | 2048 px |
|  | [`writing-statistics`](screens/writing/writing-statistics.webp) | Schreibstatistik — Datenansicht (30 Tage, Ziellinie, Buchtabelle), maßgeblich Statistikwelle | 2048 px |
|  | [`writing-statistics-empty`](screens/writing/writing-statistics-empty.webp) | Schreibstatistik — Leerzustand | 2048 px |
|  | [`writing-statistics-book`](screens/writing/writing-statistics-book.webp) | Schreibstatistik — ein Buch gewählt | 2048 px |
|  | [`writing-statistics-phone`](screens/writing/writing-statistics-phone.webp) | Schreibstatistik — Handybreite 390 px, 365 Tage | 2272 px |
|  | [`writing-statistics-dark`](screens/writing/writing-statistics-dark.webp) | Schreibstatistik — Datenansicht (Midnight Ink) | 2048 px |
|  | [`writing-statistics-empty-dark`](screens/writing/writing-statistics-empty-dark.webp) | Schreibstatistik — Leerzustand (Midnight Ink) | 2048 px |
|  | [`writing-statistics-book-dark`](screens/writing/writing-statistics-book-dark.webp) | Schreibstatistik — ein Buch gewählt (Midnight Ink) | 2048 px |
|  | [`writing-statistics-phone-dark`](screens/writing/writing-statistics-phone-dark.webp) | Schreibstatistik — Handybreite 390 px, 365 Tage (Midnight Ink) | 2272 px |
|  | [`workspace-proposals`](screens/writing/workspace-proposals.webp) | Schreib-Workspace — Rewrite & Proposals — Narrare | 2048 px |
|  | [`workspace-proposals-states`](screens/writing/workspace-proposals-states.webp) | Zustände: Proposals (Stale & Empty) — Narrare | 2048 px |
|  | [`workspace-proposals-dark`](screens/writing/workspace-proposals-dark.webp) | Schreib-Workspace — Rewrite & Proposals (Midnight Ink) — Narrare | 2048 px |
|  | [`workspace-proposals-states-dark`](screens/writing/workspace-proposals-states-dark.webp) | Zustände: Proposals (Stale & Empty, Midnight Ink) — Narrare | 2048 px |

|  | [`writing-chat-dock`](screens/writing/writing-chat-dock.webp) | Schreib-Workspace — Narratrix-Dock mit Quellen — Narrare, maßgeblich Free-Chat-Runde 2026-12-11 | 2048 px |
|  | [`writing-chat-dock-dark`](screens/writing/writing-chat-dock-dark.webp) | Schreib-Workspace — Narratrix-Dock mit Quellen (Midnight Ink) — Narrare, maßgeblich Free-Chat-Runde 2026-12-11 | 2048 px |
|  | [`writing-chat-dock-states`](screens/writing/writing-chat-dock-states.webp) | Zustandsübersicht: KI-Chat-Assistent „Narratrix“ — Narrare, maßgeblich Free-Chat-Runde 2026-12-11 | 11354 px |
|  | [`writing-chat-dock-states-dark`](screens/writing/writing-chat-dock-states-dark.webp) | Zustandsübersicht: KI-Chat-Assistent „Narratrix“ (Midnight Ink) — Narrare, maßgeblich Free-Chat-Runde 2026-12-11 | 11354 px |
|  | [`writing-chat-prose-sink-states`](screens/writing/writing-chat-prose-sink-states.webp) | Zustandsübersicht: Prosenken — Textübernahme aus Narratrix — Narrare, maßgeblich Free-Chat-Runde 2026-12-11 | 5210 px |
|  | [`writing-chat-prose-sink-states-dark`](screens/writing/writing-chat-prose-sink-states-dark.webp) | Zustandsübersicht: Prosenken — Textübernahme aus Narratrix (Midnight Ink) — Narrare, maßgeblich Free-Chat-Runde 2026-12-11 | 5210 px |
| Editing and revision | [`editorial-comments`](screens/editing/editorial-comments.webp) | Lektorats- & Kommentar-Workspace | 3878 px |
|  | [`revision-history`](screens/editing/revision-history.webp) | Revisions- & Diff-Historie (Time-Machine) | 4038 px |
| Knowledge and lore | [`knowledge-ai-dock`](screens/knowledge/knowledge-ai-dock.webp) | Knowledge- & KI-Dock (KI-Dock-Teile überholt durch `writing-chat-dock`) | 3172 px |
|  | [`lore-graph`](screens/knowledge/lore-graph.webp) | Großansicht Entitäten- & Lore-Graph | 2232 px |
|  | [`lore-graph-2`](screens/knowledge/lore-graph-2.webp) | Großansicht Entitäten- & Lore-Graph — Atelier Narrare (harmonisiert) | 2048 px |
|  | [`lore-graph-causality-harmonized`](screens/knowledge/lore-graph-causality-harmonized.webp) | Großansicht Entitäten- & Lore-Graph (Kausal harmonisiert) | 2252 px |
|  | [`lore-graph-aria-sluice-event`](screens/knowledge/lore-graph-aria-sluice-event.webp) | Großansicht Entitäten- & Lore-Graph (ARIAs Schleusen-Ereignis) | 2628 px |
|  | [`character-setting-dossiers`](screens/knowledge/character-setting-dossiers.webp) | Figuren- & Schauplatz-Dossiers | 4150 px |
|  | [`dossiers-2`](screens/knowledge/dossiers-2.webp) | Figuren- & Schauplatz-Dossiers — Narrare (harmonisiert) | 2214 px |
|  | [`dossier-research-station-7-aria`](screens/knowledge/dossier-research-station-7-aria.webp) | Dossier: Forschungsstation 7 & ARIA | 4848 px |
|  | [`worldbuilding-atlas`](screens/knowledge/worldbuilding-atlas.webp) | Weltenbau- & Geografie-Atlas | 2940 px |
|  | [`worldbuilding-atlas-dark`](screens/knowledge/worldbuilding-atlas-dark.webp) | Weltenbau- & Geografie-Atlas (Dark Mode) | 3068 px |
|  | [`entity-genesis-ai-dialog`](screens/knowledge/entity-genesis-ai-dialog.webp) | Entitäten-Genesis im KI-Dialog (überholt durch `entity-interview`) | 2496 px |
|  | [`entity-interview`](screens/knowledge/entity-interview.webp) | Kausales Wissensnetzwerk — Neue Entität (Interview), maßgeblich W9 | 3270 px |
|  | [`entity-interview-dark`](screens/knowledge/entity-interview-dark.webp) | Kausales Wissensnetzwerk — Neue Entität (Interview, Midnight Ink, maßgeblich W9) | 3336 px |
|  | [`entity-interview-states`](screens/knowledge/entity-interview-states.webp) | Zustands-Referenz: Entität-Interview | 6150 px |
|  | [`entity-interview-states-dark`](screens/knowledge/entity-interview-states-dark.webp) | Zustands-Referenz: Entität-Interview (Midnight Ink) | 6202 px |
|  | [`entity-create-dialog`](screens/knowledge/entity-create-dialog.webp) | Dialog-Referenz: Neue Entität anlegen | 3070 px |
|  | [`entity-create-dialog-dark`](screens/knowledge/entity-create-dialog-dark.webp) | Dialog-Referenz: Neue Entität anlegen (Midnight Ink) | 3082 px |
|  | [`sources-research-archive`](screens/knowledge/sources-research-archive.webp) | Quellen-, Recherche- & Fakten-Archiv | 2740 px |
|  | [`sources-archive-2`](screens/knowledge/sources-archive-2.webp) | Quellen-, Recherche- & Fakten-Archiv — Narrare (harmonisiert) | 2832 px |
| Planning and structure | [`three-act-storyboard`](screens/planning/three-act-storyboard.webp) | 3-Akt-Storyboard & Szenen-Struktur - Dead Signal | 3900 px |
|  | [`chronology-timeline`](screens/planning/chronology-timeline.webp) | Chronologie- & Timeline-Ansicht - Dead Signal | 3062 px |
|  | [`causality-matrix-plot-twist`](screens/planning/causality-matrix-plot-twist.webp) | Kausalitäts-Matrix & Plot-Twist-Simulator | 3024 px |
| Analysis and feedback | [`beta-reader-analysis`](screens/analysis/beta-reader-analysis.webp) | Beta-Reader & Literarische Analyse-Suite | 3596 px |
|  | [`subtext-scene-analysis`](screens/analysis/subtext-scene-analysis.webp) | Subtext- & Szenen-Sezierer | 4100 px |
|  | [`dialogue-voice-lab`](screens/analysis/dialogue-voice-lab.webp) | Dialog-Stimm-Labor & Figuren-Simulator | 3614 px |
|  | [`writing-analytics`](screens/analysis/writing-analytics.webp) | Autoren-Produktivität & Schreib-Analytik | 4072 px |
| Production and publishing | [`export-typesetting`](screens/production/export-typesetting.webp) | Export- & Buchsatz-Studio (Print & ePub) | 2122 px |
|  | [`cover-blurb-marketing`](screens/production/cover-blurb-marketing.webp) | Cover-, Klappentext- & Marketing-Studio | 3428 px |
|  | [`expose-pitch`](screens/production/expose-pitch.webp) | Exposé- & Pitch-Studio | 5120 px |
|  | [`series-architecture`](screens/production/series-architecture.webp) | Serien- & Mehrbänder-Architektur | 3224 px |
|  | [`series-architecture-dark`](screens/production/series-architecture-dark.webp) | Serien- & Mehrbänder-Architektur (Dark Mode) | 3340 px |
|  | [`agency-submission-manager`](screens/production/agency-submission-manager.webp) | Agentur-, Verlags- & Einreichungs-Manager | 3698 px |
| Import and capture | [`manuscript-lore-import`](screens/io/manuscript-lore-import.webp) | Manuskript- & Lore-Import Studio | 2048 px |
|  | [`shelf-import-door-states`](screens/io/shelf-import-door-states.webp) | Zustands-Referenz: Import-Tür im Bücherregal — Narrare | 3516 px |
|  | [`audio-dictation-voice-to-lore`](screens/io/audio-dictation-voice-to-lore.webp) | Audio- & Diktat-Studio (Voice-to-Lore) | 2988 px |
| Shell and settings | [`command-palette`](screens/shell/command-palette.webp) | Befehlspalette & Universalsuche (⌘K) | 2048 px |
|  | [`settings-ai-rules`](screens/shell/settings-ai-rules.webp) | Atelier-Einstellungen (Neuentwurf 2026-11-15) | 2048 px |
|  | [`settings-allgemein-2`](screens/shell/settings-allgemein-2.html) | Atelier-Einstellungen — Allgemein, Profil & Stimmprofil (Hub-Chrome; W7-Split 2026-11-21; Stimmprofil-Fassung owner-approved 2026-12-15 — nur HTML, keine Webp) | — |
|  | [`settings-ai-rules-2`](screens/shell/settings-ai-rules-2.html) | KI-Regeln & Modell-Architektur (W7-Split 2026-11-21; Hub-Chrome + Ausgabe-Profile 2026-11-22 — nur HTML, keine Webp) | — |
|  | [`ai-prompts-overrides`](screens/shell/ai-prompts-overrides.webp) | KI-Prompts anpassen (Neuentwurf 2026-11-15; Hub-Chrome-Runde 2026-11-22 ersetzt das HTML — Webp zeigt den Stand 2026-11-15) | 2048 px |
|  | [`settings-ai-rules-dark`](screens/shell/settings-ai-rules-dark.webp) | Atelier-Einstellungen — Midnight Ink (2026-11-15) | 2048 px |
|  | [`ai-prompts-overrides-dark`](screens/shell/ai-prompts-overrides-dark.webp) | KI-Prompts anpassen — Midnight Ink (2026-11-15) | 2048 px |
|  | [`settings-states-reference`](screens/shell/settings-states-reference.webp) | Zustands-Referenz: Atelier-Einstellungen (2026-11-15) | 6040 px |
|  | [`ai-prompts-states-reference`](screens/shell/ai-prompts-states-reference.webp) | Zustands-Referenz: KI-Prompts anpassen (2026-11-15; Hub-Chrome-Runde 2026-11-22 ersetzt das HTML — Webp zeigt den Stand 2026-11-15) | 5094 px |
|  | [`help-center`](screens/shell/help-center.webp) | Hilfe-Zentrum & Kontext-Handbuch | 2144 px |
|  | [`chrome-rail-topbar`](screens/shell/chrome-rail-topbar.webp) | App-weite Chrome: Rail + Topbar, inkl. Sprach-Varianten A/B — entschieden: A (Korrektur 2026-11-16: ehrliche Autosave-Sublabels) | 4794 px |
|  | [`chrome-rail-topbar-dark`](screens/shell/chrome-rail-topbar-dark.webp) | App-weite Chrome: Rail + Topbar (Midnight Ink; Korrektur 2026-11-16: ehrliche Autosave-Sublabels) | 4590 px |
| Mobile | [`pocket-quick-capture`](screens/mobile/pocket-quick-capture.webp) | Narrare Pocket — Unterwegs-Studio & Quick Capture | 3238 px |
| Notes | [`scratchpad`](screens/notes/scratchpad.webp) | Notes — globaler Scratchpad außerhalb jedes Romans (Runde 2026-12-16) | 2048 px |
|  | [`scratchpad-dark`](screens/notes/scratchpad-dark.webp) | Notes — Midnight Ink (Runde 2026-12-16) | 2048 px |

The Stitch screens above are design evidence, not product captures: they record
the proposal the shell was drawn from, and the running application is the
authority for its behaviour. Captures of the running application are in the
[screenshot collection](../../screenshots/README.md).

## Refreshing the archive

The Stitch MCP exposes the export directly: `list_screens` with
`projectId: 15314899202287259920` returns every screen with the resource names of
its HTML and screenshot, and `download_file` returns their content. The same
project is editable at <https://stitch.withgoogle.com>. Re-export into the folder
that matches the screen's area, keep the file name stable, and update the table
above when a screen is added or renamed.

## Bulk download (context-sparing)

The REST endpoint downloads to a file without routing the payload through an
agent's context window. Use it for archive refreshes and bulk exports; use the
MCP (`download_file`) only when the content is meant to be read.

Auth: `X-Goog-Api-Key` (same key as the MCP; stored in
`~/.config/opencode/opencode.json` under `mcp.servers.google-stitch`).

    export STITCH_API_KEY="…"
    export PROJECT="15314899202287259920"

    # list screens → JSON with downloadUrl per screen
    curl -sS -H "X-Goog-Api-Key: $STITCH_API_KEY" \
      "https://stitch.googleapis.com/v1/projects/$PROJECT/screens" \
      -o /tmp/screens.json

    # HTML (dataString is an escaped string)
    curl -sS -H "X-Goog-Api-Key: $STITCH_API_KEY" \
      "https://stitch.googleapis.com/v1/projects/$PROJECT/files/<FILE>:download" \
      | jq -r .dataString > docs/design/stitch/screens/<area>/<name>.html

    # image (dataString is base64)
    curl -sS -H "X-Goog-Api-Key: $STITCH_API_KEY" \
      "https://stitch.googleapis.com/v1/projects/$PROJECT/files/<FILE>:download" \
      | jq -r .dataString | base64 -d \
      > docs/design/stitch/screens/<area>/<name>.webp

`<FILE>` is the trailing segment of `htmlCode.name` / `screenshot.name`
(e.g. `…/files/6cee41d0b0f94e1b9ceb322b6d993a52`). The endpoint returns
`{dataString}` for HTML and `{dataString, imageMetadata}` for images.

A batch helper is available as `scripts/stitch_download.py` (stdlib only).

## MCP setup (interactive path)

For interactive design work (generate/edit/variants) the MCP is the right tool;
for bulk file downloads use the REST path above.

Server: remote MCP at `https://stitch.googleapis.com/mcp`, auth header
`X-Goog-Api-Key`. Configured user-wide in `~/.config/opencode/opencode.json`
(`mcp.servers.google-stitch`); the MCP stays there (not mirrored into the repo's
`opencode.json`). See `MCP-SETUP.md` for details. Project ID for narrare:
`15314899202287259920`.

### Correction rounds and downloads (measured 2026-11-15)

- Screens generated through the API in a session are **API-visible**, so
  `edit_screens` works on them for targeted corrections (it is only the
  owner-exported, session-blind screens that need a fresh
  `generate_screen_from_text`). An edit returns a new screen id; the corrected
  one becomes authoritative.
- The REST `files/<id>:download` returns `{dataString}`: raw HTML for an HTML
  file, base64 for an image (`imageMetadata.mimeType` names the type). The MCP
  `download_file` wraps HTML as `{html}` instead. A freshly generated
  screenshot can return a null `dataString` for a short window — retry the
  download until bytes arrive.
- This box has no `cwebp`/ImageMagick; convert the PNG screenshot to the
  archive's WebP q82 with Pillow (`Image.open(...).convert("RGB").save(dst,
  "WEBP", quality=82)`).
