# Command and Search (Phase 2.9) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fill the generated command registry from each capability's commands module, add one read endpoint that searches scenes, canon and events, and ship the shell command palette (⌘K) that consumes both.

**Architecture:** A kernel hit/provider protocol with one provider per owning capability, discovered by convention at the composition root (`app/api/`), behind a single grouped `GET /api/search`. Commands follow the generator's existing file-presence convention (`app/capabilities/<id>/web/commands.ts`), typed by a new shell `Command` type and aggregated into the generated registry. The palette is a hand-built shell overlay on the house modal discipline, fed by the generated registry (locally) and the search hook (debounced).

**Tech Stack:** FastAPI + SQLAlchemy async (`ScopedRepository`), Pydantic response schemas via OpenAPI → generated TS types (`just generate`), React + TanStack Router/Query, Vitest, pytest + real PostgreSQL, Playwright via pytest (`e2e/shell/`).

**Spec:** `docs/superpowers/specs/2026-12-12-command-and-search-design.md`

## Global Constraints

- One capability is one folder (`docs/_shared/CONSTRAINTS.md:9-10`): providers and command modules live in their owning capability; the palette and the `Command` type live in the shell (`web/`); assembly lives in `app/api/`; no capability imports another.
- Done only with a green E2E on the real UI → real backend → real database (`CONSTRAINTS.md:11-20`); the only permitted fakes are LLM/embeddings providers, and this wave uses neither.
- No side effects in the request path (`CONSTRAINTS.md:21`): `GET /api/search` only reads.
- Every user-owned row carries `user_id` (`CONSTRAINTS.md:22-23`): all provider reads go through `ScopedRepository.query()`; a foreign `novel_id` yields empty groups, never 403.
- English in code, tests and developer documentation (`CONSTRAINTS.md:24-33`): palette strings are `shell.palette.*` keys in `i18n/{en,de,fr}.json` (sorted, same key set); command titles are titleKeys in the owning capability's `web/i18n/` catalogs.
- No new accepted statements, analyses, prompts or models (`CONSTRAINTS.md:34-41`): search returns the user's existing rows with deterministic text matching; no LLM, no embeddings, no ranking adoption without measurement.
- Heavy gates run only via `heavy-slot run "<label>" -- <command>`
  (`AGENTS.md:33`): full typecheck, E2E runs and `just verify` tallies
  are wrapped; a slot timeout (exit 75) is reported blocked, never run
  directly. Single-file inner-loop tests (`just test-file`, one Vitest
  file) are not heavy gates.
- Generated files are never hand-edited: `web/lib/generated/commands.ts`, `web/lib/api/schema.d.ts` and `openapi.json` change only through `just generate`; `just check-generated` must pass (`justfile:300-311`) — it is not part of `just verify`, so every task runs it explicitly.
- Commits are Conventional Commits with a one-line `User-visible:` footer on `feat` commits, end with `--trailer "Assisted-by: OpenCode (<executing-model>)"`, and `--no-verify` is forbidden (AGENTS.md:170-196). A gate counts only when its output was read (AGENTS.md:26-32).

## Review Focus

- A query typed in German against English titles (and vice versa): command matching finds rows via the active-locale title plus each command's mandatory English `keywords`; a miss is acceptable in v1 because the empty-query list always shows every visible command. Hits match on stored text regardless of UI locale.
- The palette opened from the setup wizard or a standalone route: it must not mount there (setup gate), and `⌘K` must never trap a user who cannot close it — `Esc` and chip toggle always work, focus returns to the opener.
- A novel-scoped query for a novel the user does not own, and hits owned by a second `user_id` inserted directly in tests: both must return empty, proving scope is structural, not a filter someone remembered.
- Scene body text containing the query many times, or no snippet window: the snippet is one short excerpt around the first match (or empty for title-only matches), never the whole prose.
- `Ctrl+K` pressed while typing in the scene editor or an input: the palette opens (it is a chord, not typed text), key repeat is ignored, and closing returns focus to the editor — the editor's existing `Ctrl+Enter` keeps working.

## File structure

New:

