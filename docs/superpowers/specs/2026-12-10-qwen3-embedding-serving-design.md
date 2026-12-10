# Serve Qwen3-Embedding-0.6B in-process — design

Issue: #1208 (`enhancement`, `area: kernel`)
Date: 2026-12-10
Lane: A (new user-visible surface: a catalog entry in the settings wizard)
Status: draft for owner approval

## Intent and why

Qwen3-Embedding-0.6B was pulled from the shipped embedding catalog on
2026-12-05 because the in-process ONNX adapter cannot drive its export: the
graph demands `position_ids` and 28 KV-cache inputs, while the adapter feeds
only `input_ids` and `attention_mask`
(`docs/superpowers/specs/2026-12-02-real-ai-without-fakes-design.md:251-253`).
#1208 returns the model when the adapter can drive that export shape, the
catalog carries it again, and D4's acceptance rule passes on measured records.

## Goals

- The ONNX adapter (`app/kernel/embeddings/onnx.py`) drives exports that
  declare `position_ids` and empty-cache (past key/value) inputs, generically:
  it reads the graph's declared inputs from session metadata instead of
  assuming exactly two feeds.
- `qwen3-embedding-0.6b` returns to `app/kernel/embeddings/catalog.json` —
  **only if** the local D4 measurement passes (owner decision, 2026-12-10):
  both cross-check cosine minima ≥ 0.98 against the Ollama reference (rule O4,
  `2026-12-02-real-ai-without-fakes-design.md:251`).
- The bench edge records the entry like every catalog entry: candidate rows in
  `scripts/embedding_eval/catalog-candidates.json`, run records under
  `docs/superpowers/reports/embedding-eval/runs/`, regenerated `RESULTS.md`.
- Tests pin the new behavior: a tiny graph asset with the KV/`position_ids`
  shape, catalog pins for the restored row, and the settings capability's
  existing E2E leg green (extended with a KV-shaped tiny entry if the plan
  finds a cheap leg — Lane A).

## Non-goals

- No CI measurement workflow. The measurement runs locally, as D4 did. A
  recurring CI re-measurement is a separate enhancement with its own trigger
  (e.g. a second catalog change), not part of this issue.
- No incremental/streaming embedding: every call still starts from an empty
  cache. No session-pool or concurrency redesign; the module session cache
  keeps its current shape.
- No catalog schema change: the restored row reuses the existing fields
  (display keys, minimums, licence fields are already optional-then-shipped).
- No FastEmbed shipping path. FastEmbed stays a bench-only extra
  (`scripts/embedding_eval/fastembed_provider.py`); in-process serving remains
  ONNX Runtime (design §10.5 decision stands).
- No change to pooling, prefixes beyond the recovered Qwen3 row, or the other
  two catalog entries.

## Anti-goals

- A catalog row that was never measured, or that measured below O4.
- A model-id special case in the adapter (`if entry.id == "qwen3-..."`).
- Silently ignoring a declared graph input the adapter cannot construct —
  unknown inputs must fail with a named configuration error, not a generic
  ONNX Runtime error.

## Constraints

From `docs/_shared/CONSTRAINTS.md`:

- Rule 1: shared embedding code lives in `app/kernel/` — adapter, catalog,
  bench candidates stay there / in `scripts/embedding_eval/`.
- Rule 2: user-reachable change needs a green E2E; the existing settings
  embedding-catalog leg must run green (Lane A whole-branch review applies).
- Rule 3: no side effects in the request path — the adapter never downloads;
  model acquisition stays in `download.py`, the measurement setup is offline.
- Rule 5: user-visible text through `i18n/<code>.json` — the restored card
  needs label/language/licence keys (the removed row had none; none exist for
  Qwen3 today).
- Rule 8/9: versioned gold set (`scripts/embedding_eval/corpus/cases-v2.json`
  is that set — unchanged) and quality measured before adoption (local O4 run
  before the row is pinned).
- Governance: no new gate, registry, or mandatory document. O4 stays a human-
  read acceptance rule over committed records, as at D4.

## Approaches considered

### Adapter shape

