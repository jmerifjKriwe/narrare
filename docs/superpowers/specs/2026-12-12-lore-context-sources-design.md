# Scene passages in the Lore & Graph dock — design

Status: direction and builder-check decisions approved in conversation on
2026-12-12; final approval of this document pending. Builds on #870 (honest empty geometry, closed) and
implements #1312 (enhancement, area: knowledge).

## Intent and why

The Lore & Graph inspector tab shipped its context-sources card as honest
empty geometry: the attach door is disabled and no chips are drawn, because
no scene-attached source data exists on any model today
(`app/capabilities/writing/web/LoreGraphDock.tsx:22-26`, `:350-371`). The
#870 spec declared a context-source data model and API an explicit non-goal
and filed the real feature as exactly one enhancement with the trigger
"a scene can attach sources"
(`docs/superpowers/specs/2026-12-11-lore-graph-tab-design.md:31-34`, `:76-77`).

Until this design, nothing anywhere defined what an attachment is *for*:
not `ROADMAP.md` (no phase or wave names it), not `docs/features/INDEX.md`,
not `docs/superpowers/follow-ups.md`, and not the #1312 body, which only
names the missing data seam. The only hints were discarded Stitch variants
("Context Source Chips for AI Research", "Aktive Quellen-Referenzen",
removable chips: `docs/design/stitch/screens/writing/workspace-lore-dock.html:326-343`)
and a v1 archive note about pinned items the AI uses when generating
(`docs/archive/v1/features/infra/INFRA-003-context-assembly.md:39-47`).

This design therefore fixes the semantics now, as an owner decision:

> Attaching a passage is an instruction to Narrare: at this scene, these
> passages are relevant; bring them into the continuation as research
> material. It is not a bookmark and not canon.

## Goals

- A user can attach individual passages (chunks) from their global document
  library to the active scene, from the Lore & Graph dock.
- Attached passages appear as removable chips (document title plus excerpt).
- The continuation is the only consumer in this change: attached passages
  enter its prompt verbatim, in attach order, within a bounded budget
  slice, framed as research references — never as canon facts.
- Overflow is honest: passages beyond the budget stay attached and visible,
  are excluded from the prompt, and the card says so.
- Scene lifecycle is defined: delete cascades, split keeps passages on the
  pre-split scene only, novel duplicate copies the links.

## Non-goals

- No whole-document attachment with runtime passage selection by similarity.
  The user curates passages by hand; the continuation includes exactly
  those passages.
- No chat change (chat already retrieves the whole library globally by
  similarity: `app/capabilities/chat/service.py:30-54`,
  `app/kernel/retrieval.py:74-100`) and no consistency-check change
  (novel-scoped today; documents are library material, never canon:
  `web/lib/query.ts:1004-1022`).
- No `Document.novel_id`. Documents stay the user's global library
  (`app/kernel/contracts/knowledge.py:186-212` has no novel field; the
  shell seam states "no novel id rides the key": `web/lib/query.ts:1004-1022`).
  A novel-scoped document would trigger the ADR-105 architecture review
  (`docs/architecture/decisions/ADR-105-evidence-based-ai-quality-architecture.md:282-284`)
  and is out of scope.
- No `SourceVersion` reuse: those rows are internal snapshots of scene
  bodies materialised by consistency runs, not user-selectable sources
  (`app/capabilities/knowledge/models.py:49-90`).
- No reorder UI in this step; order is created by attaching and changed by
  detaching and re-attaching. No context-inspector (WRITE-014) surface.

## Anti-goals (failure shapes to design out)

- Silently dropping user-curated passages from the prompt.
- The model treating research passages as canon that overrides the manuscript.
- Attaching to the wrong scene because the graph focus changed.
- Unbounded prompt growth from many or long passages.
- Invented chips, counts, or budget claims when a scene has no passages.

## Constraints

