# Phase 2 Contract 2.6 — Series — Design

**Contract line (`ROADMAP.md:127`):** *"A series owns canon and voice; volumes share them."*
**Unlocks:** Series architecture, cross-volume generation and drift (`Wave 3.2`, `Wave 3.8`).
**Phase 2 exit criterion (`ROADMAP.md:133-134`):** Every Phase 3 family can be built as a variant of a contract, not as a new subsystem.
**Lane:** Lane A — schema changes, new API endpoints, new user-reachable route (`/series/$seriesId`) and canon-scoping UI, new E2E legs.
**Tracked enhancement:** Closes `#418` (*Series / cross-novel entities*).
**Baseline verified against:** `f7fb302ec` (2026-12-12; Alembic head then `eaf568b9ffc7`); **refreshed 2026-12-14** against merged `narrare/main` `b478c6d92` (merge commit `727be8d44`; Alembic head now `bed4cdecd2b1`).
**Status:** Planning only — awaits Owner verdict on Open Decisions #1–#5 (especially `ROADMAP.md:235`: *"How deep is a series?"*) before any product code is written.
**Independent review (2026-12-12, fallback takeover, `opencode-go/deepseek-v4.1-flash`):** REQUEST-CHANGES — findings incorporated in this revision: bulk demote/unlink refuse with `409` blockers instead of silently clearing overlays/edges (§7.2–7.3, §9); kernel `get_series` read for cross-capability `404`s (§7.2); suggestion-accept (then `knowledge/service.py:719`, now `knowledge/entities.py:178`) and live-preview (`knowledge/prompts.py:342`) read sites (§7.4); prompt `save`/`fingerprint` series seam (§7.3).
**Refresh (2026-12-14, round 5):** §4 facts re-verified on merged main — no series-shaped landing in 444 commits (kernel contracts, kernel prompts, frontend series state, live-preview read site unchanged); only locations moved (knowledge/writing capability splits), Alembic head `bed4cdecd2b1`, ROADMAP citations +1. Decision #2 sequencing fact unchanged: still zero `VoiceProfile` code on main.

---

## 1. Intent and Why

Narrare currently models `Series` purely as a shelf label (`app/kernel/contracts/series.py:12-39`): a novel can point to a series title and a volume integer, but every entity, relation, consistency run, prompt override, and continuation context remains hermetically sealed inside a single `novel_id`.

For multi-book fiction, that breaks down immediately:
- Characters, locations, factions, and world rules must be duplicated manually across volumes and silently diverge when edited in Book 2.
- Generating prose in Book 2 cannot see shared series canon or earlier volumes without copy-pasting dossiers.
- Running a consistency check on Book 2 cannot catch contradictions against world rules established in Book 1.
- Author/series voice instructions and prompt overrides must be recreated per novel.

Contract 2.6 establishes the single foundational ownership contract so that later feature waves — Wave 3.2 (author/character voice & cross-volume drift) and Wave 3.8 (the full Stitch Series Canvas with multi-book timelines, character evolution matrices, and causal bridges) — plug in as variants of this contract instead of inventing parallel tables or a new subsystem (`ROADMAP.md:133-134`).

**Distinction from `WRITE-011` Volumes (`docs/features/INDEX.md:81` vs `:175`):**
`WRITE-011` represents intra-novel chapter groupings inside one book. Contract 2.6 (`SERIES-001…004`) represents an inter-novel work: multiple `Novel` rows belonging to one `Series` row, sharing canon and voice across books.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
1. **Series lifecycle contract:** Full user-scoped CRUD on `Series` (`GET`, `PATCH`, `DELETE`), explicit `series_id` on `NovelRead` (retiring fragile title-based frontend joins), deterministic volume ordering, and a shelf-adjacent `/series/$seriesId` overview canvas under `writing`.
2. **Two-tier shared canon contract:** A series owns canonical `Entity` rows shared across all member volumes; individual volumes retain volume-local entities and can explicitly shadow a series canon entity via a typed volume overlay (`overrides_entity_id`), resolved through one shared Kernel read repository (`app/kernel/canon.py`).
3. **Explicit canon governance:** Users explicitly promote volume entities to Series Canon, create Series Canon directly, create volume overlays, and demote canon back to a volume with referential conflict protection; AI extraction never silently mutates Series Canon.
4. **Cross-volume generation & consistency wiring:** `writing.continuation` and `knowledge.check-consistency` consume the unified Kernel effective-canon resolver so Book N prose generation and consistency runs automatically see Series Canon + Volume Overlays, recording full `AnalysisRun` / `SourceVersion` / `EvidenceSpan` provenance.
5. **Series voice & prompt inheritance seam:** Series owns a shared prompt-override tier (`novel → series → global → bundled`) and a clean voice-profile binding seam aligned with Contract 2.3 (`Voice profile`), with per-volume opt-out (`Novel.inherit_series_voice`).

### Non-Goals (explicitly deferred to Phase 3 / other Phase 2 contracts)
- **Full Stitch Series Canvas (Wave 3.8):** Multi-book timeline matrix, character evolution matrices across volumes, causal bridge editor, and time-drift visualization (`docs/design/stitch/screens/production/series-architecture.html`). Contract 2.6 ships only the minimal shelf-adjacent series overview canvas required to manage the contract end-to-end.
- **LLM-generated `BandSummary` jobs:** Automatic cross-volume prose summarization is deferred to Wave 3.8 (requires gold-set evaluation under Standing Rules 8–9).
- **Dedicated cross-volume voice/drift analysis jobs (Wave 3.2):** Author/character voice profiling and multi-volume voice-drift scoring require Contract 2.3 (`Voice profile`) + Contract 2.1 (`Uniform run`) + versioned gold sets (Rules 8–9).
- **Entity temporal revision graphs (`#408`) and JSONB attributes (`#409`):** Separate enhancements; orthogonal to two-tier series/volume ownership.
- **Intra-novel `WRITE-011` Volumes:** Separate feature (`docs/features/INDEX.md:81`), untouched here.
- **New top-level nav rail item or new capability folder:** Per `docs/superpowers/specs/2026-11-06-narrare-ui-command-fokus-design.md:174` (P10), series stays shelf-adjacent under `writing` with no rail entry.

### Anti-Goals
- **No twin entity tables (`series_entities`):** Duplicating the entity schema breaks `entity_relations` FKs and forces dual-table union logic into every reader.
- **No silent canon loss on series deletion:** Deleting a series must never silently wipe shared canon or silently mutate another book's entities without explicit user choice.
- **No cross-capability imports:** Neither `writing` nor `knowledge` nor `prompts` may import one another; shared types and read resolvers live strictly in `app/kernel/`.
- **No throwaway voice schema:** Contract 2.6 must not invent a competing voice-profile schema that conflicts with Contract 2.3.

---

## 3. Standing Constraints & Governance Budget

Verified against `docs/_shared/CONSTRAINTS.md:7-106` and `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md` (§3, §4, §8, §9–§14):

