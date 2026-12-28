# Advisory AI evaluation results

The evaluation suite describes results on versioned, redistributable fixtures.
The report groups runs by compatibility key and lists dates in each group. It
does not rank runs or decide that two runs differ or are equivalent. No record
or maintainer promotion changes a shipped default.

## Modes and guards

- **Harness (`fake`, form `harness`):** synthetic runner exercise; no app,
  database, endpoint or model.
- **Product path (`app`):** `fake` and the loopback `stand-in` exercise the
  real path in a throwaway database. Their forms (`product-fake` and
  `product-stand-in`) are technical proofs. The `environment` mode uses an
  operator's explicitly named local model (`product`). These are app adapter
  modes; the current `run` CLI exposes `fake` and `openai-compatible`.
- **Portable (`openai-compatible`, form `portable-raw`):** replays exported
  requests against a local endpoint without the app, repair or retry. It is
  evidence for the portable path and does not stand in for `product`.

Local model modes require both `--base-url` and `--model`; neither is inferred.
Only `127.0.0.1`, `localhost` and `::1` are admitted. There is no remote-target
override. The runner prints the plan before any request, reserves the safe
call bound of each unit, and records `limit_reached` rather than starting a
unit it cannot afford. Incomplete capture keeps its reservation and is
reported explicitly. Unknown token counts or prices are not zeros.

The product worker starts with a restricted environment, refuses an inherited
database URL, and uses only its owned throwaway database. Its stand-in uses
dummy credentials. The parent verifies cleanup on normal exit or interruption.
`--keep-raw` requires an existing private directory (mode `0700`) outside the
repository, checked after resolving links. Diagnostics omit answers, endpoints
and credentials. Local records under `runs/` are ignored by Git.

## Three cost-free proofs

1. `just ai-eval prove harness` loads development fixtures, writes and validates
   local synthetic records, compares them, and exports, validates and reports
   their public projections in a temporary directory. It blocks network
   access and detects app imports. It measures no model.
2. `just test-file scripts/tests/test_ai_eval_app_adapter.py` exercises the real
   product path against the fake provider and an in-worker loopback stand-in
   on an isolated throwaway database. It proves product wiring, not quality.
3. `just test-file scripts/tests/test_ai_eval_openai_adapter.py` exercises
   portable replay and validation in a copy of the Python package without the
   app. It requires no product database or model and proves portability, not
   quality.

For prompt work and development comparisons use `--split dev`. The separate
held-out cases are public, may already appear in model training or tuning, and
are reserved only by convention. They are not a blind test or evidence about
unknown manuscripts. Translations of a case share the same split and do not
count as independent texts.

## Compare and report

Run `just ai-eval compare A.json B.json --out comparison.json` on validated
**local** runs. When intentionally varying one or more conditions, spell out
the exact permitted leaf paths after `--allow`. Execution form and database
state cannot be allowed. If code version or lockfile state is allowed, the
comparison lists changed execution-layer paths, all other changed paths, and
line and dependency-name counts from `uv.lock` between the two recorded
commits. A changed name has an added, removed or modified lock entry; this is
an inventory, not an attribution of cause. The commits must be available
locally. With no `--out`, the comparison prints its table without writing a
file. Neutral measures such as answer length show increases and decreases.

Generate `RESULTS.md` from public projections with `just ai-eval report`.
`just ai-eval report --local` appends local results to the display and writes
nothing. A consistency row describes located passages, with contradictions
not automatically verified. Calls, tokens and cost are reported with their
known limits.

## Submit a public projection

Export a local record with `just ai-eval export RUN.json`. A model ID is hashed
by default. Use `--publish-model LABEL` for a public name, and optionally
`--publish-fact FIELD LABEL` for a model revision, quantization, tokenizer or
runtime. Publish labels are the operator's responsibility. A model name with a
dot or a colon must use a chosen permitted label or the default hash.

Open a pull request that adds **one public projection** under `submissions/`.
Before merge, a maintainer checks the file and runs
`just ai-eval validate --channel submissions PATH`. Validation recomputes
coverage, keys and totals against retained fixtures; it does not confirm that
the claimed run took place. Never submit local records, raw answers, manuscript
or user data, unpublished prompts, free-text notes, endpoints, credentials or
private identifiers. Keep file names public as well. A rejected file appears
in the report by file name and problem codes only.

Provenance follows the directory: `published/` is the project's own evidence,
`submissions/` contains community self-reports, and `curated.json` records only
maintainer promotions. Harness, product fake and stand-in projections always
appear under Technical proof, wherever submitted. Product projections under
`published/` appear under Local quality runs. Portable evidence can be a
community self-report; it cannot substitute for a project's product run.
Promoted rows retain their original section and also appear under the separate
maintainer decisions section.

Each promotion names the public path in `record`, `level` (`reproduced` or
`curated`), maintainer label `by`, and date `on` (`YYYY-MM-DD`). Its `basis`
contains `record` (the supporting public path), `pull_request` (the PR that
brought that supporting record), and `record_pull_request` (the PR that brought
the promoted record). For reproduction, the supporting record must have the
same public compatibility key and be a different file brought by a different
PR. Maintainers verify those PR attributions; the offline report checks the
references and numbers recorded in the manifest.
