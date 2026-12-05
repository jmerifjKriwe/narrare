# Evidence and run foundation — SourceVersion, EvidenceSpan, AnalysisRun (design)

> **Status:** Approved by the product owner on 2026-12-03 — the document as a
> whole, with the seven answers to Q1–Q7 (§15). The four rules of §14 are in
> force as standing rules 6–9 (`docs/_shared/CONSTRAINTS.md`).
> Amended 2026-12-03 with the plan (the two outcome counters, §9.2 and §10.3;
> the provenance split, §12).
> **Date:** 2026-12-01 — drafted in the plan session; verified 2026-12-02 at
> `narrare/main` `24419d90b`; approved by the owner on 2026-12-03.
> **Type:** Building-block design, **Lane A** — a schema change, new response
> fields on an existing endpoint, a changed prompt contract and a new E2E leg
> (`AGENTS.md:112-115`). Not an implementation plan.
> **Origin:** the evidence-based AI quality architecture, direction approved
> 2026-11-30 — the concept
> `docs/superpowers/specs/2026-11-30-evidence-based-ai-quality-architecture-design.md`
> §9 (the foundation), §17 step 2 (the order), §18 (success criteria), §19
> (decisions and open questions), and ADR-105,
> `docs/architecture/decisions/ADR-105-evidence-based-ai-quality-architecture.md`.
> This is building block 1 of §17.
> **Authority:** the v2 architecture spec
> `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md` — its §3
> insert of 2026-11-30 names the foundation (`:178-190`) — and
> `docs/_shared/CONSTRAINTS.md`. The four rules of the concept's §6.4 are in
> force since 2026-12-03 (`ADR-105`, Decision 8); §14 states them for this
> building block, and CONSTRAINTS carries them as rules 6–9. "Concept", "spec",
> "ADR-105" and "formatting wave" below mean these four documents; paths are
> relative to the repository root.
> **Depends on:** the formatting wave's design of 2026-11-30, now in the
> repository as
> `docs/superpowers/specs/2026-11-30-formatting-wave-design.md`: its §5.8 defines
> the marker-free normal form and its maps. The second PR of this wave builds on
> the kernel reader that wave's second commit creates.
> **Overlap:** "Knowledge owns its tables: ports replace shared tables" (owner
> decision of 2026-12-01, confirmed 2026-12-03 — Q7) — §8.4.
> **Verified:** 2026-12-03 against the branch base `318e2db74` (then
> `narrare/main`); every `path:line` below was checked at that tree, and the
> citations in the files that had moved
> since the 2026-12-02 pass are re-pinned (`writing/service.py`,
> `writing/schemas.py`, `app/kernel/contracts/novel.py`,
> `app/kernel/contracts/knowledge.py`, `app/kernel/interchange/engine.py`,
> `web/lib/words.ts`, `scripts/affected.py`,
> `writing/tests/test_scenes.py`). Appendix B records the passes.

---

## 1. Intent and why

An AI statement in Narrare cannot say today which text it was about. The
consistency check reads the scene bodies in its job
(`app/capabilities/knowledge/jobs.py:288-313,491`), asks the provider, and files
`ConsistencyFinding` rows that carry a summary and a free-text detail
(`app/kernel/contracts/knowledge.py:158-177`). Nothing records which version of
the prose was read, which prompt, schema and model produced the answer, or which
passage a finding rests on. The author edits the scene; the finding stays and
nobody can tell whether it still applies. `llm_calls` audits each call with the
full prompt and answer text but names neither the job nor a run
(`app/kernel/llm/models.py:221-269`). A prompt override is replaced in place and
has no history (`app/kernel/prompts/models.py:131-175`).

The concept's verdict: "the evidence and run foundation is the most important
new core. Without it, better models remain hard to evaluate" (§9). This document
designs that core — `SourceVersion`, `EvidenceSpan` and `AnalysisRun` — and the
first consumer that makes it a user-reachable fact: the consistency check.