| Rule / Constraint | How Contract 2.6 complies |
|---|---|
| **Rule 1 — One capability is one folder; no cross-capability imports; shared domain in `app/kernel/`** (`CONSTRAINTS.md:9-10`, `spec §3:169-176`) | No new capability folder. `Series`, `Novel`, `Entity`, `EntityRelation`, `EntitySuggestion`, `ConsistencyFinding`, and `PromptTemplate` already live in `app/kernel/`. The new read-only `EffectiveCanonRepository` lives in `app/kernel/canon.py` (consumed by ≥ 2 capabilities: `writing` and `knowledge`). Frontend capabilities communicate with backend endpoints solely via `@shell/lib/api/client.ts` (generated OpenAPI client), never via cross-capability TSX/TS imports. |
| **Rule 2 — Done only with green E2E through real UI, real backend, real DB** (`CONSTRAINTS.md:11-20`) | New Playwright E2E legs (`app/capabilities/writing/e2e/test_series_e2e.py` and `app/capabilities/knowledge/e2e/test_series_canon_e2e.py`) prove every user-reachable path against real FastAPI + PostgreSQL; only the configured `fake` LLM provider under `NARRE_ALLOW_FAKE=1` is used for continuation and consistency runs. |
| **Rule 3 — No side effect in request path beyond the request's own transaction** (`CONSTRAINTS.md:21`, `spec §9:422-426`) | All CRUD, promote/demote/override, and prompt-override mutations stay strictly inside their single SQLAlchemy transaction. Consistency checks enqueue into `jobs` (`202 Accepted`) with no in-request LLM call. |
| **Rule 4 — Every user-owned row carries `user_id`; data access via `ScopedRepository`** (`CONSTRAINTS.md:22-23`, `app/kernel/tests/test_user_scoping_rule.py`) | Every new/modified table inherits `UserOwned`; every new/modified query lives inside a `ScopedRepository` subclass (`SeriesRepository`, `EffectiveCanonRepository`, `EntityRepository`, `PromptTemplateRepository`). Zero additions to `ADMITTED_COMPARISONS` in `test_user_scoping_rule.py`. |
| **Rule 5 — English in code/tests/dev docs/issues; user-visible text in all catalogs** (`CONSTRAINTS.md:24-33`, `i18n/registry/locales.json:2`) | All code, tests, migrations, and docs in English. All new UI strings added to sorted flat catalogs for all three registered locales (`de`, `en`, `fr`) with exact key parity against `en`, verified by `just check-generated`. |
| **Rule 6 — Newly accepted statements need evidence or explicit user origin** (`CONSTRAINTS.md:34-35`) | Creating or promoting Series Canon is strictly an explicit user action; AI entity extraction continues to land as volume-scoped `pending` `EntitySuggestion` rows, never auto-promoting to Series Canon. Cross-volume consistency findings attach `EvidenceSpan` via `knowledge/evidence.py`. |
| **Rule 7 — Prompt and schema version are mandatory metadata for new analyses** (`CONSTRAINTS.md:36-37`) | Series-aware consistency runs reuse `AnalysisRun` (`knowledge/models.py:93-132`) and `start_run` (`knowledge/evidence.py:186-235`), recording `prompt_key`, `prompt_version`, `schema_version`, and `model_config_hash`. |
| **Rules 8 & 9 — Model/method change needs versioned gold set; quality measured before adoption** (`CONSTRAINTS.md:38-41`) | Contract 2.6 introduces no new LLM model or new analysis method — it passes Series Canon into existing `writing.continuation` and `knowledge.check-consistency` prompts. Future LLM `BandSummary` or cross-volume drift methods in Wave 3.2/3.8 remain gated by Rules 8–9. |
| **Migrations — ADR-103 forward-only Alembic** (`spec §9:411-420`, `app/kernel/db/tests/test_migrations.py`) | Every schema change ships as model + reviewed Alembic revision under `app/kernel/db/migrations/versions/` in the same commit; `downgrade()` raises `RuntimeError`; verified by `test_migrations.py` including `diff_against_models` and snapshot upgrades. |
| **Governance Budget (`spec §8`, `CONSTRAINTS.md:101-106`)** | Adds **0** new rules, **0** new registries, **0** new check scripts, **0** new hooks, **0** new `capability.yaml` fields, **0** second datastores, **0** global frontend stores. No `NEEDS-APPROVAL` exception required. |

---

## 4. Verified Current State (IST-Stand at `f7fb302ec`, re-verified 2026-12-14 at `b478c6d92`)

### 4.1 Kernel Models & Migrations
- **`app/kernel/contracts/series.py:12-39`:** `Series(UserOwned)` (`__tablename__ = "series"`) has only `id` (UUID PK), `user_id` (FK `users.id` CASCADE, single-column index dropped in favor of leading unique index), `title` (`String(200)`), `created_at` (`DateTime(timezone=True)`), and functional unique index `uq_series_user_id_lower_title` on `(user_id, lower(title))`. No `description`, no `updated_at`, no voice/canon link.
- **`app/kernel/contracts/novel.py:37-82`:** `Novel(UserOwned)` has `series_id: UUID | None` (`FK("series.id", ondelete="SET NULL")`, `:76`) and `series_volume: int | None` (`:79`, no DB uniqueness or range check — validated at `writing/metadata.py:80-87` and cleared when `series_id=None` at `writing/novels.py:157-162`). Wizard/style-adjacent columns are `genre`, `blurb`, `author_typology`, `dramatic_form`, `ai_role`, `canon_strictness` (`:42-57`); there is **no** `ai_rules`, `voice`, or `inherit_series_voice` column.
- **`app/kernel/contracts/knowledge.py:47-227`:** All shared canon/retrieval ORM models ALREADY live in `app/kernel/contracts/`:
  - `Entity` (`entities`, `:47-93`): `novel_id` (`FK("novels.id", ondelete="CASCADE")`, **NOT NULL**, `:62`), `name`, `type` (`ENTITY_TYPES`, `:21-30`), `content`, `aliases` (JSONB), `tags` (JSONB), `search_text` (GIN trigram index `ix_entities_search_text`, `:87-92`), `created_at`, `updated_at`. No `series_id`, no `overrides_entity_id`, no unique constraint.
  - `EntityRelation` (`entity_relations`, `:96-129`): `from_entity_id`, `to_entity_id` (both FK `entities.id` CASCADE), `relation_type`, `note`, unique `uq_entity_relations_edge` on `(user_id, from_entity_id, to_entity_id, relation_type)`. **No `novel_id` column** — scope is derived from its endpoints.
  - `EntitySuggestion` (`entity_suggestions`, `:132-156`): `novel_id` FK CASCADE, `chapter_id` FK CASCADE, `status` (`pending|accepted|discarded`).
  - `ConsistencyFinding` (`consistency_findings`, `:159-183`): `novel_id` FK CASCADE, `summary`, `detail`, `status` (`pending|acknowledged|dismissed`), `run_id` nullable `Uuid` (no FK).
  - `Document` & `Chunk` (`:186-227`): user-wide library corpus (no `novel_id`), searched by `app/kernel/retrieval.py:49-111` (`PassageRepository`) filtered only by `user_id` and `embedding_profile_id`.
- **`app/kernel/db/base.py:31-69`:** `UserOwned` + `ScopedRepository[ModelT]` enforces `user_id` only; `novel_id` scoping is always added in subclass queries.
- **Alembic (`alembic.ini:5`, `app/kernel/db/migrations/versions/`):** Current single head is `bed4cdecd2b1` (`bed4cdecd2b1_merge_scene_passages_and_scene_link_heads.py:23-24`, an empty splice over `85e7c943bc2e_add_scene_passages` + `9f2c7a1b4e60_link_scene_plans_to_written_scenes` — neither touches series/entities/novels/prompts; former head was `eaf568b9ffc7`). Series was created by `5f0abb086f07_novels_carry_series_status_archive.py` and indexed by `25f1cd5a386a_series_titles_are_unique_per_user.py`.

