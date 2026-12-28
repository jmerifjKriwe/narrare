# Troubleshooting

Most Narrare failures say what is wrong in the interface and offer the action
that fixes it. This page covers the failures that need the environment around
the application: startup, browser origins, the secret key, database extensions,
upgrades and restores, and the model boundary.

The exact installation commands and variables live on the
[installation page](install.md); this page points there rather than repeating
them. For a tour of the application itself, see the [user guide](guide.md).

## First: read the message and the logs

The page that failed usually names the cause: a connection that was refused, a
missing extension, a key that the provider rejected, or a model that is no
longer configured. The **System diagnostics** panel under **Settings → AI
rules** reports the active driver and the last model test.

The container's log carries the startup and request errors that never reach a
page:

```bash
# compose
docker compose -f docker-compose.release.yml logs -f app

# single container
docker logs -f narrare
```

## Narrare does not start

The process refuses at startup rather than running half configured. Check the
log for the named cause:

- **The database is unreachable.** `NARRE_DB_HOST`, the port, the credentials
  or the container network is wrong. For the compose install the database is
  part of the compose project; for your own database, confirm that the address
  is reachable from the Narrare container, not only from the host.
- **A required extension is missing.** The migration command refuses with a
  named message and names the missing extension; the app start itself only
  checks the Alembic head. The database must provide `vector`, `pg_trgm` and
  `unaccent`; a plain `postgres:19` image does not ship pgvector. Give the
  privileged migration role the right to create extensions, or let the
  platform create them beforehand; the runtime role never needs `CREATE`.
  The [database section](install.md#your-own-database) has the check query.
- **`NARRE_EMBEDDING_BATCH_SIZE` is not a whole number of at least 1.** The
  value is refused at startup with the variable named — instead of a bare
  traceback, or, for a number below 1, a local failure on the first upload.
  Leave it unset for the default of 16 texts per request.
- **`NARRE_EMBEDDING_DIMENSIONS` is not a whole number of at least 1.** The
  value is refused at startup with the variable named — instead of a bare
  traceback, or, for a number below 1, a vendor refusal on the first upload.
  Leave it unset to keep the model's native width.
- **`NARRE_LLM_PROVIDER=openai-compatible` is half configured.** The
  environment tier refuses startup when `NARRE_LLM_MODEL` is missing, and when
  `NARRE_LLM_API_KEY` is missing for an endpoint on another machine. A local
  server may omit the key. The
  [environment tier section](install.md#chat-models-from-the-environment)
  covers the four values and why a LAN server needs its own base URL.
- **An explicit `fake` provider without the development switch.** Narrare
  refuses to start and names `NARRE_ALLOW_FAKE`. This is the leftover of an
  install that upgraded with `NARRE_LLM_PROVIDER=fake` or
  `NARRE_EMBEDDING_PROVIDER=fake` still set: remove those values to start
  without AI, or set the switch for development. The
  [upgrade section](install.md#upgrading) has the details.
- **`NARRE_ALLOWED_ORIGINS` is invalid.** A malformed origin stops startup
  instead of turning every browser write into a 403. An origin is exactly
  `scheme://host[:port]`: no path, query, fragment, trailing slash or user
  information. IPv6 hosts keep their brackets.
- **`NARRE_INTERCHANGE_ROOT` is invalid.** A non-empty value must be an
  absolute path without a `..` component, must not contain a NUL byte and
  must not be `/`; anything else refuses startup with the variable named.
  When it is unset, server-side path export and path import are refused with
  `422` on the `path` field while ZIP export and upload import keep working;
  a configured root that is missing or inaccessible is refused the same way.
  See
  [Import and export](import-export.md#server-paths-in-the-packaged-installation).
- **The port is already taken.** Change `NARRE_PORT` in the compose `.env`, or
  the published port on the single container.
- **The backups directory is not writable.** Fix the owner or the mount; an
  upgrade cannot take its pre-upgrade dump without it.

## The container is unhealthy or readiness answers 503

`/api/ready` answers `503 {"status":"not ready"}` while the process itself is
alive: `/api/health` still answers `200 {"status":"ok",...}`. In Compose the app
container then shows `unhealthy` in `docker compose -f docker-compose.release.yml ps`.
That is the database link failing, timing out or refusing the query, not the app
process exiting: the readiness probe returns within its 2-second bound and
carries no host, database name or error detail. The app container was not
restarted and does not need to be; `restart: unless-stopped` restarts only an
exited process, and Compose does not restart a container merely for being
`unhealthy`. There is no autoheal.

Check the two endpoints and the database:

```bash
curl -sS http://127.0.0.1:8000/api/health
curl -sS -w '\n%{http_code}\n' http://127.0.0.1:8000/api/ready
docker compose -f docker-compose.release.yml ps
docker compose -f docker-compose.release.yml logs --tail=100 postgres
```

A `200` from `/api/health` with `503` from `/api/ready` points at the
database: confirm PostgreSQL is running and reachable on the container network,
then its credentials and that the database holds the required extensions. The
compose installation starts `postgres` healthy, then the one-shot `migrate`
service, then `app`; the app receives only the runtime credentials
(`NARRE_DB_USER`/`NARRE_DB_PASSWORD`, `narrare_app` by default), never the
privileged `NARRE_MIGRATION_DATABASE_URL`. Fix the cause; `/api/ready` returns
`200` again and the container becomes `healthy` without restarting the app. If `/api/health` itself does not answer,
the app process or its port is down, not only the database; see the log and the
[Narrare does not start](#narrare-does-not-start) section above. A first start
with an unreachable database still refuses to run half configured and names the
failure in the log.

## Every browser write is refused with 403

A state-changing browser request must carry an allowed `Origin`, and every
request must arrive under an allowed `Host` name. If the address in the
browser bar is not configured, the API refuses the page itself — reads
included. If only the Origin is missing or wrong (the Host name is
configured, the browser origin is not), the interface may load while
creating, saving, setup and other writes fail. Either way the API answers
`403` with `cross-origin request refused`.

The loopback origins on ports 3100 and 8000 are always allowed. Every other
scheme, host or published port must be named exactly:

- a LAN address: `NARRE_ALLOWED_ORIGINS=http://192.168.1.50:8000`;
- a reverse proxy: its own `https://…` origin;
- several origins: a comma-separated list;
- IPv6: keep the brackets, for example `http://[::1]:8000`.

An explicit `NARRE_ALLOWED_ORIGINS` in the compose file **replaces** the value
the compose file would derive from `NARRE_PORT`; include the loopback spelling
you use yourself when you set it. On Unraid, setup and every browser write stay
refused until the field matches the address you actually open. The
[compose](install.md#the-compose-installation), [own
database](install.md#your-own-database) and [Unraid](install.md#unraid)
sections have the field in context.

## The secret key is missing, changed or lost

`NARRE_SECRET_KEY` is generated once and kept separately from the backups. It is the
encryption key for provider keys that are stored in the database rather than in
an operating system keychain.

- **A new key makes old stored provider keys unreadable.** The provider still
  exists, but its key cannot be decrypted. Restore the old key, or replace the
  provider key in **Settings → AI rules**.
- **A restored database can lose the keychain side.** If the original install
  stored a key in the operating system's keychain, a restore on another machine
  or a cleared keychain cannot produce it. Re-enter that provider's key.
- **No key store is available.** If the operating system has no usable keychain
  and `NARRE_SECRET_KEY` is unset, storing a provider key is refused with a
  message that names the key-store problem, never the key. Set the secret key
  (the install instructions generate one) or make a keychain available. A
  stored key that can no longer be read is the other failure: that message
  names the provider row, still never the key.

A missing key never deletes a draft. Only the provider configuration is
affected.

## Database schema is not ready

The app connects with the runtime role and only verifies the Alembic head at
startup; it never runs schema DDL. A missing or behind head refuses with
`DatabaseNotReady` and names the expected head. Run the separate migration
command before starting the app (the compose `migrate` service does this
automatically; a single container or Unraid needs the one-off
`python -m app.kernel.db.migrate` run described under
[Installation](install.md#your-own-database)):

```bash
# compose installation
docker compose -f docker-compose.release.yml run --rm migrate
```

- **`NARRE_MIGRATION_DATABASE_URL` is required for the migration command.**
  It is the privileged connection and has no fallback to the runtime URL;
  missing, blank or malformed values refuse by variable name without echoing
  the URL.
- **The runtime role is privileged.** With
  `NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1` (the release compose file sets it)
  the app refuses a role that is superuser, has `CREATEDB`/`CREATEROLE`,
  may `CREATE` in `public` or the database, or is a member of an
  administrative role — including an ADMIN-only membership (`INHERIT FALSE,
  SET FALSE`) that can grant itself `SET ROLE`. Point `NARRE_DB_USER` at the
  dedicated runtime role (`narrare_app` by default) and let the migration
  command provision it; do not hand the app the privileged owner role. If the
  runtime role is a member of an administrative role, revoke that membership
  or use a dedicated login.
- **The runtime role cannot create tables or extensions.** That is expected:
  the migration command owns schema, extensions, roles and grants. If you need
  to create an extension on a prepared server, do it with the privileged role
  or let the platform create it.

## Database extensions

Narrare needs `vector`, `pg_trgm` and `unaccent`. The migration command
refuses when the server cannot provide one and names the missing extension;
it does not run half configured. The privileged migration role must be allowed
to create the extensions, or the platform must create them beforehand; the
runtime app role never needs `CREATE EXTENSION`. Use a pgvector image or
install the extension into your PostgreSQL, as described under
[your own database](install.md#your-own-database).

## Upgrading, dumping and restoring

The migration command (`python -m app.kernel.db.migrate`, run by the compose
`migrate` service before `app` starts) upgrades the schema. Before applying
pending revisions it writes a `pg_dump` into `/backups`, but only when the
database already holds tables. That dump is a safety net, not a backup plan:
take your own copy before an upgrade.

- **A failed dump stops the upgrade.** If the dump cannot write — a wrong owner
  on `/backups`, a full disk — the migration command refuses to migrate and
  names the path. Fix the cause and run it again; the schema is unchanged.
- **Keep a daily copy off the host.** The local pre-upgrade dumps in
  `/backups` disappear with the host.
- **Restore into an empty, separate database.** Use compatible clients,
  restore in one transaction and verify the writing and encrypted keys
  offline before switching. Keep the existing connection on failure.
- **Rotate or roll back the runtime password.** Change `NARRE_DB_PASSWORD`,
  run the migration command again (it updates the role), then recreate the
  app. Rollback sets the previous password back and runs the command again.
  Retiring a former role and its `ALTER ROLE ... LOGIN PASSWORD` rollback are
  under [Database roles, rotation and rollback](install.md#database-roles-rotation-and-rollback).

### PostgreSQL 19 move and new-installation entries

- **"nothing declares this as a new installation".** A compose installation
  with an empty PostgreSQL 19 database refuses to initialise until the
  one-shot declaration is present; nothing was written. Set
  `NARRE_NEW_INSTALLATION=true` in `.env` once, as [New
  installation](install.md#new-installation) describes, and run `docker compose
  -f docker-compose.release.yml up -d`. On an existing installation do not set
  it: follow [Moving an existing installation from PostgreSQL
  17](install.md#moving-an-existing-installation-from-postgresql-17).
- **The declaration is left in place after the first start.** The migration
  refuses because the database already holds tables. The cause is the one-shot
  `migrate` container: it still carries `NARRE_NEW_INSTALLATION=true`.
  Remove the declaration from `.env` and run `docker compose -f
  docker-compose.release.yml up -d` again; Compose recreates the migration
  container with the changed configuration, while rerunning the old migration
  container would still carry the declaration and refuse.
- **The refusal names the legacy data volume.** The database is empty and
  `NARRE_LEGACY_PGDATA` (the legacy data volume mounted read-only at
  `/legacy-pgdata`) holds PostgreSQL 17 data, or says it is present and not
  readable by the container; nothing was written. The new compose file never
  initialises a second empty instance beside existing data. Follow [Moving an
  existing installation from PostgreSQL
  17](install.md#moving-an-existing-installation-from-postgresql-17). Only a
  deliberate new installation beside another project sets the declaration.
- **"awaits its decision".** The database holds a promoted migration that was
  not released. Until `release` the migrated database directory belongs to the
  tool's maintenance user, so the regular database service exits on it and the
  app is not started; a stopped maintenance container changes nothing. `docker
  compose -f docker-compose.release.yml up -d` and an app restart are refused
  with "awaits its decision" and nothing is reachable on the port. Decide with
  `release` or `return-to-17` as [Your
  decision](install.md#moving-an-existing-installation-from-postgresql-17)
  describes; never start the previous file by hand while the migration is
  open.
- **"changed after its dump".** The source control record changed after the
  dump, so the promoted database is marked `stale` and is not started. The
  usual cause is that the old stack ran after the migration began. Run
  `scripts/upgrade_postgres_17_to_19.sh upgrade` again for a new migration; it
  discards the dump and repeats the comparison.
- **"returned to PostgreSQL 17".** The PostgreSQL 19 database was returned to
  PostgreSQL 17 and is kept for recovery only; it is no instance to start.
  Start a new migration with `upgrade_postgres_17_to_19.sh upgrade`, or remove
  the database yourself once nothing depends on it. The old stack is started by
  `return-to-17`, not by hand.
- **The server-version refusal.** This release starts on PostgreSQL 19 only and
  refuses any other server by name (the message names `PostgreSQL 19` and the
  server's version, with the version bounds). A PostgreSQL 17 server must be
  moved first as [Moving your own server to PostgreSQL
  19](install.md#moving-your-own-server-to-postgresql-19) describes; a compose
  installation uses the migration tool above.
- **The image reports "in 18+, these Docker images".** The PostgreSQL 18+ image
  expects its data under `/var/lib/postgresql/<major>/docker` with the volume
  mounted at `/var/lib/postgresql`; the old compose file mounted the volume at
  `/var/lib/postgresql/data`. The image line was changed by hand with the old
  mount. Put the previous compose file and digest back, then follow [Moving an
  existing installation from PostgreSQL
  17](install.md#moving-an-existing-installation-from-postgresql-17); the new
  file mounts `pgdata19` at `/var/lib/postgresql` and runs the database as
  `999:999`.
- **The work directory is gone while a migration is open.** `status` alone
  still reads the catalog and names the marker. `upgrade`, `release` and
  `return-to-17` refuse until the tool's recovery packages from
  `--evidence-dir` are at hand: name that directory again, and the tool
  restores the work directory from the package of the run the catalog names,
  verifies the package and the bindings, and continues where the catalogs show
  the run. Without a matching package every mode but `status` refuses. When
  the handover was interrupted and the catalog is unreadable, only the verified
  package proves the release; without it every mode but `status` refuses and
  the volumes stay as they are. There is no manual way back.

The exact commands are under [Upgrading](install.md#upgrading),
[Database roles, rotation and rollback](install.md#database-roles-rotation-and-rollback),
[Backups](install.md#backups) and [Restoring](install.md#restoring).

## The provider does not answer

The error text usually names which of these happened:

- **"The endpoint is unreachable."** Check the base URL and that the service is
  running. If Narrare runs in a container and the model runs on the host,
  `localhost` points at the container; use an address the container can reach —
  the shipped installs map the host as `host.docker.internal`, and on Unraid an
  existing container keeps its stored `ExtraParams` across image updates, so
  that name resolves only once the container is recreated from the updated
  template.
- **"The AI provider did not accept the stored key."** Replace the provider's
  key in **Settings → AI rules**. The stored key is never shown again.
- **"No key is stored for the AI provider this task uses."** The key was
  removed, the keychain was cleared, or `NARRE_SECRET_KEY` changed. Re-enter it.
- **"The system's secure key store declined the request."** No usable keychain
  and no secret key are configured; see [the secret key
  section](#the-secret-key-is-missing-changed-or-lost).
- **"The AI provider failed."** The provider answered with an error. Try again,
  then check the provider's own status or quota.

**Test connection** on a model card asks the endpoint directly and reports the
latency or the failure code. A failed test means the address, the key or the
provider, not the manuscript.

## AI is switched off

**"AI is switched off for this account. The way back runs through Settings →
AI rules."** The continuation chip reads **AI is switched off**; the AI rules
card carries the same title. This is the user's own switch, not a broken
configuration: normal AI actions refuse with the same
message — continuation, extraction, the consistency check, the interview and
the source search are switched off until you turn them back on. Explicitly
clicked connection tests under **Settings → AI rules** are not blocked by the
switch and can still send a short fixed probe text to a configured provider.

The fix is the switch itself. Open **Settings → AI rules**; the driver card in
the **System diagnostics** section reads **Turn AI back on**. Switching on
needs no confirmation. If no provider is configured yet, the card then reads
**No model configured** and links to
the provider section, where a provider and a model are added. Switching AI off
again goes through the same confirmation as the project setup
(**Continue without AI?**).

A fresh install reaches this state deliberately: the setup wizard's
**Continue without AI** link sets the instance up without AI after a
confirmation, and the same switch is its way back.

## A model or task is not configured

- **"No AI provider is configured for this task yet."** Assign a model to the
  task in **Settings → AI rules → Cascaded model assignment**, or configure a
  provider and model first.
- **No embedding model is configured.** Uploading a source, searching and chat
  citations say so and link to **Settings → AI rules**. The instance starts
  anyway.
- **"The AI model this task uses is no longer configured."** The model was
  deleted or its provider was removed. Register it again or point the task at
  another model. A task with no assignment follows the cascade.
- **"The provider still has models pointed at it."** Move or delete those
  models before deleting the provider.
- **"This is the default model."** Make another model the default before
  deleting this one.

With no provider at all, the start is valid and every AI action reads as not
configured, with a link to **Settings → AI rules**. The non-AI surfaces keep
working; configure a real endpoint when you want real model output.

## Rate limits

**"Too many requests in quick succession."** Wait for the interval the message
names or the provider's quota to reset. The prompt editor's live test allows one
run per 30-second window; a second immediate run is refused rather than sent.
A provider can also rate-limit independently of Narrare. No draft is lost by a
rate-limit refusal.

## The embedding model changed

The sources page says "The embedding profile has changed." and marks the
documents it affects "on the old generation": they are excluded from search and
chat until they are moved. This is deliberate — vectors made by one model
cannot be compared with vectors made by another — and nothing is lost: the
documents and their texts are still there, and upload keeps working.

When the switch was a profile activated in the app, the fix is the app's own:
press **Re-embed (n)** on the sources page — or **Start again** in the
Embedding section after a stop — and the background job re-embeds the stale
documents into the active profile's generation, one at a time, each moved
document searchable again immediately. Nothing is re-uploaded.

A changed environment model is the exception. *(2026-12-06: the installation
makes that swap on its own.)* The app does not manage a model set through
`NARRE_EMBEDDING_*` — changing it marks no document and starts no job. The
repair path is still the app: activate a profile under **Settings → AI rules →
Embedding** — every environment document then counts stale, and the
background job moves the corpus into that profile's generation. Left at the
environment tier, the old rules hold: a width change refuses search and upload
outright, and a same-width change mixes two models silently. The rest of the
application is unaffected.

For a new instance, pick the model before the first upload:
`granite-embedding:278m` measured the best first-hit rate (R@1 0.833), and the
[Embeddings section](install.md#embeddings) has the settings and the report.

## The interface reports the local service as unreachable

A page that cannot reach the API says so and keeps your text where it is:

- **The bookshelf could not be loaded.** The local service is not answering.
  Check that the container is running, then retry.
- **Automatic save failed.** The words remain in the editor until a retry
  succeeds. The shell's save indicator says **Save failed**; a scene switch or a
  route change asks before discarding the unsaved draft.
- **A continuation failed.** The existing prose is untouched; **Try again**
  starts a new attempt.
- **A change happened elsewhere.** A message that the structure or the record
  changed in another window means the page is holding an older copy. Load the
  fresh copy and repeat the change.
