# syntax=docker/dockerfile:1

# Narrare is one process: FastAPI serves the API and the built shell. The image
# therefore carries a Python environment and a static bundle, no Node, no uv.
# Base images are pinned by digest — a mutable tag is a build from someone
# else's afternoon — and Dependabot's docker updater moves the pins.

# ── the shell ───────────────────────────────────────────────────────────────
# Node exists only here. The workspace metadata is copied first so that a
# source change does not re-run the install.
# This stage's Node major is the major .nvmrc names, and a test holds it there.
FROM node:26-slim@sha256:abe7e5a82b61a8ef67b315b85497c9e65173387ccf2f4a029248184b8e020be5 AS web

# Debian bookworm, the slim base's suite, does not ship libatomic1; the
# standalone pnpm binary copied below links against it and exits 127 without it.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY pnpm-lock.yaml pnpm-workspace.yaml package.json ./
COPY web/package.json web/
# pnpm comes from its own image, pinned by digest like every base image here:
# a bare `npm install -g pnpm@11.29.1` names a version but no hash, which was
# Scorecard's last Pinned-Dependencies finding (alert #21). Taking pnpm from a
# pinned image keeps the package manager fixed by digest whatever corepack the
# Node base happens to ship. The tag and
# `package.json`'s `packageManager` move together — pnpm switches itself to the
# version packageManager names (neither a CLI flag, an env var nor .npmrc stops
# it), so bumping one alone silently downloads the other from the registry.
COPY --from=ghcr.io/pnpm/pnpm:11.29.1@sha256:814b25537acb266b802e1dbbb9b0a694f3eba536a79792d4a7d24b952dfc02dd /opt/pnpm /opt/pnpm
ENV PATH=/opt/pnpm:$PATH
RUN pnpm install --frozen-lockfile
# The generated registries in web/lib/generated import capability views as
# ../../../app/capabilities/<name>/web/…; the build reads them, so the context
# needs them beside web/, not only web/.
COPY app/capabilities/ app/capabilities/
COPY i18n/ i18n/
COPY web/ web/
RUN pnpm --dir web build

# ── the Python environment ──────────────────────────────────────────────────
# Its own stage, so uv and the build cache stay out of the shipped image; the
# venv is path-stable because both stages sit on the same base.
FROM python:3.14-slim@sha256:af8a5aa14780025dbfbcfbc81bd8a91ebd87711dd5b0f48ed71090949dd7cb1d AS deps

COPY --from=ghcr.io/astral-sh/uv:0.11.26@sha256:3d868e555f8f1dbc324afa005066cd11e1053fc4743b9808ca8025283e65efa5 /uv /bin/uv
# No bytecode: it adds a quarter of the environment's size to save milliseconds
# of import time on a server that starts once. Copies, not hard links: the venv
# is carried into another stage, where a link to /root/.cache would dangle.
ENV UV_COMPILE_BYTECODE=0 \
    UV_LINK_MODE=copy

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --no-dev --frozen

# ── the service ─────────────────────────────────────────────────────────────
FROM python:3.14-slim@sha256:af8a5aa14780025dbfbcfbc81bd8a91ebd87711dd5b0f48ed71090949dd7cb1d AS runtime

# A Dependabot digest bump must not regress the TLS floor below OpenSSL 3.5.
RUN openssl version && python3 -B -c "import ssl,re,sys; v=ssl.OPENSSL_VERSION; m=re.search(r'^OpenSSL (\d+)\.(\d+)', v); print(v); sys.exit(0 if m and (int(m.group(1)),int(m.group(2)))>=(3,5) else 'OpenSSL >=3.5 required, got: '+v)"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# The client matches the one server the release runs on: PostgreSQL 19. A
# pg_dump older than the server refuses to dump it, and a refused dump refuses
# the upgrade (`app/kernel/db/backup.py`); Debian's own client is behind.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL --retry 5 --retry-all-errors --retry-delay 2 \
      https://www.postgresql.org/media/keys/ACCC4CF8.asc \
      -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
 && printf '%s\n' \
      'deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main' \
      > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends postgresql-client-19 \
 && apt-get purge -y --auto-remove gnupg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=deps /app/.venv .venv
COPY app/ app/
COPY i18n/ i18n/
COPY alembic.ini ./
COPY --from=web /src/web/dist web/dist

# The image redistributes the web bundle and the installed Python packages. Fail
# the build when the generated web notices file or the Apache-2.0 license texts
# of asyncpg and python-multipart are missing or empty, so a dependency bump or
# a bundle change cannot silently drop them from the image.
RUN /app/.venv/bin/python - <<'PY'
from importlib.metadata import distribution
from pathlib import Path

notices = Path("/app/web/dist/THIRD-PARTY-NOTICES.txt")
assert notices.is_file() and notices.stat().st_size > 0, f"{notices}: missing or empty"

for package in ("asyncpg", "python-multipart"):
    dist = distribution(package)
    license_texts = [
        path
        for entry in dist.files or ()
        if "licenses" in entry.parts
        and entry.name.lower().startswith("license")
        and (path := Path(dist.locate_file(entry))).is_file()
        and path.stat().st_size > 0
    ]
    assert license_texts, f"{package}: no non-empty license text in dist-info/licenses"
PY

# There is no OS keychain in a container, so the Fernet tier is the only one:
# without NARRE_SECRET_KEY, storing a provider key is refused by name
# (`app/kernel/secrets.py`). Backups, the model directory and the interchange
# archives directory are the writable paths, and all must survive the
# container that wrote them: the dump before a migration, the download the
# settings screen started, and server-side interchange exports and imports.
ENV NARRE_KEYRING=off \
    NARRE_BACKUP_DIR=/backups \
    NARRE_MODEL_DIR=/var/lib/narrare/models \
    NARRE_INTERCHANGE_ROOT=/archives
RUN install -d -o 99 -g 100 /backups \
 && install -d -o 99 -g 100 /var/lib/narrare/models \
 && install -d -o 99 -g 100 /archives
VOLUME /backups
VOLUME /var/lib/narrare/models
VOLUME /archives

# No version label: the release promotes this digest by re-tagging it, and a
# label baked while the release PR was still open would outlive the version it
# guessed. The registry tag and the release notes carry the version; the
# revision is the one true fact the build knows.
ARG REVISION=
LABEL org.opencontainers.image.title="Narrare" \
      org.opencontainers.image.description="Local-first, AI-assisted creative writing." \
      org.opencontainers.image.source="https://github.com/jmerifjKriwe/narrare" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.revision="${REVISION}"

# Unraid's convention, and harmless everywhere else: the app writes only below
# /backups, /var/lib/narrare/models and /archives, which the mount's owner
# decides.
USER 99:100
EXPOSE 8000

# No HEALTHCHECK in the image: the compose file owns the probe. Its one-shot
# migrate service provisions the runtime role and schema before the app starts;
# /api/ready proves database readiness (200 ready, 503 unreachable) and
# /api/health stays process-only. The compose healthcheck uses /api/ready, so a
# database outage marks the container unhealthy without restarting it.
CMD [".venv/bin/python", "-m", "uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
