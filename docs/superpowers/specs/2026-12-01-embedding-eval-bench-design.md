# Embedding eval bench — design

**Date:** 2026-12-01
**Status:** approved 2026-12-01
**Scope:** developer tooling, no user-visible surface

## Intent

Narrare lets an install choose its embedding provider, and nobody can say whether
a change of model helps. Every run in this repository uses `fake` (word hashing),
so no run measures a real model. The first question — bge-m3 or OpenAI small —
deserves a number, not an opinion. The second question arrives a month later
(hybrid search? reranking? a different chunk size?) and should cost one command,
not a project.

## Goals

- Compare embedding models under the app's real retrieval shape: 800-character
  chunks, cosine, top 5, no threshold, no reranking.
- Keep runs comparable across months: corpus, chunk size, limit and provider are
  recorded and fingerprinted per run.
- Make a later experiment a new run, not a new module tree.
- One command per model; the model's own cost, usually seconds to two minutes on CPU.

## Non-goals

- No product code change, no database, no pgvector, no ANN index.
- No CI wiring, no membership in `verify`, no E2E. An advisory recipe only.
- No claim about product retrieval quality beyond the variant measured.
- No per-user model choice; the result informs an install-level default.

## Anti-goal

The bench becomes a project: it grows a config file, a server, its own HTTP
client, a plugin registry or a second scoring concept. Any of these means it has
become what the v2 cutover deleted (`scripts/evals/`, `scripts/eval_drift/`:
`corpus_source`, `scoring`, `reporting`, `comparison`, `priorities`).

## Constraints

- `docs/_shared/CONSTRAINTS.md:13-15`: a developer-only tool owes unit or
  integration tests, never an E2E.
- `TESTING.md:60-68`: parsing and computing logic ships with a unit test; pure
  rendering and wiring need none.
- Architecture spec §8: no new gate, no new required document, no new check
  script. Hence no CI job, no `check-generated` entry, no per-feature doc.
- Ruff and pyright (strict) already cover `scripts/` (`pyproject.toml:74`), so
  placing the bench there costs no configuration.
- Python 3.14, standard library only. Reuse `chunk_text` and
  `get_embedding_provider`; no second HTTP client, no second chunker.

## Approaches

- **A. Package under `scripts/`, two verbs, committed gold set, `--corpus`
  escape hatch, dated run JSON, generated `RESULTS.md`. Chosen.**
- B. Corpus as input only. Rejected: numbers are comparable only within one
  corpus, so the central question loses its baseline.
- C. Throwaway script outside the repository. Rejected: rots, no history, the
  same question again in two weeks.

## Design

### Spine and edges

The spine makes months comparable and never varies per experiment: the corpus,
the metrics, the run record, the report. The edges vary: embedder, retrieval
variant, chunk size. A new experiment adds a `retrieval` field and one dashboard
row, not a module. A new dependency — a rerank client, say — is a deliberate
decision, never silent growth.

This is the extension point the owner asked for. It covers retrieval changes
(hybrid, rerank, threshold, chunking) because those change which passages the
chat reads. It does not cover product questions such as whether a knowledge
feature is worth building.

