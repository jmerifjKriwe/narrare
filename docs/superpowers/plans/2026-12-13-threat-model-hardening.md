# Threat-Model Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the three verified threat-model seams — no Host validation, suffix-private cleartext key bypass, plaintext key echoed on provider creation — without changing the documented single-user trust model.

**Architecture:** Additive refusal-only changes at existing boundaries: a strict private-literal predicate beside `is_private_endpoint` in `app/kernel/network.py` selected by the two provision gates when a key is carried; deletion of one response field plus sourcing the settings key-once face from local form state; a Host check inside the existing `OriginGuard` middleware with the allowed-host set derived from the already-configured allowed origins.

**Tech Stack:** Python 3.14, FastAPI/Starlette ASGI middleware, httpx URL parsing, pytest (`just test-file`), Vitest (`just test-frontend-changed`), Playwright capability E2E (`just test-e2e-file`), Ruff/Pyright via `just check`.

**Spec:** `docs/superpowers/specs/2026-12-13-threat-model-hardening-design.md`

## Global Constraints

- No authentication/session work; `SECURITY.md:29-43` port boundary stays.
- No new environment variables; the Host allowlist is derived from `NARRE_ALLOWED_ORIGINS` plus loopback defaults.
- No DNS resolution in any request or provisioning path.
- `app/kernel/network.py:is_private_endpoint` semantics unchanged (keyless decisions, incl. its existing test matrix); `app/kernel/vendor.py:LOCAL_HOSTS` / `needs_api_key` unchanged — keyless suffix-remote endpoints keep today's missing-key refusal (owner decision 2026-12-13).
- Env LLM/embedding tier untouched (bypasses both gates by design; `docker-compose.release.yml:51-53` no-TLS-demand stays).
- Discovery `send_key` behaviour unchanged; both gates stay consistent with it.
- English in code, tests, developer docs (`SECURITY.md` included). No new user-visible strings: reuse the existing uniform refusal body `{"detail": "cross-origin request refused"}` and existing cleartext messages verbatim.
- No `NARRE_ALLOWED_ORIGINS` global poke in test conftests (`test_configuration.py:175-177` asserts exact loopback defaults).
- Commits only after the whole-branch GLM 5.4 review is green (project rule overrides per-task commit steps): one commit per seam, conventional type `fix`, real `User-visible:` lines supplied at commit time, `--trailer 'Assisted-by: OpenCode (<model>)'` on agent commits. Proposed subjects: `fix(network): refuse cleartext keys to suffix-named public hosts`, `fix(settings): stop returning provider keys on create`, `fix(api): refuse requests with a non-configured Host`.
- Native execution on the session model; final whole-branch review by `glm-5.4` (z.ai) — execution method supplied by the owner, no plan-approval round-trip.

## Review Focus

- Host header variants — missing, duplicate, uppercase, trailing dot, explicit port, bracketed IPv6, portless proxy Host — a reasonable person expects: configured equivalents pass, everything else is the uniform 403 before any handler, and no Host value reaches the log. (Task 3 tests)
- Test clients using `http://test` / `testserver` Hosts — expect: fixtures move to `localhost`, with NO production-code test-host backdoor and NO global origins env in conftest. (Task 3 sweep)
- Keyed vs keyless suffix endpoints across `base_url` **and** `models_url`, including the stored-key update path (`providers_service.py` update passes `has_key` from the stored key) — expect: suffix+key = cleartext-marked 422 on that field; keyless suffix-remote = today's missing-`api_key` refusal only; private IP literal/host.docker.internal/localhost with key still pass. (Task 1 tests)
- Provider create with no key (fake/local) — expect: 201, response has no `api_key` field at all, key-once face shows the existing no-key text and renders no empty key box. (Tasks 2 tests)
- Create flow where the (mocked) response row disagrees with what was typed — expect: the key-once face shows the typed local key, the wire response carries no plaintext (asserted in Python), grid mask unchanged. (Task 2 tests + settings E2E)

---

### Task 1: Strict private predicate for key-bearing cleartext (Seam 2)

