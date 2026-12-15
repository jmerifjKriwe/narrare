# Editing versions and comments — the 2.4 minimal faces drawn from the existing drafts, and what the drafts draw that this contract drops

> **Status:** living document, opened 2026-12-14 with the audit of the two
> existing editing drafts for contract 2.4 (versions and comments). No new
> Stitch generation and no owner checkpoint round happen in this wave
> (coordinator ruling, 2026-12-14): the existing drafts remain the authority
> for the *geometry* of the minimal faces, and Tasks 2–5 of the
> [2.4 plan](../../../superpowers/plans/2026-12-12-phase2-24-versions-comments-plan.md)
> implement them from it. The archived HTML and previews are unchanged —
> same file names, same names and dimensions in the
> [README](../README.md) index (`:154-155`: `editorial-comments` 3878 px,
> `revision-history` 4038 px). Nothing here is hand-edited in the drafts;
> this ledger is the only record of the audit.
> This is the single English list of the audit: the §6.4 elements each draft
> already carries, the required elements it does not carry (the port owes
> them), and the drawn elements contract 2.4 drops as Phase 3 items with
> their reopening triggers. It follows the free-chat ledger's format
> ([`2026-12-11-free-chat.md`](2026-12-11-free-chat.md)) and its rule: a row
> whose trigger is a later wave, a product or an owner decision records the
> trigger here and carries no issue — the ledger is its home until the
> trigger fires.
>
> **Authority:** the [2.4 design](../../../superpowers/specs/2026-12-12-phase2-24-versions-comments-design.md)
> §2 (non-goals), §6.1–§6.3 (kinds, states, anchor verdicts) and §6.4
> (the information each face must carry); the audited drafts
> [`revision-history`](../screens/editing/revision-history.html) and
> [`editorial-comments`](../screens/editing/editorial-comments.html) under
> [`screens/editing/`](../screens/editing/), indexed in the
> [README](../README.md) at `:154-155`. Line numbers below are the drafts'
> as archived. The 2.4 faces are scene-scoped (design §6.1/§6.4 mount
> contract: reachable in at most one click from the active scene's header
> beside the editor); the drafts draw book-level pages, and the port
> narrows that scope — recorded per row where it bites.

## Why this ledger exists

The two drafts were drawn for the Phase 3 Editing wave: a full
three-pane revision workspace with branches, lore diffs, AI authorship
attribution and a multi-author editorial desk. Contract 2.4 ships only
the minimal faces its E2E legs prove — history list, snapshot, derived
side-by-side diff, whole-version restore; comment list with editorial
and anchor states, jump-to-passage, editor selection action and
decorations (design §6.4) — drawn from these existing drafts; no
checked Stitch round happens this wave (Status ruling above). The audit therefore has three jobs, one per table
below: say what each draft already carries so the port can take the
geometry as-is; say what §6.4 requires that no draft draws, so the port
owes it knowingly instead of discovering it mid-build; and say what the
drafts draw that 2.4 drops, with the trigger that reopens it, so nobody
reintroduces it "because the draft had it". No element is judged by the
draft's German copy: wording lands in the en/de/fr catalogs at port
time (design §3, rule 5), and the drafts' invented figures, persona and
model names follow the free-chat ledger's standing rule — nothing is
invented (rows 22–23 below).

## Audited elements — what §6.4 requires and what the drafts carry

„Drawn" is the archived draft. „Verdict" is the audit's call:
*carries* (geometry and information present, port as drawn),
*partial* (geometry present, semantics or vocabulary corrected at
port), *missing* (no drawn element; the port owes it — no new Stitch
generation this wave, so the port builds it in the drafts' token and
layout language).

