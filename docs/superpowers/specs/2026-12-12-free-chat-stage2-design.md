# Free chat — stage 2: the prose sink (proposal into the scene body)

> **Date:** 2026-12-12 · **Status:** approved by the owner, 2026-12-12 (all four §12 questions
> answered with the recommended variants; resolutions recorded in §12), moved into the record
> for the build. **Lead-set rulings** are
> marked as such. Incorporates the
> builder check of 2026-12-12 (fresh subagent on `opencode-go/muse-ember-1.1-free` against
> tip `44c2554df`): its ten findings are settled in §8.2–§8.9 and Appendix C — three of them
> (§8.3 widget/buttons mechanism, §8.4 open-slice accept + history grouping, §8.9 catalog
> wording) corrected this draft's first version where it was wrong or unbuildable.
> **Design authority:** the prose-sink sheet of the round of 2026-12-11, archived at
> `docs/design/stitch/screens/writing/writing-chat-prose-sink-states.html` / `.webp` and
> `-dark` counterparts (five tiles: 1 insert at cursor, 2 replace selection, 3 accepted,
> 4 rejected, 5 no target), with the door row also drawn on
> `writing-chat-dock.html` (finished answer actions) — gap ledger
> `docs/design/stitch/gaps/2026-12-11-free-chat.md` (checkpoint decision 5, rows 11–18).
> Below, `wc-sink` names the sink sheet, `wc-dock` the main dock screen.
> **Measured against:** `narrare/main` = `44c2554dfaf522d3314e62b2e9018cef6ec2fc27`
> (merge of PR #1318; fetched from the remote named `narrare` on 2026-12-12 — the tip is
> unchanged since dispatch and already contains stage 1, PR #1319, and follow-up PR #1320).
> This worktree's HEAD is that tip. Every path:line below was read at this tip.
> **Predecessor:** `docs/superpowers/specs/2026-12-11-free-chat-stage1-design.md` — stage 2 is
> its §9 deferral, executed here. Issue #869 (the ⌘J door) stays open for this sink
> (gap-ledger row 17) and closes from the commit that completes it.

## 1. Intent and why

Stage 1 landed the conversation: the Narratrix dock streams, stops, regenerates and lists,
proven end to end (`app/capabilities/writing/web/chat/`, E2E
`app/capabilities/writing/e2e/test_chat_dock_e2e.py`). What a writer does with an answer is
still missing: the answer bubble carries «Neu generieren» alone, because stage 1 deliberately
left only the seam (`ChatAnswerActions`, stage-1 spec §5 decision 8 and §9). Stage 2 completes
cut 2 of the assistant-sessions design: the finished answer can land in the scene prose as a
**proposal** — ghost text standing in the prose at the caret or over the selection —
**Tab/«Übernehmen» accepts, Esc/«Verwerfen» rejects**, and nothing reaches the scene body
(and therefore nothing autosaves) until acceptance. The owner split the build, not the design
(stage-1 spec §1): the screens were approved whole on 2026-12-11; this document designs only
the stage-2 half against the code stage 1 actually left behind.

## 2. Goals

- From the last finished answer in the open chat conversation, the writer can insert its text
  at the editor caret («Am Cursor einfügen») or replace the current editor selection with it
  («Auswahl ersetzen») — the two drawn doors (`wc-sink` tiles 1–2, `wc-dock`).
- The inserted/replacing text first stands as **provisional ghost prose in the prose flow**
  (tiles 1–2), with «Übernehmen»/Tab and «Verwerfen»/Esc as both buttons and keys.
- Accepting writes the text exactly once, through the scene's own autosave path, with the
  caret after the inserted text (tile 3); one ordinary editor undo reverses the acceptance.
- Rejecting restores the exact prior text and selection (tile 4) — for a replacement, the
  struck-through original and its selection (lead-set ruling R2; the drawing gap is named
  in §11).
- No new backend: no endpoint, no frame, no schema (stage-1 spec §9). The sink consumes the
  completed turn's stored text.
- A green E2E leg through the real UI proves every drawn face, light and dark, including
  reject-restores-exactly and undo-after-accept.

## 3. Non-goals

- **No append door.** The drawn door set is exactly two (`wc-sink` tiles 3–5; `wc-dock`).
  Appending is insert-at-caret with the caret at the tail — the writer's placement, not a
  third door (ruling R8; audit item 3).
- **No sink from a streaming or stopped answer.** Doors exist only on the finished, stored
  last answer (stage-1 §8.8 tile 4; §8.2's seam already gates the actions row that way).
- **No sources on the inserted text.** Tiles 1 and 3 draw plain prose where the text landed;
  the sources block stays in the dock under the answer. No citation marks, no footnote
  chrome — the scene profile carries no links anyway (measured, §7).
- **No change to post-reload sources absence** (gap-ledger row 18, accepted with stage 1).
  Stage 2 does not touch it: the sink reads the stored turn text, which survives a reload;
  only the sources block is in-memory. No schema decision is needed or re-opened.
- **No new Stitch drawing in this phase.** Where the approved sheet does not draw a needed
  face, §11 says so and either rules it (lead-set) or lists it as an owner question. A gap
  that wants a drawing is the owner's call, never drafted here.
- **No continuation changes.** The ghost-text continuation (tail proposal, `useContinuation`)
  keeps its behavior; stage 2 only stands it down when a sink proposal takes the floor (§8.8).

## 4. Anti-goals — what would make this a failure even if it works

- **An unaccepted proposal reaching the body or the wire.** If provisional text entered the
  document, the autosave (`useAutosave`, 800 ms debounce) would persist it before the writer
  decides: another tab would see unaccepted AI text, a reload would resurrect it as prose,
  and `body_version` would advance on text nobody accepted. The preview must leave the
  document byte-identical until acceptance (§8.3, approach B).
- **Reject that approximates.** A reject that restores the text but not the selection, or a
  replace-reject that loses the original, breaks the one promise the sheet makes (tile 4's
  caret sits exactly where it stood). Restoration must be exact, and the E2E must diff the
  body bytes and the selection.
- **Accept that is not one undo step.** If acceptance deleted and inserted in two history
  steps, undo would restore half a replacement. The acceptance is one transaction (§8.4).
- **Invented chrome.** A third door, a confidence mark, source chips on the prose, a
  «KI schreibt…» streaming ghost for the sink (the answer already streamed in the dock):
  none is drawn, none ships.
- **A sink that fires at the wrong scene.** The answer is novel-scoped; the editor is
  scene-scoped. A proposal captured against one scene and accepted into another would be
  silent corruption. The proposal binds scene + anchor at door-click and dies on a switch
  (§8.5).
- **The literal Stitch opacity.** The sheet draws the ghost at `opacity-50` in CSS
  (measured in `wc-sink.html`); the live ghost deliberately does not — full-strength ink at
  ~6.1:1, softness in the wash, because opacity-at-50 fails the AA floor (measured in the
  `SceneEditor.tsx` docblock, ~3.2:1 light). The port rides the live discipline, not the
  literal draft value (gap-ledger row 12 owes exactly this check).

## 5. The owner's decisions this design implements (standing; never reopened)

1. **The sink is a proposal: Tab accepts, Esc rejects** (stage-1 spec §5 decision 1;
   gap-ledger checkpoint 5: «Übernehmen»/«Verwerfen» with Tab/Esc — the continuation's
   accept/dismiss pattern, ghost prose over the sepia tint). Owner 2026-12-11.
2. **Two doors, exactly as drawn**: «Am Cursor einfügen» (primary) and «Auswahl ersetzen»
   (secondary), beside «Neu generieren» on the finished answer (`wc-dock`; `wc-sink` tiles
   3–5). Stage 1 drew none of them on purpose (stage-1 spec §5 decision 8); stage 2 adds
   them «exactly as the screens show them».
3. **Dismissing restores the original text exactly** (stage-1 spec §9). Acceptance writes
   through the scene's own save path; rejection writes nothing.

## 6. Approaches that were on the table

| | Shape | Trade-off | Verdict |
|---|---|---|---|
| A | **Real provisional text** — insert/replace in the document immediately, styled as ghost (mark/decoration on real nodes); accept strips the styling, reject deletes the range and re-inserts the original. | The ghost is selectable/editable like prose and PM handles mid-paragraph splits natively. But the autosave persists unaccepted text within 800 ms (anti-goal 1); reject must reconstruct text *and* selection by hand; undo history fills with provisional steps; a reload strands ghost text as real prose. | Rejected: it makes «nothing is written until accepted» unenforceable. |
| B | **Doc-untouched preview** — the proposal is a ProseMirror widget/inline decoration anchored at the captured range (ghost content rendered in the flow; for replace, the original range additionally struck through). The document never changes until one accept transaction swaps the range. | Reject is exact by construction (clear the decoration; text and selection were never touched). No autosave, no history pollution, no reload residue. Cost: the ghost is decoration DOM, not editable text, and its range must be mapped/stood-down on edits (§8.5) — the same posture the continuation ghost already takes (it stands *outside* the document until Tab, `SceneEditor.tsx` docblock, G4). | **Chosen (lead-set mechanism ruling, §8.3).** |
| C | **Dock-only preview** — the proposal previews in the dock; accept inserts blind into the editor. | No editor machinery at all. But tiles 1–2 draw the ghost *in the prose flow* (tile 1 inline at the caret mid-paragraph; tile 2 over the struck original) — a dock preview contradicts the approved sheet, and the writer cannot judge fit where the words will stand. | Rejected against the drawing. |

## 7. Constraints that bind (all measured at the tip)

- **Writing capability only.** The face, the editor, the catalogs and the E2E all live in
  `app/capabilities/writing/` (stage-1 spec §7; CONSTRAINTS rule 1). No chat-capability
  import, no new wire. The dock face reaches editor state through the page that hosts both.
- **The seam as landed.** `ChatAnswerActions({ onRegenerate })` renders «Neu generieren»
  alone (`ChatDock.tsx` — «the stage-2 seam» in its own docblock). Its only caller gate is
  `showActions = !ended && !streaming && !busyElsewhere` plus `isLastAssistant`, both in
  `ChatDockView`/`StoredTurn`. Stage 2 extends this component's props; it does not re-shape
  the transcript (stage-1 spec §9).
- **No editor handle reaches the dock today.** `SceneEditor` exposes `onReady(editor|null)`
  but no production caller passes it (grep: only tests); `EditorColumn` does not forward it.
  `WorkspacePage` owns `useContinuation` and `useAutosave` beside each other (≈l.391–409) and
  mounts `<ChatHost>` above `InspectorDock` (≈l.1221), while `EditorColumn` is its sibling —
  so the sink controller, like the continuation, is page-owned, and the editor instance must
  be wired up to the page for the first time (§8.2). This is the one structural join.
- **One write path.** Every accepted edit rides `onUpdate → handleBodyChange → autosave`
  exactly like typing (`WorkspacePage.tsx` ≈l.1009; `SceneEditor.tsx` `onUpdate`). Acceptance
  is an ordinary transaction emission; there is no second save code path to invent.
- **Canonical profile.** Inserted text parses through `sceneDocFromText` (`sceneDoc.ts`,
  `scene-prose/2`: paragraphs, breaks, emphasis, strong, rules, lists) — the same parse the
  pending ghost preview draws and acceptance inserts today. Raw answer markers never leak
  into prose; a multi-paragraph answer parses to multiple blocks.
- **The ghost's keyboard contract has an owner.** `SceneEditor` already listens in the
  capture phase: Esc dismisses while the prose has the floor, a foreground overlay
  (`overlayOpen`, incl. the split panel) stands the contract down (#1012, #1135), Tab accepts
  only at the tail-paragraph seat (`ghostTabAccepts`) because elsewhere Tab is list-indent.
  The sink proposal must join this contract, not fork it (§8.6).
- **Typing dismisses proposals.** `handleBodyChange` dismisses the continuation on every
  edit («the writer's own words win», G4). A sink proposal inherits the same rule (§8.5).
- **Zen is a second editor, no dock.** `ZenMode` mounts its own `SceneEditor`
  (`showControl=false`, `editable={!zenBusy}`) and no `InspectorDock`; the desk unmounts
  while zen stands. Decorations are per-editor-instance state — a standing proposal cannot
  silently ride the swap (§8.5, ruling R5).
- **Mobile dock is a drawer over an inert editor.** Below `lg` the dock panel is an absolute
  drawer (`role="dialog"` when open) and `EditorColumn` receives `inert` while a mobile panel
  stands (`WorkspacePage.tsx` ≈l.1198–1223). Editor and dock are never both visible on
  mobile — the sink's mobile choreography is ruled in §8.7, not drawn.
- **Text through the catalogs** (CONSTRAINTS rule 5): new door labels are writing keys in
  de/en/fr, sorted, same key set. «Verwerfen» reuses `writing.workspace.ghost.discard`
  (identical word, verified); «Übernehmen» gets its own key because the live ghost accept
  key says «Vorschlag übernehmen» (§8.9, builder-check finding 10). The `Tab`/`Esc` keycaps
  are glyphs, as on the live ghost pill, not catalog text.

## 8. The decided parts of the how

### 8.1 The two doors on the last finished answer

The finished answer's actions row — the exact seam stage 1 left — gains the two drawn doors
beside «Neu generieren», in the drawn order and dress (`wc-sink` tiles 3–5; `wc-dock`):
«Am Cursor einfügen» primary-filled, «Auswahl ersetzen» secondary-outlined,
«Neu generieren» plain. German wording is the drawn source of truth; en/fr are the builder's
catalog work (stage-1 spec §8.8's rule, carried).

**Seat (lead-set ruling R1).** The doors stand where «Neu generieren» stands: on the **last**
finished assistant turn of the shown, open conversation, under the existing
`showActions` gate (`!ended && !streaming && !busyElsewhere`). Older answers under a
regenerated question carry no doors — the seam's symmetry (stage-1 spec §9: doors added
«beside the Neu generieren stage 1 carries», and that control is last-only by the landed
code). A stopped partial carries no actions row at all (landed face), so there is no sink
from a stopped or still-streaming answer (audit items 15–16).

**While a proposal stands, the doors are gone** — drawn, not inferred: `wc-sink` tiles 1–2
show the dock answer with its sources and **no actions row**; tiles 3–5 (accepted, rejected,
no target) show all three doors again. The gate is **global** (builder-check finding 9): one
proposal ever stands, so the whole actions row (including «Neu generieren») stands down in
whichever conversation the dock shows while any sink proposal stands — no second proposal can
start and no regenerate can strand one. (`ChatDockView`'s `showActions` gains the one
conjunct `&& !sinkStanding`, read from the controller (§8.2).)

### 8.2 The editor seam: handle, live selection, captured anchor

Three facts the dock needs from the editor, all page-mediated:

1. **The editor instance, as state.** `EditorColumn` forwards `SceneEditor`'s existing
   `onReady` up to `WorkspacePage`, which holds the live instance in **state** (not a ref:
   the selection subscription below must re-run when the per-scene remount swaps instances —
   builder-check finding 5). `SceneEditor` already answers `onReady(null)` on unmount, so
   the state reads null in the empty-chapter face and throughout zen (the desk editor
   unmounted; `ZenMode`'s editor does not forward `onReady` — the sink is desk-only, §8.7).
2. **Live selection emptiness.** «Auswahl ersetzen» enables exactly while the editor selection
   is non-empty — drawn disabled (real `disabled`, `aria-disabled`, muted, `cursor-not-allowed`
   — measured in `wc-sink.html` tile 5) with an empty selection, enabled otherwise (tiles
   3–4). The face must follow the writer selecting/deselecting in the prose while the dock
   stands, so the sink controller subscribes to the live instance's selection moves (TipTap
   transaction/selection events; the editor's own floating-bar `useEditorState` selector at
   `SceneEditor.tsx` ≈l.916 is the same read, but it is gated on `showControl` and lives
   inside the editor — the page mirror is the builder's to place, resubscribing per instance).
   Behavior pinned: the door is a real disabled button at empty selection (tile 5's markup),
   never `aria-disabled`-only. The full doors predicate (locks included) is §8.7.
3. **The captured anchor.** A door click freezes `{ sceneId, epoch, novelId, from, to }` from
   the live editor state at that moment (insert: `from == to == caret`; replace: the selection
   range), plus the answer text (the stored turn's `text`) and the kind. `epoch` is the
   page's existing document epoch (the autosave key's second half — a split-undo bumps it for
   the *same* scene, builder-check finding 4). The proposal binds this snapshot; nothing later
   re-reads the dock or the transcript into it. Clicking a door necessarily focuses the dock
   button — ProseMirror's *state* selection survives that blur (the floating bar's
   `preventDefault` on mousedown at `SceneEditor.tsx` ≈l.1321 exists precisely because DOM
   focus otherwise drops), which is what makes the capture honest. jsdom cannot prove this
   (the repo's unit tests drive `setTextSelection`/`fireEvent`); the honest receipt is the
   E2E sequence select-in-prose → click door → struck range stands (§8.11).
4. **Threading to the dock (builder-check finding 5).** Props cannot reach the dock face:
   `ChatDock` is a lazy child route rendered through `InspectorDock`'s `Outlet`; the sole
   channel is the `ChatHost` context. So: `WorkspacePage` passes the page-owned sink
   controller into `<ChatHost novelId sink={…}>`, and `ChatHost` merges it with
   `useFreeChat`'s controller into the one `ChatController` context value (new fields:
   doors predicate + callbacks, sink-standing gate). Host-less tests keep building a fake
   controller — the sink fields join that fake's shape like every field before them. No
   second context; the transcript's `StoredTurn → ChatAnswerActions` prop chain gains the
   two door callbacks + disabled flags inside the one passed controller.

### 8.3 The proposal preview (approach B, lead-set mechanism ruling R2; corrected by the builder check)

Two pieces, because the precedents prove them separately (builder-check finding 2 — the
first version of this section wrongly imagined buttons inside a PM widget; the landed
`GhostPending` pill is a React sibling *outside* `EditorContent`, and the zen-focus plugin
carries class-only decorations, no DOM or events):

- **The ghost is a ProseMirror widget decoration** anchored in the proposal state
  (`{sceneId, epoch, novelId, from, to, kind, text}`). Its DOM is built imperatively from
  the same parsed PM nodes the accept transaction will insert (`sceneDocFromText` →
  `DOMSerializer` fragment — static content, no React inside the widget, no repo precedent
  for `ReactNodeView` exists or is needed). Specs pinned: `contenteditable="false"` (PM's
  widget default), `stopEvent` true so clicks on the ghost do nothing instead of moving the
  caret into it, `ignoreMutation` true, a stable `key` so React re-renders don't rebuild
  it. **Insert:** the widget sits at the caret — tile 1 draws the ghost continuing the caret's
  paragraph inline, so paragraph-edge content renders unwrapped inline flow (the same
  open-slice shaping §8.4 uses); block content (a list, a rule) renders as blocks at the
  boundary. **Replace:** the widget at the range start renders the ghost blocks, and the
  original range additionally carries an inline strike/muted decoration — tile 2 verbatim
  (new ghost above, the original struck under it, left rule); the original text remains the
  document's own nodes throughout.
- **The action bar is React, outside the textbox** — a sibling of `EditorContent` in
  `SceneEditor`'s return, like the floating formatting bar and `GhostPending`, anchored to
  the ghost's seat by the existing seat machinery (`selectionAnchor` + scroll/resize
  subscription, generalized from the selection to the ghost span's end). It draws directly
  beneath the ghost (tiles 1–2): «Übernehmen» + `Tab` keycap (primary), «Verwerfen» +
  `Esc` keycap (secondary) — real buttons with live i18n (a language switch re-renders it;
  an imperative widget snapshot would not), `aria-keyshortcuts` on accept (the pill's
  precedent). Outside the textbox, the buttons take real focus and axe's nested-interactive
  rule is not engaged by the proposal (the §8.11 axe receipt must pass with the proposal
  standing — a widget-nested button would put that receipt at risk). While the prose is
  locked (split panel open, zen-swap window), accept is disabled exactly as `GhostPending`'s
  `locked` face does today.

The ghost face is the **live** ghost's corrected face, not the draft's literal opacity-50:
full-strength writing ink, sepia wash at low alpha, italic serif at prose scale
(`GHOST_PROSE` + `scene-ghost-prose` in `SceneEditor.tsx`, AA-measured there; §4 anti-goal 5).
The floating formatting bar stands down while a sink proposal stands (its eligibility is a
non-empty selection — exactly a replace proposal's posture; suppressed by the one conjunct,
builder-check finding 9).

The plugin **auto-clears its decorations on any `docChanged` transaction** in its `apply`
(the dismissal of §8.5.2 is thus synchronous with the edit, not a later page round-trip —
position mapping is genuinely unneeded, and no decoration is ever applied at stale positions
to a changed document).

The document, its bytes, its history and its autosave see nothing until §8.4.

Reject therefore needs no reconstruction: clearing the decoration restores the exact prior
text, and the selection — never moved by the preview (§8.6 moves focus, not the selection
range) — stands where it stood. This is what makes ruling R2 («exact») enforceable rather
than aspirational; approach A could not promise it.

### 8.4 Accept: one open-slice transaction, the scene's own save path, caret after (corrected by the builder check)

The builder check probed the fetched `@tiptap/core@3.35.0` / `prosemirror-model@1.25.12`
distributions and found the first version of this section unbuildable as written:
`insertContentAt` builds a **closed** slice, and a closed slice of paragraphs inserted at an
inline caret (or replacing a mid-paragraph selection) throws `Invalid content for node
paragraph`. Every landed precedent avoids inline block insertion (continuation accept at the
document tail; clipboard paste/drop through TipTap's start-of-paragraph adjustments). The
drawn end-state — tile 3's inserted text continuing the same paragraph — is exactly an
**open slice (depth 1,1)** replacing the range, which merges the edge paragraphs inline.
Acceptance is therefore pinned as a raw ProseMirror transaction, not a command chain:

- **Insert:** `tr.replaceWith(from, from, slice)` with the slice opened to depth 1 when the
  content's edge blocks are paragraphs (the tile-1→tile-3 shape). When an edge block is a
  list or thematic break, or the caret stands inside a list item, the same *single*
  transaction first splits at the anchor (`splitBlock`-equivalent step) and replaces the
  resulting block range — still one transaction, one history event. The builder owns the
  edge matrix; pinning is behavioral: the accepted bytes are the canonical serialization of
  (prior body with the parsed answer spliced at the anchor), and no edge case throws or
  silently no-ops (each is a named unit case).
- **Replace:** the same open-slice replace over `[from, to)` in that one transaction —
  tile 2's ghost becomes ordinary prose and the struck original is gone in the same step.
  A selection spanning block boundaries replaces whole blocks up to the slice's open edges
  (the builder's matrix covers the spanning case explicitly).

Pins the builder must meet and tests must prove:

- **The proposal dismisses first** (the continuation accept's ordering: clear the standing
  proposal, then dispatch), so the emission's typing-dismissal (§8.5.2) finds nothing to
  drop and never eats the acceptance.
- **One undo step, guaranteed against history grouping (builder-check finding 3).**
  prosemirror-history (TipTap `UndoRedo`, neither disabled nor reconfigured here) merges a
  transaction arriving within 500 ms adjacent to the previous event into that event — an
  accept landed right after typing would undo the typing too, and its selection bookmark
  would predate the typing. So the accept transaction carries the history plugin's
  `closeHistory` meta (re-exported from `@tiptap/pm/history`, importable beside the
  existing `@tiptap/pm/{state,model,view}` imports): every accept opens its own history
  group, always. The undo receipt (§8.11) must include the fast-adjacent-typing scenario —
  a seeded-editor undo alone cannot catch grouping (`prevTime == 0` always opens a group).
- The emission then rides the one path: `onUpdate → handleBodyChange → autosave.schedule`.
  There is no second save code path.
- **Caret after the accepted text** (drawn tile 3: caret immediately after «…nachzeichnen.»):
  the same transaction sets the selection collapsed at the inserted content's end, and
  acceptance then focuses the editor **without a position argument** — the continuation's
  `focus("end")` is *not* reused; at a mid-document anchor it would teleport the caret to
  the document tail (builder-check finding 1c).
- **Refused while locked.** If the editor is not editable at accept time (zenBusy swap, split
  panel), acceptance waits — the bar's accept button is disabled in that window (§8.3) and
  the keyboard path performs nothing (the continuation's locked-accept precedent). A locked
  accept never inserts into a dying editor instance.
- Empty-editor insert needs no special case beyond verification: the caret stands in the
  scene's one empty paragraph; the open-slice replace at that caret is the same transaction
  (the continuation's empty-scene branch is the precedent that the empty case works at all —
  builder pins it with a named unit case, audit item 19).

Reject is the mirror pin (builder-check finding 7): **both** reject paths (Esc in the prose,
«Verwerfen» click) end by refocusing the editor with the selection set to the captured
anchor (insert: the caret; replace: the original range). Esc is already focused, so this is
a no-op there; the button path needs it — the click drops DOM focus to the button and the
widget/bar unmount would otherwise leave focus on `<body>` with the range invisible to
`window.getSelection()` (the E2E's reading instrument, §8.11). Tile 4's caret is the drawn
authority for the end-state.

### 8.5 When a standing proposal dies (dismissal triggers, corrected by the builder check)

The proposal is standing state at page level (beside `useContinuation`, carrying
`{sceneId, epoch, novelId, from, to, kind, text}`), rendered by the editor plugin from that
state. **Identity is page-derived, active-only:** the page passes the proposal to the editor
only while its `sceneId`, `epoch` and `novelId` all match the live document (the
`activeSplitRequest` derivation pattern, `WorkspacePage.tsx` ≈l.1000) — a fresh editor
instance after any remount therefore either receives a matching proposal or none, never
decorations at stale anchors against the wrong document (builder-check finding 4: the same
scene remounts on epoch bumps from split-undo, and the novel switch resets the page). The
proposal is dismissed — decoration cleared, document untouched — by any of:

1. **Esc or «Verwerfen»** (§8.6) → reject (tile 4; for replace, ruling R2 restores the
   struck original and its selection — undrawn, §12 Q1).
2. **Any edit typed by the writer** — the `handleBodyChange` dismissal the continuation
   already obeys («the writer's own words win»), *and* the plugin's own `docChanged`
   auto-clear (§8.3), which makes the retirement synchronous with the edit itself. Position
   mapping is unneeded under both mechanisms: the anchor never survives an edit.
3. **Scene switch, epoch bump, or novel switch** — the continuation's «the ghost belongs to
   the scene it was asked for» rule, extended to the epoch (a same-scene split-undo changes
   the body under the same id) and the novel. The page dismisses on any of the three
   changing; the active-only derivation above makes a stale render impossible in the gap
   before the effect runs.
4. **Zen entry, at the commit that stands zen (lead-set ruling R5, point picked by
   builder-check finding 9).** Dismissal happens when `zen` actually becomes true — not at
   `requestZenEntry`, whose flush can fail and leave the writer in the desk with a
   proposal the flush already stills (during that window `zenBusy` locks acceptance, §8.4,
   and the proposal simply waits). The desk editor unmounts in zen; decorations do not ride
   the swap, and the dock — the proposal's birthplace — is absent in the room. The
   alternative (rebuilding the decoration in the zen instance) is live code for an undrawn
   surface; §12 Q3 asks the owner only if they want it.
5. **A continuation stream begins, or a sink door is reached again** — mutual exclusion
   (§8.8) with its timing pinned there. One provisional ever stands; the dock's doors are
   globally hidden while one does (§8.1), so a second door-click is unreachable from the
   dock by construction.
6. **Conversation end/switch does *not* dismiss (lead-set).** The proposal's text is frozen
   at door-click (§8.2); ending the conversation afterwards cannot un-capture it.

**Conflict while standing (ruling R6).** Because the preview never saves, no
`body_version` can move under a standing proposal from our own writes. The two ways the
underlying text can change are both covered above (local edit → dismiss; scene/epoch/zen
swap → dismiss). Another tab's save cannot move local document positions; if it surfaces
later, it does so after acceptance through the autosave's existing 409 conflict face
(`EditorColumn` conflict + overwrite door) — no new face is invented for the sink.

### 8.6 Keyboard contract and focus choreography (corrected by the builder check)

The proposal joins the editor's existing capture-phase contract (`SceneEditor.tsx`):

- **Door-click focuses the prose at the anchor** (lead-set ruling R3 — undrawn, forced by
  the mechanics): the click happens in the dock, but Tab/Esc only mean accept/reject «while
  the prose has the floor». So creating a proposal restores editor focus with the selection
  at the captured anchor (insert: caret; replace: the original range still selected, under
  its strike decoration). The writer's hands never leave the keyboard flow they were in.
- **Tab accepts, Esc dismisses, in capture phase, while the event target is inside the
  prose** — the continuation listener's exact shape, including its stand-downs: a foreground
  overlay (dialog, drawer menu, leave guard, split panel) owns the press first (#1012) and
  the proposal waits for the next one. **While a sink proposal stands, Tab accepts wherever
  the caret stands in the prose** (lead-set ruling R4): the continuation restricts Tab to its
  tail seat because Tab there is list-indent in ordinary typing; a standing sink proposal is
  a state the writer just invoked by door-click, and the drawn bar names Tab unconditionally
  (tiles 1–2). The cost — list indent is unavailable until Esc — is stated, and §12 Q2 gives
  the owner the restricted-seat alternative. Tab pressed while focus stands on the proposal
  bar's own buttons is *not* intercepted (the bar is outside `.workspace-prose-live`): it
  moves focus onward in the chrome, as Tab does everywhere else.
- **Mod+Enter (Cmd/Ctrl+Enter) also accepts** from anywhere in the prose — both are the live
  ghost pill's exact equivalents (`GhostPending` docblock: Tab at its seat, Mod+Enter
  anywhere, Enter on the focused pill). The sink bar's accept button focused → Enter/Space
  activates it by ordinary button semantics. All undrawn on the sink sheet, all decided
  elsewhere (audit item 8).
- **Reject refocuses** (§8.4 last pin): Esc-reject is already in the prose; button-reject
  refocuses the editor with the selection reset to the captured anchor (tile 4's caret).
- **Announcements** follow the ghost-voice precedent (#900): a visually-hidden live region,
  empty at mount, speaks at each transition (proposal standing / accepted / rejected); the
  ghost preview itself is not a live region (a mounted-populated `role="status"` never
  speaks, and delta-style readout is spam). New catalog sentences for the transitions are
  the builder's keys (§8.9); the *pattern* is landed code.
- **Screen-reader name for the preview:** the action bar's buttons carry their keycap hints
  as visible text plus `aria-keyshortcuts` (`Tab`, `Mod+Enter` tokens — the pill's
  precedent); the struck original remains readable as text (a decoration class, not
  removal), so a reader can still hear what would be replaced.
### 8.7 The doors predicate and the edges the sheet does not draw (rulings; predicate corrected by the builder check)

**The doors predicate, enumerated** (builder-check finding 6 — tile 5's disabled face is the
drawn contract; every conjunct is page-knowable state):

- *Insert* enabled ⟺ an editor instance is live (§8.2.1 state non-null) **and** the editor is
  editable **and** no split panel stands **and** zen is not standing/transitioning
  (`zenBusy`). *Replace* additionally ⟺ the live selection is non-empty (§8.2.2).
- The **split lock is `SceneEditor`-internal** today (`splitDraft` is not in the page's
  `overlayOpen`), so the editor reports it up: a new `onSplitPanel(open)` callback fired on
  panel open/close (the same two seams that already maintain `splitOpenRef`) feeds the
  page's predicate. Without it the dock would stay clickable behind an open split panel.
- `zenBusy` is page-known; during the async zen-entry flush the doors already read disabled
  through it, which is what makes §8.5.4's wait-out-the-flush safe.
- **Mobile `inert` is excluded from the predicate on purpose:** the editor beneath the
  mobile drawer is inert but `isEditable` stays true (builder-check finding 6iii). Reading
  «locked» as inert would disable the doors on mobile and make ruling R9 below unreachable;
  the pin is: inert does not disable, non-editable does.

**The edges:**

- **Empty editor:** insert at the caret works (§8.4 last pin). Replace is unreachable
  (empty selection → door disabled, tile 5's rule).
- **No live editor (empty chapter, no active scene):** both doors disabled (lead-set extending
  tile 5: no target, no door — «Kein Ziel» generalized). The instance state is null (§8.2);
  there is nowhere honest to insert. Undrawn; the alternative (enabled door that fails on
  click) is the unreachable-face anti-goal from stage 1.
- **Locked prose:** there is no persistent read-only scene face in the desk today; locks are
  transient (zen swap, split panel — measured §7) and covered by the predicate above plus
  §8.4's refused-while-locked accept. If a future scene-lock face lands, it inherits
  «doors disabled» from this predicate.
- **Long and multi-paragraph answers (lead-set ruling R7):** the ghost renders the full
  parsed document in the flow and scrolls with the prose (the continuation preview's
  posture; no truncation, no cap — nothing cut silently, stage-1 §8.8 tile 10's rule carried
  from the dock to the prose). The dock's own long-answer face (sources bound at 35vh,
  landed) is untouched.
- **Mobile/touch (lead-set ruling R9; undrawn — gap-ledger row 15: the desktop drafts carry
  no phone claim).** Door-click inside the mobile drawer creates the proposal but does **not**
  steal focus into the inert editor beneath the drawer (R3's focus move is desktop-only;
  there is no floor to take while the drawer stands). The writer closes the drawer and
  finds the ghost + action bar in the prose, buttons touchable (they are real buttons, drawn
  at the dock's h-7 touch size). Tab/Esc simply do not exist there; the buttons are the
  mobile equivalents, as drawn. A dock-mirrored accept bar for mobile would be new chrome
  needing a drawing — §12 Q4 asks, recommendation against. This behavior is **in scope with
  its own E2E receipt** (§8.11 item 9), not deferred.
- **Zen:** doors unreachable (no dock in the room — composition, measured §7); a proposal
  standing at zen entry is retired at the commit (§8.5.4). Nothing sink-shaped renders in zen.
### 8.8 Coexistence with the continuation ghost (timing pinned by the builder check)

One provisional at a time. The two directions have different safe moments because a
continuation `start()` flushes the autosave asynchronously before its stream begins
(`workspace.ts` ≈l.984) and silently aborts on a failed flush:

- **Sink door-click → continuation dies immediately.** Creating a sink proposal dismisses
  the continuation ghost (abort included) in the same beat — the writer's newest explicit
  intent, the same reason `start()` replaces a standing ghost today.
- **Continuation ask → sink dies when the stream begins, not at the ask.** During the
  save-first flush both may stand briefly: the sink proposal is doc-untouched and the flush
  writes only the writer's own body, so nothing corrupts; if the flush fails, no stream
  begins and the sink proposal survives untouched (dismissing at the ask would lose the
  writer's proposal to a refusal that never reached the wire). When the continuation enters
  its streaming phase, the sink proposal is dismissed. Symmetrically, accepting the sink
  proposal inside that window emits a body change, whose `handleBodyChange` dismissal
  aborts the pending continuation ask — the newest intent still wins, by the landed path.

Rationale: two accept surfaces (tail pill + anchor bar) in one prose would make Tab's target
ambiguous, and the landed keyboard listener accepts only one standing proposal
(`ghost.current`). The builder pins both directions plus the flush-failure survival in tests.
### 8.9 Catalog keys (corrected by the builder check — finding 10)

The first version of this section claimed the live accept key already says «Übernehmen».
It does not: `writing.workspace.ghost.accept` is «Vorschlag übernehmen» (de) / "Accept
suggestion" (en) — the longer pill label, pinned by the ghost's own tests. Reusing it would
deviate from the drawn sink bar, whose label is «Übernehmen». Settled:

- `writing.chat.insertAtCursor` — «Am Cursor einfügen»
- `writing.chat.replaceSelection` — «Auswahl ersetzen»
- `writing.chat.acceptProposal` — «Übernehmen» (new; the drawn word, sink-only)
- `writing.workspace.ghost.discard` — «Verwerfen» (**reused**: the drawn word is identical
  in all three catalogs, verified)

Plus transition-announcement keys for §8.6 (builder names them in the same family style).
The asymmetry is deliberate and narrow: one reused key where the word matches exactly, one
new key where reuse would change the drawn label. The `Tab`/`Esc` keycaps remain glyphs.
### 8.10 Light and dark

Every face exists in both: `wc-sink` and `wc-sink-dark` carry label-for-label identical text
(re-measured 2026-12-12 by diff of extracted text — identical, 108 lines each; the ledger
recorded the same measurement). The port rides the shell token ladder like stage 1; no
dark-specific sink chrome is invented. The E2E asserts accessible on both themes, as stage
1's leg does.

### 8.11 What the E2E leg proves (the surface's receipt; observability corrected by the builder check)

Extended in `app/capabilities/writing/e2e/test_chat_dock_e2e.py` (the stage-1 leg's file and
pattern: real stack, fake only at provider boundaries, `assert_accessible` light+dark),
seeded as stage 1 seeds (one scene with known prose, one corpus passage). Observation
methods ride landed precedents: scene-PUT watching with payloads (`test_continuation_e2e.py`
≈l.178–232, extended from URL-only to `post_data_json`), debounce negatives waited out past
`AUTOSAVE_DELAY_MS` (`test_zen_e2e.py` precedent), DB body reads (`helpers.py`), DOM selection
reads (`test_editor_e2e.py` precedent). **Watcher discipline:** the PUT watcher's counters
reset only after seeding/typing PUTs have settled, or the negative assertions below are
vacuous.

1. Doors: finished last answer shows «Am Cursor einfügen» + «Auswahl ersetzen» beside
   «Neu generieren»; with an empty caret, replace is disabled (tile 5) and insert enabled;
   selecting prose enables replace. After regenerate, only the newest answer carries doors.
2. Insert preview: clicking «Am Cursor einfügen» with the caret mid-paragraph draws the ghost
   inline at the caret (tile 1), and — the strong form, builder-check finding 8 — **zero
   scene PUTs land while the proposal stands** (waited past the debounce), not merely no PUT
   carrying the answer text: an identical-body PUT would advance `body_version` and break
   §8.3's «autosave sees nothing». The dock actions row is gone (tiles 1–2).
3. Replace preview: with a selection, «Auswahl ersetzen» draws ghost-over-struck (tile 2);
   zero PUTs, as in 2.
4. Accept by Tab, by Mod+Enter, and by button: exactly one scene PUT lands, its payload
   carrying the spliced body (inserted text in place / original gone) (tile 3); DOM caret
   stands after the inserted text; reload persists the accepted body.
5. Reject by Esc and by button: body bytes on the wire identical to before the door-click
   (no PUT at all), and the DOM selection restored — for replace, the original range
   selected again (`window.getSelection()` reads) — the exactness receipt (R2). The
   button-reject leg is the one that proves §8.4's refocus pin; the unit leg alone cannot
   (jsdom has no focus fidelity).
6. Undo after accept: one Ctrl+Z reverts a replace-accept wholly (original back), autosave
   lands the reverted body, reload shows it. **Including the grouping trap:** type a
   character immediately before accepting (<500 ms, adjacent) — one undo must still revert
   only the acceptance (`closeHistory`, §8.4). The deterministic half of this receipt (fake
   clock) may live in the unit leg; the E2E leg asserts the user-visible sequence.
7. Dismissals: typing dismisses the proposal (ghost gone, typed text stands); scene switch
   dismisses it; it never renders in the other scene. (Epoch-bump dismissal from §8.5.3 is
   unit-pinned; a split-undo E2E leg for it is the builder's call if cheap.)
8. Stopped/streaming: no doors on the streaming bubble or the stopped partial (stage-1 faces
   extended, not duplicated).
9. Mobile (in scope, ruling R9 — `test_mobile_e2e.py` additions or a mobile-viewport test in
   the chat leg, builder's seat): open the dock drawer, click a door, close the drawer —
   the ghost and its action bar stand in the prose; tapping «Verwerfen» restores the exact
   body with zero PUTs.
## 9. What stage 2 deliberately does not change

- The wire, the tables, the prompt keys, the sources frames: untouched (no backend, §3).
- The continuation ghost's faces, seat rule and pill: untouched except the mutual-exclusion
  dismissals (§8.8), which are one `dismiss()` call in each direction.
- The dock's transcript, sources placement (above streaming, below finished), list, stop and
  regenerate semantics: stage 1's, untouched. Post-reload sources absence (ledger row 18)
  stands as accepted.

## 10. Appendix — the Stitch coverage audit (first-class deliverable)

Verdicts: **DRAWN** (name the screen/tile) · **DECIDED** (name the spec/decision/code fact
that settles it) · **GAP** (nothing draws or decides it — disposition in the right column:
lead-set ruling §8.x, or owner question §12). Tiles are `wc-sink` unless named otherwise.

| # | Item stage 2 needs | Verdict | Evidence / disposition |
|---|---|---|---|
| 1 | Insert at caret | DRAWN | Tile 1 (ghost inline at mid-paragraph caret); door on `wc-dock` + tiles 3–5. |
| 2 | Replace selection | DRAWN | Tile 2 (ghost over struck original, left rule). |
| 3 | Append-to-tail as its own act | GAP | No append door/tile anywhere. Disposition: ruling R8 — no third door; insert-at-tail-caret is the writer's placement (§3). |
| 4 | Proposal preview, inline in prose | DRAWN | Tiles 1–2 (in-flow ghost; replace adds struck original beneath). No side-by-side/diff pane is drawn or needed. |
| 5 | Accept surface: «Übernehmen» button + Tab keycap | DRAWN | Tiles 1–2 action bar (real buttons with `<kbd>`). |
| 6 | Reject surface: «Verwerfen» button + Esc keycap | DRAWN | Tiles 1–2 action bar. |
| 7 | Pointer equivalents of Tab/Esc | DRAWN | The same two buttons are the clicks (tile 1–2 markup: `<button>`). |
| 8 | Other keyboard equivalents (Mod+Enter; Enter on focused accept) | GAP→DECIDED | Undrawn on the sheet; decided by the live ghost pill's equivalents (`GhostPending`). Adopted §8.6. |
| 9 | Reject of an *insert* restores prior text + caret | DRAWN | Tile 4 (ghost gone, caret at the insertion point). |
| 10 | Reject of a *replace* restores original text + selection | GAP | Tile 4 shows no replaced original; no tile draws replace-reject. Ruling R2 makes it exact by construction (§8.3); §12 Q1 asks whether the owner wants a drawn tile anyway. |
| 11 | Accepted end-state, insert | DRAWN | Tile 3 (ordinary prose, caret after the inserted text). |
| 12 | Accepted end-state, replace | GAP | Not distinctly drawn (tile 3 reads as insert-accept). Inferred from tiles 2+3; §12 Q1 (same question as #10). |
| 13 | Undo after accept | GAP→DECIDED | Undrawn; PM history (`undoRedo` in the live StarterKit set, measured) + one-transaction pin **with `closeHistory`** against PM's 500 ms grouping (builder check). §8.4, receipt §8.11.6. |
| 14 | Sink a still-streaming answer | GAP→DECIDED | Undrawn; stage-1 §8.8 tile 4 + landed `showActions` gate (no streaming). §8.1. |
| 15 | Sink a stopped answer | GAP→DECIDED | Undrawn; landed stopped face carries no actions row. §8.1. |
| 16 | Doors on non-last (older) answers | GAP | Undrawn. Ruling R1 (last-only, seam symmetry) §8.1. |
| 17 | Doors hidden while a proposal stands | DRAWN | Tiles 1–2 dock: sources only, no actions row; tiles 3–5: row back. Gate ruled global (§8.1). |
| 18 | Long answer as proposal | GAP | Sink sheet's answer is one sentence; `wc-states` tile 10 is the dock's long answer, not a ghost. Ruling R7 (full ghost in flow, scrolls) §8.7. |
| 19 | Empty editor | GAP→DECIDED | Undrawn; continuation empty-scene accept precedent + builder pin §8.4/§8.7. |
| 20 | No selection → replace disabled, insert live | DRAWN | Tile 5 («Kein Ziel»: `disabled` + `aria-disabled` + muted on replace; insert enabled). |
| 21 | No editor / no active scene | GAP | Undrawn. Ruling: both doors disabled (§8.7). |
| 22 | Locked / read-only editor | GAP→DECIDED | Undrawn; transient locks measured (§7); `GhostPending` locked-pill precedent. §8.4/§8.7. |
| 23 | Focus after accept | DRAWN | Tile 3 caret directly after inserted text. |
| 24 | Focus after reject (insert) | DRAWN | Tile 4 caret at insertion point. |
| 25 | Focus creation path door-click → prose floor | GAP | Undrawn (the click is in the dock; Tab/Esc live in the prose). Ruling R3 (§8.6). |
| 26 | Sources placement on inserted text | DRAWN (by absence) | Tiles 1+3 editor prose carries no source marks; sources stand in the dock block (tiles 1–5, `wc-dock`). §3. |
| 27 | Text changed while proposal stands (typing) | GAP→DECIDED | Undrawn; G4 typing-dismissal precedent (`handleBodyChange`). §8.5.2. |
| 28 | Text changed by another tab / refetch | GAP | Undrawn. Ruling R6 (no save before accept; existing autosave conflict face after) §8.5. |
| 29 | Scene switch while standing; sink into non-active scene | GAP→DECIDED | Undrawn; continuation scene-retirement precedent. §8.5.3, §8.2.3. |
| 30 | Second proposal while one stands | GAP | Undrawn and unreachable from the dock (item 17, global gate). Ruling: one at a time (§8.5, §8.8). |
| 31 | Coexistence with continuation ghost | GAP | Undrawn. Ruling: mutual exclusion (§8.8). |
| 32 | Touch / mobile | GAP | No mobile sink tile (ledger row 15). Ruling R9 (drawer close reveals bar; buttons are the equivalents) §8.7; in scope with E2E receipt §8.11.9; §12 Q4. |
| 33 | Zen mode | GAP | Undrawn; dock absent in zen (measured). Ruling R5 (retire on entry) §8.5; §12 Q3. |
| 34 | Multi-paragraph / marked-up answer content | GAP→DECIDED | Sheet's answer is one plain sentence; live pending-preview parsed-profile precedent (`SceneProse` + `sceneDocFromText`). §8.3. |
| 35 | Light/dark parity of every face | DRAWN | `-dark` sheet exists; extracted text re-diffed identical 2026-12-12 (108 lines). §8.10. |
| 36 | Ghost contrast (draft's opacity-50) | DECIDED (overrides literal) | Live ghost AA correction (measured ~3.2:1 → full ink 6.1:1) + ledger row 12. §4, §8.3. |
| 37 | Accept construction at an inline caret | GAP→DECIDED (builder check) | Undrawn as mechanism; closed-slice `insertContentAt` throws inline (probed `@tiptap/core@3.35.0`). Open-slice raw transaction pinned §8.4. |
| 38 | Proposal-bar placement/focusability | GAP→DECIDED (builder check) | Widget-nested buttons unproven and axe-risky; React bar outside the textbox at the ghost seat pinned §8.3. |
| 39 | Reject-by-button focus restoration | GAP (builder check) | Tile 4 draws the end-state, not the path. Refocus-to-anchor pin §8.4/§8.6; E2E receipt §8.11.5. |

## 11. The gaps, plainly

Three kept GAPs need no drawing to be buildable because the mechanism ruling settles them
(items 3, 16, 21, 28, 30–33 above); two clusters are put to the owner in §12 because a
drawing *could* settle them and the sheet's silence is total: **replace-reject restoration
and replace-accepted end-state** (items 10, 12 — tile 3/4 read only as the insert flow), and
**the mobile proposal moment** (item 32). Nothing in this design invents a drawing for them.

## 12. Questions for the owner (phase-1 stop point)

- **Q1 — Draw the replace pair, or accept the ruling?** No tile draws «replace rejected:
  original + selection back» or «replace accepted» as its own end-state (audit items 10, 12).
  Options: (a) build on ruling R2 as designed (doc-untouched preview makes restoration exact;
  end-state is tile 2's ghost ordinary + struck gone) with no new Stitch round;
  (b) commission a small Stitch correction (two tiles) before building.
  **Recommendation: (a)** — the mechanism, not a drawing, is what guarantees the restore, and
  the E2E receipts (§8.11.5) prove it either way. If (b), tasks touching §8.3–8.4 wait for
  the correction.
- **Q2 — Tab scope while a proposal stands.** Ruling R4: Tab accepts anywhere in the prose
  (drawn bar names Tab unconditionally; list-indent Tab is unavailable until Esc).
  Alternative: continuation-style restricted seat (Tab only at a caret seat; Mod+Enter
  elsewhere). **Recommendation: keep R4** — simpler contract, matches the drawn keycap,
  and the proposal only stands because the writer just invoked it by door-click.
- **Q3 — Zen entry retires a standing proposal silently (R5).** Alternative: rebuild the
  decoration in the zen editor (code for a surface the sheet never drew). **Recommendation:
  retire.** No build task is blocked unless the owner picks the rebuild.
- **Q4 — Mobile: proposal reveals on drawer-close (R9).** Alternative: mirrored
  accept/reject bar in the mobile dock — new chrome needing a new drawing (owner's Stitch
  call, not this phase). **Recommendation: R9.**

Full approval of this design (with Q1–Q4 answered) gates phase 2: moving this file and its
plan into `docs/superpowers/specs/` + `docs/superpowers/plans/`, then the Lane A build.

**Resolutions (owner, 2026-12-12):**

- **Q1 resolved 2026-12-12:** build the replace pair as designed — ruling R2 accepted, no new Stitch tiles.
- **Q2 resolved 2026-12-12:** Tab accepts anywhere in the prose while a proposal stands (ruling R4 accepted).
- **Q3 resolved 2026-12-12:** entering zen retires the standing proposal (ruling R5 accepted).
- **Q4 resolved 2026-12-12:** mobile shows the proposal when the chat drawer closes; its buttons are the equivalents (ruling R9 accepted).
## Appendix C — Builder-check settlements (2026-12-12)

One fresh subagent (`opencode-go/muse-ember-1.1-free`, read-only) attacked this draft against
the measured code at `44c2554df`, including probing the fetched TipTap/ProseMirror
distributions. Settlements, each folded into the section named:

1. Closed-slice accept throws inline — raw open-slice transaction, no focus-end (§8.4).
2. Buttons-in-widget unproven/axe-risky — ghost widget only, React bar outside textbox (§8.3).
3. History 500 ms grouping — closeHistory on every accept; fast-typing receipt (§8.4, §8.11).
4. Scene/epoch/novel identity — active-only page derivation, dismiss on any change (§8.5).
5. Dock route unreachable by props — sink rides ChatHost into merged ChatController (§8.2).
6. Split lock invisible at page level — onSplitPanel report-up; enumerated doors predicate,
   mobile inert excluded (§8.7).
7. Reject-by-button focus — both paths refocus to captured anchor; E2E receipt (§8.4, §8.11).
8. E2E observability — zero-PUT negatives with watcher reset, payload assertions (§8.11).
9. Timing ambiguities — zen retire at commit; sink dies at continuation stream-begin;
   global doors gate; floating bar suppressed (§8.1, §8.3, §8.5, §8.8).
10. Accept catalog wording was wrong («Vorschlag übernehmen») — new acceptProposal key;
    discard reused (§8.9).
