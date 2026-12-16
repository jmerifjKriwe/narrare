# Notes — Scratchpad Outside Every Novel (2.7) — Design

Phase-2 contract 2.7 (`ROADMAP.md:128`: "A scratchpad outside every novel",
unlocks: Notes). Lane A: a new capability, a new route, a new API and a schema
change, plus a new user-visible surface (`AGENTS.md:114-117`). This document
plans 2.7 only; no product code lands with it. Implementation starts only
after the owner decisions in §7 and a dedicated go.

Paths: this spec `docs/superpowers/specs/2026-12-12-notes-scratchpad-design.md`,
its plan `docs/superpowers/plans/2026-12-12-notes-scratchpad-plan.md`. Naming
checked against the tree: specs are consistently
`YYYY-MM-DD-<slug>-design.md`; plans exist both bare
(`2026-12-11-lore-graph-tab.md`) and suffixed
(`2026-12-11-issue-1305-undeclared-api-errors-plan.md`), so the
`-plan` suffix is inside convention and kept.

## 1. Intent and why

A writer has thoughts that belong to no novel yet: a plot idea on a walk, a
craft question mid-chapter, a worldbuilding fragment before any book claims
it. Today those thoughts have no home in Narrare: the knowledge
base is an uploads-and-embeddings source library, chapters are prose, and
chat is a conversation, not storage (v1 `NOTES-001`, `docs/archive/v1/features/notes/NOTES-001-scratchpad.md`,
"Why it exists"). ROADMAP phase 2 exists to establish contracts before the
feature waves: 2.7 establishes that a user-owned note can live *outside*
every novel, so the Notes family (the scratchpad surface now, pocket quick
capture and discuss-in-chat later) is built as a variant of a contract, not
as a new subsystem (`ROADMAP.md:133-134`, the phase-2 exit; refreshed for main at `b478c6d92`, 2026-12-14).

## 2. Goals

- A writer can capture, edit, tag, find and delete a thought from a global
  scratchpad surface that belongs to no novel and no series.
- The data shape is the contract: a user-owned row with no `novel_id`
  (optional links are decision D3, §7), served through the scoped
  repository, so a second user can never see another user's note.
- The capability is done only with a green E2E leg through the real UI,
  backend and database (constraint rule 2), and joins the generated
  capability registry like every other capability.

## 3. Non-goals and anti-goals

- No AI in v1 of this contract: no embeddings, no semantic search, no
  "discuss in chat" (decision D1, §7). Pure CRUD never gates on
  `ai_disabled` (§5).
- No jobs: capture, edit and delete are synchronous request work, the
  planning capability's precedent (§5).
- No promotion of a note into the knowledge base, no pinning, nesting,
  soft-delete or rich text — the v1 non-goals
  (`NOTES-001-scratchpad.md`, "Constraints & Edge Cases"), still binding.
- Anti-goal: do not reuse the `documents`/`chunks` upload model as the note
  store. It would make every note carry embedding width, profile and vector
  columns and upload semantics instead of editable text (§6, approach B).
- Anti-goal: do not hang the scratchpad inside a novel's workspace. A
  per-novel door contradicts the contract line itself (§6, approach C).

## 4. Constraints (standing, verified in `docs/_shared/CONSTRAINTS.md`)

1. One capability is one folder `app/capabilities/<name>/`; a capability
   never imports another; shared domain lives in `app/kernel/`
   (rule 1; imports point `api → capabilities → kernel`, UI reaches the
   shell through `@shell/*`).
2. Done only with a green E2E through real UI + backend + DB. The only
   permitted fakes are the LLM and embedding providers; notes v1 needs
   neither (rule 2).
3. No side effect in the request path beyond the request's own transaction
   (rule 3) — a synchronous CRUD service satisfies this trivially.
4. Every user-owned row carries `user_id`; access goes through
   `ScopedRepository` (rule 4).
5. English in code/tests/developer docs; every user-visible string in all
   catalogs (`i18n/<code>.json` shared, `app/capabilities/<id>/web/i18n/
   <code>.json` capability-owned), locales and order from
   `i18n/registry/locales.json` (de, en, fr), sorted keys, full plural
   categories, a missing key is a build error (rule 5).
6-9. Evidence, prompt/schema versioning, gold sets and measured quality
   bind *new analyses* (rules 6-9, ADR-105). They bind 2.7 only if an AI
   feature enters scope (decision D1); pure CRUD has no prompt and no model.

