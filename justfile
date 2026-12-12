# Narrare v2. One backend under app/, one web app under web/.
# Public recipes; private helpers start with `_`.
# .env is the whole configuration surface: copy .env.example to .env before
# `just dev`. A start without AI configuration is valid; AI actions then say no
# model is configured.
set dotenv-load := true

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

# CI's lint-types job additionally runs check-generated (it writes files,
# so it stays out of this fast gate) and gitleaks, on a clean checkout.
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

# video-check stays out (see its own comment): required in CI, optional here.
# check, the integration tests, the web unit suite, the production build and
# the E2E — the E2E leg narrows like test-e2e's, one scope for both.
# Full gate: check, every suite and the web build; the E2E narrows to affected capabilities unless `all`.
verify scope="affected":
    just check
    just test
    just test-frontend
    just build
    just test-e2e {{scope}}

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
    workers="{{workers}}"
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
    uv run pytest {{file}} -v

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
# The per-test timeout is each module's own marker (35 modules at 240 s, 3 at 120 s, 1 at 180 s); the CLI value is the floor for a module without one.
# Tracing and screenshots keep every failure in test-results/ — CI-only: _e2e.yml sets NARRE_E2E_TRACE=1; a local run opts in by exporting it.
test-e2e scope="affected" workers="":
    #!/usr/bin/env bash
    set -euo pipefail
    rm -rf test-results
    trace_flags=()
    if [ "${NARRE_E2E_TRACE:-0}" = "1" ]; then
      trace_flags=(--tracing=retain-on-failure --screenshot=only-on-failure)
    fi
    workers="{{workers}}"
    paths=$(uv run python -m scripts.affected --paths "{{scope}}" --worktree)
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
# The per-test timeout is each module's own marker (35 modules at 240 s, 3 at 120 s, 1 at 180 s); the CLI value is the floor for a module without one.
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
    uv run --group fuzz python -m scripts.fuzz_archive fuzz/workdir fuzz/corpus -max_total_time={{seconds}} -artifact_prefix=fuzz/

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
    uv run python -m scripts.screenshots {{args}}

# Capture and render a maintainer demo from a reusable recipe (advisory, not a gate).
demo-video *args:
    uv run python -m scripts.demo_video_cli {{args}}

# Checks for the standalone demo-video renderer: not part of verify locally
# (its workspace installs separately), but required in CI via ci-required —
# a red video-check here is a red PR there.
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
    uv run python -m scripts.new_capability {{name}}

# SonarCloud: just sonar qg | issues [--all] [--severity ...] | measures | hotspots
[positional-arguments]
sonar *args:
    uv run python -m scripts.sonar "$@"
