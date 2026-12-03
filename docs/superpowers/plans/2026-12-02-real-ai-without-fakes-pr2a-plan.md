# PR 2a — The local embedding runtime: catalog, download, ONNX adapter (Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Narrare runs an embedding model in-process over ONNX Runtime that the user downloads on demand from an app-owned catalog of three (two if D4 drops a model), with the licence shown first — nothing ships in the image, nothing needs a token, and the bench measures the adapter against the Ollama references (D4) before the PR merges.

**Architecture:** A JSON catalog (`catalog.json`, overridable by the documented operator variable `NARRE_EMBEDDING_CATALOG`) pins repository, file, sha256, bytes, pooling and role rules per model; a download job streams the file into `NARRE_MODEL_DIR` with a disk check, resumable ranges, a checksum and an atomic move; `app/kernel/embeddings/onnx.py` loads it lazily and embeds with a role, one process-wide session per model file; the embedding resolver gains the `onnx` env entry only — a download alone serves nothing, and PR 1's `409 embedding-not-configured` stands (owner decision of 2026-12-02); two settings endpoints expose the catalog and start the download.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy async, httpx (streaming), onnxruntime 1.32.0, tokenizers 0.23.3, pytest; the kernel job lane (`app/kernel/jobs/`); the `http.server` stand-in vendor in `app/kernel/testing/vendor.py`; the embedding bench (`scripts/embedding_eval`).

**Spec:** `docs/superpowers/specs/2026-12-02-real-ai-without-fakes-design.md` — PR 1's build session moves the design there from `~/.opencode/plan/`; sections 5.4 (role, resolution), 5.7 (runtime, catalog, download, licence, loading, D4), section 6 (PR 2a), D3, D4, and the calls 15–19, 21. The design needs no correction for the resolver: §5.4 already says active profile → complete env → nothing, and the former plan's catalog tier is simply gone (owner decision of 2026-12-02).

## Global Constraints

- Line numbers are those of the proof stand `c48bf4b8b` (the review's read), confirmed against the current working copy `949df55c8` — both place `run_bench` at `scripts/embedding_eval/__main__.py:193`; **PR 2a opens only after PR 1 and PR #1180 have merged.** PR 1 supplies `get_embedding_provider() -> EmbeddingProvider | None`, `require_embedding_provider()`, `NotConfiguredError`; #1180 supplies `OpenAIEmbeddingSettings` and the batched `embed()`.
- Kind name: `onnx`. Environment, exactly: `NARRE_MODEL_DIR` (default `~/.cache/narrare/models` outside the image, `/var/lib/narrare/models` in it), `NARRE_EMBEDDING_MODEL_SOURCE` (default `https://huggingface.co`), `NARRE_EMBEDDING_CATALOG` (path; default `Path(__file__).parent / "catalog.json"` beside `catalog.py`, the `SNAPSHOT` pattern of `app/kernel/llm/catalog.py:31` — never the working directory), and for the env tier `NARRE_EMBEDDING_PROVIDER=onnx` with `NARRE_EMBEDDING_MODEL=<catalog id>`.
- Catalog and source override are documented operator configuration (owner decision of 2026-12-02): `validate_configuration()` reads both and refuses a malformed value by variable name, gated repositories stay out of the catalog, and `.env.example` documents both.
- Download: source `{source}/{repo}/resolve/main/{file}`; the stand-in vendor serves the same Hub shape (`/{repo}/resolve/main/{file}`); the job reads `NARRE_EMBEDDING_MODEL_SOURCE` and passes it as `source`. Disk headroom `256 MiB` above the entry's `bytes`, checked before the first byte; partial files under `<model_dir>/.partial/`; tokenizer and model are both verified before either is moved; `os.replace` into `<model_dir>/<entry_id>/<file>` plus `manifest.json`; a wrong checksum deletes the partial. No token is ever sent; gated repositories are not in the catalog.
- Job kind: `embedding-download`, registered through `app/capabilities/settings/jobs.py` exporting `handlers` (the convention `_job_handlers()` discovers, `app/api/main.py:72-100`). Task 5 moves `JobLaneBusyError` and an adopt-or-refuse helper into `app/kernel/jobs`, so `settings` imports no capability (rule 1); the enqueue takes `lock_enqueue_lane(session, lane)` before `active_job(session, user_id, kind, {"entry_id": entry_id})`. The handler owns its transaction (`app/kernel/jobs/worker.py:154-156`); progress is the lane's, reported through `ProgressReport` as 0-100.
- Endpoints: `GET /api/settings/embedding-catalog` and `POST /api/settings/embedding-catalog/{entry_id}/download` (202 `{"job_id"}`; 404 unknown entry; 422 when the entry needs an accepted licence and `accept_license` is false, and 422 naming `NARRE_EMBEDDING_CATALOG` for an entry without pinned `sha256`/`bytes`; 409 `job-lane-busy` while a download of the same entry is active). No new wire code; no screen in this PR.
- Catalog entries, exactly three real ones: `granite-embedding-278m`, `embeddinggemma-300m`, `qwen3-embedding-0.6b` (Task 9 may drop one and may reorder the list by its R@5 preselection; then two entries or another first entry, and Task 2's list test follows). Their `sha256`, `tokenizer_sha256`, `bytes` and `batch_size` are pinned by Task 9 after the D4 measurement. Until then their listing state is `unavailable` and a download of them is refused by name; the unit, integration and E2E tests run on the test catalog `app/kernel/testing/assets/test-catalog.json`, which the list endpoint serves when `NARRE_EMBEDDING_CATALOG` names it.
- Test assets stay out of the image (owner decision of 2026-12-02): `.dockerignore` excludes `app/kernel/testing`, so `app/kernel/testing/assets/tiny-embedder/model.onnx` never reaches `COPY app/ app/` (`Dockerfile:83`); a test pins the exclusion and that no `*.onnx` sits outside it.
- Rule 1: `settings` imports the kernel only. Rule 3: nothing in the request path beyond its own transaction — the enqueue flushes, the job downloads. Rule 4: jobs carry `user_id` through `enqueue(session, user_id, kind, payload)`. Rule 5: no user-visible string in this PR. Governance budget: no new recipe, hook or check script; two top-level runtime dependencies are added (the lock already carries them).
- Lane A (AGENTS.md): one implementer and one reviewer per task, one whole-branch review, a new E2E leg. **Nothing is committed before the task's review is green.** `--no-verify` and force push are forbidden. Commits end with `Assisted-by: OpenCode (<model>)` via `git commit --trailer`; Task 5's `feat(settings)` and Task 3's `fix(api)` carry a real `User-visible:` line — Tasks 1, 2, 4 and 6–9 are hidden types (`chore`, `refactor`, `test`, `build`) without it.
- Commands: `just check` · `just test-file <path>` · `just test-e2e-file <path>` · `just verify` · `just verify all` · `just generate` after schema changes · `pnpm vitest run <path>` for web units. One E2E stack at a time (the 9-GB machine dies with two).

## Review Focus

1. A download interrupted by a restart resumes from the bytes already on disk and still verifies the whole file — a user on a slow line must not start over. Pinned in Task 4 (`test_an_interrupted_download_resumes_and_verifies`).
2. A file that arrives at the right size with a wrong checksum is deleted and never activated — a corrupted download must not become a generation. Pinned in Task 4 (`test_a_wrong_checksum_leaves_nothing_behind`).
3. A disk with less than the entry's bytes plus headroom refuses before the first byte and names both numbers. Pinned in Task 4 (`test_a_full_disk_refuses_before_the_first_byte`).
4. An entry whose manifest says `ready` but whose model file was deleted by hand is a named request error — `embedding-not-configured` (409) naming the missing file — not a crash and not a silent fallback. Pinned in Task 3 (`test_a_ready_manifest_over_missing_files_is_a_named_problem`, `test_a_deleted_model_file_is_a_named_request_error`).
5. A query is embedded with its role's prefix exactly once, and a passage never gets the query's prefix — a doubled or swapped prefix silently halves recall. Pinned in Task 3 (`test_the_role_prefix_is_applied_once_per_role`).
6. Two requests that each call `get_embedding_provider()` share one loaded ONNX session, and `validate_configuration()` never loads it — otherwise every search reloads a 300 MB–1.1 GB file. Pinned in Task 3 (`test_two_providers_share_one_session`, `test_validate_configuration_does_not_load_the_model`).
7. An entry without a pinned checksum is listed `unavailable` and a download of it is refused by name before any byte leaves — a provisional row must not stream a gigabyte into a failing checksum. Pinned in Tasks 4 and 5 (`test_an_unpinned_entry_is_refused_before_the_network`, `test_an_unpinned_entry_is_listed_unavailable_and_refused`).
8. The test model never reaches the image. Pinned in Task 2 (`test_the_test_assets_stay_out_of_the_image`).

---

### Task 1: The provider contract carries a role

**Files:**
- Modify: `app/kernel/embeddings/contract.py:13-26`, `app/kernel/embeddings/fake.py:34-35`, `app/kernel/embeddings/openai_compat.py` (`embed`, after #1180)
- Modify: `app/kernel/testing/streams.py` (a new `RecordingEmbeddings` beside `StreamProbeProvider`)
- Modify: `app/capabilities/knowledge/service.py:301, 328, 346`, `app/capabilities/chat/service.py:31`, `app/capabilities/chat/prompts.py:388`, `scripts/embedding_eval/__main__.py:138-145`
- Test: `app/kernel/tests/test_embeddings_openai_compat.py`, `app/capabilities/knowledge/tests/test_knowledge.py` (the file that tests `search`), `app/capabilities/chat/tests/test_chat.py`, `app/capabilities/chat/tests/test_prompts_chat.py`

**Interfaces:**
- Produces: `EmbeddingProvider.embed(self, texts: Sequence[str], role: Literal["passage", "query"] = "passage") -> list[list[float]]` — every adapter accepts the keyword; the HTTP and fake adapters ignore it.

- [ ] **Step 1: Write the failing tests**

```python
async def test_the_http_adapter_accepts_a_role_and_ignores_it():
    with vendor_server(body=_response([_vector(1.0, 768)])) as vendor:
        provider = _provider(vendor.base_url)
        plain = await provider.embed(["ein Text"])
        queried = await provider.embed(["ein Text"], role="query")
    assert plain == queried

async def test_search_embeds_the_question_as_a_query(service, recording_embeddings):
    await service.search("wer erwarb das Haus", limit=5)
    assert recording_embeddings.roles == ["query"]
```

`RecordingEmbeddings` is new in `app/kernel/testing/streams.py`: it implements `EmbeddingProvider`, returns fixed-width vectors and appends every call's `role` to `roles`. Add the same assertion for `chat/service.py:31` and `chat/prompts.py:388` (role `query`) and for `knowledge/service.py:301` and `:346` (role `passage`). The HTTP adapter test uses `vendor_server` as the context manager it is (`app/kernel/tests/vendor_server.py:62-66`: `with vendor_server(body=…) as vendor:`) and the file's local `_provider(base_url)` (`app/kernel/tests/test_embeddings_openai_compat.py:40-48`), not a `provider` fixture — the file has none.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/kernel/tests/test_embeddings_openai_compat.py` and the call-site files
Expected: FAIL — `embed()` takes no `role`.

- [ ] **Step 3: Implement**

`contract.py`: the signature above with a one-line docstring per role. `fake.py` and `openai_compat.py`: accept `role` and do nothing with it. The three query call sites (`knowledge/service.py:328`, `chat/service.py:31`, `chat/prompts.py:388`) pass `role="query"`; the two passage sites keep the default. `__main__.py:138-145` `embed_texts` becomes `await provider.embed(texts, role=role)` for every provider — the FastEmbed special case goes; the bench's own `FastEmbedProvider` already takes the role (`fastembed_provider.py:73`).

- [ ] **Step 4: Run the tests to verify they pass**

Run: the files above, then `just test`
Expected: PASS.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/kernel/embeddings/ app/capabilities/knowledge/service.py app/capabilities/chat/ scripts/embedding_eval/__main__.py app/kernel/testing/streams.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "refactor(embeddings): the provider contract carries a role"
```

---

### Task 2: The catalog, the model directory and their files

**Files:**
- Create: `app/kernel/embeddings/catalog.json`, `app/kernel/embeddings/catalog.py`, `app/kernel/testing/assets/test-catalog.json`
- Modify: `Dockerfile:88-95` (ENV, the directory and its `VOLUME`), `docker-compose.release.yml:58-61, 88-90` (the models volume), `deploy/unraid/narrare.xml:94-96` (a second `Type="Path"` block), `.env.example` (the embedding block), `.dockerignore`, `app/kernel/configuration.py:114-129` (the two operator variables)
- Test: `app/kernel/tests/test_catalog.py`, `app/kernel/tests/test_configuration.py`, `app/kernel/tests/test_unraid_template.py`

**Interfaces:**
- Produces: `CatalogEntry` (frozen dataclass: `id, repo, file, tokenizer_file, tokenizer_sha256, tokenizer_bytes, sha256, bytes, dimensions, pooling: Literal["cls","mean","last"], normalize: bool, role_rules: dict[str, str], max_tokens: int, batch_size: int, license_id, license_requires_acceptance: bool, languages: tuple[str, ...]`); `Catalog` (`version: int`, `entries: tuple[CatalogEntry, ...]`); `load_catalog(path: Path | None = None) -> Catalog` (reads `NARRE_EMBEDDING_CATALOG`, else `Path(__file__).parent / "catalog.json"`; reads the file on every call — three entries, and a per-test override must be honoured); `catalog_entry(entry_id: str, catalog: Sequence[CatalogEntry] | None = None) -> CatalogEntry | None`; `model_dir() -> Path` (reads `NARRE_MODEL_DIR`, else `~/.cache/narrare/models` under `$XDG_CACHE_HOME` when set); `entry_state(entry, model_dir) -> Literal["absent", "partial", "ready"]`.
  Validation names each fault separately: a blank id, a duplicate id, a `batch_size` below 1, a `dimensions` below 1, an unknown `pooling`, a blank `file`, a blank `repo` — each `RuntimeError` names the field and the entry id. An empty `sha256`/`bytes` is allowed: the entry exists but is `unavailable` until Task 9 pins it.
  `label_key`, `min_ram_mb`, `license_key` and `license_url` arrive with PR 2b's screen and documentation; 2a's catalog carries only what its job and endpoints read. The design's per-entry RAM minimum (§5.7) is that 2b field: 2a's D4 record measures memory in the bench, the catalog gains it with the screen that shows it.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_shipped_catalog_names_exactly_three_entries_in_order():
    catalog = load_catalog()
    assert catalog.version == 1
    assert [entry.id for entry in catalog.entries] == [
        "granite-embedding-278m", "embeddinggemma-300m", "qwen3-embedding-0.6b",
    ]

def test_the_test_catalog_loads_by_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(TEST_CATALOG))
    catalog = load_catalog()
    entry = catalog_entry("tiny-embedder-test", catalog.entries)
    assert entry.dimensions == 8 and entry.pooling == "mean" and entry.batch_size == 4

@pytest.mark.parametrize("field,value", [("batch_size", 0), ("dimensions", 0), ("id", ""), ("pooling", "max")])
def test_a_broken_catalog_refuses_by_name(tmp_path, monkeypatch, field, value):
    write_catalog(tmp_path, **{field: value})       # the test's helper
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match=field):
        load_catalog()

def test_a_catalog_without_entries_refuses_by_name(tmp_path, monkeypatch):
    (tmp_path / "catalog.json").write_text('{"catalog_version": 1}', encoding="utf-8")
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="entries"):
        load_catalog()

