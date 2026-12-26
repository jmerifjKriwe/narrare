# Readiness route — implementation plan

**Design:** docs/superpowers/specs/2026-12-25-readiness-design.md
**Befund:** 22 mittel, Abschnitt C (2026-12-18). Lane A, one task with two
review checkpoints: route/tests, then Compose/CI/docs + container proof.

**Models:** Implementer and reviewers on opencode-go/deepseek-v4.1-flash while
z.ai is empty (owner rule); fresh reviewer sessions; whole-branch review.

**Global constraints:** docs/_shared/CONSTRAINTS.md and TESTING.md; synthetic
secrets only; no new UI/i18n/schema; `GET /api/ready` with
`include_in_schema=False`; `/api/health` unchanged; no provider requests; no
secret/host/DB detail in 503; gates via heavy-slot where required; hooks, no
--no-verify/force; one PR against main; architecture feedback noted as pending.

## Task A — Route, timeout, origin contract and unit tests

Files: `app/api/main.py`, `app/api/test_main.py`,
`app/api/test_origin_guard.py`, new DB-free timeout/error helpers as needed.

- [ ] Red proof first: route missing/ready 503 on down/timeout, health 200
  independent of DB, 503 body without details, origin/host tests; logs in
  `.superpowers/sdd/lane6-etappe-c2/lane-a-22/`.
- [ ] Implement `GET /api/ready` (`include_in_schema=False`): `SELECT 1` over
  the runtime engine with a strict timeout, 200/503 minimal JSON, no provider
  call, behind the existing OriginGuard; keep `/api/health` unchanged.
- [ ] Unit/API tests for 200, connection failure, timeout, no-detail 503,
  health-while-down, origin/host guard; changed tests 3x green, lint, coverage
  >=80 % new production lines, `heavy-slot run "lane6-22-a" -- just check`.
  Reviewer A.

## Task B — Compose, CI container proof, docs and static pins

Files: `docker-compose.release.yml`, `Dockerfile` (comment only),
`.github/workflows/_container-gates.yml` and/or
`.github/actions/container-smoke/action.yml`,
`app/kernel/tests/test_unraid_template.py` or matching contract test,
`docs/user/install.md`, `docs/user/troubleshooting.md`, design/plan.

- [ ] Compose healthcheck switches to `/api/ready` with a bounded urlopen
  timeout and `start_period`; keep `restart: unless-stopped` with no restart on
  unhealthy; update Dockerfile comment; keep the migrated start order
  `postgres` healthy → `migrate` completed → `app`, the app's runtime-only
  credentials (`narrare_app`), `NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1`, and the
  privileged `NARRE_MIGRATION_DATABASE_URL` confined to `migrate`.
- [ ] CI container gate: start pgvector PostgreSQL, run the privileged
  `python -m app.kernel.db.migrate` command for extensions, runtime role
  `narrare_app` and schema, start the app with runtime credentials only and
  `NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1`, wait health and ready 200, cut only
  the app's DB connection, assert health 200, ready 503, same
  StartedAt/RestartCount; recover and assert ready 200 without restart; no
  provider call and no secrets in argv/logs; static pins for Compose
  healthcheck/Dockerfile comment/start order.
- [ ] Docs: health vs. readiness, unhealthy vs. restart, probe commands,
  recovery without restart; artifact pins updated; `just test-docs` and
  affected tests green; `heavy-slot run "lane6-22-b" -- just check`.
  Reviewer B.
- [ ] Whole-branch review, fix round if needed, commits with hooks/trailer,
  push, PR (body notes pending architecture feedback and, if applicable,
  relationship to Befund 21), CI/threads at the end.