**Files:**
- Modify: `app/kernel/network.py` — add strict predicate beside `is_private_endpoint` (keep its docstring rule: never resolves).
- Modify: `app/kernel/llm/provision.py:44,60,122-132` — import + select predicate in `endpoint_url_problem` http branch; update module docstring sentence naming the predicate.
- Modify: `app/kernel/embeddings/provision.py:53,262-275` — same selection in `gate_endpoint`.
- Test: `app/capabilities/settings/tests/test_providers.py` (reverse `test_a_private_name_endpoint_accepts_cleartext_http_with_a_key` ~L602, add strict-predicate matrix next to `test_the_private_target_check_reads_literals_and_name_suffixes` ~L618-660), `app/kernel/tests/test_llm_provision.py` (`test_the_gate_spares_a_private_target_and_a_fake` ~L129-133), embeddings cleartext cases in `app/kernel/tests/test_embedding_provision.py` / `app/capabilities/settings/tests/test_embedding_profiles.py:524`.

**Interfaces:**
- Consumes: `is_private_endpoint(host: str | None) -> bool` (unchanged), `needs_api_key(url)`, existing `here`/`has_key` plumbing in both gates.
- Produces: `is_strict_private_endpoint(host: str | None) -> bool` in `app/kernel/network.py` — private/loopback IP literal (incl. IPv4-mapped unwrap, existing `PRIVATE_NETWORKS`) or exact name in `("localhost", "host.docker.internal")`; suffix names never qualify. Token: Task 1 tests import this exact name.

- [ ] **Step 1: Write the failing tests**

In `test_llm_provision.py`: after `test_the_gate_spares_a_private_target_and_a_fake`, add `test_the_gate_refuses_a_keyed_suffix_named_cleartext_endpoint` asserting `gate_endpoint(kind="openai-chat", base_url="http://ollama.lan:11434/v1", has_key=True)` raises `ProviderProvisionRefusedError` with `cleartext_fields == ("base_url",)` and `"cleartext" in message_for("base_url")`; add `test_the_gate_refuses_a_keyed_suffix_named_cleartext_models_url` asserting `gate_endpoint(kind="openai-chat", base_url=REMOTE, has_key=True, models_url="http://lists.vendor.lan/v1/models")` raises with `cleartext_fields == ("models_url",)`; change the existing spares-test's ollama.lan line (it asserted pass with key) — remove that line there (strict behaviour now covered by the new test); add keyless pin: `gate_endpoint(kind="anthropic", base_url="http://ollama.lan:11434/v1", has_key=False)` raises with `fields == ("api_key",)` and `cleartext_fields == ()`.

In `test_providers.py`: replace `test_a_private_name_endpoint_accepts_cleartext_http_with_a_key` with `test_a_suffix_named_cleartext_endpoint_with_a_key_is_refused` posting `LAN_NAME` + `SECRET` expecting 422, detail loc `[["body","base_url"]]`, type `value_error.cleartext_refused`. Add `test_the_strict_private_check_reads_literals_and_exact_local_names` parametrized: `("192.168.1.42", True), ("127.0.0.1", True), ("::1", True), ("::ffff:192.168.1.1", True), ("localhost", True), ("host.docker.internal", True), ("ollama.lan", False), ("db.internal", False), ("printer.home.arpa", False), ("local", False), ("8.8.8.8", False), ("foo.localhost", False), ("", False), (None, False)` asserting `is_strict_private_endpoint(host) is private`.

Embeddings: in the embeddings provision test file, mirror one case: suffix `base_url` with `has_key=True` refused cleartext, private-IP literal with key passes (locate the existing public-cleartext test first; if none kernel-side, extend the settings `test_embedding_profiles.py:524` neighbour with a suffix case expecting 422 cleartext).

- [ ] **Step 2: Run tests to verify they fail**

Run: `just test-file app/kernel/tests/test_llm_provision.py`
Expected: FAIL — `ImportError`/name missing for `is_strict_private_endpoint`, and the keyed `.lan` gate case passes provisioning (no raise) today.

- [ ] **Step 3: Implement `is_strict_private_endpoint(host: str | None) -> bool` in `app/kernel/network.py`**

