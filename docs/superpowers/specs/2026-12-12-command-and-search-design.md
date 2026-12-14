# Phase 2.9 Command and Search — Design

Date: 2026-12-12
Contract: Phase 2.9 (ROADMAP.md:130) — fill the generated command registry,
one read endpoint that searches scenes, canon and events
Branch: `feat/phase2-29-command-and-search`
Classification: Lane A (new API endpoint, new user-visible surface — AGENTS.md:111-117)
Status: planning only. No implementation is approved by this document;
the owner decisions in section 7 gate the build.
Refreshed 2026-12-14 against current main (merge `01d0c5f2a`): the query
layer split, the `SceneRepository` move and the new shared `Dialog`
primitive are reflected below; decisions D1-D9 are unchanged, and the
core facts behind D1 (no palette, chip still disabled, no `Command`
type) are re-verified unchanged.

## 1. Intent and why

Phase 1 deliberately left the command palette out, although a draft existed:
`ROADMAP.md:97-101` records that the palette draft is universal search —
scenes, canon and events beside the commands — and that this needs a
cross-capability search contract plus a command registry, so it became
contract 2.9. The contract line itself (`ROADMAP.md:130`) is one sentence:
fill the generated command registry (it exists and is empty) from each
capability's actions, and add one read endpoint that searches scenes, canon
and events. It unlocks the command palette and every command-only action
after it.

