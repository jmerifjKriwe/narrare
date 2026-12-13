# Justfile Audit Design

**Date:** 2026-12-12
**Status:** Approved in chat by the product owner (approach B, "Passt")

## Intent

A decision-ready audit of the 38 public `just` recipes in `justfile`: are they
well thought out, semantically correct, complete, and safe? Is `just` still
the right task runner, or does a switch earn its cost? The audit ends with
concrete, prioritised implementation proposals. Nothing is implemented by the
audit itself.

## Goals

- A verdict for every public recipe (keep / fix / merge / delete / privatise /
  extract-logic-to-script / document-only), grounded in file and line
  evidence at the audited commit.
- A gate-equivalence check: the gates named in `AGENTS.md` (`just check`,
  `just verify`, `just test-file`, `just test-e2e-file`, a capability's E2E
  leg) against `justfile`, CI (`.github/workflows/`), pre-commit and
  `TESTING.md` — no silent gaps, no duplicate definitions drifting apart.
- Safety, portability and determinism findings: destructive recipes without
  confirmation, Linux-only recipe bodies, quoting, environment and
  working-directory assumptions, parallel-safety, local vs CI tool pinning.
- A completeness check: entry points (package scripts, `scripts/*.py`, CI
  workflows) that no recipe wraps, and wrappers that nothing references.
- A weighted runner evaluation (`just`, `mise` tasks, go-task, `make`, `poe`)
  with a stated recommendation and the trigger that would change it.
- Conformance against `docs/_shared/CONSTRAINTS.md` and sections 2, 6 and 8
  of `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`
  (24-public-recipe budget; governance budget: every proposal carries the
  three required statements).

## Non-goals

- No implementation of any finding (fixes are proposed, not applied).
- No execution of `verify all`, E2E suites or `dev-setup`, and no execution
  of writing or destructive recipes (`generate`, `format`, `db-reset`,
  `db-init`, `design-tokens`, `new-capability`, `screenshots`,
  `demo-video`, `test-e2e*`).
- No installation or trial of alternative runners; their evaluation is
  documentation-based and says so.
- No new checker script, hook or mandatory document (spec section 8 forbids
  these by default).

## Approaches considered

- **A — Static only.** Fastest and risk-free, but runtime claims (for
  example that unquoted interpolation breaks on a `-k` expression with
  spaces) stay hypotheses.
- **B — Static plus safe probes (chosen).** Full static audit plus only
  read-only probes: `just --list/--summary/--dump/--show`, `--dry-run` where
  supported for non-writing recipes, the fast gate `just check` and
  `just test-docs` once, with a clean-tree comparison before and after.
  Separates findings from guesses without scheduling heavyweight suites.
- **C — Full execution.** Additionally `verify all`, E2E and a fresh setup.
  Definitive but heavy, slow and flake-prone; `db-reset` would need a
  sandbox. That belongs to verifying the later fixes, not to discovering
  findings.

## Constraints the audit must respect

- Cross-platform support (Linux/macOS/Windows) is a heavily weighted
  criterion, not a hard veto. A runner alone does not deliver it: recipe
  bodies using `/proc/meminfo`, `nproc` or bash arrays stay Linux-only
  under any runner, so "no runner change, extract logic to scripts" is a
  legitimate outcome.
- `AGENTS.md:32` — "`just --list` is the whole command surface, no hidden
  gates" — is the completeness yardstick.
- The spec's recipe budget is 24 public recipes with a recorded deviation
  up to 27; the current count of 38 has no recorded deviation. Proposals
  state their effect on the public count.
- Every proposal names its lane (A or B per `AGENTS.md`), its effort, the
  gate that would prove it later, and whether the owner must decide first
  (a runner switch is a Lane A decision).

## Preliminary evidence (static inventory, to be re-verified by the audit)

- 38 public recipes; no `[group]`, `[private]`, `[confirm]` or `[doc]`
  anywhere; the header promises `_`-prefixed private helpers that do not
  exist; several `just --list` descriptions are sentence fragments because
  only the last comment line is shown.
- CI's `_lint.yml` never runs `just check`; it replicates four legs
  (drift already recorded at `_lint.yml:79-81`, issue #1259).
- `format`, `db-shell` and `sonar` have zero `just <name>` references
  repo-wide; `dev-services-stop` has exactly one historical reference.
- `db-reset` drops the development database guarded only by an echo and
  `sleep 3`, without `[confirm]`.
- `test` and `test-e2e` carry 18 and 24 lines of bash logic (memory/CPU
  probing, worker counts); `screenshots`, `demo-video`, `test-file` and
  `verify {{scope}}` interpolate unquoted; the coverage recipes invoke bare
  `python3` instead of `uv run`.
- Local `just` is unpinned (observed 1.51.0); CI pins 1.58.0.
- `TESTING.md:72` describes `check` as "lint and types", omitting the
  brand and design-token legs the justfile composes.
- Spec section 6 lists a `callers` recipe that does not exist and omits
  more than half of the live recipes.

## Deliverables (produced by the implementation plan)

1. `docs/superpowers/reports/2026-12-12-justfile-audit.md` with, in order:
   the validated inventory and probe log, the per-recipe verdict table,
   the gate-equivalence matrix, safety/portability findings, the
   completeness findings, the runner matrix with recommendation, and the
   prioritised proposal list.
2. No production-code, justfile, workflow or pre-existing documentation
   changes. Corrections to `TESTING.md`, the spec lists or CI are findings
   and proposals, not edits made by the audit.