def test_a_duplicate_id_refuses_by_name(tmp_path, monkeypatch):
    write_catalog(tmp_path, duplicate=True)         # the test's helper writes the same id twice
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "catalog.json"))
    with pytest.raises(RuntimeError, match="duplicate"):
        load_catalog()

def test_the_model_directory_defaults_to_the_user_cache(tmp_path, monkeypatch):
    monkeypatch.delenv("NARRE_MODEL_DIR", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert model_dir() == tmp_path / "narrare" / "models"
    monkeypatch.setenv("NARRE_MODEL_DIR", str(tmp_path / "models"))
    assert model_dir() == tmp_path / "models"

def test_a_malformed_source_refuses_at_start_by_name(monkeypatch):
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL_SOURCE", "ftp://example.invalid")
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_MODEL_SOURCE"):
        validate_configuration()

def test_a_missing_catalog_path_refuses_at_start_by_name(monkeypatch, tmp_path):
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(tmp_path / "absent.json"))
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_CATALOG"):
        validate_configuration()

def test_the_image_declares_the_model_directory():
    dockerfile = Path("Dockerfile").read_text()
    assert "NARRE_MODEL_DIR=/var/lib/narrare/models" in dockerfile
    assert "install -d -o 99 -g 100 /var/lib/narrare/models" in dockerfile
    assert "VOLUME /var/lib/narrare/models" in dockerfile

def test_the_test_assets_stay_out_of_the_image():
    ignored = [line.strip().rstrip("/") for line in Path(".dockerignore").read_text().splitlines()]
    assert "app/kernel/testing" in ignored
    assert [path for path in Path("app").rglob("*.onnx")
            if "kernel/testing" not in path.as_posix()] == []
```

`app/kernel/tests/test_unraid_template.py` gains the model path and volume in the existing shapes:

```python
def test_the_model_directory_is_a_named_volume_and_a_path_field():
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert "models:/var/lib/narrare/models" in compose["services"]["app"]["volumes"]
    assert "models" in compose["volumes"]
    models = _configs()["/var/lib/narrare/models"]
    assert (models.get("Type"), models.get("Required")) == ("Path", "false")
```

`test_the_shipped_catalog_names_exactly_three_entries_in_order` is the pre-D4 pin: Task 9 updates its list when a model falls out and its order when the R@5 preselection moves another model first.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/kernel/tests/test_catalog.py`
Expected: FAIL — no module `catalog`.

- [ ] **Step 3: Implement**

