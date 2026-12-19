# Narrare v2. One backend under app/, one web app under web/.
# Public recipes; internal-only legs are `[private]` and hidden from `just --list`.
# .env is the whole configuration surface: copy .env.example to .env before
# `just dev`. A start without AI configuration is valid; AI actions then say no
# model is configured.
set dotenv-load := true

# Start the Postgres services the app and the tests need.
[private]
dev-services:
    docker compose -f docker-compose.dev.yml up -d --wait postgres postgres_test

# The ports of both dev stacks are the E2E env pair, not literals: the same
# NARRE_E2E_API_PORT / NARRE_E2E_WEB_PORT configures `just dev` and the E2E
# stacks (stack.py forwards its environment to `pnpm dev`, which vite reads),
# so two stacks on one machine are an env difference, not a code edit.
# `just dev-api` likewise allows the matching web origin on both loopback
# spellings (http://127.0.0.1:$NARRE_E2E_WEB_PORT and
# http://localhost:$NARRE_E2E_WEB_PORT, default port 3100) unless
# NARRE_ALLOWED_ORIGINS is set explicitly.

# API with reload on the configured port (default 8000).
[private]
dev-api:
    NARRE_ALLOWED_ORIGINS="${NARRE_ALLOWED_ORIGINS:-http://127.0.0.1:${NARRE_E2E_WEB_PORT:-3100},http://localhost:${NARRE_E2E_WEB_PORT:-3100}}" uv run uvicorn app.api.main:app --reload --port "${NARRE_E2E_API_PORT:-8000}"

# Web app on the configured port (default 3100): vite reads
# NARRE_E2E_WEB_PORT itself, no flag needed here.
[private]
dev-web:
    pnpm --dir web dev

# API and web together. Ctrl+C stops both.
[group("Setup/dev")]
dev:
    uv run python -m scripts.dev_stack

# First run: python env, web deps, hooks, services, schema.
[group("Setup/dev")]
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
    test -f .env || cp .env.example .env
    uv sync
    pnpm install
    pre-commit install --install-hooks
    just dev-services
    just db-init

# CI's lint-types job additionally runs check-generated (it writes files,
# so it stays out of this fast gate) and gitleaks, on a clean checkout.
# Fast gate: lint, types, the brand invariants and the portable design tokens.
[group("Gates")]
check: lint typecheck check-brand check-ui-tokens check-design-tokens

# Regenerate the committed brand assets from assets/logo/glyphs.json.
[group("Generate/misc")]
brand-assets:
    uv run python -m scripts.brand_assets

# Brand assets: regenerate-and-compare, no <text>/<font>, palette, path counts, PNG sizes.
[private]
check-brand:
    uv run python -m scripts.brand_assets --check

# The portable design tokens (docs/design/system/tokens.css) from web/globals.css.
[group("Generate/misc")]
design-tokens:
    uv run python -m scripts.export_design_tokens

# The UI token gates (design/specs D12 NEEDS-APPROVAL): token definitions
# and the corpus call-site ratchet, targeted to the one file so the fast
# gate stays fast. Runs before check-design-tokens, so a broken token value
# fails here first, never masked by the byte comparison.
[private]
check-ui-tokens:
    pnpm --dir web exec vitest run lib/tokens.test.ts

# Portable design tokens are current: regenerate-and-compare, no writes.
[private]
check-design-tokens:
    uv run python -m scripts.export_design_tokens --check

# video-check stays out (see its own comment): required in CI, optional here.
# check, the integration tests, the web unit suite, the production build and
# the E2E — the E2E leg narrows like test-e2e's, one scope for both.
# Full gate: check, every suite and the web build; the E2E narrows to affected capabilities unless `all`.
[group("Gates")]
verify scope="affected": check test test-frontend build (test-e2e scope)

# Ruff and Biome: check only.
[group("Gates")]
lint:
    uv run ruff check app scripts e2e
    uv run ruff format --check app scripts e2e
    pnpm exec biome lint --error-on-warnings

# Pyright for the backend, tsc for the web app.
[group("Gates")]
typecheck:
    uv run pyright
    pnpm --dir web typecheck

# Measure embedding retrieval quality (advisory, not a gate).
[positional-arguments]
[group("Tests")]
embed-eval *args:
    uv run python -m scripts.embedding_eval "$@"

