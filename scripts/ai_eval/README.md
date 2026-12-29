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
- `run` exercises record collection with `--adapter fake` (`--variant empty`
  or `broken`) or replays exported knowledge requests with
  `--adapter openai-compatible` (requires an explicit loopback `--base-url` and
  `--model`); use `--split dev` for knowledge development and `--split all` for
  `writing.rewrite`, which also supports `--adapter app` with an explicit
  `--provider` (`fake`, `stand-in`, or `environment`) and `--max-calls`.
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
- `export RUN.json` creates a public projection of a local record in
  `docs/superpowers/reports/ai-eval/published/` by default.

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