| Nr | §6.4 element | Drawn | Verdict | Port home |
|---|---|---|---|---|
| 1 | History list — version identity, time, label | Left pane „Revisionsbaum" (`revision-history.html:110-224`): five nodes newest first (`#REV-885` „Vor 12 Min", `#REV-884` „Heute 12:45", `#REV-881`, `#REV-872` „Gestern 18:20", `#REV-860` „Vor 3 Tagen`), each with an id, a time and a descriptive label line (e.g. `:139-141`, `:201-203`) | partial — list geometry carries; the label lines are summary titles, where §6.1's `label` is the author's optional word on a manual snapshot | Task 2 |
| 2 | History list — kind | No kind vocabulary: nodes carry provenance instead („Muse + Maya" `:143-146`, „Maya Chen" `:186`, „Import aus Scrivener v2" `:220`, „Großes Snapshot" `:207`) | missing — the port renders the §6.1 closed tuple (`manual`, `restore`, `comment-anchor`, `split`, `import-replace`); provenance and word deltas are not kinds. §6.2's list metadata also carries `char_count` (visible in the list, design §11) — the nodes' word-delta chips („+74 W" `:148`, „±0 W" `:166`) are the nearest drawn geometry, a delta rather than the version's own count | Task 2 (vocabulary §6.1) |
| 3 | History list — live flag | „Aktiv" badge on the newest node (`:134-135`) and in the pair selector (`:71-72`); „Referenz" on `#REV-872` (`:197`) marks the comparison anchor | partial — a badge exists; §6.2 derives live by hash equality with the live scene, never by list position, and the port must not let „newest" stand in for it | Task 2 |
| 4 | Snapshot action with optional label | Nowhere: the draft has a snapshot *count* („5 Snapshots", `:118`) and snapshot nodes, but no create action, no label field | missing — required in full (§6.4: „snapshot button with optional label"); the port builds it, with the §6.2 flush-before-snapshot gate | Task 2 |
| 5 | Side-by-side diff | Centre pane (`:239`): two columns „Rev #REV-872" / „Rev #REV-885" (`:246-257`), paragraph cards with highlighted changed words, per-side word counts, a totals footer (`:372-374`) and prev/next-difference navigation (`:378-381`) | carries (geometry) — hunks, word highlight, equal and too-large states are Task 3 renderings of the same pane; the per-hunk accept buttons inside it are dropped (row 17). The draft's „highlight toggle" script (`:491-499`) resolves to no toggle — its handler only flips „Übernehmen" buttons, and the word highlight is static colour. The draft's per-side word-delta chips („-48 W" / „+74 W", `:246-257`) and its prev/next-difference navigation (`:378-381`) are dropped Phase-3 elements of the same pane: the port shows paragraph counts only and the hunks stack in reading order. Both reopen with the Phase-3 editing wave when it revisits the diff pane's chrome (trigger: that wave's harmonization round) | Task 3 |
| 6 | Restore (whole version) | Top action „#REV-872 selektiv wiederherstellen" (`:53`) and „Ganzes Manuskript auf #REV-872" (`:476`) | partial — restore doors are drawn, but the top one (`:53`) is labelled selective and the other (`:476`) is whole-manuscript scoped, where §6.2 restores one scene version whole (selective restore dropped, row 17) | Task 2 |
| 7 | Restore confirmation, flush gate, snapshot-first door | Not drawn: no confirmation, no „snapshot current text, then restore" door (§6.2), no 409 surface (save conflicts ride the existing footer indicator, §6.4) | missing — all three are port behaviour, not draft geometry | Task 2 |
| 8 | Comment list beside the prose | Right column „Comment Threads & Correction Actions" (`editorial-comments.html:268`): headed cards with author, role, age and body (`:271-326`, `:328-370`), the prose in the centre column (`:199-249`) | carries (geometry) — the column reduces to the thread-less list §6.4 names; the threaded reply inside card 1 is dropped (row 16) | Task 4 |
| 9 | Editorial state (open/resolved) | Top filter row „Alle Anmerkungen 18 · Offen 5 · Übernommen 11 · Verworfen 2" (`:36-39`), chapter counts („3 offen", `:95`) and a resolve icon button „Als gelöst markieren" (`:321-323`, card 1 only) | partial — state geometry exists, vocabulary does not: §6.3's closed tuple is `open`/`resolved`; „Übernommen/Verworfen" (accepted/rejected) is the dropped auto-diff axis (row 18), and no reopen action is drawn anywhere | Task 4 |
| 10 | Anchor badge (current/shifted/ambiguous/stale; scene-level flag) | Neither axis is drawn: prose highlights carry category/severity colour with `announcement`/`crisis_alert` icons (`:220-225`, `:238-243`), card headers carry category and urgency („Stil & Figurendramaturgie" `:276`, „Kausalitäts-Konflikt · Dringlich" `:333-335`) | missing — §6.3 keeps two state axes and never merges them; the port adds the resolver verdict badge (and the derived scene-moved flag for scene-level notes) and resolves no comment's editorial state from it | Tasks 4–5 |
| 11 | Jump-to-passage | Highlights are clickable; the adjacent icon spans carry `title` attributes naming the comment/author („Kommentar von Prof. Lang" `:223`, „Kritischer Logikfehler: Station 7 vs. Station 9" `:241`), not the highlight spans (`:220`, `:238`) themselves, and no card-side jump affordance is drawn | partial — click geometry on the prose exists; the §6.4 jump (card → cursor placed via the N→editor map) is port behaviour | Task 4 |
| 12 | Editor decorations | Two prose spans drawn as decorations (`:220`, `:238`) over the manuscript sheet | partial — the drawing exists; §6.4 draws `Decoration.inline` spans at checked offsets for `current`/`shifted` only (`stale`/`ambiguous` draw nothing), where the draft colours by category/severity. The green inline insertion (`:228-234`) is a diff/sink ghost, not a comment decoration | Task 4 |
| 13 | Selection comment action | A fixed dock hint „Alt + M Anmerkung einfügen" (`:254`) and a „Neuer Kommentar an Cursor-Position" form (`:373-391`) — no floating bar over a selection, no empty-selection scene-level door | missing — §6.4's action joins the editor's floating selection bar (with its sink-proposal eligibility) behind the flush gate; cursor position is not a selection and carries no quote | Task 4 |
| 14 | Scene-level comment form | Not distinguished: the one form is cursor-position (`:373-375`) | missing — the empty-selection / explicit scene action (§6.3: `quote` NULL, derived scene-moved flag) is port behaviour | Task 4 |
| 15 | Panel copy the contract owes | Absent: the one-line snapshot-on-comment explanation (§6.3/§11), the ambiguous-recovery door („select more text around the passage", §6.3), the `stale`/`ambiguous` panel-only honesty (§6.4) | missing — copy lands in the en/de/fr catalogs with the faces | Tasks 4–5 |

Two scope corrections apply to every „carries" row above. The history
draft is a book-level page (breadcrumb „Dead Signal › Kapitel II",
`:14-18`; „Ganzes Manuskript" restore, `:476`; manuscript word totals)
and the comments draft is a chapter-level editorial desk
(chapter-status rail, `:71-109`): 2.4's faces are per-scene and mounted
from the active scene's header in at most one click (§6.4 mount
contract), so the port takes the panes' geometry and narrows their
scope. Neither draft ships a dark face (one HTML and one preview each,
no `-dark` pair in `screens/editing/`); dark rendering rides the
shell's token ladder at port time, as in the free-chat round, and needs
no generation this wave.

## Dropped elements — drawn, deliberately not built in 2.4, with their triggers

„Trigger" is the fact or decision that must exist before the omission
can be revisited (design §2 names each non-goal's trigger). Rows here
carry no issue; this ledger is their home until the trigger fires.

| Nr | Element | Drawn | 2.4 instead | Trigger | Owner |
|---|---|---|---|---|---|
| 16 | Threaded comment trees, replies, @mentions, multi-author presence | Nested author reply (`editorial-comments.html:294-310`), „Antworten"/„Diskutieren" (`:318`, `:366`), reviewer roster and roles rail (`:42-57`, `:150-183`), „Neuen Reviewer einladen" (`:20`), mention button (`:385`) | single authored notes, thread-less list (§6.4) | a second author exists (design §2; the one-user operating model, ADR-101) | later wave · no issue |
| 17 | Selective per-hunk / per-level restore; per-hunk accept/reject in the diff | „#REV-872 selektiv wiederherstellen" (`revision-history.html:53`), „Selektives Zurückdrehen" box with per-level actions (`:457-479`), „Übernehmen"/„Verwerfen" and „Diesen Absatz übernehmen" on hunks (`:273-276`, `:329`) | read-only derived diff; whole-version restore only (§6.2) | contract 2.2's proposal/hunk-accept model (design §2) | later contract · no issue |
| 18 | Comment-suggested edits accepted as auto-diff | „Übernehmen (Auto-Diff)" (`editorial-comments.html:315`), „Akzeptierte Änderungen anwenden" (`:28`), „⌘ + ↵ Diff annehmen" (`:256`), `Übernommen/Verworfen` counts (`:38-39`) | comments carry a body and two states; nothing edits prose (§6.3) | contract 2.2 proposal/accept machinery — the 2.4 snapshot writer is its seam (design §2) | later contract · no issue |
| 19 | AI summaries, authorship attribution, telemetry panes | „Urheberschaft in #REV-885" with Maya/Muse percentages (`revision-history.html:435-456`), „Nur KI-Vorschläge (Muse 4.5)" filter (`:100`), prompt box with „Verfeinern"/„Freigeben" (`:358-363`), „NEUE PASSAGE • KI-DIALOG (ARIA)" (`:345`), „Co-Creation Insertion" (`:324`) | versions record `kind`, never authorship; no AI surface in 2.4 | the Phase 3 Editing wave's own harmonization round, or 2.2 for proposal-shaped AI text (design §2) | later wave · no issue |
| 20 | Lore & causality diff, entity-graph inspector, atlas checks | Right pane „Lore- & Kausalitäts-Diff" with entity nodes and reference counts (`revision-history.html:386-434`), „Nur Lore & Fakten" tab (`:90`), „Atlas-Abgleich erforderlich" badge and „Im Text anpassen" (`editorial-comments.html:351-364`) | the diff is prose paragraphs (§5.3A/§6.2); comments cite passages, not entities | the Phase 3 Editing wave after its own harmonization round (design §2) | later wave · no issue |
| 21 | Branch/fork model | „Branch erstellen" (`revision-history.html:45`), „Revisionsbaum" tree metaphor (`:116`), „Aktiver Zweig main/canon · Keine Divergenzen" widget (`:226-236`) | one append-only chronological list per scene; A→B→A is three rows (§6.1) | a branching decision — none exists in the design or roadmap | no contract · no issue |
| 22 | Book/chapter rollups, progress figures, editorial taxonomy | Chapter-status rail with open counts (`editorial-comments.html:71-109`), „Durcharbeitungs-Fortschritt 68%" (`:184-195`), feedback categories (`:116-144`), severity/urgency headers (`:276`, `:333-335`), PDF report export (`:24`), dossier export and history text search (`revision-history.html:49`, `:121`) | scene-scoped faces only (§6.4 mount contract); no category, severity or progress field exists. The exports and history search in the same Drawn cell are separate: exporting versions/comments is a 2.4 non-goal (design §2, archive carries neither), and text search over history presupposes a list worth searching | the Phase 3 Editing wave, or an owner taxonomy decision; invented figures stay forbidden until a read computes them (free-chat ledger row 3). Exports/search reopen only with an export contract for the interchange archive (later wave; no issue here) | later wave · no issue |
| 23 | Invented chrome and marks | „Time Machine Engine v3.4", „Chronos Audit" (`revision-history.html:23-34`), „Prüfsumme: c87f-990a · Latenz: 42ms" (`:482-485`), „Kanonisch verifiziert via Lore-Graph" (`:312-313`), „Validiert" marks (`:299`), model/persona names in `revision-history.html` only („Muse 4.5", „ARIA" — neither occurs in `editorial-comments.html`) | nothing: no telemetry, checksum or latency read exists, and model badges/names are forbidden on surfaces (free-chat ledger row 2, citing owner decision 5 of the brief, `2026-12-11-free-chat-stage1-design.md:72`) | a wire fact behind the mark **and** the owner lifting the free-chat ban | owner decision · no issue |
| 24 | Flowing-text diff mode | „Fließtext" tab beside „Gegenüberstellung" (`revision-history.html:80-87`) | side-by-side only (§6.4) | the Phase 3 Editing wave | later wave · no issue |

## What the port owes — the missing rows in one place

Rows 2, 4, 7, 10, 13, 14 and 15 are not draft defects; they are the
parts of §6.4 no *archived* draft draws — a snapshot button with label
field, a restore confirmation, a kind badge, an anchor badge, a
selection-bar action, a scene-level form. All are drawable in
principle; none is drawn in the archive, so Tasks 2–5 build them
without a Stitch drawing, in the drafts' layout and token language,
each with its E2E leg:

- **Task 2** — snapshot action with optional label in the history
  list's pane (row 4); the `kind` rendering and hash-derived live flag
  (rows 2–3); restore confirmation with flush gate, snapshot-first
  door and footer-surfaced conflicts (row 7).
- **Task 3** — the equal, changed and too-large diff states and the
  `against=live` „saved text" labelling inside the carried side-by-side
  pane (row 5; §6.2), with restore reachable from the diff view,
  delegating to Task 2's endpoint (design §10 / plan Task 3).
- **Task 4** — selection-bar comment action with empty-selection
  scene-level door and snapshot-on-comment copy (rows 13–15);
  decorations only for `current`/`shifted` (row 12); jump-to-passage
  via the map (row 11).
- **Tasks 4–5** — the anchor badge on its own axis, editorial
  `open`/`resolved` with reopen, and the scene-moved flag (rows 9–10).

## Handovers

- **Phase 3 Editing wave**: rows 16–24 are its opening ledger. When its
  harmonization round runs, its trigger — not this contract — decides
  which drawn elements return, and the round updates these rows in its
  own commits.
- **Contract 2.2**: rows 17–18 name it as the trigger for hunk-level
  and auto-diff acceptance; 2.4's read-only diff and whole-version
  restore stay until 2.2 lands its own model.
- **Feature inventory**: `docs/features/INDEX.md:152-153` records
  revision history and editorial comments as `live` (phase 3) —
  2.4's minimal faces plus their E2E legs meet the inventory's own
  definition (surface, backend, end-to-end test in the tree); the
  full faces remain Phase 3.

## How a row becomes real

1. Land the trigger the row names (a later contract, a wire fact, an
   owner decision, a second author).
2. Replace the interim at the element; a dropped element returns only
   if its re-open condition is met — the draft showing it is not the
   condition.
3. Update the row here (or remove it if nothing is left) in the same
   commit.
4. Close the row's issue from that commit, if one was filed by the
   wave that fired the trigger: `Closes #<n>`.
