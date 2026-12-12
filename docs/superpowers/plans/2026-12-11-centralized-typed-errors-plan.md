# Centralized Typed Errors Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every typed domain error under `app/` carries its HTTP status and wire payload on the exception class, one FastAPI handler in `app/api/error_handlers.py` turns any `DomainError` into the response, and routers stop translating exceptions into `HTTPException` by hand.

**Architecture:** `app/kernel/errors.py` gains a framework-free `DomainError`/`CodedError` hierarchy (generalizing the `InterviewRefusalError` precedent) plus `field_refusal_detail()`. `app/api/error_handlers.py` registers a single handler for `DomainError` (Starlette walks the MRO, verified against installed starlette 1.10.0). The work ships as three sequential PRs — foundation + kernel + chat/prompts/setup, then settings + writing, then knowledge + planning + anti-regression gate — each merged green before the next starts.

**Tech Stack:** Python 3.14 · FastAPI 0.165.0 · Starlette 1.10.0 · Pydantic v2 · pytest (`just test-file`, `just check`, `just test`, `just check-generated`, `just test-e2e affected`)

**Spec:** `docs/superpowers/specs/2026-12-11-centralized-typed-errors-design.md` (read it fully before Task 1; it is the binding authority where this plan and the spec disagree)

## Global Constraints

- `app/kernel/errors.py` must never import `fastapi` or `starlette` — stdlib only (`enum.StrEnum`, `collections.abc`, `typing`). Enforced by an AST test in Task 1.
- Imports point one way: `api → capabilities → kernel`. No capability imports another capability; no file under `app/api/` imports capability error classes.
- No new `ErrorCode` enum members and no changed `ErrorCode` values (frontend `web/lib/api/errors.ts:CODE_KEY` is exhaustive; `app/api/test_capability_views.py:139-142` enforces generated-TS parity).
- Wire shapes (status, body, headers, OpenAPI schemas) stay byte-identical everywhere except Spec §5.5 items #1–#4.
- Every migrated class preserves its existing stdlib superclass via cooperative multiple inheritance (`RuntimeError`, `ValueError`, `LookupError`).
- SSE stream error frames (`chat/ask`, `writing/continuation`, `prompts/live_test` first-token failure) stay local in their routers; direct routing/input guards stay direct `HTTPException`s (Spec §5.6).
- The `ai_role`/twin Pydantic validators keep raising `ValueError` (Spec §5.4); kernel unknown-kind becomes `UnknownProviderKindError(ValueError)`, deliberately not a `DomainError`.
- Conventional commits, hidden type `refactor` for these internal changes, trailers `Assisted-by: OpenCode (<model>)` via `git commit --trailer`; no `--no-verify`, no force push. Nothing is committed before its task tests are green and read.
- Reviewer gates per task (Lane A): one implementer + one independent reviewer per task; the reviewer cannot edit/stage/commit.

## Review Focus