`catalog.json`: one top-level object `{"catalog_version": 1, "entries": [...]}` with the three entries in the order above and every field. `sha256` `""`, `tokenizer_sha256` `""`, `bytes` `0`, `tokenizer_bytes` `0`, `batch_size` `8` are the provisional values Task 9 replaces; the listing says `unavailable` until then. Known values: Granite — `ibm-granite/granite-embedding-278m-multilingual`, `model.onnx`, `tokenizer.json`, dimensions 768, `cls`, normalize, no role rules, `max_tokens` 512, Apache-2.0, no acceptance, languages `("de","en","es","fr","it","ja","ko","nl","pt","zh","ar","cs")`. EmbeddingGemma — `onnx-community/embeddinggemma-300m-ONNX`, 768, `mean`, normalize, role rules from the vendor's card (`"title: none | text: "` for passages, `"task_type: search result | text: "` for queries — read from the model card at implementation and pinned by D4's cosine), `max_tokens` 2048, Gemma Terms of Use, acceptance required. Qwen3 — `onnx-community/Qwen3-Embedding-0.6B-ONNX`, 1024, `last`, normalize, query rule `"Instruct: Retrieve passages that answer the query\nQuery: "`, `max_tokens` 8192 (a deliberate cap: 8192 tokens is far beyond a passage, bounds the memory of one batch, and leaves Qwen's 32k context unused on purpose), Apache-2.0. The file and tokenizer names inside the two `onnx-community` repos are read from their trees at implementation; Task 9 pins them with the checksum.

`test-catalog.json`: the same top-level shape with `catalog_version` 1 and one entry `tiny-embedder-test`: `repo` `test/tiny-embedder`, `file` `model.onnx`, `tokenizer_file` `tokenizer.json`, the sha256 and bytes of both assets Task 3 generates (`sha256`/`bytes` for the model, `tokenizer_sha256`/`tokenizer_bytes` for the tokenizer), dimensions 8, `mean`, normalize, no role rules, `max_tokens` 16, `batch_size` 4, license `test`, no acceptance, languages `("de",)`.

`catalog.py`: the dataclasses with `from_mapping` validation raising `RuntimeError` naming the field; `load_catalog`, `catalog_entry`, `model_dir`, `entry_state` (`ready` when the file and `manifest.json` exist and the manifest's sha256 equals the entry's; `partial` when anything is under `.partial/` for the id; else `absent`).

`Dockerfile`: `ENV` gains `NARRE_MODEL_DIR=/var/lib/narrare/models`; `RUN install -d -o 99 -g 100 /var/lib/narrare/models` beside the `/backups` line; `VOLUME /var/lib/narrare/models` beside `VOLUME /backups` — the volume ships with the endpoint (owner decision of 2026-12-02). `docker-compose.release.yml`: `- models:/var/lib/narrare/models` under the app's `volumes` and `models:` under the top-level `volumes`. `deploy/unraid/narrare.xml`: a `Type="Path"` block for `/var/lib/narrare/models` (default `/mnt/user/appdata/narrare/models`). `.env.example`: `NARRE_MODEL_DIR=./data/models` active with the mount note (`data` is already in `.dockerignore`); `NARRE_EMBEDDING_MODEL_SOURCE` and `NARRE_EMBEDDING_CATALOG` as commented operator knobs, one sentence each. `configuration.py`: `validate_configuration()` reads both operator variables and refuses a malformed value by name (a source that is not `http(s)://`, a catalog path that does not exist).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/kernel/tests/test_catalog.py app/kernel/tests/test_configuration.py app/kernel/tests/test_unraid_template.py`, `just check`
Expected: PASS (the Dockerfile, `.dockerignore`, compose and template assertions pass from this task on).

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/kernel/embeddings/catalog.json app/kernel/embeddings/catalog.py app/kernel/testing/assets/test-catalog.json app/kernel/configuration.py Dockerfile docker-compose.release.yml deploy/unraid/narrare.xml .env.example .dockerignore app/kernel/tests/test_catalog.py app/kernel/tests/test_configuration.py app/kernel/tests/test_unraid_template.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(embeddings): add the app-owned catalog, the model directory and its volume"
```

---

### Task 3: The ONNX adapter and the tiny test model

**Files:**
- Create: `app/kernel/embeddings/onnx.py`, `app/kernel/testing/assets/tiny-embedder/model.onnx`, `app/kernel/testing/assets/tiny-embedder/tokenizer.json`
- Modify: `pyproject.toml:7-30`, `uv.lock` (`uv lock`), `app/kernel/errors.py` (`NotConfiguredError.detail`/`payload()`)
- Modify: `app/capabilities/knowledge/router.py`, `app/capabilities/prompts/router.py`, `app/capabilities/chat/router.py` (their PR 1 `except NotConfiguredError` mapping calls `error.payload()`)
- Test: `app/kernel/tests/test_onnx_embeddings.py`, `app/kernel/tests/test_error_codes.py` (the payload's detail), `app/capabilities/knowledge/tests/test_knowledge.py` (the 409 with the file name)

**Interfaces:**
- Consumes: Task 2's `CatalogEntry`, `model_dir()`, `catalog_entry`.
- Produces: `OnnxEmbeddingProvider(entry: CatalogEntry, model_dir: Path | None = None)` with `describe() -> str` (`"onnx model=<id>"`), `configuration_problems() -> list[str]`, `batch_size: int` (the entry's), `async embed(texts, role="passage") -> list[list[float]]`; a module cache `_SESSIONS: dict[tuple[str, str], InferenceSession]` keyed `(entry.id, entry.sha256)`, built under one `asyncio.Lock` on the first `embed`; `embed()` checks `configuration_problems()` first and raises `NotConfiguredError(ErrorCode.EMBEDDING_NOT_CONFIGURED, detail="; ".join(problems))`, so a file deleted after start is a named 409 carrying the file name, not a crash; `get_embedding_provider()` builds only the provider, never the session.
- `NotConfiguredError` gains `detail: str = ""`, a `payload() -> dict[str, object]` (`coded_detail(self.code, self.detail)` when a detail exists, else PR 1's `coded(self.code)`), and an `__init__` that sets the exception text to `detail or str(code)` — `str(error)` carries the file name as well as the 409 payload; PR 1's routers only swap `coded(error.code)` for `error.payload()`.

- [ ] **Step 1: Generate the tiny model once and commit it**

Run (one-off, dev only; `onnx` is not added as a dependency):
```bash
uv run --with onnx --with tokenizers python - <<'EOF'
import numpy as np, onnx
from onnx import TensorProto, helper, numpy_helper
from tokenizers import Tokenizer, models, pre_tokenizers
rng = np.random.default_rng(7)
vocab = ["[PAD]", "[UNK]"] + [f"t{i}" for i in range(30)]
weights = rng.standard_normal((len(vocab), 8)).astype("float32")
# Hidden states [batch, seq, 8]: the graph stops before pooling, so the
# adapter's cls/mean/last is what the tests exercise. The Cast is required:
# attention_mask is INT64 and Mul needs FLOAT. ONNX has no "Normalize" op;
# L2 normalisation is the adapter's when entry.normalize is true.
nodes = [
    helper.make_node("Gather", ["weights", "input_ids"], ["hidden"], axis=0),
    helper.make_node("Cast", ["attention_mask"], ["mask_float"], to=TensorProto.FLOAT),
    helper.make_node("Unsqueeze", ["mask_float", "axes"], ["mask"]),
    helper.make_node("Mul", ["hidden", "mask"], ["hidden_states"]),
]
graph = helper.make_graph(nodes, "tiny-embedder",
    [helper.make_tensor_value_info("input_ids", TensorProto.INT64, ["batch", "seq"]),
     helper.make_tensor_value_info("attention_mask", TensorProto.INT64, ["batch", "seq"])],
    [helper.make_tensor_value_info("hidden_states", TensorProto.FLOAT, ["batch", "seq", 8])],
    [numpy_helper.from_array(weights, "weights"), numpy_helper.from_array(np.array([2], dtype="int64"), "axes")])
model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
onnx.checker.check_model(model)
onnx.save(model, "app/kernel/testing/assets/tiny-embedder/model.onnx")
tok = Tokenizer(models.WordLevel(vocab={w: i for i, w in enumerate(vocab)}, unk_token="[UNK]"))
tok.pre_tokenizer = pre_tokenizers.Whitespace()
tok.save("app/kernel/testing/assets/tiny-embedder/tokenizer.json")
EOF
sha256sum app/kernel/testing/assets/tiny-embedder/model.onnx app/kernel/testing/assets/tiny-embedder/tokenizer.json
stat -c %s app/kernel/testing/assets/tiny-embedder/model.onnx app/kernel/testing/assets/tiny-embedder/tokenizer.json
```
Expected: both files exist; copy the printed sha256 values into `test-catalog.json` (`sha256`, `tokenizer_sha256`) and the two printed sizes into `bytes` and `tokenizer_bytes`.

- [ ] **Step 2: Write the failing tests**

```python
@pytest.fixture(autouse=True)
def clear_sessions():
    onnx_embeddings._SESSIONS.clear()
    yield
    onnx_embeddings._SESSIONS.clear()

async def test_the_tiny_model_embeds_at_eight_dimensions_in_order(provider):
    vectors = await provider.embed(["t1 t2", "t3 t4 t5"], role="passage")
    assert [len(v) for v in vectors] == [8, 8]
    assert all(abs(sum(x * x for x in v) - 1.0) < 1e-5 for v in vectors)   # normalized

async def test_an_empty_text_embeds_as_one_unknown_token(provider):
    empty = (await provider.embed([""], role="passage"))[0]
    unknown = (await provider.embed(["[UNK]"], role="passage"))[0]
    assert empty == unknown and not any(math.isnan(value) for value in empty)

async def test_the_three_pooling_rules_differ_on_one_sequence(entry, tmp_path):
    _install_tiny(entry, tmp_path)
    sequence = ["t1 t2 t3"]
    vectors = {
        pooling: (await OnnxEmbeddingProvider(
            dataclasses.replace(entry, pooling=pooling, normalize=False), tmp_path
        ).embed(sequence))[0]
        for pooling in ("cls", "mean", "last")
    }
    assert len({tuple(vector) for vector in vectors.values()}) == 3

async def test_batches_follow_the_entry_and_keep_the_order(provider):
    vectors = await provider.embed([f"t{i}" for i in range(10)])
    assert len(vectors) == 10 and vectors[3] != vectors[4]

async def test_the_role_prefix_is_applied_once_per_role(entry_with_rules, tmp_path):
    _install_tiny(entry_with_rules, tmp_path)      # same id/sha: only rules replaced
    provider = OnnxEmbeddingProvider(entry_with_rules, tmp_path)
    query = (await provider.embed(["t1"], role="query"))[0]
    passage = (await provider.embed(["t1"], role="passage"))[0]
    double_prefix = (await provider.embed(["q t1"], role="passage"))[0]
    assert query != passage and query == double_prefix

async def test_a_ready_manifest_over_missing_files_is_a_named_problem(entry, tmp_path):
    write_manifest(tmp_path / entry.id, entry)
    provider = OnnxEmbeddingProvider(entry, tmp_path)
    assert any("model.onnx" in problem for problem in provider.configuration_problems())

def test_a_missing_model_file_without_a_manifest_is_a_problem(entry, tmp_path):
    provider = OnnxEmbeddingProvider(entry, tmp_path)      # no manifest, no file
    assert any("model.onnx" in problem for problem in provider.configuration_problems())

def test_a_named_model_without_a_download_refuses_at_start(entry, tmp_path, monkeypatch):
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", entry.id)
    monkeypatch.setenv("NARRE_MODEL_DIR", str(tmp_path))
    with pytest.raises(RuntimeError, match="model.onnx"):
        validate_configuration()

async def test_a_deleted_model_file_is_a_named_request_error(entry, tmp_path):
    provider = OnnxEmbeddingProvider(_install_tiny(entry, tmp_path), tmp_path)
    (tmp_path / entry.id / entry.file).unlink()
    with pytest.raises(NotConfiguredError) as raised:
        await provider.embed(["t1"])
    assert raised.value.code is ErrorCode.EMBEDDING_NOT_CONFIGURED
    assert "model.onnx" in str(raised.value)

async def test_the_model_loads_once_and_lazily(provider):
    assert provider._session is None
    await provider.embed(["t1"])
    assert provider._session is not None

async def test_two_providers_share_one_session(entry, tmp_path):
    first = OnnxEmbeddingProvider(_install_tiny(entry, tmp_path), tmp_path)
    second = OnnxEmbeddingProvider(_install_tiny(entry, tmp_path), tmp_path)
    await first.embed(["t1"])
    await second.embed(["t1"])
    assert first._session is second._session

def test_validate_configuration_does_not_load_the_model(entry, tmp_path, monkeypatch):
    _install_tiny(entry, tmp_path)
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", entry.id)
    monkeypatch.setenv("NARRE_MODEL_DIR", str(tmp_path))
    validate_configuration()
    assert onnx_embeddings._SESSIONS == {}
```

`entry_with_rules` is the test catalog's entry with `role_rules={"query": "q ", "passage": ""}` and no normalization; `write_manifest`, `_install_tiny` and the `provider` fixture are helpers the test module defines — `_install_tiny(entry, tmp_path) -> CatalogEntry` writes `model.onnx`, `tokenizer.json` and the manifest under `<tmp_path>/<entry.id>/` and returns the entry, so `OnnxEmbeddingProvider(entry, tmp_path)` reads the same tree; `provider` is `OnnxEmbeddingProvider(_install_tiny(entry, tmp_path), tmp_path)`. The autouse `clear_sessions` fixture keeps `_SESSIONS` empty around every test, so pytest-randomly's order cannot leak a warm session into the `validate_configuration` assertion. The empty-text rule is the adapter's, not the graph's: a zero-length sequence would pool to the zero vector and L2 normalization would divide by zero, so an empty or whitespace-only text is embedded as one `[UNK]` token — pinned by the test above.

The API witness lives in `app/capabilities/knowledge/tests/test_knowledge.py`, in that file's ASGI pattern (`AsyncClient(transport=ASGITransport(app=app))`, `test_knowledge.py:42`):

```python
async def test_an_upload_with_a_missing_model_file_answers_409_with_the_file_name(monkeypatch, tmp_path):
    catalog = Path(__file__).resolve().parents[3] / "kernel/testing/assets/test-catalog.json"
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(catalog))
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "tiny-embedder-test")
    monkeypatch.setenv("NARRE_MODEL_DIR", str(tmp_path))       # no file, no manifest
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/knowledge/documents",
                                     files={"file": ("Notiz.md", b"Text", "text/plain")})
    assert response.status_code == 409
    assert "model.onnx" in response.json()["detail"]["detail"]
