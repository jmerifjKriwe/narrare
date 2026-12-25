# Database roles — runtime and privileged migration

**Befund:** 21 mittel, Abschnitt C des Gesamtbericht-Plans (2026-12-18).
**Goal:** The running app connects with a role that can read and write but cannot
perform administrative operations; schema setup, role provisioning and migrations
run through a separate privileged connection and command. Existing volumes are
upgraded in place, prose and stored keys survive, and old runtime credentials are
retired only after a successful probe.

## Contract

- **Runtime connection (unchanged names):** `NARRE_DATABASE_URL` wins, else
  `NARRE_DB_{HOST,PORT,NAME,USER,PASSWORD,SSLMODE}`. The release Compose file
  passes only these to the app and sets `NARRE_DB_USER` to a dedicated runtime
  role (`narrare_app` by default) with a required password — no shared default.
  The app never reads the privileged URL and never executes DDL at startup:
  `verify_database_ready()` reads the Alembic head and, with
  `NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1` (set by the release Compose file),
  refuses a role that is superuser, has CREATEDB/CREATEROLE, may CREATE in the
  schema or database, or is a member of such an administrative role through
  `pg_auth_members` — regardless of the membership's `INHERIT`, `SET` or
  `ADMIN` options, including an ADMIN-only membership with `INHERIT FALSE,
  SET FALSE`. A missing/behind head is a named startup error, not an automatic
  migration.
- **Privileged connection:** `NARRE_MIGRATION_DATABASE_URL`, a full SQLAlchemy
  async URL. It is read only by `python -m app.kernel.db.migrate` (and by
  `just db-init`, which honours an explicit value and otherwise derives the
  bundled development server's owner credentials independently of runtime
  settings). There is no fallback: without it the migration command refuses by
  name, and the app never treats the runtime URL as privileged.
- **`migrate` command (idempotent):** advisory lock → ensure extensions →
  provision the runtime role (`CREATE ROLE`, or `ALTER ROLE ... LOGIN PASSWORD ...
  NOSUPERUSER NOCREATEDB NOCREATEROLE`; refuse when the runtime role equals the
  privileged role or already has an administrative role membership) → grant
  CONNECT, schema USAGE, DML on application tables and sequences, read-only SELECT
  on `alembic_version`, EXECUTE on functions and matching default privileges for
  the privileged owner → if `NARRE_FORMER_DB_USER` names a distinct former runtime
  role, reassign its objects to the privileged owner (`REASSIGN OWNED BY`, or for
  the initdb bootstrap superuser only the public application objects, preserving
  system ownership) → pre-migration dump → Alembic upgrade → re-grant and check the
  head. Roles, grants and ownership are changed only in the running database; a
  volume is never reset.
- **Retiring a former runtime role:** `python -m app.kernel.db.migrate retire
  --former <role>` first proves the runtime connection (`SELECT 1` and the schema
  head), then sets the former role to `NOLOGIN`. The rollback is documented and
  tested: `ALTER ROLE <role> LOGIN PASSWORD ...` with the retained former
  password, before any further step. Default upgrades keep the former role as the
  privileged owner, so nothing is retired there.
- **Dump/restore:** `pg_dump`/`pg_restore --list` receive the password through
  `PGPASSWORD` (or a passfile), never in the argv; the URL in the command line
  carries no password. A fresh-host restore omits ACLs (`--no-acl`) because the
  runtime grantee role does not exist yet, then runs the migration command after
  promotion to provision the runtime role and reapply grants; the upgrade gate
  keeps its restore proof. Dump format, retention, restore proof and the upgrade
  gate stay as they are.
- **Runtime privileges (exact):** CONNECT on the database; USAGE on `public`;
  SELECT/INSERT/UPDATE/DELETE on application tables; SELECT only on
  `alembic_version`; USAGE/SELECT on sequences; EXECUTE on functions. No CREATE on
  database or schema, no CREATE EXTENSION, no CREATEDB/CREATEROLE/SUPERUSER, no
  ownership requirement and no administrative role membership.

## Compose, development and CI

- `docker-compose.release.yml`: `postgres` (`POSTGRES_USER`/`POSTGRES_PASSWORD`
  required, no defaults), a one-shot `migrate` service (same image, command
  `python -m app.kernel.db.migrate`, `NARRE_MIGRATION_DATABASE_URL` required,
  `NARRE_DB_USER`/`NARRE_DB_PASSWORD` for role provisioning, `restart: "no"`,
  depends on healthy postgres), and `app` with only runtime credentials plus
  `NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1`, starting after `migrate` completed
  successfully. No service shares a password with another.
- Development: `just db-init` runs the migration command with an explicit
  privileged development URL, or derives the development server's owner
  credentials without reusing runtime settings; test infrastructure keeps its
  superuser only for creating isolated test databases and roles, never as the
  application runtime in the role gates.
- CI: container-smoke starts `migrate` then `app`; the prepared-server gate
  provisions an unprivileged runtime role and proves the negative privileges; the
  container-upgrade gate upgrades an existing volume from the former single role,
  preserves prose and keys, rotates the runtime password with a rollback step,
  retires the former role only after readiness, and dumps/restores with the
  intended roles. The upgrade gate also drives a split-migration previous image
  through its migration command before seeding and verifies the stored provider
  key on role-only upgrades; workflow/Compose structure tests pin the new services
  and the absence of default passwords.
- Docs: `.env.example`, `docs/user/install.md` (fresh install, upgrade, rotation,
  rollback), `docs/user/troubleshooting.md` and the Unraid template separate the
  runtime connection (plus its app template) from the privileged migration-only
  env file; the architecture session's PostgreSQL 19 plan takes over this
  contract (feedback pending until 2026-12-25 06:17 UTC, noted in the PR body).

## Acceptance

1. Fresh install: migrate service provisions the runtime role; app starts with
   runtime credentials, reads and writes, and a real `psql` probe as the runtime
   role fails CREATE TABLE, CREATE EXTENSION, CREATE ROLE and CREATE DATABASE.
2. Prepared server: extensions pre-created, runtime role without CREATE; migrate
   and app succeed; no superuser is handed to the app.
3. Existing volume: upgrade from the former single role keeps prose and keys,
   grants the runtime role, and leaves the volume intact; retiring the former role
   happens only after the app is ready and can be rolled back.
4. Dump/restore works with the privileged and runtime roles without a password in
   argv or logs.
5. Startup without a migration URL never performs DDL; a behind head is refused by
   name; `NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1` refuses a privileged runtime role.
6. `just check`, lint, the role/migration tests, the container gates and the docs
   tests pass.

## Non-goals

No PostgreSQL 19 migration, no schema change, no UI/i18n surface, no change to the
backup format. The final variable and role names are reported to the lead after
the merge for the PostgreSQL 19 plan.