Factor the IP-literal half of `is_private_endpoint` into a private helper used by both predicates (no behaviour change to `is_private_endpoint` or its matrix). Strict: IP literal → private-networks check (with IPv4-mapped unwrap); else `name in ("localhost", "host.docker.internal")` after `rstrip(".").lower()`; else `False`. Docstring states the key-bearing-only purpose and the never-resolve rule.

- [ ] **Step 4: Select the predicate in both gates when a key is carried**

`llm/provision.py endpoint_url_problem` http branch becomes: refuse when `needs_api_key(url)` and not (strict if `has_key` else suffix-inclusive predicate). `embeddings/provision.py gate_endpoint` http branch likewise (it is already inside `needs_api_key(base_url)`). Update the `REMOTE_KINDS` docstring reference to name both predicates. Messages unchanged.

- [ ] **Step 5: Run tests to verify they pass**

Run: `just test-file app/kernel/tests/test_llm_provision.py` then `just test-file app/capabilities/settings/tests/test_providers.py` then the embeddings provision file touched in Step 1.
Expected: PASS (all three; settings file also re-runs the unchanged suffix matrix for `is_private_endpoint`).

- [ ] **Step 6: Record completion (commit deferred to post-review)**

Run task-done per executing-plans with the Step 5 commands; ledger `Task 1: complete`.
Expected: ledger line written; working tree holds seam-2 changes uncommitted.

### Task 2: Remove the key echo on provider create (Seam 3)

**Files:**
- Modify: `app/capabilities/settings/provider_schemas.py:229-237` — `ProviderCreated` loses `api_key` (class becomes the read shape; keep class name/one-line docstring: "The create's answer: the read shape, never the key.").
- Modify: `app/capabilities/settings/providers_service.py:189` — `create()` returns only `provider` (update return annotation/docstring if it names the tuple).
- Modify: `app/capabilities/settings/providers_routes.py:80-83` — `create_provider` returns `ProviderCreated(**_provider_masked(provider).model_dump())`; docstring drops "the full key returns once".
- Modify (frontend): `app/capabilities/settings/web/ai-rules/providersSection.tsx:97-104` — `setCreated({ name: row.name, apiKey: apiKey === "" ? null : apiKey })` from the local variable captured at submit (capture `const submittedKey = apiKey === "" ? null : apiKey` before `mutate`, use it in `onSuccess`; comments updated), `app/capabilities/settings/web/aiRulesQuery.ts:121-126` docstring ("The provider create. The returned row never carries the key; the key-once face sources the key from the form.").
- Test: `app/capabilities/settings/tests/test_providers.py:130-160,1059`, `app/capabilities/settings/web/ai-rules/AiRulesPage.test.tsx` (~L496,513-524,532,1092), `app/capabilities/settings/e2e/test_ai_rules_e2e.py:129-159` (docstring + any wire assertion).

**Interfaces:**
- Consumes: `ProviderRead` shape (unchanged), local `apiKey` state in `submitCreate`.
- Produces: create response schema without `api_key`; `ProviderService.create` returns `LLMProvider` only — its sole caller is the route above (verify by grep before changing the signature).

- [ ] **Step 1: Write the failing tests**

Python: rename `test_create_returns_the_full_key_once_and_masks_every_read_after` to `test_create_never_returns_the_key_and_masks_every_read_after`; assert `"api_key" not in created`, `created["api_key_mask"] == "sk-…cret"`, list/patch masks unchanged, stored column assertions unchanged. Fake test (~L1059): replace `assert body["api_key"] is None` with `assert "api_key" not in body`.

Frontend (`AiRulesPage.test.tsx`): mocked create replies drop `api_key` from the row (both ~L496 and ~L1092 handlers); the key-once assertions (~L513-524) stay — face must show the key the test typed into the form. This is the RED proof: today the face reads `row.api_key`, so with the field absent they fail.

E2E: update `test_the_provider_create_keeps_the_key_exactly_once` docstring to "the face shows the typed key once; the create response and every read carry no plaintext" (assertions on face/page-count/mask stand as-is).

