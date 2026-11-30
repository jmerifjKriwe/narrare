# CSRF Origin Guard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close issue #372 with an assembly-level origin guard that supports explicit public origins behind trusted proxies without trusting Host or forwarded headers.

**Architecture:** Kernel configuration resolves and validates an optional `NARRE_ALLOWED_ORIGINS` allowlist, always extended with loopback defaults. A pure ASGI middleware in `app/api` compares a present `Origin` against that allowlist and refuses unsafe foreign or malformed requests before routing. The E2E harness passes its exact web origin, and deployment templates expose the optional setting.

**Tech Stack:** Python 3.14, FastAPI/Starlette ASGI middleware, httpx URL normalization, pytest, Playwright, Uvicorn, Vite.

**Spec:** `docs/superpowers/specs/2026-11-29-csrf-origin-guard-design.md`

## Global Constraints

- Tests first; observe RED before production changes.
- No new dependency, route, endpoint, schema, migration, or required environment variable.
- `NARRE_ALLOWED_ORIGINS` is optional and extends the loopback defaults.
- Never use `Host`, `X-Forwarded-Host`, `Forwarded`, or `X-Forwarded-Proto` as the CSRF trust decision.
- Missing `Origin` remains allowed for CLI/non-browser clients.
- Guard every method outside `GET`, `HEAD`, `OPTIONS`, and `TRACE`.
- No CORS response-header feature, auth redesign, or capability-specific workaround.
- No commit, push, PR, or GitHub write before the independent review is green.
- Do not carry forward the frozen reference diff or its speculative Vite change.

## Review Focus

- A public HTTPS origin with an explicit/default port must normalize and match exactly.
- An unsafe request without `Origin` must still reach the handler for CLI compatibility.
- Forwarded headers from any peer must never widen or replace the allowlist decision.
- Duplicate, malformed, `null`, and foreign origins must all produce the same 403 body.
- Isolated E2E ports must receive their exact web origin, while same-origin browser writes remain green.

---

### Task 1: Origin allowlist, assembly guard, deployment config, and E2E proof

**Files:**
- Modify: `app/kernel/configuration.py`
- Modify: `app/kernel/tests/test_configuration.py`
- Create: `app/api/origin_guard.py`
- Create: `app/api/test_origin_guard.py`
- Modify: `app/api/main.py:165-191`
- Modify: `app/kernel/testing/stack.py:428-460`
- Modify: `app/capabilities/setup/e2e/test_setup_e2e.py`
- Modify: `.env.example:66-93`
- Modify: `docker-compose.release.yml:19-33`
- Modify: `deploy/unraid/narrare.xml:38-59`

**Interfaces:**
- Consumes: existing `validate_configuration() -> None`, `create_app(dist: Path | None = None) -> FastAPI`, `_environment(database: str, env: dict[str, str] | None) -> dict[str, str]`, `WEB_URL`, and the setup E2E `page: Page, stack: Stack` fixture.
- Produces:
  - `DEFAULT_ALLOWED_ORIGINS: frozenset[str]`
  - `normalize_origin(value: str) -> str`
  - `allowed_origins(env: Mapping[str, str] | None = None) -> frozenset[str]`
  - `class OriginGuard` with `__init__(self, app: ASGIApp, allowed_origins: Collection[str]) -> None` and `async __call__(self, scope: Scope, receive: Receive, send: Send) -> None`
  - Environment contract: every E2E child/attach environment contains `NARRE_ALLOWED_ORIGINS`, defaulting to `WEB_URL`, with an explicit per-stack `env` override taking precedence.

- [ ] **Step 1: Add failing configuration tests**

Add to `app/kernel/tests/test_configuration.py`:

- `test_loopback_origins_are_allowed_by_default` asserts the exact normalized defaults for `127.0.0.1` and `localhost` on ports 3100 and 8000.
- `test_configured_public_origins_extend_the_defaults` sets `NARRE_ALLOWED_ORIGINS=https://narrare.example,https://narrare.example:443` and asserts one normalized public origin plus all defaults.
- `test_malformed_allowed_origins_fail_fast` is parametrized with a path-bearing URL, unsupported scheme, userinfo, and invalid port; each raises `RuntimeError` naming `NARRE_ALLOWED_ORIGINS`.
- Extend the existing startup-validation test so `validate_configuration()` also refuses malformed origin configuration.

- [ ] **Step 2: Run the configuration tests and observe RED**

Run: `just test-file app/kernel/tests/test_configuration.py`

Expected: the new tests fail because the origin resolver/constants do not exist and startup validation does not inspect the setting.

- [ ] **Step 3: Implement origin configuration**

In `app/kernel/configuration.py`:

- Add `DEFAULT_ALLOWED_ORIGINS` as a `frozenset[str]` containing `http://127.0.0.1:3100`, `http://localhost:3100`, `http://127.0.0.1:8000`, and `http://localhost:8000`.
- Add `normalize_origin(value: str) -> str` using `httpx.URL`; require `http`/`https`, a host, no userinfo/path/query/fragment, and a valid port; normalize scheme/host case and default ports.
- Add `allowed_origins(env: Mapping[str, str] | None = None) -> frozenset[str]`; treat missing/blank as no additions, split the optional comma-separated setting, normalize every non-empty entry, and union it with the defaults.
- Call `allowed_origins()` from `validate_configuration()` so malformed configuration fails at startup with a named `RuntimeError`.

