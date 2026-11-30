# CSRF origin guard with explicit public origins — design

Status: approved. This is the Lane-A replacement for the over-limit Lane-B
reference diff for issue #372.

## Intent

Close the assembly-level cross-origin write vulnerability described in #372
while keeping Narrare usable locally and behind a trusted reverse proxy. The
security decision must not depend on caller-controlled `Host` or forwarded
headers.

## Owner decisions

- Trusted reverse-proxy support is in scope.
- Use an explicit allowlist of public origins, not trusted-peer/forwarded-header
  derivation.
- Keep loopback standard origins working by default; public/proxy origins are
  optional configuration.

## Goals

- Guard every state-changing HTTP method at the FastAPI assembly boundary.
- Compare a present `Origin` exactly against normalized allowed origins.
- Preserve same-origin browser writes, including the Vite dev proxy and the
  one-origin attached stack.
- Preserve non-browser/CLI requests without `Origin`.
- Refuse malformed, duplicate, `null`, or foreign origins with one uniform 403
  response that reveals no configuration detail.
- Add a browser E2E leg that proves both the proxy path and cross-origin refusal.

## Non-goals

- No CORS response-header/preflight feature; CORS is not the CSRF defense.
- No authentication redesign or capability-specific workaround.
- No trust in `Host`, `X-Forwarded-Host`, `Forwarded`, or
  `X-Forwarded-Proto` for the origin decision.
- No change to Uvicorn forwarded-peer/client-IP behavior.
- No new dependency, route, endpoint, schema, migration, or required environment
  variable.

## Constraints and existing patterns

- FastAPI is assembled in `app/api/main.py`; it currently has no middleware.
- `httpx.URL` already provides exact URL normalization and is an existing
  dependency.
- Configuration is validated at startup through
  `app/kernel/configuration.py` and the app lifespan.
- `.env.example`, release Compose, and the Unraid template are the existing
  deployment configuration surfaces.
- The E2E harness can pass the exact browser origin to spawned or attached API
  processes.

## Approaches considered

### A. Explicit allowed public origins — selected

Add optional `NARRE_ALLOWED_ORIGINS` configuration containing exact
`scheme://host[:port]` origins. Always include the loopback defaults for
`127.0.0.1` and `localhost` on ports 3100 and 8000; configured origins extend the
list. The middleware compares only the request's `Origin` header with this list.
It ignores `Host` and all forwarded headers for trust.

Trade-off: public deployments must configure their public origin. This is
optional for local use, validated fail-fast, and documented. The model works
with any proxy placement and prevents an attacker-controlled Host/Origin pair
from passing unless that exact origin was explicitly allowed.

### B. Trusted proxy peers plus forwarded headers — rejected

Reuse Uvicorn's trusted-peer settings and derive the browser-facing scheme from
forwarded headers. This duplicates a trust boundary Uvicorn already owns, must
stay synchronized across local, E2E, container, and attach startup paths, and
still leaves `Host` caller-controlled. It is not the CSRF trust anchor.

### C. Host-based same-origin guard — rejected

The frozen reference diff compared `Origin` with `Host` plus the ASGI scheme.
It fails behind common TLS proxies, depends on Host correctness, and required a
speculative Vite proxy change. The new browser E2E will determine whether any
proxy configuration change is actually needed; none is assumed now.

## Proposed behavior

- Safe methods `GET`, `HEAD`, `OPTIONS`, and `TRACE` pass through.
- Every other method is guarded, including unknown extension methods.
- A missing `Origin` remains allowed for CLI and non-browser clients.
- A present `Origin` must be one normalized allowed origin.
- More than one `Origin` header, `Origin: null`, malformed URLs, origins with
  paths/query/fragments/userinfo, unsupported schemes, and invalid ports are
  refused.
- Every refusal is HTTP 403 with the same body, for example
  `{"detail":"cross-origin request refused"}`.
- Configuration values are validated at startup; malformed configuration fails
  fast with the existing named configuration error pattern.

## Configuration and deployment

Coordinator proposal: add optional `NARRE_ALLOWED_ORIGINS` as a comma-separated
list of exact origins. Document it in `.env.example` and the deployment docs,
pass it through release Compose, and expose it in the Unraid template so proxy
deployments can configure it. Loopback defaults mean no new setting is required
for local use.

The E2E harness will set the exact web origin for its isolated port slice. The
attached one-origin mode will allow the attached browser origin explicitly.

## Tests and E2E

- API tests cover the full method matrix, same-origin acceptance, missing Origin,
  malformed/duplicate/null/foreign origins, default loopback origins, configured
  public origins, fail-fast configuration validation, and proof that forwarded
  headers do not widen trust.
- A new setup E2E test proves a same-origin write through the real Vite/API path
  succeeds and a cross-origin write is refused before the handler.
- The existing affected resolver runs all seven capability E2E suites because
  the assembly and deployment configuration are shared surfaces.

## Rollout and compatibility

Local development keeps working without configuration. Public or proxied
deployments set their exact public origin; until then browser writes fail
closed. Non-browser clients without `Origin` keep working. No data migration or
API schema change is required.

## Left to the plan

Choose the final configuration helper seam, exact default-origin constants,
middleware placement, deployment-file edits, and the smallest setup E2E test
shape. Preserve the frozen reference diff only as evidence; implementation
starts on a fresh branch.