- **Multi-level subclass dispatch:** a grandchild error (`InterviewRefusalError` subclasses) must reach the single `DomainError` handler — a person raising `SessionClosedError` in a new route expects the coded 409 without any router code. Pinned in Task 1 (contract suite) and Task 3.
- **Dynamic status from instance state:** `EmbeddingEntryRefusedError`/`DownloadRefusedError` with `reason="unknown"` expect 404, any other reason expects 422 — same class, no router switch. Pinned in Task 2.
- **Empty-detail `NotConfiguredError` parity:** `payload()` with empty `detail` must emit `{"code": ...}` with **no** `"detail"` key (the `prompts` router today echoes the code into `detail`; Spec §5.5 #3 removes that echo). Pinned in Task 4.
- **Headers and flat bodies survive the handler:** `LiveTestRateLimitedError` must keep its `Retry-After` header; planning `SceneConflictError` must keep its flat body (no outer `"detail"` wrap). Pinned in Tasks 4 and 9.
- **Stdlib-superclass catches keep working:** code catching `except RuntimeError` / `except ValueError` / `except LookupError` (and `interviews.py` `except Exception` → `ProviderUnavailableError`) must still catch migrated errors; `UnknownProviderKindError` must NOT be intercepted as a 4xx and must surface as before (500 / wrapped 502 / `TestResult(ok=False)`). Pinned in Tasks 1, 2, 3.

---

### Task 1: Kernel primitives, central handler, contract suite

**Files:**
- Create: `app/api/error_handlers.py`
- Modify: `app/kernel/errors.py`, `app/api/main.py` (`create_app`, after the `OriginGuard` middleware line), `app/kernel/tests/test_error_codes.py`
- Test: `app/api/test_error_handlers.py` (new), `app/kernel/tests/test_error_codes.py`

**Interfaces:**
- Consumes: existing `ErrorCode`, `coded()`, `coded_detail()`, `NotConfiguredError` API.
- Produces:
  - `class DomainError(Exception)` with `status: int = 500`, `@property headers -> dict[str, str] | None`, `response_detail() -> object`, `response_body() -> dict[str, object]`
  - `class CodedError(DomainError)` with `code: ErrorCode`, `payload() -> dict[str, object]`, `response_detail() -> dict[str, object]`
  - `field_refusal_detail(fields: Sequence[str], message_for: Callable[[str], str], type_for: Callable[[str], str] | None = None) -> list[dict[str, object]]`
  - `NotConfiguredError(CodedError)` with `status = 409`, unchanged `__init__(code, detail="")` / `self.code` / `self.detail` / `payload()`
  - `error_handlers.register(app: FastAPI) -> None` and handler `_handle_domain_error(request, exc)`

- [ ] **Step 1: Write the failing contract tests**

In `app/api/test_error_handlers.py`, build a minimal FastAPI app, call `error_handlers.register(app)`, and add one route per probe error. Cover: plain `DomainError` subclass (status 404, `str(exc)` detail); `CodedError` with detail; `CodedError` with empty `str` (payload has no `"detail"` key); grandchild subclass of a `CodedError` subclass (MRO dispatch); `@property status` returning 404 vs 422 by instance attr; `headers` property emitting `Retry-After`; `response_body()` override emitting flat dict with no outer `"detail"`; plain `ValueError` subclass that is not a `DomainError` returning 500. In `app/kernel/tests/test_error_codes.py`, add the AST test asserting `app/kernel/errors.py` has no `fastapi`/`starlette` import.

- [ ] **Step 2: Run tests to verify they fail**

Run: `just test-file app/api/test_error_handlers.py && just test-file app/kernel/tests/test_error_codes.py`
Expected: FAIL (`error_handlers` module / `DomainError` not defined).

- [ ] **Step 3: Implement the primitives exactly as Spec §5.1–§5.2**

`DomainError` does not override `__init__`. `CodedError.payload()`: `coded_detail(self.code, str(self))` when `str(self)` non-empty else `coded(self.code)`. `NotConfiguredError.payload()` keeps its exact current behavior (uses `self.detail`, not `str(self)` — identical today, but keep the override so `detail=""` stays keyless). `field_refusal_detail` emits `{"loc": ["body", f], "msg": message_for(f), "type": type_for(f) if type_for else "value_error"}`. Handler: `if not isinstance(exc, DomainError): raise exc`, else `JSONResponse(status_code=exc.status, content=exc.response_body(), headers=exc.headers)`. Wire `error_handlers.register(app)` into `create_app` after `add_middleware(OriginGuard, ...)`. Update the `app/kernel/errors.py` module docstring: kernel owns base classes + shapes + codes, imports no web framework; `app/api/error_handlers.py` renders `DomainError`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `just test-file app/api/test_error_handlers.py && just test-file app/kernel/tests/test_error_codes.py && just check`
Expected: PASS (all pre-existing `test_error_codes.py` tests unchanged and green).

- [ ] **Step 5: Commit**

```bash
git add app/kernel/errors.py app/api/error_handlers.py app/api/main.py app/api/test_error_handlers.py app/kernel/tests/test_error_codes.py
git commit -m "refactor(api): central DomainError handler and kernel error base classes" --trailer "Assisted-by: OpenCode (<model>)"
```

Rebase note (fold into this task's first step before writing tests): `git fetch narrare`, merge/rebase `narrare/main` (PR #1306 moved `main.py`), and re-grep the Spec's line anchors; if any error file drifted, re-measure that file before editing.

### Task 2: Shared kernel errors + kernel dependencies + `UnknownProviderKindError`

**Files:**
- Modify: `app/kernel/secrets.py` (`KeyUnavailableError`, `NoKeyStoreError`), `app/kernel/retrieval.py` (`EmbeddingMismatchError`), `app/kernel/auth/__init__.py` (`SetupRequiredError`), `app/kernel/jobs/models.py` (`JobLaneBusyError`), `app/kernel/llm/contract.py` (`ModelDiscoveryError`, `NoEndpointError`, new `UnknownProviderKindError`), `app/kernel/llm/resolution.py:386`, `app/kernel/llm/provision.py:272`, `app/kernel/embeddings/provision.py`, `app/kernel/embeddings/download.py`, `app/kernel/prompts/registry.py` (`LiveContextMissingError`), `app/kernel/embeddings/dependency.py`, `app/kernel/updates/router.py`
- Test: `app/kernel/tests/test_llm_provision.py`, `app/kernel/tests/test_llm_streaming.py`, `app/kernel/tests/test_llm_resolution.py`, `app/kernel/tests/test_error_codes.py`, plus affected capability suites in Step 4

**Interfaces:**
- Consumes: `DomainError`, `CodedError`, `field_refusal_detail` (Task 1).
- Produces:
  - `KeyUnavailableError(CodedError, RuntimeError)`: `status = 503`, `code = ErrorCode.KEY_UNAVAILABLE`, payload = `coded_detail(code, str(self))`
  - `NoKeyStoreError(DomainError, RuntimeError)`: `status = 503`
  - `EmbeddingMismatchError(CodedError)`: `status = 409`, `code = ErrorCode.EMBEDDING_MISMATCH`, carries `.stored`/`.found`, `payload() = coded(code, stored=..., found=...)`
  - `SetupRequiredError(DomainError)`: `status = 409`, message `"setup required"`
  - `JobLaneBusyError(CodedError)`: `status = 409`, `code = ErrorCode.JOB_LANE_BUSY`, carries `.job`, `payload() = coded(code, job_id=str(self.job.id))` (match today's `job_id` fact exactly as caught in routers)
  - `ModelDiscoveryError(DomainError)`: `status = 502`; `NoEndpointError(DomainError)`: `status = 409`
  - `LiveContextMissingError(CodedError, RuntimeError)`: `status = 409`, `code = ErrorCode.NO_CONTEXT`, `payload()` preserves the sentence: `coded_detail(code, str(self))` when `str(self)` is non-empty, else `coded(code)`
  - `EmbeddingEntryRefusedError(DomainError)`: `@property status` = 404 if `reason == "unknown"` else 422; `response_detail() = self.message`
  - `DownloadRefusedError(DomainError)`: same dynamic status; `response_detail() = self.message` (verify exact attribute name in `download.py:106` before editing)
  - `EmbeddingLicenseMissingError(DomainError)`: `status = 422`, detail `{"detail": str(self), "license_id": self.license_id}`
  - `EmbeddingModelNotReadyError(DomainError)`: `status = 409`, detail `{"detail": str(self), "state": self.state, "problems": self.problems}`
  - `EmbeddingProbeFailedError(DomainError)`: `status = 422`
  - `EmbeddingProvisionRefusedError(DomainError)`: `status = 422`, `response_detail()` = `field_refusal_detail(self.fields, self.message_for, self.type_for)`
  - `UnknownProviderKindError(ValueError)` in `app/kernel/llm/contract.py` (NOT a `DomainError`)

- [ ] **Step 1: Verify current pins are green, then update the unknown-kind unit test**

Run: `just test-file app/kernel/tests/test_llm_provision.py app/kernel/tests/test_llm_streaming.py app/kernel/tests/test_llm_resolution.py`
Expected: PASS today. Change `test_llm_provision.py:495-498` to expect `UnknownProviderKindError` (still a `ValueError`); this test now fails.

- [ ] **Step 2: Run the changed test to verify it fails**

Run: `just test-file app/kernel/tests/test_llm_provision.py`
Expected: FAIL (class not defined / still bare `ValueError`).

- [ ] **Step 3: Migrate the classes and delete kernel-side translations**

Apply the Interfaces table. Replace both unknown-kind `ValueError` raises with `UnknownProviderKindError`. In `app/kernel/embeddings/dependency.py`, delete the `try/except` → `HTTPException` translations for `NotConfiguredError`, `KeyUnavailableError`, `NoEndpointError` (keep the `Depends` structure; errors propagate to the Task 1 handler). In `app/kernel/updates/router.py`, delete the two `SetupRequiredError` translations. Do not touch capability routers in this task — they still catch and translate identically until their own tasks.

- [ ] **Step 4: Run tests to verify they pass**

Run: `just test-file app/kernel/tests/test_llm_provision.py app/kernel/tests/test_llm_streaming.py app/kernel/tests/test_llm_resolution.py app/kernel/tests/test_error_codes.py`
Expected: PASS. Then: `just test-file app/capabilities/knowledge/tests/test_knowledge.py app/capabilities/knowledge/tests/test_extraction.py app/capabilities/knowledge/tests/test_consistency.py app/capabilities/settings/tests/test_embedding_catalog.py app/capabilities/setup/tests/test_download.py`
Expected: PASS with zero test edits (capability routers still translate the now-self-describing errors to the same wire shapes; `settings` still 502 until Task 6).

- [ ] **Step 5: Commit**

```bash
git add app/kernel
git commit -m "refactor(kernel): shared errors carry status and payload" --trailer "Assisted-by: OpenCode (<model>)"
```

### Task 3: `chat` migration

**Files:**
- Modify: `app/capabilities/chat/interviews.py` (`InterviewRefusalError` tree), `app/capabilities/chat/router.py` (delete `_refusal`, its imports, and 5 catch sites; keep SSE catches in `ask`)
- Test: `app/capabilities/chat/tests/test_interviews.py`, `app/capabilities/chat/tests/test_chat.py`

**Interfaces:**
- Consumes: `CodedError` (Task 1), `KeyUnavailableError`/`EmbeddingMismatchError` (Task 2).
- Produces: `InterviewRefusalError(CodedError)` keeping `status`/`code` on all 7 subclasses: `InterviewNotFoundError` 404/`NOT_FOUND`, `SessionClosedError` 409/`SESSION_CLOSED`, `InterviewValidationError` 422 + ctor code, `ExtractionFailedError` 502/`EXTRACTION_FAILED`, `ProviderUnavailableError` 502/`PROVIDER_UNAVAILABLE`, `ProviderCallError` 502/`PROVIDER_ERROR`, `PromptRefusedError` 502/`PROMPT_REFUSED`. Payload stays `coded_detail(code, str(self))`.

- [ ] **Step 1: Run the pinning tests (green before)**

Run: `just test-file app/capabilities/chat/tests/test_interviews.py app/capabilities/chat/tests/test_chat.py`
Expected: PASS. Note `test_interviews.py:1967-2001` (unknown-kind `ValueError` → 502 `provider-unavailable`) — must stay green untouched.

- [ ] **Step 2: Migrate the tree and delete `_refusal`**

Make `InterviewRefusalError` subclass `CodedError` (preserve its `__init__` signature and `status`/`code` storage exactly). Delete `_refusal` (router.py:77-79) and replace its 5 call sites (213-214, 226-227, 240-241, 274-275, 290-291) with bare propagation (remove `try/except` where the handler now answers). Keep every SSE catch in `ask` and in `chat/freechat.py` (free-chat lane stays local per Spec §5.6) (`NotConfiguredError`, `KeyUnavailableError`, `EmbeddingMismatchError` pre-stream at 150-153 now propagates — verify: that catch raises centrally-handled 409 today and must be removed, while in-stream failures stay caught). `interviews.py:844-857` `except Exception` wrap stays.

- [ ] **Step 3: Run tests to verify they pass**

Run: `just test-file app/capabilities/chat/tests/test_interviews.py app/capabilities/chat/tests/test_chat.py && just check`
Expected: PASS, zero test edits.

- [ ] **Step 4: Commit**

```bash
git add app/capabilities/chat
git commit -m "refactor(chat): interview errors answer through the central handler" --trailer "Assisted-by: OpenCode (<model>)"
```

### Task 4: `prompts` migration (incl. Spec §5.5 #3 and #4)

**Files:**
- Modify: `app/capabilities/prompts/service.py` (`PromptNotFoundError`, `PromptRefusedError`, `LiveTestRateLimitedError`), `app/capabilities/prompts/router.py` (delete `_coded`/`_errors`/`_refused` and catch sites), `app/capabilities/prompts/schemas.py` (`PromptCodedError` — only if Step 2 shows it required)
- Test: `app/capabilities/prompts/tests/test_prompts_api.py`, `app/capabilities/prompts/tests/test_prompts_preview_live.py`

**Interfaces:**
- Consumes: `DomainError`, `CodedError`, `NotConfiguredError` 409/`payload()` (Task 1), `EmbeddingMismatchError` canonical payload (Task 2).
- Produces:
  - `PromptNotFoundError(DomainError, LookupError)`: `status = 404`
  - `PromptRefusedError(DomainError)`: `status = 422`, `response_detail()` = `{"reason": self.reason, "detail": str(self)}` plus `"line"`/`"name"` only when not `None` (same key order as today)
  - `LiveTestRateLimitedError(CodedError)`: `status = 429`, `code = ErrorCode.RATE_LIMITED`, `@property headers = {"Retry-After": str(self.retry_after)}`

- [ ] **Step 1: Update the two deliberate-wire-change tests first (Spec §5.5 #3, #4)**

In `test_prompts_preview_live.py`: assert `NotConfiguredError` 409 body equals `{"detail": {"code": "<code>"}}` (no `"detail"` echo) at the `:908/:926/:941` sites; assert `EmbeddingMismatchError` 409 body equals `{"detail": {"code": "embedding-mismatch", "stored": ANY, "found": ANY}}` at the `:832` site. Check `prompts/schemas.py:164` `PromptCodedError`: if its `detail` field is required or `extra` fields are forbidden, adjust the schema in this task and note `just check-generated` in Step 4.

- [ ] **Step 2: Run tests to verify they fail**

Run: `just test-file app/capabilities/prompts/tests/test_prompts_preview_live.py`
Expected: FAIL on the #3/#4 assertions only.

- [ ] **Step 3: Migrate `prompts` errors and delete router helpers**

Apply Interfaces. Delete `_coded` (203-205), `_errors` (110-116), `_refused` (94-107) and all catch sites that raise through them (297-320). Keep the first-token stream-failure catch at 344-350 exactly as is (SSE-adjacent, Spec §5.6).

- [ ] **Step 4: Run tests to verify they pass**

Run: `just test-file app/capabilities/prompts/tests/test_prompts_api.py app/capabilities/prompts/tests/test_prompts_preview_live.py && just check`
Expected: PASS. Also update any `responses=` declarations on the touched `live_test` routes and run `just check-generated` (PASS after regeneration if declarations moved).

- [ ] **Step 5: Commit**

```bash
git add app/capabilities/prompts
git commit -m "refactor(prompts): prompt errors answer through the central handler" --trailer "Assisted-by: OpenCode (<model>)"
```

### Task 5: `setup` migration

**Files:**
- Modify: `app/capabilities/setup/service.py` (defines `AlreadySetUpError` and the custom `ConnectionRefusedError`), `app/capabilities/setup/router.py`
- Test: `app/capabilities/setup/tests/test_error_declarations.py`, `app/capabilities/setup/tests/test_setup.py`, `app/capabilities/setup/tests/test_download.py`

**Interfaces:**
- Consumes: kernel embedding errors (Task 2).
- Produces: `AlreadySetUpError(DomainError)` `status = 409`, message `"setup already complete"`; custom `ConnectionRefusedError(DomainError)` `status = 422` in `setup/service.py` for LLM/preset refusals (raised by `_prove_llm()` and `_llm_display_name()`), while only embedding-endpoint failures raise `EmbeddingProbeFailedError` (422, Task 2 class, from `_prove_embedding()` / the kernel probe).

- [ ] **Step 1: Run pinning tests (green before)**

Run: `just test-file app/capabilities/setup/tests/test_error_declarations.py app/capabilities/setup/tests/test_setup.py app/capabilities/setup/tests/test_download.py`
Expected: PASS — including `test_setup.py:175` (`ai_role` 422, unchanged by design).

- [ ] **Step 2: Migrate `setup`**

`AlreadySetUpError` → `DomainError` 409. Delete its 3 catch sites (100-101, 176-177, 208-209) and the provision/embedding/lane translations (102-140, 178-186) now answered centrally. Define the custom `ConnectionRefusedError(DomainError)` (422) in `setup/service.py` for the LLM/preset refusals (`_prove_llm()`, `_llm_display_name()`), deleting its router translation; embedding probe failures keep raising `EmbeddingProbeFailedError`.

- [ ] **Step 3: Run tests to verify they pass**

Run: `just test-file app/capabilities/setup/tests/test_error_declarations.py app/capabilities/setup/tests/test_setup.py app/capabilities/setup/tests/test_download.py && just check && just check-generated`
Expected: PASS with zero wire/test edits (OpenAPI parity is the proof).

- [ ] **Step 4: Commit (PR 1 close-out)**

```bash
git add app/capabilities/setup
git commit -m "refactor(setup): setup errors answer through the central handler" --trailer "Assisted-by: OpenCode (<model>)"
```

**PR 1 gates (after Task 5):** `just check && just test && just check-generated && just test-e2e affected` — all read, all green. Open PR 1; merge only when CI green and all review threads resolved.

### Task 6: `settings` migration (incl. Spec §5.5 #1)

**Files:**
- Modify: `app/capabilities/settings/models_service.py`, `app/capabilities/settings/providers_service.py`, `app/capabilities/settings/embedding_service.py`, `app/capabilities/settings/router.py` (delete `_refusal`, `_profile_errors`, `_provider_errors`, `_embedding_refusal`, `_embedding_errors` and catch sites), `app/capabilities/settings/tests/test_driver.py`, `app/capabilities/settings/tests/test_tasks.py`
- Test: `app/capabilities/settings/tests/test_models.py`, `test_providers.py`, `test_settings.py`, `test_embedding_catalog.py`, `test_driver.py`, `test_tasks.py`

**Interfaces:**
- Consumes: `DomainError`, `CodedError`, `field_refusal_detail` (Task 1); `KeyUnavailableError` 503 coded (Task 2).
- Produces:
  - `ProfileNotFoundError(DomainError)` 404; `ProviderNotFoundError(DomainError)` 404; `EmbeddingProfileNotFoundError(DomainError)` 404
  - `ProfileRefusedError(DomainError)` 422, detail via `field_refusal_detail(self.fields, self.message_for)` (match each class's existing `message_for`/`type_for` attrs)
  - `ProviderProvisionRefusedError(DomainError)` 422, same field-refusal shape (carries `message_for`/`type_for` today)
  - `EmbeddingProvisionRefusedError(DomainError)` 422, same
  - `OutputProfileRefusedError(CodedError)` 422/`OUTPUT_PROFILE`, payload `coded_detail(code, str(self), field="output_profile", limit=self.limit)`
  - `DefaultProfileError(CodedError)` 409/`DEFAULT_PROFILE`; `DefaultProfileRaceError(CodedError)` 409/`DEFAULT_PROFILE` (payloads `coded_detail(code, str(self))` — verify against router.py:292-295 before editing)
  - `ProviderHasModelsError(CodedError, RuntimeError)` 409/`PROVIDER_HAS_MODELS`, `models: Sequence[str] | None = None`; payload omits `models` when `None`, else `coded_detail(code, str(self), models=list(self.models))`
  - `EmbeddingSnapshotRefusedError(DomainError)` 422, detail `{"detail": str(self), "field": self.field}`
  - `EmbeddingProfileInUseError(DomainError, RuntimeError)` 409, `count: int | None = None`; detail `{"detail": str(self)}` plus `"count"` only when not `None`
  - `EmbeddingProfileActiveError(DomainError)` 409, plain sentence
  - Provider discovery: non-`DomainError` failures wrapped to `ModelDiscoveryError("model discovery failed")` (502) inside `providers_service`; `DomainError`s pass through

- [ ] **Step 1: Update the deliberate-unification tests (Spec §5.5 #1)**

`test_driver.py:217-233` and `test_tasks.py:301-310`: expect `503` and `response.json()["detail"]["code"] == "key-unavailable"` (rename `test_a_lost_provider_key_is_a_named_502` accordingly). Also update the declared 502 `SettingsErrorRead` responses for the three endpoints (`settings/router.py` `responses=`, `app/capabilities/settings/tests/test_error_declarations.py`) to the 503 coded shape and regenerate `web/lib/api/openapi.json` / `web/lib/api/schema.d.ts` in this task.

- [ ] **Step 2: Run tests to verify they fail**

Run: `just test-file app/capabilities/settings/tests/test_driver.py app/capabilities/settings/tests/test_tasks.py`
Expected: FAIL (still 502 plain).

- [ ] **Step 3: Migrate `settings` errors; delete all five helpers**

Apply Interfaces. FK backstops: catch SQLAlchemy `IntegrityError` inside `providers_service` delete and `embedding_service` delete (preferred) and raise `ProviderHasModelsError(models=None)` / `EmbeddingProfileInUseError(count=None)` — `settings/router.py` must end with no `IntegrityError`/`HTTPException` translation. Replace the `list_provider_models` catch-all (`router.py:647-649`) by the service-boundary wrap. Delete `_refusal` (248-283), `_profile_errors` (286-296), `_provider_errors` (299-316), `_embedding_refusal` (343-357), `_embedding_errors` (360-400) and every catch site.

- [ ] **Step 4: Run tests to verify they pass**

Run: `just test-file app/capabilities/settings/tests/test_models.py app/capabilities/settings/tests/test_providers.py app/capabilities/settings/tests/test_settings.py app/capabilities/settings/tests/test_embedding_catalog.py app/capabilities/settings/tests/test_driver.py app/capabilities/settings/tests/test_tasks.py app/capabilities/settings/tests/test_error_declarations.py && just check && just check-generated`
Expected: PASS (`test_settings.py:503-524` `ai_role` 422 unchanged).

- [ ] **Step 5: Commit**

```bash
git add app/capabilities/settings
git commit -m "refactor(settings): settings errors answer through the central handler" --trailer "Assisted-by: OpenCode (<model>)"
```

### Task 7: `writing` migration

**Files:**
- Modify: `app/capabilities/writing/service.py`, `app/capabilities/writing/metadata.py`, `app/capabilities/writing/router.py` (delete `_refusal` and catch sites)
- Test: `app/capabilities/writing/tests/test_chapter_management.py`, `test_scenes.py`, `test_interchange_api.py`, `test_continuation.py`

**Interfaces:**
- Consumes: `DomainError`, `CodedError`, `field_refusal_detail` (Task 1).
- Produces:
  - `NotFoundError(DomainError)` 404, default message `"not found"`; all 21 service raise sites pass the exact resource sentence currently written by routers (`"novel not found"`, `"chapter not found"`, `"scene not found"`, … — copy from each router catch site)
  - `FieldRefusedError(DomainError)` 422, detail via `field_refusal_detail(self.fields, lambda f: str(self))` shape — match `router.py:90-98` exactly (`msg` is `str(error)` for every field)
  - `TargetNotEmptyError(CodedError)` 409/`TARGET_NOT_EMPTY`, payload `coded(code, path=self.path)`
  - `OrderMismatchError(CodedError)` 409/`ORDER_MISMATCH`, new ctor kwarg `key: Literal["chapter_ids", "scene_ids"]`; payload `coded(code, **{self.key: [str(i) for i in self.current]})`; `reorder_chapters`/`reorder_scenes` in service pass `key`
  - `SceneConflictError(CodedError)` 409/`SCENE_CONFLICT`, payload `coded(code, scene=self.current.model_dump(mode="json"))` (verify `SceneRead` dump mode against `router.py:697-701` sites)
  - `ArchiveTooLargeError(DomainError)` 413; `ArchiveInvalidError(CodedError)` 422/`ARCHIVE_INVALID`, payload `coded(code, file=self.file, reason=self.reason)` (match attr names at service.py:104-115)
  - `DuplicateSeriesError(DomainError)` 409; `InvalidNovelUpdateError(DomainError)` 422 (in `metadata.py:16`)
  - `PassageNotFoundError(NotFoundError)` (writing) 404 `"passage not found"` — subclass of the migrated writing `NotFoundError`; raises pass that sentence
  - `PassageAlreadyAttachedError(DomainError)` 409 `"this passage is already attached to this scene"`

- [ ] **Step 1: Run pinning tests (green before) and add the OrderMismatch key unit test**

Run: `just test-file app/capabilities/writing/tests/test_chapter_management.py app/capabilities/writing/tests/test_scenes.py app/capabilities/writing/tests/test_interchange_api.py`
Expected: PASS. Add a service-level test: `reorder_chapters` conflict raises `OrderMismatchError` with `key == "chapter_ids"` and `reorder_scenes` with `key == "scene_ids"`. It fails until Step 3.

- [ ] **Step 2: Run the new test to verify it fails**

Run: `just test-file app/capabilities/writing/tests/test_scenes.py`
Expected: FAIL (`key` attribute missing).

- [ ] **Step 3: Migrate `writing` errors; delete `_refusal`**

Apply Interfaces. Update all 21 `NotFoundError()` sites (including the passage-subclass sites) with their router sentences and migrate `PassageAlreadyAttachedError`; delete `_refusal` (90-98), its call sites (363-364, 438-439), and the per-route catches at 153…883. Keep: SSE continuation handling (842-848) and the direct upload-size 413 at 421.

- [ ] **Step 4: Run tests to verify they pass**

Run: `just test-file app/capabilities/writing/tests/test_chapter_management.py app/capabilities/writing/tests/test_scenes.py app/capabilities/writing/tests/test_interchange_api.py app/capabilities/writing/tests/test_continuation.py && just check`
Expected: PASS, zero wire edits beyond Step 1's new unit test.

- [ ] **Step 5: Commit (PR 2 close-out)**

```bash
git add app/capabilities/writing
git commit -m "refactor(writing): writing errors answer through the central handler" --trailer "Assisted-by: OpenCode (<model>)"
```

**PR 2 gates (after Task 7):** `just check && just test && just check-generated && just test-e2e affected` — all read, all green. Open PR 2; merge only when CI green and all review threads resolved.

### Task 8: `knowledge` migration (incl. Spec §5.5 #2 and the `RelationExistsError` split)

**Files:**
- Modify: `app/capabilities/knowledge/service.py`, `app/capabilities/knowledge/router.py`
- Test: `app/capabilities/knowledge/tests/test_knowledge.py`, `test_entity_create.py`, `test_entity_crud.py`, `test_relations.py`, `test_job_lanes.py`, `test_extraction.py`, `test_consistency.py`, `test_ai_disabled_call_sites.py`

**Interfaces:**
- Consumes: `DomainError`, `CodedError` (Task 1); `JobLaneBusyError`, `KeyUnavailableError` (Task 2).
- Produces:
  - `NotFoundError(DomainError)` 404 default `"not found"`; all 24 service raise sites pass the exact router sentences (`"document not found"`, `"entity not found"`, `"relation not found"`, `"suggestion not found"`, `"finding not found"`, `"novel or chapter not found"`, … — copy per catch site)
  - `RelationExistsError(DomainError)` 409, message `"this relation exists already"`
  - `DuplicateRelationRowError(CodedError)` 422/`RELATION_DUPLICATE`, carries `.row`, payload `coded_detail(code, str(self), row=self.row)`; raised by batch validation in `create_entity` instead of `RelationExistsError`
  - `InvalidEntityUpdateError(CodedError, ValueError)` 422/`ENTITY_INVALID`, carries `.field`, payload `coded_detail(code, str(self), field=self.field)`
  - `InvalidRelationError(CodedError)` 422/`ENTITY_INVALID` with `field="relation type"` payload (verify ctor vs class-level field at service.py:132)
  - `RelationLimitError(CodedError)` 422/`RELATION_LIMIT`, payload `coded_detail(code, str(self), row=self.row)` (verify against router.py:570-574)
  - `RelationTargetInvalidError(CodedError)` 422/`RELATION_TARGET_INVALID`, payload `coded_detail(code, str(self), row=self.index)` (verify attr name at service.py:165)
  - `EmptyDocumentError(CodedError)` 422/`DOCUMENT_EMPTY`; `DocumentTooLargeError(DomainError)` 413; `NothingStaleError(DomainError)` 409; `AlreadyReviewedError(DomainError)` 409; `FindingAlreadyReviewedError(DomainError)` 409; `SelfMergeError(DomainError)` 422; `CrossNovelMergeError(DomainError)` 422

- [ ] **Step 1: Strengthen the PATCH test (Spec §5.5 #2) and run pinning suites**

In `test_entity_crud.py:138-153`, extend the existing status-only assertion to also assert `response.json()["detail"]["code"] == "entity-invalid"` and `detail["field"]` present. Run: `just test-file app/capabilities/knowledge/tests/test_entity_create.py app/capabilities/knowledge/tests/test_entity_crud.py app/capabilities/knowledge/tests/test_relations.py`
Expected: existing tests PASS today; the new PATCH body assertion FAILS (plain string today).

- [ ] **Step 2: Migrate `knowledge` errors; split `RelationExistsError`**

Apply Interfaces. `create_entity` batch path raises `DuplicateRelationRowError(row=...)`; single-relation routes keep `RelationExistsError`. Delete all knowledge router catches except the direct title/filename guard (150-152). The 11+ `NotFoundError` catch sites become propagations once service sites carry sentences. Update the knowledge `responses=` declaration for the PATCH entity 422 and its `test_error_declarations` pins, and regenerate OpenAPI artifacts, in this task.

- [ ] **Step 3: Run tests to verify they pass**

Run: `just test-file app/capabilities/knowledge/tests/test_knowledge.py app/capabilities/knowledge/tests/test_entity_create.py app/capabilities/knowledge/tests/test_entity_crud.py app/capabilities/knowledge/tests/test_relations.py app/capabilities/knowledge/tests/test_job_lanes.py app/capabilities/knowledge/tests/test_extraction.py app/capabilities/knowledge/tests/test_consistency.py app/capabilities/knowledge/tests/test_ai_disabled_call_sites.py && just check`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add app/capabilities/knowledge
git commit -m "refactor(knowledge): knowledge errors answer through the central handler" --trailer "Assisted-by: OpenCode (<model>)"
```

### Task 9: `planning` migration

**Files:**
- Modify: `app/capabilities/planning/service.py`, `app/capabilities/planning/router.py`
- Test: `app/capabilities/planning/tests/test_scene_aggregate.py` (+ planning suites run in Step 3)

**Interfaces:**
- Consumes: `DomainError` (Task 1).
- Produces:
  - `NotFoundError(DomainError)` 404 default `"not found"`; 4 service raise sites pass exact sentences (`"chapter not found"`, `"novel not found"`, `"timeline event not found"`, … per router catch sites)
  - `SceneConflictError(DomainError)` 409 — NOT `CodedError` (distinct from writing's coded class); holds `.aggregate: SceneAggregateRead`; overrides `response_body()` → `{"detail": "the chapter changed since it was read", "aggregate": <model_dump json>}` via `SceneAggregateConflictRead` (import from `planning/schemas.py` — verified cycle-free, `service.py:21-24` already imports that module)
  - `SceneRefusedError(DomainError)` 422; `TimelineRefusedError(DomainError)` 422; `StoryboardRefusedError(DomainError)` 422 (plain sentences via `str(self)`)

- [ ] **Step 1: Run pinning tests (green before)**

Run: `just test-file app/capabilities/planning/tests/test_scene_aggregate.py`
Expected: PASS, including `:292-328` flat-body assertions (`conflict["aggregate"] == winner.json()`, no outer `detail`).

- [ ] **Step 2: Migrate `planning` errors**

Apply Interfaces. Delete the 8 `NotFoundError` catches and the `SceneConflictError` `JSONResponse` construction (router.py:91-99) plus refusal catches (112-113, 125-126, 160-161, ~249-251, ~288-290).

- [ ] **Step 3: Run tests to verify they pass**

Run: `just test-file app/capabilities/planning/tests/test_scene_aggregate.py && just check`
Expected: PASS, zero test edits. (Remainder of the planning suites runs under the PR 3 full `just test` gate in Task 10.)

- [ ] **Step 4: Commit**

```bash
git add app/capabilities/planning
git commit -m "refactor(planning): planning errors answer through the central handler" --trailer "Assisted-by: OpenCode (<model>)"
```

### Task 10: Anti-regression gate + PR 3 close-out (`Closes #1256`)

**Files:**
- Modify: `app/api/test_error_handlers.py` (append AST gate)
- No production files (verification-only task)

**Interfaces:**
- Consumes: all migrated routers (Tasks 2–9).
- Produces: `test_no_router_translates_a_domain_error` — AST-parses `app/capabilities/*/router.py`, `app/kernel/embeddings/dependency.py`, `app/kernel/updates/router.py` and fails if any `ExceptHandler` body constructs/raises `HTTPException` while catching a `DomainError`/`CodedError` subclass name. Allow-list exactly the Spec §5.6 direct guards (`static_delivery.py` is out of scan scope; `jobs/router.py:61`, `writing:421`, `knowledge:150-152` are not `except` translations and must not trip the gate — if the AST shape catches them, narrow the rule to `except` blocks, do not allow-list by file).

- [ ] **Step 1: Write the failing gate test**

Add the AST test; run it against current tree. Expected: PASS immediately if Tasks 2–9 removed every translation (the gate is a regression lock, not a red-first test — note this in the commit body). If it FAILS, a straggler translation remains: fix that router in this task (migrate the missed class per Spec §5.3 migration rule) and re-run.

- [ ] **Step 2: Run the gate and the full PR 3 gate set**

Run: `just test-file app/api/test_error_handlers.py && just check && just test && just test-frontend && just check-generated && just test-e2e affected`
Expected: PASS, all output read. E2E must cover `knowledge` and `planning` legs via the affected resolver.

- [ ] **Step 3: Commit and close #1256**

```bash
git add app/api/test_error_handlers.py
git commit -m "test(api): lock routers out of hand-rolled error translation" -m "Closes #1256" --trailer "Assisted-by: OpenCode (<model>)"
```

**PR 3 gates = Step 2 set.** Open PR 3 with `Closes #1256` in the PR body as well; merge only when CI green and all review threads resolved. Whole-branch review covers Tasks 1–10 across the three PRs per Lane A.