# Voice Profile (Phase 2, contract 2.3) — one profile shape for an author and for a character

> **Status:** Approved by the owner 2026-12-15 (decisions D1–D9 as
> recommended; Stitch checkpoints (a) settings screen and (b) dossier
> draft-stands confirmed) — Lane A implementation in progress per plan.
> **Date:** 2026-12-12
> **Refreshed:** 2026-12-14 against main `7ead032a2` (merge `54ee11056` on
> this branch); citations updated to the moved lines, decisions D1–D9 unchanged.
> **Contract:** `ROADMAP.md:124` — "Voice profile | One profile shape for an
> author and for a character | Author voice, character voice, drift, voice
> check". Phase 2 exit (`ROADMAP.md:133-134`): every later family is built
> as a variant of a contract, not as a new subsystem.
> **Lane:** A — new schema, new endpoints, new user-visible surfaces
> (`AGENTS.md`, Lane A). One implementer and one reviewer per task, one
> whole-branch review, a new/extended E2E leg per seam.
> **Implementation plan:** `docs/superpowers/plans/2026-12-12-voice-profile.md`
> **Not this document:** the 2026-12-02 "content profiles" design
> (`2026-12-02-scene-and-entity-content-profiles-design.md`) defines named
> *text* profiles (`scene-prose`, `entity-dossier/1`) for Markdown
> enforcement. Same word, different contract; §4.4 keeps them apart.

---

## 1. Intent and why

Phase 2 exists because "eleven analysis reports must not become eleven
schemas" (`ROADMAP.md:117-118`). Voice is the clearest case: four later
features each want "how does X write/speak", and each would otherwise invent
its own profile:

- Author voice (ANAL-007, `docs/features/INDEX.md:141`, `idea`, Phase 3)
- Character voice (ANAL-008, `INDEX.md:142`, `idea`, Phase 3)
- Voice drift (ANAL-009, `INDEX.md:143`, `idea`, Phase 3)
- Voice check (WRITE-010, `INDEX.md:76`, `idea`, Phase 3) — dialogue checked
  against a character's voice profile

Contract 2.3 is the shape those four share, decided once: one profile table,
one field set with a subject-specific extension, one provenance block. It
builds storage, endpoints and the two editing surfaces (dossier card,
settings section). It does **not** build AI derivation of profiles — that is
Phase 3 analysis work (§2, decision D8).

