# Security Policy

[![CodeQL](https://github.com/jmerifjKriwe/narrare/actions/workflows/codeql.yml/badge.svg)](https://github.com/jmerifjKriwe/narrare/actions/workflows/codeql.yml)
[![Scorecard](https://github.com/jmerifjKriwe/narrare/actions/workflows/scorecard.yml/badge.svg)](https://github.com/jmerifjKriwe/narrare/actions/workflows/scorecard.yml)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/16377/badge)](https://www.bestpractices.dev/projects/16377)

Narrare is a local-first application: one user, one database, on your own machine or a
server you operate. It has no accounts, no hosted service and no telemetry.

## Supported versions

Pre-1.0 and moving. Only the latest release on `main` receives security fixes.
There are no maintenance branches and no backports — the fix is the update.

## Reporting a vulnerability

Report privately through GitHub's advisory form:
<https://github.com/jmerifjKriwe/narrare/security/advisories/new>

The form is the only channel; there is no security mailbox. Please do not open a
public issue for anything exploitable.

**What to expect:** best effort, no SLA. One maintainer, alongside other work. You
get an acknowledgement once the report has been read, and an honest answer about
whether and when a fix lands. A real issue found in good faith is credited in the
advisory unless you prefer otherwise.

## Threat model

Narrare is single-tenant and self-operated: one user, one database, one instance, on
your own machine or a server you operate.

Narrare has no login; the fixed local user is not authentication. The image binds
`0.0.0.0` inside the container. The release compose file publishes the port on
`127.0.0.1` unless you set `NARRE_BIND_IP` to another address. The origin
guard refuses cross-origin browser writes and any request whose Host
hostname does not belong to the deployment's allowed origins (the loopback defaults plus
`NARRE_ALLOWED_ORIGINS`) — access by LAN IP or hostname therefore needs that
origin configured, reads included. The boundary is therefore the
API port: publish it on localhost, or restrict it with the host firewall, unless you
mean to share the instance. On a server you operate, everyone who can reach that port
has your access: keep it on a trusted network (localhost, your home network, a VPN),
and do not expose it to the internet as it is. A TLS-terminating, authenticating
reverse proxy in front of it does not replace that restriction: anyone who can reach
the backend port directly bypasses the proxy's authentication and has owner access,
so with a proxy in front the backend port must still be restricted to the proxy (and
any trusted clients you deliberately allow) — loopback-only publish when the proxy
runs directly on the host, a private network without a published backend port for
a container proxy, or firewall or security-group source restrictions for a remote proxy. The
[reverse-proxy page](docs/user/reverse-proxy.md#restrict-direct-access-to-the-backend-port)
has the procedure.

The threats Narrare is built to resist are those inside that boundary; exposure to a
hostile internet is what it does not defend against by itself.

- **Prompt injection through imported or extracted text.** Documents, chapters and
  extracted entities feed LLM prompts. Mitigations: prompts are templated and
  parameterized, never string-concatenated with untrusted input; the LLM's output is
  never executed as code or SQL; extraction results land as *suggestions* that
  require explicit user acceptance.
- **Cross-user data access.** Every user-owned row carries `user_id` and access goes
  through the scoped repository base (`app/kernel/db/base.py`). Even though today
  there is only the fixed local user, the scoping is enforced so a second tenant
  cannot be bolted on without the guard already in place.
- **SQL injection.** All queries go through SQLAlchemy ORM/parameterized statements;
  no raw SQL with interpolated values. Fuzzing (`scripts/fuzz_archive.py`) covers
  the interchange parser.
- **Secret leakage.** Keys live in the OS keyring or a Fernet-encrypted file, never
  in the database; gitleaks runs in the pre-commit hook and in CI; the
  `check_secrets.py` gate scans the full history.
- **Supply-chain compromise.** Dependencies are pinned (lockfiles, SHA-pinned
  GitHub Actions); Dependabot opens update PRs; `pip-audit` and `pnpm audit` run in
  CI; CodeQL and Scorecard scan the repository.
- **Path traversal / file handling.** Asset and upload paths are resolved against a
  fixed root and validated; the SPA catch-all (`app/api/static_delivery.py`) keeps
  unknown `/api` paths as JSON and missing bundles as 404. Note that CodeQL's
  `py/path-injection` does not treat `Path.resolve()` plus `is_relative_to` as a
  sanitizer — those alerts persist; the taint is killed instead by feeding sinks
  from a whitelist walked out of the own tree, keeping the request path a
  dictionary key only (`app/kernel/testing/vendor.py`, `_served_files`).
- **Residual copies outside the app.** Deleting a book or its runs cannot erase
  backups, dumps, snapshots or server stdout logs, nor what a cloud provider
  received. See
  [retention, deletion, and the limits of backups](docs/user/install.md#retention-deletion-and-the-limits-of-backups).
- **Denial of service.** Out of scope — a self-operated tool trusts its own user. No
  DoS-grade rate limiting is implemented; the live-test probe has a per-process 30 s
  window per user.

## Scope

In scope is Narrare's own code: the API, the web app, database access, file and asset
handling, and the behaviour of its dependencies as Narrare uses them.

Out of scope:

- **An instance you exposed.** Narrare has no login: every request is the single
  local user, so anything that can reach the API port acts as you, bypassing any
  reverse proxy in front of it. Keep it on a trusted network (localhost, your home
  network, a VPN); do not expose it to the internet as it is. With a
  TLS-terminating, authenticating reverse proxy in front, the backend port must
  still be restricted to the proxy (and any trusted clients you deliberately allow):
  loopback-only publish for a same-host proxy, firewall or security-group source
  restriction for a proxy in a separate container or on another host. See the
  [reverse-proxy page](docs/user/reverse-proxy.md#restrict-direct-access-to-the-backend-port).
- **Your model provider.** Prompts and text go to the endpoint you configured. What
  that provider does with them is between you and them.
- **Your machine or server, your Postgres, your keys in `.env`.**

## No bounty

There is no payment for reports. The credit in the advisory is what there is.