- Capability boundaries (rule 1, `docs/_shared/CONSTRAINTS.md:9-10`):
  capabilities never import each other; shared domain vocabulary lives in
  `app/kernel/`. The link table is nevertheless writing-owned (see
  Approaches): writing owns the scene lifecycle, the dock face, and the
  continuation assembly, and it already reads kernel contracts through its
  own repository (`app/capabilities/writing/repository.py:12`, `:78-84`).
- Every user-owned row carries `user_id` (rule 4,
  `docs/_shared/CONSTRAINTS.md:22-23`).
- The dock face reads through the shell query seam only
  (`web/lib/query.ts`), like its existing entity and relation reads
  (`web/lib/query.ts:752-819`); no capability web imports.
- ADR-105 keeps the two strands apart: manuscript scenes do not enter
  document retrieval (`docs/architecture/decisions/ADR-105-evidence-based-ai-quality-architecture.md:109-110`).
  This change is the inverse direction — user-curated library passages into
  the writing prompt — which the ADR does not forbid, provided documents
  stay non-canon.
- Migrations are additive with a raising `downgrade()`, generated per
  `just db-revision`, and model plus migration land in the same commit
  (precedent: `app/kernel/db/migrations/versions/9d3b71c4ae52_...py:19-23`).
  Generated artefacts (capabilities, OpenAPI, `schema.d.ts`) are refreshed
  via `just generate`; new user-visible text needs de/en/fr catalogue keys.
- Tests live beside the code; the existing E2E leg for the lore tab is
  replaced, not supplemented (`TESTING.md:147-152`).

## Approaches considered

**Semantic scope.**

- A (chosen): continuation-first. One consumer (the continuation) makes the
  feature's value testable on a single scene. Chat already finds documents
  globally; the continuation today knows no documents at all
  (`app/capabilities/writing/prompts.py:86-97`), so attachment creates a new
  capability exactly there.
- B (rejected): organisation only — links, picker and chips with no
  consumer. Rejected because the remaining value is a reminder list, and
  the sources archive already lists the library; the owner judged this a
  list nobody needs.

**Granularity.**

- Whole document, passages picked at runtime by similarity (rejected by the
  owner): unpredictable prompt content, and a chunk has no viewer or list
  endpoint today anyway (`app/capabilities/knowledge/web/SourcesPage.tsx:793-803`).
- Individual passages curated by hand (chosen): the continuation slice is
  exactly the user's selection — predictable, auditable, and bounded by
  the selection itself.

**Link-table ownership.**

- Writing-owned table (chosen by the owner): smallest dependency surface;
  delete, split and duplicate handling already live in the writing service
  (`app/capabilities/writing/service.py:366-396`, `:934-1011`, `:1090-1119`).
  Precedent for capability tables foreign-keying kernel-contract tables:
  `DailyWords.novel_id` (`app/capabilities/writing/models.py:34-35`).
- Kernel contract (deferred): right home once a second capability reads the
  links (precedent: `EntityRelation`,
  `app/kernel/contracts/knowledge.py:96-129`, whose module states shared
  vocabulary lives in the kernel because two capabilities need it,
  `app/kernel/contracts/models.py:1-6`). Moving later is an architecture
  change with its own review.
- Knowledge-owned (rejected): contradicts the decided scene-delete cascade
  (knowledge deliberately stores `scene_id` as a value without FK so
  evidence survives scene deletion: `app/capabilities/knowledge/models.py:15-19`,
  `:81-82`) and would force writing to read a foreign capability's table.

**Detach interaction.**

- Immediate removal on the chip X (rejected by the owner).
- Confirmation dialog (chosen): the house pattern names the consequence
  first, focuses the safe answer, and cancels on Escape
  (`app/capabilities/knowledge/web/crudDialogs.tsx:1-21`, edge deletion at
  `:808-891`). The dialog is implemented in the writing capability's own
  web code following that pattern; it does not import knowledge dialogs.

## The decided design

### Data model

New writing-owned table (name is the builder's call; working name
`scene_passages`) in `app/capabilities/writing/models.py`:

