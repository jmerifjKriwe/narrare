# Model Discovery in the Provider Adapters Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move provider model discovery out of the settings service into the kernel provider adapters behind one new `TextProvider.list_models()` operation, preserving behaviour exactly — except that a stored `models_url` now obeys the same endpoint rules as `base_url`.

**Architecture:** `TextProvider` gains `list_models()`; both remote adapters implement it through one shared fetch helper (`app/kernel/llm/discovery.py`) that owns URL choice, the same-origin credential gate, no-redirect fetching and parsing; `FakeProvider` raises a kernel `NoEndpointError`. Settings keeps row lookup, the no-endpoint guard, key loading and the stored-`models_url` gate, then delegates to `adapter_for(..., models_url=row.models_url).list_models()`. `gate_endpoint` extracts its URL-shape rules into `endpoint_url_problem` and applies them to `models_url` at save time.

**Tech Stack:** Python 3.14, FastAPI, httpx (async), SQLAlchemy async, pytest/Vitest-free backend suites via `just test-file`, pyright strict via `just check`, Playwright E2E via `just test-e2e-file`.

**Spec:** `docs/superpowers/specs/2026-12-11-model-discovery-adapter-design.md` (issue #1258)

## Global Constraints

- Behaviour preserved exactly (pinned by `app/capabilities/settings/tests/test_providers.py:890-1169`, which must pass unmodified): sorted deduped `list[str]` of ids; `Authorization: Bearer` for openai-chat, `x-api-key` + `anthropic-version: 2023-06-01` for anthropic; credential withheld cross-origin, cross-port and over cleartext-remote, protocol header always sent; redirects not followed (302 → failure, exactly one request); 30s discovery timeout; missing provider → 404 `"provider not found"`; no endpoint → 409 with the `NoEndpointError` message; lost key → 502 naming the provider id; every other discovery failure → logged generic 502 `"model discovery failed"`.
- New gate behaviour: create/update with a `models_url` that has no host, a non-http(s) scheme, or cleartext `http` to a non-private host → 422 with field error on `models_url`; discovery against a stored row whose `models_url` fails the same rules → 409, no request made.
- `gate_endpoint` behaviour for `base_url` is byte-identical after the extraction: same nesting under the key-required branch, same messages (`_cleartext_message`, `_missing_field`), same `cleartext_fields` contents.
- No schema, migration, frontend or probe changes. `probe_provider` and its request schema gain no `models_url`.
- Pyright strict type-checks `app/` including tests; every `TextProvider` implementer (production, wrapper, test doubles) must implement `list_models`. Coordinator's call: test doubles return `[]`.
- Commits: conventional, `refactor(kernel)` hidden; the observable `models_url` validation is recorded by a `feat(settings)` commit with a `User-visible:` line, trailer `Assisted-by: OpenCode (<model>)` via `git commit --trailer`; never `--no-verify`; stage exact files only. Commit only after the task's reviewer gate is green; push to remote `narrare` after each green task group (lead pushes, implementers do not).

## Review Focus

- Credential sent to the wrong origin — cross-host, different port, or cleartext remote: the key must be withheld in all three, while `anthropic-version` still rides. Pinned by Task 1 helper tests and the existing route tests.
- A redirecting list URL followed to a second hop (carrying the key or not): must fail with exactly one request made. Pinned by Task 1.
- A legacy row with a stored cleartext-remote or malformed `models_url` fetched at discovery: must refuse with 409 before any request. Pinned by Task 2.
- A fake provider (including a fake row that carries a `base_url`) reaching key loading or a fetch instead of refusing: must 409 through the unchanged guard/`FakeProvider`. Pinned by Task 1 and the existing route test at :890.
- A list body off the wire shape (non-JSON, no `data`, `data` as object, entry without `id`): must fail as discovery failure (502 at the route), never a 500 or partial ids. Pinned by Task 1 and the existing route test at :1126.

---

### Task 1: Kernel contract and adapters own discovery

**Files:**
- Create: `app/kernel/llm/discovery.py`
- Create: `app/kernel/tests/test_llm_model_discovery.py`
- Modify: `app/kernel/llm/contract.py:151-205` (add `ModelDiscoveryError`, `NoEndpointError`, `TextProvider.list_models`)
- Modify: `app/kernel/llm/openai_chat.py` (constructor `models_url` keyword; `list_models`)
- Modify: `app/kernel/llm/anthropic_messages.py` (constructor `models_url` keyword; `list_models`)
- Modify: `app/kernel/llm/fake.py` (`FakeProvider.list_models` raising `NoEndpointError`)
- Modify: `app/kernel/llm/provision.py:164-203` (`adapter_for` gains `models_url=None`, threaded to both remote adapters)
- Modify: `app/capabilities/chat/interviews.py:203-233` (`_PromptRecorder.list_models` forwarder)
- Modify (stub `list_models` returning `[]` on every structural test double): `app/kernel/tests/test_structured.py`, `app/kernel/tests/test_llm_audit.py`, `app/kernel/tests/test_llm_resolution.py`, `app/kernel/testing/streams.py` (only if needed — `StreamProbeProvider` subclasses `FakeProvider` and inherits), `app/capabilities/chat/tests/test_interviews.py`, `app/capabilities/chat/tests/test_chat.py`, `app/capabilities/knowledge/tests/test_consistency.py`, `app/capabilities/knowledge/tests/test_extraction.py`, `app/capabilities/writing/tests/test_continuation.py`, `app/capabilities/prompts/tests/test_prompts_preview_live.py`. Find any others with `grep -rn "class .*Provider" app --include="test_*.py" app/kernel/testing` and by the pyright errors in Step 4.

**Interfaces:**
- Consumes: vendor stand-ins in `app/kernel/testing/vendor.py` (`list_vendor` and siblings — read the file and mirror how `app/kernel/tests/test_llm_openai_chat.py` / `test_llm_anthropic.py` use them); `needs_api_key` from `app/kernel/vendor.py:14-16`; `ANTHROPIC_VERSION` from `app/kernel/llm/anthropic_messages.py:36`.
- Produces: `TextProvider.list_models(self) -> list[str]` (async); `ModelDiscoveryError(RuntimeError)` and `NoEndpointError(RuntimeError)` in `app/kernel/llm/contract.py`; `fetch_model_ids(*, endpoint: str, models_url: str | None, api_key: str, credential_headers: dict[str, str], protocol_headers: dict[str, str], transport: httpx.AsyncTransport | None = None) -> list[str]` in `app/kernel/llm/discovery.py`, raising `ModelDiscoveryError`; `adapter_for(..., models_url: str | None = None)`; both remote adapter constructors accept keyword `models_url: str | None = None`.

- [ ] **Step 1: Write the failing tests**

In `app/kernel/tests/test_llm_model_discovery.py`, mirroring the stand-in patterns of the existing adapter tests, write:

```python
async def test_openai_adapter_lists_models_from_the_default_path(...)  # GET {base_url}/models; Authorization: Bearer SECRET; unsorted duplicate body -> sorted deduped ids
async def test_openai_adapter_asks_its_models_url_when_configured(...)  # models_url asked exactly once; {base}/models never asked
async def test_anthropic_adapter_lists_models_with_its_headers(...)     # x-api-key + anthropic-version: 2023-06-01; no Authorization
async def test_the_fake_provider_has_no_endpoint_to_list(...)           # FakeProvider().list_models() raises NoEndpointError
```

Plus direct `fetch_model_ids` tests using an `httpx.MockTransport` handler that records requests:

```python
async def test_fetch_withholds_the_credential_cross_origin(...)
async def test_fetch_withholds_the_credential_on_a_different_port(...)
async def test_fetch_withholds_the_credential_over_remote_http(...)   # endpoint http://203.0.113.10, models_url same origin; transport sees no credential header
async def test_fetch_sends_the_protocol_header_cross_origin(...)      # anthropic-version present even when credential withheld
async def test_fetch_sends_no_credential_for_a_keyless_endpoint(...)  # api_key="" same-origin -> no credential header
async def test_a_redirect_is_a_discovery_failure_not_a_follow(...)    # handler replies 302; raises ModelDiscoveryError; exactly 1 recorded request
async def test_a_list_body_off_the_wire_shape_is_a_discovery_failure(...)  # parametrize: non-JSON, {}, {"data": {}}, {"data": [{"name": "x"}]} -> ModelDiscoveryError
async def test_an_unreachable_endpoint_is_a_discovery_failure(...)    # transport raises httpx.ConnectError -> ModelDiscoveryError with __cause__ set
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/kernel/tests/test_llm_model_discovery.py`
Expected: FAIL — `list_models`/`fetch_model_ids` do not exist yet.

- [ ] **Step 3: Implement**

In `contract.py`, after `ProviderAuthError` (:167-174), add `ModelDiscoveryError(RuntimeError)` and `NoEndpointError(RuntimeError)` with one-line docstrings, and add to the protocol after `stream` (:203):

```python
async def list_models(self) -> list[str]:
    """List the models the configured endpoint offers."""
    ...
```

Create `app/kernel/llm/discovery.py` with `fetch_model_ids` exactly as in Interfaces. Semantics, in order: `url = models_url or f"{endpoint}/models"`; compute same-origin by comparing `httpx.URL(url)` with `httpx.URL(endpoint)` on scheme, host and port; `send_key` is same-origin and not (`url.scheme == "http"` and `needs_api_key(endpoint)`) and `api_key` non-empty; headers start from `protocol_headers`, updated with `credential_headers` only when `send_key`; one `httpx.AsyncClient(timeout=30.0, transport=transport)` (never pass `follow_redirects=True`); `response.raise_for_status()`; parse `sorted({str(entry["id"]) for entry in response.json()["data"]})`; wrap any `Exception` from the request/parse block as `raise ModelDiscoveryError("model discovery failed") from exc` (do not catch `ModelDiscoveryError` itself, do not catch `BaseException`).

In both adapter constructors add trailing keyword `models_url: str | None = None` and store it. Add `list_models` to each adapter delegating to `fetch_model_ids(endpoint=self.base_url, models_url=self.models_url, api_key=self.api_key, ...)`: openai credential `{"Authorization": f"Bearer {self.api_key}"}` if `self.api_key` else `{}`, protocol `{}`; anthropic credential `{"x-api-key": self.api_key}` if `self.api_key` else `{}`, protocol `{"anthropic-version": ANTHROPIC_VERSION}`.

`FakeProvider.list_models` raises `NoEndpointError("the fake provider has no endpoint")`.

`adapter_for`: add `models_url: str | None = None` after `temperature_default`; pass `models_url=models_url` into both remote constructors; the fake branch unchanged.

`_PromptRecorder`: add `async def list_models(self) -> list[str]: return await self.provider.list_models()` beside the other forwarders.

Test doubles: add to each double class

```python
async def list_models(self) -> list[str]:
    return []
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `just test-file app/kernel/tests/test_llm_model_discovery.py` → PASS.
Run: `just test-file app/kernel/tests/test_llm_openai_chat.py`, `just test-file app/kernel/tests/test_llm_anthropic.py`, `just test-file app/kernel/tests/test_llm_audit.py`, `just test-file app/kernel/tests/test_llm_resolution.py`, `just test-file app/kernel/tests/test_structured.py` → PASS.
Run: `just test-file app/capabilities/chat/tests/test_interviews.py` → PASS.
Run: `just check` → pyright must pass (this is what flushes out any missed double; add stubs until clean, touching test files only).

- [ ] **Step 5: Commit**

```bash
git add app/kernel/llm/contract.py app/kernel/llm/discovery.py app/kernel/llm/openai_chat.py app/kernel/llm/anthropic_messages.py app/kernel/llm/fake.py app/kernel/llm/provision.py app/kernel/tests/test_llm_model_discovery.py app/capabilities/chat/interviews.py <stub files>
git commit --trailer "Assisted-by: OpenCode (<implementer-model>)" -m "refactor(kernel): move model discovery into the provider adapters"
```

Note: types of `NoEndpointError` in `app/capabilities/settings/providers_service.py:82` still exist in Task 1; Task 2 replaces it with the kernel class. Do not touch settings in this task.

---

### Task 2: Settings delegates; `models_url` comes under the endpoint gate; E2E leg

**Files:**
- Modify: `app/kernel/llm/provision.py` (`endpoint_url_problem` extraction; `gate_endpoint` gains `models_url` handling; `create_provider` threads `models_url`)
- Modify: `app/capabilities/settings/providers_service.py` (delete local `NoEndpointError`, import from `app.kernel.llm.contract`; `create`/`update` pass `models_url` to the gate; `discover` rewritten to delegate; stored-`models_url` runtime check)
- Modify: `app/capabilities/settings/router.py:633-645` (explicit `ModelDiscoveryError` handler → logged 502 `"model discovery failed"`)
- Modify: `app/capabilities/setup/service.py:216` (save path passes its `models_url` into `create_provider`)
- Modify: `app/capabilities/settings/tests/test_providers.py` (new gate cases; existing discovery block :890-1169 unchanged)
- Create: `app/capabilities/settings/e2e/test_provider_models_e2e.py`

**Interfaces:**
- Consumes (Task 1): `adapter_for(kind, base_url, api_key, model, models_url=...)`; `adapter.list_models()`; `ModelDiscoveryError`; kernel `NoEndpointError`; `load_key`/`KeyUnavailableError` from `app.kernel.secrets` as today.
- Produces: `endpoint_url_problem(url: str, *, kind: str, field: str, has_key: bool) -> tuple[str, bool] | None` in `app/kernel/llm/provision.py` — returns `(message, is_cleartext)` or `None`; `gate_endpoint(..., models_url: str | None = None)`; `create_provider(..., models_url: str | None = None)` threaded to the gate. Router import of `NoEndpointError` from `providers_service` keeps working (the service imports the kernel class into its namespace); do not change that import line.

- [ ] **Step 1: Write the failing tests**

In `test_providers.py`, mirroring the existing provider-create/gate tests in that file, add:

```python
def test_create_refuses_a_cleartext_remote_models_url(...)       # base https remote + models_url http://8.8.8.8/v1/models -> 422, "models_url" among field errors
def test_create_refuses_a_models_url_without_a_host(...)         # models_url "models" (no host) -> 422 models_url
def test_create_refuses_a_models_url_with_a_foreign_scheme(...)  # models_url ftp://127.0.0.1/models -> 422 models_url
def test_create_accepts_https_and_private_http_models_urls(...)  # https://8.8.8.8/v1/models and http://127.0.0.1:1234/models -> 201
def test_discovery_refuses_a_stored_cleartext_remote_models_url(...)  # create with https models_url, then set the row's models_url to http://8.8.8.8/v1/models directly (repo/session, mirroring how this file seeds rows); GET models -> 409 and the stand-in recorded no discovery request
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `just test-file app/capabilities/settings/tests/test_providers.py`
Expected: the new gate cases FAIL (today `models_url` is ungated); the existing discovery block still passes.

- [ ] **Step 3: Implement the gate in `provision.py`**

Read `gate_endpoint` (:119-161) and `_cleartext_message`/`_missing_field` first. Extract the shape rules at :146-154 into:

```python
def endpoint_url_problem(url: str, *, kind: str, field: str, has_key: bool) -> tuple[str, bool] | None:
    parsed = httpx.URL(url)
    if not parsed.host:
        return _missing_field(kind, field), False
    if parsed.scheme == "http":
        if not is_private_endpoint(parsed.host):
            return _cleartext_message(kind, has_key=has_key), True
        return None
    if parsed.scheme != "https":
        return _missing_field(kind, field), False
    return None
```

(Adjust to the actual `_missing_field` signature you find; messages for `field="base_url"` must reproduce today's strings exactly.) Replace the inline block at :146-154 with a call inside the same `elif needs_api_key(base_url)` branch: `problem = endpoint_url_problem(base_url, kind=kind, field="base_url", has_key=has_key)`; on a problem set `messages["base_url"]` and append `"base_url"` to `cleartext_fields` iff the flag is set. Behaviour for `base_url` unchanged.

Add keyword `models_url: str | None = None` to `gate_endpoint`. After the `base_url` handling (still inside the remote-kinds flow, after the :137 early return), when `models_url` is truthy: `problem = endpoint_url_problem(models_url, kind=kind, field="models_url", has_key=has_key)`; on a problem set `messages["models_url"]` and append `"models_url"` to `cleartext_fields` iff cleartext. The existing raise at :155-161 stays the single refusal exit.

`create_provider`: add the same trailing `models_url: str | None = None` keyword and pass it to its `gate_endpoint` call. Thread from callers: settings `create` (:144-153) and `update` (:186-196) pass the input's `models_url`; setup save (`app/capabilities/setup/service.py:216`) passes the DTO's `models_url`. `probe_provider` unchanged.

- [ ] **Step 4: Rewrite `discover` and the router mapping**

In `providers_service.py`: delete the local `NoEndpointError` class (:82-89 area); import `NoEndpointError` from `app.kernel.llm.contract`. Remove now-unused imports the rewrite orphans (check with pyright: the `ANTHROPIC_VERSION` import at :28 goes; keep `httpx`/`needs_api_key` only if still used elsewhere in the file).

New `discover` body, in order:

```python
provider = await self._providers().get(provider_id)  # missing -> ProviderNotFoundError, as today
if provider.kind == "fake" or not provider.base_url:
    raise NoEndpointError(...)  # same message as today
if provider.models_url:
    problem = endpoint_url_problem(provider.models_url, kind=provider.kind, field="models_url", has_key=bool(provider.api_key) or provider.api_key_hint is not None)
    if problem is not None:
        raise NoEndpointError(problem[0])
api_key = load_key(provider.id, provider.api_key) if provider.api_key or provider.api_key_hint is not None or needs_api_key(provider.base_url) else ""
adapter = adapter_for(kind=provider.kind, base_url=provider.base_url, api_key=api_key, model="", models_url=provider.models_url)
return await adapter.list_models()
```

`adapter_for` raising `ValueError` for an unknown kind and `ModelDiscoveryError` from the adapter propagate unchanged (the router's handlers below cover the second; DB kinds are schema-constrained, as today). In `router.py` add `ModelDiscoveryError` to the contract imports and an `except ModelDiscoveryError` clause beside the existing ones: `logger.exception(...)` then `HTTPException(502, "model discovery failed")`, mirroring the generic branch at :643-645. Keep the generic branch.

- [ ] **Step 5: Run the settings tests**

Run: `just test-file app/capabilities/settings/tests/test_providers.py` → all PASS, including the untouched discovery block.
Run the setup-side provider creation tests (`just test-file` on the setup service/schema test files that cover the :216 save path — find them via `grep -rln create_provider app --include="test_*.py"`) → PASS.

- [ ] **Step 6: Add the E2E leg**

Read `app/capabilities/settings/e2e/test_ai_rules_e2e.py` and the E2E harness it uses (fixtures, how the app is seeded, whether the vendor stand-in from `app/kernel/testing/vendor.py` is reachable from E2E). Find the frontend fetch-models control in the settings provider panel (`grep -rn "models" web/src --include="*.tsx" | grep -i provider` or the settings components). Write `test_provider_models_e2e.py`: create/seed a provider whose `base_url` points at the stand-in, open the provider settings UI, trigger fetch-models, assert the stand-in's model ids are offered (following the existing tests' locale/fixture discipline — E2E contexts repeat locale `de-DE`). Do not invent new harness infrastructure; if the stand-in genuinely cannot be reached from the E2E harness, stop and report that as a blocker instead of weakening the leg.

Run: `just test-e2e-file app/capabilities/settings/e2e/test_provider_models_e2e.py` → PASS. Also run the neighbouring `test_ai_rules_e2e.py` to confirm no harness breakage.

- [ ] **Step 7: Commit**

```bash
git add app/kernel/llm/provision.py app/capabilities/settings/providers_service.py app/capabilities/settings/router.py app/capabilities/setup/service.py app/capabilities/settings/tests/test_providers.py app/capabilities/settings/e2e/test_provider_models_e2e.py
git commit --trailer "Assisted-by: OpenCode (<implementer-model>)" -m "refactor(settings): delegate model discovery to the adapters and gate models_url"
```

---

### Task 3: Whole-branch verification

**Files:** none (verification only; fixes, if any, go through the owning task's implementer/reviewer loop).

- [ ] **Step 1: Run the gates**

Run: `just check` → exit 0 (read the output).
Run: `just verify` → the suites this change touches (kernel LLM, settings, setup, chat interviews) green.
Run: `just test-e2e-file app/capabilities/settings/e2e/test_provider_models_e2e.py` and `just test-e2e-file app/capabilities/settings/e2e/test_ai_rules_e2e.py` → PASS.
Run: `git diff main...HEAD --stat` — every touched file must be in the plan's file lists (plus this plan/spec); anything else is scope creep to explain or revert.

- [ ] **Step 2: Push**

`git push narrare refactor/1258-model-discovery-adapter` (remote is named `narrare`, never force-push, never `--no-verify`). The lead pushes after each green task group; this step is the final push of record.