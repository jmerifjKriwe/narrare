# Free Chat Stage 2 Implementation Plan — the prose sink

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The finished chat answer lands in the scene prose as a provisional proposal: «Am Cursor einfügen» / «Auswahl ersetzen» on the last finished answer create a doc-untouched ghost preview at the captured anchor (inline at the caret; ghost-over-struck for replace), Tab/«Übernehmen» accepts it in one open-slice, history-closed transaction through the autosave path, Esc/«Verwerfen» rejects it restoring text and selection exactly — light and dark, mobile drawer included, no backend change.

**Architecture:** Writing capability only. A page-owned sink controller (`useProseSink` beside `useContinuation` in `workspace.ts`) holds the standing proposal `{sceneId, epoch, novelId, from, to, kind, text}`; the dock reaches it through `ChatHost` merged into `ChatController` (props cannot cross the lazy dock route). `SceneEditor` renders the ghost as a widget decoration (imperative DOM from the parsed nodes, auto-clearing on `docChanged`) and the accept/reject bar as a React sibling outside the textbox anchored at the ghost seat (the floating-bar machinery). Acceptance is a raw PM transaction built by the editor: open-slice replace of the anchor range, `closeHistory` meta, selection set to the inserted end; the emission rides the landed `onUpdate → handleBodyChange → autosave` path.

**Tech Stack:** React + TipTap 3.35 / ProseMirror (`@tiptap/pm/{state,model,view,history}`) · canonical `scene-prose/2` via `sceneDoc.ts` · vitest (jsdom) · Playwright E2E on the real stack, fake providers only at their boundaries.

