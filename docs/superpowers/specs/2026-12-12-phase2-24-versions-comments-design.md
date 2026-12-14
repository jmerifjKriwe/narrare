# Phase 2 contract 2.4 — Versions and Comments (design)

> **Status:** Owner decisions OD-1…OD-11 approved as recommended
> (option A throughout, owner release relayed by the lead 2026-12-12;
> re-confirmed in the 2026-12-14 refresh round — decisions unchanged).
> Implementation has not started; it needs the owner's separate explicit
> release. Date: 2026-12-12. Verified 2026-12-12 at planning base
> `f7fb302ec`; refreshed 2026-12-14 at `f46f38525` (merge of
> `narrare/main` `37b1c0eb2` into `feat/phase2-24-versions-comments`)
> with `path:line` citations re-pinned (writing/knowledge seam splits).
> **Type:** Design for a **Lane A** capability change (`AGENTS.md`, Lane A:
> new endpoint, schema change, new user-visible surface, new E2E leg) in the
> `writing` capability. Not an implementation plan (the plan is
> `docs/superpowers/plans/2026-12-12-phase2-24-versions-comments-plan.md`).
> **Contract:** `ROADMAP.md:125` — "Append-only scene versions with diffs;
> comments anchored to a passage" — unlocks "Revision history, editorial
> comments". Phase 2 exit (`ROADMAP.md:133-134`): "every family below can be
> built as a variant of a contract, not as a new subsystem."
> **Origin:** the evidence-and-run foundation's deferral
> (`docs/superpowers/specs/2026-12-01-evidence-run-foundation-design.md:309-312`:
> "When ROADMAP contract 2.4 (append-only scene versions) creates versions by
> another rule, that contract decides retention over the unreferenced ones")
> and the Phase 3 Editing wave that rides this model (`ROADMAP.md:160`).
> **Authority:** the v2 architecture spec
> (`docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`,
> cited as "spec"), `docs/_shared/CONSTRAINTS.md` (the nine rules), and
> `AGENTS.md` (lanes, git, verify). The concept
> `docs/superpowers/specs/2026-11-30-evidence-based-ai-quality-architecture-design.md`
> (§9.1–9.2, §13, cited as "concept") already decided the anchor form; this
> design reuses that decision instead of inventing a second one.

---

## 1. Intent and why

A Narrare scene today is exactly one text: `Scene.body`, overwritten in
place by every autosave (`app/kernel/contracts/novel.py:135-139`,
`app/capabilities/writing/web/useAutosave.ts:51,148-154`). The only stamp of
what the text was is `body_version`, a hash computed on read
(`app/capabilities/writing/scenes.py:33-40`,
`app/capabilities/writing/schemas.py:332-335`) — it proves the text changed,
it does not keep the changed text. There is no `scene_versions` table
(search for `SceneVersion` in `app/` and `web/` finds only the unrelated
planning conflict class `SceneVersionConflict`,
`app/capabilities/planning/web/planningQuery.ts:304`, used in
`sceneDrillIn.tsx:32,284`), no comment or annotation model in
`writing` or `knowledge`, and no text-diff library anywhere
(`pyproject.toml:7-27`, `web/package.json:15-29` carry none; the prompts
diff is two texts side by side, `app/capabilities/prompts/schemas.py:60-64`,
`app/capabilities/prompts/web/PromptEditor.tsx:444-479`).

Two consequences follow. First, **revision history has nothing to show**:
the Phase 3 Editing wave ("revision history and editorial comments. Rides
the version model", `ROADMAP.md:160`; inventory rows
`docs/features/INDEX.md:152-153`, state `designed`) cannot be built as a
variant of anything, because no append-only scene text exists to list,
diff, or restore. Second, **passage-level remarks have nowhere to live**:
a consistency finding is anchored only through knowledge's `EvidenceSpan`;
an author's own remark on a passage ("this paragraph rushes"), a reviewer's
note, or the future editorial thread has no row, no anchor, and no
resolution state.

The one versioned text that does exist — knowledge's `SourceVersion`
(`app/capabilities/knowledge/models.py:49-90`) — was built for a different
job: it is materialised only by a reference from a run or a span, is
deduplicated by content (`UNIQUE (user_id, scene_id, content_hash)`,
`:63`), and collapses A→B→A back to the older row. That is correct for
evidence and wrong for a user-visible history, which must show A, then B,
then A again as three moments. The evidence design said so itself and
handed the retention question to this contract
(`2026-12-01-evidence-run-foundation-design.md:309-312`). Contract 2.4 is
where that handover is answered.

This design therefore establishes, inside the `writing` capability:

- an **append-only scene-version model** (snapshots of the stored body,
  chronological, never updated or deleted by editing) with a **derived
  diff** between any two versions read on demand;
- a **comment model anchored to a passage** by the anchor form the concept
  already decided (quote plus short prefix/suffix in the normal form,
  concrete cited version, resolution state — concept §9.2, §13), with a
  separate editorial state (`open`/`resolved`);
- the **minimal user-reachable surfaces** (history list, diff view,
  restore, comment from the editor selection, comment panel) that standing
  rule 2 requires before either model counts as done — the full Stitch
  editing drafts are the Phase 3 wave's, not this contract's scope (§2).

## 2. Goals, non-goals, anti-goals

**Goals**

- G1 — Every explicit snapshot of a scene is kept append-only, in order,
  with who/what made it (`kind`), when, and over which text (`content_hash`
  = today's `body_version` function, `app/kernel/evidence/hashing.py:25-27`).
  Restoring a version appends a new version; no row is ever rewritten or
  rolled back in place.
- G2 — Any two versions of a scene can be diffed on read (paragraph hunks,
  word highlight inside a changed paragraph), with no hunk stored and no
  new dependency.
- G3 — A comment carries its body, the scene and the concrete scene version
  it cites, the quoted passage with 32-character prefix/suffix in normal-form
  coordinates, and two independent states: editorial (`open`/`resolved`)
  and anchor (`current`/`shifted`/`ambiguous`/`stale`, the `EvidenceSpan`
  vocabulary, `app/kernel/evidence/quotes.py:22-23`).
- G4 — An anchor never silently moves to another version. Re-resolution
  happens only at defined writers: comment creation and every body write
  through the writing service (autosave `update_scene`, split, undo-split,
  restore, snapshot — §6.3, §6.6); an unresolvable passage reads
  `ambiguous` or `stale`, never a guess.
- G5 — The relationship to `SourceVersion` is stated, not duplicated by
  accident: one hash function, one resolver, one normal form — two tables
  with two lifecycles (§5, OD-10).
- G6 — A green E2E leg per seam drives the real UI → API → database path
  (rule 2): snapshot and restore from the editor surface; diff from the
  history surface; comment on a selection, edit the prose, see the anchor
  state answer honestly.

**Non-goals** (later waves or contracts; each names its trigger)

- Threaded comment trees, replies, @mentions, multi-author presence.
  One user per instance is the operating model (ADR-101); a comment is a
  single authored note with an editorial state. Threads reopen when a
  second author exists.
- Selective per-hunk restore (the Stitch draft's "#REV-872 selektiv
  wiederherstellen", `docs/design/stitch/screens/editing/revision-history.html:53`).
  Hunk-level acceptance is contract 2.2's proposal model, not a read-only
  history diff.
- Proposal/accept machinery (2.2), AI rewrite or co-author surfaces, and
  any comment-suggested edit ("Übernehmen (Auto-Diff)",
  `docs/design/stitch/screens/editing/editorial-comments.html:315`). The
  2.4 snapshot writer is the seam a later proposal-accept calls (§9).
- Exporting versions or comments through the interchange archive. (The
  import-*revision* path's effect on existing rows is decided in §6.6 /
  OD-11; the archive format itself does not grow in this contract.)
- Export/import of versions or comments; the archive carries no anchor
  today and stays that way in this contract.
- Retention/purge automation and per-autosave snapshotting (§5, OD-2/OD-3).
- Editing the Stitch drafts' full geometry (thread column, AI summaries,
  lore diff) — that is the Phase 3 Editing wave after its own harmonization
  round. This contract ships the minimal faces its E2E legs prove, drawn
  from the existing drafts (`docs/design/stitch/screens/editing/`,
  indexed `docs/design/stitch/README.md:154-155`) after a checked round.

**Anti-goals**

- A version per autosave. The editor saves after 800 ms of quiet
  (`useAutosave.ts:51`); one version per save is unaffordable and noisy
  (concept §9.1; evidence design §2 anti-goals). Snapshots are events, not
  keystrokes.
- A second anchor identity beside `EvidenceSpan`'s. Offsets are derived
  metadata, never identity (concept §9.2; `2026-10-25-v2-foundation.md:423-427`
  as adopted there).
- Silent anchor carry-over to a newer version — the exact move the concept
  forbids (§13: "A silent carry-over to another source version is not
  permitted").
- Fuzzy matching, embedding search, or "best hit" anchoring (§6.4).
- A stored normal form, a stored diff, or a stored editor-position offset
  as truth (formatting wave §5.8 N3/M6 — the maps are derived or the
  normal form is resolved through the kernel reader).
- The `writing` capability importing `knowledge` (or the reverse) to reach
  each other's tables (rule 1). Shared machinery already lives in the
  kernel (`app/kernel/evidence/`, `app/kernel/content/`) and stays there.
- A second run mechanism, a background job, or any side effect in the
  request path beyond the request's own transaction (rules 2–3, spec §9 D14).

## 3. Constraints — the nine rules applied

| # | Rule (`docs/_shared/CONSTRAINTS.md`) | What it forces here |
|---|---|---|
| 1 | One capability, one folder; no cross-capability imports; shared domain in `app/kernel/` | Both new tables live in `writing` (`app/capabilities/writing/models.py`, `DailyWords :26-45` beside `ScenePassage :48-70`). The resolver and normal form are kernel imports (`app/kernel/evidence/quotes.py:102`, `app/kernel/content/__init__.py:37`) — already shared, no new kernel surface needed except possibly none at all. |
| 2 | Done only with a green E2E through real UI/backend/database; only fakes are LLM/embedding providers at their boundary | Each seam ships its E2E leg in the same task (§10). No fake is needed: versions and comments are deterministic. A backend-only contract would not count as done (OD-9). |
| 3 | No side effect beyond the request's own transaction | Snapshot, restore, comment creation and re-resolution all write inside the caller's transaction (the `materialise_scenes` shape, `evidence.py:134-183`: "never commits"). Diff is computed on read, writes nothing. No job is enqueued. |
| 4 | Every user-owned row carries `user_id`; access through the scoped repository | `UserOwned` base (`app/kernel/db/base.py:31-41`), `ScopedRepository` (`:44-69`); `WritingService` facade is already user-scoped (`service.py:48-56`; repositories instantiated in `base.py:26-36`). |
| 5 | English in code/tests/dev docs; user-visible text in every catalog (`en`/`de`/`fr`), sorted, same keys | All new labels land in `app/capabilities/writing/web/i18n/{en,de,fr}.json` (namespace `writing.*`) in the same task as the face that shows them. This doc and the plan are English. |
| 6 | Newly accepted statements need evidence or an explicit user origin | A comment is an explicit user origin by construction (the author wrote it in the editor). A snapshot makes no statement. Nothing here auto-accepts AI text. |
| 7 | Prompt/schema version mandatory for new analyses | No analysis is added. If a future analysis reads scene versions, it materialises `SourceVersion` as today — untouched. |
| 8 | Model/method change needs a versioned gold set | No model or method changes. The anchor resolver is the existing kernel resolver, unchanged. |
| 9 | Quality measured before adoption | Not triggered; no quality claim is made for diff readability beyond the E2E legs and the marker-heavy unit fixtures in §11. |

Plus the standing shape: schema change + reviewed Alembic revision in one
commit, downgrade ships without a body (`CONTRIBUTING.md:135-148`,
`justfile:264-266`); model registration by convention
(`app/kernel/db/revisions.py:144-179`, re-exported by the `migrate.py` facade); statuses are closed string tuples in
code (the tree's `CheckConstraint` precedents are kernel-side —
`ownerless_is_download`, `jobs/models.py:70-73`, and `last_check_pair`,
`embeddings/models.py:73-76` — capability vocabularies stay closed
tuples); a task is a seam — surface,
code, and E2E leg in one commit (`AGENTS.md`, "A task is a seam, not a
file"); Stitch is the sole UI design authority, archived HTML is never
hand-edited; one E2E stack at a time, `de-DE` browser contexts.

## 4. IST — where the tree stands (verified 2026-12-12)

| Fact | Where |
|---|---|
| Contract line and Phase 2 exit | `ROADMAP.md:125`, exit `:133-134`; Editing wave rides the version model, `ROADMAP.md:160` |
| Inventory: revision history + editorial comments are `designed`, phase 3, no backend | `docs/features/INDEX.md:152-153` |
| `SourceVersion`: immutable, deduped by `(user_id, scene_id, content_hash)`, `scene_id` a value with **no FK** (Q2), `novel_id` FK CASCADE is the deletion unit, text stored byte-for-byte, `char_count` | `app/capabilities/knowledge/models.py:49-90` (unique `:63`, rationale `:15-27,57-58`) |
| `EvidenceSpan`: cited half never moves (`source_version_id`, `start_n`, `end_n`), checked half + `resolution ∈ current\|shifted\|ambiguous\|stale`, `quote`/`prefix`/`suffix` server-cut at 32 chars | `models.py:158-193`; `quotes.py:22-25` (`RESOLUTIONS`, `CONTEXT_CHARACTERS = 32`) |
| Sole writer of `SourceVersion` is knowledge's `materialise_scenes` — by reference only, `ON CONFLICT DO NOTHING`, re-checks the scene's spans in the same transaction, never commits | `app/capabilities/knowledge/evidence.py:3-10,134-183`; only production caller is the consistency job (`consistency.py:236` (materialise), `:369` (attach); `jobs.py` is now a handlers facade) |
| Retention of `SourceVersion` deferred to this contract | `2026-12-01-evidence-run-foundation-design.md:305-312` |
| One hash over scene text: `content_hash = sha256(text.encode()).hexdigest()`; writing's `body_version(body)` is that function | `app/kernel/evidence/hashing.py:25-27`; `writing/scenes.py:33-40` (re-exported by the `service.py` facade) |
| Kernel resolver `resolve_quote(normal_text, quote, prefix, suffix) -> Resolved\|Ambiguous\|NotFound`, whitespace-fold only, offsets in normal-form coordinates; blank quote refused | `app/kernel/evidence/quotes.py:102-126` |
| Normal form is a projection, never stored: `project_text(text, SCENE_PROFILE_ID)`; `Scene.body` is canonical `scene-prose/2` stored text with `*`/`**` markers | `app/kernel/content/__init__.py:37-38`, `project.py:1-17`; `novel.py:135-139`; `web/lib/content/serialize.ts:83-84` |
| `Scene` is a kernel contract row: `id`, `chapter_id` FK CASCADE, `position`, `title`, `body`, timestamps; deferrable unique `(chapter_id, position)` | `app/kernel/contracts/novel.py:113-152` |
| Writing versioning today = optimistic concurrency only: `expected_version` CAS on body writes, absent stamp = overwrite, 409 carries the stored scene; autosave debounce 800 ms | `writing/schemas.py:240-246` (unchanged lines); `writing/scenes.py:126-188` (CAS `:166-173`, commit `:186`); `useAutosave.ts` unchanged (`:51,148-176`) |
| No `scene_versions` table, no comment/annotation model, no `ReviewDecision` in `app/` | search 2026-12-14 (only `SceneVersionConflict`, `planningQuery.ts:304`) |
| Split: old scene keeps its id and takes the first part, new scene (new id) the rest; undo deletes the created scene **unless the successor carries `ScenePassage` links — then it refuses 409, nothing written** | `writing/scenes.py:201-278` (split), `:280-388` (undo), guard `:359-362`; `ScenePassage` `writing/models.py:48-70` |
| Import revision: matched chapter's scenes are deleted and recreated with new ids; guard is prose equality + timestamps, no textual diff | `app/kernel/interchange/repositories.py:146-156` (replace), `merging.py:108-144` (guard); writing entry `writing/interchange.py:116-178` |
| Existing "diff" precedents: prompts two-pane compare (no hunks), word-count delta on save; no diff library in Python or web deps | `prompts/schemas.py:60-64`, `prompts/service.py:299-308`, `PromptEditor.tsx:444-479`; `writing/scenes.py:180-185` (word-count delta); `pyproject.toml:7-27`, `web/package.json:15-29` |
| 2.2 Proposal/Diff contract does not exist yet: no spec/plan for text hunks; the assistant-sessions `Proposal` is typed entity slots, not prose hunks. The landed free-chat sink is an ephemeral editor ghost proposal (Tab/Esc), explicitly no backend/per-hunk contract — adjacent seam, not 2.2 | `ROADMAP.md:123`; `2026-11-20-assistant-sessions-design.md:5-8,24-25`; `chat/schemas.py:233-242` |
| Stitch drafts exist for both faces (side-by-side diff reader, comment column, cursor-position new-comment) but are Phase 3 geometry with threads/AI extras | `docs/design/stitch/screens/editing/revision-history.html`, `editorial-comments.html`; index `docs/design/stitch/README.md:154-155` |
| Editor: pared TipTap (`PROSE_EXTENSIONS` `SceneEditor.tsx:231-246`); decorations exist for zen dimming (`zenFocus.ts:143` extension, `:80/:108` decorations) and the free-chat sink (`sinkPlugin.ts:275`); selection `(from,to)` used for the floating bar (`:202-220`, `coordsAtPos :209-210`) and split (`SceneSplit.tsx:106-179`); parent receives only whole-body strings (`EditorColumn.tsx:376-392`); no exported passage type, no comment decoration; the selection bar is suppressed while a sink proposal is active (`SceneEditor.tsx:566`) |
| N→editor / N→stored offset maps exist in spec only (formatting wave §5.8 M6, `:400-441`), not as code in `app/kernel/content/` or `web/lib/content/` | `2026-11-30-formatting-wave-design.md:379-441` |
| Writing capability shape (post seam-split): facade `service.py` over mixins (`scenes.py`, `base.py:26-36` scope), `scenes_routes.py` (`/api/writing` `:24`, scene routes `:27-190`; typed `DomainError` handling, handlers return the service call), `scene_repository.py:22`, `DailyWords` + `ScenePassage` in `models.py:26-70`, `web/` + `e2e/` (**10 legs**, `conftest.py:32-83` stack fixture) | `app/capabilities/writing/` (`capability.yaml:1-8` unchanged, facts only) |
| Migration conventions: model + revision in one commit, `just db-revision` autogenerate then read/fix, downgrade without body raises | `CONTRIBUTING.md:135-148`; `justfile:264-266` (`db-revision`), `:270-280` (`generate`/`check-generated`); precedents `9d3b71c4ae52_*.py:43-78,147-157`, `a2a1bab7a298_*.py:41-118` |
| Concept decisions already taken: anchor = quote + prefix/suffix, not offset; TipTap decorations not marks; re-resolve or mark stale, never silent carry-over | concept §9.2 (`:397-424`), §13 (`:746-770`); adopted by the evidence foundation §6.2/§6.5 (`:314-470`) |

## 5. Approaches considered

Three independent axes. Each lists the real options, the trade-off that
actually bites, and the recommendation carried into §6. The owner decisions
in §7 are the same axes, numbered for the approval conversation.

### 5.1 Versions model — where append-only scene text lives

- **A. Writing-owned `scene_versions` table (recommended in §6).** A new
  table in `writing/models.py` mirroring `SourceVersion`'s columns plus
  `kind`, `label`, `restored_from_version_id` (the version this one was restored
  from, a value). Snapshots are explicit events (§6.1); rows are
  chronological even for A→B→A. Cost: scene text can exist twice on disk —
  once as a `SourceVersion` when knowledge references it, once as a
  `SceneVersion` when the author snapshots it. The duplication is bounded
  by explicit snapshots (not autosaves) and buys the right lifecycle:
  history never collapses, knowledge never learns about author snapshots,
  and rule 1 stays intact without moving any table.
- **B. Promote `SourceVersion` to shared kernel domain and reuse it.**
  Move the model and `materialise_scenes` into `app/kernel/evidence/`
  (the kernel already owns hashing and the resolver), add sequence/`kind`
  columns, and let both capabilities write it. Cost: a table-ownership
  migration plus knowledge refactor inside this contract; worse, the
  dedup unique key must be dropped or histories collapse A→B→A, and
  dropping it changes evidence semantics other features rely on
  (§6.5's "the live row is the one whose hash matches"). The saving —
  one copy of the text — does not pay for touching the landed foundation
  in its first consumer contract. Rejected for 2.4; recorded as a future
  consolidation enhancement (OD-10).
- **C. Snapshot on every autosave (or a coalesced autosave).** Rejected
  outright: the concept and the evidence design both forbid it (§2
  anti-goals), the row count is unbounded (`useAutosave.ts:51`), and a
  history of 800 ms-quiet states is not a revision history an author can
  read.

### 5.2 Comment anchor — what a passage reference is

- **A. Quote + prefix/suffix in the normal form, cited version, resolution
  state (recommended).** The concept's decided form (§9.2/§13): identity
  is the quote and its 32-character context, resolved by the kernel
  resolver against a concrete version's normal form; `start_n`/`end_n`
  are derived metadata. Survives edits elsewhere in the scene, answers
  `shifted` honestly, and reuses landed machinery
  (`resolve_quote`, `project_text`, `EvidenceSpan`'s state table).
  Cost: the editor needs the N→editor-position map that today exists only
  in spec (formatting wave §5.8 M6) to draw decorations — that map is a
  named task deliverable (§10, Task 4), inside the writing web bundle so
  the lane stays contained.
- **B. Editor offsets only (`from`/`to` in the ProseMirror document).**
  Cheapest to draw, first to break: any edit before the passage, any
  marker change, any split invalidates it, and the server cannot resolve
  an editor position against stored text without the same missing map.
  It also contradicts the foundation plan's adopted rule ("quote plus
  short prefix and suffix, no offset", `2026-10-25-v2-foundation.md:423-427`).
  Rejected.
- **C. Stable paragraph/block ids in the stored format.** Would need ids
  carried in canonical `scene-prose/2` text — a format change touching
  the normal form, interchange, import/export, and every reader. Far
  beyond this contract and irreversible in the wrong direction.
  Rejected; if anchoring ever proves too fragile in use, this is the
  documented reopening (trigger: `ambiguous` rate on real comments).

### 5.3 Diff representation — derived on read

- **A. Paragraph hunks derived on read with the standard library,
  word-level highlight inside changed pairs (recommended).** Versions are
  truth; diffs are a read model. Comparison basis is pinned: paragraphs
  are compared in the **normal form** (a formatting-only edit — markers
  added, no words changed — produces no hunk; the history list's live flag
  still differs by hash, and says so), while the rendered text is the
  **stored** block text, cut per block via `parse_document`
  (`app/kernel/content/parse.py:168`) and rendered through
  `Document(children=[block])` + `serialize_document`
  (`ast.py:110`, `serialize.py:157`) — no kernel change. Python's
  `difflib.SequenceMatcher` (with `autojunk=False`, both levels) over
  normal-form paragraphs answers `{kind: equal|delete|insert|replace,
  old_start, old_end, new_start, new_end}` hunks; a changed pair gets a
  token-level highlight computed on normal-form tokens and mapped onto
  the stored pair by token position. No dependency, no stored hunk to
  invalidate, identical shape to what 2.2 will need per hunk (OD-8).
  Cost: two guards are required (§11) — a paragraph-count cap for the
  block matcher and a token cap per paragraph (over the cap the hunk
  answers `word_pairs = null`, an honest paragraph-level replace).
- **B. Store hunks with each version.** Duplicates derivable data, must be
  recomputed on any algorithm change, and couples the table to a
  presentation. Rejected.
- **C. Client-side diff library.** A new web dependency for a read-only
  view, and the server-side shape 2.2 needs would still have to exist.
  Rejected (the v1 archive reached the same verdict: "No data model…
  Diff state remains derived", `CR-AUFG-07-18-diff-view-standardization.md:62` (data-model section)).

## 6. Recommended design (subject to §7)

### 6.1 `scene_versions` — schema and snapshot writer

    scene_versions
      id            UUID pk
      user_id       UUID fk users.id CASCADE, indexed        (UserOwned)
      novel_id      UUID fk novels.id CASCADE                -- deletion unit
      scene_id      UUID, indexed, NO fk                     -- a value (see below)
      content_hash  String(64)                               -- content_hash(stored body)
      text          Text                                     -- stored body, byte for byte
      char_count    Integer
      kind          String(16)  -- manual|restore|comment-anchor|split|import-replace
      label         String(120) | NULL                       -- author's word, manual only
      restored_from_version_id UUID | NULL                   -- self-ref: version restored from
      created_at    timestamptz
      INDEX (user_id, scene_id, created_at DESC, id DESC)    -- history order

- `scene_id` is a value, not a foreign key — deliberately the
  `SourceVersion` choice (Q2, `knowledge/models.py:57-58,81-82`): a scene
  split keeps the old id on the first half, an import revision replaces
  ids wholesale (`interchange/repositories.py:146-156`); a cascading FK would silently
  delete history on operations that today do not ask. The novel is the
  deletion unit, exactly as for `SourceVersion`. The read model derives
  reachability from live scenes; a version whose scene is gone is simply
  not listed anywhere (OD-3 asks the owner to confirm this trade).
- **No unique key on `(user_id, scene_id, content_hash)`.** Chronology is
  the point: A→B→A is three rows. The writer instead deduplicates only
  consecutively: snapshotting the text that is already the latest version
  answers that row and writes nothing. That bound — not a purge — is what
  keeps storage honest in this contract.
- `user_id` overrides the inherited indexed column to drop the single-column
  index, the tree's #749 precedent (`knowledge/models.py:77-79`); the composite
  history index above is the only one. `restored_from_version_id` is a
  self-reference to `scene_versions` (a value, no FK constraint named after
  knowledge's `SourceVersion` — the name collision is avoided deliberately).
- **One writer**, in the writing service's scene mixin (`scenes.py`;
  `WritingService` is a composing facade, `service.py:48-56`):
  `append_scene_version(scene, *, kind, label=None, restored_from_version_id=None)`.
  It reads the scene under its own scope (the scene row the calling
  transaction already holds — split's CAS `scenes.py:236-239` included), hashes the
  stored body with the kernel `content_hash`, dedups consecutively, and
  flushes without committing. It does **not** re-resolve comments itself:
  re-resolution is hooked at the body-write sites (§6.3) after the new text
  is in place, never against the pre-write body. Callers: manual snapshot
  endpoint, restore, comment creation (§6.3), scene split, import (§6.6).
  A future 2.2 proposal-accept calls
  the same function with `kind` extended by that contract's own decision —
  not pre-decided here.
- Kinds are a closed tuple in code (`SCENE_VERSION_KINDS`), the tree's
  vocabulary pattern (the tree's `CheckConstraint` precedents are kernel-side: `jobs/models.py:70-73`, `embeddings/models.py:73-76`).

### 6.2 Endpoints and restore semantics

Under the existing `/api/writing` prefix (`scenes_routes.py:24`, mounted
by the `router.py` facade), beside the scene sub-resources
(`scenes_routes.py:27-190`), following the current handler shape (typed
errors handled centrally — `writing/errors.py:13,77`,
`app/kernel/errors.py:60,80` — no per-handler try/except):

- **Flush first (snapshot, restore, comment creation).** All three actions
  race the editor's dirty state: autosave debounces 800 ms
  (`useAutosave.ts:51`) and a version taken inside that window would
  snapshot the *previous* text, a restore would silently discard the
  unsaved edit (its CAS still matches the saved body), and a comment on
  freshly typed words would resolve against saved text that lacks them.
  The tree already owns the required pattern — split flushes, checks the
  outcome is `clean`/`saved`, and only then sends `documentVersion()`
  (`WorkspacePage.tsx:830-886` — flush `:833`, outcome gate `:840`, stamp `:845`; `useAutosave.ts:58-82`, unchanged). Snapshot, restore
  and comment creation follow it verbatim: flush → outcome gate →
  `expected_version` = the flushed document version. A restore attempted
  while the editor held unsaved text additionally confirms first, with
  "snapshot current text, then restore" as the default door, so the
  discarded state always exists as a version unless the author refuses it.

- `GET    /scenes/{scene_id}/versions` — history list, newest first,
  metadata only (id, kind, label, char_count, created_at, is-live flag
  derived by hash comparison against the live scene, the §6.5 display
  fact of the evidence design).
- `POST   /scenes/{scene_id}/versions` — manual snapshot of the live body;
  optional `label`; answers the (possibly deduplicated) row. CAS is not
  needed: the snapshot takes the text the transaction read.
- `GET    /scenes/{scene_id}/versions/{version_id}` — one version's stored
  text, for the diff view and restore preview.
- `GET    /scenes/{scene_id}/versions/{version_id}/diff?against={id|live}` —
  paragraph hunks (§5.3A) plus per-paragraph word highlights for changed
  pairs; `against=live` diffs against the saved live body (the read never
  flushes — the face labels it "saved text"); derived on read, writes
  nothing (rule 3).
- `POST   /scenes/{scene_id}/versions/{version_id}/restore` — with
  `expected_version`: a single **non-committing-until-complete**
  `restore_scene_version` service method (it must not call `update_scene`,
  which commits itself at `scenes.py:186` and would strand the appended
  row): lock/read the scene under scope, CAS-check against
  `expected_version` (the `scenes.py:166-173` check shape, 409 carrying the stored
  scene), write the body, apply the same word-count delta and
  `novel.updated_at` touch a normal body write applies
  (`scenes.py:180-185`; novel touch via `scene_repository.py:177,203,217`) — a restore is an edit for activity
  purposes — then append `kind="restore"`,
  `restored_from_version_id=<restored id>` (**unless** live text already
  equals it: answer the live row, write nothing), re-resolve the scene's
  comment anchors (§6.3), and commit once at the end. Restore never
  deletes or repoints anything (G1).

All reads/writes go through scoped repositories
(`SceneVersionRepository`/`SceneCommentRepository` as `ScopedRepository`
subclasses, `scene_repository.py:22` pattern); every version/comment
endpoint verifies `version.scene_id == path scene_id` (and user scope);
violations answer 404, the tree's shape.

### 6.3 `scene_comments` — schema, anchor, states

    scene_comments
      id                UUID pk
      user_id           UUID fk users.id CASCADE, indexed
      novel_id          UUID fk novels.id CASCADE
      scene_id          UUID, indexed, NO fk                 -- a value, as §6.1
      scene_version_id  UUID fk scene_versions.id CASCADE   -- cited version
      body              Text                                 -- the remark itself
      state             String(16) -- open | resolved        -- editorial
      quote             Text | NULL                          -- NULL = scene-level
      prefix, suffix    String(64) | NULL                    -- server-cut, 32 chars
      start_n, end_n    Integer | NULL                       -- N coords in cited version
      anchor_state      String(16) | NULL -- current|shifted|ambiguous|stale;
                                             NULL for scene-level (see below)
      checked_start_n, checked_end_n Integer | NULL          -- in live version, last check
      created_at, updated_at timestamptz
      INDEX (user_id, scene_id, created_at)

- **Creation is a reference, so it snapshots.** `POST /scenes/{id}/comments`
  first calls the §6.1 writer with `kind="comment-anchor"`, consulting
  only the **latest** row for consecutive dedup: if the latest snapshot's
  hash equals the live text it is the cited version; otherwise a new row
  is appended — in an A→B→A return a comment therefore appends a fresh
  `comment-anchor` A row even though an older A exists (chronology over
  dedup, §6.1). This mirrors `materialise_scenes` exactly — a version
  exists because something references it — and guarantees the anchor's
  cited text is stored. The UI says so in one line of copy (§11 risk:
  surprise snapshots are explained, not hidden). Defaults at creation:
  `state = open`; passage anchors start `current` with checked = cited;
  scene-level anchors start with `anchor_state = NULL`. Length caps are
  schema-level: `quote` ≤ `MAX_QUOTE_LENGTH` (2,000,
  `app/kernel/evidence/quotes.py:28`), `body` ≤ 10,000 chars, empty body
  refused.
- **Passage anchor:** after the §6.2 flush, the client sends the selected
  passage's plain text plus its surrounding editor context (the plain text
  immediately before and after the selection — identity still never travels
  as editor offsets; the map in §6.4 exists for drawing). The server
  resolves with `resolve_quote` against
  `project_text(cited_version.text, SCENE_PROFILE_ID)`, passing the client
  context as the prefix/suffix disambiguation inputs (concept §9.2 step 2),
  then cuts and stores its **own** 32-char prefix/suffix from the cited
  version at the resolved offsets — client context is an input, never
  stored truth. `NotFound` at creation → 422 ("passage not in the saved
  text" — with the flush guard this is rare, and it is a race answer, not
  a client bug). `Ambiguous` after context → refused 422 naming the
  candidate count, with the UI door "select more text around the passage"
  (a repeated short phrase must be commentable by widening, never by
  guessing — concept §9.2 step 3).
- **Scene-level comment:** an empty selection (or the panel's explicit
  scene action) stores `quote = NULL` and `anchor_state = NULL`; only the
  cited version binds it. Whether the scene has moved since is a **derived
  display fact** (live `body_version` ≠ cited hash → "scene moved since
  this note"), never a stored anchor verdict — a scene-level note
  ("this scene rushes") is not stale just because the scene was edited.
- **Two state axes, never merged.** `state` (editorial) is the author's
  `open`/`resolved` (`INDEX.md:153`'s "resolution state"). `anchor_state`
  is the resolver's verdict. A resolved comment keeps its anchor verdict
  visible in the panel; a `stale` anchor can still be resolved
  editorially. Conflating them would hide exactly the information both
  exist to carry.
- **Re-resolution writers** (evidence §6.5's "written only at defined
  places" rule, with the writer set this surface needs): at creation, and
  inside every body-write transaction of the writing service —
  `update_scene` on a body change, split, undo-split, restore, and
  snapshot/import (§6.6) — the comments of the affected scene re-resolve
  against the **new** live text in the same transaction. The cited half
  (`scene_version_id`, `start_n`, `end_n`, quote/context) never moves.
  Deliberate deviation from evidence §6.5, recorded here: a span's state
  there moves only at materialisation because analyses are re-checked by
  jobs; a comment decoration is drawn in the editor the author is typing
  in, so its verdict must follow the autosave that just landed or it
  points at the wrong words (concept §13: "On text changes the anchor is
  resolved again or marked as stale"). Cost, stated: re-resolution runs
  only when the scene has comments (one existence check otherwise), one
  linear resolver scan per comment per landed save; a scene with no
  comments pays nothing. While the author types inside the debounce
  window the decoration lags at the last checked offsets — it follows on
  the landed save/refetch, and the panel's hash display fact
  ("scene moved since check", derived, never written, rule 3) covers the
  gap honestly. `stale` draws **no** decoration (there is no position);
  `shifted`/`current` draw at the checked offsets.
- **Lifetime:** comments are mutable (`PATCH` body, `POST …/resolve`,
  `POST …/reopen`) and hard-deletable by their owner — only *versions* are
  append-only in this contract (OD-5). Deleting a comment never deletes
  its cited version row (other comments or the history may name it).

### 6.4 Editor embedding and the N→editor map

- A **comment action** joins the existing floating selection bar
  (`SceneEditor.tsx:202-220` precedent, `coordsAtPos :209-210`): "Comment
  on passage" opens the panel with the selection's text; an empty selection
  offers the scene-level form. The action joins the bar's existing
  eligibility, which now also requires no active free-chat sink proposal
  (`sinkProposal === null`, `SceneEditor.tsx:566`) — no commenting on a
  passage that is itself an unaccepted sink ghost. The production parent
  today receives only whole-body strings (`EditorColumn.tsx:376-392`) — the selection text is
  lifted through a new, narrow callback prop on `SceneEditor`
  (`onSelectionText` shape settled by the builder, Task 4).
- **Flush before commenting, too:** the selection may contain words the
  debounce has not saved yet, so the comment action follows the same
  flush → outcome gate as snapshot/restore (§6.2) before it sends quote
  and context — otherwise creation 422s on the author's own freshest words.
- **Decorations, not marks** (concept §13): a TipTap plugin beside the zen
  plugin (the extracted zen plugin's shape, `zenFocus.ts:143`, is the
  template) draws `Decoration.inline` spans
  at the checked offsets for `current`/`shifted` anchors. `stale` and
  `ambiguous` draw the panel badge only — no checked position exists, and
  drawing one would be the guess §6.3 forbids.
- Drawing needs normal-form offsets → editor document positions. That map
  is specified but unbuilt (formatting wave §5.8 M6, `:424-441`: block
  markers and inline `*`/`**` markers collapse out of N). Task 4 builds it
  as a pure function in the writing web bundle
  (`app/capabilities/writing/web/anchorMap.ts`) beside `sceneDoc.ts`,
  with unit fixtures that carry markers at both edges of the quote — the
  failure mode is an off-by-marker decoration, and it is testable without
  a browser. The ghost-continuation and zen plugins are regression
  witnesses in the same E2E leg.
- **Faces:** (a) a history face — list, snapshot button with optional
  label, per-version diff view (side-by-side per the draft's centre pane,
  `revision-history.html:239`), restore behind the §6.2 confirmation (save
  conflicts surface through the existing footer indicator,
  `EditorColumn.tsx` `SaveFoot :243-261`, not a dialog); (b) a comments face — panel beside the prose
  (the draft's third column reduced to thread-less list, resolve/reopen,
  anchor badge, jump-to-passage that places the cursor via the map).
  Mount contract (fixed here, geometry from Task 1): both faces are
  reachable from the active scene in the workspace in at most one click
  from the scene header beside the editor — the E2E legs use exactly that
  path, so "reachable" is testable, not aspirational. Final geometry
  follows the Task 1 Stitch round (§10); this design fixes the information
  each face must carry.

### 6.5 Relationship to `SourceVersion` (the deferral, answered)

- `SourceVersion` stays knowledge-owned, reference-only, deduped —
  unchanged. Its retention question (evidence §6.1) is answered by
  separation: unreferenced `SourceVersion` rows still cannot arise
  (creation is inside a referencing transaction), so there is nothing for
  2.4 to purge there; 2.4's retention duty covers only its own table,
  and §6.1's consecutive-dedup + explicit-events bound is that answer.
- The two tables share everything below the table: `content_hash`
  (`hashing.py:25-27`), `project_text`, `resolve_quote`, the state
  vocabulary, and the N-coordinate convention. A scene text that is both
  evidenced and snapshotted is stored twice (§5.1A) — accepted, bounded by
  explicit events, and the consolidation path (kernel promotion, §5.1B)
  is filed as one enhancement with its trigger (storage complaint or a
  third consumer), not built speculatively.
- A comment's cited version is a `SceneVersion`, never a `SourceVersion`:
  the author-facing history is the citable object, and evidence spans keep
  citing theirs. The two anchor systems answer to the same resolver rules
  but never silently translate into each other.
- Recorded deviation: concept §9.6 (`:471ff`) places shared source objects
  kernelward once several capabilities use them. Keeping two tables is a
  deliberate, dated deviation for this contract (OD-1, OD-10); its trigger
  for revisiting is a third consumer or a storage complaint, filed as an
  enhancement in Task 5 of the plan — not built speculatively now.

### 6.6 Split, undo-split, and import revision — lifecycle edges

Body writes that change scene identity are the places anchors and history
are most easily lost; each states its rule here so the plan's tests pin
behaviour instead of discovering it.

- **Split** (`scenes.py:201-278`): first snapshot the whole pre-split
  body on the old scene (`kind="split"`) inside the split transaction,
  before the body is cut. After the cut, re-resolution (§6.3) runs against
  the **new** texts, in this order per comment on the old scene: resolve
  against the first half — found → stays on the old scene with the
  first-half verdict; not found there → resolve against the second half —
  unique hit → re-home to the new scene, citing a new-scene snapshot
  appended at split (`kind="split"`, the second half's body, written in
  the same transaction); found in both or neither → stays on the old
  scene, verdict from the first-half resolution (`ambiguous`/`stale`).
  Re-resolution never runs against the pre-split body (it would be a
  no-op that then strands second-half comments invisibly).
- **Undo-split** (`scenes.py:280-388`, deletes the created scene):
  **since the planning base, undo is refused (409, nothing written) when
  the successor scene carries `ScenePassage` links** (`scenes.py:359-362`,
  under chapter lock) — a refused undo changes no body, so no
  re-resolution and no re-homing arise; the author detaches passages
  first, then undoes. When undo proceeds: snapshot the merged body on
  the surviving scene (`kind="split"`) after the merge write; comments
  stranded on the deleted scene's id re-resolve against the merged text —
  unique hit re-homes to the surviving scene, otherwise the comment moves
  to the surviving scene as `stale` (visible in its panel). Undo never
  cascades a comment away with the scene row: `scene_id` is a value
  (§6.1), so nothing is deleted by the row's death.
- **Import revision** (`WritingService.import_novel` now in
  `writing/interchange.py:116-178`, driving
  `interchange/repositories.py:146-156`'s delete-and-recreate under the
  `merging.py:108-144` guard): before the engine
  replaces a chapter's scenes, snapshot each replaced scene on its old id
  (`kind="import-replace"`). After the replace, resolve every comment of
  the replaced scenes against the chapter's new scenes in position order:
  a unique hit re-homes the comment to that new scene, citing a snapshot
  appended on it (`kind="import-replace"`); zero or several hits leave the
  comment on its old scene id reading derived `stale`, and the import
  result counts them (`unanchored_comments`) — reported, never dropped
  silently (the adopted anchor rule, `2026-10-25-v2-foundation.md:423-427`:
  "re-resolved on import. An anchor that cannot be resolved is reported,
  not dropped."). Versions of replaced scenes stay as stored rows under
  the novel (the §6.1 deletion unit), unlisted by any live scene — stated
  loss, bounded by the pre-replace snapshots existing at all. OD-11 asks
  the owner to confirm this rule over simply accepting the loss.

## 7. Owner decisions

Numbered for the approval reply. Each states the options and the
recommendation already carried into §6 — approving the recommendation
approves §6 as written.

- **OD-1 — Versions model.** A: writing-owned `scene_versions` (§5.1A).
  B: promote `SourceVersion` to the kernel and share one table (§5.1B).
  C: per-autosave snapshots (rejected by both predecessor designs).
  *Recommendation: A* — right lifecycle per table, no refactor of the
  landed foundation inside its first consumer contract.
- **OD-2 — Snapshot triggers.** A: manual snapshot, restore-append,
  comment-anchor, and pre-split snapshot (§6.1/§6.3). B: manual only —
  smallest surface, but a comment's cited text and a split's lost half
  then have no stored form. *Recommendation: A.* (A coalesced-autosave
  checkpoint is C and falls with §5.1C.)
- **OD-3 — Retention and scene deletion.** A: `novel_id` CASCADE is the
  deletion unit, `scene_id` a value with no FK, no purge in this contract
  (§6.1) — history survives split/import id churn as stored rows, listed
  only under live scenes. B: `scene_id` FK CASCADE — deleting or
  import-replacing a scene deletes its history with it.
  *Recommendation: A*, mirroring `SourceVersion`'s Q2; the cost (rows no
  face lists) is bounded by explicit snapshots. Split/undo/import row
  behaviour under A is pinned in §6.6 — under B those rows would be
  cascade-deleted by operations that today never ask.
- **OD-4 — Comment anchor form.** A: quote + 32-char prefix/suffix in the
  normal form against a cited version, offsets derived (§5.2A). B:
  editor offsets. C: stable block ids (format change).
  *Recommendation: A* — it is the concept's already-taken decision, shared
  with `EvidenceSpan`.
- **OD-5 — Comment scope and lifetime.** A: passage comments plus
  scene-level comments; editorial state `open`/`resolved` separate from
  anchor state; owner-mutable and hard-deletable (§6.3).
  B: comments append-only like versions (every edit a new row) — more
  machinery than an author's own notes need, and no precedent in the
  tree's suggestion/finding lifecycles (`knowledge.py:132-183` are
  consumable states, not append-only). *Recommendation: A.*
- **OD-6 — Diff.** A: paragraph hunks derived on read (stdlib), word
  highlight inside changed pairs, nothing stored (§5.3A). B: stored
  hunks. C: client diff library. *Recommendation: A.*
- **OD-7 — Restore.** A: restore appends a new version and writes the
  body through the existing CAS; already-equal text is a no-op answer
  (§6.2). B: repoint a "live" marker to the old row — violates
  append-only and breaks `body_version`'s hash identity of the live text.
  *Recommendation: A.*
- **OD-8 — Sequencing against 2.2 (Proposal/Diff).** A: 2.4 proceeds
  independently with a read-only derived diff; the snapshot writer is the
  seam 2.2's accept path will call, and 2.2's hunk shape should reuse the
  §5.3A hunk vocabulary when it is designed. B: block 2.4 until 2.2 is
  designed, so diff is designed once for both. *Recommendation: A* —
  2.2 has no spec yet and its proposals need stored text to propose
  against; the read-only hunk shape is small enough to lift into the
  kernel later. If the owner prefers B, Task 3 (§10) is the part that
  waits; Tasks 2 and 4 do not depend on it.
- **OD-9 — Contract surface.** A: minimal faces (history, diff, restore,
  comment panel, editor decorations) after a checked Stitch round, each
  with its E2E leg — the only shape rule 2 counts as done. B:
  backend-only contract with API tests — cheaper now, but then 2.4 is not
  "done" by the house definition and the Phase 3 wave inherits an
  unproven model. *Recommendation: A.*
- **OD-10 — `SourceVersion` consolidation.** A: keep both tables, share
  kernel machinery, file consolidation as an enhancement with its trigger
  (§6.5). B: unify now (§5.1B). *Recommendation: A* (same reasoning as
  OD-1; listed separately because the evidence design deferred the
  *retention* question to this contract — §6.5 answers it by separation —
  while consolidation itself is this contract's own choice, recorded as a
  deviation from concept §9.6).
- **OD-11 — Import-revision behaviour for existing rows.** A: snapshot
  replaced scenes before the replace, re-home comments that resolve
  uniquely in the chapter's new scenes, report the rest as unanchored
  (§6.6). B: accept the loss — replaced scenes' comments and versions
  become unreachable rows, and an enhancement is filed with its trigger.
  *Recommendation: A* — the adopted anchor rule says reported, not
  dropped, and `WritingService.import_novel` already orchestrates the
  engine call, so the hook needs no layering violation. B is the cheaper
  scope cut if the owner prefers it; §6.6's import bullet is then deleted
  and the loss stated in §2 instead.

## 8. Touched surfaces

| Surface | Change |
|---|---|
| Schema | New `scene_versions`, `scene_comments` in `writing/models.py`; **two** Alembic revisions — one per task, so each task's commit carries its own model change + revision (`CONTRIBUTING.md:135-148`) — generated by `just db-revision`, downgrade without body; registration is by convention (`revisions.py:144-179`), no registry edit expected. Revision files live under `app/kernel/db/migrations/versions/`, which makes them SHARED scope (§9) |
| Backend | `append_scene_version`, non-committing `restore_scene_version`, version/comment methods in the writing scene mixin (`scenes.py`); required `SceneVersionRepository`/`SceneCommentRepository` scoped subclasses in `scene_repository.py` (no optional direct selects — rule 4); schemas in `schemas.py`; endpoints in `scenes_routes.py` following the typed-error handler shape (§6.2/§6.3); hooks in `update_scene`, `split_scene`, undo-split, `import_novel` (`writing/interchange.py`) (§6.3/§6.6); kernel imports only from `app/kernel/evidence/` + `app/kernel/content/`. Web data hooks land in `writing/web/writingQuery.ts` / `structure.ts` (the shell `web/lib/query.ts` hub is now a re-export facade) |
| Diff | New derived read model in writing service (stdlib `difflib`, `autojunk=False`); comparison in normal form, rendering of stored blocks via `parse_document`/`serialize_document` (§5.3A); paragraph + token caps with honest fallbacks |
| Web editor | Selection callback + comment action with flush gate (`SceneEditor.tsx`, `EditorColumn.tsx`); decorations plugin; `anchorMap.ts` (N→editor positions, pure + unit-tested); panel + history faces at the §6.4 mount contract; **generated files regenerated via `just generate` in every endpoint-adding task** (OpenAPI + typed client included — `justfile:270-280`, toolchain now `openapi-typesafe`) and committed with the task — `just check` alone does not cover them |
| i18n | New `writing.*` keys in `en`/`de`/`fr` catalogs, sorted, plural-complete; honest copy for snapshot-on-comment and anchor states |
| E2E | New legs in `writing/e2e/` (versions+restore+diff; comment lifecycle + anchor drift) on the existing stack fixture (`conftest.py:32-83`); no new capability folder |
| Docs | `docs/features/INDEX.md:152-153` rows updated in the implementing change (state follows the tree); ROADMAP stays as is — the contract row text already matches |

## 9. Dependencies

- **2.2 Proposal/Diff (not yet designed).** Overlap is the diff hunk
  vocabulary and the accept-snapshot seam (§5.3, OD-8). 2.4 must not
  pre-empt per-hunk acceptance; 2.2 must not assume per-autosave versions.
  If 2.2 lands first in execution order, Task 3 consumes its hunk shape
  instead of §5.3A's — the plan isolates that choice in one task.
- **Evidence/run foundation (landed).** Shared `content_hash`, resolver,
  normal form, state vocabulary; its retention deferral is answered in
  §6.5. No change to `knowledge` and no kernel *code* change is planned
  (imports only). Verification scope is nevertheless all-suite: the two
  Alembic revisions are files under `app/kernel/db/migrations/versions/`,
  and `scripts/affected.py:73-86` puts all of `app/kernel/` in SHARED —
  "a change here can break any suite, so it owes all of them." The plan
  budgets the all-suite run at branch level (§11); there is no
  zero-kernel-change shortcut for a schema change.
- **Formatting wave (landed).** Provides the normal form and the §5.8 map
  specification the editor map implements. Marker-heavy prose
  (`*`/`**`/`_`/`__`, `serialize.ts:83-84`) is the map's main hazard.
- **1.1 Uniform run / 2.1-adjacent work:** none. Runs keep referencing
  `SourceVersion`; scene versions are not run inputs in this contract.
- **Stitch editing drafts (exist).** Task 1 is a harmonization/check round
  with an owner checkpoint before any face is built, per the house recipe
  (drafts before code; archived HTML never hand-edited). The drafts'
  thread/AI geometry is explicitly out of the contract scope (§2).
- **TipTap/ProseMirror (landed).** Decorations API already in use for zen
  dimming (`zenFocus.ts`); ghost continuation is a regression witness, not a dependency. The landed free-chat sink (`sinkPlugin.ts`) suppresses the selection bar while active (`SceneEditor.tsx:566`) — the comment action inherits that eligibility (§6.4); the sink is not contract 2.2.

## 10. Tasks (summary; the plan carries the detail)

The plan (`docs/superpowers/plans/2026-12-12-phase2-24-versions-comments-plan.md`)
cuts the work as seams — surface, code, and E2E leg in one task each:

1. **Stitch round + owner checkpoint** — harmonize the two editing drafts
   to the minimal faces (§6.4); hard gate, no code.
2. **Scene versions: snapshot, list, restore** — schema/migration,
   writer, endpoints, history face, E2E leg (snapshot → edit → restore →
   history shows all three moments).
3. **Derived diff view** — hunk read model, side-by-side face, restore
   from diff; E2E leg extension. (The OD-8-contingent task.)
4. **Comments on passages** — schema/migration, anchor create/resolve,
   editor action + decorations + `anchorMap`, panel; E2E leg (comment →
   reload → decoration and panel agree).
5. **Anchor drift and lifecycle edges** — re-resolution inside every
   landed body write (autosave, split, undo-split, restore, import,
   §6.3/§6.6), scene-level comments, stale/ambiguous faces, marker-edge
   unit fixtures; E2E drift leg (edit above the passage → `shifted` after
   the save lands; delete it → `stale`; duplicate it → `ambiguous`).

## 11. Risks and the later verification plan

- **Off-by-marker decorations.** The N→editor map is the one piece of
  this contract with no landed code. Mitigation: pure-function unit
  fixtures with markers at both quote edges and across block boundaries
  before any UI relies on it (Task 4 step order); E2E asserts the
  decoration's rendered text, not just its presence.
- **Ambiguous anchors read as broken.** A scene that repeats a sentence
  legitimately produces `ambiguous` comments. Mitigation: the panel owns
  the honest copy ("passage found three times — anchor kept at the marked
  wording"), creation refuses ambiguity rather than guessing (§6.3), and
  no decoration is drawn for `ambiguous`.
- **Surprise snapshots.** Comment creation snapshots (§6.3). Mitigation:
  one line of catalog copy at the create action; the history face shows
  `comment-anchor` rows with their kind labelled, so the behaviour is
  visible where it matters.
- **Storage growth.** Text per version, never purged. Mitigation:
  explicit events only, consecutive dedup, `char_count` visible in the
  list; a purge/retention rule is a new decision with a trigger (disk
  report), not silent automation (OD-3).
- **Large-scene diff cost.** `SequenceMatcher` is quadratic on repeats.
  Mitigation: paragraph-level matching first (block count is small), word
  highlight only inside changed pairs, `autojunk=False`; a unit fixture at
  the largest scene the tree tests today pins both caps (paragraph count
  and per-paragraph tokens → `word_pairs = null`), with an honest
  "too large to compare word-by-word" face.
- **Split/import id churn.** Split and import change which scene id a
  passage lives under. Mitigation: §6.6's pinned rules (pre-write
  snapshots, post-write re-resolution, unique-hit re-homing, reported
  unanchored count) with Task 5 tests per rule; the residual loss —
  versions of replaced scenes unlisted under any live scene — is stated
  in §6.1, not discovered later.
- **CAS races and dirty-editor races.** Autosave racing
  snapshot/restore/comment. Mitigation: the §6.2 flush → outcome gate →
  flushed-stamp pattern (split's precedent) on all three actions, the
  dirty-restore confirmation with snapshot-first default, restore's CAS
  409 path; the E2E legs include a stale-restore 409 and a snapshot taken
  immediately after typing.
- **Re-resolution cost on every save.** A commented scene re-resolves per
  landed autosave. Mitigation: existence-guarded (comment-free scenes pay
  one check), linear scans bounded by the quote cap; the largest-scene
  fixture in Task 5 measures it. If a future scene carries hundreds of
  comments this becomes a measured problem with a stated trigger, not a
  silent one.
- **Plugin collisions.** Decorations vs zen dimming vs ghost seat.
  Mitigation: the Task 4/5 E2E legs run with zen and continuation
  witnesses; decoration styles come from tokens, never marks (§6.4).

Verification, per task and at branch level, follows `AGENTS.md` (Verify):
`just check` fast gate, `just test-file` inner loop per touched suite,
vitest for the web units, `just test-e2e-file` per leg, migration gates in
`just test` (`app/kernel/db/tests/test_migrations.py`), `just generate`
+ `just check-generated` in every endpoint-adding task, and at branch
level `just verify all` — all suites, because the Alembic revisions under
`app/kernel/db/migrations/versions/` are SHARED scope
(`scripts/affected.py:73-86`) even though no kernel code changes; one
E2E stack at a time on this machine, so the all-suite run is scheduled,
not improvised. A gate counts only when its output was read. No flake is
skipped or re-rolled (CONSTRAINTS).

## 12. Size estimate

Medium-large Lane A wave: two tables and two migrations, one snapshot
writer plus eleven endpoints (five version/diff, six comment) and a
derived diff in the existing service, two modest faces, one editor plugin
+ one pure mapping module, three catalogs, two E2E legs — and an
all-suite branch verification, because the migrations alone put the wave
in SHARED scope (§11). The backend is the smaller half; the editor map and the
anchor-state faces are the risk-weighted half. For calibration against
recent waves: larger than the lore-graph tab (one face, no schema), smaller
than the evidence foundation (three tables, a job integration, and a
resolver built from nothing). If OD-1 goes to B instead, add a
table-ownership migration and a knowledge refactor — roughly one extra
task — which is part of why A is recommended.

## 13. Left to the builder

- Exact endpoint response-model shapes and error bodies, following the
  neighbouring writing schemas.
- Whether the two tables land in one Alembic revision or two (migration
  gate practice at execution time decides; both precedents exist).
- The selection-callback prop name/shape on `SceneEditor` and the jump-to-
  passage mechanics in the panel (cursor placement via the map).
- Final Stitch geometry and copy (Task 1 gate), icon choices, and the
  precise catalog keys — all inside the §6.4 information requirements.
- The diff paragraph-cap number, pinned by the §11 fixture.
- Whether `label` also rides restore-appended rows (default: no — the
  source version's label is shown instead).