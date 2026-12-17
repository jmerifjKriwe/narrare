# Proposal and Diff — an AI change is a proposal with hunks (design)

Spec for roadmap contract 2.2 (`ROADMAP.md:123`). Lane A: new schema, new
endpoints and a new user-visible surface in the writing workspace. This
document is planning only; implementation starts after the owner's dedicated
release of the decisions in §13.

> Refresh 2026-12-14 (round 4): merged main `b478c6d92`; §4 citations updated to
> current main. Decisions D1–D9 unchanged (owner-settled 2026-12-12); still no
> implementation release.
>
> Amendment 2026-12-15 (whole-branch review, as built): `proposals.status` is
> String(32); discarding a stale proposal lands on `applied` when ≥1 hunk was
> accepted; decided hunks remain as badges until the proposal is fully decided
> (owner-confirm pending); the panel reads pending + partially_applied + stale.
> D1–D9 unchanged.

## 1. Intent and why

Phase 2 exists so that eleven future AI families do not become eleven
schemas (`ROADMAP.md:117-118`). Contract 2.2 is the shared shape for every
family that changes prose: the model proposes, the human accepts — explicitly,
per hunk. Its unlocks are rewrite, variants, inline suggestions, co-author
and scene drafts (`ROADMAP.md:123`), and Phase 3's writing-AI wave "rides the
proposal contract" (`ROADMAP.md:156-157`) because "the writing features share
one diff" (`ROADMAP.md:183-184`).

Today the only writing-backend scene-text generation is continuation,
accepted whole at the tail of the document (§4); chat free-chat generates
sink text through its own backend purpose but lands it only via the
transient frontend sink. The first real consumer of this contract is
rewrite-selection (WRITE-004, state `idea`, phase 2,
`docs/features/INDEX.md:70`). Draft variants stay `later` until the full
reopening condition holds — "A diff/accept contract exists **and one
continuation proves too narrow**" (`docs/features/INDEX.md:214`). This
contract satisfies the first clause only; variants remain `later` until the
second clause is observed. The exit criterion for the phase is that "every family below can be
built as a variant of a contract, not as a new subsystem"
(`ROADMAP.md:133-134`); 2.2 must therefore be a reusable contract, not a
rewrite-only feature.

## 2. Goals, non-goals, anti-goals

Goals:

- One stored proposal shape: a proposal carries its hunks, its base stamp and
  its run metadata; each hunk is accepted or discarded explicitly and exactly
  once.
- Acceptance is safe against the editor's autosave: it flushes first, then
  applies under the existing compare-and-swap stamp. A proposal whose base no
  longer matches is refused, never silently overwritten.
- The contract is consumer-shaped: rewrite-selection is the first consumer,
  but the schema and endpoints do not mention rewrite in their core fields, so
  variants, co-author and inline suggestions reuse them unchanged.
- A green E2E leg proves the user-reachable path: select text, generate a
  rewrite proposal, accept two hunks, reload and see both replacements in the
  scene; then edit the scene and see the third hunk refused as stale.

Non-goals:

- Migrating continuation (the ghost/tail-accept path) onto proposals. It
  keeps its current behaviour in this wave; making it a one-hunk proposal is a
  later variant once the contract has proven itself (decision D6).
- Inline diff rendering inside the TipTap document, three-way merge, and
  re-anchoring stale hunks automatically (decisions D5, D7).
- Scene versions and comments — that is contract 2.4. This design only
  reserves the seam (§11).
- Learning from accept/reject across features (the learning-loop reopening
  condition, `docs/features/INDEX.md:218`). Per-hunk decisions are recorded,
  which is what that future needs; no adaptation is built here.
- Server-persisted chat prose sinks. A transient frontend prose sink has
  since landed — whole-slice insert/replace through `onChange`, no hunks, no
  server persistence (`chatSinkState.ts:33-39`, `SceneEditor.tsx:814-829`; §4).
  Persisting sink output as proposals would make chat a second consumer and
  promote the contract to kernel domain (§5.1); that wiring is not this wave.

Anti-goals:

