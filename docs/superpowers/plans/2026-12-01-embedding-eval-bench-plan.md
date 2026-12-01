# Embedding Eval Bench Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A two-command developer tool that measures embedding retrieval quality under Narrare's real retrieval shape, stores one dated JSON per run and generates a Markdown dashboard so months of runs stay comparable.

**Architecture:** A package under `scripts/embedding_eval/` that reuses the app's own `chunk_text` and `get_embedding_provider`, computes cosine ranking in plain Python, and writes versioned run records. A pure renderer turns the records into `RESULTS.md`. No database, no server, no new dependency.

**Tech Stack:** Python 3.14, standard library only (`argparse`, `json`, `hashlib`, `math`, `statistics`), pytest, `just`.

**Spec:** `docs/superpowers/specs/2026-12-01-embedding-eval-bench-design.md`

## Global Constraints

- Python 3.14. Standard library only — no numpy, no new entry in `pyproject.toml`.
- Code, docstrings, test names and documentation in English (`CONSTRAINTS.md:23`).
- Ruff (`line-length = 100`) and pyright strict both cover `scripts/`; `just check` must stay green after every task.
- No CI job, no `verify` membership, no E2E, no `check-generated` entry. The `just` recipe is advisory.
- Tests live in `scripts/tests/test_embedding_eval.py`; that path is already inside `just test` and coverage scope.
- Run data lives in `docs/superpowers/reports/embedding-eval/runs/`; `RESULTS.md` beside it is generated and carries a do-not-edit header.
- Do not change anything under `app/`. The bench imports from it, never the reverse.
- Commit with `chore(tooling): …` (hidden type, no `User-visible:` line) and add the trailer `Assisted-by: OpenCode (<model>)` via `git commit --trailer`.
- Verification for every task: `just test-file scripts/tests/test_embedding_eval.py` then `just check`.

## Review Focus

- **A provider returns fewer vectors than texts, or a different width.** A record written from a partial response poisons every later comparison; the run must fail and write nothing.
- **A model id is not filename-safe** (`openai/text-embedding-3-small`, `BAAI/bge-m3`). A slash in the run filename is a path-traversal bug.
- **German and French text with accents and typographic quotes.** The corpus must survive JSON round-trip byte-identically and the fingerprint must be stable across two loads.
- **An expected scene that never reaches the top N.** It must count as a miss (`rank: null`), not crash the mean and not disappear from `per_query`.
- **A scene that splits into two or more chunks.** Every chunk keeps its own slot, because the app's `.limit(5)` does not deduplicate: two good chunks of one scene can push another scene out of the cut, and the bench must count that miss.

## Bootstrap

- [ ] **Move the design and this plan into the repository, never copy them.** Move `~/.opencode/plan/2026-12-01-embedding-eval-bench-design.md` to `docs/superpowers/specs/` and this file to `docs/superpowers/plans/`.
- [ ] **Commit both alone:**

```bash
git add docs/superpowers/specs/2026-12-01-embedding-eval-bench-design.md docs/superpowers/plans/2026-12-01-embedding-eval-bench-plan.md
git commit -m "chore(docs): record the embedding eval bench design and plan" --trailer "Assisted-by: OpenCode (<model>)"
```

---

### Task 1: Metrics

**Files:**
- Create: `scripts/embedding_eval/__init__.py` (empty)
- Create: `scripts/embedding_eval/metrics.py`
- Test: `scripts/tests/test_embedding_eval.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `cosine(a: Sequence[float], b: Sequence[float]) -> float`, `rank_chunks(query: Sequence[float], chunks: Sequence[tuple[str, Sequence[float]]]) -> list[str]`, `recall_at(ranks: Sequence[int | None], k: int) -> float`, `mrr_at(ranks: Sequence[int | None], k: int) -> float`.

- [ ] **Step 1: Write the failing tests**

```python
import pytest