The foundation is not a second system beside the jobs. `AnalysisRun` is the
domain shape of a job (concept §9.3's run object; spec §3: "the domain shape of
a job (D10), not a second run mechanism"); the lane keeps claiming, retrying and
recording progress exactly as today.

## 2. Goals, non-goals, anti-goals

### Delineation from the later building blocks

| Block (concept §17) | What it takes from this one | What it adds |
|---|---|---|
| 3–4 Library retrieval, gold set, hybrid | `SourceVersion` for a document (specified here, built there); runs carry an embedding profile and generation in `model_config` | document versions, chunk offsets, embedding profile, the library gold set |
| 5 Manuscript-analysis separation, gold set | runs with recorded input versions and configuration to score against | the manuscript gold set |
| 6–7 Readability, coreference | runs with `provider_kind = NULL` for deterministic analyses | method versions, their surfaces |
| 8 LLM analyses with review and evidence | `EvidenceSpan`, the resolver, the re-check | `Statement`, `ReviewDecision`, finding types, severity, uncertainty |
| Kanon (concept §12) | evidence a gated accept can demand | accept gating (rule 1), `MergeRecord`, `legacy_accepted` |
| Text anchors (concept §13) | spans with N offsets and resolution states | the TipTap anchor API, decorations, the Stitch round |

**Goals**

- G1 — Every run of an analysis records its input (the exact scene versions it
  read), its method (prompt, schema) and its configuration (model and its
  tuning), so two runs are comparable and one run is reproducible in everything
  the product controls.
- G2 — A piece of evidence is a quote resolved against a concrete, immutable
  source version, with prefix and suffix as its identity and offsets as derived
  metadata (concept §9.2).
- G3 — A text change never carries evidence to another version silently: a span
  keeps the version it cites and carries a state — `current`, `shifted`,
  `ambiguous` or `stale` — relative to the live version of its source.
- G4 — The existing stock stays readable without a second truth and without
  invented evidence: nothing is backfilled, a finding without a run says so.
- G5 — One job produces at most one run and, after a dead outcome write, no
  second provider pass.
- G6 — A green E2E leg drives the real path — the dock's check — and proves the
  rows the faces do not show.

**Non-goals** (later blocks; §12 names what does not belong in this wave's PRs)

- Document source versions, chunk offsets, embedding profiles or generations.
- Converting the entity extraction to evidence; gating any accept path.
- `Statement`, `ReviewDecision`, `MergeRecord`; a decision history.
- A runs read endpoint, a history or revision surface, a finding card that shows
  quotes, TipTap text anchors — every one is a surface, and a surface is Stitch's.
- Export or import of evidence. The archive carries no anchor today (a search of
  `app/kernel/interchange/` finds none), and findings stay out of it
  (`docs/superpowers/plans/2026-10-25-v2-foundation.md:487-490`).
- Gold sets, a judge, any measurement of model quality.

**Anti-goals**

- A second run mechanism: a run queue, a run worker, a claim of its own.
- Evidence created from a quote that was not found, or found twice: fuzzy
  matching, embedding search or a "best" hit. An unresolvable quote is no
  evidence (concept §9.2 step 3).
- A version per autosave. The editor saves after 800 ms of quiet
  (`app/capabilities/writing/web/useAutosave.ts:51`); one version per save is
  unaffordable (concept §9.1).
- A stored normal form or a hash over it (formatting wave §5.8 N3).
- The kernel naming a capability's table, or a capability reading or writing
  another capability's table directly instead of through its owner.
- Any of the four rules treated as optional or bypassed.

## 3. Constraints

- The five original standing rules (`docs/_shared/CONSTRAINTS.md`): rule 1 (no capability
  imports another; shared domain in `app/kernel/`), rule 2 (green E2E through
  the real UI; the only fake is the provider at its boundary; a developer-only
  tool owes unit or integration tests, never an E2E), rule 3 (no side effect in
  the request path beyond the request's own transaction), rule 4 (`user_id` on
  every user-owned row, access through `ScopedRepository`,
  `app/kernel/db/base.py:31-69`), rule 5 (English in code and developer docs).
  The four rules of §14 are rules 6–9 in `docs/_shared/CONSTRAINTS.md`, in force
  since 2026-12-03.
- Governance budget (spec §8, `:359-382`): no new rule, registry, check script,
  hook, required field or mandatory document without `NEEDS-APPROVAL` and the
  three statements. End-state targets: rules ≤ 5, ADRs ≤ 15.
- Lane A (`AGENTS.md:112-115`): design doc, plan, one implementer and one
  reviewer per task, one whole-branch review, a new E2E leg. A task is a seam
  (`AGENTS.md:160-164`): the surface, the code it retires and the leg that
  proves it are one commit.
- Schema (ADR-103): the model change and its reviewed revision in one commit
  (`CONTRIBUTING.md:142-164`); data moves are jobs, never revisions (D8,
  `ADR-103:169`); additive first (D10, `ADR-103:171`). The migration tool's
  approval exists.
- Jobs (spec §9 D10, D14): at-least-once, `MAX_ATTEMPTS = 2`
  (`app/kernel/jobs/worker.py:41`), handlers commit once at the end
  (`:31-39`), the enqueue rides the request's transaction.
- Stitch is the sole design authority for UI. This wave adds no UI.
- Large waves ship as smaller PRs, sequential to `main`, each honestly usable
  alone (frontend-rebuild W4, D14).
- One E2E stack at a time on the 9-GB machine; `de-DE` contexts.

## 4. Where `main` stands

| Fact | Where |
|---|---|
| `Scene.body` is `Text`; the row has `user_id`, `chapter_id`, `position` | `app/kernel/contracts/novel.py:113-138` |
| The prose stamp `body_version` is the SHA-256 of the stored body, computed on read and compared on write; it is not stored | `app/capabilities/writing/service.py:146-151,824-831,889-896`; `schemas.py:291-294`; `useAutosave.ts:134-140,157-162` |
| Deleting a scene deletes its row; an import revision deletes a chapter's scenes and writes one new scene with a new id | `writing/service.py:916-945`; `app/kernel/interchange/engine.py:303-313,718-725` |
| The jobs read each chapter's scenes joined in position order, stored bodies as they are; the formatting wave's second commit makes that join read the normal form | `app/capabilities/knowledge/jobs.py:288-313` |
| Two job kinds: `extract-entities`, `check-consistency`; discovered by convention | `jobs.py:43-44,562`; `app/api/main.py:72-100` |
| The check's answer shape is `{"items": [{"summary", "detail"}]}` — no quote field; one schema holds the ask and the check | `jobs.py:224-242,245-285,90-128` |
| The check packs chapters under `BODY_LIMIT = 20_000`, skips larger ones, dedupes findings by pending summary, commits once | `jobs.py:408-440,443-557`; `app/capabilities/knowledge/repository.py:466-501` |
| The fake's check derives a finding from a subject given two numbers; `detail` is the two readings in quotes | `app/kernel/llm/fake.py:60-71,194-226` |
| `Job` carries `payload` and `result` as JSON; the lane overwrites `result` with the handler's return on success | `app/kernel/jobs/models.py:31-53`; `worker.py:168-171,236-260` |
| At-least-once: a failed handler earns one re-run; a dead outcome write strands the row, which is requeued and re-run whole | `worker.py:31-41,157-167`; `app/kernel/jobs/runtime.py:40-71`; `app/kernel/tests/test_jobs.py:189,314,426` |
| Jobs are "kernel-internal machinery, not shared domain vocabulary"; no capability touches the table | `app/kernel/jobs/models.py:1-8` |
| Nothing deletes a job, a finding or a suggestion; knowledge deletes documents, entities and relations only | `app/capabilities/knowledge/repository.py:97,226,378` |
| `LlmCall` has `task_key`, `prompt_key` (NULL today: the jobs pass none), model, tokens, cost, status, prompt and answer text; `novel_id` and `profile_id` carry no FK on purpose | `app/kernel/llm/models.py:221-269`; `jobs.py:369-386,499-516` |
| `record_call` takes no job or run; `ask_structured` audits every attempt through the caller's callback | `app/kernel/llm/audit.py:46-112`; `app/kernel/llm/structured.py:85-139` |
| `ResolvedProvider` names kind, model string, profile, temperature, timeout, endpoint, output profile and reserved tokens; no provider-side revision | `app/kernel/llm/resolution.py:127-162`; the adapters read usage and choices only (`openai_chat.py:204-212`) |
| The cascade's floor is the fake: with no configuration anywhere, a job still runs on it (until the way-C design's PR 1 removes the floor — §9.4) | `resolution.py:1-10,196-237` |
| A prompt override is replaced in place, one row per key and scope; `render` picks novel tier, then global, then the bundled template; includes walk the same chain | `app/kernel/prompts/models.py:34-76,107-175`; `rendering.py:352-441` |
| `Document` has no text column; the upload is chunked, paragraphs stripped, and only the chunks are stored | `app/kernel/contracts/knowledge.py:181-213`; `app/capabilities/knowledge/service.py:292-309`; `chunking.py:9-22` |
| The archive carries no anchor; import compares prose and writes the chapter's scenes | `app/kernel/interchange/engine.py:518-536,638-737` |
| `register_models()` imports the four kernel model modules, then each capability's `models.py`; planning, chat and writing own tables, knowledge has no `models.py` (PR 1 adds one for `source_versions`, `analysis_runs` and `run_sources`; PR 2 adds `evidence_spans` and `finding_evidence`) | `app/kernel/db/migrate.py:183-219`; `app/capabilities/{planning,chat,writing}/models.py` |
| A change under `app/kernel/` owes every E2E suite | `scripts/affected.py:39-50` |
| The dock runs the check, reads only the job's status and refetches the findings; the finding card shows summary and detail | `app/capabilities/knowledge/web/KnowledgeDock.tsx:182-252,448,478`; `app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py:75-79,158-178` |
| The knowledge suite seeds through the API helpers and asserts the database with raw SQL | `app/capabilities/knowledge/e2e/conftest.py:96-144`; `app/kernel/testing/db_rows.py:31-74` |
| The revision gates run in `just test`: one head, empty→head equals the models, release snapshot upgrades with prose, the bootstrap branch stamps and refuses drift by name | `app/kernel/db/tests/test_migrations.py:128,211,712,1461,1502,1628` |
| No `CheckConstraint` anywhere in `app/`; statuses and vocabularies are short strings with closed tuples or constants in code | search of `app/`; `app/kernel/contracts/knowledge.py:20-33`; `app/capabilities/knowledge/repository.py:26-36` |

Two facts the concept does not carry, because the tree moved after it was read:

- The scene already has a content hash — a function, not a column:
  `sha256(body)` at `writing/service.py:146-151`, returned as `SceneRead.body_version`
  and carried back by the autosave as `expected_version`. The foundation's
  `content_hash` is this function, moved to the kernel (§6.1, Q1).
- A document's text is not stored. What exists is the chunker's normalised form
  of the upload. A document version can therefore only be the chunk join, never
  the upload's bytes (§6.6).

## 5. Approaches considered

### 5.1 Where a run lives

| Approach | Verdict |
|---|---|
| **A. A domain row tied to its job.** `analysis_runs` holds input, method and configuration as typed columns; the lane stays the machinery; one job has at most one run; a run the lane does not drive later gets `job_id = NULL`, and a deterministic analysis that is a job keeps its `job_id` and leaves `provider_kind` NULL. | **Chosen.** Keeps "the domain shape of a job" literal; survives a future purge of `jobs`; serves runs that are not jobs. |
| B. Columns or JSON on `jobs`. | Rejected. Jobs are "kernel-internal machinery, not shared domain vocabulary" (`jobs/models.py:3-7`); `result` is overwritten by the outcome write; a job may run twice; every job kind would carry analysis columns. |
| C. No run row — derive runs from `llm_calls`. | Rejected. A call is not a run (one run, many calls; a deterministic run has none); `llm_calls` has no input; a failed run writes no audit row (the bounded-prompts design's D3). |
| D. A run queue and worker of its own. | Rejected. A second run mechanism, which ADR-105 point 3 excludes. |

### 5.2 How a source version comes to exist

| Approach | Verdict |
|---|---|
| **A. Materialised by a reference, inside the referencing transaction, deduplicated by content hash.** A run or a span names the version; nothing else creates one. | **Chosen** (concept §9.1). No orphan can exist: a failed job rolls its versions back with everything else. |
| B. A version on every save (trigger or hook). | Rejected. Unaffordable at 800 ms; the concept rules it out. |
| C. No snapshot — evidence points at `scenes.id` and `updated_at`. | Rejected. The text changes under the evidence; nothing can be re-resolved or reproduced. |
| D. Hash only, no text. | Rejected. A hash proves inequality and nothing else: no re-resolution, no display, no reproducibility. |

### 5.3 The anchor

| Approach | Verdict |
|---|---|
| **A. Quote plus prefix and suffix, cut by the server from the resolved version; whitespace-normalised matching; offsets derived in normal-form coordinates.** | **Chosen** (concept §9.2; formatting wave §5.8, M6). |
| B. Offsets counted by the model. | Rejected. "Models deliver quotes, not reliably counted offsets" (§9.2). |
| C. Fuzzy or embedding matching to place a quote. | Rejected. It invents evidence: a near quote is not the passage. |
| D. Context supplied by the model. | Deferred. The server's cut is exact; a model-given context could one day separate a repeated quote, and the run's unresolved count (§9.2) is what would justify it. |

### 5.4 Who cites a span

| Approach | Verdict |
|---|---|
| **A. The span knows its version only; the consumer owns the link** (`finding_evidence`, knowledge's table). | **Chosen.** The span names no other capability's table; the link is the concept's `StatementEvidence` in its first concrete form; unchanged under way A and under a later generalised Finding. |
| B. `finding_id` on the span. | Rejected. The span would name `consistency_findings`, a concrete finding type, and rework it when Finding is generalised. |
| C. A polymorphic `(subject_kind, subject_id)` on the span. | Rejected. No referential integrity, and a subject vocabulary is a registry in all but name. |

### 5.5 The first consumer

| Approach | Verdict |
|---|---|
| **A. The consistency check, in two steps:** it records its run and input versions (PR 1), then delivers quotes (PR 2). The extraction job is not converted. | **Chosen.** The concept's own recommendation (§11.6, §19); the check is the one job whose result is a claim about the prose. The extraction's evidence belongs with the accept path it feeds (kanon block). |
| B. Both knowledge jobs at once. | Rejected. Doubles PR 2 and pulls the accept path (rule 1) into a wave that decides nothing about canon. |
| C. Kernel only, no consumer. | Rejected. Unused kernel tables on `main` contradict spec §3 ("the capability's own until then"), and Lane A would owe an E2E leg no user could reach. |

## 6. Data model

Four tables in `app/capabilities/knowledge/models.py` — the three objects
`source_versions`, `evidence_spans` and `analysis_runs`, plus their link
`run_sources` — where spec §3 puts a capability's tables and where planning,
chat and writing already keep theirs. `register_models()` imports the module
through the capability registry (`app/kernel/db/migrate.py:183-219`), so the
shared `Base` sees them with no kernel change. The pure pieces the construction
needs — `content_hash`, which writing imports, `resolve_quote`, and the two
fingerprints — hold no table and stay in the kernel, in
`app/kernel/evidence/` (§8.1), so a later move of the tables finds them
already on the shared side. Closed vocabularies are short tuples in code, not
PG enums or check constraints — the tree's shape. Column widths follow the
columns they mirror. The owner confirmed this placement in Q6 (§15); the kernel
alternative changes only the module paths in §6, §8 and §10.

### 6.1 SourceVersion

    source_versions
      id               UUID  pk
      user_id          UUID  fk users.id CASCADE
      novel_id         UUID  fk novels.id CASCADE          -- the deletion unit
      scene_id         UUID                                -- a value, no FK (Q2)
      content_hash     String(64)                          -- content_hash(text)
      text             Text                                -- the stored body, byte for byte
      char_count       Integer
      created_at       timestamptz
      UNIQUE (user_id, scene_id, content_hash)
      INDEX   (user_id, scene_id, created_at)              -- the scene's versions, newest first

- **Materialised only by a reference.** Knowledge's `materialise_scenes` is the
  one way in; it is called inside the transaction that references the result —
  a run's input links or a span — and never commits. A rolled-back job leaves
  no version.
- **Deduplicated by content.** `(user_id, scene_id, content_hash)` is unique; an
  unchanged scene referenced again answers with the row that exists. The insert
  is `ON CONFLICT DO NOTHING` followed by the read, the `ON CONFLICT` path the
  tree already uses (`app/kernel/prompts/models.py:139-172`): a second writer
  serializes at the constraint instead of drawing an `IntegrityError`, so two
  concurrent references answer one row. This wave's single lane cannot reach the
  race, but the module is the one writer for scene and document versions, and
  the outcome is a row, not an error. The function takes the scene's `novel_id`
  and `id` as values and its body as the job read it under its own scope; a
  version is never made from a scene the transaction did not read.
- **Immutable.** No column is updated after insert. The **live** version of a
  scene — the one a span's state is measured against — is the row whose
  `content_hash` is the stored text the caller just read, which is exactly the
  row `materialise_scenes` answers for it. `created_at DESC, id DESC` orders
  versions only where no live text is at hand; the id breaks a `created_at`
  tie, the pattern `active_job` documents
  (`app/kernel/jobs/models.py:101-102,116`). A scene can return to an earlier
  text (A→B→A): dedup then answers the older row, and that row is the live
  version again.
- **The hash is the stored text's** (Q1). `content_hash(text)` is
  `sha256(text.encode("utf-8")).hexdigest()` — today's `body_version` function
  (`writing/service.py:146-151`) moved to the kernel; writing imports it, so
  there is one hash over scene text in the tree. The normal form is derived
  through the kernel reader when a quote is resolved, never stored (formatting
  wave §5.8 N3).
- **Indexes.** The composite leads with `user_id`, so the inherited
  single-column index is dropped as it is on `llm_calls`
  (`app/kernel/llm/models.py:231-238`, issue #749).
- **Retention.** A version is kept while a `run_sources` row or an
  `evidence_spans` row names it; both referencing tables cascade from it, so a
  referenced version cannot vanish under its reference. Because a version exists
  only inside a referencing transaction, nothing unreferenced arises in this wave
  and there is no purge to run. When ROADMAP contract 2.4 (append-only scene
  versions, `ROADMAP.md:117`) creates versions by another rule, that contract
  decides retention over the unreferenced ones; the reference counts it needs are
  the two referencing tables.

### 6.2 EvidenceSpan

    evidence_spans
      id                 UUID  pk
      user_id            UUID  fk users.id CASCADE
      source_version_id  UUID  fk source_versions.id CASCADE, indexed
      quote              Text          -- the cited version's own characters, N[start_n:end_n]
      prefix             String(64)    -- N[max(0, start_n − 32):start_n]
      suffix             String(64)    -- N[end_n:end_n + 32]
      start_n, end_n     Integer       -- in the cited version's normal form
      resolution         String(16)    -- current | shifted | ambiguous | stale
      checked_start_n, checked_end_n   Integer | NULL  -- in the live version, at the last check
      created_at         timestamptz

- **Identity is the quote plus its context, never the offset**
  (`docs/superpowers/plans/2026-10-25-v2-foundation.md:423-427`). The stored
  `quote` is the source's characters at the resolved place, not the model's
  variant: a later resolution compares like with like.
- **Prefix and suffix are cut by the server** from the cited version's normal
  form at resolution: 32 characters either side. The model is asked for the
  quote only.
- **At creation the cited version is the live one** — materialised from the
  text the job just read — so `resolution` is `current` and `checked_*` hold the
  resolved offsets. A later re-check moves them or clears them as §6.5 says;
  `checked_*` NULL means "no checked hit", never "no check".
- **Offsets are derived metadata** in normal-form coordinates (formatting wave
  §5.8, M6). The stored-text span is computed through the reader's N → stored
  map where a storage or export needs it, and never persisted.
- **No subject column.** Who cites a span is the citer's row (§5.4). A span is
  created only in the transaction that links it.
- **Invariants.** `0 ≤ start_n < end_n ≤ len(N)` and `N[start_n:end_n] == quote`
  hold because the kernel resolver is the one producer of offsets; a test pins
  it over the fixtures. No check constraint is added — none exists in the tree,
  and a constraint could not see `N`.

### 6.3 AnalysisRun

    analysis_runs
      id                 UUID  pk
      user_id            UUID  fk users.id CASCADE
      job_id             UUID | NULL, UNIQUE                -- a value, no FK
      novel_id           UUID | NULL  fk novels.id CASCADE
      analysis           String(100)                        -- the task key, e.g. knowledge.check-consistency
      prompt_key         String(100) | NULL
      prompt_version     String(64)  | NULL                -- fingerprint of the effective prompt sources
      schema_version     String(64)  | NULL                -- fingerprint of the response schema
      provider_kind      String(40)  | NULL                -- NULL: a deterministic analysis, no provider
      model              String(200) | NULL
      model_revision     String(200) | NULL                -- NULL reads as unknown
      model_config       JSON | NULL                       -- what shapes the request, never the endpoint or key
      model_config_hash  String(64)  | NULL
      outcome            JSON | NULL                       -- written once, in the run's terminal commit
      created_at         timestamptz

    run_sources
      user_id            UUID  fk users.id CASCADE
      run_id             UUID  fk analysis_runs.id CASCADE    -- pk
      source_version_id  UUID  fk source_versions.id CASCADE  -- pk

- **One job, at most one run.** `job_id` is unique and carries no foreign key:
  the run is the durable record and outlives the lane's row, as an audit row
  outlives its novel (`app/kernel/llm/models.py:241-244`). Postgres treats NULLs
  as distinct, so runs the lane does not drive can coexist; a deterministic
  analysis that runs as a job still carries that job's `job_id`, and its
  `provider_kind` is NULL.
- **No status of its own.** Where a job drives it, the job's status is the
  run's, reached through `job_id`; the lane keeps that state machine whole
  (`app/kernel/jobs/models.py:23-28`). The run has `created_at` only: it is
  flushed when the handler starts its calls, so the audit rows can name it, and
  committed with them — a handler that raises leaves no row. Its birth is its
  finish.
- **The run-level facts live on the run, in one home.** `llm_calls` gains only
  the two links, `job_id` and `run_id` (both plain `UUID | NULL`, no FK, the
  `novel_id` pattern); prompt version, schema version and model configuration
  are reached from a call through `run_id` in one join. This sharpens the
  concept's §14.2 list, which names those fields beside "analysis or run ID"
  and "job ID": duplicating them on every call row would be a second home.
  "One query reads them" (ROADMAP 2.1) is
  `analysis_runs ⋈ jobs ⋈ llm_calls` on `job_id` and `run_id`. The run row is
  knowledge's (§6); `run_id` is a value, so the audit keeps its link when the
  tables later move to the kernel, and no schema change rides the move.
- **`outcome` is the handler's result dict**, stored when the run commits. It
  is what an idempotent re-run returns (§9.1); `jobs.result` is the lane's copy
  of it and is never read by the product — the dock reads only the job's status
  (`KnowledgeDock.tsx:448,478`).
- **What a run records for a deterministic analysis** (later block):
  `prompt_key`, `prompt_version`, `provider_kind`, `model`, `model_revision`,
  `model_config` and its hash are NULL; `job_id` is the job's when the lane
  drives the analysis and NULL only for a run outside the lane; `schema_version`
  fingerprints the result shape; the algorithm's own version is that block's
  column, not this wave's.

### 6.4 Knowledge's link and the finding's run

    finding_evidence                                -- app/capabilities/knowledge/models.py (new)
      user_id      UUID  fk users.id CASCADE
      finding_id   UUID  fk consistency_findings.id CASCADE   -- pk
      span_id      UUID  fk evidence_spans.id CASCADE         -- pk

    consistency_findings.run_id   UUID | NULL                       -- added; a value, no FK (Q6)

- `finding_evidence` lives in the same knowledge models module as the
  foundation's four tables (§6), in the place spec §3 gives a capability's
  tables and the place planning, chat and writing already use. The module
  imports nothing from the capability at top level, as `register_models()`
  requires (`app/kernel/db/migrate.py:188-190`).
- `consistency_findings.run_id` is a **value, no FK**, the `llm_calls.run_id`
  pattern: under today's rules the finding row is a kernel contract and must not
  name knowledge's `analysis_runs` table (the anti-goal, §2), and under way A
  the column keeps the same shape. There is no run deletion path — deleting the
  novel cascades findings and runs together, and nothing else deletes a run — so
  a `SET NULL` would buy nothing. The value is written in the same transaction
  as its run.
- `consistency_findings.run_id` NULL is the whole legacy marker (§6.7).
- Deleting a novel cascades scenes, findings (by `novel_id`), versions, runs,
  spans and both link tables by the database. Deleting a scene leaves its
  versions, spans and findings: the finding survives today, and its evidence
  survives with it (Q2, §6.5).

### 6.5 Resolution states

A span's `resolution` is relative to the **live version of its scene** (§6.1)
as of the last materialisation, and is written in exactly two places: at
creation, and whenever the scene is materialised — the materialiser re-resolves
every span of that scene against the live version in the same transaction,
whether that version is new or an earlier text the scene returned to. A scene
can go A→B→A, so citing the live version does not by itself prove the stored
state was measured against it; no span is spared. Between those, the stored
state does not move.

| Re-check against the live version | State | `checked_*` |
|---|---|---|
| one hit, at the cited offsets | `current` | the offsets |
| one hit, elsewhere | `shifted` | the new offsets |
| several hits, and prefix plus suffix leave exactly one | `current` or `shifted` | that hit's offsets |
| several hits, and no candidate survives the context filter, or more than one does | `ambiguous` | NULL |
| no hit | `stale` | NULL |

- The span never changes `source_version_id` or its cited offsets: a carry-over
  to another version would be exactly the silent move the concept forbids
  (§5 anti-goals).
- **A source that no longer exists reads `stale`.** The read model derives it:
  a span whose `scene_id` is no longer among the novel's scenes is reported
  `stale` whatever the stored column says. This is derived, not written, so no
  delete path — a scene delete (`writing/service.py:916-945`), an import
  revision that replaces every scene of a chapter (`interchange/engine.py:303-313`)
  — can forget to mark it.
- **Text edited since the last check** is not a fifth state. The read model
  reports the cited version's `content_hash` as `source_hash` and the span's
  `scene_id`; a reader compares it with the live scene's `body_version` from the
  scene it has read. Equal means the text on screen is exactly the cited bytes;
  unequal means the scene has moved since the citation — whether the quote still
  applies is the resolution state beside it, as of the last check, not this
  comparison. A formatting-only edit makes the hashes differ while N, and so
  the state, may still be `current` (Q1). The comparison is a display fact, not
  a resolution: no request re-resolves anything (rule 3), and a reader that has
  not loaded the scene simply makes no comparison this wave.

### 6.6 Document versions — specified, built with the first library consumer

Nothing references a document version until the retrieval block does, and a
reference-based model creates nothing without a reference. That block adds
`document_id` (nullable, `novel_id` NULL) and makes the two references an
exclusive pair, enforced by knowledge's writer that materialises versions — not
by a check constraint, none of which the tree has. The uniqueness splits with
the pair: one row per distinct content per source, `(user_id, scene_id,
content_hash)` where `scene_id` is set and `(user_id, document_id, content_hash)`
where `document_id` is set (two partial unique indexes, or one key over the
coalesced source). Fixed here so it is not designed twice:

- A document version's text is the document's chunks joined in position order
  with a blank line — the chunker's own form of the upload
  (`app/capabilities/knowledge/chunking.py:9-22`), the only stored form. The
  upload's bytes are not stored today and are not claimed.
- The hash is `content_hash` of that join.
- A document version goes with its document (the hard delete,
  `knowledge/service.py:311-325`): `document_id` is an FK with `CASCADE` in
  both regimes — capability → kernel today, capability-internal under way A.
  `delete_document` needs no kernel call either way. `scene_id` stays a value
  (Q2), so a scene delete leaves its versions. Knowledge computes the join
  from `documents`/`chunks` as they stand.

### 6.7 The existing stock

- Findings filed before this wave keep their row, their `status` and no run:
  `run_id` NULL, no spans. The read model names that as `run_id: null`,
  `evidence: []`. Nothing is backfilled; a finding's passage cannot be
  reconstructed from its summary without inventing it.
- `llm_calls` rows before this wave carry `job_id` and `run_id` NULL — `unknown`.
- Entities, suggestions and relations are not touched. "Already accepted canon
  entries without evidence are led as `legacy_accepted` or `evidence_missing`"
  (concept §9.4) is the kanon block's classification, over the accept paths it
  changes.
- No dual write: the status column stays the review truth until
  `ReviewDecision` exists. No physical migration: there is nothing to move.

### 6.8 Migration

Two reviewed revisions, one per PR (ADR-103; `CONTRIBUTING.md:142-164`):

1. PR 1 — `source_versions`, `analysis_runs`, `run_sources`;
   `llm_calls.job_id`, `llm_calls.run_id`; `consistency_findings.run_id`.
2. PR 2 — `evidence_spans`, `finding_evidence`.

Both are additive: new tables, nullable columns, no data move. The gates that
already run in `just test` cover them — one head, empty→head equals the models,
the release snapshot upgrades with its prose, and the bootstrap branch stamps
an equal schema or refuses drift by name
(`test_migrations.py:128,211,712,1461,1502,1628`).
Tests build the schema from the models through `register_models()`
(`app/kernel/db/init.py:42-61`), and the E2E reset truncates every table by
cascade (`app/kernel/testing/db_rows.py:49-74`), so no list is hand-kept.

## 7. Anchor resolution

A pure function in the kernel, over strings; the only evidence code that touches
the kernel reader is the span writer, which hands it the normal form. (The
knowledge job's prose join reads through the same reader after the formatting
wave, §4; that is the check's input, not an evidence call site.)

    resolve_quote(normal_text, quote, prefix=None, suffix=None)
      -> Resolved(start_n, end_n) | Ambiguous(hits) | NotFound

1. Whitespace-normalise both sides with the one whitespace class the kernel
   reader names (the word rule's class, formatting wave §5.3;
   `web/lib/words.ts:20`, `writing/repository.py:32-34`): every run of
   whitespace becomes one space, and an index map carries each normalised
   position back to its position in the normal form. Nothing else is folded —
   not case, not punctuation, not quote marks.
2. Find every occurrence of the normalised quote. None: `NotFound`.
3. One hit: `Resolved`, the offsets mapped back to the normal form — the
   quote's own whitespace as the source has it.
4. Several hits: keep those whose preceding text ends with the normalised
   prefix and whose following text begins with the normalised suffix. Exactly
   one survives: `Resolved`. Otherwise `Ambiguous`.

At creation: `NotFound` and `Ambiguous` create no evidence; the span stores
`quote = N[start_n:end_n]` and the server-cut context. At a re-check the stored
prefix and suffix are the tie-breakers of step 4 (§6.5). An empty or blank quote
is refused before the search.

A quote that crosses the seam between two scenes — the join inserts a blank
line (`jobs.py:312`) — lies in no single scene's normal form and is unresolved.
It is counted, not split.

## 8. Interfaces

### 8.1 Kernel pure functions and knowledge's writer

The kernel keeps the pure pieces both sides of a later move use; the tables and
their writer are knowledge's. Nothing else is public. No second store, no
broker, no registry: the `analysis` key is the task key's string, and nothing is
registered anywhere. `PromptIdentity` is `(key, fingerprint)`.

    app.kernel.evidence           the pure functions below; RESOLUTIONS,
                                  CONTEXT_CHARACTERS
    app.kernel.prompts            prompt_fingerprint(session, user_id, key, novel_id) -> str
    app.kernel.llm.audit          record_call(..., job_id=None, run_id=None)

`app.kernel.evidence` (pure; module names are the builder's):

    content_hash(text) -> str
    resolve_quote(normal_text, quote, prefix=None, suffix=None) -> Resolution   # §7
    def schema_fingerprint(schema) -> str
    def configuration_hash(resolved: ResolvedProvider) -> str

`app.capabilities.knowledge.evidence` (the row writer; internal to knowledge):

    async materialise_scenes(session, user_id, scenes) -> Sequence[SourceVersion]
        # dedup by (user_id, scene_id, content_hash); every span of the scene is
        # re-resolved against the live version, whatever row it cites; never
        # commits
    async attach_evidence(session, user_id, version, resolved) -> Sequence[EvidenceSpan]
        # writes the spans of findings already filed; the caller links them in
        # the same transaction
    async spans_with_sources(session, user_id, span_ids)
        -> Sequence[tuple[EvidenceSpan, SourceFacts]]
        # SourceFacts is (content_hash, scene_id), never the manuscript text:
        # what the findings read model needs. Knowledge's own read; no
        # capability reaches another capability's table.
    async start_run(session, user_id, *, job: Job | None, analysis, novel_id, versions,
                    prompt: PromptIdentity | None, schema: dict,
                    resolved: ResolvedProvider | None,
                    ) -> AnalysisRun
        # writes the run and its run_sources rows. For a run with a provider,
        # prompt and schema are required arguments (§14, rule 2); a deterministic
        # run passes prompt=None and resolved=None and refuses a provider. job is
        # the lane's row when the lane drives the run, None otherwise.
    async run_for_job(session, user_id, job_id) -> AnalysisRun | None
        # the idempotency look
    async finish_run(session, run, outcome) -> None

Three rules hold for every row-writing function, the ones every
`ScopedRepository` already keeps (`app/kernel/db/base.py:44-69`): the caller's
session and user id, the caller's transaction — nothing here commits — and
values in, rows out. The kernel's four are pure: values in, values out, no
session.

### 8.2 Who writes, who reads

| Table | Written by | Read by |
|---|---|---|
| `source_versions` | knowledge's `evidence` module only | knowledge's findings read model and, later, the library retrieval block; the anchor block through a knowledge port or after the move |
| `evidence_spans` | knowledge's `evidence` module only | knowledge's findings read model; later the anchor API |
| `analysis_runs`, `run_sources` | knowledge's `evidence` module only | knowledge; later the stats and cost read (ROADMAP 2.8), through a knowledge port or after the move |
| `finding_evidence` | knowledge's repository | knowledge's findings read model |
| `consistency_findings.run_id` | knowledge's repository, at filing | knowledge |
| `llm_calls.job_id`, `.run_id` | `record_call`, as today the one writer | the settings read; later the run query |

No capability issues a statement against another capability's table: knowledge
reads and writes its own foundation tables, and the kernel holds only the pure
functions. Knowledge imports the kernel; the kernel imports no capability;
writing's only change is that its `body_version` becomes the kernel's
`content_hash`. `llm_calls.run_id` is a value, no FK, the `novel_id` pattern:
the audit names the run without a kernel reference to a capability's table.

### 8.3 The read model

`GET /api/knowledge/novels/{novel_id}/findings`
(`app/capabilities/knowledge/router.py:286`) is an existing endpoint; its
`FindingRead` (`app/capabilities/knowledge/schemas.py:230-238`) gains:

    run_id:   UUID | None
    evidence: list[EvidenceRead]
      quote, prefix, suffix, scene_id, source_hash, resolution

`resolution` is the reported state of §6.5 (derived `stale` included);
`source_hash` is the cited version's `content_hash`, to compare with a scene's
`body_version`. The derived `stale` needs only the novel's scene ids — a kernel
contract, read scoped — and writes nothing.

The endpoint can no longer serialize the row: today it answers
`FindingRead.model_validate(finding)` (`router.py:298`), which cannot fill a
list from the ORM row. The service composes the read — the findings page, one
`spans_with_sources` call over their span ids through `finding_evidence`, and
the derived `stale` from the scene ids — and builds `FindingRead` from that
composition; §10.3 pins it. `create_many` returns the rows it filed, so the
caller knows which findings own spans and which summaries the dedup skipped
(§9.2). The typed client is regenerated with `just generate`; no UI code reads
the new fields in this wave. The dock's finding card is unchanged.

### 8.4 Placement today, and under way A

The foundation is knowledge's in this wave, under the spec's own rule: kernel
domain **once two capabilities use them**, and the capability's own until then
(spec §3; concept §9.6 and ADR-105 point 3 state the first half). Knowledge is
the only consumer. The kernel keeps the pure pieces — `content_hash`, which
writing already imports, `resolve_quote`, which the later anchor block needs,
and the two fingerprints — because they hold no table and one home serves both
sides of any later move. The four tables and their writer are
`app/capabilities/knowledge/models.py` and knowledge's `evidence` module
(§8.1).

The timing is longer than this document first assumed, and that is now the
argument. The next block (concept §17 step 3, the library retrieval baseline)
adds document source versions to the same knowledge-owned table, still inside
knowledge. The second *capability* is writing's scene sources and text anchors
(concept §9.6, §13; the analysis display is §17 block 8's surface), named but
not placed in §17's order. The spec's trigger is therefore not met in this wave
or the next. Spec §3 is the authority on structure (AGENTS.md), so the letter
wins: a kernel placement would be a deviation of unknown length, and the tables
move to the kernel when a second capability actually uses them, with that
consumer's shape known.

The cost of that later move is small by construction: the tables name no other
capability's table, `source_versions.scene_id` is a value (Q2),
`llm_calls.run_id` and `consistency_findings.run_id` are values with no FK
(§6.3, §6.4), and the pure functions already sit in the kernel. Knowledge's
imports keep working through the move; if writing arrives before it, writing's
port is defined by that block and implemented by knowledge, the table's owner
then. The price, stated: `consistency_findings.run_id` is a value, not a
reference, in both regimes, so the database cannot enforce that the named run
exists — the transaction that writes the finding writes its run, and no path
deletes a run alone (§6.4).

**Way A is decided (2026-12-01, confirmed 2026-12-03).** `entities`,
`entity_relations`, `entity_suggestions`, `consistency_findings`, `documents`
and `chunks` move to the same
`app/capabilities/knowledge/models.py`, and no kernel module may name a
capability's table. Nothing changes for the foundation: its four tables and
`finding_evidence` are already knowledge's, `consistency_findings.run_id`
stays a value in both regimes, and `document_id` is an FK with `CASCADE`
(§6.6). Way A's boundary tests hold unchanged: no capability's
production code imports another; no kernel module imports a capability
statically; `needs` is untouched — knowledge resolves no port through the
foundation.

What this design deliberately does **not** do: put the tables in the kernel
before the second consumer, or add a `SourceStore` port now. Q6 confirmed the
placement on 2026-12-03: knowledge owns the tables, the kernel keeps the pure
functions, and the port is the later block's design.

## 9. Runtime

### 9.1 At-least-once, one retry, one run

The lane may run one handler twice for one job: a handler that raises before its
commit earns the re-run, and a process dying between a handler's commit and its
outcome write has its row requeued whole by the stale sweep
(`worker.py:31-39`; `runtime.py:40-71`). With a run row, a naive handler would
create a second run on the re-run and fail on the unique `job_id` after the
work was done. The handler's first act is therefore the look:

    run = await run_for_job(session, job.user_id, job.id)
    if run is not None:
        return run.outcome            # committed before; only the outcome write died

- First attempt fails before its commit: nothing is written, no run exists, the
  retry starts clean — a failed job writes no run row, as it writes no audit
  row (the bounded-prompts design's D3).
- First attempt committed, the outcome write died: the re-run finds the run,
  returns its `outcome`, makes no second provider call, files nothing twice.
- Every write still rides one terminal commit: versions, run, links, findings,
  spans, audit rows. Progress stays the lane's (`report`).

### 9.2 The check, step by step

PR 1 adds the bold lines to `check_consistency` (`jobs.py:443-557`); the
prompt and the answer are unchanged in PR 1.

1. **The idempotency look** (§9.1).
2. Read novel, chapters, entities — as today — and the **scene rows** of those
   chapters (today the job reads only their join, `jobs.py:302-312`).
3. **`versions = await materialise_scenes(...)`** for every scene of every
   chapter in the groups that will be sent. Skipped chapters are never
   referenced, so they leave no version.
4. **`run = await start_run(...)`** with the task key, the novel, `versions`,
   the prompt identity (`prompt_fingerprint` at the job's scope) and
   `FINDINGS_SCHEMA`; flush.
5. Render, ask, audit — as today, **with `job_id`, `run_id` and `prompt_key` on
   every `record_call`**. The extraction job passes `job_id` too.
6. File findings **with `run_id`** — as today, deduped by pending summary.
7. **`finish_run(run, outcome)`**, `report(100)`, commit.

PR 2 changes what is asked and filed:

- `FINDINGS_SCHEMA` items gain `"quotes": [{"quote": string}]`, required in the
  schema sent. The bundled template asks for the readings verbatim
  (`app/capabilities/knowledge/prompts.py:81-97`).
- `parse_findings` **tolerates an answer without `quotes`** — an override saved
  before this wave still asks for `{summary, detail}` and its answers must keep
  running. A missing key is no evidence offered; a present key is validated — a
  value that is not a list offers no evidence, and a quote that is blank, not a
  string or over `MAX_QUOTE_LENGTH = 2_000` is **dropped from its finding and
  counted as unresolved** — not the finding, not the run. The model did find
  the contradiction; one malformed quote must not discard the analysis (concept
  §9.2 step 3; §13). An answer that is not JSON, or an item without a summary,
  still fails the job as today.
- **Resolution is per group; span writing is per filed finding.** For each
  finding, while its group's answer is at hand, each quote is resolved against
  the normal forms of that group's scene versions, in reading order; the first
  scene in which it resolves uniquely names the version. The resolutions ride
  the parsed finding and no span is written yet. `create_many` then files and
  **returns the rows it filed** — not the summaries it skipped — and only for
  those rows `attach_evidence` writes the spans and knowledge's repository
  links them, inside the same transaction (§6.2). Resolution still happens
  before the cross-group dedup, so a quote is never searched in a group that
  did not produce it; because no span precedes the dedup, a re-click on the
  same summary adds no span for a finding it did not file.
- `outcome` gains `run_id`, `unresolved_quotes` and `deduplicated_quotes`
  (amended 2026-12-03 with the plan). `unresolved_quotes` is the literal count
  of **every quote that created no evidence** — the dropped quotes and the
  offered well-formed quotes that wrote no span, the quotes of findings the
  summary dedup skipped included:
  `unresolved_quotes = dropped_quotes + offered well-formed quotes − spans
  written`. `deduplicated_quotes` is the subset the summary dedup skipped:
  `deduplicated_quotes = well-formed quotes on skipped findings`. Together they
  keep the rate a number from the first real run, not an impression, and name
  its dedup share.
- The fake's check answer carries `quotes` equal to its two readings
  (`fake.py:207-224`: `match.group(0)` of each); `summary` and `detail` stay
  byte-identical, so every existing assertion holds.

The content-bound contract that keeps a re-voiced prompt honest
(`prompts.py:191-217`) binds the purpose line and the marked payloads, not the
answer wording, and is unchanged.

### 9.3 Reproducibility

| Fact | Recorded as | Why this and not more |
|---|---|---|
| Prompt | `prompt_key` + `prompt_version` = SHA-256 over the sorted `(key, effective source)` pairs of the key's include closure, each source picked by the chain (`rendering.py:399-410`) | An override is replaced in place (`prompts/models.py:131-175`); the fingerprint is the only stable identity of the prompt's sources. The rendered text is audited per call (`llm_calls.prompt_text`, capped at 64 KB, `audit.py:34-43`), but it differs per run by the manuscript text — which the input versions cover |
| Schema | `schema_version` = SHA-256 of the schema as canonical JSON (`sort_keys`, compact separators) | One schema holds the ask and the check (`jobs.py:90-128,221-242`); its fingerprint identifies both |
| Model | `provider_kind`, `model`, `model_config` (temperature, request timeout, output profile, reserved tokens, context window and output ceiling), `model_config_hash` over those with kind and model | What shapes the request; the endpoint and the key are neither |
| Provider-side revision | `model_revision` = NULL | No adapter captures one (`openai_chat.py:204-212`); NULL is "led as unknown, not guessed" (concept §14.2) |
| Input | `run_sources` → immutable versions | The exact stored text; the normal form is a function of it |

The prompt's non-versioned context — the canon entity list and the chapter
titles — is not a source version; it is recorded in the run's audit rows'
`prompt_text` (`llm_calls`, capped at 64 KB, `audit.py:34-43`), linked by
`run_id`. That is this wave's reproducibility bound: the scene text is
versioned, the rest of the rendered prompt is audited. A versioned canon input
is a later block's.

With the input versions, the prompt fingerprint, the schema fingerprint and the
configuration hash, a run is reproducible in everything the product controls;
the provider's own variance is bounded by the recorded temperature.

### 9.4 What works without a provider model

- Materialisation, dedup, retention, resolution, the re-check and every
  fingerprint: no provider is involved. They run against strings and rows —
  the pure functions in the kernel, the row writer in knowledge.
- The consistency check without a configured provider. **Until the way-C
  design's PR 1**, it runs on the fake — the cascade's floor
  (`resolution.py:9-10,205`) — and its run says so: `provider_kind` `fake`,
  `model` `fake`. A fake run is never evidence of production quality (ADR-105
  constraints); the row lets every reader exclude it. **After that PR** (the
  2026-12-02 way-C design, `real-ai-without-fakes-design.md`, outside the
  repository at this date, §5.1–5.2 and §6), no `fake` serves unless the
  development switch `NARRE_ALLOW_FAKE=1` is set: an installation with no
  provider is refused at enqueue with 409 `llm-not-configured`, the runner
  keeps the same check as its race guard, and the job ends as a failed, named
  row — no run is written. This wave builds neither the floor nor the switch;
  whichever stands when its PR 1 lands is what its E2E runs under.
- A deterministic analysis (readability, later) is a run with
  `provider_kind = NULL` and no prompt: the table takes it without change.
- The E2E leg runs on the fake provider at the boundary — as every suite does,
  under the way-C switch once that PR 1 is in.

## 10. Tests and proof

### 10.1 The E2E leg — Lane A owes a new one

The developer half of this wave is infrastructure: it owes integration tests
against the real Postgres, never an E2E (rule 2; `TESTING.md:8-15,153-154`).
The wave still owes a new leg because it changes what a user-reachable path
produces: the dock's check. The leg drives that path through the real UI and
asserts the new truth at the API the UI uses and in the database — the suite's
own proof style ("the database carries exactly what the faces claimed",
`test_knowledge_flow_e2e.py:82-85,180-206`).

`app/capabilities/knowledge/e2e/test_evidence_e2e.py`, real browser, real API,
real Postgres, the fake provider. Seeding and the two edits go through the
suite's API helpers (the scene PUT is the autosave's own door,
`useAutosave.ts:134-140`); the check itself is clicked in the dock.

1. **A check leaves its run and its input** (PR 1). Two chapters, one scene
   each, contradicting readings. Click „Konsistenz prüfen"; the finding card
   shows summary and detail as today. Then one `analysis_runs` row whose
   `job_id` is the polled job, with `prompt_version`, `schema_version`,
   `model_config_hash` set and `provider_kind` `fake`; two `source_versions`
   rows whose `content_hash` equals each scene's `body_version`; two
   `run_sources` rows; an `llm_calls` row with `job_id`, `run_id`, `prompt_key`.
2. **A re-run on unchanged text adds no version** (PR 1). Click again: a second
   run, still two versions, the finding not stacked.
3. **The quotes resolve** (PR 2). `evidence` holds `Mira ist 34` and
   `Mira ist 37`, both `current`, each on its scene.
4. **A new version shifts; nothing is carried over** (PR 2). Put a sentence in
   front of the first reading; click again. The finding stays pending, its first
   span reads `shifted` and its second `current`; a third version exists and the
   first two are unchanged; the cited `source_hash` differs from the scene's
   new `body_version`. The re-click files no finding, so it writes no span:
   `evidence_spans` still holds exactly two rows, none unlinked.
5. **A deleted reading goes stale** (PR 2). Remove the first reading; click
   again. The fake files nothing new; the finding stays, its first span `stale`.
6. **A repeated quote creates no evidence** (PR 2). A book whose first scene
   carries `Mira ist 34` twice and whose second carries `Mira ist 37`: the
   finding has one span and the outcome names one unresolved quote.
7. **A deleted scene reads stale** (PR 2). Delete the second scene through the
   writing API: its span, `current` until now, reads `stale` from the read model.

The leg uses the dock's own settle (`expect(..., timeout=SETTLE_TIMEOUT)`), no
sleep; axe runs on the unchanged card as the flow test does.

### 10.2 Integration tests — pure functions and the writer

The pure functions live in the kernel and are its tests
(`app/kernel/tests/test_evidence.py`): `content_hash` equals writing's stamp
for the same text (one function, two callers); `resolve_quote` exact;
whitespace-folded (line break, tab, U+00A0, U+2007, U+202F); several hits
separated by context; still ambiguous; not found; empty refused; every resolved
offset pair satisfies `N[start:end] == quote`; an edited schema changes
`schema_fingerprint`; an edited temperature changes `configuration_hash`.

The row writer is knowledge's and is tested against the real Postgres through
the knowledge conftest (`app/capabilities/knowledge/tests/conftest.py:1-25`) in
`app/capabilities/knowledge/tests/test_evidence.py`:

- `materialise_scenes`: one row for one content; the same content again answers
  the same row; changed content adds a row; a rolled-back transaction leaves
  none; another user's version is the scoped absence.
- The re-check: one test per row of the §6.5 table; unchanged content leaves
  every state as it was; a scene that goes A→B→A re-checks its span against A
  again and returns it to `current`, though no new version was created.
- `start_run`: row and links; `run_for_job`; `finish_run` writes `outcome` once;
  a second `start_run` for one job is refused by the unique constraint.
- The prompt fingerprint: a global override changes `prompt_version`, a
  novel-tier override changes it at the novel's scope only, an included key's
  override changes it; the fake's run has `model_revision` NULL.
- `record_call` carries `job_id` and `run_id`.

### 10.3 Knowledge tests — `test_consistency.py`

- The outcome carries `run_id`, `unresolved_quotes` and `deduplicated_quotes`
  (amended 2026-12-03 with the plan); the existing result-dict assertion
  (`test_consistency.py:288`) changes with it. Four tests pin the two
  counters: the outcome test
  (`test_the_outcome_carries_the_run_and_both_quote_counters`), the separate
  dedup-counter test (`test_the_outcome_counts_deduplicated_quotes_separately`),
  the job-level malformed-quote test
  (`test_a_malformed_quote_drops_only_itself_in_the_job`) and the
  old-override test (`test_an_old_override_answer_still_files_its_finding`).
- The parse: an answer without `quotes` files findings without evidence; a
  blank, non-string or over-long quote is dropped, counted in
  `unresolved_quotes`, and its finding still files; an item without a summary
  still fails the job.
- `create_many` returns the rows it filed, and a second run on the same summary
  writes no span for the skipped finding — the orphan case §9.2 closes.
- The idempotent re-run: after an outcome write that dies, the re-run makes one
  provider call, one run, one set of findings.
- `list_findings` composes `run_id` and `evidence` with the states from the
  findings, `spans_with_sources` and the scene ids; another user's finding is
  still the scoped absence (`:525`); a finding filed before the wave reads
  `run_id: null`.
- The fake's check answer carries `quotes` equal to its readings — pinned in
  `app/kernel/tests/test_fake_provider.py`, which lives in the kernel suite (the
  file is not under `knowledge/tests/`).

### 10.4 Writing

`test_scenes.py` pins `body_version == content_hash(body)` beside the stamp
tests that exist (`test_scenes.py:277-330`). No behaviour changes.

### 10.5 Gates

| When | Command | Scope |
|---|---|---|
| per task | `just check` | lint, types and the brand invariants (repo-wide) |
| inner loop | `just test-file app/kernel/tests/test_evidence.py` | the pure functions |
| inner loop | `just test-file app/capabilities/knowledge/tests/test_evidence.py` | the row writer, one file |
| inner loop | `just test-file app/capabilities/knowledge/tests/test_consistency.py` | one file |
| after a revision | `just test-file app/kernel/db/tests/test_migrations.py` | the four revision gates |
| inner loop | `just test-e2e-file app/capabilities/knowledge/e2e/test_evidence_e2e.py` | the leg, one file, no resolver |
| the capability's leg | `just test-e2e knowledge` | knowledge's whole suite |
| after any response-model change | `just check-generated` | the OpenAPI document and the typed client are current (`justfile:234`; CI runs it in `.github/workflows/_lint.yml`) |
| before each whole-branch review | `CI=true just verify all` | once, read |
| per task group | `just verify` | see below |

Both PRs touch `app/kernel/`, which `scripts/affected.py` treats as a shared
surface (`:39-50`): `just verify` resolves every one of the seven suites, so
`verify` and `verify all` coincide here. Both PRs change the findings response,
so `just generate` rides each commit that touches it and `just check-generated`
is the gate that catches a forgotten client. The revision gates ride
`just test`. No gate is added; a gate counts only when its output was read.

## 11. Risks and their mitigations at the cause

A risk is fixed where it arises or excluded from the wave; none is documented
and carried.

| Risk | Mitigation at the cause |
|---|---|
| Models misquote — whitespace, quote marks, paraphrase — and findings end up without evidence | Only whitespace is folded (§7), so the tolerant match is the concept's step 1 and nothing more. The schema asks for verbatim readings. A malformed quote is dropped and counted, never the finding or the run (§9.2). The run counts `unresolved_quotes`, so the rate is measured from the first real run. What is not done, on purpose: fuzzy matching — it would invent evidence |
| The same sentence stands in two scenes of a group, so the quote resolves uniquely in both | The first scene in reading order names the version (§9.2). The price, taken deliberately: the span may name the earlier scene, and the finding's other quote usually disambiguates. Counting it `ambiguous` instead would lose evidence for every repeated stock sentence |
| A re-click resolves quotes for a summary the dedup skips, leaving spans no finding owns | Resolution precedes the dedup, but no span does: `create_many` returns the rows it filed and only those get spans (§9.2); the E2E's second click pins the span count (step 4) |
| An override saved before PR 2 produces answers without `quotes`; a strict parse would fail every such user's check | The parse tolerates the missing key; a test pins an override-shaped answer |
| A dead outcome write makes the re-run create a second run and fail on the unique `job_id` after the work was done | The handler's first act is `run_for_job` (§9.1); a knowledge test drives the stranded path: one provider call, one run |
| Two hash functions over scene text drift apart | One function: writing's `body_version` becomes the kernel's `content_hash`; a test pins the equality |
| Versions multiply: every check copies scene texts | Only scenes actually sent are referenced; dedup keeps one row per distinct content per scene; the E2E leg's step 2 proves a re-run adds none |
| The re-check grows with the spans on a scene | It runs inside the job's transaction, never in a request (rule 3): spans × the length of one normal form, at novel scale negligible |
| A delete path forgets to mark evidence stale | Nothing is written on delete: the read model derives `stale` from the scene's absence (§6.5) |
| `jobs.result` and the run's `outcome` disagree | One writer in one transaction; the product never reads `jobs.result` |
| Installed databases meet five tables and three columns | Additive revisions; the four revision gates already run in `just test`; no data move (ADR-103 D8) |
| Way A moves `consistency_findings` and `documents` under knowledge and breaks a kernel reference | The foundation's tables name neither (§8.4); `llm_calls.run_id` and `consistency_findings.run_id` are values, not references; `document_id` is an FK either way (§6.6) |
| The foundation grows a capability's table into the kernel before its second consumer | It is knowledge's, per spec §3; the only kernel additions are the four pure functions (`content_hash`, `resolve_quote` and the two fingerprints), which hold no table (§8.1, §8.4) |
| PR 2 lands before the formatting wave's reader and grows a second normal form | PR 2 waits for that wave's second commit (§12); the resolver takes the normal form as a string, so exactly one evidence call site touches the reader |
| The fake's new answer shape breaks the suites that pin it | `summary` and `detail` stay byte-identical; `quotes` is additive; `app/kernel/tests/test_fake_provider.py` gains the contract |
| Deleted-scene text survives in versions | Bounded by design: versions go with the novel and the user by cascade; no export carries them; and the audit already keeps the prompt text of every call, capped at 64 KB per column (`app/kernel/llm/audit.py:34-43`). Q2 decided the retention: versions survive with the novel |

## 12. Seams and commits

Two PRs, three commits, sequential to `main`; each PR is honestly usable alone.
The placement is Q6's: the seams below use knowledge's module. PR titles are
plain sentences. PR 1 carries commits 1–2, PR 2 carries commit 3.
Amended 2026-12-03 with the plan: the design and the four rules came with
specification PR **#1190**; commit 1 is the plan's preflight — the plan moved
into `docs/superpowers/plans/` and this dated amendment — and commit 2 the run
record, both in PR 1. The evidence seam stays commit 3.
The design record is not a seam — it has no surface, no retired code and no
leg (`AGENTS.md:160-164`); the two implementation tasks are the two seams, the
run foundation and the evidence, and each lands with its own code and proof,
never as a cleanup task at the end.

| # | Commit | Content | Proof |
|---|---|---|---|
| 1 | `chore(docs)` — PR 1 | The plan moved into `docs/superpowers/plans/` and this design was amended, dated (§9.2 and §10.3's two counters, this §12 provenance): the design and the four rules had come with specification PR **#1190**, and the way-A status line was corrected in its own plan record | static checks |
| 2 | `chore(evidence)` — PR 1, the run record | `SourceVersion`, `AnalysisRun`, `run_sources` in `app/capabilities/knowledge/models.py`; revision 1; `llm_calls.job_id`/`run_id`; `consistency_findings.run_id`; the kernel's `content_hash`, `schema_fingerprint`, `configuration_hash`; knowledge's `materialise_scenes`, `start_run`, `run_for_job`, `finish_run`; writing's `body_version` delegates; the check's **bold lines** of §9.2; `FindingRead.run_id` + `just generate`; kernel, knowledge and writing tests; E2E steps 1–2 | §10.5 |
| 3 | `feat(knowledge)` — PR 2, findings quote their passages | `EvidenceSpan` + revision 2; the kernel's `resolve_quote`; the re-check; knowledge's `spans_with_sources`; `finding_evidence`; `quotes` in the check's schema, template and parse; the fake's contract; `attach_evidence`; `FindingRead.evidence`; kernel and knowledge tests; E2E steps 3–7 | §10.5 |

Commit 2's `User-visible:` line: none — no user can observe it, which is why it
is a hidden type. Commit 3 changes the bundled consistency prompt that the
prompt editor shows in its read-only pane (`PromptEditor.tsx:287-291`): it asks
for each contradiction's readings as their own field. Its line: *the
consistency check's bundled prompt, shown in the prompt editor, now asks for
each contradiction's readings as their own field.* (The API's `evidence` field
is not user-visible in this wave, the finding card is unchanged (§8.3), and the
detail was asked for quoted readings before; the line claims only the prompt
text a user can read.)

**Order.** PR 1 has no dependency beyond `main`. PR 2 builds on the kernel
reader of the formatting wave's second commit (its §14) and follows it; if that
wave is later, PR 1 still lands first and alone.

**Not in this wave's PRs** — each is its own block's seam, and none may ride
along:

- the extraction job on versions, runs or quotes (kanon block, with the accept
  path rule 1 gates);
- a finding card or an editor that shows a span (the text-anchor block, after a
  Stitch round);
- document versions, chunk offsets, an embedding profile on a run (retrieval
  block);
- `Statement`, `ReviewDecision`, `MergeRecord`, a runs read endpoint, an export
  of evidence (kanon block; ROADMAP 2.8; interchange contract 2.5);
- any gold set, judge or harness (blocks 3 and 5).

## 13. Success criteria

Concept §18, as this wave can prove it:

- EvidenceSpans lie entirely within the referenced source version — the
  resolver is the one producer of offsets; pinned over the fixtures.
- Unresolvable quotes create no evidence — `NotFound` and `Ambiguous` write
  nothing; a malformed quote is dropped and counted, never the finding; E2E
  step 6.
- No silent carry-over to another source version — E2E step 4: the span keeps
  its cited version and hash.
- A span exists only for a finding that was filed — the second click resolves
  quotes but writes none (E2E step 4).
- Cross-user leaks: null — the scoped-absence tests in §10.2 and §10.3.
- `fake` is not a production profile — the run names the kind; unchanged.
- No automatic canon merges; manuscript scenes are no part of library
  retrieval — nothing in the wave touches either; the existing suites hold.

And this wave's own: one job, one run, one provider pass (§9.1); every check
run comparable by input, prompt, schema and configuration (§9.3).

## 14. The four rules — in force since 2026-12-03

> **Decided.** The owner approved the four rules on 2026-12-03 (Q3, §15), with
> the three statements spec §8 demands (concept §6.4; `ADR-105`, Decision 8).
> They are standing rules 6–9 in `docs/_shared/CONSTRAINTS.md`; §14
> states them for this building block in the wording CONSTRAINTS carries. Nothing
> in §6–§12 changes because they are in force: this wave builds the foundation
> the rules bind, and no accept path is gated here.

**Rule 1 — Newly accepted statements need evidence or an explicit user origin.**

- *Cut here:* the foundation delivers what a gated accept can demand — a span
  with a state and the version it cites. **No accept path is gated in this
  wave.** The only model-driven accept path today takes suggestions from an
  extraction whose schema has no quote (`jobs.py:97-128`;
  `knowledge/service.py:595-634`), so a gate now would refuse every suggestion
  accept; the hand-made create path has the user as its origin. The kanon block
  converts the extraction to quotes before or with the first gated accept, adds
  the explicit origin to the hand-made paths, and classifies the stock once — a
  classification job through the jobs table, never a revision (ADR-103 D8).
- (1) *Failure prevented:* unsubstantiated canon taken as truth — an entity
  accepted from a proposal no passage supports is indistinguishable in the canon
  from one the text carries.
- (2) *Effort per change:* every new accept path supplies or resolves evidence,
  or names the origin explicitly — one evidence call per producer, one origin per
  hand-made path; the stock classified once.
- (3) *Cheaper alternative:* evidence optional, unverified entries visibly
  marked — which the read model gives now (`evidence: []`).
- *In force:* no accept path is gated in this wave; rule 1 binds the kanon
  block, which converts the extraction to quotes before or with the first gated
  accept and classifies the stock once. Nothing in this wave is removed.

**Rule 2 — Prompt and schema version are mandatory metadata for new analyses.**

- *Cut here:* every new LLM run records `prompt_key`, `prompt_version`,
  `schema_version`, `model`, `model_revision` and `model_config_hash`; a
  deterministic run records the schema fingerprint too and leaves only the
  prompt half empty. For a run that uses a provider, `prompt` and `schema` are
  **required arguments of `start_run`** and the model facts come from the
  required resolved provider, so a producer that uses the helper cannot omit
  them: a run that rendered a prompt is not written without its key and
  fingerprint, and no run — LLM or deterministic — is written without a schema
  fingerprint. A deterministic run passes `prompt=None` and `resolved=None`,
  records NULL in those fields and keeps its `schema_version` (§6.3); it keeps
  `job_id` when the lane drives it. Runs and calls from before read as
  `unknown` (NULL). Old data is marked, not guessed.
- (1) *Failure prevented:* two runs that differ in prompt or schema compare as
  equal, and a prompt override — replaced in place, no history — changes every
  later result with no stable version to tell the two states apart. The audited
  prompt text shows what was sent per call (§9.3), but a capped text is not a
  comparable identity.
- (2) *Effort per change:* one call per producer; the kernel computes the
  fingerprints, a changed template or schema changes nothing else.
- (3) *Cheaper alternative:* only the prompt key and one configuration hash —
  which cannot say whether a prompt edit or a schema edit moved a result; the
  saving is two nullable columns.
- *In force:* the columns and the typed arguments are the rule's mechanism, and
  the consistency check records them. A producer that writes runs without the
  helper violates rule 2 — a review finding. (The extraction job keeps its audit
  rows and names its job; it has no run in this wave, so it records no prompt or
  schema version on a run.)

**Rule 3 — A model or method change needs a versioned gold set.**

- *Cut here:* the foundation produces what a gold set is scored against — runs
  with recorded inputs and configuration — and no gold set exists yet (blocks 3
  and 5). **No model or method decision is taken in this wave**; the change to
  the check's prompt is a contract change that evidence needs, not a
  comparison.
- (1) *Failure prevented:* optimisation by taste and overfitting to the cases at
  hand.
- (2) *Effort per change:* curate cases, freeze splits, archive runs — per
  model or method decision, not per code change.
- (3) *Cheaper alternative:* a small blind A/B check without permanent
  infrastructure.
- *In force:* blocks 3 and 5 must bring the gold set their model or method
  decision is scored against; this wave's runs are what they are scored with.

**Rule 4 — Quality is measured before adoption.**

- *Cut here:* as rule 3 — nothing is adopted here whose quality a metric could
  measure; the evidence path is proven by tests. In force, it binds from block
  3 on.
- (1) *Failure prevented:* expensive regressions noticed only by users.
- (2) *Effort per change:* harness and artefacts maintained per adoption.
- (3) *Cheaper alternative:* adoption with limited rollback and observation.
- *In force:* as rule 3.

**Where the rules live** (Q3): as standing rules 6–9 in
`docs/_shared/CONSTRAINTS.md`, in this section's wording, with the origin
"design §14, ADR-105" and the date 2026-12-03. The form exceeds the spec's target
of at most five rules; the deviation is recorded in spec §8 and in the
constraints page, as ADR-105's review trigger foresaw.

## 15. Owner decisions

The owner decided these on 2026-12-03; each answer is in force.

- **Q1 — Content hash of a scene version** (concept §19; the formatting wave
  recommends the same): **the stored text**, with its markers.
  `content_hash(text)` is `sha256(text.encode("utf-8")).hexdigest()` — today's
  `body_version` function (`writing/service.py:146-151`) moved to the kernel.
  (a) The version is then exactly the bytes that were read — exportable,
  mappable to the editor through the N → stored map. (b) The hash is the stamp
  the editor already carries back on every save, so "the scene I am looking at
  is the version this evidence names" is one string comparison on the client.
  (c) Dedup holds where it matters: unchanged text is one row. The price, taken:
  a formatting-only edit yields a new version when a run next references the
  scene — and its spans re-check as `current`, because N did not move. A hash
  over the normal form would merge two different stored texts into one version
  whose stored bytes are then ambiguous; the formatting wave's N3 also keeps N
  out of storage.
- **Q2 — A deleted scene's versions**: **they survive the scene and go with the
  novel.** The finding survives a scene's deletion today; a finding whose
  evidence vanished is a claim nobody can check. An import skips a chapter whose
  title and prose already match (`interchange/engine.py:707-709`); a landed
  revision replaces every scene of its chapter with new ids
  (`:303-313,718-725`), so cascading would erase a chapter's evidence on every
  landed revision, unchanged prose or not. Such a re-import makes the spans
  `stale` anyway — their `scene_id` is gone (§6.5) — so what the surviving
  versions preserve is the quote and the text it came from, not currency. The
  text is not a new residue: every prompt's full text already sits in
  `llm_calls` (`audit.py:34-43`). Deleting the novel deletes everything by
  cascade.
- **Q3 — The four rules** (§14): **all four are approved and in force since
  2026-12-03.** They are standing rules 6–9 in `docs/_shared/CONSTRAINTS.md`, in
  §14's wording; the exceedance of the spec's ≤ 5 target is recorded as a
  deviation (spec §8, ADR-105).
- **Q4 — Evidence on the finding card**: **server-side only in this wave.** The
  API carries the evidence (§8.3); the card and the editor anchors get their
  Stitch round later, one round for both, because the text-anchor block needs the
  same round for the editor and one round is cheaper than two.
- **Q5 — Order against the formatting wave**: **PR 1 lands first, alone; PR 2
  follows that wave's second commit**, which creates the kernel reader. PR 1 has
  no dependency beyond `main`.
- **Q6 — Where the foundation lives, with one consumer**: **knowledge owns the
  four tables** (`source_versions`, `analysis_runs`, `run_sources`,
  `evidence_spans`) and `finding_evidence` in
  `app/capabilities/knowledge/models.py`; **the kernel keeps only the pure
  functions** (`content_hash`, `resolve_quote`, `schema_fingerprint`,
  `configuration_hash`). Concept §9.6 and ADR-105 point 3 make these objects
  kernel domain once two capabilities use them; spec §3 keeps them with the
  capability until then. This wave has one consumer. The next block (concept
  §17 step 3, the library retrieval baseline) adds document source versions to
  the same knowledge-owned table, still one capability; writing's scene sources
  and text anchors (concept §9.6, §13; the analysis display is §17 block 8's
  surface) are the second capability, named but not placed in §17's order. The
  spec's trigger is not met in this wave or the next, so spec §3's letter wins.
  A later move is a table move, not a rewrite: `source_versions.scene_id`,
  `llm_calls.run_id` and `consistency_findings.run_id` are values with no FK,
  and the pure functions already sit in the kernel. The price:
  `consistency_findings.run_id` is a value, not a reference, so the database
  cannot enforce that the run exists.
- **Q7 — Way A's status in the record**: **way A was decided on 2026-12-01 and
  is confirmed on 2026-12-03.** The way-A record's status line is corrected to
  carry the decision with its date; its origin and §6 were right. Q6 is then the
  placement question on its own, and §8.4 reads the same either way for this
  wave: the four tables are knowledge's, and way A moves the six shared ones.

Not touched by this building block, so not decided here:

- **Embedding-profile scope** (concept §19, §10.3): this wave records no
  embedding configuration. The retrieval block records profile and generation
  in the run's `model_config`, as §14.2 of the concept lists; for one user per
  instance the installation-wide and the per-user scope coincide, and that block
  owns the question.
- **Merge recovery** (concept §12, §19): no merge changes here. A `MergeRecord`
  would cite spans; it is designed with the first canon change.
- **Curation of the gold sets** (concept §19): no gold set in this wave.

## 16. Decisions

Two marks: **owner** — decided by the owner, adopted here; **document** — this
document's call, the owner checks it while reading. The seven owner decisions of
§15 are D1, D3, D4 and D12–D15.

- **D1** (owner — Q6) — The foundation's four tables are knowledge's in
  `app/capabilities/knowledge/models.py`, with `finding_evidence`; the kernel
  keeps only the pure functions `content_hash` and `resolve_quote` (plus the
  two fingerprints). Knowledge's `evidence` module is the only writer and its
  read; `llm_calls.run_id`, `consistency_findings.run_id` and
  `source_versions.scene_id` are values, no FK; the shape is the same under
  way A (§5.4, §8.1, §8.4).
- **D2** (document) — A `SourceVersion` is materialised only by a reference,
  inside the referencing transaction, deduplicated by
  `(user_id, scene_id, content_hash)`, immutable, with the novel as its
  deletion unit and its scene as a value (§6.1).
- **D3** (owner — Q1) — The content hash covers the stored text; it is
  `body_version`.
- **D4** (owner — Q2) — A scene's versions survive the scene's deletion and go
  with the novel.
- **D5** (owner, through the concept's D1 and the formatting wave's D4 and M6)
  — Quotes resolve against the marker-free normal form; offsets count in it and
  are derived, never an identity. (Document's detail inside that frame: the
  server cuts prefix and suffix, 32 characters each.)
- **D6** (document) — A span's state is relative to the live version of its
  scene and is written only at creation and at a materialisation of the scene;
  a vanished source reads `stale` from the read model; text edited since the
  last check is a hash comparison, not a state (§6.1, §6.5).
- **D7** (document) — `AnalysisRun` is a domain row tied to its job: one job,
  at most one run, `job_id` unique without an FK, status from the job where a
  job drives it, the run-level facts on the run; `llm_calls` gains only `job_id`
  and `run_id`; `start_run` takes `job: Job | None` and
  `prompt: PromptIdentity | None`, the prompt required for a provider run and
  `None` only for a deterministic one (§6.3, §9.1).
- **D8** (document) — The consistency check is the first consumer: run and
  input versions in PR 1, quotes and evidence in PR 2; a finding's quotes are
  resolved against the group whose answer produced it, before cross-group dedup,
  and written only for the rows the filing accepted; the extraction job and the
  finding card's face are unchanged (§5.5, §9.2).
- **D9** (document) — Reproducibility is a fingerprint of the prompt's effective
  sources over its include closure, a fingerprint of the schema, a
  configuration hash, the rendered prompt in the run's audit rows for the
  non-versioned context, and a revision that is `unknown` where no adapter knows
  one; the bundled prompt asks for verbatim readings; the parse tolerates
  answers without `quotes` and drops a malformed quote rather than the finding
  (§9.2, §9.3).
- **D10** (document) — The proof is kernel unit tests for the pure functions,
  knowledge integration tests for the writer, plus one new leg,
  `test_evidence_e2e.py`, through the dock: run, versions, then
  current → shifted → stale; two additive revisions (five tables, three
  columns) through the four existing gates; `CI=true just verify all` before
  each whole-branch review (§10).
- **D11** (document) — Two PRs, three commits; PR 2 waits for the formatting
  wave's reader; nothing of the later blocks rides along (§12).
- **D12** (owner — Q3) — The four rules, in the cut of §14, are in force since
  2026-12-03 (CONSTRAINTS rules 6–9).
- **D13** (owner — Q4) — The evidence stays server-side in this wave; the
  finding card and the editor anchors get one Stitch round later (§8.3, §12).
- **D14** (owner — Q5) — PR 1 lands first, alone; PR 2 follows the formatting
  wave's second commit (§12).
- **D15** (owner — Q7) — Way A is decided since 2026-12-01, confirmed
  2026-12-03; the way-A record's status line carries the decision (§8.4).

## 17. Left to the builder and the plan

- Module and file names inside `app/kernel/evidence/` (the pure functions) and
  knowledge's `evidence` module; the exact repository methods.
- The walk that collects a prompt's include closure for `prompt_fingerprint`
  (the AST walk `referenced_names` shows the shape, `rendering.py:335-349`).
- The template sentence that asks for verbatim readings, under the
  content-bound contract; the exact `FINDINGS_SCHEMA` wording.
- How the stranded-outcome path is driven in the knowledge test (the lane's
  own tests show the pattern, `test_jobs.py:314-390`).
- The leg's selectors; the scene-PUT helper in the knowledge E2E conftest.
- The revision ids; the index names under the naming convention.
- Whether `checked_*` are updated in place or rewritten by delete-and-insert
  (in place is the intent).

---

## Appendix A — Governance budget

This design proposes no new rule, registry, check script, hook, required field
or mandatory document. The typed arguments of `start_run` are the cheaper
alternative spec §8 names — types — and are not a governance rule. The revision
is ADR-103's approved mechanism; the E2E leg is what Lane A already owes; the
kernel's additions are four pure functions (`content_hash`, `resolve_quote` and
the two fingerprints) with no table, and the four tables are knowledge's under
spec §3's "the capability's own until then". Q6 confirmed that on 2026-12-03;
the kernel alternative would alone have been a deviation. The four rules were
approved on 2026-12-03 (§14, Q3) and stand as rules 6–9 in
`docs/_shared/CONSTRAINTS.md`; their exceedance of the ≤ 5 target is the recorded
deviation (spec §8, ADR-105), and Q6 crosses no new boundary — it applies the
existing kernel/capability line to this wave.

## Appendix B — Verification record (2026-12-02, re-verified 2026-12-03)

Base for the first pass: `narrare/main` `24419d90b` (2026-12-02; the lead's
`a2e93f61` is an ancestor). Every `path:line` was read at `24419d90b`; the
review ran at `573802303`, and the correction passes re-read at `5b9811b74` the
citations a finding touched. The sections below are the record a follow-up
session continues from.

| Section | State | What this pass found |
|---|---|---|
| Header, §1 Intent | checked, corrected | `AGENTS.md` line refs moved (112-115, 160-164); `jobs.py:288-313`; concept §9.3 wording |
| §2 Goals, non-goals, anti-goals | checked | no factual claim beyond the quoted concept; G1–G6 and the anti-goals stand |
| §3 Constraints | checked, corrected | ADR-103 D10 at `:171`, not `:170`; Lane A and seam refs |
| §4 Where main stands | checked, corrected | `engine.py:272-282` (re-pinned to `:303-313,718-725` on 2026-12-03); `useAutosave.ts:157-162`; `jobs.py:288-313`; four revision gates, the fourth the bootstrap/refusal group (`:1461,1502,1628`); status-citation split; note that the formatting wave changes the prose join |
| §5 Approaches | checked, corrected | bare `D3` qualified as the bounded-prompts design's |
| §6 Data model | checked, corrected | four knowledge tables, not three; `run_sources`/`evidence_spans` are the referencing tables; five tables in the risk row; document unique key and exclusive pair |
| §7 Anchor resolution | checked, corrected | `jobs.py:312`; "only evidence call site" qualified |
| §8 Interfaces | checked, corrected | kernel pure functions vs knowledge's writer; `SourceFacts`; `start_run` prompt optional only for a deterministic run; Q6 |
| §9 Runtime | checked, corrected | group provenance for quotes; `D3` citation |
| §10 Tests and proof | checked, corrected | E2E step 6 names both readings; U+2007/U+202F in the whitespace test; `test_fake_provider.py` moved to the kernel suite; `just check` scope; kernel and knowledge test files |
| §11 Risks | checked, corrected | five tables; four gates; read function; one evidence call site; fake-test path |
| §12 Seams and commits | checked, corrected | PR 1 = commits 1–2, PR 2 = commit 3; two seams plus the design record; commit 3's User-visible line names the prompt text the editor shows |
| §13 Success criteria | checked, corrected | malformed quote and the span-only-for-filed-finding invariant added |
| §14 Four rules | checked, corrected | "suggestion accept"; "LLM run"; deterministic `prompt=None`; the extraction job has no run; rule 2's schema half binds deterministic runs |
| §15 Owner decisions | checked, extended | Q6 (placement with one consumer); Q7 (way A's status); Q1/Q2 refs |
| §16 Decisions | checked, corrected | D1 placement, pure functions and the run_id value; D6 live version; D7 prompt optional; D8 group provenance and filed rows; D9 malformed quote; D10 five tables/four gates |
| §17 Left to the builder | checked | `rendering.py:335-349` and `test_jobs.py:314-390` hold |
| Appendix A | checked, extended | Q6 named as a placement confirmation, not a governance rule |

**Correction round, 2026-12-02 (after the review).** The review ran on the
worktree at `573802303`; this pass found `main` at `5b9811b74` (tree
`dcd69e2a`), 47 files ahead. Two cited files under `app/` changed with it:
`app/kernel/db/tests/test_migrations.py`, whose release-snapshot gate moved
from `:551` to `:712`, and whose fourth gate is now cited as the
bootstrap/refusal group (`:1461,1502,1628`) rather than the fresh-replay test,
and `app/kernel/db/migrate.py`, whose `register_models` moved from `:176` to
`:183` (`:176-210` → `:183-219`, and the import-free paragraph to `:188-190`);
both are re-pinned. Every finding was checked against the tree before it was
applied or declined. §8.4 and Q6 now hold under either way-A status; Q7
records the contradiction; §9.4 carries what holds before and after the way-C
design's PR 1.

**Re-review round, 2026-12-02 (five nits).** The fourth revision gate is
re-pinned to the bootstrap/refusal group (`:1461,1502,1628`); §6.1's `active_job`
analogy claims only the id tie-break; §8.4 and Q6 place the foundation in
knowledge, following spec §3 and the corrected block order (the next block is
library retrieval, still knowledge; writing is the second capability, later);
the header's base now spans the three trees; §6.5's hash comparison is "as of
the last check"; Q7 quotes the way-A origin exactly.

**Consistency round, 2026-12-02.** `consistency_findings.run_id` is a value,
no FK (§6.4), so the kernel's finding row names no capability's table; the
revision split, the document FK, the anti-goal, the writer wording, the read
column, the four pure functions, Q6's visibility and its alternative's price,
and the gate label are corrected; the two precision points (analysis display is
block 8's; writing is named, not placed) are in §8.4 and Q6.

**Owner decision round, 2026-12-03.** The owner approved the document and the
seven answers (§15); the four rules entered `docs/_shared/CONSTRAINTS.md` as
rules 6–9. A fresh pass checked every `path:line` at `narrare/main` `318e2db74`
and re-pinned the cited files that had moved since `5b9811b74`
(`writing/service.py`, `writing/schemas.py`, `app/kernel/contracts/novel.py`,
`app/kernel/contracts/knowledge.py`, `app/kernel/interchange/engine.py`,
`web/lib/words.ts`, `scripts/affected.py`,
`writing/tests/test_scenes.py`).

**Decided by the owner on 2026-12-03:** Q1–Q7, in §15; §16 carries them as D1,
D3, D4 and D12–D15.

**Still open for the plan/builder:** the read function's exact name and shape;
the `attach_evidence` argument shape; the document-version unique-key form; the
scene-PUT E2E helper; revision ids and index names; whether `checked_*` update in
place (the intent).

*Drafted 2026-12-01 (plan session); verified 2026-12-02 against `narrare/main`
`24419d90b`, with the corrections above; approved by the product owner on
2026-12-03. The plan follows (superpowers:writing-plans).*