- `app/kernel/search.py` — `SearchHit` dataclass, `SearchProvider` protocol, kind literal. No capability imports.
- `app/api/search_router.py` — provider discovery by convention, `GET /api/search`, grouped response schema.
- `app/capabilities/writing/search.py`, `app/capabilities/knowledge/search.py`, `app/capabilities/planning/search.py` — one provider each, exporting `provider`.
- `app/api/test_search.py` — endpoint/provider/scope/assembly tests on the real DB.
- `web/lib/commands.ts` — `Command`, `CommandContext`, `visibleCommands`, `matchesCommand`.
- `web/lib/commands.test.ts` — context filtering, matching, href pinning.
- `app/capabilities/{writing,settings,prompts,knowledge,planning}/web/commands.ts` — the twelve navigation commands (spec §6.1).
- `web/components/CommandPalette.tsx` + `web/components/CommandPalette.test.tsx` — overlay component and its unit tests.
- `web/lib/shellQueries.ts` — `useUniversalSearch` hook (alias type from the generated client after `just generate`).
- `e2e/shell/test_command_palette_e2e.py` — the palette E2E leg.

Modified:

- `app/api/main.py` — mount the search router (same explicit spot as the kernel jobs/updates routers).
- `web/lib/query.ts` — facade re-export of `useUniversalSearch` from `shellQueries.ts` only.
- `web/components/TopBar.tsx` — chip becomes enabled, note tooltip retired.
- `web/components/ChromeFrame.tsx` — mount the palette, own the global `⌘K`/`Ctrl+K` listener.
- `i18n/en.json`, `i18n/de.json`, `i18n/fr.json` — add `shell.palette.*`, remove `shell.topbar.search.note`.
- `app/capabilities/*/web/i18n/{en,de,fr}.json` — titleKeys for the twelve commands.
- `web/components/TopBar.test.tsx` — flip the disabled-chip pin (:345) to "opens the palette".
- Generated by `just generate`, never by hand: `web/lib/generated/commands.ts`, `web/lib/api/schema.d.ts`, `web/lib/api/openapi.json` (if the exporter writes it there — confirm from `scripts/export_openapi.py:40-46`).

---

### Task 1: Search endpoint with per-capability providers

**Files:**
- Create: `app/kernel/search.py`, `app/api/search_router.py`, `app/capabilities/writing/search.py`, `app/capabilities/knowledge/search.py`, `app/capabilities/planning/search.py`, `app/api/test_search.py`
- Modify: `app/api/main.py` (mount router)

**Interfaces:**
- Consumes: `ScopedRepository.query()` (`app/kernel/db/base.py:44-69`), `current_user_id()` (`app/kernel/auth/__init__.py:16-22`), `SceneRepository.list_for_novel` shape (`writing/scene_repository.py:22,31`; `repository.py` is now a facade), `EntityRepository` (`knowledge/repository.py:164`), `TimelineEventRepository` (`planning/repository.py:308`), jobs-discovery pattern in `app/api/main.py` (`_job_handlers`).
- Produces:
  - `app/kernel/search.py`: `SearchHitKind = Literal["scene", "canon", "event"]`; frozen dataclass `SearchHit(kind, id: UUID, title: str, snippet: str, novel_id: UUID, novel_title: str, context_kind: str, context_value: str)`; `SearchProvider` protocol with `kind: SearchHitKind` and `async def search(self, session, user_id: UUID, query: str, novel_id: UUID | None, limit: int) -> list[SearchHit]`.
  - Each `app/capabilities/<id>/search.py` exports `provider: SearchProvider` (`kind` = `scene`/`canon`/`event` respectively).
  - `GET /api/search?q&novel_id?&limit_per_kind?` → `SearchResponse{scenes: list[SearchHitRead], canon: [...], events: [...]}` where `SearchHitRead` mirrors `SearchHit` with UUIDs serialized. `q` stripped, length 1..500; `limit_per_kind` default 5, range 1..20.
  - Task 3 consumes the generated TS types for this response and the hook below; Task 1 does not touch the frontend beyond regeneration.

- [ ] **Step 1: Read the test fixtures before writing tests**