# xdist by default: each worker mints its own per-run test database
# (app/kernel/db/testsupport.py), so workers never truncate each other's
# tables. Memory is read as test-e2e reads it (MemAvailable), with its own
# thresholds (4 workers at 4 GB or more, 2 at 2 GB or more, else 1), capped
# at 4 workers and at the core count; an explicit count wins (`just test 2`,
# `0` is serial). An attached run (NARRE_E2E_ATTACH) is always serial: one
# instance, one database. test-cov runs under xdist only in CI (CI=true):
# its coverage report is consumed only by SonarCloud in CI, and a 48-test
# subset produced an identical coverage.xml under xdist (291 files, 0 diffs);
# a local test-cov stays serial. Measured on the 9-GB dev VM: 243s serial,
# 141s on 2 workers, 91s on 4 (4149 passed at 2 and 4).
# Every integration test, including the script tests under scripts/tests — xdist by default.
[group("Tests")]
test workers="":
    uv run pytest app scripts/tests -v -n "$(uv run python -m scripts.worker_count --mode test --workers "{{workers}}")"

# E2E files go through `just test-e2e-file` so the machine guard applies.
# One file or one node: just test-file app/capabilities/chat/tests/test_chat.py
[group("Tests")]
test-file file:
    uv run pytest "{{file}}" -v

# CI-only xdist for test-cov (the leading space belongs to the flag, so a
# local serial run stays the plain command): the same worker count as `test`.
test_cov_xdist := if env_var_or_default("CI", "") == "true" { ' -n "$(uv run python -m scripts.worker_count --mode test)"' } else { '' }

# Both roots, like `test`.
# Every integration test with coverage; its report feeds the SonarCloud scan.
[group("Tests")]
test-cov:
    uv run pytest app scripts/tests --cov --cov-branch --cov-report=xml{{test_cov_xdist}}

# No database: --noconftest keeps the DB-bearing app/kernel/tests/conftest.py
# out — these file-only tests need no fixtures.
# Documentation gates: relative links, documented trees, screenshot README links, the feature inventory.
[group("Tests")]
test-docs:
    uv run pytest --noconftest scripts/tests/test_doc_paths.py app/kernel/tests/test_screenshot_assets.py app/kernel/tests/test_feature_inventory.py -q

# `all` or a capability name overrides the affected default; workers are the
# second argument, else two with 6 GB to spare, and an attached instance (the
# container gate) runs serially on one database. Issue #776 records the OOM
# that made the default conservative on a shared host.
# The per-test timeout is each module's own marker (35 modules at 240 s, 3 at 120 s, 1 at 180 s); the CLI value is the floor for a module without one.
# Tracing and screenshots keep every failure in test-results/ — CI-only: _e2e.yml sets NARRE_E2E_TRACE=1; a local run opts in by exporting it.
# Local runs are one at a time per machine: a second start exits 3 naming the
# holder, ports are allocated per run, orphans from a killed run are reaped by
# the next run, and attach mode is exempt.
# Run the capability E2E suites in a real browser, real API and real Postgres, for the affected capabilities by default.
[group("E2E/fuzz")]
test-e2e scope="affected" workers="":
    uv run python -m scripts.e2e_run --scope "{{scope}}" --workers "{{workers}}"

# Example: just test-e2e-file <file> --lf.
# The per-test timeout is each module's own marker (35 modules at 240 s, 3 at 120 s, 1 at 180 s); the CLI value is the floor for a module without one.
# Tracing and screenshots keep every failure in test-results/ — CI-only: _e2e.yml sets NARRE_E2E_TRACE=1; a local run opts in by exporting it.
# One E2E file, node or `-k` selection with the suite's own marker and timeout (no affected resolver).
[positional-arguments]
[group("E2E/fuzz")]
test-e2e-file *args:
    exec uv run python -m scripts.e2e_run --passthrough "$@"

# Bounded local browser feedback over exactly named proof nodes: one wall
# clock from invocation through selection, stack start, run and cleanup.
# Attach and the full/passthrough entries keep their own behavior.
[positional-arguments]
[group("E2E/fuzz")]
test-e2e-local *nodes:
    uv run python -m scripts.e2e_run --local "$@"

# Seeds are fuzz/corpus; new units and a finding land in the gitignored
# fuzz/workdir/ and fuzz/crash-*.
# Bounded Atheris run over the interchange parser: just fuzz 60 (seconds).
[group("E2E/fuzz")]
fuzz seconds="300":
    mkdir -p fuzz/workdir
    uv run --group fuzz python -m scripts.fuzz_archive fuzz/workdir fuzz/corpus -max_total_time="{{seconds}}" -artifact_prefix=fuzz/

