# Notes — Scratchpad Outside Every Novel (2.7) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship contract 2.7: a user-owned scratchpad outside every novel — capture, curate, find and delete Markdown notes with type and tags, from a global `/notes` surface, with no novel coupling and no AI.

**Architecture:** New capability `app/capabilities/notes/` on the planning shape: own `Note(UserOwned)` table (no `novel_id`), `ScopedRepository` subclass, sync CRUD service/router under `/api/notes`, and a global page at `/notes` behind a new IconRail door. One vertical seam per task: surface + code + E2E leg land together (AGENTS.md, "A task is a seam").

**Tech Stack:** Python/FastAPI + SQLAlchemy async (kernel `UserOwned`/`ScopedRepository`), Alembic, React + TanStack Router (lazy capability routes), react-markdown via `web/components/markdownComponents.tsx`, Playwright E2E on the prompts/planning template.

**Spec:** `docs/superpowers/specs/2026-12-12-notes-scratchpad-design.md` (decisions D1-D5 in §7 gate the conditional steps below)

## Global Constraints

- One capability, one folder; no capability imports another; UI reaches the shell only via `@shell/*` (CONSTRAINTS rule 1).
- Done only with a green E2E leg through real UI + backend + DB; no fakes needed — v1 has no provider path (rule 2).
- Every note row carries `user_id`; all access through `ScopedRepository`, foreign id reads as absent (rule 4).
- English in code/tests/dev docs; every user-visible string in en/de/fr catalogs, keys sorted, missing key = build error (rule 5, `i18n/registry/locales.json` order de/en/fr).
- Generated files never hand-edited; `just generate` before first boot, `just check-generated` green (boot cross-check `app/api/main.py:227-233`).
- Every route declares its error bodies in `responses=` (#1305 pattern) with a `test_error_declarations.py` in the same task.
- Pure CRUD never checks `ai_disabled` (`app/kernel/embeddings/__init__.py:163-165`). No jobs in v1.
- Nothing is committed before its task review is green; conventional commits; agent commits end with trailer `Assisted-by: OpenCode (<model>)` via `git commit --trailer`; `feat` commits carry a one-line `User-visible:`.
- Stitch is the design authority: no archived HTML hand-edits, owner checkpoint before export — task 1 is a hard gate.

## Review Focus

1. A note created by user A is absent for user B at every layer: service `get` returns the declared 404, list never leaks, E2E `rows()` assert shows `user_id` on the created row.
2. Empty body / unknown type / over-long tags → declared 422 shapes only; a foreign-id 404 and a validation 422 are never confused (one 404 form, pinned by the declaration test).
3. A note with no title, no tags and `other` type still captures in one action from the rail door (quick-capture friction is the feature's reason to exist); list shows it untitled without crashing.
4. Deleting a note removes the row (204, then GET 404, then E2E DB read-back empty) — no soft-delete residue, no cascade damage to novels/series (v1 stores no FKs under D3(a)).
5. Stale generated registry or a missing catalog key fails loudly (`just check-generated`, catalog parity) instead of shipping a half-registered capability; the app boots only after `just generate`.

---

### Task 1: Stitch Draft for the Global Scratchpad + Inventory Row

**Files:**
- Stitch project per `docs/design/stitch/README.md` (screen names/ids only from the generation response; never rename screens): new `notes/scratchpad` screen, light authoritative, dark via token ladder as new generation
- Land after export: `docs/design/stitch/screens/notes/scratchpad.html` (+ `.webp`, `-dark.html`, `-dark.webp` if the round produces both faces)
- Modify: `docs/features/INDEX.md` — add the missing Notes row (see Step 3)
- Modify: `docs/superpowers/specs/2026-12-12-notes-scratchpad-design.md` only if the draft round changes a decided part (record the change, keep D1-D5 intact)
- Modify: `docs/design/stitch/README.md` — record the notes round (screen names/faces) alongside the existing round entries (`:44-52` precedent)

**Interfaces:**
- Consumes: spec §6 approach A geometry inputs — global page (not a dock), list + capture/edit form, type/tag filters, Markdown preview toggle, delete affordance; v1 field set (title optional, type idea/concept/question/other, free tags).
- Produces: approved draft geometry + copy that Task 2 implements; INDEX row in `designed` state.

- [ ] **Step 1: Generate the scratchpad draft in Stitch.** Global `/notes` face: header with capture action, filter row (type, tag, text search per D5), note list/cards, editor form with Markdown preview toggle. Both faces per the house round rules; corrections and the dark face only as new generation, never hand-edited HTML.
- [ ] **Step 2 (HARD GATE): Owner checkpoint in Stitch.** Stop and report the screen identification and what to approve — no export, no UI code before the owner approves the frame, the editor form and the filter row.
- [ ] **Step 3:** After approval, owner exports; unpack into `docs/design/stitch/screens/notes/` at the landed names. Add a new `## Notes` section to `docs/features/INDEX.md` directly after `## Chat and dialogue`, with one row: `| Notes (NOTES-001) | A scratchpad outside every novel: capture, tag and find thoughts that belong to no book yet | `designed` | `2` |`. This closes the confirmed inventory hole (no Notes row exists today).
- [ ] **Step 4:** Audit both faces against the spec §8 surface list; run `just check`; read the output.
- [ ] **Step 5: Commit** `chore(docs): draw the notes scratchpad draft and register NOTES-001 in the inventory` (+ trailer). Draft + `docs/design/stitch/README.md` round entry + INDEX `## Notes` section land together; no production code.

### Task 2: Notes Capability — Backend CRUD, `/notes` Surface, E2E Leg (seam 1)

**Files:**
- Create (scaffold via `just new-capability notes`, then replace the scaffold E2E template — the live template is prompts/planning, spec §5): `app/capabilities/notes/capability.yaml` (`id: notes`, `title: notes.heading`, `path: /notes`, `needs: []`, `nav: true` — only if D2(a) global door is confirmed; generator requires `path` with `nav`), `app/capabilities/notes/{__init__,models,repository,service,schemas,router}.py`, `app/capabilities/notes/tests/{__init__,conftest,test_notes_service,test_error_declarations}.py`, `app/capabilities/notes/e2e/{__init__,helpers,conftest,test_notes_e2e}.py`
- Create migration: `app/kernel/db/migrations/versions/<rev>_notes_scratchpad.py` (single new head on `bed4cdecd2b1`; generate with the justfile autogen recipe, then hand-check the `notes` table DDL)
- Create web: `app/capabilities/notes/web/{routes.tsx,NotesPage.tsx,NotesPage.test.tsx}`, `web/i18n/{en,de,fr}.json` (`notes.*` keys), `web/help/en/notes.md` (generator-required)
- Modify: `web/components/IconRail.tsx` (`NAV` gains `{ label: "shell.nav.notes", icon: <registered glyph>, to: "/notes" }` — pick an existing `IconName` from `web/ui/icons.tsx` or register a glyph there following the existing registry pattern) and `web/components/IconRail.test.tsx` (sixth door renders and navigates); `i18n/{en,de,fr}.json` (`shell.nav.notes` in every catalog, sorted); `TESTING.md:121-122` (seven capability suites → eight, add notes)
- Regenerated (never hand-edited): `app/generated/capabilities.py`, `web/lib/generated/{capabilities.ts,routes.ts,help.ts,catalogs}`, `web/lib/api/{openapi.json,schema.d.ts}`, `docs/user/{INDEX.md,help-coverage.md}`

**Interfaces:**
- Consumes: kernel `UserOwned`/`ScopedRepository` (`app/kernel/db/base.py:31-69`); planning model/route patterns; shell setup gate (`setupStatusQueryOptions` in `beforeLoad`, route parented at `rootRoute`); `markdownComponents` renderer via `@shell/components/markdownComponents`.
- Produces: `NoteRepository(ScopedRepository[Note])` with `list(*, note_type, tag, text)`, `get(note_id)`, `create(...)`, `save(note)`, `delete(note)`; service `NotesService(session, user_id)` with `list_notes`/`create_note`/`get_note`/`update_note`/`delete_note`; endpoints `GET/POST /api/notes`, `GET/PATCH/DELETE /api/notes/{note_id}` (POST 201, DELETE 204); model `Note` fields: `title: str | None` (String(200) precedent), `note_type: str` (CHECK idea/concept/question/other), `body: str` (non-empty after strip), `tags: list[str]` as JSONB `default=list` (precedent `planning/models.py:62` `beats`) with a GIN index for the containment tag filter (`tags @> [tag]`; service normalizes tags: trim, lowercase, dedupe, max 20 tags × 50 chars — over-limit is the declared 422), `created_at`/`updated_at` (lambda-now pattern, `planning/models.py:67-74`); declared 404 = coded `not-found` (`Literal["not-found"]` body mirroring knowledge `NovelNotFoundDetail`, spec §5), validation = declared 422 union incl. the framework mirror body.

- [ ] **Step 1: Failing service tests first.** In `tests/test_notes_service.py`: create+get round-trip (incl. an untitled, untagged `other` note); foreign user id → absent (declared 404 path); empty body, unknown `note_type` and over-limit tags (>20 tags or a tag >50 chars) → validation refusal; list filters by type/tag/text (D5(a)); delete then get → absent. Run; confirm the failures are the missing capability, not typos.
- [ ] **Step 2: Model + repository + help topic (before any generate).** `Note(UserOwned)` in `models.py` per the interface above (D3(b) only if the owner chose it: nullable `novel_id`/`series_id` FKs `SET NULL` + XOR CHECK — do not add columns speculatively), `NoteRepository` scoped subclass, and `web/help/en/notes.md` now — with the generator frontmatter (`topic: notes` == file stem, non-empty `title` == first body heading, `surfaces` list, `order`; template: `app/capabilities/prompts/web/help/en/prompt-catalog.md`). The scaffold's `web/` makes notes a UI capability and `scan_help` (`scripts/generate_capabilities.py:1048-1096`) refuses the first `just generate` without it.
- [ ] **Step 3: First `just generate` (registry before migration).** Run `just generate` now and confirm `app/generated/capabilities.py` contains `notes`: Alembic autogenerate imports models only through that registry (`register_models` loop in `app/kernel/db/revisions.py:172-179`, via the migrations `env.py`), so a migration generated before this step would be empty.
- [ ] **Step 4: Migration.** Autogenerate on `bed4cdecd2b1` (now that the model is registered), then hand-check the `notes` DDL: `user_id` index from `UserOwned`, `note_type` CHECK, JSONB `tags` + GIN index, timestamp defaults.
- [ ] **Step 5: Schemas + router with declared errors.** Request/response models in `schemas.py`; every route carries `responses=` (404 coded `not-found` union, 422 union with framework mirror) per the #1305 pattern; router delegates to the service immediately (capability shape). No `ai_disabled` check anywhere. Regenerate again after the router lands so the OpenAPI client matches.
- [ ] **Step 6: Service green + declaration test.** Implement the service until Step 1 passes; add `tests/test_error_declarations.py` binding a real 404 and a real 422 against the declared schemas (`app.openapi()` + `model_validate`, knowledge reference spec §5). Boot the app once here (registry + router in place) to prove the cross-check passes.
- [ ] **Step 7: Face.** `routes.tsx` (root parent, setup gate, lazy `NotesPage`), `NotesPage.tsx` per the approved draft: list with type/tag/text filters, capture/edit form (title optional; type select; tag input as plain text field — shared button/dialog/input/select primitives exist (`web/ui/*` via `@shell/ui/*`) but no Tag primitive does; body textarea with Markdown preview via `markdownComponents`), delete behind a local confirmation dialog built on the shared dialog primitive (`web/ui/dialog.tsx:23`), with semantics copied from the settings contract (`app/capabilities/settings/web/ai-rules/DeleteConfirmDialog.tsx:20` — that component hand-rolls its modal keys and uses no shared Dialog, so copy the semantics, never import across capabilities, rule 1). Token classes only; every string via `notes.*` keys in en/de/fr. Component tests for empty-list, untitled-note and filter states.
- [ ] **Step 8: Rail door + shell keys.** Add the `NAV` entry to `IconRail.tsx` (exists in `IconRail.test.tsx` coverage: sixth door renders and navigates to `/notes`), `shell.nav.notes` to `i18n/{en,de,fr}.json`, and expand the Step-2 help topic to full content if the draft copy grew. Regenerate (`just generate`) and review the generated diff — routes/help/user-INDEX views now include notes.
- [ ] **Step 9: E2E leg.** Copy the planning suite shape: `DATABASE = testsupport.test_database("narrare_v2_notes_e2e")`, `acquire_stack("notes", database=DATABASE, seed_user=False)`, `installed` fixture (reset + `complete_setup()`), `goto_notes(page)` starts at `WEB_URL/` and clicks the new rail door by its accessible label, asserting the URL becomes `/notes` (the door is the only planned entry, so the leg proves it, not just the route), API helpers for CRUD, Playwright round-trip (capture via UI → visible → edit type/tags → delete → gone) plus `rows()` asserting one `notes` row with matching `user_id` during the round-trip and zero rows after delete. Mark `pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]`. No fake provider (no AI path).
- [ ] **Step 10: Gates for this task (pre-commit).** `just test` (notes tests), `just test-frontend` (page + IconRail tests), `just test-e2e notes`, `just check` — read the outputs, fix root causes (no skips/re-rolls). `just check-generated` runs after the Step-12 commit: it regenerates and compares against the committed tree (`justfile:279-280`), so it cannot pass before the generated files land.
- [ ] **Step 11: Inventory + suites text.** `docs/features/INDEX.md`: Notes row `designed` → `live` (surface + backend + E2E now exist, the INDEX definition). `TESTING.md:121-122`: seven → eight capability suites.
- [ ] **Step 12: Commit + generated-drift gate.** Commit `feat(notes): add the scratchpad outside every novel` with a `User-visible:` line + trailer, including the generated files from Steps 3/5/8. Then run `just check-generated` against the committed tree — expect clean; on drift, regenerate, review the diff and land it in a follow-up commit before the task review closes. Push after the green task group.

### Task 3 (conditional, only if D1(b) is chosen): AI on Notes — separate slice

**Gate:** skip entirely unless the owner picks D1(b) at the §7 decision. If picked, stop after Task 2 and plan this slice on its own (it changes `needs`, adds gating and a job); the sketch here is the seam, not the full step list.

**Files (sketch):** `app/capabilities/notes/jobs.py` (embedding handler, `JobHandler` signature `app/kernel/jobs/worker.py:39`, registered by convention `app/api/main.py:71-111`), kernel contract for note context into chat (rule 1 — no capability import), `app/capabilities/notes/web/` discuss affordance, embedding tests with the permitted fakes under `NARRE_ALLOW_FAKE=1`.

**Interfaces (sketch):** `capability.yaml` gains `needs: [embeddings]` (and `[llm]` only if a generation feature is picked); write path enqueues via the full `enqueue_once(session, user_id, kind, payload, *, lane, subjects)` signature (`app/kernel/jobs/models.py:189-198`) — sketch: `kind="notes.embed"`, `payload={"note_id": …}`, `subjects=[note_id]`, `lane=f"notes-embed:{user_id}"`; `ai_disabled` → declared 409 `ai-disabled` on JSON paths; rules 6-9 evidence duties attach to any prompt/schema-bearing step.

- [ ] **Step 1:** Re-plan this slice with its own design addendum (search honesty badge `semantic`/`lexical` per v1, chat context shape, gold-set/evidence obligations) and owner approval before code.
- [ ] **Step 2:** Implement per that addendum as its own seam(s) with their E2E legs; flip nothing in the INDEX row beyond staying `live`.

---

## Self-review notes

Spec coverage: goals → Task 2 seam; D2 global surface → Task 1 draft + Task 2 rail door/route; D3(a) default → Task 2 Step 2 (no FK columns; (b) branch named); D4 inventory → Task 1 Step 3 + Task 2 Step 11; D5(a) lexical find → Task 2 repository/interface + Step 1 tests; errors/scoping/generated/i18n constraints → Global Constraints + Task 2 Steps 3-5, 9; risks → Review Focus 1-5 each pinned by a named test above. Size: two implementation tasks (+1 conditional) — proportionate to the spec, mostly signatures and test names, no transcribed bodies.