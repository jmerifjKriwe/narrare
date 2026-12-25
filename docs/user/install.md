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
connection step („Verbindung") takes a language model — a preset or your own
endpoint entry — and an embedding model for source search: either a catalogue
download that unlocks behind the Gemma licence checkbox, or your own endpoint.
Both connections are tested before the wizard continues. The explicit way
past is „Ohne KI fortfahren":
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
**Einbettung** shows the active profile, that the environment serves, or that
none is set up; **System-Diagnose** reports the driver state (configured,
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
# Optional: change the port, or the database credentials.
# NARRE_PORT=8000
# NARRE_DB_PASSWORD=narrare
# AI is optional. The setup wizard asks for the models on the first start;
# these variables configure one headlessly instead. Leave them unset and
# configure a model in Settings → AI rules after the first start.
# An embedding model can also be named here — see Embeddings below.
# NARRE_EMBEDDING_PROVIDER=openai-compatible
# NARRE_EMBEDDING_MODEL=...
```

With `NARRE_BIND_IP` unset or empty, only the host's `127.0.0.1` gets the
published port. For access from another device, read
[Trusted LAN access](#trusted-lan-access) before starting.

```bash
docker compose -f docker-compose.release.yml pull
docker compose -f docker-compose.release.yml up -d
```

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

With the defaults, open <http://localhost:8000>. Compose creates three volumes:
`pgdata` holds the database, `backups` holds pre-upgrade dumps and
`models` is a replaceable cache: download the embedding models again if
it is lost. See [Backups](#backups) for recovery after a host failure.

### Trusted LAN access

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

## Your own database

One container. Narrare speaks to the database through six variables, of which
three are required:

| Variable | Meaning |
| --- | --- |
| `NARRE_DB_HOST` | the server's hostname or IP, as seen from the container |
| `NARRE_DB_NAME` | an existing, empty database |
| `NARRE_DB_USER` | a user that may create tables **and extensions** in it |
| `NARRE_DB_PASSWORD` | optional; a server with trust authentication needs none |
| `NARRE_DB_PORT` | optional, defaults to `5432` |
| `NARRE_DB_SSLMODE` | optional: `disable`, `allow`, `prefer`, `require`, `verify-ca`, `verify-full` |

`NARRE_DATABASE_URL` (a full URL) overrides all six if you prefer one value.

**The database must be able to provide `vector`, `pg_trgm` and `unaccent`.** A
plain `postgres:17` image cannot: it ships no pgvector. Check before you start:

```sql
SELECT name FROM pg_available_extensions WHERE name IN ('vector', 'pg_trgm', 'unaccent');
```

Three rows means Narrare can start. If Narrare is told to start against a
server that cannot provide them, it refuses at startup and names the missing
extension; it does not run half-configured.

Put the database password and original secret key in the protected
[env file](#upgrading) shown below, using the same database settings. Use the
chosen release's digest — in its release notes or its
`docker-compose.release.yml` asset — in place of the `sha256:…` placeholder:

```bash
docker run -d --name narrare --restart unless-stopped -p 127.0.0.1:8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  --env-file /srv/narrare/narrare.env \
  -v /srv/narrare/backups:/backups \
  ghcr.io/jmerifjkriwe/narrare@sha256:…
```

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
normal path is a profile in the app: **Settings → AI rules → Einbettung** lists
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
sources page's **Re-embed (n)** button or the Einbettung section itself;
nothing is re-uploaded.

*(2026-12-06: a changed environment model is the installation's own swap.)*
The app does not manage a model set through `NARRE_EMBEDDING_*` — no profile
covers it and no job follows a change. The repair path is still the app:
activate a profile under **Settings → AI rules → Einbettung**, every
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
switch reads before this tier: an instance set up with „Ohne KI fortfahren"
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
field. It asks for the six database variables above, plus `NARRE_SECRET_KEY`, a
host path for `/backups` (for example
`/mnt/user/appdata/narrare/backups`), and the required `NARRE_ALLOWED_ORIGINS`
(the optional `openai-compatible` fields for embeddings and the environment chat
tier sit under **advanced**). AI stays optional: an instance with no provider
starts and says that no model is configured.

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
or at the host's address. That Postgres must have pgvector — the common
`postgresql16` template does not, so use a pgvector image or add the extension.

## Upgrading

**Before upgrading a LAN installation**, set the [LAN address and browser
origins](#trusted-lan-access) using your existing port. For a single container,
keep the explicit LAN publish flag and origin when recreating it. If access
was lost after upgrading, apply those settings and recreate the app.

Pulling a new image alone leaves older Compose files and their all-interface
bindings in place. Keep the previous release's `docker-compose.release.yml`
asset (or its `@sha256:` digest) before replacing it — [Rolling back](#rolling-back)
needs it:

```bash
cp docker-compose.release.yml docker-compose.previous.yml
```

Download the new release's `docker-compose.release.yml` asset from its GitHub
Release over the old file, keep your `.env` with its
[LAN settings](#trusted-lan-access), and reapply any
[proxy changes](reverse-proxy.md) or other edits you made to the compose file
before running the commands below.

Take a [backup](#backups) first: keep a fresh [daily copy](#daily-copy) off the
host as well as the startup dump below. At startup Narrare migrates its schema.
With pending revisions and existing tables it first dumps to `/backups` (the
pre-upgrade dump):

```bash
docker compose -f docker-compose.release.yml pull
docker compose -f docker-compose.release.yml up -d
```

Confirm the running app image equals the new release's digest from its release
notes or its compose asset:

```bash
image=$(docker compose -f docker-compose.release.yml images -q app)
docker image inspect --format '{{join .RepoDigests "\n"}}' "$image"
```

A single container is **recreated, not restarted**: `docker restart` keeps the
old image and its environment, so it does not upgrade. Pull, remove and run it
again with your settings in a private env file (mode 600), using the new
release's digest from its release notes or compose asset in place of the
`sha256:…` placeholder. Keep a protected [backup](#backups) of these settings.
This example publishes only on loopback:

```dotenv
# /srv/narrare/narrare.env — docker run --env-file takes each line literally:
# KEY=value, no quotes around values, no shell expansion.
NARRE_DB_HOST=192.168.1.10
NARRE_DB_NAME=narrare
NARRE_DB_USER=narrare
NARRE_DB_PASSWORD=…
NARRE_SECRET_KEY=…
```

```bash
docker pull ghcr.io/jmerifjkriwe/narrare@sha256:…
docker rm -f narrare
docker run -d --name narrare --restart unless-stopped -p 127.0.0.1:8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  --env-file /srv/narrare/narrare.env \
  -v /srv/narrare/backups:/backups \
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
  owner on `/backups`, a full disk), Narrare refuses to migrate and says which
  path failed. That is deliberate: an upgrade without a restorable copy is the
  one thing this application will not do silently.

## Rolling back

Rollback starts the previous release's image against a database state that
version understands. The commands below use the previous release's
`docker-compose.release.yml` asset (or its `@sha256:` digest) kept during
[Upgrading](#upgrading) as `docker-compose.previous.yml`. For the single
container, the same rule applies to the previous release's
`ghcr.io/jmerifjkriwe/narrare@sha256:…` image.

If the upgrade did not migrate the schema — no pending revisions, so startup
wrote no new dump to `/backups` — the existing database stays compatible and
the previous release starts against it:

```bash
docker compose -f docker-compose.previous.yml pull
docker compose -f docker-compose.previous.yml up -d
```

If the upgrade migrated the schema, the database has a newer schema than the
previous release can run. Restore the pre-upgrade backup into the database
before starting the older image: use the pre-upgrade dump the upgrade wrote to
`/backups` or a [daily copy](#daily-copy) from before the upgrade, following
[Restoring](#restoring) — it stops the app, restores into an empty, separate
database, verifies it and switches it to `narrare` while promotion is
confirmed. Once the restore is promoted, start the previous release:

```bash
docker compose -f docker-compose.previous.yml pull
docker compose -f docker-compose.previous.yml up -d
```

Starting the older image first is unsafe after a schema migration; the restore
must come first. Keep the newer release's `docker-compose.release.yml` asset
as well if you want to move forward again.

## Backups

If the host and all its volumes disappear, only your off-host copies
survive. `pgdata` alone is not a backup. Keep these separately:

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

This Linux example uses the release Compose project, its default database
and user (`narrare`), and the local socket inside its PostgreSQL 17
container. Schedule this Bash script daily from the installation directory.
Create a private `/srv/narrare/daily` directory first and mount a protected
off-host share at `/mnt/narrare-backup`. Check that it is the intended
share and monitor the job's exit status and free space.

```bash
#!/usr/bin/env bash
set -euo pipefail
umask 077
medium=/mnt/narrare-backup
mountpoint -q "$medium"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
localdir=$(mktemp -d /srv/narrare/daily/"$stamp".XXXXXXXX)
remote=$(mktemp -d "$medium/$stamp".XXXXXXXX)
docker compose -f docker-compose.release.yml exec -T postgres \
  pg_dump --format=custom --no-owner -U narrare -d narrare > "$localdir/book.dump"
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
works with the daily PostgreSQL 17 archive and the release PostgreSQL 17
server and clients. It reads the exact host file you pass, including a
copy on the mounted share. The automatic pre-upgrade archives live
separately in the app's `/backups` mount. For those, extract the chosen
file to protected storage and check client and schema compatibility first
(see below).

1. On a replacement host, restore the Compose file and rebuild its protected
   `.env` **before any Compose command**. Restore the original key, credentials,
   port, bind address and origins. Pin `NARRE_IMAGE` to the original release
   digest. Use a clean shell without overriding environment variables.
   The script brings up only Postgres, which creates the default empty
   `narrare` on a new volume. On an existing host, confirm the project,
   service and database names first.
2. Stop write access from all other clients and prevent reconnects. The
   script stops the app before creating a unique target. For a lossless
   move, stop the app first with `docker compose -f docker-compose.release.yml stop app`
   and run the daily script again while writes remain stopped.
3. In the installation directory prepare a private `recovery.env` (mode
   600) with just `NARRE_SECRET_KEY` and its original value on one
   `NAME=value` line. `docker run --env-file` takes literal values; use no
   quotes or Compose interpolation. Have the pinned image available locally.
   Save this as `restore.sh` and run it in a private terminal, for example
   `bash restore.sh /mnt/narrare-backup/20261219T120000Z.ABCD1234/book.dump "$image"`
   with `image` set to the full `repository@sha256:…` reference. The SQL displays private writing.

```bash
#!/usr/bin/env bash
set -euo pipefail
archive=${1:?supply the absolute archive path}
image=${2:?supply the pinned Narrare image}
test -s "$archive"
dc() { docker compose -f docker-compose.release.yml "$@"; }
db() { dc exec -T postgres "$@"; }
dc up -d --wait --no-recreate postgres
dc stop app
id=$(cat /proc/sys/kernel/random/uuid)
target=restore_${id//-/}
old=previous_${id//-/}
echo "Archive: $archive   Target: $target   Previous: $old"
db createdb -U narrare -T template0 "$target" </dev/null
db pg_restore --exit-on-error --single-transaction --no-owner \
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
else. After confirmed success, keep the previous database and run
`docker compose -f docker-compose.release.yml up -d app`. On a confirmed
pre-switch failure you can restart the unchanged app on the original
database; on a fresh host leave it stopped. Never switch back blindly
after new writes: take a fresh dump of the database now in use and
reconcile changes first.

### Your own PostgreSQL server

For a single container, use the same scripts with these substitutions:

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
- Choose a maintenance database on the same server, distinct from both
  databases being renamed. If the app uses `postgres`, have the DBA provide
  another database, say `maintenance`. Ensure `CONNECT` and `PGPASSFILE`
  coverage for it. Add the option as in `createdb --maintenance-db=maintenance`
  for scratch creation and change the final `psql` from `-d postgres` to
  `-d maintenance`. A session cannot rename its current database.
- Substitute your role for every `-U narrare` and your app database for
  `-d narrare` and both literal `narrare` names in the rename statement.
  Use simple lowercase identifiers that are not reserved words. The role
  needs read access, database ownership, `CREATEDB` and permission to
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
