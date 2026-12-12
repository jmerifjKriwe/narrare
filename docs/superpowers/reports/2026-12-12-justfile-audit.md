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
