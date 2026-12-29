# AI Evaluation Suite Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A versioned, redistributable fixture set and one lean harness give the first descriptive measurement of three knowledge tasks — entity extraction, the consistency check and the entity interview — on the current execution path, together with a small blinded human sample for rewrite. Every technical path is proved without cost, no model is called before its own approval, nothing in the product changes, and no external endpoint can be reached.

**Architecture:** `scripts/ai_eval/` is a developer tool. Its core imports nothing from `app/`: two closed contracts (the local record and the public projection) with a metric registry, the fixture loader, the domain scorers, a descriptive comparison and a validator. Three adapters produce the same record. `fake` proves the harness only. `app` drives the real API paths of a self-created throwaway database in a worker process with a cleaned environment. `openai-compatible` replays exported requests — roles, schema and streaming included — to a loopback endpoint, without repair or retry. Records carry structured values only, list every provider call a case is known to have made and say when that list is incomplete, and never turn an unknown into a zero. Local records are never committed; only validated public projections and text-free tallies are.

**Tech Stack:** Python 3.14 standard library · `httpx` (a project dependency) · the app's test database support, schema initialisation, HTTP vendor stand-in and in-process ASGI app for the in-app adapter · pytest.

**Spec:** [Narrare v3](../specs/2026-12-22-narrare-v3-architecture-design.md), §H with its required-evidence paragraph · [adoption plan](2026-12-22-narrare-v3-adoption.md), item 2 · [ADR-105](../../architecture/decisions/ADR-105-evidence-based-ai-quality-architecture.md) · [evidence-based design](../specs/2026-11-30-evidence-based-ai-quality-architecture-design.md), §15 · [standing constraints](../../_shared/CONSTRAINTS.md) · the Owner's decisions of 2026-12-23 (scope; cases and languages; one reviewer) · the lead's rules of 2026-12-23 · the two independent reviews of 2026-12-23 (findings B1–B7, M1–M4, then R1–R6) as data.

## Global Constraints

- Baseline `narrare/main` `c04bd4a37` after `git fetch narrare` on 2026-12-23. This branch sits at `1bfa34e43`; the difference touches no file of this plan. Before Task 1, fetch again and compare every row of "Baseline facts".
- v3 §H: "Keep model judging optional, paid calls outside CI and fixtures redistributable." · "Record dataset, task, prompt, schema, scorer, model artifact, quantization, tokenizer, runtime, settings, language and repetitions. Separate quality, abstention, latency, cost and uncertainty. Compare compatible runs only." · "Recompute aggregates from case results. Accept voluntary data-only GitHub submissions after validation; never execute contributed code or ingest private endpoints, keys or manuscripts. Distinguish local, community, independently reproduced and curated results. A single report cannot change shipped defaults." · "Isolate held-out evaluation." · "A portable suite should run on contributor hardware independently of the app." · "Compare Pydantic Evals to the current runner before selecting one."
- v3 required evidence: "reject manipulated aggregates. No paid calls in mandatory CI." v3, on replacement: "Remove superseded paths when replacements take over."
- Adoption plan item 2: "Freeze separate versioned task fixtures and current quality, usage and latency measurements before switching methods. Keep the portable submission validator independent of production imports. Prove incompatible reports and fabricated aggregates cannot change defaults."
- ADR-105: "no mandatory CI run with paid judge models" · "user manuscripts are never an evaluation corpus by default" · "a fake provider is never evidence of production model quality" · "The removed `eval-nightly` and the golden/VRT machinery (spec §6) are not to return." · Rule 9: quality is measured before adoption.
- Design §15.5: "20 to 30 cases suffice for a harness smoke test, rule checks and a first human calibration. They do not suffice for claiming a small effect" (the design names a recall difference of 0.05 as such an effect).
- Design §15.6: "Before model-based decisions, 10 to 20 outputs are blind-rated by humans and calibrated with the automatic metrics. Judge and generator model are documented separately. On stochastic results, several runs and their spread are reported." · "No new mandatory CI gate arises."
- Constraints rule 2: a maintainer-only tool "owes unit or integration tests, never an E2E"; "The only permitted fakes are the two providers at their boundaries — LLM and embeddings — of kind `fake`, chosen by configuration under the development switch `NARRE_ALLOW_FAKE=1`, never a test branch, never a default."
- Governance budget: this plan adds no rule, gate, hook, registry or mandatory document. The one recipe is advisory.
- English in code, tests and developer documentation.
- No product change: no prompt, schema, task key, registry, handler, route, UI or migration change. A task that finds it must change one stops and reports to the coordinator.
- No new project dependency: the core is the standard library; the portable adapter uses `httpx`.
- **Owner, 2026-12-23, binding:** per knowledge task ten independent cases in German and in English — thirty cases, sixty language versions — and ten German rewrite passages.
- **Owner, 2026-12-23, binding:** one person is enough for the domain reference check and for the blinded pair judgements. A single judgement is labelled as such; no agreement is claimed; a second independent rating is optional.
- **Lead, 2026-12-23:** cost and external data routes are blocked. In this delivery a non-loopback endpoint is refused and no flag overrides it, because a call limit enforces no monetary limit; opening external targets needs a delivery that can enforce one. No concrete model is fixed here. Before any real run the Owner's own approval is obtained; this plan authorises no model call and no paid call.
- **Lead, 2026-12-23:** no blanket statistical verdicts; public data is its own anonymised projection; complete result passages are rated; the old path is real and secured.
- **Lead, 2026-12-23:** the PostgreSQL state is immutable within every comparison; after a database change both sides are measured again. No decision is taken on issue #1439.
- Tool limits: pytest stops a test after 30 seconds (`pyproject.toml:162`); Pyright strict covers `scripts/` (:`75, :88`); Ruff line length 100 (:`105`).
- Git per [AGENTS.md](../../../AGENTS.md): hidden commit types (`chore`, `test`); `Assisted-by` trailer; nothing committed before the review is green; no `--no-verify`, no force push.

## Review Focus

1. A unit whose safe upper bound exceeds the remaining call budget: it is not started, and a unit whose calls are not completely listed keeps its whole reservation. Task 4: `test_a_unit_is_not_started_when_the_remaining_budget_is_below_its_bound` and `test_an_incomplete_capture_keeps_the_whole_reservation_consumed`.
2. A first job attempt was rolled back and the second succeeded, or an interview turn wrote two audit rows: the record lists what it knows, says what it does not, and never shows tokens or cost as complete. Task 7: `test_a_rolled_back_first_attempt_is_detected_when_the_second_succeeds` and `test_every_audit_row_of_an_interview_turn_is_listed` · Task 1: `test_incomplete_call_capture_forces_unknown_tokens_and_incomplete_cost`.
3. A public file carries free text, a private-looking identifier, a metric outside its range or a metric of another task: it is rejected by field path, never by content. Task 1: `test_score_problems_reject_range_task_and_outcome_violations` · Task 5: `test_a_private_looking_identifier_is_hashed_or_refused`.
4. A rewrite take came back unchanged, or a raw file does not hash to its record: unchanged passages are rated, a replaced file is refused. Task 10: `test_an_unchanged_take_is_rated_as_the_base_passage` and `test_a_raw_file_that_does_not_hash_to_its_record_is_refused`.
5. Two records of different database states are compared, or a lockfile difference is not named: refused. Task 3: `test_a_lockfile_difference_must_be_named_and_the_database_state_cannot` · Task 9: `test_dependency_changes_are_listed_when_the_lockfile_is_allowed`.

---

## Scope

**In scope.**

- The two closed contracts with the metric registry, the fixture loader, the domain scorers, the descriptive comparison, the validator, the public projection, the runner with its call budget, three adapters, the CLI and one advisory recipe.
- One fixture set for the three knowledge tasks: thirty newly written cases, each in German and English. Ten German rewrite passages.
- The tooling for a blinded pairwise rating and for a small human check of the knowledge scoring.
- Three cost-free proofs, and the binding hand-over that secures the old execution path before any adapter is replaced.

**Not in this delivery.**

- Any LLM judge, any model ranking, any change to a shipped default, any CI job, any model call, any external endpoint, any monetary cost limit.
- The retrieval gold set and the embedding bench: both stay as they are.
- Ragas, Pydantic Evals or Inspect.
- Hybrid retrieval (not built: `PassageRepository.search` is vector-only, `app/kernel/retrieval.py:81-125`).
- A non-streaming portable mode, repair or retry in the portable adapter, a GitHub issue template, French cases, multi-turn interviews, accepted knowledge inside consistency cases, consistency cases of more than one chapter group.

## Baseline facts (checked on this branch)

Rows marked "second review" were read there; the plan relies on them as given.

| Fact | Evidence |
|---|---|
| The only evaluation harness is the embedding bench: schema 1, advisory recipe, no CI job; it imports production modules. | `scripts/embedding_eval/__main__.py:41`, `:24-33`; `justfile:111-115` |
| The product request always streams, always asks for usage in the stream and, for a structured task, sends `response_format = {"type": "json_schema", "json_schema": {"name": "answer", "schema": …}}`; messages keep their roles (`system` or `user`). | `app/kernel/llm/openai_chat.py:166-167`, `:177-196`; `app/kernel/llm/contract.py:113-133` |
| Usage is read from the stream's usage chunk; `finish_reason` is never read, so the product path has no truncation signal; provider failures are exceptions. | `app/kernel/llm/openai_chat.py:207-225`; `app/kernel/llm/contract.py:142-167` |
| `ChatVendor` answers only `POST /v1/chat/completions`, only with SSE: delta frames, a finish frame, a usage frame (12 and 7 tokens), then `[DONE]`; the answer is read at request time and can be changed between requests. | `app/kernel/testing/vendor.py:165`, `:200-225`, `:270-277`, `:372-393`; factory `:419-439` |
| A local endpoint needs no key: without one the client sends a placeholder and omits the `Authorization` header; `NARRE_LLM_API_KEY` is the environment tier's only key source. | `app/kernel/llm/openai_chat.py:57`, `:75`, `:81-88`, `:125`, `:142-143`; `app/kernel/llm/resolution.py:278`, `:314` |
| The structured ask retries the provider once with a correction as a second user message; a job may run twice (`MAX_ATTEMPTS = 2`); the whole handler runs again in a fresh session. | `app/kernel/llm/structured.py:117-123`; `app/kernel/jobs/worker.py:41`, `:166-188` |
| A failed job attempt rolls back its audit rows, because the handler commits its own results and a failure before that commit rolls the session back: when the second attempt succeeds, the run lists only that attempt's calls. A knowledge job that ends `failed` persists no row. A run that ended `done` lists an errored call beside its successful retry. | second review: `app/kernel/llm/audit.py:70-80`, `app/capabilities/knowledge/extraction.py:93-102`, `consistency.py:174-175` · `app/kernel/llm/structured.py:11-13`; `app/capabilities/knowledge/tests/test_extraction.py:448` · `app/capabilities/knowledge/tests/test_consistency.py:561-564`, `app/capabilities/knowledge/tests/test_runs.py:222-225` |
| A structured retry inside one interview turn writes two audit rows; the turn is audited with `task_key = chat.ask` and `prompt_key = knowledge.entity-interview`. | second review: `app/capabilities/chat/turns.py:248-284`, `:416-417`, `:439-468` |
| The consistency check processes chapter groups of at most 20,000 characters, so several individually admissible chapters can need several groups and several calls. | second review: `app/capabilities/knowledge/prose.py:82-116`, `consistency.py:225`, `:331`, `:348`, `prompts.py:60` |
| A turn answers `reply`, `proposal`, `suggestion` and `seq`; interview sessions open with `{"mode": "knowledge.entity", "novel_id", "entity_type"}` on an empty novel. | `app/capabilities/chat/schemas.py:310-316`; `app/capabilities/chat/tests/test_interviews.py:51`, `:775-803` |
| A rewrite makes exactly one provider call, audited as `writing.rewrite`. A hunk's `replacement` is only the changed region; offsets count into `base_passage`; `proposal: null` means the base came back unchanged, and then no version is recorded anywhere but on a proposal. | `app/capabilities/writing/proposals.py:73`, `:150-196`, `:341`, `:415-417`; `app/capabilities/writing/schemas.py:434-441`, `:491-498` |
| The product rebuilds a passage with `apply_hunks(text, replacements)`. | `app/capabilities/writing/textdiff.py:155`; used at `proposals.py:524-531` |
| `ensure_database` creates a database and nothing else; `init_schema(url)` applies the migrations; `alembic_version` names the schema state. | `app/kernel/db/testsupport.py:324-361`; `app/kernel/db/init.py:26`, `:39`; `app/api/conftest.py:77-84` |
| Without `NARRE_DATABASE_URL` the app falls back to the development database, read once at import. | `app/kernel/db/session.py:3-5`, `:18` |
| Other environment reads: `NARRE_ALLOWED_ORIGINS`, `NARRE_ALLOW_FAKE`, `NARRE_EMBEDDING_MODEL_SOURCE`, `NARRE_EMBEDDING_CATALOG`, `NARRE_KEYRING`, `NARRE_SECRET_KEY`. | `app/kernel/configuration.py:109`, `:217`, `:228`, `:238`; `app/kernel/secrets.py:71`, `:87` |
| The extraction answer is `{"items": [{name, type, description, relations: [{target, type}]}]}` with eight types and no evidence quote; the consistency answer is `{"items": [{summary, detail, quotes: [{quote}]}]}`; the interview answer is `{reply, slots: {name, aliases, tags, content}, relations, suggestion}`. | `app/capabilities/knowledge/extraction.py:37-68`; `app/kernel/contracts/knowledge.py:23-32`; `app/capabilities/knowledge/consistency.py:46-73`; `app/capabilities/chat/parsing.py:26-57` |
| A novel with chapters is seeded through three routes with `{"title"}` and `{"body"}`; jobs are driven in-process by `Worker(Session, handlers).run_once()`, one claim per attempt. | `app/capabilities/knowledge/tests/test_consistency.py:98-122` |
| No boolean canonical-prose validator exists; the shared normaliser is `canonicalize(text, profile)`. | `app/kernel/content/__init__.py:26`; `app/capabilities/writing/scenes.py:143` |
| Nothing of the embedding bench is reusable here: `fingerprint(corpus, chunk_size, limit)` hashes a corpus, and the record check lives in a module that imports the app. | `scripts/embedding_eval/corpus.py:1-8`, `:140`; `scripts/embedding_eval/__main__.py:24-33`, `:443` |
| The repository states its MIT licence but has no contribution-licence or sign-off clause; a third-party notice file exists. | `README.md:144`; `CONTRIBUTING.md:8-9`; `THIRD-PARTY-NOTICES.md` |
| `uv run --no-project --with <package>` runs in an ephemeral environment, but uses a virtual environment that is active or found in a parent directory. | uv documentation via Context7, 2026-12-23 |
| In isolated mode (`python -I`) the working directory is not on the import path, so a copied package is not found; with `runpy` and an explicit path entry it runs, `app` stays unfindable and `httpx` of the interpreter's environment stays available. | local check with Python 3.14.6 on 2026-12-23, on a copy outside the repository |
| CI runs its tests on a pgvector image for PostgreSQL 17; one plain `postgres:17` and one pgvector image for 18 exist beside it. | `.github/workflows/_test.yml:35`, `_e2e.yml:50`, `_container-gates.yml:309`, `:333` |
| `just test-docs` checks relative links and anchors of every document under `docs/superpowers/plans/`. | `justfile:156-157`; `scripts/tests/test_doc_paths.py:36`, `:321-324` |

