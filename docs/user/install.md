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

Every path needs one secret and one writable directory:

```bash
# Generate the key once. It encrypts the provider keys you store in the app —
# in the setup wizard or under Settings → AI rules. A new key makes the old
# ones unreadable, so keep it with your backups.
docker run --rm --entrypoint /app/.venv/bin/python \
  ghcr.io/jmerifjkriwe/narrare:latest \
  -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

AI is optional, and the first start asks about it itself: the setup wizard's
connection step („Verbindung") takes a language model — a preset or your own
endpoint entry — and an embedding model for source search: either a catalogue
download that unlocks behind the Gemma licence checkbox, or your own endpoint.
Both connections are tested before the wizard continues. The explicit way
past is „Ohne KI fortfahren":
after a confirmation it sets the instance up without AI, and every AI action
stays switched off until you turn AI back on under **Settings → AI rules**. A
key you enter in the wizard needs a place to be stored: the operating system's
keychain when one is available, otherwise encryption with `NARRE_SECRET_KEY` —
with neither, the set-up refuses the key and names what is missing. Models can
also be added or changed after the first start under **Settings → AI rules**;
the [Embeddings](#embeddings) section explains the embedding side, and the
environment variables below stay the headless alternative.

## The compose installation

For a machine without a PostgreSQL of its own. Download
`docker-compose.release.yml` from the repository root, put it in an empty
directory, and write a `.env` beside it:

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

`NARRE_IMAGE` in `.env` pins the image; leave it out and it follows
`ghcr.io/jmerifjkriwe/narrare:latest`. To pin an exact build, pull it by digest
when the release notes record one — tag-built releases from v0.6.2 onward
record the digest of the image built from their tag and gated before
publication — with `docker pull ghcr.io/jmerifjkriwe/narrare@sha256:…`, and
set `NARRE_IMAGE` to that digest. v0.6.0 and v0.6.1 record no digest.

With the defaults, open <http://localhost:8000>. Two volumes
are created: `pgdata` holds the database, `backups` holds the dump taken before
every schema upgrade. Both belong to you — a copy of them is a complete backup.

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

```bash
docker run -d --name narrare --restart unless-stopped -p 127.0.0.1:8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  -e NARRE_DB_HOST=192.168.1.10 \
  -e NARRE_DB_NAME=narrare \
  -e NARRE_DB_USER=narrare \
  -e NARRE_DB_PASSWORD='…' \
  -e NARRE_SECRET_KEY='…' \
  -v /srv/narrare/backups:/backups \
  ghcr.io/jmerifjkriwe/narrare:latest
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
Ollama, llama.cpp, vLLM or a cloud API. The model that measured best in our
[embedding bench](../superpowers/reports/embedding-eval/RESULTS.md) on the v2
corpus is `granite-embedding:278m`: R@1 0.833 at 768 dimensions, and the
smallest parameter count measured on that corpus. One endpoint configuration
that serves it:

```dotenv
NARRE_EMBEDDING_PROVIDER=openai-compatible
NARRE_EMBEDDING_BASE_URL=http://192.168.1.20:11434/v1
NARRE_EMBEDDING_MODEL=granite-embedding:278m
# A container reaches the endpoint host through an address like this one;
# inside the container, 127.0.0.1 is the container itself. Any non-loopback
# host needs a key, even when the server ignores its value. Without a
# container, http://127.0.0.1:11434/v1 needs none.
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
# Any non-loopback host needs a key at this tier, even when the server ignores
# its value; only localhost, 127.0.0.1, ::1 and host.docker.internal may omit it.
NARRE_LLM_API_KEY=local-model
```

The compose installation forwards all four values from `.env`; the single
container takes them as `-e` flags. `NARRE_LLM_BASE_URL` defaults to
`https://api.openai.com/v1` — right for a cloud vendor, wrong for a LAN server.
`NARRE_LLM_MODEL` is required once `openai-compatible` is named, and a LAN
install must also set its own base URL: a model and key without one send every
request to OpenAI.

The tier differs from a provider profile in one way that matters for a
self-hosted model on the LAN: the environment tier accepts an `http://`
endpoint on another machine — it asks for a key there, but not for TLS. Over
`http://` that key is only a placeholder: it crosses the LAN in cleartext, so
use a throwaway value the server accepts, never a real secret. A provider
profile created in the app refuses a non-loopback `http://` endpoint, because
the key would cross the network in cleartext; that path needs `https://`. An
http-only LAN model is therefore reachable through this tier and not through a
profile.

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
bindings in place. Download the updated `docker-compose.release.yml` and
reapply any [proxy changes](reverse-proxy.md) before running the commands below.

The application migrates its own schema at startup, and before it applies any
revision it writes a `pg_dump` into `/backups`. Nothing else is required:

```bash
docker compose -f docker-compose.release.yml pull
docker compose -f docker-compose.release.yml up -d
```

A single container is **recreated, not restarted**: `docker restart` keeps the
old image and its environment, so it does not upgrade. Pull, remove and run it
again with your settings. This example publishes only on loopback:

```bash
docker pull ghcr.io/jmerifjkriwe/narrare:latest
docker rm -f narrare
docker run -d --name narrare --restart unless-stopped -p 127.0.0.1:8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  -e NARRE_DB_HOST=… \
  -e NARRE_DB_NAME=narrare \
  -e NARRE_DB_USER=narrare \
  -e NARRE_DB_PASSWORD='…' \
  -e NARRE_SECRET_KEY='…' \
  -v /srv/narrare/backups:/backups \
  ghcr.io/jmerifjkriwe/narrare:latest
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
  pending revisions and the database already holds tables; it is a safety net,
  not a backup plan.
- **A failed dump stops the upgrade.** If `pg_dump` cannot write (a wrong
  owner on `/backups`, a full disk), Narrare refuses to migrate and says which
  path failed. That is deliberate: an upgrade without a restorable copy is the
  one thing this application will not do silently.

## Restoring

The compose install keeps the dumps in a named volume, the single container in
the directory you mounted. Either way the file is a `pg_dump` custom archive:

```bash
# compose: narrare_backups is the volume the file declares
docker run --rm -v narrare_backups:/backups:ro --entrypoint ls \
  ghcr.io/jmerifjkriwe/narrare:latest -l /backups
# single container: the path you passed to -v
ls /srv/narrare/backups        # narrare-20261106T180300123456.dump
```

`pg_restore` needs to reach the database, and the image carries version 18 of
it (new enough for every server from 16 up). Run it from the image, on the
network your database is on, with the backups mounted read-only:

```bash
docker run --rm --network narrare_default \
  -v narrare_backups:/backups:ro \
  --entrypoint pg_restore ghcr.io/jmerifjkriwe/narrare:latest \
  --clean --no-owner \
  --dbname='postgresql://narrare:PASSWORD@postgres:5432/narrare' \
  /backups/narrare-20261106T180300123456.dump
```

`--clean` replaces what the dump contains, so restore into the database you
mean to overwrite. `narrare_default` is the compose project's network; for a
single container, use the network your PostgreSQL is on and its container name
or host.