```

That pins the request error: the 409 detail carries the missing file name, not only the code. The kernel's own test in `app/kernel/tests/test_error_codes.py` pins the payload and the exception text:

```python
def test_the_not_configured_payload_carries_its_detail():
    error = NotConfiguredError(ErrorCode.EMBEDDING_NOT_CONFIGURED, detail="model.onnx: missing")
    assert error.payload()["detail"] == "model.onnx: missing"
    assert "model.onnx" in str(error)
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `just test-file app/kernel/tests/test_onnx_embeddings.py app/kernel/tests/test_error_codes.py app/capabilities/knowledge/tests/test_knowledge.py`
Expected: FAIL — no module `onnx` under `app.kernel.embeddings`; `NotConfiguredError` takes no `detail`; the upload answers 409 without the file name.

- [ ] **Step 4: Add the dependencies and implement**

`pyproject.toml` `[project].dependencies` gains `"onnxruntime>=1.32.0"` and `"tokenizers>=0.23.3"`; run `uv lock`. The two are the top-level count: `tokenizers` pulls `huggingface-hub` and its dependencies in the same lock (`uv.lock:2174-2203`), so the image grows by more than two wheels' worth — name that in the PR body. `onnx.py`: tokenizer from `entry.tokenizer_file` with `enable_padding(pad_id=0, pad_token="[PAD]")` and `enable_truncation(max_length=entry.max_tokens)`; **each batch pads to its longest sequence**, never to `max_tokens` (Qwen at 8192 is a memory burn); an empty or whitespace-only text is encoded as one `[UNK]` token; prefix per `role_rules[role]` prepended once; batches of `entry.batch_size`; `onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"])` with `intra_op_num_threads = min(os.cpu_count() or 1, 4)`; pooling `cls` (first token), `mean` (mask-weighted) or `last` (last non-pad token); L2 normalization when `normalize`; the run in `asyncio.to_thread`. The session lives in a module cache `_SESSIONS` keyed `(entry.id, entry.sha256)`, built on the first `embed` under one `asyncio.Lock` and shared by every provider instance — a request-scoped `Depends` must not reload a 300 MB–1.1 GB file. `embed()` checks `configuration_problems()` before touching the cache and raises `NotConfiguredError(ErrorCode.EMBEDDING_NOT_CONFIGURED, detail="; ".join(problems))` (PR 1's routers now call `error.payload()`, so the 409 detail carries the file name), so a file deleted after start is named, never a crash. `configuration_problems()`: the model file missing **whether or not a manifest exists** (a named `onnx` entry without its download is a start refusal — design §5.3's "a provider set without its model"); the tokenizer missing; and, when a manifest exists, its sha256 differing from the entry's. `__init__.py` is Task 6's. Any adapter correction D4 finds (pooling, prefix, cast) is a Task 3 change with its test, reviewed in this task's diff before Task 9 pins the catalog.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `just test-file app/kernel/tests/test_onnx_embeddings.py app/capabilities/knowledge/tests/test_knowledge.py`, `just check`, `uv run python -c "import onnxruntime, tokenizers"`
Expected: PASS. `just check` is the proof for the types: `onnxruntime` is imported under Pyright's `reportMissingTypeStubs` and `_SESSIONS: dict[..., InferenceSession]` must type-check; if the wheel ships no stubs, the one import carries a justified `pyright: ignore[reportMissingTypeStubs]` and the PR says so. The plain import only proves `uv sync --no-dev --frozen` carries both wheels.

- [ ] **Step 6: Commit (after the task review is green)**

Four commits, in this order — dependencies, the kernel's detail (so the adapter's `detail=` and its test are green in their own commit), the adapter, then the routers with the API test:

`build(deps): onnxruntime and tokenizers as runtime dependencies`

```bash
git add app/kernel/errors.py app/kernel/tests/test_error_codes.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(kernel): carry a detail on the not-configured refusal"
```

```bash
git add app/kernel/embeddings/onnx.py app/kernel/testing/assets/ app/kernel/tests/test_onnx_embeddings.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(onnx): run a catalog model in-process over ONNX Runtime"
```

```bash
git add app/capabilities/knowledge/router.py app/capabilities/prompts/router.py app/capabilities/chat/router.py app/capabilities/knowledge/tests/test_knowledge.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "fix(api): name the missing model file in the 409

User-visible: When an embedding model's file is missing or was deleted, the refusal names the file instead of only its code."
```

---

### Task 4: The download — resumable, checked, atomic

**Files:**
- Create: `app/kernel/embeddings/download.py`, `app/kernel/testing/vendor.py` (a `files_vendor`)
- Test: `app/kernel/tests/test_download.py`, `app/kernel/tests/test_files_vendor.py`

