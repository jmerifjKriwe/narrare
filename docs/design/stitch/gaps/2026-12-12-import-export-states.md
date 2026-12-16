# Import and export — audit of the two existing drafts against contract 2.5's minimal surfaces (D6); checkpoint closed 2026-12-16, correction round drawn

> **Status:** living document, opened 2026-12-16 with the audit of the two
> existing drafts for contract 2.5 (interchange), Task 0 of the
> [2.5 plan](../../../superpowers/plans/2026-12-12-phase2-25-interchange-plan.md),
> and closed the same day by the correction round below.
> **Checkpoint closed 2026-12-16 (owner decisions A–C, via lead).** A:
> Stitch correction round draws the door report state (not the 2.4
> port-build precedent). B: Stitch round draws the door error line
> (quick-menu Panel 4 reference only, not transferred as-is).
> C: export busy + DOCX row folded into the same round. Two new light
> screens were generated 2026-12-16 in the narrare project
> (`15314899202287259920`, Literary Modernism design system) and archived
> additively — the existing drafts are unchanged:
> [`shelf-import-door-states`](../screens/io/shelf-import-door-states.html)
> (screen `c5fc46c73c424254b44c6a09b733065c`, title „Zustands-Referenz:
> Import-Tür im Bücherregal — Narrare"; first generated as
> `083bd7d4c702418d9cc84744bc6de49b`, then Panel D corrected via
> `edit_screens` the same day — the corrected screen is authoritative,
> archive file name unchanged) under `screens/io/`, and
> [`shelf-quick-menu-export-formats`](../screens/library/shelf-quick-menu-export-formats.html)
> (screen `4fa476beb9c64782a0221e9959330829`, title „Zustands-Referenz:
> Schnellmenü Export mit Formatwahl — Narrare") under `screens/library/`
> (file names are descriptive slugs following the archive convention —
> cf. `shelf-quick-menu` — not literal title slugs; previews are the
> generated screenshots as WebP q82; dark faces ride the token ladder per
> [README](../README.md)). Rows 1–5 verdict against these faces; the
> states clause of `ROADMAP.md:218` is discharged in the same change, its
> audio-dictation clause stays with Wave 3.6 (row 12). Nothing is
> hand-edited in any draft ([README](../README.md) design-authority
> rules; Stitch is the sole design authority). This file is the only
> record of the audit.
> This is the single English list of the audit, in the format of the
> free-chat and 2.4 ledgers
> ([`2026-12-11-free-chat.md`](2026-12-11-free-chat.md),
> [`2026-12-12-editing-versions-comments.md`](2026-12-12-editing-versions-comments.md)):
> the D6 elements each draft already carries, the required elements it does
> not carry, and the drawn studio extras 2.5 drops as Phase 3 items.
>
> **Authority:** the [2.5 design](../../../superpowers/specs/2026-12-12-phase2-25-interchange-design.md)
> decision D6 (minimal surface: enable the shelf's existing disabled import
> door, `ShelfPage.tsx:277-285`; export format choices in the shelf quick
> menu; full import studio stays Phase 3), D7 (named losses in the rendered
> import report) and Affected surfaces (stable error code + catalog sentence
> per failure class). Audited drafts: the originals
> [`manuscript-lore-import`](../screens/io/manuscript-lore-import.html) and
> [`export-typesetting`](../screens/production/export-typesetting.html), plus the correction round's
> [`shelf-import-door-states`](../screens/io/shelf-import-door-states.html) and
> [`shelf-quick-menu-export-formats`](../screens/library/shelf-quick-menu-export-formats.html).
> Line numbers below are the drafts' as archived. The German draft copy is
> not judged: wording lands in the en/de/fr catalogs at port time.

## Why this ledger exists

Contract 2.5 ships the minimal reachable surface, not the studios the
drafts draw: a file pick at the shelf door whose report (including named
loss lines) and error line render there, and format choices in the existing
export menu (D6). Task 0 audits both drafts against exactly those faces
before Tasks 1–2 touch surface code. The verdict vocabulary follows the
2.4 ledger: *carries* (geometry present, port as drawn), *partial*
(geometry present, vocabulary or scope corrected at port), *missing* (no
drawn element; rows 3–4 were missing at audit and are carried by the
correction-round screens since 2026-12-16).

## Audited elements — what D6 requires and what the drafts carry

| Nr | D6 element | Drawn | Verdict | Port home |
|---|---|---|---|---|
| 1 | Import door, idle — file pick with format hint | Dropzone card „Dateien hier ablegen" (`manuscript-lore-import.html:38-62`; heading `:47`, „Dateisystem durchsuchen" button `:50`, format chips `:54-59`); door-scoped face since 2026-12-16: `shelf-import-door-states.html` Panel A (`:177-209`; dropzone card `:193-209`, heading `:197`, browse button `:199`, chips `:202-204`) | carries — Panel A is the door face (active door row + narrow card, format detected server-side, chips name only); the studio dropzone remains the geometry reference. Required but undrawn: the D8 catalog hint „zip the .scriv folder first" (de/en/fr) has no drawn home at the door — the port owes it; no new geometry owed, it rides the idle card's hint line | Task 2 (hint: Task 6) |
| 2 | Import door, uploading + busy | Studio draft drew completion only (`manuscript-lore-import.html:107-134`, „Geparst" `:122`, `100%` `:129`); mid-upload face since 2026-12-16: `shelf-import-door-states.html` Panel B (`:210-245`; file card `:226-245`, percent `42 %` `:236`, status line `:239`, „Abbrechen" `:241`) | carries (busy geometry) — Panel B draws the busy state (dimmed door row, file card with bar, status). Port scope per D5 (synchronous import): the busy geometry ports; „Abbrechen" ports only as a client-side abort of the still-running byte upload — once transfer finishes it disappears and never promises to cancel a begun import, which runs server-side to completion; the percent is honest only during byte transfer, the processing phase shows status text without a percentage | Task 2 |
| 3 | Import door, report with loss lines | Studio draft: no report region — pre-import preview (`manuscript-lore-import.html:150-340`, „Vorschau" `:163`, primary action `:355`), only loss-adjacent copy the „verlustfrei" sentence (`:345`); report face since 2026-12-16 (owner decision A, Stitch round): `shelf-import-door-states.html` Panel C (`:246-282`; report card `:262-281`, heading `:264`, loss lines `:269` and `:273`, „Zum Buch" `:278`) | carries (correction round) — Panel C is the rendered ImportReport home for named loss lines; the studio preview and its „verlustfrei" copy stay dropped (exclusions) and must not port | Task 2 |
| 4 | Import door, error line | Studio draft: no failure face (body keyword pass finds only Tailwind token names, `manuscript-lore-import.html:4`); error face since 2026-12-16 (owner decision B, Stitch round; quick-menu Panel 4 `shelf-quick-menu.html:540-601` was prompt reference only), Panel D corrected same day via `edit_screens` (screen `c5fc46c73c424254b44c6a09b733065c`): `shelf-import-door-states.html` Panel D (`:283-301`; error card `:299-300` — sentence wraps fully, no truncate, retry stacked below the sentence at `:300`) | carries (correction round, corrected Fassung) — Panel D draws the door's failure line with the full sentence and stacked retry, no modal; per failure class the port renders its stable error code's catalog sentence in this geometry | Task 2 |
| 5 | Export menu, format choices | Studio draft: tabs + target rows (`export-typesetting.html:54-65`, `:479-530`; no DOCX row; quick-menu draft single „Exportieren" row `shelf-quick-menu.html:346`); menu face since 2026-12-16 (owner decision C, same round): `shelf-quick-menu-export-formats.html` Panel A (`:260-362`; popover `:303-360`, format list `:318-348` — ZIP `:323`, DOCX `:330`, EPUB `:337`, PDF `:344`) and Panel B busy (`:363-436`; popover `:406-434`, dimmed busy row `:418-419`) | carries — Panel A draws the expanded format choice incl. the DOCX row in the popover; Panel B draws the quiet busy state with the menu open; studio tabs/targets remain reference only, ARC remains dropped (exclusions) | Task 1 |

## Dropped elements — drawn, deliberately not built in 2.5, with their triggers

Studio extras stay Phase 3 (D6 option (a) over (b)). Rows here carry no
issue; this ledger is their home until the trigger fires.

| Nr | Element | Drawn | 2.5 instead | Trigger |
|---|---|---|---|---|
| 6 | Parsing-profile presets (Scrivener / Word auto-split / World Anvil–Notion) | „Spezialisierte Parsing-Profile" (`manuscript-lore-import.html:63-106`) | format detected server-side at the one door (D6); Scrivener arrives as zipped `.scriv` through the same dispatch (plan Task 6) | the Phase 3 import-studio wave |
| 7 | KI ontology preview: extracted places/characters, „100% Match" | (`:150-218`) | nothing — the door imports; it does not analyse on stage | the Phase 3 import-studio wave (INDEX import-studio scope) |
| 8 | Causality-conflict detection with auto-harmonize toggle and merge recommendation | (`:219-252`) | nothing — conflicts surface in the workspace/knowledge faces, not at import | the Phase 3 import-studio wave |
| 9 | Chapter-mapping selection (chapters/scenes checklist, „Alle abwählen") | (`:253-340`) | nothing — the whole file imports; selection is studio behaviour | the Phase 3 import-studio wave |
| 10 | Book-spine mini preview and „verlustfrei" vault note | (`:135-147`, `:345`) | nothing; the note's claim is dropped with row 3's verdict | the Phase 3 import-studio wave |
| 11 | Typesetting studio: trim size, margins, typography, microtypography, spread preview, preflight audit, spine calculator, ARC watermark target | (`export-typesetting.html:66-530` excluding the rows of Nr 5) | nothing — PDF export is bytes from the kernel, no studio UI (plan Task 5: stylesheet variables are the studio's future input) | Wave 3.7 production harmonization (ROADMAP design debt, Production row) |
| 12 | Audio dictation verdict | separate draft `audio-dictation-voice-to-lore` (not audited here) | undecided — ROADMAP.md:218's first clause („A verdict on audio dictation") stays open regardless of this audit | Wave 3.6 and the one open decision named there |
| 13 | „Normseite" target-mode tab | (`export-typesetting.html:54-65`, tab at `:62-63`) | nothing — the export menu offers ZIP/DOCX/EPUB/PDF only (row 5) | the Phase 3 typesetting-studio wave (Wave 3.7 production) |

## Checkpoint — decided and closed 2026-12-16

Owner decisions (via lead, 2026-12-16), implemented as two new Stitch
generations in project `15314899202287259920` with the Literary Modernism
design system, light mode only (dark faces ride the shell's token ladder;
README rule). No existing screen was edited or hand-edited; the archived
originals are unchanged and the new screens are additional state faces:

- **A (row 3):** correction round draws the report state —
  `shelf-import-door-states` Panel C (above). The 2.4 port-build precedent
  was explicitly not used.
- **B (row 4):** correction round draws the error line for the door —
  Panel D (above). `shelf-quick-menu` Panel 4 (`:540-601`) served as
  prompt reference only; Panel D was then corrected via `edit_screens`
  (sentence wraps in full, retry stacked — fix round 1, 2026-12-16).
- **C (rows 2 and 5):** busy mid-upload (door Panel B) and the DOCX row +
  export busy (export screen Panels A–B) folded into the same round.

Consequence: `ROADMAP.md:218`'s states clause is discharged in the change
that lands this round; the audio-dictation clause (row 12) and its
Wave 3.6 trigger are untouched. Tasks 1–2 build on rows 1–5 as verdicted
here.