- No automatic acceptance, no accept-all-by-default, and no path **added by
  this contract** where model output reaches a scene without an explicit
  per-hunk user decision (continuation's existing tail-accept stays, per D6).
  Review
  stays the only way into the canon (ADR-105:
  `docs/architecture/decisions/ADR-105-evidence-based-ai-quality-architecture.md:117-120`).
- No JSONB blob holding mutable per-hunk state (§5.2, approach B).
- No new version column on `Scene` and no second stamp flavour: the existing
  content-hash stamp is the only concurrency truth (§4).

## 3. Constraints

- One capability is one folder; a capability never imports another; shared
  domain lives in `app/kernel/`
  (`docs/_shared/CONSTRAINTS.md:9-10`). Every user-owned row carries
  `user_id` and reads/writes go through the scoped repository base
  (`:22-23`); new hand-written `user_id` comparisons outside it fail
  `app/kernel/tests/test_user_scoping_rule.py`.
- A capability is done only with a green E2E through the real UI, backend and
  database; the only permitted fakes are the LLM and embeddings providers at
  their boundaries, chosen by configuration under `NARRE_ALLOW_FAKE=1`, never
  a default (`docs/_shared/CONSTRAINTS.md:11-20`).
- No side effect in the request path beyond the request's own transaction
  (`:21`). Acceptance therefore applies hunks inside its own transaction.
- Newly accepted statements need evidence or an explicit user origin, and
  prompt/schema version are mandatory metadata for new analyses (rules 6–7,
  ADR-105, in force since 2026-12-03,
  `docs/_shared/CONSTRAINTS.md:34-37`). A per-hunk accept click is the
  explicit user origin; the proposal records prompt version, schema version
  and model-config hash (§6).
- Migrations: Alembic, hex-revision + slug, naming convention
  `ix/uq/ck/fk/pk` (`app/kernel/db/base.py:10-22`); today's single head is
  `bed4cdecd2b1` (`app/kernel/db/migrations/versions/bed4cdecd2b1_merge_scene_passages_and_scene_link_heads.py`),
  so the next revision hangs off it via `just db-revision` (`justfile:261-266`).
  Downgrades raise `RuntimeError` ("restore the pre-migration dump", ADR-103).
  Model and migration land in the same commit; the single-head and
  empty-database-equals-models tests must stay green
  (`app/kernel/db/tests/test_migrations.py:128,211`).
- The canonical scene text is `scene-prose/2` (ADR-106,
  `docs/architecture/decisions/ADR-106-scene-text-format.md:83-93`); stored-
  to-N side maps are deferred until the first consumer — this contract is
  exactly that consumer, which is why decision D4 exists.
- Stitch is the sole design authority for UI surfaces (AGENTS.md, Frontend &
  UI); archived HTML is never hand-edited, and the owner checkpoints the
  draft in Stitch before export. New user-visible strings land in every
  catalog the writing capability carries (`en`, `de`, `fr` under
  `app/capabilities/writing/web/i18n/`), keyed by dotted namespace
  (`docs/_shared/CONSTRAINTS.md:24-33`).
- Lane A protocol: design doc, plan, one implementer and one reviewer per
  task, one whole-branch review, a new E2E leg (AGENTS.md:114-117). A task is
  a seam, not a file: surface, code and E2E leg are one task and one commit
  (AGENTS.md:149-153).

## 4. Where `main` stands

Verified against current main (`b478c6d92`, merged as `57adef566`); no
server-side prose-diff/proposal model exists yet — the transient frontend
prose sink in the table below is not one.

No prose diff model exists. Searching `app/` and `web/` for a hunk/diff/
proposal model finds only `PromptDiff` (bundled vs. override prompt strings,
`app/capabilities/prompts/schemas.py:60-65`) and the interview DTO `Proposal`
(entity slots, `app/capabilities/chat/schemas.py:233-242`). The nearest
relatives, which this design builds on:

| Piece | Where | What it gives 2.2 |
|---|---|---|
| `EntitySuggestion` | `app/kernel/contracts/knowledge.py:132-156` | The accept precedent: `status` `pending\|accepted\|discarded` (`:152-153`), consumed exactly once (`:135-137`), accept under row lock (`app/capabilities/knowledge/entities.py:106-127`). No prose mutation, no hunks. |
| `EvidenceSpan` | `app/capabilities/knowledge/models.py:158-193` | The anchor precedent: N-coordinates `start_n/end_n` (`:184-185`), `quote/prefix/suffix`, resolution `current\|shifted\|ambiguous\|stale` (`:164-168`). |
| `SourceVersion` | `app/capabilities/knowledge/models.py:49-90` | Immutable snapshot keyed by `(user_id, scene_id, content_hash)` dedup (`:62-63`); `content_hash` equals the editor's `body_version` (`:83-85`); `scene_id` is a plain value without FK (`:81-82`). The 2.4 seam (§11). |
| `AnalysisRun` | `app/capabilities/knowledge/models.py:93-132` | 2.1 landed for knowledge only: write-once `outcome` in the terminal commit (`:103-104,128-129`), prompt/schema versions and model-config hash (`:117-127`), `job_id` unique without FK (`:110-111`). Continuation and chat write no `AnalysisRun` today — 2.1 is a soft dependency (§11). |
| `AssistantSession.proposal` | `app/capabilities/chat/models.py:21-52` | JSONB draft merged under lock, never replaced (`app/capabilities/chat/interviews.py:11-13`). Interview-scoped; the anti-pattern for mutable hunks (§5.2). |
| Frontend prose sink (`SinkProposal`) | `app/capabilities/writing/web/chat/chatSinkState.ts:33-39` | Transient whole-slice insert/replace, accepted via `buildSinkAccept` into `onChange` → autosave (`SceneEditor.tsx:814-829`, `sinkPlugin.ts:178`). No hunks, no server row — presentation precedent, not the contract. |
| `Scene` | `app/kernel/contracts/novel.py:113-152` | `body` is canonical `scene-prose/2` (`:135-139`); `updated_at` exists (`:148-152`) but is **not** a prose CAS. There is no version column. |

Concurrency truth already exists and is good. `SceneRead.body_version` is a
derived SHA-256 stamp of the body (`app/capabilities/writing/schemas.py:332-335`),
carried back as `expected_version` on writes (`:240-246`). The service
compares under lock and raises `SceneConflictError` (409, with the stored
scene) on mismatch (`app/capabilities/writing/scenes.py:166-173`; `service.py` is now a façade re-exporting the scene logic from `scenes.py`).
Title/label edits do not move the stamp. On the client, `useAutosave`
debounces 800 ms (`app/capabilities/writing/web/useAutosave.ts:51`),
serialises `flush()` (`:197-214`), flushes on visibility-hide and unmount
(`:266-279`), sends `expected_version` (`:140,153`), and on 409 keeps the
draft and the old stamp (`:156-164`); the only door past a conflict is the
explicit stamp-less `overwrite()` (`:230-235`). A blur-flush inside the
editor was not found — flush paths are leave, scene-switch, zen and
continue-start (`WorkspacePage.tsx:29-69`; the continuation gate itself is
`continuation.ts:256-261`, handed `autosave.flush` at `WorkspacePage.tsx:414`). The
consequence for 2.2 is direct: **accept must flush first and then let the
server use the proposal's stored stamp as `expected_version` (the request
itself carries no client stamp, §5.3); a missing stamp means
last-writer-wins and would silently overwrite a parallel edit.**

