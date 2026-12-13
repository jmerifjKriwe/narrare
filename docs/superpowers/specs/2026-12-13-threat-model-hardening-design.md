# Threat-model hardening — design

Date: 2026-12-13
Status: draft for owner approval (builder check done 2026-12-13; owner decision settled 2026-12-13: preserve today's keyless-suffix refusal)
Source: verified threat-model review, 2026-12-13 (explore verification of the generated threat-model.md claims against code)

## Intent and why

The generated threat model is largely accurate, but sells by-design
trade-offs of the single-user self-hosted model as top risks and contains
several wrong details. A full verification (2026-12-13) settled every
"Unresolved" item against code. Exactly one code gap counts under the
document's own "when a finding counts" criteria, plus two cheap closures
of residual weaknesses that the current model accepts without a
principled reason:

1. No Host validation: a classic DNS-rebinding page (served on the API
   port, then rebound to 127.0.0.1) can read the API via same-origin GETs;
   writes stay blocked by the Origin guard only while the attacker's name
   is not allowlisted. `app/api/origin_guard.py` never reads Host.
2. Cleartext API key to a public host whose name ends in `.internal`,
   `.lan`, `.local` or `.home.arpa`: the private-host predicate never
   resolves DNS and treats those suffixes as private, skipping the HTTPS
   requirement for key-bearing endpoints (`app/kernel/network.py:33,52-53`,
   `app/kernel/llm/provision.py:129-132`,
   `app/kernel/embeddings/provision.py:270-273`).
3. The plaintext provider API key is returned exactly once, in the
   create-provider response (`providers_service.py:189`,
   `providers_routes.py:80-83`), although the caller just supplied it.
   No benefit, needless exposure in logs/proxies/devtools.

This change closes exactly those three seams and leaves the documented
product model (no login, port = trusted boundary, private LLM endpoints,
server-path export/import) untouched.

## Goals

- Host header validated against an allowlist derived from existing
  configuration; a non-allowlisted hostname never reaches a handler.
- A key is never sent over cleartext HTTP to a name that is merely
  suffix-private (`.lan`/`.local`/`.internal`/`.home.arpa` or bare name);
  private IP literals, loopback and exact local names keep working.
- Provider creation never returns the plaintext key.
- Documentation (`SECURITY.md`) states the new Host boundary and the
  deployment consequence (LAN-IP/hostname access may need an origin entry).

## Non-goals / anti-goals

- No authentication, sessions, or per-route authorization. The API-port
  trust boundary in `SECURITY.md:29-43` stays.
- No SSRF allowlist for user-configured provider URLs. Private/loopback
  LLM endpoints (homelab) remain a supported use.
- No DNS resolution anywhere in the request or provisioning path
  (no resolve-and-classify, no TOCTOU surface).
- No new environment variables. Host allowlist is derived from the
  existing origin configuration.
- No change to server-path export/import, multipart handling, prompt
  flows, model download, or the env LLM tier (operator-set env endpoints
  in `docker-compose.release.yml` keep their documented no-TLS-demand
  behaviour; this design does not silently tighten or loosen that path).
- Anti-goal: breaking legitimate LAN access silently. Every new
  refusal in seam 1 must be traceable to configuration the operator
  already maintains for browser writes (allowed origins), and the
  consequence is documented. (Seam 2 has no config knob by design —
  its remedy is HTTPS or an IP literal; see rejected 2C.)

## Constraints

- Stack and rules per `AGENTS.md` and `docs/_shared/CONSTRAINTS.md`;
  `SECURITY.md` remains the threat-model authority and is updated by
  this change, not contradicted by it.
- Routing: the change crosses `app/api` + `app/kernel/configuration.py`,
  `app/kernel/network.py` + LLM/embeddings provisioning, and the settings
  capability (response schema + possible frontend consumer). Per the lane
  rules this is routed as Lane A unless the coordinator's routing call
  before first dispatch says otherwise; in doubt, Lane A. One task per
  seam, E2E leg lands with the surface it proves, per standing rules.
- Existing Origin guard behaviour (unsafe methods, foreign/duplicate/
  malformed Origin -> uniform 403) is preserved; Host checking is additive.

## Approaches considered and picked

### Seam 1 — Host validation

Picked: **1A strict allowlist derived from configured origins.**
Allowed hostnames = hostnames of the loopback default origins
(`127.0.0.1`, `localhost` — `app/kernel/configuration.py:33-45`) plus the
hostnames in `NARRE_ALLOWED_ORIGINS`. Comparison is on the normalized
hostname only (lowercased, port stripped, IPv6 brackets handled); the
port is ignored so reverse-proxy deployments (Host without port behind
443) and the dev frontend port keep working.

Rejected:
- 1B DNS-names-only check (allow IP literals unconditionally): preserves
  curl-by-IP, but leaves unconfigured LAN hostnames reachable and splits
  the rule; 1A's breakage is already the price of browser writes today.
- 1C opt-in `NARRE_ALLOWED_HOSTS`, permissive default: no protection by
  default, extra config surface.

Consequences accepted with 1A (documented, not hidden):
- Browser access via an unconfigured LAN IP or hostname stops working
  entirely (reads too, not just writes). Remedy is the same origin entry
  already required for writes today; Unraid already requires an explicit
  LAN origin.
- `curl`/script access must use an allowlisted hostname or add one.
- Docker service-name access (`http://narrare:8000` from a sibling
  container) fails unless configured. No in-repo client does this
  (in-process jobs; the image carries no HEALTHCHECK, and the compose healthcheck uses loopback `127.0.0.1`, which stays allowed by default).
- IPv6 `[::1]` is not a loopback default origin today and is not added
  by this change; configuring it as an origin makes its hostname allowed.

### Seam 2 — suffix-private cleartext bypass

Picked: **2A suffixes count as private only for keyless endpoints.**
The moment a key is required/attached, cleartext HTTP is allowed only
for: private/loopback IP literals (existing network ranges in
`network.py:18-34`), `localhost`, and exact local names already trusted
(`host.docker.internal` via `LOCAL_HOSTS`, `app/kernel/vendor.py:11`).
Suffix names (`.lan`, `.local`, `.internal`, `.home.arpa`, bare names)
no longer qualify a key-bearing endpoint as private. Correction from
builder check: keyless suffix endpoints do NOT provision today either —
`needs_api_key` (`app/kernel/vendor.py:11-14`) treats only `localhost`,
`127.0.0.1`, `::1`, `host.docker.internal` as local, so
`http://ollama.lan:11434` without a key is already refused as remote
with a missing key (`app/kernel/llm/provision.py:139-141`, pinned by
`app/kernel/tests/test_llm_provision.py:109-115`); the suffix only
exempts the cleartext rule. Owner decision (2026-12-13, builder-check
"theirs" item): PRESERVE today's refusal — no `vendor.py` change,
`needs_api_key`/`LOCAL_HOSTS` unchanged. Widening was rejected because
(1) a hardening change must only narrow trust, never widen it in the
same diff; (2) reclassifying suffix names as local would also flip
Discovery `send_key` (`discovery.py:66`) and env-tier startup problems
(`openai_chat.py:142-144`) to "local" and reopen the cleartext-key
bypass through those paths; (3) no working setup uses keyless suffix
endpoints today, so preservation breaks nothing. Hostname convenience
for LAN LLMs, if ever needed, is a separate enhancement with an exact
operator host allowlist — never a suffix blanket.

Rejected:
- 2B resolve DNS and classify resolved IPs: TOCTOU (httpx re-resolves at
  fetch time), DNS failure modes in provisioning, complexity.
- 2C operator env allowlist of private hostnames: extra config surface
  for a case IP literals already cover.

### Seam 3 — key echo on provider creation

Picked: **3A remove the field entirely.** `ProviderCreated.api_key`
(schema, service return, route construction) is deleted. Reads already
return only a mask (`api_key_mask`, `providers_routes.py:33-49`).

Rejected:
- 3B return mask/hint in the create response instead: same breaking
  change, keeps a field with no information the client lacks (it just
  submitted the key; a follow-up GET yields the mask if the UI needs it).

## Design details

### Seam 1: Host guard (app/api, app/kernel/configuration.py)

- Compute the allowed-host set next to the existing origin parsing
  (`configuration.py:99-115`): hostnames from loopback defaults plus
  `NARRE_ALLOWED_ORIGINS`, normalized the same way `normalize_origin`
  normalizes hosts (lowercase; IPv6 literal kept bracket-normalized).
  Invalid origin entries already fail startup; no new failure mode.
- Extend `OriginGuard` (`app/api/origin_guard.py`): insert the Host
  check immediately after the non-http passthrough (`:41-43`), BEFORE
  the safe-method early return (`:44-47`) and the absent-Origin return
  (`:50-52`) — placing it "after the Origin checks" would leave GET,
  the exact rebinding read in seam 1, unchecked. Validate the `Host`
  header (ASGI `host` header / `:authority`) against the set,
  hostname-only comparison. Applies uniformly to all methods and paths
  (API, SPA shell, assets) — the guard is a middleware boundary,
  partial application would leave the shell servable to a rebound
  name. Missing/empty Host is refused.
- Refusals use the existing uniform 403 body, via a new refusal helper
  that logs NO host value (the existing `_refuse` logs the
  caller-controlled Origin at `:71-75` and stays unchanged for Origin
  refusals) — no oracle, no log-injection surface.
- Safe-method and absent-Origin behaviour is otherwise unchanged:
  Host is the only new condition; non-browser clients keep working
  whenever they address an allowlisted hostname.
- Test-harness consequence (builder-verified count: ~60 files). All
  import the real app with `base_url="http://test"` (Host `test`) or
  `TestClient(app)` (Host `testserver`); neither is allowlisted.
  Settlement: point those fixtures at `http://localhost` (or set
  `Host: localhost`). Do NOT set `NARRE_ALLOWED_ORIGINS` globally in
  `app/conftest.py` — `app/kernel/tests/test_configuration.py:175-177`
  asserts `allowed_origins()` is exactly the loopback defaults. The
  direct `OriginGuard(...)` construction in
  `app/api/test_origin_guard.py:43` is updated in the same task (or the
  new host-set argument gets a default). E2E already uses `127.0.0.1`
  with `NARRE_ALLOWED_ORIGINS=WEB_URL` (`app/kernel/testing/stack.py`).
- Docs: `SECURITY.md` boundary paragraph gains the Host check and the
  "an unconfigured LAN IP/hostname no longer reaches the app" note;
  compose/Unraid env comments checked for consistency (no new env).

### Seam 2: private-for-key predicate (app/kernel/network.py, provisioning)

- Split the notion in `network.py`: keep the existing suffix-inclusive
  predicate for keyless decisions; add a strict variant used only where
  a key is attached/required: private/loopback IP literal or exact local
  name (`localhost`, `host.docker.internal`, plus the existing
  loopback/IP handling incl. IPv4-mapped IPv6 unwrap at `:54-55`).
- Apply in both provisioning gates: `app/kernel/llm/provision.py`
  (`endpoint_url_problem` cleartext branch `:129-132`) and
  `app/kernel/embeddings/provision.py` (`:270-273`). The refusal message
  keeps distinguishing key-present vs key-absent as today (`:73-84`).
- Discovery `send_key` logic (`app/kernel/llm/discovery.py:61-75`) is
  not changed in behaviour; builder confirms gate and discovery remain
  consistent (discovery already refuses key-over-http for
  needs-api-key endpoints).
- Stored rows saved before this change are re-vetted at use for the
  completion/embed destination only (`from_profile` in both families):
  a legacy keyed suffix-named `base_url` refuses by name before any
  call, while its `models_url` keeps its save/discovery vetting and
  never blocks completions. The settings tasks read catches the gate
  refusal per row (reads `none`) so the provider stays visible and
  repairable in the UI.
- Env-tier endpoints (operator env, not settings profiles) are out of
  scope per Non-goals; builder verifies the env path does not route
  through the changed gate in a way that widens or narrows it silently.
- The strict predicate is one function in `network.py` called by both
  gates; `models_url` is vetted through `endpoint_url_problem`
  (`provision.py:174-179`) and is covered by the same change.
- Tests: suffix names with key refused (llm + embeddings, incl.
  `models_url` cases in `test_providers.py:618-660` /
  `test_llm_provision.py:129-133`); today's keyless-suffix behaviour
  pinned as-is per owner decision (missing-key refusal for
  suffix-remote endpoints stays, `vendor.py` untouched); private
  IP/loopback/`host.docker.internal` with key still allowed; public
  IP/name unchanged.

### Seam 3: remove key echo (settings capability)

- Delete `api_key` from `ProviderCreated`
  (`app/capabilities/settings/provider_schemas.py:229-237`), the service
  return (`providers_service.py:169-189`) and route construction
  (`providers_routes.py:80-83`). Update the documenting comment.
- Definite consumer (builder-verified, stronger than this draft first
  assumed): the settings UI renders a dedicated key-once face from the
  echo — `providersSection.tsx:104` reads `row.api_key`, rendered at
  `:363-368` (`created-key`); type in `aiRulesQuery.ts:121-132`; web
  tests and the settings E2E (`test_ai_rules_e2e.py:129-159`) assert the
  plaintext on the wire and on screen. Settlement: keep the key-once
  face, but source the displayed key from the local `apiKey` variable in
  `submitCreate` (`providersSection.tsx:97-104`) — the user just typed
  it; no plaintext on the wire, UX unchanged, E2E wording updated in the
  same task. Python tests (`test_providers.py:139,1059`) updated.
- Tests: create-provider response asserts no `api_key` field/value;
  existing read-mask behaviour unchanged.
- This is a response-schema removal in a single-user local API; noted in
  the commit's `User-visible:` line (fix type) at build time.

## Verification (build gates, per AGENTS.md)

- Targeted unit/integration: `origin_guard`/configuration tests (host
  allow/refuse matrix incl. missing Host, proxy-style portless Host,
  IPv6 configured origin), network/provision tests (seam 2 matrix),
  settings provider-create tests (seam 3).
- `just check` fast gate; the touched capabilities' existing E2E legs
  green (settings leg for seam 3 — its key-once assertions are updated
  in the same task to the local-variable sourcing; the app-wide leg
  that loads the SPA shell through a real allowed host for seam 1).
  A gate counts only when
  its output was read.
- Manual/stack proof for seam 1: request with unconfigured Hostname is
  refused before routing; configured LAN origin hostname works.

## Builder decisions left open (minor, builder settles and notes)

- Exact fixture mechanism for setting Host in ASGI tests (header vs
  base_url) — builder picks the least invasive existing pattern.
- Whether the uniform 403 body text stays byte-identical for Host
  refusals (recommendation: yes).
- Exact strict-predicate placement/naming in `network.py` and reuse
  between llm/embeddings gates.
- Settled in builder check: seam 3's UI uses the local `apiKey`
  variable; no mask field is added to the create response. A follow-up
  GET (existing mask) remains the route if any other surface needs it.

## Risks

- Seam 1 is the only behaviourally breaking seam (unconfigured
  IP/hostname access). Mitigation is documentation + the fact that
  browser writes already required the same configuration.
- Legacy keyed suffix-named stored endpoints refuse at resolution
  instead of serving, by design; the refusal names the field and the
  settings page stays loadable to repair the endpoint.
- Test-suite Host fallout could be broad; the seam-1 task includes the
  fixture sweep in its own scope, not a follow-up.