The character side is already promised to the user: the dossier draft draws
a psychological-profile card and a linguistic-profile card, both shipped as
honest disabled areas with the note "Kommt mit einer späteren Welle"
(gap ledger rows 2–3, `docs/design/stitch/gaps/2026-11-19-knowledge.md:49-50`;
open issue #915). The author side has no such draft and no fields at all
(§4.2). 2.3 closes both gaps with one shape instead of closing the character
gap now and re-deciding the author shape in Phase 3.

## 2. Goals, non-goals, anti-goals

### Goals

- G1 — One `voice_profiles` row shape serves an author subject and a
  character subject; the shared linguistic core is identical for both.
- G2 — The dossier's two disabled profile areas become real, editable fields
  (Want/Need/Lie; how the character speaks) served by the API and rendered
  from real rows — the close condition of #915.
- G3 — The author gets the same core plus an author-only narrative extension
  and a scope rule (user-wide default, optional per-book override).
- G4 — Every profile statement carries its origin, at row granularity.
  User-typed statements record `origin=user`; the schema reserves the
  metadata an AI-derived statement needs later (prompt key/version,
  evidence-span references, analysis-run reference) so Phase 3 adds no
  migration *for row-level provenance*. Consequence, stated plainly: a
  manual edit of a derived row records the row as `origin=user` —
  per-field provenance would be an additive later change (decision D5).
- G5 — Empty means empty: no profile row renders as an honest editable
  blank, never as invented example content.

### Non-goals

- No AI extraction of a profile from manuscript text (ANAL-007/008 are
  Phase 3 analyses, each through its own merit gate).
- No drift computation (ANAL-009) and no voice check against dialogue
  (WRITE-010) — both consume this shape later.
- No profile revision history/snapshots in 2.3 (decision D6).
- No series-level profile scope (contract 2.6 may add it additively).
- No change to `Novel.author` (export byline) or `User.author_name`
  (identity label) — distinct concepts that must not silently merge (§5.3).

### Anti-goals

- Eleven schemas: no per-feature profile table or per-subject field fork
  that a consumer must special-case.
- The author as a canon entity: no pseudo-entity in the lore graph or
  dossiers (approach C, §6).
- One opaque voice score: deterministic and LLM readings stay separated but
  versioned together, never pressed into one number (v2 spec §3,
  `2026-10-21-narrare-v2-architecture-design.md:487-489`).
- A prompt paste-bin: unversioned free text on every field with no
  provenance, which drift and voice check could not compare or cite.
- AI silently rewriting a profile: any later AI-proposed change starts as a
  proposal with evidence (rules 6–7, §3), never as a direct write.

## 3. Constraints — the nine standing rules applied

Source: `docs/_shared/CONSTRAINTS.md` (nine rules). Each rule's consequence
for this contract:

| # | Rule | Consequence for 2.3 |
|---|---|---|
| 1 | One capability = one folder; no capability imports another; shared domain in `app/kernel/` | The profile table is a kernel contract (precedent: `Entity`, `User`, `Novel` live in `app/kernel/contracts/`, written by several capabilities). Endpoints live in the owning capability: knowledge for the character subject, settings for the author subject. Neither imports the other. |
| 2 | Done only with a green E2E through real UI + backend + DB; only LLM/embedding fakes at the boundary | Manual profile editing needs no provider. The dossier leg (existing `test_dossiers_e2e.py`) and a new settings leg prove save/reload/scope through the browser. |
| 3 | No side effect beyond the request's own transaction | Saving a profile is its own transaction. No derivation job is started from the request; later derivation rides the jobs lane (v2 spec §9, decision D10 there), not
  this contract. |
| 4 | Every user-owned row carries `user_id`; access through the scoped repository | `voice_profiles` is `UserOwned` (`app/kernel/db/base.py:31-41`) and reads/writes go through `ScopedRepository` (`base.py:44-69`). |
| 5 | English code/docs; user-visible text in every catalog (`de`, `en`, `fr` per `i18n/registry/locales.json:2`), sorted, same keys, missing key = build error | New labels land in knowledge **and** settings catalogs, all three languages. Existing keys `knowledge.dossiers.psychProfile` / `linguisticProfile` / `laterWaveNote` (`app/capabilities/knowledge/web/i18n/{de,en,fr}.json:148-149,159`) are reused where they fit. |
| 6 | Newly accepted statements need evidence or an explicit user origin | In 2.3 every statement is user-typed: `origin=user` is that explicit user origin, recorded on the row. The nullable evidence/run columns are the reserved path for AI-accepted statements later; they are never populated by silent writes. |
| 7 | Prompt and schema version are mandatory metadata for new analyses | `shape_version` (`voice-profile/1`) is `NOT NULL` from day one — the
  row-shape id, deliberately not named `schema_version`: that name is rule
  7's response-schema fingerprint, recorded on the run
  (`AnalysisRun.schema_version`); the two values are never copied into
  each other. `prompt_key`/`prompt_version` stay nullable until an
  analysis produces profile statements — then both are mandatory on that
  path (fingerprint machinery: `app/kernel/prompts/fingerprint.py:154-183`;
  run shape: `app/capabilities/knowledge/models.py:114-127`). |
| 8 | A model/method change needs a versioned gold set | 2.3 introduces no model and no method (manual scope), so no gold set is owed here. Phase 3 derivation/drift/check each owe one before adoption. |
| 9 | Quality is measured before adoption | 2.3 adopts no AI quality claim. The merit-gate order (deterministic readability → coreference → LLM analyses incl. voice/drift, each through its own gate, v2 spec `2026-10-21…:475-479`) governs the Phase 3 consumers, not the storage shape. |

Governance budget (spec §8, `CONSTRAINTS.md` closing section): no new rule,
registry, check script or mandatory document is proposed by this contract.

## 4. IST state (verified 2026-12-12 at branch base `f7fb302ec`; citations refreshed 2026-12-14 against main `7ead032a2`, see banner)

### 4.1 Character side — designed, drawn, deliberately absent in code

- No profile fields exist. `Entity` (`app/kernel/contracts/knowledge.py:47-93`)
  carries `id, novel_id, name, type, content, aliases, tags, search_text`
  and `user_id` via `UserOwned` (`app/kernel/db/base.py:31-41`); "character"
  is only the `type="character"` value of `ENTITY_TYPES`
  (`knowledge.py:21-34`). There is no Character table or class.
- API schemas mirror the absence: `EntityRead/EntityUpdate`
  (`app/capabilities/knowledge/schemas.py:315-344`), `EntityCreate` (`:377-391`).
- UI: `DossiersPage.tsx:358-373` renders `dossier-psych-gap` and
  `dossier-linguistic-gap` as `aria-disabled` dashed areas with the
  `laterWaveNote` text; only the headings are real.
- E2E pins the gap: `test_dossiers_e2e.py:163-173` asserts both areas are
  disabled, carry the later-wave note and contain no button.
- Inventory: Psychological profile and Linguistic profile (`INDEX.md:96-97`),
  state `designed`, Phase 2. Gap ledger rows 2–3
  (`2026-11-19-knowledge.md:49-50`) name the trigger "profile fields on the
  model, served by the API" under issue #915 (OPEN, verified:
  "The dossier's profile areas (Want/Need/Lie, dialogue patterns) wait for
  entity model fields"; closes when fields exist on the entity model *or a
  side table*, served and rendered from real rows).