### 4.2 Writing Backend & Frontend
- **`app/capabilities/writing/novels_routes.py:126-158`** (mounted by the slim `router.py` facade): Only `GET /api/writing/series` (`list[SeriesRead]`, `:126-130`) and `POST /api/writing/series` (`SeriesCreate → SeriesRead`, `:134-158`, 201/409/422) exist. **No** `GET /series/{id}`, `PATCH /series/{id}`, or `DELETE /series/{id}`.
- **`app/capabilities/writing/schemas.py:82-83,131-154`:** `NovelRead` exposes `series_title` and `series_volume` — **not `series_id`**. `NovelUpdate` accepts `series_id` and `series_volume`.
- **`app/capabilities/writing/series_repository.py:18-45`:** `SeriesRepository` has `get` (`:21`), `create` (`:24`), `list` (`:31`), `find_by_title` (`:37`); `NovelRepository.series_titles` (`writing/novel_repository.py:34`) resolves titles on read; `NovelRepository.duplicate` (`:140`) copies `series_id` and intentionally resets `series_volume = None`.
- **`app/capabilities/writing/continuation.py:21`** (`ContinuationMixin`; entity read `self.entities.list_for_novel(chapter.novel_id)` at `:93`) **& `prompts.py:335`** (pure builder): `continuation_prompt` allocates budgets via `app/kernel/context.py:29-80` (`immediate_text 60% / referenced_entities 25% / recent_chapters 10% / style_hints 5%`), reads ONLY `self.entities.list_for_novel(chapter.novel_id)` filtered by name/alias occurrence in the scene tail, reads `_continuation_predecessors` from the same novel only, and passes only `novel.genre` + `novel.blurb` into `style_section`. `series_id` and sibling volumes are never read.
- **Frontend (`app/capabilities/writing/web/`):**
  - `BookSettings.tsx` (series calls at `:309`, `:325`) + `bookSettings.ts:68-74`: Links/unlinks a novel to a series, sets volume integer, and creates a new series inline; resolves `seriesId` via `seriesIdForTitle(series, novel.series_title)` because `NovelRead` lacks `series_id`.
  - `ShelfHero.tsx:97-105`: Renders `"{series}, Volume {volume}"` (`i18n/en.json:278`, localized) on the hero novel card only.
  - `ShelfPage.tsx`, `ShelfBookCard.tsx`, `NewBookDialog.tsx`, `routes.tsx`: Zero series support, no series route, no series filter, no series picker on book creation.

### 4.3 Knowledge, Consistency & Evidence Foundation
- **`app/capabilities/knowledge/repository.py:180-198,345,405,478`:** `EntityRepository`, `RelationRepository` (`:304`), `EntitySuggestionRepository`, and `ConsistencyFindingRepository` filter strictly by `novel_id == novel_id`; relation queries join `Entity` endpoints to scope by `novel_id`.
- **`app/capabilities/knowledge/consistency.py:126`** (`jobs.py` is now a slim facade re-exporting it; `KIND_CHECK` at `jobs.py:45`): `check_consistency` (prompt `knowledge.check-consistency`) loads `EntityRepository.list_for_novel(novel_id)` (`consistency.py:203`) and chapters of ONE novel, materializes `SourceVersion` rows, records `AnalysisRun` + `RunSource` + `EvidenceSpan` + `FindingEvidence`, and writes deduplicated `ConsistencyFinding` rows.
- **`app/capabilities/knowledge/models.py:49-212`:** Holds `SourceVersion` (`novel_id NOT NULL`), `AnalysisRun` (`novel_id` nullable, `job_id` unique without FK), `RunSource`, `EvidenceSpan`, `FindingEvidence`. Pure hashing/quote helpers live in `app/kernel/evidence/{hashing,quotes}.py`.
- **`app/capabilities/knowledge/web/routes.tsx:48-137`:** Dock route `knowledge` under `/novels/$novelId` plus standalone pages `/novels/$novelId/knowledge/{graph,dossiers,sources}` — all strictly keyed by `$novelId`.

### 4.4 Voice / Style & Prompts
- **Voice profiles (Contract 2.3): 0 matches in `app/`.** No model, table, column, or schema exists for author or character voice profiles.
- **`app/kernel/prompts/models.py:34-184` & `rendering.py:366-470`:** `PromptTemplate` (`prompt_templates`) implements a 2-tier override chain (`novel_id` exact match → global `novel_id IS NULL` → bundled template in `PromptRegistry`) with partial unique index `uq_prompt_templates_one_global_per_key`. No series tier exists yet.

### 4.5 Stitch Designs & UI Placement
- **`docs/design/stitch/screens/production/series-architecture.html` (+ `-dark.html`, `.webp`):** Existing Stitch authority for Wave 3.8 showing Series Master Bar, Band Navigator, causal bridges, time-drift warnings, and cross-volume change propagation.
- **`docs/superpowers/specs/2026-11-06-narrare-ui-command-fokus-design.md:174` & `2026-11-10-ui-command-fokus-backlog-design.md:137,197-202`:** Locks UI placement to a shelf-adjacent Canvas route under `writing` (P10, no nav rail entry; entered from Shelf Card / Hero / BookSettings) and requires the series data contract before the full Wave 3.8 UI.

---

## 5. Architectural Approaches & Recommendation

### Approach A — Shallow Volume Grouping + Read-Time Sibling Lookup ("Cheap Grouping")
Keep `entities` strictly single-novel (`novel_id NOT NULL`). Extend `Series` with full CRUD + `description`/`updated_at`, add a series tier to `PromptTemplate` (and later bind Contract 2.3 voice), and let cross-volume generation/consistency read sibling novels' `entities` at query time (`series_volume <= current`).

- **Pros:** Minimal migration footprint (~2 columns on `series`, 1 nullable column on `prompt_templates`); zero risk to existing `knowledge` queries; fastest to build (~2 tasks).
- **Cons:** Directly contradicts `ROADMAP.md:127` (*"A series owns canon and voice"*). Editing a recurring character in Book 2 never updates Book 1 or Book 3 — duplicate rows silently diverge. Deleting Book 1 deletes canon for Book 2. Cross-volume relations cannot target a shared entity. Issue `#418` remains unsolved, and Wave 3.8's Series Architecture has no canonical entity anchor.

### Approach B (Recommended) — Two-Tier XOR-Scoped `Entity` + Shared Kernel Canon Resolver + Voice/Prompt Seam
Extend `Series` with full CRUD and shelf-adjacent overview canvas under `writing`, and upgrade the existing Kernel `Entity` table to two-tier ownership:
1. **Single-table XOR ownership on `entities` (`app/kernel/contracts/knowledge.py`):** Make `novel_id` nullable, add nullable `series_id` (`FK("series.id", ondelete="RESTRICT")`), and enforce `ck_entities_exact_owner`: `(novel_id IS NOT NULL AND series_id IS NULL) OR (novel_id IS NULL AND series_id IS NOT NULL)`.
2. **Explicit typed Volume Overlays (`overrides_entity_id`):** Novel-scoped entities may carry `overrides_entity_id` (`FK("entities.id", ondelete="SET NULL")`, checked to exist only when `novel_id IS NOT NULL`, with partial unique index `(novel_id, overrides_entity_id) WHERE overrides_entity_id IS NOT NULL`) so Book 2 can specialize a Series Canon entity (e.g., an injured character or changed faction status) without name-collision hacks or losing canonical identity.
3. **One Kernel read resolver (`app/kernel/canon.py`):** `EffectiveCanonRepository(ScopedRepository[Entity])` resolves `effective_entities_for_novel(novel_id)` as `[non-overridden series canon] ∪ [volume entities]` in one scoped query. Both `writing` (continuation context) and `knowledge` (dossiers, lore graph, extraction dedup, consistency check) consume it — zero cross-capability imports (Rule 1), 100% `ScopedRepository` (Rule 4).
4. **Cross-volume relations without schema duplication:** `EntityRelation` already has no `novel_id`. Relations between two Series Canon entities are automatically series-wide; relations between a volume entity and a Series Canon entity are volume-scoped. A service invariant forbids cross-series or unrelated-novel links.
5. **Voice & prompt inheritance seam:** Add `series_id` tier to `PromptTemplate` (`novel → series → global → bundled`), add `Novel.inherit_series_voice: bool = True`, and bind Contract 2.3's `VoiceProfile` cleanly to `Series` (sequenced via Owner Decision #2 — zero throwaway voice schema).
6. **Minimal shelf-adjacent UI under `writing` + Canon badges in `knowledge`:** `/series/$seriesId` under `writing/web/routes.tsx` (P10, no rail entry) manages series metadata, volumes, safe delete, voice/prompt rules, and displays shared canon summary via OpenAPI client; `DossiersPage` and `LoreGraphPage` show `Series Canon` / `Volume Overlay` badges and Promote / Demote / Override controls.

