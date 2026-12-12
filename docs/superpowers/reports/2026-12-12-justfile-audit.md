# Justfile Audit — 2026-12-12

- Audited commit: 02f125276f01e6a0e02d0719d8631b94907cf2f5
- Local just: just 1.51.0
- CI just: 1.58.0 (.github/workflows/ci.yml:58)

## 1. Inventory and probe log

Every number in this section was re-derived from live probe output at the
audited commit above (branch `docs/justfile-audit`, verified before any
probe). The preliminary inventory numbers in the spec
(`docs/superpowers/specs/2026-12-12-justfile-audit-design.md`, "Preliminary
evidence") were treated as hypotheses to re-verify, not copied. Where live
output differs from a preliminary expectation, the live output is recorded
and the difference is noted.

Baseline, before any probe: `git branch --show-current` →
`docs/justfile-audit`, `git rev-parse HEAD` →
`02f125276f01e6a0e02d0719d8631b94907cf2f5`, and
`git status --porcelain` → empty output (clean tree, exit 0).

### Validated inventory

- **Recipe count: 38.** Re-derived from `just --summary` at the audited
  commit: `just --summary | tr ' ' '\n' | grep -c .` → `38`, and
  `just --summary | wc -w` → `38`. This matches the preliminary count of
  38, so there is no count delta and no `F-01` candidate from a delta
  (see the finding-ID convention below). The verbatim `--summary` and
  `--list` outputs are in Appendix A.
- **Settings: exactly one.** `just --dump | grep -n '^set '` →
  `6:set dotenv-load` (one line). The source is
  `justfile:6`: `set dotenv-load := true`. Note the live-output
  difference: the brief/spec expectation quoted the setting in its source
  form (`set dotenv-load := true`); `just --dump` at local just 1.51.0
  normalises it to `set dotenv-load`. The count (one setting) is
  unaffected; the quoted `--dump` text in Appendix A shows the
  normalised form.
- **Attributes present:** only `[positional-arguments]`, four times.
  `just --dump | grep -n '^\['` → lines 106, 198, 282, 318 of the dump
  (the same line numbers in `justfile`), immediately before
  `embed-eval` (justfile:107), `test-e2e-file` (justfile:199),
  `db-revision` (justfile:283) and `sonar` (justfile:319).

| Construct | Present? | Evidence (`just --dump` / `justfile`) |
| --- | --- | --- |
| `[positional-arguments]` | present, 4× | `just --dump \| grep -n '^\['` → 106, 198, 282, 318 (`embed-eval`, `test-e2e-file`, `db-revision`, `sonar`) |
| `[group]` | absent | `just --dump \| grep -n '^\[group'` → no match |
| `[private]` | absent | `just --dump \| grep -n '^\[private'` → no match |
| `[confirm]` | absent | `just --dump \| grep -n '^\[confirm'` → no match |
| `[doc]` | absent | `just --dump \| grep -n '^\[doc'` → no match |
| `alias` | absent | `just --dump \| grep -n '^alias'` → no match |
| `_`-prefixed helpers | absent | Header at `justfile:2` promises "private helpers start with `_`", but no name in `just --summary` starts with `_` and `just --dump \| grep -n '^_'` → no match |
| `default` recipe | absent (explicit) | No recipe named `default` in `just --summary`; no `^default` line in `just --dump` or `justfile`. Bare `just` was not run: the first recipe in the file is `dev-services` (`justfile:9`), which would start Docker services, so no live default-recipe probe was made |

### Probe log

Only the allowed safe probes were run: the read-only inventory probes
(`--version`, `--summary`, `--list`, `--dump`, `--show`), the attribute
grep on `--dump`, the two live probes `just check` and `just test-docs`
(in that order), a clean-tree check after the live probes, three
`--dry-run` probes for non-writing recipes, and a final clean-tree check.
`db-reset` was inspected with `just --show db-reset` only — never run,
not even dry-run. No writing or destructive recipe was executed, and
bare `just` was never run.

Heavy-job note (plan Global Constraints): the `openchamber-heavy` CLI
existed on PATH in this session (`command -v openchamber-heavy` →
`/home/kiesow/.nvm/versions/node/v24.16.0/bin/openchamber-heavy`), but
no ticket was taken for the two heavier probes. The coordinator granted a
waiver for the already-run probes: re-running `just check` solely to mint
a ticket was not required, and no ticket exists for these runs. For the
record: the two probes were run sequentially in the foreground, timed
with integer-second wall clocks, with stdout/stderr captured (and the
`just check` warnings quoted below).

| # | Command | Exit | Wall time | Tree clean after? |
| ---: | --- | ---: | --- | --- |
| 1 | `git status --porcelain` (baseline) | 0 | — | clean (empty output) |
| 2 | `just --version` | 0 | 0s | clean (verified cumulatively at row 11) |
| 3 | `just --summary` | 0 | 0s | clean (verified cumulatively at row 11) |
| 4 | `just --list` | 0 | 0s | clean (verified cumulatively at row 11) |
| 5 | `just --dump` | 0 | 0s | clean (verified cumulatively at row 11) |
| 6 | `just --show db-reset` | 0 | 0s | clean (verified cumulatively at row 11) |
| 7 | `just --show test-e2e` | 0 | 0s | clean (verified cumulatively at row 11) |
| 8 | `just --dump \| grep -n '^\['` | 0 | — | clean (read-only grep on probe output) |
| 9 | `just check` | 0 | 41s | clean (verified at row 11) |
| 10 | `just test-docs` | 0 | 3s | clean (verified at row 11) |
| 11 | `git status --porcelain` (after live probes) | 0 | — | clean (empty output) |
| 12 | `just --dry-run test-file "app/x.py::test a"` | 0 | — | clean (verified at row 15) |
| 13 | `just --dry-run lint` | 0 | — | clean (verified at row 15) |
| 14 | `just --dry-run typecheck` | 0 | — | clean (verified at row 15) |
| 15 | `git status --porcelain -- . ':!docs/superpowers/reports/2026-12-12-justfile-audit.md'` (after dry-runs) | 0 | — | clean (empty output) |

Both live probes exited 0 on the unmodified tree, as expected, so no
failure finding arises from them in Task 1. `just test-docs` reported
`845 passed in 2.03s` (pytest's own timing) inside its 3s wall time.

#### `just check` output warnings (evidence for Tasks 3 and 4)

Exit 0 is not the whole record for `just check`: its `lint` leg's Biome
output contained warnings. The verbatim Biome segment from the captured
probe output is quoted here so the evidence is in the report rather than
only in an ephemeral temp file. This is marked as evidence for Tasks 3
and 4 (gate equivalence / safety and determinism); no `F-` ID is
assigned in Task 1, per the convention above.

```text
/home/kiesow/projects/narrare/biome.json:2:14 deserialize ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

  i The configuration schema version does not match the CLI version 2.6.8
  
    1 │ {
  > 2 │   "$schema": "https://biomejs.dev/schemas/2.6.6/schema.json",
      │              ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    3 │   "vcs": { "enabled": true, "clientKind": "git", "useIgnoreFile": true },
    4 │   "files": {
  
  i   Expected:                     2.6.8
      Found:                        2.6.6
  
  
  i Run the command biome migrate to migrate the configuration file.
  

/home/kiesow/projects/narrare/web/lib/api/schema.d.ts project  INTERNAL  ━━━━━━━━━━━━━━━━━━━━━━━━━━━

  ! Biome encountered an unusually large number of types and reached the limit of 200,000.
    
    Either you are analyzing very large files (did you make sure to exclude your build/ or dist/ folder?), or you've encountered a bug in Biome.
    
    Please follow these instructions to discover if you are accidentally analyzing large files and what to do about them in the relative guide.
  
  i In the meantime, you can force this file to be ignored using a `!!` pattern in the files.includes option in your configuration file.
  
  i Refer to the documentation for more information.
  
  i If you think this is a bug, please report it and include the following information:
  
  - source code of the file;
  - how the file is imported in the project (by a test file, a dependency, etc.);
  - if and how the file/folder is excluded.
  
  ! Failing to provide this information won't allow the team to fix the issue.
  
  ! This diagnostic was derived from an internal Biome error. Potential bug, please report it if necessary.
  

biome.json:2:14 deserialize ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

  i The configuration schema version does not match the CLI version 2.6.8
  
    1 │ {
  > 2 │   "$schema": "https://biomejs.dev/schemas/2.6.6/schema.json",
      │              ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    3 │   "vcs": { "enabled": true, "clientKind": "git", "useIgnoreFile": true },
    4 │   "files": {
  
  i   Expected:                     2.6.8
      Found:                        2.6.6
  
  
  i Run the command biome migrate to migrate the configuration file.
  

Checked 300 files in 3s. No fixes applied.
Found 1 info.
```

In short: exit 0, but with a `biome.json:2:14` schema mismatch (declared
`2.6.6`, CLI `2.6.8`), an internal Biome diagnostic on
`web/lib/api/schema.d.ts` ("reached the limit of 200,000 … Potential
bug"), and a closing `Found 1 info.` after `Checked 300 files in 3s.`
No failure finding arises from the exit status; the warnings are the
evidence recorded here.

### Dry-run interpolation evidence (for Tasks 2 and 4)

`just --dry-run test-file "app/x.py::test a"` (exit 0) printed, on
stderr:

```text
uv run pytest app/x.py::test a -v
```

The space-containing argument `app/x.py::test a` reaches the printed
command unquoted, i.e. as two shell words (`app/x.py::test` and `a`)
rather than one argument. This is recorded here as probe evidence only;
the per-recipe verdict and any finding ID belong to Tasks 2 and 4.

For completeness, the other two dry-runs (both exit 0) printed:

```text
$ just --dry-run lint
uv run ruff check app scripts e2e
uv run ruff format --check app scripts e2e
pnpm exec biome lint --error-on-warnings

$ just --dry-run typecheck
uv run pyright
pnpm --dir web typecheck
```

### Finding-ID convention

Findings in sections 2–5 carry sequential IDs `F-01`, `F-02`, … in order
of first appearance, never reused. Task 1 assigns no finding ID: the
re-derived recipe count (38) matches the preliminary inventory, so there
is no count-delta candidate, and both live probes exited 0.

## 2. Per-recipe verdicts

One row per public recipe (38 at the audited commit), built from live
data, not from the preliminary inventory: names from `just --summary`
at BASE `914446831406350f997c7a752724a4857552989a` (38 names, verified
in Task 1 section 1 and re-run here), line numbers from
`grep -n "^<name>" justfile` at execution time. The justfile is
byte-identical between the audited commit `02f125276` named in the
report header and BASE (`git diff 02f125276 91444683 -- justfile` is
empty; the only BASE delta is this report), so every `justfile:<line>`
below is evidence at both commits. Static audit only: no recipe was
executed for this section; `just --show <recipe>` (read-only) was used
to confirm bodies alongside the source.

Verdicts use the closed enum (`keep`, `fix`, `merge`, `delete`,
`privatise`, `extract-script`, `document-only`). Finding IDs are assigned in order of first appearance scanning
the table top to bottom (setup/dev, gates, tests, E2E/fuzz, DB,
generate/misc; justfile order within each group) and are defined
after the reference counts. A row lists every finding that touches
it; the verdict names the primary action. In particular a
document-only finding cited on a row whose verdict is stronger
(`privatise`, `merge`, `extract-script`, `fix`) means the doc
defect is real but rides along with the primary fix; the five rows
whose only defect is the doc comment carry verdict
`document-only`. `keep` rows carry no finding.

Public-count effect of this section's verdicts, for Task 7's
arithmetic: `privatise` hides 5 recipes, `delete` removes 4, `merge`
folds one pair into one (−1), total 38 → 28 public recipes. That is
still above the spec budget of 24 and its recorded-deviation cap of
27, so Task 7 must close a further gap of 1–4 (the privatisation
rejections recorded in the findings below are the obvious
candidates, each with a stated cost) or record a larger deviation. Remaining defences of the status
quo are per-row below.

### Cross-cutting checklist results (no per-row verdict change)

- (b) Composition style. No recipe uses recipe dependencies: every
  header in `justfile` ends at the colon with no dependency list and
  no `&&` anywhere. Composition is body `just …` calls (check,
  verify, dev, dev-setup, db-reset, check-generated). Where
  conversion to dependencies is behaviour-preserving it is the
  body-call finding below; where body calls are load-bearing (parallel backgrounding in `dev`,
  post-step sequencing in `dev-setup`/`db-reset`) the row stays
  `keep` and the body-call finding below records why.
- (c) Failure semantics. All six shebang recipes carry
  `set -euo pipefail` as their second line (`dev-api` justfile:28,
  `dev` :41, `test` :127, `test-e2e` :169, `test-e2e-file` :201,
  `check-generated` :302), read from `just --show` bodies. The other
  multi-line recipes rely on just's per-line abort (first failing
  line stops the recipe), which is sound for sequential legs. Two
  qualifications, neither verdict-changing here (deepened in
  section 4): `dev-setup`'s first logical line (justfile:50-58) is
  one shell invocation chained with `;` — informational Node-version
  probing whose failures are swallowed by design (`|| true` guards,
  lines 50, 52); `db-reset` runs DROP and CREATE as separate logical
  lines (justfile:273-276), so a failure between them leaves no dev
  database until the next `db-init`.
- (d) Doc comments. `just --list` shows only the last comment line
  above a recipe. Nine descriptions are sentence fragments and two
  are complete but misleading summaries (they describe tracing, not
  purpose). All eleven are covered by the doc-fragment finding
  below.
- (e) Naming/grouping. The 38 recipes are one flat list with no
  `[group]` attribute (Task 1 section 1 inventory), and the header
  promise at justfile:2 ("private helpers start with `_`") has no
  `_` recipe to its name. Prefix families (`check-*`, `test-*`,
  `dev-*`, `db-*`) are the de facto grouping. Recorded here as an
  observation against Task 1's evidence; no row verdict changes,
  and the `[group]` remedy belongs to section 7 (it does not change
  the public count).

### Setup/dev

| Recipe | Line | Params | Delegates to | Verdict | Findings |
| --- | --- | --- | --- | --- | --- |
| `dev-services` | 9 | — | leaf: docker compose up | privatise | F-01 |
| `dev-services-stop` | 13 | — | leaf: docker compose down | delete | F-02 |
| `dev-api` | 26 | — | leaf: uvicorn via uv run | privatise | F-01 |
| `dev-web` | 35 | — | leaf: pnpm dev | privatise | F-01, F-03 |
| `dev` | 39 | — | just dev-services, dev-api &, dev-web & (body) | keep | — |
| `dev-setup` | 49 | — | just dev-services:62, db-init:63 after sync/install/hooks | keep | — |

### Gates

| Recipe | Line | Params | Delegates to | Verdict | Findings |
| --- | --- | --- | --- | --- | --- |
| `check` | 66 | — | just lint, typecheck, check-brand, check-design-tokens (body) | fix | F-04 |
| `check-brand` | 73 | — | scripts.brand_assets --check | privatise | F-01 |
| `check-design-tokens` | 81 | — | scripts.export_design_tokens --check | privatise | F-01 |
| `verify` | 87 | scope="affected" | just check, test, test-frontend, build, test-e2e (body) | fix | F-04, F-05 |
| `lint` | 95 | — | leaf: ruff check, ruff format --check, biome lint | keep | — |
| `typecheck` | 101 | — | leaf: pyright, web typecheck | keep | — |
| `check-generated` | 300 | — | just generate (body call in shebang), then git compare | fix | F-04 |

### Tests

| Recipe | Line | Params | Delegates to | Verdict | Findings |
| --- | --- | --- | --- | --- | --- |
| `embed-eval` | 107 | *args, [positional-arguments] | scripts.embedding_eval "$@" | keep | — |
| `test` | 125 | workers="" | leaf: pytest with xdist worker sizing | keep | — (portability: F-17, §4) |
| `test-file` | 146 | file (required) | leaf: pytest with {{file}} | fix | F-05 |
| `test-cov` | 151 | — | leaf: pytest --cov --cov-branch (serial) | document-only | F-03 |
| `test-docs` | 157 | — | leaf: pytest --noconftest (3 files) | document-only | F-03 |
| `test-frontend` | 217 | — | leaf: pnpm test | keep | — |
| `test-frontend-cov` | 227 | — | pnpm test:coverage, then python3 scripts/sonar_lcov.py | merge | F-03, F-06, F-07 |
| `test-frontend-changed` | 233 | — | leaf: vitest run --changed HEAD | document-only | F-03 |
| `video-check` | 249 | — | leaf: pyright, biome, tsc, vitest (video/) | keep | — |
| `test-video-cov` | 260 | — | pnpm test:coverage, then python3 scripts/sonar_lcov.py video | merge | F-03, F-06, F-07 |

### E2E/fuzz

| Recipe | Line | Params | Delegates to | Verdict | Findings |
| --- | --- | --- | --- | --- | --- |
| `test-e2e` | 167 | scope="affected" workers="" | scripts.affected, then pytest -m e2e | extract-script | F-03, F-08 |
| `test-e2e-file` | 199 | *args, [positional-arguments] | exec pytest "$@" | extract-script | F-03, F-08 |
| `fuzz` | 212 | seconds="300" | scripts.fuzz_archive with -max_total_time={{seconds}} | document-only | F-03, F-05 |

### DB

| Recipe | Line | Params | Delegates to | Verdict | Findings |
| --- | --- | --- | --- | --- | --- |
| `db-init` | 265 | — | leaf: app.kernel.db.init | keep | — |
| `db-reset` | 270 | — | drop/create, then just db-init:277 | fix | F-03, F-09 |
| `db-revision` | 283 | message (required), [positional-arguments] | alembic revision -m "$1" | document-only | F-03 |
| `db-shell` | 288 | — | leaf: psql via compose exec | delete | F-02 |

### Generate/misc

| Recipe | Line | Params | Delegates to | Verdict | Findings |
| --- | --- | --- | --- | --- | --- |
| `design-tokens` | 77 | — | scripts.export_design_tokens | keep | — |
| `format` | 111 | — | leaf: ruff check --fix, ruff format | delete | F-02 |
| `build` | 237 | — | leaf: pnpm build | keep | — |
| `screenshots` | 241 | *args | scripts.screenshots with {{args}} | fix | F-10 |
| `demo-video` | 245 | *args | scripts.demo_video_cli with {{args}} | fix | F-10 |
| `generate` | 292 | — | scripts.generate_capabilities, export_openapi, web generate | keep | — |
| `new-capability` | 314 | name (required) | scripts.new_capability with {{name}} | fix | F-05 |
| `sonar` | 319 | *args, [positional-arguments] | scripts.sonar "$@" | delete | F-02 |

### Reference counts (checklist g)

Method, reusable by Tasks 3 and 5. Whole-tree line counts of the
`just <name>` form at BASE (tree identical to the audited commit
except this report, see above), excluding `.git`, `node_modules`,
`.venv`, `.pytest_cache`, `.superpowers`, `.hypothesis` and
`justfile` itself, counted with ripgrep (`rg --hidden` plus explicit
`--glob` exclusions; ripgrep additionally respects `.gitignore`,
which on a clean checkout subsumes `node_modules/`, `.venv/`,
`.pytest_cache/` and `.hypothesis/` — `.superpowers/` is locally
ignored only, hence the explicit glob). One further exclusion:
`docs/superpowers/reports/2026-12-12-justfile-audit.md` itself.
Task 1 added that file after the audited commit and its Appendix A
quotes the justfile verbatim, so counting it would manufacture
references (under the brief's exclusion list alone, `sonar` reads 2,
both lines inside Appendix A; excluding the report it reads the
true 0). Counts are lines containing a match, not occurrences.

Two patterns per recipe: the brief's `\b` form
(`rg -e 'just <name>\b'`) and an exact-token form
(`rg --pcre2 -e 'just <name>(?!\w|-)'`, next character neither word
character nor hyphen). They differ only where one recipe name is a
hyphenated prefix of another: `test` absorbs every `test-*`
reference under `\b` (980 vs 101 exact), `check` absorbs `check-*`
(528 vs 447), `dev` absorbs `dev-*` (33 vs 11), `test-e2e` absorbs
`test-e2e-file` (292 vs 210) and `test-frontend` absorbs
`test-frontend-*` (111 vs 101). The `\b` prefix-inflation caveat
therefore applies to those five names; the exact-token column is
the one cited in findings. All other recipes read identically under
both patterns. Per-recipe form (re-run at BASE):

```bash
rg -n --hidden --glob '!.git/**' --glob '!node_modules/**' \
  --glob '!.venv/**' --glob '!.pytest_cache/**' \
  --glob '!.superpowers/**' --glob '!.hypothesis/**' \
  --glob '!justfile' \
  --glob '!docs/superpowers/reports/2026-12-12-justfile-audit.md' \
  -e 'just <name>\b' . | wc -l
rg -n --pcre2 --hidden --glob '!.git/**' --glob '!node_modules/**' \
  --glob '!.venv/**' --glob '!.pytest_cache/**' \
  --glob '!.superpowers/**' --glob '!.hypothesis/**' \
  --glob '!justfile' \
  --glob '!docs/superpowers/reports/2026-12-12-justfile-audit.md' \
  -e 'just <name>(?!\w|-)' . | wc -l
```

| Recipe | Exact-token lines | `\b` lines |
| --- | ---: | ---: |
| `build` | 55 | 55 |
| `check` | 447 | 528 |
| `check-brand` | 4 | 4 |
| `check-design-tokens` | 4 | 4 |
| `check-generated` | 125 | 125 |
| `db-init` | 10 | 10 |
| `db-reset` | 29 | 29 |
| `db-revision` | 44 | 44 |
| `db-shell` | 0 | 0 |
| `demo-video` | 38 | 38 |
| `design-tokens` | 3 | 3 |
| `dev` | 11 | 33 |
| `dev-api` | 2 | 2 |
| `dev-services` | 10 | 10 |
| `dev-services-stop` | 1 | 1 |
| `dev-setup` | 9 | 9 |
| `dev-web` | 4 | 4 |
| `embed-eval` | 21 | 21 |
| `format` | 0 | 0 |
| `fuzz` | 7 | 7 |
| `generate` | 277 | 277 |
| `lint` | 13 | 13 |
| `new-capability` | 3 | 3 |
| `screenshots` | 9 | 9 |
| `sonar` | 0 | 0 |
| `test` | 101 | 980 |
| `test-cov` | 18 | 18 |
| `test-docs` | 34 | 34 |
| `test-e2e` | 210 | 292 |
| `test-e2e-file` | 88 | 88 |
| `test-file` | 522 | 522 |
| `test-frontend` | 101 | 111 |
| `test-frontend-changed` | 4 | 4 |
| `test-frontend-cov` | 6 | 6 |
| `test-video-cov` | 5 | 5 |
| `typecheck` | 36 | 36 |
| `verify` | 229 | 229 |
| `video-check` | 43 | 43 |

Zero-reference hypotheses from the brief, re-run: `format` 0 and
`db-shell` 0 confirmed under both patterns; `sonar` 0 confirmed once
the audit report's self-quotation is excluded (2 before exclusion,
both Appendix A lines quoting justfile:317/320 — the preliminary
"zero" claim in the design spec is correct for the audited tree);
`dev-services-stop` 1 confirmed (the single historical usage at
`docs/superpowers/plans/2026-11-05-github-followups.md:271`).

### Findings

**F-01 — Internal composition legs belong behind `[private]`
(`dev-services`, `dev-api`, `dev-web`, `check-brand`,
`check-design-tokens`).** Internal call sites (body calls, this
justfile): `dev-services` ← `dev` (justfile:42) and `dev-setup`
(:62); `dev-api` ← `dev` (:43); `dev-web` ← `dev` (:44);
`check-brand` ← `check` (:69); `check-design-tokens` ← `check`
(:70). No `[private]` attribute exists anywhere (Task 1 section 1),
so all five spend public-budget slots. External exact-token
references are thin and mostly non-instructional: `dev-services` 10
(plans plus `docs/demos/README.md:42`, which does instruct running
it before a demo capture — the one genuine discoverability cost,
paid by rewording that line and the `screenshots` comment at
justfile:240 to the compose command); `dev-api` 2
(`.env.example:141` comment describing behaviour, one historical
plan); `dev-web` 4 (behaviour comments at `web/vite.config.ts:29`
and `app/kernel/testing/stack.py:510`, historical plans);
`check-brand` 4 and `check-design-tokens` 4, each including one
direct CI invocation (`.github/workflows/_lint.yml:84` and `:88`
`run: just check-brand` / `run: just check-design-tokens`).
Caveat: this is a static audit and `[private]` name-invocation
semantics were not probed (only read-only probes were allowed), so
Task 7 must confirm at implementation time that an explicitly named
private recipe still runs — if it does not, the two CI legs must be
repointed (direct script commands or a `just check` leg split)
before privatising. Discoverability cost if confirmed: the five
names leave `--list`/`--summary`; the documented entry points
become `just dev`, `just dev-setup` and `just check`, which already
compose them. Considered and rejected for the other four Step-3
candidates, each `keep` above: `db-init` (named walked step at
`docs/dev/QUICKSTART.md:49`, manual scratch-database instruction at
`CONTRIBUTING.md:161`, 10 external references); `lint` (13
references including direct CI run `.github/workflows/_lint.yml:75`
and contract assertions at `app/kernel/tests/test_ci_contracts.py:419`);
`typecheck` (36 references including CI run `_lint.yml:77`, called
a standing gate at `scripts/tests/test_coverage_scope.py:32`);
`generate` (277 references; instruction text `just generate` is
embedded in generator output and error messages, e.g.
`scripts/generate_capabilities.py:409,545,1386`, so hiding it would
falsify live user-facing instructions). Privatising any of those
four remains available to Task 7 as budget arithmetic, at the costs
stated here.

**F-02 — Zero/near-zero-reference wrappers to delete (`format`,
`db-shell`, `sonar`, `dev-services-stop`).** Evidence is the
reference table above: `format` 0, `db-shell` 0, `sonar` 0
exact-token and `\b` lines outside `justfile` (and outside this
report's self-quotation); `dev-services-stop` 1, the historical
plan line `docs/superpowers/plans/2026-11-05-github-followups.md:271`
(its only other mentions are inventory lists, e.g. the v2 spec at
`docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md:287,290`,
which a deletion proposal must update). All four bodies are
one/two-line wrappers whose targets survive deletion:
`format` (justfile:112-113) wraps `ruff check --fix` + `ruff format`
over `app scripts e2e` — note it has no Biome fix leg, asymmetric
with `lint` (justfile:95-98) — replacement is the two `uv run ruff`
commands verbatim; `db-shell` (:289) wraps one
`docker compose … exec postgres psql -U narrare -d narrare_v2_dev`
line; `sonar` (:320) wraps `scripts.sonar`, which stays runnable as
`uv run python -m scripts.sonar …` (the wrapper's own
`[positional-arguments]`/`"$@"` pattern at :318-320 is correct —
deletion grounds are disuse, not defect); `dev-services-stop`
(:14) wraps `docker compose … down`, the stop half of the
`dev-services` pair whose start half is privatised under F-01 —
deleting the stop wrapper makes the pair asymmetric in `--list`,
but with one historical reference in the tree the symmetry is
theoretical; Task 7 may keep it as a deliberate exception and
record why. `format`'s deletion also removes the only fix-mode
entry point; if the owner wants one kept, that is a `keep` +
asymmetry decision for section 7, not a silent default.

**F-03 — `just --list` descriptions are fragments or misleading
summaries (11 recipes).** Only the last comment line above a recipe
is shown, and in these eleven the last line is not a summary:
`dev-web` (comment justfile:33-34, list shows "NARRE_E2E_WEB_PORT
itself, no flag needed here."); `test-cov` (:149-150, "Both roots,
like `test`." — elliptical rather than broken, included for
uniformity); `test-docs` (:154-156, "app/kernel/tests/
conftest.py out — these file-only tests need no fixtures.");
`test-frontend-cov` (:220-226, "web/x), the form sonar-scanner
documents; …"); `test-frontend-changed` (:231-232, "frontend work,
mirroring the pre-commit hook. …"); `test-video-cov` (:255-259,
"`test-frontend-cov` produces for web/."); `fuzz` (:209-211,
"fuzz/workdir/ and fuzz/crash-*."); `db-reset` (:268-269,
"db-init ends in."); `db-revision` (:279-281, "NARRE_DATABASE_URL
or NARRE_DEV_DB_PORT reaches alembic unchanged."). Two further
recipes show complete sentences that summarise the wrong thing:
`test-e2e` (:160-166, list line is the tracing sentence at :166,
purpose at :164) and `test-e2e-file` (:193-197, list line :197,
purpose at :193-195). Remedy sketch for section 7: reorder each
comment block so the summary sentence is last (zero-behaviour
`document-only` change), or adopt the `[doc("…")]` attribute
(absent today, Task 1 section 1) where reordering would bury
load-bearing detail; either way `--list` must show purpose first.

**F-04 — Composition by body `just …` calls instead of recipe
dependencies (`check`, `verify`, `check-generated`).** No recipe
uses `:` dependency lists or `&&` (see cross-cutting (b)). The
convertible sites: `check` body-calls its four legs
(justfile:67-70), `verify` body-calls five legs including
`test-e2e {{scope}}` (:88-92), `check-generated` body-calls
`just generate` mid-shebang before its git comparison (:303).
Sequencing is currently shell sequencing inside nested `just`
processes: order holds (a failing leg aborts its own recipe and the
parent line), but the dependency graph is invisible to just-level
tooling (`--summary`/`--list` consumers, completion, any future
grouping), failure attribution names the inner recipe rather than
the parent's leg list, and a parent `--dry-run` prints composition
lines (`just lint`, …) rather than the expanded leg commands in
one place (Task 1 section 1 dry-ran only leaf recipes `lint` and
`typecheck`). Conversion to dependency syntax (`check: lint
typecheck check-brand check-design-tokens`, …, and
`check-generated: generate` with the comparison staying in the
body) preserves sequential order and failure abort while restoring
graph visibility and single-place dry-run expansion. Explicit
exceptions, not part of this finding: `dev` (justfile:42-44) needs
`&` backgrounding plus trap/wait, which dependencies cannot
express; `dev-setup` (:62-63) needs services/schema after
sync/install/hooks (dependencies run before the body, and
`db-init` needs the synced environment); `db-reset` (:277) needs
`db-init` after drop/create. Gate-equivalence consequences
(`check` vs `verify` vs CI replication) are Task 3's; this finding
decides only the intra-justfile mechanism.

**F-05 — Single-value parameters interpolated unquoted (`verify`
scope, `test-file` file, `fuzz` seconds, `new-capability` name).**
Just substitutes `{{…}}` textually, so an unquoted value containing
whitespace is re-split by the shell into several words. Sites:
`verify` justfile:92 (`just test-e2e {{scope}}`, contrast the
quoted `"{{scope}}"` inside `test-e2e` at :176); `test-file` :147
(`uv run pytest {{file}} -v`); `fuzz` :214
(`-max_total_time={{seconds}}` embedded in a flag token);
`new-capability` :315 (`scripts.new_capability {{name}}`).
Tier 1, proven: `test-file` — Task 1 section 1 dry-ran
`just --dry-run test-file "app/x.py::test a"` and the printed
command was `uv run pytest app/x.py::test a -v` (two shell words),
so a parametrised node id with a space cannot be addressed today;
`test-file` is a named inner-loop gate (`AGENTS.md:28`). Tier 2,
latent: the other three have single-token valid domains (scope is
`affected`/`all`/a capability name, seconds is numeric, name is a
capability slug — `db-revision`'s message shows the intended
handling at justfile:283-285 via `[positional-arguments]` and
`"$1"`), so breakage needs out-of-domain input; flagged because
the fix is one pair of quotes each and the pattern should not
depend on callers staying in-domain. Correct quoted exemplars
inside shebangs: `test` workers `"{{workers}}"` (justfile:128),
`test-e2e` workers/scope (:175-176). Remedy sketch: quote each
site (`just test-e2e "{{scope}}"`, `pytest "{{file}}"`,
`-max_total_time="{{seconds}}"`, `scripts.new_capability "{{name}}"`);
no parameter or name changes.

**F-06 — Frontend/video coverage pair duplicates one body
(`test-frontend-cov`, `test-video-cov`).** Bodies differ only in
project directory and the lcov path/prefix argument:
`test-frontend-cov` (justfile:227-229) runs
`pnpm --dir web test:coverage` then the normaliser with default
prefix `web`; `test-video-cov` (:260-262) runs the `video/`
twin with explicit prefix `video` (normaliser contract at
`scripts/sonar_lcov.py:21-22`). Both are CI-invoked by name
(`.github/workflows/ci.yml:497` and `:619`), so merging into one
parametrised recipe (e.g. a target argument defaulting to today's
frontend behaviour) touches those two call sites and trades a
`-1` public slot plus a single fix site for F-07 against a
parameter branch in a two-line body. The merge is proposed, not
assumed free: if Task 7 judges the branch worse than the
duplication, both rows fall back to `keep` with F-07 fixed in
place and the public count rises by one against the arithmetic
above. Backend `test-cov` (justfile:151-152, pytest-cov, serial by
design per :121-122) is not part of this pair despite the shared
name stem.

**F-07 — Bare `python3` in the coverage recipes
(`test-frontend-cov`, `test-video-cov`).** justfile:229 and :262
invoke `python3 scripts/sonar_lcov.py …` while every other Python
invocation in the file goes through `uv run` (e.g. :74, :78, :82,
:152). The script is stdlib-only (`scripts/sonar_lcov.py:28-29`
imports `sys`/`pathlib`), so the bare call works today; the defect
is determinism/consistency — an unpinned system `python3`
(including its absence or store-stub behaviour on some platforms)
instead of the project environment. Remedy sketch:
`uv run python scripts/sonar_lcov.py …` at both sites (one site if
F-06 merges).

**F-08 — Duplicated E2E preamble in `test-e2e` and
`test-e2e-file`.** The tracing/cleanup preamble is verbatim in
both shebangs: `rm -rf test-results`, `trace_flags=()`, the
`NARRE_E2E_TRACE=1` conditional (justfile:170-174 ≡ :202-206), and
both final pytest lines carry `-m e2e --timeout=240
"${trace_flags[@]}"` (:191, :207). The recipes themselves must
both stay public and distinct — `test-e2e` resolves affected
paths and sizes workers (:176-190), `test-e2e-file` execs
caller-supplied pytest arguments under `[positional-arguments]`
(:198-207) and is named as a gate in `AGENTS.md:28` — so merging
the recipes would break a documented entry point. The duplication
is five lines of shell state, which just recipe dependencies
cannot share (each recipe body is its own shell process); the
extraction target is a small sourced preamble script (both bodies
are bash shebangs with `set -euo pipefail`, so sourcing composes),
owned by section 7's proposal. `rm -rf test-results` at :170/:202
is noted for section 4's safety pass; its duplication is this
finding.

**F-09 — `db-reset` is destructive behind an echo and a sleep,
with no confirmation attribute.** Body (justfile:270-277): echoes
"This drops narrare_v2_dev. Ctrl+C to cancel.", sleeps 3 (:272),
then `DROP DATABASE IF EXISTS narrare_v2_dev WITH (FORCE)` (:274)
and `CREATE DATABASE` (:276) before `just db-init` (:277). No
`[confirm]` attribute exists anywhere in the file (Task 1
section 1), and the sleep is a speed bump, not a confirmation: it
fires identically inattentively, gives no typed-target check, and
cannot be answered programmatically. External references (29) show
it is a walked manual step, so the fix must preserve one-command
ergonomics for the intentional case while making the accidental
case hard: just's `[confirm]` prompt, or an explicit
environment-variable/typed-name gate, is section 7's choice;
section 4 owns the deeper safety analysis (FORCE drop semantics,
recreate-window failure states). This row also carries F-03 (its
`--list` line is the fragment "db-init ends in.").

**F-10 — Variadic parameters interpolated unquoted (`screenshots`,
`demo-video`).** Bodies join `{{args}}` with spaces and let the
shell re-split (justfile:242, :246), so any single argument
containing whitespace (a demo recipe path with a space, a filter
expression) arrives as several arguments. Both recipes omit
`[positional-arguments]`. The correct pattern already exists
twice-plus in this file: `embed-eval` (:106-108), `test-e2e-file`
(:198-207) and `sonar` (:318-320) declare the attribute and pass
`"$@"` (the last deleted under F-02 for disuse, pattern retained
here as evidence). Remedy sketch: add `[positional-arguments]` to
both recipes and pass `"$@"`, copying `embed-eval` exactly; no
parameter changes. `test-file` is the single-value sibling,
decided in F-05.

## 3. Gate equivalence and spec conformance

Static audit only: no recipe was executed for this section. It consumes
section 1's inventory and probes (live `just check` and `just test-docs`,
both exit 0) and section 2's verdicts for the gate recipes (`check` fix,
`verify` fix, `lint`/`typecheck`/`video-check` keep,
`check-brand`/`check-design-tokens` privatise, `check-generated` fix,
`test-docs` document-only). Every file cited below (`justfile`,
`AGENTS.md`, `TESTING.md`, `.github/workflows/_lint.yml`, `_test.yml`,
`_e2e.yml`, `ci.yml`, `release-gates.yml`, `.pre-commit-config.yaml`, the
v2 architecture spec) is byte-identical between the audited commit named
in the report header (`02f125276`) and this task's BASE
(`125064e025933eebcaf77e36dc883373c1bd7988`): `git diff 02f125276 HEAD`
over those paths is empty, so every `file:line` below is evidence at
both commits. Finding IDs continue section 2 (`F-01`…`F-10`) in order
of first appearance in this section: matrix rows top to bottom, then
the spec-conformance subsection for the budget findings (the budget is
not a gate row). Where the `check` leg is judged, section 1's recorded
`just check` Biome warnings are cited as evidence and were not re-run:
exit 0, but `biome.json:2` schema mismatch (declared 2.6.6, CLI 2.6.8),
an internal Biome diagnostic on `web/lib/api/schema.d.ts` ("reached the
limit of 200,000 … Potential bug"), closing `Found 1 info.` after
`Checked 300 files in 3s.` (section 1, probe log).

### Gate matrix

One row per gate named in `AGENTS.md:28-29`, plus every leg the justfile
or CI treats as a gate that `AGENTS.md` does not name (`test-docs`,
`check-generated`, `video-check`, the coverage recipes,
`test-frontend-changed`). Sources per column: `AGENTS.md:28-32` (also
`:109` and `:167-168` where they bear on a row), `justfile:66-70,87-92`
and the leg bodies, `TESTING.md:72-105`, the workflow lines cited, and
`.pre-commit-config.yaml`. "—" means the surface does not name the gate
(grep-verified where absence is the evidence).

| Gate | AGENTS.md | justfile composition | TESTING.md | CI workflow:line | pre-commit:line | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| `just check` | `:28` named (fast); `:167-168` design tokens "checked by `just check`"; `:109` UI stack adds no gate to it | `justfile:66-70`: `lint`, `typecheck`, `check-brand`, `check-design-tokens`; doc comment `:65` lists all four | `:72` "lint and types" only; `:101` claims CI runs it | Never runs `just check` (grep: no invocation in `.github/workflows/`); `_lint.yml:75,77,84,88` replicate the four legs, called from `ci.yml:52` and `nightly.yml:143` | Partial only: `:24` ruff format, `:31` ruff check, `:38` pyright, `:54` web typecheck. No biome/brand/token hook | Locally conforming four-leg gate (section 1 probe exit 0, with the Biome warnings cited above in the lint leg). CI equivalence is by replication, never invocation — a drift surface: F-11. TESTING.md description stale: F-12 |
| `just verify` | `:28-29` named ("the suites the change touches") | `justfile:87-92`: `check`, `test`, `test-frontend`, `build`, `test-e2e {{scope}}` (default `affected`) | `:95-97` lists the same legs and states the `check-generated` omission | Never runs `just verify` (grep zero hits in `.github/workflows/`); equivalent split across jobs: lint-types `ci.yml:52`, tests `ci.yml:210` (coverage variant, `_test.yml:91`), frontend `ci.yml:497` (coverage variant), build `ci.yml:575`, E2E matrix `ci.yml:244` via `_e2e.yml:126` | None (`:91-94`: full suites moved to CI) | Conforming composition (section 2: `fix`, F-04/F-05). Omissions judged in their own rows: `check-generated` deliberate-and-documented, `test-docs` deliberate-but-undocumented (F-13), `video-check` deliberate-and-documented |
| `just verify all` | `:29` named ("everything") | Same body `justfile:87-92`; `all` forwards only to `test-e2e` at `:92`, resolved at `:176` | `:84` (`all`, or a capability name, for more) via the `test-e2e` bullet | No direct invocation. Closest analogue is the nightly: all capabilities `_e2e.yml` matrix at `nightly.yml:229` (gate `--all` resolution, `nightly.yml:211-213`). PR CI never runs `all` (`ci.yml:238` capabilities non-empty affected set) | None | Conforming. Differs from `verify` only in E2E breadth, as a user expects; locally serial scopes, in CI one parallel runner per capability |
| `just test-file` | `:28` named (inner loop) | `justfile:146-147`: leaf `pytest {{file}} -v` | No bullet (grep zero hits in `TESTING.md`) | None by name (grep zero hits); CI runs whole suites instead (`_test.yml:88,91`) | None | Conforming named local inner-loop gate. Section 2 quoting defect F-05 stands (`justfile:147`). TESTING.md silence noted; no new finding — `AGENTS.md:28` and `justfile:145-147` agree on the entry point |
| `just test-e2e-file` | `:28-29` named (one browser test) | `justfile:198-207`: `[positional-arguments]`, `exec pytest "$@" -m e2e` | `:90-92` accurate, including the unquoted-join caveat for `-k` selections | None by name (grep zero hits); CI runs per-capability `test-e2e` (`_e2e.yml:126`) | None | Conforming named local inner-loop gate; TESTING caveat matches the body and section 2 F-05/F-08 |
| Capability E2E leg (`just test-e2e <capability>`) | `:29` "the capability's E2E"; `:122,139` existing leg must run green (Lane B) | `justfile:167-191`: resolver `scripts.affected --paths "{{scope}}"` at `:176`, then pytest `-m e2e` | `:84-89`, suite discovery `:107-115` | `_e2e.yml:126` `just test-e2e "$CAPABILITY" 2`; PR matrix `ci.yml:233-248`, nightly matrix `nightly.yml:222-233`; attached container leg `release-gates.yml:210-214` | None | Conforming — strongest equivalence row: the same recipe local, in PR CI, nightly and the release container gate |
| `just test-docs` | — not named (`:28-32`) | `justfile:157-158`: leaf, three files under `--noconftest`; comment `:154-156` calls them "Documentation gates" | No bullet (grep zero hits) | `_lint.yml:91` on the docs-only path only (`:89-91`); on code PRs the same files are collected by the coverage suite (`_test.yml:91`; roots `justfile:143`, `pyproject.toml:148`) | None | Deliberate-but-undocumented omission from `verify`: F-13. The three files already run inside `verify`'s `test` leg, so the omission avoids duplication rather than dropping coverage — but no gate surface states that |
| `just check-generated` | — not named (`:28-32`) | `justfile:300-311`: shebang, `just generate` (`:303`) then git compare; comment `:297-299` CI on every PR and nightly | `:73-75` CI-only (`pnpm dlx` needs network); `:95-97` `verify` "deliberately omits" it | `_lint.yml:93` every run; `release-gates.yml:86` in the version-bump job (`:71-73`) | Deliberately avoided, `:48-51` (`pnpm dlx` needs network, not sub-second, issue #622) | Deliberate-and-documented omission from `check`/`verify`. A locally green `verify` can coexist with stale generated files until CI — the documented trade-off. No finding |
| `just video-check` | — not named (`:28-32`) | `justfile:249-253`: pyright (scripts), Biome (`biome.video.json`), `tsc`, vitest for `video/`; comment `:248` "(not part of verify)" | No bullet (grep zero hits) | Required job `ci.yml:584-619`: frozen install `:610`, `just video-check` `:611`, coverage `:619`; skipped on docs-only/release events (`:586-588`) | None (standalone `video/` workspace, `docs/demos/README.md:53-60`) | Deliberate-and-documented omission from `verify` (explicit at `justfile:248`; `docs/demos/README.md:50` "optional locally, required on normal CI events"). No finding |
| `just test-cov` | — not named (only via `verify`'s unnamed "suites") | `justfile:151-152`: `pytest --cov --cov-branch --cov-report=xml`, serial by design (`:121-122`) | No bullet | `_test.yml:91` when `coverage=true`; `ci.yml:210-214` passes true on every code PR (not docs-only or release PRs; job conditions `ci.yml:207-209`); nightly passes false (`nightly.yml:166-170`, plain `just test` `_test.yml:88`) | None | Deliberate CI instrumentation, not a distinct gate: same suite as `verify`'s `test` leg plus coverage flags and the SonarCloud artifact (`_test.yml:83-85,99-111`). No finding |
| `just test-frontend-cov` | — not named | `justfile:227-229`: `pnpm --dir web test:coverage`, then lcov normaliser; rationale `:220-226` | No bullet | `ci.yml:497` in the `frontend` job on every code PR (not docs-only or release PRs; job conditions `:476-478`), artifact `:498-504` for SonarCloud | None by this name (the `:54` hook runs the plain changed-files vitest, below) | Deliberate CI instrumentation of the `test-frontend` suite for SonarCloud. Section 2 owns its defects (F-06 merge, F-07 bare `python3` at `justfile:229`). No new finding |
| `just test-video-cov` | — not named | `justfile:260-262`: `pnpm --dir video test:coverage`, then normaliser with prefix `video`; rationale `:255-259` | No bullet | `ci.yml:619` in the `video-check` job, after `just video-check` (`:611`) | None | Deliberate CI instrumentation paired with `video-check` for the SonarCloud scan. Section 2 owns F-06/F-07 for this body too. No new finding |
| `just test-frontend-changed` | — not named (`:28-32`) | `justfile:233-234`: `vitest run --changed HEAD`; comment `:231-232` "mirroring the pre-commit hook" | `:98-99` bullet (inner loop; full suite via `test-frontend`) | None by name; PR CI runs the full coverage suite instead (`ci.yml:497`) | `:54` repeats the identical vitest command behind a files filter (`:57`) | Conforming inner-loop recipe. Its command string is duplicated verbatim in the pre-commit hook — drift-prone: F-14 |

Two matrix-level observations. First, the local/CI equivalence claim in
`TESTING.md:101-105` ("CI runs `just check`, `just check-generated`,
`just test` and `just test-frontend` on every PR") is literally true of
only `just check-generated` (`_lint.yml:93` on normal PRs,
`release-gates.yml:86` on release PRs); the other three are replicated
or run as coverage variants: CI never invokes `just check` (replicated
in `_lint.yml`), runs the coverage variants `just test-cov` /
`just test-frontend-cov` in place of the plain suites (`_test.yml:91`,
`ci.yml:497`) on code PRs only, and skips the suite jobs entirely on
docs-only PRs (`ci.yml:207-209`). The suites are the same; the commands
and triggers are not. Second, `AGENTS.md:32` ("`just --list` is the whole command
surface, no hidden gates") holds for the justfile surface itself — every
gate above is a public recipe — but the CI-only surfaces beside them
(the `gitleaks` action at `_lint.yml:94`, the workflow-lint and
dependency-review jobs in `ci.yml`) are gates no `just` invocation
reaches. They are outside this section's recipe rows; section 5 owns
the unwrapped-entry-point direction.

### CI against `just check`, leg by leg

`_lint.yml` is the single CI definition of the lint/types gate (header
`_lint.yml:1-9`), called as job `lint-types` from `ci.yml:52` and
`nightly.yml:143`. It never runs `just check`. Beside `check`'s four
body calls (`justfile:67-70`) its steps are:

| Leg | `just check` | `_lint.yml`, code path (`docs_only=false`) | `_lint.yml`, docs-only path |
| --- | --- | --- | --- |
| lint | `justfile:67` → `:96-98` | `:75` `just lint` | skipped (`:76`) |
| typecheck | `justfile:68` → `:102-103` | `:77` `just typecheck` | skipped (`:78`) |
| check-brand | `justfile:69` → `:74` | `:84` `just check-brand` | skipped (`:83`) |
| check-design-tokens | `justfile:70` → `:82` | `:88` `just check-design-tokens` | runs, unguarded (`:88`; comment `:85-86`) |
| test-docs | — | — | `:91` `just test-docs` (`:89-91`) |
| check-generated | — | `:93` `just check-generated` | runs (`:93`) |
| gitleaks | — | `:94` gitleaks action | runs (`:94`) |

So on the code path the four `check` legs match today (plus
`check-generated` and gitleaks, which are in neither `check` nor
`verify`), and on the docs-only path the gate is deliberately redefined:
code lint/typecheck/brand are replaced by the documentation gate
(`_lint.yml:6-9,28-32`), while the token check stays because the
portable tokens live under `docs/` (`:8-9,85-86`). The replication has
drifted before; the record is in the workflow itself:

> Issue #1259: `just check` runs the brand and token invariants; CI ran
> only its first two steps, so a PR could land a stale brand asset or
> stale portable tokens. (`_lint.yml:79-81`)

The header at `_lint.yml:1-3` still lists the job as lint + typecheck +
brand + tokens + generated + gitleaks and omits the conditional
`test-docs` step at `:91` — small, but the same list-maintenance burden
that produced #1259. This is F-11: two definitions of the fast gate,
kept equal by vigilance rather than by construction. Section 1's probe
adds the local side of the evidence: the same `lint` leg that CI
replicates (`justfile:98` `biome lint --error-on-warnings`) emitted the
`biome.json:2` schema-mismatch and `schema.d.ts` internal-diagnostic
warnings under exit 0 locally; whatever CI's pinned tool versions print,
the leg definition that both sides share is this recipe body, and the
replication is in the step list around it.

The trade-off any Task 7 proposal must state before suggesting "just
run `just check`": `_lint.yml` is one job (`lint-types`) with sequential
steps, so within it the split buys per-leg step attribution and the
docs-only leg selection above, not parallelism. The parallelism is one
level up: `ci.yml` runs `lint-types`, `tests`, `frontend`, `build`,
`video-check` and the per-capability `e2e-suites` matrix as separate
jobs side by side (`ci.yml:52,210,244` and the `frontend`/`build`/
`video-check` jobs at `:474,558,584`), which no single `just check` or
`just verify` invocation reproduces — locally `verify` runs its legs
serially (`justfile:88-92`). A consolidation proposal must therefore
preserve or consciously sacrifice three things: docs-only leg selection,
per-leg step reporting inside `lint-types`, and the parallel job split
across the workflow. The nightly shows the same reuse with the plain
suite variants (`nightly.yml:143,166,190,207,229`), so any change to
`_lint.yml`'s definition moves both workflows at once — the one
structural advantage replication in a reusable workflow already has.

### Verify omissions and TESTING.md gate descriptions

`verify` composes `check`, `test`, `test-frontend`, `build` and
`test-e2e {{scope}}` (`justfile:88-92`). Three CI gates beside it are
judged here individually, plus TESTING.md's description of `check`.

- **`check-generated` — deliberate-and-documented.** `TESTING.md:95-97`:
  "`just verify` — … it deliberately omits the CI-only `check-generated`";
  the reason is at `TESTING.md:73-75` (regeneration needs the network via
  `pnpm dlx`) and independently at `.pre-commit-config.yaml:48-51`
  (issue #622). CI runs it on every `_lint.yml` run (`_lint.yml:93`) and
  on release PRs (`release-gates.yml:86`). No finding.
- **`test-docs` — deliberate-but-undocumented (F-13).** The omission
  itself is sound: the recipe's three files (`justfile:158`) sit under
  the `testpaths` roots `app` and `scripts/tests` (`pyproject.toml:148`),
  so `verify`'s `just test` leg (`justfile:143`) already collects them —
  with the DB-bearing conftest that `--noconftest` skips, i.e. slower,
  but covered. On docs-only PRs, where the `tests` job is skipped
  (`ci.yml:207-209`), `_lint.yml:89-91` runs `just test-docs` as the
  substitute gate. What is missing is any statement of this reasoning on
  a gate surface: `AGENTS.md:28-32` does not name `test-docs`,
  `TESTING.md` has no bullet for it (grep zero hits), and the recipe
  comment (`justfile:154-156`) calls the files "Documentation gates"
  without addressing `verify`. Contrast `fuzz`, whose exclusion TESTING
  does document (`TESTING.md:93-94`, "advisory; weekly in CI … not part
  of `verify`").
- **`video-check` — deliberate-and-documented.** The exclusion is stated
  at the recipe (`justfile:248`, "(not part of verify)") and the
  local/CI split at `docs/demos/README.md:50` and `:53-60` (standalone
  lockfile, CI installs it, `ci.yml:602-611`). `TESTING.md` is silent,
  but unlike `test-docs` the exclusion itself is written down where a
  reader of the recipe lands. No finding.
- **TESTING.md's `check` description — stale (F-12).** `TESTING.md:72`
  calls `just check` "lint and types (ruff, Biome, pyright, tsc)" — two
  of the four legs. The justfile composes four (`justfile:65-70`, doc
  comment `:65` correct), and `AGENTS.md:167-168` independently confirms
  the token leg is checked by `just check`. The same staleness appears
  at `TESTING.md:101` ("CI runs `just check` …"), corrected in the
  matrix notes above: CI replicates the legs, runs coverage variants of
  the suites on PRs, and redefines the gate on docs-only PRs.

### Spec conformance: the 24-recipe budget

The v2 architecture spec budgets 24 public recipes (`2026-10-21-…md:281`,
§6) with a recorded deviation to 27 (`:96,104-106`; the three names are
`check-generated`, `test-frontend-changed` and `fuzz`). Section 1
counted 38 live public recipes. The brief's measurement was run
verbatim: the 24 names in the §6 list (`:287-292`, including the
nonexistent `callers`) were transcribed to `/tmp/opencode/spec6-recipes.txt`
outside the repo (24 lines), then diffed both ways against
`just --summary` (38 names):

```bash
comm -23 <(just --summary | tr ' ' '\n' | sort) <(sort /tmp/opencode/spec6-recipes.txt)
comm -13 <(just --summary | tr ' ' '\n' | sort) <(sort /tmp/opencode/spec6-recipes.txt)
```

First command — live recipes the spec list omits (15):

```text
check-brand
check-design-tokens
check-generated
demo-video
design-tokens
embed-eval
fuzz
screenshots
sonar
test-docs
test-e2e-file
test-frontend-changed
test-frontend-cov
test-video-cov
video-check
```

Second command — spec names that do not exist (1):

```text
callers
```

Deviation search over the spec (`grep -n "Recipes 27\|deviation"`, plus
`grep -n '38\|recipes 27\|Recipes 27'`): the recipes deviation is recorded
only at `:96` and `:104-106` ("Recipes 27 is the one remaining deviation
from the 24 target … the deviation stays recorded here") — the only
recorded deviation for the v2. The second grep's actual output is four
lines: `:7` (`ADR-038`), `:52` (`1,389` — the line count of
`docs/_shared/CONSTRAINTS.md` in the §2 baseline table), and `:96`/`:104`
(the two `recipes 27` hits above). None covers 38. §2's baseline table
also records 95 public recipes (`:59`, repeated at `:30`), but that is
the 2026-10-21 measured-baseline figure for the pre-rewrite tree (§2,
"Measured baseline", `:44-49`), not a recorded deviation for the v2.
The §6 text at `:282-284` acknowledges the first three additions beyond
budget and that "later gates added more" without recording a number,
and `:610-612` points the reader to §2 as the deviation record.
Arithmetic: 38 live is 14 over the
24 target and 11 over the recorded deviation of 27. Section 2's
privatise/delete/merge verdicts reach 28 public recipes — still above
27 — so even the already-agreed reductions do not close this gap
(section 2, public-count paragraph). That is F-15: budget exceeded
without a recorded deviation.

The §6 list itself (F-16) has diverged from the live surface in both
directions, per the comm output above: `callers` (`:288`) names no
recipe at the audited commit, and 15 live recipes are absent. The list
is framed as "the 24 the architecture targets" (`:284`), so omission
alone is the budget breach of F-15 rather than a second breach; the
phantom name is separate evidence of staleness, because a 24-name
target list containing a nonexistent recipe holds only 23 live names,
and any budget arithmetic done from the list (as opposed to
`just --list`, which `:281` and `:610-612` correctly name as the
authority) undercounts by one. Intersection check: 23 names are in
both = 24 − 1 phantom = 38 − 15 omitted.

### Pre-commit duplication as a gate surface

Each hook in `.pre-commit-config.yaml` (entry lines per the brief) maps
to the recipe leg it duplicates, avoids, or has no recipe for. "Just
cannot" below means the pre-commit stage/file-filtering mechanism has
no recipe equivalent: recipes run whole roots unconditionally
(`justfile:96-98,102-103`), hooks receive staged files and stage
restrictions (`:20,27,34,41,58,68,81,89`).

| Hook (entry) | Duplicates / avoids | Verdict |
| --- | --- | --- |
| `secrets` (`:16`, pre-commit stage `:20`) | Same purpose as CI gitleaks (`_lint.yml:94`), different mechanism: `scripts/check_secrets.py --staged` with a 90s timeout. No recipe wraps a secrets scan (grep: no `gitleaks`/`check_secrets` in `justfile`) | Justified — runs at commit time on staged content where no recipe can |
| `ruff-format` (`:24`) | Lint's format leg (`justfile:97`), scoped to staged Python files (`types: [python]`, `:26`) | Justified — staged scoping; the leg is identical, the scope is the hook's contribution |
| `ruff-check` (`:31`) | Lint's check leg (`justfile:96`), staged Python (`:33`) | Justified, same reasoning |
| `pyright-changed` (`:38`) | Typecheck's backend half (`justfile:102`), staged Python (`:40`) | Justified, same reasoning |
| `web` (`:54`) | Typecheck's web half (`justfile:103`, identical `pnpm --dir web typecheck`) and `test-frontend-changed`'s vitest command (`justfile:234`, identical string), gated by files filter `:57`. Deliberately avoids `check-generated` (`:48-51`) | Justified purpose (changed-files inner loop, typecheck-first, issue #446 at `:43-44`) but the vitest command is a drift-prone duplicate of the recipe body: F-14 |
| `commit-message` (`:66`, commit-msg stage `:68`) | No recipe leg; grammar enforced by `scripts/check_commit_msg.py` | Justified — only a commit-msg hook can run at that stage |
| `uv-lock` (`:77`, pre-push `:81`) | No recipe leg; staged-lock guard plus `uv lock --check` (`:70-74`) | Justified — push-stage guard with no recipe equivalent |
| `pyright-full` (`:85`, pre-push `:89`) | Typecheck's backend half (`justfile:102`) and the `pyright-changed` hook — identical entry string, differing stage and files filter (`:88`, includes `pyproject.toml`/`uv.lock`) | Justified stage split: commit checks staged files, push checks the pushed tree (header `:6-8`, `:91-94`). Identical entry is the intended shared leg, not drift |

Avoided legs, stated for completeness: `check-generated` is avoided
deliberately and documented (`:48-51`, network via `pnpm dlx`, not
sub-second, issue #622); the full `test`/`test-frontend` suites are
deliberately not run at push (`:91-94`: moved to CI, "Local push keeps
typecheck + lock only", header `:8`); and no hook duplicates the Biome,
`check-brand` or `check-design-tokens` legs of `lint`/`check` — those
remain reachable only via `just check` locally and the `_lint.yml`
replication (F-11) in CI. The ruff/pyright hooks duplicate two of
`lint`'s three lines and one of `typecheck`'s two; the duplication is
partial by design (staged scope), which is precisely why the web hook's
verbatim command copy (F-14) is the exception worth recording: it
duplicates a whole recipe body, not a tool invocation shared with a
recipe.

### Findings

**F-11 — CI replicates `just check` instead of running it (`_lint.yml`
drift surface).** `_lint.yml` never invokes `just check`; its steps
(`_lint.yml:75,77,84,88`) restate `check`'s four body calls
(`justfile:67-70`) by hand, plus `check-generated` (`:93`) and gitleaks
(`:94`), and redefine the gate on docs-only runs (`:76,78,83` skipped;
`:88` tokens kept; `:91` `test-docs` substituted). The drift this
permits is not hypothetical: `_lint.yml:79-81` records issue #1259 —
"`just check` runs the brand and token invariants; CI ran only its
first two steps, so a PR could land a stale brand asset or stale
portable tokens" — and the header list at `_lint.yml:1-3` already omits
the conditional `test-docs` step. The reusable-workflow shape is sound
(one definition called from `ci.yml:52` and `nightly.yml:143`, parallel
jobs above it at `ci.yml:52,210,244,474,558,584`); the defect is the
second, hand-kept copy of the leg list. Any Task 7 proposal must
preserve docs-only leg selection, per-leg step reporting, and the
parallel job split (see the trade-off above), or say explicitly what it
sacrifices. Section 1's Biome warnings in the local `lint` leg
(`biome.json:2` schema 2.6.6 vs CLI 2.6.8; `schema.d.ts` diagnostic)
are the same leg's current local evidence and were not re-run here.

**F-12 — TESTING.md misdescribes `just check` and CI's use of it.**
`TESTING.md:72` defines `check` as "lint and types (ruff, Biome,
pyright, tsc)", omitting the `check-brand` and `check-design-tokens`
legs the justfile composes (`justfile:65-70`; `AGENTS.md:167-168`
confirms the token leg belongs to `check`). `TESTING.md:101` then
claims "CI runs `just check`, `just check-generated`, `just test` and
`just test-frontend` on every PR" — CI runs no `just check` at all
(F-11), runs the coverage variants on PRs (`_test.yml:91` with
`ci.yml:214`; `ci.yml:497`), and skips the suite jobs on docs-only PRs
(`ci.yml:207-209`). A reader trusting TESTING.md would both under-run
`check` locally (two legs unaccounted) and misjudge what a green PR
proves.

**F-13 — `test-docs` omission from `verify` is deliberate but
undocumented.** Judged deliberate: the recipe's three files
(`justfile:158`) are collected by `verify`'s `test` leg via the
`testpaths` roots (`justfile:143`; `pyproject.toml:148`), and CI runs
`just test-docs` exactly where that coverage would otherwise be absent
— docs-only PRs (`_lint.yml:89-91`, with `ci.yml:207-209` skipping the
`tests` job). Undocumented: neither `AGENTS.md:28-32` nor `TESTING.md`
names `test-docs` (grep zero hits in both), no surface states the
duplication-avoidance reasoning, and the recipe comment
(`justfile:154-156`) asserts gate status without addressing `verify` —
unlike `check-generated` (`TESTING.md:95-97`) and `fuzz`
(`TESTING.md:93-94`), whose exclusions TESTING.md does document. A
`verify`-only contributor cannot tell whether docs regressions are
covered or merely unrun.

**F-14 — Pre-commit `web` hook duplicates `test-frontend-changed`'s
command verbatim.** `.pre-commit-config.yaml:54` runs
`pnpm --dir web exec vitest run --changed HEAD`; `justfile:234` runs
the identical string as the recipe body, and the recipe comment
(`justfile:231-232`) acknowledges the mirror ("mirroring the
pre-commit hook"). The hook's purpose is justified (typecheck-first,
files-gated at `:57`, changed-files scope per `:43-47`), but the
command now lives in two places: changing the recipe's vitest
invocation silently leaves the commit hook running the old one, and
vice versa. The neighbouring hooks duplicate tool invocations shared
with recipes (`:24,31,38,85`) under staged-file scoping recipes cannot
express; this one duplicates a recipe. Consolidation candidate for
Task 7 (hook invoking the recipe behind its existing files filter).

**F-15 — Recipe budget exceeded without a recorded deviation (38 vs
24, deviation recorded only to 27).** Budget: 24 public recipes
(`docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md:281`).
Recorded deviation: 27, naming `check-generated`,
`test-frontend-changed` and `fuzz` (`:96,104-106`, dated 2026-11-09).
Live count at the audited commit: 38 (section 1, `just --summary`).
The spec acknowledges growth beyond the three (`:282-284`, "later gates
added more") and delegates the count to `just --list` (`:610-612`,
"§2 records the deviation") — but the only recorded deviation for the
v2 is 27 (`:96,104-106`): §2's 95 recipes (`:59`, repeated `:30`) is the
2026-10-21 pre-rewrite measured baseline (§2, `:44-49`), not a v2
deviation, and the `38` grep's `:52` hit is a 1,389-line count, not a
recipe count. A full-text search finds no deviation covering 38 (see
the search result above).
Conformance verdict: budget exceeded without recorded deviation — 14
over target, 11 over the recorded cap. Section 2's agreed
privatise/delete/merge reductions reach 28, still above 27, so closing
this finding needs either further count reduction or a recorded
deviation past 27; Task 7 owns the arithmetic and the choice.

**F-16 — Spec §6 recipe list diverged from the live surface (phantom
`callers`, 15 omitted).** The §6 list (`:287-292`) contains `callers`
(`:288`), which is not a live recipe at the audited commit (the
`comm -13` output above lists it alone), and omits 15 live recipes
(the `comm -23` list above: `check-brand`, `check-design-tokens`,
`check-generated`, `demo-video`, `design-tokens`, `embed-eval`, `fuzz`,
`screenshots`, `sonar`, `test-docs`, `test-e2e-file`,
`test-frontend-changed`, `test-frontend-cov`, `test-video-cov`,
`video-check`). The omission side is F-15's budget breach; the phantom
name is its own defect: the 24-name list holds only 23 live recipes, so
list-based budget arithmetic is off by one even before the breach, and
a reader cannot tell whether `callers` is a recipe to implement, a
renamed one, or debris. The spec's own authority note (`:281`,
`:610-612`) makes `just --list` the count; the list should either be
corrected to the live names or explicitly demoted to a target sketch
with the phantom removed — Task 7's proposal, not an audit edit.

## 4. Safety, portability and determinism

Static audit only: no recipe was executed for this section, and no
dry-run beyond section 1's recorded probes was made. `db-reset` was
inspected by body reading and section 1's `just --show db-reset` only.
This section consumes section 1's inventory and probe log (including
the verbatim `just check` Biome warnings, cited where invocation
consistency is judged below and not re-run) and section 2's verdicts.
Every claim is backed by a grep or body-read line quoted here at this
task's BASE (`25a4a6c74ddae4ca41ea926465ae74903d1f33b5`, branch
`docs/justfile-audit`); the justfile is byte-identical at the audited
commit named in the header, as sections 2 and 3 establish. Finding
IDs continue sections 2–3 (`F-01`…`F-16`) in order of first appearance
in this section: F-17…F-28 below. Where this section deepens an
existing finding rather than opening a new one (`db-reset` F-09,
bare `python3` F-07, E2E duplication F-08) the existing ID is cited
and not renumbered.

### 4.1 OS-specific constructs

The three inventory patterns from the brief, run verbatim over
`justfile`:

```bash
$ grep -n "/proc/meminfo\|nproc\|trap\|kill \$" justfile
45:    trap 'kill $api $web 2>/dev/null || true' EXIT
133:      available_mb=$(awk '/^MemAvailable:/ {printf "%d", $2 / 1024}' /proc/meminfo || echo 0)
134:      cores=$(nproc 2>/dev/null || echo 4)
185:      available_mb=$(awk '/^MemAvailable:/ {printf "%d", $2 / 1024}' /proc/meminfo)

$ grep -n "^#!/usr/bin/env bash" justfile
(no output, exit 1)

$ grep -n "sed -e\|==\|=~" justfile
50:    @nvmrc_major=$(sed -e 's/^v//' -e 's/[[:space:]]//g' .nvmrc 2>/dev/null || true); \
```

The anchored shebang pattern returns zero hits because recipe bodies
are indented four spaces in the justfile. The unanchored form the
bodies actually match, run as the correction:

```bash
$ grep -n "#!/usr/bin/env bash" justfile
27:    #!/usr/bin/env bash
40:    #!/usr/bin/env bash
126:    #!/usr/bin/env bash
168:    #!/usr/bin/env bash
200:    #!/usr/bin/env bash
301:    #!/usr/bin/env bash

$ grep -n "pipefail" justfile
28:    set -euo pipefail
41:    set -euo pipefail
127:    set -euo pipefail
169:    set -euo pipefail
201:    set -euo pipefail
302:    set -euo pipefail

$ grep -n "trace_flags" justfile
171:    trace_flags=()
173:      trace_flags=(--tracing=retain-on-failure --screenshot=only-on-failure)
191:    uv run pytest $paths -v -m e2e --timeout=240 "${trace_flags[@]}" -n "$workers"
203:    trace_flags=()
205:      trace_flags=(--tracing=retain-on-failure --screenshot=only-on-failure)
207:    exec uv run pytest "$@" -v -m e2e --timeout=240 "${trace_flags[@]}"

$ grep -n "sed -i\|sed -E\|sed -r" justfile
(no output, exit 1)
```

There is no `==` or `=~` anywhere in the justfile (third pattern
above: only the `sed -e` line matches); the E2E bodies compare with
single `=` inside `[ … ]` (`justfile:172`, `:204`). Each construct
found is classified `portable-as-is`, `extract-to-script`, or
`needs-runner-feature`. The last label records a dependency on Task 6
verifying the availability and semantics of OS-conditional recipes /
`windows-shell` from primary sources; nothing here pre-judges that
verification. The shebang line itself and the substantive body logic
under it are classified separately: interpreter selection is the
runner's, logic is the script's.

| Hit (`justfile`) | Construct | Classification | Finding |
| --- | --- | --- | --- |
| `:133` (`test`) | `/proc/meminfo` read, with `\|\| echo 0` fallback | `extract-to-script` | F-17 |
| `:134` (`test`) | `nproc`, with `\|\| echo 4` fallback | `extract-to-script` | F-17 |
| `:185` (`test-e2e`) | `/proc/meminfo` read, **no fallback** | `extract-to-script` | F-18 |
| `:27` (`dev-api`), `:40` (`dev`), `:126` (`test`), `:168` (`test-e2e`), `:200` (`test-e2e-file`), `:301` (`check-generated`) | `#!/usr/bin/env bash` interpreter pin, six recipes | `needs-runner-feature` (Task 6 dependency) | F-19 |
| `:28,41,127,169,201,302` | `set -euo pipefail` as second line of every shebang recipe | `needs-runner-feature` (same dependency) | F-19 |
| `:43-46` (`dev`) | backgrounding `&`, `$!` capture, `trap … EXIT`, `wait` | `extract-to-script` | F-19 |
| `:171,173,191,203,205,207` (`test-e2e`, `test-e2e-file`) | bash arrays `trace_flags=(…)`, `"${trace_flags[@]}"` under `set -u` (`:169`, `:201`) | `extract-to-script` | F-19 |
| `:50` (`dev-setup`) | `sed -e 's/^v//' -e 's/[[:space:]]//g'` | `portable-as-is` | — |

**Reading of the two memory probes.** `test` (`justfile:132-139`)
fails soft: with no argument and no `NARRE_E2E_ATTACH`, a failed
`/proc/meminfo` read yields `available_mb=0` (`|| echo 0`, `:133`),
which takes the `else workers=1` branch (`:135-137`); a missing
`nproc` yields the cap `4` (`:134`), irrelevant on that path because
the worker count is already 1. An explicit argument (`just test 2`)
bypasses probing entirely (`:140-142`). `test-e2e` (`justfile:184-187`)
fails closed on the same machine class: the read at `:185` has no
fallback, inside a `set -euo pipefail` shebang (`:169`), so a missing
`/proc/meminfo` aborts the recipe before pytest is reached rather
than degrading to one worker. Same thresholds problem, opposite
failure mode, in sibling recipes. `awk` itself is not the blocker
(the pattern quoted at `:133`/`:185` is ordinary awk); the
`/proc/meminfo` path is.

**The sed line.** `dev-setup`'s first logical line
(`justfile:50-58`) is one shell invocation ending in `\` continuations
(quoted in section 2, cross-cutting (c)). The `sed` expression it
contains uses only BRE substitution and the POSIX character class
`[[:space:]]`; the supplementary grep above shows no `sed -i`, `-E`
or `-r` (GNU/BSD-divergent) anywhere in the file. Classified
`portable-as-is` as an expression. The parameter expansions around
it on `:50-58` (`${var%%.*}`, `${var#v}`, `[ … != … ]`) are POSIX-sh
syntax whose interpreter on a non-unix host is the F-19 dependency,
not a property of the sed line.

**F-17 — `test` worker sizing reads Linux-only `/proc/meminfo` and
`nproc` (`extract-script` for §4, section 2 verdict `keep` stands for
semantics).** Evidence: `justfile:133-134` quoted above, thresholds
at `:135-138`, bypass at `:140-142`, header comment `:115-124`
("Memory is read as test-e2e reads it (MemAvailable)… capped at 4
workers and at the core count"). Per the carried ruling from Task 2,
section 2's `test` row stays `keep` for semantics; the portability
classification is this section's, and it is `extract-to-script`:
the sizing decision (available memory, core count, thresholds
4 GB→4 / 2 GB→1) is small, pure logic that a Python helper using
stdlib OS queries can own portably, shared with `test-e2e` (F-18)
instead of two divergent shell copies. A one-line cross-reference
has been added to the section 2 `test` row pointing here (the single
permitted edit outside this section). The explicit-argument bypass
means no contributor is blocked today — the cost lands on the
default path on macOS/Windows, which silently runs 1 worker (or,
for `test-e2e`, does not run at all: F-18).

**F-18 — `test-e2e` memory probe has no fallback and fails closed
off Linux (`extract-script`).** Evidence: `justfile:185` quoted
above, no `|| echo …` (contrast `:133`), under `set -euo pipefail`
at `:169`; thresholds differ from `test` (6 GB→2 workers else 1,
`:186`). This deepens section 2's F-08: F-08's extraction target was
a sourced bash preamble (the two bodies are both bash shebangs, so
sourcing composes). That repairs duplication but not portability —
a sourced bash preamble still needs bash and still reads
`/proc/meminfo`. For the portability dimension owned here, the
extraction target should be a portable entry (the sizing and
preamble logic of F-17/F-19), with F-08's de-duplication preserved.
Section 7 owns reconciling the two sketches; the `extract-script`
verdict itself is unchanged from section 2.

**F-19 — Bash is load-bearing in six recipes: interpreter pin,
`pipefail`, `dev` job control, and E2E arrays.** Evidence: shebangs
`:27,40,126,168,200,301` and their `set -euo pipefail` second lines
`:28,41,127,169,201,302` (grep output above); `dev`'s
`just dev-api & api=$!` / `just dev-web & web=$!` /
`trap 'kill $api $web 2>/dev/null || true' EXIT` / `wait`
(`justfile:43-46`); E2E `trace_flags` arrays (`:171,173,191` ≡
`:203,205,207`). Classification split, per the table: the
interpreter pin (`#!/usr/bin/env bash` + `pipefail`) is
`needs-runner-feature` — whether the runner can select a shell per
OS, or declare OS-conditional variants, is Task 6's verification and
is recorded here as an open dependency, not a claim. The body logic
under the pin is `extract-to-script`: `dev`'s supervision (start
two children, kill both on exit) and the E2E trace-flag assembly
are process/argument logic a portable script can own, and
`test`/`test-e2e`/`test-e2e-file` are already `extract-script`/
`keep`-with-F-17 in sections 2 and above. `check-generated`
(`:301-311`) is the mildest case — its logic is `just generate`
plus a `git status` comparison (`:303-306`) — but it still cannot
start without bash on a host that has none. No body here was
executed; the classification is from the constructs quoted.

### 4.2 Destructive and mutating recipes

```bash
$ grep -n "rm -rf\|DROP DATABASE\|CREATE DATABASE" justfile
170:    rm -rf test-results
202:    rm -rf test-results
274:        psql -U narrare -d postgres -c "DROP DATABASE IF EXISTS narrare_v2_dev WITH (FORCE)"
276:        psql -U narrare -d postgres -c "CREATE DATABASE narrare_v2_dev"
```

| Recipe (body) | What runs | Guard today | `[confirm]` / `[private]` fit |
| --- | --- | --- | --- |
| `db-reset` (`justfile:270-277`) | echo (`:271`), `sleep 3` (`:272`), `DROP DATABASE IF EXISTS narrare_v2_dev WITH (FORCE)` (`:273-274`), `CREATE DATABASE narrare_v2_dev` (`:275-276`), `just db-init` (`:277`) | echo + sleep only; target is a hardcoded literal (`narrare_v2_dev`, user `narrare`, maintenance db `postgres` — no env variable in `:273-276` retargets it) | `[confirm]` fits (manual entry point: grep shows `db-reset` defined at `:270` and called nowhere else in the justfile; `docs/dev/QUICKSTART.md:52` walks it as a manual step). `[private]` does not fit — it would hide a documented manual step. Confirm semantics pending Task 6 verification; see F-09 deepening below |
| `test-e2e` (`:170`), `test-e2e-file` (`:202`) | `rm -rf test-results` as the first body line of each shebang, before trace setup (`:171-174` ≡ `:203-206`) | none — no echo, no sleep, no prompt | Neither fits: `[confirm]` would interrupt every E2E run including the automation paths of §3 (`_e2e.yml:126` and the release container gate); `[private]` does not fit because both recipes are public gates (§2 F-08). The fitting guard is by construction (per-run directory), Task 7's proposal |
| `check-generated` (`:300-311`) | `just generate` (`:303`) — writes the generated tree — then `git status --porcelain` scoped to the generated paths (`:304-306`) and `exit 1` if non-empty (`:307-311`) | presents as a check; mutates first, compares second (its own comment `:297-299` says "Regenerate and fail when the committed generated files differ") | Neither fits (it is a CI gate, `_lint.yml:93` per §3). The hazard is not prompting but the write-then-compare shape: F-21 |

`db-reset`, deepening **F-09** (no new ID): the `WITH (FORCE)`
qualifier at `justfile:274` is the form that drops the database
even with active connections, so a running `just dev` stack does
not block the drop — habit, not resistance, is the only thing
between a stray invocation and a destroyed development database.
The drop and recreate are separate logical lines (`:274`, `:276`),
so interruption or failure between them leaves no `narrare_v2_dev`
until the next `db-init` (the recreate-window section 2 (c)
recorded). The bounding fact in the other direction: the recipe
cannot be retargeted by environment — every name in `:273-276` is
a literal — so the blast radius is exactly the one development
database in the compose `postgres` service, never a production or
test-server target via `NARRE_DATABASE_URL`. Whether `[confirm]`
or a typed/env gate is the fix remains section 7's choice (F-09);
this section's judgement is only that `[confirm]` fits the shape
(manual, non-composed, immediately destructive) and `[private]`
does not.

Working-tree-writing recipes beyond the destructive grep. Honest
writers (named for what they do): `format` (`justfile:112-113`,
`ruff check --fix` + `ruff format`), `generate` (`:293-295`),
`design-tokens` (`:78`, no `--check`), `db-init` (`:266`, schema
mutation via `app.kernel.db.init`), `dev-setup` (`:59-61`,
`uv sync` / `pnpm install` / `pre-commit install`),
`new-capability` (`:315`, scaffolds files), `screenshots` /
`demo-video` (`:242`, `:246`, write captures/renders), `fuzz`
(`:213-214`, `mkdir -p fuzz/workdir` + workdir outputs).
Read-only checks by their flags: `lint` (`:96-98` — `ruff check`,
`ruff format --check`, `biome lint`, no fix flag; §2's dry-run
evidence in §1 confirms), `check-brand` (`:74`) and
`check-design-tokens` (`:82`), whose comments claim
regenerate-and-compare with no writes (`:72`, `:80`). The outlier
that presents as a check but writes is `check-generated` (table
above). Coverage recipes write artifacts as their purpose:
`test-cov` (`:152`, `--cov-report=xml`), `test-frontend-cov`
(`:228-229`) and `test-video-cov` (`:261-262`) write
`web/coverage/` / `video/coverage/` via the package test command,
after which `scripts/sonar_lcov.py` rewrites the lcov file in
place (`path.write_text`, `scripts/sonar_lcov.py:52`, read here —
not executed).

**F-20 — `rm -rf test-results` is unguarded and destroys the
previous failure's evidence.** Evidence: `justfile:170` and `:202`
(quoted above), first body line of both E2E shebangs; the recipes'
own comments state the directory's purpose — "Tracing and
screenshots keep every failure in test-results/" (`:166`, `:197`).
Every run therefore deletes the traces of the previous failure
before producing new ones, with no echo naming what is being
removed. `test-results/` is gitignored (`.gitignore:70`), so the
loss is artifacts, not tracked work — but those artifacts are the
diagnostic record a developer opens after a red run, and a second
run (or the other E2E recipe) erases it casually. Concurrency is
F-25's/shared-path analysis below; the safety point here is the
absence of any guard and that neither `[confirm]` nor `[private]`
fits the shape (table above).

**F-21 — `check-generated` mutates the working tree, then judges
it.** Evidence: `justfile:303` (`just generate` inside the shebang)
before the comparison at `:304-306`; path-scoped so unrelated dirt
does not matter (`:297-298`), but dirt *in the generated paths*
created or left by an interrupted/failed generation is
indistinguishable afterwards from the user's own uncommitted
regeneration. It is the only recipe in the file that presents as
a check while writing as its mechanism (`lint`, `check-brand`,
`check-design-tokens` compare without writing, per flags/comments
above). §3 judged its omission from `verify` deliberate and
documented; this finding is narrower — the write-first shape means
a local run is never a pure observation, and a crashed generation
leaves the tree modified in ways `git status` attributes to the
developer, not the check.

### 4.3 Environment, working-directory and parallelism assumptions

```bash
$ grep -n "set dotenv-load" justfile
6:set dotenv-load := true

$ just --dump | grep -n "working-directory\|no-cd"
(no output, exit 1)

$ grep -n "NARRE_E2E_API_PORT\|NARRE_E2E_WEB_PORT\|NARRE_DEV_DB_PORT\|NARRE_TEST_DB_PORT" .env.example justfile docker-compose.dev.yml
.env.example:10:# A full URL wins over NARRE_DEV_DB_PORT and keeps its own port; leave it
.env.example:142:# default (http://127.0.0.1:$NARRE_E2E_WEB_PORT and
.env.example:143:# http://localhost:$NARRE_E2E_WEB_PORT, or port 3100 when unset); an explicit
.env.example:145:# NARRE_E2E_API_PORT=8001
.env.example:146:# NARRE_E2E_WEB_PORT=3101
.env.example:152:# keeps its own port; with it left unset, NARRE_DEV_DB_PORT moves the compose
.env.example:154:# NARRE_TEST_DB_PORT moves the test server.
.env.example:158:# NARRE_DEV_DB_PORT=5442
.env.example:159:# NARRE_TEST_DB_PORT=5443
justfile:6:set dotenv-load := true
justfile:17:# NARRE_E2E_API_PORT / NARRE_E2E_WEB_PORT configures `just dev` and the E2E
justfile:21:# spellings (http://127.0.0.1:$NARRE_E2E_WEB_PORT and
justfile:22:# http://localhost:$NARRE_E2E_WEB_PORT, default port 3100) unless
justfile:29:    web_port="${NARRE_E2E_WEB_PORT:-3100}"
justfile:31:    uv run uvicorn app.api.main:app --reload --port "${NARRE_E2E_API_PORT:-8000}"
justfile:34:# NARRE_E2E_WEB_PORT itself, no flag needed here.
justfile:281:# NARRE_DATABASE_URL or NARRE_DEV_DB_PORT reaches alembic unchanged.
docker-compose.dev.yml:11:      - "127.0.0.1:${NARRE_DEV_DB_PORT:-5432}:5432"
docker-compose.dev.yml:32:      - "127.0.0.1:${NARRE_TEST_DB_PORT:-5433}:5432"
```

Port knobs and defaults, from the quoted lines: `NARRE_E2E_API_PORT`
default 8000 (`justfile:31`; `.env.example:138` "Unset means
8000/3100"), `NARRE_E2E_WEB_PORT` default 3100 (`justfile:29`),
`NARRE_DEV_DB_PORT` default 5432 (`docker-compose.dev.yml:11`;
`.env.example:151`), `NARRE_TEST_DB_PORT` default 5433
(`docker-compose.dev.yml:32`). A full `NARRE_DATABASE_URL` /
`NARRE_TEST_DATABASE_URL` wins over the port knobs
(`.env.example:151-157`, `justfile:281`).

| Assumption | Evidence | Finding |
| --- | --- | --- |
| `.env` is load-bearing via the file's only setting; absent keys fall back silently where `:-` defaults exist | `justfile:6` `set dotenv-load := true` (the one setting, §1); header `:3-5` "`.env` is the whole configuration surface: copy .env.example to .env before `just dev`"; fallbacks `:29`, `:31` | F-22 |
| Identical default ports on every checkout/machine | defaults table above; `docker-compose.dev.yml:11,32` host binds; mitigation documented at `.env.example:145-146,158-159` and `docs/dev/QUICKSTART.md:54-57` | F-23 |
| No recipe pins its working directory; all paths relative | `just --dump` grep exit 1 above; relative paths e.g. `test-results` (`justfile:170`), `.nvmrc` (`:50`), `docker-compose.dev.yml` (`:10,14`), `fuzz/workdir` (`:213`), `web/coverage/lcov.info` (`:229`) | F-24 |
| Shared mutable paths across recipes/runs | `test-results/` (§4.2, F-20); `fuzz/workdir` (`:213-214`, `.gitignore:35`); `coverage.xml` from `test-cov` (`:152`; `.github/workflows/_test.yml:104-110` "coverage.xml is always produced by test-cov", upload path `coverage.xml`); `web/coverage/` (`:220,229`), `video/coverage/` (`:255,262`) with in-place rewrite (`scripts/sonar_lcov.py:52`) | F-25 |
| Worker count sampled once from free memory at start | `test` `:133-138`; `test-e2e` `:185-186`; OOM history at `:160-163` (issue #776) | F-26 |

**F-22 — `dotenv-load` makes `.env` the silent configuration
surface.** Evidence: `justfile:6` (sole setting, §1) and header
`:3-5`. A developer who never copies `.env.example` to `.env` (or
whose `.env` predates a new knob) gets no error from the recipes
that read knobs with `:-` fallbacks — `dev-api` silently binds
8000/3100 with the loopback origins derived from the fallback
(`:29-31`). The failure mode on a differently-configured machine
is therefore a wrong-but-plausible stack, not a refusal. (Knobs
without `:-` fallbacks in the justfile — the database URL/port
resolution behind `db-init`/`db-revision` — are application code
outside this audit's body reading; `justfile:281` documents only
that the resolved URL reaches alembic unchanged.)

**F-23 — Default ports collide for a second checkout/stack on one
machine.** Evidence: defaults table above;
`docker-compose.dev.yml:11` and `:32` bind host ports
`127.0.0.1:${NARRE_DEV_DB_PORT:-5432}` / `${NARRE_TEST_DB_PORT:-5433}`;
`justfile:29,31` default the dev stack to 3100/8000. Two checkouts
that both keep the defaults cannot both bind the same host ports.
The mitigation exists and is documented (`.env.example:145-146`
example 8001/3101, `:158-159` example 5442/5443;
`docs/dev/QUICKSTART.md:54-57` "set … to disjoint values"), so
this is a documented assumption, not a hidden one — but the
protection is a manual copy-and-edit step taken before the first
`just dev-services`, and nothing in the recipes detects the
collision before the bind fails.

**F-24 — No recipe pins its working directory.** Evidence:
`just --dump | grep -n "working-directory\|no-cd"` → no output,
exit 1 (above); every path in the table's evidence column is
relative. Correctness of `test-results`, `.nvmrc`, the compose
file, `fuzz/workdir` and the coverage paths therefore depends
entirely on the working directory the runner supplies its recipe
shells — a behaviour this audit did not probe (no execution) and
whose documentation verification is Task 6's dependency, recorded
here without pre-judging it. What the static evidence does settle:
no recipe statement in the file pins, changes, or even mentions
its directory, so a proposal that needs a guaranteed cwd must add
that pin explicitly rather than assume one.

**F-25 — Shared mutable paths make concurrent runs interfere.**
Evidence in the table: both E2E recipes `rm -rf test-results`
(`justfile:170,202` — F-20's data-loss point is also a race: one
run deletes the other's traces mid-flight); `fuzz` shares
`fuzz/workdir` (`:213-214`, gitignored at `.gitignore:35`, crash
artifacts `fuzz/crash-*` at `.gitignore:32-34`); `test-cov`
produces the single `coverage.xml` (`:152`, `.gitignore:23`,
consumed at `_test.yml:104-110`); the coverage recipes each own
one tree (`web/coverage/` `:229`, `video/coverage/` `:262`) but
the normaliser rewrites its input in place
(`scripts/sonar_lcov.py:52`), so two runs of the same coverage
recipe race on read-modify-write of the same lcov file. The
frontend/video pair does not collide with each other (disjoint
trees); same-recipe concurrency and E2E-vs-E2E concurrency do.
The one deliberate exception inside a run: `test`'s xdist workers
each mint a per-run test database (`justfile:121` comment), so
intra-run parallelism is safe by design — the finding is about
concurrent *invocations*, not workers.

**F-26 — Free-memory worker sizing races concurrent runs and
differs between siblings.** Evidence: `test` samples
`MemAvailable` once (`justfile:133`) and sizes 4/2/1 workers
(`:135-138`); `test-e2e` samples once (`:185`) and sizes 2/1
(`:186`) — different thresholds on the same machine, and each
invocation sizes from the same snapshot independently, so two
concurrent runs can each grant themselves the machine's full
worker budget (the OOM shape recorded at `:160-163`, issue #776,
which is why `test-e2e`'s default is conservative). Attached runs
are exempt by design (`NARRE_E2E_ATTACH` forces serial at `:129`
and `:181-183`) — the race is specifically run-vs-run on the
default path.

### 4.4 Invocation consistency

```bash
$ grep -n "python3\|uv run" justfile
31:    uv run uvicorn app.api.main:app --reload --port "${NARRE_E2E_API_PORT:-8000}"
74:    uv run python -m scripts.brand_assets --check
78:    uv run python -m scripts.export_design_tokens
82:    uv run python -m scripts.export_design_tokens --check
96:    uv run ruff check app scripts e2e
97:    uv run ruff format --check app scripts e2e
102:    uv run pyright
108:    uv run python -m scripts.embedding_eval "$@"
112:    uv run ruff check --fix app scripts e2e
113:    uv run ruff format app scripts e2e
143:    uv run pytest app scripts/tests -v -n "$workers"
147:    uv run pytest {{file}} -v
152:    uv run pytest app scripts/tests --cov --cov-branch --cov-report=xml
158:    uv run pytest --noconftest scripts/tests/test_doc_paths.py app/kernel/tests/test_screenshot_assets.py app/kernel/tests/test_feature_inventory.py -q
176:    paths=$(uv run python -m scripts.affected --paths "{{scope}}" --worktree)
191:    uv run pytest $paths -v -m e2e --timeout=240 "${trace_flags[@]}" -n "$workers"
207:    exec uv run pytest "$@" -v -m e2e --timeout=240 "${trace_flags[@]}"
214:    uv run --group fuzz python -m scripts.fuzz_archive fuzz/workdir fuzz/corpus -max_total_time={{seconds}} -artifact_prefix=fuzz/
229:    python3 scripts/sonar_lcov.py web/coverage/lcov.info
242:    uv run python -m scripts.screenshots {{args}}
246:    uv run python -m scripts.demo_video_cli {{args}}
250:    uv run pyright scripts/demo_video_cli.py scripts/demo_video_manifest.py scripts/demo_video
262:    python3 scripts/sonar_lcov.py video/coverage/lcov.info video
266:    uv run python -m app.kernel.db.init
284:    NARRE_DATABASE_URL="$(uv run python -c 'from app.kernel.db.session import DATABASE_URL; print(DATABASE_URL)')" \
285:        uv run alembic revision --autogenerate -m "$1"
293:    uv run python -m scripts.generate_capabilities
294:    uv run python -m scripts.export_openapi
315:    uv run python -m scripts.new_capability {{name}}
320:    uv run python -m scripts.sonar "$@"
```

Verdict per site class:

- **Justfile `uv run` sites (28 lines above): justified.** Every
  Python entry point except the two below goes through the project
  environment (`uv run python -m …`, `uv run pytest`, `uv run
  ruff`/`pyright`), including inside shebangs (`:143,176,191,207`).
- **Justfile bare `python3` sites (`:229`, `:262`): silent-stale-
  interpreter risk — this deepens F-07, no new ID.** The two
  coverage recipes are the only justfile sites that bypass `uv`.
  §2 F-07 records the stdlib-only script and the remedy sketch
  (`uv run python scripts/sonar_lcov.py …`); §4 adds only the
  invocation-consistency framing: these two lines resolve
  `python3` from PATH at recipe time, so their interpreter is
  whatever the host has, unlike every neighbouring line.
- **Pre-commit direct `python3 scripts/check_*.py` (`:16`, `:66`):
  justified, on evidence.** Both hooks declare `language: system`
  (`.pre-commit-config.yaml:17,67`) — a system-interpreter hook by
  construction — and both scripts are stdlib-only by their import
  lists (`scripts/check_secrets.py:41-51`, `scripts/check_commit_msg.py:24-26`,
  no third-party imports). The justification is the import lists
  plus the hook type, not an assumed interpreter guarantee.
- **CI direct `python3` before any `uv sync`: justified, on
  explicit evidence.** `.github/workflows/pins.yml:47-52` ("The
  runner's python3, no uv sync: the script is stdlib only"),
  `.github/workflows/ci.yml:148-149` and
  `.github/workflows/nightly.yml:80-86` state the same reasoning
  in-tree for `scripts/check_pins.py` and `scripts/affected.py`.
  These sites earn the bare call from a stated stdlib-only
  contract; the justfile's two coverage sites carry no such
  statement at the call site, which is the asymmetry F-07 names.

Determinism evidence from section 1 (not re-run here): the local
`just check` probe exited 0 in 41s, but its `lint` leg's Biome
output carried `biome.json:2:14` "configuration schema version does
not match the CLI version 2.6.8" (declared `2.6.6`), an internal
diagnostic on `web/lib/api/schema.d.ts` ("reached the limit of
200,000 … Potential bug"), and a closing `Found 1 info.` after
`Checked 300 files in 3s.` (§1 probe log, verbatim segment). The
leg that produced it is `justfile:98` (`pnpm exec biome lint
--error-on-warnings`).

**F-27 — The `lint` gate passes with an info-level
schema-mismatch warning, so the stale declaration is invisible.**
The Biome CLI is pinned: `package.json:7`
(`"@biomejs/biome": "2.6.8"`) and `pnpm-lock.yaml:149`
(`'@biomejs/biome@2.6.8'`), so the `2.6.8` in §1's probe output
is exactly that pin, not an unpinned local tool. The skew is the
stale schema declaration instead: `biome.json:2` declares schema
`2.6.6` against the pinned `2.6.8` CLI. Evidence: `justfile:98`
above plus §1's verbatim warnings (schema 2.6.6 declared vs CLI
2.6.8 found; internal `schema.d.ts` diagnostic; exit 0, `Found 1
info.`). The defect is not invocation resolution — `pnpm exec`
resolves the workspace-local binary, falling back to a global one
only when `node_modules` is absent — but that the gate reports
success while carrying the mismatch as an info-level warning,
leaving the stale `biome.json:2` declaration invisible in a green
run (next to an internal-tool diagnostic a reader likewise cannot
act on). §3 cited the same warnings under F-11 (the replicated CI
leg); the determinism defect — a pinned CLI drifting from its
declared schema while the gate passes — is this section's finding.
Whether CI prints the same warnings was not probed and is not
asserted; the fix this frames is updating the schema declaration
or making the warning fatal, not pinning Biome in the justfile.

### 4.5 Tool pinning gap

```bash
$ grep -rn "just-version" .github/
.github/actions/setup/action.yml:18:  just-version:
.github/actions/setup/action.yml:77:        key: just-${{ runner.os }}-${{ runner.arch }}-${{ inputs.just-version }}
.github/actions/setup/action.yml:83:        JUST_VERSION: ${{ inputs.just-version }}
.github/workflows/nightly.yml:149:      just-version: "1.58.0"
.github/workflows/ci.yml:58:      just-version: "1.58.0"
.github/workflows/_lint.yml:24:      just-version:
.github/workflows/_lint.yml:74:          just-version: ${{ inputs.just-version }}

$ grep -rn "1\.58\.0" .github/ justfile
.github/actions/setup/action.yml:21:    default: "1.58.0"
.github/workflows/nightly.yml:149:      just-version: "1.58.0"
.github/workflows/ci.yml:58:      just-version: "1.58.0"

$ ls -la .mise.toml .tool-versions .devcontainer
ls: cannot access '.mise.toml': No such file or directory
ls: cannot access '.tool-versions': No such file or directory
ls: cannot access '.devcontainer': No such file or directory

$ grep -rn "just" .github/dependabot.yml
6:# whole file — which stops every updater, not just this one. Actions run weekly

$ grep -n "just" scripts/check_pins.py
(no output, exit 1)

$ grep -n "name=" scripts/check_pins.py
81:        name="actionlint",
87:        name="actionlint-digest",
93:        name="zizmor",
99:        name="pip-audit",
105:        name="pgvector",
133:        name="pgvector-pg18",
146:        name="postgres",

$ grep -n "just --version\|1\.51\|1\.58" justfile
(no output, exit 1)
```

CI pins `just-version: "1.58.0"` at `ci.yml:58`, passed through
`_lint.yml:24-27,74` (required input, forwarded verbatim) and
repeated at `nightly.yml:149`; the setup action defaults the same
value (`action.yml:21`) and carries the manual machinery the
brief cites: cache-the-binary steps and a retrying download
(`action.yml:67-104`, cache key at `:77`, `JUST_VERSION` env at
`:83`), PATH wiring (`:106-114`) and a `just --version` verify
(`:116-118`). Three files must therefore agree on `1.58.0` by
hand. Locally there is no pin at all: no `.mise.toml`,
`.tool-versions` or `.devcontainer` (ls errors above).
Dependabot has no just updater (the sole `just` hit in
`dependabot.yml` is the English word at `:6`), and
`scripts/check_pins.py` does not track just — its seven `PINS`
(`:81-146`, quoted above) are actionlint (×2), zizmor, pip-audit,
pgvector (×2) and postgres, none a just version, despite the
module's stated purpose of catching pins Dependabot cannot see
(`scripts/check_pins.py:1-10`). `docs/dev/QUICKSTART.md:16-27`
names just as a requirement (`:22`, link text `just`, no version,
no install command in the block). The justfile itself contains
no version assertion (grep exit 1 above), while using the
version-sensitive features the brief names: `[positional-arguments]`
at `justfile:106,198,282,318` and parameter defaults at `:87`
(`scope="affected"`), `:125` (`workers=""`), `:167`, `:212`
(`seconds="300"`). (When each feature was introduced is Task 6's
documentation verification; this section asserts only that the
file uses them and asserts no floor.)

**F-28 — Local/CI `just` version skew (1.51.0 vs 1.58.0) with no
local pin and no minimum-version assertion.** Evidence: local
`just 1.51.0` (§1 header, Appendix A `just --version`) against the
CI pin `1.58.0` quoted above; no local pin file, no Dependabot or
`check_pins.py` coverage, no floor in the justfile. A contributor
installing any `just` (QUICKSTART `:22` gives no version or
install command) runs the audit's constructs — `[positional-arguments]`,
parameter defaults — at whatever version happens to be on PATH,
while CI runs 1.58.0 through hand-kept manual machinery. The
observed skew is 1.51.0↔1.58.0; the defect is the absence of any
mechanism that would catch a larger one. Remedy shapes (pin file,
`check_pins.py` entry, justfile floor check) are Task 7's, under
the governance budget; Task 6 owns which floors the used features
actually require.

### Classification summary

| Class | Constructs (lines) |
| --- | --- |
| `portable-as-is` | `dev-setup` `sed -e` line (`justfile:50`) — expression only |
| `extract-to-script` | `test` `/proc/meminfo`+`nproc` (`:133-134`, F-17); `test-e2e` `/proc/meminfo` (`:185`, F-18); `dev` job control (`:43-46`, F-19); E2E `trace_flags` arrays (`:171-207`, F-19) |
| `needs-runner-feature` | six bash shebangs + `pipefail` (`:27-28,40-41,126-127,168-169,200-201,301-302`, F-19) — availability/semantics to be verified in Task 6, not pre-judged here |

New findings in this section: F-17 (`test` sizing), F-18
(`test-e2e` no-fallback probe), F-19 (bash family), F-20
(`rm -rf test-results`), F-21 (`check-generated` writes),
F-22 (`dotenv-load` surface), F-23 (default-port collisions),
F-24 (no cwd pin), F-25 (shared mutable paths), F-26 (worker-size
race), F-27 (Biome resolution skew), F-28 (just version skew).
Deepened without renumbering: F-07 (bare `python3` framing, §4.4),
F-08 (`test-e2e` extraction target, F-18), F-09 (`db-reset` FORCE
and recreate window, §4.2).

## 5. Completeness: unwrapped and unreferenced entry points

Static audit only: no recipe was executed for this section, and no
workflow was run. Every `file:line` below is evidence at this task's
BASE (`31b7b71343f8b83253549800be406603c85a9dc3`, branch
`docs/justfile-audit`); the audited files (`justfile`, the three
`package.json` files, `scripts/`, `.github/`,
`.pre-commit-config.yaml`, `README.md`, `CONTRIBUTING.md`,
`TESTING.md`) are byte-identical between the audited commit named in
the report header (`02f125276`) and BASE (`git diff 02f125276 HEAD`
over those paths is empty), so every line cited is evidence at both
commits. This section consumes section 2's reference-count method
as-is and does not recount it: section 2 counted `just <name>`
references to recipes (the dead-recipe direction — exact-token
counts, the `\b` prefix-inflation caveat for `test`/`check`/`dev`/
`test-e2e`/`test-frontend`, and the exclusion list including this
report's self-quotation), and its zero-/near-zero-reference verdicts
(F-01 privatisation candidates, F-02 `format`/`db-shell`/`sonar`/
`dev-services-stop` deletions) already own the "wrappers nothing
references" half of completeness. The direction here is the inverse:
public entry points — package scripts, `scripts/*.py` modules, CI
workflows — that no recipe reaches, or reached only in part, and
workflows that bypass the recipe they duplicate. The probes are the
brief's own: the `python3 -c` JSON enumeration in 5.1, a listing of
`scripts/*.py` in 5.2, and `grep -rn "just " .github/workflows/`
plus a per-workflow script-invocation check in 5.3.

Verdicts use one closed enum for every entry point not already
reached through a recipe: `wrap` (it should gain, or in CI use, a
just recipe — stated only where a user-facing workflow needs the
recipe to exist), `leave` (correctly unwrapped: its canonical caller
is CI, a pre-commit hook, git, or a machine, or it is not an entry
point at all, and the citing line is the justification), and
`document` (correctly unwrapped in substance, but no document a
maintainer would consult names the direct command, so Task 7 owes a
documentation line, not a recipe). Entries already reached through a
recipe are marked `—`. Finding IDs continue sections 2–4
(`F-01`…`F-28`) in order of first appearance below: F-29 and F-30 in
5.1, F-31 in 5.2, F-32 in 5.3. Where an earlier section already owns
a finding this section touches (F-11's `_lint.yml` replication, F-14's
pre-commit web hook, F-02's `sonar` deletion, F-07's bare `python3`,
F-10's `screenshots` arguments), it is cited, not renumbered.

### 5.1 Package entry points

Probe (the brief's Step 1 command, verbatim, exit 0):

```bash
$ python3 -c "import json; [print(f, *json.load(open(f)).get('scripts', {})) for f in ('package.json','web/package.json','video/package.json')]"
package.json
web/package.json dev build start test typecheck generate test:coverage
video/package.json dev test test:coverage typecheck
```

The inventory-time expectation is confirmed exactly at BASE: the root
`package.json` carries no `scripts` object, web `start` and video
`dev` have no just wrapper, and every other web/video script is
reached through a recipe — in four cases (web `typecheck` and
`generate`, video `test` and `typecheck`) as one leg of a composite
recipe rather than a standalone recipe of its own. Per-script verdicts:

| Entry point | Body | Reached through | Verdict |
| --- | --- | --- | --- |
| root (`package.json:1-9`) | no `scripts` object; workspace name (`:2`), `packageManager` (`:5`), Biome devDependency (`:7`) | — (nothing to wrap) | — |
| `web` `dev` (`web/package.json:7`) | `vite` | `dev-web` (`justfile:35-36`), composed by `dev` (`justfile:44`) | — |
| `web` `build` (`web/package.json:8`) | `vite build && node scripts/generate-notices.mjs` | `build` (`justfile:237-238`); the notices step rides inside the pnpm script, so it is reached transitively | — |
| `web` `start` (`web/package.json:9`) | `vite preview --port 3100` | nothing: `grep -n preview justfile` → exit 1; `git grep` over the tracked tree finds only the definition and one historical design musing (`docs/superpowers/specs/2026-11-11-e2e-parallel-design.md:107`) | `document`, F-29 |
| `web` `test` (`web/package.json:10`) | `vitest run` | `test-frontend` (`justfile:217-218`) | — |
| `web` `typecheck` (`web/package.json:11`) | `tsc --noEmit` | `typecheck` leg (`justfile:103`) | — |
| `web` `generate` (`web/package.json:12`) | `pnpm dlx … openapi-typescript … -o lib/api/schema.d.ts` | `generate` leg (`justfile:295`) | — |
| `web` `test:coverage` (`web/package.json:13`) | `vitest run --coverage` | `test-frontend-cov` (`justfile:228`) | — |
| `video` `dev` (`video/package.json:7`) | `remotion studio` | nothing: `grep -n 'remotion\|studio' justfile` → exit 1; `git grep` finds only the definition | `document`, F-30 |
| `video` `test` (`video/package.json:8`) | `vitest run` | `video-check` leg (`justfile:253`) | — |
| `video` `test:coverage` (`video/package.json:9`) | `vitest run --coverage` | `test-video-cov` (`justfile:261`) | — |
| `video` `typecheck` (`video/package.json:10`) | `tsc --noEmit` | `video-check` leg (`justfile:252`) | — |

**F-29 — Web `start` (production preview) is unwrapped and named by
no document (`document`).** `web/package.json:9` defines the
conventional `start` script (`vite preview --port 3100`, serving the
production build on the same default port the dev server uses,
`justfile:33-34`); no recipe reaches it and, per the `git grep`
above, no live document instructs it. It is not a gate — the
`AGENTS.md:32` yardstick ("`just --list` is the whole command
surface, no hidden gates", restated at
`docs/dev/QUICKSTART.md:67-68`) governs gates, and sections 2–3
already verdict every gate — so the gap is discoverability of a
manual smoke step (`just build`, then preview), not a hidden gate.
Verdict `document`: Task 7 either names `pnpm --dir web start` after
`just build` where a maintainer looks for the production-preview
step, or wraps it at a cost of +1 public recipe against F-15's budget
(38 live vs the 24/27 spec budget; section 2's arithmetic already
spends the reduction to 28). Nothing in the tree instructs the step
today, so no user-facing workflow currently needs the wrapper.

**F-30 — Video `dev` (Remotion Studio) is unwrapped and omitted from
the demos runbook (`document`).** `video/package.json:7` defines
`remotion studio`, the interactive composition editor for the
standalone renderer; the workflow that would use it is documented at
`docs/demos/README.md:39-50` ("Run it"), which lists the direct
`pnpm --dir video install` (`:44`), `just demo-video` (`:45-49`) and
`just video-check` (`:50`) — and never Studio. The recipes that do
exist cover the renderer's other surfaces (`demo-video`,
`justfile:245-246`, capture-and-render; `video-check`,
`justfile:249-253`, pyright/biome/tsc/vitest), so Studio is the one
authoring surface neither reaches. Verdict `document`: add the
Studio line to the Run-it block at `docs/demos/README.md:41-50`,
where direct `pnpm` commands already appear (`:44`); wrapping it
would cost +1 public recipe (F-15) for a standalone workspace whose
install step is already documented unwrapped at the same place.

### 5.2 `scripts/*.py` entry points

Scope: the shell glob `scripts/*.py` — the 23 top-level modules
(`ls scripts/*.py`, exit 0). Two boundary notes, each verdicted in
one line so the glob is not mistaken for the whole tree: the only
tracked non-test subpackages are `scripts/embedding_eval/` (its
`__main__` is recipe-wrapped, `justfile:108`) and `scripts/demo_video/`
(library-internal, imported by `scripts/demo_video_cli.py:42-46`);
`scripts/tests/*` are reached through the test recipes
(`justfile:143`, `:152`, and the three-file subset at `:158`), not as
individual entry points. Classification follows the brief's five
classes; the caller column gives the primary referencing `file:line`
(one is enough where the justfile line is the wrapper).

| File | CLI entry | Primary caller (`file:line`) | Class | Verdict |
| --- | --- | --- | --- | --- |
| `scripts/affected.py` (`main` `:442`) | yes (`__main__` `:522`) | partial: `justfile:176` (`--paths "{{scope}}" --worktree` only); CI modes: `.github/workflows/ci.yml:164,185`, `.github/workflows/nightly.yml:86`, `.github/actions/release-pr/action.yml:95` | recipe-wrapped (local mode) + CI-only (full CLI, parser `:415-438`) | `leave` |
| `scripts/brand_assets.py` (`main` `:586`) | yes (`:598`) | `justfile:74` (`--check` only); writer documented only at `scripts/brand_assets.py:21` | recipe-wrapped (check mode only) | `wrap`, F-31 |
| `scripts/check_commit_msg.py` (`main` `:209`) | yes (`:228`) | `.pre-commit-config.yaml:66` (`language: system` `:67`, commit-msg stage `:68`) | pre-commit-only | `leave` |
| `scripts/check_pins.py` (`main` `:390`) | yes (`:415`) | `.github/workflows/pins.yml:52` (stdlib comment `:47-48`) | CI-only | `leave` |
| `scripts/check_secrets.py` (`main` `:311`) | yes (`:347`) | `.pre-commit-config.yaml:16` (staged mode); full-history manual mode at `CONTRIBUTING.md:234`, `scripts/check_secrets.py:8` | pre-commit-only (+ documented manual mode) | `leave` |
| `scripts/demo_video_cli.py` (`main` `:542`) | yes (`:562`) | `justfile:246` | recipe-wrapped | — |
| `scripts/demo_video_manifest.py` | no `main` | `scripts/demo_video_cli.py:46`; named as a pyright input at `justfile:250` | library-internal | `leave` |
| `scripts/export_design_tokens.py` (`main` `:81`) | yes (`:104`) | `justfile:78` (write), `:82` (`--check`) | recipe-wrapped | — |
| `scripts/export_openapi.py` (`main` `:40`) | yes (`:49`) | `justfile:294`; also imported in-process at `scripts/merge_json.py:132` | recipe-wrapped | — |
| `scripts/fuzz_archive.py` (`main` `:63`) | yes (`:68`) | `justfile:214` | recipe-wrapped | — |
| `scripts/generate_capabilities.py` (`main` `:1819`) | yes (`:1857`) | `justfile:293` | recipe-wrapped | — |
| `scripts/merge_json.py` (`main` `:147`) | yes (`:197`) | git drivers configured at `CONTRIBUTING.md:275,277`, declared at `.gitattributes:1-4` | documentation-only (git merge driver) | `leave` |
| `scripts/new_capability.py` (`main` `:82`) | yes (`:127`) | `justfile:315` | recipe-wrapped | — |
| `scripts/normalize_content.py` (`main` `:168`) | yes (`:185`) | its own docstring (`:13-14`); tests import it at `scripts/tests/test_normalize_content.py:8` | documentation-only (one-time backfill) | `leave` |
| `scripts/screenshot_manifest.py` | no `main` | `scripts/screenshots.py:61` | library-internal | `leave` |
| `scripts/screenshots.py` (`main` `:1259`) | yes (`:1290`) | local: `justfile:242`; CI bypass: `.github/workflows/screenshots.yml:97` | recipe-wrapped locally, bypassed in CI | `wrap` (CI side), F-32 |
| `scripts/screenshots_decide.py` (`main` `:109`) | yes (`:127`) | `.github/workflows/screenshots.yml:52` | CI-only | `leave` |
| `scripts/screenshots_pr.py` (`main` `:94`) | yes (`:116`) | `.github/workflows/screenshots.yml:117` | CI-only | `leave` |
| `scripts/screenshots_publish.py` | no `main` | `scripts/screenshots.py:62` (`publish`) | library-internal | `leave` |
| `scripts/side_by_side.py` (`main` `:101`) | yes (`:128`) | its own docstring (`:12-15`); tests at `app/kernel/tests/test_side_by_side.py:11` | documentation-only (one-off artifact) | `leave` |
| `scripts/sonar.py` (`main` `:184`) | yes (`:198`) | `justfile:320` (the `sonar` recipe section 2 deletes under F-02) | recipe-wrapped today; direct command survives under F-02 | `leave` (via F-02) |
| `scripts/sonar_lcov.py` | `__main__` only (`:61`) | `justfile:229,262` (bare `python3`, F-07) | recipe-wrapped | — |
| `scripts/stitch_download.py` (`main` `:40`) | yes (`:81`) | `docs/design/stitch/README.md:250` ("batch helper", stdlib only); usage at `scripts/stitch_download.py:4-6` | documentation-only | `leave` |

Counts: 8 fully recipe-wrapped (`demo_video_cli`,
`export_design_tokens`, `export_openapi`, `fuzz_archive`,
`generate_capabilities`, `new_capability`, `sonar` today, `sonar_lcov`);
3 partially wrapped (`affected`, `brand_assets`, `screenshots`);
3 CI-only (`check_pins`, `screenshots_decide`, `screenshots_pr`);
2 pre-commit-only (`check_commit_msg`, `check_secrets`); 3
library-internal (no `main`, imported by a wrapped sibling:
`demo_video_manifest`, `screenshot_manifest`, `screenshots_publish`);
4 documentation-only (`merge_json`, `normalize_content`,
`side_by_side`, `stitch_download`). The `leave` verdicts rest on the
cited caller being the entry point's canonical surface, not on the
absence of a recipe: `affected.py`'s recipe-unreached modes
(`--json`/`--docs-only`/`--base`/`--release-pr`/`--all`/`--none`,
parser at `scripts/affected.py:415-438`) answer CI-matrix questions
before any `uv sync` (`ci.yml:148-164`, `nightly.yml:80-86`) while the
recipe already wraps the local question (`justfile:176`);
`check_secrets.py`'s staged mode is the hook (`:16`) and its
full-history mode is documented at both `CONTRIBUTING.md:234` and
`scripts/check_secrets.py:6-8`, with CI deliberately running
`gitleaks-action` instead (`_lint.yml:94`, stated at
`scripts/check_secrets.py:8`); `merge_json.py` is invoked by git per
clone configuration (`CONTRIBUTING.md:275,277`), a surface a recipe
cannot replace; `normalize_content.py` is a one-time backfill with a
dry-run default (`scripts/normalize_content.py:8-14`);
`side_by_side.py` composes a named one-off artifact and is "not a
gate" by its own header (`scripts/side_by_side.py:6-8`);
`stitch_download.py` is a documented, stdlib-only batch helper whose
bare-`python3` usage line (`scripts/stitch_download.py:5`) is the
same justified class section 4 records for the pre-commit scripts.

**F-31 — The brand-asset writer has no recipe, while its check does
(`wrap`).** The pair is split at `justfile:73-74`: `check-brand`
runs `scripts.brand_assets --check` and nothing runs the writer
(`main` dispatches on `--check` at `scripts/brand_assets.py:594`).
The writer's only instruction in the tracked tree is its module
docstring (`scripts/brand_assets.py:21`); a `git grep` outside
plans/specs/tests finds no other surface naming the command. The
check's own failure text tells the maintainer to regenerate —
"differs from the generator; rerun it" (`scripts/brand_assets.py:531`,
`:554`) — but no recipe reaches the generator it names. The
asymmetry is local and exact: the sibling pair is fully wrapped
(`design-tokens` writer `justfile:77-78` beside
`check-design-tokens` `justfile:81-82`, named at `AGENTS.md:167`).
Verdict `wrap`: Task 7 should give the writer a recipe paired with
`check-brand` (interacting with F-01's privatisation of the check
leg), at a cost of +1 public recipe against F-15's budget and
section 2's 38→28 arithmetic. The cheaper fallback, if Task 7
spends the slot elsewhere, is `document`: name the writer command in
the check's failure path or beside `justfile:73`. Unlike the
one-time tools above, this writer is the recurring regeneration half
of a standing gate, which is why it is a finding and they are not.

### 5.3 CI bypasses

Probe: `grep -rn "just " .github/workflows/` (14 workflow files),
read as real `run:` invocations versus comments, input descriptions
(`_lint.yml:25`), and one English false positive (`codeql.yml:62`,
"the very commit that just landed"). Real invocations were then
cross-checked per workflow for direct script/tool calls that
duplicate a recipe body (`python3`, `uv run python`, `uv run …`,
`pnpm …`). Eight workflows invoke recipes; six invoke none.
Per-workflow verdicts (one line each for the six, as the brief
requires):

| Workflow | `just` invocations (`run:` lines) | Direct calls beside/bypassing recipes | Verdict |
| --- | --- | --- | --- |
| `_lint.yml` | `lint` `:75`, `typecheck` `:77`, `check-brand` `:84`, `check-design-tokens` `:88`, `test-docs` `:91`, `check-generated` `:93` | gitleaks action `:94` (no recipe; local equivalent documented, 5.2) | wrapped; gitleaks `leave`; replication itself is F-11 |
| `_test.yml` | `test` `:88`, `test-cov` `:91` | none | wrapped |
| `_e2e.yml` | `test-e2e "$CAPABILITY" 2` `:126` | Playwright install `:100` (documented at `docs/demos/README.md:43`, `CONTRIBUTING.md:202`); browser-start heredoc `:103-110`, stated "not a `just` recipe" at `:98-99` | wrapped; probe `leave` |
| `ci.yml` | `test-frontend-cov` `:497`, `build` `:575`, `video-check` `:611`, `test-video-cov` `:619`; reusable `_lint` `:52`, `_test` `:210`, `_e2e` `:244` | `affected.py` modes `:164,:185` (`leave`, 5.2); Sonar scan action `:554` (the scanner reading wrapped coverage artifacts, not the `scripts.sonar` query recipe); video install `:610` with its guard `:603-609`; workflow-lint docker actionlint `:656` + zizmor `:658` (header `:628-634`); dependency-review `:279` (PR-diff API by construction) | wrapped, beside-items `leave` |
| `codeql.yml` | none (real) — `:62` is prose | CodeQL init `:124` / analyze `:139` actions, matrix `:95-108` | `leave` — justified: advanced-setup advisory analysis (header `:3-7`); no local recipe equivalent is wanted |
| `fuzz.yml` | `fuzz 600` `:61` | none (local equivalent stated at `:6`) | wrapped |
| `mutation.yml` | none | mutmut via `uv run --with` `:175,:197,:302,:320`; `python3` heredocs at `:100,:321` (5.3.1) | `leave` — justified: monthly advisory rotation in a 60-minute CI job (header `:1-17`); no mutation recipe exists to bypass |
| `nightly.yml` | `test-frontend` `:190`, `build` `:207`; reusable `_lint` `:143`, `_test` `:166`, `_e2e` `:229` | `affected.py --all` `:86` (`leave`, 5.2); audit job `uv export` `:113`, `uvx pip-audit` `:116`, `pnpm audit` `:120,:129` (header `:90-96`) | wrapped; audit/resolver `leave` |
| `pins.yml` | none | `python3 scripts/check_pins.py --json` `:52` | `leave` — justified: the workflow's sole purpose (header `:3-12`), stdlib comment `:47-48` |
| `publish.yml` | `test-e2e chat` `:234` (container leg) | docker/`gh`/cosign release plumbing throughout; `python3` heredocs at `:498,:597` (5.3.1) | wrapped (E2E leg); plumbing `leave` — no publish recipe exists to bypass |
| `release-gates.yml` | `check-generated` `:86`, `test-e2e chat` `:214` | docker container plumbing beside them | wrapped |
| `release-please.yml` | none | `release-please-action` `:62` | `leave` — justified: API-bound release orchestration (header `:3-4,23-29`); its local grammar guard is the pre-commit script in 5.2 |
| `scorecard.yml` | none | `scorecard-action` `:77` | `leave` — justified: repo-posture grading published to OSSF (header `:3-11`) |
| `screenshots.yml` | none | `screenshots_decide` `:52` and `screenshots_pr` `:117` (`leave`, 5.2/5.3.1); Playwright install `:95` (`leave`, documented); **`scripts.screenshots` direct at `:97`** | bypass — `wrap`, F-32 |

Two boundary lines so the table is not over-read. First, the
composite actions under `.github/actions/` are workflow plumbing,
not recipes: the only one calling a `scripts/` entry point is
`release-pr`, loading `affected.py` in-process
(`.github/actions/release-pr/action.yml:95`, heredoc `:84-104`) —
the same CI-only `affected` surface verdicted `leave` in 5.2 — and
`container-upgrade`'s `python3 -c` JSON probes
(`.github/actions/container-upgrade/action.yml:57,61,67,77,79`) are
the same inline-stdlib class as 5.3.1, `leave`. Second, the
container build/smoke/promote plumbing duplicated across
`publish.yml`, `release-gates.yml` and `nightly.yml` is not a
recipe bypass: no recipe performs container publication, so there
is no recipe body for those steps to drift from.

#### 5.3.1 CI `python3` sites in `publish.yml`, `mutation.yml`, `screenshots.yml`

This closes the declined-to-judge list section 4.4 recorded for
these three files. Each site is verdicted on its import evidence,
the same standard section 4 applied to the justified
`pins.yml:47-52`/`ci.yml:148-164`/`nightly.yml:80-86` sites: a bare
`python3` earns its place where the code is stdlib-only and no
recipe body is duplicated. None of the six duplicates a recipe —
there is no tag-promotion, rotation-picking, notes-cleaning, or
mutation recipe to wrap them — so none is a bypass; extracting the
inline logic into tested `scripts/` modules would be a Task 7
extraction proposal if the logic grows, not a completeness defect
today.

| Site | Invocation | Evidence | Verdict |
| --- | --- | --- | --- |
| `publish.yml:498` | `python3 - "$tags_file" "$VERSION" <<'PY' >> "$GITHUB_OUTPUT"` (shared-tag picker) | imports `re`, `sys` (`publish.yml:499-500`); runs in the `publish` job (`:415`…) which has no setup action — runner python is the only interpreter present | `leave` |
| `publish.yml:597` | `python3 - "$body_file" "$clean_file" <<'PY'` (draft-notes cleaner) | imports `sys` only (`publish.yml:598`); same job, same reasoning | `leave` |
| `mutation.yml:100` | `python3 - "$rotation_year" "$rotation_month" <<'PY'` (slice picker) | imports `json`, `os`, `sys` (`mutation.yml:101-103`); in-tree comment states the standard-library reading (`:106-109`) | `leave` |
| `mutation.yml:321` | `python3 - <<'PY'` (untested-function summariser over mutmut estimates) | imports `os`, `re`, `Counter` (`mutation.yml:322-324`) | `leave` |
| `screenshots.yml:52` | `python3 -m scripts.screenshots_decide …` | stdlib imports (`scripts/screenshots_decide.py:28-33`); the `decide` job is checkout-only (`screenshots.yml:40-55`) — no setup action, by design for a 5-minute gate job | `leave` |
| `screenshots.yml:117` | `python3 -m scripts.screenshots_pr …` | stdlib imports (`scripts/screenshots_pr.py:22-28`); CI-only workflow glue querying `gh` with the repository from the environment (`screenshots.yml:99-117`) | `leave` |

**F-32 — The Screenshots workflow bypasses its recipe while two
documents claim it runs the recipe (`wrap`).** The recipe is one
line — `uv run python -m scripts.screenshots {{args}}`
(`justfile:241-242`, arguments unquoted per F-10) — and the workflow
runs the same script directly with explicit arguments:
`uv run python -m scripts.screenshots --out assets/screenshots
--index docs/screenshots/README.md` (`screenshots.yml:97`).
Statically it uses the same *script*, bypassing the recipe; the
explicit arguments equal the script defaults today
(`--out` `scripts/screenshots.py:1266`, `--index` `:1272`), so
behaviour is identical at BASE and script-level changes reach both
surfaces. The drift the bypass permits is everything a recipe
would add around that line: pre-steps, environment, argument
translation, or a changed default — none would reach CI — plus the
converse, workflow-explicit arguments silently diverging from the
script defaults or the recipe's `{{args}}` surface (so F-10's fix,
when it lands in the recipe, would leave this second call site
untouched). The false claim stands in two places:
`README.md:207` ("The `Screenshots` GitHub Action uses the same
recipe.") and `CONTRIBUTING.md:216` ("The same recipe runs as the
`Screenshots` workflow.") are false as written. Verdict `wrap`:
replace `screenshots.yml:97` with the recipe invocation
(`just screenshots --out assets/screenshots --index
docs/screenshots/README.md`; the two argument tokens contain no
spaces, so F-10's re-split caveat does not bite them) — the job
already carries the setup action that installs just
(`screenshots.yml:84-87`; installer at
`.github/actions/setup/action.yml:79-104`), so no recipe is added
and the public count is unchanged — making both documents true.
This is a static reading; the workflow was not run. The fallback,
if Task 7 prefers zero workflow change, is `document`: correct both
sentences to "same script, bypassing the recipe".

Completeness summary. Package scripts: 11 defined, 9 reached through
a recipe (4 of them as composite legs), 2 unwrapped and verdicted
`document` (F-29, F-30), root `package.json` defining none.
`scripts/*.py`: 23 top-level modules — 8 fully recipe-wrapped,
3 partially wrapped (one `wrap` finding, F-31; one CI bypass, F-32;
`affected` justified `leave`), 3 CI-only, 2 pre-commit-only,
3 library-internal, 4 documentation-only, all `leave` with their
canonical caller cited. Workflows: 14 files — 8 invoke recipes
directly (two of them, `ci` and `nightly`, also calling the
reusable `_lint`/`_test`/`_e2e` definitions), 6 invoke
none, of which 5 are justified `leave` in their own headers
(`codeql`, `mutation`, `pins`, `release-please`, `scorecard`) and 1
(`screenshots`) bypasses its recipe (F-32). New findings in this
section: F-29 (web `start`, `document`), F-30 (video `dev`,
`document`), F-31 (brand writer, `wrap`), F-32 (screenshots CI
bypass, `wrap`). Budget effect for Task 7's arithmetic: the two
`document` verdicts cost 0; adopting both `wrap` verdicts costs
+1 public recipe (F-31's writer) and +0 (F-32 reuses `screenshots`),
against section 2's privatise/delete/merge reduction to 28 and
F-15's 24/27 budget — and wrapping F-29/F-30 instead would cost +1
each. Cross-references without renumbering: F-11 (`_lint.yml`
replication), F-14 (pre-commit web duplicate), F-02 (`sonar`
deletion leaving `scripts/sonar.py` direct), F-07 (`sonar_lcov.py`
bare `python3` at `justfile:229,262`), F-10 (`screenshots`/`demo-video`
unquoted `{{args}}`).

## 6. Runner evaluation

Documentation-based evaluation only: no candidate was installed or
trialled, and no repository recipe was executed for this section. Every
feature claim below is sourced from primary documentation fetched on
2026-12-12 (official manuals and the candidates' own repositories,
reached directly and through Context7 library resolution: casey/just,
websites/mise_jdx_dev, websites/taskfile_dev, websites/gnu_software_make_manual,
nat-n/poethepoet), recorded in the evidence codes under the matrix
with source URL and access date 2026-12-12. The one permitted exception
is a scratch probe of the already-installed local just (1.51.0, in
/tmp/opencode/just-task6-probe/, never presented as 1.58.0 evidence):
an eight-recipe justfile exercising [private] direct invocation and
dependency use, [confirm] with piped n, [group], [doc],
--dry-run over a dependency, set dotenv-load, and the default
working directory from a subdirectory; outcomes are quoted in 6.3.
A claim that could not be sourced is marked U (unknown) in the
evidence column and earns no credit; absence of a directive in the
fetched primary pages is recorded as U, not asserted as proof the
feature does not exist anywhere. This section consumes sections 1-5:
38 recipes and their feature usage ([positional-arguments] 4x,
dotenv-load, six bash shebangs, body-call composition — sections 1-2),
the Linux-only body inventory of section 4 (F-17...F-19, F-24),
unwrapped entry points (section 5), and the 38-vs-24/27 budget
(F-15, section 3). Finding IDs F-01...F-32 stand as written in
sections 2-5; this section opens no new finding (see the close of
6.4). Recipe-body portability is scored separately from the runner
at every row: no candidate inherits credit for fixing
/proc/meminfo, nproc, bash-array or trap bodies (section 4).

### 6.1 Feature evidence, candidate by candidate

Scores use the brief's scale: 3 strongest (for migration cost:
cheapest), 0 fails the criterion or earns no sourced credit.
Weights sum to 100: cross-platform execution incl. Windows 30,
install/pinning and CI reuse 20, recipe semantics (deps, groups,
confirm, private, doc, dry-run, dotenv) 20, migration cost for
38 recipes plus CI/doc references 15, familiarity and lock-in risk 15.

**just (kept, better used).** Cross-platform: supported on
Linux/macOS/Windows [J-INDEX]; default shell is sh -cu, and just
"uses sh on Windows by default", with [windows] on the shell
setting (e.g. PowerShell) as the selection mechanism [J-SHELL];
OS-conditional recipes exist ([unix]/[windows]/[linux]/
[macos] attributes, recipes since 1.8.0, any top-level item since
1.56.0) [J-ATTR][J-README]. Shebang recipes are saved to a temp file
and run by their interpreter; on Windows just splits the shebang
line and invokes it with the temp file as final argument, so a bash
shebang still presupposes bash there [J-SHEBANG]. Semantics: prior
dependencies run before the recipe, && subsequent dependencies
after it, and a recipe with identical arguments runs once per
invocation [J-README]; [group('name')] 1.27.0 groups --list
output [J-ATTR][J-README]; [confirm] 1.17.0 and
[confirm(PROMPT)] 1.23.0 require terminal confirmation,
overridable wholesale with --yes [J-ATTR][J-README];
[private] 1.10.0 hides a recipe from --list/--summary
(direct-by-name behaviour probed, 6.3) [J-ATTR][J-README];
documentation comes from preceding comments (only the last line is
shown — F-03) or [doc(...)] 1.27.0 (const-expression form
1.56.0) [J-ATTR][J-README]; --dry-run expands dependency bodies
(probe, 6.3); set dotenv-load loads a .env file if present,
with dotenv-filename/dotenv-path/dotenv-override/
dotenv-required siblings [J-SETTINGS][J-DOTENV]. Install/pinning:
package managers, pre-built binaries, or cargo install just
[J-INSTALL]; GitHub Actions via extractions/setup-just with a
just-version pin, or taiki-e/install-action [J-README]; this
repo already pins CI at 1.58.0 through its own setup action
(F-28, section 4) while local installs stay unpinned.

**mise tasks.** Cross-platform: run_windows replaces run on
Windows for TOML tasks [M-TOML]; the default inline shell is
sh -o errexit -c on Unix and cmd /c on Windows, overridable per
task or with mise run --shell [M-RUN]; file tasks note Windows
has no execute bit [M-FILE]. Semantics: depends runs
prerequisites, in parallel — their order does not set a sequence,
so sequential legs need run steps [M-TASKS]; confirm prompts
after dependencies have run [M-TOML]; hide = true
removes a task from mise tasks ls and completions while
mise run still runs it by name [M-TOML]; description is the
doc string [M-TOML]; mise run --dry-run/-n prints the tasks in
the order they would run [M-RUN]; dotenv loading is
[env] _.file = ".env" (missing files skipped) [M-ENV]. Grouping
by heading: U — no group-heading mechanism was sourced; file
tasks get db:migrate-style namespaced names from their path
[M-FILE]. Install/pinning and CI: the strongest pinning story of
the five — tool versions pinned or locked (mise.lock,
mise install --locked) [M-ENV][M-VERSIONS], and
jdx/mise-action installs mise plus the declared tools with
caching and an explicit mise version input [M-CI][M-ACTION]. That
same mechanism could pin just itself (F-28) whether or not mise
becomes the runner; the two decisions are separable.

**go-task (Taskfile).** Cross-platform: runs on Linux, macOS and
Windows through an embedded shell interpreter (a supported subset,
with set/shopt options such as pipefail); per-command and
per-task platforms restrictions ([windows],
[windows/amd64], GOOS/GOARCH names) skip non-matching work, and
bash/pwsh/cmd /c are invoked explicitly where needed
[T-PLATFORMS][T-ENV]. Semantics: deps run before cmds but
concurrently — entry order sets no execution order, so sequential
composition uses task calls inside cmds [T-DEPS]; prompt
asks for confirmation before commands run (declining exits 205;
--yes accepts automatically) [T-COND]; internal: true hides a
task from --list/--list-all and a direct CLI call fails
[T-DEF]; desc is the one-line doc string and summary the long
form [T-DEF]; --dry/-n prints commands but still executes
sh: variables while preparing them [T-RUN]; dotenv loads files
at root or per task, process environment winning by default
[T-ENV]. Grouping: taskfiles included under a namespace
(docs:build) [T-INCLUDES]; a --list group-heading mechanism
was U in the fetched pages. Install/pinning: binaries and
package managers [T-INSTALL]; CI via go-task/setup-task with an
exact or range version input (default 3.x, i.e. unpinned
unless set) [T-ACTION]. Working directory: tasks run from the
Taskfile's directory unless dir/{{.USER_WORKING_DIR}} says so
[T-RUN].

**GNU make.** Cross-platform: if SHELL is unset in the
makefile, the shell is /bin/sh; SHELL is never taken from the
environment — except on MS-DOS/MS-Windows, where the environment
value is used, with MAKESHELL as the MS-DOS override
[G-SHELL]. No sourced built-in picks a Windows shell or declares
OS-conditional targets: conditional directives (ifeq/ifdef)
compare variable strings [G-COND], and any OS test built on them
is makefile plumbing scored U here. Semantics: normal
prerequisites impose recipe order and timestamp rebuild
semantics (a newer prerequisite makes the target out of date);
order-only prerequisites (|) impose order without the rebuild
trigger [G-PREREQ]; .PHONY is the mechanism that keeps a phony
target always running [G-PHONY]; -n/--dry-run prints recipes
without executing most of them (makefile-remaking recipes still
run) [G-DRY]. Groups, private targets, confirmation prompts,
doc-string directives and dotenv loading: U — no native
directive for any of them was located in the fetched manual
pages, so none earns credit. Install/pinning and CI setup:
U in the fetched pages (no pinning or setup-action mechanism
sourced), hence no credit.

**poe (Poe the Poet).** Declares tasks in pyproject.toml
(or poe_tasks.toml) for poetry/uv projects, composable in
sequence, in parallel or as a DAG [P-README]. Cross-platform:
shell tasks search for a POSIX shell (sh, bash, zsh); on
Windows poe first looks for Git Bash at its usual location, then
the PATH [P-SHELL]; a per-task interpreter (posix, pwsh,
powershell, ...) or an interpreter preference list such as
["posix", "pwsh"] selects otherwise [P-SHELL]; cmd/script/
expr tasks need no shell [P-README]. OS-conditional task
variants: U — none sourced. Semantics: deps run before the
task, uses captures another task's output, sequence composes
in order [P-OPT][P-COMP]; [tool.poe.groups.<name>] groups tasks
under headings with an optional shared executor [P-HELP];
help is the doc string [P-HELP][P-OPT]; -d/--dry-run prints
without running [P-HELP]; envfile loads env files before the
task [P-OPT]. Private tasks: underscore-prefixed tasks are
"hidden" composition inputs in the composition guide's own
example [P-COMP]; that direct invocation then errors is stated in
the repo's agent-skill reference (a weaker source than the user
guide, flagged as such) [P-SKILL]. Confirmation prompts: U —
zero confirm/prompt hits across the fetched options, help,
composition, installation and shell pages, so no credit.
Install/pinning: global via pipx, uv tool install, brew or pip;
per-project as a dev dependency (uv add --dev poethepoet,
poetry add --group dev poethepoet) run through uv run poe /
poetry run poe [P-INSTALL]. No dedicated CI setup action was
sourced (U); CI reuse rides on the project's existing uv sync.

### 6.2 Weighted scoring matrix

One line of evidence per cell; codes resolve to the sources below
(Section 6 sources). U sub-claims earn no credit, per the method note.

| Criterion (weight) | just | mise tasks | go-task | GNU make | poe |
| --- | --- | --- | --- | --- | --- |
| Cross-platform incl. Windows (30) | **2** — Windows supported, [windows] shell selection sourced, but default sh and shebang-split on Windows [J-INDEX][J-SHELL][J-SHEBANG] | **2** — run_windows + cmd /c default Windows shell sourced; file-task execute-bit caveat [M-TOML][M-RUN] | **3** — embedded shell, platforms per-command/task restrictions, explicit pwsh/cmd sourced [T-PLATFORMS] | **0** — no default/declarative Windows shell; on MS-Windows an environment SHELL is honored, else /bin/sh; no built-in OS-conditional targets (U) [G-SHELL][G-COND] | **2** — cmd tasks shell-free; shell tasks seek Git Bash on Windows, interpreter lists are the opt-in [P-SHELL][P-README] |
| Install/pinning and CI reuse (20) | **2** — setup-just just-version pin and repo's own 1.58.0 CI pin sourced; no native lockfile [J-README] (section 4 F-28) | **3** — pinned/locked tool versions, mise-action installs mise+tools with cache and version input [M-VERSIONS][M-CI][M-ACTION] | **2** — setup-task exact-version input sourced (default 3.x unpinned) [T-ACTION][T-INSTALL] | **0** — no install/pinning/CI mechanism sourced (U), no credit [G-SHELL][G-PREREQ] | **2** — project dev-dependency install via uv/poetry sourced; dedicated CI action U [P-INSTALL] |
| Recipe semantics: deps, groups, confirm, private, doc, dry-run, dotenv (20) | **3** — all seven sourced: prior/&& deps, [group], [confirm], [private], [doc], --dry-run, dotenv-load [J-ATTR][J-README][J-PROBE] | **3** — depends (parallel), confirm, hide, description, --dry-run, _.file dotenv sourced; group headings U, namespaces only [M-TASKS][M-TOML][M-RUN][M-ENV] | **2** — deps/prompt/desc/--dry/dotenv sourced, but internal: direct calls fail and group headings U [T-DEPS][T-DEF][T-RUN] | **1** — prerequisites and -n sourced (with timestamp/.PHONY and remake caveats); groups/private/confirm/doc/dotenv U [G-PREREQ][G-DRY] | **2** — deps/sequence, groups, help, -d, envfile sourced; confirm U, private direct-block from skill reference only [P-OPT][P-HELP][P-SKILL] |
| Migration cost, 38 recipes + CI/doc refs (15; 3 = cheapest) | **3** — zero rewrite; adopt unused features in place (sections 2-4 remedies) | **1** — 38 recipes re-declared, every just <name> reference (section 2 counts) repointed | **1** — 38 recipes re-declared in YAML; internal: breaks F-01's named-CI-legs pattern | **1** — 38 recipes re-declared as targets with .PHONY discipline | **1** — 38 recipes re-declared inside pyproject.toml; shell bodies become TOML strings/scripts |
| Familiarity and lock-in risk (15; 3 = most familiar, least locked in) | **3** — the repo's stated surface: AGENTS.md gates, 30 just workflow lines, section 2 reference counts; bodies are plain shell | **1** — zero mise/Taskfile/poe references in repo surfaces at BASE (grep, Section 6 sources); couples tools+env+tasks to one model | **1** — zero repo references; narrow single-purpose runner, but wholly new surface | **2** — zero repo references and no Makefile at BASE; POSIX bodies carry over on Linux (scored under body portability, not here) | **2** — zero poe references, but executor is the repo's existing uv/pyproject workflow [P-INSTALL] |

Recipe-body portability, scored separately (Task 4 inventory,
applies identically under every candidate — no candidate earns
credit for it): test /proc/meminfo+nproc extraction (F-17),
test-e2e no-fallback probe (F-18), six bash shebangs +
pipefail, dev job control and E2E arrays (F-19) stay
extract-to-script/needs-runner-feature work whichever runner
is chosen; the runner mechanisms above (just [windows], mise
run_windows, go-task platforms, poe interpreter) exist to
host that extraction, not to replace it.

Weighted totals (score x weight; maximum 300):

| Candidate | Arithmetic | Total |
| --- | --- | ---: |
| just (kept) | 2x30 + 2x20 + 3x20 + 3x15 + 3x15 = 60+40+60+45+45 | **250** (83.3/100) |
| mise tasks | 2x30 + 3x20 + 3x20 + 1x15 + 1x15 = 60+60+60+15+15 | 210 (70.0/100) |
| go-task | 3x30 + 2x20 + 2x20 + 1x15 + 1x15 = 90+40+40+15+15 | 200 (66.7/100) |
| poe | 2x30 + 2x20 + 2x20 + 1x15 + 2x15 = 60+40+40+15+30 | 185 (61.7/100) |
| GNU make | 0x30 + 0x20 + 1x20 + 1x15 + 2x15 = 0+0+20+15+30 | 65 (21.7/100) |

### 6.3 Just-specific resolutions the earlier sections left open

**F-24 (working directory) — resolved for just.** By default
recipes run with the working directory set to the directory
containing the justfile; [no-cd]/set no-cd opts out per recipe
or module, and [working-directory]/set working-directory
override it [J-README][J-ATTR]. The local 1.51.0 probe confirms
it twice over: from a subdirectory, just pwdrecipe (discovery)
and just -f ../justfile pwdrecipe both printed the justfile's
directory. So the relative paths of F-24 (test-results,
.nvmrc, compose file, fuzz/workdir, coverage paths) are
anchored at the repo root by the documented default — no pin is
missing, and a proposal must not introduce --no-cd semantics
by accident. (Documented nuance: [no-cd] does not affect dotenv
search [J-README].)

**F-01 ([private] name invocation, CI-pinned 1.58.0) — sourced,
probed at 1.51.0, one residual confirm.** [private] has existed
since 1.10.0 [J-ATTR], hence in both the local 1.51.0 and the
CI-pinned 1.58.0. The probe at 1.51.0: helper absent from
--list and --summary, yet just helper ran it (exit 0) and
the dependent recipe ran it too. For 1.58.0 specifically: the
fetched CHANGELOG segment 1.52.0-1.58.0 contains no
private-invocation-blocking change (its private mentions are
variable/module/chooser fixes) [J-CHANGELOG], and the current
manual still describes [private] as hiding recipes "only meant
to be used as dependencies" without blocking invocation
[J-README]. 1.58.0 itself was not probed (installing it is
outside this audit's permissions), so F-01's caveat stands in
narrowed form: Task 7 must confirm direct invocation on the
pinned 1.58.0 binary before privatising the two recipes CI calls
by name (check-brand, check-design-tokens,
.github/workflows/_lint.yml:84,88). Contrast go-task, where
internal: true tasks fail direct CLI calls by documented design
[T-DEF] — privatising F-01's five under go-task would need public
wrapper tasks, which is part of its semantics score above.

**F-19 (shebang/OS dependency) — runner feature verified, body
work unchanged.** just can select a shell per OS ([windows]
settings and recipes; dedicated windows-shell setting since
1.2.0, now deprecated in favour of [windows] on set shell
[J-SETTINGS][J-CHANGELOG]) and execute shebang bodies through
their interpreter on Windows by splitting the shebang line
[J-SHEBANG]. That verifies the availability section 4 recorded as open;
it does not make the six #!/usr/bin/env bash bodies portable —
under just as under mise/go-task/poe they still need bash, hence
F-19's extract-to-script half stands.

**Version floors for a stay-on-just programme.** Every feature
the stay proposals rely on predates both binaries in play:
[private] 1.10.0, [confirm] 1.17.0, [group]/[doc] 1.27.0,
[positional-arguments] 1.29.0, [working-directory] 1.38.0,
prior/&& dependencies and dotenv-load longstanding
[J-ATTR][J-SETTINGS]. Two forms to avoid unless the local
floor is deliberately raised to match CI's 1.58.0 (F-28):
[doc(...)] const-expression values (1.56.0) and [windows] /
[unix] applied to settings such as set shell (any-item form
1.56.0; recipes have had conditionals since 1.8.0) [J-ATTR].
Task 7 owns the pinning decision; section 6 scores only that the
capability exists on the pinned version.

### 6.4 Recommendation and its trigger

**Stay on just, better used (250/300).** The margin over the
nearest alternative (mise tasks, 210) comes from migration cost
and familiarity, not from capability: mise matches just on
semantics (3) and beats it on pinning (3 vs 2), and go-task
beats it on raw Windows mechanisms (3 vs 2) — but a switch would
re-declare all 38 recipes and repoint the section-2-counted
just <name> reference surface (hundreds of exact-token lines for
check, test-file, verify, generate...) for capabilities this repo's
findings do not need. The unused just features Task 7's
proposals then rely on are exactly the sourced ones: [group]
against the flat list (section 2 (e)), [private] for F-01's five
composition legs (subject to the 1.58.0 confirm in 6.3),
[confirm] for db-reset (F-09; --yes keeps any automated use
possible [J-README]), [doc]/comment reordering for F-03,
prior dependencies for F-04's convertible sites, and the
already-proven [positional-arguments] pattern extended per
F-10. GNU make is eliminated on the scored matrix — 0
cross-platform on sourced POSIX-shell grounds, 0 install/CI under
the unknown-no-credit rule — not on expectation.

**Sensitivity — what reverses this.** One weight reallocation
flips the winner: moving 14 points from migration cost to
install/pinning (install/CI 34, migration 1, all else fixed)
scores mise 238 against just 236. In plain terms, mise wins iff
the owner decides pinning/CI-reuse dominance is worth more than
the entire migration bill. The future-fact trigger is the same
decision arriving by adoption: if the repo adopts mise.toml
tool-pinning to close F-28 (locally pinning just 1.58.0), mise's
migration and familiarity scores must be re-scored before any
runner switch is costed — and if a first Windows-native
contributor (gates must run without WSL/Git-Bash) elevates
cross-platform execution from the spec's heavily-weighted
criterion to a hard requirement, this evaluation must be re-run
with go-task (3) ahead of just and mise (2) on that criterion
and F-19's extraction costed as a precondition. A switch
recommendation, if the owner overturns this one, explicitly
requires owner approval and Lane A routing in Task 7; no switch
is recommended here, so Task 7 stays with in-place justfile
proposals (Lane A or B per proposal, as section 7 decides).

No new finding is opened by this section: the unknowns (6.1)
are gaps in sourced documentation for features this repo does
not use, and the recommendation itself is not a finding. F-28's
missing local pin and F-01's narrowed 1.58.0 confirm carry into
Task 7 as stated.

#### Section 6 sources (all accessed 2026-12-12)

- [J-INDEX] just manual index — Linux/macOS/Windows supported, no additional dependencies: https://just.systems/man/en/
- [J-ATTR] Attributes table (since-versions: [confirm] 1.17.0, [confirm(PROMPT)] 1.23.0, [doc] 1.27.0 / const-expression 1.56.0, [group] 1.27.0, [private] 1.10.0, [positional-arguments] 1.29.0, [windows] 1.8.0 / any-item 1.56.0, [working-directory] 1.38.0, [parallel] 1.42.0): https://just.systems/man/en/attributes.html
- [J-SETTINGS] Settings (dotenv-load siblings, windows-shell deprecated in favour of [windows] on set shell, working-directory 1.33.0): https://just.systems/man/en/settings.html
- [J-SHELL] Shell page (default sh -cu; Windows default sh; [windows] set shell := ["powershell.exe", ...]): https://just.systems/man/en/shell.html
- [J-SHEBANG] Shebang Recipes (temp-file execution; Windows splits the shebang line): https://just.systems/man/en/shebang-recipes.html
- [J-DOTENV] Dotenv Settings (.env loading rules): https://just.systems/man/en/dotenv-settings.html
- [J-INSTALL] Installation (package managers, pre-built binaries, cargo install just): https://just.systems/man/en/installation.html
- [J-README] just README via Context7 (/casey/just): https://github.com/casey/just/blob/master/README.md — dependencies prior/&&/dedup, Private Recipes, [group] listing, Documentation Comments/[doc], Requiring Confirmation (--yes), Working Directory default, Enabling and Disabling Items ([unix]/[windows]/set shell), GitHub Actions (extractions/setup-just, just-version pin).
- [J-CHANGELOG] just CHANGELOG, 1.52.0-1.58.0 segment scanned for private-invocation changes (none blocking found) and 1.2.0 windows-shell addition: https://raw.githubusercontent.com/casey/just/master/CHANGELOG.md
- [J-PROBE] Local scratch probe, just 1.51.0, /tmp/opencode/just-task6-probe/ (2026-12-12): [private] hidden from --list/--summary yet just helper exit 0; [group] heading in --list; [doc('Explicit doc')] shown; [confirm] piped n -> not confirmed, exit 1; --dry-run prints dependency bodies; cwd from subdirectory = justfile directory (discovery and -f); dotenv-load supplies PROBE_ENV. Not evidence about 1.58.0.
- [M-TASKS] mise Tasks (depends = parallel prerequisites, order sets no sequence; run steps for sequencing): https://mise.jdx.dev/tasks/
- [M-TOML] TOML tasks (confirm, hide = true still runnable by name, description, run_windows, default dir = config root): https://mise.jdx.dev/tasks/toml-tasks.html
- [M-FILE] File tasks (#MISE properties, executable-bit/Windows note, --dry-run placement, path-derived namespaced names): https://mise.jdx.dev/tasks/file-tasks.html
- [M-RUN] mise run CLI (--dry-run/-n prints run order; shell defaults sh Unix / cmd /c Windows): https://mise.jdx.dev/cli/run.html
- [M-ENV] Environments via Context7 (/websites/mise_jdx_dev): [env] _.file = ".env" dotenv loading: https://mise.jdx.dev/environments/
- [M-CI] Continuous integration (mise-action, lockfile, mise install --locked): https://mise.jdx.dev/continuous-integration.html
- [M-VERSIONS] Version requests (pin vs lockfile) via Context7: https://mise.jdx.dev/dev-tools/versions.html
- [M-ACTION] mise-action README (jdx/mise-action@v5, version input, caching): https://raw.githubusercontent.com/jdx/mise-action/main/README.md
- [T-PLATFORMS] Platforms and shells (Linux/macOS/Windows; embedded shell; platforms restrictions; explicit bash/pwsh/cmd; exeExt): https://taskfile.dev/docs/guide/platforms
- [T-DEPS] Dependencies and task calls (deps concurrently, order unset; cmds task calls for sequence): https://taskfile.dev/docs/guide/dependencies
- [T-COND] Conditional execution (prompt confirmation, exit 205 on decline, --yes): https://taskfile.dev/docs/guide/conditional-execution
- [T-ENV] Environment variables (dotenv root/task, precedence; same shell syntax incl. Windows): https://taskfile.dev/docs/guide/environment
- [T-DEF] Defining tasks (desc/summary; internal: true hidden and direct CLI call fails): https://taskfile.dev/docs/guide/defining-tasks
- [T-RUN] Running tasks (--list/--list-all; --dry/-n with sh:-variable caveat; runs from Taskfile directory): https://taskfile.dev/docs/guide/running-tasks
- [T-INCLUDES] Including Taskfiles (namespaces; internal: true includes) via Context7 (/websites/taskfile_dev): https://taskfile.dev/docs/guide/includes
- [T-INSTALL] Installation (binaries, package managers, Windows): https://taskfile.dev/installation
- [T-ACTION] setup-task README (go-task/setup-task@v2, exact/range version, default 3.x): https://raw.githubusercontent.com/go-task/setup-task/main/README.md
- [G-SHELL] Choosing the Shell (/bin/sh default; SHELL env rules incl. MS-Windows; MAKESHELL): https://www.gnu.org/software/make/manual/html_node/Choosing-the-Shell.html
- [G-PREREQ] Types of Prerequisites (normal: order + out-of-date; order-only |): https://www.gnu.org/software/make/manual/html_node/Prerequisite-Types.html
- [G-PHONY] Phony Targets (.PHONY) via Context7 (/websites/gnu_software_make_manual): https://www.gnu.org/software/make/manual/html_node/Phony-Targets.html
- [G-DRY] Instead of Executing Recipes (-n/--dry-run, remake caveat) via Context7: https://www.gnu.org/software/make/manual/html_node/Instead-of-Execution.html
- [G-COND] Conditional Syntax (ifeq/ifdef string tests; no OS built-in sourced): https://www.gnu.org/software/make/manual/html_node/Conditional-Syntax.html
- [P-README] Poe README (pyproject tasks; cmd/shell/expr/script; sequence/parallel/DAG; .env; self-documenting groups; rendered docs domain poethepoet.natn.io): https://raw.githubusercontent.com/nat-n/poethepoet/main/README.md
- [P-OPT] Standard task options (help, env, envfile, cwd, deps, uses): https://raw.githubusercontent.com/nat-n/poethepoet/main/docs/tasks/options.rst
- [P-HELP] Documenting tasks (help text; [tool.poe.groups.*] headings/executor; -d, --dry-run in CLI transcript): https://raw.githubusercontent.com/nat-n/poethepoet/main/docs/guides/help_guide.rst
- [P-COMP] Composition guide (deps, uses, sequence; hidden _-task example): https://raw.githubusercontent.com/nat-n/poethepoet/main/docs/guides/composition_guide.rst
- [P-SHELL] Shell tasks (POSIX search; Windows Git Bash first; interpreter values incl. pwsh/powershell): https://raw.githubusercontent.com/nat-n/poethepoet/main/docs/tasks/task_types/shell.rst
- [P-INSTALL] Installation (pipx/uv tool install/brew/pip; uv add --dev poethepoet; poetry add --group dev): https://raw.githubusercontent.com/nat-n/poethepoet/main/docs/installation.rst
- [P-SKILL] Poe repo agent-skill references via Context7 (/nat-n/poethepoet): underscore tasks hidden and direct execution errors; group/deps shapes. Weaker than the user guide; flagged in 6.1: https://github.com/nat-n/poethepoet/blob/main/poethepoet/skills/poethepoet/references/creating-tasks.md
- Repo-local evidence (familiarity/migration): section 2 reference counts; grep -rn "just " .github/workflows/ (30 lines; real run: invocations tabulated in section 5.3); grep at BASE over .github, AGENTS.md, TESTING.md, pyproject.toml, package files and justfile found no mise/go-task/Taskfile/poe runner references (poetry excluded); no Makefile/makefile/GNUmakefile at BASE; CI pin just-version: "1.58.0" (.github/workflows/ci.yml:58, section 4).

## 7. Prioritised proposals

## Appendix A. Probe outputs

Verbatim outputs of the six read-only inventory probes, in the order
run. No output is edited; the `--dump` text below is exactly what
`just --dump` printed (including its normalised `set dotenv-load` form).

### `just --version`

```
just 1.51.0
```

### `just --summary`

```
build check check-brand check-design-tokens check-generated db-init db-reset db-revision db-shell demo-video design-tokens dev dev-api dev-services dev-services-stop dev-setup dev-web embed-eval format fuzz generate lint new-capability screenshots sonar test test-cov test-docs test-e2e test-e2e-file test-file test-frontend test-frontend-changed test-frontend-cov test-video-cov typecheck verify video-check
```

### `just --list`

```
Available recipes:
    build                                # Production build of the web app.
    check                                # Fast gate: lint, types, the brand invariants and the portable design tokens.
    check-brand                          # Brand assets: regenerate-and-compare, no <text>/<font>, palette, path counts, PNG sizes.
    check-design-tokens                  # Portable design tokens are current: regenerate-and-compare, no writes.
    check-generated                      # Regenerate and fail when the committed generated files differ.
    db-init                              # Create or upgrade the development database to the migration history's head.
    db-reset                             # db-init ends in.
    db-revision message                  # NARRE_DATABASE_URL or NARRE_DEV_DB_PORT reaches alembic unchanged.
    db-shell                             # A psql shell on the development database.
    demo-video *args                     # Capture and render a maintainer demo from a reusable recipe (advisory, not a gate).
    design-tokens                        # The portable design tokens (docs/design/system/tokens.css) from web/globals.css.
    dev                                  # API and web together. Ctrl+C stops both.
    dev-api                              # API with reload on the configured port (default 8000).
    dev-services                         # Start the Postgres services the app and the tests need.
    dev-services-stop                    # Stop the Postgres services.
    dev-setup                            # First run: python env, web deps, hooks, services, schema.
    dev-web                              # NARRE_E2E_WEB_PORT itself, no flag needed here.
    embed-eval *args                     # Measure embedding retrieval quality (advisory, not a gate)
    format                               # Apply formatting and the import fixes ruff can make.
    fuzz seconds="300"                   # fuzz/workdir/ and fuzz/crash-*.
    generate                             # Write the OpenAPI document, the capability views and the typed web client.
    lint                                 # Ruff and Biome: check only.
    new-capability name                  # Scaffold a capability folder: just new-capability notes
    screenshots *args                    # Capture the README's images from the real app (needs dev-services + playwright chromium).
    sonar *args                          # SonarCloud: just sonar qg | issues [--all] [--severity ...] | measures | hotspots
    test workers=""                      # Every integration test, including the script tests under scripts/tests — xdist by default.
    test-cov                             # Both roots, like `test`.
    test-docs                            # app/kernel/tests/conftest.py out — these file-only tests need no fixtures.
    test-e2e scope="affected" workers="" # Tracing and screenshots keep every failure in test-results/ — CI-only: _e2e.yml sets NARRE_E2E_TRACE=1; a local run opts in by exporting it.
    test-e2e-file *args                  # Tracing and screenshots keep every failure in test-results/ — CI-only: _e2e.yml sets NARRE_E2E_TRACE=1; a local run opts in by exporting it.
    test-file file                       # One file or one node: just test-file app/capabilities/chat/tests/test_chat.py
    test-frontend                        # Web unit tests.
    test-frontend-changed                # frontend work, mirroring the pre-commit hook. Full suite via test-frontend.
    test-frontend-cov                    # web/x), the form sonar-scanner documents; web/-rooted entries keep matching.
    test-video-cov                       # `test-frontend-cov` produces for web/.
    typecheck                            # Pyright for the backend, tsc for the web app.
    verify scope="affected"              # Full gate: check, every suite and the web build; the E2E narrows to affected capabilities unless `all`.
    video-check                          # Optional checks for the standalone demo-video renderer (not part of verify).
```

### `just --dump`

```
# Narrare v2. One backend under app/, one web app under web/.
# Public recipes; private helpers start with `_`.
# .env is the whole configuration surface: copy .env.example to .env before
# `just dev`. A start without AI configuration is valid; AI actions then say no
# model is configured.
set dotenv-load

# Start the Postgres services the app and the tests need.
dev-services:
    docker compose -f docker-compose.dev.yml up -d --wait postgres postgres_test

# Stop the Postgres services.
dev-services-stop:
    docker compose -f docker-compose.dev.yml down

# The ports of both dev stacks are the E2E env pair, not literals: the same
# NARRE_E2E_API_PORT / NARRE_E2E_WEB_PORT configures `just dev` and the E2E
# stacks (stack.py forwards its environment to `pnpm dev`, which vite reads),
# so two stacks on one machine are an env difference, not a code edit.
# `just dev-api` likewise allows the matching web origin on both loopback
# spellings (http://127.0.0.1:$NARRE_E2E_WEB_PORT and
# http://localhost:$NARRE_E2E_WEB_PORT, default port 3100) unless
# NARRE_ALLOWED_ORIGINS is set explicitly.

# API with reload on the configured port (default 8000).
dev-api:
    #!/usr/bin/env bash
    set -euo pipefail
    web_port="${NARRE_E2E_WEB_PORT:-3100}"
    export NARRE_ALLOWED_ORIGINS="${NARRE_ALLOWED_ORIGINS:-http://127.0.0.1:${web_port},http://localhost:${web_port}}"
    uv run uvicorn app.api.main:app --reload --port "${NARRE_E2E_API_PORT:-8000}"

# Web app on the configured port (default 3100): vite reads
# NARRE_E2E_WEB_PORT itself, no flag needed here.
dev-web:
    pnpm --dir web dev

# API and web together. Ctrl+C stops both.
dev:
    #!/usr/bin/env bash
    set -euo pipefail
    just dev-services
    just dev-api & api=$!
    just dev-web & web=$!
    trap 'kill $api $web 2>/dev/null || true' EXIT
    wait

# First run: python env, web deps, hooks, services, schema.
dev-setup:
    @nvmrc_major=$(sed -e 's/^v//' -e 's/[[:space:]]//g' .nvmrc 2>/dev/null || true); \
        nvmrc_major=${nvmrc_major%%.*}; \
        node_version=$(node --version 2>/dev/null || true); \
        node_major=${node_version#v}; \
        node_major=${node_major%%.*}; \
        echo "Node major: .nvmrc names ${nvmrc_major:-unknown}; node --version runs ${node_version:-not found} (major ${node_major:-unknown})"; \
        if [ -n "$nvmrc_major" ] && [ -n "$node_major" ] && [ "$nvmrc_major" != "$node_major" ]; then \
            echo "Node major differs from .nvmrc: run 'nvm install' then 'nvm use' (both read .nvmrc)"; \
        fi
    uv sync
    pnpm install
    pre-commit install --install-hooks
    just dev-services
    just db-init

# Fast gate: lint, types, the brand invariants and the portable design tokens.
check:
    just lint
    just typecheck
    just check-brand
    just check-design-tokens

# Brand assets: regenerate-and-compare, no <text>/<font>, palette, path counts, PNG sizes.
check-brand:
    uv run python -m scripts.brand_assets --check

# The portable design tokens (docs/design/system/tokens.css) from web/globals.css.
design-tokens:
    uv run python -m scripts.export_design_tokens

# Portable design tokens are current: regenerate-and-compare, no writes.
check-design-tokens:
    uv run python -m scripts.export_design_tokens --check

# check, the integration tests, the web unit suite, the production build and
# the E2E — the E2E leg narrows like test-e2e's, one scope for both.
# Full gate: check, every suite and the web build; the E2E narrows to affected capabilities unless `all`.
verify scope="affected":
    just check
    just test
    just test-frontend
    just build
    just test-e2e {{ scope }}

# Ruff and Biome: check only.
lint:
    uv run ruff check app scripts e2e
    uv run ruff format --check app scripts e2e
    pnpm exec biome lint --error-on-warnings

# Pyright for the backend, tsc for the web app.
typecheck:
    uv run pyright
    pnpm --dir web typecheck

# Measure embedding retrieval quality (advisory, not a gate)
[positional-arguments]
embed-eval *args:
    uv run python -m scripts.embedding_eval "$@"

# Apply formatting and the import fixes ruff can make.
format:
    uv run ruff check --fix app scripts e2e
    uv run ruff format app scripts e2e

# xdist by default: each worker mints its own per-run test database
# (app/kernel/db/testsupport.py), so workers never truncate each other's
# tables. Memory is read as test-e2e reads it (MemAvailable), with its own
# thresholds (4 workers at 4 GB or more, 2 at 2 GB or more, else 1), capped
# at 4 workers and at the core count; an explicit count wins (`just test 2`,
# `0` is serial). An attached run (NARRE_E2E_ATTACH) is always serial: one
# instance, one database. test-cov stays serial: its coverage report feeds
# SonarCloud. Measured on the 9-GB dev VM: 243s serial, 141s on 2 workers,
# 91s on 4 (4149 passed at 2 and 4).
# Every integration test, including the script tests under scripts/tests — xdist by default.
test workers="":
    #!/usr/bin/env bash
    set -euo pipefail
    workers="{{ workers }}"
    if [ -n "${NARRE_E2E_ATTACH:-}" ]; then
      echo "tests serial on the attached instance"
      workers=0
    elif [ -z "$workers" ]; then
      available_mb=$(awk '/^MemAvailable:/ {printf "%d", $2 / 1024}' /proc/meminfo || echo 0)
      cores=$(nproc 2>/dev/null || echo 4)
      if [ "${available_mb}" -ge 4000 ]; then workers=4
      elif [ "${available_mb}" -ge 2000 ]; then workers=2
      else workers=1; fi
      if [ "$workers" -gt "$cores" ]; then workers="$cores"; fi
      echo "tests on $workers worker(s); $available_mb MB available"
    else
      echo "tests on $workers worker(s)"
    fi
    uv run pytest app scripts/tests -v -n "$workers"

# One file or one node: just test-file app/capabilities/chat/tests/test_chat.py
test-file file:
    uv run pytest {{ file }} -v

# Every integration test with coverage; its report feeds the SonarCloud scan.
# Both roots, like `test`.
test-cov:
    uv run pytest app scripts/tests --cov --cov-branch --cov-report=xml

# Documentation gates: relative links, documented trees, screenshot README links,
# the feature inventory. No database: --noconftest keeps the DB-bearing
# app/kernel/tests/conftest.py out — these file-only tests need no fixtures.
test-docs:
    uv run pytest --noconftest scripts/tests/test_doc_paths.py app/kernel/tests/test_screenshot_assets.py app/kernel/tests/test_feature_inventory.py -q

# `all` or a capability name overrides the affected default; workers are the
# second argument, else two with 6 GB to spare, and an attached instance (the
# container gate) runs serially on one database. Issue #776 records the OOM
# that made the default conservative on a shared host.
# Run the capability E2E suites in a real browser, real API and real Postgres, for the affected capabilities by default.
# The per-test timeout is each module's own marker (31 modules at 240 s, 3 at 120 s); the CLI value is the floor for a module without one.
# Tracing and screenshots keep every failure in test-results/ — CI-only: _e2e.yml sets NARRE_E2E_TRACE=1; a local run opts in by exporting it.
test-e2e scope="affected" workers="":
    #!/usr/bin/env bash
    set -euo pipefail
    rm -rf test-results
    trace_flags=()
    if [ "${NARRE_E2E_TRACE:-0}" = "1" ]; then
      trace_flags=(--tracing=retain-on-failure --screenshot=only-on-failure)
    fi
    workers="{{ workers }}"
    paths=$(uv run python -m scripts.affected --paths "{{ scope }}" --worktree)
    if [ -z "$paths" ]; then
      echo "no capability touched — no browser suite owed"
      exit 0
    fi
    if [ -n "${NARRE_E2E_ATTACH:-}" ]; then
      workers=0
      echo "E2E attached at ${NARRE_E2E_ATTACH} on -n 0"
    elif [ -z "${workers}" ]; then
      available_mb=$(awk '/^MemAvailable:/ {printf "%d", $2 / 1024}' /proc/meminfo)
      if [ "${available_mb}" -ge 6000 ]; then workers=2; else workers=1; fi
      echo "E2E on ${workers} worker(s); ${available_mb} MB available"
    else
      echo "E2E on ${workers} worker(s)"
    fi
    uv run pytest $paths -v -m e2e --timeout=240 "${trace_flags[@]}" -n "$workers"

# One E2E file, node or `-k` selection with the suite's own marker and timeout
# (no affected resolver): just test-e2e-file <file> --lf — setup's suite is
# back; more return with each rebuilt wave.
# The per-test timeout is each module's own marker (31 modules at 240 s, 3 at 120 s); the CLI value is the floor for a module without one.
# Tracing and screenshots keep every failure in test-results/ — CI-only: _e2e.yml sets NARRE_E2E_TRACE=1; a local run opts in by exporting it.
[positional-arguments]
test-e2e-file *args:
    #!/usr/bin/env bash
    set -euo pipefail
    rm -rf test-results
    trace_flags=()
    if [ "${NARRE_E2E_TRACE:-0}" = "1" ]; then
      trace_flags=(--tracing=retain-on-failure --screenshot=only-on-failure)
    fi
    exec uv run pytest "$@" -v -m e2e --timeout=240 "${trace_flags[@]}"

# Bounded Atheris run over the interchange parser: just fuzz 60 (seconds).
# Seeds are fuzz/corpus; new units and a finding land in the gitignored
# fuzz/workdir/ and fuzz/crash-*.
fuzz seconds="300":
    mkdir -p fuzz/workdir
    uv run --group fuzz python -m scripts.fuzz_archive fuzz/workdir fuzz/corpus -max_total_time={{ seconds }} -artifact_prefix=fuzz/

# Web unit tests.
test-frontend:
    pnpm --dir web test

# Web unit tests with V8 coverage (LCOV in web/coverage). Used for SonarCloud.
# The V8 reporter writes SF paths relative to web/ (vitest's root): capability
# components appear as ../app/capabilities/... and SonarCloud's scanner fails
# to resolve that form against the repo root — every capability web file has
# read 0% since allowExternal turned them on. The normalization rewrites every
# SF to a repo-root-relative path (../app/x -> app/x, bare web paths ->
# web/x), the form sonar-scanner documents; web/-rooted entries keep matching.
test-frontend-cov:
    pnpm --dir web test:coverage
    python3 scripts/sonar_lcov.py web/coverage/lcov.info

# Only the web tests the working tree's change reaches — the inner loop for
# frontend work, mirroring the pre-commit hook. Full suite via test-frontend.
test-frontend-changed:
    pnpm --dir web exec vitest run --changed HEAD

# Production build of the web app.
build:
    pnpm --dir web build

# Capture the README's images from the real app (needs dev-services + playwright chromium).
screenshots *args:
    uv run python -m scripts.screenshots {{ args }}

# Capture and render a maintainer demo from a reusable recipe (advisory, not a gate).
demo-video *args:
    uv run python -m scripts.demo_video_cli {{ args }}

# Optional checks for the standalone demo-video renderer (not part of verify).
video-check:
    uv run pyright scripts/demo_video_cli.py scripts/demo_video_manifest.py scripts/demo_video
    pnpm --dir video exec biome lint --config-path=biome.video.json --error-on-warnings
    pnpm --dir video typecheck
    pnpm --dir video test

# Video unit tests with V8 coverage (LCOV in video/coverage). Used for SonarCloud.
# The V8 reporter writes SF paths relative to video/ (vitest's root), while
# SonarCloud's scanner resolves LCOV paths against the repo root — the
# normalization rewrites every SF to video/<path>, the same form
# `test-frontend-cov` produces for web/.
test-video-cov:
    pnpm --dir video test:coverage
    python3 scripts/sonar_lcov.py video/coverage/lcov.info video

# Create or upgrade the development database to the migration history's head.
db-init:
    uv run python -m app.kernel.db.init

# Recreate the development database: drop it, then end in the same upgrade
# db-init ends in.
db-reset:
    @echo "This drops narrare_v2_dev. Ctrl+C to cancel."
    @sleep 3
    docker compose -f docker-compose.dev.yml exec -T postgres \
        psql -U narrare -d postgres -c "DROP DATABASE IF EXISTS narrare_v2_dev WITH (FORCE)"
    docker compose -f docker-compose.dev.yml exec -T postgres \
        psql -U narrare -d postgres -c "CREATE DATABASE narrare_v2_dev"
    just db-init

# Draft a revision from the models: just db-revision "add chapters.word_count"
# The URL is the application's own resolution (as db-init), so a given
# NARRE_DATABASE_URL or NARRE_DEV_DB_PORT reaches alembic unchanged.
[positional-arguments]
db-revision message:
    NARRE_DATABASE_URL="$(uv run python -c 'from app.kernel.db.session import DATABASE_URL; print(DATABASE_URL)')" \
        uv run alembic revision --autogenerate -m "$1"

# A psql shell on the development database.
db-shell:
    docker compose -f docker-compose.dev.yml exec postgres psql -U narrare -d narrare_v2_dev

# Write the OpenAPI document, the capability views and the typed web client.
generate:
    uv run python -m scripts.generate_capabilities
    uv run python -m scripts.export_openapi
    pnpm --dir web generate

# Compares only the generated paths, so unrelated dirt in the working tree does
# not matter. CI runs it on every PR and every nightly.
# Regenerate and fail when the committed generated files differ.
check-generated:
    #!/usr/bin/env bash
    set -euo pipefail
    just generate
    changed=$(git status --porcelain --untracked-files=all -- \
        app/generated web/lib/generated \
        web/lib/api/openapi.json web/lib/api/schema.d.ts docs/user/INDEX.md docs/user/help-coverage.md)
    if [ -n "$changed" ]; then
        printf '%s\n' "$changed" >&2
        echo "committed generated files are stale: commit the regenerated files, or revert the input change" >&2
        exit 1
    fi

# Scaffold a capability folder: just new-capability notes
new-capability name:
    uv run python -m scripts.new_capability {{ name }}

# SonarCloud: just sonar qg | issues [--all] [--severity ...] | measures | hotspots
[positional-arguments]
sonar *args:
    uv run python -m scripts.sonar "$@"
```

### `just --show db-reset`

```
# db-init ends in.
db-reset:
    @echo "This drops narrare_v2_dev. Ctrl+C to cancel."
    @sleep 3
    docker compose -f docker-compose.dev.yml exec -T postgres \
        psql -U narrare -d postgres -c "DROP DATABASE IF EXISTS narrare_v2_dev WITH (FORCE)"
    docker compose -f docker-compose.dev.yml exec -T postgres \
        psql -U narrare -d postgres -c "CREATE DATABASE narrare_v2_dev"
    just db-init
```

### `just --show test-e2e`

```
# Tracing and screenshots keep every failure in test-results/ — CI-only: _e2e.yml sets NARRE_E2E_TRACE=1; a local run opts in by exporting it.
test-e2e scope="affected" workers="":
    #!/usr/bin/env bash
    set -euo pipefail
    rm -rf test-results
    trace_flags=()
    if [ "${NARRE_E2E_TRACE:-0}" = "1" ]; then
      trace_flags=(--tracing=retain-on-failure --screenshot=only-on-failure)
    fi
    workers="{{ workers }}"
    paths=$(uv run python -m scripts.affected --paths "{{ scope }}" --worktree)
    if [ -z "$paths" ]; then
      echo "no capability touched — no browser suite owed"
      exit 0
    fi
    if [ -n "${NARRE_E2E_ATTACH:-}" ]; then
      workers=0
      echo "E2E attached at ${NARRE_E2E_ATTACH} on -n 0"
    elif [ -z "${workers}" ]; then
      available_mb=$(awk '/^MemAvailable:/ {printf "%d", $2 / 1024}' /proc/meminfo)
      if [ "${available_mb}" -ge 6000 ]; then workers=2; else workers=1; fi
      echo "E2E on ${workers} worker(s); ${available_mb} MB available"
    else
      echo "E2E on ${workers} worker(s)"
    fi
    uv run pytest $paths -v -m e2e --timeout=240 "${trace_flags[@]}" -n "$workers"
```
