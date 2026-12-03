# Real AI without fakes: the fake providers leave the shipped path, the app sets up its own LLM and embedding

**Date:** 2026-12-02
**Status:** Draft for the owner's review. Written in plan mode; the build session moves it to `docs/superpowers/specs/`.
**Origin:** The owner's question of 2026-12-02 — what is missing so the project can be used and no fakes are in play — and the owner's decisions the same day: way C (the app sets up LLM and embedding itself), the fake is not offered to users, "no AI" is an explicit exception behind a loud warning, the default installs nothing beyond Narrare, no model ships in the image, and the embedding model is one the user downloads from a small catalog, with its licence shown first.
**Review:** Builder check of 2026-12-02 — five questions; four settled as the author's calls (section 9, 11–14), the owner decided D1 and D2 the same day (section 8). The embedding runtime, its catalog and the download were decided after two further fact-finding rounds (D3, D4).
**Stand of the code:** line numbers are those of `main` at `573802303` (2026-12-02). `main` has since moved by 27 commits — drift only in the files named; every line is re-read at implementation. The batching PR (section 11) shifts `.env.example`, `openai_compat.py` and `docs/user/install.md`.

## 1. Intent and the why

Narrare is an AI-assisted writing tool, and a fresh install answers every AI surface with a stand-in. The LLM cascade ends in the fake when `NARRE_LLM_PROVIDER` is unset (`app/kernel/llm/resolution.py:205`, `name = environ.get("NARRE_LLM_PROVIDER") or "fake"`). Embeddings ship as `fake` (`.env.example:62`, `docker-compose.release.yml:32` and `:42`, `deploy/unraid/narrare.xml:61` and `:77`). The start even pushes users toward it: without `NARRE_EMBEDDING_PROVIDER` the API refuses to start (`app/kernel/embeddings/__init__.py:45-52`), and the one value that works without a key is `fake`. So the continuation, the entity extraction, the consistency check, the interview and the source search — all built, all usable — answer with canned prose, regex extraction and word-overlap vectors.

The project has already ruled against this: "`fake` is not a production profile" (AI quality architecture, `docs/superpowers/specs/2026-11-30-evidence-based-ai-quality-architecture-design.md:988`) and "Production installations need a real, multilingual embedding profile with a fixed dimension. `fake` remains a test and development tool only" (`:505-506`). The gap is that nothing enforces it: there is no development switch, the shipped defaults are fake, and the only place a user configures a real provider is Settings → AI rules — the setup wizard has no input for an endpoint, a key or a model (`app/capabilities/setup/web/steps/AiRulesStep.tsx:145-454` holds roles and a strictness slider, nothing else), and embeddings have no UI at all. The one real embedding the project recommended needed a second piece of software the user runs themselves: an Ollama on the host. *(2026-12-02: the loopback address this sentence described was corrected before the batching PR's review, and the owner decided that the batching PR says only what remains under way C — Granite as the measured standard model, the endpoint as configuration for the user's own endpoints.)*

This design closes that gap in four PRs: the fakes answer only under an explicit development switch; the embedding becomes a model the user downloads from a catalog of three and the app runs in-process over ONNX Runtime, as an in-app profile with generations and a re-embed job; and the wizard gains a connection step, with "no AI" as the one way around it.

## 2. Goals, non-goals, anti-goals

**Goals**

1. No shipped configuration produces fake output. The fake providers serve only when the development switch `NARRE_ALLOW_FAKE=1` is set — by tests, E2E, CI smoke, the demo and screenshot scripts and the embedding bench — whether the fake comes from the environment or from a stored row.
2. A fresh install installs nothing beyond Narrare and ships no model: the wizard's connection step takes the LLM endpoint, key and model; for the embedding it offers three models the app downloads on the user's choice, licence shown first, and runs in-process — or an endpoint of the user's own. AI rules show and edit both.
3. "No AI" is an explicit exception: chosen in the wizard or in AI rules behind a confirmation that names what stops working. Writing, planning and the knowledge base keep working; every AI action says that AI is off and links to the switch.
4. An installation without any AI configuration starts and is honest about it: every AI action reports `llm-not-configured` or `embedding-not-configured` and links to AI rules. Nothing falls back to a stand-in.
5. The embedding profile is what §10.3 of the AI quality architecture describes — a versioned snapshot with a fixed dimension — and switching it is a generation change in §10.4's sense: no mixed vectors in one active column, and a re-embed job that moves the corpus.
6. Env stays a live tier for headless and container installs; the app's own configuration leads once it exists.

**Non-goals**

- Wiring the wizard's AI role, canon strictness, author typology or dramatic form into prompts. Separate design.
- Command palette, help registry, chat dock, import, statistics, soundscape — deliberately disabled doors.
- New LLM provider kinds or adapters beyond `openai-chat`, `anthropic` and `openai-compatible`. Local inference is reached through Ollama's OpenAI-compatible API.
- ARM images. The image is linux/amd64 only today (`.github/workflows/publish.yml:130-137` builds without `platforms:`); ONNX Runtime adds no platform.
- The adapter's batching (`NARRE_EMBEDDING_BATCH_SIZE`) — the batching PR owns it (section 11).
- The S8 endpoint guard in `from_profile` (`resolution.py:258-274`) — the architecture review's plan owns it.
- An in-app import of an env-served configuration ("take over the environment values"). The user creates a profile with the same values.
- The `llm_calls` metadata for "Embedding profile and generation" (§14.2, `:727`) — the evidence and run foundation records it; this design puts the profile id on the documents it belongs under.
- Fixing the catalogue's file variants in this document. D4 fixes them by a measurement (5.7).
- A token for gated repositories. The catalogue holds ungated sources only.

**Anti-goals** — what would make this a failure even if it works

- A "production mode" that changes behaviour in many places. One narrow switch exists: it permits kind `fake`. Everything else follows from the resolver returning nothing.
- Deleting the fake providers from the code. They are the test doubles at the boundary the constraints permit; they stop being reachable, not being present.
- A silent "not configured" that degrades AI features without saying so. That is today's fake in a new coat.
- Mixing two embedding models' vectors in one searched set. A profile switch that leaves old vectors searchable is a bug, not a migration.
- Keys in the wizard's URL state. `wizardState.ts` keeps every answer in search params; secrets are the exception and never go there.
- A second install, a login, or model weights in the image. The owner's requirement: nothing beyond Narrare, and nothing the user did not choose to download.

## 3. Constraints

