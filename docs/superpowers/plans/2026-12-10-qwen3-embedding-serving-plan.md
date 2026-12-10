# Qwen3-Embedding-0.6B In-Process Serving Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Teach the in-process ONNX adapter to drive KV-cache/`position_ids` exports generically, measure Qwen3-Embedding-0.6B locally against its Ollama reference, and — only if rule O4 passes — restore the pinned `qwen3-embedding-0.6b` row to the shipped catalog.

**Architecture:** `_embed()` in `app/kernel/embeddings/onnx.py` builds feeds from the session's declared inputs: `input_ids`/`attention_mask` as today, `position_ids` as `arange(seq)` when declared, any other declared input as an empty cache (zeros, shape resolved from metadata), and requests only the chosen output by name. A probe of the real upstream export comes first and gates everything downstream; the catalog row is pinned only from measured records.

**Tech Stack:** Python 3.14, ONNX Runtime, tokenizers, numpy, pytest (kernel tests with committed tiny ONNX assets), Playwright settings-capability E2E leg, `scripts/embedding_eval` bench (`just embed-eval`), local Ollama reference.

**Spec:** `docs/superpowers/specs/2026-12-10-qwen3-embedding-serving-design.md`

## Global Constraints

- O4 acceptance (owner decision, `2026-12-02-real-ai-without-fakes-design.md:251`): a file is accepted when **both** `min_cosine_passages` and `min_cosine_queries` against its Ollama reference are ≥ 0.98; among accepted files the smallest wins; `batch_size` is the fastest of the 4/8/16 runs by `timings.embed_ms`, read from the record, ties to the smaller batch. A model with no accepted file leaves the catalog.
- Measurement is **local only** (owner decision 2026-12-10): `just embed-eval` against `http://127.0.0.1:11434/v1`. No CI workflow, no new gate, no new registry (CONSTRAINTS governance).
- No catalog schema change: reuse existing `CatalogEntry` fields exactly (`app/kernel/embeddings/catalog.py:169-216`); a restored row must carry 64-hex sha256 pins and real byte counts (`test_catalog.py` pins enforce this).
- No new runtime dependency. The tiny-asset generator runs via `uv run --with onnx --with tokenizers` (build-time only, the PR 2a plan's established pattern).
- No model-id special case anywhere in the adapter; unknown declared inputs refuse by name (entry id + input inventory, mirroring `_choose_output`).
- CONSTRAINTS rules 1/2/3/5/8/9: kernel-owned code stays in `app/kernel/`; settings E2E leg green; adapter never downloads; new card strings in `app/capabilities/settings/web/i18n/{de,en,fr}.json`; corpus v2 unchanged; measured before adoption.
- Minimums formula (from `docs/superpowers/reports/embedding-eval/minimums.md`, verbatim): RAM = next 256-MiB boundary at or above `peak_rss_mb + 512`; disk = entry `bytes` + 256 MiB headroom, rounded up to the next whole MiB.
- Two recorded refinements of the spec's letter (same behavior, existing patterns): input metadata is read per `_embed()` call exactly as output specs already are (`onnx.py:362-364`) instead of a new cache entry; the unconstructable-input check lives in that metadata stage (named `RuntimeError` like `_choose_output`), because `configuration_problems()` runs before any session exists and must not load one (pinned by `test_onnx_embeddings.py` "no load during validation").
- Commits: conventional; `feat` only for the catalog-restore commit (carries the `User-visible:` line), hidden types (`chore`/`refactor`) elsewhere; `Assisted-by:` trailer via `git commit --trailer` with the executing model.

## Review Focus

Inputs and conditions the spec implies but a happy-path test misses, most likely first. Each gets its pinning test in the owning task.

1. **Padded batches and `position_ids`.** A user expects a padded batch to embed identically to the same texts unpadded. Right-padding + `arange(seq)` keeps real-token positions 0..len-1; the tiny-asset test makes `position_ids` load-bearing (its graph adds positions into the hidden states) so a wrong feed changes the vector and fails.
2. **Static batch dimension in the export.** If the probe shows cache inputs declared with a static leading dim (e.g. 1), a user still expects `batch_size > 1` entries to work. Behavior: `_embed` loops rows singly. Pinned by a synthetic-spec unit test of the shape resolver plus the probe record stating which case the real graph is.
3. **Last partial batch slice.** A user expects 5 texts at `batch_size` 4 to embed in order. Cache shapes must use the actual slice size (`input_ids.shape[0]`), never `entry.batch_size`. Pinned by the tiny-asset test with a text count not divisible by the batch size: order and values are pinned (the partial final slice embeds in order). A cache-batch mismatch is NOT detectable through this graph — ORT accepts a cache fed at `entry.batch_size` on the symbolic batch dim — so the test does not pin slice-sized cache feeds; the builder feeds `len(batch)` and that behavior is code-inspected, not asset-proved.
4. **Present outputs beside the token output.** A user expects the embedding output chosen exactly as before. Present outputs are rank 4, so `_choose_output`'s exactly-one-rank-3 rule is unaffected. The asset does not pin "presents never materialized": it declares rank-4 present outputs next to `hidden_states` and the chosen output embeds correctly, but requesting by name (the code-inspected behavior that avoids materializing them) is not proved by the asset — the test would still pass with `run(None)`.
5. **Blank text through the KV path.** A user expects `""` to keep embedding as `[UNK]` (existing rule). The `[UNK]` substitution happens in `texts_for()` before tokenization, so sequence length is never 0 and cache shapes (batch-keyed only) are unaffected. Pinned by reusing the existing blank-text test against the KV-shaped entry.

---

## File structure

**Create:**
- `app/kernel/testing/assets/tiny-kv-embedder/model.onnx` — KV-shaped tiny graph (Task 2)
- `app/kernel/testing/assets/tiny-kv-embedder/tokenizer.json` — same 820-byte WordLevel tokenizer as the other tiny assets (Task 2)
- `docs/superpowers/reports/embedding-eval/qwen3-probe.md` — probe record, the input every later task consumes (Task 1)
- `docs/superpowers/reports/embedding-eval/qwen3-measurement.md` — measurement record + O4 verdict (Task 3)
- Run records + `.peak.txt` files under `docs/superpowers/reports/embedding-eval/runs/` (Task 3)

**Modify:**
- `app/kernel/embeddings/onnx.py` — generic feed construction in `_embed()` (Task 2)
- `app/kernel/testing/assets/test-catalog.json` — `tiny-kv-test` entry (Task 2)
- `app/kernel/testing/catalog.py` — stage the KV asset tree (Task 2)
- `.gitleaks.toml` — only if the new tiny digest trips the scanner (Task 2)
- `app/kernel/tests/test_onnx_embeddings.py` — KV-entry tests + feed-builder unit tests (Task 2)
- `app/capabilities/settings/e2e/test_embedding_catalog_e2e.py` — third leg: KV-shaped entry through the real stack (Task 2)
- `scripts/embedding_eval/catalog-candidates.json` — Qwen3 candidate rows (Task 3)
- `docs/superpowers/reports/embedding-eval/RESULTS.md` — regenerated by the bench (Task 3)
- `docs/superpowers/reports/embedding-eval/minimums.md` — Qwen3 derivation rows (Task 4, pass branch)
- `app/kernel/embeddings/catalog.json` — restored `qwen3-embedding-0.6b` row, appended third (Task 4, pass branch)
- `app/capabilities/settings/web/i18n/de.json`, `en.json`, `fr.json` — `qwen3.name` / `qwen3.languages` keys (Task 4, pass branch)
- `app/kernel/tests/test_catalog.py` — shipped pins for three entries (Task 4, pass branch)
- `docs/superpowers/specs/2026-12-02-real-ai-without-fakes-design.md` (lines 249, 253, 330) and `docs/superpowers/specs/2026-11-30-evidence-based-ai-quality-architecture-design.md` (lines 539-542) — dated stand updates (Task 4 pass branch; Task 5 fail branch)

### Task 1: Probe the real export and the local reference

**Files:**
- Create: `docs/superpowers/reports/embedding-eval/qwen3-probe.md`

**Interfaces:**
- Consumes: nothing.
- Produces: `qwen3-probe.md` with these sections, exact values: (a) upstream repo `onnx-community/Qwen3-Embedding-0.6B-ONNX` file list — every `.onnx` variant with path and byte size, and whether any variant lacks cache inputs; (b) for the candidate file(s) to pin: sha256 + bytes per file (graph, external data if any, tokenizer), verbatim `session.get_inputs()` inventory (`name=shape type` per input: `position_ids`, all past key/value inputs, leading-dim kind symbolic-vs-static per input), verbatim `session.get_outputs()` inventory (embedding output name/rank, present outputs' names/ranks); (c) tokenizer facts: padding side, `model_max_length`; (d) confirmation or correction of the recovered row (`git show 0e7ae7c00^:app/kernel/embeddings/catalog.json`): 1024 dims, `last` pooling, query prefix `"Instruct: Retrieve passages that answer the query\nQuery: "`, `max_tokens` 8192; (e) local Ollama reference: exact tag that serves Qwen3-Embedding-0.6B (e.g. `qwen3-embedding:0.6b`), pulled digest if `ollama show` reports one, and the `curl http://127.0.0.1:11434/v1/models` proof line.

- [ ] **Step 1: List upstream files**

Run: `curl -s "https://huggingface.co/api/models/onnx-community/Qwen3-Embedding-0.6B-ONNX" | python3 -c "import json,sys; [print(s['rfilename'], s.get('size')) for s in json.load(sys.stdin)['siblings']]"` (adjust the projection to the API's actual shape; the file list is the deliverable, not this command)
Expected: every repo file with its size recorded in `qwen3-probe.md` section (a), including whether a no-cache variant exists.

- [ ] **Step 2: Download candidates and dump graph metadata**

Download the graph/tokenizer files of each variant that could be pinned into a scratch dir outside the repo (e.g. `~/.cache/narrare/probe-qwen3/`), sha256sum them, and print with a `uv run --with onnxruntime python` one-off: `[f"{i.name}={i.shape} {i.type}" for i in session.get_inputs()]` and the same for `get_outputs()`. Load `tokenizer.json` and record padding side + max length.
Expected: sections (b) and (c) filled verbatim; each candidate's files pinned by real sha256/bytes.

- [ ] **Step 3: Verify the local Ollama reference**

Run: `curl -s http://127.0.0.1:11434/v1/models` — if no Qwen3 embedding tag is listed, `ollama pull <tag>` for the tag the current Ollama registry serves for Qwen3-Embedding-0.6B, then `ollama show <tag>` and record the digest line if present.
Expected: section (e) filled. **STOP condition:** no local Qwen3 reference obtainable → write that sentence in the probe record, commit it, and report to the owner. Tasks 2–5 do not start; the catalog row does not return unmeasured.

- [ ] **Step 4: Write the probe record and commit**

Write `qwen3-probe.md` sections (a)–(e) with the exact values. If section (a) shows a no-cache variant of the same weights, add a headed note stating that fact and STOP for an owner/coordinator decision before Task 2 (the spec's probe rule) — do not silently switch approach.
Commit: `chore(embeddings): record the Qwen3 export probe` (includes `docs/superpowers/reports/embedding-eval/qwen3-probe.md`).

### Task 2: Generic KV/`position_ids` feeds in the adapter, tiny KV asset, kernel + E2E legs

**Files:**
- Create: `app/kernel/testing/assets/tiny-kv-embedder/model.onnx`, `.../tokenizer.json`
- Modify: `app/kernel/embeddings/onnx.py` (`_embed` ~349-389, new helpers beside `_choose_output`), `app/kernel/testing/assets/test-catalog.json`, `app/kernel/testing/catalog.py`, `app/kernel/tests/test_onnx_embeddings.py`, `app/capabilities/settings/e2e/test_embedding_catalog_e2e.py`
- Test: `app/kernel/tests/test_onnx_embeddings.py`, `app/capabilities/settings/e2e/test_embedding_catalog_e2e.py`

**Interfaces:**
- Consumes: `qwen3-probe.md` sections (b)/(c) — real input/output naming pattern and leading-dim kind.
- Produces:
  - `_ARRAY_TYPES: dict[str, Any]` mapping ORT type strings (`tensor(float)`, `tensor(float16)`, `tensor(double)`, `tensor(int64)`) to numpy dtypes, beside `_FLOATING_TYPES` (`onnx.py:114-115`).
  - `_concrete_cache_shape(shape: Sequence[int | str] | None, batch: int) -> tuple[int, ...]` — resolves one declared cache-input shape: dim 0 → `batch` when symbolic; a dim → 0 when its symbolic name contains `past` (case-insensitive) or it is the static `0` at position ≥ 2; other static ints pass through; any other symbolic dim, a `None` shape, or a static dim 0 ≠ batch raises `RuntimeError` naming the shape (the caller adds the input name). Static dim 0 == 1 with batch > 1 is **not** an error here — `_embed` handles it by the row loop below.
  - `_extra_feed(name: str, shape, type_name: str, batch: int, seq: int) -> NDArray` — `position_ids` → `np.tile(np.arange(seq, dtype=np.int64), (batch, 1))`; anything else → `np.zeros(_concrete_cache_shape(shape, batch), dtype=_ARRAY_TYPES[type_name])`; unknown type string or unresolvable shape → `RuntimeError` naming entry-external input name + shape + type (name added by caller wrapping, same style as `_choose_output` refusals: `entry {id}: ...; inputs {inventory}`).
  - `_describe_inputs(specs)` beside `_describe_outputs` (`onnx.py:133-137`), same `name=shape type` format.
  - `_embed()` feeds: always `input_ids` + `attention_mask`; `position_ids` when declared; every other declared input via `_extra_feed`. Runs `session.run([choice.name], feeds)`; `outputs[0]` replaces the old index logic. If any cache input declares static dim 0 == 1 and batch > 1, `_embed` advances one text at a time for that session (feed batch = 1) — pooling/index math unchanged per row.
  - Test-catalog entry `tiny-kv-test` (repo `test/tiny-kv-embedder`, `model_file: model.onnx`, `tokenizer_file: tokenizer.json`, files pinned from the generated assets, `dimensions: 8`, `pooling: "last"`, `normalize: true`, `role_rules: {}`, `batch_size: 2`) and asset dir `tiny-kv-embedder` staged by `stage_catalog_repos` in `app/kernel/testing/catalog.py` exactly like the existing three mappings.

- [ ] **Step 1: Generate the tiny KV asset (one-off, recorded command)**

Run the established one-off pattern (PR 2a plan `2026-12-02-real-ai-without-fakes-pr2a-plan.md:226-262`): `uv run --with onnx --with tokenizers python` heredoc building into `app/kernel/testing/assets/tiny-kv-embedder/`:
- Tokenizer: `WordLevel` vocab `["[PAD]", "[UNK]"] + [f"t{i}" for i in range(30)]`, `unk_token="[UNK]"`, `Whitespace` pre-tokenizer → `tokenizer.json` (byte-identical pattern to the other tiny assets).
- Weights: deterministic `np.arange(32 * 8, dtype="float32").reshape(32, 8) / 8` (the sentence-embedder scheme, lines 436-477 of the PR 2a plan).
- Graph nodes: `Gather(weights, input_ids) → Cast(float) → Add(position_ids_expanded)` where `position_ids` is cast to float, unsqueezed to `[batch, seq, 1]`, multiplied by a `[1, 1, 8]` scale constant `np.arange(8, dtype="float32") * 0.01`, added → `hidden_states` `[batch, seq, 8]`; `Identity(past_key_values.0.key) → present.0.key` and `Identity(past_key_values.0.value) → present.0.value`, cache inputs declared `["batch", 2, "past", 4]` `tensor(float)`, presents rank 4 same shape. Input order/names mirror the probe record's real graph pattern.
Expected: `model.onnx` + `tokenizer.json` committed; sha256/bytes of both computed (`sha256sum`, `stat -c%s`).

- [ ] **Step 2: Write the failing tests**

In `test_onnx_embeddings.py`, following the existing fixture patterns (`_install_tiny(entry, tmp_path, assets=...)`, `dataclasses.replace`, synthetic-spec unit tests like the `_choose_output` ones at ~288-339):
- `test_the_kv_shaped_tiny_model_embeds_last_token_positions`: install `tiny-kv-test`, embed `["t1 t2", "t3", ""]` at `batch_size` 2 (3 texts — partial slice, Review Focus 3; blank text — Review Focus 5). Assert: 3 vectors of len 8, unit-normalized; the vector for `"t3"` equals `normalize(weights[3] + position_offset(0))` computed in-test from the same arange formula — i.e. position 0 contributes 0, and `"t1 t2"`'s vector equals the last-token value at position 1: `weights[2] + 1 * arange(8) * 0.01`, normalized. A feed that omits or zeroes `position_ids`, or feeds cache shapes at `entry.batch_size`, fails these.
- `test_the_cache_shape_resolver_names_what_it_cannot_build`: `_concrete_cache_shape(["batch", 2, "past", 4], 2) == (2, 2, 0, 4)`; `_concrete_cache_shape(["batch", "mystery"], 2)` raises `RuntimeError` naming the shape; `_extra_feed("mystery", ["batch", "seq"], "tensor(float)", ...)` behavior per spec above (treated as cache input → raises on `seq`).
Expected: FAIL — `tiny-kv-test` missing from the test catalog / `_concrete_cache_shape` undefined; the embed test fails in `session.run` with missing-input errors.

- [ ] **Step 3: Implement the generic feeds**

Edit `_embed()` per Interfaces; add `_ARRAY_TYPES`, `_describe_inputs`, `_concrete_cache_shape`, `_extra_feed` beside `_choose_output`. Keep `_choose_output`, pooling, `texts_for`, caches untouched. Add the `tiny-kv-test` entry to `test-catalog.json` with the Step 1 pins; add the staging mapping in `testing/catalog.py`; if `just check` trips gitleaks on the new digest, allowlist it in `.gitleaks.toml` beside the existing tiny digests (lines 29-35) with the same "never credentials" comment.
Expected: Step 2 tests pass.

- [ ] **Step 4: Run the kernel tests**

Run: `just test-file app/kernel/tests/test_onnx_embeddings.py`
Expected: PASS (all pre-existing tests plus the two new ones). Then `just check` PASS.

- [ ] **Step 5: Add the E2E leg and run it**

In `test_embedding_catalog_e2e.py`, add a third test mirroring `test_a_multifile_entry_installs_whole_and_embeds`'s walk for `tiny-kv-test` (constants beside lines 55-61: `KV_ID = "tiny-kv-test"`): fresh `absent` state → real API download job → `ready` → restart naming `tiny-kv-test` → upload a document and search through the sources page (the hit is the width proof, as in the first test).
Run: `just test-e2e-file app/capabilities/settings/e2e/test_embedding_catalog_e2e.py`
Expected: PASS (3 tests). This leg runs the real in-process provider over the KV-shaped graph through the whole download→ready→embed surface.

- [ ] **Step 6: Commit**

`git add` the asset dir, `onnx.py`, `test-catalog.json`, `testing/catalog.py`, `.gitleaks.toml` (if touched), both test files. Commit: `chore(embeddings): drive position_ids and empty-cache inputs generically` with trailer.

### Task 3: Bench candidates and the local O4 measurement

**Files:**
- Modify: `scripts/embedding_eval/catalog-candidates.json`
- Create: run records under `docs/superpowers/reports/embedding-eval/runs/` (via the bench), `docs/superpowers/reports/embedding-eval/qwen3-measurement.md`
- Modify (generated): `docs/superpowers/reports/embedding-eval/RESULTS.md`

**Interfaces:**
- Consumes: `qwen3-probe.md` (variant files + pins, Ollama tag/digest); Task 2's adapter (the bench's `onnx` edge resolves the app's own provider, `scripts/embedding_eval/__main__.py:601-614`).
- Produces: `qwen3-measurement.md` with, per measured variant: candidate ids run, per-run record paths, `min_cosine_passages`/`min_cosine_queries` values, `timings.embed_ms` per batch, peak RSS at the leading batch, R@5; and the verdict block: accepted variant (smallest accepted file) or `O4 FAILED for every variant`, fastest `batch_size` (tie → smaller), winning file pins (sha256/bytes per file), `min_ram_mb`/`min_disk_mb` by the Global Constraints formula, and the Ollama reference tag+digest used.

- [ ] **Step 1: Add candidate rows**

Append one row per variant per batch size (b4/b8/b16) to `catalog-candidates.json`, ids `qwen3-embedding-0.6b-<variant>-b<4|8|16>`, fields exactly as the existing rows (see the granite b4 row, lines 4-22): `repo`, `model_file`, `tokenizer_file`, `files` with probe pins, `dimensions: 1024`, `pooling: "last"`, `normalize: true`, `role_rules: {"query": "Instruct: Retrieve passages that answer the query\nQuery: "}`, `max_tokens` from the probe record, `batch_size` per row, `license_id: "Apache-2.0"`, `license_requires_acceptance: false`, `languages` mirroring the embeddinggemma candidate rows' handling.
Expected: file still parses as `catalog_version` 2 with 9 + 3·(variants) entries.

- [ ] **Step 2: Install the candidate locally**

Follow D4's recorded path (`2026-12-02-real-ai-without-fakes-pr2a-plan.md:1264-1268`): point the app at the candidates catalog (`NARRE_EMBEDDING_CATALOG`), download the entered files through the API job + `wait_for_job` (or `download_entry` directly if the plan line's route is unavailable — same pins either way), and confirm startup names no configuration problem for the entry.
Expected: files under the model dir verify against the candidate pins; `ollama show` digest for the reference recorded into `qwen3-measurement.md`'s header.

- [ ] **Step 3: Run the sweep**

Per candidate, the D4 command shape (`...pr2a-plan.md:1240`, flags at `scripts/embedding_eval/__main__.py:632-645`): `NARRE_EMBEDDING_PROVIDER=onnx NARRE_EMBEDDING_MODEL=<candidate id> just embed-eval run --cross-check-base-url http://127.0.0.1:11434/v1 --cross-check-model <probe tag> ...` with the candidate entry selected the way D4 selected granite/gemma rows (the bench resolves the app's own provider via env — `build_provider` at `scripts/embedding_eval/__main__.py:601-614`; see the recorded command in `docs/superpowers/reports/embedding-eval/qwen3-measurement.md`). Capture peak RSS per run following the `.peak.txt` pattern already in `runs/` (see `minimums.md` "The records").
Expected: one JSON record per candidate under `runs/`, each with a `cross_check` block; a reference failure writes nothing and fails the step loudly (`__main__.py:255-261`) — fix the reference, never the threshold.

- [ ] **Step 4: Regenerate the report and write the verdict**

Run: `just embed-eval report` (regenerates `RESULTS.md`).
Write `qwen3-measurement.md` from the records: apply O4 literally. **STOP condition:** no variant has both minima ≥ 0.98 → verdict `O4 FAILED`, commit records + report + measurement note, report to the owner, and skip Task 4's pass branch (Task 5 handles the fail-branch docs). On pass: verdict names the smallest accepted variant, its fastest batch by `timings.embed_ms` (tie → smaller), its pins, and the minimums by formula.
Commit: `chore(embeddings): record the Qwen3 local O4 measurement`.

### Task 4: Restore the catalog row (pass branch only)

**Files:**
- Modify: `app/kernel/embeddings/catalog.json`, `app/capabilities/settings/web/i18n/de.json`, `en.json`, `fr.json`, `app/kernel/tests/test_catalog.py`, `docs/superpowers/reports/embedding-eval/minimums.md`, `docs/superpowers/specs/2026-12-02-real-ai-without-fakes-design.md` (lines 249, 253, 330), `docs/superpowers/specs/2026-11-30-evidence-based-ai-quality-architecture-design.md` (lines 539-542)

**Interfaces:**
- Consumes: `qwen3-measurement.md` verdict block (variant, batch_size, pins, minimums, R@5) and `qwen3-probe.md` (repo, files, dims/pooling/prefix/max_tokens).
- Produces: third shipped entry `qwen3-embedding-0.6b` appended after `granite-embedding-278m` (preselection unchanged: EmbeddingGemma stays first; Qwen3's R@5 cannot exceed the 1.000 already recorded for EmbeddingGemma, and a tie keeps the incumbent — if the measurement record shows a strict R@5 win, STOP and ask the owner before reordering).

- [ ] **Step 1: Add the catalog row**

Append to `catalog.json` (field order mirroring the granite row): `id: "qwen3-embedding-0.6b"`, `repo`/`model_file`/`tokenizer_file`/`files` from the verdict pins, `dimensions: 1024`, `pooling: "last"`, `normalize: true`, `role_rules` with the query prefix verbatim, `max_tokens` and `batch_size` from the measurement, `license_id: "Apache-2.0"`, `license_requires_acceptance: false`, `languages` mirroring the embeddinggemma row's handling, `label_key: "settings.ai.embedding.catalog.qwen3.name"`, `languages_key: "settings.ai.embedding.catalog.qwen3.languages"`, `variant` (`"fp32"`/`"int8"` per verdict), `license_key: "settings.ai.embedding.license.apache"` and `license_url: "https://www.apache.org/licenses/LICENSE-2.0"` (the granite row's existing values — no new licence keys), `min_ram_mb`/`min_disk_mb` from the verdict.
Expected: `entry_is_unpinned` false for the row; `catalog.py` loads version 2 with three entries.

- [ ] **Step 2: Add the i18n strings**

Insert alphabetically in the flat dotted-key maps beside the granite keys (de/en/fr lines ~54-58):
- de: `"settings.ai.embedding.catalog.qwen3.name": "Qwen3 Embedding 0.6B"`, `"settings.ai.embedding.catalog.qwen3.languages": "100+ Sprachen, darunter Deutsch, Englisch, Französisch"` — if the probe/model card states a different language count, use the stated count in all three locales.
- en: `"Qwen3 Embedding 0.6B"` / `"100+ languages, including German, English, French"`.
- fr: same keys, French following the existing fr.json phrasing for the sibling rows.
Expected: key parity across the three locales (`just check`).

- [ ] **Step 3: Update the catalog pins and run them**

In `test_catalog.py`: id lists (`assert [entry.id for entry in catalog.entries] == ["embeddinggemma-300m", "granite-embedding-278m", "qwen3-embedding-0.6b"]` in both pin tests) with the "Qwen3 is not in the catalog" docstring sentence replaced by the dated restoration note; full-row equality pin gains the third `CatalogEntry("qwen3-embedding-0.6b", ...)` with every field value from Step 1; display/minimums test gains the qwen3 scalar asserts (keys, variant, minimums, `bytes`).
Run: `just test-file app/kernel/tests/test_catalog.py` → PASS; `just check` → PASS.

- [ ] **Step 4: Update the derivation and spec stands**

`minimums.md`: add the Qwen3 row to "The records" (peak record path + `peak_rss_mb`), its RAM/disk derivation lines, the results table, and its rendering rows — same formulas, dated 2026-12-10.
Specs: append dated sentences — real-AI design line 249 (order note: Qwen3 third from 2026-12-10 #1208, preselection stays EmbeddingGemma), line 253 (continuation: adapter drives the export, minima values, variant + batch chosen), line 330 (D4 parenthetical: Qwen3 returned under #1208); evidence-based design lines 539-542 (catalogue is now three entries, minimums page carries Qwen3).
Expected: no sentence in either spec still claims Qwen3 is out.

- [ ] **Step 5: Commit**

`git add` all Step 1-4 files. Commit: `feat(embeddings): restore Qwen3-Embedding-0.6B to the catalog` with a real one-line `User-visible:` (the settings wizard lists Qwen3 again) and the `Assisted-by:` trailer.

### Task 5: Fail-branch docs (only if Task 3's verdict is O4 FAILED) and final gates

**Files:**
- Modify (fail branch): `docs/superpowers/specs/2026-12-02-real-ai-without-fakes-design.md:253` (dated continuation recording the failed minima; catalog stays at two entries, #1208 stays open by owner call — the measurement note states which)

**Interfaces:**
- Consumes: Task 3 verdict (either branch), Task 4 on pass.
- Produces: on the pass branch, gate evidence for the PR; on the fail branch, the honest spec record and no catalog/i18n/pin changes.

- [ ] **Step 1: Fail-branch docs (skip on pass)**

Append the dated continuation to line 253 with the measured minima per variant and the sentence that the catalog stays at two entries. Commit: `chore(docs): record the failed Qwen3 measurement under #1208`.

- [ ] **Step 2: Run the gates for the touched scopes**

Run, in order, and record exact outputs in the PR body:
`just check`
`just test-file app/kernel/tests/test_onnx_embeddings.py`
`just test-file app/kernel/tests/test_catalog.py`
`just test-e2e-file app/capabilities/settings/e2e/test_embedding_catalog_e2e.py`
`just verify all` only if any gate above narrows ambiguously — otherwise `just verify settings` covers the capability scope per the justfile (`verify scope="affected"` default narrows E2E by changed paths).
Expected: all PASS, output read (a gate counts only when its output was read).

- [ ] **Step 3: Close-out checks**

`gh issue view 1208` — on the pass branch the PR carries `Closes #1208`; on the fail branch confirm the issue has no `Closes` and its disposition is the owner's recorded call. Confirm `git status` clean and every task commit carries its trailer.
Expected: branch ready for the Lane A whole-branch review.