- **Pros:** Satisfies `ROADMAP.md:127` and Phase 2 Exit Criterion verbatim; closes `#418`; reuses one `entities` and one `entity_relations` table (zero twin-table joins); keeps all shared contracts in `app/kernel/`; zero new capabilities or governance-budget additions; unlocks Wave 3.2 and Wave 3.8 cleanly.
- **Cons:** Moderate migration touching `entities.novel_id` nullability; requires auditing all `knowledge` and `writing` entity queries to pass through `EffectiveCanonRepository` and implementing explicit promote/demote/delete conflict guards.

### Approach C — Dedicated `app/capabilities/series/` Capability + Twin `series_entities` / `series_relations` Tables
Introduce an 8th capability folder `app/capabilities/series/` owning `series_entities`, `series_relations`, `series_voice_profiles`, and `volume_summaries` with its own top-level navigation.

- **Pros:** Leaves existing `entities` table untouched; visually isolates series code.
- **Cons:** Breaks under Rule 1 immediately — `writing` and `knowledge` cannot import `app/capabilities/series/`, so every new table still has to move into `app/kernel/contracts/`. Forces polymorphic/unconstrained relation FKs between `entities` and `series_entities` (or forbids linking a volume entity to a series entity). Duplicates Dossier/Graph/Search/Consistency union logic across two schemas. Violates P10 (`2026-11-06-narrare-ui-command-fokus-design.md:174`, no rail entry) and `spec §11` merit discipline.

### Comparison Matrix

| Criterion | Approach A (Shallow) | Approach B (Two-Tier XOR — Recommended) | Approach C (Dedicated Capability + Twin Tables) |
|---|---|---|---|
| Satisfies `ROADMAP.md:127` (*owns canon and voice*) | Partial (no shared canon ownership) | **Yes — verbatim** | Yes, with severe duplication |
| Satisfies Phase 2 Exit (no new subsystem for 3.2/3.8) | No (3.8 must redesign canon) | **Yes** | No (creates twin canon subsystem) |
| Standing Rule 1 (no cross-capability imports) | Clean | **Clean (`app/kernel/canon.py`)** | High friction (forced Kernel hoist) |
| `entity_relations` FK integrity | Single-novel only | **Native single FK (`entities.id`)** | Broken (polymorphic or twin FKs) |
| Governance budget (`spec §8`) | 0 additions | **0 additions** | New capability + nav + help surface |
| Schema & implementation effort | Small (2 tasks) | **Medium (5 seam tasks)** | Large (8+ tasks, high maintenance) |

**Recommendation:** **Approach B.** It is the smallest contract that genuinely honors *"A series owns canon and voice; volumes share them"*, preserves a single `entities` + `entity_relations` graph, and gives Wave 3.2 and Wave 3.8 a solid foundation without pulling Phase 3 UI/LLM work into Phase 2.

---

## 6. Open Owner Decisions (Required Before Implementation)

No product code may be written until the Owner decides these five questions. Each is framed for a one-sentence answer; the implementation plan assumes the recommended option and marks exact pivot points where another option changes scope.

### Decision 1 (MANDATORY — `ROADMAP.md:235`): How deep is a series?
- **Options:**
  - **(A) Cheap volume grouping only** (Approach A: Series CRUD + shelf grouping + series prompt overrides; entities stay strictly per-novel; downgrades `ROADMAP.md:127`).
  - **(B) Two-tier shared Series Canon + Volume Overlays + Voice/Prompt inheritance (Recommended, Approach B):** `Entity` gets XOR ownership (`novel_id` XOR `series_id`) + `overrides_entity_id`, shared Kernel resolver for generation and consistency, and a minimal shelf-adjacent `/series/$seriesId` overview canvas.
  - **(C) Pull Wave 3.8 into Phase 2:** Option (B) plus LLM-generated `BandSummary` jobs and the full Stitch Series Canvas (multi-book timeline, causal bridges, drift matrix).
- **Recommendation:** **Option (B)** — fulfills Contract 2.6 and the Phase 2 Exit Criterion without dragging Wave 3.8 UI and unmeasured LLM summaries (Rules 8–9) into Phase 2.
- **What the answer changes:** (A) drops Tasks 2–4 completely and reduces 2.6 to ~2 small tasks; (B) executes Tasks 1–5 as planned; (C) adds Contract 2.1/2.3 hard blockers, gold-set creation (Rules 8–9), and roughly doubles scope.

### Decision 2: Voice ownership coordination with Contract 2.3 (`Voice profile`)
- **Context:** Contract 2.3 has no code yet (`0` matches in `app/`), while Contract 2.6 states *"A series owns canon and voice; volumes share them."*
- **Options:**
  - **(A) Sequence Contract 2.6 after Contract 2.3, binding 2.3's `VoiceProfile` directly to `Series` + `Novel.inherit_series_voice` (Recommended):** Single canonical voice schema across author, character, novel, and series; zero temporary columns.
  - **(B) Implement Contract 2.6 before 2.3 using the `PromptTemplate` series tier + `Novel.inherit_series_voice` flag as the voice/rules inheritance seam, and bind 2.3's `VoiceProfile` when 2.3 lands:** Unblocks 2.6 immediately at the cost of a small follow-up binding migration in 2.3.
- **Recommendation:** **Option (A)** if 2.3 is planned to land before 2.6; **Option (B)** if 2.6 must proceed in parallel or ahead of 2.3.
- **What the answer changes:** Determines whether Task 5 adds a FK to Contract 2.3's `voice_profiles` table directly or ships the `PromptTemplate` series tier + `inherit_series_voice` seam first.

### Decision 3: Deleting a series that still owns Series Canon (`DELETE /api/writing/series/{id}`)
- **Context:** `Novel.series_id` uses `ON DELETE SET NULL` so books survive as standalone. Shared canon entities owned by the series need an explicit lifecycle rule.
- **Options:**
  - **(A) `ON DELETE RESTRICT` on `entities.series_id` + explicit API/UI choice (`demote_to_novel_id` to move canon into one surviving volume, OR `canon_action="delete"` to delete series canon (its confirmation dialog lists the consequences in §7.2); books always stay standalone; `409 Conflict` if unresolved) (Recommended):** Structurally prevents accidental canon loss even at the SQL layer.
  - **(B) Auto-demote canon to the lowest-numbered volume (or cascade-delete if the series has 0 volumes):** Simpler UX, but silently mutates Volume 1's entity roster.
  - **(C) `ON DELETE CASCADE` on `entities.series_id` with frontend confirmation dialog only:** Simplest SQL, highest accidental data-loss risk.
- **Recommendation:** **Option (A)** — eliminates silent data loss by construction.
- **What the answer changes:** DB `ondelete` clause on `entities.series_id`, `DELETE /api/writing/series/{id}` payload/`409` schema, and the delete confirmation dialog in `SeriesCanvasPage.tsx`.