**Interfaces:**
- Consumes: Task 2's `CatalogEntry`, `model_dir()`, `entry_state`.
- Produces: `HEADROOM_BYTES = 256 * 1024 * 1024`; `class DownloadRefusedError(Exception)` with `reason: Literal["unknown", "licence", "unpinned", "checksum", "space"]` and a named `message` (the router maps `unknown` → 404, `licence`/`unpinned` → 422; the job maps every reason to a terminal failure); `async def download_entry(entry: CatalogEntry, directory: Path, report: ProgressReport, client: httpx.AsyncClient, *, catalog_version: int, source: str | None = None) -> DownloadResult(entry_id: str, bytes: int, sha256: str)` — `source` defaults to `NARRE_EMBEDDING_MODEL_SOURCE`; `def write_manifest(directory: Path, entry: CatalogEntry, result: DownloadResult, catalog_version: int) -> Path` writing `entry_id`, `sha256`, `bytes`, `tokenizer_sha256`, `tokenizer_bytes`, `source`, `downloaded_at`, `catalog_version`; `files_vendor(directory: Path) -> Generator[FilesVendor]` in `app/kernel/testing/vendor.py` serving the Hub shape `GET /<repo>/resolve/main/<file>` from a directory that mirrors `<repo>/<file>`, with `Content-Length`, `Range` support, `truncate`/`truncate_path` that close a matching response early (`truncate_path=None` means every path), and `requests: list[FileRequest]` where `@dataclass(frozen=True) class FileRequest: path: str; headers: Mapping[str, str]` — the test reads `request.path`/`request.headers` with types (the older vendors keep dicts; this one is new and typed).

- [ ] **Step 1: Write the failing tests**

```python
async def test_a_full_download_verifies_and_lands_readymade(tiny_entry, vendor, tmp_path):
    result = await download_entry(tiny_entry, tmp_path, _noop_report, httpx.AsyncClient(), catalog_version=1, source=vendor.base_url)
    assert entry_state(tiny_entry, tmp_path) == "ready"
    manifest = json.loads((tmp_path / tiny_entry.id / "manifest.json").read_text())
    assert manifest["catalog_version"] == 1
    assert manifest["tokenizer_sha256"] == tiny_entry.tokenizer_sha256
    assert result.sha256 == tiny_entry.sha256

async def test_an_interrupted_download_resumes_and_verifies(tiny_entry, vendor, tmp_path):
    cut = tiny_entry.bytes // 2
    vendor.truncate, vendor.truncate_path = cut, "model.onnx"   # the tokenizer completes
    with pytest.raises(httpx.RemoteProtocolError):
        await download_entry(tiny_entry, tmp_path, _noop_report, httpx.AsyncClient(), catalog_version=1, source=vendor.base_url)
    assert entry_state(tiny_entry, tmp_path) == "partial"
    vendor.truncate, vendor.truncate_path = None, None
    sent = len(vendor.requests)
    result = await download_entry(tiny_entry, tmp_path, _noop_report, httpx.AsyncClient(), catalog_version=1, source=vendor.base_url)
    model_request = next(request for request in vendor.requests[sent:] if request.path.endswith("model.onnx"))
    assert model_request.headers["Range"] == f"bytes={cut}-"
    assert result.sha256 == tiny_entry.sha256 and entry_state(tiny_entry, tmp_path) == "ready"

async def test_a_wrong_checksum_leaves_nothing_behind(tiny_entry, vendor, tmp_path):
    entry = dataclasses.replace(tiny_entry, sha256="0" * 64)
    with pytest.raises(DownloadRefusedError) as raised:
        await download_entry(entry, tmp_path, _noop_report, httpx.AsyncClient(), catalog_version=1, source=vendor.base_url)
    assert raised.value.reason == "checksum" and "sha256" in str(raised.value)
    assert entry_state(entry, tmp_path) == "absent"
    assert not (tmp_path / entry.id).exists() and not list((tmp_path / ".partial").glob("*"))

async def test_an_unpinned_entry_is_refused_before_the_network(tiny_entry, vendor, tmp_path):
    entry = dataclasses.replace(tiny_entry, sha256="", bytes=0)
    vendor.requests.clear()
    with pytest.raises(DownloadRefusedError) as raised:
        await download_entry(entry, tmp_path, _noop_report, httpx.AsyncClient(), catalog_version=1, source=vendor.base_url)
    assert raised.value.reason == "unpinned" and "pinned" in str(raised.value)
    assert vendor.requests == []

async def test_a_full_disk_refuses_before_the_first_byte(tiny_entry, vendor, tmp_path, monkeypatch):
    free = tiny_entry.bytes + HEADROOM_BYTES - 1
    monkeypatch.setattr(shutil, "disk_usage", lambda _: _usage(free=free))
    vendor.requests.clear()
    with pytest.raises(DownloadRefusedError) as raised:
        await download_entry(tiny_entry, tmp_path, _noop_report, httpx.AsyncClient(), catalog_version=1, source=vendor.base_url)
    assert raised.value.reason == "space"
    assert str(free) in str(raised.value) and str(tiny_entry.bytes + HEADROOM_BYTES) in str(raised.value)
    assert vendor.requests == []

async def test_progress_runs_to_hundred_by_bytes(tiny_entry, vendor, tmp_path):
    seen: list[int] = []
    async def report(value: int) -> None: seen.append(value)
    await download_entry(tiny_entry, tmp_path, report, httpx.AsyncClient(), catalog_version=1, source=vendor.base_url)
    assert seen == sorted(seen) and seen[-1] == 100 and seen[0] > 0
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/kernel/tests/test_download.py`
Expected: FAIL — no module `download`, no `files_vendor`.

- [ ] **Step 3: Implement**

`files_vendor`: an `http.server` handler beside the embeddings vendor, bound to `127.0.0.1:0`, serving the Hub shape `/<repo>/resolve/main/<file>` from a directory that mirrors `<repo>/<file>` (the `/resolve/main/` segment is stripped to find the file); `Range: bytes=N-` answers 206 with `Content-Range`; every request is recorded with its path and headers; when `truncate` is set, only a path matching `truncate_path` (or every path when it is `None`) closes after that many bytes. `download.py`: a blank `sha256` or a `bytes` of 0 raises `DownloadRefusedError("entry … is not pinned; NARRE_EMBEDDING_CATALOG names an unpinned row", reason="unpinned")` before the network; `directory.mkdir(parents=True, exist_ok=True)` before the disk check (`model_dir()` need not exist on the first run); the disk refusal names both numbers (`free` and `required`, reason `space`); the tokenizer and the model both download into `<dir>/.partial/<entry_id>.<file>`; a partial is resumed by hashing it first and sending `Range`; the stream updates the hash and reports `max(1, int(100 * done / entry.bytes))`; **both** files' `bytes` and sha256 are compared before either is moved — a mismatch deletes the partials and raises `DownloadRefusedError(..., reason="checksum")`; then `<dir>/<entry_id>/` is created and both files move with `os.replace`, and `manifest.json` is written (`entry_id`, `sha256`, `bytes`, `tokenizer_sha256`, `tokenizer_bytes`, `source`, `downloaded_at`, `catalog_version` from the argument). Every refusal is deterministic and terminal: its `reason` is set, and the job turns it into a terminal failure (Task 5's `JobFailed`), so no retry re-downloads the gigabytes; only a transient network error uses the lane's one retry. The caller owns the `httpx.AsyncClient` and closes it with `async with`; the job does.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/kernel/tests/test_download.py app/kernel/tests/test_files_vendor.py`
Expected: PASS.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/kernel/embeddings/download.py app/kernel/testing/vendor.py app/kernel/tests/test_download.py app/kernel/tests/test_files_vendor.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(embeddings): download a catalog model resumably, checked and atomic"
```

---

### Task 5: The download job and the two catalog endpoints

**Files:**
- Create: `app/capabilities/settings/jobs.py`, `app/capabilities/settings/catalog_service.py`
- Modify: `app/capabilities/settings/router.py` (two routes), `app/capabilities/settings/schemas.py` (`CatalogEntryRead`, `DownloadRequest`, `DownloadAccepted`), `app/kernel/jobs/models.py` (`JobLaneBusyError` and `enqueue_once`), `app/kernel/jobs/worker.py` (`JobFailed`), `app/kernel/jobs/__init__.py` (export the new names), `app/capabilities/knowledge/service.py:87` and `app/capabilities/knowledge/router.py:37` (import the kernel error)
- Test: `app/capabilities/settings/tests/test_embedding_catalog.py`, `app/kernel/tests/test_jobs.py` (the lane concurrency case and the terminal failure)

**Interfaces:**
- Consumes: Task 2's catalog functions; Task 4's `download_entry`, `DownloadRefusedError`; the kernel's `lock_enqueue_lane` and `active_job`.
- Produces: `JobLaneBusyError(job)` and `async def enqueue_once(session, user_id, kind, payload, *, lane: str, subjects: Mapping[str, str]) -> Job` in `app/kernel/jobs/models.py` — under `lock_enqueue_lane`, look, then either commit and raise `JobLaneBusyError` or enqueue and commit; the move generalises the class's docstring and message from "the novel's lane" to "this lane" (the settings download inherits the shape; knowledge's tests assert the code, not the prose). Knowledge's private `_enqueue_once` keeps its adoption rule and imports the kernel error. `class JobFailed(Exception)` in `app/kernel/jobs/worker.py`: the worker catches it before its generic `except Exception` (`worker.py:157-167`) and writes `FAILED` with the message and `retry_count = job.retry_count + 1`, no second attempt — deterministic failures end, transient ones still use the lane's one retry. `CatalogService(session, user_id)` with `async list_entries() -> Sequence[CatalogEntryState]` (`state` is `unavailable` when `sha256` or `bytes` is empty, else `entry_state(...)`) and `async enqueue_download(entry_id: str, accept_license: bool) -> Job` (unknown → `DownloadRefusedError(reason="unknown")`; licence not accepted → `reason="licence"`; unpinned → `reason="unpinned"`; active → `JobLaneBusyError` from `enqueue_once(..., lane=f"embedding-download:{user_id}:{entry_id}", subjects={"entry_id": entry_id})`); `app/capabilities/settings/jobs.py`: `async def download_model(session: AsyncSession, job: Job, report: ProgressReport) -> dict[str, object]` — it catches `DownloadRefusedError` and raises `JobFailed(str(refusal))` (a transient `httpx` error propagates as before) — and `handlers = {"embedding-download": download_model}`; `GET /api/settings/embedding-catalog` → `list[CatalogEntryRead]` (`id`, `dimensions`, `bytes`, `languages`, `license_id`, `license_requires_acceptance`, `batch_size`, `state`, `downloaded_bytes`); `POST /api/settings/embedding-catalog/{entry_id}/download` → 202 `DownloadAccepted(job_id)`.

- [ ] **Step 1: Write the failing tests**

```python
async def test_the_catalog_lists_the_shipped_entries(client):
    shipped = [entry.id for entry in load_catalog().entries]
    entries = (await client.get("/api/settings/embedding-catalog")).json()
    assert [e["id"] for e in entries] == shipped

