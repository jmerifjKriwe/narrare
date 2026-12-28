# Contributor quickstart

From a fresh clone to a running stack, and to the pages that own the rules. The
rule files linked below are authoritative; this page only points at them.

## Orientation

- [AGENTS.md](../../AGENTS.md) — the dispatch rules, the lanes, issue taxonomy and
  Git.
- [docs/_shared/CONSTRAINTS.md](../_shared/CONSTRAINTS.md) — the standing
  rules and the shape of a capability.
- [CONTRIBUTING.md](../../CONTRIBUTING.md) — branch model, commits, PR
  process, schema changes and i18n.
- [TESTING.md](../../TESTING.md) — the test layers and the gates.

## Requirements

You need [Python 3.14+](https://www.python.org/downloads/) with
[uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org/) (the major
[`.nvmrc`](../../.nvmrc) names) with [pnpm](https://pnpm.io/),
[Docker](https://docs.docker.com/get-docker/) with Compose,
[just](https://just.systems/) 1.58.0 (pinned in
[`.mise.toml`](../../.mise.toml): `mise install` gets it, or download the
1.58.0 release binary if you do not use mise), and the PostgreSQL 19
command-line client
(`postgresql-client-19`: `pg_dump`/`pg_restore` — the migration tests and the
release snapshots use them, and they are needed before the first upgrade of a
populated database, whose pre-upgrade copy is `pg_dump`'s to take and
`pg_restore`'s to bring back; nothing shipped depends on the tools being on
`PATH`, and the container image ships 19 for backups).

The embedding models are not part of that toolchain. They are set up in the
app, under **Settings → AI rules → Embedding**, and downloaded into the model
directory — in a dev checkout `~/.cache/narrare/models` (`NARRE_MODEL_DIR`
moves it), in the shipped image the `models` volume. Each catalogue entry
carries its own measured minimum, and the download refuses a disk that cannot
hold it; the derivation is recorded with the
[embedding bench](../superpowers/reports/embedding-eval/minimums.md).

## Run it

```bash
cp .env.example .env   # the example configures no AI; a start without one is valid
just dev-setup
just dev               # API on :8000, web on :3100
```

`just dev-setup` prepares the Python environment, the web dependencies, the git
hooks, the Postgres services and the schema. `just dev` serves the API on :8000
and the web app on :3100; open <http://localhost:3100>. A fresh database lands
on `/setup`: there is no other setup variant — the schema comes from the
models, brought to the migration history's head by `just db-init` (part of
`just dev-setup`); a schema change ships as a revision (`just db-revision` —
see [Changing the Schema](../../CONTRIBUTING.md#changing-the-schema)), and
`just db-reset` remains for throwing a development database away. After
`just build`, `pnpm --dir web start` serves the production build on :3100 for
a manual smoke check.

Two checkouts on one machine: copy `.env.example` to `.env` in each, then set
`NARRE_DEV_DB_PORT` / `NARRE_TEST_DB_PORT` (and `NARRE_E2E_API_PORT` /
`NARRE_E2E_WEB_PORT`) to disjoint values so the compose stacks and the test
server do not collide. See `.env.example` (Dev database ports).

### Development databases written by PostgreSQL 17

The development databases now run on PostgreSQL 19. A database written by 17
stays in the old `<project>_postgres_data` volume; keep it and move its data in
this order rather than deleting it. Stop the dev app (not PostgreSQL) and keep
the old 17 server running for the dump. Run every block in `postgres` with
`docker compose exec` so the configured container is used instead of a host
port:

```bash
set -euo pipefail
docker compose -f docker-compose.dev.yml up -d --wait postgres
docker compose -f docker-compose.dev.yml exec -T postgres \
  pg_dump -U narrare -d narrare_v2_dev --format=custom --no-owner > narrare_v2_dev.dump
test -s narrare_v2_dev.dump
docker compose -f docker-compose.dev.yml exec -T postgres \
  pg_restore --list < narrare_v2_dev.dump > /dev/null
docker compose -f docker-compose.dev.yml down
```

Only after a non-empty, listed dump exists, switch to the new compose file.
Start only the new `postgres` service, prove its database is still empty, and
restore inside the container before bringing the schema to head with
`just dev-setup`:

```bash
set -euo pipefail
docker compose -f docker-compose.dev.yml up -d --wait postgres
test "$(docker compose -f docker-compose.dev.yml exec -T postgres \
  psql -U narrare -d narrare_v2_dev -qAt -c \
  "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema')")" = 0
docker compose -f docker-compose.dev.yml exec -T postgres \
  pg_restore --exit-on-error --single-transaction --no-owner -U narrare -d narrare_v2_dev < narrare_v2_dev.dump
just dev-setup
```

The old volume is not deleted automatically. Keep it until the restored
development database looks right; when you deliberately no longer need it,
remove it with `docker volume rm <project>_postgres_data`.
`docker compose -f docker-compose.dev.yml down -v` removes `postgres_data_19`
too, so use it only when discarding the new database as well.

## Daily gates

```bash
just check                    # lint, types, brand invariants, UI token gates and portable design tokens
just test-file <path>         # one test file or node
just test-frontend-changed    # the web tests the change reaches
just test-e2e-local <node>…    # bounded E2E proof: 5-min budget + up to 6 s startup; cleanup may outlast the reply
```

The checks a change owes before review, including its E2E proof, are in
[Local feedback](../../TESTING.md#local-feedback). Run the proof bounded with
`just test-e2e-local <node>…`, name the exact nodes you ran and mark partial or
not-run results as such (with `NARRE_E2E_ATTACH` set it refuses with exit 2 -
use `just test-e2e-file <node>`); a standalone targeted run after a timeout is
not a green full suite. `just verify affected`
is the explicit full local gate, and `just --list` is the whole command
surface.

## Where the rest is

- **Schema changes** — see
  [Changing the Schema](../../CONTRIBUTING.md#changing-the-schema)
- **i18n** — see
  [Internationalization](../../CONTRIBUTING.md#internationalization-i18n)
- **Screenshots** — see [docs/screenshots/README.md](../screenshots/README.md)
  and [Before You PR](../../CONTRIBUTING.md#before-you-pr)
- **Merge drivers** — see
  [Git merge drivers](../../CONTRIBUTING.md#git-merge-drivers)
- **Issues and epics** — [AGENTS.md: Issues](../../AGENTS.md#issues) and
  [docs/superpowers/follow-ups.md](../superpowers/follow-ups.md)
- **Lanes** — [AGENTS.md: Frontend & UI](../../AGENTS.md#frontend--ui)
- **Review** — [REVIEW.md: Lane B](../../REVIEW.md#lane-b)
- **Git and commits** — [AGENTS.md: Git](../../AGENTS.md#git)