**Spec:** `docs/superpowers/specs/2026-12-12-free-chat-stage2-design.md` (moved there in phase 2 after owner approval; until then the plan's companion is `~/.opencode/plan/2026-12-12-free-chat-stage2-design.md`). Design authority: `docs/design/stitch/screens/writing/writing-chat-prose-sink-states*` light+dark, `writing-chat-dock*` door row; gap ledger `docs/design/stitch/gaps/2026-12-11-free-chat.md`.

## Global Constraints

- Standing rules (`docs/_shared/CONSTRAINTS.md`): writing capability only, no cross-capability imports; text in all three writing catalogs (de/en/fr), sorted, same keys, du/tu; a surface ships only with its E2E leg in the same commit; no skipped/re-rolled tests.
- **Lane A.** One implementer + one independent (review-only) reviewer per task, whole-branch review at the end, push after every green task. **Every dispatch names `opencode-go/muse-ember-1.1-free` explicitly** (implementer and reviewer alike); one subagent at a time; UI work is never done inline by the coordinator. Nothing committed before its review is green.
- **Blocking owner questions (spec §12):** Q1 (drawn replace pair or ruling) blocks Tasks 2–3; Q2 (Tab scope) blocks Task 2's keyboard step; Q3 (zen rebuild vs retire) blocks Task 3's zen leg; Q4 (mobile dock-mirrored bar) blocks Task 3's mobile leg. If the owner approved the design incl. rulings R2/R4/R5/R9, all four are unblocked — owner answered 2026-12-12 with the recommended variants (spec §12 resolutions) — unblocked.
- **Re-measure first:** this plan and spec were measured at `narrare/main` `44c2554df`. Before Task 1, fetch `narrare`, sync the branch base (merge, never force), and re-verify the cited lines (`ChatDock.tsx` seam, `SceneEditor.tsx` ghost/floating-bar/keyboard seams, `WorkspacePage.tsx` host mount + epoch, TipTap version in `pnpm-lock.yaml`); correct drift in the sync commit's review.
- Commits: conventional; `feat(writing)` commits carry the task's real one-line `User-visible:`; agent commits end with trailer `Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)` via `git commit --trailer`. No `--no-verify`, no force push. The final PR title is plain language naming the change, never conventional (AGENTS.md §Git); `Closes #869` only in Task 3's commit (the sink completes there).
- **No backend.** No endpoint, frame, schema or generated-file change is owed; if a diff touches `web/lib/api/*` generated outputs, something went wrong — stop.
- **Nothing invented:** the door set is exactly the two drawn doors; no append door, no source marks on prose, no streaming-ghost for the sink. Ghost ink rides the live full-strength face, not the draft's literal opacity-50 (AA, spec §4).
- E2E honesty: real server/Postgres/browser, fakes only at provider boundaries under `NARRE_ALLOW_FAKE=1`; hand-made contexts repeat `locale: "de-DE"`; one E2E stack at a time; gates count only when their output was read.
- Known traps from the builder check (spec Appendix C) are load-bearing in every task below: closed-slice insertion throws inline; prosemirror-history groups within 500 ms unless `closeHistory`; `focus("end")` teleports; the split lock is invisible at page level until reported; `ghost.accept` ≠ «Übernehmen».

## Review Focus

1. **Unaccepted text reaching the wire** — a preview that saves (identical-body PUTs included) breaks the proposal contract; receipts assert *zero* scene PUTs while standing, watcher reset after seeding settles (Tasks 2–3).
2. **Accept-undo grouping** — typing adjacent text <500 ms before accepting must still undo as one step (accept only); `closeHistory` pinned, seeded-editor-only receipts mask it (Task 3).
3. **Wrong-scene/epoch anchoring** — a proposal surviving a scene switch, same-scene epoch bump (split-undo), or novel switch would decorate/accept against a foreign document (Tasks 1–2).
4. **Replace-reject exactness** — original text *and* its selection restored after both Esc and button reject; the button path drops DOM focus unless the reject refocus pin holds (Task 2).
5. **A second provisional** — continuation ghost and sink proposal co-standing makes Tab ambiguous; both dismissal directions + the flush-failure survival are pinned (Task 3).

---

### Task 1: The sink controller, the editor seam, and the two doors

**Files:**
- Create: `app/capabilities/writing/web/chat/chatSinkState.ts` (pure: proposal type, anchor capture, doors predicate)
- Create: `app/capabilities/writing/web/chat/chatSinkState.test.ts`
- Modify: `app/capabilities/writing/web/workspace.ts` (`useProseSink` beside `useContinuation` ≈l.906; `SinkController` interface beside `Continuation` ≈l.784)
- Modify: `app/capabilities/writing/web/chat/chatState.ts` (`ChatController` gains the sink fields); `app/capabilities/writing/web/chat/ChatDock.tsx` (`ChatHost` accepts `sink`, merges; `ChatAnswerActions` gains door props; `showActions` gains `&& !sinkStanding`; `StoredTurn` binds the turn's text); `app/capabilities/writing/web/chat/useFreeChat.ts` (no behavior change unless the merge needs it)
- Modify: `app/capabilities/writing/web/EditorColumn.tsx` (forward `onReady` + `onSplitPanel` from `SceneEditor`); `app/capabilities/writing/web/SceneEditor.tsx` (`onSplitPanel` callback fired in `openSplit`/`closeSplit` beside `splitOpenRef` maintenance — no other behavior)
- Modify: `app/capabilities/writing/web/WorkspacePage.tsx` (editor instance **state** via `onReady`; `splitLocked` state; `useProseSink` wired with sceneId/epoch/novelId/editor/splitLocked/zenBusy; propose wrapper dismissing the continuation; `<ChatHost sink={…}>`)
- Modify: `app/capabilities/writing/web/i18n/{de,en,fr}.json` (`writing.chat.insertAtCursor`, `writing.chat.replaceSelection`, `writing.chat.acceptProposal`, sink transition announcements — builder names the last three keys in the `writing.chat.*` family)
- Test: `app/capabilities/writing/web/chat/ChatDock.test.tsx` (fake controller gains sink fields; door faces), `app/capabilities/writing/web/workspace.test.tsx` (hook: capture, dismissal on scene/epoch/novel change, predicate), extend `app/capabilities/writing/e2e/test_chat_dock_e2e.py`

**Interfaces:**
- Consumes: `useContinuation`'s dismissal pattern (`workspace.ts` ≈l.994: dismiss on `sceneId` change), `ChatController` (`chatState.ts` ≈l.48), the `ChatHost` context (`ChatDock.tsx` ≈l.24–30, mounted `WorkspacePage.tsx` ≈l.1221), `SceneEditor`'s `onReady` prop, the page's `sceneEpoch` (autosave key).
- Produces (Tasks 2–3 rely on these exact names):
  - `SinkProposal { sceneId: string; epoch: string; novelId: string; from: number; to: number; kind: "insert" | "replace"; text: string }`
  - `SinkController { proposal: SinkProposal | null; canInsert: boolean; canReplace: boolean; propose: (kind, text: string) => void; dismiss: () => void }` — `propose` captures the anchor from the live editor state and is a no-op without an instance or while locked; the hook dismisses on sceneId/epoch/novelId change itself (page passes all three).
  - `ChatController` gains `sinkStanding: boolean; sinkCanInsert: boolean; sinkCanReplace: boolean; sinkInsertAtCursor: (text: string) => void; sinkReplaceSelection: (text: string) => void`. `ChatHost({ novelId, sink, children })` merges the sink fields over `useFreeChat`'s controller with an inert default when `sink` is absent (host-less tests keep working by extending their fake).
  - `ChatAnswerActions({ onRegenerate, onInsertAtCursor, onReplaceSelection, canInsert, canReplace })` renders the three drawn buttons in drawn order/dress; callers pass nothing while `sinkStanding` (the `showActions` conjunct hides the row).
  - Doors predicate (pure, in `chatSinkState.ts`): insert ⟺ instance ∧ editable ∧ ¬splitLocked ∧ ¬zenBusy; replace ⟺ insert ∧ selection-non-empty. Mobile `inert` is not an input.

- [ ] **Step 1: Failing tests — predicate, capture, hook dismissals**
  `chatSinkState.test.ts`: the predicate matrix (each conjunct flips its door; inert is not consulted); `captureAnchor` from a fake selection state (caret → `from==to`; range → both). `workspace.test.tsx`: `useProseSink` — `propose` with a stub editor captures the stub's selection + scene/epoch/novel; changing sceneId (and separately epoch, novelId) dismisses; `propose` no-ops with no editor and while `splitLocked`; selection-empty mirror flips `canReplace` when the stub editor's selection changes. `ChatDock.test.tsx`: doors render with data-testids `chat-insert-at-cursor` / `chat-replace-selection`, replace `disabled` at empty selection, the whole actions row absent while `sinkStanding`, door clicks call back with the turn's text. Run: `pnpm --dir web exec vitest run app/capabilities/writing/web/chat/chatSinkState.test.ts app/capabilities/writing/web/chat/ChatDock.test.tsx app/capabilities/writing/web/workspace.test.tsx` — expected FAIL (names do not exist).
- [ ] **Step 2: Implement the pure state and the hook**
  `chatSinkState.ts`: types, `captureAnchor(selection, identity)`, `sinkDoorsEnabled(...)`. `useProseSink` in `workspace.ts`: instance state subscription (selection-mirror via the editor's transaction/selection events, resubscribing per instance), dismissal effects on sceneId/epoch/novelId, `propose` guard. Mirror `useContinuation`'s posture (page-owned, dismissal is a callback, no editor rendering here).
- [ ] **Step 3: Implement the seam and the doors**
  `SceneEditor`: `onSplitPanel?: (open: boolean) => void` fired in `openSplit` (after `splitOpenRef.current = true`) and `closeSplit` (after it clears) — nothing else changes. `EditorColumn`: forwards `onReady` + `onSplitPanel`. `WorkspacePage`: `const [editor, setEditor] = useState<Editor | null>(null)` fed by `onReady` (null on unmount clears it), `splitLocked` state, `useProseSink({ sceneId: activeEntry?.scene.id ?? null, epoch: sceneEpoch, novelId, editor, splitLocked, zenBusy: zenTransition })`; the propose wrapper passed to `ChatHost` dismisses the continuation first (spec §8.8 direction 1). `ChatHost` merges; `ChatDockView.showActions` gains `&& !controller.sinkStanding`; `StoredTurn` binds `turn.text` into the door callbacks. Catalog keys in de/en/fr (de: «Am Cursor einfügen», «Auswahl ersetzen», «Übernehmen»; announcements are the builder's sentences).
- [ ] **Step 4: E2E leg, part 1 — the door faces**
  In `test_chat_dock_e2e.py`: finished answer shows both doors beside «Neu generieren»; empty caret → replace disabled, insert enabled (tile 5); selecting scene prose enables replace; after regenerate only the newest answer carries doors; clicking insert hides the actions row while standing and a reload (state is in-memory) brings the doors back. `assert_accessible` light+dark on the dock face with doors.
- [ ] **Step 5: Verify, review, commit**
  `just check`; the three vitest files from Step 1; `just test-e2e-file app/capabilities/writing/e2e/test_chat_dock_e2e.py`. Reviewer (fresh, `opencode-go/muse-ember-1.1-free`, review-only) against spec §8.1–8.2, §8.7 predicate; fix round + scoped re-review. Commit: `feat(writing): the finished answer offers insert-at-cursor and replace-selection` — `User-visible: A finished Narratrix answer in the dock now offers to insert its text at the caret or replace the selection; the replace door stays disabled until prose is selected.` Push `narrare`.

**Dispatch:** implementer (`general`, `opencode-go/muse-ember-1.1-free`), then reviewer (same model, review-only). One at a time.

---

### Task 2: The proposal preview and exact rejection

**Files:**
- Modify: `app/capabilities/writing/web/SceneEditor.tsx` (sink widget plugin + anchored proposal bar + keyboard/reject choreography; floating bar suppressed while a sink stands)
- Modify: `app/capabilities/writing/web/EditorColumn.tsx` (pass `sink` through); `app/capabilities/writing/web/ZenMode.tsx` (explicitly no sink prop — default null)
- Modify: `app/capabilities/writing/web/WorkspacePage.tsx` (derive the active-only sink prop for the desk editor: proposal matches live sceneId/epoch/novelId, else null)
- Test: extend `app/capabilities/writing/web/SceneEditor.test.tsx`; extend `app/capabilities/writing/e2e/test_chat_dock_e2e.py`

**Interfaces:**
- Consumes: Task 1's `SinkProposal`/`SinkController`; `sceneDocFromText` (`sceneDoc.ts`); the floating bar's seat machinery (`selectionAnchor`, scroll/resize subscription) in `SceneEditor.tsx`; the capture-phase keyboard listener + `overlayOpenRef` posture already in `SceneEditor.tsx`.
- Produces (Task 3 relies on these):
  - `SceneEditor` prop `sink?: SinkController` (absent in zen). Internally: a PM plugin (meta key builder-named beside `ZEN_FOCUS`) whose state is the decoration set; `apply` auto-clears on `docChanged`; sync effect dispatches the meta when `sink.proposal` changes (and clears on null). Widget spec: `ignoreMutation: true`, `stopEvent: () => true`, stable `key` per proposal identity; DOM built via `DOMSerializer.fromSchema(editor.schema).serializeFragment` over the parsed nodes, wrapped in the ghost face classes (`GHOST_PROSE` family + `scene-ghost-prose` where block rendering applies).
  - The proposal bar: React sibling of `EditorContent`, data-testids `sink-accept` / `sink-reject`, anchored under the ghost span's end rect via the seat pattern (recompute on scroll/resize/selection like the floating bar); accept disabled while `!editor.isEditable`; `aria-keyshortcuts` on accept.
  - Reject (shared by Esc and the button): `sink.dismiss()`, then refocus the editor and set the selection to the captured anchor (`commands.setTextSelection({from, to})` + focus without position). Esc joins the existing capture listener; Tab is wired in Task 3 (accept), Esc lands here.
  - Floating-bar eligibility gains `sink?.proposal == null`.

- [ ] **Step 1: Failing tests — rendering and rejection in jsdom**
  Mount `SceneEditor` with a stub sink: insert proposal → widget DOM contains the ghost text and the document JSON is byte-identical before/after; replace proposal → the original range carries the strike decoration class and the ghost widget precedes it; the bar renders with both buttons and the accept `aria-keyshortcuts`; a `docChanged` transaction (insert text via commands) clears the decorations without any page round-trip; Esc (document-level capture dispatch, the existing ghost tests' pattern) calls `dismiss` and restores the selection to the anchor; reject button click does the same incl. selection restore; locked editor (`editable=false`) → accept disabled; floating bar absent while a proposal stands. Run the SceneEditor suite — expected FAIL.
- [ ] **Step 2: Implement the plugin, widget and bar**
  Plugin exactly as Interfaces; ghost DOM from parsed nodes (paragraph-edge content unwrapped to inline flow for insert — same shaping Task 3's accept uses; block content renders as blocks). Bar anchored via generalized seat read (ghost span end rect). Keyboard: Esc branch in the existing capture listener for `sink.proposal != null`, respecting `overlayOpenRef` stand-down; reject helper shared by Esc and button. Focus choreography on creation is Task 1's page wiring + this task's editor side: when `sink.proposal` transitions null→standing, focus the editor with the selection at the anchor (desktop only — the page does not create proposals into the inert mobile editor focus path; the editor-side effect must not steal focus when `document.activeElement` is inside the mobile drawer — builder pins the guard with the mobile E2E in Task 3).
- [ ] **Step 3: E2E leg, part 2 — preview faces and exact reject**
  PUT watcher (payloads via `post_data_json`, counters reset after seeding settles): create insert proposal mid-paragraph → ghost visible inline at caret, **zero scene PUTs** after waiting past `AUTOSAVE_DELAY_MS` (1200 ms precedent), `assert_accessible` light+dark with the proposal standing; replace proposal → ghost-over-struck visible, zero PUTs; Esc reject → DB body byte-identical to pre-click, DOM selection restored (replace: original range); button reject → same assertions (this leg proves the refocus pin); typing one character dismisses the ghost (typed text stands, proposal gone).
- [ ] **Step 4: Verify, review, commit**
  `just check`; SceneEditor suite; the E2E file. Reviewer against spec §8.3, §8.5 (triggers 1–3), §8.6 reject half; fix + scoped re-review. Commit: `feat(writing): a sink proposal ghosts in the prose and rejects exactly` — `User-visible: Inserting or replacing from a chat answer now shows the proposed text ghosted in the scene with accept and discard buttons; discarding leaves the prose and the selection exactly as they were, and nothing is saved before acceptance.` Push.

**Dispatch:** implementer + reviewer, both `opencode-go/muse-ember-1.1-free`, one at a time. **Blocked by Q1/Q2 answers if the owner chose otherwise in §12** — Q2 affects only the Tab branch's seat rule (Task 3), Q1(a) assumed.

---

### Task 3: Acceptance — one open-slice transaction, one undo step, and the remaining dismissals

**Files:**
- Modify: `app/capabilities/writing/web/SceneEditor.tsx` (accept transaction builder + Tab/Mod+Enter accept in the capture listener; locked refusal)
- Modify: `app/capabilities/writing/web/workspace.ts` (`useContinuation` gains the stream-begin notification the page wires to `sink.dismiss()` — or the wiring lives in `WorkspacePage`; builder picks the seam, pins it in Interfaces at review)
- Modify: `app/capabilities/writing/web/WorkspacePage.tsx` (continuation-phase → sink dismissal effect; zen-commit retirement effect: dismiss when `zen` becomes true)
- Test: extend `app/capabilities/writing/web/SceneEditor.test.tsx` (accept matrix + history grouping); extend `app/capabilities/writing/e2e/test_chat_dock_e2e.py` (accept/undo/zen receipts); create the mobile leg in `app/capabilities/writing/e2e/test_mobile_e2e.py`

**Interfaces:**
- Consumes: Task 2's plugin/bar/reject; `closeHistory` from `@tiptap/pm/history`; `sceneDocFromText` node construction shared with the preview (one helper builds the PM nodes for both — no second parse).
- Produces:
  - `buildSinkAccept(editor, proposal): Transaction` (exported from `SceneEditor.tsx` or a sibling module — builder's seat, named here because Task 3's tests import it): open-slice (depth 1,1 at paragraph edges) `replaceWith(from, to, slice)`; block-edge/list/hr/caret-in-list/spanning cases via same-transaction split steps; `tr.setMeta(closeHistory, true)` equivalent (the history plugin's exported meta writer); selection set collapsed at the inserted end. Dismissal-first ordering: the accept handler calls `sink.dismiss()` before dispatching.
  - Keyboard: Tab (in prose, proposal standing, overlay stand-down respected) and Mod+Enter accept — same capture listener, sink branch beside the ghost branch; both refuse while `!editor.isEditable`.
  - Continuation coexistence (§8.8): sink dies when the continuation enters `streaming`; sink proposal stands through a failed save-first flush.

- [ ] **Step 1: Failing tests — the accept matrix and history**
  In `SceneEditor.test.tsx` (real editor in jsdom, serialized-byte assertions via `sceneTextFromDoc`): insert mid-paragraph merges into the paragraph (the tile-3 shape, exact bytes); insert at paragraph end; replace a mid-paragraph range; replace a whole paragraph; multi-paragraph answer text; list-bearing answer at a paragraph caret; caret inside a list item; thematic-break edge; selection spanning two paragraphs; empty scene. Each asserts expected canonical bytes and caret-after-end selection. History: type a character, accept immediately (adjacent, <500 ms — control `Date.now` where prosemirror-history reads it, the suite's existing time-mock pattern if any), one `undo()` reverts only the acceptance (typed char stands), a second undo reverts the char. Locked editor: accept attempt (command + Tab dispatch) changes nothing. Run — expected FAIL (closed-slice behavior / no closeHistory).
- [ ] **Step 2: Implement the transaction**
  One node-construction helper shared by preview and accept. `replaceWith` with `Slice` opened per edge case; split steps inside the same transaction for block edges. `closeHistory` meta on the transaction. Selection mapping to inserted end computed from the transaction's mapped positions (builder's method; receipt is the caret position in Step 1). Wire Tab/Mod+Enter in the capture listener (sink branch; the ghost branch untouched). Dismiss-first ordering.
- [ ] **Step 3: E2E leg, part 3 — accept, undo, zen, continuation, mobile**
  Continuation of `test_chat_dock_e2e.py` (watcher reset discipline from Task 2): accept by Tab, by Mod+Enter, by button — exactly one PUT each, payload body equals the expected splice, DOM caret after inserted text, reload persists; undo receipt incl. the fast-adjacent-typing variant (type + accept back-to-back, one Ctrl+Z reverts only the accept, char stands; autosave lands the reverted body); zen: standing proposal → enter zen → exit → proposal gone, body unchanged, zero PUTs throughout; continuation: sink standing → PromptBar ask whose flush fails (autosave failure drive already in the writing legs) → proposal survives; successful ask → proposal gone once streaming; sink door-click while a ghost stands → ghost gone. Mobile leg in `test_mobile_e2e.py`: drawer door-click → close drawer → ghost + bar visible in prose → tap «Verwerfen» → body byte-identical, zero PUTs (blocked by Q4 only if the owner chose the mirrored bar).
- [ ] **Step 4: Verify, review, commit**
  `just check`; SceneEditor suite; `just test-e2e-file app/capabilities/writing/e2e/test_chat_dock_e2e.py`; `just test-e2e-file app/capabilities/writing/e2e/test_mobile_e2e.py`; `just verify` (affected: writing). Reviewer against spec §8.4–§8.8 + Review Focus 1–5; fix + scoped re-review. Commit (closes the tracking issue): `feat(writing): Tab accepts the sink proposal into the scene prose` — `User-visible: Pressing Tab (or the accept button) writes the proposed chat text into the scene at the caret or in place of the selection, saved like any other edit and undone with one ordinary undo; nothing was saved before that moment.` + `Closes #869`. Push.

**Dispatch:** implementer + reviewer, both `opencode-go/muse-ember-1.1-free`, one at a time.

---

### Task 4: The records — gap ledger and feature inventory

**Files:**
- Modify: `docs/design/stitch/gaps/2026-12-11-free-chat.md` (row 17: the sink landed with stage 2, #869 closed from Task 3's commit; rows 11/15 touched only if the port settles them — they stay as-cosmetic unless the owner commissioned corrections under Q1)
- Modify: `docs/features/INDEX.md` (chat rows: verify the prose-sink line against the landed feature; flip only if it still says designed/later)
- Test: `just test-docs` (doc-paths + feature-inventory gates)

**Interfaces:** Consumes Tasks 1–3 landed. Produces: the ledger's row 17 closed by its own «How a row becomes real» rule (trigger landed → interim replaced → row updated → issue closed from the landing commit).

- [ ] **Step 1:** Update the two records; run `just test-docs` — expected PASS (the inventory gate fails loudly if a flipped row is wrong).
- [ ] **Step 2: Review, then commit.** Reviewer (same model, review-only) reads the record diff against the landed behavior. Commit: `chore(docs): record the prose sink as landed` (development documentation — hidden type, no `User-visible:` line) + trailer. Push.

**Dispatch:** implementer + reviewer, both `opencode-go/muse-ember-1.1-free`.

---

## After Task 4 — whole-branch review and pull request

Fresh independent reviewer (same model) reads the whole branch diff against the spec (audit §10 item by item, Review Focus 1–5, CONSTRAINTS) at one tree hash; one consolidated fix round; scoped re-review of the fix diff. Then `just verify all`-equivalent for the touched scope per AGENTS.md (`just verify` + the writing E2E suites incl. `test_continuation_e2e.py` and `test_editor_e2e.py` as regression). Open the PR against `narrare/main` with a plain-language title naming the change (never conventional, no phase names), body referencing the spec, this plan, #869's closure, and the §12 answers. Push first, then PR. The owner merges.

## Execution handoff

Plan complete and saved to `~/.opencode/plan/2026-12-12-free-chat-stage2-plan.md` (phase 1). Phase 2 moves spec + plan into `docs/superpowers/specs/` and `docs/superpowers/plans/` after the owner's approval of the design and the §12 answers, then executes subagent-driven per the tasks above. Recommended execution: **subagent-driven** (the workflow the repo's AGENTS.md already mandates for Lane A UI work: one implementer + one reviewer per task on `opencode-go/muse-ember-1.1-free`).