## Decisions

Technical recommendations are the plan owner's until approved.

| ID | Status | Decision |
|---|---|---|
| D1 | Owner, 2026-12-23 | The first quality measurement covers entity extraction, the consistency check and the entity interview, plus a small blinded human sample for rewrite. |
| D2 | Owner, 2026-12-23 | PostgreSQL moves to major version 19 in the v3 programme, planned separately. The database state — PostgreSQL, pgvector, schema revision — is immutable within every comparison; after a change both sides are measured again. The dependency state is a separate condition that a comparison may allow by name. |
| D3 | Technical recommendation | One lean runner of our own; no Pydantic Evals, Ragas or Inspect. "Runner decision" names when to decide again. |
| D4 | Technical recommendation | One record, one scorer set, one validator. The `fake` adapter proves the harness and simulates no model; `app` is the product path; `openai-compatible` replays exported requests without repair or retry and stands for its own execution form only. |
| D5 | Owner, 2026-12-23 | Ten independent cases per knowledge task, each in German and English (thirty cases, sixty language versions); ten German rewrite passages. Technical recommendation inside this count: six development and four held-out cases per knowledge task, the same split for both languages; the rewrite passages carry no split. |
| D6 | Technical recommendation, from the reviews | Records carry structured values only, under two closed schemas. Free text exists only in a local record's `note`; hints and limitations are codes from closed lists. |
| D7 | Spec §H, ADR-105, from the reviews | Provenance is the directory a public projection lies in: `published/` is the project's own run, `submissions/` a community self-report, `curated.json` the maintainers' promotion; a record carries no origin field. Every run of form `harness`, `product-fake` or `product-stand-in` is a technical proof and never a quality result. |
| D8 | Technical recommendation, from the reviews | Results are descriptive: single pairs, independent cases, language, spread over repetitions, wins, ties, losses, errors. Repetitions of a case are aggregated once, by a fixed rule, before anything is paired. No automatic difference or equivalence verdict. An interval appears from ten independent pairs on and is labelled exploratory. A translation is the same case; each language is reported on its own. |
| D9 | Technical recommendation, from the reviews | The old execution path is secured and proved executable in parallel before any replacement. A comparison names every allowed difference, the dependency state among them, and lists uncontrolled changes. Adoption waits for the comparison of both paths on identical cases (ADR-105 rule 9). |
| D10 | Owner, 2026-12-23 | One person is enough for the domain reference check and for the blinded pair judgements. A single judgement is labelled; no agreement is claimed; a second rating is optional (`--raters`, default 1). |
| D11 | Technical recommendation | The embedding bench and its records stay untouched; nothing is shared with it. |
| D12 | Technical recommendation | One advisory recipe, `ai-eval`. `TESTING.md` is not edited. |
| D13 | Technical recommendation | Version-1 simplifications: an interview case is one turn on an empty novel; a consistency case contradicts itself between chapters, uses no accepted knowledge and fits one chapter group. |
| D14 | Lead, 2026-12-23 | No decision on issue #1439; this plan neither closes it nor claims to cover it. |
| D15 | Lead, 2026-12-23 | Cost and external routes are blocked. A non-loopback endpoint is refused without override, because a call limit enforces no monetary limit. No concrete model is fixed; before any real run the Owner's own approval is obtained. |
| D16 | Technical recommendation, from the reviews | Public data is a separate closed contract. Free-form identifiers are hashed unless the operator passes a publish label; local records stay outside the commit path. |
| D17 | Technical recommendation, from the reviews | Each fixture version documents origin, redistribution right and the contributor's confirmation; earlier versions are kept so old records stay verifiable. |
| D18 | Technical recommendation, from the second review | The consistency check has no automatic success metric. The suite measures whether a finding locates both passages of a reference; whether the stated contradiction is true is checked by a person. |

**Effort, as an estimate and not a ceiling.** Thirty cases at ten to twenty minutes each, plus their English versions and per-language quotes: plan for roughly eight to fifteen hours of curation, checked by one person (D10). The rewrite rating is ten pairs at about five minutes for one rater, some fifty person-minutes, plus the same for the optional second rater.

## Where the reviews' findings are answered

**Second review (R1–R6).**

| Finding | Answer | Where |
|---|---|---|
| R1 — call limit and attempt capture | A unit reserves its safe upper bound before it starts and is not started when the budget is short; an incompletely listed unit keeps its whole reservation. Every case says whether its calls are complete. A rolled-back attempt, a failed task and every audit row of an interview turn are recognised. Consistency cases fit one chapter group, by a loader rule and a test. External targets are closed. | Tasks 1, 4, 6, 7; D15 |
| R2 — the old path and its own contract | Database state and dependency state are apart: the lockfile is a named leaf path, the database state is not. The rehearsal crosses two commits and allows code version and lockfile by name. The candidate run, the pairing and the domain comparison are the adoption proof. Securing the old path and the order against PostgreSQL 19 and the Gesamtbericht are a binding hand-over before any replacement. | Tasks 3, 9; "Migration comparison" |
| R3 — public export | A second closed contract for public data; provenance by directory, so no origin is carried; field-specific identifier rules with hashing by default; local records ignored by Git; metrics checked for task, range and outcome; the whole chain is one positive test. | Tasks 4, 5, 9; D7, D16 |
| R4 — scoring rules | One semantics for the four outcomes in the registry; each prediction once in a denominator; a quote is valid only where it occurs in a source; the attribute hit is a lexical hint; consistency has no automatic success and its human check asks whether the contradiction is true. | Tasks 1, 2, 10; D18 |
| R5 — repetitions and blind rating | One fixed aggregation per case and language before pairing; errors block a pair for rates and are counted; `unchanged` is a take and is rated as the base passage; rated texts are bound to their case by digest; rewrite takes `--split all` only. | Tasks 3, 4, 10 |
| R6 — portable proof | The isolated run sets its import path explicitly with `runpy`; the manual proof uses `PYTHONPATH`; an incomplete stream has a hint in the closed list; valid JSON of the wrong shape is `wrong_shape`. | Task 8 |

**Third and fourth review (R1, R3, R4, R5; R2 and R6 closed).**

| Finding | Answer | Where |
|---|---|---|
| R1 — proof of the rolled-back attempt | The first claim now fails before the handler's commit, through the provider seam the knowledge tests patch; the test shows two claims, a request in each, and a persisted run with the successful attempt's call only; a runner test keeps tokens unknown, cost incomplete and the reservation consumed. | Tasks 4, 7 |
| R3 — public projection | A public record carries its own `public_key`, computed over the projection with a digest of the full model facts, never the local key; every public field has a rule; the positive community test uses a structural quality record, and a fake projection stays a technical proof wherever it lies. | Tasks 1, 3, 5, 9 |
| R4 — abstention, validator facts, human proof | The registry is the single statement of every outcome value; the four reference facts are kept apart; `correct_abstention` exists only when an empty answer is expected and the case is no error; an interview turn without a proposed entity is an admissible `abstain`; one parametrized test carries every admissible empty case from the scorer to the validator. The human consistency check is anchored in Part C. | "Metric semantics", Tasks 1, 2, 4, 6, 7, Part C |
| R5 — hand-over to the human sheets | One file per unit and repetition, with a fixed byte form and a digest over exactly what is stored; the sheets bind each text to its case by that digest; two positive runs from the worker to the sheet. | Tasks 4, 10 |

**First review (B1–B7, M1–M4):** answered in the second version of this plan and carried forward — the closed record contract with coverage and one record through validator, comparison and report (Tasks 1, 5, 9); SSE replay with roles and schema (Task 8); observed conditions with their origin (Tasks 4, 7); the complete passage through `apply_hunks` and "no change" apart from abstention (Task 10); the secured old path (Migration comparison); loopback default, pre-flight plan and call budget, cleaned worker environment, private raw directory (Tasks 4, 7); public projection, provenance and the public held-out set (Tasks 5, 6, 8, 9); descriptive statistics (Task 3); the metric registry ("Metric semantics"); one-to-one scoring (Task 2); take rule, key and text-free tally (Task 10).

## Relation to issue #1439

The issue asks for "a versioned gold set for the rewrite prompt", "wired to the recorded rewrite prompt/schema versions so quality is measured before adoption"; its concern is risk R2, generated text that is not canonical `scene-prose/2`.

This plan delivers versioned rewrite cases, per-case `prompt_version` and `schema_version` wherever a proposal exists, a canonical-stability score of the **product result**, and the blinded rating. It does not prove the canonical form of the model's original answer — the product path does not store it — and an unchanged result carries no version at all. Therefore no decision is taken here (D14); whether the issue is closed is for the lead against its wording.

## Runner decision

§H asks to "Compare Pydantic Evals to the current runner before selecting one."

| Criterion and source | Embedding bench | Pydantic Evals 2.84.0 | Lean runner of this plan |
|---|---|---|---|
| Exists and is tested here | yes | no | built in Tasks 1–5 |
| Runs without production imports (§H; design §15.6) | no | the library does; its report shape is the library's | yes (Task 4, AST test) |
| New project dependency (v3 D3 keeps the burden of proof) | none | seven unconditional requirements, among them `pydantic-ai-slim==2.84.0` in lockstep (PyPI metadata, 2026-12-23) | none; `httpx` is present |
| A run on Python 3.14 is recorded | yes | declared by classifier only | yes |
| Domain rules: identity, control cases, one-to-one assignment | not its subject | not provided | own code (Task 2) |
| Descriptive paired comparison | no | no | own code (Task 3) |
| Validator for data-only submissions, public contract, provenance | record shape check only | not provided | own code (Tasks 5, 9) |

What a library would spare is the dataset loop and the grouping of repetitions; everything else is own code under either choice. Hence D3.

**Deciding again** is worthwhile when a fact in this table changes: the execution migration has passed its dependency proof, so `pydantic-ai-slim` is in the lockfile; or the suite would otherwise duplicate a second prompt, repair or provider implementation; or measured maintenance effort of the harness exceeds that of a library integration. No count of adapters, scorers or lines is a trigger.

**Reuse, checked (D11).** `scripts/embedding_eval/corpus.py` imports nothing from the app, but its `fingerprint(corpus, chunk_size, limit)` hashes scenes and queries (`corpus.py:140`); the record check `_as_record` (`__main__.py:443`) lives in a module that imports the app (`:24-33`). No helper fits, so nothing is shared and the embedding bench is not refactored.

## File structure

| File | Responsibility |
|---|---|
| `scripts/ai_eval/contract.py` | the two closed schemas, the constants, the metric registry, `totals`, `score_problems`, `condition_fields`, `compatibility_key` |
| `scripts/ai_eval/dataset.py` | manifest and case loading, rights fields, reference checks, the fingerprint |
| `scripts/ai_eval/scoring/__init__.py`, `entities.py`, `findings.py`, `interview.py`, `hygiene.py` | `norm`, `Score` and the domain scorers |
| `scripts/ai_eval/describe.py` | the aggregation over repetitions and the descriptive comparison; no verdict |
| `scripts/ai_eval/validate.py` | the nine checks |
| `scripts/ai_eval/export.py` | the public projection |
| `scripts/ai_eval/runner.py` | the loop, the call budget, the pre-flight plan, `write_record` |
| `scripts/ai_eval/report.py`, `human.py` | `compare` on the CLI, the report, `curated.json`; the human sheets, the key file, the tallies |
| `scripts/ai_eval/adapters/base.py`, `fake.py`, `app.py`, `app_worker.py`, `openai_compatible.py` | the `Adapter` protocol and the three adapters |
| `scripts/ai_eval/__main__.py` | the CLI: `run`, `validate`, `export`, `compare`, `report`, `export-requests`, `human`, `prove` |
| `scripts/ai_eval/fixtures/README.md`, `knowledge-v1/`, `rewrite-v1/` | the versioned cases, their manifests, the exported requests |
| `scripts/tests/test_ai_eval_*.py` | the proofs |
| `docs/superpowers/reports/ai-eval/README.md`, `curated.json`, `published/`, `submissions/` | what is published, the maintainer's promotion log, the project's own public projections, community projections |
| `docs/superpowers/reports/ai-eval/runs/` | local records; ignored by Git through one line in `.gitignore` |
| `docs/superpowers/reports/ai-eval/RESULTS.md` | generated by `report` from public projections only; never edited |
| `justfile` | one advisory recipe |

## Modes, costs and guards

| Mode | Adapter and provider | Reaches | Cost |
|---|---|---|---|
| Harness proof | `fake` | nothing | none |
| Product path, fake provider | `app`, `--provider fake` | the throwaway database | none |
| Product path, stand-in | `app`, `--provider stand-in` | the throwaway database and a stand-in inside the worker, on loopback | none |
| Product path, local model | `app`, `--provider environment` | the throwaway database and a loopback endpoint | the operator's |
| Portable, local | `openai-compatible` | a loopback endpoint | the operator's |
| Any external target | — | — | closed in this delivery (D15) |

