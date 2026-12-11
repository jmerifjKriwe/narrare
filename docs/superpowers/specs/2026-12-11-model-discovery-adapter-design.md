# Model discovery moves into the provider adapters — design

Issue: #1258. Origin: external architecture review of 2026-11-30, point 4.
Lane: A (two trees touched — `app/kernel/llm/` and `app/capabilities/settings/` —
and no E2E leg covers model listing today).

## Intent

`ProviderService.discover` (`app/capabilities/settings/providers_service.py:275-345`)
builds the list URL, chooses the headers per provider kind, loads the key,
withholds it cross-origin, refuses redirects and parses `data[].id`. Every
provider-wire detail sits in the settings capability, while the kernel
adapters know only how to chat. A third provider kind, or a change in how one
provider lists its models, would be a settings change.

This change moves discovery into the kernel adapters behind one new contract
operation. Behaviour is preserved exactly, with one tightening the issue
requires: `models_url` — never gated today — comes under the same endpoint
rules the settings gate applies to `base_url`.

## Today (measured at the triage commit)

- `discover` builds `provider.models_url or f"{base_url}/models"` (:310),
  loads the key when the row has key material or the endpoint needs one
  (:311-315, `needs_api_key` from `app/kernel/vendor.py`), sets
  `anthropic-version` for anthropic (:316-321), sends the credential only when
  scheme, host and port match the endpoint and the endpoint is not
  cleartext-remote (:322-330, :338-341), requests through an `httpx.AsyncClient`
  that does not follow redirects (:342-343, 30s timeout :48-49) and returns
  sorted, deduped `str(entry["id"])` values (:344-345).
- The router (`app/capabilities/settings/router.py:633-645`) maps: missing
  provider → 404, `NoEndpointError` → 409 with its message, lost key → 502
  naming the provider, everything else → logged generic 502
  `"model discovery failed"`.
- `TextProvider` (`app/kernel/llm/contract.py:192-205`) has exactly
  `describe`, `configuration_problems`, `stream`. Implementers:
  `OpenAIChatProvider` (`openai_chat.py:91`), `AnthropicMessagesProvider`
  (`anthropic_messages.py:108`), `FakeProvider` (`fake.py:589`), plus the
  `_PromptRecorder` wrapper (`app/capabilities/chat/interviews.py:203`) and
  ~20 structural test doubles.
- `adapter_for` (`app/kernel/llm/provision.py:164-203`) builds adapters from
  `kind, base_url, api_key, model`; neither adapters nor `adapter_for` know
  `models_url`. Both remote adapters already hold `base_url` (rstripped) and
  the plaintext `api_key`.
- `gate_endpoint` (`provision.py:119-161`) gates `base_url` for remote kinds:
  host required, `http` only to private endpoints, other schemes refused —
  all nested under the key-required branch. `models_url`
  (`schemas.py:483-484`) has only `max_length=500`; it is never gated.
- Route tests `app/capabilities/settings/tests/test_providers.py:890-1169`
  pin the behaviour end-to-end (URLs, headers, key withholding, redirect
  refusal, parsing, error mapping). No E2E covers listing.
- Placement history: `docs/superpowers/specs/2026-11-04-provider-presets-and-model-profiles-design.md:444-448`
  put a direct `httpx` GET in settings. This design revisits that call;
  `docs/_shared/CONSTRAINTS.md` rule 1 (shared domain lives in `app/kernel/`,
  imports point one way) supports the kernel side.

## The contract operation

`TextProvider` gains one member:

```python
async def list_models(self) -> list[str]: ...
```

No arguments: the adapter lists the models of its configured endpoint. Two
typed errors join `contract.py` beside `ModelNotFoundError`/`ProviderAuthError`:

- `ModelDiscoveryError(RuntimeError)` — the endpoint did not answer with a
  usable list (HTTP status, transport, redirect, malformed body). The cause
  is chained (`raise ... from exc`).
- `NoEndpointError(RuntimeError)` — this provider has no endpoint to list
  from. Moved out of `providers_service.py` (where it is defined today at
  :82); the service imports it from the kernel so the existing router import
  keeps working unchanged. `ProviderNotFoundError` stays settings-local: row
  lookup is the service's own concern.

Both remote adapters implement `list_models` through one shared private
helper, new file `app/kernel/llm/discovery.py`:

```python
async def fetch_model_ids(
    *, endpoint: str, models_url: str | None, api_key: str,
    credential_headers: dict[str, str], protocol_headers: dict[str, str],
    transport: httpx.AsyncTransport | None = None,
) -> list[str]: ...
```

The helper owns, once: `url = models_url or f"{endpoint}/models"`; the
credential gate (send only when scheme, host and port equal the endpoint's
and the endpoint is not cleartext-remote; never with an empty key); protocol
headers ride regardless of origin; a fresh `AsyncClient(timeout=30.0)` that
does not follow redirects; `raise_for_status()`; parsing as
`sorted({str(entry["id"]) for entry in payload["data"]})`; every failure
wrapped in `ModelDiscoveryError`. One implementation of the key-withholding
logic, because it is the security-sensitive part.