### Decision 4: Volume numbering uniqueness (`novels.series_volume`)
- **Context:** `novels.series_volume` currently allows duplicate numbers (two "Band 1" books in one series).
- **Options:**
  - **(A) Partial unique index `uq_novels_series_volume` on `(series_id, series_volume) WHERE series_id IS NOT NULL AND series_volume IS NOT NULL`, allowing gaps (e.g., 1 and 3) and `NULL` for unnumbered spin-offs (Recommended):** Deterministic cross-volume ordering while still permitting out-of-order writing and companion books.
  - **(B) Keep duplicates allowed and tie-break by `created_at`:** Avoids uniqueness errors on legacy data, but makes volume order ambiguous in prompts and UI.
- **Recommendation:** **Option (A)** — deterministic ordering with safe deduplication in the forward-only migration if legacy duplicates exist.
- **What the answer changes:** Whether Task 1 adds `uq_novels_series_volume`, a `409 Conflict` duplicate-volume error path in `writing/novels.py`, and a duplicate-volume migration test.

### Decision 5: Cross-volume prose context in Contract 2.6 (`writing.continuation`)
- **Context:** Shared Series Canon automatically enters the existing `25% referenced_entities` budget (`app/kernel/context.py:29-34`). Prior-volume plot context is a separate choice.
- **Options:**
  - **(A) Inject Series Canon into `referenced_entities` AND deterministic `blurb` text of earlier numbered volumes (`series_volume < current.series_volume`) capped inside existing `recent_chapters` / `style_hints` budgets — no LLM-generated `BandSummary` (Recommended):** Zero extra LLM cost or Rules 8–9 evaluation debt, deterministic, immediately delivers cross-volume plot awareness.
  - **(B) Inject Series Canon only in Contract 2.6; defer all prior-volume plot context to Wave 3.8:** Smallest change to `writing/prompts.py`, thinner cross-volume continuity until Wave 3.8.
- **Recommendation:** **Option (A)** — deterministic, zero-cost, and immediately useful for authors drafting Book 2+.
- **What the answer changes:** Whether Task 4 adds a bounded prior-volume blurb block to `writing/continuation.py` + `writing/prompts.py`.

---

## 7. Concrete Architecture & Touched Surfaces (Approach B)

### 7.1 Database Schema & Migrations (`app/kernel/db/migrations/versions/`, from head `bed4cdecd2b1`)
All migrations follow ADR-103 (forward-only, `downgrade()` raises `RuntimeError`, verified by `app/kernel/db/tests/test_migrations.py`):

1. **`series` (`app/kernel/contracts/series.py`):**
   - Add `description: Mapped[str | None] = mapped_column(Text)` (nullable).
   - Add `updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=..., onupdate=...)` (backfilled from `created_at` in migration).
   - Keep `uq_series_user_id_lower_title` on `(user_id, lower(title))`.
   - *(If Decision 2 = A after Contract 2.3)*: Bind `Series` to `VoiceProfile` via Contract 2.3's scope/FK.
2. **`novels` (`app/kernel/contracts/novel.py`):**
   - Add partial unique index `uq_novels_series_volume` on `(series_id, series_volume) WHERE series_id IS NOT NULL AND series_volume IS NOT NULL` (Decision 4 = A; migration clears duplicate higher-`created_at` volume numbers before creating index so existing DBs never fail upgrade).
   - Add `inherit_series_voice: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa.true())` (Task 5).
3. **`entities` (`app/kernel/contracts/knowledge.py`):**
   - Alter `novel_id`: nullable (`ForeignKey("novels.id", ondelete="CASCADE")`, indexed).
   - Add `series_id: Mapped[UUID | None] = mapped_column(ForeignKey("series.id", ondelete="RESTRICT"), index=True)` (Decision 3 = A).
   - Add `overrides_entity_id: Mapped[UUID | None] = mapped_column(ForeignKey("entities.id", ondelete="SET NULL"), index=True)`.
   - Add DB `CHECK` constraints:
     - `ck_entities_exact_owner`: `(novel_id IS NOT NULL AND series_id IS NULL) OR (novel_id IS NULL AND series_id IS NOT NULL)`
     - `ck_entities_override_is_novel_scoped`: `overrides_entity_id IS NULL OR novel_id IS NOT NULL`
     - `ck_entities_no_self_override`: `overrides_entity_id IS NULL OR overrides_entity_id <> id`
   - Add partial unique index `uq_entities_one_override_per_novel_canon` on `(novel_id, overrides_entity_id) WHERE novel_id IS NOT NULL AND overrides_entity_id IS NOT NULL`.
4. **`prompt_templates` (`app/kernel/prompts/models.py`, Task 5):**
   - Add `series_id: Mapped[UUID | None] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), index=True)`.
   - Add `CHECK` constraint `ck_prompt_templates_at_most_one_scope`: `NOT (novel_id IS NOT NULL AND series_id IS NOT NULL)`.
   - Update global partial unique index `uq_prompt_templates_one_global_per_key` to `WHERE novel_id IS NULL AND series_id IS NULL`.
   - Add partial unique index `uq_prompt_templates_series_scope` on `(user_id, series_id, prompt_key) WHERE series_id IS NOT NULL`.

### 7.2 Kernel Shared Module (`app/kernel/canon.py`)
Read-only, `ScopedRepository`-based module shared by `writing` and `knowledge` (and future `chat`/`planning`/`search`):
- `CanonScope = Literal["series", "volume"]`
- `EffectiveEntity` (frozen dataclass): `entity: Entity`, `scope: CanonScope`, `overridden_canon_id: UUID | None`.
- `EffectiveCanonRepository(ScopedRepository[Entity])`:
  - `list_for_novel(novel_id: UUID) -> list[EffectiveEntity]`: Reads the novel's `series_id` (scoped by `user_id`), fetches all volume entities (`novel_id == novel_id`) and, if linked to a series, all series canon entities (`series_id == novel.series_id`) whose `id` is NOT in `{e.overrides_entity_id for e in volume_entities}`. Deterministic ordering: volume entities + non-shadowed series canon, sorted by `name.casefold(), id`.
  - `list_for_series(series_id: UUID) -> list[Entity]`: All canon rows where `series_id == series_id`.
  - `count_for_series(series_id: UUID) -> int`: Fast count used by `SeriesService.delete_series` (no cross-capability import into `knowledge`!).
  - `get_series(series_id: UUID) -> Series | None`: User-scoped read of the `Series` row (kernel-side scoped query in this module), so `knowledge` and `prompts` return `404` for a series the user does not own — `list_for_series` alone cannot distinguish owned-but-empty (`[]`) from unowned. Rule 1: neither capability imports `writing`'s `SeriesRepository`.
  - `series_canon_blockers(series_id: UUID, target_novel_id: UUID) -> CanonBlockers`: other volumes' overlays on this series's canon and cross-volume `EntityRelation` edges a bulk demote to `target_novel_id` would orphan, as (volume id, count) pairs. Relations between two series-canon rows move together with the canon, and relations from the target novel itself stay valid — neither is a blocker.
  - `demote_all_series_canon(series_id: UUID, target_novel_id: UUID) -> int`: Atomic Kernel helper used strictly inside `SeriesService.delete_series`'s transaction. It **refuses while `series_canon_blockers` is non-empty** — it never silently clears another volume's overlay or rewrites its edges (anti-goal §2); with zero blockers it moves all canon rows into the target novel.
  - `delete_all_series_canon(series_id: UUID) -> int`: Only after the explicit `canon_action="delete"` confirmation, whose dialog lists these consequences: canon rows go; volume overlays keep their own content and lose `overrides_entity_id` (FK `SET NULL`), becoming standalone volume entities; relations to deleted canon fall with the existing `entity_relations` CASCADE. No surviving volume's entity content is mutated.

