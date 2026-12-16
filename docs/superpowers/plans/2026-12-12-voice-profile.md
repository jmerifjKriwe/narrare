# Voice Profile (Phase 2.3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the shared voice-profile shape of contract 2.3 — one kernel table for author and character subjects, a character endpoint + dossier cards replacing the disabled profile areas (#915), and an author endpoint + settings section with user-wide default and per-novel override.

**Architecture:** `VoiceProfile` is a kernel contract (`app/kernel/contracts/voice_profile.py`, `UserOwned`), following the `Entity`/`User`/`Novel` precedent of cross-capability rows in kernel. Knowledge owns the character subject (dossier), settings owns the author subject; neither imports the other. Manual editing only — AI derivation is Phase 3 (spec decision D8).

**Tech Stack:** Python 3.14 · FastAPI · SQLAlchemy async · PostgreSQL (Alembic, ADR-103) · React + TanStack Router · Vitest · pytest + Playwright E2E · i18n catalogs `de/en/fr`

**Spec:** `docs/superpowers/specs/2026-12-12-voice-profile-design.md` (decisions D1–D9 govern; if this plan and the spec disagree, the spec wins and the plan is corrected)

## Global Constraints

- Lane A (`AGENTS.md`): one implementer + one reviewer per task, whole-branch review at the end, E2E leg lands with its surface — never as a cleanup task. Push after every green task group.
  UI tasks are implemented by the UI Agent and reviewed by the Reviewer
  (`AGENTS.md` standing roles).