House rules that shape the plan: generated views are written by
`just generate` and never hand-edited; a capability with `web/` must
declare a title i18n key and ship `web/help/en/` content or the generator
fails (title/facts validation `scripts/generate_capabilities.py:345-360`;
help scan `:1048-1096`); every API
error shape is declared in the router `responses=` with a per-capability
error-declaration test (#1305 pattern, §5).

## 5. IST-Stand (verified against the tree, 2026-12-12; refreshed against main `b478c6d92`, 2026-12-14)

**Contract and inventory.** `ROADMAP.md:128` names 2.7 ("A scratchpad
outside every novel", unlocks Notes); `:31` claims notes "has designs, and
no code" — for notes that is inaccurate: there is no notes/scratchpad Stitch
draft under `docs/design/` (only the mobile
`docs/design/stitch/screens/mobile/pocket-quick-capture.html`), so a draft
round is part of the plan, not a precondition already met.
`docs/features/INDEX.md` has **no Notes row at all** (the only note-ish row
is Pocket quick capture, `:202`) — a confirmed inventory hole the plan
closes. The v1 design is complete and still the richest scope source:
`docs/archive/v1/features/notes/NOTES-001-scratchpad.md` (type
idea/concept/question/other, free tags, Markdown, optional link to one novel
*or* one series never both, FK `ON DELETE SET NULL`, semantic search with
honest lexical fallback, "Discuss in chat", quick capture
Ctrl/Cmd+Shift+U). Triage verdict: build
(`docs/superpowers/feature-triage.md:102`, listed again `:297`).

**Capabilities today.** Seven folders under `app/capabilities/` (chat,
knowledge, planning, prompts, settings, setup, writing), each with the
`capability.yaml` facts its UI needs (`id`/`needs` at minimum — chat declares
only those two; `title`/`path`/`nav` appear where a surface needs them). Registry
discovery is dynamic — `app/api/main.py:205-207` mounts every folder with a
`router.py`, and `:227-233` boot-fails when mounted ≠ registered, so
`just generate` must run before the first boot of a new capability. The
generator validates `id` == folder, `needs ⊆ {llm, embeddings}`,
`nav` requires `path`, and a title key resolvable in every catalog
(`scripts/generate_capabilities.py:345-360`); `just generate` also writes
the OpenAPI client and the user-docs index (`justfile:270-273`), and
`just check-generated` fails on drift (`justfile:279-280`). One text pin
names "seven" capability suites today: `TESTING.md:121-122` (the shell E2E
suite is counted separately from `:125-128`).

**Kernel primitives notes needs.** `UserOwned` adds `user_id` FK CASCADE
with index (`app/kernel/db/base.py:31-41`); `ScopedRepository[ModelT]`
starts every query user-narrowed (`base.py:44-69`) — a foreign row reads as
absent, which is the 404 semantics notes wants. `Document`
(`app/kernel/contracts/knowledge.py:186`) and `Chunk` (`:215`) are already
novel-free, but they are embedding-bound upload models (vector column,
embedding profile/width), and `PassageRepository`
(`app/kernel/retrieval.py:56-57`) is bound to `Chunk` by construction. The
reusable pattern for a novel-free own table is the planning capability's
own model (`app/capabilities/planning/models.py:26-75`, `ScenePlan(UserOwned)`)
plus a `ScopedRepository` subclass like writing's `SeriesRepository`
(`app/capabilities/writing/series_repository.py:18-45`; `writing/repository.py`
is now a facade). Alembic head is `bed4cdecd2b1`
(`app/kernel/db/migrations/versions/bed4cdecd2b1_merge_scene_passages_and_scene_link_heads.py:23-24`).

**Series (2.6) as it stands.** A minimal series grouping is live: `Series(UserOwned)`
with `id`, `title` and `created_at` plus a unique `(user_id, lower(title))` index
(`app/kernel/contracts/series.py:12-38`), `Novel.series_id` FK `SET NULL`
(`app/kernel/contracts/novel.py:74-79`), and `GET`/`POST /api/writing/series`
(`app/capabilities/writing/novels_routes.py:126-158`; `writing/router.py` is a facade). There is no series
capability and no canon/voice/drift code; the family is `designed`, phase 3
(`docs/features/INDEX.md:175`). Series therefore proves the
user-scoped-without-`novel_id` shape notes needs, and blocks notes only if
2.7 were made to depend on series canon semantics that do not exist.

**Chat and AI gates.** Chat already has a novel-free single-question path
(`POST /api/chat/ask`, `app/capabilities/chat/router.py:118-137`) beside
sessions that require a novel (`GET /api/chat/sessions?novel_id=…`, `:220-242`).
The free chat has since landed as Stage 1 (`app/capabilities/chat/freechat.py`,
stream route `chat/router.py:282-318`, mode `chat.free`) but is still
novel-scoped: `SessionCreate.novel_id` is required
(`app/capabilities/chat/schemas.py:152-157`) and `AssistantSession.novel_id`
is NOT NULL (`chat/models.py:36`) — `/ask` remains the only novel-free path.
`ai_disabled` is a user switch (`app/kernel/contracts/user.py:46`); the
resolvers check it before every tier (`app/kernel/llm/resolution.py:195-226`,
`app/kernel/embeddings/__init__.py:117-138`), JSON surfaces answer 409
`ai-disabled`, streaming surfaces an SSE frame — and explicitly, a surface
that never embeds "never calls this" (`embeddings/__init__.py:163-165`).
Jobs run on one lane (`app/kernel/jobs/runtime.py:74-80`), FIFO by
`Job.created_at` (`app/kernel/jobs/worker.py:99-100`), with handler
signature `Callable[[AsyncSession, Job, ProgressReport], Awaitable[dict]]`
(`app/kernel/jobs/worker.py:39`), registered by convention from each
capability's `jobs.py` (`app/api/main.py:71-111`); planning has no `jobs.py`
at all and is pure CRUD — the precedent for notes v1.

**Errors.** `ErrorCode` is a closed 34-value enum
(`app/kernel/errors.py:15-57`) with no generic validation or conflict code.
The #1305 pattern is binding for new routes: capability-owned bodies in
`schemas.py`, `Literal` codes, `responses=` declarations, and one
`test_error_declarations.py` per capability binding real answers to the
declared schemas (spec `2026-12-11-issue-1305-undeclared-api-errors-design.md:111-132`;
reference `app/capabilities/knowledge/tests/test_error_declarations.py:51-62`).
A new code would also break `web/lib/api/errors.ts` exhaustiveness until
catalog sentences exist in de/en/fr.

**Web surface today.** The shell nav is hand-written: `NAV` in
`web/components/IconRail.tsx:95-105` lists five doors (shelf, editor,
knowledge, planning, settings); the generated `nav` view is currently empty
(`web/lib/generated/capabilities.ts:7-12`) — a rail door is a manual
`IconRail.tsx` change plus `shell.nav.*` keys in the shared catalogs
(`i18n/en.json:101-109` precedent), independent of `capability.yaml`'s `nav`.
Capability routes are generated (`web/router.tsx:3-7` consumes
`web/lib/generated/routes`); a capability page parents at the shell root
with the setup gate in `beforeLoad` (planning `web/routes.tsx` pattern).
Shared UI primitives exist (`web/ui/button.tsx`, `dialog.tsx`, `input.tsx`,
`select.tsx`, u. a., consumed via `@shell/ui/*`); a Tag primitive still does
not exist, so a tag field stays a plain input over token classes. TipTap 3.35.0, react-markdown and
mdast-util-from-markdown are installed (`web/package.json:19-28`) and
`web/components/markdownComponents.tsx` is the shared Markdown renderer.

**E2E template.** No login exists (`app/kernel/auth/__init__.py:9-22`, a
fixed local user; "login" is setup). Suites copy the prompts/planning
shape: `acquire_stack(<cap>, database=…, seed_user=False)`, an `installed`
fixture (reset + `complete_setup()`), API helpers, Playwright UI round-trip
and a `rows()` DB read-back (`app/kernel/testing/db_rows.py:31-46`).
Discovery is automatic by `capability.yaml` + an `e2e/` folder
(`scripts/affected.py:391`/`399`). Gates: `just check`, `just test`,
`just test-frontend`, `just test-e2e <capability>`, `just verify`
(`TESTING.md:70-109`).

## 6. Approaches considered

**A — Own capability `notes`, own table without `novel_id`, global surface,
sync CRUD (recommended).** New folder `app/capabilities/notes/` following
the planning shape: `Note(UserOwned)` (title optional, type, Markdown body,
tags, timestamps), `NoteRepository(ScopedRepository[Note])`, service,
router under `/api/notes`, and a global `/notes` page reached from a new
IconRail door. *For:* matches rule 1 and every existing capability; the
Series/ScenePlan precedents prove the novel-free user-owned shape; scoping,
404-as-absent and i18n/help/generated wiring come from machinery that
already exists; pocket quick capture (phase 3) and discuss-in-chat later
build on the same backend instead of a second store. *Against:* a new
capability is the heaviest-weight option (scaffold, generated views,
help content, E2E leg) — but Lane A already mandates exactly that weight
for a new surface.

**B — Reuse knowledge `Document`/`Chunk` as the note store.** Store each
note as a document with chunks, `source_type="note"` as in v1. *Rejected:*
ingest is embedding-first (width/profile/vector columns on every note,
`require_embedding_provider` on the write path), `PassageRepository`
searches chunks joined to documents and nothing else, and editing a thought
becomes re-ingesting an upload. It also inverts the dependency: notes would
live inside the knowledge capability's novel-adjacent domain instead of
outside every novel. The v1 design predates the v2 kernel; its storage
choice does not transfer.

**C — Extend writing with a novel-less scratchpad door.** Add notes to the
writing capability (which already owns the minimal series routes). *Rejected:*
writing is novel-centric — its surfaces hang under `/novels/$novelId` and
its chrome resolves the active book per route. A global surface there means
special-casing "no active book" through a capability whose every other
surface assumes one, and the contract's whole point is a home outside that
assumption. (Writing keeps owning series grouping; notes linking to a
series, if D3 chooses it, is an FK to the kernel `series` table, not a
writing import — rule 1 forbids the import either way.)

Within A, two sub-choices are settled by precedent and not re-opened here:
*synchronous* request-path CRUD, no job (planning precedent; a job exists
only for long provider/export work) and *plain-text Markdown storage* with
a textarea editor plus preview render via `markdownComponents` (TipTap in
this repo serves the prose editor's rich text; notes are Markdown notes,
and a textarea keeps the stored form honest).

## 7. Owner decisions (numbered; recommendations are the plan's defaults)

- **D1 — AI access to notes.** (a) Defer: v1 is capture/curate/search only;
  semantic search and "discuss in chat" become a later contract slice; the
  free-chat surface is live (Stage 1) but novel-scoped, so a novel-free
  note-context path would still have to be designed to receive note context. (b) Include now: embeddings on write (job or sync), lexical
  fallback with honest mode badge, chat context injection — this pulls in
  `needs: [embeddings]`/`[llm]`, `ai_disabled` gating, a jobs handler and
  rules 6-9 evidence duties, roughly doubling the contract. **Recommendation:
  (a).** 2.7 establishes the store; AI is a feature on top of it. The v1
  spec's discuss/search design remains the reference for that later slice.
- **D2 — Surface shape: global vs. context-specific.** (a) Global `/notes`
  page + IconRail door, reachable from anywhere (the contract line).
  (b) A dock/panel inside the writing workspace next to the active novel.
  **Recommendation: (a)** — (b) re-couples capture to a novel and loses
  thoughts caught outside a book. Quick-capture shortcut (v1:
  Ctrl/Cmd+Shift+U) is a follow-up on the same surface, not v1 scope.
- **D3 — Optional novel/series link.** (a) Strictly unlinked in v1: no
  `novel_id`/`series_id` columns; a link, if ever wanted, is a later
  migration. (b) v1's XOR link: nullable FKs to `novels` and kernel
  `series`, CHECK never both, `ON DELETE SET NULL` — the note outlives its
  link. **Recommendation: (a) for the contract slice**, because "outside
  every novel" is the contract, series canon semantics (2.6) do not exist
  yet, and adding nullable FKs later is cheap while removing them is a
  migration too. If the owner prefers (b), the plan's schema task gains the
  two FKs and the CHECK, and nothing else changes shape.
- **D4 — Inventory row.** `docs/features/INDEX.md` has no Notes row (§5).
  **Recommendation: yes, add it in the implementation** — `idea`/phase 2
  when named, `designed` after the Stitch round, `live` when surface +
  backend + E2E exist (the INDEX `live` definition). This planning change
  itself does not touch the INDEX (owner: docs+plan only per contract).
- **D5 — Findability in v1.** (a) Lexical only: list with type/tag filters
  and a plain-text body search. (b) No search in v1; list + filters only.
  **Recommendation: (a)** — an ILIKE/`ILIKE`-class text search in the
  repository is small, works with no provider configured, and is the honest
  fallback the v1 semantic mode would degrade to anyway.

## 8. Affected surfaces (when implemented)

- **Schema:** one migration on head `bed4cdecd2b1` creating `notes`
  (`id`, `user_id` FK CASCADE indexed, optional `title`, `note_type` with
  CHECK over idea/concept/question/other, `body` Markdown text, `tags`,
  timestamps; optional D3 FKs + XOR CHECK only if (b) is chosen). Model
  registered via the generated capability list (`register_models` in
  `app/kernel/db/revisions.py:172-179` imports `app.capabilities.<id>.models`
  per registry entry; `app/kernel/db/migrate.py` now only re-exports).
- **Endpoints:** `GET /api/notes` (list; type/tag/text filters per D5),
  `POST /api/notes` (201), `GET /api/notes/{note_id}`, `PATCH` (edit),
  `DELETE` (204, the knowledge/planning precedent). Foreign or missing id →
  declared 404 (one form, §5 errors). No `ai_disabled` check anywhere in v1.
- **UI:** Stitch draft first (no notes draft exists, §5) with owner
  checkpoint; then `/notes` page (list, capture/edit form with Markdown
  preview, type/tag filters, delete), a sixth IconRail door, capability
  i18n in de/en/fr, shell `shell.nav.notes` keys, and `web/help/en/`
  content the generator requires.
- **E2E leg:** `app/capabilities/notes/e2e/` on the planning template —
  capture through the UI, read back via API and `rows()` asserting
  `user_id` set and (per D3) no novel coupling in the v1 shape; edit and
  delete round-trips; a second-user absence check at service level.
- **Registry/text:** `capability.yaml`, `just generate` outputs (Python +
  TS registries, routes, help, user INDEX, OpenAPI client),
  `TESTING.md:121-122` seven capability suites → eight.

## 9. Dependencies on other contracts

- **2.6 Series:** not blocking under D3(a); under D3(b) notes FKs point at
  the existing kernel `series` table only — series canon/voice (unbuilt,
  phase 3) is never a precondition.
- **Chat (free chat live Stage 1, novel-scoped):** does not block 2.7. A
  discuss slice (only under D1(b)) would need a novel-free note-context
  contract: `/api/chat/ask` is the only novel-free chat path today, sessions
  require `novel_id`. No capability imports another (rule 1), so that slice
  designs its own seam when chosen.
- **2.9 Command and search:** the palette/search contract later absorbs
  notes; v1 ships no command registration beyond the generated registry.
- **Pocket quick capture (phase 3, INDEX `designed`):** reuses this
  backend; building the store first is what makes the mobile draft a
  surface task instead of a schema task.
- **Jobs/embeddings lanes:** untouched in v1; D1(b) would add a handler by
  the existing `jobs.py` convention.

## 10. Risks and verification

- **Scope gravity from v1.** NOTES-001 carries discuss, semantic search,
  quick capture and linking; each sounds small and together they double
  the slice. Mitigation: D1/D3 decisions gate the plan; the plan's
  conditional AI task is separate and off by default.
- **No Stitch draft.** Inventing geometry in code would break the
  design-authority rule the house follows. Mitigation: plan task 1 is the
  draft round with an owner checkpoint hard gate, before any UI code.
- **Registry/boot coupling.** Mounting `router.py` before regenerating
  fails boot by design (`app/api/main.py:227-233`). Mitigation: scaffold →
  `just generate` → boot, as an ordered plan step; `just check-generated`
  is the gate.
- **Error-shape drift (#1305 class).** Mitigation: one declared 404 form,
  `responses=` on every route, and the per-capability declaration test in
  the same task as the router.
- **Scoping leak.** Mitigation: access only through `ScopedRepository`;
  service tests pin foreign-id-as-absent; E2E asserts `user_id` on the row.
- **Verification plan (per task):** failing test first (TDD per plan
  steps), unit/service tests, `just test-frontend` for the face,
  `just check` + `just check-generated`, and the notes E2E leg via
  `just test-e2e notes` before a task is called done; `just verify` scoped
  to the touched suites at branch level. No flakes are skipped or re-rolled
  (CONSTRAINTS "Flakes").

## 11. Size

Lane A, one capability, medium (S/M): ~14 hand-written files (backend
models/repository/service/schemas/router + tests + E2E suite; web page,
routes, i18n ×3, help) plus one migration and the generated views. The
backend is small (sync CRUD over one table); the weight is the Stitch
round, the face, and the E2E leg — the same distribution as the planning
capability's first surface. D1(b) or D3(b) each add a visible increment;
D1(b) adds a second slice-sized task.