Editor seams. `SceneEditor` receives the whole canonical body once and emits
the whole body on every change (`SceneEditor.tsx:20-23,644-647`); the page
keys it per scene so a refetch never resets the caret (`:20-22`). The
selection bar is computed in `useEditorState` (`selectionStands`,
`SceneEditor.tsx:553-588`, now also gated on `sinkProposal === null` at
`:565-566`) and the floating bar still renders only Bold/Italic toggles
(`:1109-1181`, with `onMouseDown preventDefault` at `:1137/:1161` preserving
the selection — the pattern a rewrite entry copies; a static block-formatting
row for lists/divider sits beside it at `:1017-1057`). Continuation's ghost
lives outside the document (`:38-63`); its `accept()` (`:756-780`, with a
locked-editor guard) dismisses the ghost and inserts at the tail via the
normal `onChange` → autosave path. The transient frontend prose sink
(`acceptSink`, `:814-829`) uses the same path. The page holds autosave
(`useAutosave` wiring at `WorkspacePage.tsx:396-406`) and uses
`autosave.flush` as a save-first gate before continuation (`:414`);
`documentEpoch` remounts the editor column (`EditorColumn.tsx:522`) and
re-stamps on undo-restore and zen-swap (`WorkspacePage.tsx:253,405,917-919`). There is no
Storybook; frontend proof is Vitest plus Playwright E2E
(`app/capabilities/writing/e2e/test_editor_e2e.py:1-13`).

Generation today. The only writing-backend scene-text generation is continuation (chat
free-chat has its own backend purpose, `PURPOSE_FREE_CHAT` at
`contract.py:38`, but its text reaches scenes only through the transient
frontend sink, above): `POST /scenes/{id}/continue` as an SSE run
(`app/capabilities/writing/continuation_routes.py:62-81`, mounted by the router
façade `router.py:1-27`), task key `writing.continuation`
(`continuation_routes.py:56,105`), audited stream (`:17,52-59`). There is
no rewrite endpoint (backlog verified 2026-11-10,
`docs/superpowers/specs/2026-11-10-ui-command-fokus-backlog-design.md:132`:
"Rewrite run: passage + instruction → proposal with diff (hunk accept/discard,
pattern from §5.5)"). The UI-command backlog also records the still-open
questions this design must answer: "Proposal transient or storable as draft
variant?" (`:132`) and, for co-author, "Session history in its own table or
as prompt-history entries?" (`:123`).