1. **Generic input-driven feeds (chosen).** `_embed()` builds feeds from the
   session's declared inputs (`session.get_inputs()`), consulted once per
   session and cached with it:
   - `input_ids`, `attention_mask`: as today.
   - `position_ids` (when declared): int64 `[batch, seq]` = `arange(seq)`
     per row.
   - Any other declared input (the past key/value inputs): constructed as an
     empty cache — zeros with shape taken from the input's metadata (symbolic
     batch dim → actual batch, cache-length dim → 0, remaining static dims as
     declared) and dtype from the declared element type. An input that cannot
     be constructed this way (e.g. a static non-zero cache length it demands)
     raises a named configuration error listing it.
   - Outputs: when the graph declares present/cache outputs alongside the
     embedding output, request only the chosen output by name in
     `session.run([name], feeds)` instead of `run(None, …)`, so 28 present
     tensors are not materialized per batch.
   Trade-off: the largest adapter diff of the three, but no model-specific
   branching and the next KV-shaped export works without another adapter
   change. Feed construction stays inside `onnx.py`; the session cache gains
   the input metadata next to the session.
2. **Catalog-declared flag / model-id special case.** A new catalog field
   (e.g. `kv_cache: true`) switches the feed builder. Smaller diff, but the
   catalog schema grows for one model and the adapter learns a model-shaped
   branch that the next export breaks again. Rejected.
3. **A no-KV export of the same weights.** If upstream
   (`onnx-community/Qwen3-Embedding-0.6B-ONNX`) ships a variant without cache
   inputs, pin that file and leave the adapter untouched. Rejected as the
   *plan*, kept as a probe outcome: nobody knows yet whether such a variant
   exists, and producing one ourselves (own export pipeline, artifact
   hosting) costs more than (1). The first build task inspects the upstream
   file list and records what exists; if a no-KV variant of the same weights
   is sitting there, that fact is reported back before the adapter work
   proceeds — it does not silently replace approach 1.

### Measurement location

- **Local (chosen, owner decision 2026-12-10).** D4 precedent: just target
  `just embed-eval run …` against a local Ollama reference
  (`http://127.0.0.1:11434/v1`), records committed under
  `docs/superpowers/reports/embedding-eval/runs/`. Measured D4 cost: ~50 s
  per run on the 9 GB host, ~4 min for a four-run sweep. The reference model
  name (and digest, via `ollama show`, where available) is recorded in the
  run output/notes — today records carry only the mutable tag, which is the
  reproducibility gap; this design closes it for the new records without
  building CI infrastructure.
- **CI measurement (rejected for this issue).** No workflow today starts
  Ollama or downloads models; building one (service/reference pinning, model
  cache, O4 assertion) is new infrastructure for a one-off acceptance
  decision. Downloads (~1–3 GB for both models) dominate the runtime, not
  the ~4 min of compute. Revisit trigger: the second time a catalog decision
  needs this measurement.

## The parts of the how that are decided

### Probe before code (first task, throwaway output recorded in the plan)

- List the upstream repo's files (unauthenticated HF API): which ONNX
  variants exist (fp32/int8, file sizes), whether any variant lacks cache
  inputs.
- Download the leading candidate file(s) the catalog row would pin; open the
  graph and record: exact input names/types/shapes (including the symbolic
  dim names), exact output names (embedding output and presents), tokenizer
  padding side and max length, and confirm `pooling: "last"`, the query
  prefix, and `max_tokens: 8192` from the removed row
  (`git show 0e7ae7c00^:app/kernel/embeddings/catalog.json` — never pinned,
  blank sha256/bytes, so every pin is re-derived from the real download).
- Confirm the local Ollama reference for Qwen3 (tag and, if the server
  reports one, digest) exists or can be pulled; record its name. If no
  local reference can be obtained, stop and report — the catalog row does
  not return unmeasured.

### Adapter (approach 1 above)

- Input metadata is read when a session is built and cached beside it in the
  existing module caches (`_SESSIONS`); `clear_sessions` semantics unchanged.
- `_choose_output()` and pooling/normalization are unchanged; the chosen
  output is requested by name.
- `configuration_problems()` gains one check class: declared inputs the
  adapter cannot construct are named there (surfaced as
  `EMBEDDING_NOT_CONFIGURED` through the existing path), so a future export
  shape fails at startup with names, not mid-request with a runtime error.