**Guards. Each is a test in Task 4, 7 or 8.**
- G1. `--base-url` and `--model` have no defaults. Without both, a run with `environment` or `openai-compatible` exits 2 before any request.
- G2. A host other than `127.0.0.1`, `localhost` or `::1` is refused. No flag overrides this in this delivery.
- G3. Before the first request the runner prints the plan — cases, repetitions, each unit's safe upper bound, the most calls of the run — and takes a binding `--max-calls`. A unit reserves its bound before it starts and is not started when the budget is short; then the remaining cases are recorded as `error` with `limit_reached`.
- G4. The worker starts with a cleaned environment: `PATH`, the variables this plan names, and nothing else; for `stand-in` the key is a fixed dummy and no inherited provider value is read.
- G5. The worker uses only the database it created, checks the name's prefix before it seeds and before it drops, and refuses to start when `NARRE_DATABASE_URL` is already set in its inherited environment.
- G6. On timeout, abort or early worker exit the parent ends the worker and verifies that the database is gone.
- G7. `--keep-raw` takes a directory outside the repository, after symbolic links are resolved, that exists and is private to the user (mode `0o700`); otherwise it is refused.
- G8. Error messages, the report and standard output carry codes, counts and file names — never an answer text, a key or an address.
- G9. An unknown price or token count is `None` and is counted as unknown; it is never `0`.
- G10. Local records stay outside the commit path: `docs/superpowers/reports/ai-eval/runs/` is listed in `.gitignore`.

## The three cost-free proofs

| Proof | Command | Shows | Does not show |
|---|---|---|---|
| Harness | `uv run python -m scripts.ai_eval prove harness` | a fixture loads, fake records are written for every knowledge task, each validates, two compare, a report is built — with `app` never imported, no database and no network (the command blocks `socket` and checks `sys.modules`) | anything about a model |
| Product path | `just test-file scripts/tests/test_ai_eval_app_adapter.py` | the real API paths run on a self-created throwaway database against the in-worker stand-in and the fake provider, with dummy credentials and no remote access | anything about a model (ADR-105: "a fake provider is never evidence of production model quality") |
| Portability | `just test-file scripts/tests/test_ai_eval_openai_adapter.py`, and by hand in a copy of `scripts/` without `app/`, outside the repository and without an active virtual environment: `PYTHONPATH=. uv run --no-project --with httpx --python 3.14 python -m scripts.ai_eval validate <record>` | the core and the portable adapter need neither the app, nor PostgreSQL, nor a GPU, nor the project's dependencies beyond `httpx` | anything about a model; the quality of a local model is a later, voluntary measurement |

## Metric semantics