Fake and test wiring. The product fake dispatches on `PURPOSE_PREFIX`
(`app/kernel/llm/contract.py:23-29`); `FakeProvider` branches only on
extract/check/interview purposes plus free-chat (`app/kernel/llm/fake.py:647-661`), so a
rewrite purpose needs a branch or a `response_schema` (`contract.py:110-127`).
Unit tests inject stub providers capturing the `CompletionRequest` (e.g.
`app/capabilities/writing/tests/test_continuation.py:299,492-507`).

## 5. Approaches considered

Three axes were open. Each is decided separately below; the recommendation
combines A + paragraph hunks + CAS accept.

### 5.1 Where a proposal lives (storage)

- **A: new tables `proposals` + `proposal_hunks` in the writing capability.**
  Pro: per-hunk state is queryable and exactly-once enforceable; the accept
  transaction can lock proposal, hunks and scene together; follows the
  `EntitySuggestion` precedent; survives reload, which the E2E leg asserts.
  Con: one migration plus repository, schemas and generated artifacts. The
  placement question — writing now vs. kernel immediately — is answered by
  ADR-105: shared domain becomes kernel "once two capabilities use them"
  (`ADR-105…:114-116`). Today every prose consumer is writing-scoped, so
  writing owns the tables first; the DTO shapes are designed so the promotion
  to `app/kernel/contracts/` is a move, not a redesign.
- **B: hunks inside `AnalysisRun.outcome` JSONB.** Pro: prompt/schema/model
  metadata comes free. Con: `outcome` is write-once terminal state
  (`knowledge/models.py:103-104`) and mutable per-hunk decisions contradict
  it; JSONB hunks are not uniquely addressable; the table belongs to
  knowledge, which would break the capability boundary for a writing-owned
  concept. Rejected — this is the anti-pattern, recorded so it is not
  rediscovered.
- **C: transient client-side proposal (ghost-style).** Pro: zero schema.
  Con: no pending proposal survives reload, no accept record for the
  learning loop (`docs/features/INDEX.md:218`), no 2.4 snapshot to cite, and
  the backlog's own question (`:132`) stays open forever. Rejected as the
  contract, though the ghost remains the presentation precedent for the
  pending preview.
- **D: JSONB on an assistant session/turn.** Pro: exists for interviews.
  Con: continuation has no session row today (ephemeral stream,
  `app/capabilities/writing/continuation_routes.py:62-81`); inventing session semantics for prose proposals
  couples 2.2 to the chat capability. Rejected.

### 5.2 Hunk granularity

- **Whole-passage single hunk.** The rewrite replaces the selection as one
  indivisible hunk. Pro: simplest accept path, no diff algorithm. Con: the
  contract says "per hunk" because users must keep parts of a rewrite and
  reject others; a single hunk makes WRITE-004 ("accept or discard" becomes
  all-or-nothing) fail its own family shape and gives variants/co-author
  nothing to reuse.