### 4.2 Author side — identity and inheritance only, no voice anywhere

- No author entity or table. The `users` row carries `author_name` (a label,
  explicitly distinct from the per-book byline, `app/kernel/contracts/user.py:26-28`),
  `daily_goal_words`, the four atelier wizard defaults
  (`author_typology, dramatic_form, ai_role, canon_strictness`,
  `user.py:36-39`) and identity prefs (`locale, theme, ai_disabled`).
- The settings "Autoren-Profil" (`app/capabilities/settings/web/profileForm.tsx:48-53`)
  edits only `author_name + daily_goal_words`.
- `Novel.author` (`app/kernel/contracts/novel.py:47`) is the export running
  head — a byline string, not a profile.
- None of these fields describes how the author writes. The atelier four are
  workflow/inheritance answers (§5.3, A5), copied user → novel at creation
  (`2026-12-01-atelier-settings-inheritance-design.md:48-57`, D1 storage + D2 copy).
- Inventory: Author voice (ANAL-007, `INDEX.md:141`) is `idea`, Phase 3 —
  deliberately later than the character rows. 2.3 pulls the *shape*
  decision forward, not the analysis feature.

### 4.3 Precursors that already exist (and their exact limits)

- **Evidence/run foundation is built**, not just designed: `AnalysisRun`
  and `RunSource` (`app/capabilities/knowledge/models.py:93-155`) record
  prompt key/fingerprint, schema version, provider/model/config hash and a
  written-once `outcome`; `knowledge/evidence.py:186-235` starts a run,
  `:250-259` closes it. Migrations `9d3b71c4ae52_…evidence_run_foundation`
  (2026-12-03) and `a2a1bab7a298_add_evidence_spans` (2026-12-04) are in
  `app/kernel/db/migrations/versions/` (single head `bed4cdecd2b1…`, 2026-12-12; 35 revisions at refresh).
  But `AnalysisRun` serves only the consistency check today
  (`knowledge/consistency.py:263,385 (jobs.py is now a facade)`); extraction explicitly has no run
  (`2026-12-01-evidence-run-foundation-design.md:1110-1112`).
- **Phase 2.1 (uniform run) and 2.2 (proposal/diff) are roadmap lines only**
  (`ROADMAP.md:122-123`): no generic run abstraction and no hunk/diff model
  exist in `app/`, `docs/superpowers/specs/` or `plans/` (verified by
  search). Narrower proposals exist (`chat` entity-interview `Proposal`,
  `app/capabilities/chat/schemas.py:224-242,275,314`; `EntitySuggestion`,
  `contracts/knowledge.py:132-156`) but are not the generic contract.