**Outcomes.** `ok` — the task ran and gave an answer. `abstain` — it ran and gave an empty answer: no items (extraction and consistency), or a reply without a proposed entity (interview — the product's own state after such a turn). `unchanged` — rewrite gave the base passage back (only rewrite). `error` — no usable answer: the task failed, timed out, returned unusable text, or was refused. `None` (undefined) marks a value the metric's definition does not give for that case; it is never replaced by `0`.

Every metric is registered in `contract.METRICS` with task, kind, unit, range, when it is defined, and its value for `ok`, `error` and `abstain`. **This table is the one place where the value for an empty answer or a failed case is stated.** The scorers set exactly its values, the validator reads them through `score_problems`, and no other section of this plan repeats the rule in other words.

| Metric | Task | Kind and range | Defined when | `ok` | `error` | `abstain` |
|---|---|---|---|---|---|---|
| `task_success` | extraction, interview | success, 0 or 1 | every case | by its definition below | 0 — the only metric that says so | extraction: 1 when `expect_abstain`, else 0; interview: 0 |
| `precision` | extraction | rate in [0, 1] | `ok` and at least one scored prediction | matched required / (matched required + false positives) | undefined | undefined |
| `recall` | extraction | rate in [0, 1] | `has_entities` and no `error` | matched required / required entities | undefined | 0 |
| `f1` | extraction | rate in [0, 1] | precision and recall both defined | from both | undefined | undefined |
| `type_mismatches`, `duplicate_suggestions` | extraction | count ≥ 0 | `ok` or `abstain` | counted | undefined | 0 |
| `relation_precision` | extraction, interview | rate in [0, 1] | `ok` and at least one scored relation | matched / scored | undefined | undefined |
| `relation_recall` | extraction, interview | rate in [0, 1] | `has_relations` and no `error` | matched / reference relations | undefined | 0 |
| `passages_located_rate` | consistency | rate in [0, 1] | `has_findings` and no `error` | located / reference findings | undefined | 0 |
| `false_alarms_control`, `unmatched_findings`, `duplicate_findings`, `quote_pairs_without_claim`, `claim_term_hits` | consistency | count ≥ 0 | `ok` or `abstain` | counted | undefined | 0 |
| `evidence_valid_rate` | consistency | rate in [0, 1] | `ok` and at least one quote | valid / quotes | undefined | undefined |
| `correct_abstention` | extraction, consistency | success, 0 or 1 | `expect_abstain` and no `error` | 0 — something was answered | undefined | 1 |
| `name_correct` | interview | success, 0 or 1 | `ok` | 1 or 0 | undefined | undefined |
| `aliases_f1`, `tags_f1` | interview | rate in [0, 1] | `ok` and reference and prediction not both empty | F1 of the sets | undefined | undefined |
| `content_term_coverage` | interview, lexical hint | rate in [0, 1] | `ok` | covered groups / groups | undefined | undefined |
| `json_valid` | portable only | success, 0 or 1 | an answer text exists | 1 or 0 | undefined | value |
| `answer_chars` | all | characters ≥ 0 | an answer text exists | length | undefined | value |
| `canonical_stable`, `canonical_delta_chars` | rewrite, product result | success, 0 or 1; characters | `ok` or `unchanged` | value | undefined | not applicable |

**Fixture facts.** Whether a metric is defined can depend on the reference, not only on the outcome. `CaseFacts(expect_abstain: bool, has_entities: bool, has_relations: bool, has_findings: bool)` comes from the loader (`dataset.case_facts(unit)`), the four flags kept apart: extraction — `expect_abstain` from the reference, `has_entities` when a required entity exists, `has_relations` when a reference relation exists, `has_findings` always false; consistency — `expect_abstain` from the reference, `has_findings` when a reference finding exists, the other two always false; interview — `has_relations` when a reference relation exists, the other three always false; rewrite — all four false. A reference that expects an empty answer has no required entity and no reference finding; the loader refuses one that has. `MetricSpec` carries its row's "defined when" and its three outcome values; `score_problems` compares a case's scores with that row and nothing else.

**`task_success` is defined once per task.** Extraction: the case is no error; on a case that expects an empty answer it is 1 when nothing was predicted, else 0; on any other case it is 1 when every required entity is matched with no false positive, no type mismatch and no duplicate. Interview: the case is `ok`, the name is correct and relations are exact.

**Consistency has no `task_success` (D18).** The suite measures whether a predicted finding locates both passages of a reference, how many findings it raises on control cases, and — as a lexical hint — how many located findings name the attribute. Whether a located finding states a true contradiction is not measurable by these means; every consistency record carries `contradiction_not_automatically_verified`, and the human check of Task 10 answers it.

**Closed lists.** `HINTS = ("ambiguous_surface", "ambiguous_relation_target", "quote_pair_without_claim", "claim_term_hit", "lexical_content_coverage", "incomplete_stream", "editorial_reply_and_suggestion", "no_proposal")`. `LIMITATIONS = ("request_settings_not_exposed", "model_revision_unknown", "rolled_back_attempt_not_captured", "calls_not_persisted", "truncation_not_signalled", "raw_generation_not_accessible", "versions_not_recorded_for_unchanged", "contradiction_not_automatically_verified", "heldout_is_public", "single_review", "single_rater", "portable_without_repair_or_retry", "provider_revision_unknown")`.

---

### Task 1: Closed contracts, metric registry, totals and loader

**Files:**
- Create: `scripts/ai_eval/__init__.py`, `scripts/ai_eval/contract.py`, `scripts/ai_eval/dataset.py`, `scripts/tests/test_ai_eval_contract.py`, `scripts/tests/test_ai_eval_dataset.py`

**Interfaces:**
- Produces (`contract.py`): `SCHEMA = 1` (the local record) and `PUBLIC_SCHEMA = 1`; `OUTCOMES = ("ok", "error", "abstain", "unchanged")`, where `unchanged` is valid for `writing.rewrite` only; `ERROR_CODES = ("task_failed", "invalid_json", "wrong_shape", "timeout", "refused", "harness_error", "limit_reached")`; `SPLITS = ("dev", "heldout", "all")`, and `writing.rewrite` takes `all` only; `TASK_KEYS = ("knowledge.extract-entities", "knowledge.check-consistency", "knowledge.entity-interview", "writing.rewrite")`; `EXECUTION_KINDS = ("fake", "app", "openai-compatible")`; `EXECUTION_FORMS = ("harness", "product-fake", "product-stand-in", "product", "portable-raw")`; `PROOF_FORMS = ("harness", "product-fake", "product-stand-in")`; `FIELD_ORIGINS = ("observed", "declared", "unknown")`; `HINTS`, `LIMITATIONS` and `METRICS: dict[str, MetricSpec]` as fixed above.
- `LEAF_PATHS = ("execution.path", "execution.code_version", "environment.lock_sha256", "model.provider_kind", "model.id", "model.revision", "model.quantization", "model.tokenizer", "model.runtime")` — the only conditions a comparison may allow to differ. The database state (`environment.postgres`, `pgvector`, `schema_revision`) is never a leaf path.
- TypedDicts: `DatasetRef(id, version, sha256, split, languages, texts, units)` · `PromptRef(key, fingerprint)` · `SchemaRef(fingerprint)` · `ExecutionRef(kind, form, path, code_version, stream: bool, repair_retry: bool)` · `ModelRef(provider_kind, id, revision, quantization, tokenizer, runtime, origin: dict[str, str])` · `Settings(temperature, max_output_tokens, seed, json_schema_mode, origin: dict[str, str])` · `Environment(python, postgres, pgvector, schema_revision, lock_sha256, hardware_class, ram_gb, origin: dict[str, str])` · `CallRecord(seq, role: "primary" | "retry" | "attempt", outcome: "ok" | "error", http_status, latency_ms, input_tokens, output_tokens, cost_usd, error_code)` · `CaseResult(case_id, text_id, lang, repetition, outcome, error_code, task_success, scores: dict[str, float | int | None], hints, product_latency_ms, attempts: int, calls_complete: bool, calls: list[CallRecord], answer_sha256, prompt_version, schema_version)` · `MetricTotal(n_defined, mean, total, minimum, maximum)` · `Totals(n_total, n_ok, n_error, n_abstain, n_unchanged, n_task_success, error_rate, calls_listed, calls_complete: bool, calls_failed, metrics: dict[str, MetricTotal], input_tokens, output_tokens, unknown_token_cases, cost_known_sum, cost_complete: bool)` · `RunRecord(schema, created, dataset, task, execution, prompt, output_schema, model, settings, environment, repetitions, scorers, compatibility_key, cases, totals, limitations, note)`.
- `RECORD_SCHEMA` for the local record and `PUBLIC_SCHEMA` for a projection: for every object, its allowed fields and their types (`int`, `float`, `str`, `bool`, `none_or(…)`, `list[case]`, `map[str, float]`, or the name of another object). The public schema is the local one without `note`, without any `origin` dictionary and without `compatibility_key`; it adds `model.facts_sha256` (the sha256 of the canonical JSON of the local model facts: provider kind, id, revision, quantization, tokenizer, runtime) and `public_key` in place of `compatibility_key`. `schema_problems(value: object, schema: str) -> list[str]`: an unknown key at any depth, a wrong type, a boolean where an integer is expected, a number that is not finite, an outcome outside its task — each named by its path, never by its content.
- `totals(cases) -> Totals`: a metric is totalled over its defined values only. `calls_complete` is true only when every case's is. A token total is `None` when `calls_complete` is false or any listed call is unknown. `cost_known_sum` sums the known values of the listed calls; `cost_complete` is true only when `calls_complete` is true, every listed call has a cost, and every case with outcome `ok`, `abstain` or `unchanged` lists at least one call.
- `score_problems(task: str, outcome: str, scores: dict[str, object], facts: CaseFacts) -> list[str]`: a metric not registered for the task, a value outside its range, a value given where the registry's row says undefined, a value missing where the row says it is defined. The registry of "Metric semantics" is its only source; this plan states that rule nowhere a second time.
- `condition_fields(record) -> dict[str, object]`: `dataset`, `task`, `execution`, `prompt`, `output_schema`, `model` without `origin`, `settings` without `origin`, the database state and the dependency state (`postgres`, `pgvector`, `schema_revision`, `lock_sha256`), `repetitions`, `scorers`. `compatibility_key(record) -> str` is the sha256 of its canonical JSON. `public_key(record) -> str` is the sha256 of the canonical JSON of a public record's condition groups (`dataset`, `task`, `execution`, `prompt`, `output_schema`, `model` with its labels and `facts_sha256`, `settings`, `environment`, `repetitions`, `scorers`): two public records of one compatibility key share it, and two runs that differ in an effective model condition never do, because `facts_sha256` is part of it.
- Produces (`dataset.py`): `ENTITY_TYPES` (the eight names) · `load_dataset(root: Path, dataset_id: str, *, task: str, split: str, langs: tuple[str, ...] | None = None) -> Dataset` — `split` has no default and must be `all` for `writing.rewrite`; `Dataset`, `Text(text_id, task, split, title)`, `Unit(case_id, text_id, lang, task, payload)` · `fingerprint(root, dataset_id) -> str` · `DatasetError(ValueError)`. The unit id is `f"{text_id}-{lang}"`; a case file is `fixtures/<dataset_id>/cases/<task>/<text_id>.json`.

**Loader checks, each raising `DatasetError` with file and field.** Manifest: `id` equals the folder, `version` an integer ≥ 1, `languages` a non-empty subset of `("de", "en", "fr")`, every `tasks` key in `TASK_KEYS`, a `rights` object with `statement`, `origin` and `confirmations` (a non-empty list of `{contributor, date, statement}`), a `review` field of `single` or `double`. Case: `task` in `TASK_KEYS`, `text_id` matching `^[a-z]+-[0-9]{2}$` and the file name, `split` in `("dev", "heldout")` or absent for rewrite, a unit's language in the manifest's languages, a unique `text_id` per task, the same units for every case of a task, `authors` (non-empty) and `reviewed_by`. Extraction: every reference `type` in `ENTITY_TYPES`. Consistency: every reference quote appears in one of the unit's chapter bodies after `norm`, and the chapter bodies of a unit sum to at most 12,000 characters, so that the unit forms one chapter group. Interview: `entity_type` in `ENTITY_TYPES`. An extraction case with `expect_abstain` has no required entity and a consistency case with `expect_abstain` no reference finding. `dataset.case_facts(unit)` derives the four flags from the reference.

- [ ] **Step 1: Write the failing tests in `test_ai_eval_contract.py`**

`test_an_unknown_key_at_any_depth_is_rejected` (Review Focus 3: a stray `"answer"` inside a case and inside `model`) · `test_a_non_finite_number_is_rejected` · `test_a_boolean_is_not_an_integer` · `test_unchanged_is_valid_for_rewrite_only` · `test_totals_never_turn_an_error_into_a_count_metric` · `test_case_facts_are_kept_apart_for_entities_relations_and_findings` (a consistency case whose text names persons has `has_entities` false and `has_findings` true; an extraction case with a reference relation has `has_relations` true) · `test_task_success_counts_an_error_as_not_successful` · `test_totals_of_an_all_failed_run_an_all_empty_run_and_a_mixed_run` · `test_a_failed_case_without_a_listed_call_is_never_cost_complete` (Review Focus 2) · `test_incomplete_call_capture_forces_unknown_tokens_and_incomplete_cost` (a case with `calls_complete = False` makes both token totals `None` and `cost_complete` false) · `test_partial_costs_are_never_shown_as_a_complete_total` · `test_the_compatibility_key_changes_with_every_condition` (parametrized over each condition, `execution.code_version` and `environment.lock_sha256` included) · `test_the_database_state_is_not_a_leaf_path` · `test_the_metric_registry_names_every_metric_the_scorers_emit` · `test_score_problems_reject_range_task_and_outcome_violations` (Review Focus 3: `precision = 12`, `recall` on an interview case, `type_mismatches` on an error case, `task_success` missing, `recall` missing on a case with reference entities, `relation_recall` present on a case without reference relations, `correct_abstention` present on a case that does not expect an empty answer, `correct_abstention = 0` on an abstention case with required entities — the contradiction of the fourth review).
Run `just test-file scripts/tests/test_ai_eval_contract.py`: FAIL at collection.

- [ ] **Step 2: Write the failing tests in `test_ai_eval_dataset.py`**, on a temporary fixture tree

`test_a_case_with_an_unknown_entity_type_is_refused_naming_the_file` · `test_a_reference_quote_missing_from_its_chapter_is_refused` · `test_a_consistency_case_over_one_chapter_group_is_refused` · `test_an_abstention_reference_with_a_required_entity_or_finding_is_refused` · `test_a_split_is_required` · `test_rewrite_accepts_only_split_all` · `test_the_split_selects_only_its_cases` (`heldout` returns four of ten) · `test_the_development_split_never_contains_a_heldout_case` · `test_a_language_filter_selects_its_units` · `test_a_manifest_without_rights_confirmations_is_refused` · `test_single_review_with_an_unrelated_reviewer_is_refused` · `test_the_fingerprint_covers_manifest_and_every_case_file` · `test_the_entity_types_equal_the_app_s` (imports `app.kernel.contracts.knowledge.ENTITY_TYPES`).
Run `just test-file scripts/tests/test_ai_eval_dataset.py`: FAIL at collection.

- [ ] **Step 3: Implement both modules; both commands pass.**

- [ ] **Step 4: Commit**

`just test-file scripts/tests/test_ai_eval_contract.py && git add scripts/ai_eval scripts/tests/test_ai_eval_contract.py scripts/tests/test_ai_eval_dataset.py && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(eval): add the closed record and public contracts and the fixture loader"`

### Task 2: Domain scorers

**Files:**
- Create: `scripts/ai_eval/scoring/__init__.py`, `entities.py`, `findings.py`, `interview.py`, `hygiene.py`, `scripts/tests/test_ai_eval_scoring.py`

**Interfaces:**
- Produces: `norm(text) -> str` (NFC, casefold, whitespace collapsed, outer quotes and punctuation stripped) · `Score(NamedTuple)` with `scores` and `hints`.
- `entities.score(items, reference, *, outcome) -> Score` · `findings.score(items, reference, sources, *, outcome) -> Score` · `interview.score(answer, reference, *, outcome) -> Score` · `hygiene.score(raw, *, outcome) -> Score`.
- Outcomes follow the registry: a scorer sets for `error` and `abstain` exactly the values of the metric's row in "Metric semantics" for the case's facts, and for `ok` the values the rules below derive from the prediction. No scorer states an outcome rule of its own.
- Both adapters map what they received into the same shapes before scoring: items `{name, type, description, relations: [{target, type}]}`, `{summary, detail, quotes: [{quote}]}`, and for the interview `{reply, name, aliases, tags, content, relations}`.

**Rules. Every assignment is one-to-one: one prediction scores once, one reference is satisfied once, and every prediction enters a denominator at most once.**

| Scorer | Rule |
|---|---|
| Entities, identity | A reference entity's keys are its `name` and its `aliases`, normalised. An alias may carry `"ambiguous": true`. A predicted item refers to a reference entity when its normalised `name` is a key of that entity and its `type` equals the reference's. |
| Entities, ambiguity | A prediction that refers to an entity only through an ambiguous alias counts `ambiguous_surface` in the hints and is neither a match nor a false positive. |
| Entities, type and duplicates | A matching name with another `type` counts `type_mismatches += 1` and is a false positive. A further prediction for an already matched entity counts `duplicate_suggestions += 1` and is a false positive — the same prediction, counted once in the denominator. |
| Entities, what is not scored | A description is never scored. Whether two identities were merged is not measurable from the answer's shape; it is checked by a person (Task 10). |
| Entities, rates | `precision = matched required / (matched required + false positives)`, `recall = matched required / required entities`; a zero denominator leaves the rate undefined where the registry says so. An empty answer yields the registry's `abstain` column. |
| Relations (both tasks) | A predicted relation matches a reference relation when its target refers to the same reference identity and its `type` is equal. A target known only through an ambiguous alias counts `ambiguous_relation_target` in the hints. |
| Findings, evidence | A predicted quote is valid only when, normalised, it occurs in a source text as a substring of at least twelve characters. A quote that merely contains a source text, or adds invented text, is not valid. Its span is the position of that occurrence in the normalised source. |
| Findings, location | A predicted finding locates a reference finding when one valid quote's span overlaps the span of the reference's first quote in the same source, and another valid quote's span overlaps that of its second. One side alone never locates. |
| Findings, lexical signal | A located finding whose `summary` or `detail` contains a word of the reference's `match_terms` counts `claim_term_hits` and the hint `claim_term_hit`; one without such a word counts `quote_pairs_without_claim`. The signal is lexical: a negated sentence ("kein Widerspruch") hits as well, and nothing follows from it about the truth of the claim. |
| Findings, one-to-one | A second predicted finding that locates an already located reference counts `duplicate_findings += 1` and nothing else — in particular not `unmatched_findings`. |
| Findings, alarms | On a control case every predicted finding counts `false_alarms_control += 1`. On another case a predicted finding that locates no reference and is no duplicate counts `unmatched_findings += 1`; it may be a finding the curator missed, so it is listed for the human check. `passages_located_rate` = located references / reference findings. There is no precision, no recall and no success for consistency (D18). |
| Findings, empty answer | The registry's `abstain` column; nothing is added here. |
| Interview, slots | `name_correct = 1` when the proposed name normalises to the reference name or an alias. `aliases_f1` and `tags_f1` compare sets after `norm`: undefined when both sides are empty, 0 when one is. `content_term_coverage` is the share of `content_terms` groups with a term in the proposed `content` — a lexical hint. |
| Interview, what is not scored | The reply and the suggestion are never scored automatically; every interview case carries the hint `editorial_reply_and_suggestion`. A turn that ran and left no proposed entity — `proposal` absent, or every slot value empty and no relation — is the interview's `abstain`, the product's own state after such a turn, and gives `no_proposal`; its values are the registry's `abstain` column. |
| Hygiene | `json_valid`, `answer_chars`; only the portable adapter sets `json_valid`. |

- [ ] **Step 1: Write the failing tests**, each on hand-built predictions

`test_an_alias_of_one_person_is_not_two_entities` (a second item for a matched entity is a duplicate and one false positive) · `test_an_ambiguous_alias_is_a_hint_not_a_match` · `test_a_legitimate_mention_in_a_description_changes_nothing` · `test_a_right_name_with_a_wrong_type_is_a_miss_and_a_false_positive` · `test_correct_abstention_is_undefined_without_an_expected_empty_answer` · `test_relation_recall_is_zero_only_with_reference_relations` · `test_an_interview_turn_without_a_proposal_is_an_abstention` · `test_every_admissible_empty_case_passes_from_the_scorer_to_the_validator` (parametrized and compact: each knowledge task × `abstain` and `error` × every admissible combination of the four facts — extraction: `expect_abstain` yes or no, entities exactly when no abstention is expected, relations yes or no; consistency: `expect_abstain` yes or no, findings exactly when no abstention is expected; interview: relations yes or no; for each, the scorer's output on an empty prediction passes `score_problems` with the same facts, and a counterexample in which one registry value is flipped — a 0 turned into `None` or a `None` into 0 — is rejected by it) · `test_a_relation_through_an_ambiguous_target_is_a_hint` · `test_a_shortened_quote_locates_through_its_span` · `test_a_quote_must_occur_in_a_source` · `test_an_invented_extension_of_a_quote_is_invalid` · `test_two_quotes_locate_and_a_term_hits` · `test_a_negated_claim_is_at_most_a_lexical_hint` ("Das Alter ist hier kein Widerspruch" counts `claim_term_hits` and nothing more) · `test_right_quotes_without_a_claim_do_not_locate_a_success` · `test_a_duplicate_finding_counts_once_and_never_as_unmatched` (one located and one duplicate finding: `duplicate_findings == 1`, `unmatched_findings == 0`) · `test_a_finding_on_a_control_case_is_a_false_alarm` · `test_an_unmatched_finding_is_counted_not_judged` · `test_a_negation_in_a_reply_is_not_scored` · `test_slot_values_match_case_insensitively_and_through_aliases` · `test_set_metrics_are_undefined_when_both_sides_are_empty` · `test_an_error_makes_counts_undefined_and_the_success_zero` · `test_consistency_has_no_task_success` · `test_the_reference_scored_against_itself_is_perfect` for extraction and interview, and locates every reference for consistency.
Run `just test-file scripts/tests/test_ai_eval_scoring.py`: FAIL at collection.

- [ ] **Step 2: Implement the four scorers to the rules; the command passes.**

- [ ] **Step 3: Commit**

`just test-file scripts/tests/test_ai_eval_scoring.py && git add scripts/ai_eval/scoring scripts/tests/test_ai_eval_scoring.py && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(eval): add the domain scorers"`

### Task 3: Aggregation and the descriptive comparison

**Files:**
- Create: `scripts/ai_eval/describe.py`, `scripts/tests/test_ai_eval_describe.py`

**Interfaces:**
- Consumes: Task 1's `condition_fields`, `LEAF_PATHS`, `METRICS`.
- Produces: `MIN_PAIRS_FOR_INTERVAL = 10`; `Aggregate(mean, n_defined, n_error, defined: bool)`; `aggregate(record, metric) -> dict[tuple[str, str], Aggregate]` — one aggregate per `text_id` and language, whatever the repetitions: for `task_success` the mean over all repetitions, an error counting 0; for every other metric the mean over the repetitions with a defined value, `defined` only when there is one and no repetition is an error.
- `check_comparable(a, b, *, allow: tuple[str, ...]) -> list[str]` — every condition that differs, as a leaf path; a differing path is a problem unless it is in `LEAF_PATHS` and named in `allow`, and a differing database state is always a problem. Both accept local records only; a public projection is refused with `public_record`. `compare(a, b, *, allow) -> Comparison`.
- `Comparison` lists, per metric and per language: the pairs (`text_id`, the aggregate in a, in b, the difference where both are defined), `n_pairs_evaluable`, `n_pairs_blocked_by_error` (a case with an error repetition on either side), `n_cases` (distinct `text_id`; a translation is one case), the mean, lowest and highest difference, the counts of cases better, equal and worse in b, and the errors in each record. Across languages nothing is summed. It carries the exact sign counts (`better`, `worse`) over evaluable pairs and their two-sided exact probability as a descriptive figure. An interval is computed only when `n_pairs_evaluable` reaches `MIN_PAIRS_FOR_INTERVAL`, by a bootstrap over evaluable pairs with a fixed seed, and is marked `exploratory`; otherwise it is `None` with the reason `too_few_independent_pairs`.
- The module has no verdict, no tolerance and no equivalence. Its output always carries the sentence: "Descriptive figures on few independent cases; they support no claim of a difference or of equivalence."

- [ ] **Step 1: Write the failing tests**

`test_a_lockfile_difference_must_be_named_and_the_database_state_cannot` (Review Focus 5) · `test_a_difference_outside_the_named_allowance_is_refused` (the code versions differ and `allow` does not name `execution.code_version`) · `test_the_execution_form_can_never_be_allowed` (a product record and a portable one) · `test_a_missing_repetition_on_one_side_is_an_error` · `test_repetitions_are_aggregated_once_per_text_and_language` (three repetitions of a case give one pair contribution) · `test_a_case_with_an_error_repetition_is_blocked_for_rates_and_counted_for_task_success` · `test_four_equal_gains_give_no_interval_and_the_sign_figure` (four cases at +0.1: the interval is `None`, the sign figure is 4 to 0 with probability 0.125, and no verdict exists) · `test_all_zero_differences_are_reported_without_an_equivalence` · `test_a_translation_counts_once_and_languages_are_reported_apart` (ten cases × two languages × three repetitions: `n_cases == 10`) · `test_an_interval_from_ten_pairs_is_marked_exploratory_and_reproducible` · `test_an_undefined_value_stays_undefined_in_its_pair`.
Run `just test-file scripts/tests/test_ai_eval_describe.py`: FAIL at collection.

- [ ] **Step 2: Implement; the command passes.** No function in this module returns a verdict.

- [ ] **Step 3: Commit**

`just test-file scripts/tests/test_ai_eval_describe.py && git add scripts/ai_eval/describe.py scripts/tests/test_ai_eval_describe.py && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(eval): add aggregation and the descriptive comparison"`

### Task 4: Runner, the harness adapter, call budget, guards and the recipe

**Files:**
- Create: `scripts/ai_eval/runner.py`, `scripts/ai_eval/adapters/__init__.py`, `scripts/ai_eval/adapters/base.py`, `scripts/ai_eval/adapters/fake.py`, `scripts/ai_eval/__main__.py`, `scripts/tests/test_ai_eval_runner.py`
- Modify: `justfile` (one recipe beside `embed-eval`, `:113-115`), `.gitignore` (one line for the local records)

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces (`adapters/base.py`): `Conditions(prompt: PromptRef, output_schema: SchemaRef, model: ModelRef, settings: Settings, environment: Environment)`. `Adapter(Protocol)` with `kind`, `form`, `path`, `max_calls_per_unit`, `conditions() -> Conditions` and `async def run_unit(self, unit: Unit, repetition: int) -> UnitOutput`. `UnitOutput(NamedTuple)`: `prediction` (the answer in the shapes of Task 2, or `None`), `raw` (the answer text where the adapter has one, else `None`), `outcome`, `error_code`, `hints`, `product_latency_ms`, `attempts` (the claims of a knowledge job; 1 otherwise), `calls_complete`, `calls: list[CallRecord]`, `extra_scores` (only what an adapter alone can compute, such as the rewrite's canonical measures), `answer_sha256`, `prompt_version`, `schema_version`, `result_view: dict[str, object] | None`. The runner scores `prediction` with the task's scorer and `raw` with `hygiene`.
- Produces (`adapters/fake.py`): `FakeAdapter(behaviour: str)` with `kind = "fake"`, `form = "harness"` and `max_calls_per_unit = 0`; behaviours `empty` — extraction and consistency: `{"items": []}`; interview: a reply without a proposed entity; rewrite: the base passage back — with outcome `abstain` for the three knowledge tasks and `unchanged` for rewrite, so that every empty case the registry admits is a valid fake record; and `broken` (a sentence of prose with no prediction, outcome `error` and `invalid_json`). It simulates no model; `conditions()` reports every group as unknown.
- Produces (`runner.py`): `SCORE_BY_TASK`; `CallBudget(max_calls: int)` with `reserve(bound: int) -> bool` and `settle(bound: int, calls: int, complete: bool) -> None` — a completely listed unit is charged its listed calls, an incompletely listed one keeps its whole bound charged; `planned_calls(dataset, task, repetitions, adapter) -> int`; `async def run(dataset, adapter, *, task, repetitions, variant, execution: ExecutionRef, declared: dict[str, str], scorers, limitations, note = "", keep_raw = None, max_calls: int) -> RunRecord`; `write_record(record, runs_dir) -> Path` (file `<YYYYMMDD-HHMMSS>-<task segment>-<variant>.json`); `repository_root() -> Path`.
- The record's condition groups come from `adapter.conditions()` and from `declared`, the facts the operator named on the command line: a value the adapter observed has origin `observed`, one the operator named has `declared`, anything else `unknown`. The runner fills no condition from its own arguments. A consistency record always carries `contradiction_not_automatically_verified`; a case with `attempts` above 1 and incomplete calls adds `rolled_back_attempt_not_captured`.
- The loop, for every unit of `task` × repetition in order: reserve; when the budget is short, record `error` with `limit_reached`, `calls_complete = True` and no call, and go on; otherwise run, score, and settle. The adapter's exception becomes an `error` case with `harness_error` and `calls_complete = False`. `keep_raw` (G7) writes, per unit and repetition, exactly one file `<dir>/<dataset.id>/<task>/<case_id>-r<repetition>.json`: UTF-8, `json.dumps(…, ensure_ascii=False, indent=2, sort_keys=True)` and a final newline, with `case_id`, `text_id`, `lang`, `repetition`, `outcome`, `answer` and `result_view`. `answer` is the model's answer as text where an adapter has it — the assembled stream for the portable adapter; for rewrite the complete reconstructed passage, or the base passage for `unchanged` — else `None`, because the product path exposes no answer text of a knowledge task. `result_view` is the structured result in the shapes of Task 2 for the product path, else `None`. `answer_sha256` is the sha256 of the UTF-8 bytes of `answer` when it is not `None`, else of the canonical JSON (`sort_keys`, compact separators) of `result_view`; the record carries exactly this value. The file is written before the record; a failed write fails the run.
- Produces (`__main__.py`): `main(argv) -> int`; exit 0 on success, 2 on a refusal or an invalid record, 1 on an unexpected fault. `run` takes `--dataset`, `--task` and `--split` (all three required, no defaults; `all` is the only admitted split for `writing.rewrite`), `--lang` (repeatable; default every language of the manifest), `--adapter`, `--variant`, `--repetitions` (1), `--out` (`docs/superpowers/reports/ai-eval/runs`), `--max-calls` (default: the planned maximum; the plan line is printed before it is used), `--note`, `--keep-raw`, and for Tasks 7 and 8 `--provider`, `--base-url`, `--model`, `--api-key-env`, `--model-revision`, `--quantization`, `--tokenizer`, `--runtime`, `--hardware-class`, `--ram-gb`. There is no flag for an external target. `prove harness` loads the development split of every knowledge task, runs both fake behaviours, validates each record, compares the two with `--allow execution.path`, builds a report in a temporary directory, and prints one line per step. Adapters are imported lazily.
- Recipe in `justfile`, beside `embed-eval` and modelled on it: the comment line "Run the AI evaluation suite (advisory, not a gate; a real endpoint is named explicitly and must be local).", `ai-eval *args:`, and the body of `embed-eval` with `scripts.ai_eval` in place of `scripts.embedding_eval` (`justfile:113-115`).
- `.gitignore` gains the line `docs/superpowers/reports/ai-eval/runs/` (G10).

- [ ] **Step 1: Write the failing tests**, on a temporary fixture tree of two cases × two languages

`test_a_fake_empty_record_validates_for_every_knowledge_task` · `test_every_case_and_repetition_has_an_entry_even_when_the_adapter_errors` · `test_a_unit_is_not_started_when_the_remaining_budget_is_below_its_bound` (Review Focus 1: budget 1 left, a unit whose bound is 4: not started, `limit_reached`, zero calls) · `test_an_incomplete_capture_keeps_the_whole_reservation_consumed` (a unit with one listed call and `calls_complete = False` is charged its whole bound) · `test_a_rolled_back_attempt_with_incomplete_capture_stays_incomplete` (a synthetic unit with `attempts = 2` and `calls_complete = False`: the record carries `rolled_back_attempt_not_captured`, both token totals are `None`, `cost_complete` is false and the whole bound stays consumed) · `test_the_call_limit_stops_the_run_and_records_limit_reached` · `test_a_non_loopback_base_url_is_refused_and_no_flag_overrides_it` (G1 and G2; a capturing adapter records zero calls; no argument makes it pass) · `test_the_plan_line_precedes_the_first_call_and_names_the_limit` (G3) · `test_keep_raw_inside_the_repository_or_not_private_is_refused` (G7: inside, through a symbolic link, and a directory with mode `0o755`) · `test_keep_raw_writes_one_bound_file_per_unit` (name, byte form and digest as specified; the record's `answer_sha256` equals the file's) · `test_the_record_carries_no_raw_answer` · `test_stdout_carries_codes_counts_and_paths_only` (G8) · `test_local_records_are_ignored_by_git` (G10: `git check-ignore` names a path under `runs/`) · `test_prove_harness_passes_without_app_database_or_network` (`app` not in `sys.modules` afterwards; `socket.socket` blocked) · `test_the_core_imports_nothing_from_app` (AST over `scripts/ai_eval/**/*.py` except `adapters/app_worker.py`).
Run `just test-file scripts/tests/test_ai_eval_runner.py`: FAIL at collection.

- [ ] **Step 2: Implement the protocol, the harness adapter, the budget, the runner, the CLI and `prove`; the command passes.**

- [ ] **Step 3: Add the recipe and the ignore line**; `just --list` shows `ai-eval` beside `embed-eval`.

- [ ] **Step 4: Commit**

`just test-file scripts/tests/test_ai_eval_runner.py && git add scripts/ai_eval justfile .gitignore scripts/tests/test_ai_eval_runner.py && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(eval): add the runner, the call budget, the harness adapter and the guards"`

### Task 5: Validator and public projection

**Files:**
- Create: `scripts/ai_eval/validate.py`, `scripts/ai_eval/export.py`, `scripts/tests/test_ai_eval_validate.py`

**Interfaces:**
- Consumes: Task 1's contracts, `schema_problems`, `totals`, `compatibility_key`, `score_problems`, `load_dataset`, `fingerprint`; Task 4's runner.
- Produces: `CHANNELS = ("local", "published", "submissions")` · `MAX_NOTE = 280` · `MAX_EXPORT_BYTES = 262_144` · `MAX_CASES = 2_000` · `NOTE_FRAGMENTS` (`"://"`, `Bearer` followed by a space, `sk-`, `/home/`, `/Users/` and the at sign).
- `EXPORT_PATTERNS`: exactly the rules of this table; `test_every_public_field_has_a_rule` walks `PUBLIC_SCHEMA` and fails on a leaf without a rule.

| Public field | Rule |
|---|---|
| `schema` | the integer 1 |
| `created` | an ISO-8601 UTC stamp |
| `dataset` | `id` `^[a-z][a-z0-9-]{0,31}$`; `version` an integer ≥ 1; `sha256` 64 hex characters; `split` in `SPLITS`; `languages` a non-empty list of `de`, `en`, `fr`; `texts` and `units` integers ≥ 0 |
| `task`, `prompt.key` | in `TASK_KEYS`; `prompt.key` and `prompt.fingerprint` may be `None` (rewrite without a proposal) |
| `prompt.fingerprint`, `output_schema.fingerprint` | 64 hex characters or `None` |
| `execution` | `kind` and `form` in their tuples; `stream` and `repair_retry` booleans; `path` `^[a-z0-9][a-z0-9-]{0,31}$`; `code_version` 7 to 40 hex characters or `unknown` |
| `model` | `provider_kind` `^[a-z][a-z0-9-]{0,31}$`; `id` `sha256:` and twelve hex characters, or a publish label; `facts_sha256` 64 hex characters; `revision`, `quantization`, `tokenizer`, `runtime` absent unless given as a publish label |
| `settings` | `temperature` and `seed` a number or `None`; `max_output_tokens` an integer or `None`; `json_schema_mode` `none`, `json_schema` or `None` |
| `environment` | `python` `^3\.[0-9]+$`; `postgres`, `pgvector`, `schema_revision` `^[0-9][0-9A-Za-z._-]{0,31}$` or `None`; `lock_sha256` 64 hex characters or `None`; `hardware_class` `cpu`, `gpu` or `unknown`; `ram_gb` a number or `None` |
| `repetitions` | an integer ≥ 1 |
| `scorers` | values `^[0-9]+(\.[0-9]+){0,2}$` |
| `public_key` | 64 hex characters; recomputed by check 5 |
| `cases[].case_id`, `text_id`, `lang`, `repetition` | `case_id` `^[a-z]+-[0-9]{2}-(de|en|fr)$` and a unit of the dataset; `text_id` `^[a-z]+-[0-9]{2}$`; `lang` `de`, `en` or `fr`; `repetition` an integer ≥ 1 |
| `cases[].outcome`, `error_code`, `task_success`, `scores` | `outcome` in `OUTCOMES`; `error_code` in `ERROR_CODES` or `None`; `task_success` 0, 1 or `None` as the registry says; `scores` names in `METRICS` for the task, values finite numbers or `None` |
| `cases[].hints`, `limitations` | lists without repeats, values in `HINTS` and `LIMITATIONS` |
| `cases[].product_latency_ms`, `attempts`, `calls_complete` | an integer or `None`; an integer ≥ 0; a boolean |
| `cases[].calls[]` | `seq` an integer ≥ 1; `role` `primary`, `retry` or `attempt`; `outcome` `ok` or `error`; `http_status`, `latency_ms`, `input_tokens`, `output_tokens` an integer or `None`; `cost_usd` a number ≥ 0 or `None`; `error_code` `^[a-z0-9][a-z0-9-]{0,63}$` or `None` |
| `cases[].answer_sha256`, `prompt_version`, `schema_version` | 64 hex characters or `None` |
| `totals` | the fields of `Totals`: counts integers ≥ 0, rates and sums numbers or `None`, `calls_complete` and `cost_complete` booleans |

- `Validation(NamedTuple)` with `verdict` (`consistent` or `inconsistent`) and `problems: tuple[str, …]` — each problem is a code and a field path. `validate(record: object, *, datasets_root: Path, channel: str = "local") -> Validation`; `validate_file(path, *, datasets_root, channel) -> Validation`.
- `export(record_path: Path, *, datasets_root, publish_model: str | None = None, publish_facts: dict[str, str] | None = None, out_dir: Path = published_dir) -> Path` validates the local record first, replaces `model.id` by `sha256:` and the first twelve hex characters of its sha256 unless `publish_model` names a label, keeps only those of `model.revision`, `quantization`, `tokenizer` and `runtime` that `publish_facts` names, drops `note` and every `origin` dictionary, computes `public_key` over the projection, validates the result against `PUBLIC_SCHEMA`, and writes `<name>.public.json` into `docs/superpowers/reports/ai-eval/published/`.

**The nine checks. A record is `inconsistent` when any fails.**
1. Shape: the schema named by the channel (`RECORD_SCHEMA` for `local`, `PUBLIC_SCHEMA` for `published` and `submissions`) and `schema_problems` empty.
2. Known fixture version: `dataset.id` names a folder under `datasets_root`, and `version` and `sha256` equal the recomputed ones. Earlier versions stay in the repository, so an old record remains verifiable.
3. Coverage: the expected units are the dataset's units of the record's `task`, `split` and `languages`, times `repetitions`; a missing or an extra entry, a repeated pair, a `task` or `lang` that does not belong to its case, are each named.
4. Totals: `totals(cases)` equals the record's, to `1e-9`.
5. Key: a local record's `compatibility_key` and a public record's `public_key`, each recomputed, equal the record's.
6. Content: in a local record, `note` is at most `MAX_NOTE` characters and contains no fragment of `NOTE_FRAGMENTS`; in a public record, every string matches its `EXPORT_PATTERNS` entry.
7. Channel: a local record is not accepted in `published` or `submissions`; a public record is not accepted as `local`.
8. Size and count: at most `MAX_CASES` cases; a public file at most `MAX_EXPORT_BYTES`.
9. Scores: `score_problems` empty for every case, with that case's `CaseFacts` from the dataset the record names.

The module writes nothing but the projection it is asked for. A rejected file is reported by file name and problem codes only.

- [ ] **Step 1: Write the failing tests**, each from a record the runner writes with `fake`

`test_a_quality_record_is_exported_validated_as_a_submission_and_reported` (the whole chain on a structural quality record built in the test — form `product`, kind `app`, ran cases with listed calls — never on a fake record: `runs/` → `export` → the file moved to a temporary `submissions/` → `validate_file(channel = "submissions")` → `build_report` lists it under community self-reports) · `test_a_fake_projection_stays_a_technical_proof_in_the_submissions_directory` · `test_every_public_field_has_a_rule` · `test_two_runs_that_differ_in_a_model_fact_never_share_a_public_key` · `test_the_projection_drops_the_local_key_and_carries_a_public_key` · `test_an_answer_like_key_at_depth_is_rejected_naming_the_path` (Review Focus 3) · `test_a_metric_of_another_task_is_inconsistent` · `test_a_rate_above_one_is_inconsistent` (`precision = 12` with a total recomputed to match) · `test_a_score_defined_where_the_registry_says_undefined_is_inconsistent` · `test_a_private_looking_identifier_is_hashed_or_refused` (Review Focus 3: a model id is hashed by default; `Meine private Geschichte` and `daten/privat/manuskript` are refused as publish labels; `server.intern` is refused because a label admits no dot) · `test_the_projection_carries_no_note_and_no_origin` · `test_a_repeated_case_pair_is_inconsistent` · `test_a_missing_case_is_inconsistent` · `test_a_fabricated_total_is_inconsistent` · `test_a_record_from_an_older_fixture_version_still_validates` · `test_a_local_record_in_a_public_channel_is_inconsistent` and the reverse · `test_an_oversized_export_is_refused` · `test_rejected_files_are_listed_by_name_and_codes_only` (the printed problems contain nothing of a planted private string) · `test_validate_writes_nothing`.
Run `just test-file scripts/tests/test_ai_eval_validate.py`: FAIL at collection.

- [ ] **Step 2: Implement both modules and the CLI's `validate` and `export`; the command passes.**

One rule closes the publish labels: a label matches `^[A-Za-z0-9][A-Za-z0-9_+-]{0,40}$` — letters, digits, underscore, plus and hyphen, no dot, no slash, no colon and no space — so that neither a path, nor an address, nor a host name can be passed as a label. A model name that contains a dot or a colon is published under a name of the operator's choice or stays hashed.

- [ ] **Step 3: Commit**

`just test-file scripts/tests/test_ai_eval_validate.py && git add scripts/ai_eval/validate.py scripts/ai_eval/export.py scripts/ai_eval/__main__.py scripts/tests/test_ai_eval_validate.py && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(eval): validate records and project public data"`

### Task 6: The fixture set `knowledge-v1`

**Files:**
- Create: `scripts/ai_eval/fixtures/README.md`, `scripts/ai_eval/fixtures/knowledge-v1/manifest.json`, `scripts/ai_eval/fixtures/knowledge-v1/cases/<task>/<text_id>.json` (thirty files, two units each), `scripts/tests/test_ai_eval_fixtures.py`

**Interfaces:**
- Consumes: Task 1's loader and Task 4's runner. Text ids `ext-01` to `ext-10`, `con-01` to `con-10`, `int-01` to `int-10`; six `dev` and four `heldout` per task, the same for both languages.

**What a case contains.**

| Task | Unit fields | Reference |
|---|---|---|
| Extraction | `novel_title`, `chapter_title`, `body` (400–900 characters of scene prose) | `entities[]` with `name`, `type`, `aliases[]` (an alias may carry `"ambiguous": true`), `required`, `relations[]` with `target` and `type`; `expect_abstain` |
| Consistency | `novel_title`, `chapter_title`, `bodies[]` (two or three chapters, together at most 12,000 characters) | `findings[]` with `match_terms[]` (one to three words naming the attribute, per language) and `quotes[]` (exactly two, verbatim, one per side); `expect_abstain`; `trap` (a label) |
| Interview | `novel_title`, `entity_type`, `text` (the author's first message, 60–400 characters) | `name`, `aliases`, `tags`, `content_terms[][]`, `relations[]` |

**Required traps, per task and language.** Extraction: four to eight required entities of at least three types; in at least four cases one identity with an alias that a second character could share by role, marked ambiguous; at least four cases with a reference relation and at least two with none; two cases without an extractable entity. Consistency: six cases with one or two contradictions between chapters (an age, a date or timeline, a drifting name, a fact stated two ways); four control cases whose trap is no contradiction (a move between scenes, a change over time, two characters with similar names). Interview: every case states two to four facts; at least four cases have a reference relation and at least two have none.

**Rights and review (D17).** The manifest carries `rights` with a statement that the texts are original work written for Narrare, redistributed under the repository's licence, with no third-party material; each contributor confirms this in `confirmations` with contributor, date and statement, recorded when the case is written. Each case names `authors` and `reviewed_by`. With one reviewer the manifest says `review: single` and the README says that no independent second check took place. Nobody real, no personal data, no copied passage; any third-party material would have to be licensed and listed in `THIRD-PARTY-NOTICES.md`.

The README states origin, rights and review; that these texts may occur in model training or prompt tuning, so results hold for these cases; that the held-out cases are public, so they are a reserved public test set and not a blind generalisation proof; the split rule (development comparisons and prompt work use `--split dev`); and that a changed byte is a new version while earlier versions stay.

- [ ] **Step 1: Write the failing tests in `test_ai_eval_fixtures.py`**

`test_the_fixture_set_loads_and_is_balanced` (ten cases per task, six development and four held-out, one German and one English unit each: sixty language versions) · `test_each_task_has_its_traps` · `test_every_chapter_stays_below_the_analysis_limit` (20,000 characters each) · `test_every_consistency_case_forms_one_chapter_group` (its chapters together at most 12,000 characters, per language) · `test_the_texts_keep_the_agreed_lengths` · `test_every_case_names_its_authors_and_reviewer` · `test_the_fingerprint_is_pinned` (a constant in the test equals `fingerprint(…)`) · `test_the_empty_fake_run_scores_nothing_and_counts_everything` (no undefined metric is set; with one repetition `n_total` is 12 per task for `dev`, 8 for `heldout` and 20 for `all`).
Run `just test-file scripts/tests/test_ai_eval_fixtures.py`: FAIL because the folder is missing.

- [ ] **Step 2: Write the thirty cases, their English versions and the references** to the tables above; one person writes and checks them (D10); the manifest records it.

- [ ] **Step 3: The command passes.**

- [ ] **Step 4: Commit**

`just test-file scripts/tests/test_ai_eval_fixtures.py && git add scripts/ai_eval/fixtures scripts/tests/test_ai_eval_fixtures.py && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(eval): add the first knowledge fixture set"`

### Task 7: The in-app adapter on the current execution path

**Files:**
- Create: `scripts/ai_eval/adapters/app.py`, `scripts/ai_eval/adapters/app_worker.py`, `scripts/tests/test_ai_eval_app_adapter.py`

**Interfaces:**
- Consumes: Task 4's `Adapter`, `UnitOutput` and guards; Task 6's units. `max_calls_per_unit` is 4 for extraction and consistency (two attempts, each up to two calls; a consistency case is one chapter group), 2 for the interview and 1 for rewrite.
- Produces (`app.py`, no import of `app`): `AppAdapter(path, *, provider, base_url = None, model = None, api_key_env = None, stand_in_answers: tuple[str, …] = (), stand_in_usage = True, stand_in_crash_after = None, stand_in_fail_first_attempt = False, poll_deadline_s = 120.0)`. `provider` is `fake`, `stand-in` or `environment`; G1 and G2 apply before the worker starts; the key is read only from the variable `api_key_env` names and only for `environment`.
- The parent starts `python -m scripts.ai_eval.adapters.app_worker` once per run with the environment of G4 exactly and speaks JSON lines: `{"op": "start", …}` → `{"op": "started", "database", "environment", "conditions"}`; `{"op": "unit", "case_id", "repetition"}` → `{"op": "result", "case_id", "repetition", "output", "observed"}`; `{"op": "stop"}` → `{"op": "stopped", "database_dropped"}`. `AppAdapter.conditions()` returns what `started` reported. `observed` holds what the case really used: `prompt_key`, `prompt_version`, `schema_version`, `provider_kind`, `model`, `model_revision` and `model_config_hash`, each with its origin.
- Produces (`app_worker.py`, the only module that imports `app`):
  - Start: refuse when `NARRE_DATABASE_URL` is set (G5); create `test_database(prefix="narrare_ai_eval")`, call `ensure_database`, set `NARRE_DATABASE_URL`, then `init_schema(url)`; check the name's prefix; set `NARRE_ALLOW_FAKE=1` and `NARRE_EMBEDDING_PROVIDER=fake`. For `fake` set `NARRE_LLM_PROVIDER=fake`. For `stand-in` start one `chat_vendor()`, set `NARRE_LLM_PROVIDER=openai-compatible`, `NARRE_LLM_BASE_URL` and `NARRE_LLM_MODEL` to it and `NARRE_LLM_API_KEY` to `stand-in-not-a-key`; the stand-in serves `stand_in_answers` in order, the last one for every further request (`set_answer` is called again after each recorded request); with `stand_in_usage = False` the worker omits the usage frame by patching the vendor's frame builder for this run. For `environment` set the three `NARRE_LLM_*` values the parent passed and the key only when the named variable is set. Then import `app` from `app.api.main` and build `AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")`; insert `User(id=LOCAL_USER_ID)`.
  - Read the database state once: `SHOW server_version`, the `vector` extension's `extversion`, `alembic_version.version_num`, all `observed`; the dependency state is the sha256 of the checkout's `uv.lock`.
  - Seed as the knowledge tests do: `POST /api/writing/novels` with `{"title"}`, `POST /api/writing/novels/{id}/chapters` with `{"title"}`, `POST /api/writing/chapters/{id}/scenes` with `{"body"}`.
  - Extraction and consistency: enqueue (`POST /api/knowledge/extraction/{novel_id}` with `{"chapter_id"}`, `POST /api/knowledge/consistency/{novel_id}`); until the job is `done` or `failed`, call `Worker(Session, handlers).run_once()` and `GET /api/jobs/{job_id}`, counting the claims `run_once()` reports: that count is the attempt count, recorded as `attempts`. With `stand_in_fail_first_attempt` the worker makes the first claim fail **before its commit**, the way a failed attempt fails in the product: for that claim only, it replaces `require_provider` in the knowledge modules — the seam the knowledge tests patch (`app/capabilities/knowledge/tests/test_extraction.py:193-196`) — by a function that returns the real provider wrapped so that its second `stream` call in that claim raises a plain `RuntimeError`. With `stand_in_answers` giving an invalid answer first, the handler's retry raises, the handler ends before its own commit (`extraction.py:93-102`, `consistency.py:174-175`), the session rolls back the first call's audit row, and the lane re-queues the job (`worker.py:183-188`). Predicted items are the novel's suggestions and findings. `product_latency_ms` runs from the enqueue to the terminal state.
  - Calls of a knowledge case: from `GET /api/knowledge/runs/{run_id}` (`calls[]` with status, tokens, cost and latency), one `CallRecord` each in order. `calls_complete` is true when the job is `done` and was claimed once. With more than one claim the run lists the last attempt only: under `stand-in` every request the stand-in recorded is listed with `role = attempt` and the list is complete; with another provider `calls_complete = False` and the limitation `rolled_back_attempt_not_captured`. A job that ends `failed` follows the same rule: the recorded requests under `stand-in`; otherwise nothing is listed, `calls_complete = False` and `calls_not_persisted`.
  - Interview: open a session, take one turn (`POST /api/chat/sessions/{id}/turns` with `{"text"}`); the answer is `reply` and `proposal` of the turn. Before the turn the worker notes the newest `llm_calls.created_at` of the local user; after it, every row with `prompt_key = knowledge.entity-interview` and a later `created_at` is a call of the case, in order — two when the turn retried — read with `rows(database, …)` on the throwaway database only. `calls_complete` is true when there is at least one row, else false with `calls_not_persisted`.
  - A `done` job with rows is `ok`; a `done` job without rows is `abstain`. A turn whose proposal carries a name, an alias, a tag, content or a relation is `ok`; a turn that ran and left no proposed entity is `abstain`, the product's own state after such a turn. A `failed` job is `error` with `task_failed`.
  - Stop: drop the database and answer `stopped`. The parent verifies on every exit path that no database with the prefix remains (G6).
- The record's condition values come from `conditions()` and from the cases' `observed`, never from the runner's arguments: the request settings are `None` with origin `unknown` and the limitation `request_settings_not_exposed`; the model revision is `unknown` unless the operator declared it; if `model_config_hash` differs between the cases of one run, the record is refused as `mixed_model_config`. Truncation is not signalled by the product path (`truncation_not_signalled`).

- [ ] **Step 1: Write the failing tests**, each under the 30-second limit, each with its own worker

`test_the_fake_provider_run_answers_every_unit` (two units of each knowledge task; the record validates) · `test_an_interview_turn_without_a_proposal_is_an_abstention` (a stand-in answer with a reply and empty slots: outcome `abstain`, `no_proposal`, the record validates) · `test_the_stand_in_records_the_request_with_roles_and_schema` · `test_a_repeated_request_lists_both_calls_under_the_case` (a prose answer and a valid one within one attempt: two calls, the second `role = retry`, the job `done`, `calls_complete = True`) · `test_a_rolled_back_first_attempt_is_detected_when_the_second_succeeds` (Review Focus 2: `stand_in_fail_first_attempt = True` and answers prose, then valid: two claims, so `attempts == 2`, and a recorded request in each; the persisted run, read through `GET /api/knowledge/runs/{run_id}`, lists exactly one call — the successful attempt's — which is the product path's own limit; the record lists both recorded requests with `role = attempt`) · `test_every_audit_row_of_an_interview_turn_is_listed` (Review Focus 2: prose then valid: two rows, both listed) · `test_a_run_without_usage_reports_unknown_tokens` (`stand_in_usage = False`: every token count is `None` and `unknown_token_cases` equals the number of calls) · `test_a_consistency_case_within_the_group_limit_needs_one_request_per_attempt` · `test_an_oversized_consistency_unit_needs_several_requests` (bodies over 20,000 characters in total: more than one request per attempt, observed at the stand-in) · `test_the_environment_provider_is_refused_without_an_explicit_base_url_and_model` · `test_a_non_loopback_base_url_is_refused` · `test_real_looking_environment_values_are_neither_used_nor_forwarded` (the parent's environment carries a remote `NARRE_LLM_BASE_URL`, an `OPENAI_API_KEY` and a `NARRE_LLM_MODEL`; `fake` and `stand-in` records and the worker's reported environment contain none of them, and the stand-in's recorded requests carry no bearer token but the dummy) · `test_the_worker_refuses_an_inherited_database_url` · `test_the_database_name_is_checked_before_seed_and_drop` · `test_an_early_worker_exit_leaves_no_database_behind` (`stand_in_crash_after = "start"`) · `test_an_interrupted_parent_leaves_no_database_behind` · `test_the_run_facts_come_from_the_executed_run` · `test_mixed_model_config_hashes_refuse_the_record`.
Run `just test-file scripts/tests/test_ai_eval_app_adapter.py`: FAIL at collection.

- [ ] **Step 2: Implement both modules; the command passes.**

- [ ] **Step 3: Commit**

`just test-file scripts/tests/test_ai_eval_app_adapter.py && git add scripts/ai_eval/adapters scripts/tests/test_ai_eval_app_adapter.py && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(eval): drive the knowledge tasks through their real paths"`

### Task 8: The portable adapter and the exported requests

**Files:**
- Create: `scripts/ai_eval/adapters/openai_compatible.py`, `scripts/ai_eval/fixtures/knowledge-v1/requests/dev/<case_id>.json` (generated, committed), `scripts/tests/test_ai_eval_openai_adapter.py`

**Interfaces:**
- Consumes: Task 7's stand-in mode and `chat_vendor()` in the tests. `max_calls_per_unit` is 1.
- Export: `export-requests --dataset <id> --task <task> --split <split>` runs the product path under `stand-in` and writes one file per unit with `case_id`, `text_id`, `lang`, `prompt_key`, `prompt_fingerprint`, `schema_fingerprint` and the recorded request body itself: `messages` with their roles and content, `response_format` with the complete schema when the product sent one, `stream` and `stream_options`. Each file carries its sha256. The development split is written under `requests/dev/`; `--split heldout` is required to write `requests/heldout/`, and nothing else writes there; a record holds one split, so a comparison of two development records can never contain a held-out case.
- Produces: `OpenAICompatibleAdapter(base_url, model, *, timeout_s = 120.0)`, `kind = "openai-compatible"`, `form = "portable-raw"`; G1 and G2 apply. For a unit it sends the recorded body verbatim, with `model` replaced by the named model, as a streaming request (`httpx` `stream()`), assembles `delta.content` in order, takes usage from the usage chunk when it comes, and ends at `[DONE]` or at the end of the stream. Outcomes: a stream that ends without a finish frame is `ok` with the hint `incomplete_stream` when the text parses, else `error` with `invalid_json`; text that parses but does not have the task's answer shape (`{"items": […]}` for extraction and consistency, an object with `reply` and `slots` for the interview) is `error` with `wrong_shape`; a transport failure or an HTTP status other than 200 is `error` with `refused`. For the interview, an answer whose slots are all empty and that has no relation is `abstain`, as in the product path. One request per unit, no repair, no retry (`repair_retry = False`; limitation `portable_without_repair_or_retry`); `calls_complete` is true whenever a request was sent.
- `conditions()` reports the prompt and schema fingerprints of the exported request and the settings the request body carries as `observed`, the model name as sent as `observed`, and a database state of `None` with origin `unknown`. A portable record is never compared with a product record: `compare` refuses the execution form (Task 3).

- [ ] **Step 1: Write the failing tests**, over real local HTTP

`test_a_run_needs_an_explicit_base_url_and_model` · `test_the_replayed_request_carries_roles_schema_and_streaming` · `test_a_streamed_answer_is_assembled_and_scored` · `test_a_stream_without_usage_reports_unknown_tokens` · `test_a_stream_without_a_finish_frame_is_ok_with_the_closed_hint` · `test_valid_json_with_the_wrong_answer_shape_is_wrong_shape` · `test_a_wrong_path_or_status_is_a_transport_error` · `test_invalid_json_is_an_error_not_a_repaired_answer` · `test_the_committed_requests_match_a_new_export` · `test_the_development_export_contains_no_heldout_case` · `test_the_core_runs_without_the_app_in_isolated_mode` (portability proof: `scripts/` — `__init__.py` and `ai_eval/` — copied to a temporary directory outside the repository; the process runs `python -I -c` with `runpy.run_module("scripts.ai_eval", run_name="__main__")` after `sys.path.insert(0, <copy>)`, because the isolated mode leaves the working directory off the import path; `PYTHONPATH` and `VIRTUAL_ENV` are unset; the process first asserts `importlib.util.find_spec("app") is None`; then `validate <record>` answers `consistent` and a portable run against a `chat_vendor()` the test started writes a record that validates).
Run `just test-file scripts/tests/test_ai_eval_openai_adapter.py`: FAIL at collection.

- [ ] **Step 2: Implement the adapter and `export-requests`, export the development requests; the command passes.**

- [ ] **Step 3: Commit**

`just test-file scripts/tests/test_ai_eval_openai_adapter.py && git add scripts/ai_eval/adapters/openai_compatible.py scripts/ai_eval/__main__.py scripts/ai_eval/fixtures/knowledge-v1/requests scripts/tests/test_ai_eval_openai_adapter.py && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(eval): add the portable adapter and the exported requests"`

### Task 9: Comparison on the CLI, report and provenance

**Files:**
- Create: `scripts/ai_eval/report.py`, `scripts/tests/test_ai_eval_report.py`, `docs/superpowers/reports/ai-eval/README.md`, `docs/superpowers/reports/ai-eval/curated.json`

**Interfaces:**
- Consumes: Task 3's `check_comparable` and `compare`; Task 5's `validate_file`.
- Produces: `changed_paths(code_a: str, code_b: str) -> dict[str, list[str]]` — `git diff --name-only` between the two code versions, grouped into `execution_layer` (paths under `app/kernel/llm/`) and `other`; `dependency_changes(code_a, code_b) -> dict[str, int]` — the number of changed lines in `uv.lock` and the number of dependency names that changed. Both are filled when `allow` names `execution.code_version` or `environment.lock_sha256` and are part of the comparison's output as `uncontrolled_changes`.
- The CLI's `compare A B --allow <leaf path>… [--out path]`: refuses with every differing condition when one is not allowed, otherwise writes the `Comparison` as JSON and prints its table and its fixed sentence.
- `CuratedEntry(record, level, by, on, basis)`, where `basis` names another record file and the pull request that brought it; `load_curated(path)`; `build_report(published_dir, submissions_dir, curated) -> str` — it reads public projections only, each through `validate_file` with its channel; `build_local_report(runs_dir, …) -> str` adds the local records and is never committed. `write_report(markdown, path)`.
- Provenance follows the directory (D7): `published/` is the project's own run, `submissions/` a community self-report, `curated.json` the maintainers' promotion. Four sections never merge rows: "Technical proof" (every record whose `execution.form` is in `PROOF_FORMS`), "Local quality runs" (`product` from `published/`), "Community self-reports — validated for consistency only", "Reproduced and curated — maintainer decisions". A rejected file is listed by file name and problem codes only. Rows are grouped by compatibility key and ordered by date; no row is marked best. Its first two sentences are fixed: "Numbers are comparable only within one compatibility key; rows under other keys stay listed, never ranked against these." and "These results hold for the published cases; they do not generalise to unknown manuscripts." Every consistency row carries "contradictions not automatically verified", and a record with a case whose calls are not complete carries "calls incomplete" in every row it appears in.
- A `reproduced` entry needs a `basis` that names a record of the same compatibility key that came through another pull request; otherwise `load_curated` raises `ValueError`. `curated.json` starts as an empty list.
- The README states the modes and guards, the three proofs, the submission path (a pull request adding one public projection under `submissions/`; a maintainer validates before merge), what is never accepted, the provenance rule, that publish labels are the operator's responsibility and that a model name with a dot or a colon is published under a chosen name or hashed, the limits of the held-out split, that local records are ignored by Git, and that no record changes a shipped default.

- [ ] **Step 1: Write the failing tests**, on temporary directories

`test_one_record_passes_validator_compare_and_report` · `test_compare_refuses_every_unallowed_difference_and_names_it` · `test_uncontrolled_changed_paths_are_listed` (a temporary git repository with one change under `app/kernel/llm/` and one elsewhere) · `test_dependency_changes_are_listed_when_the_lockfile_is_allowed` (Review Focus 5) · `test_the_report_reads_public_projections_only` (a local record with a `note` under `runs/` appears in no committed report) · `test_provenance_follows_the_directory` · `test_the_report_keeps_the_four_sections_apart` · `test_a_fake_provider_run_appears_under_technical_proof` · `test_a_stand_in_run_appears_under_technical_proof` · `test_an_invalid_record_is_listed_by_name_and_codes` · `test_a_rejected_submission_mirrors_nothing_private` · `test_a_single_record_changes_no_default` (no file outside `reports/ai-eval` differs; the text names no product configuration) · `test_no_row_is_marked_best` · `test_reproduced_requires_a_record_from_another_pull_request` · `test_the_report_carries_its_two_fixed_sentences` · `test_every_consistency_row_says_its_contradictions_are_not_verified` · `test_incomplete_calls_are_visible_in_every_row` · `test_a_fake_projection_in_submissions_is_a_technical_proof`.
Run `just test-file scripts/tests/test_ai_eval_report.py`: FAIL at collection.

- [ ] **Step 2: Implement `report.py` and the CLI part; the command passes.**

- [ ] **Step 3: Write the README and the empty `curated.json`.**

- [ ] **Step 4: Commit**

`just test-file scripts/tests/test_ai_eval_report.py && git add scripts/ai_eval/report.py scripts/ai_eval/__main__.py scripts/tests/test_ai_eval_report.py docs/superpowers/reports/ai-eval && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(eval): compare named differences and report by provenance"`

### Task 10: Rewrite passages and the human sheets

**Files:**
- Create: `scripts/ai_eval/human.py`, `scripts/ai_eval/fixtures/rewrite-v1/manifest.json`, `scripts/ai_eval/fixtures/rewrite-v1/cases/<text_id>.json` (ten files), `scripts/tests/test_ai_eval_human.py`
- Modify: `scripts/ai_eval/adapters/app_worker.py` (the rewrite unit), `scripts/ai_eval/adapters/app.py`

**Interfaces:**
- Rewrite in the worker: a unit carries `passage` and `instruction`. The worker seeds one scene with the passage, reads `SceneRead.body_version` and posts `{"passage", "instruction", "expected_version"}` to `POST /api/writing/novels/{novel_id}/scenes/{scene_id}/proposals`. The complete result passage is `apply_hunks(base_passage, [(hunk.base_start, hunk.base_end, hunk.replacement) for hunk in hunks])` — the product's own function (`app/capabilities/writing/textdiff.py:155`). `proposal = null` is `unchanged`, not an abstention; its result passage is the base passage itself. An exception is `error`. The one call is every `llm_calls` row with `task_key = writing.rewrite` and a `created_at` later than the watermark taken before the request, read on the throwaway database.
- `canonical_stable` and `canonical_delta_chars` are computed in the worker with `canonicalize(answer, SCENE_PROFILE_ID)` on the **product result**; the record carries `raw_generation_not_accessible`. A case with a proposal carries its `prompt_version` and `schema_version`; an `unchanged` case carries none and the record carries `versions_not_recorded_for_unchanged`. The record's `PromptRef` and `SchemaRef` are the versions of the first case that has them, else `None`.
- `rewrite-v1`: ten German passages of 300–600 characters with one instruction each of at most 200 characters; no split; `run` takes `--split all` for them.
- Produces (`human.py`): `CRITERIA = ("instruction", "meaning", "voice", "readability")`; `prepare_rewrite(run_a, raw_dir_a, run_b, raw_dir_b, *, raters = 1, seed, out_dir) -> Path` — the take rule is fixed before any rating: the first repetition whose outcome is `ok` or `unchanged`, in record order; for `unchanged` the rated text is the passage. A case without such a take in both runs is an incomplete pair, listed in the key file and never rated; errors and incomplete pairs are counted apart from ties. Before anything is shown, each hand-over file is read and bound to its record: the `case_id` and `repetition` inside must match the file name and exist in the record with the outcome the take rule selected; `prepare_rewrite` compares the sha256 of the `answer` text's UTF-8 bytes with the record's `answer_sha256`, `prepare_knowledge` the sha256 of the canonical JSON of `result_view`; a file that does not match, or is missing, stops the preparation and names the file. Sides are swapped per pair with `random.Random(seed)` and balanced; `out_dir` is outside the repository and private (G7); one `sheet-<n>.md` per rater and one `key.json` with mode `0o600` show the passage, the instruction, Left, Right, the four criteria and one overall verdict, each left, tie or right, with an optional reason. `prepare_knowledge(run, raw_dir, *, n, seed, out_dir) -> Path` draws `n` cases with outcome `ok` or `abstain` with a fixed seed and lists the result view beside the scorer's classification: for extraction and interview `agree` or `disagree` per line; for consistency every located reference with the predicted `summary` and `detail` and the question whether the stated contradiction is true (`yes`, `no` or `partly`). `tally(dir) -> Tally` reads `ratings-<n>.json`, unblinds with the key and returns structured, text-free verdicts per pair, per rater and per criterion, the incomplete pairs, and for every rated text its `case_id`, `lang`, `repetition` and `answer_sha256`; it names the run files' sha256, the dataset fingerprint and the scorer versions. For consistency it reports how many located findings were confirmed, partly confirmed and denied. Reasons stay in the private directory.
- One rater: the tally says `single judgement; no agreement is reported` and carries `single_rater`. Two or more: each rater's tally is shown apart, then percent agreement; Cohen's kappa only when both raters vary, else the reason `kappa_undefined`. No pair is decided by majority. When every pair is a tie, no win share and no interval are given.
- The CLI: `human prepare-rewrite`, `human prepare-knowledge`, `human tally <dir> --out <path>`.

- [ ] **Step 1: Write the failing tests**

`test_several_hunks_rebuild_the_complete_passage` (two separated changes, an insertion, a deletion and an untouched region) · `test_an_unchanged_passage_is_not_an_abstention` · `test_an_unchanged_rewrite_passage_records_no_versions_and_says_so` · `test_canonical_stability_is_measured_on_the_product_result` · `test_the_rewrite_call_is_the_audited_row` · `test_the_rewrite_fixture_set_loads` (ten German passages) · `test_the_take_rule_selects_the_first_usable_repetition` · `test_an_unchanged_take_is_rated_as_the_base_passage` (Review Focus 4) · `test_a_case_without_a_take_in_both_runs_is_an_incomplete_pair` · `test_a_raw_file_that_does_not_hash_to_its_record_is_refused` (Review Focus 4: a swapped and a replaced file) · `test_a_rewrite_result_reaches_the_rating_sheet_end_to_end` (a positive run from the worker: a stand-in answer that differs from the passage gives a proposal, the runner writes the reconstructed passage, `prepare_rewrite` binds it by digest and the sheet shows it complete) · `test_a_consistency_result_view_reaches_the_check_sheet` (a stand-in answer with a finding quoting the case gives a persisted finding, the runner writes its `result_view`, `prepare_knowledge` binds it by digest and the sheet lists the located reference with the predicted summary) · `test_sides_are_balanced_and_reproducible` · `test_a_directory_inside_the_repository_is_refused` · `test_the_key_file_is_not_part_of_a_sheet` · `test_one_rater_is_labelled_and_reports_no_agreement` · `test_two_raters_are_shown_apart_before_their_agreement` · `test_kappa_is_given_only_when_defined` · `test_all_ties_give_no_win_share` · `test_the_tally_carries_no_text_and_binds_each_text_to_its_case` · `test_the_knowledge_sheet_draws_its_sample_reproducibly` · `test_the_consistency_sheet_asks_whether_the_stated_contradiction_is_true`.
Run `just test-file scripts/tests/test_ai_eval_human.py`: FAIL at collection.

- [ ] **Step 2: Implement the rewrite unit, `human.py` and the CLI part; write the ten passages; the command passes.**

- [ ] **Step 3: Commit** without any reference to issue #1439 (D14).

`just test-file scripts/tests/test_ai_eval_human.py && git add scripts/ai_eval scripts/tests/test_ai_eval_human.py && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(eval): add the rewrite passages and the human sheets"`

### Task 11: The three cost-free proofs

No model is called, no endpoint outside loopback is reached.

- [ ] **Step 1: Harness proof.** Run `uv run python -m scripts.ai_eval prove harness`. Expected: one line per knowledge task and behaviour, each `validates`, then `compare: ok` and `report: ok`; no database, no network.
- [ ] **Step 2: Product proof.** Run `just test-file scripts/tests/test_ai_eval_app_adapter.py`. Expected: every test passes with dummy credentials and no remote access.
- [ ] **Step 3: Portability proof.** Run `just test-file scripts/tests/test_ai_eval_openai_adapter.py`; then copy `scripts/` (`__init__.py` and `ai_eval/`) into a directory outside the repository and run, there, without an active virtual environment, `PYTHONPATH=. uv run --no-project --with httpx --python 3.14 python -m scripts.ai_eval validate <record>`. Expected: `consistent`. Record the three outputs in the pull request.
- [ ] **Step 4: Commit** nothing beyond the outputs' mention in the pull request; local records stay ignored (G10).

---

## Migration comparison — binding before any replacement

This section fixes this plan's binding hand-over conditions: Parts A and B before the first pull request that replaces an execution path, Part C before the old path is removed. The plan does not assert that any other plan has taken them up. Nothing in it runs a model unless Part C says so. Issue #1439 is outside this proof (D14).

**Part A — secure the old state.**
1. Name the old-side commit: the latest commit before the replacement that already contains every other behaviour change to the knowledge tasks (Gesamtbericht 07, 14 and 15 among them, once merged), so that what remains between old and new is the execution layer and, where the migration needs it, the lockfile.
2. Record what a record of that commit carries: `execution.code_version`, `environment.lock_sha256`, `dataset.sha256` and `scorers`.
3. Start it reproducibly beside the candidate: `git worktree add <path> <old commit>` and `uv sync` there, from its own `uv.lock`; document one successful stand-in run of every knowledge task from that worktree. No second product implementation enters `main`.
4. Prove the same database state: old and new may use separate throwaway databases; what counts is that both records carry the same `postgres`, `pgvector` and `schema_revision`.

**Part B — rehearse across the two commits, with the stand-in.** Run every knowledge task from the old worktree and from the candidate against the same stand-in answers; pair and compare the domain results with `compare … --allow execution.path execution.code_version environment.lock_sha256`, the last one only when the lockfiles differ. Name every allowed difference beforehand — only leaf paths in `LEAF_PATHS`, the database state never. Read `uncontrolled_changes` and `dependency_changes`: a path outside `app/kernel/llm/` or a dependency that is not the migration's own stops the rehearsal until it is explained or the old-side commit is moved (Part A, step 1).

**Part C — the real comparison, only on the Owner's approval.** The approval names the model, the loopback endpoint, the repetitions and the split; an external endpoint stays closed (D15). When it is given:
1. Legacy run: for each knowledge task and each split, `uv run python -m scripts.ai_eval run --dataset knowledge-v1 --task <task> --split <dev|heldout> --adapter app --provider environment --base-url <approved> --model <approved> --variant legacy-<label> --repetitions <approved> --keep-raw <private directory>` from the old worktree; `--keep-raw` writes the private result views the human check of step 5 needs.
2. Candidate run: the same command from the candidate, on identical cases and with its own private directory.
3. Interleave the two in time as closely as the endpoint allows — legacy and candidate alternating per task and split — so that provider drift strikes both sides alike.
4. Pair and compare the domain end results: `compare <legacy> <candidate> --allow execution.path execution.code_version environment.lock_sha256`. This comparison record is the adoption proof (ADR-105 rule 9); the old path is removed only after it exists, and for the consistency task only together with step 5.
5. The human check of the consistency results: `human prepare-knowledge` on each side's consistency record draws the sample from the private result views, the person answers for every located finding whether the stated contradiction is true, and `human tally` yields the text-free tally of each side. Both tallies belong to the evidence. Without them a consistency comparison shows located passages, not verified contradictions (D18), and is no adoption proof for that task.
6. Rewrite, when the Owner wants it: the rewrite task twice with `--keep-raw <private directory>`, then `human prepare-rewrite`, the rating, `human tally`.
7. State the limits before reading the result: provider drift, an unknown provider revision (`provider_revision_unknown`), and whatever `uncontrolled_changes` lists.

**Order against PostgreSQL 19 and the Gesamtbericht.**
- The PostgreSQL state is immutable within every comparison (D2). Either both paths are compared before the 19 switch on one state, or the old path is first proved again under 19 after the switch and both sides are measured again there. If the old state does not run under 19, the order is settled before the rebuild begins.
- The PostgreSQL 19 plan (`docs/superpowers/plans/2026-12-23-postgresql-19.md`) takes up this suite's rule in its decision A8. The rule is this plan's own (D2): the database state — PostgreSQL, pgvector and the schema revision, which stands for the index state — is a condition of every in-app record and immutable within every comparison; records of different database states are never compared, and after a database change both sides are measured again. None of its files is a file of this plan.
- A change between old-side commit and candidate in how a call is counted, bounded or closed, or in provider, key, error or retry behaviour, is a changed condition: it is named in the comparison, and a behaviour change outside the execution layer is never read as a migration effect (Part A, step 1).

---

## Pull requests, Lane A routing and proof

| PR | Tasks | Title (plain language, not a commit subject) |
|---|---|---|
| 1 | 1–5 | Measure the knowledge tasks against versioned cases, offline and guarded |
| 2 | 6–8 | Add the first case set and run it through the real paths and a portable endpoint |
| 3 | 9–11 | Compare named differences, report by provenance and record the three proofs |

- **Lane A**, decided before the first dispatch: a new versioned developer surface outside every capability folder. It has no user-reachable path, so it owes unit and integration tests and no E2E leg (constraints rule 2). Before implementation, the Lane-A duties are prerequisites and stay so: this plan builds on the architecture and design records named under Spec (v3 §H, ADR-105, design §15, the adoption plan, the constraints); each task and the whole branch get an independent review; the proof is technical tests and the three cost-free proofs. Nothing of this suite is an automatic quality verdict, and nothing of it becomes a CI gate. Whether a separate design document is wanted and where the tool sits in the review process remain the lead's calls.
- **Proof per task:** `just test-file scripts/tests/test_ai_eval_<name>.py`, output read. **Proof per PR:** `heavy-slot run "check" -- just check`; exit 75 means blocked — report it, never run the gated command directly.
- **No gate, no job.** Nothing enters `ci-required`; no workflow runs the suite.
- Commit types: `chore` and `test`. No `--no-verify`, no force push, the `Assisted-by` trailer on every agent commit.

## Dependencies on other plans

- **Execution plan (v3 §C):** this plan states binding hand-over conditions and asserts nothing about another plan: Parts A and B of "Migration comparison" must be fulfilled before the first pull request that replaces an execution path, Part C before the old path is removed. The provider-boundary request comparison is the execution work's own proof.
- **Gesamtbericht 07, 14, 15** change how a model call is counted, bounded or closed; they are part of the old-side commit (Part A, step 1). **Gesamtbericht 33** edits `justfile:57-61, 83, 275-280` and `TESTING.md:93-100`; the recipe of Task 4 is added beside `embed-eval` at `:113-115` — compare the file before editing.
- **Capability catalog plan** (`docs/superpowers/plans/2026-12-22-product-capability-catalog.md`): no shared file. This plan reads task and prompt keys and changes none.
- **PostgreSQL 19:** planned separately (D2); the order is in "Migration comparison".

## Self-review against the reviews' criteria

- **R1, third review:** the first claim fails before the commit through the provider seam; the product path's limit is shown; **R3, third review:** public key, complete field rules, quality record for the community test; **R4, third and fourth review:** the registry as the single source of every outcome value, the four reference facts apart, an interview turn without a proposed entity as an admissible `abstain`, one parametrized test through the validator, and the human consistency check in Part C; **R5, third review:** the bound hand-over file and positive runs to the sheets. **R2 and R6** remain closed.
- **R1:** reservation before each unit and no refund for incomplete capture (Task 4); claims counted, rolled-back attempts and failed tasks marked, every audit row of a turn listed (Task 7); one chapter group per consistency case (Tasks 1, 6); external targets closed (D15).
- **R2:** database state and dependency state apart (Task 1); rehearsal across two commits, code version and lockfile allowed by name (Part B); candidate run, pairing and domain comparison as the adoption proof (Part C); securing the old path and the order as a binding hand-over before any replacement.
- **R3:** a second closed contract, provenance by directory, hashed identifiers, local records ignored by Git, metrics checked for task, range and outcome, the whole chain as one test (Tasks 4, 5, 9).
- **R4:** one semantics for the four outcomes; every prediction once in a denominator; a quote valid only where it occurs; the attribute hit as a hint; no automatic success for consistency and a human check that asks the question (Tasks 1, 2, 10).
- **R5:** one aggregation per case and language; errors block and are counted; `unchanged` is a rated take; digests bind rated texts to cases; rewrite takes `--split all` (Tasks 3, 4, 10).
- **R6:** the isolated run with an explicit import path and a proof that `app` is absent; the manual proof with `PYTHONPATH`; `incomplete_stream` in the closed list; `wrong_shape` for valid JSON of another shape (Task 8).
- **The first review's release criteria** remain answered as in the second version of this plan.

**What this delivery does not claim.** It does not rank models. It does not decide whether an extracted description merged two identities, whether a located contradiction is true, or whether an interview reply or suggestion is good — a person checks samples (Task 10). It does not see the model's original rewrite answer, and an unchanged result carries no version. Its held-out cases are public. Thirty cases per language pair support orientation, not small effects.

## Remaining points

- For the Owner, when a real measurement is wanted: the model, the loopback endpoint, the repetitions and the split (Part C). Until then the three proofs are all that runs.
- For the Owner, optional: a second rater for the rewrite pairs (D10) and the size of the human check of the knowledge scoring (`--n`, at most twenty outputs per task).
- For the Owner, later and separately: whether external endpoints are wanted at all; that needs a delivery with an enforceable monetary limit, which this one does not have.
- For the lead: whether a separate design document is wanted; where the tool sits in the review process; issue #1439 (D14).
- Known to the repository, not introduced here: it has no contribution-licence or sign-off clause (`CONTRIBUTING.md:8-9`). The fixture manifest therefore records each contributor's confirmation for the texts (D17).
- Three lines of the product were read only in the second review, not by this plan's author: the rollback of a failed attempt (`audit.py:70-80`), the two audit rows of a retried turn (`turns.py:248-284`) and the chapter grouping (`prose.py:82-116`). Tasks 7 and 6 prove each of them with a test before any record relies on it; the fourth, that the handler commits its own results (`extraction.py:93-102`, `consistency.py:174-175`), is what the rolled-back-attempt test of Task 7 rests on.