### Files

    scripts/embedding_eval/__init__.py
    scripts/embedding_eval/__main__.py      # argparse: run | report
    scripts/embedding_eval/corpus.py        # cases.json shape, loader, fingerprint
    scripts/embedding_eval/metrics.py       # cosine, chunk ranking, recall@k, mrr@k
    scripts/embedding_eval/fastembed_provider.py  # optional in-process edge
    scripts/embedding_eval/corpus/cases.json      # v1, kept for its runs
    scripts/embedding_eval/corpus/cases-v2.json   # default: v1 plus distractors
    scripts/tests/test_embedding_eval.py    # metric math, run record round trip
    docs/superpowers/reports/embedding-eval/RESULTS.md     # generated
    docs/superpowers/reports/embedding-eval/runs/*.json    # one per run
    justfile: `embed-eval *args`, advisory

### Corpus

24 scenes of 600–1,200 characters, 8 per language, plain genre prose, public
domain in the EU:

| lang | author | work | why |
| --- | --- | --- | --- |
| de | Theodor Fontane | Unterm Birnbaum | plainly told crime story, no literary difficulty |
| en | Arthur Conan Doyle | Sherlock Holmes stories | dialogue, clear plot |
| fr | Maurice Leblanc | Arsène Lupin stories | plainly told detective prose |

Hedwig Courths-Mahler was the first choice for German, but her novels are not
available as plain text on Project Gutenberg; Fontane's *Unterm Birnbaum* is the
closest public-domain substitute: a crime novella in plain narrative and dialogue.

Each scene carries `id`, `lang`, `text` and `source` (author, work, URL).
Excerpts stay at quotation scale.

27 queries, three kinds of nine:

- `lexical`: a name or object occurs verbatim in the expected scene.
- `semantic`: a paraphrase sharing no content word with the scene.
- `crosslingual`: the query is in another language than the scene (de→en,
  de→fr, en→fr and back).

Each query carries `id`, `text`, `lang`, `kind`, `expected` (scene ids). A hit is
a returned chunk belonging to an expected scene; the chunk-to-scene mapping is
recorded when chunking. Ranking and the cut are over chunks, never over distinct
scenes: one scene with two good chunks can occupy two of the five slots, exactly
as the app's own `.limit(5)` does.

### The second corpus

`cases-v2.json` keeps every v1 scene and query and adds four distractor scenes
per language plus nine more queries per language (three of each kind). A
distractor is a plausible neighbour that no query expects: same work, adjacent
situation, so a lazy top-5 is punished. The old file stays, because the
fingerprint identifies the corpus: v1 runs remain comparable to each other and
v2 starts its own table. `just embed-eval run` measures v2 unless `--corpus`
names another file.

### Run record

`schema: 1`, written to `runs/YYYY-MM-DD-HHMM-<model-slug>.json`:

    corpus:    {file, sha256, scenes, queries, chunk_size, limit}
    embedding: {provider, model, dimensions, base_url_host, batch_size,
                provider_batch_size?, catalog_id?, cross_check?}
    # provider is the catalog entry (fake, openai-compatible), never the free
    # description; the endpoint appears only as hostname. The three optional
    # fields are additive since 2026-12-04: schema stays 1, and a record
    # without them reports the cross-check cells as "-".
    retrieval: {strategy: "dense", limit}
    variant:   "bge-m3 dense@800/5"      # dashboard label, free text per experiment
    note:      "..."                     # optional, why this run exists
    metrics:   {recall@1, recall@5, mrr@5, by_kind: {...}}
    timings:   {embed_ms, query_p50_ms}
    per_query: [{id, kind, rank, hit_ids}]

`corpus.sha256` covers the canonical JSON of the cases plus `chunk_size` and
`limit`. Runs with different fingerprints are marked not comparable and never
ranked against each other.

### Metrics

Cosine similarity in plain Python (`math.fsum` over zipped vectors), descending,
top 5. A query is a hit when any chunk of an expected scene appears in the top k.
Recall@k = hits / queries; MRR@5 = mean of 1/rank of the first hit, 0 when there
is none. Reported overall and per kind.

### Report

`RESULTS.md` opens with a generated header (do not edit) and lists one row per
run, newest first: date, variant, dimensions, corpus fingerprint (first 8),
R@1, R@5, R@5 semantic, R@5 cross-lingual, MRR@5, p50 ms, note. The default
corpus's fingerprint is the headline; every other fingerprint follows below a
separator under its own heading, so history is not hidden and not mixed. When
the default corpus is missing, the largest group leads instead. No charts.

### CLI

    just embed-eval run --note "baseline"
    just embed-eval report
    just embed-eval run --corpus /path/to/cases.json --note "own scenes, local only"

The provider comes from the environment exactly as the app reads it. One entry
is the bench's own: `NARRE_EMBEDDING_PROVIDER=fastembed` runs
`NARRE_EMBEDDING_MODEL` in-process through fastembed, with `FASTEMBED_CACHE_DIR`
for the model files and the optional `bench` extra as the install. It accepts
only models fastembed configures itself; anything else stops and names the
supported list, because a hand-guessed pooling type silently invalidates every
number. For the models whose cards require a template (e5, nomic, the English
bge and mxbai entries, arctic), the fastembed path adds the documented
query/passage prefix itself. The app's entries take the role through the
provider contract (2026-12-04); the OpenAI-shaped API embeds both roles into
one space, so that path adds no prefix. A local model is the app's `onnx`
entry: `NARRE_EMBEDDING_PROVIDER=onnx` serves the catalog entry
`NARRE_EMBEDDING_MODEL` names, in-process through the app's own adapter with
no bench shim, and the run records the entry's batch size and catalog id.
`--cross-check-base-url` with `--cross-check-model` and the optional
`--cross-check-api-key-env` embeds every chunk and query a second time through
that reference provider and records the per-pair cosines' means and minima; the
reference must answer at the provider's width, and a reference that fails — or
answers at another width — fails the run, because a silent absence would look
like agreement (2026-12-04). `--chunk-size` and `--limit` exist from the first
version because both change the fingerprint. `--batch-size` exists so a slow
model stays under a provider's per-request timeout; it changes no vector and
no fingerprint, only the wall time — the loop's slice, never the model's own
batch.

## What one model costs

Three environment variables, one command, one JSON file, one new row. For bge-m3 the only prerequisite is a reachable endpoint (Ollama or TEI)
serving `/v1/embeddings`; for a fastembed model, `uv sync --extra bench` and the
model name.

## Calls made

- Public-domain popular prose in three languages, not Kafka: the owner asked for
  de/en/fr and non-literary difficulty.
- 24 scenes and 27 queries: stable enough as an aggregate, small enough to check
  by hand.
- Run data committed under `docs/superpowers/reports/`, matching the repository's
  dated-records convention.
- Standard-library cosine for the ranking: a few thousand multiplications per
  query. The cross-check's per-pair cosines use numpy (2026-12-04), which the
  onnxruntime dependency already brings.
- One test file, not a suite: rule 2's minimum, at the only place where a silent
  bug invalidates every result.
- No builder check: the design is one page, and the governance budget argues
  against ceremony.

## Left to the builder

- Exact scene selection and query wording, with the three kinds kept balanced.
- The `just` recipe's name and flags.
