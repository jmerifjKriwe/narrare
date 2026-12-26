# Readiness route and database-outage behavior — design

**Befund:** 22 mittel, Abschnitt C des Gesamtbericht-Plans (2026-12-18).
**Goal:** Separate process health from database readiness. A new
`GET /api/ready` answers 200 or 503 from one short database query through the
app's runtime connection; `GET /api/health` stays a process-only 200. Docker
Compose uses readiness for its healthcheck and a database outage never puts the
app into a restart loop; recovery returns readiness to 200 without a restart.

## Route contract

- **`GET /api/ready`**, `include_in_schema=False` like `/api/health` (no UI,
  OpenAPI, generated client or i18n change). It runs `SELECT 1` through the
  runtime engine with a strict timeout (bounded below the Compose probe timeout,
  e.g. 2 s) and returns:
  - 200 `{"status": "ready"}` when the query succeeds;
  - 503 `{"status": "not ready"}` on timeout, connection failure or any database
    error, with no exception text, host, database name or stack trace.
  It never calls a model provider.
- **`GET /api/health`** is unchanged: process-only 200
  `{"status": "ok", "version": ...}`, no database access.
- Both routes remain behind the existing `OriginGuard`: the required Host check
  applies (unknown host 403), safe GET without an Origin header is allowed, and
  the loopback probe host is covered by the default allowed origins. No bypass.
- The probe uses the app's runtime credentials/engine only; it performs no DDL
  and no migration.

## Compose and process state

- `docker-compose.release.yml` healthcheck calls
  `http://127.0.0.1:8000/api/ready` with `urllib.request.urlopen(..., timeout=...)`
  (Compose `interval: 10s`, `timeout: 5s`, `retries: 6`, a `start_period` for
  first start/migration). While the app is healthy at the process level but the
  database is unreachable, the container becomes `unhealthy`; Docker does not
  restart a container for being unhealthy under `restart: unless-stopped` (the
  probe does not kill the process). Recovery makes `/api/ready` return 200 again
  with the same process.
- The app receives runtime credentials only (`NARRE_DB_USER`, `narrare_app`
  by default, and `NARRE_DB_PASSWORD`); `NARRE_MIGRATION_DATABASE_URL` belongs
  to the one-shot `migrate` service and never reaches the app. The app sets
  `NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1`; `migrate` provisions the runtime
  role, creates the extensions and brings the schema to head before the app
  starts.
- The app does not exit on a database error in a request or probe; the existing
  startup order (`postgres` healthy → `migrate` completed → app) keeps a missing
  database at first start from spinning the app, and the documented restart
  policy remains `unless-stopped`. No autoheal/watchdog is added. Startup head
  verification still fails fast by name when the database/schema is not ready.
- The image keeps no Dockerfile `HEALTHCHECK` (Compose owns the probe); update
  the Dockerfile comment that said no route proves the database.

## Tests and proof

- `app/api/test_main.py`: 200 when DB reachable, 503 on connection failure and
  on timeout, response bodies contain no exception/host/database details,
  `/api/health` stays 200 when the DB is down, no provider call.
- `app/api/test_origin_guard.py`: `/api/ready` with an unknown Host is 403,
  with the configured Host is reachable, and safe GET without Origin works.
- Container gate (`_container-gates.yml` `container-readiness`): start a
  pgvector PostgreSQL, run the privileged migration command
  (`python -m app.kernel.db.migrate`) with `NARRE_MIGRATION_DATABASE_URL` and
  runtime role `narrare_app`, then start the app with runtime credentials only
  and `NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1`; wait for `/api/health` and
  `/api/ready` 200, interrupt only the app's database link (e.g. pause the
  postgres container while the app keeps running), assert `/api/health` stays
  200, `/api/ready` becomes 503, the app container keeps its `StartedAt` and
  `RestartCount` does not increase; release the database, assert `/api/ready`
  returns 200 without restart. No provider request in the test and no secret in
  argv or logs (private env files, mode 600).
- Static contract test: Compose healthcheck targets `/api/ready` and the
  Dockerfile comment no longer claims no route proves the database.
- Docs: `docs/user/install.md` and `docs/user/troubleshooting.md` describe
  health vs. readiness, unhealthy behavior, recovery without restart and probe
  commands; deployment/migration docs reflect the probe.

## Acceptance

1. Start, database outage and recovery in the container gate produce health
   200 throughout, ready 200 → 503 → 200 with no restart/StartedAt change.
2. Origin protection and the existing API contract are unchanged; no OpenAPI
   or UI change (`include_in_schema=False`).
3. Clean provider-free probe; events and logs contain no DB credentials.
4. `just check`, lint, tests, docs tests and targeted E2E proofs pass; container
   gates run in PR CI.

## Non-goals

No change to startup migration/role separation (Befund 21), no autoheal, no new
UI status badge, no schema change. Architecture feedback on container variables
is noted as pending in the PR body.
