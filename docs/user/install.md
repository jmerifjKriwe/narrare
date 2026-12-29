# Installing Narrare

Narrare is one container image. It serves the interface and the API on port
`8000`, and it needs a PostgreSQL with the `vector` extension. Where that
database comes from is the only choice to make:

| Your situation | Use |
| --- | --- |
| You want it running in a minute | [the compose installation](#the-compose-installation) — the database comes with it |
| You already run a Postgres | [your own database](#your-own-database) — one container, four values |
| You run Unraid | [Unraid](#unraid) — one template, one container |

After installation, the [user guide](guide.md) covers the application itself. If
a start, a browser write or an upgrade is refused, the
[troubleshooting page](troubleshooting.md) names the cause.

Every path needs one secret and one writable directory. The image reference
below is the release's `ghcr.io/jmerifjkriwe/narrare@sha256:…` digest — the
digest in its release notes since v0.6.2, or pinned by that release's
`docker-compose.release.yml` asset. Replace the ellipsis with the 64 hex digits
after `sha256:`:

```bash
# Generate the key once. It encrypts the provider keys you store in the app —
# in the setup wizard or under Settings → AI rules. A new key makes the old
# ones unreadable, so keep it separately in a password manager.
docker run --rm --entrypoint /app/.venv/bin/python \
  ghcr.io/jmerifjkriwe/narrare@sha256:… \
  -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

AI is optional, and the first start asks about it itself: the setup wizard's
**Connection** step takes a language model — a preset or your own
endpoint entry — and an embedding model for source search: either a catalogue
download that unlocks behind the Gemma licence checkbox, or your own endpoint.
Both connections are tested before the wizard continues. The explicit way
past is **Continue without AI**:
after a confirmation it sets the instance up without AI, and normal AI actions
stay switched off until you turn AI back on under **Settings → AI rules**;
connection tests in Settings can still probe a configured provider. A
key you enter in the wizard needs a place to be stored: the operating system's
keychain when one is available, otherwise encryption with `NARRE_SECRET_KEY` —
with neither, the set-up refuses the key and names what is missing. Models can
also be added or changed after the first start under **Settings → AI rules**;
the [Embeddings](#embeddings) section explains the embedding side, and the
environment variables below stay the headless alternative.

## Data paths and providers

Text models and embeddings are configured separately and resolve independently,
so a local text model can pair with an external embedding service (or the other
way round). Both boundaries have the same two data paths:

- **On your machine or home network.** An OpenAI-compatible endpoint on
  `localhost`, `127.0.0.1`, `::1`, `host.docker.internal` or a LAN host — running
  Ollama, LM Studio, llama.cpp, vLLM or another OpenAI-compatible server — keeps
  prompts, source text and embeddings on that machine or network. For embeddings
  the catalogue also provides an ONNX model that runs in-process and needs no
  network once downloaded. Narrare is usable cloud-free, including with your own
  LAN model; there is no technical lock.
- **Optional external providers.** You can choose a cloud provider for a task or
  for embeddings. A cloud text model receives the prompts and relevant text of
  that task; a cloud embedding service receives the text it indexes, every
  search query and every chat question. External top models can give better
  results on some tasks than a smaller local model; the advantage depends on
  the task and the model, and is a choice rather than a requirement.

**Which provider serves.** The fallback is this cascade only: there is no
automatic switch between local and cloud, and a failed call is not retried on
another provider.

- **Text, per task:** with AI switched off, the user's switch answers before
  every tier: every task row reads as not configured with no token allowance,
  normal AI actions are refused with the AI-switched-off error, and the
  diagnostics driver reads *AI disabled*. Explicitly clicked connection tests
  in **Settings → AI rules** are not gated by the switch and can still send a
  short fixed probe text to a configured provider. Otherwise the first
  applicable tier wins: the task's own assignment, an assignment on another task
  of the same capability segment (the key before the first dot), the default
  model, the environment tier (`NARRE_LLM_PROVIDER` with `NARRE_LLM_BASE_URL`,
  `NARRE_LLM_MODEL` and `NARRE_LLM_API_KEY`), then nothing — the surface says no
  model is configured.
- **Embeddings:** with AI switched off, the switch stands before the active
  profile and the environment tier, so source search and ingestion are refused
  with the AI-switched-off error; explicitly clicked embedding tests in
  **Settings → AI rules** are not gated by the switch and can still embed a
  short fixed probe text through the configured endpoint. Otherwise the active
  embedding profile serves — an in-process ONNX catalogue entry or an
  `openai-compatible` endpoint — then the environment tier
  (`NARRE_EMBEDDING_PROVIDER` and the other `NARRE_EMBEDDING_*` values), then
  unconfigured, and search and ingestion say so.

**Where the app shows it.** Under **Settings → AI rules**, the tasks section
resolves each task row through the same cascade and shows its effective chip (a
stored model's name on hover, the offline fake mark, or not configured);
**Embedding** shows the active profile, that the environment serves, or that
none is set up; **System diagnostics** reports the driver state (configured,
fake/offline, unconfigured or AI disabled) and failed model tests. A task row
that falls through to an environment-backed real text model has no stored
profile name, so its chip shows only the effective token allowance (the balanced
4,096-token default) with no hover name, no fake mark and no *Not configured*
label, and the diagnostics driver reads *configured*; verify that model and
endpoint in the deployment's `NARRE_LLM_MODEL` and `NARRE_LLM_BASE_URL`. The
endpoint rules are below under
[Chat models from the environment](#chat-models-from-the-environment).

## The compose installation

For a machine without a PostgreSQL of its own. Download the release's
`docker-compose.release.yml` asset from the GitHub Release of the version you
want (vX.Y.Z) — it is attached to each release and its default app image pins
that release's digest — put it in an empty directory, and write a `.env` beside
it:

```dotenv
NARRE_SECRET_KEY=<the key you generated above>
# Required database credentials — there are no shared defaults. POSTGRES_USER
# and POSTGRES_PASSWORD own the bundled PostgreSQL server; the migration URL
# uses that privileged owner connection, and the app uses the separate,
# unprivileged runtime role (NARRE_DB_USER, narrare_app by default).
POSTGRES_USER=narrare
POSTGRES_PASSWORD=<a unique database owner password>
NARRE_DB_USER=narrare_app
NARRE_DB_PASSWORD=<a unique runtime role password>
# Privileged owner connection, read only by the one-shot migrate service.
# The host is the compose service name `postgres`, the user and password are
# POSTGRES_USER and POSTGRES_PASSWORD, and reserved characters in the password
# must be percent-encoded (for example @ → %40, : → %3A, / → %2F, # → %23).
NARRE_MIGRATION_DATABASE_URL=postgresql+asyncpg://narrare:<POSTGRES_PASSWORD, percent-encoded>@postgres:5432/narrare
# Optional: change the port or database name.
# NARRE_PORT=8000
# NARRE_DB_NAME=narrare
# NARRE_DB_SSLMODE=prefer
# Optional: an existing volume's former single role to reassign (see Upgrading).
# On this compose installation that is the bundled server's owner, so it is a
# no-op: there is nothing to reassign and the role is never retired.
# NARRE_FORMER_DB_USER=narrare
# AI is optional. The setup wizard asks for the models on the first start;
# these variables configure one headlessly instead. Leave them unset and
# configure a model in Settings → AI rules after the first start.
# An embedding model can also be named here — see Embeddings below.
# NARRE_EMBEDDING_PROVIDER=openai-compatible
# NARRE_EMBEDDING_MODEL=...
```

When you change `POSTGRES_USER` or `NARRE_DB_NAME`, use the same role and
database name in `NARRE_MIGRATION_DATABASE_URL` (and keep the same
percent-encoded `POSTGRES_PASSWORD`).

With `NARRE_BIND_IP` unset or empty, only the host's `127.0.0.1` gets the
published port. For access from another device, read
[Trusted LAN access](#trusted-lan-access) before starting.

The compose installation runs PostgreSQL 19 only. A new installation starts
empty only after one explicit declaration; follow [New
installation](#new-installation) below. An existing installation on PostgreSQL
17 follows [Moving an existing installation from PostgreSQL
17](#moving-an-existing-installation-from-postgresql-17).

## New installation

This release runs on PostgreSQL 19 only. A new compose installation starts
empty only after you declare it once. Put the declaration and the release
digest from the release notes in `.env` (see the [example above](#the-compose-installation)):

```dotenv
NARRE_NEW_INSTALLATION=true
NARRE_IMAGE=ghcr.io/jmerifjkriwe/narrare@sha256:…
```

Initialise once with `docker compose -f docker-compose.release.yml up -d`
after a pull:

```bash
docker compose -f docker-compose.release.yml pull
docker compose -f docker-compose.release.yml up -d
docker compose -f docker-compose.release.yml ps -a migrate app
```

Check the result: `migrate` must have exited successfully (exit code 0) and
`app` must be running. Then remove
`NARRE_NEW_INSTALLATION=true` from `.env` and run `docker
compose -f docker-compose.release.yml up -d` again: Compose recreates the
one-shot `migrate` container with the changed configuration; rerunning the
old migration container would still carry the declaration and refuse.

```bash
docker compose -f docker-compose.release.yml up -d
```

The runtime starts only after successful migration and carries neither the
declaration nor privileged credentials. On a machine that holds a Narrare
installation under another project or directory, the declaration creates a
new, empty instance beside it; if you have an existing PostgreSQL 17
installation here, do not set the declaration — follow [Moving an existing
installation from PostgreSQL 17](#moving-an-existing-installation-from-postgresql-17)
instead.

Compose starts the services in order: `postgres` becomes healthy, the
one-shot `migrate` service provisions the runtime role, creates the
extensions and brings the schema to head (writing the pre-upgrade dump into
the `backups` volume), and only after it succeeds does `app` start. The app
connects with `NARRE_DB_USER`/`NARRE_DB_PASSWORD` only and verifies the
schema head — it never runs schema DDL itself and never sees
`NARRE_MIGRATION_DATABASE_URL`.

When `NARRE_ALLOWED_ORIGINS` is unset, the compose file derives it from
`NARRE_PORT` for both loopback spellings, so a changed port keeps local browser
writes working. An explicit `NARRE_ALLOWED_ORIGINS` **replaces** that derived
list: include `http://localhost:<NARRE_PORT>` and
`http://127.0.0.1:<NARRE_PORT>` yourself when loopback access on a custom port
is wanted, plus any non-loopback hostname or LAN IP (for example
`http://192.168.1.50:8000`) or reverse-proxy origin
(`scheme://host[:port]`, comma-separated for several; IPv6 hosts keep their
brackets, for example `http://[::1]:8000`).

`NARRE_IMAGE` in `.env` overrides the asset's pinned digest; leave it out and
the release's digest runs. To pin a digest of your own, pull it with
`docker pull ghcr.io/jmerifjkriwe/narrare@sha256:…` and set `NARRE_IMAGE` to
that `ghcr.io/jmerifjkriwe/narrare@sha256:…` reference. The digest is also in the
release notes since v0.6.2: releases from v0.6.2 onward record the digest of the
image built from their tag and gated before publication (v0.6.0 and v0.6.1
record no digest).

Confirm the running app image is the release's digest:

```bash
image=$(docker compose -f docker-compose.release.yml images -q app)
docker image inspect --format '{{join .RepoDigests "\n"}}' "$image"
```

The output names `ghcr.io/jmerifjkriwe/narrare@sha256:…` with the release's
digest. Compare it with the release notes or the compose asset's default.

With the defaults, open <http://localhost:8000>. Compose creates five volumes:
`pgdata` holds the old PostgreSQL 17 data under a read-only mount at
`/legacy-pgdata` (it is never deleted automatically), `pgdata19` holds the
PostgreSQL 19 database, `backups` holds pre-upgrade dumps, `models` is a
replaceable cache — download the embedding models again if it is lost —
and `archives` holds server-side interchange exports and imports at
`/archives` (see [Import and export](import-export.md#server-paths-in-the-packaged-installation)).
See [Backups](#backups) for recovery after a host failure.

## Trusted LAN access

Narrare has no login. Anyone who can reach the port has owner access.
First restrict the published port to trusted clients using firewall rules
that apply to Docker traffic. Never forward this port to the internet.

In `.env`, use the Docker host's actual LAN address and the exact origin
you open in the browser. For example, with host port `8123`:

```dotenv
NARRE_BIND_IP=192.168.1.50
NARRE_PORT=8123
NARRE_ALLOWED_ORIGINS=http://192.168.1.50:8123,http://localhost:8123,http://127.0.0.1:8123
```

Run `docker compose -f docker-compose.release.yml up -d` and open
`http://192.168.1.50:8123` even on the host. Verify that untrusted devices
cannot connect. This bind replaces the loopback binding. Listing local
origins permits browser requests from those addresses if you also serve
them; it does not open another port or restrict network access.

## Health and readiness

Two loopback endpoints answer without logging in and without contacting a model
provider:

- `/api/health` reports the process: `200` with `{"status":"ok","version":...}`
  while the application process is running. It never queries the database.
- `/api/ready` reports database readiness: one short `SELECT 1` through the
  application's own connection, bounded to 2 seconds. It answers `200` with
  `{"status":"ready"}` when the query succeeds, or `503` with
  `{"status":"not ready"}` when the database is unreachable, times out or
  refuses the query. The `503` body carries no host, database name, exception
  or credential detail.

Both stay behind the same Host and Origin guard as the rest of the API; a
loopback URL such as `http://127.0.0.1:8000` is allowed by default.

Check a running container from the host:

```bash
curl -sS http://127.0.0.1:8000/api/health
curl -sS -w '\n%{http_code}\n' http://127.0.0.1:8000/api/ready
```

The compose app healthcheck calls `/api/ready` with `interval: 10s`,
`timeout: 5s`, `retries: 6` and a `start_period` of `60s` for the first start
of the app process; the app itself never migrates, the `migrate` service runs
beforehand. The request itself gives up after 4 seconds, below the Compose
timeout. The database has its own `pg_isready` healthcheck.

While the database is unreachable, `/api/health` and the app process stay up,
the app becomes `unhealthy` in Compose
(`docker compose -f docker-compose.release.yml ps`), and `/api/ready` answers
`503`. A container is not restarted for being `unhealthy`: `restart: unless-stopped`
restarts only a process that exited, and the readiness probe never kills it. No
autoheal or watchdog is installed. When the database comes back, `/api/ready`
returns `200` again in the same process without a restart. A start with an
unreachable or unprepared database still fails fast and names the cause in the
container log; see [troubleshooting](troubleshooting.md).

## Your own database

The app connects with a dedicated, unprivileged runtime login; schema setup,
role provisioning and migrations run through a separate privileged command.
The runtime connection reads six variables, of which host, database and user
are required:

| Variable | Meaning |
| --- | --- |
| `NARRE_DB_HOST` | the server's hostname or IP, as seen from the container |
| `NARRE_DB_NAME` | an existing database |
| `NARRE_DB_USER` | the dedicated runtime login (for example `narrare_app`) |
| `NARRE_DB_PASSWORD` | the runtime role's password; required by the migration command |
| `NARRE_DB_PORT` | optional, defaults to `5432` |
| `NARRE_DB_SSLMODE` | optional: `disable`, `allow`, `prefer`, `require`, `verify-ca`, `verify-full` |

`NARRE_DATABASE_URL` (a full URL) overrides all six if you prefer one value.

The privileged migration command reads `NARRE_MIGRATION_DATABASE_URL` only (a
full SQLAlchemy async URL with the privileged owner's role and password, in
the `postgresql+asyncpg://` shape shown in `.env.example`; there is no
fallback to the runtime URL). It provisions `NARRE_DB_USER` with the required
`NARRE_DB_PASSWORD`, applies exact runtime grants and brings the database to
head. On an existing volume, optional `NARRE_FORMER_DB_USER` names a former
single runtime role whose objects are reassigned to the privileged owner.
`NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1` makes the app refuse a runtime role
that is superuser, has `CREATEDB`/`CREATEROLE`, or may `CREATE` in the
schema or database; the compose installation sets it.

The release runs on PostgreSQL 19 only and refuses other servers by name. If
your server still runs PostgreSQL 17, move it first as [Moving your own server
to PostgreSQL 19](#moving-your-own-server-to-postgresql-19) describes.

**The database must be able to provide `vector`, `pg_trgm` and `unaccent`.** A
plain `postgres:19` image cannot: it ships no pgvector. Check before you start:

```sql
SELECT name FROM pg_available_extensions WHERE name IN ('vector', 'pg_trgm', 'unaccent');
```

Three rows means the migration command can create the extensions. If it runs
against a server that cannot provide them, it refuses by name and names the
missing extension; it does not run half-configured. On a prepared server where
the platform creates extensions, the runtime role needs no `CREATE` right.

Keep the privileged migration connection in a migration-only env file
`/srv/narrare/migrate.env` (mode 600), together with the runtime
`NARRE_DB_*` values the migration command needs to provision the role and
probe it; keep the app's runtime credentials and original secret key in a
separate app env file `/srv/narrare/narrare.env` (mode 600). Never pass the
migration-only file to the long-running app container: it must not receive
`NARRE_MIGRATION_DATABASE_URL`. The two file shapes are shown under
[Upgrading](#upgrading). If your server still runs PostgreSQL 17, move it first
as [Moving your own server to PostgreSQL 19](#moving-your-own-server-to-postgresql-19)
describes; the release starts on PostgreSQL 19 only. Run the migration command
once before the first app start (and before starting a new image on upgrade).
Use the chosen release's digest — in its release notes or its
`docker-compose.release.yml` asset — in place of the `sha256:…` placeholder:

```bash
docker run --rm --env-file /srv/narrare/migrate.env \
  -v /srv/narrare/backups:/backups \
  --entrypoint .venv/bin/python \
  ghcr.io/jmerifjkriwe/narrare@sha256:… -m app.kernel.db.migrate
docker run -d --name narrare --restart unless-stopped -p 127.0.0.1:8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  --env-file /srv/narrare/narrare.env \
  -v /srv/narrare/backups:/backups \
  -v /srv/narrare/archives:/archives \
  ghcr.io/jmerifjkriwe/narrare@sha256:…
```

Create `/srv/narrare/backups` and `/srv/narrare/archives` on the host first,
owned by UID 99 and GID 100 so the container can write to them. The image's
default `NARRE_INTERCHANGE_ROOT=/archives` confines server-side interchange
exports and imports to that mount; override the variable in the app env file
only when the archives directory is mounted somewhere else inside the container.

Add the same `--network`/`--add-host` and backup mount on the migration
command when the database is not reachable from the host.

For [trusted LAN access](#trusted-lan-access), apply the firewall restrictions
above, replace the publish flag with `-p 192.168.1.50:8000:8000` and add
`-e NARRE_ALLOWED_ORIGINS=http://192.168.1.50:8000` using your host's address.
Requests are refused
unless their Host hostname belongs to the configured origins (reads
included), and state-changing browser requests additionally need an
allowed `Origin`; the loopback origins
on ports 3100 and 8000 are the only defaults. A reverse proxy uses its own
`https://…` origin — see [Reverse proxy and TLS](reverse-proxy.md) for putting
a TLS-terminating, authenticating proxy in front of Narrare. Any published
port other than 8000 changes the browser origin; set
`NARRE_ALLOWED_ORIGINS=http://<host>:<port>` accordingly.

## The release check

Narrare can tell you when a newer release exists. It is optional, and two
variables control it:

| Variable | Meaning |
| --- | --- |
| `NARRE_UPDATE_CHECK_URL` | optional; the release source. Set it to `off` to disable the check |
| `NARRE_UPDATE_CHECK_CACHE_SECONDS` | optional; how long an answer is cached, defaults to `3600`. `0` disables the cache |

The compose installation forwards both from `.env` with the public release URL
and one hour as their defaults.

## Embeddings

Document search and chat citations are ranked by an embedding model. It is
optional: without one Narrare starts, and search, upload and chat citations say
that no embedding model is configured and link to **Settings → AI rules**. The
normal path is a profile in the app: **Settings → AI rules → Embedding** lists
the catalogue, downloads an entry into the model directory — each card names
its RAM and disk minimum first, and the download refuses a disk that cannot
hold it — and activates the profile. The environment variables below are the
headless alternative: an install configured before the first start, or without
a browser at hand.

- `fake` is a development tool for tests and keyless demos. It needs no key and
  is deterministic, but it matches words, not meaning; it serves only with
  `NARRE_ALLOW_FAKE=1`, never in a normal install.
- `openai-compatible` uses a real model through the OpenAI-shaped
  `/embeddings` API. It needs `NARRE_EMBEDDING_MODEL`; a remote endpoint also
  needs `NARRE_EMBEDDING_API_KEY`, while a server on this machine needs none.
  `NARRE_EMBEDDING_BASE_URL` defaults to `https://api.openai.com/v1`, and
  `NARRE_EMBEDDING_DIMENSIONS` optionally asks a truncation-capable vendor for
  fewer than the model's native dimensions. `NARRE_EMBEDDING_BATCH_SIZE` sets
  how many texts one request carries; 16 is a starting point — lower it if
  your model is slow.

`openai-compatible` reaches a model through an endpoint you run or rent:
Ollama, LM Studio, llama.cpp, vLLM or a cloud API. The model that measured best in our
[embedding bench](../superpowers/reports/embedding-eval/RESULTS.md) on the v2
corpus is `granite-embedding:278m`: R@1 0.833 at 768 dimensions, and the
smallest parameter count measured on that corpus. One endpoint configuration
that serves it:

```dotenv
NARRE_EMBEDDING_PROVIDER=openai-compatible
NARRE_EMBEDDING_BASE_URL=http://192.168.1.20:11434/v1
NARRE_EMBEDDING_MODEL=granite-embedding:278m
# A container reaches the endpoint host through an address like this one;
# inside the container, 127.0.0.1 is the container itself. Every host other
# than localhost, 127.0.0.1, ::1 and host.docker.internal needs a key, even
# when the server ignores its value. Without a container,
# http://127.0.0.1:11434/v1 needs none.
NARRE_EMBEDDING_API_KEY=local-model
```

These are settings for an endpoint of your own; nothing here is a default.
Without `NARRE_EMBEDDING_PROVIDER`, the instance starts unconfigured and the AI
surfaces that embed say so.

The compose installation forwards all six settings from `.env`; the single
container takes them as `-e` flags. A corpus belongs to one generation, and a
profile switch in the app is the move between generations: activating another
profile marks every document of the old one stale — excluded from search and
chat, counted in the section's stale count — and the background re-embed job
moves them into the new generation, one document at a time, each moved
document searchable again immediately. The job starts in the app, from the
sources page's **Re-embed (n)** button or the Embedding section itself;
nothing is re-uploaded.

*(2026-12-06: a changed environment model is the installation's own swap.)*
The app does not manage a model set through `NARRE_EMBEDDING_*` — no profile
covers it and no job follows a change. The repair path is still the app:
activate a profile under **Settings → AI rules → Embedding**, every
environment document counts stale, and the background job moves the corpus
into that profile's generation. Left at the environment tier, the old rules
hold: a width change refuses search and upload outright, and two models of the
same width are indistinguishable to the guard, so a same-width swap mixes
their vectors silently — the profile path has no such blind spot, because
every profile is a generation of its own.

## Chat models from the environment

A model configured under **Settings → AI rules** is the normal path. The
environment tier is an alternative for a headless install: it reads
`NARRE_LLM_PROVIDER` and, when it names `openai-compatible`, the endpoint below
it. With neither, the instance starts unconfigured and every AI action says that
no model is configured and links to **Settings → AI rules**. The user's own
switch reads before this tier: an instance set up with **Continue without AI**
keeps every model off — an environment-configured one included — until AI is
switched back on under **Settings → AI rules**.

```dotenv
NARRE_LLM_PROVIDER=openai-compatible
NARRE_LLM_BASE_URL=http://192.168.1.20:11434/v1
NARRE_LLM_MODEL=llama3.1
# Any other host needs a key at this tier, even when the server ignores its
# value; only localhost, 127.0.0.1, ::1 and host.docker.internal may omit it.
NARRE_LLM_API_KEY=local-model
```

The compose installation forwards all four values from `.env`; the single
container takes them as `-e` flags. `NARRE_LLM_BASE_URL` defaults to
`https://api.openai.com/v1` — right for a cloud vendor, wrong for a LAN server.
`NARRE_LLM_MODEL` is required once `openai-compatible` is named, and a LAN
install must also set its own base URL: a model and key without one send every
request to OpenAI.

The tier differs from a provider profile in one way that matters for a
self-hosted model on the LAN: the environment tier applies no TLS check to its
endpoint — it requires a key for any host other than `localhost`, `127.0.0.1`,
`::1` and `host.docker.internal`, and accepts `http://` there too. Over
`http://` that key is only a placeholder: it crosses the network in cleartext,
so use a throwaway value the server accepts, never a real secret, and prefer
`https://` outside a trusted LAN.

A provider profile created in the app (for text or embeddings) requires a key
for any host outside those four local names, and applies the cleartext rule:
`https://` is required for a public host and for suffix-named hosts such as
`ollama.lan`; plain `http://` is accepted only when the host is a private IP
literal (for example `192.168.1.20`) or one of the exact local names above.
With a private IP literal the key may therefore be a placeholder value too.
A LAN model with an `http://` base URL is reachable from a profile on a private
IP literal, and from the environment tier on any host as long as a key is set.

## Unraid

The template lives in the repository at `deploy/unraid/narrare.xml`. Add it
through **Docker → Add Container**, or paste its address into the template
field. It asks only for the runtime connection: the six database variables
above, the runtime role `NARRE_DB_USER` (default `narrare_app`) and its
required `NARRE_DB_PASSWORD`, plus `NARRE_SECRET_KEY`, a host path for
`/backups` (for example `/mnt/user/appdata/narrare/backups`), and the required
`NARRE_ALLOWED_ORIGINS` (the optional `openai-compatible` fields for
embeddings and the environment chat tier sit under **advanced**;
`NARRE_REQUIRE_UNPRIVILEGED_RUNTIME` defaults to `1`). Its **Archives** path
defaults to `/mnt/user/appdata/narrare/archives`
and mounts at `/archives`; the advanced `NARRE_INTERCHANGE_ROOT` defaults to
`/archives` and confines server-side interchange paths to that mount. AI stays
optional: an instance with no provider starts and says that no model is
configured.

The Unraid template starts one app container and therefore asks only for the
runtime connection, never the privileged migration URL. The migration command
runs separately with its own private env file (mode 600), for example
`/mnt/user/appdata/narrare/migrate.env`, holding
`NARRE_MIGRATION_DATABASE_URL`, the runtime `NARRE_DB_USER` /
`NARRE_DB_PASSWORD` and address needed by its probe, optional
`NARRE_FORMER_DB_USER`, and `NARRE_BACKUP_DIR=/backups`. Run it once before
the first start and again on every upgrade:

```bash
docker run --rm --env-file /mnt/user/appdata/narrare/migrate.env \
  -v /mnt/user/appdata/narrare/backups:/backups \
  --entrypoint .venv/bin/python \
  ghcr.io/jmerifjkriwe/narrare@sha256:… -m app.kernel.db.migrate
```

Without that run the app refuses the missing or behind schema head with
`DatabaseNotReady`; it never migrates on its own. Keep the migration-only env
file out of the app container's template and environment.

Unraid's WebUI is normally a LAN address, which the loopback defaults do not
cover. On a new install, enter the exact origin you browse, for example
`http://192.168.1.50:8000` (`scheme://host[:port]`, comma-separated for several;
IPv6 hosts keep their brackets). On upgrade from an earlier release, set the
same field to the address you actually open; until it matches, setup and every
browser write are refused with 403. A reverse proxy uses its own `https://…`
origin — see [Reverse proxy and TLS](reverse-proxy.md). The container's
stored `ExtraParams` follow the same upgrade rule: an
existing container keeps the ones it was created with across image updates, so
the `--add-host=host.docker.internal:host-gateway` mapping this template
carries appears only when the container is recreated from the updated
template.

The database is *not* part of the template: point `NARRE_DB_HOST` at the
container name of your Postgres (both containers on the same Docker network)
or at the host's address. Use PostgreSQL 19 with pgvector. The common
`postgresql16` template is not compatible even if you add the extension.

## Upgrading

**Before upgrading a LAN installation**, set the [LAN address and browser
origins](#trusted-lan-access) using your existing port. For a single container,
keep the explicit LAN publish flag and origin when recreating it. If access
was lost after upgrading, apply those settings and recreate the app.

Pulling a new image alone leaves older Compose files and their all-interface
bindings in place. **An installation still holding its data in the PostgreSQL
17 volume `pgdata` must not overwrite its compose file here:** stop before
copying or downloading anything and follow [Moving an existing installation
from PostgreSQL 17](#moving-an-existing-installation-from-postgresql-17)
first; that section keeps the old compose file before the dump. This section
and the commands below assume the PostgreSQL 19 volume `pgdata19`.

**Check the actual PostgreSQL 19 volume binding before replacing anything.**
Carry that exact volume binding and its top-level `volumes:` entry into every
new asset. The live volume may be the permanent replacement from a retry;
never point the new file at a stale, already populated `pgdata19`.

Before the first backup, set `project` to the actual running Compose project
name and `volume` to its actual PostgreSQL data volume name (not the Compose
volume key). Use the PostgreSQL container's `com.docker.compose.project` label
and mounted volume to check both. Take a [backup](#backups) first: run
`bash daily-copy.sh "$project" "$volume"` as described under [Daily copy](#daily-copy)
and keep that fresh copy off-host. Keep the previous release's `docker-compose.release.yml` and the
effective running digest for [Rolling back](#rolling-back). `config` alone
does not identify the image behind a moving reference or a stale override.
These blocks reject shell overrides and show only filtered non-secret configuration.
Use `jq` and do not print the full interpolated configuration.

```bash
set -euo pipefail
umask 077
set -C
if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
: "${project:?set this to the existing Compose project name}"
: "${volume:?set this to the existing PostgreSQL data volume name}"
previous=$(mktemp -d "$HOME/narrare-previous.XXXXXXXX")
compose=(docker compose -p "$project" -f docker-compose.release.yml)
app=$("${compose[@]}" ps -q app)
db=$("${compose[@]}" ps -q postgres)
test -n "$app" && test -n "$db" || exit 1
version=$("${compose[@]}" exec -T postgres sh -ec \
  'exec psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -Atc "SHOW server_version_num"')
[[ "$version" =~ ^19[0-9]{4}$ ]]
image=$(docker inspect --format '{{.Image}}' "$app")
docker image inspect --format '{{join .RepoDigests "\n"}}' "$image" |
  grep -E '^ghcr\.io/jmerifjkriwe/narrare@sha256:[0-9a-f]{64}$' |
  sed -n '1p' > "$previous/previous-image"
docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Name}}{{end}}{{end}}' \
  "$db" > "$previous/pg19-volume"
test "$(cat "$previous/pg19-volume")" = "$volume"
printf '%s\n' "$project" > "$previous/project"
cp docker-compose.release.yml "$previous/docker-compose.previous.yml"
cp .env "$previous/.env.previous"
chmod 600 "$previous/"*
printf 'Private rollback directory: %s\n' "$previous"
```

Download the new release's `docker-compose.release.yml` asset from its GitHub
Release over the old file. Keep your `.env` with its [LAN settings](#trusted-lan-access)
and reapply any [proxy changes](reverse-proxy.md) and the captured volume binding.
In `.env`, remove `NARRE_IMAGE` to use the new release asset's pinned digest
or replace it with that digest. Keep the existing database owner and runtime
credentials. The migration service takes a pre-upgrade dump into the `backups`
volume if there are pending revisions and the database already holds tables;
it upgrades the schema before the app starts. This is separate from the
off-host daily copy.

Set `previous` to the printed directory if using another shell, and
`release_image` to the new release's full digest reference. Confirm the
binding again before `up -d`; both app and migrator must select the intended
digest.

```bash
set -euo pipefail
if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
: "${previous:?set this to the private rollback directory}"
: "${release_image:?set this to the expected release digest reference}"
[[ "$release_image" =~ @sha256:[0-9a-f]{64}$ ]]
project=$(cat "$previous/project")
volume=$(cat "$previous/pg19-volume")
test -n "$volume"
compose=(docker compose -p "$project" -f docker-compose.release.yml)
"${compose[@]}" config --format json 2>/dev/null |
  jq -e --arg image "$release_image" --arg vol "$volume" '
    select(.services.app.image == $image and .services.migrate.image == $image)
    | . as $c
    | select(any(.services.postgres.volumes[]; .target == "/var/lib/postgresql"
        and $c.volumes[.source].name == $vol))
    | {project: .name, app: .services.app.image, migrate: .services.migrate.image,
       postgres: .services.postgres.image, data: $vol}'
"${compose[@]}" pull
"${compose[@]}" up -d
image=$("${compose[@]}" images -q app)
docker image inspect --format '{{join .RepoDigests "\n"}}' "$image"
```

Check that the running app image lists the new digest. If it does not, stop
and inspect the selected asset, project and `.env` before continuing.

A single container is **recreated, not restarted**: `docker restart` keeps the
old image and its environment, so it does not upgrade. Pull, run the migration
command, remove the old container and run the new image with your settings in
a private env file (mode 600), using the new release's digest from its release
notes or compose asset in place of the `sha256:…` placeholder. Keep a protected
[backup](#backups) of these settings. This example publishes only on loopback:

```dotenv
# /srv/narrare/migrate.env — migration-only, mode 600, never passed to the app.
# docker run --env-file takes each line literally: KEY=value, no quotes around
# values, no shell expansion.
NARRE_MIGRATION_DATABASE_URL=<privileged owner async URL for 192.168.1.10>
NARRE_DB_HOST=192.168.1.10
NARRE_DB_NAME=narrare
NARRE_DB_USER=narrare_app
NARRE_DB_PASSWORD=…
NARRE_BACKUP_DIR=/backups
# Existing single-role volume only: NARRE_FORMER_DB_USER=narrare
```

```dotenv
# /srv/narrare/narrare.env — runtime-only app environment, mode 600.
NARRE_DB_HOST=192.168.1.10
NARRE_DB_NAME=narrare
NARRE_DB_USER=narrare_app
NARRE_DB_PASSWORD=…
NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1
NARRE_SECRET_KEY=…
```

```bash
docker pull ghcr.io/jmerifjkriwe/narrare@sha256:…
docker run --rm --env-file /srv/narrare/migrate.env \
  -v /srv/narrare/backups:/backups \
  --entrypoint .venv/bin/python \
  ghcr.io/jmerifjkriwe/narrare@sha256:… -m app.kernel.db.migrate
docker rm -f narrare
docker run -d --name narrare --restart unless-stopped -p 127.0.0.1:8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  --env-file /srv/narrare/narrare.env \
  -v /srv/narrare/backups:/backups \
  -v /srv/narrare/archives:/archives \
  ghcr.io/jmerifjkriwe/narrare@sha256:…
```

Keep your existing database values. An upgrade needs no AI variable: an
instance with no provider starts and says that no model is configured. One
exception needs your hand: an install that still carries `NARRE_LLM_PROVIDER=fake`
or `NARRE_EMBEDDING_PROVIDER=fake` from an earlier release (the Unraid template
used to ship the former as a default) must remove those values — or replace
them with real providers — before the new image starts. The fake answers only
under `NARRE_ALLOW_FAKE=1`, and the API refuses an explicit `fake` without the
switch, naming both variables.

Two things to know:

- **Take your own copy first.** The automatic dump runs only when there are
  pending revisions and the database already holds tables; it is a safety net
  tied to upgrades. Months without migrations mean months without a new
  automatic dump.
- **A failed dump stops the upgrade.** If `pg_dump` cannot write (a wrong
  owner on `/backups`, a full disk), the migration command refuses to migrate
  and says which path failed. That is deliberate: an upgrade without a
  restorable copy is the one thing this application will not do silently.

## Moving an existing installation from PostgreSQL 17

The release runs on PostgreSQL 19 only. This manual move restores the old
database into a separate PostgreSQL 19 volume: normally `pgdata19`. The new
file mounts the old `pgdata` read-only at `/legacy-pgdata` and never deletes it.
Do not declare a new installation or let the app write until the restore is
verified. Stop on any non-zero exit or unexpected output; never start the app
to test a restore.

Before the first backup, set `project` to the actual running Compose project
name and `volume` to its mounted PostgreSQL 17 volume name. Verify them from
the PostgreSQL container's label and mount, just as for [Upgrading](#upgrading).
Run `bash daily-copy.sh "$project" "$volume"` using the live PostgreSQL 17 asset
and keep a protected off-host copy of the old configuration and secret key as
described in [Backups](#backups). Run these
blocks in Bash from the installation directory, without shell tracing. They
reject exported Compose and application settings: a shell override can take
precedence over the saved or edited `.env`. Use `jq` for the filtered Compose
checks; never display the unfiltered configuration or interpolation environment.
Keep your existing project name (including any `-p` used to start the old
stack), published address and ports, and the original named volumes.

### Keep the running configuration

Do this once while the old app and database are running, before stopping
anything or editing `.env`. Set `project` to the actual running project's name
(from Docker's `com.docker.compose.project` container label). The private
directory printed at the end is `recovery` in later blocks; keep it outside
Git. The original files stay untouched. The recorded image reference comes
from the actual running image ID, not from resolving a potentially moved tag.
If there is no matching repository digest, stop and establish the exact
previous release image before proceeding.

```bash
set -euo pipefail
umask 077
set -C
if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
: "${project:?set this to the existing Compose project name}"
recovery=$(mktemp -d "$HOME/narrare-pg17.XXXXXXXX")
cp docker-compose.release.yml "$recovery/docker-compose.release.pg17.yml"
cp .env "$recovery/.env.pg17"
old=(docker compose --project-directory "$PWD" -p "$project" \
  --env-file "$recovery/.env.pg17" -f "$recovery/docker-compose.release.pg17.yml")
app=$("${old[@]}" ps -q app)
db=$("${old[@]}" ps -q postgres)
test -n "$app" && test -n "$db" || exit 1
image=$(docker inspect --format '{{.Image}}' "$app")
docker image inspect --format '{{join .RepoDigests "\n"}}' "$image" |
  grep -E '^ghcr\.io/jmerifjkriwe/narrare@sha256:[0-9a-f]{64}$' |
  sed -n '1p' > "$recovery/previous-image"
docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}' \
  "$db" > "$recovery/legacy-volume"
test -n "$(cat "$recovery/legacy-volume")"
printf '%s\n' "$project" > "$recovery/project"
test "$("${old[@]}" exec -T postgres sh -ec 'cat "$PGDATA/PG_VERSION"')" = 17
"${old[@]}" exec -T postgres sh -ec '
  exec psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -Atc \
    "SELECT current_database(), pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database() AND pg_get_userbyid(datdba)=current_user"
' > "$recovery/source-database-owner"
test -s "$recovery/source-database-owner"
chmod 600 "$recovery/"*
printf 'Recovery directory: %s\n' "$recovery"
```

`source-database-owner` records the effective database and its owner (separated
by `|`); it contains no credentials. Check those names against the installation
you mean to move. Preserve this directory through retries. If you have kept an
encrypted copy of the installation settings off-host, include these references
with it.

### Stop the app and dump PostgreSQL 17

Assign `recovery` to the verified directory above and `backup_mount` to the
mounted off-host filesystem (for example `/mnt/narrare-backup`). Stop all other
writers too. The block keeps the old server available for the dump and creates
new private local and off-host directories on each attempt. A hidden directory
on the mount holds the in-progress copy; only a non-empty, listed and compared
copy is published. Do not use any incomplete directory from a failed attempt.

```bash
set -euo pipefail
umask 077
set -C
if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
: "${recovery:?set this to the verified recovery directory}"
: "${backup_mount:?set this to the mounted off-host backup filesystem}"
mountpoint -q -- "$backup_mount"
attempt=$(mktemp -d "$recovery/attempt.XXXXXXXX")
remote=$(mktemp -d "$backup_mount/.narrare-pg17.XXXXXXXX")
project=$(cat "$recovery/project")
old=(docker compose --project-directory "$PWD" -p "$project" \
  --env-file "$recovery/.env.pg17" -f "$recovery/docker-compose.release.pg17.yml")
db=$("${old[@]}" ps -q postgres)
test -n "$db"
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}' \
  "$db")" = "$(cat "$recovery/legacy-volume")"
source_psql() {
  "${old[@]}" exec -T postgres sh -ec \
    'exec psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -At "$@"' sh "$@"
}
version=$(source_psql -c 'SHOW server_version_num')
[[ "$version" =~ ^17[0-9]{4}$ ]]
identity_sql='SELECT current_database(), pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database() AND pg_get_userbyid(datdba)=current_user'
test "$(source_psql -c "$identity_sql")" = "$(cat "$recovery/source-database-owner")"
"${old[@]}" stop app
source_psql -c "SELECT (SELECT count(*) FROM novels), (SELECT count(*) FROM chapters), (SELECT count(*) FROM scenes)" > "$attempt/pg17.counts"
test "$(source_psql -c 'SHOW standard_conforming_strings')" = on
"${old[@]}" exec -T postgres sh -ec \
  'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner' > "$attempt/narrare.dump"
test -s "$attempt/narrare.dump"
"${old[@]}" exec -T postgres pg_restore --list < "$attempt/narrare.dump" > /dev/null
test -s "$attempt/pg17.counts"
cp "$attempt/narrare.dump" "$attempt/pg17.counts" "$remote/"
cmp "$attempt/narrare.dump" "$remote/narrare.dump"
cmp "$attempt/pg17.counts" "$remote/pg17.counts"
mountpoint -q -- "$backup_mount"
name=${remote##*/}
mv -T --no-clobber -- "$remote" "$backup_mount/${name#.}"
test ! -e "$remote"
"${old[@]}" down
printf 'Verified local attempt: %s\n' "$attempt"
```

`down` keeps all volumes. If any check failed earlier, stop and fix it. The
original PostgreSQL 17 data is untouched. Keep the printed `attempt` path for
the restore; if you use different shells, set the path again in each one. The
archive includes manuscript text and encrypted provider keys; protect both
copies as carefully as the original database.

### Configure the new release

Only after the protected dump exists, download the new release asset over
`docker-compose.release.yml`. Edit the live `.env` (mode 600), never the saved
`.env.pg17`. Keep the original `NARRE_SECRET_KEY`, the recorded database name
in `NARRE_DB_NAME`, `NARRE_PORT`, the bind address, LAN/proxy settings and the
existing project and volume bindings for backups, models, archives and legacy
data. Do not set `NARRE_NEW_INSTALLATION`. Set `NARRE_IMAGE` to the new release
digest from the release notes or remove the override to use that digest from
the new asset.

- **Single-role source (including v0.10.2).** Its example required only `NARRE_SECRET_KEY`.
  The bundled server owner and app both used `NARRE_DB_USER` and
  `NARRE_DB_PASSWORD`; both default to `narrare`. Keep the old owner name and
  recorded database name. Use that name for `POSTGRES_USER`, but generate a
  new strong password for the fresh PostgreSQL 19 owner's `POSTGRES_PASSWORD`.
  Use the same owner and database at `postgres:5432`, and percent-encode
  that new password in `NARRE_MIGRATION_DATABASE_URL`. The old password belongs
  only in the protected PostgreSQL 17 recovery settings.
  Set `NARRE_DB_USER` to a different role, such as `narrare_app`, and
  `NARRE_DB_PASSWORD` to a new runtime password. The new migration provisions
  that login; the old owner is not retired.
- **Already split source.** Keep the recorded `POSTGRES_USER` and database
  name. Generate a new strong `POSTGRES_PASSWORD` and put it, percent-encoded,
  in the matching `NARRE_MIGRATION_DATABASE_URL`. Keep `NARRE_DB_USER` and `NARRE_DB_PASSWORD`
  as the distinct runtime login. Verify that the runtime and owner are
  different. Only keep `NARRE_FORMER_DB_USER` if the installation still needs
  that explicitly configured reassignment.

In the next blocks, set `release_image` to the expected full app image
reference (including the release digest) and `volume19` to the actual
PostgreSQL 19 volume name (normally the project name followed by `_pgdata19`).
Neither variable overrides Compose. The checks reject a mismatch before
starting the target service or the app.

### Restore into an empty PostgreSQL 19 database

The restore omits ACLs and historical ownership: the migration command will
provision the runtime role and reapply grants after the restore. A failure
rolls back the transaction. If the empty check is nonzero, stop: never restore
over a non-empty database and never delete a populated volume. For a retry,
bind a fresh empty named PostgreSQL 19 volume and carry that exact binding into
all future release assets.

```bash
set -euo pipefail
if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
: "${recovery:?set this to the verified recovery directory}"
: "${attempt:?set this to the verified local attempt}"
: "${release_image:?set this to the expected release digest reference}"
: "${volume19:?set this to the resolved PostgreSQL 19 volume name}"
[[ "$release_image" =~ @sha256:[0-9a-f]{64}$ ]]
project=$(cat "$recovery/project")
legacy=$(cat "$recovery/legacy-volume")
test "$volume19" != "$legacy"
test -s "$attempt/narrare.dump"
new=(docker compose -p "$project" -f docker-compose.release.yml)
"${new[@]}" config --format json 2>/dev/null |
  jq -e --arg image "$release_image" --arg vol "$volume19" --arg legacy "$legacy" '
    select(.services.app.image == $image and .services.migrate.image == $image)
    | . as $c
    | select(any(.services.postgres.volumes[]; .target == "/var/lib/postgresql"
        and $c.volumes[.source].name == $vol))
    | select(any(.services.migrate.volumes[]; .target == "/legacy-pgdata"
        and .read_only == true and $c.volumes[.source].name == $legacy))
    | {project: .name, app: .services.app.image, migrate: .services.migrate.image,
       postgres: .services.postgres.image, data: $vol, legacy: $legacy}'
"${new[@]}" up -d --wait postgres
target_psql() {
  "${new[@]}" exec -T postgres sh -ec \
    'exec psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -At "$@"' sh "$@"
}
version=$(target_psql -c 'SHOW server_version_num')
[[ "$version" =~ ^19[0-9]{4}$ ]]
identity_sql='SELECT current_database(), pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database() AND pg_get_userbyid(datdba)=current_user'
test "$(target_psql -c "$identity_sql")" = "$(cat "$recovery/source-database-owner")"
test "$(target_psql -c "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema')")" = 0
"${new[@]}" exec -T postgres sh -ec \
  'exec pg_restore --exit-on-error --single-transaction --no-owner --no-acl -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < "$attempt/narrare.dump"
```

### Verify the restore

Compare the counts taken before the dump, and prove that there are no queued or
running jobs. Also spot-check titles and scene prose; if you expect stored
provider keys, verify their offline decryption as [Restoring](#restoring)
describes. Do not start the app if a check fails: a queued or running job can
start provider access. Return to the old stack to resolve jobs, then repeat
with a new dump in a new private attempt and a new empty PostgreSQL 19 volume.

```bash
set -euo pipefail
umask 077
set -C
if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
: "${recovery:?set this to the verified recovery directory}"
: "${attempt:?set this to the verified local attempt}"
project=$(cat "$recovery/project")
new=(docker compose -p "$project" -f docker-compose.release.yml)
target_psql() {
  "${new[@]}" exec -T postgres sh -ec \
    'exec psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -At "$@"' sh "$@"
}
verify=$(mktemp -d "$attempt/verify.XXXXXXXX")
target_psql -c "SELECT (SELECT count(*) FROM novels), (SELECT count(*) FROM chapters), (SELECT count(*) FROM scenes)" > "$verify/pg19.counts"
diff -u "$attempt/pg17.counts" "$verify/pg19.counts"
test "$(target_psql -c "SELECT count(*) FROM jobs WHERE status IN ('queued','running')")" = 0
```

### Return before the PostgreSQL 19 app starts

This is a pre-start return only. Keep both data volumes. If the new asset
has been installed, resolve its configuration and take down only this project;
the block then restores the original files from the protected recovery
directory. The explicit `NARRE_IMAGE` recovers the actual running old digest
even if the original asset used a moving default. Before any later startup of
the old stack, keep using that explicit digest or pin it in the restored live
`.env`; leave the recovery copy unchanged.

```bash
set -euo pipefail
umask 077
set -C
if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
: "${recovery:?set this to the verified recovery directory}"
project=$(cat "$recovery/project")
legacy=$(cat "$recovery/legacy-volume")
old_image=$(cat "$recovery/previous-image")
[[ "$old_image" =~ @sha256:[0-9a-f]{64}$ ]]
docker compose -p "$project" -f docker-compose.release.yml down
restore=$(mktemp -d .pg17-return.XXXXXXXX)
cp "$recovery/docker-compose.release.pg17.yml" "$restore/docker-compose.release.yml"
cp "$recovery/.env.pg17" "$restore/.env"
chmod 600 "$restore/.env"
mv "$restore/docker-compose.release.yml" docker-compose.release.yml
mv "$restore/.env" .env
rmdir "$restore"
(
  export NARRE_IMAGE="$old_image"
  old=(docker compose -p "$project" -f docker-compose.release.yml)
  "${old[@]}" config --format json 2>/dev/null |
    jq -e --arg image "$old_image" --arg vol "$legacy" '
      select(.services.app.image == $image
          and ((.services.migrate.image // $image) == $image))
      | . as $c
      | select(any(.services.postgres.volumes[]; .target == "/var/lib/postgresql/data"
          and $c.volumes[.source].name == $vol))
      | {project: .name, app: .services.app.image, migrate: .services.migrate.image,
         postgres: .services.postgres.image, data: $vol}'
  "${old[@]}" pull app
  "${old[@]}" up -d --pull never
)
```

After starting the PostgreSQL 19 app, the worker can write immediately. There
is no automatic data reconciliation from 19 back to 17. From then on back up
and restore on 19 only; never start the old stack as a rollback. Use [Rolling
back](#rolling-back) only for compatible PostgreSQL 19 releases.

### Start the PostgreSQL 19 stack

Keep the old stack stopped while the 19 stack runs. Only after all restore
checks pass, confirm that the same volume and images are selected. If using a
replacement volume, keep that same volume binding in every later release
asset. `migrate` accepts the populated database beside the read-only legacy
volume, advances the schema and provisions the runtime role before the app
starts. Verify the running digest in this same project and open the app.

```bash
set -euo pipefail
if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
: "${recovery:?set this to the verified recovery directory}"
: "${release_image:?set this to the expected release digest reference}"
: "${volume19:?set this to the resolved PostgreSQL 19 volume name}"
: "${attempt:?set this to the verified local attempt}"
[[ "$release_image" =~ @sha256:[0-9a-f]{64}$ ]]
project=$(cat "$recovery/project")
legacy=$(cat "$recovery/legacy-volume")
test "$volume19" != "$legacy"
new=(docker compose -p "$project" -f docker-compose.release.yml)
"${new[@]}" config --format json 2>/dev/null |
  jq -e --arg image "$release_image" --arg vol "$volume19" --arg legacy "$legacy" '
    select(.services.app.image == $image and .services.migrate.image == $image)
    | . as $c
    | select(any(.services.postgres.volumes[]; .target == "/var/lib/postgresql"
        and $c.volumes[.source].name == $vol))
    | select(any(.services.migrate.volumes[]; .target == "/legacy-pgdata"
        and .read_only == true and $c.volumes[.source].name == $legacy))
    | {project: .name, app: .services.app.image, migrate: .services.migrate.image,
       postgres: .services.postgres.image, data: $vol, legacy: $legacy}'
target_psql() {
  "${new[@]}" exec -T postgres sh -ec \
    'exec psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -At "$@"' sh "$@"
}
version=$(target_psql -c 'SHOW server_version_num')
[[ "$version" =~ ^19[0-9]{4}$ ]]
counts=$(target_psql -c "SELECT (SELECT count(*) FROM novels), (SELECT count(*) FROM chapters), (SELECT count(*) FROM scenes)")
test -n "$counts"
test "$counts" = "$(cat "$attempt/pg17.counts")"
test "$(target_psql -c "SELECT count(*) FROM jobs WHERE status IN ('queued','running')")" = 0
"${new[@]}" up -d
"${new[@]}" ps
image=$("${new[@]}" images -q app)
docker image inspect --format '{{join .RepoDigests "\n"}}' "$image" |
  grep -Fx -- "$release_image"
```

Take a new [daily copy](#daily-copy) of the PostgreSQL 19 data with
`bash daily-copy.sh "$project" "$volume19"`; use the recorded project's name
and the verified PostgreSQL 19 volume, not the legacy volume.

Keep the old volume, recovery files and dump until a backup of the PostgreSQL
19 database has been restored successfully on a PostgreSQL 19 server in an
independent restore check. Only then is removal your deliberate decision. If
you choose to remove it, read `project` and `legacy` from the saved `project`
and `legacy-volume` files and confirm the latter is the old volume, not the
live volume. After confirming that `migrate` has exited successfully, remove
that stopped one-shot container with `docker compose -p "$project" -f
docker-compose.release.yml rm migrate` (no `-v`); it still references the
legacy mount. Then, only if you intend deletion, run `docker volume rm "$legacy"`.
Compose can recreate an empty legacy volume on a later start; this will not
restore the old data. A manuscript export does not carry IDs, history,
settings, keys or jobs.

For later release upgrades, follow [Upgrading](#upgrading).

## Database roles, rotation and rollback

The app connects with the unprivileged runtime role (`NARRE_DB_USER`,
`narrare_app` by default); schema setup, role provisioning and migrations run
only through `python -m app.kernel.db.migrate` with
`NARRE_MIGRATION_DATABASE_URL`, which the app never reads. The runtime role
gets CONNECT, schema USAGE, SELECT/INSERT/UPDATE/DELETE on application tables,
read-only SELECT on `alembic_version`, sequence usage and function EXECUTE —
no CREATE on database or schema, no CREATE EXTENSION, no
CREATEDB/CREATEROLE/SUPERUSER. An existing runtime role that is a member of
any administrative role — regardless of the membership's `INHERIT`, `SET`
or `ADMIN` options, including an ADMIN-only membership (`INHERIT FALSE,
SET FALSE`) that can grant itself `SET ROLE` — is refused by the migration
command and by the startup check; revoke that membership or use a dedicated
login.

**Rotate the runtime password.** Put the new value in `NARRE_DB_PASSWORD`
(`.env`, or both `migrate.env` and `narrare.env` for a single container), run
the migration command again so it updates the role, then recreate the app
container so it reads the new value:

```bash
# compose installation, after editing .env:
docker compose -f docker-compose.release.yml run --rm migrate
docker compose -f docker-compose.release.yml up -d app
```

The command is idempotent: it changes only the role's password and grants and
does not touch the schema or prose. The old password stops working immediately.
**Rollback** is the same step with the previous password: put it back in
`NARRE_DB_PASSWORD`, run the migration command again, and recreate the app.
Keep the old value until the new one is verified.

**Retire a former single role** only after the app is ready and serving
(prose reads and writes work). The command proves the runtime connection and
schema head before setting the former role to `NOLOGIN`. It applies when the
former role is distinct from the privileged migration role — your own database
or the single container below. The compose installation's former single role
is the bundled server's owner and its privileged migration role, so it is
never retired: `retire` refuses it and there is no compose retire step.

For a single container run the command with the migration-only env file, which
carries both the privileged URL and the runtime connection for its probe:

```bash
docker run --rm --env-file /srv/narrare/migrate.env \
  --entrypoint .venv/bin/python \
  ghcr.io/jmerifjkriwe/narrare@sha256:… -m app.kernel.db.migrate retire --former narrare
```

If the probe fails (wrong runtime credentials or a schema behind head), the
former role is left unchanged. **Rollback** is the documented one-liner, run
with the privileged connection while keeping the former role's retained
password:

```sql
ALTER ROLE narrare LOGIN PASSWORD '<retained former password>';
```

Retiring is refused when the named role is the active runtime role or the
privileged migration role.

## Rolling back

Rollback is only for compatible PostgreSQL 19 releases. Once the PostgreSQL 19
app has had write access, restore or recover data on PostgreSQL 19; never start
the PostgreSQL 17 compose file as a generic rollback. The commands below use
the previous release's `docker-compose.release.yml` asset saved as
`docker-compose.previous.yml` with its actual running `@sha256:` digest during
[Upgrading](#upgrading). For a single container, use the same compatible
PostgreSQL 19 database and the previous release's
`ghcr.io/jmerifjkriwe/narrare@sha256:…` reference.

If the upgrade did not migrate the schema and the previous release supports
the existing database, use that database. No pending revisions alone is not a
compatibility check across server majors or releases.

If the upgrade migrated the schema, use the pre-upgrade dump in `/backups` or
a [daily copy](#daily-copy) from before the upgrade. Follow [Restoring](#restoring)
using the project and PostgreSQL 19 volume recorded in the rollback directory.
Keep the app stopped and stop after the confirmed database rename. For rollback,
skip the normal restore startup: those commands use the live asset, which may
still select the newer release. Only the checked previous-release block below
may migrate and start the restored database. Keep the newer asset and its digest
if you want to move forward again.

Set `previous` to the private rollback directory captured during the upgrade.
Check that the protected old settings with your still-valid credentials,
secret key, published ports and other bindings match the intended installation.
The block explicitly overrides a potentially newer `NARRE_IMAGE` in that saved
file with the recorded previous digest. Confirm the live PG19 volume and both
images before startup.

```bash
(
  set -euo pipefail
  if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
  : "${previous:?set this to the private rollback directory}"
  project=$(cat "$previous/project")
  volume=$(cat "$previous/pg19-volume")
  image=$(cat "$previous/previous-image")
  test -n "$project" && test -n "$volume" || exit 1
  [[ "$image" =~ @sha256:[0-9a-f]{64}$ ]]
  export NARRE_IMAGE="$image"
  compose=(docker compose --project-directory "$PWD" -p "$project" \
    --env-file "$previous/.env.previous" -f "$previous/docker-compose.previous.yml")
  "${compose[@]}" config --format json 2>/dev/null |
    jq -e --arg image "$image" --arg vol "$volume" --arg project "$project" '
      select(.name == $project and .services.app.image == $image
          and .services.migrate.image == $image)
      | . as $c
      | select(any(.services.postgres.volumes[]; .target == "/var/lib/postgresql"
          and $c.volumes[.source].name == $vol))
      | {project: .name, app: .services.app.image, migrate: .services.migrate.image,
         postgres: .services.postgres.image, data: $vol}'
  container=$("${compose[@]}" ps -q postgres)
  test -n "$container"
  test "$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}} {{.Name}}{{end}}{{end}}' \
    "$container")" = "$project $volume"
  version=$("${compose[@]}" exec -T postgres sh -ec \
    'exec psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -Atc "SHOW server_version_num"')
  [[ "$version" =~ ^19[0-9]{4}$ ]]
  "${compose[@]}" pull app migrate
  "${compose[@]}" stop app
  "${compose[@]}" run --rm --no-deps migrate
  "${compose[@]}" up -d --no-deps app
  app_image=$("${compose[@]}" images -q app)
  docker image inspect --format '{{join .RepoDigests "\n"}}' "$app_image" |
    grep -Fx -- "$image"
)
```

Keep using the previous asset and digest while rolled back. Before returning
to your ordinary Compose commands, deliberately choose which asset and digest
the live configuration should use; do not silently reuse the newer override.

## Backups

If the host and all its volumes disappear, only your off-host copies
survive. The live PostgreSQL 19 volume alone is not a backup.
This includes a permanent replacement volume used after a retry. Keep these separately:

- A daily logical dump of the database. Writes since its snapshot are
  missing after a total loss. Take more frequent dumps if a day is too much.
- An encrypted copy of `docker-compose.release.yml`, your settings, image
  digest and any overrides. Protect `.env` and single-container env files
  like passwords: they may contain database and provider credentials.
  Omit secrets from the configuration archive and record how to restore
  them. Restrict live env files to the owner (mode 600).
- The original Fernet key (`NARRE_SECRET_KEY`) in a password manager
  independent of the host and dump storage. A new key cannot decrypt
  stored provider keys. Native keychain entries never enter the dump;
  on a new host [re-enter those provider keys](troubleshooting.md#the-secret-key-is-missing-changed-or-lost)
  in **Settings → AI rules**.

### Retention, deletion, and the limits of backups

Narrare's AI usage accounting stores only anonymous usage data for AI calls:
daily totals per user, UTC day, task, provider kind and model (calls, errors,
known token and cost sums, and counts of unknown or unpriced calls); a per-run
usage snapshot on each analysis run; and one safe failure code with its time
on a model profile. For those AI calls it stores no prompts, answers, error
sentences or per-call logs. Saved conversations, proposals, scene versions and
other generated book content are not usage accounting: they stay as book or
session content until you delete them or their book/session.

- **Retention.** Daily usage totals stay until the user or the whole
  installation is deleted. An opaque attempt ledger (attempt id, owning
  user and booking time, with no task, model, status or cost) keeps its
  rows for 30 days; rows older than 30 days are pruned on the next booking by
  that user, so an idle instance or a user who does not book keeps them until
  then. Each run's usage snapshot stays with the book until that book is
  deleted. A profile's failure mark stays until a newer call replaces it, it
  is cleared, or the profile is deleted.
- **Book deletion.** Deleting a book removes its content, its AI runs
  (including their usage snapshots) and its job rows in one database
  transaction. Book deletion does not reduce the anonymous daily totals, and
  other books are untouched. An upgrade scrubs legacy failed book-related AI
  job error text so rejected model-answer excerpts are not retained.
- **Outside the app's reach.** Narrare cannot reach copies made before a
  deletion: the automatic pre-upgrade dumps in `/backups`, the daily dumps and
  off-host copies or snapshots described below, and server stdout/stderr logs
  captured by Docker, journald or the operator. Narrare writes no log files and
  rotates no logs; their retention is the container runtime's or operator's.
  Restoring an old dump brings deleted data back. An upgrade aggregates the
  legacy per-call rows into the anonymous daily totals, deletes them and scrubs
  legacy failed book-related AI job error text, but a pre-upgrade dump still
  holds the old per-call rows and job error text until it is rotated. Cloud
  model providers keep what they receive under their own terms. If a future
  release adds reset-undo for book AI data, it will follow the same deletion
  rule and remove those rows with the book in the same transaction.

### Daily copy

This Linux example uses the local socket inside the running PostgreSQL
container, reading its `POSTGRES_USER` and `POSTGRES_DB`. It works with the
live PostgreSQL 17 or 19 asset in the installation directory. Save it as
`daily-copy.sh` and schedule `bash daily-copy.sh "$project" "$volume"` daily
from that directory, passing the actual project and mounted data volume as
explicit arguments in the scheduled job. For a final lossless copy, stop all
other writers and add `--stop-app`; the script checks the binding before
stopping the app, then leaves it stopped.
Create a private `/srv/narrare/daily` directory first and mount a protected
off-host share at `/mnt/narrare-backup`. Check that it is the intended
share and monitor the job's exit status and free space.

```bash
#!/usr/bin/env bash
set -euo pipefail
umask 077
if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
project=${1:?supply the existing Compose project name}
volume=${2:?supply the mounted PostgreSQL data volume name}
case "${3:-}" in ''|--stop-app) ;; *) exit 2 ;; esac
medium=/mnt/narrare-backup
mountpoint -q "$medium"
compose=(docker compose -p "$project" -f docker-compose.release.yml)
container=$("${compose[@]}" ps -q postgres)
test -n "$container"
test "$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}{{range .Mounts}}{{if or (eq .Destination "/var/lib/postgresql/data") (eq .Destination "/var/lib/postgresql")}} {{.Name}}{{end}}{{end}}' \
  "$container")" = "$project $volume"
if [[ ${3:-} == --stop-app ]]; then "${compose[@]}" stop app; fi
stamp=$(date -u +%Y%m%dT%H%M%SZ)
localdir=$(mktemp -d /srv/narrare/daily/"$stamp".XXXXXXXX)
remote=$(mktemp -d "$medium/$stamp".XXXXXXXX)
"${compose[@]}" exec -T postgres \
  sh -c 'exec pg_dump --format=custom --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  > "$localdir/book.dump"
cp "$localdir/book.dump" "$remote/book.partial"
cmp "$localdir/book.dump" "$remote/book.partial"
mv "$remote/book.partial" "$remote/book.dump"
echo "$remote/book.dump"
```

The directory records the UTC **start** of the dump. Use only the published
file on the share. A failed dump can leave an incomplete local file;
fix the error and rerun. Rotate only after a successful copy
and byte comparison. Keep the last restore-tested copy separately, protected
from deletion by the backup job. Periodically run [Restoring](#restoring)
on an isolated server and decline promotion. Record the archive and result;
retire older copies manually only once a newer copy passes that drill.
`pg_restore --list` checks the table of contents; truncated data can pass.

## Restoring

Use a trusted archive and an **empty, separate database**. The script below
works with the daily PostgreSQL 19 archive and the release PostgreSQL 19
server and clients. It reads the exact host file you pass, including a
copy on the mounted share. The automatic pre-upgrade archives live
separately in the app's `/backups` mount. For those, extract the chosen
file to protected storage and check client and schema compatibility first
(see below).

Archives of the PostgreSQL 17 tools load into 19 when they were taken with
`standard_conforming_strings = on`; a dump taken with the setting off does not
load properly, and PostgreSQL 19 forces the setting on. Archives of the image's
18 client also load into 19. Loading 19 archives into older servers is neither
supported nor guaranteed: PostgreSQL does not guarantee loading a dump into an
older major version.

1. On a replacement host, restore the Compose file and rebuild its protected
   `.env` **before any Compose command**. Restore the original key, credentials,
   port, bind address and origins. Pin `NARRE_IMAGE` to the original release
   digest. Use a clean shell without overriding environment variables.
   The script brings up only Postgres, which creates the default empty
   `narrare` on a new volume. Supply the intended Compose project and the
   actual PostgreSQL 19 data volume name. On an existing host, take both from
   the running container's project label and data mount, and confirm the
   database name. On a replacement host, use the recovered project's name
   and expected volume. Stop if either check fails.
2. Stop write access from all other clients and prevent reconnects. The
   script stops the app before creating a unique target. For a lossless
   move, run the daily script as `bash daily-copy.sh "$project" "$volume" --stop-app`
   to check the binding, stop the app and take a fresh dump with writes stopped.
3. In the installation directory prepare a private `recovery.env` (mode
   600) with just `NARRE_SECRET_KEY` and its original value on one
   `NAME=value` line. `docker run --env-file` takes literal values; use no
   quotes or Compose interpolation. Have the pinned image available locally.
   Save this as `restore.sh` and run it in a private terminal, for example
   `bash restore.sh /mnt/narrare-backup/20261219T120000Z.ABCD1234/book.dump "$image" "$project" "$volume"`
   with `image` set to the full `repository@sha256:…` reference. The SQL displays private writing.
   The restore uses `--no-acl`: a dump from the split-role release contains
   grants to the runtime role, which does not exist yet on a fresh replacement
   server, so restoring the ACLs would abort the transaction. After promotion
   the migration command provisions that role and reapplies the exact
   runtime grants and default privileges before the app starts.

```bash
#!/usr/bin/env bash
set -euo pipefail
archive=${1:?supply the absolute archive path}
image=${2:?supply the pinned Narrare image}
project=${3:?supply the Compose project name}
volume=${4:?supply the expected PostgreSQL 19 data volume name}
if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
test -s "$archive"
dc() { docker compose -p "$project" -f docker-compose.release.yml "$@"; }
db() { dc exec -T postgres "$@"; }
check_binding() {
  local container
  container=$(dc ps -q postgres)
  test -n "$container"
  test "$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}} {{.Name}}{{end}}{{end}}' \
    "$container")" = "$project $volume"
}
dc config --format json 2>/dev/null |
  jq -e --arg project "$project" --arg vol "$volume" '
    select(.name == $project)
    | . as $c
    | select(any(.services.postgres.volumes[]; .target == "/var/lib/postgresql"
        and $c.volumes[.source].name == $vol))
    | {project: .name, data: $vol}'
dc up -d --wait --no-recreate postgres
check_binding
dc stop app
id=$(cat /proc/sys/kernel/random/uuid)
target=restore_${id//-/}
old=previous_${id//-/}
echo "Archive: $archive   Target: $target   Previous: $old"
db createdb -U narrare -T template0 "$target" </dev/null
db pg_restore --exit-on-error --single-transaction --no-owner --no-acl \
  -U narrare -d "$target" < "$archive"

query() {
  db psql -X -v ON_ERROR_STOP=1 -U narrare -d "$target" -qAt \
    -c "BEGIN READ ONLY; $1; COMMIT" </dev/null
}
query 'SELECT n.title, c.title, s.body FROM novels n
       LEFT JOIN chapters c ON c.novel_id=n.id
       LEFT JOIN scenes s ON s.chapter_id=c.id
       ORDER BY n.id, c.position, s.position'
pending=$(query "SELECT count(*) FROM jobs WHERE status IN ('queued','running')")
if [[ $pending != 0 ]]; then echo "Review pending jobs"; exit 1; fi

query "SELECT api_key FROM llm_providers WHERE api_key <> ''
       UNION ALL SELECT api_key FROM embedding_profiles WHERE api_key <> ''" |
  docker run --rm -i --pull never --network none --env-file recovery.env \
    --entrypoint /app/.venv/bin/python "$image" -c '
import os, sys
from cryptography.fernet import Fernet
try:
    box = Fernet(os.environ["NARRE_SECRET_KEY"].encode())
    found = False
    for line in sys.stdin.buffer:
        box.decrypt(line.strip()).decode()
        found = True
except Exception:
    sys.exit("Decryption failed")
print("Decryption passed" if found else "No ciphertext to test")
'
echo "Check freshness, text and key status. Type promote to switch:"
read -r answer
[[ $answer == promote ]] || exit 1
check_binding
db psql -X -v ON_ERROR_STOP=1 -U narrare -d postgres \
  -c "ALTER DATABASE narrare RENAME TO $old; ALTER DATABASE $target RENAME TO narrare;"
```

**Before typing `promote`**, check the dump's freshness against your
last edits, the book and chapter titles and the actual scene prose.
Check for successful decryption of the restored provider keys. The offline
interpreter starts no app and contacts no provider. Empty key fields can
mean keychain storage or a profile without a key. Accept “No ciphertext
to test” only if you expected no encrypted keys. Recover native keys
separately. Remove the temporary key file securely after use.

A non-zero exit stops the script. Creation must succeed before restore;
a restore error rolls back the transaction. Queued or running jobs block
promotion: startup can retry them and send text to a provider. Review
them offline with your database administrator. Use a snapshot from after
approved work finished, or keep the app stopped until a safe recovery is
agreed. Never start the app to test a restore. On any mismatch
decline promotion. Keep the previous connection and old database
authoritative. If writes resume there, take a fresh dump and repeat into
another empty database before switching.

Both renames run in one transaction. If the connection breaks during the
switch, check the printed names in `pg_database` before doing anything
else. After confirmed success, keep the previous database. **For a schema
rollback, stop here for rollback: leave the app stopped.** Skip the ordinary
startup below and return to [Rolling back](#rolling-back). Use only its checked
previous PostgreSQL 19 configuration to run migration and start the app.

The script uses the sample owner and database name `narrare`; substitute
your `POSTGRES_USER` and `NARRE_DB_NAME` in the script before running it. On a
confirmed pre-switch failure you can restart the unchanged app on the original
database in the same project; on a fresh host leave it stopped. Never switch
back blindly after new writes: take a fresh dump of the database now in use
and reconcile changes first.

### Start after an ordinary restore

Only for an ordinary restore, confirm that you are using the intended live
asset and digest. Migration brings the restored database to this image's head,
provisions the runtime role and reapplies grants, including default privileges.
Use the same `project` and `volume` as for promotion, and the intended full
release digest as `image`. Keep the app stopped if the checks or migration fail.

```bash
set -euo pipefail
if compgen -e | grep -E '^(NARRE_|POSTGRES_|COMPOSE_)' >&2; then exit 1; fi
: "${project:?set this to the project used for promotion}"
: "${volume:?set this to the volume used for promotion}"
: "${image:?set this to the intended release digest reference}"
[[ "$image" =~ @sha256:[0-9a-f]{64}$ ]]
compose=(docker compose -p "$project" -f docker-compose.release.yml)
"${compose[@]}" config --format json 2>/dev/null |
  jq -e --arg project "$project" --arg vol "$volume" --arg image "$image" '
    select(.name == $project and .services.app.image == $image
        and .services.migrate.image == $image)
    | . as $c
    | select(any(.services.postgres.volumes[]; .target == "/var/lib/postgresql"
        and $c.volumes[.source].name == $vol))
    | {project: .name, data: $vol, app: .services.app.image, migrate: .services.migrate.image}'
container=$("${compose[@]}" ps -q postgres)
test -n "$container"
test "$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}} {{.Name}}{{end}}{{end}}' \
  "$container")" = "$project $volume"
"${compose[@]}" run --rm --no-deps migrate
"${compose[@]}" up -d --no-deps app
running=$("${compose[@]}" images -q app)
docker image inspect --format '{{join .RepoDigests "\n"}}' "$running" |
  grep -Fx -- "$image"
```

## Moving your own server to PostgreSQL 19

The release starts on PostgreSQL 19 exactly and refuses other servers by name.
Move your own server while the previous release still runs: stop writes, take
the dump with `standard_conforming_strings = on` or with the 19 tools, restore
into an empty database on the new PostgreSQL 19 server, compare, then point the
app at it and start the new image. The source server can be older than 19;
this release runs on 19 only.

Where the restoring role owns the extensions or is a superuser, the documented
`pg_restore --exit-on-error --single-transaction --no-owner` applies (the
restore script above adds `--no-acl` so the split-role grants are reapplied by
the migration command). On a prepared server where extensions are created by
the platform and the restoring role is not their owner and not a superuser, the
documented restore fails at the three `COMMENT ON EXTENSION` entries
(`pg_trgm`, `unaccent`, `vector`) — measured as `app` for 17→19; the same
failure on 17→17 or 19→19 is expected by the same rule, not measured. Follow
[Platform-owned extensions](#platform-owned-extensions) below: inspect
`pg_restore --list`; require exactly those three `COMMENT - EXTENSION` entries
and no other `COMMENT -` entry or unexpected object; remove only those three
lines from the full list and retain every other verified entry (291→288), then
pass the resulting TOC to `pg_restore -L`; the same abort-on-unexpected
precondition applies before either variant — never delete comments wholesale.
The raw documented restore as `app` is not advertised as working on such a
prepared server; a restore by the extension owner or a dump taken with comments
omitted on the dump side is untested. Compare content, owners/ACL and actual
privileges, then point the app at it and start the new image.

For a single container, use the same scripts with these substitutions.
If the platform owns the extensions, first read
[Platform-owned extensions](#platform-owned-extensions) below: the database
creation, ownership requirements and restore command differ.

- Resolve the **effective** connection first: `NARRE_DATABASE_URL` overrides
  the individual settings. Use a clean client shell with `PGHOST`, `PGPORT`,
  `PGUSER`, `PGSSLMODE` and any required CA or client certificates matching
  that connection. Use a protected `PGPASSFILE` (mode 600) covering the
  source, maintenance and scratch databases. Keep passwords out of URLs
  and arguments. Confirm the server identity and database before proceeding.
- Run the tools on that client. Remove the Compose prefix from `pg_dump`,
  replace both shell functions with `db() { "$@"; }` and omit `dc up`.
  Stop all other writers and prevent reconnects, including from the old
  host. For an existing app replace `dc stop app` with `docker stop narrare`;
  abort on failure. On a replacement app host with no container, omit
  that step only after confirming the old app cannot reconnect.
- Keep `--no-acl` on the restore here too: the missing runtime role on a
  replacement server would otherwise abort the grant statements. After
  verified promotion run `python -m app.kernel.db.migrate` with the
  privileged migration connection (the single-container
  `migrate.env`) before starting the app, so the runtime role and its exact
  grants exist on the restored server.
- Choose a maintenance database on the same server, distinct from both
  databases being renamed. If the app uses `postgres`, have the DBA provide
  another database, say `maintenance`. Ensure `CONNECT` and `PGPASSFILE`
  coverage for it. Add the option as in `createdb --maintenance-db=maintenance`
  for scratch creation and change the final `psql` from `-d postgres` to
  `-d maintenance`. A session cannot rename its current database.
- Substitute your role for every `-U narrare` and your app database for
  `-d narrare` and both literal `narrare` names in the rename statement.
  Use simple lowercase identifiers that are not reserved words. The role
  on a self-managed server needs read access, database ownership, `CREATEDB` and permission to
  create the required extensions.
- On a replacement database server, check `pg_database` from maintenance.
  Only if the original name is confirmed absent, create an empty database
  for the first rename. Insert this before scratch creation, for example
  `createdb --maintenance-db=maintenance -U narrare -T template0 books`
  for an app using `books`. Substitute your names here too. Stop on any
  error. Leave an existing database untouched until the switch.
- Only after verified promotion, use `docker start narrare` for the
  existing container if its connection still matches. For a lost container
  or changed endpoint, rename any stopped container still using the name,
  then use the [single-container](#your-own-database) `docker run` command
  with the restored protected `--env-file` (check the URL
  override), original mounts and network settings, and the pinned
  `repository@sha256:…` image in place of `latest`.
- Match the tools to the archive and server. In particular, `pg_restore`
  18 can emit `SET transaction_timeout` which PostgreSQL 16 refuses.
  For a 16 server take daily dumps and restore with 16 clients. Test any
  different combination separately; older schemas may also need different
  read-only queries. Stop on incompatibility.

#### Platform-owned extensions

When the platform owns `pg_trgm`, `unaccent` and `vector`, an ordinary
restore can fail on `COMMENT ON EXTENSION`. Keep the writer isolation,
connection checks and recovery checks above. Replace **both** `createdb`
and the unfiltered restore in the script with the procedure below. Have
the DBA create a fresh empty database named by `$target` from `template0`,
with compatible encoding, locale and extension versions. Confirm its identity,
the three platform owners and absence of other application objects. Verify
`session_user` and `current_user` are the intended non-superuser migration role
with `CONNECT` and schema `USAGE, CREATE`. Use that login as `PGUSER` for
restore and inspection. Never grant migration rights to the runtime login.

Obtain an independent, DBA-reviewed inventory: use a known-good reference
dump from the same schema revision, owners, extensions, dump options and
tool versions. Check its full `pg_restore --list` against the approved schema
and catalog, including tables, data entries, constraints, indexes, sequences
and grants. Save that list as `reference.list` and set `reference` to its
absolute path. Never build it from the archive being recovered. Stop if the
inventory is unavailable or unverified. Only use trusted backups: a list
cannot authenticate SQL or data. Check the archive against the hash recorded
at backup and keep both inputs read-only, inaccessible to other writers.

Run in the stopped script with Python 3 and GNU coreutils. Keep the original
archive and both lists for review. The check compares every entry in order,
including object type, identity, owner and multiplicity, allowing dump IDs
and object OIDs to vary. Missing, duplicate, malformed, unknown or unexpected
entries and any additional comment must stop the restore. Never retry by
dropping more lines or changing owners.

```bash
set -euo pipefail
umask 077
work=$(mktemp -d)
echo "Protected restore evidence: $work"
sha256sum "$archive" > "$work/archive.sha256"
pg_restore --list "$archive" > "$work/original.list"
cp -- "$reference" "$work/reference.list"
python3 - "$work/reference.list" "$work/original.list" "$work/filtered.list" <<'PY'
import re
import sys
from pathlib import Path

def inspect(path):
    ids, entries, kept, comments = set(), [], [], []
    for line in path.read_bytes().splitlines(keepends=True):
        if line.startswith(b";") or line == b"\n":
            kept.append(line)
            continue
        match = re.fullmatch(rb"([1-9][0-9]*); ([0-9]+) [0-9]+ ([^\r\n\x00]+)\n", line)
        if not match or match[1] in ids:
            raise SystemExit("Malformed entry or duplicate dump ID")
        ids.add(match[1])
        entry = match[3].rstrip(b" ")
        entries.append((match[2], entry))
        if entry.startswith(b"COMMENT"):
            comments.append(entry)
        else:
            kept.append(line)
    required = [b"COMMENT - EXTENSION " + name for name in (b"pg_trgm", b"unaccent", b"vector")]
    if sorted(comments) != required:
        raise SystemExit("Missing, duplicate or unexpected comment")
    return entries, kept

reference, original, filtered = map(Path, sys.argv[1:])
expected, _ = inspect(reference)
actual, lines = inspect(original)
if actual != expected:
    raise SystemExit("Archive inventory mismatch")
with filtered.open("xb") as output:
    output.writelines(lines)
PY
chmod 400 "$work"/*.list
sha256sum --check "$work/archive.sha256"
pg_restore --exit-on-error --single-transaction --no-owner --no-acl \
  -L "$work/filtered.list" -U "$PGUSER" -d "$target" "$archive"
```

Resume at `query()` with the migration login. Compare revision, table sets,
row counts and content, indexes, sequence values, ownership and effective
privileges against the backup record, accounting for the new owner and omitted
ACLs. Confirm extension ownership is unchanged. Complete the read-only, job
and key checks **before switching**. On any failure keep the old database
authoritative and stop. Have the DBA perform the atomic switch from the
maintenance database if the login cannot rename databases. Run the migration
command above to reapply runtime grants and default privileges. Verify actual
runtime access and absence of schema creation rights before starting the app.