- [ ] **Step 4: Run the configuration tests and observe GREEN**

Run: `just test-file app/kernel/tests/test_configuration.py`

Expected: all configuration tests pass.

- [ ] **Step 5: Add failing middleware, assembly, and E2E tests**

Create `app/api/test_origin_guard.py` with:

- A stub ASGI app wrapped in `OriginGuard` for the method matrix: `POST`, `PUT`, `PATCH`, `DELETE`, and an unknown unsafe method refuse a foreign origin before the handler; `GET`, `HEAD`, `OPTIONS`, and `TRACE` pass.
- Same-origin acceptance and missing-Origin acceptance.
- Parametrized malformed/duplicate/`null`/foreign Origin cases asserting status 403 and exactly `{"detail":"cross-origin request refused"}`.
- A test proving `Host`, `X-Forwarded-Host`, `Forwarded`, and `X-Forwarded-Proto` cannot change the decision.
- One real `create_app()` assembly test asserting a cross-origin `POST /api/setup` is refused before route validation.

Add to `app/capabilities/setup/e2e/test_setup_e2e.py`:

- `test_a_cross_origin_setup_write_is_refused_before_the_handler(page: Page, stack: Stack) -> None` sends a request to `BASE + "/api/setup"` through the web origin with `Origin: https://evil.example` and an intentionally invalid payload; assert 403 and the uniform body. The invalid payload distinguishes guard refusal from route validation.

- [ ] **Step 6: Run the new API and E2E tests and observe RED**

Run:

```bash
just test-file app/api/test_origin_guard.py
just test-e2e-file app/capabilities/setup/e2e/test_setup_e2e.py::test_a_cross_origin_setup_write_is_refused_before_the_handler
```

Expected: API tests fail because `OriginGuard` does not exist; the E2E test fails with route validation rather than 403. Record the exact RED output.

- [ ] **Step 7: Implement the ASGI guard and mount it**

Create `app/api/origin_guard.py`:

- Implement `OriginGuard` as pure ASGI middleware.
- Read raw `origin` headers from `scope["headers"]`; missing means allow, more than one means refuse.
- Normalize a present value with `normalize_origin`; malformed values and values outside the configured set refuse.
- Return a Starlette `JSONResponse` with status 403 and the fixed detail body; otherwise delegate unchanged to the wrapped app.

In `app/api/main.py`, immediately after the `FastAPI(...)` construction and before router mounts, add:

```python
app.add_middleware(OriginGuard, allowed_origins=allowed_origins())
```

- [ ] **Step 8: Pass the exact E2E origin to spawned and attached stacks**

Modify `_environment` in `app/kernel/testing/stack.py` so both attach and spawn branches set `NARRE_ALLOWED_ORIGINS` to `WEB_URL` after inherited environment values and before explicit per-stack `env` overrides. This keeps isolated port slices and one-origin attach mode working without widening defaults.

- [ ] **Step 9: Run the new API and setup E2E tests and observe GREEN**

Run:

```bash
just test-file app/api/test_origin_guard.py
just test-file app/kernel/tests/test_configuration.py
just test-e2e-file app/capabilities/setup/e2e/test_setup_e2e.py::test_a_cross_origin_setup_write_is_refused_before_the_handler
```

Expected: all pass. Then run the whole setup E2E file once to prove existing same-origin writes still pass.

- [ ] **Step 10: Expose the optional setting in deployment surfaces**

- Add a commented `.env.example` entry showing a public origin such as `https://narrare.example` and explain that it extends the loopback defaults.
- Add `NARRE_ALLOWED_ORIGINS: ${NARRE_ALLOWED_ORIGINS-}` to `docker-compose.release.yml`.
- Add an optional, advanced, unmasked `NARRE_ALLOWED_ORIGINS` variable to `deploy/unraid/narrare.xml` with a description that names the comma-separated exact-origin format and loopback defaults.

- [ ] **Step 11: Run the full affected verification once before review**

Run: `just verify`

Read the complete output. Expected: `just check`, backend tests, frontend tests, build, and all seven E2E suites are green because the assembly and deployment files are shared surfaces. Record exact commands, counts, exit codes, and any environment-specific port choices. Do not repeat a green full run blindly.

- [ ] **Step 12: Stage the review tree and report**

Stage only the planned files, run `git diff --cached --check`, and produce Tree Hash A with `git write-tree`. Write `/home/kiesow/projects/narrare/.superpowers/sdd/1795953249257-sonarcloud-und-github-issue-backlog-workflow/task-2c-lane-a-report.md` with root cause, RED/GREEN evidence, security analysis, deployment behavior, full gate output, changed files, Tree Hash A, and concerns. Do not commit, push, create a PR, or write to GitHub.