Per kind, the adapter contributes only its headers: openai-chat
`Authorization: Bearer <key>`, anthropic `x-api-key: <key>` plus
`anthropic-version: 2023-06-01`. Raw `httpx` in both adapters rather than
SDK list calls: a custom `models_url` and the origin gate need that control,
and the anthropic adapter already speaks raw `httpx`. `FakeProvider`
implements `list_models` by raising `NoEndpointError`; `_PromptRecorder`
forwards the call (a coroutine, so a plain delegation, unlike `stream`).

`adapter_for` and both remote constructors gain a trailing
`models_url: str | None = None` keyword. Chat provisioning and the probe pass
nothing; the probe stays a stream probe and its form gains no `models_url`.

Every structural implementer must grow the method or pyright strict
(includes tests, `pyproject.toml:70-95`) fails at each `ResolvedProvider`
construction. The coordinator's call: test doubles return `[]` — no test
exercises discovery through a double.

## Settings side

`discover` shrinks to row shape plus delegation: scoped lookup (404 as
today); the existing guard `kind == "fake" or not base_url` → `NoEndpointError`
(409 as today; kept verbatim so a fake row still refuses before any key load);
a stored `models_url` failing the endpoint rules → `NoEndpointError` (409,
message surfaced); the existing key-load condition unchanged (a lost key still
fails 502 by name via `KeyUnavailableError`, which propagates over the provided
key material and `needs_api_key(base_url)`); then
`adapter_for(kind=..., base_url=..., api_key=..., model="", models_url=row.models_url)`
and `await adapter.list_models()`. No URL building, headers or parsing remain
in settings; the `anthropic_messages` import goes away.

The router gains an explicit `except ModelDiscoveryError` → logged generic
502 `"model discovery failed"`, mirroring today's catch-all; 404/409/lost-key
mappings unchanged.

## The `models_url` gate

The URL-shape rules inside `gate_endpoint` are extracted into
`endpoint_url_problem(url, *, kind, field, has_key) -> tuple[str, bool] | None`
(message, is_cleartext) in `provision.py`, reusing the existing message
builders. The `base_url` branch calls it from exactly where the inline rules
run today (inside the key-required nesting), so its messages and behaviour
are byte-identical. `gate_endpoint` additionally applies the helper to
`models_url` whenever one is set, unconditionally: refusal lands in
`field_messages["models_url"]` (422 via the existing router mapping) and in
`cleartext_fields` only for the http-remote case. `create_provider` threads a
`models_url` keyword into the gate; create/update in the settings service and
the setup wizard's save path pass theirs. At discovery time the service runs
the same helper over a stored `models_url`, so rows saved before the gate
existed cannot be fetched either.

Preset `models_url` values are `https://opencode.ai/...` or `None`
(`presets.py:47-110`) and pass unchanged; vendor stand-ins are loopback
`http`, allowed as private endpoints.

## Approaches considered

- **A (chosen): `list_models` on `TextProvider`** — as above. Forces every
  present and future adapter to answer discovery; costs a stub method in
  ~20 test doubles.
- **B: a separate optional protocol** the remote adapters implement and
  settings `isinstance`-checks — smaller diff, but settings regains a
  kind-shaped branch and a third provider can silently lack discovery.
- **C: a kernel free function** `discover_models(kind, ...)` — smallest diff,
  but listing logic stays a kind-switch outside the adapters; the issue's
  point is that the adapter owns it. Rejected.

## Tests and verification

- Existing route tests (`test_providers.py:890-1169`) stay unchanged and pin
  the preserved behaviour; new cases there pin the `models_url` gate (422s at
  create, 409 for a stored bad row at discovery).
- New kernel tests (`app/kernel/tests/test_llm_model_discovery.py`) pin the
  operation per adapter: default path vs configured `models_url`, credential
  and protocol headers, origin/port/cleartext withholding (via the helper's
  transport seam), redirect refusal (exactly one request), malformed bodies,
  unreachable endpoint, fake raising `NoEndpointError`.
- Lane A requires a new E2E leg: a browser test in
  `app/capabilities/settings/e2e/` driving fetch-models against the vendor
  stand-in, landing with the settings seam.
- Gates: `just check`, `just test-file` per touched suite, `just verify`,
  the settings capability E2E. Nothing counts until its output was read.

## Non-goals

No third provider kind (#413), no frontend change, no schema or migration
(`models_url` column exists), no probe-by-discovery, no change to the chat
paths or their HTTP behaviour, no data migration for legacy rows (the
discovery-time gate covers them).

## Calls left to implementation

- Commit types: the kernel refactor stays hidden (`refactor(kernel)`); the
  observable `models_url` validation is recorded by a `feat(settings)`
  commit with a `User-visible:` line.
- Exact refusal message wording reuses the gate's existing builders; field
  key is `models_url`.