- **Prompt registry** exists (`app/kernel/prompts/registry.py:109,162`;
  overrides `models.py:34-76,107-140`, replaced in place, no history) with
  fingerprinting (`fingerprint.py:154-183`).
- **Capability shape**: knowledge and writing each carry
  `capability.yaml, router.py, service.py, repository.py, schemas.py,
  models.py, prompts.py, tests/, e2e/, web/`; knowledge `models.py`
  holds only the evidence/run foundation tables (`SourceVersion:49`, `AnalysisRun:93`, `EvidenceSpan:158`) while `Entity` sits in kernel
  contracts — the precedent §6 relies on. Dossier ownership: knowledge
  router facade (`app/capabilities/knowledge/router.py:11-22` mounts per-resource routers; entity CRUD in `entities_routes.py:26-89`), UI route
  `app/capabilities/knowledge/web/routes.tsx:96-107,137`.
- **Migrations**: Alembic, human-reviewed revisions applied on startup
  (ADR-103, `docs/architecture/decisions/ADR-103-schema-migrations.md:57-62,105-106`;
  pointer `CONSTRAINTS.md:86`); naming `<12-hex-revision>_<snake_slug>.py`,
  model + migration land in one commit.

### 4.4 Naming collision to avoid

"Content profiles" (2026-12-02) are Markdown allowlists on canonical text —
no new column/table, extensions explicitly not schema migrations
(`…content-profiles-design.md:56-64,241-255`). Voice profiles are the
opposite: new rows describing a *speaker/writer*. The implementation must
not reuse the `entity-dossier/1` profile id or the word "profile" for
anything else in schemas or i18n keys without the `voice` qualifier.

## 5. The shared shape (proposal, decision-gated in §7)

One kernel table `voice_profiles` (`app/kernel/contracts/voice_profile.py`,
class `VoiceProfile(UserOwned)`), one row per subject+scope:

### 5.1 Shared linguistic core (both subjects, all nullable)

| Field | Type | Meaning (character wording / author wording in UI) |
|---|---|---|
| `diction` | Text | Word choice and register |
| `syntax_habits` | Text | Sentence length/structure habits |
| `rhythm_cadence` | Text | Rhythm, pauses, typical cadence |
| `speech_habits` | Text | Fillers, interruptions, characteristic moves |
| `address_forms` | Text | How others are addressed (titles, names, intimacy) |
| `catchphrases` | JSONB `list[str]` | Repeated phrases |
| `taboo_words` | JSONB `list[str]` | Words this voice avoids |
| `example_lines` | JSONB `list[str]` | Short quoted examples (user-typed in 2.3; evidence-linked later) |

List fields (`catchphrases`, `taboo_words`, `example_lines`) are edited as
one-entry-per-line text; the service normalises on save (trim each line,
drop blanks, drop duplicates keeping the first). The UI shape (textarea
vs chips) is confirmed in plan Task 1's draft audit.

### 5.2 Subject extensions (service-enforced, never cross-writable)

- **Character only** — the drafted psychological block: `want`, `need`,
  `lie` (Text, nullable). Source: `INDEX.md:96`, gap row 2.
- **Author only** — narrative extension: `narrative_person`, `tense`,
  `pov_habits`, `narrator_distance` (Text, nullable). See §5.3 A3 / D7.

Enforcement lives once in kernel, not twice in services:
`voice_profile.py` defines `CORE_FIELDS`, `CHARACTER_FIELDS` (the psych
block) and `AUTHOR_FIELDS` (the narrative block) plus
`validate_subject_fields(subject_kind, fields)` and one
`VoiceProfileRepository(ScopedRepository[VoiceProfile])` (precedent:
`PromptTemplateRepository`, `app/kernel/prompts/models.py:79`); both
capability services call them (rule 1's sanctioned shared domain, since
settings has no repository of its own). "Character" means exactly
`Entity.type == "character"` (D9): the endpoint and the dossier cards
exist only for character entities — never for places or organisations.

### 5.3 What the author side needs beyond the character draft

The character draft (§4.1) supplies the core and the psych block. The author
subject additionally needs:

- **A1 Scope + resolution.** An author profile is not owned by one novel.
  Proposed: a user-wide default row (`novel_id IS NULL`) plus optional
  per-novel override rows, resolved novel-override → user default → none —
  mirroring prompt resolution (global `novel_id=NULL` vs per-novel,
  `app/kernel/prompts/models.py:107-129`) and the atelier user→novel
  inheritance. Characters inherit nothing; their row hangs off the entity.
- **A2 A surface outside the dossier.** The author has no dossier. The
  settings "Autoren-Profil" section (live today, name+goal only) gains the
  voice fields behind a scope switch with a novel picker (“atelier
  default” / a book by title) — decided here, drafted in plan Task 1;
  the book-settings face is unchanged in 2.3 (D2/D7). `/settings` is not
  novel-scoped, so the picker is what addresses an override.
- **A3 A narrative extension instead of psych fields.** Want/Need/Lie is a
  fictional construct; forcing it onto the author would be a lie by schema.
  The author extension (§5.2) covers person/tense/POV/distance habits —
  the narrative equivalents a later voice check reads.
- **A4 Corpus basis (Phase 3 hook, not 2.3 scope).** An author profile can
  later be *derived* from the author's manuscripts, potentially across
  books. The shape reserves provenance (§5.4) for that; which books count
  as corpus is a Phase 3 analysis decision, not a storage decision.
- **A5 Disambiguation from identity fields.** `User.author_name`,
  `Novel.author` and the atelier four stay untouched and unmerged; saving a
  voice profile never writes a byline or an inheritance answer.
- **A6 Single-tenant subject.** One user per instance (ADR-101): the author
  subject *is* the `user_id` row owner. No co-author list in 2.3; a series
  or multi-author need (2.6) would extend `subject_kind` additively.
- **A7 Honest absence at both scopes.** No default and no override ⇒ the UI
  shows the blank editable form with the scope label, never a sample
  profile presented as the author's.

### 5.4 Provenance and meta (every row)

`id`, `user_id` (UserOwned), `subject_kind` (`author`|`character`, check
constraint), `entity_id` FK→entities CASCADE (character only, `NOT NULL`
there), `novel_id` FK→novels CASCADE (character: follows the entity's
current novel, or `NULL` while it belongs to series canon under Contract
2.6; author: `NULL` = user-wide default), `origin`
(`user`|`ai`|`derived`, default `user`), `prompt_key`, `prompt_version`,
`shape_version` (`String(64)`, `NOT NULL`, default `voice-profile/1`; the
row-shape id — never the response-schema fingerprint a run records,
§3 rule 7),
`evidence_span_ids` JSONB `list[str]` default `[]`, `analysis_run_id`
nullable UUID **without FK** (the generic run of 2.1 does not exist yet;
`AnalysisRun.job_id` is the precedent for FK-free run references,
`models.py:93-112`), `created_at`, `updated_at`.

Uniqueness: `UNIQUE(entity_id)` for character rows; two partial unique
indexes for author rows, **both scoped to `subject_kind = 'author'`** —
`UNIQUE(user_id) WHERE subject_kind = 'author' AND novel_id IS NULL` and
`UNIQUE(user_id, novel_id) WHERE subject_kind = 'author' AND novel_id IS NOT NULL`
(`postgresql_where=text("subject_kind = 'author' AND novel_id IS NOT NULL")`
resp. `… IS NULL`). The subject predicate is load-bearing: character rows
copy `novel_id` from their entity, so an unscoped author index would
forbid the second character profile in a novel (review B1). Postgres
treats NULLs as distinct, so one composite unique cannot express the
default row either.

Access and provenance notes: the character row's `novel_id` is
denormalised — written once from the entity at creation, never trusted
for access control (reads scope by `user_id` and the entity), and carries
no CHECK against `entities.novel_id` in 2.3. `origin` ∈ {`user`, `ai`,
`derived`}: user-typed, AI-stated, deterministically derived.
`evidence_span_ids` is a JSONB id list rather than a link table (the
`FindingEvidence` pattern) because the spans' lifecycle is owned by the
evidence foundation and 2.3 writes no spans; ids are validated at write
time by the Phase 3 derivation path, and the quoted text stays readable
in `example_lines` if a span later disappears. Meta fields (`id`,
`user_id`, `subject_kind`, `entity_id`, `novel_id`, `origin`,
`prompt_key`, `prompt_version`, `shape_version`, `evidence_span_ids`,
`analysis_run_id`) are read-only in the API: Update schemas carry
editable fields only, and a user PATCH records `origin=user` (G4/D5).

