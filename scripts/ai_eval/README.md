# Narrare AI evaluation suite

The suite measures Narrare's AI tasks reproducibly on versioned fixtures and
supports portable replay outside the app. You can prove the harness works
offline without a model. Quality claims require actual model measurements and
apply to the cases and conditions measured.

## Quick start

From the repository root, prove the harness and write a synthetic development
run:

```bash
just ai-eval prove harness
just ai-eval run --dataset knowledge-v1 --task knowledge.extract-entities \
  --split dev --adapter fake --variant empty
```

The recipe forwards the same arguments to `uv run python -m scripts.ai_eval`:

```bash
uv run python -m scripts.ai_eval prove harness
uv run python -m scripts.ai_eval run --dataset knowledge-v1 \
  --task knowledge.extract-entities --split dev --adapter fake --variant empty
```

## Commands

- `prove harness` runs the offline self-check with synthetic records.
- `run` supports `--adapter fake` (`--variant empty` or `broken`),
  `--adapter app` for all knowledge tasks and rewrite (`--provider fake`,
  `stand-in`, or `environment`), and `--adapter openai-compatible` for
  exported knowledge requests. Use `--split dev` for knowledge development
  and `--split all` for `writing.rewrite`, which requires explicit
  `--max-calls` for the app adapter. For knowledge, `--max-calls` defaults
  to the printed planned upper bound. The `environment` provider and
  portable replay require an explicit loopback `--base-url` and `--model`;
  portable replay refuses `--api-key-env`.
- `validate RECORD.json` checks a record against the retained fixtures using
  `--channel local` by default, or `published` or `submissions` for public
  projections.
- `compare A.json B.json` requires validated local runs with matching case and
  repetition coverage and matching conditions except for exact permitted leaf
  paths named with `--allow`; execution form and database state must match, and
  allowing code-version or lockfile differences requires both recorded commits
  locally.
- `report` writes `RESULTS.md` from public projections; `--local` includes
  local runs in the display without writing a file.
- `human prepare-rewrite` and `human prepare-knowledge` build private rating
  sheets from local records and retained raw answers, and `human tally` counts
  the ratings from completed sheets.
- `export-requests` captures request bodies for the selected knowledge task
  and split (`dev` or `heldout`) with a loopback stand-in, overwriting existing
  versioned request files in `scripts/ai_eval/fixtures/<dataset>/requests/<split>/`.
- `dashboard` serves the loopback-only review page (`--root`, `--repo`,
  `--port`, `--offline`). It lists local projections and open GitHub PR
  submissions, pre-fills PR numbers read-only from GitHub (token from
  `GH_TOKEN` or `GITHUB_TOKEN`; without one it still works locally), and writes
  a validated promotion or removal to `curated.json` and `RESULTS.md`. Open
  PR submissions are preview-only until the projection exists locally. The
  server binds `127.0.0.1` and never sends local data to GitHub.
- `export RUN.json` creates a public projection of a local record in
  `docs/superpowers/reports/ai-eval/published/` by default.

## Product and portable proofs

For example, run the product consistency check against synthetic answers:

```bash
just ai-eval run --adapter app --provider stand-in --dataset knowledge-v1 \
  --task knowledge.check-consistency --split dev --variant stand-in
```

The product adapter tests, the **full** portable adapter test file and
`scripts/tests/test_ai_eval_app_worker.py` require the repository's isolated
PostgreSQL/pgvector test database service: the portable file also verifies
request export through the app, and the worker file exercises real worker
lifecycle and database helpers. A standalone replay or validation in a copy
requires no test database. Copy `scripts/__init__.py`
and `scripts/ai_eval/` into a clean directory, with no active virtual environment,
and validate an exported public projection there:

```bash
PYTHONPATH=. uv run --no-project --with httpx --python 3.14 \
  python -m scripts.ai_eval validate --channel published /path/to/record.public.json
```

## Results and privacy

Local run records go to the Git-ignored `docs/superpowers/reports/ai-eval/runs/`
by default. `--keep-raw` requires an existing private directory (mode `0700`)
outside the repository. Keep rating sheets and tallies private as well.

The fixture cases are synthetic and distributed under the repository's MIT
license. Submit only public projections: never submit local records, raw
answers, manuscripts, credentials, endpoints, or private identifiers. Model
IDs are hashed by default; `--publish-model LABEL` opts in to a public label.
Community submissions are self-reports.

See the results guide for [comparison and reporting](../../docs/superpowers/reports/ai-eval/README.md#compare-and-report)
and [submitting a public projection](../../docs/superpowers/reports/ai-eval/README.md#submit-a-public-projection),
and the [fixture guide](fixtures/README.md) for case provenance, splits, and
versioning.

## Binding handover before replacing an execution path

Complete **Parts A and B before the first pull request** that replaces an
execution path. Keep the old commit runnable in its own worktree with its
`uv.lock` and record its code revision, lock digest, dataset fingerprint and
scorer versions. Prove matching PostgreSQL, pgvector and schema revision on
old and new. Run every knowledge task on both commits with identical
stand-in answers, then compare the paired records, naming the exact allowed
differences (execution path, code revision and lock digest only when it
differs). Resolve unrelated file or dependency changes before proceeding.

Complete **Part C before removing the old path**, with separate Owner approval
for the model, loopback target, repetitions and split. Interleave old and
candidate runs on identical cases, compare the paired records, and retain
both tallies from the human consistency checks. If the database state changes,
establish the evidence again on both sides. The offline proofs do not satisfy
Part C.
