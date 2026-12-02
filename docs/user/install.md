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
# Generate the key once. It encrypts the provider keys you store in the app.
# A new key makes the old ones unreadable, so keep it with your backups.
docker run --rm --entrypoint /app/.venv/bin/python \
  ghcr.io/jmerifjkriwe/narrare:latest \
  -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Every install also names its embedding provider; the
[Embeddings](#embeddings) section explains the choice.

## The compose installation

For a machine without a PostgreSQL of its own. Download
`docker-compose.release.yml` from the repository root, put it in an empty
directory, and write a `.env` beside it:

```dotenv
NARRE_SECRET_KEY=<the key you generated above>
# Required: fake (deterministic word hashing, no key — for tests or a keyless
# demo) or openai-compatible (a real embedding model). See Embeddings below.
NARRE_EMBEDDING_PROVIDER=fake
# Optional: change the port, or the database credentials.
# NARRE_PORT=8000
# NARRE_DB_PASSWORD=narrare
# A non-loopback hostname or LAN IP, or a reverse proxy, must also be named as a
# browser origin (scheme://host[:port]; IPv6 in brackets):
# NARRE_ALLOWED_ORIGINS=http://192.168.1.50:8000
```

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

Open <http://localhost:8000> (or the port you set as `NARRE_PORT`). Two volumes
are created: `pgdata` holds the database, `backups` holds the dump taken before
every schema upgrade. Both belong to you — a copy of them is a complete backup.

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
docker run -d --name narrare --restart unless-stopped -p 8000:8000 \
  -e NARRE_DB_HOST=192.168.1.10 \
  -e NARRE_DB_NAME=narrare \
  -e NARRE_DB_USER=narrare \
  -e NARRE_DB_PASSWORD='…' \
  -e NARRE_SECRET_KEY='…' \
  -e NARRE_EMBEDDING_PROVIDER=fake \
  -v /srv/narrare/backups:/backups \
  ghcr.io/jmerifjkriwe/narrare:latest
```

If you reach it through a non-loopback hostname or LAN IP (for example
`http://192.168.1.50:8000`), or a reverse proxy, add
`-e NARRE_ALLOWED_ORIGINS=http://192.168.1.50:8000`: state-changing browser
requests are refused unless their `Origin` is allowed, and the loopback origins
on ports 3100 and 8000 are the only defaults. A reverse proxy uses its own
`https://…` origin. Any published port other than 8000 changes the browser
origin; set `NARRE_ALLOWED_ORIGINS=http://<host>:<port>` accordingly.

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

Document search and chat citations are ranked by an embedding model. It has no
default: every install names `NARRE_EMBEDDING_PROVIDER`, and Narrare refuses to
start until it does.

- `fake` needs no key and is deterministic, but it matches words, not meaning.
  Use it for tests or a keyless demo, never for a corpus you expect to retrieve
  by similarity.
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

These are settings for an endpoint of your own; `fake` is the keyless option
the example `.env` selects, and nothing here is a default — every install still
names `NARRE_EMBEDDING_PROVIDER`.

The compose installation forwards all six settings from `.env`; the single
container takes them as `-e` flags. The vectors of one instance belong to one
model. Switching to a model of a different width is refused until the corpus is
re-embedded. Two models of the same width are indistinguishable to that guard,
so the switch would silently mix their vectors: change the configured model and
recreate the service first — in a container with `docker compose up -d`,
because `docker restart` keeps the old environment — then re-embed the corpus
through the API — `POST /api/knowledge/reembed` re-embeds the stored texts;
there is no re-upload and no button in the interface. Until that re-embed
completes, a same-width switch leaves search comparing the new model's query
vector with the old model's stored vectors; a width change refuses search and
upload outright.

## Chat models from the environment

A model configured under **Settings → AI rules** is the normal path. Without
one, Narrare falls back to the environment tier, which reads
`NARRE_LLM_PROVIDER` and, when it names `openai-compatible`, the endpoint
below it. `fake` is the default, so an install that sets none of these still
answers offline.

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
`/mnt/user/appdata/narrare/backups`), the required `NARRE_ALLOWED_ORIGINS`, and
the required `NARRE_EMBEDDING_PROVIDER` (the optional `openai-compatible`
fields for embeddings and the environment chat tier sit under **advanced**).

Unraid's WebUI is normally a LAN address, which the loopback defaults do not
cover. On a new install, enter the exact origin you browse, for example
`http://192.168.1.50:8000` (`scheme://host[:port]`, comma-separated for several;
IPv6 hosts keep their brackets). On upgrade from an earlier release, set the
same field to the address you actually open; until it matches, setup and every
browser write are refused with 403. A reverse proxy uses its own `https://…`
origin.

The database is *not* part of the template: point `NARRE_DB_HOST` at the
container name of your Postgres (both containers on the same Docker network)
or at the host's address. That Postgres must have pgvector — the common
`postgresql16` template does not, so use a pgvector image or add the extension.

## Upgrading

The application migrates its own schema at startup, and before it applies any
revision it writes a `pg_dump` into `/backups`. Nothing else is required:

```bash
docker compose -f docker-compose.release.yml pull
docker compose -f docker-compose.release.yml up -d
```

A single container is **recreated, not restarted**: `docker restart` keeps the
old image and its environment, so it neither upgrades nor sets
`NARRE_EMBEDDING_PROVIDER`. Recreating from the new image without the variable is
what enters the crash-restart loop. Pull, remove and run it again with the flags
it already had plus the new `-e`:

```bash
docker pull ghcr.io/jmerifjkriwe/narrare:latest
docker rm -f narrare
docker run -d --name narrare --restart unless-stopped -p 8000:8000 \
  -e NARRE_DB_HOST=… \
  -e NARRE_DB_NAME=narrare \
  -e NARRE_DB_USER=narrare \
  -e NARRE_DB_PASSWORD='…' \
  -e NARRE_SECRET_KEY='…' \
  -e NARRE_EMBEDDING_PROVIDER=... \
  -v /srv/narrare/backups:/backups \
  ghcr.io/jmerifjkriwe/narrare:latest
```

Keep your existing database values. Replace the `...` with `fake`, or use
`openai-compatible` with its `NARRE_EMBEDDING_MODEL` (and key) when the corpus
uses a real model.

Three things to know:

- **Take your own copy first.** The automatic dump runs only when there are
  pending revisions and the database already holds tables; it is a safety net,
  not a backup plan.
- **Name the embedding provider first.** Embeddings have no default, so an
  install upgraded from a release that inherited the fake must add
  `NARRE_EMBEDDING_PROVIDER` (`fake`, or `openai-compatible` and its model)
  before the new image starts. The startup error names the variable.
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
