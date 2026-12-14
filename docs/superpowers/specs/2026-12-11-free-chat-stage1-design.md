# Free chat — stage 1: the conversation in the workspace dock

> **Date:** 2026-12-11 · **Status:** approved by the owner, 2026-12-11; decisions of 2026-12-11 (§5, §11 — no open question).
> **Design authority:** the six Stitch screens of the round of 2026-12-11, archived since PR #1310 at
> `docs/design/stitch/screens/writing/writing-chat-dock`, `writing-chat-dock-states` and
> `writing-chat-prose-sink-states`, each light and dark (HTML and WebP), with the gap ledger
> `docs/design/stitch/gaps/2026-12-11-free-chat.md`. Below, `wc-dock` / `wc-states` / `wc-sink`
> name those three screens in that order. Their dark faces carry label-for-label the same text as their
> light faces (compared on extracted text, 2026-12-11). Nothing on screen is invented; every drawn element is traced
> below to a wire fact, an owner decision, or a named builder task.
> **Measured against:** `narrare/main` = `8c539d2fa6ed6ef20e33f54366d061127bbe7462` (merge of PR #1310, the
> Stitch archive; re-checked 2026-12-11 for this move into the record, after the owner's approval).
> Between the measurement at `97ff766e3b5c129b5a21915f5305893fc500fe05` (merge of PR #1306) and this tip,
> `git diff --name-only` names only `ROADMAP.md`, the Stitch README, the gap ledger and the six screens —
> no code file this design cites moved, and every path:line below was re-read at this tip; the ROADMAP
> references that did drift are corrected in place (§1, §8.9, §8.12, Appendix A). Every path:line was read through
> `git show narrare/main:<path>`. The draft was first measured at `42841ee904137c8a4a32dd4c67c654ce89a07be1`
> (PR #1307); the commits between the two (the SPA-delivery and startup-hook refactor) touch none of the files this
> design cites, so no reference drifted. The brief this design descends from (`2026-12-11-free-chat-stitch-brief.md`)
> was measured at `e99f5f85b`; Appendix A names what drifted between that and `42841ee9`.
> **Not carried here:** the rename of the live assistant strings to Narratrix is its own separate change —
> `docs/superpowers/specs/2026-12-11-narratrix-rename-design.md` (its own branch). Stage 1 assumes it has landed and writes the
> name Narratrix only into its own new strings (§8.11).

## 1. Intent and why

The writing workspace's right dock carries a disabled chip today: «KI-Assistent», the ⌘J keycap, the badge
«Noch nicht verfügbar.» (`app/capabilities/writing/web/InspectorDock.tsx:241-269`; catalog
`writing.workspace.dock.assistant`/`...dock.soon`, `app/capabilities/writing/web/i18n/de.json:284,293`). The
assistant behind it exists — the sourced-answer stream of `POST /api/chat/ask` (`app/capabilities/chat/router.py:113-200`),
the session substrate with its transcript (`app/capabilities/chat/models.py:21-84`), the entity interview that rides
both — but none of it is reachable where the writer works: chat has no surface of its own
(`docs/superpowers/specs/2026-11-20-assistant-sessions-design.md:220-231`), and the roadmap's next cut is exactly
this: «the free chat with streaming and the prose sink in the workspace dock» (`ROADMAP.md:84-85`; the
approved drafts wait for their wave, `ROADMAP.md:103-108` — the former design-debt row at `:211`
resolved when PR #1310 archived the round).

Stage 1 builds the conversation: the free chat as its own dock tab beside «Wissen», with history, stop, regenerate
and sources, proven end to end through the real UI on its own. The prose sink (insert at the caret, replace the
selection) is stage 2; this document names only what stage 2 will need from stage 1 (§9).

Why two stages: the conversation is the whole hard problem the substrate already prepared — session, transcript,
prompt key, streaming seams, failure faces — while the sink is a second hard problem (provisional text, accept,
dismiss) that touches the editor. Proving the conversation alone keeps the first wave's gate small and its E2E leg
honest; the sink then lands on a base that already streams, stops and lists.

## 2. Goals

- The writer asks in the dock and watches a sourced answer stream in, with the sources block visible before the
  first token — like `POST /api/chat/ask` (CHAT-001), on the session substrate's transcript.
- A running answer can be stopped: the partial stays visible with an honest mark and nothing reaches the database.
- The last question can be answered again: «Neu generieren» appends a second answer under the one question; the transcript never shows the question twice, during streaming nor after a reload.
- The conversation survives a reload; earlier conversations can be opened, continued and ended from a list.
- The chat is user-reachable: its own dock tab through the generated dock registry, the ⌘J chip a real door (#869).
- A green E2E leg through the real UI — real server, real database, real browser, the fake only at the provider
  boundaries — proves every face the screens draw.
- Audit and usage stay honest: every provider attempt on the new stream is one `llm_calls` row, committed before
  done (`docs/superpowers/specs/2026-11-28-capability-aware-gates-design.md:99-101`).
- The surface speaks through the writing capability's catalogs in DE / EN / FR.

## 3. Non-goals of stage 1

- **The prose sink.** No insert at the caret, no replace of the selection, no provisional text with Tab/Esc — that is
  stage 2 (`docs/superpowers/specs/2026-11-20-assistant-sessions-design.md:462-464` names both in one cut; the
  owner split the build, not the design). The drawn sink screens (`wc-sink.html`, `wc-sink-dark.html`) stay
  authority for stage 2.
- **Sparring** — entity-scoped talk in a character's voice (#916's dossier area). The free chat is novel-scoped.
- **Renaming or deleting a conversation.** The list opens, continues, ends — nothing else (owner decision; the
  substrate's non-goal, `2026-11-20-assistant-sessions-design.md:122`).
- **Attachments, follow-up suggestions, a model badge, model names, invented figures.** No attachment contract
  exists on the wire (W9 ledger row 6, `docs/design/stitch/gaps/2026-11-24-entity-interview.md:86`); no follow-up
  channel (row 7, `:87`); model badges and scores stay forbidden (owner decision 5 of the brief; the omission rows
  of the brief's gap table).
- **A separate chat screen.** No `/chat` route returns; the chat capability record still carries no `path` and no
  `nav` (`app/capabilities/chat/capability.yaml:4-5`, measured; `web/lib/generated/capabilities.ts:7-12` nav is
  empty).
- **The rename of the live ARIA/interview strings** — its own change (§8.11).

## 4. Anti-goals — what would make this a failure even if it works

- **Inventing a fact on screen.** A model badge, a completion percentage, a «verifiziert» mark, a relevance score:
  the wire carries none of them, and the W9 ledger's rows 1 and 4 ruled the drafts' scores out
  (`docs/design/stitch/gaps/2026-11-24-entity-interview.md:81,84`). Counts appear only where the wire returns them.
- **A stop that stores.** Any row — a transcript turn, a partial text — written for an aborted answer breaks the
  substrate's rule «Nothing is written until the model has answered»
  (`2026-11-20-assistant-sessions-design.md:241-242`) and the owner's stop decision.
- **A regenerate that replaces — or repeats the question.** Editing, replacing or hiding the old answer breaks the
  transcript's grain — turns are append-only, never edited (`models.py:67` unique `(session_id, seq)`;
  `2026-11-20-assistant-sessions-design.md:166-167`). Sending the question again as a new user turn would show it
  twice; regenerate appends an assistant turn only (§8.4).
- **A second conversation path.** The dock's conversation must ride the session substrate — a free chat that
  bypasses the sessions and re-uses `POST /api/chat/ask` would have no history, no list and no reload, and would
  fork the audit story.
- **A fake beyond its boundary.** The only permitted fakes are the LLM and embeddings providers at their boundaries,
  kind `fake`, under `NARRE_ALLOW_FAKE=1` (`docs/_shared/CONSTRAINTS.md:11-20`). Mocking the API client, the
  router or the DOM in the E2E leg fails the gate.
- **Chrome outside the catalogs.** Hardcoded German in components, or strings only in one locale: user-visible text
  lives in all three catalogs (`docs/_shared/CONSTRAINTS.md:33-40`, rule 5), or it is a build error.
- **An unreachable face.** A drawn state the wire can answer that the implementation cannot reach, or an error code
  the reader can deliver that has no face and no sentence.

## 5. The owner's decisions this design implements (2026-12-11; never reopened)

1. **Two stages.** Stage 1 is the conversation — the free chat in the writing workspace's right dock, with history,
   stop, regenerate and sources — proven on its own. Stage 2 is the prose sink (insert at the caret, replace the
   selection, provisional text with Tab to accept and Esc to dismiss).
2. **Stop.** The partial answer stays visible with the mark «Abgebrochen · nicht gespeichert» and is not saved;
   after a reload it is gone and the question stands again in the input.
3. **Regenerate.** One question, two answers: «Neu generieren» appends a new assistant turn to the existing question's turn pair — its own write path, not a new user turn. The old answer stays; the question never appears twice in the transcript, during streaming nor after a reload.
4. **Earlier conversations.** The list can open, continue and end a conversation, as the entity interview does; no
   rename, no delete. Each row is labelled with the beginning of the first question.
5. **Place.** The chat is its own dock tab beside «Wissen» through the generated dock registry; the tab reads
   «Narratrix»; the ⌘J chip at the dock's foot keeps «KI-Assistent» and becomes the real door (#869).
6. **Sources.** Every answer retrieves from the corpus like `POST /api/chat/ask`. The sources frame arrives before
   the first token and the block stands above the streaming answer (tile 2); on the finished answer it stands below
   the answer text (main screen, tile 4) — it moves to its finished place when the answer is done.
7. **Name.** The assistant is called Narratrix everywhere, in the free chat and in the entity interview. Stage 1
   assumes the rename (a separate change) has landed and uses the name in its own new strings.
8. **The answer face shows only what works.** A finished answer in stage 1 carries only the actions stage 1
   implements — «Neu generieren». The two sink doors, «Am Cursor einfügen» and «Auswahl ersetzen», are not drawn in
   stage 1; stage 2 adds them exactly as the screens show them.
9. **Background running.** A running answer continues when the chat face is hidden or another dock tab is active:
   the streaming state lives above the route at workspace level, unmounting does not kill the stream, and the turn
   lands server-side on done. A browser reload still loses an unfinished answer. The pressed «Stopp» keeps its
   decided meaning.
10. **Mode isolation (lead's call (a), 2026-12-11).** The interview becomes mode-aware in this wave: one server-side
    mode filter on the list endpoint serves both the chat list and knowledge's door, open-count and list, so an
    open chat conversation never surfaces inside the interview panel.
11. **Lazy conversations, ending mid-stream (lead's calls (b) and (c), 2026-12-11).** A conversation is created on
    the first send («Neues Gespräch» only shows the empty face); «Beenden» while an answer streams acts as «Stopp»
    first, then ends the conversation.

## 6. Approaches that were on the table

| | Shape | Trade-off | Verdict |
|---|---|---|---|
| A | **One stage** — the whole cut 2 (conversation + sink) in one wave, exactly as the drawn round covers both. | Matches the drawn composition 1:1 and ships one review; but the wave carries two hard problems at once — the streaming conversation and the editor's provisional-text machinery — and a red gate or a review finding in the sink holds the conversation hostage. The stage-1 leg would prove a surface half of which cannot be exercised without the other half. | Rejected for the build. |
| B | **Two stages** — the conversation proven alone, then the sink on that base. | The conversation's E2E lands earlier and stays small; the substrate's open risk (a streaming turn lane) is retired before new editor machinery rides it. Cost: stage 1's surface deviates from the drawn composition in one spot — the answer bubble's two sink doors, which only stage 2 can make real (decided since: stage 1 does not draw them, decision 8). | **Chosen by the owner.** |
| C | **Three stages, backend first** — the free-chat mode and the streaming lane as a backend wave with app-level tests, then the dock face, then the sink. | Each gate smaller still; but the first wave proves nothing a user can touch, and rule 2's gate earns nothing on a backend-only wave: the seams already exist (`app/kernel/llm/streaming.py:68-105`, `web/lib/api/sse.ts:144-167`), so the backend alone is small. | Rejected: it spends a wave on work that needs no wave of its own. |

The Stitch round covers both surfaces in one design round (brief decision 6) — that is about the design, not the
build order. The owner's build order is B.

## 7. Constraints that bind

- **The wave touches three capability folders — chat (the wire), writing (the hosted face) and knowledge (the
  mode-aware interview, lead's call (a)) — each inside its own boundary; no cross-capability imports** (rule 1,
  `docs/_shared/CONSTRAINTS.md:9-12`). Chat owns the wire and the tables; writing hosts the face and owns its chrome,
  catalogs and E2E (next bullet); knowledge's edit is confined to reading the shared list mode-filtered. The face
  reaches `/api/chat/*` only through the shared API client and the `["chat", …]` query family
  (`web/lib/query.ts:1801-1944`) — no page-level registry invented, no import of knowledge's or chat's web code.
- **Chat has no surface of its own, so writing hosts the face and owns its chrome, catalogs and E2E**
  (`2026-11-20-assistant-sessions-design.md:220-231`). Every user-visible string of the face is a writing
  capability key; the new E2E leg lives in `app/capabilities/writing/e2e/`.
- **A green E2E through the real UI, the real backend and the real database, the fake only at the provider
  boundaries** (rule 2, `docs/_shared/CONSTRAINTS.md:13-20`). Stage 1 makes the chat user-reachable, so the
  writing capability's real UI E2E leg arrives with it (the brief's scope consequence 6; today chat has only the
  app-level shell/API/streaming leg `test_chat_e2e.py`).
- **User-visible text in all three catalogs** (rule 5, `docs/_shared/CONSTRAINTS.md:33-40`): de, en, fr per
  `i18n/registry/locales.json`; the catalogs are sorted, carry the same keys; a missing key is a build error. The
  transcript and the sources' passage text are user content and are never localized
  (`2026-11-20-assistant-sessions-design.md:147-148`). German says du, French says tu (the rule the interview
  follows today).
- **Nothing is written until the model has answered**, and no transaction is held across a provider call
  (`2026-11-20-assistant-sessions-design.md:241-242,150`). Turns are append-only, `seq` monotonic under the
  session's lock (`app/capabilities/chat/repository.py:139-149,165-179`; `models.py:67`).
- **Audit and usage rows on the new stream.** Every provider attempt is one `llm_calls` row (`task_key`
  `chat.ask`), committed synchronously before done; a disconnect after the call started still closes the audited
  generator deterministically and the row lands (`app/capabilities/chat/router.py:87-94` docstring;
  `app/kernel/llm/streaming.py:104-128`; `2026-11-28-capability-aware-gates-design.md:99-101`). A disconnect
  before the call leaves no row.
- **The transcripts and list reads stay scoped and honest** (rule 4): sessions and turns carry `user_id`; another
  user's session is absent, not an error (`repository.py:80-82`).
- **The frames are the contract.** Sources prelude, `{"delta": …}`, one terminal `event: done` or `event: error`
  with `{code, …}` (`app/kernel/llm/streaming.py:29-65,68-105`). The new lane joins them as the fourth producer;
  the web consumer joins `readSse`/`readAnswer` as the third
  (`2026-11-29-streaming-seams-design.md:9,17-18`).
- **Nothing invented on screen.** The six screens are the surface's authority; where a drawn tile simplifies (§8.4,
  §8.8), the owner's decisions name the governing rule.

## 8. The decided parts of the how

### 8.1 The free-chat mode on the session substrate, and its prompt key

**Exists today.** The substrate: `assistant_sessions` and `assistant_turns` (`models.py:21-84`), five endpoints
(`router.py:203-292`; list order open first, closed after, newest first per state, 200 per state —
`repository.py:22,84-137`), and one mode: `knowledge.entity` (`interviews.py:67`; every other mode answers 422
`mode-unknown` at the open boundary, `interviews.py:757-763`).

**Decided.** The free chat is a second `mode` beside `knowledge.entity`, on the same substrate — the cut-2 text
(`2026-11-20-assistant-sessions-design.md:462-464`). A free-chat session carries `novel_id` and the mode;
`entity_type` and `target_id` stay null (`models.py:40-41` are nullable). The mode string is the builder's to
name (my proposal: `chat.free` — the vocabulary is chat's own, checked at the same request boundary).

**Its prompt key.** The free chat gets its own registered prompt key on the `chat.ask` task — the sixth key in the
prompts editor, as the interview was the fifth (`2026-11-20-assistant-sessions-design.md:361-369`: the interview
registers `task_key: CHAT_KEY` at `app/capabilities/chat/prompts.py:419-427`; the five keys registered today are
`chat.ask` `prompts.py:410-417`, `knowledge.entity-interview` `prompts.py:419-427`,
`knowledge.extract-entities` `app/capabilities/knowledge/prompts.py:374`,
`knowledge.check-consistency` `app/capabilities/knowledge/prompts.py:383`, and `writing.continuation`
`app/capabilities/writing/prompts.py:506`). The key carries a bundled template, a save-time contract and sample
variables like both predecessors (`prompts.py:103-114` chat's sources contract, `prompts.py:323-337` the
interview's markers contract). Novel-scopable: yes (my proposal — the chat hangs off a novel, like the interview;
`chat.ask` itself is not, `prompts.py:415`). The template's exact shape — question, the retrieved sources behind
the kernel's `SOURCE` marker (`prompts.py:72-84`), and the conversation so far — and the fake provider's
free-chat behavior are the wave's to define (brief, scope consequence 1).

**What the model sees.** The interview reads the last twenty turns (`interviews.py:75` `TRANSCRIPT_LIMIT`;
`2026-11-20-assistant-sessions-design.md:237-239`). The free chat reads the same bound (my proposal, same
rationale).

### 8.2 The streaming turn lane and its frames

**Exists today.** Session turns are turn-based JSON (`2026-11-20-assistant-sessions-design.md:235`): the panel
posts `{text, act?}` and reads `{reply, proposal, suggestion, seq}` (`app/capabilities/chat/schemas.py:146-161,261-267`).
The streaming seams exist once — the backend tail `answer_events` (`app/kernel/llm/streaming.py:68-105`) and the
web reader `readSse`/`readAnswer` (`web/lib/api/sse.ts:41-94,144-167`) — and /ask is the precedent producer:
sources prelude first (`router.py:95-110`), then `{"delta": …}` frames (`streaming.py:94-98`), then one terminal
`event: done\ndata: {}\n\n` (`streaming.py:29`) or `event: error` with a payload that always names `code` plus
the facts that name the cause (`streaming.py:32-60`).

**Decided.** The free chat's turns stream. The new lane is the fourth producer behind the same seams and the third
web consumer of `readAnswer` (`2026-11-29-streaming-seams-design.md:9,17-18`). The frames are the ones that
exist — the sources prelude, the deltas, the terminal frame; the lane invents no frame of its own.

**Wire shape.** The endpoint and its request shape are the builder's to define (brief, scope consequence 1: «the
wire's turn shape for a conversation without a proposal»). My proposal: the existing `POST
/api/chat/sessions/{session_id}/turns` gains the streaming response for the free-chat mode (`text/event-stream`,
the `/ask` response pattern `router.py:113-131`), with the turn text bounded like the interview's
(`TurnCreate.text` ≤ 4000, `schemas.py:153` — the builder confirms which bound the composer enforces; `/ask`'s
question bound is 2000, `schemas.py:21-23`).

**Pre-stream coded endings.** The lane answers the codes /ask answers before its stream opens
(`router.py:136-192`): `embedding-not-configured` and `ai-disabled` from retrieval
(`app/kernel/embeddings/__init__.py:153-171`), `prompt-refused` for a render-refused override (`router.py:154-163`),
`key-unavailable` (`router.py:168-176`), `ai-disabled` for the user's own switch and `llm-not-configured` for a
missing model (`router.py:177-192`), and `embedding-mismatch` as the one HTTP 409 with `{stored, found}`
(`router.py:148-153`; `schemas.py:32-43`). Mid-stream, a dead provider ends with the coded frame
(`streaming.py:99-101`, `failure_frame`).

**Persistence — two write paths, decided.** The substrate's rule holds: nothing is written until the model has
answered (`2026-11-20-assistant-sessions-design.md:241-242`).

- **A normal send** writes the user turn and the assistant turn in one transaction on the done path, under the
  session's lock, `seq` allocated under the lock, mirroring `take_turn`'s step 3
  (`repository.py:139-149,181-211`; the spec's three-step turn,
  `2026-11-20-assistant-sessions-design.md:241-260`). The builder confirms the exact shape (§10 item 3).
- **Regenerate** (owner decision 2026-12-11) has its own write path: it appends **only an assistant turn** to the
  existing question's turn pair — the next `seq` under the lock, no new user turn (§8.4). The transcript therefore
  shows one question with two answers, never the question twice.

A stopped, failed or disconnected stream writes no turns of either kind — so stop and transport abort behave
identically server-side, and only the client's kept partial distinguishes them.

### 8.3 Stop — and what it writes

**Decided (owner decision 2).** The send button reads «Stopp» while the answer streams; pressing it leaves the
partial answer standing in the transcript with the mark «Abgebrochen · nicht gespeichert», and the question returns
to the composer, ready to send again (`wc-states.html`, tile 3 — the mark and the restored question are drawn;
tile 2 draws the «Stopp» button and the composer disabled while streaming, measured `disabled=""`,
`opacity-60`, `cursor-not-allowed` in the drawn HTML). Nothing is saved: after a reload the partial is gone and
the question stands again in the input.

**What it writes.** No session turn, no transcript row — the write step never runs without the done path (§8.2).
The one row a stop can leave is the provider call's own `llm_calls` audit row: client-side abort is real transport
behavior, and the audited generator closes deterministically under both ASGI disconnect mechanisms
(`streaming.py:104-128`; `FinalizingStreamingResponse`). That row is honest usage, not a transcript.

**How it reads on the web.** `readAnswer` already treats a chosen stop as no failure: after the abort signal fires,
no ending is reported (`web/lib/api/sse.ts:141-142,151`). The consumer keeps the accumulated deltas in its client
state, marks them aborted, and restores the composer text. The «question stands again in the input» after a reload
needs the stopped question kept as a client-side draft — my proposal: `sessionStorage` keyed by the session, the
interview's unsent-draft-survives-the-hide pattern (`2026-11-20-assistant-sessions-design.md:173-178`) taken one
step further; no schema change.

**Running in the background (owner decision 2026-12-11).** Hiding the chat face (⌘J again, or the header's hide
button) or switching to another dock tab does not kill a running stream. The streaming state lives **above the
route, at workspace level**: a host at workspace level owns the conversation's streaming state — the interview's
host pattern (`app/capabilities/knowledge/web/interview/EntityInterview.tsx:37-45`: the host owns the conversation's
state so hiding never resets a running turn) — and the face that unmounts is never the stream's owner. The reader
keeps consuming `readAnswer` while hidden; on done the turn lands server-side (§8.2) and the query family
invalidates as usual. Coming back shows the stream still running or the finished answer. **Hide is not reload:** a
browser reload destroys the client state, nothing was written, and the question stands again in the input (the
draft above). The pressed «Stopp» keeps its decided meaning in either visibility: partial answer, mark,
nothing saved.

### 8.4 Regenerate

**Decided (owner, 2026-12-11): one question, two answers.** The drawn tile 5 is right. «Neu generieren» stands on
the last answer only (drawn: `wc-dock.html` answer actions; `wc-states.html` tile 5 «vorher»). Pressing it starts
a new assistant answer to the **same, already stored** question — no new user turn is sent or shown. While it
streams, the transcript shows the one question bubble once, the finished first answer under it, and the streaming
second answer below that; after a reload it reads the same way. The question never appears twice, during
streaming nor after a reload (`wc-states.html` tile 5 «nachher» — one question turn, two assistant turns).

**Its own write path.** Regenerate appends only an assistant turn to the existing question's turn pair (the next
`seq` under the session's lock, on the done path — §8.2), retrieving afresh like every answer (§8.5). No replace,
no edit, no variant list — draft variants are WRITE-008, `later` (`docs/features/INDEX.md:71`); append-only turns
still hold (`2026-11-20-assistant-sessions-design.md:166-167`), the grain only gains a second assistant turn under
one user turn. Stopping a regenerate leaves the original pair standing and a marked client-side partial (§8.3);
nothing is appended.

**Drawn simplification, noted.** Tile 5's «nachher» face does not draw a sources block on the new answer. The
owner's sources decision (§8.5) governs: the regenerated answer retrieves and carries its own sources block — above
the text while it streams, below it when finished.

### 8.5 Sources on a turn

**Decided (owner decision 6).** Every turn retrieves from the corpus like `POST /api/chat/ask`, and the sources
frame precedes the first token (`router.py:95-110`; `answer_events`' prelude sits inside the kernel generator's
try, `streaming.py:86-93`, so the audited generator's close covers it — the streaming-seams note's deliberate
exception, `2026-11-29-streaming-seams-design.md:58-60`).

**Where the block stands (owner decision 2026-12-11).** While the answer streams, the sources block stands **above**
the answer text (tile 2 — the frame arrived before the first token, so what the answer is built from is visible
while it arrives). On the **finished** answer the block stands **below** the answer text, as the main screen
(`wc-dock.html`) and tile 4 draw it; the block moves to its finished place when the answer is done. The same
placement governs a regenerated answer. The frame's arrival order above does not change — only the finished
placement moves.

**The pattern to mirror.** `ChatService.prepare` (`app/capabilities/chat/service.py:30-54`): read the active
embedding generation once before the query vector exists (the pairing rule, `service.py:42-47`), embed the query,
search the passages (`PassageRepository.search`), render the prompt through the registry's effective chain. The
turn lane retrieves per turn with the conversation's text as the query (the builder settles the exact query text —
the last user turn vs the last turns' join).

**What the frame carries.** One row per passage: `chunk_id`, `document_title`, `text` (`router.py:95-102`;
`schemas.py:26-29`). The block shows the document title and a passage excerpt; the count in «Quellen (5)» is the
frame's own length, nothing computed (`wc-dock.html`, tile 4 of `wc-states.html`). Default 5 passages,
requestable 1–20 on /ask (`prompts.py:52`; `schemas.py:23`) — the turn lane rides the same default with no UI
control (my proposal; nothing on the screens suggests one).

### 8.6 Earlier conversations — the list, its mode filter, its first-question label

**Decided (owner decision 4).** The header's history button opens the conversations list (`wc-dock.html` header;
`wc-states.html` tile 9): heading «Gespräche», «Neues Gespräch» at the top, open conversations first, then ended
ones, newest first in each state — the wire's own order (`repository.py:84-137`). Each row is labelled with the
beginning of the first question and carries its state («offen» / «beendet»). Open rows carry «Fortsetzen» and
«Beenden» (the drawn rows carry both actions directly — a deliberate difference from the interview's list, whose
rows carry only «Fortsetzen»/«Ansehen» and whose «Interview beenden» lives in the panel footer,
`app/capabilities/knowledge/web/interview/EntityInterview.tsx:9` and `SessionList.tsx:45-52`; the drawn authority
for the chat face governs). Ending is explicit and irreversible — the wire's close is idempotent
(`router.py:278-292`; `2026-11-20-assistant-sessions-design.md:179-181`). Ended rows carry «Ansehen». No rename,
no delete (decided; the design's non-goal, `2026-11-20-assistant-sessions-design.md:122`).

**Created lazily (lead's call (b), 2026-12-11).** «Neues Gespräch» only shows the empty face; a conversation is
created on the **first send**. No empty conversation exists, so no list row ever lacks a label. Whether the first
send is create-then-turn or one call is the builder's (§10 item 1).

**Ending while streaming (lead's call (c), 2026-12-11).** «Beenden» on the conversation whose answer is streaming
acts as «Stopp» first — client abort, nothing written (§8.3) — and then ends the conversation. The button stays
enabled while streaming, and no `session-closed` refusal reaches the streaming face: the abort precedes the close.

**What the cut must add.** Two facts the wire does not serve today:

- **A mode filter — server-side, one mechanism for every consumer (decided, lead's call (a), 2026-12-11).**
  `GET /api/chat/sessions` returns every mode's rows today (`router.py:218-228` — the query carries only
  `novel_id`). The wave makes the interview mode-aware: the list endpoint gains a mode filter, and **both**
  consumers use it — the chat conversations list (the free chat's mode only) and knowledge (the entity mode only).
  Knowledge's consumers are the lore graph's interview door, which resumes the newest open session
  (`app/capabilities/knowledge/web/LoreGraphPage.tsx:136`, door `:347-352`), its open-count badge
  (`LoreGraphPage.tsx:137`, badge `:687-699`), and the interview panel's list (`SessionList.tsx`). Without the
  filter an open chat conversation would open inside the interview panel and inflate its counts. The edit sits
  inside the knowledge capability folder; the plan's tasks cover it, and the E2E proves isolation (§8.12 item 10).
- **A row label.** The list row's `name` is read from the proposal's JSON (`repository.py:104`), which a chat
  session never has. The label is the beginning of the first question (decided). Mechanism: builder's — my proposal:
  serve the first user turn's text as the row's `name` for free-chat sessions (a subquery on
  `assistant_turns.seq = 1, role = "user"`), the row truncating visually as the drawn rows do
  (`wc-states.html` tile 9: «Welche Forschungsstation wird im dritten …»). Lazy creation (above) guarantees every
  listed row has that first question; a regenerated answer adds no user turn and never changes the label.

### 8.7 The dock tab, the ⌘J door, the keybinding

**Decided (owner decision 5).** The chat face joins as a second registry row through the generated dock registry —
zero generator changes (`web/lib/generated/docks.ts:2-5`; the knowledge row today at `docks.ts:13`). The tab
reads «Narratrix» (drawn: the active tab in `wc-dock.html`); the ⌘J chip at the dock's foot keeps its label
«KI-Assistent» (`writing.workspace.dock.assistant`, `writing/web/i18n/de.json:284`) and loses the «Noch nicht
verfügbar.» badge (`writing.workspace.dock.soon`, `:293`) — the door is real (drawn: the chip in `wc-dock.html`
carries no soon-mark; issue #869).

**How the second row joins (measured).** A capability exports `dockRoutes`; the generator derives each row's
`titleKey` as `<capability-id>.dockTitle` (`scripts/generate_capabilities.py:856-863`, `title_key` at `:860`)
and reads exactly one path literal from the export (`:764-775`; knowledge's export at
`app/capabilities/knowledge/web/routes.tsx:48-55`). Rows emit in sorted capability-id order
(`generate_capabilities.py:739`, `:837-839`, emit `:1521-1524`) — so the writing capability's row lands after
knowledge's, and the drawn tab order «Wissen | Narratrix» holds naturally. Nothing forbids the workspace host from
also exporting `dockRoutes` (`scan_docks`, `:824-877`; the host's generated imports simply grow, `:1429-1440`).
Consequences the builder implements:

- The tab label needs a **new top-level writing key** `writing.dockTitle` = «Narratrix» in all three catalogs
  (my proposal for the key name — the derivation is measured, the key does not exist yet; the compiler checks the
  generated `titleKey` against the merged English catalog, `docks.ts:9,17`).
- The dock route is the export's one path literal under `/novels/$novelId` — the segment is the builder's to name
  (my proposal: `narratrix`; the URL is the dock's whole open state, `InspectorDock.tsx:40-41`, so the back
  button closes it).
- The tab renders `Icon name={dock.id}` (`InspectorDock.tsx:147`), and the row's id is the capability id
  `writing` — the icon set needs a glyph under that name (the icon discipline: the registry ids name the icons,
  `InspectorDock.tsx:114-117`).
- The existing tab machinery needs no change: active state rides the child route match, pressing the active tab
  navigates back to the workspace base, generically over registry rows (`InspectorDock.tsx:74-77,127-168`).

**The door.** The chip and the ⌘J keycap navigate to the chat dock route. The keybinding is ⌘J on Apple platforms
and Ctrl+J elsewhere — the #1023 precedent (`InspectorDock.tsx:79-82`: `isMac()`, `assistantShortcut`; the
keycap's accessible name carries the platform notation while the visible ink stays the bundled glyph,
`:250-263`; the `aria-keyshortcuts` token precedent `app/capabilities/writing/web/SceneSplit.tsx:85-87`). Where
the keydown handler lives is the builder's (workspace-level; the chip is writing's own). Hiding the face with ⌘J
again or switching dock tabs does not end a running stream — the state lives above the route (§8.3, background
running).

### 8.8 The faces

All drawn on `wc-states.html` (ten tiles); the German wording below is the drawn source of truth — the en/fr
sentences are the builder's catalog work. Codes map to the wire's vocabulary
(`app/kernel/llm/errors.py`; the generated `web/lib/generated/errorCodes.ts` shares the same list, and the
shared sentence table `CODE_KEY` lives at `web/lib/api/errors.ts:91-126`).

1. **Leer** (tile 1). No conversation yet: one honest line — «Stell deine Frage — Narratrix sucht die Belege in
   deinen Quellen.» — and the composer ready. Entry rule: the face resumes the newest open conversation, mirroring
   the substrate's lifecycle («the door reopens the newest open session»,
   `2026-11-20-assistant-sessions-design.md:173-175` — my reading of the lifecycle rule for the dock tab); the
   empty face shows when no conversation is open or after «Neues Gespräch» — which only shows this face and
   creates nothing (lazy creation, §8.6).
2. **Antwort läuft** (tile 2). The sources block already visible **above** the streaming answer («Quellen (3)» — the
   frame precedes the first token, §8.5); it moves below the text when the answer is done (tile 4). The stream
   keeps running in the background while the face is hidden or another dock tab is active (§8.3). In the moment
   before the first delta the pending row reads «Narratrix überlegt …» (the thinking row, the
   interview's pattern renamed — the interview's own key is renamed by the separate rename change,
   `knowledge.interview.thinking` `app/capabilities/knowledge/web/i18n/de.json:249`; the chat face gets writing's
   own key). Deltas grow in the answer bubble; the send button reads «Stopp»; the composer is disabled while
   streaming (measured in the drawn HTML: `disabled=""` + muted styling), the interview's disabled-composer
   precedent (`app/capabilities/knowledge/web/interview/Composer.tsx:53-66`).
3. **Gestoppt** (tile 3). The partial answer with the mark «Abgebrochen · nicht gespeichert»; the question back in
   the composer (§8.3).
4. **Fertig mit Quellen** (tile 4). The answer complete; its sources block stands **below** the answer text,
   collapsible (it stood above while streaming, tile 2, and moved here on done); «Neu generieren» on the bubble.
   The drawn bubble also carries the two sink doors «Am Cursor einfügen» / «Auswahl ersetzen» — decided (owner,
   2026-12-11, decision 8): stage 1 draws only the actions that work, so its answer face carries «Neu generieren»
   alone; stage 2 adds the two doors exactly as the screens show them.
5. **Neu generieren** (tile 5). One question, two answers: before — the control on the last answer; after — the
   **one** question bubble once, the old answer under it, the new answer below that, both labelled «Narratrix»
   (§8.4). During the second stream the question still appears exactly once. The new answer's sources stand above
   it while streaming and below it when finished (§8.5).
6. **Fehlschlag mit Wiederholen** (tile 6, three drawn faces — one representative per kind, the W9 row 17 rule,
   `docs/design/stitch/gaps/2026-11-24-entity-interview.md:97`):
   - `provider-error`: «Der KI-Anbieter meldet einen internen Ausfall. Deine Anfrage konnte nicht verarbeitet
     werden.» + «Erneut versuchen».
   - `provider-unavailable`: «Der Anbieter ist gerade nicht erreichbar. Prüfe deine Verbindung oder versuche es
     gleich noch einmal.» + «Erneut versuchen» + the settings door «KI-Regeln öffnen» → `/settings/ai-regeln`
     (`app/capabilities/settings/web/routes.tsx:57`; the interview's precedent
     `app/capabilities/knowledge/web/interview/Transcript.tsx:94-101`).
   - `prompt-refused`: «Diese Aufgabe wurde vom System-Prompt oder den Sicherheitsregeln abgelehnt.» +
     «Erneut versuchen» + the prompt door «Prompts öffnen» → `/settings/prompts`. Recorded honestly: the drawn
     face carries both actions, while the interview's precedent refuses retry for `prompt-refused` (a still-broken
     override re-fails, `Transcript.tsx:65`). The brief's screen 2 state 6 draws the same pair for the chat face —
     the drawn authority and the brief agree; the difference from the interview's rule is deliberate for this
     surface and the builder implements the drawn pair.
   The failed question stands again in the composer, as drawn (and as the interview's failed turn keeps the
   writer's text, `interviewState.ts:63-68` rationale).
7. **Kein Modell eingerichtet** (tile 7, three drawn faces):
   - `llm-not-configured`: «Für den Chat ist kein Modell eingerichtet.» + «KI-Regeln öffnen» + «Erneut versuchen»
     (the W9 row 16 rule: both actions, `gaps/2026-11-24-entity-interview.md:96`).
   - `embedding-not-configured`: «Kein Embedding-Modell eingerichtet.» + «Einstellungen öffnen».
   - `ai-disabled`: «Der KI-Assistent ist derzeit ausgeschaltet.» + «Einstellungen öffnen».
   All three codes resolve to `/settings/ai-regeln` through `aiSetupPath`
   (`web/lib/api/errors.ts:131-137`). Recorded honestly: the drawn door labels 7b/7c read «Einstellungen
   öffnen», while the interview reuses the shared `errors.aiSetup` («KI-Regeln öffnen», `i18n/de.json:24`) for
   the same codes — the writing capability owns its chrome and gets its own keys; the builder implements the drawn
   labels.
8. **Einbetten-Konflikt** (tile 8). `embedding-mismatch` arrives as HTTP 409 with `{stored, found}`
   (`router.py:148-153`). Face: «Der Korpus wurde zwischenzeitlich neu eingebettet. Deine Frage kann jetzt erneut
   gesendet werden.» + «Erneut versuchen» — the honest sentence names the move the re-embed job makes (live since
   the embedding profile work, `docs/features/INDEX.md:103`).
9. **Frühere Gespräche** (tile 9) — §8.6.
10. **Lange Antwort** (tile 10). The transcript scrolls, the composer pinned at the foot, the finished answer's
    sources block below its text, collapsed past a bound (`chevron_right` drawn collapsed with «Quellen (4)» — tile
    10 draws a finished answer, so tile 4's placement governs). The bound is the wave's to pick;
    the W9 precedent bounds the interview's proposal card at 35 % of the panel
    (`gaps/2026-11-24-entity-interview.md:106`). Nothing is cut silently: the scroll carries it.

**Codes the sheet does not draw, the wire can answer.** `key-unavailable` (`router.py:168-176`) and the web
reader's transport endings `interrupted` (a silent close) and `network` (`web/lib/api/sse.ts:162,165`) need
faces and sentences too — they wear the generic failed face with «Erneut versuchen», mapped like the interview's
unknown-code fallback (`interviewState.ts:19-43`; `Transcript.tsx:28-62`). `extraction-failed` is the
interview's structured-answer code (`schemas.py:108`); whether the prose lane can produce it at all is the cut's
to say (the brief's state 6 note) — the sheet draws only the faces the prose lane can meet.

### 8.9 Light and dark

Light is authoritative (`ROADMAP.md:222-223`: the shell's token ladder carries dark). The six screens exist as
light/dark pairs — `wc-dock`, `wc-states`, `wc-sink`, each also `-dark` — and the dark faces carry the same
labels (measured label-identical, 2026-12-11). The port rides the shell's token ladder; «Narratrix» stands
unchanged in the dark faces.

### 8.10 Keyboard and screen-reader behaviour

The interview is the precedent to mirror (the axe WCAG A/AA floor runs on every face — the continuation leg's
rule, `app/capabilities/writing/e2e/test_continuation_e2e.py:27`):

- **Transcript:** a `role="log"` region with an accessible name and `tabIndex={0}` so the scrollable region stays
  on the keyboard (the scrollable-region rule; `Transcript.tsx:235-240`). Each answer a `role="status"` region
  (`Transcript.tsx:271-276`); the thinking row `role="status"` with its spinner aria-hidden
  (`Transcript.tsx:289-303`); a failure `role="alert"` (`Transcript.tsx:67-83`). The stopped partial's mark
  lives inside the log so a screen reader reads it with the bubble.
- **Composer:** labelled field, Enter sends / Shift + Enter makes a newline (the drawn hint «Enter sendet, Shift +
  Enter für eine neue Zeile»; the interview's handler `Composer.tsx:60-64`); disabled while streaming; the send
  button carries an accessible name (`Composer.tsx:70-71`); the «Stopp» button is a real button with its name,
  never an icon alone.
- **Sources block:** a collapsible region with an accessible name; the count is the frame's own length, announced
  as drawn («Quellen (5)»).
- **List:** the interview list's read states — a loading line while the read is out, a failed face with «Erneut
  versuchen» when nothing is cached (`SessionList.tsx:107-130`); rows carry their state word; the actions are
  real buttons.
- **Keybinding:** the chip's keycap carries the shortcut as its accessible name, ⌘J / Ctrl+J per platform
  (`InspectorDock.tsx:250-263`), with `aria-keyshortcuts` on the focusable door (`SceneSplit.tsx:85-87`
  precedent). The dock tab is a real toggle button with `aria-pressed` (`InspectorDock.tsx:130-134`).
- **The drawn dock aria-label** «Inspektor und KI-Assistent» (`wc-dock.html`) updates the dock's own label key
  (`writing.workspace.dock.label`, today «Inspektor», `writing/web/i18n/de.json:287`) — catalog wording work the
  builder carries.

### 8.11 The name Narratrix in stage 1's own strings

Stage 1 writes Narratrix into its own new keys: the dock tab label (`writing.dockTitle`, §8.7), the face header,
the transcript's assistant label («Narratrix», beside the writer's «Du», both with times — the drawn transcript),
the thinking row («Narratrix überlegt …»), the empty-state sentence, the list heading («Gespräche») and its rows.
The name is a proper noun: identical in the German, English and French catalogs, never translated, never given an
article (the brief's brand rule; owner decision 7). The rename of what is live today — the writing catalogs' seven
ARIA keys and the help page, the interview's three label keys, the glossary entry, the reopened W9 ledger row 4 —
is its own change, designed in
`docs/superpowers/specs/2026-12-11-narratrix-rename-design.md` (approved unchanged by the owner,
2026-12-11); stage 1 assumes it has landed and touches none of those strings. The rename lands first, and its
glossary entry carries only the clauses true at that moment; stage 1 completes the entry's chat clause when it
lands. The ⌘J chip keeps «KI-Assistent» (decided).

### 8.12 The E2E leg that proves the surface through the real UI

**Home.** `app/capabilities/writing/e2e/` — the host owns the E2E (`2026-11-20-assistant-sessions-design.md:226-227`).
One new file beside the eight existing legs (the file's name is the builder's; my proposal:
`test_chat_dock_e2e.py`). The pattern to ride is the continuation leg
(`app/capabilities/writing/e2e/test_continuation_e2e.py`): the real server and real Postgres, the fake providers
the one permitted boundary fake (rule 2), Playwright through the real UI, `assert_accessible` on every face light
and dark (`:27`), catalog reads through `t()` (`:55`), the fake's stream pacing through
`STREAM_CHUNK_DELAY_ENV` (`:46-50`).

**What it proves.** Seeded with one uploaded passage so retrieval has a corpus (the chat app leg's pattern,
`app/capabilities/chat/e2e/test_chat_e2e.py:88-91`):

1. The workspace opens; the dock's tab row shows «Wissen» and «Narratrix»; ⌘J/Ctrl+J opens the chat face (the door,
   #869).
2. A question sent from the composer: the sources block appears **above** the answer before the first delta; deltas
   grow in the bubble; on done the block stands **below** the finished text (no invented chrome).
3. Stop mid-stream: the partial stands with «Abgebrochen · nicht gespeichert», the question is back in the
   composer, and after a reload the conversation carries only what completed — the write rule made visible.
4. Background running: switch to the «Wissen» tab (or hide with ⌘J) mid-stream; the answer keeps streaming; coming
   back shows it still running, then finished and landed. A reload mid-stream instead loses the unfinished answer:
   nothing was written and the question stands in the input.
5. Regenerate: the question appears **exactly once** — during the second stream and after a reload (the leg counts
   its occurrences); two answers stand under it, the old one untouched; the new answer carries its sources (above
   while streaming, below when finished).
6. Reload: the conversation survives (the session substrate's promise).
7. The conversations list: no row exists before the first send (lazy creation); after it, the row is labelled with
   the first question's beginning; «Fortsetzen», «Beenden» on an open row. Ending a streaming conversation via
   «Beenden» aborts first, then ends it — no error face — and the stored transcript holds no partial and no
   aborted question. The ended conversation is readable («Ansehen»), its transcript read-only.
8. A failure face with its door — the fake's refusal behavior drives one coded face (the interview leg reaches its
   «nicht auswertbar» face the same way, `2026-11-20-assistant-sessions-design.md:523-528`).
9. The audit row: the newest `llm_calls` row for the turn is `ok` and committed before done (the /ask leg's
   assertion pattern, `test_chat_e2e.py:99-101`) — likewise for a regenerated answer's call.
10. Mode isolation: with a chat conversation open, the lore graph's interview door, its open-count and the
    interview's list show **no** chat conversation (extended in the knowledge interview leg,
    `app/capabilities/knowledge/e2e/test_entity_interview_e2e.py`, which this wave's plan tasks cover); the chat
    list likewise shows no entity interviews.

The chat capability's existing app-level shell/API/streaming leg stays as is; the wave's documentation duty flips
the inventory rows (`docs/features/INDEX.md:124-125` still say `designed`; the rows flip with the porting wave,
`ROADMAP.md:239-241`) and the suites documentation (seven suites, `2026-11-28-capability-aware-gates-design.md:123-126`).

## 9. What stage 2 needs from stage 1

- **The completed turn's final text** on the answer bubble — the sink's two doors hang there once stage 2 adds
  them, exactly as drawn (`wc-sink.html` tiles 1-2: «Am Cursor einfügen» / «Auswahl ersetzen»; stage 1 draws none
  of them, decision 8).
- **The answer bubble's actions row as a seam** stage 2 joins without re-shaping the transcript, adding the two
  doors beside the «Neu generieren» stage 1 carries (the drawn bubble carries the actions under the text; tile 4 of
  `wc-states.html`).
- **The editor's selection state reachable from the dock face** — «Auswahl ersetzen» enables with a selection
  (drawn; stage 1 wires no editor code).
- **The provisional-text pattern stage 2 reuses is the continuation's ghost** — 50 % opacity over a warm sepia
  tint, Tab to accept, Esc to dismiss (`docs/design/system/DESIGN.md:265-267`). Stage 1 changes nothing in the
  editor; stage 2 must not either: insert and replace write through the scene's own save path, and dismissing
  restores the original text exactly.
- **No new backend.** Stage 2 adds no frame, no endpoint, no schema — the same turn, a new consumer of its
  completed text.

## 10. What is left to the builder

Named as such — each settles within the decisions above:

1. The mode string; the streaming turn endpoint's shape and its request bound (`TurnCreate`'s 4000 vs `/ask`'s
   2000, §8.2); the composer's enforced limit; whether the first send is create-then-turn or one call (lead's call
   (b) leaves it to you).
2. The free-chat prompt key's name, template, machine markers, save-time contract and sample variables; the fake
   provider's free-chat behavior (including how a test drives a failure face); the retrieval query text per turn;
   the transcript bound for the prompt (my proposal: twenty, §8.1).
3. The lane's two write steps on the done path — the normal pair write and regenerate's append-only assistant
   write (§8.2) — and their tests; the workspace-level host seam that keeps a stream running while the face is
   hidden (§8.3).
4. The mode filter's exact wire shape (decided server-side, one mechanism for chat and knowledge, §8.6 — the
   parameter's name and the query family's hook signature are yours) and the row-label mechanism (my proposal: the
   first user turn as `name`, §8.6).
5. The dock route's path segment (my proposal: `narratrix`); the `writing.dockTitle` key name (my proposal);
   the icon glyph for the row id; the keybinding handler's seam and the workspace-level streaming host's seat
   (§8.3).
6. Every new catalog key's name and its en/fr sentences (the drawn German is the de source of truth): the face
   header, transcript labels, thinking row, empty-state sentence, composer placeholder «Frag, diskutier, teste …»
   (drawn), the hint, the stop button, the abort mark, the sources heading, the regenerate action, the list
   («Gespräche», «Neues Gespräch», «Fortsetzen», «Beenden», «Ansehen», «offen», «beendet»), the failure sentences
   of §8.8, the doors («KI-Regeln öffnen», «Prompts öffnen», «Einstellungen öffnen»), the retry action, the dock
   aria-label wording. All three catalogs, sorted, same keys; Narratrix identical everywhere, no article.
7. The sources block's collapsed bound for the long answer (§8.8 tile 10).
8. The stopped question's draft persistence (my proposal: `sessionStorage`, §8.3).
9. The narrow-viewport behaviour of the dock face (the dock goes full-width below `lg`,
   `InspectorDock.tsx:86`; the mobile leg's door, `test_mobile_e2e.py:436`).
10. The E2E file's name and decomposition (§8.12); the documentation flips the feature rows and suites text.

## 11. Questions for the owner

None. All three builder-check questions are decided (owner, 2026-12-11): regenerate shows one question with two
answers through its own append-only write path; a running answer continues in the background while the face is
hidden, with a reload still losing an unfinished answer; and the sources block stands above the streaming answer
and below the finished one. The lead's three calls are recorded in §5 (decisions 10-11) and carried through §8.
The sink-door decision of the previous round still stands (§5 decision 8).

---

## Appendix A — drift since the brief (`e99f5f85b`), measured at `42841ee9`, re-checked at `97ff766e3`, re-verified at `8c539d2fa`

Fourteen commits lie between the brief's measurement and this tip. The drift check over every file the brief cites
(`git diff --stat e99f5f85b..42841ee9 -- <files>`) names exactly one:

- `app/capabilities/chat/interviews.py` gained four lines at `:236-239` (`_PromptRecorder.list_models`, a
  delegate to the wrapped provider). Every interviews.py line number ≥ 232 shifts by +4: the brief's
  `interviews.py:753-759` (the `knowledge.entity` mode check) is **`:757-763`** at this tip, and its
  `interviews.py:889-912` (`take_turn`'s prompt render, no sources) is **`:893-916`**. Everything before
  `:232` is unchanged (`:67` `MODE_KNOWLEDGE_ENTITY`, `:75` `TRANSCRIPT_LIMIT`, `:78`
  `TRANSCRIPT_READ_LIMIT` stand as briefed).

Two citation slips of the brief, corrected here (not drift — the brief's line numbers were slightly off):

- `web/lib/generated/capabilities.ts`: the empty `nav` is at `:7-12` (the brief said `:6-10`).
- `Transcript.tsx:94-101` is the `provider-unavailable` settings door, not the no-model face; the no-model faces
  (ai-disabled / llm-not-configured / embedding-not-configured) get their door through `errors.aiSetup`
  (`Transcript.tsx:85-93`) and `aiSetupPath` (`web/lib/api/errors.ts:131-137`), which resolves all three codes
  to `/settings/ai-regeln`. Same door target, different key — the brief's sentence conflated them.

Verified equal to the brief at this tip (spot re-measurements): `router.py:113-200`, `:95-110`, `:218-228`,
`:278-292`; `streaming.py:29`, `:95-98`, `:104-128`; `schemas.py:21-23`, `:26-29`, `:146-161`, `:261-267`;
`prompts.py:49-52`, `:410-427`; `service.py:30-54`; `repository.py:22`, `:84-137`, `:104`; `models.py:21-84`;
`sse.ts:41-94,144-167`; `docks.ts:12-18`; `InspectorDock.tsx:79-82`, `:114-117`, `:147`, `:241-269`;
writing i18n de/en/fr `:284`, `:293`, and the seven ARIA keys at identical `:346,349,352,355,359,360,363`;
knowledge i18n de/en/fr `:190,191,249`; `query.ts:1801-1944`; `errors.ts:91-126`, `:131-137`;
`generate_capabilities.py:856-863`; the gap ledger rows at `:81,84,86,87,96,97,105,106`; `ROADMAP.md:81-86`
(and at `8c539d2fa`, corrected: `:103-108`, `:211` removed with the resolved debt row, `:222-223`,
`:239-241`); `docs/features/INDEX.md:24`, `:71`, `:103`, `:122-125`;
`docs/user/INDEX.md` has no chat row; `docs/superpowers/follow-ups.md` has no free-chat row (latest rows: the
formatting wave 2026-12-03 and the connection round 2026-12-07; W9's epic #975 closed with its last child). The
shared catalog `i18n/de.json:24` (`errors.aiSetup` = «KI-Regeln öffnen») and the locale registry
`i18n/registry/locales.json` (de, en, fr) match. `Narratrix` appears in the tree only in the archived round's screens, README and gap ledger — in no live string yet.

Not re-verified (out of scope, read-only): the Stitch project's screen count (197) and asset ids — taken from the
brief, which re-read them live on 2026-12-11; the dark faces' PNGs beyond the label comparison.

## Appendix B — the drawn screens and where each fact lives

| File | Draws | Facts used above |
|---|---|---|
| `wc-dock.html` / `wc-dock-dark.html` (archived as `writing-chat-dock.html` / `writing-chat-dock-dark.html`) | the workspace with the chat face open, done with sources | tabs «Wissen | Narratrix», header «Narratrix» + history + close, transcript «Du»/«Narratrix» with times, on the finished answer «Quellen (5)» rows (title + excerpt) **below** the answer text, drawn actions «Am Cursor einfügen / Auswahl ersetzen / Neu generieren» — stage 1 draws only «Neu generieren», the sink doors arrive with stage 2 (decision 8), composer placeholder «Frag, diskutier, teste …», hint, foot chip «⌘J KI-Assistent» without the soon-mark |
| `wc-states.html` / `wc-states-dark.html` (archived as `writing-chat-dock-states.html` / `writing-chat-dock-states-dark.html`) | the ten states | tiles 1-10 of §8.8, incl. the abort mark, the «Stopp» composer-disabled streaming state with sources **above** the text (tile 2) moving **below** it on done (tile 4), tile 5's one question with two answers, the three failure faces + doors, the embed-conflict face, the list rows with «Fortsetzen/Beenden/Ansehen» and first-question labels (lazy creation; «Beenden» mid-stream aborts first) |
| `wc-sink.html` / `wc-sink-dark.html` (archived as `writing-chat-prose-sink-states.html` / `writing-chat-prose-sink-states-dark.html`) | the prose sink (stage 2) | §9: the two doors, the provisional ghost with «Übernehmen»/Tab, «Verwerfen»/Esc, dismissed restores the original |
