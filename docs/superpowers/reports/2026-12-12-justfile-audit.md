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
| `test` | 125 | workers="" | leaf: pytest with xdist worker sizing | keep | — |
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

## 4. Safety, portability and determinism

## 5. Completeness: unwrapped and unreferenced entry points

## 6. Runner evaluation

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