- **Server-computed paragraph hunks (recommended).** The generation returns
  the full proposed passage; the server diffs base passage vs. proposed
  passage at paragraph granularity (on the canonical text) and stores one
  hunk per changed region with passage-relative base offsets, replacement
  text and a
  quote/prefix/suffix anchor in the `EvidenceSpan` shape. Pro: matches how a
  writer judges a rewrite (keep this paragraph's new wording, reject that
  one's tone); offset drift on sequential accepts is handled server-side by
  applying bottom-up (§7); the same diff serves variants (compare two
  proposals) and co-author (many small proposals). Con: needs one pure diff
  function and a decision on coordinates (D4).
- **Token/character hunks.** Pro: finest granularity. Con: unreviewable at
  prose scale, and every accept becomes offset bookkeeping fiction. Rejected.

### 5.3 The accept path

- **CAS + flush-first (recommended).** Accept = the client flushes autosave
  (so the editor's latest text has landed and the scene stamp is current),
  then `POST …/hunks/{id}/accept` **carrying no client stamp**. The service
  locks proposal, hunks and scene, compares the proposal's stored
  `body_version` (§6) with the scene's current stamp, re-derives the passage
  from the stored base passage plus all accepted hunks including this one,
  writes the scene through the existing CAS update using the stored stamp as
  `expected_version`, advances the proposal's stored stamp to the returned
  `body_version`, marks the hunk accepted, and returns the updated scene
  read. Because the proposal advances its own stamp after every accept it
  made, a second accept of another hunk is not stale — only an edit the
  proposal did not make is. Mismatch → 409 `proposal-stale`; no `Scene.body`
  write (the only write is `proposal.status = stale`); the user discards or
  regenerates. Pro: reuses the one proven
  concurrency mechanism; a parallel edit can never be silently overwritten;
  exactly-once under lock mirrors `EntitySuggestion`. Con: an intermediate
  edit anywhere in the scene (even outside the passage) stales the proposal —
  accepted deliberately for v1 (D5), because a passage-scoped stamp does not
  exist and inventing one is a second concurrency system.
- **Force-overwrite accept.** Pro: accept always works. Con: stamps-less
  writes are the documented last-writer-wins door (`schemas.py:244-246`) and
  using them for AI acceptance would let a stale proposal clobber fresh
  prose. Rejected outright.
- **Client-side apply (insert accepted text via `onChange`, let autosave
  land it).** Pro: no new write endpoint. Con: mixes unsaved editor state
  with server truth, breaks exactly-once (two tabs can both "accept"), makes
  the 409 semantics the editor's problem instead of the contract's, and
  cannot be asserted server-side in the E2E leg. Rejected.

## 6. Data model (recommended shape)

New tables, both `UserOwned` (UUID PK `uuid4`, `user_id` FK CASCADE + index,
per `app/kernel/db/base.py:31-41`). Both tables carry `created_at` + `updated_at(onupdate)` (hunks are mutable
in status even though their text never changes); FKs cascade, with run
linkage as plain values
following the `ConsistencyFinding.run_id` precedent
(`app/kernel/contracts/knowledge.py:177-180`).

`proposals`:

| Field | Shape | Why |
|---|---|---|
| `id`, `user_id`, `novel_id`, `scene_id` | UUID, FKs cascade | Scoping (rule 4); scene is the mutation target. |
| `kind` | String(40), code-tuple vocabulary | `rewrite` first; `variant`, `co_author`, `inline` later. String, not a PG enum — the `AssistantSession.mode` precedent (`chat/models.py:37-38`). |
| `status` | String(32): `pending\|partially_applied\|applied\|discarded\|stale` (`partially_applied` is 17 chars; 16 was a typo) | Lifecycle; `stale` is recorded when an accept is refused for stamp mismatch, so the panel can say so honestly. |
| `body_version` | String(64) | The proposal's running CAS stamp: the scene stamp at generation, advanced to the new stamp after every accept this proposal made (§7). An outside edit moves the scene stamp away from it ⇒ stale. Initially equals a `SourceVersion.content_hash` when 2.4 snapshots exist (§11). |
| `base_passage` | Text (canonical) | The passage exactly as generated from. Every accept re-derives the current passage from this text plus the accepted hunks (§7) — this is what makes multi-hunk acceptance well-defined. |
| `base_start` | Integer offset into the canonical body | Where the passage starts in the scene; this proposal's own accepts never move it (hunks act inside the passage). |
| `instruction` | Text, nullable | The user's rewrite instruction — the explicit user origin (rule 6). |
| `prompt_version`, `schema_version`, `model_config_hash` | as `AnalysisRun` | Rules 6–7 metadata (`knowledge/models.py:117-127`). Copied, not joined: 2.1 is soft (§11). |
| `job_id`, `run_id` | UUID values, no FK | Uniform-run seam; nullable until 2.1 covers writing runs. |
| `source_version_id` | UUID value, nullable | The 2.4 seam: cite a `SourceVersion` instead of duplicating the base text once 2.4 lands (§11). Nullable and FK-less in v1. |
| `created_at`, `updated_at` | Timestamps | Standard mutable-table convention (§6 intro). |

`proposal_hunks`:

| Field | Shape | Why |
|---|---|---|
| `id`, `proposal_id` | UUID PK, FK cascade | Addressable per-hunk endpoints. |
| `ordinal` | Integer | Stable review order; unique per proposal. |
| `base_start`, `base_end` | Integer offsets into `base_passage` | The exact region of the base passage this hunk replaces (for the passage's own location in the scene see `proposals.base_start`, D4). |
| `replacement` | Text (canonical `scene-prose/2`) | What accept inserts. Full canonical text, markers included — the generation contract must emit canonical prose (§9, risk R2). |
| `quote`, `prefix`, `suffix` | Text | `EvidenceSpan`-style anchor for honest stale/ambiguous faces (§9). |
| `status` | String(16): `pending\|accepted\|discarded` | Mirrors `EntitySuggestion.status` (`knowledge.py:152-153`). |
| `decided_at` | Timestamp, nullable | The accept/reject record the learning loop reopens on (`INDEX.md:218`). |
| `created_at`, `updated_at` | Timestamps | Standard mutable-table convention (§6 intro). |

No TTL in v1 (D9): pending proposals persist until decided; cleanup is a seam,
not a silent deletion. The paragraph diff itself is a pure function (kernel
candidate, §5.1) with its own unit tests: identical input → zero hunks
(a proposal with no hunks is never stored; generation reports "no change").

## 7. Interfaces

Endpoints (writing router, delegating immediately per the capability shape,
`docs/_shared/CONSTRAINTS.md:67-77`):

| Endpoint | Behaviour |
|---|---|
| `POST /novels/{novel_id}/scenes/{scene_id}/proposals` | Body: canonical selection text, instruction, `expected_version` (the flush-first stamp). The server verifies the stamp, resolves the selection to its unique occurrence in the canonical body (ambiguous duplicate → 409, the user narrows the selection), stores it as `base_passage` + `base_start`, runs the rewrite generation (new purpose, §9), diffs passage-relative, stores proposal + hunks, returns them. 409 if `expected_version` mismatches at generation time — the passage may have moved. |
| `GET /novels/{novel_id}/scenes/{scene_id}/proposals?status=pending` | The panel's read model; proposals for the scene, hunks included. The panel reads `pending`, `partially_applied` and `stale` (one call per status) and merges them oldest-first. |
| `POST …/proposals/{proposal_id}/hunks/{hunk_id}/accept` | No client stamp. Lock proposal + hunks + scene; a decided hunk → 409 `hunk_already_decided`; compare stored `body_version` vs the scene stamp (mismatch → 409 `proposal-stale`, mark proposal `stale`, no `Scene.body` write); derive the passage from `base_passage` with all accepted hunks plus this one applied bottom-up; splice over `[base_start, base_start + len(previously derived passage))`; CAS-write the scene with the stored stamp as `expected_version`; mark the hunk accepted; advance the proposal's `body_version` to the returned stamp; recompute proposal status (table below); return the updated scene read. |
| `POST …/proposals/{proposal_id}/hunks/{hunk_id}/discard` | Mark hunk `discarded` under lock and recompute proposal status. Same refusal rule as accept: a decided hunk (accepted or discarded) → 409 `hunk_already_decided` on either endpoint (exactly-once, the `EntitySuggestion` rule). Discard remains allowed on a `stale` proposal — it writes no scene text. |
| `POST …/proposals/{proposal_id}/discard` | Discard the whole proposal (all pending hunks). This is proposal-level housekeeping, not acceptance — per-hunk explicitness is untouched. |

Proposal status transitions (hunk decisions are the only inputs):

| From | Event | To |
|---|---|---|
| `pending` | a hunk accepted, others still pending | `partially_applied` |
| `pending`/`partially_applied` | a hunk discarded, others still pending | unchanged |
| `pending`/`partially_applied` | last pending hunk decided individually | `applied` if ≥1 accepted, else `discarded` |
| `pending`/`partially_applied` | proposal discard (all pending discarded at once; takes precedence over the row above) | `applied` if ≥1 accepted, else `discarded` |
| `pending`/`partially_applied` | accept refused (stamp mismatch) | `stale` — accept stays refused; discard still allowed → `applied` if ≥1 accepted, else `discarded` (same truth rule as proposal discard; amendment 2026-12-15) |
| any | accept/discard on a decided hunk | 409 `hunk_already_decided`, no change |

Accept is the only path this contract adds that mutates `Scene.body`
(autosave and continuation keep their existing paths), and it goes through the
same service code as a normal scene update, so word counts, stamps and the
409 contract are inherited, not reimplemented. The response carries the new
`body` + `body_version`; the client adopts the stamp and remounts via the
existing `documentEpoch` mechanism (the tested reload path,
`EditorColumn.tsx:522`) rather than typing into TipTap itself. In-place
application without remount is a builder optimisation, not a contract
requirement (§12, R4).

Generation seam: a new LLM purpose for rewrite (constant beside
`PURPOSE_PREFIX`, `app/kernel/llm/contract.py:23-29`), a `FakeProvider`
branch returning a deterministic altered passage (`fake.py:647-661`) so the
E2E leg runs offline under `NARRE_ALLOW_FAKE=1`, and a `response_schema` if
the builder chooses structured output over canonical-prose text
(`contract.py:110-127`).

## 8. Editor presentation (v1)

Per D7's recommendation: presentation is a proposals panel plus the selection
entry, not inline TipTap decorations.

- **Entry:** the selection bar gains a "Rewrite" button beside Bold/Italic,
  reusing `selectionStands` (`SceneEditor.tsx:553-588`, including its
  `sinkProposal === null` gate) and the `preventDefault` selection-preserving
  pattern (`:1137/:1161`). Clicking opens a
  small instruction prompt (tone + free instruction, the WRITE-004 shape,
  `INDEX.md:70`), flushes autosave, then creates the proposal.
- **Panel:** pending proposals for the active scene are listed with their
  hunks; each hunk shows the base text struck/dimmed and the replacement, with
  Accept / Discard buttons per hunk. Decided hunks stay visible as badges until the proposal is fully decided (amendment 2026-12-15; owner-confirm for this presentation detail still pending via the lead report); the
  scene text updates via the §7 response. A stale proposal shows an honest
  "the scene changed since this proposal — discard or regenerate" face, never
  a silent rewrite.
- **No accept-all in v1** (D8): the contract's point is explicit per-hunk
  review; a convenience loop over per-hunk calls is a later, separately
  decided surface.

Geometry (panel placement, dock vs. column, faces) is Stitch's to draw: the
implementation plan's first task is a Stitch round with an owner checkpoint
gate, per AGENTS.md. This design fixes behaviour and data, not pixels.

## 9. Risks and mitigations

- **R1 — offset drift between hunks.** Applying accepted hunks one by one
  invalidates later offsets and moves the scene stamp. Mitigation (§6/§7):
  hunk offsets are passage-relative to the stored `base_passage`; every
  accept re-derives the passage from base plus the full accepted set, applied
  bottom-up, splices it at `base_start`, and advances the proposal's stamp —
  so sequential accepts compose and only outside edits stale the proposal.
  Covered by integration tests accepting hunks in odd orders.
- **R2 — generated text is not canonical `scene-prose/2`.** If the model
  returns markdown-ish prose, markers corrupt on accept (ADR-106 byte
  contract). Mitigation: the generation prompt + fake both target canonical
  text; the diff/apply path treats replacement as opaque canonical text and
  never re-parses it; a malformed-prose test pins the behaviour. If canonical
  output proves unreliable in practice, that is a gold-set/quality question
  (rules 8–9), not a schema change.
- **R3 — autosave race at accept time.** The 800 ms debounce
  (`useAutosave.ts:51`) means the server stamp can lag the editor. Mitigation:
  flush-first gate before create and before accept (the continuation
  precedent, `WorkspacePage.tsx:414`); a flush 409 aborts with the
  existing conflict face, and the user resolves it before any accept.
- **R4 — caret loss on accept.** The v1 path remounts via `documentEpoch`;
  the caret may jump. Mitigation: accepted as v1 behaviour, recorded here;
  in-place application is an optimisation seam once the contract is proven.
- **R5 — migration/model drift and generated artifacts.** A new table touches
  the single-head test, the empty-DB-equals-models test, scoping tests and
  `just check-generated`. Mitigation: model + migration in one commit,
  `just db-revision` off head `bed4cdecd2b1`, gates in the plan (§12).
- **R6 — scope creep into 2.1/2.4.** Building the uniform run or scene
  versions inside this wave would double it. Mitigation: value-only seams
  (`job_id`/`run_id`/`source_version_id`, §6, §11); neither table exists in
  this wave.

## 10. Tests and proof

- **Unit:** pure paragraph-diff (empty diff → no proposal; marker-only
  changes; multi-paragraph insertion/deletion); hunk offset application
  bottom-up; fake-purpose branch.
- **Integration (backend):** create → accept two hunks of one proposal in
  sequence (odd order), final passage holds both replacements; per-hunk
  accept/discard exactly-once (accept or discard on a decided hunk → 409
  `hunk_already_decided`); accept with stale stamp → 409 and
  proposal `stale`, scene body byte-identical; accept after an intervening
  autosave edit → refused; discard-all transitions; scoping (another user's
  proposal is invisible); model+migration parity gates stay green.
- **Frontend unit:** selection-bar entry appears only with a non-empty
  selection; panel renders pending hunks, stale face and decided states;
  accept adopts the returned stamp.
- **E2E leg (the Lane A proof):** real UI + backend + DB with the fake
  provider — select a passage, rewrite with an instruction, accept hunk 1 and hunk 2
  (in that order), reload the page, assert the scene contains both accepted
  replacements; then edit the scene, attempt to accept the still-pending
  hunk 3, assert refusal (proposal `stale`) and unchanged text, and discard
  hunk 3. Existing
  writing suites (`test_editor_e2e.py`, `test_continuation_e2e.py`,
  `test_workspace_e2e.py`) must stay green — continuation behaviour is
  untouched.

## 11. Dependencies and seams

- **2.4 Versions and comments (snapshot seam).** 2.4 will add append-only
  scene versions with diffs (`ROADMAP.md:125`); no such table exists today.
  `SourceVersion` already dedups snapshots by content hash
  (`knowledge/models.py:49-90`) and ADR-105 records that 2.4's versions tie
  into it (`ADR-105…:262-263`). This design therefore stores
  `body_version` (initially that hash) and a nullable `source_version_id`
  value, and builds no version table. When 2.4 lands, proposals cite
  snapshots instead of carrying base offsets' meaning alone; nothing in the
  hunk shape changes.
- **2.1 Uniform run (soft).** 2.1 has landed for knowledge only
  (`AnalysisRun`); writing runs write no `AnalysisRun`. The proposal records
  prompt/schema versions and model-config hash itself and carries
  `job_id`/`run_id` as plain values, exactly like `ConsistencyFinding.run_id`
  (`knowledge.py:177-180`). If 2.1 later covers writing runs, the values gain
  a target; the proposal shape does not change. This contract must not wait
  for 2.1 to finish.
- **Consumers after rewrite.** Variants (WRITE-008) reopen only when the
  full `INDEX.md:214` condition holds — this contract exists **and** one
  continuation proves too narrow. A variant set, when that day comes, is N
  proposals over one passage,
  compared in the panel. Co-author (WRITE-006, `INDEX.md:74`) is a session
  emitting proposals — its open backlog question (own table vs. prompt-history
  entries, backlog `:123`) is answered by this contract for the proposal part:
  proposals have their own tables regardless of which session produced them.
  Inline suggestions (WRITE-007) are latency-critical ghost text; they reuse
  the hunk shape only if they become accept-scoped rather than tail-inserts.
- **Kernel promotion.** When the transient frontend chat sink is persisted as proposals, or a
  second capability consumes proposals, the DTOs and the pure diff move to `app/kernel/`
  (ADR-105's two-consumer rule, `:114-116`). Until then they live in writing.

## 12. Size

Lane A, small wave: 4 tasks in the plan (Stitch round; backend contract;
editor surface + E2E leg; whole-branch review and closeout). Rough hand-edited
surface: 1 migration + models/schemas/service/router in writing, 1 pure diff
function, fake-purpose branch, panel + selection entry + hooks + 3 catalogs'
new keys, unit/integration tests and one E2E leg — estimated 1,800–2,500
changed lines across ~20 files, of which tests are roughly a third. Largest
unknown is the Stitch geometry's effect on panel placement (dock registry
extension precedent: the lore-graph tab, `2026-12-11-lore-graph-tab-design.md`).

## 13. Owner decisions

Implementation does not start until the owner decides these (recommendation
marked ▸):

- **D1 — Stored or transient?** ▸ Stored tables (§5.1 A): survives reload,
  gives exactly-once and the learning-loop record. Transient (C) is cheaper
  but fails the contract's purpose.
- **D2 — Placement.** ▸ Writing capability now, kernel promotion at the
  second consumer (ADR-105). Kernel-immediately would freeze an abstraction
  with one consumer.
- **D3 — Granularity.** ▸ Server-computed paragraph hunks (§5.2). Single
  whole-passage hunk fails WRITE-004's shape; token hunks are unreviewable.
- **D4 — Coordinates.** ▸ Hunk offsets into the stored base passage; the
  passage's own `base_start` is an offset into the canonical `scene-prose/2`
  body. Plus an `EvidenceSpan`-style quote/prefix/suffix anchor per hunk. Pure
  N-coordinates would need ADR-106's deferred side maps built first; pure
  offsets alone cannot say "ambiguous" honestly.
- **D5 — Conflict semantics.** ▸ Stamp mismatch ⇒ refuse, mark `stale`, user
  discards or regenerates. Auto re-anchor via the quote anchor is a later
  seam (`EvidenceSpan` resolution states are the precedent); force-overwrite
  is rejected (§5.3).
- **D6 — First consumer scope.** ▸ Rewrite-selection only; continuation keeps
  its ghost path and becomes a proposal consumer when a variant needs it.
- **D7 — Presentation.** ▸ Selection entry + proposals panel with per-hunk
  base/replacement text; inline TipTap diff decorations deferred. Geometry
  via Stitch round + owner checkpoint before any UI code.
- **D8 — Accept-all.** ▸ No accept-all in v1; every acceptance is an explicit
  per-hunk click. Revisit only with usage evidence.
- **D9 — Retention.** ▸ No TTL in v1; pending proposals persist until
  decided. A cleanup rule arrives with 2.4's versioning story, not as a
  silent deletion here.