# Web unit tests.
[group("Tests")]
test-frontend:
    pnpm --dir web test

# The V8 reporter writes SF paths relative to the project root
# (web/ or video/, vitest's root): capability components appear as
# ../app/capabilities/... and SonarCloud's scanner fails to resolve that
# form against the repo root — every capability web file has read 0% since
# allowExternal turned them on. The normalization rewrites every SF to a
# repo-root-relative path (../app/x -> app/x, bare <project> paths ->
# <project>/x), the form sonar-scanner documents; <project>/-rooted entries
# keep matching. Passing the prefix explicitly for web is equivalent to the
# normaliser's default prefix (scripts/sonar_lcov.py).
# The normaliser is stdlib-only (sys/pathlib) and must stay uv-free: the CI
# frontend job runs with python: "false" (no uv — #606, fd0b23389), so this
# recipe calls the runner's python3, never `uv run python`.
# Package unit tests with V8 coverage (LCOV in <project>/coverage). Used for SonarCloud.
[group("Tests")]
test-package-cov project="web":
    pnpm --dir "{{project}}" test:coverage
    python3 scripts/sonar_lcov.py "{{project}}/coverage/lcov.info" "{{project}}"

# Full suite via test-frontend.
# Only the web tests the working tree's change reaches — the inner loop for frontend work, mirroring the pre-commit hook.
[group("Tests")]
test-frontend-changed:
    pnpm --dir web exec vitest run --changed HEAD

# Production build of the web app.
[group("Generate/misc")]
build:
    pnpm --dir web build

# Capture the README's images from the real app (needs the dev Postgres services — `just dev-setup` starts them — plus playwright chromium).
[positional-arguments]
[group("Generate/misc")]
screenshots *args:
    uv run python -m scripts.screenshots "$@"

# Capture and render a maintainer demo from a reusable recipe (advisory, not a gate).
[positional-arguments]
[group("Generate/misc")]
demo-video *args:
    uv run python -m scripts.demo_video_cli "$@"

# Checks for the standalone demo-video renderer: not part of verify locally
# (its workspace installs separately), but required in CI via ci-required —
# a red video-check here is a red PR there.
# Optional checks for the standalone demo-video renderer (not part of verify).
[group("Tests")]
video-check:
    uv run pyright scripts/demo_video_cli.py scripts/demo_video_manifest.py scripts/demo_video
    pnpm --dir video exec biome lint --config-path=biome.video.json --error-on-warnings
    pnpm --dir video typecheck
    pnpm --dir video test

# Create or upgrade the development database to the migration history's head.
[group("DB")]
db-init:
    uv run python -m app.kernel.db.init

# Recreate the development database: drop it, then end in the same upgrade db-init ends in.
[confirm("Drop narrare_v2_dev and recreate it?")]
[group("DB")]
db-reset:
    docker compose -f docker-compose.dev.yml exec -T postgres \
        psql -U narrare -d postgres -c "DROP DATABASE IF EXISTS narrare_v2_dev WITH (FORCE)"
    docker compose -f docker-compose.dev.yml exec -T postgres \
        psql -U narrare -d postgres -c "CREATE DATABASE narrare_v2_dev"
    just db-init

# The URL is the application's own resolution (as db-init), so a given
# NARRE_DATABASE_URL or NARRE_DEV_DB_PORT reaches alembic unchanged.
# Draft a revision from the models: just db-revision "add chapters.word_count"
[positional-arguments]
[group("DB")]
db-revision message:
    NARRE_DATABASE_URL="$(uv run python -c 'from app.kernel.db.session import DATABASE_URL; print(DATABASE_URL)')" \
        uv run alembic revision --autogenerate -m "$1"

# Write the OpenAPI document, the capability views and the typed web client.
[group("Generate/misc")]
generate:
    uv run python -m scripts.generate_capabilities
    uv run python -m scripts.export_openapi
    pnpm --dir web generate