async def test_a_pinned_entry_reads_absent_before_its_download(client, test_catalog):
    assert (await client.get("/api/settings/embedding-catalog")).json()[0]["state"] == "absent"

async def test_an_unknown_entry_answers_404(client):
    assert (await client.post("/api/settings/embedding-catalog/nope/download", json={})).status_code == 404

async def test_a_licence_that_needs_acceptance_is_refused_without_it(client, licence_catalog):
    response = await client.post("/api/settings/embedding-catalog/gated-test/download", json={"accept_license": False})
    assert response.status_code == 422 and "licence" in response.text

async def test_an_unpinned_entry_is_listed_unavailable_and_refused(client, unpinned_catalog):
    assert (await client.get("/api/settings/embedding-catalog")).json()[0]["state"] == "unavailable"
    response = await client.post("/api/settings/embedding-catalog/unpinned-test/download", json={"accept_license": True})
    assert response.status_code == 422 and "NARRE_EMBEDDING_CATALOG" in response.text

async def test_a_download_runs_to_done_with_progress(test_catalog, vendor, tmp_model_dir, client):
    response = await client.post("/api/settings/embedding-catalog/tiny-embedder-test/download", json={"accept_license": True})
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    await Worker(Session, handlers).run_once()
    job = (await client.get(f"/api/jobs/{job_id}")).json()
    assert (job["status"], job["progress"], job["error"]) == ("done", 100, None)
    entries = (await client.get("/api/settings/embedding-catalog")).json()
    assert entries[0]["state"] == "ready"

async def test_a_second_download_of_the_same_entry_is_busy(client, test_catalog, queued_download):
    response = await client.post("/api/settings/embedding-catalog/tiny-embedder-test/download", json={"accept_license": True})
    assert response.status_code == 409 and "job-lane-busy" in response.text
```

`test_catalog`, `vendor`, `tmp_model_dir` are fixtures that set `NARRE_EMBEDDING_CATALOG`, `NARRE_EMBEDDING_MODEL_SOURCE` and `NARRE_MODEL_DIR` per test; the catalog is read per call, so a per-test environment is honoured. `licence_catalog` is a temp catalog with one pinned entry `gated-test` whose `license_requires_acceptance` is true. `unpinned_catalog` points `NARRE_EMBEDDING_CATALOG` at a temp file with one entry whose `sha256` and `bytes` are empty. `queued_download` enqueues one `embedding-download` row for the test entry through `enqueue` before the request, so the lane is busy. There is no suite-wide `client` or `worker` fixture here: each file defines its own `client` (`app/capabilities/settings/tests/test_providers.py:57` is the pattern), and a job is run with `Worker(Session, handlers).run_once()` (`app/kernel/tests/test_jobs.py:156-177`), not with a `run_until_done` helper. The concurrency case goes into `app/kernel/tests/test_jobs.py`:

```python
async def test_the_lane_lock_admits_one_of_two_concurrent_enqueues(a_user: None) -> None:
    async def attempt() -> object:
        async with Session() as session:
            return await enqueue_once(session, OWNER, "embedding-download",
                                      {"entry_id": "x"}, lane="l", subjects={"entry_id": "x"})
    results = await asyncio.gather(attempt(), attempt(), return_exceptions=True)
    assert sum(isinstance(result, Job) for result in results) == 1
    assert sum(isinstance(result, JobLaneBusyError) for result in results) == 1

async def test_a_job_failed_exception_is_not_retried(a_user: None) -> None:
    async def refusing(session, job, report):
        raise JobFailed("the disk is full")
    job = await _enqueue("embedding-download", {"entry_id": "x"})
    assert await Worker(Session, {"embedding-download": refusing}).run_once() is True
    assert (await _job(job.id)).status == FAILED
    assert (await _job(job.id)).retry_count == 1
    assert await Worker(Session, {"embedding-download": refusing}).run_once() is False
    assert (await _job(job.id)).retry_count == 1
```

The fixtures are the file's own `a_user` and `OWNER`/`Session` (`app/kernel/tests/test_jobs.py:37-52`), the pattern `_enqueue` uses; there is no `session_factory`/`user_id` fixture in that module.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/capabilities/settings/tests/test_embedding_catalog.py`
Expected: FAIL — 404 on both routes.

- [ ] **Step 3: Implement**

`catalog_service.py`: the service above; the refusal order is licence → pinned → lane, so the named condition a caller can fix comes first. `enqueue_download` enqueues with payload `{"entry_id": entry.id}` through `enqueue_once(session, user_id, "embedding-download", payload, lane=..., subjects={"entry_id": entry.id})`. `jobs.py`: the handler reads the entry id, opens `async with httpx.AsyncClient(follow_redirects=True) as client:`, calls `download_entry(entry, model_dir(), report, client, catalog_version=catalog.version, source=environ.get("NARRE_EMBEDDING_MODEL_SOURCE") or None)`, returns `{"entry_id", "bytes", "sha256"}`; a `DownloadRefusedError` becomes `JobFailed(str(refusal))` so a checksum or disk refusal ends `FAILED` without a second gigabyte, while a transient network error propagates and uses the lane's one retry. Router: the two routes map `reason`: `unknown` → 404, `licence`/`unpinned` → 422 with the error's message (no new wire code), `running job` → 409 `job-lane-busy` through the existing coded mapping. `just generate` after the schemas.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/capabilities/settings/tests/test_embedding_catalog.py`, `just generate`, `just check-generated`
Expected: PASS; the generated client knows both routes.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/capabilities/settings/ app/capabilities/knowledge/ app/kernel/jobs/ app/kernel/tests/test_jobs.py app/generated/ web/lib/api/
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(settings): download an embedding model from the catalog

User-visible: The settings API lists the shipped embedding models with size, dimensions and licence and downloads a chosen one as a job with progress."
```

---

### Task 6: The environment serves the onnx entry, and nothing else does

**Files:**
- Modify: `app/kernel/embeddings/__init__.py:25-57` (the `onnx` entry and `_from_catalog`)
- Test: `app/kernel/tests/test_onnx_embeddings.py` (the env cases), `app/kernel/tests/test_configuration.py`

**Interfaces:**
- Consumes: Task 3's `OnnxEmbeddingProvider`.
- Produces: `EMBEDDING_PROVIDERS["onnx"] = _from_catalog`, where `_from_catalog()` reads `NARRE_EMBEDDING_MODEL`, raises `RuntimeError("NARRE_EMBEDDING_MODEL must name a catalog entry; known: …")` when it is empty or unknown, else `OnnxEmbeddingProvider(entry, model_dir())`. `get_embedding_provider()` keeps PR 1's shape: a complete env entry or `None` — **no catalog tier**. A download alone serves nothing and the 409 stands (owner decision of 2026-12-02); PR 2b's active profile is the first thing that changes this.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_downloaded_entry_alone_serves_nothing(monkeypatch, tmp_model_dir, tiny_installed):
    monkeypatch.delenv("NARRE_EMBEDDING_PROVIDER", raising=False)
    monkeypatch.delenv("NARRE_EMBEDDING_MODEL", raising=False)
    assert get_embedding_provider() is None

def test_the_env_entry_onnx_serves_the_named_catalog_entry(monkeypatch, tmp_model_dir, tiny_installed):
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "tiny-embedder-test")
    provider = get_embedding_provider()
    assert isinstance(provider, OnnxEmbeddingProvider) and provider.describe() == "onnx model=tiny-embedder-test"

def test_onnx_without_a_model_name_refuses_by_name(monkeypatch, tmp_model_dir):
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.delenv("NARRE_EMBEDDING_MODEL", raising=False)
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_MODEL"):
        get_embedding_provider()