API contract (both endpoints, folded in from the plan): GET returns the
row or 404 (the UI renders the blank form on 404 — the honest empty of
G5); PATCH upserts for the addressed subject+scope. The character
endpoint refuses entities whose `type != 'character'` (D9).

## 6. Approaches considered

### A. Columns on `entities` + columns on `users`

Add psych/linguistic columns to `Entity`, mirror columns on `User`.
Pros: smallest migration; dossier already reads the entity. Cons: the
"one shape" is duplicated in two schemas that will drift; the author has no
per-novel override home; drift/check consumers read two places with two
conventions; `users` mixes identity, prefs and now prose style.
**Rejected** — it is exactly the eleven-schemas failure at table scale.

### B. One kernel `voice_profiles` table, two thin capability endpoints (recommended)

Kernel contract (§5) + knowledge endpoint for the character subject +
settings endpoint for the author subject, each a thin repository/schema pair
over the shared model — the same pattern by which setup/settings write the
kernel `User` row and writing writes the kernel `Novel` row (§4.3).
Pros: one `shape_version`, one provenance block, one consumer read for
Phase 3; subject/scope expressed once; additive extension (series scope,
new extension fields) without a second table. Cons: two capability schema
pairs must stay field-identical (mitigated by the generated OpenAPI client
and a shared field list in both tasks' Interfaces blocks); a cross-capability
read (future analysis) goes through kernel, which is the sanctioned path.

### C. The author as a pseudo-entity

Create one `type="author"` entity per user and reuse the dossier.
Pros: one surface, zero new endpoints. Cons: the author appears in the lore
graph and cast lists as canon; entity lifecycle (novel-scoped, born through
review) fights a user-scoped subject; cleanup/deletion semantics leak into
knowledge. **Rejected** — canon pollution by construction.

### D. A new `voice` capability owning table + both surfaces

Pros: cleanest ownership on paper. Cons: a whole capability (generator
facts, nav, help, its own E2E suite) for what is a *contract*, and the
dossier card would mount knowledge UI from another capability — against
the shell/generated-tables rule. Phase 3's analysis capability can still be
created later on top of B. **Rejected for 2.3**, revisit if Phase 3 grows a
-standing analysis surface.

**Recommendation: B.** It is the only approach that makes "one shape" true
in the schema rather than in a comment, at the price of disciplined
field-identical schemas in two capabilities.

## 7. Owner decisions

Each decision gates the implementation plan task noted. Recommendations are
the author's; the owner decides at release of this contract.

- **D1 — Where does the shape live?**
  Options: (a) kernel table, knowledge+settings endpoints [B];
  (b) knowledge capability owns table and both endpoints;
  (c) new `voice` capability [D]; (d) columns on Entity+User [A].
  **Recommendation: (a).** Precedent (§4.3) already puts cross-capability
  rows in kernel contracts. *Gates plan Tasks 2–3 file paths.*
- **D2 — Author scope?**
  Options: (a) user-wide default + optional per-novel override, override
  wins [recommended]; (b) user-wide only; (c) per-novel only.
  **Recommendation: (a)** — mirrors prompt resolution and atelier
  inheritance; (c) forces re-typing the same voice per book, (b) cannot
  express a deliberate per-book shift that drift (ANAL-009) must read. The
  editing surface is the settings form's scope switch with novel picker
  (A2), not the book-settings face in 2.3.
- **D3 — Core field typing?**
  Options: (a) typed Text columns + JSONB string lists for catchphrases/
  taboo/example lines [recommended]; (b) one JSONB document per profile;
  (c) free-text fields only.
  **Recommendation: (a).** Phase 3 consumers (drift comparison, voice
  check) need comparable fields; (b) invites eleven incomparable documents,
  (c) loses the list structure the dossier draft draws.
- **D4 — Psychological block placement?**
  Options: (a) `want/need/lie` columns on the shared row, character-only,
  service-enforced [recommended]; (b) separate character-only table;
  (c) JSONB extension bag.
  **Recommendation: (a).** One row per subject stays readable; the
  subject_kind check (§5.4) is a small, testable service rule. (b) splits
  every character read across a join for three fields.
- **D5 — Provenance now or later?**
  Options: (a) reserve origin/prompt/schema/evidence/run columns in 2.3,
  populate only `origin=user` + `shape_version` (the run's schema
  fingerprint stays on the run, §3 rule 7) [recommended];
  (b) add them when Phase 3 extraction lands.
  **Recommendation: (a).** `shape_version` is mandatory from the first row
  (row-shape id, §3 rule 7); adding the rest later is a migration on a live
  table for zero saving. Row-level provenance granularity is accepted
  knowingly (G4).
- **D6 — In-place edits or revision history?**
  Options: (a) in-place update + `updated_at` [recommended];
  (b) append-only profile revisions now.
  **Recommendation: (a).** Drift snapshots are the drift contract's own
  object (per chapter range), not a property of the profile row; (b)
  pre-builds a Phase 3 mechanism nobody reads yet.
- **D7 — Author extension fields?**
  Options: (a) `narrative_person, tense, pov_habits, narrator_distance`
  [recommended]; (b) reuse Want/Need/Lie for the author's persona;
  (c) no author extension beyond the shared core.
  **Recommendation: (a)** minimal set — enough for a later voice check,
  small enough that the settings surface stays a form, not a questionnaire.
- **D8 — AI derivation in 2.3 implementation scope?**
  Options: (a) manual editing only; derivation is Phase 3 (ANAL-007/008)
  through the merit gate, gold set, evidence-run and contract 2.2 when it
  exists [recommended]; (b) a "suggest profile from text" door inside 2.3.
  **Recommendation: (a).** (b) pulls 2.1+2.2+gold-set obligations (rules
  6–9) into a storage contract and delays the dossier promise (#915).
- **D9 — Which entities carry a profile?**
  Options: (a) `type == 'character'` only — endpoint refuses other types,
  dossier cards render only there [recommended]; (b) every entity type
  (today's gap cards render on whatever is selected); (c) character +
  organisation.
  **Recommendation: (a).** Want/Need/Lie and speech habits are speaker
  properties; (b) would ship psychological profiles for places — the gap
  E2E's selected entity (`test_dossiers_e2e.py:150`) is a location.
  Non-character dossiers show no profile cards; plan Task 1 confirms
  that face.

## 8. Touched surfaces (implementation, later)

- **Schema:** new `voice_profiles` table; one Alembic revision (model +
  migration one commit, ADR-103); partial unique indexes (§5.4); no change
  to `entities`, `users`, `novels`.
- **Endpoints:** character — `GET`/`PATCH /api/knowledge/entities/{entity_id}/voice-profile`
  (knowledge router/schemas/service + the kernel repository); GET 404 =
  no row yet, PATCH upserts, meta read-only, non-character refused —
  the API contract of §5.4; author —
  `GET`/`PATCH /api/settings/voice-profile?novel_id={optional}` with the
  resolution rule of A1 in the service.
- **UI:** dossier psych/linguistic gap areas (`DossiersPage.tsx:358-373`)
  become editable profile cards (geometry per corrected Stitch draft —
  the W5 draft already draws both cards; a settings voice section has no
  draft yet, see §9); settings Autoren-Profil section gains the author
  form (`profileForm.tsx` neighbourhood). The settings voice form is a
  third independent dirty form beside the profile and atelier forms
  (W7/atelier pattern: own save, own discard), merged into neither.
  Dossier cards render only for `type == 'character'` dossiers (D9).
- **i18n:** knowledge + settings catalogs × `de/en/fr`; reuse existing
  profile headings where the draft wording fits.
- **E2E legs:** `knowledge/e2e/test_dossiers_e2e.py` gap assertions
  (`:163-173`) replaced by edit-and-persist assertions in the same test;
  new `settings/e2e/test_author_voice_profile_e2e.py` (default save,
  per-novel override, resolution precedence, byline untouched).
- **Docs at landing:** gap ledger rows 2–3 resolved
  (`2026-11-19-knowledge.md:49-50`), `INDEX.md:96-97` state
  `designed → live`, #915 closed from the production commit; `INDEX.md:141`
  stays `idea` (the *analysis* is still Phase 3).

## 9. Dependencies

| Contract / artefact | Relation |
|---|---|
| 2.1 Uniform run (`ROADMAP.md:122`) | **Soft.** Storage needs no run (`analysis_run_id` FK-free, §5.4). Any Phase 3 derivation that *writes* profile statements must record its run — by then 2.1 must exist or the built `AnalysisRun` precursor must be generalised. |
| 2.2 Proposal and diff (`:123`) | **Soft.** Manual edits bypass it. AI-*proposed* profile changes (Phase 3) must arrive as proposals with per-hunk accept; 2.3 must not pre-empt its shape with a private accept flow. |
| 2.4 Versions and comments (`:125`) | **Soft.** `example_lines` are plain user quotes now; evidence spans against immutable scene versions (evidence foundation) become linkable once 2.4 exists. No 2.3 field depends on it. |
| 2.6 Series (`:127`) | **Later additive.** "A series owns canon and voice": a future series-scope row is an additive `subject_kind`/scope extension, explicitly not built now. |
| Evidence/run foundation (built, §4.3) | **Reused later, not consumed now.** Its `AnalysisRun`/`EvidenceSpan` are the Phase 3 write path for profile statements. |
| Stitch drafts | **Hard for the settings surface.** The dossier cards are already drafted (W5 authority, gap ledger header). A settings voice section was drafted and archived 2026-12-15 (plan Task 1, owner checkpoint (a); supersedes `settings-allgemein-2` at the same archive name, no dark face generated yet). |
| Phase 3 unlocks | ANAL-007 author voice, ANAL-008 character voice, ANAL-009 drift, WRITE-010 voice check (`INDEX.md:76,141-143`) — consumers, not blockers. |

## 10. Risks

- **R1 — Author-default uniqueness.** NULL-distinct semantics break a naive
  `UNIQUE(user_id, novel_id)`; mitigated by the two partial indexes (§5.4)
  and an E2E leg that saves default + override side by side.
- **R2 — Two schema pairs drift apart.** Knowledge and settings schemas
  mirror one field list; mitigated by the generated client + identical
  Interfaces blocks in plan Tasks 2–3 + reviewer check per task.
- **R3 — Subject-kind enforcement leaks.** Psych fields writable on an
  author row (or narrative fields on a character row) via crafted PATCH;
  mitigated by service-level rejection + a negative API test per task.
- **R4 — Scope resolution surprises.** A novel silently inheriting the
  user-wide voice where the author expects per-book difference (or the
  reverse); mitigated by an explicit scope label in the UI ("this book" vs
  "atelier default") and resolution-precedence E2E.
- **R5 — Draft geometry mismatch.** Typed fields may not fit the W5 dossier
  draft card; mitigated by plan Task 1 (corrected draft, owner checkpoint)
  before any UI code.
- **R6 — Evidence debt.** `example_lines` typed as plain quotes may be
  mistaken later for evidence; mitigated by naming (`example_lines`, not
  `evidence`) and the FK-free, clearly nullable provenance columns.

## 11. Verification plan (for the later implementation)

Per task (AGENTS.md Verify): the task's own failing test first;
`just test-file <path>`; the capability E2E leg (`just test-e2e-file`);
`just check` (fast gate incl. i18n parity/token checks) with output read;
finally `just verify` over the touched suites (knowledge, settings) and a
whole-branch review. Rules 8–9 gold-set/measurement duties attach to the
Phase 3 derivation tasks, not to these manual-editing tasks (§3).

## 12. Size estimate

**Medium.** One migration + kernel model; two thin endpoint pairs sharing
one field list; two UI forms (dossier cards replacing ~15 lines of gap
markup, one settings section); ~15–20 new i18n keys × 3 languages × 2
catalogs; two E2E legs (one extended, one new). Drivers of variance: the
Stitch round for the settings section (Task 1, owner-gated) and whether D2
lands as (a) — the override read/write path is the only non-trivial service
logic. Comparable to the entity-interview substrate work, habitat knowledge
+ settings instead of chat.