### 7.3 Backend API Endpoints & Schemas

**Writing (`app/capabilities/writing/novels_routes.py`, mounted by the `router.py` facade, & `schemas.py`):**
- `NovelRead`: add `series_id: UUID | None = None` and `inherit_series_voice: bool = True`.
- `NovelUpdate`: add `inherit_series_voice: bool | None = None`; return `409 Conflict` on duplicate `(series_id, series_volume)`.
- `SeriesRead`: add `description: str | None = None`, `updated_at: datetime`, `volume_count: int = 0`, `canon_count: int = 0`.
- `SeriesDetailRead`: `SeriesRead` + `volumes: list[SeriesVolumeRead]` (`id`, `title`, `series_volume`, `status`, `word_count`, `target_words`, `blurb`; `inherit_series_voice` joins the shape in Task 5, when its column lands — Task 1 ships the volume shape without it).
- `GET /api/writing/series/{series_id}` → `SeriesDetailRead` (`404` if not owned).
- `PATCH /api/writing/series/{series_id}` (`SeriesUpdate`: `title`, `description`) → `SeriesRead` (`404`, `409` on duplicate lower title, `422` on blank title).
- `DELETE /api/writing/series/{series_id}` (`SeriesDeleteRequest` optional body/query: `canon_action: Literal["demote", "delete"] | None`, `demote_to_novel_id: UUID | None`) → `204 No Content` (`404`, `409` with `{detail, canon_count, blockers}` when canon exists and no valid `canon_action` was supplied — and likewise for `canon_action="demote"` while other volumes' overlays/relations block the move (`blockers` lists volume ids with overlay/relation counts; nothing is mutated, the user clears blockers or chooses `"delete"` explicitly); `422` if `demote_to_novel_id` does not belong to the series).

**Knowledge (`app/capabilities/knowledge/entities_routes.py` / `relations_routes.py`, mounted by the `router.py` facade, & `schemas.py`):**
- `EntityRead`: add `scope: Literal["series", "volume"]`, `series_id: UUID | None = None`, `overrides_entity_id: UUID | None = None`.
- Existing `GET /api/knowledge/novels/{novel_id}/entities` and graph endpoint return effective canon (volume + non-shadowed series canon) with explicit `scope` and `overrides_entity_id`, plus optional `include_overridden: bool = False` for UI inspection.
- `GET /api/knowledge/series/{series_id}/entities` → `list[EntityRead]` (all series-owned canon rows; `404` when the series is not owned — resolved via `EffectiveCanonRepository.get_series` (§7.2) — `[]` for an owned-but-empty series).
- `POST /api/knowledge/series/{series_id}/entities` (`EntityCreate`) → `201 EntityRead` (explicit user origin, Rule 6; `404` if the series is not owned, same `get_series` check).
- `POST /api/knowledge/entities/{entity_id}/promote` → `200 EntityRead` (moves volume entity into its novel's series canon; `409` if novel has no series, `409` if entity is already series canon or is an overlay that would collide).
- `POST /api/knowledge/entities/{entity_id}/demote` (`EntityDemoteRequest`: `target_novel_id: UUID`) → `200 EntityRead` (moves series canon into `target_novel_id`; `409` if another volume has an `EntityRelation` or `overrides_entity_id` referencing it).
- `POST /api/knowledge/novels/{novel_id}/entities/{canon_entity_id}/override` (`EntityOverrideCreate`: optional initial `content`, `aliases`, `tags`) → `201 EntityRead` (creates volume overlay shadowing `canon_entity_id` for `novel_id`; `409` if novel not in same series or overlay already exists).
- Relation creation invariant: `from_entity` and `to_entity` must share scope compatibility (same `novel_id`, OR both in same `series_id`, OR one in `novel` and one in `novel.series_id`); otherwise `422`.
- Novel unlink invariant: when a novel is unlinked from a series (`series_id` changed or cleared in `writing/novels.py:update_novel` (`:129`)), the move is **refused with `409`** listing blockers (this novel's overlays on the old series's canon and its relations to that canon) while any exist — unlinking never silently deletes overlays or graph edges (§2 anti-goal). The user removes/converts the blockers first (BookSettings surfaces the `409` honestly), then unlink proceeds with zero dangling cross-series edges.

**Prompts (`app/capabilities/prompts/` & `app/kernel/prompts/`):**
- `PromptTemplateRepository` (`app/kernel/prompts/models.py:79-184`): `_row`, `effective`, `save`, and `delete` all gain `series_id` scope handling. `effective(prompt_key, novel_id=None, series_id=None)` resolves `novel → series → global` in one query (`ORDER BY` precedence) and returns `PromptTemplate | None` — the bundled template is `render(...)`'s fallback, not `effective()`'s. `save`'s global upsert (`index_where=text("novel_id IS NULL")`, `models.py:158`) becomes `novel_id IS NULL AND series_id IS NULL`, with a series-scoped upsert arm against `uq_prompt_templates_series_scope`, or global saves break against series rows.
- Fingerprint seam (`app/kernel/prompts/fingerprint.py`, Rule 7): `prompt_sources` / `prompt_fingerprint` / `_closure_pairs` gain the same optional `series_id`, threaded from every versioned caller (e.g. `knowledge/consistency.py:258-261`), so a series override that reaches an `AnalysisRun` is covered by the recorded `prompt_version`. The series tier applies to every prompt key resolved with a series context; `writing.continuation` passes it only when `novel.inherit_series_voice` is true, versioned analyses pass their novel's series whenever the novel belongs to one.
- `writing/continuation.py:continuation_prompt` passes `series_id=novel.series_id if novel.inherit_series_voice else None` to `render(...)`.
- Prompts API accepts optional `series_id` scope query/path param for reading, saving, and resetting series-level prompt overrides.

### 7.4 Cross-Volume Generation & Consistency Wiring
- **`writing/continuation.py:continuation_prompt` & `writing/prompts.py`:**
  - Switch entity lookup from `self.entities.list_for_novel(chapter.novel_id)` to `EffectiveCanonRepository(session, user_id).list_for_novel(chapter.novel_id)`.
  - Tail-mention ranking scans both volume entities and non-shadowed series canon; `_entities_block` marks scope cleanly (`### {name} ({type} · Series Canon)` vs `### {name} ({type})`) within the existing `25% referenced_entities` budget (`app/kernel/context.py:29-34`).
  - *(Decision 5 = A)*: When `novel.series_id` and `novel.series_volume` are set, fetch earlier volumes (`series_volume < novel.series_volume`, ordered descending by recency) with non-empty `blurb` and inject a compact `Prior volumes` section capped to at most 30% of `recent_chapters` budget (never starving active-chapter predecessors).
- **`knowledge/consistency.py:check_consistency` & `knowledge/prompts.py`:**
  - Switch entity lookup from `EntityRepository.list_for_novel(novel_id)` to `EffectiveCanonRepository(session, user_id).list_for_novel(novel_id)`.
  - Grounding block labels `[Series Canon]` vs `[Volume]` and enforces a deterministic cap (`CANON_GROUNDING_LIMIT`) prioritizing volume entities and series canon entities mentioned in the chapter batch so large series cannot overflow `BODY_LIMIT = 20_000`.
  - Preserves existing `AnalysisRun`, `SourceVersion`, `RunSource`, `EvidenceSpan`, `FindingEvidence` recording (Rules 6–7).
  - The same switch covers the two remaining novel-only reads (verified 2026-12-12): suggestion-accept relation-target resolution (`knowledge/entities.py:178`, in `EntityMixin._resolve_proposals` — proposed relations may target Series Canon) and the live consistency preview (`knowledge/prompts.py:342`). Both resolve through `EffectiveCanonRepository`; accepting a suggestion still never auto-promotes to Series Canon (Rule 6).

### 7.5 Frontend UI Surfaces, Routes, Design Authority & i18n
- **Route & Entry Points (`app/capabilities/writing/web/routes.tsx`):**
  - Add `/series/$seriesId` (`seriesRoute`, Setup-gated, NO nav rail entry per P10 `2026-11-06-narrare-ui-command-fokus-design.md:174`).
  - Entry points: clickable series badge/link on `ShelfHero.tsx` and `ShelfBookCard.tsx` (when `novel.series_id != null`), plus "Open series" link in `BookSettings.tsx` section 4.
  - Retire `seriesIdForTitle` in `bookSettings.ts` and bind `BookSettings.tsx` directly to `novel.series_id`; add `inherit_series_voice` switch in `BookSettings.tsx` section 4 (disabled when standalone).
- **Minimal Series Overview Canvas (`app/capabilities/writing/web/SeriesCanvasPage.tsx`):**
  - Uses existing design tokens (`web/globals.css`, `DESIGN.md`) — no hard-coded colors; follows the top-bar + band-card geometry of `docs/design/stitch/screens/production/series-architecture.html` strictly for the Contract 2.6 subset (editable title & description, ordered volume list with link/unlink/volume-number editing and quick link to each volume workspace, shared canon summary list via OpenAPI client linking into Dossiers/Graph, series prompt/voice override panel, safe delete dialog with explicit demote-to-volume vs delete-canon choice when `canon_count > 0`).
  - Does NOT render fictional Wave 3.8 placeholders (no fake causal bridges or fake time-drift percentages).
- **Knowledge Surfaces (`app/capabilities/knowledge/web/DossiersPage.tsx`, `LoreGraphPage.tsx`, `KnowledgeDock.tsx`):**
  - Display distinct `Series Canon` and `Volume Overlay` badges on entities.
  - In Dossiers & Lore Graph when the current novel belongs to a series: offer **Promote to series canon** (on volume entities), **Customize for this volume** / create overlay (on series canon entities), and **Demote to volume** (on series canon entities, surfacing `409` conflict details honestly if other volumes reference it).
- **i18n & Help:**
  - All new keys added to `app/capabilities/writing/web/i18n/{de,en,fr}.json` and `app/capabilities/knowledge/web/i18n/{de,en,fr}.json` (sorted keys, exact parity with `en`).
  - Add series help page (`app/capabilities/writing/web/help/en/series.md` — help sources live under `web/help/<locale>/` and only the `en` source locale exists today; `de`/`fr` help pages land only when those help locales do, per `scripts/tests/test_generate_help.py`) and update `app/capabilities/writing/web/help/en/book-settings.md` for `inherit_series_voice`.
  - Regenerate all generated views + `openapi.json` + `schema.d.ts` via `just generate`.

### 7.6 E2E Legs
1. **`app/capabilities/writing/e2e/test_series_e2e.py`:**
   - Create series via UI/API, link two volumes with volume numbers, verify Shelf Hero/Card link opens `/series/$seriesId`, rename series and edit description, verify duplicate volume number is rejected cleanly (`409`), verify series prompt/voice override inheritance and `inherit_series_voice=false` toggle, delete empty series ungroups volumes cleanly, axe accessibility audit.
2. **`app/capabilities/knowledge/e2e/test_series_canon_e2e.py`:**
   - Two volumes in one series → create entity in Vol 1 → promote to Series Canon → navigate to Vol 2 Dossiers & Lore Graph and verify entity appears with `Series Canon` badge → create Vol 2 overlay and verify Vol 1 still sees base canon while Vol 2 sees overlay → verify demote blocked (`409`) while Vol 2 references it → run continuation and consistency check on Vol 2 (`NARRE_ALLOW_FAKE=1`) proving Series Canon flows through real UI + backend + DB + `AnalysisRun`/`EvidenceSpan` → delete series with `demote_to_novel_id` while the Vol 2 overlay exists is refused (`409` with blockers, nothing mutated) → remove the overlay → delete series with `demote_to_novel_id` preserving canon in Vol 1 → axe accessibility audit.

---

## 8. Dependencies Across Phase 2 Contracts & Phase 3 Waves

| Contract / Wave / Issue | Relationship | Concrete Interface / Impact |
|---|---|---|
| **Contract 2.3 — Voice profile** (`ROADMAP.md:124`) | **Upstream dependency (Owner Decision #2)** | 2.6's *"owns ... voice"* binds to 2.3's `VoiceProfile` shape. Recommended sequencing: **2.3 before 2.6**. If 2.6 runs first, Task 5 ships `PromptTemplate` series tier + `Novel.inherit_series_voice` as a zero-waste seam that 2.3 binds directly. |
| **Contract 2.1 — Uniform run** (`ROADMAP.md:122`) | **Forward-compatible (non-blocking)** | 2.6 reuses existing `AnalysisRun` + `ConsistencyFinding` + `EvidenceSpan`. When 2.1 promotes `AnalysisRun` to Kernel with a unified read query, 2.6 runs are already compatible. |
| **Contract 2.9 — Command and search** (`ROADMAP.md:130`) | **Downstream consumer (non-blocking)** | 2.9's universal search over `scenes, canon and events` can query `app/kernel/canon.py` (`Entity` rows with `series_id` or `novel_id`) directly with zero schema rework. |
| **Contract 2.10 — Help content** (`ROADMAP.md:131`) | **Aligned (already shipped/in-flight)** | `/series/$seriesId` adds matching `web/help/en/` coverage (§7.5) so `test_generate_help.py` stays green. |
| **Wave 3.2 — Analysis (voice & drift)** (`ROADMAP.md:152-155`) | **Unlocked by 2.6 (+ 2.1, 2.3)** | Cross-volume voice drift reads `Series` voice baseline + `Novel.inherit_series_voice` + `EffectiveCanonRepository` without any new series subsystem. |
| **Wave 3.8 — Series and stats** (`ROADMAP.md:165`) | **Unlocked by 2.6** | Replaces/expands the minimal `/series/$seriesId` overview with the full Stitch Series Canvas (`series-architecture.html`: multi-book timeline, character evolution matrices, causal bridges) directly over 2.6's schema and endpoints. |
| **Issue `#418`** (*Series / cross-novel entities*) | **Closed by Contract 2.6** | Resolved by Task 2 + Task 3 (`Closes #418` in Task 3 commit). |
| **Issues `#408`, `#409`, `#915`, `#878`, `#1312`** | **Orthogonal / compatible** | Temporal entity revisions (`#408`), entity `attributes` JSONB (`#409`), dossier profile fields (`#915`), style presets (`#878`), and scene context attachments (`#1312`) apply identically to `Entity` rows regardless of `novel_id` vs `series_id` scope. |

---

## 9. Risks & Structural Mitigations

Every identified risk is mitigated structurally in schema, code, or automated gates — none is left as a passive "known risk":

1. **Accidental canon destruction on `DELETE /api/writing/series/{id}`:**
   - *Mitigation:* PostgreSQL FK `entities.series_id` uses `ON DELETE RESTRICT` (not `CASCADE`). Service refuses deletion with `409 Conflict` + `canon_count` unless the caller supplies an explicit `canon_action` (`demote` with valid `demote_to_novel_id` belonging to the series, or explicit `delete` whose confirmation dialog lists the overlay/relation consequences in §7.2). A bulk `demote` additionally refuses with `409 {blockers}` while other volumes' overlays/relations reference the canon — the helpers never silently clear them. Verified by DB-level constraint test and E2E leg.
2. **Broken `novel_id NOT NULL` assumptions in existing `knowledge` / `writing` code:**
   - *Mitigation:* DB CHECK constraints (`ck_entities_exact_owner`, `ck_entities_override_is_novel_scoped`, `ck_entities_no_self_override`) make invalid ownership states unrepresentable. All entity read sites migrate to typed `EffectiveCanonRepository` (`EffectiveEntity`), and Pyright strict typing flags any remaining `entity.novel_id: UUID` assumption at `just check` time.
3. **Cross-series / orphaned `entity_relations` on promote, demote, or novel unlink:**
   - *Mitigation:* Service enforces scope compatibility on every relation write; `demote` checks referencing relations and overlays from other volumes and returns `409 Conflict` with offending references; unlinking a novel from a series while its overlays or relations to the old series's canon exist is refused with `409` listing the blockers (nothing cleared or detached silently; BookSettings surfaces it honestly) and proceeds only once the blockers are cleared.
4. **Migration failure on existing databases containing duplicate `(series_id, series_volume)`:**
   - *Mitigation:* Forward-only Alembic migration runs a deterministic pre-pass before creating `uq_novels_series_volume` (keeps the earliest `created_at` novel's volume number, sets later duplicate rows' `series_volume = NULL`), pinned by a release-snapshot upgrade test in `app/kernel/db/tests/test_migrations.py`.
5. **Cross-tenant data leak across `Series`, `Entity`, or `PromptTemplate`:**
   - *Mitigation:* Every new/modified query lives inside `ScopedRepository` subclasses; `app/kernel/tests/test_user_scoping_rule.py` enforces zero bare `*.user_id` comparisons outside scoped repositories; dedicated two-user integration tests verify cross-user `series_id`, `promote`, `demote`, `override`, and `GET /series/{id}` return `404`.
6. **Context-window overflow on large multi-book series:**
   - *Mitigation:* `writing.continuation` keeps tail-mention filtering + fixed `25% referenced_entities` budget (`app/kernel/context.py`) and caps prior-volume blurbs to ≤ 30% of `recent_chapters`; `knowledge.check-consistency` applies a deterministic `CANON_GROUNDING_LIMIT` prioritizing volume entities + batch-mentioned series canon so `BODY_LIMIT = 20_000` is never exceeded.
7. **Schema drift between Contract 2.6 and Contract 2.3 (`Voice profile`):**
   - *Mitigation:* Contract 2.6 creates zero ad-hoc voice tables. Voice inheritance either attaches directly to Contract 2.3's `VoiceProfile` (Decision 2 = A) or uses only the standard `PromptTemplate` series tier + `Novel.inherit_series_voice` boolean (Decision 2 = B).
8. **Stale title-lookup bug (`seriesIdForTitle`) on series rename:**
   - *Mitigation:* Task 1 adds `series_id: UUID | None` directly to `NovelRead` and removes `seriesIdForTitle` from `BookSettings.tsx` in the same seam commit.

---

## 10. Verification Plan (Evidence Path)

Following `verification-planning` and `TESTING.md`:

### Claims & Minimum Non-Duplicative Evidence Budget

| # | Claim | Owner / Verification Layer | Exact Command / Check |
|---|---|---|---|
| **C1** | All migrations upgrade cleanly from empty DB and from release snapshots (including legacy duplicate `series_volume`), match ORM models (`diff_against_models`), and refuse downgrade (ADR-103). | Backend migration suite | `just test-file app/kernel/db/tests/test_migrations.py` |
| **C2** | XOR ownership (`ck_entities_exact_owner`), overlay invariants, `ON DELETE RESTRICT` on canon, `EffectiveCanonRepository`, and series-tier `PromptTemplate` resolution (`novel → series → global`) work with strict user-scoping isolation (Rule 4). | Kernel unit/integration + AST scoping gate | `just test-file app/kernel/tests/test_canon.py`, `just test-file app/kernel/tests/test_user_scoping_rule.py`, `just test-file app/kernel/tests/test_series_prompt_scope.py`, `just test-file app/kernel/tests/test_prompts_repository.py`, `just test-file app/kernel/tests/test_prompts_render.py` |
| **C3** | Writing Series CRUD, volume uniqueness `409`, safe delete `409`/demote/delete, cross-volume continuation prompt assembly (Series Canon + overlays + prior-volume blurbs + `inherit_series_voice`) work end-to-end against real Postgres. | Writing backend integration | `just test-file app/capabilities/writing/tests/test_series.py`, `just test-file app/capabilities/writing/tests/test_series_api.py`, `just test-file app/capabilities/writing/tests/test_continuation_series.py` |
| **C4** | Knowledge Series Canon API, promote/demote/override conflict rules, cross-series relation invariants, and series-aware consistency check (`AnalysisRun` + `EvidenceSpan`) work against real Postgres. | Knowledge backend integration | `just test-file app/capabilities/knowledge/tests/test_series_canon.py`, `just test-file app/capabilities/knowledge/tests/test_series_consistency.py` |
| **C5** | Frontend Series Canvas, `BookSettings` (`series_id` + `inherit_series_voice`), Dossier/Graph canon badges & actions, and generated OpenAPI/i18n/routes stay type-safe, localized (`de/en/fr`), and lint-clean. | Frontend unit + static & generator gates | `just check`, `just check-generated`, `pnpm --dir web vitest run`, `just build` |
| **C6** | User-reachable series management, cross-volume canon sharing/overlays, safe delete, continuation, and consistency flows work through real UI + real FastAPI + real PostgreSQL with zero axe violations (Rule 2). | Playwright E2E (real stack; `NARRE_ALLOW_FAKE=1` for LLM legs) | `just test-e2e-file app/capabilities/writing/e2e/test_series_e2e.py`, `just test-e2e-file app/capabilities/knowledge/e2e/test_series_canon_e2e.py`, plus existing `test_shelf_e2e.py` & `test_workspace_e2e.py` |
| **C7** | Documentation links, feature inventory, and help coverage stay valid. | Doc gates | `just test-docs`, `just test-file scripts/tests/test_generate_help.py` |
| **C8** | Final whole-branch gate across all touched capabilities. | Repo verify gate | `just verify` (affected suites + E2E) |

**Phase 2 Exit Check:** Before closing Contract 2.6, verify in review that Wave 3.2 (cross-volume voice drift) and Wave 3.8 (full Stitch Series Canvas) can be authored strictly by adding views/jobs over `Series`, `Entity(series_id/overrides_entity_id)`, `EffectiveCanonRepository`, and `PromptTemplate(series_id)` / `VoiceProfile` without adding a second entity/canon subsystem.

---

## 11. Sizing & PR Slicing Estimate

- **Lane:** Lane A (5 seams, each with its own tests, code retirement, and E2E leg where user-reachable).
- **Estimated size (Approach B):**
  - ~28–36 hand-edited files (excluding generated `app/generated/*`, `web/lib/generated/*`, `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`).
  - ~1,800–2,600 net changed lines across backend models/migrations, Kernel canon/prompts, `writing` + `knowledge` services/routers/UI, `de/en/fr` i18n, and two new Playwright E2E suites.
- **Recommended PR slicing** (keeps reviews focused and sequential per project practice):
  - **PR 1 (Tasks 1–3 — Series Lifecycle & Shared Canon Foundation):** Series CRUD + `/series/$seriesId` Canvas + `entities` XOR schema + `EffectiveCanonRepository` + Knowledge Promote/Demote/Overlay API & UI + both E2E legs. Closes `#418`.
  - **PR 2 (Tasks 4–5 — Cross-Volume Generation, Consistency & Voice/Prompt Inheritance):** Continuation context + series-aware consistency check + series-tier `PromptTemplate` & `inherit_series_voice` (plus Contract 2.3 `VoiceProfile` binding if Decision 2 = A) + E2E extensions.