def test_the_env_entry_wins_over_a_downloaded_entry(monkeypatch, tmp_model_dir, tiny_installed, embeddings_vendor):
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_EMBEDDING_BASE_URL", embeddings_vendor.base_url)
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "vendor")
    provider = get_embedding_provider()
    assert isinstance(provider, OpenAICompatibleEmbeddingProvider)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/kernel/tests/test_onnx_embeddings.py -k env`
Expected: FAIL — `NARRE_EMBEDDING_PROVIDER=onnx` is unknown to the map.

- [ ] **Step 3: Implement**

`__init__.py`: the map entry and `_from_catalog()` as above. `get_embedding_provider()` is not otherwise touched: a downloaded entry is invisible to it until the environment names it, and `validate_configuration()` still logs `embedding=none` for no provider (PR 1). The design needs no edit here: its §5.4 already says active profile → complete env → nothing; only the former plan carried a catalog tier, and it is gone.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/kernel/tests/test_onnx_embeddings.py app/kernel/tests/test_configuration.py`, `just test`
Expected: PASS, and every suite still green (the suites set `NARRE_EMBEDDING_PROVIDER=fake`, so the env tier still serves).

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/kernel/embeddings/__init__.py app/kernel/tests/test_onnx_embeddings.py
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(embeddings): serve the onnx entry when the environment names it"
```

---

### Task 7: The bench measures the onnx path with a cross-check

**Files:**
- Modify: `scripts/embedding_eval/__main__.py:33, 85-99, 193-280, 285-365, 441-448` (the record, `run_bench` from its `def` at `:193`, the reader, the report columns and row, `build_provider`)
- Modify: `docs/superpowers/specs/2026-12-01-embedding-eval-bench-design.md:172-184` (the edges paragraph)
- Test: `scripts/tests/test_embedding_eval.py`

**Interfaces:**
- Consumes: Task 6's `onnx` env entry (the bench needs no branch: `build_provider()` already returns `get_embedding_provider()`, so `NARRE_EMBEDDING_PROVIDER=onnx` + `NARRE_EMBEDDING_MODEL` is the whole edge).
- Produces: `run --cross-check-base-url URL --cross-check-model NAME [--cross-check-api-key-env NAME]` → the run record's `embedding` gains, additively, `cross_check: {"reference_provider": "openai-compatible", "reference_model": str, "mean_cosine_passages": float, "mean_cosine_queries": float, "min_cosine_passages": float, "min_cosine_queries": float}`, and `provider_batch_size: int | None` (the provider's effective batch: `getattr(provider, "batch_size", None)`) and `catalog_id: str | None` (`NARRE_EMBEDDING_MODEL` when the provider is the `onnx` entry). `--batch-size` stays the bench loop's slice and never stands in for the model's batch. `SCHEMA` stays 1: the fields are additive, `_as_record` reads schema-1 records with or without them, `_row` renders `-` when a cross-check is absent, and the 11 existing records stay in `RESULTS.md` (`scripts/tests/test_embedding_eval.py:192` keeps pinning `schema == 1`).

- [ ] **Step 1: Write the failing tests**

```python
def test_the_cross_check_field_reaches_the_record(tiny_run, reference_vendor):
    record = tiny_run(cross_check_base_url=reference_vendor.base_url, cross_check_model="vendor")
    assert set(record["embedding"]["cross_check"]) == {
        "reference_provider", "reference_model", "mean_cosine_passages",
        "mean_cosine_queries", "min_cosine_passages", "min_cosine_queries",
    }
    assert 0.0 <= record["embedding"]["cross_check"]["mean_cosine_passages"] <= 1.0

def test_the_onnx_entries_batch_size_reaches_the_record(tiny_onnx_run):
    record = tiny_onnx_run()                       # NARRE_EMBEDDING_PROVIDER=onnx, the test entry
    assert record["embedding"]["provider_batch_size"] == 4
    assert record["embedding"]["catalog_id"] == "tiny-embedder-test"

def test_an_old_record_without_a_cross_check_still_reports(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "old.json").write_text(json.dumps(OLD_SCHEMA_1_RECORD))
    target = write_report(runs)          # writes RESULTS.md beside the runs directory
    assert target.exists()
    assert any("cosine" in column.lower() for column in REPORT_COLUMNS)

def test_a_reference_that_fails_fails_the_run(tiny_run, dead_vendor):
    with pytest.raises(RuntimeError, match="cross-check"):
        tiny_run(cross_check_base_url=dead_vendor.base_url, cross_check_model="vendor")
```

`tiny_onnx_run` is the file's `tiny_run` helper with `NARRE_EMBEDDING_PROVIDER=onnx` and the test entry installed in a temp model dir, so the record it writes is the one D4 reads.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file scripts/tests/test_embedding_eval.py`
Expected: FAIL — no `cross_check` key, no column.

- [ ] **Step 3: Implement**