- Padding: batches are right-padded by the tokenizer today
  (`enable_padding(pad_id=0)`); `position_ids` as `arange(seq)` matches the
  real tokens' positions under right padding. The probe records the Qwen3
  tokenizer's padding side; if it pads left, the builder adjusts feed
  construction for masked positions and says so in the plan — the test asset
  pins whichever behavior ships.

### Catalog row (only on O4 pass)

- File variant: among accepted files the smallest wins (O4); `batch_size` is
  the fastest of the b4/b8/b16 records (`provider_batch_size` in the record,
  never the bench loop slice).
- Row fields: recovered values (1024 dims, `last` pooling, normalize, query
  role prefix, Apache-2.0) corrected by the probe where the probe disagrees;
  pins (sha256/bytes) from the actual files; `label_key`, `languages_key`,
  `license_key`, `license_url`, `min_ram_mb`, `min_disk_mb` filled like the
  shipped rows, with i18n strings in `i18n/de.json` / `i18n/en.json`
  (Constraint 5).
- `app/kernel/tests/test_catalog.py` pins updated (shipped ids, full row
  values, display/minimum sets) in the same change.

### Bench and records

- Candidate rows for the measured variant(s) added to
  `scripts/embedding_eval/catalog-candidates.json` (additive, no schema
  change).
- Local runs: each batch variant against the Ollama reference; records
  committed (including peak-RSS `.peak.txt` following the existing pattern in
  `docs/superpowers/reports/embedding-eval/minimums.md`), `RESULTS.md`
  regenerated, and the spec lines that record the two-entry catalogue
  (`2026-12-02-real-ai-without-fakes-design.md:253,330`;
  `2026-11-30-evidence-based-ai-quality-architecture-design.md:540-542`)
  updated to the three-entry state with the measured minima.

### Tests

- New tiny graph asset mimicking the shape: `input_ids` + `attention_mask` +
  `position_ids` + two empty-cache inputs + a present output, embedding =
  deterministic function of `input_ids` (e.g. mean of token rows) so pooling
  assertions stay exact. Asset built once with a throwaway generator script;
  the committed `.onnx` follows the existing tiny-asset pattern. No new
  runtime dependency (whatever builds the asset is build-time only).
- Kernel tests: KV-shaped tiny entry embeds correctly (values, batching,
  prefix applied once); declared-but-unconstructable input is refused by name
  via `configuration_problems()`; existing output-selection errors unchanged.
- Capability leg: the settings embedding-catalog E2E
  (`app/capabilities/settings/e2e/test_embedding_catalog_e2e.py`) stays green;
  the plan decides whether the KV-shaped tiny entry joins it as a second leg.

## What's left to the builder

- Exact upstream variant(s) and pins (probe output).
- How symbolic dims in cache-input shapes map to batch/0-length (read from
  the real graph; the tiny asset mirrors the real naming pattern found).
- Whether the E2E gains a KV leg or the kernel leg carries it.
- Wording of the new i18n strings and the spec-line updates.
- Peak-RSS methodology copied from the existing `minimums.md` records.

## Acceptance

- Local records show `min_cosine_passages ≥ 0.98` **and**
  `min_cosine_queries ≥ 0.98` for the pinned variant; records committed.
- Catalog carries `qwen3-embedding-0.6b` pinned (64-hex sha256, real byte
  counts) — or, if O4 fails, the adapter work lands, the bench records show
  the failure, and the catalog stays at two entries with the issue's outcome
  reported honestly (the issue then closes on the adapter half with the
  measurement recorded, or stays open by owner call — the plan states which
  applies before build starts, based on the probe).
- `just verify` for touched scopes green; settings E2E leg green;
  whole-branch review (Lane A).

## Open risks

- Upstream variant situation unknown until the probe (sizes, int8 quality,
  whether `onnx/model.onnx` is fp32 ~2.4 GB — disk/RAM minimums must come
  from measurement, not the old placeholder row).
- Ollama Qwen3 reference tag/digest unknown until checked locally; a mutable
  tag is the known reproducibility weakness of the D4 records.
- RoPE/`position_ids` correctness under padding is asserted by the O4
  cross-check itself (wrong positions → cosine drops), which is the safety
  net; the tiny asset pins mechanics, the measurement pins semantics.