- `id`, `user_id` (rule 4), `created_at`, `position` (attach order).
- `scene_id` FK to `scenes.id`, CASCADE.
- `chunk_id` FK to `chunks.id`, CASCADE — deleting a document deletes its
  chunks and therefore its links and chips.
- Unique on (`user_id`, `scene_id`, `chunk_id`): the same passage attaches
  once per scene; the same chunk may be attached to many scenes, and one
  document may contribute many passages to one scene.

Both endpoints already exist as kernel contracts (`Scene`:
`app/kernel/contracts/novel.py:113-152`; `Chunk`:
`app/kernel/contracts/knowledge.py:215-227`), so no kernel change is needed.
The table must be registered through the existing model registration
(`app/kernel/db/migrate.py:183-218`) with an additive migration.

### API

Writing capability, beside the scene routes
(`app/capabilities/writing/router.py`):

- List a scene's passages: chunk text, chunk position, document id and
  title, link id, position, and the budget verdict (included or overflow,
  see below) computed by the same helper the continuation assembly uses.
- Attach: validates scene and chunk belong to the user; duplicates are
  refused (exact response shape is a builder call).
- Detach: deletes exactly the one link row.

Knowledge capability, beside the document routes
(`app/capabilities/knowledge/router.py:111-197`):

- List a document's chunks in position order (new endpoint; today only
  list/upload/delete plus search exist). The existing search endpoint
  (`POST /api/knowledge/search`, hits carry `chunk_id`,
  `document_title`, `text`, `score`: `app/capabilities/knowledge/schemas.py:119-124`)
  serves the picker's search entry and is unchanged.

### Lifecycle

- Scene delete: links cascade with the scene (no FK to `scenes.id` exists
  anywhere today; this table is the first, deliberately).
- Scene split: the pre-split scene keeps its passages and the `before`
  text, mirroring today's split semantics (`writing/service.py:934-1011`);
  the new scene starts with none. Split-undo deletes the new scene
  (`writing/service.py:1076`) and therefore cannot conflict with copies.
- Novel duplicate: links are copied onto the duplicated scenes with the
  same chunk ids and positions, beside the existing chapter/scene copy
  (`writing/service.py:366-396`).
- Document delete: chunks cascade, links cascade, chips disappear.
- Novel import: passage links are not carried. Chunk ids belong to the
  caller's global library, which is not part of the novel interchange
  format; carrying bare references would dangle on any other machine or
  library. An imported scene starts with no passages, and that loss is
  explicit and tested rather than silent.

### Dock face (`LoreGraphDock.tsx`, card `lore-contexts`)

- The attach door is enabled; with zero passages the card keeps the neutral
  placeholder instead of inventing chips or counts.
- Target is always the active scene from the shared dock context line
  (`InspectorDock.tsx:91-94`), resolved through a validated scene search
  param on the lore route (`routes.tsx:77-88` today carries only
  `novelId` and `entity`). Graph entity focus (`?entity=`) never retargets
  attachments.
- Chips: rounded, document title plus truncated excerpt, full text in the
  tooltip/`aria-label` (following the neighbour chips at
  `LoreGraphDock.tsx:303-330`), close button opening the confirmation
  dialog. The dialog names the scene and passage and states that only the
  link is removed.
- Picker dialog, two entries in one surface: (a) search across the library
  reusing the existing search hits, attach directly from a hit; (b) choose
  a document from the existing documents query
  (`web/lib/query.ts:1013-1022`) and attach from its chunk list. Already
  attached passages are marked as such.
- Budget overflow is shown openly in the card: which passages still enter
  the continuation and how many are currently beyond the budget.

### Continuation consumer

- The writing assembly (`writing/service.py:507-604`) gains one bounded
  slice fed only by this scene's links: passages verbatim, whole, in
  attach order with prefix packing: passages are included whole in order
  until the first passage that no longer fits; packing stops there and
  every later passage is excluded whole, never cut mid-passage (the
  predecessor-block precedent, `app/capabilities/writing/prompts.py:413ff`).
  A single passage larger than the slice therefore never enters the
  prompt while attached and shows as overflow in the card.