- **Rule 2** (`docs/_shared/CONSTRAINTS.md:11-20`): "The only permitted fake is the LLM provider at its boundary: a provider row of kind `fake`, chosen by configuration, never a test branch." The switch is configuration read where kinds are validated — not `if testing`. The embedding fake is a standing exception to this sentence; D1 (section 8) amends the rule to cover it under the switch, in PR 1.
- **Rule 2, CI clause** (`:12-14`): a change to `.github/workflows/` or `.github/actions/` owes the smoke suite `settings`. PR 1 changes both.
- **Rule 1:** `setup` never imports `settings`. The wizard stores its connection through kernel functions (5.6), not through the settings service.
- **Rule 3:** no side effect in the request path beyond the request's own transaction. Re-embedding and the model download are jobs; the wizard's `complete()` stays one commit; activating a profile is its own transaction.
- **Rule 4:** every user-owned row carries `user_id`. `embedding_profiles` does; `users.ai_disabled` lives on the user row.
- **Rule 5:** English in code and developer docs; every new user-visible string in `de`, `en` and `fr`, sorted, same keys — "A missing key is a build error." The licence notices are user-visible text in all three catalogues.
- **Governance budget** (`CONSTRAINTS.md:77-82`): no new recipe, hook, check script or mandatory document. The switch is an environment variable; nothing else is added. D1 is a rule change and carries its `NEEDS-APPROVAL` paragraph in the PR.
- **Shape of a capability** (`CONSTRAINTS.md:54-58`): "A provider is a row (`llm_providers`: endpoint, API shape, vendor, key); models hang off it (`provider_profiles`) … A new vendor on a known API shape needs no code; a new API shape is an adapter plus one `PROVIDER_KINDS` value. Keys and their two storage tiers are decided in ADR-102." The embedding profile follows the same shape and the same key column (`app/kernel/secrets.py:1-19`). The in-process runtime is one new API shape: one adapter plus one catalog entry.
- **§10.3** (`…architecture-design.md:503-528`): the profile holds provider and model, model version or revision, dimension, normalisation and prefix rules, language range, configuration hash, active index generation; installation-wide; "kept as a versioned snapshot beside the existing provider configuration."
- **§10.4** (`:530-543`): build the new generation beside the active one, produce all chunks, check recall, latency and scope, switch atomically, remove old generations after retention — "so no mixed vectors of two models arise in one active column."
- **§10.5 on in-process models** (`:793-794`): "An embedding adapter in the instance currently means an OpenAI-compatible model server in the instance. An in-process FastEmbed model would be its own runtime path with its own resource and data flow." This design is that runtime path, over ONNX Runtime rather than FastEmbed.
- **No mode flag exists.** Tests and E2E reach the fakes silently: `app/conftest.py:38` sets `NARRE_EMBEDDING_PROVIDER=fake` for the whole pytest process and every E2E child stack inherits it (`app/kernel/testing/stack.py:470-506`); the LLM fake comes from the unset floor. The embedding bench reads the provider the same way (`scripts/embedding_eval/__main__.py:22-24, 443-448`).
- **The embedding catalog** has two entries, `fake` and `openai-compatible` (`app/kernel/embeddings/__init__.py:25-28`); its docstring: "Adding an entry is one line here, plus one fetch strategy module when the vendor speaks a new API shape." `fastembed` is an optional extra for the bench (`pyproject.toml:26-30`), not in the image (`Dockerfile:56`).
- **The bench measured through Ollama.** Every row for granite, embeddinggemma and bge-m3 is `openai-compatible … via local Ollama` (`docs/superpowers/reports/embedding-eval/RESULTS.md:13-16`); in-process quality and speed were measured for no model.
- **The three models exist as ONNX, ungated.** IBM publishes `model.onnx` in `ibm-granite/granite-embedding-278m-multilingual` (Apache-2.0, 1.11 GB fp32, CLS pooling, twelve languages among them de, en, fr; added 2025-11-06); community int8 and fp16 variants exist. `onnx-community/embeddinggemma-300m-ONNX` and `onnx-community/Qwen3-Embedding-0.6B-ONNX` are ungated; EmbeddingGemma stays under the Gemma Terms of Use, Qwen3 under Apache-2.0.
- **The width guard is width-only.** `app/kernel/retrieval.py:49-58, 66-68` refuses a model that answers at another width and passes two models of the same width — two 768-dimensional models mix silently; the batching PR's documentation says so (PR #1180). The profile id on the document (5.4) closes that gap, in PR 2b.
- **`NARRE_EMBEDDING_BATCH_SIZE` belongs to the endpoint.** The batching PR (PR #1180) passes it through compose and the Unraid template, default 16, named in the documentation as a starting value without a measurement. The in-process runtime's batch size is a column of the catalog entry and the profile (5.4, 5.7), never this variable.
- **The image** is linux/amd64 only; the only writable path is `/backups` (`Dockerfile:92-95`); no RAM or disk minimum is documented (`README.md:152-160`, `docs/user/install.md`). ONNX Runtime 1.32.0 is locked with manylinux x86_64 wheels (`uv.lock:1402-1418`) as a transitive dependency of the bench extra.
- **Wizard mechanics** (`app/capabilities/setup/web/wizardState.ts:7-21, 35-44, 195-199`; `routes.tsx:81-93`; `AiRulesStep.tsx:423`): four step paths, answers in URL params, one POST at `ProvisioningStep.tsx:208-232`, one commit in `setup/service.py:29-96` that creates the user (`:43-47`) before the novel.
- **Keys:** `Dockerfile:92` sets `NARRE_KEYRING=off`, so the container runs the Fernet tier; env keys today are never stored, only read. With neither tier, storing is refused (`secrets.py:7-9`, `NoKeyStoreError`, 503 in `settings/router.py:258`).
- **Jobs:** extraction and consistency answer 202 at enqueue (`knowledge/router.py:144, 259`); a raise inside a runner is "failed, named job, nothing written" (`knowledge/jobs.py:367-372`).
- **Start** loads no model today (`app/api/main.py:103-123`); the bench's shim loads lazily on the first `embed` (`fastembed_provider.py:76-80, 88-92`).
- **S8** (architecture review's plan, PR 3 of seven): edits `resolution.py:258-274`. This design edits line 205 and the fake branch at `:279-285` and does not rebuild the function; whoever lands second rebases.
- **Generated code:** the wire codes come from `app/kernel/errors.py` through `scripts/generate_capabilities.py:1770` into `web/lib/generated/errorCodes.ts`; `just generate` writes it.
- **Lane A** (AGENTS.md): every PR here changes a surface, the schema or an endpoint — design doc, plan, one implementer and one reviewer per task, one whole-branch review, a new E2E leg.

## 4. Approaches considered

| Way | What changes | What stays | Cost |
| --- | --- | --- | --- |
| **A. Not configured instead of fake** | the floor returns nothing; typed errors and notices on every AI surface; shipped defaults say `fake` no more; tests set the fake explicitly | the settings fake row as a badged choice; embeddings env-only | no new screen; Lane A through kernel and five capabilities |
| **B. Fake only behind a switch** | A, plus `NARRE_ALLOW_FAKE=1`: start, resolution, settings API and embedding catalog refuse `fake` without it | the fake providers in the kernel | A plus startup, validation, every CI workflow, compose, Unraid and their tests |
| **C. Set up in the app** | B, plus the embedding profile in AI rules, a local embedding runtime with a downloadable catalog and a connection step in the wizard | env as a live tier; external endpoints as profiles | B plus schema, two Stitch-designed surfaces, two E2E legs, a runtime dependency |

The owner chose C and said why: a fake is not something the app offers a user, and a "no AI + no embedding" installation undermines the point of the app — it is the absolute exception and has to be chosen explicitly behind a fat warning. A alone would keep the fake a visible choice; B alone would leave the real configuration in env files. C is the only way a user who never edits `.env` ends up with a real model.

**How the default embedding reaches the app (D3).** Four ways were weighed against the owner's requirements that the default installs nothing beyond Narrare and ships no model:

| Way | Installs | Ships | Holds | Costs |
| --- | --- | --- | --- | --- |
| **ONNX Runtime in-process, an app-owned catalog, download on demand** (chosen) | nothing | no weights | Granite, EmbeddingGemma and Qwen3, all ungated as ONNX | a role-aware contract, an adapter, a download job, a model directory with a volume |
| `llama-server` inside the container | nothing | a binary | the GGUFs Ollama runs, the measured engine | a second process to supervise; EmbeddingGemma needs its separate dense modules there or yields orthogonal vectors |
| FastEmbed with custom models | nothing | no weights | what its registry lists plus `add_custom_model` | no Granite in the registry, extra dependencies, a forty-model registry behind a three-model catalog |
| External endpoint only | a server the user runs | no weights | any model a server offers | a port and an address; Anthropic offers no embeddings; local stays a second install |

**v1, for the record.** The old app (last tag `v0.1.0`, cut over on 2026-10-21) embedded through OpenAI's API — `text-embedding-3-small`, 1536 dimensions, batches of 100 — into a pgvector column with an HNSW cosine index, configured per user as `auto | openai | local | disabled` (`apps/api/narrare/settings/schemas.py:131-151` at `v0.1.0`). Its memory system had a four-tier cascade whose local tier was sentence-transformers with the English `all-MiniLM-L6-v2` as an optional dependency (ADR-017): availability solved, quality varying by tier, nothing for a German or French manuscript. Without a key the knowledge base's embedding hooks failed silently — the save proceeded, the vectors did not exist — and the only fake was a SHA-256 stand-in swapped in under an `e2e_test` flag. Three lines of this design answer that record: the local models are multilingual and measured (5.7); a missing embedding is said, not swallowed (5.2); and the fake is a configuration choice behind a switch, neither a test branch nor a floor (5.1).

## 5. The design

### 5.1 The development switch (PR 1)

`NARRE_ALLOW_FAKE=1` is the only thing that makes kind `fake` serve. One function reads it, `fakes_allowed()` in `app/kernel/configuration.py` — the existing validation module (`:114-129`) — and four places consult it:

- **Start.** `validate_configuration()` refuses an explicit `fake` without the switch, naming both the variable and the switch. `NARRE_LLM_PROVIDER` unset is no longer `fake` (`resolution.py:205` loses `or "fake"`): the env tier serves nothing, and the cascade returns nothing.
- **Settings API.** `ProviderCreate.kind` (`app/capabilities/settings/schemas.py:257-278`) and the embedding profile's kind (5.4) reject `fake` with the same message unless the switch is set. Today `fake` passes the validator (`PROVIDER_KINDS`, `app/kernel/llm/models.py:41`) and the gates skip it (`providers_service.py:42-49`, `471-472`; `models_service.py:712-713`).
- **Embedding catalog.** `get_embedding_provider()` (`app/kernel/embeddings/__init__.py:38-57`) refuses `NARRE_EMBEDDING_PROVIDER=fake` without the switch.
- **Resolution.** The cascade's fake branch (`resolution.py:279-285` — a stored provider of kind `fake`, reached through an assignment, a segment or the default profile) serves nothing without the switch. A stored `fake` row is never grandfathered: an installation that kept one before PR 1 reads `unconfigured` afterwards, until it configures a real provider or sets the switch for development. The row stays in the database and in the provider list, deletable; its tasks read `none`.

With the switch set, everything behaves as today. It is set where the fakes are needed: `app/conftest.py` at module level beside line 38 (the E2E stacks inherit it through `stack.py:489`), `.github/workflows/publish.yml:214-215`, `.github/workflows/release-gates.yml:194-195`, `.github/actions/container-smoke/action.yml:46` for its fake leg, `scripts/demo_video_cli.py:343-344`, `scripts/screenshots.py:1201-1202`, and the embedding bench for its `fake` baseline (`scripts/embedding_eval/__main__.py:443-448`).

The switch is never set by compose, the Unraid template or `.env.example`'s active lines, and no screen mentions it. It is documented in `TESTING.md` and in a commented development block of `.env.example`.

### 5.2 The honest states (PR 1, PR 3)

Today the resolver has one shape: a `ResolvedProvider`, fake at the floor. It gains two more outcomes.

- **Nothing serves** (PR 1): `resolve_provider()` returns `None` when no tier serves — no assignment, no default profile, no env tier, and no `fake` without the switch. The API answers **409** with one of two new wire codes: `llm-not-configured` from the continuation (`app/capabilities/writing/router.py:739`), the extraction and consistency checks (`app/capabilities/knowledge/jobs.py:361, 493`), the interview and chat (`app/capabilities/chat/interviews.py:841`, `chat/router.py:153`) and the prompts live test (`app/capabilities/prompts/service.py:410`); `embedding-not-configured` from ingest, search and re-embed (`app/capabilities/knowledge/service.py:292-329`), chat citations (`app/capabilities/chat/service.py:20-39`) and the prompts live test's embedding (`app/capabilities/prompts/router.py:49, 66`). 409 is the project's "a named condition with a fix, not an outage" (`web/lib/query.ts:937, 978`), the status `embedding-mismatch` already uses.
- **AI is off** (PR 3): `users.ai_disabled` (boolean, default false). When it is true the resolver returns a sentinel, not `None`, and every call above answers **409 `ai-disabled`**. The flag is set in the wizard (5.6) or in AI rules; both go through the same confirmation (5.6).

**Jobs answer at enqueue.** The two checks that run as jobs refuse before they accept one: the enqueue endpoints (`knowledge/router.py:144, 259`) resolve the provider first and answer the 409, so nothing lands in the lane that cannot run. The runners keep the same check (`jobs.py:361, 493, 367-372`) as the race guard — a provider removed between enqueue and run ends as a failed, named job carrying the code — and the lane (`KnowledgeDock.tsx:440-485`) renders the code with the link like every other face.

The codes are generated into `web/lib/generated/errorCodes.ts` (today 31 codes, `:7-37`, none for this), mapped exhaustively in `web/lib/api/errors.ts:90-109`, and named in the shared catalogs `i18n/{de,en,fr}.json` under `errors.*`. The five surfaces already render wire errors inline: `PromptBar.tsx:148` (`role="alert"`), `KnowledgeDock.tsx:440-485` (job lane), `EntityInterview.tsx:296, 356` via `useInterview.ts:168-202`, `SourcesPage.tsx:84, 345`. They gain the text and one link to `/settings/ai-regeln` inside the existing alert. The prompts preview is provider-free (`PromptEditor.tsx:404-421`) and does not change.

**Settings reads.** `TaskEffectiveRead.kind` (`schemas.py:450-476`) gains `none` for a task nothing serves; the row shows "nicht eingerichtet" with the model select. `DriverRead.kind` (`:478-490`) becomes `Literal["fake", "configured", "unconfigured", "disabled"]` and gains `fakeAllowed: bool`. `fake` occurs only under the switch, so the existing fake badges and the offline card (`tasksSection.tsx:240, 462-492`, `profileForm.tsx:288-304`) stay as they are and become unreachable for users. The provider form (`providersSection.tsx`) lists `fake` as a kind only while `fakeAllowed` is true. The diagnose card (`diagnoseSection.tsx:26-64`) gains the two new faces with the link to the provider form.

### 5.3 Start, env and what leads (PR 1, PR 2)

**Start.** No AI configuration at all becomes a valid start: the wizard or AI rules will set it up. `validate_configuration()` (`app/kernel/configuration.py:114-129`) keeps refusing what is explicitly wrong — a provider set without its model or remote key (`openai_chat.py:127-139`, `openai_compat.py:48-55`), a `fake` without the switch — and stops refusing what is merely absent: `NARRE_EMBEDDING_PROVIDER` unset no longer raises (`embeddings/__init__.py:45-52`), and the `justfile:4-6` comment that repeats the old rule changes with it.

**Env is a live tier, and the app leads once it has its own configuration.** No key is ever copied from the environment into the store: start does not write secrets, env keys are read and never stored today, and a secret tier may be absent (`secrets.py:7-9`). So:

- LLM: tier 4 stays as it is (`resolution.py:193`), minus the floor. A provider, profile or assignment in the database outranks it, as today.
- Embeddings (PR 2): active profile in the database → complete env → nothing. While env serves, the embedding section shows it as "aus der Umgebung", read-only, with the values. A download alone serves nothing (2026-12-02, owner decision O1): until PR 2b's active profile the env tier is the only tier — `get_embedding_provider()` gains no catalog tier, and PR 1's `409 embedding-not-configured` stands until the environment names the model.

This is my reading of "versioned snapshot beside the existing provider configuration" (§10.3, `:525-526`); the specification names no bootstrap and no leading store (section 9, call 2).

### 5.4 The embedding profile (PR 2)

A table `embedding_profiles` in the kernel (`app/kernel/embeddings/models.py`) — the kernel's retrieval and three capabilities read it; settings owns the screen (§9.6 places "model, prompt and embedding profiles" in Settings, `:470`). Its columns are §10.3's list:

| Column | Type | Notes |
| --- | --- | --- |
| `id`, `user_id`, `created_at`, `updated_at` | as `llm_providers` | rule 4 |
| `name` | `String(120)` | |
| `kind` | `String(40)` | `onnx` (in-process, downloaded from the catalog), `openai-compatible` (an endpoint), `fake` only under the switch |
| `base_url` | `String(500)`, nullable | empty for `onnx` |
| `api_key`, `api_key_hint` | `Text`, `String(8)` | exactly `llm_providers.api_key` (`app/kernel/llm/models.py:111-113`): what `secrets.save_key` returned; empty for `onnx` |
| `model` | `String(200)` | hashed; the catalog entry's id or the endpoint's model |
| `model_revision` | `String(200)`, nullable | for `onnx` the file's sha256; for an endpoint what it reports |
| `dimensions` | `Integer`, nullable | hashed; empty means "what the model answers" |
| `normalisation`, `prefix_rules`, `language_range` | short strings | hashed; the catalog entry's or the user's values |
| `configuration_hash` | `String(64)` | sha256 over kind, model, model file digest or revision, dimensions, normalisation, prefix rules, language range — never the endpoint or the key, as the foundation's reproducibility table says (`…foundation-design.md:703-709`) |
| `license_accepted_at` | timestamptz, nullable | set when the user accepted a model's terms (5.7) |
| `batch_size` | `Integer`, nullable | performance, not hashed: the in-process runtime takes the catalog entry's value, an endpoint profile the environment's `NARRE_EMBEDDING_BATCH_SIZE` unless this is set |
| `is_active` | `bool` | partial unique index, one active per user, as `uq_provider_profiles_one_default_per_user` (`app/kernel/llm/models.py:137-147`) |

**A profile is a snapshot.** The hashed columns are immutable: a changed model or dimension is a new profile, and the form says so. Name, key and base URL stay editable — a rotated key does not change a vector. Deleting a profile that still embeds documents is refused with the count (RESTRICT, as `provider_profiles.provider_id`), because those documents would lose their generation.

**Documents carry their generation.** `documents.embedding_profile_id` (nullable FK) names the profile that embedded the document. Rows from before this PR are `NULL` — the env generation, 5.5. The width guard stays inside a generation (`app/kernel/retrieval.py:23-32`, `documents.embedding_width`, `b47f335cacca_baseline.py:174` renders `Vector()` without a size); the profile id is the second, stricter check: two models of the same width must not mix either.

**A fresh installation has no embedding profile.** Nothing is shipped. The first upload, search or chat answers `embedding-not-configured` until the user picks a model (5.7) or an endpoint — the wizard's step is where that normally happens (5.6).

**Resolution.** `get_embedding_provider()` becomes a per-request read: the active profile, else complete env, else nothing — the three consumers keep their `Depends` (`knowledge/router.py:47, 55`; `chat/router.py:30, 52`; `prompts/router.py:49, 66`). The adapters: `from_profile(profile)` beside `from_environment()` in `app/kernel/embeddings/openai_compat.py`, after the batching PR, reusing `embed()` and its batching unchanged; and the new `app/kernel/embeddings/onnx.py` (5.7).

**The contract gains a role.** `EmbeddingProvider.embed(texts, role)` with `passage` for stored text — ingest and re-embed — and `query` for a search or chat question (`contract.py:13-26`). The in-process adapter applies the model's role rules from the catalog; the HTTP adapter ignores the role and sends raw text, as today. The call sites that embed a question pass `query`: `knowledge/service.py:327-329`, `chat/service.py:31`, `chat/prompts.py:388`, the prompts live test.

**API (settings).** `GET /api/settings/embedding-catalog` — the three entries with size, dimensions, languages, licence and `downloaded` state; `POST /api/settings/embedding-catalog/{id}/download` — starts the download job after the licence was accepted (5.7); `GET`/`POST /api/settings/embedding-profiles`; `PATCH /{id}` for name, key, base URL and `is_active`; `DELETE /{id}`; `POST /{id}/test` — embeds one short text and returns `ok`, `dimension`, `latency_ms`, `error`, the embedding counterpart of `ModelService.test` (`models_service.py:426-452`); `POST /api/settings/embedding-profiles/probe` and `POST /api/settings/providers/probe` — an endpoint by value, for the wizard (5.6).

**Activating a profile** is `PATCH {"is_active": true}` in its own transaction. Documents of another generation are not re-embedded by it: they are excluded from search and counted — the answer carries `stale_documents`. The UI takes the count to the re-embed job (5.5).

**Screen.** A fifth section "Einbettung" in AI rules, between models and tasks (`AiRulesPage.tsx:43-46, 183-219`; nav pill `#sektion-einbettung`): the active profile card (name, model, dimension, source app or environment), the catalog as three model cards with the download button and progress (5.7), the list of profiles, a create form for an endpoint profile, the probe button, activate, and delete behind `DeleteConfirmDialog`. Stitch designs it first — the owner's standing decision. Keys: `settings.ai.embedding.*` in `app/capabilities/settings/web/i18n/{de,en,fr}.json`, sorted, same keys.

### 5.5 Generations and re-embedding (PR 2)

§10.4's target has five steps. This design builds its invariant and two of its steps, and names what it leaves:

- **Built:** no mixed vectors in one active column — retrieval searches exactly one generation, and the active generation switches atomically — the `is_active` flip is one row. A document of another generation is invisible to search and chat until it moves. The new generation is produced per document, whole or not at all.
- **Built:** re-embedding is a **job**. Today it is one synchronous request that rewrites every chunk in place (`knowledge/service.py:331-352`, `POST /api/knowledge/reembed`, `router.py:114-120`, marked `backend` in `docs/features/INDEX.md:102`). A book over a CPU model takes minutes even with batching. The job walks the documents of a non-active generation, embeds their stored chunk texts with the active profile — role `passage` — rewrites `chunks.embedding` and `documents.embedding_width`, sets `embedding_profile_id`, and commits **per document**. Progress is documents moved; a failure leaves the moved documents moved and names the one that stopped it.
- **Not built:** step 3, comparing recall, latency and scope against the active generation before the switch, and step 5, a retention rule for old generations. The comparison is the embedding bench's work (`scripts/embedding_eval`, PR #1155, `docs/superpowers/reports/embedding-eval/RESULTS.md`); there is no retention rule to expire. Old vectors are replaced document by document. This is decision D2 (section 8).

**The matching rule.** Retrieval searches exactly one generation: the active profile's id when a profile is active, else `NULL` — the env tier's generation. An env-served embedding has no row to stamp, and an env file can change without the database knowing, so env is one generation and `NULL` is its name. An installation on env keeps its search; inside that generation today's corpus-wide width guard stays (`retrieval.py:60-76`) with its blind spot — two env models of one width mix, the known limit of a configuration the app does not hold. The moment a profile activates, every `NULL` document is stale: excluded from search and chat, counted in `stale_documents`, moved by the re-embed job. That is the intended upgrade path for a corpus embedded by env, and the activation face says it before the switch.

**Faces.** The embedding section offers "Korpus auf dieses Profil umstellen" with the stale count and the job's progress. The sources page marks a stale document "auf altem Stand" in its list (`SourcesPage.tsx:400-440`), and its mismatch alert (`:345`) — today "The embedding model has changed. The corpus must be re-embedded before search and upload work again" (`app/capabilities/knowledge/web/i18n/en.json:293`) — carries the action, and the `embedding-not-configured` alert carries the link to the catalog. `EmbeddingMismatchError` compares profile ids before widths. The "Re-embed door" row in `INDEX.md:102` becomes `live`, and the roadmap's loose door closes (`ROADMAP.md:86`).

### 5.6 The wizard's connection step (PR 3)

A fifth step, `/setup/connection`, between `/setup/ai-rules` and `/setup/provisioning` (`wizardState.ts:195-199`, `routes.tsx:81-93`, the continue link at `AiRulesStep.tsx:423`). Stitch designs it first.

**Sprachmodell.** A preset from `GET /api/settings/presets` (`settings/router.py:322-333`) or "Eigener Endpunkt": kind, base URL, key, model. The model is typed, not discovered — discovery needs a stored provider (`GET /providers/{id}/models`, `:380-394`) and no user exists before provisioning.

**Einbettung.** Three model cards from the catalog — name, languages, download size, dimensions, one line of licence with its link — each with "Herunterladen"; for EmbeddingGemma an "Ich akzeptiere die Gemma-Bedingungen" checkbox before the button enables (5.7). Granite is preselected as the measured standard; D4 confirms or moves that. The download runs as a job started from the step, with progress and a disk-space check; the step shows the probe once the file is in place. "Eigener Endpunkt" offers an endpoint profile instead — Ollama, llama.cpp, vLLM, a cloud — with base URL, key (optional), model, dimensions (optional), and the container hint (5.7) for a server on the user's own machine.

**Probes, by value.** "Verbindung prüfen" posts to the probe endpoints of 5.4 and shows latency, the embedding's dimension, or the error. A probe that carries a key first checks that a key can be stored — keychain or `NARRE_SECRET_KEY` (`secrets.py:7-9`) — and reports its absence as a probe problem with the remedy, so the wizard says it at the probe and not with a 503 at provisioning; `complete()` keeps that 503 as the race guard. A local endpoint and a downloaded model store no key and are unaffected. A green LLM probe and a green embedding probe are required for "Weiter"; the one way around it is below.

**Ohne KI fortfahren.** A secondary link at the bottom opens a confirmation with the warning: without a language model, continuation, extraction, consistency check and interview do not work, and without an embedding model source search does not; Narrare is then a writing, planning and knowledge tool only. It names the way back (AI rules). One checkbox acknowledges it; then "Weiter" leads to provisioning with `ai_disabled`.

**Keys never touch the URL.** The step keeps its secrets in component memory only; `WizardState` (`wizardState.ts:35-44`) gains no secret field. The chosen catalog id and the downloaded state are not secrets and may live in the URL like every other answer. A reload asks for keys again, not for the model.

**Stored at provisioning, in the one commit.** The request of `ProvisioningStep.tsx:208-232` gains `connection: {llm: {…}, embedding: {catalog_id} | {endpoint: {…}}}` or `ai_disabled: true`; `SetupRequest` (`setup/schemas.py:23-50`) carries it. `complete()` (`setup/service.py:29-96`) creates the user (`:43-47`) as today, then — in the same transaction — the provider and a profile marked default (tier 3 of the cascade serves every task), the embedding profile as active — for a catalog id the one the download already verified, moved from the user's download directory into the installation's model directory as part of provisioning — and the flag. The creation logic lives in the kernel beside the models, `app/kernel/llm/provision.py` and `app/kernel/embeddings/provision.py`, so that `setup` imports no capability (rule 1); settings' `providers_service.py` and the embedding profile service call the same functions, so the rule is written once.

**AI rules.** The diagnose card gains the state "KI ist ausgeschaltet" and the switch to turn AI back on; turning it off goes through the same confirmation. The wizard row in `docs/features/INDEX.md:52` counts five steps.

### 5.7 The local embedding: ONNX Runtime, an app-owned catalog, download on demand

The owner's requirements of 2026-12-02: the default installs nothing beyond Narrare; no model ships in the image; the user downloads one from a small catalog, with its licence shown first. Ollama as the shipped default is out. *(2026-12-02: the batching PR no longer uses `http://127.0.0.1:11434/v1` as the recommended example — the base URL it names is a non-loopback host, and loopback appears only as the no-container case; that correction landed in four places before its review. The second half stays true and belongs to PR 2b: compose has no `host.docker.internal` mapping, and the endpoint profile form and compose gain it then.)*

**Runtime.** `app/kernel/embeddings/onnx.py`, kind `onnx`, over ONNX Runtime and the `tokenizers` library — two runtime dependencies, moved from the bench extra's transitive set into the image's (`onnxruntime 1.32.0`, `uv.lock:1402-1418`). No FastEmbed: its registry knows no multilingual Granite, and the app owns a catalog of three. The adapter tokenizes, runs the session, pools and normalises per the catalog entry's rule, batches, and caps threads at the CPU count. The image is linux/amd64 only, so one wheel family covers it.

**The catalog** (`app/kernel/embeddings/catalog.py`): a static table, one row per model, nothing a user edits:

| Entry | Source and file | Licence | Dimensions | Pooling and role rules |
| --- | --- | --- | --- | --- |
| Granite Embedding 278m, twelve languages among them de, en, fr | `ibm-granite/granite-embedding-278m-multilingual`, `model.onnx` (fp32, 1.11 GB) or an int8 variant — D4 fixes which | Apache-2.0 | 768 | CLS pooling, L2; no prefixes |
| EmbeddingGemma 300m, 100+ languages | `onnx-community/embeddinggemma-300m-ONNX`, ungated | Gemma Terms of Use — accepted in the app before the download | 768 | mean pooling with the dense head, task-type prefixes per role |
| Qwen3-Embedding-0.6B, 100+ languages, 32k context | `onnx-community/Qwen3-Embedding-0.6B-ONNX`, ungated | Apache-2.0 | 1024 | last-token pooling; an instruction prefix for queries |

Each row pins the repository, the file, its sha256 and its bytes, the tokenizer file, the minimum RAM, the in-process batch size (D4 measures it; it is the profile's column, not `NARRE_EMBEDDING_BATCH_SIZE`, which stays the endpoint adapter's), and the catalogue keys of its licence notice. Gated repositories are not in the table: no login, no token. Every exact file, pooling rule and prefix is verified by D4 before PR 2 opens — the bench embeds the corpus through this adapter and compares each model's vectors with its Ollama reference by cosine (fp32 should sit at 0.99 or above; the community int8 Granite reports 0.986). *(2026-12-02, owner decision O2: the catalog path and the source are documented operator configuration — `NARRE_EMBEDDING_CATALOG` and `NARRE_EMBEDDING_MODEL_SOURCE`; `validate_configuration()` reads both and refuses a malformed value by variable name; gated repositories stay out of the catalog; `.env.example` documents both.)* *(2026-12-02, owner decision O4, fixed before the runs: a file is accepted when both `min_cosine_passages` and `min_cosine_queries` against its Ollama reference are ≥ 0.98; among accepted files for a model the smallest wins; a model with no accepted file leaves the catalog; the preselection goes to the accepted model with the highest R@5 on corpus v2, on a tie Granite; each entry's `batch_size` is the fastest of the 4/8/16 runs, read from the record's `provider_batch_size`, never the CLI loop's slice.)*

**Download** (`app/kernel/embeddings/download.py`, a job): streams the file from `https://huggingface.co/<repo>/resolve/main/<file>` with resumable ranges, checks the free space against the entry's bytes plus headroom before the first byte, verifies the sha256, and moves the file into place atomically; a failed check leaves nothing behind. Progress is the job's. The model directory is `NARRE_MODEL_DIR` — `/var/lib/narrare/models` in the image, a new writable path beside `/backups` with its own volume in compose (`models:/var/lib/narrare/models`) and a path mapping in the Unraid template; a user cache directory outside the container. A user who cannot reach the Hub places the file there by hand; the sha256 check is the same. *(2026-12-02, owner decision O3: the model volume ships in PR 2a with the download endpoints — `VOLUME /var/lib/narrare/models` in the image, the `models:` volume in compose, the path field in the Unraid template — not in PR 2b.)*

**Licence first.** The catalog cards show the licence and its link; a download of EmbeddingGemma needs the accepted checkbox, and `license_accepted_at` on the profile records it. Apache-2.0 entries show the notice without a checkbox. The notices are user-visible text in all three catalogues (rule 5).

**Loading and resources.** Lazy, on the first embedding, as the bench's shim does (`fastembed_provider.py:88-92`); start keeps loading no model. The first search pays the load; the job worker holds the session afterwards. PR 2 documents a RAM and disk minimum per catalog entry — none exists today — measured on the owner's 9-GB machine, and the image's growth without any model.

**What stays.** An external endpoint — Ollama, llama.cpp, vLLM, a cloud, the user's LLM provider when it offers embeddings — remains a profile of kind `openai-compatible`; the batching PR's adapter work serves it. The container hint — `http://host.docker.internal:11434/v1` inside the container, `127.0.0.1` outside — belongs to that profile form only. Compose gains `extra_hosts: host.docker.internal:host-gateway` for it.

### 5.8 Shipped artifacts and developer tooling (PR 1)

| Place | Today | After |
| --- | --- | --- |
| `.env.example:41-68` | `NARRE_LLM_PROVIDER=fake` (`:47`), `NARRE_EMBEDDING_PROVIDER=fake` (`:62`) active; the batching PR adds a commented Granite block *(2026-12-02: reshaped from a recommendation of Granite over Ollama into what remains under way C — Granite as the measured standard model, the endpoint as configuration for the user's own endpoints)* | both sections "optional — a live tier while the app has no configuration of its own"; the Ollama block becomes an example of an external endpoint; the `fake` lines and the switch in a commented development block |
| `docker-compose.release.yml:32, 42` | embedding provider required (`:?set`), LLM provider defaults to `fake` | both optional passthroughs, no default |
| `deploy/unraid/narrare.xml:61-62, 77-79` | embedding required, LLM defaults to `fake` ("An empty field means fake") | both optional, no default |
| `app/kernel/tests/test_unraid_template.py:93-98, 140-141, 165-184` | asserts the defaults above | asserts the new shape |
| `justfile:4-6` | "The API refuses to start without `NARRE_EMBEDDING_PROVIDER`" | the new rule |
| `.github/workflows/publish.yml:214-215`, `release-gates.yml:194-195`, `.github/actions/container-smoke/action.yml:46` | run on `fake` | the fake legs set the switch; one smoke leg runs with no AI variable at all and asserts the image starts and `GET /api/settings/driver` reports `unconfigured` |
| `scripts/demo_video_cli.py:343-344`, `scripts/screenshots.py:1201-1202` | set both providers to `fake` | set the switch too |
| `scripts/embedding_eval/__main__.py` | reads the provider like the app | documents the switch for its `fake` baseline; gains the `onnx` edge for D4 |

The hard-coded demo strings in the fake (`app/kernel/llm/fake.py:421-434, 557-559, 631-641`) stay: they serve the demo recordings and their tests, and serve only under the switch.

### 5.9 Documentation and authorities

- **User docs** — `README.md:152-160` gains the RAM and disk minimum and the model directory; `README.md:172-178`, `docs/user/guide.md:29-33, 209-251`, `docs/user/install.md`, `docs/user/troubleshooting.md:44`: AI is set up in the wizard or in AI rules; the embedding model is downloaded from the catalog with its licence; env and an external endpoint remain the way for headless installs; "ohne KI" is documented with what stops working. The batching PR (PR #1180) edits `install.md` and `troubleshooting.md` first and, after the reshaping of 2026-12-02, says only what remains under way C: Granite as the measured standard model, the endpoint as an example of the user's own configuration — its loopback line was corrected in four places before its review (section 11); PR 2b rewrites those paragraphs — including the passage that names `POST /api/knowledge/reembed` as the way to re-embed and the `EmbeddingMismatchError` message that says the same: both move to the per-document job and its button.
- **Developer docs** — `TESTING.md` names the switch; `docs/features/INDEX.md` rows :52, :102 and :180; `ROADMAP.md:86`; `CONSTRAINTS.md` rule 2, amended per D1 with its `NEEDS-APPROVAL` paragraph; the AI quality architecture's starting point (`:141-142`, "Embeddings default to `fake` and are configured process-wide") gets a dated note that the gap closed, and §10.3's "BGE-M3 is a sensible first candidate, but not yet a decision" (`:526-527`) a dated line naming the catalog.
- **Foundation design** — `~/.opencode/plan/2026-12-01-evidence-run-foundation-design.md:727-730` says the consistency check without a provider "runs on the fake — the cascade's floor". That sentence describes today's floor; PR 1 removes it. The Techstack lead owns that document and adds a dated reference to this design there in its running correction round — a reference, not a rebuild (agreed 2026-12-02).

## 6. PRs, seams and sequence

**Order:** the batching PR (PR #1180) → **PR 1** → **PR 2a** → the in-process bench run (D4) → **PR 2b** → **PR 3**. S8 is independent of all; whoever lands second in `from_profile` rebases.

**PR 1 — "The fake providers serve only under the development switch."** Kernel: `configuration.py`, `resolution.py:205` and `:279-285`, `embeddings/__init__.py`, the two wire codes in `app/kernel/errors.py`. Settings: `schemas.py`, `providers_service.py`, `models_service.py`, the provider form, the diagnose and task faces. Surfaces: the enqueue pre-checks, `errors.ts` and the shared catalogs, the link in five alerts. Artifacts: section 5.8. Docs: the rule 2 amendment in `CONSTRAINTS.md` with its `NEEDS-APPROVAL` paragraph. Commits per seam — kernel and its tests; artifacts, CI and scripts; surfaces and settings. No new screen: the notices replace what the fake printed. E2E: every touched capability's existing leg green under the switch; the smoke suite `settings` (rule 2's CI clause) with the switch and without any AI variable.

**PR 2a — "The local embedding runtime: catalog, download, adapter."** Kernel: the catalog, the download job, the model directory, `onnx.py`, the role-aware contract and its call sites, the two runtime dependencies, the bench's `onnx` edge. API: the two catalog endpoints. No screen yet beyond nothing — the endpoints are the seam, so the E2E leg proves them: a test-only catalog entry with a tiny ONNX model of fixed random weights served by the HTTP stand-in vendor (`app/kernel/testing/vendor.py`), downloaded, verified, loaded and used to embed through the real API and database. The D4 measurement runs on this PR's adapter before it merges: the three models in-process on corpus v2 — quality as the bench already scores it, speed, memory, and the cosine against each model's Ollama reference — and fixes the file variants and the catalog's pins. *(2026-12-02, owner decisions: the model volume ships here, not in PR 2b — O3; the test assets stay out of the image, `.dockerignore` excludes `app/kernel/testing` so the tiny `model.onnx` never reaches `COPY app/ app/`, and a test pins that no `*.onnx` sits outside it — O5.)*

**PR 2b — "The embedding profile is an in-app setting with generations."** Schema: one revision after head `708f7c779277` (`app/kernel/db/migrations/versions/`) — `embedding_profiles`, `documents.embedding_profile_id`. Kernel: the model, resolution, `from_profile`. Compose and Unraid: the host-gateway mapping (the model volume moved to PR 2a — 2026-12-02, owner decision O3). Settings: the profile API and the "Einbettung" section with the catalog cards. Knowledge: the re-embed job and the sources faces. Docs: the dated lines, the RAM and disk minimum, the rewritten endpoint paragraphs. E2E: settings downloads the tiny entry, probes, activates and deletes an endpoint profile against the stand-in vendor; knowledge ingests, switches the profile, sees the stale count, runs the job and searches again.

**PR 3 — "The wizard connects the AI; no AI is an explicit exception."** Setup: the step and the confirmation. Kernel: the two provision modules, `users.ai_disabled`. Settings: the services call the kernel functions; the diagnose card's switch. E2E: the wizard against the stand-in vendor ends with a default profile, the downloaded tiny model active and a green probe; the "ohne KI" path ends with the flag and every AI action reporting `ai-disabled`; the step's location never carries a key.

Every PR: one implementer and one reviewer per task, one whole-branch review, `just check` → `just test-file` in the loop → `just verify` for its scope → `just verify all` before merge.

## 7. Verification

| Claim | Proof |
| --- | --- |
| Without the switch no `fake` serves | kernel tests: start refuses `fake` for both providers; the resolver returns `None` on an unset env **and on a stored `fake` row**; the catalog refuses; the settings API answers 422 |
| An installation with no AI starts and is honest | smoke leg with no AI variable: start, `driver` = `unconfigured`, a continuation answers 409 `llm-not-configured`, an upload answers 409 `embedding-not-configured`, the alerts show the text and the link |
| Jobs refuse before the lane | an extraction request without a provider answers 409 and creates no job; a provider removed after enqueue ends as a failed, named job with the code |
| The switch restores today's behaviour | every existing E2E leg green with `NARRE_ALLOW_FAKE=1`, unchanged assertions (`test_knowledge_flow_e2e.py:203-204` still pins `fake` audit rows) |
| The shipped artifacts carry no fake and no model | `test_unraid_template.py` asserts the new shape; compose and `.env.example` have no active `fake`; the image build copies no weights |
| The adapter reproduces the measured models | D4: cosine of each catalog model's in-process vectors against its Ollama reference on corpus v2, threshold set by D4 before PR 2a merges |
| Download is safe and resumable | integration tests: a wrong sha256 leaves nothing behind; a interrupted stream resumes; a disk below bytes plus headroom refuses before the first byte |
| Query and passage reach the model by role | unit tests of the adapter: a query and a passage of identical text embed differently under a role rule; Granite, which has none, embeds both alike; the HTTP adapter sends both raw |
| A profile is a snapshot with a generation | migration test (`test_empty_database_migrated_equals_the_models`, `app/kernel/db/tests/test_migrations.py:211-243`) green with the new revision; two profiles of one width do not mix in search |
| Env stays one generation | a corpus embedded by env stays searchable while no profile is active; activating a profile makes it stale and counted |
| Switching is a generation change | E2E: switch, stale count, excluded from search, job, included again; a failing job leaves moved documents moved |
| The licence comes first | E2E: EmbeddingGemma's download button stays disabled until the checkbox; the profile records the acceptance |
| The wizard ends in real providers | E2E against the stand-in vendor; the user has a default profile and the downloaded tiny model active; `driver` = `configured` |
| No AI is explicit | E2E: the confirmation is the only way past a red probe; the flag is set; every AI action answers `ai-disabled` |
| Keys stay out of the URL, and a missing key store shows early | E2E asserts `location.search` never contains the key; a probe with a key and no store reports the remedy |
| The container reaches a host endpoint | compose test asserts the host-gateway mapping |

## 8. Decisions of 2026-12-02

**D1 — Rule 2 is amended for the embedding fake.** Rule 2 permits one fake, "the LLM provider at its boundary". The embedding fake (`app/kernel/embeddings/fake.py`) is a second one, and this design keeps it reachable under the switch, because the E2E stacks, the pytest suite and the bench need an offline embedding. The owner chose the amendment over deleting the fake and moving every suite to the HTTP stand-in vendor. PR 1 changes the sentence to: "The only permitted fakes are the two providers at their boundaries — LLM and embeddings — of kind `fake`, chosen by configuration under the development switch, never a test branch." The PR carries `NEEDS-APPROVAL` per `CONSTRAINTS.md:77-82`: the failure prevented is E2E and unit suites that cannot run offline; the effort is none per change, the sentence changes once; the cheaper alternative — deleting the fake and starting `app/kernel/testing/vendor.py` from `conftest.py:38` and every ingesting stack — was weighed and not taken.

**D2 — §10.4 is built as designed.** PR 2b builds the invariant (no mixed vectors in one searched set), the per-document generation and the atomic switch; the pre-switch comparison of recall, latency and scope stays with the bench, and no retention rule is built. Step 3 in the app would mean a quality threshold before a user may switch profiles — a decision the spec defers to the gold set. The INDEX row says what is built and what is not.

**D3 — The default embedding runs in-process over ONNX Runtime, from an app-owned catalog, downloaded on demand.** The owner's requirements: the default installs nothing beyond Narrare and ships no model; the user downloads from one to three models with the licence shown first; and the runtime is neither Ollama nor FastEmbed. This supersedes "Granite over Ollama" as the shipped default, decided on 2026-12-01 on the bench's numbers — Granite stays the measured standard, now run in-process, and an external endpoint remains a profile. Weighed and not taken: `llama-server` inside the container (a second process, the EmbeddingGemma dense-module trap), FastEmbed with custom models (no Granite in its registry, extra dependencies), an endpoint only (no embeddings from Anthropic, a second install for local).

**D4 — The catalog's files and the wizard's preselection are fixed by an in-process measurement before PR 2a merges.** Every bench number came through Ollama; in-process quality and speed were measured for no model. The bench gains an `onnx` edge — the app's own adapter — and runs Granite, EmbeddingGemma and Qwen3 on corpus v2: quality as it already scores it, speed, memory, and the cosine against each model's Ollama reference, which also proves the adapter's pooling and prefix rules. Granite is the preselected card unless the in-process numbers say otherwise.

## 9. My calls — for checking

1. The switch's name, `NARRE_ALLOW_FAKE`, read in exactly one function.
2. Env is a live tier and nothing is copied from it into the store; the database leads once a profile exists.
3. Three wire codes at 409: `llm-not-configured`, `embedding-not-configured`, `ai-disabled`.
4. `DriverRead.kind` keeps `fake` for the switch and gains `unconfigured` and `disabled`; the existing fake badges stay and become unreachable.
5. Re-embedding commits per document and is a job.
6. A profile that still embeds documents cannot be deleted.
7. The wizard stores nothing before provisioning except the model file the download already verified; probes are by value; creation lives in the kernel.
8. The endpoint form shows the container address as a hint instead of trying both.
9. A green probe on both is required to finish the wizard with AI; "ohne KI" is the only way around it.
10. Activating a profile never starts the re-embed job on its own.
11. A stored `fake` row is not grandfathered: resolution consults the switch, and an installation that had one reads `unconfigured` until it configures a real provider or sets the switch (5.1).
12. The two job checks refuse at enqueue with the 409 and keep the check in the runner as the race guard (5.2).
13. Env is one generation named `NULL`; activating a profile makes every `NULL` document stale (5.5).
14. A probe with a key checks that a key can be stored and reports the remedy; provisioning keeps the 503 as the guard (5.6).
15. The provider contract gains a role, `passage` or `query`; the HTTP adapter ignores it (5.4).
16. The catalog is a static table in the kernel with pinned sources, files and sha256 values; gated repositories are excluded; the app never downloads anything the user did not choose (5.7).
17. The model directory is `NARRE_MODEL_DIR`, `/var/lib/narrare/models` in the image, with its own volume (5.7).
18. The model loads lazily on the first embedding; start keeps loading nothing (5.7).
19. The download is a job with a disk-space check before the first byte and an atomic move after the checksum (5.7).
20. A fresh installation has no embedding profile until the user picks a model (5.4).
21. The E2E legs use a test-only catalog entry with a tiny ONNX model served by the stand-in vendor, so no test downloads a real model (section 6).

## 10. What is left to the builder

- Component structure of the "Einbettung" section, the connection step and the confirmation — after Stitch.
- Exact i18n keys and the sorted catalogues, the three licence notices among them; where `TESTING.md` names the switch.
- Every test that sets or deletes `NARRE_LLM_PROVIDER` (`app/kernel/tests/test_configuration.py:27, 49-55, 76`, `test_llm_resolution.py:247-282`, `test_fake_provider.py:1186`, `settings/tests/test_driver.py:132-134`, `settings/tests/test_tasks.py:65, 78`, `writing/tests/test_review_round.py:95`) — re-read against the new floor.
- How the knowledge job lane reports a job that stopped on one document, and how the download's progress reaches the step.
- The tokenizer file each catalog entry loads, and the exact pooling and prefix per model — read from the vendors' model cards at implementation and proven by D4's cosine check.
- The Unraid template's path mapping for the model directory.
- Where the endpoint preset's definition lives (a static list in the settings web code beside the LLM presets, or a `presets` entry).

## 11. Coordination with other sessions

- **Techstack lead (`ses_dd2b30d7fffevZvhWWzujvunpo`).** The batching PR is open as **#1180** — two commits, `feat(embeddings) send embedding texts in batches` and `docs(user) recommend granite-embedding:278m`, base `e8c776bd2`: `openai_compat.py` (`embed()`, `NARRE_EMBEDDING_BATCH_SIZE`, default 16), one adapter test, `.env.example`, `docs/user/install.md`, `docs/user/troubleshooting.md`; `from_profile`, `contract.py` and the schema stay free. It recommends Granite over Ollama there, commented, and leaves `fake` as the shipped default "until way C turns it" — PR 1 turns it. Agreed 2026-12-02: the batching PR corrects the loopback address before its review, in four places (the `.env.example` comment, the `docker-compose.release.yml` comment, the Unraid template's `NARRE_EMBEDDING_MODEL` description — the template runs on bridge — and the dotenv block of `docs/user/install.md`). *(2026-12-02, owner)* the Granite recommendation does not stay until PR 2b: the batching PR reshapes it itself, in a third commit, with no force push, into an example of an external endpoint; PR 1 keeps building on the batching commit. The batching PR also passes `NARRE_EMBEDDING_BATCH_SIZE` through compose and the Unraid template (decided 2026-12-02); PR 1 keeps that passthrough when it drops the `fake` defaults from the same files. The lead owns the embedding bench and runs D4's measurement — on PR 2a's adapter, the three models in-process on corpus v2 with the cosine against the Ollama references. The lead sends the PR number to this session (`ses_dca7a4105ffeHbb35hyVYDQ0TP`); PR 1 sequences behind it, PR 2a builds beside its `embed()`.
- **Architecture review (`ses_dd2b301c7ffehwd9q96cMwf18W`).** Its plan's S8 edits `resolution.py:258-274`. Adjacent blocks, no shared lines; not waited for.
- **The embedding bench** (`scripts/embedding_eval`) reads the provider as the app does and needs the switch for its `fake` baseline; it gains the `onnx` edge for D4.