One scoping fact must be stated plainly: the roadmap lists the palette
under "Unlocks", not in the contract sentence itself. This design
proposes building it inside 2.9 anyway, as a conscious contract
extension (owner decision D8) — because rule 2 makes a user-reachable
surface the only honest proof that the registry and endpoint work, and
the disabled chip (#882) is already shipped chrome waiting for exactly
this wave. If the owner prefers the letter of the contract, Task 3
shrinks to a minimal prove-it surface and the full palette becomes its
own wave; the size estimate in section 12 prices the extension honestly.

The palette is the shell's missing door. The top bar already carries an
honestly-disabled search chip that keeps its geometry and its note
(`web/components/TopBar.tsx:26-30`, gap #882); users must know which surface owns a piece (graph, sources,
timeline) and, inside a novel, which dock or page reaches it.
A palette opened from anywhere (`⌘K`/`Ctrl+K`) that lists what they can do
(commands, generated from the capabilities themselves) and what they have
already written (their scenes, canon entities and timeline events) turns
that knowledge into the interface. It is also the contract other work
stands on: a future command has one registry to appear in, and a future
searchable family has one endpoint shape to join — the Phase 2 exit test
(`ROADMAP.md:133-134`, every family below can be built as a variant of a
contract, not as a new subsystem).

## 2. Goals, non-goals, anti-goals

Goals:

- The generated command registry (`web/lib/generated/commands.ts`) is
  filled from per-capability `web/commands.ts(x)` modules by the existing
  generator, in its pinned order, with a real `Command` type.
- One read endpoint searches scenes (writing), canon (knowledge entities)
  and events (planning timeline events) for the current user, optionally
  scoped to one novel, and returns grouped hits the palette can open.
- A shell palette surface, opened by the top-bar chip and `⌘K`/`Ctrl+K`,
  lists commands and search hits with the draft's filter tabs and keyboard
  handling, and acts on the selection (navigate or open).
- Everything is covered by the seam discipline: backend tests on the real
  database, frontend unit tests, and one E2E leg through the real UI.

Non-goals:

- No semantic or AI search. The draft carries an "ask the lore engine" row
  (`docs/design/stitch/screens/shell/command-palette.html`, palette body);
  answering questions over the manuscript is a later family (it would drag
  in the analysis rules 6-9 below) and is not needed to open a scene.
- No command-only write actions in this wave (new scene, validate matrix,
  create dossier — the draft's quick actions name some). 2.9 fills the
  registry with navigation commands and proves the execution path; write
  actions arrive per capability afterwards, which is what "unlocks every
  command-only action after it" means.
- No shortcut remapping or per-command shortcut display (INDEX keeps
  `later`, reopen condition "one dispatcher serves every listener site",
  `docs/features/INDEX.md:219`). The palette introduces the first
  dispatcher; remapping still waits.
- No editor `/` or `@` triggers from the draft's footer tip; those are
  editor-local surfaces, not shell ones.
- No roles, permissions or sharing model (see decision D1).

Anti-goals — the ways this fails even if it "works":

- A palette that pretends: rows that look actionable but do nothing, or a
  second fake door beside the honest chip. Dead rows are worse than the
  disabled chip.
- Search that leaks across users or novels: a hit for another `user_id`,
  or a hit from a different novel presented as this novel's. Both are
  contract breaches, not ranking bugs.
- A central hand-maintained command list in the shell that drifts from
  the capabilities, re-creating the registry the generator already owns.
- An endpoint that secretly becomes an analysis: LLM calls, embeddings,
  or newly "accepted" statements inside a read path (rules 3 and 6-9).

## 3. Constraints that bind

The nine rules (`docs/_shared/CONSTRAINTS.md`) applied to this contract:

1. **One capability is one folder** (`CONSTRAINTS.md:9-10`). Search
   providers live in the capability that owns the data; command modules
   live in their capability's `web/`; the palette lives in the shell
   (`web/`); the endpoint's assembly lives at the composition root
   (`app/api/`), which already discovers capability contributions by
   convention (jobs, `app/api/main.py` `_job_handlers`). No capability
   imports another capability — the one place the sides meet is a
   generated table or the composition root, as with `dockRoutes`
   (`app/capabilities/writing/web/routes.tsx:77-88`).
2. **A capability is done only with a green E2E** (`CONSTRAINTS.md:11-20`).
   The palette leg runs the real UI against the real backend and database
   (`e2e/shell/`). The only allowed fakes are LLM/embeddings providers;
   this wave uses neither, so no new fake is needed (the shell suite's
existing fake embedding provider stays unused by search).
3. **No side effect in the request path** (`CONSTRAINTS.md:21`). The search
   endpoint is a GET that only reads. Nothing is logged as an audit event,
   queued, or written.
4. **Every user-owned row carries `user_id`** (`CONSTRAINTS.md:22-23`).
   All providers read through `ScopedRepository`
   (`app/kernel/db/base.py:44-69`); a foreign `novel_id` answers with
   empty groups, never a row and never an oracle (the 404-not-403 habit,
   `app/capabilities/planning/router.py:58-64`).
5. **English in code, tests and developer documentation**
   (`CONSTRAINTS.md:24-33`). Palette chrome strings are `shell.*` keys in
   the central catalogs (`i18n/en.json` plus `de`/`fr`, sorted, same key
   set); command titles are titleKeys in the owning capability's catalog
   (`app/capabilities/<id>/web/i18n/`), merged by the generator, so a key
   missing from English is a build error.
6. **Newly accepted statements need evidence or an explicit user origin**
   (`CONSTRAINTS.md:34-35`). Search returns rows the user already wrote;
   it accepts nothing new. Snippets quote the user's own prose (rule 4
   scope), they are not analysis output.
7. **Prompt and schema version are mandatory metadata for new analyses**
   (`CONSTRAINTS.md:36-37`). Not triggered: no new analysis exists here.
8. **A model or method change needs a versioned gold set**
   (`CONSTRAINTS.md:38-39`). Not triggered in v1 (deterministic text
   match, no model). A later embedding-based ranking is a method change
   and would need its gold set before adoption.
9. **Quality is measured before adoption** (`CONSTRAINTS.md:40-41`).
   Ranking behaviour is pinned by tests with fixed fixtures; any future
   ranking change is measured against them, not adopted on taste.

Architecture facts that bind (v2 spec,
`docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`):
there is no central registry — the capability folders and the generated
files are the only places a capability is named (spec:170-172);
generated files are never hand-edited (spec:204-213); the shell reaches
capability code only through generated tables (spec:578-586); the
TypeScript client and its types are generated from OpenAPI, no
hand-maintained declarations (spec:432-434); TanStack Query is the data
layer (spec:597-599). Tenancy is single-user with a fixed local user and
roles stayed out until a wave needs them (spec:391-398) — so visibility
today can only mean `user_id` scope plus reachability.

## 4. Evidence: the state today

### 4.1 The registry exists, is empty, and already knows its shape

- `web/lib/generated/commands.ts:1-8` — eight lines, the only export is
  `export const commands = [] as const;`, header says DO NOT EDIT and that
  aggregation happens in `COMMAND_ORDER`.
- The generator is ready: `scripts/generate_capabilities.py:1610` pins
  `COMMAND_ORDER = ("writing", "settings", "prompts", "knowledge", "planning")`;
  `scan_commands` (:1613 ff.) picks up the mere existence of
  `app/capabilities/<id>/web/commands.ts(x)`, refuses both extensions at
  once and refuses a capability outside the order; `typescript_commands`
  (:1651 ff.) emits imports plus the spread and, when non-empty,
  `satisfies ReadonlyArray<Command>` with `import type { Command } from
  "../commands"` (:1689-1692).
- The `Command` type does not exist yet: `web/lib/commands.ts` is absent,
  so filling the registry today would not typecheck. The only fixture
  (`app/api/test_capability_views.py:583`) shows the expected minimum
  element shape `{ id, titleKey }` and states that file presence is the
  contract — contents are not parsed. The generated header itself says a
  `titleKey` missing from the English catalog is a build error (:1668-1670).
- `capability.yaml` cannot carry actions: only `id, title, path, needs,
  nav` are allowed (`scripts/generate_capabilities.py:132-136` for the facts dataclass,
  unknown-field rejection at :331-340; spec:204-213 — facts only, no behaviour).
- No capability owns a `commands.ts(x)` today (glob empty), and a working
  precedent for the type shape exists in the generated nav table:
  `web/lib/generated/capabilities.ts:7-12` satisfies rows against
  `{ id, path, titleKey: keyof typeof catalogs.en }`.
- Generation runs through `just generate` (`justfile:291-295`) and drift
  is guarded by `just check-generated` (`justfile:300-311`), wired in CI
  (`.github/workflows/_lint.yml:93`) — but not in `just verify`
  (`justfile:87-92`) and not in the web build (`web/package.json:8`).

### 4.2 The shell has the chip, the overlay discipline, no palette

- The search chip is honestly disabled: `web/components/TopBar.tsx:26-30`
  (comment), shortcut label `⌘K`/`Ctrl+K` computed at :330-339, disabled
  button at :461-508, note key `shell.topbar.search.note` = "Command
  palette comes later" (`i18n/en.json:136-137`). A test pins the disabled
  state (`web/components/TopBar.test.tsx:345`).
- There is no palette component, no `⌘K`/`Ctrl+K` listener anywhere
  (`metaKey` grep over `web/` is empty; other `keydown` handlers exist
  for menus, rail and language (`web/components/TopBar.tsx:124-142`,
  `web/ui/modalKeys.tsx:154-155`, `web/lib/language.tsx:545`) and the
  editor binds `Ctrl/Meta+Enter` plus `Mod-Shift-Enter`
  (`writing/web/SceneEditor.tsx:868,899,922`). One chord precedent now
  exists for the toggle itself: the chat door's `⌘J`/`Ctrl+J` in
  `writing/web/WorkspacePage.tsx:612-649` (repeat guard, stands down
  while an overlay owns the foreground or the writer types in a field)
  — a capability-local precedent, not a shell dispatcher; nothing binds
  the palette chord).
- Overlays are hand-built on one discipline: `fixed inset-0` panel,
  `role="dialog"`, `useModalKeys` (Tab wrap, Escape),
  `useShellOverlay`, focus return to the opener
  (`web/components/HelpCentreDialog.tsx:37-40,80-97`, `web/ui/modalKeys.tsx:59-155`,
  `web/lib/shellOverlays.tsx:37,76-99`). `react-aria-components` is
  installed (`web/package.json:26`) but no shell code imports its
  Dialog/ComboBox/ListBox today. Since the first draft of this design a
  shared hand-built `Dialog` primitive exists (`web/ui/dialog.tsx:7-22`
  — one scrim standard on the same `useModalKeys` discipline, focus
  lands on the first field); it has exactly one consumer so far
  (`web/ui/aiOffDialog.tsx:17`), so the palette may adopt its scrim and
  focus contract, but it is not yet the established standard the help
  centre pattern is. P1 below stands either way.
- The shell frame that would host the palette: `web/main.tsx` (Query +
  Router providers), `web/router.tsx:3-13` (mounts the generated route
  table), `web/routes/__root.tsx:109-121` (`Shell` with `ChromeFrame`),
  `web/components/ChromeFrame.tsx:131` (overlay provider).
- Data layer, current shape: `web/lib/query.ts` is now a 45-line facade
  re-exporting per-domain modules (`queryCore.ts` client + `refused()`,
  `novelQueries.ts`, `settingsQueries.ts`, `knowledgeQueries.ts`,
  `assistantQueries.ts`, `queryInvalidation.ts`); hooks such as
  `useSettingsQuery` (`web/lib/settingsQueries.ts:107`) call the typed
  client (`web/lib/api/client.ts:1-6`, generated from OpenAPI); a new
  endpoint becomes types via `just generate` plus a hook in the
  appropriate domain module. The former debounced `usePassageSearch`
  was deleted in the split; `searchCorpus` survives as a plain function
  (`web/lib/knowledgeQueries.ts:117`), so the palette hook owns its
  debounce itself.

### 4.3 The three domains exist and are each already scoped

- **Scenes** are kernel rows: `Scene(UserOwned)`
  (`app/kernel/contracts/novel.py:113`), `title` (:134), `body` prose
  (:135-139), reached through `Chapter` (`novel_id` :97). Writing reads
  them through `SceneRepository(ScopedRepository)` with
  `list_for_novel` joining `Chapter.user_id`
  (`app/capabilities/writing/scene_repository.py:22,31` — `repository.py` is
  now a facade re-exporting the split repositories); the workspace
  route is `/novels/$novelId` (`writing/web/routes.tsx:69`).
- **Canon** is the knowledge capability's accepted entities:
  `Entity(UserOwned)` (`app/kernel/contracts/knowledge.py:47-53` —
  "the table holds the story's canon"), `novel_id` (:62), `name` (:63),
  `type` (:66; `event` is one of the type strings :21-30, not an event
  model), `content` dossier (:67-70) and `search_text` (:73-93) — name + aliases +
  tags under a GIN trigram index; the index does not cover `content`.
  Pending `EntitySuggestion` (:132) is explicitly not canon. Read through
  `EntityRepository(ScopedRepository)` (`knowledge/repository.py:164`);
  the entity list endpoint already takes `type`, `tag`, `q` parameters
  (`knowledge/router.py:338-362`).
- **Events** are planning's timeline events: `TimelineEvent(UserOwned)`
  (`app/capabilities/planning/models.py:77`), `novel_id` (:92),
  `title` (:96), `description` (:97), `date_label` free text (:99).
  `TimelineEventRepository(ScopedRepository)` (`planning/repository.py:308`),
  routes under `/novels/$novelId/planning/timeline` etc.
  (`planning/web/routes.tsx:48,64,78`). There is no calendar model.
- The one existing search is passage search over document chunks
  (`POST /api/knowledge/search`, `knowledge/router.py:246-277`;
  `SearchRequest{query 1..500, limit 1..20}` `knowledge/schemas.py:114-116`;
  frontend `searchCorpus` (`web/lib/knowledgeQueries.ts:117`)). It is corpus-wide per user, has
  no novel scope, and returns chunks — it cannot answer "open scene X".
- Router habit: "parses, delegates, returns; no logic here"
  (`writing/router.py:1`); foreign rows read as missing/empty, never as
  403 (`planning/router.py:58-64`).

### 4.4 Rights and visibility today

One interface, one fixed local user:
`app/kernel/auth/__init__.py:1-22` (`LOCAL_USER_ID`, `current_user_id()`
always returns it). The `User` model has no role/permission field
(`app/kernel/contracts/user.py:14-63`); no permission model exists in
`app/`. "Visibility" therefore means exactly two things today:
(a) the `user_id` scope every repository starts from
(`app/kernel/db/base.py:59-69`), and (b) whether a surface is reachable
at all (route exists, capability generated in). Any command-permission
field designed now would be a dead field waiting for the auth decision
the spec parks at wave 3.9 (spec:391-398). This is the contract's core
decision (D1, section 7).

### 4.5 Draft, gap ledger, feature index

- Draft: `docs/design/stitch/screens/shell/command-palette.webp` (plus
  `.html`). Its body: universal search with filter tabs — All,
  Manuscript Scenes, Lore & Entities, Causality Events, Commands &
  Actions, each with counts — grouped hits with kind context ("Chapter 2,
  Scene 2", entity type, snippet text, "open in editor ↵"), quick-action
  commands, and a footer (`↑↓` navigate, `↵` select, `Tab` switch filter,
  `⌘↵` AI answer, `Esc` close). The AI row and the editor `/`+`@` tip are
  in the draft but out of this wave's scope (section 2).
- Gap ledger row 17 (`docs/design/stitch/gaps/2026-11-16-w4.md:110`,
  #882): the chip is disabled in both faces until "the shell palette
  wave (the drafted `command-palette` surface)" ships; the palette is
  shell-owned chrome. Also noted at :359 and :450.
- Index: "Command palette (⌘K) — Every action by name, from anywhere —
  `designed` — phase 2" (`docs/features/INDEX.md:187`), where `designed`
  means a Stitch draft exists and no build decision yet (:18-27);
  neighbouring rows: Help centre `designed`/2 (:188), Shortcut remapping
  `later` (:189, reopen at :219).

## 5. Approaches considered

### 5.1 How commands enter the registry

**R1 — Fill the file-presence convention that already exists
(recommended).** Each capability adds `web/commands.ts(x)` exporting its
commands; the generator aggregates them in `COMMAND_ORDER`; a new
`web/lib/commands.ts` defines the `Command` type the generated
`satisfies` checks against. Trade-off: the type (including what a command
*does*) is ours to design, and the generator never parses contents, so
shape discipline comes from TypeScript, not the generator. But the
machinery — order pinning, stranger refusal, drift guard, empty-state —
is built and tested (`app/api/test_capability_views.py:579-656`).

**R2 — An `actions` field in `capability.yaml`.** Rejected without a
prototype: the yaml schema is facts-only and rejects unknown fields
today (`generate_capabilities.py:331-340`), the spec forbids behaviour
there (spec:204-213), and a yaml action still cannot carry the behaviour
itself — it would name actions whose bodies live elsewhere, splitting
one fact across two files.

**R3 — A hand-maintained shell registry.** Rejected: it contradicts the
settled architecture ("no central registry", generated tables only,
spec:170-172,578-586) and guarantees drift between the list and the
capabilities that own the actions.

### 5.2 How the one search endpoint is built

The constraint that shapes this: scenes and entities are kernel rows,
timeline events are planning-owned, and no capability may import another
(rule 1). Somebody at the composition root has to assemble the three.

**S1 — Composition-root endpoint, provider by convention (recommended).**
A kernel module defines the hit shape and a provider protocol; each
owning capability adds a `search.py` exporting a `provider` that reads
through its own scoped repository; `app/api/search_router.py` discovers
providers by file presence — the exact pattern `_job_handlers` already
uses for `jobs.py` (`app/api/main.py`) — mounts `GET /api/search`, and
merges the three groups. Trade-off: one new discovery loop to write and
test; in return each domain's query logic stays in its folder, a fourth
family later is one more `search.py`, and the endpoint completes the
contract sentence literally ("one read endpoint").

**S2 — One monolithic api module querying the models directly.** Smaller
diff today (no protocol, no discovery), and scenes/entities are kernel
models the api layer may read. But the planning query would live in
`app/api/` while its repository and rules live in planning — the next
domain edits the api file again, and the "variant of a contract" exit
test fails: each family becomes a new edit in a central file, the thing
Phase 2 exists to avoid (`ROADMAP.md:116-117,132-133`).

**S3 — Three existing endpoints, merged in the frontend.** Rejected by
the contract's own words ("one read endpoint", `ROADMAP.md:130`): the
palette would own three loading/error/empty states, there is no novel
scope across them (passage search has none), and "open scene X" is not
answerable from any of them today.

### 5.3 How the palette surface behaves

**P1 — Draft-faithful shell overlay (recommended).** One hand-built
overlay on the established discipline (`useModalKeys`,
`useShellOverlay`, focus return, `role="dialog"` with a listbox inside),
input at top, filter tabs (All / Scenes / Canon / Events / Commands with
live counts), grouped rows, `↑↓` move, `↵` open, `Tab` cycles the
filter, `Esc` closes, `⌘K`/`Ctrl+K` toggles from anywhere. Trade-off:
keyboard and ARIA behaviour must be built and tested by hand; in return
the surface matches the draft, the help centre's proven modal pattern,
and needs no new component-library precedent.

**P2 — Minimal flat list.** Input plus one ungrouped result list, Enter
opens the first row. Half the code, but it abandons the draft's kind
structure (the reason the draft exists), mixes commands with prose hits
indistinguishably, and would have to be redesigned the moment a second
hit kind matters — which is this wave.

**P3 — Adopt React Aria ComboBox/Dialog as the first shell use.**
Accessibility for free, but it introduces a new overlay pattern beside
the house one (`HelpCentreDialog`, `ReleaseNotesDialog`,
`web/ui/modalKeys.tsx`), with its own styling and focus contract to
reconcile against every other dialog. If the hand-built listbox proves
hard to make accessible, this becomes the fallback — as a deliberate
adoption, not a shortcut.

## 6. Recommended design

### 6.1 The command type and its visibility

`web/lib/commands.ts` (new, shell-owned) defines:

```ts
export interface CommandContext {
  readonly novelId?: string;            // present on workspace routes
  go: (href: string) => void;           // palette-provided navigation
}
export interface Command {
  id: string;                            // "<capability>.<name>", unique
  titleKey: keyof typeof catalogs.en;    // missing key = build error
  keywords?: readonly string[];          // extra match terms, any locale
  context?: "anywhere" | "workspace";    // default "anywhere"
  run: (ctx: CommandContext) => void;
}
```

`capability` is not a field: the generator's pinned order already groups
rows, and the id prefix carries the owner. A *visibility* helper in the
same module (`visibleCommands`) filters by context; a *match* helper
filters by query against the localized title plus keywords. No
permission field exists in v1 (D1); `context` is the only gate, and it is
a reachability statement, not a rights statement.

Honest trade-off on `run` + `go(href: string)`: a bare href string steps
outside TanStack Router's typed `to=` checking (spec:617-619). The
mitigation priced into the plan: hrefs are built beside the routes that
own them, unit tests pin the produced hrefs for a fixed novel id, and
the E2E leg walks the real navigation. If the owner prefers, `go` can
become route-object based later without changing command modules'
structure — the context is the seam.

The initial set is navigation only, one module per `COMMAND_ORDER`
capability, titles in each capability's own catalog:

| Command id | Where to | Context |
|---|---|---|
| `writing.bookshelf` | `/` | anywhere |
| `writing.workspace` | current novel workspace | workspace |
| `settings.general` | `/settings` | anywhere |
| `settings.ai-rules` | `/settings/ai-regeln` | anywhere |
| `prompts.catalog` | `/settings/prompts` | anywhere |
| `knowledge.graph` | novel knowledge graph | workspace |
| `knowledge.dossiers` | novel dossiers | workspace |
| `knowledge.sources` | novel sources | workspace |
| `knowledge.dock` | workspace knowledge dock | workspace |
| `planning.timeline` | novel timeline | workspace |
| `planning.storyboard` | novel storyboard | workspace |
| `planning.causality` | novel causality strip | workspace |

(Route paths verified against each capability's `web/routes.tsx`:
writing :38,:61; settings :41,:57; prompts :36; knowledge :73,:98,:120
plus its dock :52; planning :48,:64,:78.) Chat and setup get no module
in this wave (D7): chat has no `path` fact, setup is the pre-setup
wizard the palette must not run inside.

### 6.2 The search endpoint

`GET /api/search?q=<text>&novel_id=<uuid>&limit_per_kind=<n>`:

- A new kernel module (`app/kernel/search.py`) defines the hit dataclass
  (`kind`, `id`, `title`, `snippet`, `novel_id`, `novel_title`,
  `context_kind`, `context_value`) and the async provider protocol
  (`search(session, user_id, query, novel_id, limit) -> list[SearchHit]`).
  Capabilities import the kernel; the kernel never imports them.
- Three providers, each in its owner's folder, each reading through its
  scoped repository: writing (`Scene` via chapter→novel join, title and
  body), knowledge (`Entity` name/content, accepted rows only — never
  suggestions), planning (`TimelineEvent` title/description).
- `app/api/search_router.py` discovers `search.py` providers by
  convention (jobs.py precedent), refuses a duplicate kind at assembly,
  and answers one grouped response:
  `{ scenes: [...], canon: [...], events: [...] }` with a shared hit
  schema (`kind`, `id`, `title`, `snippet`, `novel_id`, `novel_title`,
  `context_kind`, `context_value`). Providers fill the context pair per
  kind: scene → (`chapter`, chapter title), canon → (`entity_type`,
  the entity `type` value — a closed vocabulary the palette localizes
  through `knowledge.type.<value>`, `knowledge/web/entityTypes.ts`, so
  no raw English leaks into a German UI), event → (`date`, `date_label`).
  An empty `context_value` (untitled scene, blank `date_label`) renders
  no context segment. OpenAPI then generates the TS types via
  `just generate`; a `useUniversalSearch` hook lands in a new
  `web/lib/shellQueries.ts` (the query layer is now a facade over
  per-domain modules — a shell-wide cross-domain hook belongs in neither
  `queryCore.ts`, which holds only client/primitives, nor a capability
  module), re-exported through the facade so `@shell/lib/query` imports
  stand. It debounces internally and is `enabled` only for a non-blank
  query; the former `usePassageSearch` precedent it once cited was
  deleted in the query split.
- Matching v1 is deterministic text match, no embeddings (D4): title/name
  matches rank before body/content matches; within a tier, novel then
  title. `q` is stripped before validation (length 1..500 after strip,
  mirroring `SearchRequest`); `LIKE` wildcards in `q` (`%`, `_`, `\`)
  are escaped, never pattern syntax. `snippet` is always cut from the
  plain-text projection (`project_text`, `app/kernel/content/__init__.py:37`)
  — never from the stored `scene-prose/2` body or `entity-dossier/1`
  Markdown — as up to 60 characters either side of the first match in
  the projection (empty for title-only matches, and empty when the
  projection no longer contains the query). Per-kind cap defaults to
  5 (allowed 1..20). No migration: scene body and entity `content`
  matching use plain `ILIKE` (unindexed, accepted at single-user scale,
  D4); the entity name/aliases/tags tier rides the existing
  `search_text` trigram index (§4.3). Blank `q` never reaches a
  provider (the hook disables; the endpoint validates length).
- Scope honesty, two distinct cases: an omitted `novel_id` means the
  search spans all of the user's own novels (every hit carries
  `novel_title` so the palette can say which book it belongs to); a
  *provided* `novel_id` that is unknown or foreign yields empty
  groups. Providers query through `ScopedRepository.query()`, so the
  second case falls out of rule 4 rather than being special-cased —
  and both cases are tested separately.

Opening a hit is client-side routing per kind (the palette owns the
mapping, providers/results stay data; D9): scene → the novel workspace
route (the workspace today has no scene-selection parameter — landing
on the exact scene is writing-surface work, not invented here — no
unsafe anchor syntax); canon → `/novels/$novelId/knowledge/graph?entity=<id>`,
the addressable graph page whose `entity` search param opens the
dossier on arrival (`knowledge/web/routes.tsx`, graph route comment;
the dock-chip pattern it documents — not the writing lore dock at
`writing/web/routes.tsx:104-125`, which is a different face); event →
novel timeline route. An empty scene `title` (the column defaults to
`""`, `novel.py:134`) renders through a `shell.palette.untitledScene`
fallback key in the palette, never a blank row.

### 6.3 The palette surface

`web/components/CommandPalette.tsx` (new), mounted by `ChromeFrame`
beside the existing overlay registrations, opened by:

- the top-bar chip — the disabled button becomes enabled, the
  "comes later" note key is retired from all three catalogs, and the
  `TopBar.test.tsx:345` pin flips from "honestly disabled" to "opens
  the palette" (#882 closed by the wave that ships it). The chip also
  loses its `hidden sm:` folding (`TopBar.tsx:473`): below `sm` it
  remains as an icon-only button, so the palette has a door with no
  hardware keyboard too;
- a global `keydown` listener owned by the shell frame: `⌘K` on Apple
  platforms, `Ctrl+K` elsewhere (the chip already computes the label,
  `TopBar.tsx:330`), ignoring key repeat and modified variants
  (Alt/Shift held), calling `preventDefault`, and toggling closed when
  open. The palette and listener mount only in the non-standalone
  chrome (`ChromeFrame`'s `standalone` prop, `__root.tsx:116`) — on
  `/setup` there is neither door — and the shortcut is ignored while
  another shell overlay is open (`useShellOverlaysOpen`,
  `web/lib/shellOverlays.tsx:105`), so `⌘K` over the help centre never
  stacks a second dialog. `novelId` for commands and search scope
  comes from `useChromeNovels().bookId` (`web/components/chrome.ts:44-65`),
  not from parsing the pathname.

Inside, per P1: text input autofocused; with an empty query only the
visible commands list (no fetch — commands are local data); with a query,
commands filtered locally and hits fetched debounced through the hook;
tabs All/Scenes/Canon/Events/Commands whose counts are the *displayed*
rows (commands after local filtering, hits after the per-kind cap — the
draft's totals are illustrative, not promised); grouped rows showing
kind label, title, the localized context segment (chapter title /
`knowledge.type.*` label / date label) and snippet; `↑↓` moves an
active row (`role="combobox"` input with `aria-expanded`/`aria-controls`,
`listbox`/`option` rows, `aria-activedescendant`, arrow keys
`preventDefault`ed), `↵` runs/opens, `←`/`→` switch tabs (a stated
deviation from the draft's `Tab`: `Tab` stays inside the house focus
trap, `web/ui/modalKeys.tsx:136-152`, and must not be stolen),
`Esc`/backdrop click/close button closes and returns focus to the
opener through the standard overlay discipline. A failed search fetch
renders an explicit error row with retry (`shell.palette.searchFailed`),
never an empty list that pretends nothing was found; a pending fetch
renders a loading row. All chrome strings are new `shell.palette.*`
keys in `i18n/en|de|fr.json`, sorted.

### 6.4 What is deliberately not built

No AI answer row (draft's `⌘↵` — would import analysis rules 6-9 and an
LLM into a read path), no write commands, no shortcut remapping, no
recent-items or frecency ranking (a later quality-measured change),
no scene-anchor deep links, no `chat`/`setup` commands, no permission
fields. Each is a named later wave standing on this contract, which is
the unlock the roadmap promises.

## 7. Owner decisions

**D1 — Visibility/permissions model for commands and search.**
Options: (a) context-only visibility + `user_id` scope, no permission
fields (recommended — matches the fixed-local-user reality,
spec:391-398; nothing dead is designed ahead of the 3.9 auth decision);
(b) a `permissions`/`roles` field on commands and hits now (invents a
model with exactly one user and no enforcement point); (c) capability
enable/disable flags (no such concept exists; the generated registry is
the enablement). Recommendation: (a). *This is the core decision: it
decides whether 2.9 designs a rights model that the architecture
explicitly deferred, or records that reachability + scope is the whole
model until auth exists.*

**D2 — Command execution shape.**
Options: (a) `run(ctx)` with palette-provided `go(href)` + `novelId`
(recommended — one seam for both navigation and future write actions;
hrefs pinned by unit tests); (b) declarative `href` template strings
with `{novelId}` substitution (simpler rows, but every future action
needs a second field kind, and templates are strings either way);
(c) event-bus action names (decouples, but adds a dispatcher contract
the shortcut-remapping row is already waiting on). Recommendation: (a).

**D3 — Search endpoint assembly.**
Options: (a) composition-root endpoint + provider-by-convention in each
owning capability (recommended, S1 above — mirrors `jobs.py` discovery,
keeps rule 1, fourth family = one folder); (b) monolithic api module
(S2 — smaller now, central file forever); (c) new `search` capability
folder (heaviest: registry entries, nav facts, and a fake owner — the
contract belongs to the shell, not to a tenth capability).
Recommendation: (a).

**D4 — Search matching and ranking v1.**
Options: (a) deterministic text match, title before body, per-kind cap,
no migration (recommended — testable, honest, fast at single-user
scale; embeddings are a measured method change later, rules 8-9);
(b) trigram index on scenes now (a migration + index maintenance for a
corpus one user owns); (c) reuse passage embeddings (returns chunks,
not openable scenes; mixes corpus scope with novel scope).
Recommendation: (a).

**D5 — Initial command set.**
Options: (a) the twelve navigation commands in section 6.1
(recommended — every `COMMAND_ORDER` capability appears, context-gated
rows show the visibility model working); (b) also write actions
(new scene/dossier) (needs chapter/scene context the route does not
carry — scope leak into writing); (c) writing-only commands (registry
technically filled, contract's spirit missed). Recommendation: (a).

**D6 — Palette keyboard and filter behaviour.**
Options: (a) draft-faithful: tabs with counts, `↑↓`/`↵`/`Tab`/`Esc`,
`⌘↵` AI row omitted (recommended); (b) minimal flat list (P2 — less
code, abandons the draft's structure); (c) draft-complete including the
AI row (imports LLM into the read path; see anti-goals).
Recommendation: (a).

**D7 — `chat` and `setup` in `COMMAND_ORDER`.**
Options: (a) keep the pinned five; no modules for chat/setup in 2.9
(recommended — setup is pre-setup, chat has no `path`; the generator
refusing strangers is a feature, `generate_capabilities.py:1622-1629`);
(b) extend the order now (a generator change plus two capabilities'
command design, for surfaces the palette should not reach pre-setup).
Recommendation: (a).

**D8 — Does 2.9 include the palette surface?**
Options: (a) full palette in 2.9 as a conscious extension (recommended —
rule 2 needs a reachable surface; the registry and endpoint are
unprovable in the UI without it; #882's chip is the standing door);
(b) contract letter only (registry + endpoint, proven by API tests) and
the palette as its own later wave (smaller 2.9, but then 2.9's E2E proves
an endpoint, not the capability, and the chip stays a pretend door);
(c) minimal prove-it surface (bare command list + hit list) in 2.9,
full draft later (two palette builds; the minimal one is throwaway).
Recommendation: (a). *This decision is missing from the roadmap table
itself — it is the one the owner must take before dispatch, because it
changes the wave's size by roughly half.*

**D9 — Where does each hit kind land?**
Options: (a) scene → novel workspace (no scene parameter exists today),
canon → graph page with `entity` param, event → timeline route
(recommended — every target exists and is typed; exact-scene landing is
a named writing-surface follow-up); (b) scene → workspace with an
invented scene anchor param now (touches writing's routing contract
inside a shell wave); (c) canon → writing lore dock `entity` param
(wrong face — that param selects in the lore graph, `writing/web/routes.tsx:104-125`,
and conflates two docks). Recommendation: (a).

## 8. Surfaces touched

- **Schema:** none. No migration — all three domains and their indexes
  exist (re-verified 2026-12-14: migration head `bed4cdecd2b1`; the two
  since added, scene passages and scene-plan links, touch nothing here). (If D4(b) were chosen, this line changes.)
- **Endpoint:** new `GET /api/search` (`app/api/search_router.py`, mounted
  from `app/api/main.py`), new kernel hit/provider protocol
  (`app/kernel/search.py`), three providers
  (`app/capabilities/{writing,knowledge,planning}/search.py`).
- **Generated artifacts:** `web/lib/generated/commands.ts` (filled),
  `web/lib/api/schema.d.ts` + `web/lib/api/openapi.json` (new endpoint
  types), via
  `just generate`; drift guarded by `just check-generated`.
- **UI surface:** new `web/components/CommandPalette.tsx`, new
  `web/lib/commands.ts`, `useUniversalSearch` in new `web/lib/shellQueries.ts` (re-exported via
  the `query.ts` facade),
  chip activation + global shortcut in `web/components/TopBar.tsx` /
  `ChromeFrame.tsx`, `shell.palette.*` keys in `i18n/{en,de,fr}.json`,
  retirement of `shell.topbar.search.note`.
- **Command modules:** new `app/capabilities/{writing,settings,prompts,
  knowledge,planning}/web/commands.ts` + titleKeys in each capability's
  `web/i18n/*.json`.
- **Tests:** backend (`app/api/test_search.py` — endpoint, providers,
  both `novel_id` cases, duplicate-kind assembly; harness per the
  writing backend suite's pattern, §11), frontend unit
  (`web/components/CommandPalette.test.tsx`, `web/lib/commands.test.ts`,
  updated `TopBar.test.tsx`), E2E leg
  `e2e/shell/test_command_palette_e2e.py` on the existing shell suite
  (`e2e/shell/conftest.py`, `scripts/affected.py:57-63`), plus the
  existing writing-suite pin that asserts the chip is disabled
  (`app/capabilities/writing/e2e/test_shelf_e2e.py:1244`) flipped to
  "opens the palette" so the writing suite stays green.
- **Docs at ship:** `docs/features/INDEX.md:187` `designed` → `live`;
  gap #882 row closed when the chip activates.

## 9. Dependencies on other Phase 2 contracts

None of 2.1-2.8 or 2.10 is a predecessor — the roadmap table names no
incoming dependency for 2.9 (`ROADMAP.md:120-131`), and the evidence
agrees: the generator, the typed client pipeline, TanStack Query, the
overlay discipline and the three repositories all exist. Two forward
dependencies matter instead:

- **2.10 Help content** is independent (help registry and centre exist);
  a future "open help centre" command can join the registry without
  touching 2.9's contract — the shell-owned command question is noted
  in D5's wake but not needed now.
- **2.6 Series** will re-scope canon (a series owns canon and voice,
  volumes share it, `ROADMAP.md:126`). The endpoint's optional
  `novel_id` and the provider protocol are the seams series search
  would extend; nothing in 2.9 hard-codes "novel" as the only scope
  axis beyond that one parameter.

Phase 2 exit relevance: 2.9 is the contract that proves
"variant of a contract, not a new subsystem" for the shell family —
registry by file presence, endpoint by provider convention, palette by
generated table.

## 10. Risks

- **Layering drift.** The provider-discovery loop is the one new
  wiring pattern; if it degrades into the api layer importing
  capability internals beyond the exported `provider`, rule 1 erodes.
  Mitigation: providers are the only imported symbol, discovery mirrors
  `_job_handlers`, and a duplicate kind stops assembly loudly.
- **Generated drift.** `just verify` does not run `check-generated`
  (section 4.1); a stale `commands.ts` or `schema.d.ts` could pass
  locally and fail CI. Mitigation: the plan's gates include
  `just check-generated` explicitly per task.
- **Body-match cost.** `ILIKE '%q%'` on scene prose cannot use an index.
  At one user's corpus this is honest; the risk is accepted explicitly
  (D4) with the trigram migration named as the follow-up if corpora grow.
- **Keyword/locale mismatch.** Commands match on localized titles plus
  `keywords`; every shipped command carries English keyword terms in v1
  (required by the plan's module checklist, pinned by tests). A user
  typing German title words in an English UI may still miss a command —
  acceptable v1, and the empty-query list always shows what exists.
- **Scene deep-linking.** Verified in code: the workspace route has no
  scene-selection parameter, so a scene hit lands on the novel workspace
  with chapter context in the row (D9). Exact-scene landing is a named
  writing-surface follow-up, stated in the wave so nobody reads the
  palette as delivering it.
- **Shortcut collisions.** `Ctrl+K` is unclaimed in the shell today
  (only the editor's `Ctrl+Enter` exists); browsers/OSes may still
  claim chords on some platforms. The chip remains a full alternative
  path — the shortcut is an accelerator, never the only door.

## 11. Verification plan (at implementation time)

Per task (see the implementation plan): backend tests on the real
database through `just test-file`; frontend unit tests for the command
helpers and palette component; `just check-generated` after any
`just generate`; `just verify` for the touched scopes with output read
(AGENTS.md:26-33; `just verify` and the E2E leg run via
`heavy-slot run "<label>" -- …`, exit 75 = blocked);
the new E2E leg via `heavy-slot run "2.9 palette e2e" -- just test-e2e-file
e2e/shell/test_command_palette_e2e.py` (real UI, real backend, real DB,
no fakes — none are needed). The E2E leg seeds a novel with a scene, a
canon entity and a timeline event through the real API, opens the
palette by keyboard, and proves: command rows listed with an empty
query, each hit kind findable by text and openable to its surface,
workspace-only commands absent outside a novel, and `Esc`/focus return.
Scope proof at the backend layer inserts a second user's rows directly
and asserts they never appear.

## 12. Size estimate

Three seam tasks, priced including the palette surface that D8 proposes
to pull into 2.9: (1) search endpoint + providers + backend tests
(~4 new backend files, the largest single unknown is provider query
shapes); (2) command type + five command modules + i18n + generator
regeneration (mostly small files, high key-parity surface); (3) palette
component + TopBar/chip + shortcut + hook + the E2E leg (the largest
task — component, keyboard/ARIA behaviour and the leg's seeding).
Roughly one small wave by Phase 2 standards: no migration, no new
capability, no generator change. The plan's task order is endpoint →
registry → palette, so each task ends green with the next one's seam
already typed.