- The prompt template (`writing/prompts.py`) gains the corresponding
  variable, framed as research references for this scene — material to
  inform the continuation, not canon and not instructions that override
  the manuscript. The slice is conditional: it exists only when the scene
  has links; with no attachments the allocator allocations and the
  rendered prompt are unchanged. When links exist, the included passage
  characters are financed first from the Recent Chapters allocation
  (reduced by the amount used, never below zero; any remainder financing
  follows the same priority in the plan).
- Budget basis is a fixed character ceiling for the passage slice,
  independent of the resolved model profile (owner decision from the
  builder check). The dock verdict and the assembly use the same helper
  and the same ceiling, so the card's included/overflow claim is always
  the set the prompt would use. The exact ceiling value is derived in
  the plan from the existing budget assembly
  (`docs/superpowers/specs/2026-10-26-wp2b-context-budget-assembly-design.md:55-66`
  slices: immediate text, referenced entities, recent chapters, style
  hints) and the kernel allocator defaults.
- Prompt overrides that omit the passage variable must not drop passages
  silently (owner decision from the builder check): when a continuation
  would include passages but the rendered prompt contains no passage
  section because the active override omits the variable, the request
  warns visibly instead of generating silently (exact surfacing is a
  builder call). Sections are only counted when rendered
  (`app/capabilities/writing/prompts.py:205-211`).

### Tests and E2E

- Backend: writing tests for attach/list/detach, ownership validation,
  duplicate refusal, lifecycle (delete cascade, split, duplicate), and the
  continuation slice including budget omission and research framing;
  knowledge tests for the chunk list endpoint.
- Frontend: dock tests replace today's honest-empty assertions
  (`LoreGraphDock.test.tsx:557-571`) with chip, picker, dialog and
  budget-hint behaviour; inspector-dock tests keep the no-count-badge
  precedent (`InspectorDock.test.tsx:476-540`).
- E2E: the workspace lore leg (`test_workspace_e2e.py:242-305`) replaces
  its disabled-button and placeholder assertions with the real flow
  (attach from search or browse, chip visible, overflow hint where
  applicable, detach via dialog) and keeps the axe check.

## Open to the builder (settled as coordinator calls, correctable in review)

- Exact table, endpoint, and variable names; excerpt length and chip label
  format; position bookkeeping on detach.
- Duplicate-refusal response shape (house precedent: named 409 for
  duplicate relations, `crudDialogs.tsx:648-651`).
- Whether chips carry the stale marker pattern from the sources archive
  (`SourcesPage.tsx:784-792`); passage text itself is unaffected by
  embedding generation.
- Fallback presentation when the scene search parameter is missing or
  invalid on a deep link (attach door state must stay honest).
- Picker layout details beyond the two entries and the dialog disciplines
  already cited; exact prompt wording within the research-not-canon frame.

## Evidence index

- Empty card today: `app/capabilities/writing/web/LoreGraphDock.tsx:22-26`, `:147-148`, `:350-371`.
- No scene-to-source seam anywhere: `app/kernel/contracts/novel.py:113-152`,
  `app/kernel/contracts/knowledge.py:186-227`,
  `app/capabilities/knowledge/models.py:49-193`, migrations under
  `app/kernel/db/migrations/versions/` (head `eaf568b9ffc7` at research time).
- Continuation knows no documents: `app/capabilities/writing/prompts.py:86-97`,
  assembly `app/capabilities/writing/service.py:507-604`.
- Chat retrieval is global and scene-blind: `app/kernel/retrieval.py:74-100`.
- Lifecycle precedents: split `writing/service.py:934-1011`, delete
  `:1090-1119`, duplicate `:366-396`; relation cascades and merge
  `app/capabilities/knowledge/service.py:945-962`, `:1237-1257`.
- ADR-105 review trigger: `docs/architecture/decisions/ADR-105-evidence-based-ai-quality-architecture.md:282-284`.