The bench embeds every chunk and every query a second time through the reference provider (built from the three arguments over `OpenAICompatibleEmbeddingProvider`), computes the cosine per pair with `numpy`, and writes the block with the two minima. When the cross-check flags are given, a reference failure fails the run with exit 2 naming the reference — a silent absence would leave D4's rule without a minimum to gate; a run without the flags carries no block at all. The record also carries `provider_batch_size` and `catalog_id` from the provider, so D4's evidence names the batch the adapter actually used, not the loop's slice. `_as_record` accepts the new fields optionally (still schema 1), `REPORT_COLUMNS` and `_row` gain the two cross-check minima (`-` for records without them), and `write_report` is unchanged otherwise. The design doc's edges paragraph names the `onnx` entry (the app's own adapter, no bench shim) and the cross-check.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file scripts/tests/test_embedding_eval.py`, `just check`
Expected: PASS.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add scripts/embedding_eval/ scripts/tests/test_embedding_eval.py docs/superpowers/specs/2026-12-01-embedding-eval-bench-design.md
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(tooling): the bench measures the onnx path with a cross-check against a reference"
```

---

### Task 8: The E2E leg — download, then search through the real UI

**Files:**
- Create: `app/capabilities/settings/e2e/test_embedding_catalog_e2e.py`; Modify: `app/capabilities/settings/e2e/conftest.py` (the `catalog_stack` fixture; a `conftest_catalog.py` would not be collected)
- Test: the new file

**Interfaces:**
- Consumes: Task 5's endpoints, Task 4's `files_vendor`, Task 6's env entry, `Stack.stop_api()`/`start_api()` (`app/kernel/testing/stack.py:452-467`).
- Produces: the `catalog_stack` fixture in `app/capabilities/settings/e2e/conftest.py` using a **distinct capability key** `"settings-catalog"` so it never reuses the settings stack and its inherited environment (`acquire_stack` caches per key and ignores `env` on reuse, `app/kernel/testing/stack.py:653-678`). It starts with **no embedding provider** — `NARRE_EMBEDDING_PROVIDER=""`, no `NARRE_EMBEDDING_MODEL` — plus `NARRE_EMBEDDING_CATALOG=<test catalog>`, `NARRE_EMBEDDING_MODEL_SOURCE=<files vendor>`, `NARRE_MODEL_DIR=<stable per-run path>` (emptied and recreated by the fixture), `seed_user=True`. PR 1's start refuses a named `onnx` without its file, so the instance must start provider-less; the test downloads first, then restarts the API with `onnx` + the test entry. The restart is the **lead's decision of 2026-12-03**; owner decision O1 of 2026-12-02 stands separately — the 409 remains, and the E2E names the model only after the download. The files vendor is a session fixture and is torn down with the process.

- [ ] **Step 1: Write the failing test**

```python
def test_a_downloaded_model_embeds_a_source_through_the_ui(catalog_stack, page, tmp_path):
    novel_id = create_novel("Die Mühle")           # the settings E2E conftest helper
    with _client() as client:
        entries = client.get("/api/settings/embedding-catalog").json()
        assert entries[0]["state"] == "absent"
        job_id = client.post("/api/settings/embedding-catalog/tiny-embedder-test/download", json={"accept_license": True}).json()["job_id"]
        job = wait_for_job(client, job_id)          # app/kernel/testing/jobs.py:26
        assert job["status"] == "done" and job["progress"] == 100
        assert client.get("/api/settings/embedding-catalog").json()[0]["state"] == "ready"
        # A download alone serves nothing: PR 1's 409 stands until the env names the model.
        refusal = client.post("/api/knowledge/documents",
                              files={"file": ("Notiz.md", b"Die Muehle am Fluss.", "text/plain")})
        assert refusal.status_code == 409
        assert refusal.json()["detail"]["code"] == "embedding-not-configured"
    catalog_stack.stop_api()
    catalog_stack.environment["NARRE_EMBEDDING_PROVIDER"] = "onnx"
    catalog_stack.environment["NARRE_EMBEDDING_MODEL"] = "tiny-embedder-test"
    catalog_stack.start_api()
    note = tmp_path / "Notiz.md"
    note.write_text("Die Mühle am Fluss gehört der Familie Brandt.", encoding="utf-8")
    page.goto(f"/knowledge/{novel_id}/sources")
    page.get_by_test_id("sources-file-input").set_input_files(str(note))
    expect(page.get_by_test_id("sources-document")).to_contain_text("Notiz.md")
    page.get_by_test_id("sources-search").fill("Mühle")
    page.get_by_test_id("sources-search-button").click()
    expect(page.get_by_test_id("sources-hit")).to_contain_text("Mühle")
```

The successful hit is the width proof: the document and the query are both embedded by the `onnx` entry at 8 dimensions, while the fake is 384 (`app/kernel/embeddings/fake.py:13`) and `PassageRepository.search` raises `EmbeddingMismatchError` on a width difference (`app/kernel/retrieval.py:60-68`). `DocumentRead` carries no `embedding_width` (`app/capabilities/knowledge/schemas.py:10-33`), so the API cannot show it. The restart is the existing pattern (`app/capabilities/writing/e2e/test_continuation_e2e.py:499-511`); `Stack.start_api()` respawns from `stack.environment`, which the test mutates first.

- [ ] **Step 2: Run the test to verify it fails**

Run: `just test-e2e-file app/capabilities/settings/e2e/test_embedding_catalog_e2e.py`
Expected: FAIL before Task 5's routes exist; after them, the pre-restart download is green but the post-restart upload/search fails while the API still runs provider-less.

- [ ] **Step 3: Implement the fixture and run the leg green**

The fixture as in Interfaces; it starts provider-less and leaves the restart and the env mutation to the test. The model directory is emptied and recreated in the fixture, so `absent` at the start is guaranteed and no `ready` leaks between runs.

- [ ] **Step 4: Run the leg to verify it passes**

Run: `just test-e2e-file app/capabilities/settings/e2e/test_embedding_catalog_e2e.py`, then the settings suite: `just test-e2e settings`
Expected: PASS.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/capabilities/settings/e2e/
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "test(settings): prove the catalog download and the in-process embedding end to end"
```

---

### Task 9: D4 — the candidates, the measurement and the pins

**Files:**
- Create: `scripts/embedding_eval/catalog-candidates.json` (the candidate variants and their pins)
- Modify: `app/kernel/embeddings/catalog.json` (`catalog_version`, order, sha256, tokenizer_sha256, bytes, batch_size, file names of the two community repos)
- Modify: `docs/superpowers/reports/embedding-eval/RESULTS.md` via `just embed-eval report` (generated — never edited by hand)
- Modify: the moved design `docs/superpowers/specs/2026-12-02-real-ai-without-fakes-design.md` with two dated lines: §6's "Compose and Unraid: the model volume" moves from PR 2b to PR 2a (owner decision of 2026-12-02), and §5.7's table loses a row when a model falls out
- Modify: `docs/user/install.md` only if D4 drops a model whose name the batching PR's embedding block carries
- Test: `app/kernel/tests/test_catalog.py` (the pinned-entry test)

**Interfaces:**
- Consumes: Tasks 3, 6 and 7.
- Produces: the pinned catalog; the candidates file the measurement used; the D4 records under `docs/superpowers/reports/embedding-eval/runs/`.

- [ ] **Step 0: Write the candidates catalog and download it through the app's own job**

Before any measurement, write `scripts/embedding_eval/catalog-candidates.json` in Task 2's shape: one entry per model variant — `granite-embedding-278m` fp32 (`ibm-granite/granite-embedding-278m-multilingual`) and its community int8 variant, `embeddinggemma-300m` fp32 and int8, `qwen3-embedding-0.6b` fp32 and int8. Every candidate carries `repo`, `file`, `tokenizer_file`, `sha256`, `bytes`, `tokenizer_sha256` and `tokenizer_bytes`, all read **before** any download: `GET /api/models/<repo>/tree/main` names each file's `lfs.oid` and `size` — model and tokenizer alike; a small tokenizer file without `lfs.oid` is fetched once and hashed locally; `HEAD /<repo>/resolve/main/<file>` returns `X-Linked-Etag` (the sha256) and `Content-Length` as the cross-check (ungated only; a gated variant is not a candidate). The tokenizer pin cannot come from the manifest: `download_entry` verifies both files before it moves anything, so the manifest is written too late. Then start the app with `NARRE_EMBEDDING_CATALOG=<that file>` and `NARRE_MODEL_DIR=<bench dir>` and download each candidate through `POST /api/settings/embedding-catalog/<id>/download` with body `{"accept_license": true}` + `wait_for_job` — the same job the user runs, so the checksum and the disk check are proven on the real files. The owner's machine has little disk: int8 candidates download and are measured first, each Ollama reference model is removed after its run, and one candidate's directory is deleted before the next when space is tight.

- [ ] **Step 1: Hand the adapter to the bench**

The Techstack lead's bench session runs, on this PR's branch, for each candidate: `NARRE_MODEL_DIR=<bench dir> NARRE_EMBEDDING_CATALOG=<candidates> NARRE_EMBEDDING_PROVIDER=onnx NARRE_EMBEDDING_MODEL=<candidate id> just embed-eval run --corpus scripts/embedding_eval/corpus/cases-v2.json --cross-check-base-url http://127.0.0.1:11434/v1 --cross-check-model <ollama tag> --note "D4 in-process"`. `NARRE_MODEL_DIR` is the same directory Step 0 downloaded into — without it `model_dir()` falls back to `~/.cache/narrare/models` and finds nothing. The handoff names the candidate ids, the cross-check flags and the disk note; the run records come back to the build session. The batch size is part of the candidate, not the bench loop: the adapter slices by `entry.batch_size`, so the winner is measured three times under ids `<id>-b4`, `<id>-b8`, `<id>-b16` (same repo and file, different `batch_size`); each record carries the provider's effective `provider_batch_size` and its `catalog_id`, so D4 reads the batch the adapter used, while `--batch-size` only slices the bench's own loop and is left at its default.

- [ ] **Step 2: Read the records and decide the variants**

Rule, fixed before the runs and repeated in the report (owner decision of 2026-12-02): a file is accepted when **both** `min_cosine_passages` and `min_cosine_queries` against its Ollama reference are ≥ 0.98; among accepted files for a model the smallest wins; a model with no accepted file leaves the catalog (then two instead of three — the PR title, the design's §5.7 table and the user docs say two in the same change). `batch_size` per entry is the fastest of the 4/8/16 runs, read from each record's `provider_batch_size` and `catalog_id`, never from the CLI loop value. The preselection goes to the accepted model with the highest R@5 on corpus v2; on a tie Granite stays preselected. The preselection is the catalog order: Task 9 puts that entry first, so 2b's screen preselects the first row without a second field, and Task 2's order test follows. A correction the measurement forces in the adapter (pooling, prefix, cast) lands in Task 3 with its test before the pins, not as an unnamed afterthought.

- [ ] **Step 3: Pin and write the failing test first**

```python
@pytest.mark.parametrize("entry", load_catalog().entries, ids=lambda e: e.id)
def test_every_entry_is_pinned(entry):
    assert re.fullmatch(r"[0-9a-f]{64}", entry.sha256), entry.id
    assert re.fullmatch(r"[0-9a-f]{64}", entry.tokenizer_sha256), entry.id
    assert entry.bytes > 0 and entry.tokenizer_bytes > 0 and entry.batch_size >= 1, entry.id
```

Run `just test-file app/kernel/tests/test_catalog.py` → FAIL on the provisional rows. Then enter, per entry, the `sha256`/`bytes` and the `tokenizer_sha256`/`tokenizer_bytes` the app job's manifest recorded, the measured `batch_size`, the exact file names of the two `onnx-community` repos, and put the preselected entry first. Bump `catalog_version` to 2 and Task 2's `version == 1` assertion with it. If a model falls out, its entry leaves the catalog and Task 2's list test, the Goal line and the PR title say two in the same change. Run again → PASS.

- [ ] **Step 4: Record and commit (after the task review is green)**

Run `just embed-eval report` — `RESULTS.md` is generated ("DO NOT EDIT") and gains the in-process rows with both cross-check minima and the effective batch; the candidate file and the run records are committed beside it. The design gets its two dated lines in this change: §6's "Compose and Unraid: the model volume" now belongs to PR 2a (owner decision of 2026-12-02), and §5.7's table loses a row if a model fell out; `docs/user/install.md` changes only if the batching PR's embedding block names the dropped model. The INDEX has no bench row today (grep `docs/features/INDEX.md`), so no row is invented for this PR. Commit:

```bash
git add app/kernel/embeddings/catalog.json scripts/embedding_eval/catalog-candidates.json app/kernel/tests/test_catalog.py docs/superpowers/reports/embedding-eval/ docs/superpowers/specs/2026-12-02-real-ai-without-fakes-design.md docs/user/install.md
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(embeddings): pin the catalog from the in-process measurement"
```

---

### Whole-branch review and the gate

- [ ] One reviewer reads the whole diff against `main`: no token ever sent; every catalog entry is pinned (three, or two if D4 dropped one) and no gated repository is named; the download is a job behind the lane lock; nothing in the request path writes beyond its transaction; `onnx.py` never downloads; the role reaches the model once; one ONNX session per model file is shared across requests; a named model without its file refuses at start and names it in the request's 409; `app/kernel/testing` is outside the image.
- [ ] `just verify` for the affected scope (`settings`, `knowledge`, `chat`, `kernel`), then `just verify all`; the E2E leg of Task 8 green; `just check-generated` clean in CI.
- [ ] The PR title is a plain sentence: "A downloaded embedding model runs in-process; the catalog names three" — "names two" when D4 dropped a model. The body names the spec, the plan, the owner decisions of 2026-12-02 (the env tier only, no catalog tier; the documented operator overrides; the model volume in 2a; both cross-check minima and R@5; the test assets out of the image), D3 and D4, the measurement records, and the handoff to PR 2b: Task 6's `onnx` env entry is superseded by the active profile row.
