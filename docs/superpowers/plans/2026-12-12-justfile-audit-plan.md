# Justfile Audit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produce a decision-ready audit of the 38 public `just` recipes — per-recipe verdicts, gate-equivalence, safety/portability and completeness findings, a weighted task-runner evaluation with recommendation, and prioritised implementation proposals — without implementing any fix.

**Architecture:** Seven sequential tasks accumulate one report, `docs/superpowers/reports/2026-12-12-justfile-audit.md`, section by section. Task 1 validates the static inventory and runs the safe read-only probes (approach B of the spec). Tasks 2–5 audit semantics, gates, safety/portability and completeness. Task 6 evaluates alternative runners from primary documentation only. Task 7 synthesises findings into prioritised, lane-classified proposals and passes a completeness QC. No production code, `justfile`, workflow or pre-existing documentation file is modified at any point.

**Tech Stack:** `just` (CI-pinned 1.58.0; local version recorded by Task 1), shell probes (`just --list/--summary/--dump/--show/--dry-run`, `grep`, `git status`), Markdown report, Context7/official documentation for runner feature claims. No new checker script is created (spec section 8).

**Spec:** `docs/superpowers/specs/2026-12-12-justfile-audit-design.md`

## Global Constraints

- Approach B only: no `verify all`, no E2E, no `dev-setup`, and never execute writing or destructive recipes (`generate`, `format`, `db-reset`, `db-init`, `design-tokens`, `new-capability`, `screenshots`, `demo-video`, `test-e2e`, `test-e2e-file`). `db-reset` is not even dry-run; inspect it with `just --show db-reset`.
- Every finding carries `file:line` evidence at the audited commit and a sequential finding ID (`F-01`, `F-02`, … in order of first appearance in sections 2–5 of the report).
- Spec budget: 24 public recipes (recorded deviation up to 27, `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md` sections 2 and 6). The live count is `just --summary` at the audited commit, never a copied number.
- Governance budget (spec section 8, `docs/_shared/CONSTRAINTS.md:101-106`): each proposal in Task 7 states (1) the concrete failure it prevents, (2) the effort it creates for every future change, (3) the cheaper alternative. Proposals that add a rule, gate, hook or document without those three statements are incomplete.
- Cross-platform support is weighted 30/100 in Task 6 — heavily, but not a hard veto. Runner portability and recipe-body portability are scored as separate columns; Linux-only bodies (`/proc/meminfo`, `nproc`, bash arrays, `trap`) are findings regardless of runner.
- Version facts are recorded, not assumed: CI pins `just-version: "1.58.0"` (`ci.yml:58`); the local `just --version` at audit time goes into the report metadata. Feature claims about any runner (groups, confirm, private recipes, dotenv, dry-run, OS-conditional recipes) require a primary-source citation fetched in Task 6 — no claim from memory.
- Commits are `chore(docs)` (development documentation, hidden type; no `User-visible:` line), each ending with `Assisted-by: OpenCode (<provider/model>)` of the committing agent added via `git commit --trailer`. Nothing is committed before its task review is green; `--no-verify` is forbidden.
- Dispatch rule for Tasks 2–7 if run under subagent-driven execution: every dispatch names its implementer and reviewer models explicitly (local assignment in the coordinator's config); research questions go to `explore`. The coordinator reads every gate output; a probe that was not run is reported as not run.
- Before any heavier probe (`just check`, `just test-docs`) the executor follows the session's heavy-job guidance (`openchamber-heavy`) where applicable and records the ticket/output in the probe log.

## Review Focus

- **Argument with spaces or a `-k` expression** reaches `test-file`, `screenshots`, `demo-video` or `verify {{scope}}`: a reasonable user expects it to survive as one argument. Pinned by Task 2 (unquoted-interpolation verdict per variadic recipe) and Task 4 (`--dry-run` evidence, no execution).
- **`verify` scope semantics**: a user expects `verify` and `verify all` to differ only in E2E breadth, and expects every `AGENTS.md` gate to be inside `verify` or its omission to be deliberate and documented (`check-generated`, `test-docs`, `video-check`). Pinned by Task 3's gate matrix, one row per named gate.
- **Destructive recipe on a wrong environment**: `db-reset` must never be reachable by habit or a stray Enter. Pinned by Task 4 (`[confirm]` analysis; the recipe is shown, never run).
- **Contributor on macOS/Windows runs `just test` or `just dev`**: `/proc/meminfo`, `nproc`, bash shebangs and `trap` must be inventoried completely, each classified portable / extract-to-script / runner-feature. Pinned by Task 4's grep-backed inventory.
- **CI silently diverges from local gates**: `_lint.yml` replicates `check` instead of running it (drift already recorded, issue #1259). Pinned by Task 3 by comparing CI steps to `check`'s recipe dependencies line by line, with the parallel-jobs/reporting trade-off stated before any "just call `just check`" proposal.

---

## File structure

- Create: `docs/superpowers/reports/2026-12-12-justfile-audit.md` — the only file the audit writes. Skeleton and section order are fixed by Task 1; later tasks fill exactly their section.
- Modify: none. `justfile`, workflows, pre-commit config, `TESTING.md`, spec and `AGENTS.md` are read-only evidence. Every correction to them is a Task 7 proposal, not an edit.
- Reference (read-only): `justfile` (320 lines at inventory time), `docs/_shared/CONSTRAINTS.md`, spec sections 2/6/8, `AGENTS.md`, `TESTING.md`, `.github/workflows/*.yml`, `.pre-commit-config.yaml`, root/`web/`/`video/` `package.json`, `scripts/*.py` entry points, `.env.example`, `sonar-project.properties`.

Report skeleton (Task 1 creates it verbatim):

```markdown
# Justfile Audit — 2026-12-12

- Audited commit: <full HEAD sha>
- Local just: <just --version output>
- CI just: 1.58.0 (.github/workflows/ci.yml:58)

## 1. Inventory and probe log
## 2. Per-recipe verdicts
## 3. Gate equivalence and spec conformance
## 4. Safety, portability and determinism
## 5. Completeness: unwrapped and unreferenced entry points
## 6. Runner evaluation
## 7. Prioritised proposals
## Appendix A. Probe outputs
```

### Task 1: Report skeleton, validated inventory, safe probes

**Files:**
- Create: `docs/superpowers/reports/2026-12-12-justfile-audit.md`

**Interfaces:**
- Consumes: `justfile` at HEAD; preliminary static inventory from the spec's "Preliminary evidence" (hypotheses to re-verify, not to copy).
- Produces: report skeleton above; section 1 filled (recipe count from `just --summary`, settings/attributes actually present, probe log with exact commands and exit codes); finding-ID convention `F-01…`; audited-commit and just-version metadata later tasks cite.

- [ ] **Step 1: Create the execution branch in an isolated worktree**

Invoke the `using-git-worktrees` skill. Branch `docs/justfile-audit` from `main` HEAD (which contains the spec and this plan). Record the full HEAD sha; it is the audited commit for the whole report. If the session is already isolated, verify branch and clean tree instead of creating a second worktree.

- [ ] **Step 2: Record the clean-tree baseline**

Run: `git status --porcelain` — Expected: empty output. Any pre-existing change stops the task; the audit never probes on a dirty tree it cannot attribute.

- [ ] **Step 3: Run the read-only inventory probes**

Run and paste verbatim into Appendix A: `just --version`, `just --summary`, `just --list`, `just --dump`, `just --show db-reset`, `just --show test-e2e`.
Expected: `--summary` lists 38 names at the inventory commit (if HEAD moved, record the actual count and treat the delta as finding `F-01` candidate: recipes added/removed since the inventory). `--dump` shows exactly one setting (`set dotenv-load := true`, `justfile:6`) and only `[positional-arguments]` attributes (verify with `just --dump | grep -n '^\['`).

- [ ] **Step 4: Run the two safe live probes**

Run, in order: `just check`, then `just test-docs`. Record exit codes and wall time in the probe log.
Expected: both exit 0 on an unmodified tree. A failure is not fixed and not hidden: it becomes a finding with the failing output quoted, because a red "fast gate" is itself audit evidence. Before each run apply the heavy-job guidance from Global Constraints.

- [ ] **Step 5: Prove the probes wrote nothing**

Run: `git status --porcelain` — Expected: empty (the report file itself is the only intended change and is untracked at this point; exclude its path explicitly: `git status --porcelain -- . ':!docs/superpowers/reports/2026-12-12-justfile-audit.md'`). Re-run `--dry-run` for three non-writing recipes (`test-file`, `lint`, `typecheck`) with a space-containing argument where applicable, e.g. `just --dry-run test-file "app/x.py::test a"`; expected: the printed command shows how the argument is interpolated — quote it in section 1 as probe evidence for Task 2/4.

- [ ] **Step 6: Write section 1 and the skeleton**

Fill metadata and section 1: count, settings, attributes present/absent (`[group]`, `[private]`, `[confirm]`, `[doc]`, `alias`, `_`-helpers, `default` recipe — each present or absent with `--dump` evidence), probe log table (command, exit code, tree clean after?). Leave sections 2–7 as headings only.

- [ ] **Step 7: Commit after review**

```bash
git add docs/superpowers/reports/2026-12-12-justfile-audit.md
git commit --trailer "Assisted-by: OpenCode (<provider/model>)" -m "chore(docs): start justfile audit with validated inventory and probe log"
```

### Task 2: Per-recipe semantic audit (verdict for all 38 recipes)

**Files:**
- Modify: `docs/superpowers/reports/2026-12-12-justfile-audit.md` (section 2 only)

**Interfaces:**
- Consumes: section 1 inventory and probe evidence; `justfile` bodies.
- Produces: one table row per public recipe with verdict from the closed enum — `keep`, `fix`, `merge`, `delete`, `privatise`, `extract-script`, `document-only` — plus finding IDs for every non-`keep` row. Group ordering in the table: setup/dev, gates, tests, E2E/fuzz, DB, generate/misc (the inventory's grouping).

- [ ] **Step 1: Build the row skeleton from live data, not from the inventory**

Generate the recipe list with `just --summary` at the audited commit and create one row per name: `| \`name\` | line | params | delegates to | verdict | findings |`. Line numbers come from `grep -n "^<name>" justfile` at execution time (lines shift; names do not).

- [ ] **Step 2: Apply the per-recipe checklist**

For every recipe check, in this order: (a) parameters — required/optional/default/variadic, quoted or re-split on interpolation (`screenshots`, `demo-video`, `test-file`, `verify {{scope}}` are the known suspects; confirm per recipe); (b) dependencies expressed as body `just …` calls instead of recipe dependencies `:`/`&&`, and what that loses (ordering guarantees, `--dry-run` fidelity, failure attribution); (c) failure semantics — multi-line bodies without shebang rely on just's per-line abort, shebang recipes on their own `set -euo pipefail`; (d) doc comment — `just --list` shows only the last comment line, so fragmentary descriptions (`db-reset`, `fuzz`, `test-docs`, `test-frontend-cov`) are `document-only` findings; (e) naming/grouping — flat list of 38 with no `[group]`; (f) overlap — `check` vs `verify` vs CI replication is Task 3, but intra-justfile duplication (`test-e2e`/`test-e2e-file` rm-rf + trace logic, frontend/video coverage pairs) is decided here; (g) dead or manual-only recipes — re-run the whole-tree reference count excluding `.git`, `node_modules`, `.venv`, `.pytest_cache`, `.superpowers`, `.hypothesis` and the justfile itself, with the `\b` prefix-inflation caveat stated where short names (`test`, `check`, `dev`) absorb hyphenated variants. Known zero-reference candidates to confirm or refute: `format`, `db-shell`, `sonar`; near-zero: `dev-services-stop`.

- [ ] **Step 3: Decide privatisation candidates**

For recipes called only from other recipes (`dev-services`, `dev-api`, `dev-web`, `db-init`, `lint`, `typecheck`, `check-brand`, `check-design-tokens`, `generate` — verify the call graph from bodies), record whether `[private]` would remove them from the public budget count without changing behaviour, and what discoverability that costs. The spec budget counts *public* recipes; this row-level decision is what makes Task 7's count arithmetic possible.

- [ ] **Step 4: Completeness check**

Run:
```bash
missing=0
for r in $(just --summary); do
  grep -q "| \`$r\` |" docs/superpowers/reports/2026-12-12-justfile-audit.md || { echo "MISSING $r"; missing=1; }
done
test "$missing" = 0
```
Expected: exit 0, no `MISSING` lines. Every name from `--summary` has exactly one verdict row.

- [ ] **Step 5: Commit after review**

```bash
git add docs/superpowers/reports/2026-12-12-justfile-audit.md
git commit --trailer "Assisted-by: OpenCode (<provider/model>)" -m "chore(docs): add per-recipe verdicts to justfile audit"
```

### Task 3: Gate equivalence and spec conformance

**Files:**
- Modify: `docs/superpowers/reports/2026-12-12-justfile-audit.md` (section 3 only)

**Interfaces:**
- Consumes: section 2 verdicts for `check`, `verify`, `lint`, `typecheck`, `check-brand`, `check-design-tokens`, `check-generated`, `test-docs`, `video-check`.
- Produces: gate matrix with one row per named gate and a conformance verdict per row; the recipe-budget deviation statement (38 vs 24, deviation recorded only to 27) with its evidence.

- [ ] **Step 1: Build the matrix rows from the normative sources**

Rows: `just check`, `just verify`, `just verify all`, `just test-file`, `just test-e2e-file`, "the capability's E2E leg" (`test-e2e <capability>`), plus every leg the justfile or CI treats as a gate but `AGENTS.md` does not name (`test-docs`, `check-generated`, `video-check`, coverage recipes). Columns: `AGENTS.md` | `justfile` composition | `TESTING.md` | CI workflow:line | pre-commit:line | verdict. Sources: `AGENTS.md:28-32,109,167-168`, `TESTING.md:72-105`, `justfile:66-70,87-92`, `.github/workflows/_lint.yml`, `_test.yml`, `_e2e.yml`, `ci.yml`, `release-gates.yml`, `.pre-commit-config.yaml`.

- [ ] **Step 2: Compare CI against `just check` leg by leg**

List `_lint.yml`'s steps (`just lint`, `just typecheck`, `just check-brand`, `just check-design-tokens`, `just test-docs`, `just check-generated` at current lines) beside `check`'s four recipe dependencies (`justfile:67-70`). Record: `test-docs` and `check-generated` run in CI but are in neither `check` nor `verify`; the comment at `_lint.yml:79-81` records earlier drift (issue #1259) — quote it. State the trade-off explicitly: separate CI jobs give parallelism and per-leg reporting that one `just check` call would lose; any Task 7 proposal must preserve or consciously sacrifice that.

- [ ] **Step 3: Judge each `verify` omission**

For `check-generated` (deliberate per `TESTING.md:95-97`: regeneration needs network via `pnpm dlx`), `test-docs` and `video-check`: verdict `deliberate-and-documented`, `deliberate-but-undocumented`, or `gap`, each with the file:line that documents or fails to document it. Also record `TESTING.md:72` calling `check` "lint and types" while the justfile composes four legs (`justfile:65-70`) — a stale-description finding if confirmed.

- [ ] **Step 4: Measure the spec lists against the live surface**

Transcribe the 24 names from spec section 6 (`2026-10-21-…md:287-292`, including the nonexistent `callers`) into a temp file outside the repo and diff both ways:
```bash
comm -23 <(just --summary | tr ' ' '\n' | sort) <(sort /tmp/opencode/spec6-recipes.txt)
comm -13 <(just --summary | tr ' ' '\n' | sort) <(sort /tmp/opencode/spec6-recipes.txt)
```
Expected: first command lists live recipes the spec omits; second lists spec names that do not exist (`callers`). Then search the spec for any recorded deviation past 27 (`grep -n "Recipes 27\|deviation" docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md`): if none covers 38, the conformance verdict is "budget exceeded without recorded deviation", finding assigned here.

- [ ] **Step 5: Check pre-commit duplication as a gate surface**

Map each `.pre-commit-config.yaml` hook (`:16,24,31,38,54,66,77,85`) to the recipe leg it duplicates (`lint`, `typecheck` web half, `test-frontend-changed`) or deliberately avoids (`check-generated`, per the comment at `:48`). Verdict per hook: justified (runs where just cannot), or drift-prone duplicate to propose consolidating in Task 7.

- [ ] **Step 6: Commit after review**

```bash
git add docs/superpowers/reports/2026-12-12-justfile-audit.md
git commit --trailer "Assisted-by: OpenCode (<provider/model>)" -m "chore(docs): add gate equivalence matrix to justfile audit"
```

### Task 4: Safety, portability and determinism

**Files:**
- Modify: `docs/superpowers/reports/2026-12-12-justfile-audit.md` (section 4 only)

**Interfaces:**
- Consumes: section 1 probe log (dry-run interpolation evidence), section 2 verdicts.
- Produces: complete Linux-only inventory; destructive/mutating recipe inventory with confirmation verdicts; environment/cwd/parallel-safety findings. Every line of evidence is a grep output quoted in the section, not an assertion.

- [ ] **Step 1: Inventory OS-specific constructs**

Run each pattern over `justfile` and quote the hits with line numbers:
```bash
grep -n "/proc/meminfo\|nproc\|trap\|kill \$" justfile
grep -n "^#!/usr/bin/env bash" justfile
grep -n "sed -e\|==\|=\~" justfile
```
Expected hits at inventory time: `/proc/meminfo` in `test` (with `|| echo 0` fallback) and `test-e2e` (without), `nproc`, six bash shebangs, `trap … EXIT`/`wait` in `dev`, POSIX-class `sed` in `dev-setup`. Classify each hit: `portable-as-is`, `extract-to-script`, or `needs-runner-feature` (e.g. OS-conditional recipes / `windows-shell`, availability to be verified in Task 6 — record the dependency, do not pre-judge it).

- [ ] **Step 2: Inventory destructive and mutating recipes**

Run: `grep -n "rm -rf\|DROP DATABASE\|CREATE DATABASE" justfile`. For each hit state what runs, what guards it (echo + `sleep 3` for `db-reset` at `justfile:271-274` vs no guard for `rm -rf test-results`), and whether `[confirm]` or `[private]` fits — without running any of them. Also list working-tree-writing recipes that present as checks (`check-generated` mutates then diffs, `justfile:303-306`).

- [ ] **Step 3: Environment, working-directory and parallelism assumptions**

Record from bodies and `.env.example:136-159`: `dotenv-load` makes `.env` load-bearing (`justfile:6`); port knobs and their defaults (`NARRE_E2E_API_PORT`, `NARRE_E2E_WEB_PORT`, `NARRE_DEV_DB_PORT`, `NARRE_TEST_DB_PORT`); all paths relative with no `[working-directory]`/`[no-cd]` anywhere (verify via `just --dump`); shared mutable paths between recipes (`test-results/` rm-rf'd by both E2E recipes, `fuzz/workdir`, `coverage.xml`, `web/coverage/`, `video/coverage/`) and the free-memory worker race in `test`/`test-e2e`. One finding per assumption that can bite a second concurrent run or a differently-configured machine.

- [ ] **Step 4: Invocation consistency**

Run: `grep -n "python3\|uv run" justfile`. Expected: `uv run` everywhere except bare `python3 scripts/sonar_lcov.py` in `test-frontend-cov`/`test-video-cov` (`justfile:229,262`) and direct `python3 scripts/check_*.py` calls in pre-commit/CI. Verdict per site: silent-stale-interpreter risk or justified (CI image guarantees the interpreter — evidence required, not assumed).

- [ ] **Step 5: Tool pinning gap**

Record: CI pin `1.58.0` with the manual download/cache machinery in `.github/actions/setup/action.yml:18-118`; no local pin (no `.mise.toml`/`.tool-versions`/`.devcontainer` — verify with `ls -a` on the repo root and `grep -rn "just" .github/dependabot.yml`); `scripts/check_pins.py` does not track just (verify by grep); `QUICKSTART.md:16-27` names just without a version or install command. Finding: local/CI version skew (observed 1.51.0 vs 1.58.0) with no minimum-version assertion, while the justfile uses version-sensitive features (`[positional-arguments]`, parameter defaults).

- [ ] **Step 6: Commit after review**

```bash
git add docs/superpowers/reports/2026-12-12-justfile-audit.md
git commit --trailer "Assisted-by: OpenCode (<provider/model>)" -m "chore(docs): add safety and portability findings to justfile audit"
```

### Task 5: Completeness — unwrapped entry points and bypasses

**Files:**
- Modify: `docs/superpowers/reports/2026-12-12-justfile-audit.md` (section 5 only)

**Interfaces:**
- Consumes: sections 2–4 findings (dead recipes already counted there; this task owns the inverse direction).
- Produces: per-entry-point verdict (`wrap`, `leave`, `document`) for every public entry point not reached through a recipe, and every workflow that bypasses its recipe.

- [ ] **Step 1: Enumerate package entry points**

Run:
```bash
python3 -c "import json; [print(f, *json.load(open(f)).get('scripts', {})) for f in ('package.json','web/package.json','video/package.json')]"
```
Expected at inventory time: root has no `scripts`; `web` `start` and `video` `dev` have no just wrapper; all other web/video scripts are wrapped. Confirm or correct each line at execution time; verdict `wrap` only if a user-facing workflow needs it, else `document`.

- [ ] **Step 2: Enumerate `scripts/*.py` without a recipe**

List `scripts/*.py` and mark each as recipe-wrapped, CI-only, pre-commit-only, library-internal or documentation-only, with the referencing file:line. Known unwrapped candidates to confirm or refute: `affected.py` (used inside `test-e2e` and directly by `ci.yml:164,185`, `nightly.yml:86`), `check_pins.py` (`pins.yml:52`), `check_secrets.py` and `check_commit_msg.py` (pre-commit only), `merge_json.py` (git merge driver, `CONTRIBUTING.md:275,277`), `normalize_content.py`, `side_by_side.py`, `stitch_download.py`, `screenshots_decide.py`/`screenshots_pr.py`/`screenshots_publish.py`.

- [ ] **Step 3: Enumerate CI bypasses**

Run: `grep -rn "just " .github/workflows/` plus a per-workflow check for script invocations that duplicate a recipe's body. Known bypass to confirm: `screenshots.yml:97` runs `uv run python -m scripts.screenshots …` directly while `README.md:207` claims the action "uses the same recipe" — statically it uses the same *script*, bypassing the recipe; the finding states which drift that permits. Workflows with no `just` call at all (`mutation.yml`, `pins.yml`, `codeql.yml`, `scorecard.yml`, `release-please.yml` at inventory time) get one verdict line each: justified or `document`.

- [ ] **Step 4: Commit after review**

```bash
git add docs/superpowers/reports/2026-12-12-justfile-audit.md
git commit --trailer "Assisted-by: OpenCode (<provider/model>)" -m "chore(docs): add completeness findings to justfile audit"
```

### Task 6: Runner evaluation and recommendation

**Files:**
- Modify: `docs/superpowers/reports/2026-12-12-justfile-audit.md` (section 6 only)

**Interfaces:**
- Consumes: findings from sections 2–5 (migration surface: 38 recipes, their feature usage, and the Linux-only bodies any switch must also fix).
- Produces: weighted scoring matrix for exactly five candidates — `just` (kept, better used), `mise` tasks, go-task (Taskfile), GNU `make`, `poe` — a recommendation, and the trigger condition that would reverse it. No candidate is installed.

- [ ] **Step 1: Verify every feature claim from primary sources**

Call Context7 (resolve-library, then query-docs) and/or fetch official docs for each candidate's: install/pinning mechanism, dependency semantics (true deps vs sequential calls), grouping, confirmation prompts, private/hidden tasks, documentation strings, dry-run, dotenv loading, OS-conditional tasks or shell selection on Windows, and CI setup action maturity. Record source URL and access date beside each claim in the matrix. Any claim that cannot be sourced is scored as unknown, never assumed. This step exists because the plan deliberately asserts no candidate feature as fact.

- [ ] **Step 2: Score against the locked weights**

Criteria and weights (sum 100): cross-platform execution incl. Windows (30), install/pinning and CI reuse (20), recipe semantics — deps, groups, confirm, private, doc, dry-run, dotenv (20), migration cost for 38 recipes plus CI/doc references (15), familiarity and lock-in risk (15). Score each candidate 0–3 per criterion with a one-line evidence justification; show the weighted arithmetic. `make` is expected to fail the Windows criterion on POSIX-shell grounds — the sourced evidence, not the expectation, goes in the cell. Recipe-body portability (Task 4 inventory) is a separate column: a candidate does not inherit credit for fixing `/proc/meminfo` bodies.

- [ ] **Step 3: Write the recommendation and its trigger**

State one of: stay on `just` (and which unused `just` features the Task 7 proposals then rely on), or switch to candidate X (with the migration outline Task 7 expands). Include the sensitivity sentence: which single weight change, or which future fact (e.g. first Windows contributor, `just` feature stagnation), reverses the recommendation. A switch recommendation explicitly requires owner approval and Lane A routing in Task 7.

- [ ] **Step 4: Commit after review**

```bash
git add docs/superpowers/reports/2026-12-12-justfile-audit.md
git commit --trailer "Assisted-by: OpenCode (<provider/model>)" -m "chore(docs): add runner evaluation to justfile audit"
```

### Task 7: Prioritised proposals and final QC

**Files:**
- Modify: `docs/superpowers/reports/2026-12-12-justfile-audit.md` (section 7 and report polish only)

**Interfaces:**
- Consumes: all findings `F-nn` from sections 2–6, verdicts and the runner recommendation.
- Produces: proposal list `P-01…` (priority order), each with: finding IDs, evidence `file:line`, the exact proposed change, the three spec-section-8 statements (failure prevented / effort for every future change / cheaper alternative), effort (S/M/L), lane (A or B with the routing reason), public-recipe-count delta, proof gate for the later implementation, and owner-decision flag. Ends the audit; implements nothing.

- [ ] **Step 1: Draft proposals in priority order**

Priority semantics: P0 = can lose data, silently pass a gate, or block a contributor class (e.g. unconfirmed `db-reset`, gate drift, Linux-only `test`); P1 = correctness/maintainability defects with a workaround (quoting, dead recipes, stale docs, version skew); P2 = polish (grouping, doc fragments). Every finding from sections 2–5 maps to at least one proposal or an explicit `accept` with a one-line reason — the QC in Step 3 checks this mechanically.

- [ ] **Step 2: Branch the proposal set on the Task 6 recommendation**

If the recommendation is "stay on `just`": proposals cover `[group]`/`[private]`/`[confirm]` adoption, real recipe dependencies where they earn it, extracting `test`/`test-e2e` worker logic into a Python script (portable under any runner), local version pinning, and recording the recipe-budget deviation in the spec (or the reduction path to 24, using Task 2's privatisation/merge/delete verdicts — show the arithmetic: starting count, minus privatised, minus deleted, minus merged, equals proposed count). If the recommendation is "switch": the fully-specified proposals cover the migration as its own Lane A outline (per-candidate file mapping, CI setup change, doc sweep), and the `just`-hardening items are demoted to a short "if staying" list. Either way, spec/`TESTING.md` list corrections (`callers`, the "lint and types" description) appear as their own proposals, never as silent edits.

- [ ] **Step 3: Run the completeness QC**

```bash
# every recipe from --summary has a verdict row (Task 2 check, re-run)
missing=0
for r in $(just --summary); do
  grep -q "| \`$r\` |" docs/superpowers/reports/2026-12-12-justfile-audit.md || { echo "MISSING $r"; missing=1; }
done
test "$missing" = 0
# every finding is referenced by at least one proposal or an accept line
grep -o "F-[0-9][0-9]" docs/superpowers/reports/2026-12-12-justfile-audit.md | sort -u | wc -l
git status --porcelain
git diff --stat main...HEAD
```
Expected: no `MISSING` lines; the finding count printed equals the count of distinct `F-nn` IDs assigned in sections 2–5 (recount by hand against the section headings); `git status` shows only the report; `git diff --stat main...HEAD` lists only `docs/superpowers/reports/2026-12-12-justfile-audit.md` (the spec and plan landed on `main` before this branch). Fix gaps in the report before committing — a finding without a proposal or an explicit accept fails the task.

- [ ] **Step 4: Final read-through**

Read the report top to bottom once: metadata (commit, versions) still accurate, no claim contradicts its quoted probe output, weights in section 6 sum to 100, proposal count arithmetic in Step 2 matches section 2's verdicts. Correct in place; do not add new findings at this stage (a late finding goes back to its owning section with its ID, then Step 3 re-runs).

- [ ] **Step 5: Commit after review**

```bash
git add docs/superpowers/reports/2026-12-12-justfile-audit.md
git commit --trailer "Assisted-by: OpenCode (<provider/model>)" -m "chore(docs): complete justfile audit with prioritised proposals"
```