- The nine rules (`docs/_shared/CONSTRAINTS.md`) apply verbatim; the spec §3 table maps each rule to this contract. In particular: `user_id` on the row via `UserOwned` (`app/kernel/db/base.py:31-41`), access via `ScopedRepository` (`base.py:44-69`); `shape_version` NOT NULL (`voice-profile/1`; the row-shape id, never the
  run's schema fingerprint — spec §3 rule 7); new strings in **all three** catalogs (`de`, `en`, `fr`) on both sides.
- Stitch is the sole design authority; archived HTML is never hand-edited. Owner checkpoint in Stitch before export of any new/corrected screen.
- Generated files (`web/lib/generated/*`, typed client) are never hand-edited; run `just generate` and keep `just check` green.
- Naming: `voice` qualifier everywhere (`voice_profiles`, `VoiceProfile`) — never collide with the Markdown content profiles (`entity-dossier/1`, spec §4.4).
- `Novel.author` (byline, `app/kernel/contracts/novel.py:47`) and `User.author_name` (`app/kernel/contracts/user.py:26-28`) are not written by any task here.
- Conventional commits; `feat` carries a one-line `User-visible:`; agent commits end with trailer `Assisted-by: OpenCode (<implementer model>)` via `git commit --trailer`. Nothing committed before its task review is green; `--no-verify` and force push are forbidden.
- Gates count only when output is read: `just test-file <path>` (inner loop), `just test-e2e-file <path>` (one leg), `just check` (fast), `just verify` (touched suites) at branch end.

## Review Focus

1. Author scope resolution picks the wrong row — user-wide default shown where a per-novel override exists, or one book's voice leaking into another (spec A1/R4). Pinned by Task 3 E2E precedence assertions.
2. Character profile read/written against an entity of another novel or without `user_id` scoping (rule 4). Pinned by Task 2 repository/service tests with a second novel's entity.
3. Subject-kind bypass: `want/need/lie` accepted on an author row, or `narrative_person/tense/pov_habits/narrator_distance` on a character row (spec §5.2, risk R3). Pinned by negative API tests in Tasks 2 and 3.
4. Invented starter content: a profile form pre-filled with example catchphrases/quotes presented as the subject's own voice (spec G5/A7). Pinned by E2E empty-state assertions in both tasks.
5. Docs drift at landing: gap-ledger rows 2–3 (`2026-11-19-knowledge.md:49-50`), `INDEX.md:96-97` still `designed`, or the old gap assertions deleted without replacement. Pinned by Task 2's ledger/index steps and reviewer checklist.

---

### Task 1: Stitch round — dossier profile cards confirmed, settings voice section drafted

**Files:**
- Stitch project (screen names/ids only from generation responses; never hand-edit archived HTML): the knowledge dossier screen family (`docs/design/stitch/screens/knowledge/`, authority `dossiers-2` per gap-ledger header) and the settings screen `docs/design/stitch/screens/shell/settings-allgemein-2.html`
  (`docs/design/stitch/README.md:192`; settings ledger `docs/design/stitch/gaps/2026-11-21-settings.md`).
- Archive on owner export: corrected dossier screen(s) at their existing archive names; the settings screen superseding `settings-allgemein-2` at the same file name (Step 4 updates the README row and ledger Authority line).

**Interfaces:**
- Consumes: spec §5 field list (shared core, psych block, author narrative extension, A1 scope label "this book" vs "atelier default").
- Produces: approved geometry + copy for Task 2's dossier cards and Task 3's settings section. The dossier cards already exist in the W5 draft — Task 1 confirms they can carry the typed fields (two text areas + list fields) and records a corrected draft only if they cannot. Also confirm the non-character dossier face with **no** profile cards (spec D9): if the authority draws the cards for all types, the corrected draft removes them from non-character faces.

- [ ] **Step 1:** Audit the W5 dossier draft (`dossiers-2` faces) against spec §5.1–5.2 fields. If the two drawn cards carry the fields without geometry change, record "draft stands" in the commit body; else generate the corrected screen (both faces, light authoritative).
- [ ] **Step 2:** Generate the settings voice section draft: author form (shared core + narrative extension) with the scope switch from spec A2 — a novel picker (“atelier default” / a book by title) addressing the per-novel override. `/settings` is not novel-scoped, so the picker is part of the draft; the book-settings face is unchanged.
- [ ] **Step 3 (HARD GATE):** Owner checkpoint in Stitch. Stop and report with screen identification; no export and no UI code before approval.
- [ ] **Step 4:** After approval, owner exports; archive the screens at stable names. A changed settings draft supersedes `settings-allgemein-2` at the same file name — update the `docs/design/stitch/README.md` table row (`:192`) and the settings ledger's Authority line in the same commit. Run `just check` and read the output.
- [ ] **Step 5:** Commit archive + `docs/superpowers/specs/2026-12-12-voice-profile-design.md` + this plan: `chore(docs): draft voice profile surfaces for contract 2.3` with trailer. (This commit lands with the planning branch if Tasks 2–3 have not started; otherwise it is the first implementation commit.)

### Task 2: Character seam — kernel shape, knowledge endpoint, dossier cards, E2E leg

**Files:**
- Create: `app/kernel/contracts/voice_profile.py` — `VoiceProfile(UserOwned)`, table `voice_profiles`, fields exactly as spec §5.1/5.2/5.4 (`subject_kind`, `entity_id`, `novel_id`, core fields, `want/need/lie`, author-extension columns present but unused by this task, provenance block, `shape_version` default `voice-profile/1`); `CORE_FIELDS`/`CHARACTER_FIELDS`/`AUTHOR_FIELDS` + `validate_subject_fields(...)` + `VoiceProfileRepository(ScopedRepository[VoiceProfile])` in the same module (spec §5.2; precedent `PromptTemplateRepository`, `app/kernel/prompts/models.py:79`); character `UNIQUE(entity_id)`.
- Modify: `app/kernel/contracts/models.py` — import `VoiceProfile` into the aggregator and add it to `__all__`. `register_models()` (now `app/kernel/db/revisions.py:144-179`, re-exported via `migrate.py:34-49,72`) imports the contracts aggregator (`revisions.py:163-170`); a model nobody imports there never reaches schema comparison.
- Create: `app/kernel/db/migrations/versions/<rev>_voice_profiles.py` — one Alembic revision, `down_revision` = current single head (`bed4cdecd2b1` at the 2026-12-14 refresh; re-check with `alembic heads` at execution), partial unique indexes for author scope included now, with the load-bearing subject predicate verbatim — `postgresql_where=text("subject_kind = 'author' AND novel_id IS NOT NULL")` and `… AND novel_id IS NULL` (spec §5.4, review B1) — so Task 3 needs no second migration.
- Modify: `app/capabilities/knowledge/schemas.py` (near `EntityRead/EntityUpdate`, `:315-344`) — `VoiceProfileRead`, `VoiceProfileUpdate` with the exact field names of spec §5.1–5.2.
- Modify: `app/capabilities/knowledge/entities_routes.py` (entity routes; `router.py:11-22` is now a facade mounting per-resource routers — add a mount there only if a new routes module is chosen), `service.py` — `GET`/`PATCH /api/knowledge/entities/{entity_id}/voice-profile`; PATCH upserts the character row (404 on GET when none, UI renders the blank form); narrative-extension fields rejected for character subjects (400, spec §5.2). Service uses the kernel `VoiceProfileRepository` + `validate_subject_fields` (spec §5.2) and refuses non-character entities (400, D9).
- Create: `app/capabilities/knowledge/web/VoiceProfileCard.tsx` — replaces the two gap blocks at `DossiersPage.tsx:358-373` (`dossier-psych-gap`, `dossier-linguistic-gap` testids retire); mounted inside `EntityDossier` at the same position.
- Modify: `app/capabilities/knowledge/web/i18n/{de,en,fr}.json` — field labels for core + psych fields; reuse `knowledge.dossiers.psychProfile`/`linguisticProfile` headings.
- Test: create `app/capabilities/knowledge/tests/test_voice_profile.py`; extend `app/capabilities/knowledge/web/DossiersPage.test.tsx` (exists) with the `VoiceProfileCard` blank-form case.
- Modify E2E leg: `app/capabilities/knowledge/e2e/test_dossiers_e2e.py` — replace gap assertions (`:163-173`) with: type Want/Need/Lie + one catchphrase, save, reload, values persist; blank profile shows empty fields, no example content.
- Modify docs at landing: `docs/design/stitch/gaps/2026-11-19-knowledge.md` rows 2–3 → resolved (production commit hash); `docs/features/INDEX.md:96-97` → `live`.

**Interfaces:**
- Consumes: Task 1 approved dossier geometry; kernel `ScopedRepository` (`app/kernel/db/base.py:44-69`).
- Produces (Task 3 relies on these names verbatim): model `VoiceProfile` with fields `id, user_id, subject_kind, entity_id, novel_id, diction, syntax_habits, rhythm_cadence, speech_habits, address_forms, catchphrases, taboo_words, example_lines, want, need, lie, narrative_person, tense, pov_habits, narrator_distance, origin, prompt_key, prompt_version, shape_version, evidence_span_ids, analysis_run_id, created_at, updated_at`, plus kernel `VoiceProfileRepository`, `validate_subject_fields` and the three `*_FIELDS` constants (spec §5.2); endpoint `GET/PATCH /api/knowledge/entities/{entity_id}/voice-profile`.
- [ ] **Step 1: Write the failing backend test** — `test_voice_profile.py`: PATCH creates the row with `origin="user"`, `shape_version="voice-profile/1"`, `novel_id` copied from the entity; GET after PATCH returns the values; PATCH with `narrative_person` on a character subject → 400; PATCH on a non-character entity → 400 (D9); a PATCH body carrying `origin` does not change it (meta read-only, spec §5.4); **two character profiles in one novel both save** (B1 predicate regression); entity of a second novel under the same user does not cross-read.
- [ ] **Step 2: Run it, confirm failure.** `just test-file app/capabilities/knowledge/tests/test_voice_profile.py` — expected: FAIL (route/model absent).
- [ ] **Step 3: Implement** kernel model + migration + schemas + repository/service/router per Files above. Then `just generate` if the typed client changed; never hand-edit generated files.
- [ ] **Step 4: Run backend tests green.** Same `just test-file` command — expected: PASS. Also run the neighbouring knowledge entity tests (`just test-file` on the entity test module nearest `schemas.py:315-344`) to prove no regression.
- [ ] **Step 5: Write the failing web/E2E assertions first** — web test on a character dossier: blank form renders empty fields with the two profile headings, no gap testids. E2E: replace `:163-173` assertions — edit a character dossier (seed/select `type="character"`; the current gap test selects the location “Kavic, Ort” at `:150`, whose dossier must instead assert the profile cards are **absent**, D9): type Want/Need/Lie + one catchphrase, save, reload, persisted.
- [ ] **Step 6: Implement UI** — `VoiceProfileCard.tsx` (dossier cards only for `type == 'character'`, D9), swap into `DossiersPage.tsx:358-373`, i18n keys in all three catalogs. Run `CI=true pnpm --dir web exec vitest run ../app/capabilities/knowledge/web` and `just test-e2e-file app/capabilities/knowledge/e2e/test_dossiers_e2e.py` — expected: PASS; the existing dark-face axe test (`:253`) stays green.
- [ ] **Step 7: Docs + ledger** — gap rows 2–3 resolved (row text amended: the side table satisfies #915's explicit “or a side table” allowance), `INDEX.md:96-97` → `live` (same commit as the seam).
- [ ] **Step 8: Task review, then commit.** `git add` the seam's files; conventional commit `feat(knowledge): editable voice profiles on the dossier` with one-line `User-visible:` and trailer. Push. #915 closes from this commit (`Closes #915` in body — verify the commit actually carries the close condition: fields on a side table, served, rendered from real rows).

### Task 3: Author seam — settings endpoint, scope resolution, settings form, E2E leg

**Files:**
- Modify: `app/capabilities/settings/settings_schemas.py` (definitions `SettingsRead` `:31`, `SettingsUpdate` `:122`; `schemas.py:70-83,138,141` is now an aggregator re-export — touch it only if the new schemas need re-exporting) — `AuthorVoiceProfileRead`, `AuthorVoiceProfileUpdate`, field names identical to Task 2's Produces list (editable fields only — provenance/meta excluded, spec §5.4). Settings has no `repository.py` and creates none: the service uses Task 2's kernel `VoiceProfileRepository` + `validate_subject_fields`.
- Modify: `app/capabilities/settings/settings_routes.py` (`/api/settings` handlers; `router.py:35-54` is now a facade mounting per-resource routers — add a mount there only if a new module is chosen), `service.py` (near the atelier read/write at `service.py:53-68`) — `GET`/`PATCH /api/settings/voice-profile?novel_id={uuid|absent}`; resolution: per-novel row wins, else user-wide row, else 404; `want/need/lie` rejected for author subjects (400); PATCH writes the scope addressed by `novel_id` (absent = user-wide default); `origin`/`shape_version` set exactly as in Task 2 (meta read-only in PATCH). Resolution logic lives in the service and is unit-tested directly.
- Create: `app/capabilities/settings/web/AuthorVoiceProfileForm.tsx` — section inside the existing settings profile area (`profileForm.tsx:48-53` neighbourhood, page wiring `SettingsPage.tsx:16,308` pattern), geometry per Task 1 draft; scope switch with novel picker (“atelier default” / a book by title) addresses the scope being edited (spec A2); a third independent dirty form beside the profile and atelier forms (own save/discard).
- Modify: `app/capabilities/settings/web/i18n/{de,en,fr}.json` — section heading, field labels (reuse core wording from Task 2 where the catalogs allow), scope labels.
- Test: create `app/capabilities/settings/tests/test_author_voice_profile.py` (resolution precedence, default-vs-override writes, psych-field rejection, `user_id` scoping).
- Create E2E leg: `app/capabilities/settings/e2e/test_author_voice_profile_e2e.py` — save at user-wide scope, reload persists; set per-novel override, reload with that novel shows override, other novel shows default; seed the novel's `author` byline and assert byte-identical after a profile save (spec A5); `assert_accessible` on the voice section (settings E2E convention throughout `test_settings_e2e.py`) plus focus/overflow sanity per the UI review stack.
- Modify docs at landing: `docs/features/INDEX.md:141` stays `idea` (analysis is Phase 3) — add no state change; the settings surface is recorded in the commit body only.

**Interfaces:**
- Consumes: Task 2's `VoiceProfile` model, migration (author partial indexes already in place), and exact field names.
- Produces: `GET/PATCH /api/settings/voice-profile?novel_id=…` for the Phase 3 analysis consumers; resolution rule documented in the service docstring.

- [ ] **Step 1: Write the failing backend test** — `test_author_voice_profile.py`: default-row PATCH → GET without `novel_id` returns it; per-novel PATCH → GET with that `novel_id` returns the override, GET with another novel returns the default; `want` in an author PATCH → 400; second user (fixture) cannot read/write; a PATCH body carrying `origin`/`prompt_version` changes neither (meta read-only).
- [ ] **Step 2: Run it, confirm failure.** `just test-file app/capabilities/settings/tests/test_author_voice_profile.py` — expected: FAIL.
- [ ] **Step 3: Implement** schemas/service/router + `just generate` if the client changed.
- [ ] **Step 4: Run backend tests green** — same command, PASS; plus the existing settings schema/service tests nearest `settings_schemas.py:31,122`.
- [ ] **Step 5: Write the failing E2E leg** — `test_author_voice_profile_e2e.py` per Files above (incl. byline-untouched assertion).
- [ ] **Step 6: Implement UI** — `AuthorVoiceProfileForm.tsx`, wiring, i18n ×3. Run `CI=true pnpm --dir web exec vitest run ../app/capabilities/settings/web` — expected: PASS. Then `just test-e2e-file app/capabilities/settings/e2e/test_author_voice_profile_e2e.py` — expected: PASS incl. a11y.
- [ ] **Step 7: Task review, then commit.** Conventional commit `feat(settings): author voice profile with per-book override`, one-line `User-visible:`, trailer. Push.

## Branch gates (after Task 3)

- [ ] `just check` — read the output (includes i18n key parity, generated-file freshness, token rules).
- [ ] `just verify` over the touched suites (knowledge, settings) — read the output; the two E2E legs above included.
- [ ] Whole-branch review by a fresh reviewer against spec §3 (nine rules), D1–D9 outcomes, and the Review Focus list; findings fixed before merge. This plan creates no PR by itself — landing follows the owner's per-contract release.