- [ ] **Step 2: Run tests to verify they fail**

Run: `just test-file app/capabilities/settings/tests/test_providers.py` and `just test-frontend-changed`
Expected: Python FAIL (`"api_key" in created` today), frontend FAIL (face empty/absent when mock row has no `api_key`).

- [ ] **Step 3: Implement the schema/service/route/frontend changes above**

Exact edits per Files. Grep `service.create(` / `.create(payload)` first to confirm the route is the only consumer of the tuple return. Key-once face markup (`created-key`, Fertig) unchanged.

- [ ] **Step 4: Run tests to verify they pass**

Run: `just test-file app/capabilities/settings/tests/test_providers.py`; `just test-frontend-changed`; `just test-e2e-file app/capabilities/settings/e2e/test_ai_rules_e2e.py -k key_exactly_once` (adjust `-k` to the suite's selection style used by the recipe).
Expected: PASS all three (E2E proves the real-UI path: typed key shown once, mask everywhere after).

- [ ] **Step 5: Record completion (commit deferred to post-review)**

Task-done with Step 4 commands; ledger `Task 2: complete`.
Expected: ledger line; seam-3 changes uncommitted.

### Task 3: Host validation in the OriginGuard (Seam 1)

**Files:**
- Modify: `app/kernel/configuration.py` — add `hostnames_of(origins: Iterable[str]) -> frozenset[str]` and `allowed_hosts(env=None) -> frozenset[str]` ( derivation: `URL(origin).host.lower()` per normalized origin; IPv6 host unbracketed as httpx returns it) + `normalize_host_header(value: str) -> str` (httpx.URL(f"http://{value}") → `.host.lower()`, raise `ValueError` on no host/parse failure; trailing dot folded by rstrip(".") to match origin hostnames).
- Modify: `app/api/origin_guard.py` — constructor gains `allowed_hosts: Collection[str] | None = None` (None → derive from `allowed_origins` via `hostnames_of`); Host check right after the http passthrough, before `SAFE_METHODS`/absent-Origin returns; `_refuse_host` helper (uniform body, log line with method+path only, NO host value); module + class docstrings rewritten (Host only narrows, never widens Origin trust).
- Modify: `app/api/main.py:200` — `app.add_middleware(OriginGuard, allowed_origins=allowed_origins(), allowed_hosts=allowed_hosts())` + import `allowed_hosts`.
- Modify: `SECURITY.md` threat-model paragraph — insert one Host-validation sentence (allowed hostnames are exactly those of the configured origins; an unconfigured LAN IP/hostname is refused entirely, reads included). No other SECURITY.md change: the Secret-leakage bullet stays accurate without seam 3.
- Test sweep: `http://test` → `http://localhost` in all non-e2e test files (58 files counted 2026-12-13); the one `TestClient(app)` file (`app/api/conftest.py`) gets `base_url="http://localhost"`.
- Test: `app/api/test_origin_guard.py` (host matrix), `app/kernel/tests/test_configuration.py` (allowed_hosts derivation).

**Interfaces:**
- Consumes: `allowed_origins()` output (normalized origins), `normalize_origin`.
- Produces: `allowed_hosts(env=None) -> frozenset[str]`, `hostnames_of(origins) -> frozenset[str]`, `normalize_host_header(value: str) -> str`; `OriginGuard(app, allowed_origins, allowed_hosts=None)` deriving hosts when omitted (existing direct constructions keep working: tests on `https://narrare.example` derive that host from the origin set).

- [ ] **Step 1: Write the failing tests**

`test_origin_guard.py`: extend `_call` to accept the guard's transports as today (base_url `https://narrare.example` ⇒ Host `narrare.example`, already derivable). Add:
- `test_a_safe_method_refuses_a_non_configured_host` — GET with `Host: evil.example` (override via `headers={"Host": "evil.example"}` … httpx ASGI transport: pass `headers` Host explicitly; fallback: second client with `base_url="https://evil.example"`) → 403 + REFUSAL body + handler not reached.
- `test_a_write_without_an_origin_still_refuses_a_non_configured_host` — POST, no Origin, Host `evil.example` → 403.
- `test_a_missing_host_is_refused` — raw ASGI scope call without host header (construct scope dict directly, stub receive/send) → 403, handler not reached.
- `test_a_configured_host_with_any_port_is_delegated` — POST Origin `https://narrare.example`, Host `narrare.example:8443` → reached.
- `test_duplicate_host_headers_are_refused` — two Host headers → 403.
- Keep every existing test green unchanged (derivation default is what preserves them).

`test_configuration.py`: `test_allowed_hosts_are_the_origin_hostnames` — defaults == `{"127.0.0.1", "localhost"}`; with env `NARRE_ALLOWED_ORIGINS=https://Narrare.Example:8443,http://[::1]:3100` → adds `{"narrare.example", "::1"}`. `test_normalize_host_header` — `"Example.LAN:8000"→"example.lan"`, `"[::1]:3100"→"::1"`, `"narrare.example."→"narrare.example"`, `""` and `"http://x"` raise `ValueError`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `just test-file app/api/test_origin_guard.py`
Expected: FAIL — new host tests reach the handler today (no Host check exists); configuration tests fail on missing functions.

- [ ] **Step 3: Implement configuration helpers + guard + mount + SECURITY.md**

As per Files. Host extraction: `[v for n,v in scope["headers"] if n.lower()==b"host"]`; exactly one required; decode latin-1; `normalize_host_header`; compare against `self.allowed_hosts`. `_refuse_host`: warning log `host guard refused method=%r path=%r` (no host), `JSONResponse(_REFUSAL_BODY, 403)`.

- [ ] **Step 4: Sweep test fixtures to allowlisted hosts**

`grep -rln 'http://test' --include='*.py' app | grep -v '/e2e/'` → sed replace `http://test` with `http://localhost` in those files only; `app/api/conftest.py` TestClient gains base_url. Re-grep to zero. Any file that fails afterwards is fixed in this task (root cause, per CONSTRAINTS Flakes — no skips).

- [ ] **Step 5: Run tests to verify they pass**

Run: `just test-file app/api/test_origin_guard.py`; `just test-file app/kernel/tests/test_configuration.py`; `just test-file app/api/test_spa.py`; then the full fast gate `just check`; then `just verify` (affected: api/kernel/settings + frontend build).
Expected: PASS. Read gate output; a red `just check` from sweep fallout is fixed here, not deferred.

- [ ] **Step 6: Record completion (commit deferred to post-review)**

Task-done with Step 5 commands; ledger `Task 3: complete`.
Expected: ledger line; seam-1 changes uncommitted.

### Task 4: Whole-branch review, fixes, commits

**Files:**
- Review package from `scripts/review-package` (plan, spec, diff vs merge-base `main`).
- Fix pass touches only files named by accepted Critical/Important findings.

- [ ] **Step 1: Dispatch the whole-branch review**

Fresh reviewer subagent, model `zai-coding-plan/glm-5.4` (resolve exact provider/model id via the models list first; if unavailable, record the ruling and use the closest z.ai GLM), using the requesting-code-review reviewer prompt, with: review package path, this plan, the spec, Review Focus verbatim, ledger `Ruling:` lines. Reviewer is read-only.

- [ ] **Step 2: Re-grade and run the single fix pass**

Re-grade by effect (user-visible consequence), not by the reviewer's label. Critical/Important → one fix pass, each fix RED→GREEN with its named test, ledgered `Final: fixed …`. Minor → ledger `Final: minor (deferred): …` + final message. Declined items → `Final: Ruling: …`.

- [ ] **Step 3: Final gates, then commits**

Run `just check`, `just verify` (affected) and the settings E2E leg; read outputs. On green: three seam commits (subjects in Global Constraints) each with a real `User-visible:` line and trailer, plus the spec+plan docs commit (`chore(docs): …` for the moved design + this plan). No push/merge — those stay the owner's (finishing-a-development-branch handoff).
Expected: clean tree on `fix/threat-model-hardening`, commits listed in the final message with rulings + deferred minors.