Note first what does NOT exist: `app/api/test_capability_views.py` is a pure generator-view test (no DB fixtures) and `app/api/conftest.py` offers only `client`/`client_factory` with no per-test reset. Follow the real backend pattern instead: `AsyncClient(ASGITransport(app))` + `Session()` + `seed_user`/`reset` from `app/kernel/db/testsupport`, as in `app/capabilities/writing/tests/test_scenes.py:37,75` — including its second-user insertion for the scope test. Per-test isolation comes from that reset; do not invent a new harness. For the duplicate-kind assembly test, mirror `app/api/test_job_handlers.py`.

- [ ] **Step 2: Write the failing backend tests**

In `app/api/test_search.py`, on the real database (seed via the scoped repositories/sessions the fixtures expose):

```python
async def test_search_groups_all_three_kinds(...)          # one hit per domain, grouped by kind
async def test_search_title_matches_rank_before_body_matches(...)  # scene title hit precedes body-only hit
async def test_search_never_returns_another_users_rows(...)  # rows inserted with a second user_id stay invisible
async def test_search_foreign_novel_id_returns_empty_groups(...)
async def test_search_without_novel_id_spans_own_novels(...)
async def test_search_snippet_comes_from_plain_text_projection(...)  # no **/# markers of the stored forms
async def test_search_whitespace_only_query_is_rejected(...)
async def test_search_respects_novel_scope_and_limit_per_kind(...)
async def test_search_rejects_blank_and_overlong_query(...)
def test_duplicate_provider_kind_stops_assembly(...)
```

- [ ] **Step 3: Run to verify failure**

Run: `just test-file app/api/test_search.py`
Expected: FAIL — endpoint/provider modules do not exist yet.

- [ ] **Step 4: Implement the kernel protocol and the three providers**

`app/kernel/search.py` first (protocol + dataclass only). Then one provider per capability, each reading through its own scoped repository:

Common rules first: strip `q` before validating length (1..500 after strip); escape `LIKE` wildcards (`%`, `_`, `\`) in `q`; snippet is cut from `project_text(...)` (`app/kernel/content/__init__.py:37`) — up to 60 chars either side of the first match in the projection, empty for title-only matches.
- writing: scenes joined chapter → novel, `novel_id` filter when given; match `title` or `body` case-insensitively; tier 0 = title match, tier 1 = body match; `context_kind`/`context_value` = `chapter`/chapter title; snippet from `project_text(body, SCENE profile)`; an empty stored title stays `""` here (the palette owns the fallback label).
- knowledge: accepted `Entity` rows only (never `EntitySuggestion`); tier 0 matches `name` via `search_text` (name+aliases+tags, trigram-indexed), tier 1 matches `content` (unindexed scan, accepted per spec D4); `context_kind`/`context_value` = `entity_type`/the raw `type` value (palette localizes via `knowledge.type.<value>`); snippet from `project_text(content, entity-dossier profile)`.
- planning: `TimelineEvent` rows; match `title` or `description`; `context_kind`/`context_value` = `date`/`date_label` (empty value renders no segment); same snippet rule.

Order within a kind: tier, then `novel_title`, then `title`. Apply `limit` after ordering.

- [ ] **Step 5: Implement discovery + endpoint, mount it**

`app/api/search_router.py`: discover `app/capabilities/*/search.py` exporting `provider` (sorted folder order, mirroring `_job_handlers`); a duplicate `kind` raises `RuntimeError` at assembly (test in Step 2 pins this). `GET /search` handler: parse/validate params, get `current_user_id()`, call all three providers with the one session, return the grouped response. Router principle holds: parse, delegate, return. Mount in `app/api/main.py` beside the kernel routers.

- [ ] **Step 6: Run tests + regenerate the client types**

Run: `just test-file app/api/test_search.py` — Expected: PASS.
Run: `just check-generated` (it regenerates first, `justfile:300-311`) — Expected: clean; `web/lib/api/schema.d.ts` now contains the search response types. Commit the generated output with this task.

- [ ] **Step 7: Commit**

```bash
git add app/kernel/search.py app/api/search_router.py app/api/main.py app/capabilities/writing/search.py app/capabilities/knowledge/search.py app/capabilities/planning/search.py app/api/test_search.py web/lib/api/schema.d.ts web/lib/api/openapi.json
git commit --trailer "Assisted-by: OpenCode (<executing-model>)" -m "chore(search): one read endpoint over scenes, canon and events"
```

---

### Task 2: Command type and the filled registry

**Files:**
- Create: `web/lib/commands.ts`, `web/lib/commands.test.ts`, `app/capabilities/writing/web/commands.ts`, `app/capabilities/settings/web/commands.ts`, `app/capabilities/prompts/web/commands.ts`, `app/capabilities/knowledge/web/commands.ts`, `app/capabilities/planning/web/commands.ts`
- Modify: `app/capabilities/*/web/i18n/{en,de,fr}.json` (titleKeys); generated `web/lib/generated/commands.ts` via `just generate` only.

**Interfaces:**
- Consumes: generator scan/emit (`scripts/generate_capabilities.py:1592-1675`) — so the generated file will `import type { Command } from "../commands"` and `satisfies ReadonlyArray<Command>`; merged catalog typing precedent (`web/lib/generated/capabilities.ts:7-12`); each capability's route paths (spec §6.1 table).
- Produces:
  - `web/lib/commands.ts`:
    - `interface CommandContext { readonly novelId?: string; go: (href: string) => void }`
    - `interface Command { id: string; titleKey: keyof typeof catalogs.en; keywords?: readonly string[]; context?: "anywhere" | "workspace"; run: (ctx: CommandContext) => void }` (`catalogs` imported type-only from `./generated/catalogs`; the type permits omitting `keywords`, but the Task-2 module checklist below requires every shipped command to provide English keyword terms)
    - `visibleCommands(commands: readonly Command[], novelId: string | undefined): readonly Command[]` — `workspace` rows only when `novelId` present.
    - `matchesCommand(command: Command, title: string, query: string): boolean` — case-insensitive substring over the localized `title` or any `keywords` entry; blank query matches all.
  - Twelve commands exactly as spec §6.1, ids `writing.bookshelf`, `writing.workspace`, `settings.general`, `settings.ai-rules`, `prompts.catalog`, `knowledge.graph`, `knowledge.dossiers`, `knowledge.sources`, `knowledge.dock`, `planning.timeline`, `planning.storyboard`, `planning.causality`; workspace-context rows build hrefs from `ctx.novelId`; each module exports `export const commands = [...] as const`.
  - TitleKeys (one per command, in the owning capability's catalogs, en/de/fr, sorted): `<capability>.commands.<name>.title` — e.g. `knowledge.commands.graph.title`. The capability prefix is mandatory: the generator merges all capability catalogs into one and rejects duplicate keys, so an unprefixed `commands.<name>.title` collides the moment two capabilities ship the same name.

- [ ] **Step 1: Write the failing frontend tests**

In `web/lib/commands.test.ts`:

```ts
test("workspace commands are hidden without a novel", ...)
test("workspace commands are visible with a novelId", ...)
test("matchesCommand hits localized titles and keywords case-insensitively", ...)
test("blank query matches every visible command", ...)
test("knowledge commands build novel-scoped hrefs", ...)   // fake ctx.go captures "/novels/<id>/knowledge/graph" etc.
test("anywhere commands never need a novelId", ...)
test("the twelve commands keep their ids and hrefs", ...)   // one table row per spec §6.1 command, fake ctx with novelId "n1"
```

- [ ] **Step 2: Run to verify failure**

Run: `pnpm --dir web vitest run lib/commands.test.ts` (confirm the exact frontend test invocation via `just --list` first; AGENTS.md:32 — no hidden gates).
Expected: FAIL — `web/lib/commands.ts` does not exist.

- [ ] **Step 3: Implement the type and helpers**

`web/lib/commands.ts` exactly per Interfaces above. No React, no router import — pure data + predicates, so the palette and tests share it.

- [ ] **Step 4: Add the five capability modules and their titleKeys**

One `web/commands.ts` per `COMMAND_ORDER` capability from the spec §6.1 table; route paths copied from each capability's `web/routes.tsx` (re-verify line refs when writing — paths, not line numbers, are the contract). Every command carries `keywords`: the lowercase words of its English title plus obvious synonyms (e.g. `planning.timeline` → `["timeline", "events", "chronology"]`). Add the titleKeys to en/de/fr in the same commit; key sets must stay identical across locales (`generate_capabilities.py:288-302` enforces).

- [ ] **Step 5: Regenerate and run all gates for this task**

Run: `just check-generated` (regenerates first) — Expected: clean; `web/lib/generated/commands.ts` now imports the five modules.
Run: `pnpm --dir web vitest run lib/commands.test.ts` — Expected: PASS.
Run: `heavy-slot run "2.9 commands typecheck" -- pnpm --dir web typecheck` — Expected: PASS (full typecheck is a heavy gate, AGENTS.md:33; exit 75 means blocked, report it). This is the gate that actually checks the generated `satisfies ReadonlyArray<Command>` and every `titleKey` against the merged English catalog — `vite build` does not run `tsc` (`web/package.json:8,11`), so do not substitute it.

- [ ] **Step 6: Commit**

```bash
git add web/lib/commands.ts web/lib/commands.test.ts web/lib/generated/commands.ts app/capabilities/writing/web/commands.ts app/capabilities/settings/web/commands.ts app/capabilities/prompts/web/commands.ts app/capabilities/knowledge/web/commands.ts app/capabilities/planning/web/commands.ts app/capabilities/*/web/i18n/*.json
git commit --trailer "Assisted-by: OpenCode (<executing-model>)" -m "chore(commands): fill the generated command registry"
```

---

### Task 3: Palette surface, shortcut, and the E2E leg

**Files:**
- Create: `web/components/CommandPalette.tsx`, `web/components/CommandPalette.test.tsx`, `web/lib/shellQueries.ts`, `e2e/shell/test_command_palette_e2e.py`
- Modify: `web/lib/query.ts` (facade re-export), `web/components/TopBar.tsx`, `web/components/ChromeFrame.tsx`, `web/components/TopBar.test.tsx`, `i18n/en.json`, `i18n/de.json`, `i18n/fr.json`, `e2e/shell/helpers.py` (seed helpers, Step 4), `app/capabilities/writing/e2e/test_shelf_e2e.py` (flip the disabled-chip pin at :1244)
- Retire: `shell.topbar.search.note` from all three catalogs; the disabled chip state `#882`.

**Interfaces:**
- Consumes: Task 1's generated response types; Task 2's `Command`/`visibleCommands`/`matchesCommand` and the generated `commands` table; overlay discipline (`useModalKeys`, `useShellOverlay`, `useShellOverlaysOpen` — `web/lib/shellOverlays.tsx:105`, focus return — `HelpCentreDialog.tsx:37-40,80-97`); query-layer shape (facade `web/lib/query.ts:1-45` over per-domain modules; `searchCorpus` is now a plain function in `web/lib/knowledgeQueries.ts:117`, and the former debounced `usePassageSearch` was deleted in the split — the new hook debounces internally); chord precedent (`⌘J` toggle, `writing/web/WorkspacePage.tsx:612-649`); chip label logic (`TopBar.tsx:330-339`); active-novel resolution (`useChromeNovels().bookId`, `web/components/chrome.ts:44-65` — `bookId`, not `active.id`, or workspace commands would show on the shelf).
- Produces:
  - `useUniversalSearch(query: string, novelId: string | undefined)` in new `web/lib/shellQueries.ts`, re-exported from the `web/lib/query.ts` facade: queryKey `["shell", "search", debounced, novelId ?? "all"]`, `enabled` only when the debounced query is non-blank, calls `GET /api/search` through the typed client, errors via the existing `refused()` helper.
  - `CommandPalette({ open, onClose, novelId }: { open: boolean; onClose: () => void; novelId?: string })`: input autofocus; empty query lists visible commands; non-empty query lists locally matched commands plus grouped hits (scenes/canon/events) with kind label, title, localized context segment (`chapter` value as-is, `entity_type` via `knowledge.type.<value>`, `date` value as-is; empty value or empty scene title falls back to omission / `shell.palette.untitledScene`), snippet; tabs All/Scenes/Canon/Events/Commands with *displayed-row* counts; a failed fetch renders `shell.palette.searchFailed` with a retry button and a pending fetch a loading row — never a silent empty list. ARIA: panel `role="dialog" aria-modal="true"`, input `role="combobox"` with `aria-expanded`/`aria-controls`/`aria-activedescendant`, rows `listbox`/`option`, arrow keys `preventDefault`ed. Activation: `↑↓` moves, `↵` activates (command `run` with `{ novelId, go }`; hit → scene: workspace route, canon: `/novels/$novelId/knowledge/graph?entity=<id>`, event: timeline route — all three mappings pinned in the unit tests), `←`/`→` switch tabs (`Tab` stays in the focus trap), `Esc`/backdrop/close button closes through `useModalKeys`; focus returns to the opener on close.
  - `ChromeFrame` owns the `keydown` listener (`⌘K`/`Ctrl+K` per the existing `isMac()` label logic; ignore `event.repeat`, Alt/Shift variants, and the chord while `useShellOverlaysOpen()` is true unless the palette itself is the open overlay; `preventDefault` when handled; toggles the palette) and mounts the palette with state — only when not `standalone` (`__root.tsx:116`), so `/setup` has neither listener nor palette. `novelId` passed to the palette is `useChromeNovels().bookId`.
  - `TopBar` gains `onOpenPalette: () => void` (wired by its caller in `ChromeFrame`); chip: `disabled` removed, click calls `onOpenPalette`, `hidden sm:` folding removed (icon-only below `sm`), note/tooltip wiring (`aria-describedby`, `shell.topbar.search.note`) removed, keycap stays.
  - New `shell.palette.*` keys in en/de/fr (title, placeholder, tab labels, group labels, empty state, footer hints).

- [ ] **Step 1: Read the shell E2E harness before writing the leg**

Read `e2e/shell/conftest.py` (`installed`/`stack` fixtures — note the suite pins `de-DE` by default), `e2e/shell/helpers.py` (only `complete_setup`/`delete_novel`/`set_locale` exist — there are NO seed helpers), and `e2e/shell/test_help_centre_e2e.py` (spec shape: `pytestmark`, `set_locale`, `page.goto(BASE + "/")`, `assert_accessible`). Reuse the fixtures; the leg adds its own seed calls through the real API (Step 4). No new harness.

- [ ] **Step 2: Write the failing unit tests and the E2E leg**

`web/components/CommandPalette.test.tsx`: empty query lists commands; query filters commands by title/keywords; hit groups render with context labels; `↑↓`+`↵` activates the intended row; workspace commands absent without `novelId`. Mock only the search hook's transport (the `useUniversalSearch` seam), never the registry.

`e2e/shell/test_command_palette_e2e.py` (real UI/backend/DB): `set_locale("en")` first (the suite default is `de-DE`; hard-coding English strings under it is the failure this avoids); complete setup via the existing fixture; seed one novel with a chapter, a scene (distinctive title word), one canon entity and one timeline event through the real API endpoints the writing/knowledge/planning suites already use; open the palette once by keyboard and once by clicking the chip (both doors proven); run `assert_accessible` on the open palette as the help-centre leg does; then:

```python
def test_command_palette_lists_commands_with_empty_query(...)     # open via keyboard, command rows visible
def test_command_palette_finds_and_opens_a_scene(...)             # type fragment -> scene hit -> Enter -> workspace
def test_command_palette_finds_canon_and_event_hits(...)          # entity name, event title; tabs show counts
def test_command_palette_runs_a_workspace_command(...)            # "Timeline" -> planning timeline route
def test_command_palette_workspace_commands_hidden_outside_a_novel(...)
def test_command_palette_escape_closes_and_returns_focus(...)   # opened via the chip so the opener is unambiguous
def test_command_palette_setup_route_has_no_palette(...)      # /setup mounts neither palette nor shortcut
```

- [ ] **Step 3: Run to verify failure**

Run: `pnpm --dir web vitest run components/CommandPalette.test.tsx` (single file — not a heavy gate) and `heavy-slot run "2.9 palette e2e" -- just test-e2e-file e2e/shell/test_command_palette_e2e.py`.
Expected: FAIL — palette component and shortcut do not exist; the chip is still disabled.

- [ ] **Step 4: Implement the hook, then the palette**

`useUniversalSearch` in `web/lib/shellQueries.ts` (debounce inside the hook; re-export through the `query.ts` facade); its error surfaces through the hook's query state (the palette renders `shell.palette.searchFailed` + retry — add the failing-transport unit test to `CommandPalette.test.tsx` in Step 2's file). Add the seed helpers the leg needs to `e2e/shell/helpers.py` (create novel/chapter/scene/entity/timeline-event via the real API, following the endpoint shapes in the capability suites) — additive only, existing helpers untouched. Then `CommandPalette.tsx` on the `HelpCentreDialog` discipline: `useShellOverlay(open)`, `useModalKeys(panelRef, onClose, { enabled: open })`, backdrop + close button, focus lands in the input, returns to the opener. Hit opening uses the router's typed navigation where a route object exists (canon: graph route with the `entity` search param, per `knowledge/web/routes.tsx`'s graph-route comment); command `go` receives the palette's navigate.

- [ ] **Step 5: Wire chip + shortcut, retire the note**

`ChromeFrame`: state + global listener + mount, all gated on `!standalone`; `novelId` from `useChromeNovels().bookId` (`web/components/chrome.ts:44-65`) — do not use `workspaceRouteId` (nothing reads it) and do not use `active.id` (workspace commands would appear on the shelf). `TopBar`: add the `onOpenPalette` prop, enable the chip, remove `hidden sm:` folding and the note tooltip/`aria-describedby` wiring. Delete `shell.topbar.search.note` from en/de/fr; add `shell.palette.*` (including `searchFailed`, `untitledScene`) in all three, sorted, identical key sets. Flip `TopBar.test.tsx:345` and `writing/e2e/test_shelf_e2e.py:1244` from "chip is disabled" to "chip opens the palette".

- [ ] **Step 6: Run unit + E2E + generation gates**

Run: `pnpm --dir web vitest run components/CommandPalette.test.tsx components/TopBar.test.tsx` — Expected: PASS.
Run: `just check-generated` — Expected: clean.
Run: `heavy-slot run "2.9 palette typecheck" -- pnpm --dir web typecheck` — Expected: PASS.
Run: `heavy-slot run "2.9 palette e2e" -- just test-e2e-file e2e/shell/test_command_palette_e2e.py` — Expected: PASS (all leg tests; output read).
Run: `heavy-slot run "2.9 shelf e2e" -- just test-e2e-file app/capabilities/writing/e2e/test_shelf_e2e.py` — Expected: PASS (the flipped chip pin must not leave the writing suite red). Exit 75 on any of these is blocked — report it, never run directly.

- [ ] **Step 7: Commit**

```bash
git add web/components/CommandPalette.tsx web/components/CommandPalette.test.tsx web/components/TopBar.tsx web/components/ChromeFrame.tsx web/components/TopBar.test.tsx web/lib/shellQueries.ts web/lib/query.ts i18n/en.json i18n/de.json i18n/fr.json e2e/shell/test_command_palette_e2e.py e2e/shell/helpers.py app/capabilities/writing/e2e/test_shelf_e2e.py
git commit --trailer "Assisted-by: OpenCode (<executing-model>)" -m "feat(shell): command palette with universal search" -m "User-visible: press Ctrl+K anywhere to run commands and find scenes, canon and events."
```

---

## Branch-level verification

After Task 3, before any merge:

- `just check-generated` — clean (Tasks 1-3 each ran it; run once more on the whole branch).
- `heavy-slot run "2.9 verify" -- just verify` — the suites this branch touches (backend, frontend, shell E2E), output read; then the same wrap for `just verify all` if the touched-scope run leaves any doubt about neighbours (AGENTS.md:26-33). Exit 75 = blocked.
- `heavy-slot run "2.9 palette e2e" -- just test-e2e-file e2e/shell/test_command_palette_e2e.py` — green standalone.
- Update `docs/features/INDEX.md:187` (`designed` → `live`) and close gap #882's row in `docs/design/stitch/gaps/2026-11-16-w4.md:110` in the ship commit for this branch (docs-only change, `chore(docs)` with trailer).

## Counts

- New files: 13 source files (2 backend wiring/kernel + 3 providers, `web/lib/commands.ts`, `web/lib/shellQueries.ts`, 5 command modules, `CommandPalette.tsx`) + 4 test files (backend, 2 unit, 1 E2E leg).
- Modified: `app/api/main.py`, `web/lib/query.ts`, `TopBar.tsx`, `ChromeFrame.tsx`, 3 central catalogs, 5 capability catalog sets, 2 test pins (`TopBar.test.tsx`, writing shelf E2E), `e2e/shell/helpers.py` (additive seed helpers).
- No migration, no generator change, no new capability.