# Interchange image proof (contract 2.5 hard gate): the production image
# imports python-docx/lxml and saves/reopens a tiny DOCX, then ebooklib and
# saves/reopens a tiny EPUB, then the app's own write_epub under an American
# zone - the writers' libraries and the kernel writer itself, proven inside
# the image the app ships in. Wrap the build in heavy-slot like every build:
# heavy-slot run "interchange-docx-epub-proof" -- just interchange-docx-epub-proof
[group("Gates")]
interchange-docx-epub-proof:
    #!/usr/bin/env bash
    set -euo pipefail
    docker build -t narrare:interchange-proof .
    # Shebang recipe: just runs the whole body as one script (a linewise
    # recipe would run each heredoc line as its own shell command).
    docker run -i --rm --entrypoint .venv/bin/python narrare:interchange-proof - <<'PY'
    import datetime
    import io
    import zipfile

    import docx
    import lxml
    from docx import Document

    d = Document()
    d.core_properties.title = 'Proof'
    d.add_heading('Chapter', 1)
    p = d.add_paragraph('bold ')
    r = p.add_run('run')
    r.bold = True
    b = io.BytesIO()
    d.save(b)
    b.seek(0)
    d2 = Document(b)
    assert d2.paragraphs[0].style.name == 'Heading 1'
    assert any(run.bold for para in d2.paragraphs for run in para.runs)
    print('DOCX_PROOF_OK', docx.__version__, lxml.__version__)

    from ebooklib import epub

    book = epub.EpubBook()
    book.set_identifier('urn:uuid:00000000-0000-0000-0000-000000000000')
    book.set_title('Proof')
    book.set_language('de')
    chapter = epub.EpubHtml(title='Chapter', file_name='chapter00.xhtml', lang='de')
    chapter.id = 'chapter00'  # the writer's explicit id; ebooklib's default is chapter_0
    chapter.set_content('<h1>Chapter</h1><p>bold text</p>')
    book.add_item(chapter)
    book.toc = (chapter,)
    book.add_item(epub.EpubNav())
    book.add_item(epub.EpubNcx())
    book.spine = [chapter]
    e = io.BytesIO()
    epub.write_epub(e, book, {'mtime': datetime.datetime(1980, 1, 1, tzinfo=datetime.timezone.utc)})
    e.seek(0)
    book2 = epub.read_epub(e)
    assert book2.get_metadata('DC', 'title') == [('Proof', {})]
    spine = [idref for idref, _linear in book2.spine]
    assert spine == ['chapter00'], spine
    doc = book2.get_item_with_id(spine[0])
    assert doc is not None and b'<h1>Chapter</h1>' in doc.get_content()
    print('EPUB_PROOF_OK', '.'.join(str(part) for part in epub.VERSION))

    import os
    import time

    # The kernel writer itself, west of UTC: the local shape of the write
    # moment must never fall below 1980, and the container must still carry
    # the complete book at the kernel's ZIP epoch.
    os.environ['TZ'] = 'America/New_York'
    time.tzset()

    from app.kernel.interchange.archive import ChapterFile, NovelArchive
    from app.kernel.interchange.epub import write_epub

    archive = NovelArchive(
        title='Proof',
        author='A. Autor',
        language='de',
        chapters=[ChapterFile(title='Kapitel eins', position=0, body='## Anfang\n\nDie erste Szene.\n')],
    )
    data = write_epub(archive)
    book3 = epub.read_epub(io.BytesIO(data))
    assert book3.get_metadata('DC', 'title') == [('Proof', {})]
    assert book3.get_metadata('DC', 'creator') == [('A. Autor', {'id': 'creator'})]
    spine = [idref for idref, _linear in book3.spine]
    assert spine == ['chapter00'], spine
    chapter = book3.get_item_with_id(spine[0])
    assert chapter is not None
    content = chapter.get_content()
    assert b'<h1>Kapitel eins</h1>' in content and b'<h2>Anfang</h2>' in content
    assert b'Die erste Szene.' in content
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        assert bundle.infolist()[0].filename == 'mimetype'
        assert bundle.infolist()[0].compress_type == zipfile.ZIP_STORED
        for info in bundle.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0), (info.filename, info.date_time)
    print('APP_EPUB_PROOF_OK TZ=America/New_York entries=', len(bundle.namelist()))
    PY

# Compares only the generated paths, so unrelated dirt in the working tree does
# not matter. CI runs it on every PR and every nightly.
# Regenerate and fail when the committed generated files differ.
[group("Gates")]
check-generated:
    uv run python -m scripts.check_generated

# Scaffold a capability folder: just new-capability notes
[group("Generate/misc")]
new-capability name:
    uv run python -m scripts.new_capability "{{name}}"