from scripts.embedding_eval.metrics import cosine, mrr_at, rank_chunks, recall_at


def test_cosine_is_one_for_identical_vectors() -> None:
    assert cosine([1.0, 2.0], [1.0, 2.0]) == pytest.approx(1.0)


def test_cosine_is_zero_for_orthogonal_vectors() -> None:
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_cosine_is_zero_for_a_zero_vector() -> None:
    assert cosine([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_rank_chunks_keeps_every_chunk_in_its_own_slot() -> None:
    chunks = [("s1", [1.0, 0.0]), ("s1", [1.0, 0.0]), ("s2", [0.9, 0.1])]
    assert rank_chunks([1.0, 0.0], chunks) == ["s1", "s1", "s2"]


def test_rank_chunks_orders_by_chunk_score() -> None:
    chunks = [("s1", [0.0, 1.0]), ("s2", [1.0, 0.0])]
    assert rank_chunks([1.0, 0.0], chunks) == ["s2", "s1"]


def test_rank_chunks_breaks_a_tie_by_scene_id() -> None:
    chunks = [("s2", [1.0, 0.0]), ("s1", [1.0, 0.0])]
    assert rank_chunks([1.0, 0.0], chunks) == ["s1", "s2"]


def test_recall_at_counts_ranks_within_k() -> None:
    assert recall_at([1, None, 3], 5) == pytest.approx(2 / 3)
    assert recall_at([1, 3], 1) == pytest.approx(0.5)


def test_mrr_at_averages_reciprocal_ranks() -> None:
    assert mrr_at([1, None, 3], 5) == pytest.approx((1.0 + 0.0 + 1 / 3) / 3)


def test_mrr_at_is_zero_without_ranks() -> None:
    assert mrr_at([], 5) == 0.0
```

- [ ] **Step 2: Run to verify it fails**

Run: `just test-file scripts/tests/test_embedding_eval.py`
Expected: collection error, `ModuleNotFoundError: No module named 'scripts.embedding_eval'`.

- [ ] **Step 3: Implement `scripts/embedding_eval/metrics.py`**

Rules the tests do not determine: `cosine` returns `0.0` when either norm is zero (no `nan`); `rank_chunks` scores every chunk, keeps one entry per chunk, and sorts by `(-similarity, scene_id)` so equal scores are deterministic — the app cuts chunks, not distinct scenes, so it must not fold a scene's chunks together; `recall_at` and `mrr_at` return `0.0` for an empty sequence.

- [ ] **Step 4: Run to verify it passes**

Run: `just test-file scripts/tests/test_embedding_eval.py`
Expected: 8 passed.

- [ ] **Step 5: Verify and commit**

Run: `just check` — expected: green.

```bash
git add scripts/embedding_eval/__init__.py scripts/embedding_eval/metrics.py scripts/tests/test_embedding_eval.py
git commit -m "chore(tooling): add embedding bench metrics" --trailer "Assisted-by: OpenCode (<model>)"
```

---

### Task 2: Corpus loader and fingerprint

**Files:**
- Create: `scripts/embedding_eval/corpus.py`
- Test: `scripts/tests/test_embedding_eval.py` (append)

**Interfaces:**
- Consumes: nothing.
- Produces: `LANGS = ("de", "en", "fr")`, `KINDS = ("lexical", "semantic", "crosslingual")`, `CorpusError(ValueError)`, `Scene(id, lang, text, source)` and `Query(id, lang, kind, text, expected)` as frozen dataclasses, `Corpus(scenes: tuple[Scene, ...], queries: tuple[Query, ...])`, `load_corpus(path: Path) -> Corpus`, `fingerprint(corpus: Corpus, chunk_size: int, limit: int) -> str`.

- [ ] **Step 1: Write the failing tests**

Append to `scripts/tests/test_embedding_eval.py`. The helper writes a minimal valid file; each test mutates one field.

```python
def _write_cases(tmp_path: Path, *, change: dict[str, object] | None = None) -> Path:
    cases: dict[str, object] = {
        "scenes": [
            {"id": "s1", "lang": "de", "text": "Der Hafen lag still.", "source": "test"},
            {"id": "s2", "lang": "fr", "text": "Le port était calme.", "source": "test"},
        ],
        "queries": [
            {
                "id": "q1",
                "lang": "de",
                "kind": "semantic",
                "text": "Wo war es ruhig?",
                "expected": ["s1"],
            }
        ],
    }
    cases.update(change or {})
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    return path


def test_load_corpus_reads_scenes_and_queries(tmp_path: Path) -> None:
    corpus = load_corpus(_write_cases(tmp_path))
    assert [scene.id for scene in corpus.scenes] == ["s1", "s2"]
    assert corpus.queries[0].expected == ("s1",)


def test_load_corpus_rejects_an_unknown_kind(tmp_path: Path) -> None:
    path = _write_cases(tmp_path, change={"queries": [{"id": "q1", "lang": "de", "kind": "typo", "text": "x", "expected": ["s1"]}]})
    with pytest.raises(CorpusError, match="kind"):
        load_corpus(path)


def test_load_corpus_rejects_an_expected_scene_that_does_not_exist(tmp_path: Path) -> None:
    path = _write_cases(tmp_path, change={"queries": [{"id": "q1", "lang": "de", "kind": "lexical", "text": "x", "expected": ["s9"]}]})
    with pytest.raises(CorpusError, match="s9"):
        load_corpus(path)


def test_load_corpus_rejects_duplicate_ids(tmp_path: Path) -> None:
    path = _write_cases(tmp_path, change={"scenes": [{"id": "s1", "lang": "de", "text": "a", "source": "t"}, {"id": "s1", "lang": "de", "text": "b", "source": "t"}]})
    with pytest.raises(CorpusError, match="duplicate"):
        load_corpus(path)


def test_fingerprint_is_stable_and_changes_with_chunk_size(tmp_path: Path) -> None:
    corpus = load_corpus(_write_cases(tmp_path))
    assert fingerprint(corpus, 800, 5) == fingerprint(load_corpus(_write_cases(tmp_path)), 800, 5)
    assert fingerprint(corpus, 800, 5) != fingerprint(corpus, 400, 5)


def test_fingerprint_survives_german_and_french_text(tmp_path: Path) -> None:
    path = _write_cases(tmp_path)
    corpus = load_corpus(path)
    assert "Hafen" in corpus.scenes[0].text
    assert fingerprint(corpus, 800, 5) == fingerprint(load_corpus(path), 800, 5)
```

Add `import json` and `from pathlib import Path` and `from scripts.embedding_eval.corpus import CorpusError, fingerprint, load_corpus` at the top.

- [ ] **Step 2: Run to verify it fails**

Run: `just test-file scripts/tests/test_embedding_eval.py`
Expected: `ImportError` for `scripts.embedding_eval.corpus`.

- [ ] **Step 3: Implement `scripts/embedding_eval/corpus.py`**

`load_corpus` validates, in this order and with the quoted word in the message: unknown `kind`, unknown `lang`, empty `expected`, an `expected` id that names no scene, duplicate scene or query ids, empty `text`. `fingerprint` is `sha256` over `json.dumps({"scenes": …, "queries": …}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))` plus `f"|{chunk_size}|{limit}"`, hexdigest. `Scenes` and `queries` are committed as plain scalars, `expected` becomes a tuple.

- [ ] **Step 4: Run to verify it passes**

Run: `just test-file scripts/tests/test_embedding_eval.py`
Expected: 14 passed.

- [ ] **Step 5: Verify and commit**

```bash
git add scripts/embedding_eval/corpus.py scripts/tests/test_embedding_eval.py
git commit -m "chore(tooling): add embedding bench corpus loader" --trailer "Assisted-by: OpenCode (<model>)"
```

---

### Task 3: The `run` command

**Files:**
- Create: `scripts/embedding_eval/__main__.py`
- Test: `scripts/tests/test_embedding_eval.py` (append)

**Interfaces:**
- Consumes: `metrics.cosine/rank_chunks/recall_at/mrr_at`, `corpus.load_corpus/fingerprint`, `app.capabilities.knowledge.chunking.chunk_text`, `app.kernel.embeddings.contract.EmbeddingProvider`.
- Produces: `RunRecord` and its nested `TypedDict`s, `slug(model: str) -> str`, `build_chunks(corpus: Corpus, chunk_size: int) -> list[tuple[str, str]]`, `async run_bench(*, corpus_path: Path, chunk_size: int, limit: int, note: str, runs_dir: Path, provider: EmbeddingProvider) -> Path`, `main(argv: list[str] | None = None) -> int`.

Record keys, exactly: `schema` (1), `created` (ISO-8601 UTC, `%Y-%m-%dT%H:%M:%SZ`), `variant`, `note`, `corpus {file, sha256, scenes, queries, chunk_size, limit}`, `embedding {provider, model, dimensions, base_url_host}`, `retrieval {strategy: "dense", limit}`, `metrics {recall_at_1, recall_at_5, mrr_at_5, by_kind}`, `timings {embed_ms, query_p50_ms}`, `per_query [{id, kind, rank, hit_ids}]`. Each `by_kind` entry is `{recall_at_1, recall_at_5, mrr_at_5, queries}`.

- [ ] **Step 1: Read the two imports before writing code**

Read `app/kernel/embeddings/contract.py` (`describe()`'s return type) and `app/kernel/embeddings/__init__.py:38-57` (whether `get_embedding_provider()` takes arguments). If it needs FastAPI dependencies, build the provider in `main` from the same environment variables by calling `FakeEmbeddingProvider()` or `OpenAICompatibleEmbeddingProvider.from_environment()` instead of `get_embedding_provider()`.

- [ ] **Step 2: Write the failing tests**

Append to `scripts/tests/test_embedding_eval.py`:

```python
class _StubProvider:
    def __init__(self, width: int = 3, drop: int = 0) -> None:
        self.width = width
        self.drop = drop

    def describe(self) -> str:
        return "stub"

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        base = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        return [base[i % 3][: self.width] for i in range(len(texts) - self.drop)]


def test_slug_makes_a_model_id_filename_safe() -> None:
    assert slug("openai/text-embedding-3-small") == "openai-text-embedding-3-small"
    assert slug("BAAI/bge-m3") == "baai-bge-m3"


@pytest.mark.anyio
async def test_run_bench_writes_one_record(tmp_path: Path) -> None:
    corpus_path = _write_cases(tmp_path)
    written = await run_bench(
        corpus_path=corpus_path,
        chunk_size=800,
        limit=5,
        note="unit",
        runs_dir=tmp_path / "runs",
        provider=_StubProvider(),
    )
    record = json.loads(written.read_text(encoding="utf-8"))
    assert record["schema"] == 1
    assert record["corpus"]["chunk_size"] == 800
    assert record["corpus"]["sha256"] == fingerprint(load_corpus(corpus_path), 800, 5)
    assert record["retrieval"] == {"strategy": "dense", "limit": 5}
    assert record["per_query"][0]["id"] == "q1"
    assert record["metrics"]["recall_at_5"] == 1.0
    assert set(record["metrics"]["by_kind"]) == {"semantic"}


@pytest.mark.anyio
async def test_run_bench_refuses_a_short_provider_response(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        await run_bench(
            corpus_path=_write_cases(tmp_path),
            chunk_size=800,
            limit=5,
            note="unit",
            runs_dir=tmp_path / "runs",
            provider=_StubProvider(drop=1),
        )
    assert not (tmp_path / "runs").exists() or not any((tmp_path / "runs").iterdir())


@pytest.mark.anyio
async def test_run_bench_records_a_rank_beyond_the_limit(tmp_path: Path) -> None:
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps(
            {
                "scenes": [
                    {"id": "s1", "lang": "de", "text": "a", "source": "t"},
                    {"id": "s2", "lang": "de", "text": "b", "source": "t"},
                ],
                "queries": [{"id": "q1", "lang": "de", "kind": "lexical", "text": "x", "expected": ["s2"]}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    written = await run_bench(
        corpus_path=path,
        chunk_size=800,
        limit=1,
        note="unit",
        runs_dir=tmp_path / "runs",
        provider=_StubProvider(),
    )
    record = json.loads(written.read_text(encoding="utf-8"))
    assert record["per_query"][0]["rank"] == 2
    assert record["per_query"][0]["hit_ids"] == ["s1"]
    assert record["metrics"]["recall_at_1"] == 0.0
```

The stub gives both chunks the same similarity, so `rank_chunks` breaks the tie by scene id: `s2` lands on rank 2, outside `limit=1`. Add `import json`, `from collections.abc import Sequence`, `from pathlib import Path`, `from scripts.embedding_eval.__main__ import run_bench, slug`, and the async marker the rest of the repository uses (look at an existing async test under `app/` before choosing `pytest.mark.asyncio` or `anyio`).

- [ ] **Step 3: Run to verify it fails**

Run: `just test-file scripts/tests/test_embedding_eval.py`
Expected: `ImportError` for `run_bench`.

- [ ] **Step 4: Implement the run path in `scripts/embedding_eval/__main__.py`**

`build_chunks` calls `chunk_text(scene.text, chunk_size)` per scene and returns `(scene_id, chunk_text)` pairs in corpus order. Vectors are requested in two calls: all chunk texts (in that order), then all query texts. Width is `len(response[0])`; a response whose length differs from its input raises `RuntimeError` before anything is written. Ranking is `rank_chunks(query_vector, list(zip(scene_ids, chunk_vectors, strict=True)))`; every chunk keeps its own slot, `rank` is the 1-based position of the first chunk belonging to an expected scene over the whole ranking, `hit_ids` the first `limit` entries. `embedding.provider` is the catalog entry from `NARRE_EMBEDDING_PROVIDER` (the class name when unset), never `provider.describe()`, which can carry the endpoint; `model` comes from `NARRE_EMBEDDING_MODEL`; `base_url_host` is the host of the provider's effective endpoint (the default OpenAI host when unset, empty for non-HTTP entries). The file is `runs/{created:%Y-%m-%d-%H%M}-{slug(model)}.json`, written with `indent=2, ensure_ascii=False` and a trailing newline. `variant` is `f"{model or 'fake'} dense@{chunk_size}/{limit}"`; `corpus.file` is the corpus path as given. `main` parses `run --note --corpus --chunk-size --limit --runs-dir` and wraps the coroutine in `asyncio.run`.

- [ ] **Step 5: Run to verify it passes**

Run: `just test-file scripts/tests/test_embedding_eval.py`
Expected: 18 passed.

- [ ] **Step 6: Smoke-run against the fake provider**

Run: `NARRE_EMBEDDING_PROVIDER=fake uv run python -m scripts.embedding_eval run --note smoke --runs-dir /tmp/opencode/embedding-runs` (with a temporary two-scene `--corpus` file). Expected: exit 0, one JSON file written.

- [ ] **Step 7: Verify and commit**

```bash
git add scripts/embedding_eval/__main__.py scripts/tests/test_embedding_eval.py
git commit -m "chore(tooling): add embedding bench run command" --trailer "Assisted-by: OpenCode (<model>)"
```

---

### Task 4: The `report` command

**Files:**
- Modify: `scripts/embedding_eval/__main__.py` (add the report verb)
- Test: `scripts/tests/test_embedding_eval.py` (append)

**Interfaces:**
- Consumes: the `RunRecord` files from Task 3.
- Produces: `render_report(records: Sequence[RunRecord]) -> str`, `write_report(runs_dir: Path) -> Path`, and `main`'s `report --runs-dir` subcommand.

- [ ] **Step 1: Write the failing tests**

Append to `scripts/tests/test_embedding_eval.py` (add `from typing import cast` and `from scripts.embedding_eval.__main__ import RunRecord, render_report`):

```python
def _report_record(
    *,
    created: str,
    variant: str,
    sha: str,
    recall_at_5: float,
    semantic: float,
    crosslingual: float,
) -> RunRecord:
    return cast(
        RunRecord,
        {
            "schema": 1,
            "created": created,
            "variant": variant,
            "note": "unit",
            "corpus": {"file": "cases.json", "sha256": sha, "scenes": 2, "queries": 3, "chunk_size": 800, "limit": 5},
            "embedding": {"provider": "stub", "model": variant, "dimensions": 3, "base_url_host": ""},
            "retrieval": {"strategy": "dense", "limit": 5},
            "metrics": {
                "recall_at_1": 0.0,
                "recall_at_5": recall_at_5,
                "mrr_at_5": 0.5,
                "by_kind": {
                    "semantic": {"recall_at_1": 0.0, "recall_at_5": semantic, "mrr_at_5": 0.5, "queries": 1},
                    "crosslingual": {"recall_at_1": 0.0, "recall_at_5": crosslingual, "mrr_at_5": 0.5, "queries": 1},
                },
            },
            "timings": {"embed_ms": 10, "query_p50_ms": 1.5},
            "per_query": [],
        },
    )


def test_render_report_orders_runs_newest_first() -> None:
    text = render_report(
        [
            _report_record(created="2026-12-01T10:00:00Z", variant="old", sha="aaaa", recall_at_5=0.1, semantic=0.1, crosslingual=0.1),
            _report_record(created="2026-12-02T10:00:00Z", variant="new", sha="aaaa", recall_at_5=0.2, semantic=0.2, crosslingual=0.2),
        ]
    )
    assert text.startswith("<!-- Generated by scripts/embedding_eval")
    assert text.index("new") < text.index("old")


def test_render_report_separates_a_foreign_fingerprint() -> None:
    text = render_report(
        [
            _report_record(created="2026-12-01T10:00:00Z", variant="current", sha="aaaa", recall_at_5=0.1, semantic=0.1, crosslingual=0.1),
            _report_record(created="2026-11-01T10:00:00Z", variant="foreign", sha="bbbb", recall_at_5=0.2, semantic=0.2, crosslingual=0.2),
        ]
    )
    assert text.index("current") < text.index("## Other corpora (not comparable)")
    assert text.index("## Other corpora (not comparable)") < text.index("foreign")


def test_render_report_formats_three_decimals() -> None:
    text = render_report(
        [_report_record(created="2026-12-01T10:00:00Z", variant="v", sha="aaaa", recall_at_5=2 / 3, semantic=1 / 3, crosslingual=1.0)]
    )
    assert "0.667" in text
    assert "0.333" in text
    assert "1.000" in text


def test_render_report_is_deterministic() -> None:
    records = [
        _report_record(created="2026-12-01T10:00:00Z", variant="a", sha="aaaa", recall_at_5=0.1, semantic=0.1, crosslingual=0.1),
        _report_record(created="2026-11-01T10:00:00Z", variant="b", sha="bbbb", recall_at_5=0.2, semantic=0.2, crosslingual=0.2),
    ]
    assert render_report(records) == render_report(records)
```

- [ ] **Step 2: Run to verify it fails**

Run: `just test-file scripts/tests/test_embedding_eval.py`
Expected: `ImportError` for `render_report`.

- [ ] **Step 3: Implement `render_report` and `write_report`**

Group records by `corpus.sha256`; order groups by their newest `created`, descending; first group first, every other group under `## Other corpora (not comparable)` with its fingerprint as the heading text. Columns: `Date | Variant | Dim | Corpus | R@1 | R@5 | R@5 sem | R@5 xling | MRR@5 | p50 ms | Note`; `Corpus` is the first 8 characters of the hash; floats use `f"{value:.3f}"`; a missing `by_kind` entry renders as `-`. `write_report` reads every `*.json` in `runs_dir`, ignores unreadable files with a `print` to stderr naming the file, and writes `RESULTS.md` next to `runs/`.

- [ ] **Step 4: Run to verify it passes**

Run: `just test-file scripts/tests/test_embedding_eval.py`
Expected: all passed.

- [ ] **Step 5: Verify and commit**

```bash
git add scripts/embedding_eval/__main__.py scripts/tests/test_embedding_eval.py
git commit -m "chore(tooling): add embedding bench report" --trailer "Assisted-by: OpenCode (<model>)"
```

---

### Task 5: Gold set, recipe, first baseline

**Files:**
- Create: `scripts/embedding_eval/corpus/cases.json`
- Modify: `justfile` (follow the `callers` recipe at `justfile:93-95` as the template)
- Create: `docs/superpowers/reports/embedding-eval/RESULTS.md` and `runs/*.json` (generated)
- Test: `scripts/tests/test_embedding_eval.py` (append a test against the committed file)

**Interfaces:**
- Consumes: everything above.
- Produces: the committed gold set and the `just embed-eval *args` recipe.

- [ ] **Step 1: Write the data**

24 scenes of 600–1,200 characters, 8 per language: German from Theodor Fontane, English from Arthur Conan Doyle, French from Maurice Leblanc. Public domain in the EU, quotation scale, `source` naming author, work and URL. Prefer plain narrative and dialogue over literary difficulty. 27 queries: 9 `lexical`, 9 `semantic`, 9 `crosslingual`, distributed so every language owns three lexical and three semantic queries and cross-lingual pairs cover de→en, de→fr and en→fr both ways.

- [ ] **Step 2: Write the test that pins the shape**

```python
def test_committed_gold_set_is_balanced() -> None:
    corpus = load_corpus(Path("scripts/embedding_eval/corpus/cases.json"))
    assert len(corpus.scenes) == 24
    assert len(corpus.queries) == 27
    assert Counter(scene.lang for scene in corpus.scenes) == {"de": 8, "en": 8, "fr": 8}
    assert Counter(query.kind for query in corpus.queries) == {"lexical": 9, "semantic": 9, "crosslingual": 9}
    assert all(600 <= len(scene.text) <= 1200 for scene in corpus.scenes)
```

- [ ] **Step 3: Add the recipe**

```make
# Measure embedding retrieval quality (advisory, not a gate)
embed-eval *args:
    uv run python -m scripts.embedding_eval {{args}}
```

- [ ] **Step 4: Record the baseline and generate the dashboard**

Run: `NARRE_EMBEDDING_PROVIDER=fake just embed-eval run --note "fake baseline, word hashing, not a model comparison"` then `just embed-eval report`.
Expected: one JSON under `runs/`, `RESULTS.md` with one row whose note names it as a baseline.

- [ ] **Step 5: Verify and commit**

Run: `just test-file scripts/tests/test_embedding_eval.py` and `just check`.

```bash
git add scripts/embedding_eval/corpus/cases.json justfile docs/superpowers/reports/embedding-eval scripts/tests/test_embedding_eval.py
git commit -m "chore(tooling): add embedding bench gold set and recipe" --trailer "Assisted-by: OpenCode (<model>)"
```

---

## After the plan

The first real measurement — `openai-compatible` against a local bge-m3 endpoint — is a new run, not a new task. It needs a reachable `/v1/embeddings` endpoint and a provider key or none, depending on host, and produces one row.
