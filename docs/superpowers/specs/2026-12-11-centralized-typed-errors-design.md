# Centralized Typed Error Handling — Design

**Issue:** [#1256 — Typed errors become responses in each router by hand, not in one place](https://github.com/jmerifjKriwe/narrare/issues/1256)
**Origin:** External architecture review of 2026-11-30, point 10
**Lane:** Lane A (multi-capability architectural change touching `app/kernel`, `app/api`, and all seven capabilities; no new user-visible surface)
**Baseline measured:** Worktree HEAD `42841ee90`; `narrare/main` at `97ff766e3` (includes PR #1306 / #1260 + #1257, which extracted `app/api/static_delivery.py` and `app/kernel/startup.py` from `app/api/main.py`). Rebase/merge onto latest `narrare/main` before PR 1 begins.

---

## 1. Intent and Why

Today, `app/kernel/errors.py` defines `ErrorCode` (34 members), `NotConfiguredError`, and the wire-shape builders `coded()` / `coded_detail()`, while `app/api/main.py` registers **zero** FastAPI exception handlers. Every capability router catches domain exceptions by hand and translates them into `HTTPException` (or `JSONResponse`), totalling **63 distinct exception classes** (70 counting the seven concrete `InterviewRefusalError` subclasses individually; the two writing passage classes added on `main` after the design baseline are included, see §5.3) and **~195 `HTTPException` raise/construct sites** across 11 files.

This creates three recurring failure modes:

1. **Duplicated translation:** shared kernel errors (`NotConfiguredError`, `SetupRequiredError`, `JobLaneBusyError`, `KeyUnavailableError`, `NoKeyStoreError`, `EmbeddingMismatchError`, `EmbeddingEntryRefusedError`, `DownloadRefusedError`) are re-translated across multiple routers.
2. **Silent drift across routes:** the same domain exception returns incompatible HTTP statuses and body shapes depending on which router caught it — e.g. `KeyUnavailableError` is a plain `502` in `settings`, a coded `503` in `knowledge`/`prompts`/`kernel`, and an SSE frame in `chat`/`writing`; `RelationExistsError` is a `409` in single-relation routes and a coded `422` in batch entity creation; `InvalidEntityUpdateError` is a coded `422` on `POST` and a plain `422` on `PATCH`; `EmbeddingMismatchError` carries `{stored, found}` in `knowledge`/`chat` and `detail` in `prompts`.
3. **High friction for new errors:** adding a typed error or reusing one in a second route requires editing both the service and every router that reaches it.

**Goal:** Adding a new typed domain error means defining the exception class (carrying its status and payload shape) and raising it in service code — with **zero** changes in routers, the central error handler, or `app/api/main.py`.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- Introduce a framework-free base hierarchy (`DomainError`, `CodedError`) and a shared 422 field-refusal builder (`field_refusal_detail`) in `app/kernel/errors.py`.
- Register a single FastAPI exception handler in a dedicated module `app/api/error_handlers.py`, wired via one call `error_handlers.register(app)` in `app/api/main.py:create_app`.
- Migrate every typed domain exception caught and translated by any router or kernel dependency across `app/kernel` and all seven capabilities (`chat`, `knowledge`, `planning`, `prompts`, `settings`, `setup`, `writing`) so routers let them propagate instead of translating them into `HTTPException`.
- Resolve the three `ValueError` stand-ins named in #1256 cleanly and honestly according to their actual semantics.
- Keep existing wire response shapes, headers, and OpenAPI schemas intact — except for four explicitly listed, strictly unifying improvements (§5.5).
- Ship in three small, sequential, green PRs with honest interim state on `main`.

### Non-Goals
- Adding new `ErrorCode` enum members or changing existing `ErrorCode` string values (the frontend `web/lib/api/errors.ts:CODE_KEY` is exhaustive over `ErrorCode`, and `app/api/test_capability_views.py:139-142` enforces `web/lib/generated/errorCodes.ts` parity).
- Turning SSE stream error frames (`chat/ask`, `writing/continuation`, `prompts/live_test` first-token failure) into HTTP exception responses — SSE returns `200 text/event-stream` and emits `event: error` frames.
- Replacing direct request-shape/routing `HTTPException` guards that do not translate a domain exception (`app/api/static_delivery.py` static 404s, `app/kernel/jobs/router.py:61` job-not-found, `writing/router.py:421` upload size guard, `knowledge/router.py:150-152` empty title/filename guard).
- Changing `app/api/main.py` structure beyond adding `error_handlers.register(app)` (PR #1306 / #1260 already split `main.py` on `main`).
- Adding a new synthetic browser E2E leg (Owner decision, 2026-12-11 — see §6).

### Anti-Goals
- **No web-framework imports in `app/kernel/errors.py`:** `DomainError` carries a plain `int` status and pure-Python dicts/headers; `app/kernel/errors.py` must never import `fastapi` or `starlette`.
- **No cross-capability imports:** capabilities remain strictly isolated (`api → capabilities → kernel`); no central file in `app/api/` imports capability error classes.
- **No fake `ErrorCode`s on uncoded errors:** errors that today return plain sentences, field-refusal lists, or uncoded structured dicts stay uncoded (`DomainError`, not `CodedError`), avoiding unnecessary frontend i18n churn.
- **No route-specific status overrides on one class:** if two routes genuinely mean different domain failures, they get distinct exception classes rather than route-conditional status maps.

---

## 3. Constraints

1. **Architecture boundaries** (`docs/_shared/CONSTRAINTS.md:9-10, 75-77`; `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md:170-177, 437-441`): one capability per folder, one-way imports `api → capabilities → kernel`, no capability imports another, no central registry of capability internals.
2. **Kernel framework independence** (`app/kernel/errors.py:5-7`): `app/kernel/errors.py` imports only the Python standard library.
3. **Frontend wire contract** (`web/lib/api/errors.ts:55-64, 91-126`): `wireCode` reads `{"detail": {"code": ...}}` (or bare `{"code": ...}`); `CODE_KEY` is an exhaustive `Record<ErrorCode, MessageKey>`.
4. **Generated-artifact and OpenAPI gates** (`app/api/test_capability_views.py:139-142`, `app/api/test_openapi_doc.py:17-21`, `app/capabilities/setup/tests/test_error_declarations.py:82-92`, `just check-generated`): committed `errorCodes.ts`, `openapi.json`, and `schema.d.ts` must stay in sync, and every `setup` error response must validate against its OpenAPI-declared schema.
5. **Runtime dispatch verified** (installed `fastapi 0.165.0`, `starlette 1.10.0`): `starlette/_exception_handler.py:16-20` (`_lookup_exception_handler`) walks `type(exc).__mro__`. Registering one handler on `DomainError` catches every direct subclass, `CodedError` subclass, and deeper subclass (such as the `InterviewRefusalError` tree) automatically.
6. **Cooperative exception superclasses:** several existing domain errors inherit from stdlib exception types (`RuntimeError`, `ValueError`, `LookupError` — e.g. `KeyUnavailableError(RuntimeError)`, `ProviderHasModelsError(RuntimeError)`, `EmbeddingProfileInUseError(RuntimeError)`, `InvalidEntityUpdateError(ValueError)`, `PromptNotFoundError(LookupError)`). Every migrated class preserves its existing stdlib superclass via cooperative multiple inheritance (`class PromptNotFoundError(DomainError, LookupError): ...`, `class KeyUnavailableError(CodedError, RuntimeError): ...`) so existing `except` clauses and unit tests keep working.

---

## 4. Approaches Considered

| Approach | How it works | Trade-offs | Verdict |
|---|---|---|---|
| **1. Self-describing `DomainError` / `CodedError` hierarchy + one API handler (Recommended & Selected)** | Kernel defines `DomainError` (`status: int`, `headers`, `response_detail()`, `response_body()`) and `CodedError(DomainError)` (`code: ErrorCode`, `payload()`). `app/api/error_handlers.py` registers one FastAPI handler for `DomainError`. Generalizes the existing `InterviewRefusalError` precedent (`app/capabilities/chat/interviews.py:129-185`). | Places an HTTP status `int` on domain error classes, slightly blurring transport vs. domain purity. Gains zero-boilerplate addition of future errors (no registry, no router edits, no `api → capability` imports) and keeps `app/kernel/errors.py` 100% framework-free. | **Selected** |
| **2. Pure API-layer status registry** | Domain errors stay status-free; `app/api/error_handlers.py` maintains a `dict[type[Exception], ...]` mapping every error class to status and serializer. | Strictest layer purity, but violates the spirit of "no central registry" (architecture spec :170-172), forces `app/api/` to import 61 classes from capability service modules, and turns every new typed error into a multi-file edit. | Rejected |
| **3. Centralize only already-coded shared kernel errors** | Register a handler only for `CodedError` / shared kernel errors; leave uncoded 404/409/422/field-refusal translations in routers. | Smallest diff and zero body changes, but leaves ~36 error classes and all planning/settings/writing refusal helpers hand-translated in routers — fails to close #1256's trigger for the next new error. | Rejected |

**Decision (Owner, 2026-12-11):** Approach 1 — self-describing `DomainError` / `CodedError` hierarchy in `app/kernel/errors.py`, single handler registration in `app/api/error_handlers.py`, conflicts unified per class rather than preserved per route, and differentiated handling of the `ValueError` stand-ins.

---

## 5. Detailed Design

### 5.1 Kernel Primitives (`app/kernel/errors.py`)

`app/kernel/errors.py` imports only stdlib (`enum.StrEnum`, `collections.abc`, `typing`). Its module docstring is updated to explain that the kernel owns the error base classes, the wire-shape builders, and the closed `ErrorCode` vocabulary without importing any web framework, while `app/api/error_handlers.py` turns any `DomainError` into a `JSONResponse`.

```python
class DomainError(Exception):
    """Base class for domain failures that map directly to an HTTP response.

    Subclasses declare ``status`` as an int class attribute (or override it as
    a property when the status depends on instance state, e.g. 404 vs. 422).
    """

    status: int = 500  # concrete subclasses must declare an explicit 4xx/5xx status

    @property
    def headers(self) -> dict[str, str] | None:
        return None

    def response_detail(self) -> object:
        return str(self)

    def response_body(self) -> dict[str, object]:
        return {"detail": self.response_detail()}
```

Notes on `DomainError`:
- `DomainError` does **not** override `__init__`, so cooperative multiple inheritance (`class Foo(DomainError, RuntimeError): ...`, `class Bar(DomainError, LookupError): ...`) flows cleanly through `super().__init__(...)` with valid C3 MRO.
- Default `response_body()` wraps `response_detail()` in `{"detail": ...}` — identical to FastAPI's `HTTPException(detail=...)`.
- Plain-sentence errors (`NotFoundError`, `SetupRequiredError`, `AlreadySetUpError`, `NoKeyStoreError`, `ArchiveTooLargeError`, `PromptNotFoundError`, etc.) inherit `DomainError` (plus any existing stdlib superclass) and set `status = 404` / `409` / `413` / `422` / `502` / `503`.
- Errors with a flat top-level JSON body (specifically `planning`'s `SceneConflictError`) override `response_body()` directly.
- Errors with HTTP response headers (specifically `prompts`'s `LiveTestRateLimitedError`) override `@property def headers`.

```python
class CodedError(DomainError):
    """A DomainError whose wire detail carries a closed ErrorCode."""

    code: ErrorCode

    def payload(self) -> dict[str, object]:
        detail = str(self)
        if detail:
            return coded_detail(self.code, detail)
        return coded(self.code)

    def response_detail(self) -> dict[str, object]:
        return self.payload()
```

Notes on `CodedError`:
- `NotConfiguredError(CodedError)` keeps its exact public API (`__init__(self, code: ErrorCode, detail: str = "")`, `self.code`, `self.detail`, `payload()` returning `coded_detail` when `self.detail` is non-empty else `coded(self.code)`), and sets `status = 409`. Existing SSE callers (`chat/router.py`) and `app/kernel/tests/test_error_codes.py:35-38` continue to use `error.payload()` and `error.code` unchanged.
- `CodedError` subclasses that emit facts without a `"detail"` key (`JobLaneBusyError`, `EmbeddingMismatchError`, `TargetNotEmptyError`, `OrderMismatchError`, writing `SceneConflictError`, `ArchiveInvalidError`, `RelationLimitError`, `RelationTargetInvalidError`) override `payload()` to call `coded(self.code, ...)`. `LiveContextMissingError` is the exception to the facts-only shape: its `payload()` preserves its sentence — `coded_detail(self.code, str(self))` when `str(self)` is non-empty, else `coded(self.code)` — because every raise site carries the assembly's sentence and the pre-migration `prompts` catch emitted it as `detail`.
- `CodedError` subclasses that emit a detail sentence plus optional facts (`KeyUnavailableError`, `DefaultProfileError`, `DefaultProfileRaceError`, `OutputProfileRefusedError`, `ProviderHasModelsError`, `LiveTestRateLimitedError`, `EmptyDocumentError`, `InvalidEntityUpdateError`, `InvalidRelationError`, `DuplicateRelationRowError`, `InterviewRefusalError` tree) use default `payload()` or override it with `coded_detail(self.code, str(self), ...)`.

Shared 422 field-refusal helper in `app/kernel/errors.py`:

```python
def field_refusal_detail(
    fields: Sequence[str],
    message_for: Callable[[str], str],
    type_for: Callable[[str], str] | None = None,
) -> list[dict[str, object]]:
    """Build the FastAPI-shaped 422 field-error list shared by refusal errors."""
    return [
        {
            "loc": ["body", field],
            "msg": message_for(field),
            "type": type_for(field) if type_for is not None else "value_error",
        }
        for field in fields
    ]
```

This replaces the duplicated field-list builders in `settings/router.py` (`_refusal`, `_embedding_refusal`) and `writing/router.py` (`_refusal`).

### 5.2 Central Handler Registration (`app/api/error_handlers.py` and `app/api/main.py`)

Create `app/api/error_handlers.py` (mirroring `app/api/static_delivery.py:mount(app, dist)`):

```python
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.kernel.errors import DomainError


async def _handle_domain_error(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DomainError):
        raise exc
    return JSONResponse(
        status_code=exc.status,
        content=exc.response_body(),
        headers=exc.headers,
    )


def register(app: FastAPI) -> None:
    """Register the single FastAPI handler for every DomainError subclass."""
    app.add_exception_handler(DomainError, _handle_domain_error)
```

In `app/api/main.py:create_app`, add one line right after `app.add_middleware(OriginGuard, ...)`:

```python
error_handlers.register(app)
```

- Uses `if not isinstance(exc, DomainError): raise exc` rather than `assert` so ruff's `S101` rule stays clean and type checkers narrow `exc` safely.
- Expected `DomainError` responses produce clean JSON responses with no spurious 500 traceback logs, matching today's `HTTPException` behavior. Unhandled exceptions (including `UnknownProviderKindError`) propagate normally to Starlette's `ServerErrorMiddleware`.

### 5.3 Migration Rule and Resolution of Non-Uniform / Special Error Classes

**Authoritative migration rule (Design call):** Migrate **every** typed domain exception caught and translated into an HTTP response by any router (`app/capabilities/*/router.py`, `app/kernel/updates/router.py`) or kernel dependency (`app/kernel/embeddings/dependency.py`) — enumerated directly from the codebase in each PR and verified by PR 3's anti-regression AST gate, not limited to named examples below. Each migrated class preserves its exact current wire status, body, headers, and stdlib exception superclass (`RuntimeError`, `ValueError`, `LookupError`, etc.), except for the four explicit unifications in §5.5.

Every exception class whose current router translations vary across routes, carry route-supplied text, share a name across capabilities, or use special shapes is settled explicitly here:

| Class | Current inconsistency / special shape | Target design |
|---|---|---|
| Bare `NotFoundError` in `writing/service.py` (×21 on current `main`), `knowledge/service.py` (×24), `planning/service.py` (×6) | Services raise `NotFoundError()` with no message; routers write resource-specific 404 sentences (`"scene not found"`, `"entity not found"`, `"timeline event not found"`, …) | **Owner decision (2026-12-11):** Keep one `NotFoundError(DomainError)` (`status = 404`, default message `"not found"`) per capability; update the 51 service raise sites to pass today's exact resource sentence (`raise NotFoundError("scene not found")`, etc.). Zero wire changes. |
| `PromptNotFoundError` (`prompts/service.py:103`) | Subclasses `LookupError`; translated to 404 plain sentence | **`DomainError, LookupError`, `status = 404`** (preserves `LookupError` per Constraint 6). Zero wire changes. |
| `AlreadySetUpError` (`setup`) | Translated to 409 plain `"setup already complete"` at 3 sites in `setup/router.py` | **`DomainError`, `status = 409`**, default message `"setup already complete"`. Zero wire changes. |
| `KeyUnavailableError` (`kernel/secrets.py:45`) | 502 plain in `settings`; 503 coded in `knowledge`, `prompts`, `kernel/embeddings/dependency.py`; SSE frame in `chat`, `writing`; wrapped to 502 `provider-unavailable` in `chat/interviews.py` | **`CodedError, RuntimeError`, `status = 503`, `code = ErrorCode.KEY_UNAVAILABLE`**. Intentional unification: `settings` routes switch from plain 502 to coded 503 (§5.5 #1). `chat`/`writing` SSE generators and `chat/interviews.py` keep their local catches. `kernel/embeddings/dependency.py` drops its translation entirely. |
| `EmbeddingMismatchError` (`kernel/retrieval.py:24`) | 409 `coded(EMBEDDING_MISMATCH, stored, found)` in `knowledge` and `chat`; 409 `coded_detail(EMBEDDING_MISMATCH, str(error))` in `prompts/router.py:314` | **Design call:** **`CodedError`, `status = 409`, `code = ErrorCode.EMBEDDING_MISMATCH`**, `payload()` returns `coded(self.code, stored=self.stored, found=self.found)`. Intentional unification: `prompts/router.py:314` switches to canonical `{code, stored, found}` matching `knowledge` and `chat` (§5.5 #4). |
| `RelationExistsError` (`knowledge/service.py:136`) | 409 plain in `accept_suggestion`, `add_relation`, `update_relation`; 422 coded `relation-duplicate` with `row` in `create_entity` | **Split into two classes:** `RelationExistsError(DomainError)` (`status = 409`, plain `"this relation exists already"`) for single-relation conflicts, and `DuplicateRelationRowError(CodedError)` (`status = 422`, `code = ErrorCode.RELATION_DUPLICATE`, `row`) raised by batch validation in `create_entity`. Zero wire changes. |
| `InvalidEntityUpdateError` (`knowledge/service.py:111`) | 422 coded `entity-invalid` + `field` in `create_entity`; 422 plain string in `update_entity` (PATCH) | **`CodedError, ValueError`, `status = 422`, `code = ErrorCode.ENTITY_INVALID`**, `payload()` emits `coded_detail(self.code, str(self), field=self.field)`. Intentional unification on PATCH (§5.5 #2). |
| `NotConfiguredError` (`kernel/errors.py:58`) | 409 `payload()` everywhere except `prompts/router.py:297` (`_coded(409, code, str(error))`) and `chat/router.py` SSE | **`CodedError`, `status = 409`**, keeps `payload()`. `prompts/router.py` drops its catch (§5.5 #3 on empty-detail parity); `chat/router.py` SSE keeps its local catch; `kernel/embeddings/dependency.py` drops its catch. |
| `EmbeddingEntryRefusedError` (`kernel/embeddings/provision.py:280`) & `DownloadRefusedError` (`kernel/embeddings/download.py:106`) | `reason == "unknown"` → 404 plain `message`, else 422 plain `message` (duplicated in `settings` and `setup`) | **`DomainError`** with `@property def status(self) -> int: return 404 if self.reason == "unknown" else 422` and `response_detail()` returning `self.message`. Zero wire changes. |
| `OrderMismatchError` (`writing/service.py:84`) | 409 `coded(ORDER_MISMATCH, chapter_ids=...)` in chapter reorder vs `scene_ids=...` in scene reorder | **`CodedError`, `status = 409`, `code = ErrorCode.ORDER_MISMATCH`**; constructor adds `key: Literal["chapter_ids", "scene_ids"]` passed by `reorder_chapters` / `reorder_scenes` in `writing/service.py`; `payload()` returns `coded(self.code, **{self.key: [str(i) for i in self.current]})`. Zero wire changes. |
| `SceneConflictError` — **`writing`** (`writing/service.py:94`) | 409 `{"detail": {"code": "scene-conflict", "scene": <SceneRead dict>}}` (coded, wrapped in `detail`) | **`CodedError`, `status = 409`, `code = ErrorCode.SCENE_CONFLICT`**, `payload()` returns `coded(self.code, scene=self.current.model_dump(mode="json"))`. Distinct from `planning`'s same-named class below. Zero wire changes. |
| `SceneConflictError` — **`planning`** (`planning/service.py:55`) | 409 flat `JSONResponse` (`{"detail": "...", "aggregate": {...}}`, **no** outer `detail`) | **`DomainError`, `status = 409`**; overrides `response_body()` to return `SceneAggregateConflictRead(detail=str(self), aggregate=self.aggregate).model_dump(mode="json")`. Verified cycle-free (`planning/service.py` already imports `planning/schemas.py`, a leaf module). Zero wire changes. |
| `LiveTestRateLimitedError` (`prompts/service.py:89`) | 429 coded `rate-limited` + `Retry-After` header | **`CodedError`, `status = 429`, `code = ErrorCode.RATE_LIMITED`**, overrides `@property def headers` → `{"Retry-After": str(self.retry_after)}`. Zero wire changes. |
| `PromptRefusedError` (`prompts/service.py:107`) | 422 `{"detail": {"reason": ..., "detail": ...[, "line": ...][, "name": ...]}}` | **`DomainError`, `status = 422`**, overrides `response_detail()` to build the exact dict (same key insertion order pinned by `test_prompts_api.py:251,268,283`). Zero wire changes. |
| `ProviderHasModelsError` (`settings/providers_service.py:73`) & `EmbeddingProfileInUseError` (`settings/embedding_service.py:106`) + FK `IntegrityError` backstops | Service errors carry `models` / `count`; router FK `IntegrityError` backstops (`settings/router.py:606-617`, `:985-995`) construct `HTTPException` without `models` / `count` | Make `models: Sequence[str] | None = None` on `ProviderHasModelsError(CodedError, RuntimeError)` (`status = 409`, `code = PROVIDER_HAS_MODELS`) and `count: int | None = None` on `EmbeddingProfileInUseError(DomainError, RuntimeError)` (`status = 409`). Omit `models` / `count` from payload when `None`. Translate SQLAlchemy `IntegrityError` to these errors so `settings/router.py` constructs no `HTTPException`. Zero wire changes. |
| `OutputProfileRefusedError` (`settings/models_service.py:73`) | 422 `coded_detail(OUTPUT_PROFILE, str(error), field="output_profile", limit=error.limit)` | **`CodedError`, `status = 422`, `code = ErrorCode.OUTPUT_PROFILE`** with `payload()` returning `coded_detail(self.code, str(self), field="output_profile", limit=self.limit)`. Zero wire changes. |
| `ProfileRefusedError`, `ProviderProvisionRefusedError`, `EmbeddingProvisionRefusedError`, `FieldRefusedError` | 422 field-error list via `_refusal` / `_embedding_refusal` helpers | **`DomainError`, `status = 422`**, `response_detail()` calls `field_refusal_detail(...)`. Zero wire changes. |
| `EmbeddingSnapshotRefusedError`, `EmbeddingLicenseMissingError`, `EmbeddingModelNotReadyError` | 422/409 uncoded dicts (`{detail, field}`, `{detail, license_id}`, `{detail, state, problems}`) | **`DomainError`** (`status = 422` / `422` / `409`), `response_detail()` returns the exact dict. Zero wire changes. |
| `PassageNotFoundError` (`writing/service.py:80`, subclass of writing `NotFoundError`; added on `main` after the design baseline) | 404 plain `"passage not found"` at `writing/router.py:843, 871` (raises at service.py:1290, 1322, 1366) | Keep subclassing the migrated writing `NotFoundError(DomainError)` (`status = 404`); raises pass `"passage not found"` (or the subclass defaults its message to it). Zero wire changes. |
| `PassageAlreadyAttachedError` (`writing/service.py:87`; added on `main` after the design baseline) | 409 plain `"this passage is already attached to this scene"` at `writing/router.py:845` | **`DomainError`, `status = 409`**, message as today. Zero wire changes. |
| `InterviewRefusalError` (`chat/interviews.py:142-187` on current `main`, 7 concrete subclasses) | Already carries `status` and `code`, translated by `chat/router.py:_refusal` | Subclass **`CodedError`**; keep existing `status` and `code` class/instance attributes across all seven subclasses (`InterviewNotFoundError`, `SessionClosedError`, `InterviewValidationError`, `ExtractionFailedError`, `ProviderUnavailableError`, `ProviderCallError`, `PromptRefusedError`); delete `_refusal` and its 5 catch sites in `chat/router.py`. Zero wire changes. |
| `ConnectionRefusedError` (custom class in `setup/service.py:80`, not the builtin) | Router translated the service's LLM/preset refusals to a 422 plain sentence; embedding-endpoint probe failures answered as the same 422 sentence | **`DomainError`, `status = 422`** in `setup/service.py`, raised by `_prove_llm()` (the language model did not answer) and `_llm_display_name()` (unknown preset) so LLM/preset refusals keep their plain 422 sentence. Only embedding-endpoint failures raise the kernel's `EmbeddingProbeFailedError` (`DomainError`, `status = 422`, from `_prove_embedding()` / the kernel probe). Zero wire changes. |
| `settings/router.py:647-649` (`list_provider_models` catch-all) | Router catches `Exception` and raises `502 "model discovery failed"` | Wrap unexpected non-`DomainError` adapter failures into `ModelDiscoveryError("model discovery failed")` (`DomainError`, `status = 502`) inside `providers_service` discovery (letting `DomainError` subclasses like `KeyUnavailableError` and `NoEndpointError` pass through). Zero wire changes. |

### 5.4 The Three `ValueError` Stand-Ins

1. **Kernel unknown provider kind (`app/kernel/llm/resolution.py:386-389` and `app/kernel/llm/provision.py:272`):**
   - Replace both bare `ValueError` raises with **`UnknownProviderKindError(ValueError)`** defined in `app/kernel/llm/contract.py` (alongside `PROVIDER_KINDS`, `ModelDiscoveryError`, and `NoEndpointError`).
   - It is deliberately **not** a `DomainError`: unknown kinds are already rejected at the HTTP boundary by request schemas (`settings/schemas.py:471`, `setup/schemas.py:134`), so reaching either kernel site is an internal persistence/invariant corruption, not a client refusal.
   - Inheriting from `ValueError` preserves: (a) `app/kernel/tests/test_llm_provision.py:495-498` (`pytest.raises(ValueError)`), (b) `interviews.py:844-857` wrapping into `ProviderUnavailableError` (`502 provider-unavailable`), (c) `models_service.py:456-465` returning `TestResult(ok=False)`, (d) stream `error_code()` mapping to `"unknown"`, and (e) standard 500 handling if unhandled.
2. **Unknown `ai_role` (`app/capabilities/settings/schemas.py:352-358`, and its twin validators in `app/capabilities/setup/schemas.py:134,144,152`):**
   - **Stays `ValueError`.** Inside a Pydantic v2 `@field_validator`, only `ValueError`, `AssertionError`, and `PydanticCustomError` are collected into `RequestValidationError` (which FastAPI renders as 422 with `loc: ["body", "ai_role"]`, pinned by `test_settings.py:503-524` and `test_setup.py:175`). Raising a custom non-`ValueError` exception would bypass Pydantic validation and turn a 422 into a 500, and the central `DomainError` handler would never see a valid Pydantic validation error anyway.

### 5.5 Deliberate Wire Changes (Complete List)

Exactly four endpoints/groups change response shape; all other ~190+ sites keep byte-identical status, body, and headers:

> **Scope note:** "exactly four" scopes to router-translated endpoints. Two latent internal conversions also change their answer, where BASE answered with an unhandled 500 and HEAD answers centrally: the writing prompts live-assembly `NotFoundError` (`writing/prompts.py:584`, `_assemble_live` re-reading the scene's chapter; now 404 `scene not found`) and the knowledge accept-suggestion `InvalidRelationError` (`knowledge/service.py:834`, `_resolve_proposals` validating a proposed relation type; now 422). Neither was translated by a router at BASE, so neither counts among the four.

1. **`settings` `KeyUnavailableError` (`GET /api/settings/providers/{id}/models`, `GET /api/settings/tasks`, `GET /api/settings/driver`):**
   - Before: `502 {"detail": "<sentence>"}`
   - After: `503 {"detail": {"code": "key-unavailable", "detail": "<sentence>"}}`
   - Why: aligns `settings` with `knowledge`, `prompts`, and `kernel/embeddings/dependency.py` under one canonical `KeyUnavailableError` status/code.
   - Verified impact: `web/` never calls `/api/settings/driver`, `/api/settings/tasks`, or `/models`; `web/lib/api/errors.ts:104` already maps `"key-unavailable"` to `"errors.keyUnavailable"`. Two backend tests are updated in PR 2 (`app/capabilities/settings/tests/test_driver.py`, `app/capabilities/settings/tests/test_tasks.py`). Blast radius expanded on current `main`: the three endpoints now declare `502 SettingsErrorRead` in OpenAPI (`web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`, pinned by `app/capabilities/settings/tests/test_error_declarations.py`) — the `responses=` declarations, generated artifacts, and declaration tests move to the 503 coded shape in the same task.
2. **`knowledge` `InvalidEntityUpdateError` on `PATCH /api/novels/{novel_id}/entities/{entity_id}` (`update_entity`):**
   - Before: `422 {"detail": "<sentence>"}`
   - After: `422 {"detail": {"code": "entity-invalid", "detail": "<sentence>", "field": "<field>"}}`
   - Why: aligns `PATCH` with `POST /entities` (`create_entity`) on the same `InvalidEntityUpdateError` class.
   - Verified impact: `knowledge/tests/test_entity_crud.py:138-153` asserts only `status_code == 422`; no web test pins a plain string; `web/lib/api/errors.ts` already handles coded `entity-invalid`. The PATCH 422 declaration in `web/lib/api/openapi.json` (knowledge error-declaration series) moves with the change in the same task.
3. **`prompts` `NotConfiguredError` on `live_test` (`prompts/router.py:297-300`):**
   - Before: when `error.detail == ""`, `409 {"detail": {"code": "<code>", "detail": "<code>"}}` (code echoed into `detail`).
   - After: `409 {"detail": {"code": "<code>"}}` (identical to `NotConfiguredError.payload()` in `knowledge`, `chat`, and `kernel/embeddings/dependency.py`).
   - Verified impact: `prompts/tests/test_prompts_preview_live.py:908,926,941` asserts only `response.json()["detail"]["code"]`. Builder verifies `PromptCodedError` in `prompts/schemas.py:164` (`detail` field optionality) in PR 1.
4. **`prompts` `EmbeddingMismatchError` on `live_test` (`prompts/router.py:314-320`) (Design call):**
   - Before: `409 {"detail": {"code": "embedding-mismatch", "detail": "<sentence>"}}` (no `stored`/`found`).
   - After: `409 {"detail": {"code": "embedding-mismatch", "stored": "<stored>", "found": "<found>"}}` (identical to `knowledge` and `chat`).
   - Verified impact: `prompts/tests/test_prompts_preview_live.py` asserts only `detail["code"] == "embedding-mismatch"`; `web/lib/api/errors.ts` reads `detail.code`. Builder verifies `PromptCodedError` in `prompts/schemas.py:164` (`extra` / optional `detail`) in PR 1.

### 5.6 Explicit Local Exceptions (Not Moved to the Central Handler)

- **SSE stream error frames:** `chat/router.py:138-192` (`ask`), `writing/router.py:842-848` (`continuation`), and `prompts/router.py:344-350` (first-token stream failure). These routes produce `text/event-stream` error frames or inspect the first yielded chunk of a stream. The free-chat lane (`app/capabilities/chat/freechat.py:121-137`) likewise converts `NotConfiguredError`/`PromptRenderError`/`KeyUnavailableError` to SSE error frames inside its generator and stays local for the same reason. Note: `EmbeddingMismatchError` in `chat/router.py:150-153` is raised *before* streaming starts and *does* move to the central handler.
- **Direct routing / input-shape guards (no domain exception involved):** `app/api/static_delivery.py` (6 static 404s), `app/kernel/jobs/router.py:61` (job-not-found 404), `app/capabilities/writing/router.py:421` (request upload size 413), `app/capabilities/knowledge/router.py:150-152` (blank title/filename 422).

### 5.7 Structural Risk Mitigations (Automated Guards)

Rather than carrying known regressions as prose notes, the change installs three structural tests:

1. **Kernel framework-independence gate** (`app/kernel/tests/test_error_codes.py`): AST-inspects `app/kernel/errors.py` and fails if any import references `fastapi` or `starlette`.
2. **Central handler contract suite** (`app/api/test_error_handlers.py`): exercises a FastAPI test app wired with `error_handlers.register(app)` to prove:
   - direct `DomainError` (plain string),
   - `CodedError` (with and without `detail` and extra facts),
   - multi-level subclass dispatch (MRO check for `InterviewRefusalError` grandchild),
   - dynamic `@property status` (404 vs. 422),
   - custom `headers` (`Retry-After`),
   - flat `response_body()` override (no outer `detail`),
   - non-`DomainError` (`UnknownProviderKindError`) is **not** intercepted and propagates as 500.
3. **Router anti-regression gate** (`app/api/test_error_handlers.py`, added in PR 3 once all capabilities are migrated): AST-scans `app/capabilities/*/router.py`, `app/kernel/embeddings/dependency.py`, and `app/kernel/updates/router.py` and fails if any `except` handler translates a `DomainError` subclass into `HTTPException` — preventing hand-rolled router translators from creeping back in.

---

## 6. Rollout Plan (Three Sequential PRs)

Per project convention for multi-capability waves, the work ships in **three sequential PRs** (each merged green with all review threads resolved before the next starts). Untouched routers keep their local `except` clauses until their PR lands, so `main` stays green and honest at every step.

**Lane A verification proof (Owner decision, 2026-12-11):** Because this change introduces no new user-visible surface, no new synthetic browser E2E leg is added. Each PR proves browser behavior by running every affected capability's existing E2E suite (`just test-e2e affected`), paired with the new API handler contract suite (`app/api/test_error_handlers.py`), the kernel framework-independence gate, and PR 3's router anti-regression AST gate.

### PR 1 — Foundation, Kernel, `chat`, `prompts`, `setup`
- Rebase/branch from latest `narrare/main` (post-PR #1306).
- `app/kernel/errors.py`: add `DomainError`, `CodedError`, `field_refusal_detail`; migrate `NotConfiguredError(CodedError)`; update module docstring.
- `app/api/error_handlers.py` + `app/api/main.py`: register the single `DomainError` handler.
- Migrate all shared kernel errors (`SetupRequiredError`, `JobLaneBusyError`, `KeyUnavailableError` 503 coded, `NoKeyStoreError`, `EmbeddingMismatchError`, `ModelDiscoveryError`, `NoEndpointError`, `LiveContextMissingError`, `EmbeddingEntryRefusedError`, `EmbeddingLicenseMissingError`, `EmbeddingModelNotReadyError`, `EmbeddingProbeFailedError`, `EmbeddingProvisionRefusedError`, `DownloadRefusedError`, plus `UnknownProviderKindError(ValueError)` at `resolution.py:386` and `provision.py:272`).
- Remove translations from `app/kernel/embeddings/dependency.py` and `app/kernel/updates/router.py`.
- Migrate every router-translated error in `chat` (nested 7-subclass `InterviewRefusalError` tree + SSE boundary), `prompts` (`PromptNotFoundError(DomainError, LookupError)`, `PromptRefusedError`, `LiveTestRateLimitedError` with `Retry-After` header, `_coded`/`_errors`/`_refused` removal, deliberate unifications #3 & #4), and `setup` (`AlreadySetUpError`, custom `ConnectionRefusedError` (422) for LLM/preset refusals with `EmbeddingProbeFailedError` for embedding probe failures, proving `test_error_declarations.py` OpenAPI parity).
- Add kernel framework-independence test and `app/api/test_error_handlers.py` handler contract suite.
- Note on interim state: `settings/router.py` still catches `KeyUnavailableError` locally until PR 2, so PR 1 leaves `settings` untouched and green.
- **Gates:** `just check`, `just test`, `just check-generated`, `just test-e2e affected`.

### PR 2 — `settings` and `writing`
- Migrate every router-translated error in `settings` (`ProfileNotFoundError`, `ProfileRefusedError`, `OutputProfileRefusedError`, `DefaultProfileError`, `DefaultProfileRaceError`, `ProviderNotFoundError`, `ProviderHasModelsError`, `EmbeddingProfileNotFoundError`, `EmbeddingSnapshotRefusedError`, `EmbeddingProfileInUseError`, `EmbeddingProfileActiveError`), FK `IntegrityError` backstops, and discovery catch-all; delete `_refusal`, `_profile_errors`, `_provider_errors`, `_embedding_refusal`, `_embedding_errors`.
- Apply deliberate `KeyUnavailableError` unification in `settings` (502 → 503 coded, §5.5 #1) and update `test_driver.py:217-233` and `test_tasks.py:301-310`.
- Migrate every router-translated error in `writing` (`FieldRefusedError`, `NotFoundError` with resource sentences at its 16 raise sites, `TargetNotEmptyError`, `OrderMismatchError` with `key`, `SceneConflictError` coded with `scene`, `ArchiveTooLargeError`, `ArchiveInvalidError`, `DuplicateSeriesError`, `InvalidNovelUpdateError`); delete `_refusal`; keep SSE continuation frame handling and the single direct upload-size 413 guard.
- **Gates:** `just check`, `just test`, `just check-generated`, `just test-e2e affected`.

### PR 3 — `knowledge`, `planning`, Anti-Regression Gate, Close #1256
- Migrate every router-translated error in `knowledge` (`EmptyDocumentError`, `DocumentTooLargeError`, `NothingStaleError`, `NotFoundError` with resource sentences at its 15 raise sites, `AlreadyReviewedError`, `FindingAlreadyReviewedError`, `SelfMergeError`, `CrossNovelMergeError`, `InvalidEntityUpdateError`, `InvalidRelationError`, `RelationLimitError`, `RelationTargetInvalidError`) and split `RelationExistsError` (409) / `DuplicateRelationRowError` (422 coded). Apply deliberate `InvalidEntityUpdateError` unification on `PATCH` (§5.5 #2). Keep the single direct title/filename 422 guard.
- Migrate every router-translated error in `planning` (`NotFoundError` with resource sentences at its 4 raise sites, `SceneConflictError` with flat `response_body()`, `SceneRefusedError`, `TimelineRefusedError`, `StoryboardRefusedError`).
- Add the router anti-regression AST test to `app/api/test_error_handlers.py`.
- Close `#1256` via `Closes #1256` in PR 3's final commit / PR body.
- **Gates:** `just check`, `just test`, `just test-frontend`, `just check-generated`, `just test-e2e affected`.

---

## 7. Left to the Builder

- Exact constructor parameter ordering and docstrings on individual migrated capability error classes (as long as existing positional/keyword call sites and stdlib superclasses remain compatible).
- Checking `PromptCodedError` in `app/capabilities/prompts/schemas.py:164` for `detail` optionality / `stored`/`found` fields when `prompts/router.py` switches `NotConfiguredError` and `EmbeddingMismatchError` to their canonical payloads (update schema + regenerate `openapi.json`/`schema.d.ts` only if required).
- Deciding whether the two SQLAlchemy `IntegrityError` FK backstops in `settings` are translated inside `providers_service` / `embedding_service` (preferred, keeping `settings/router.py` completely free of `IntegrityError`) or raised as `ProviderHasModelsError` / `EmbeddingProfileInUseError` at the existing router catch sites.
- Updating any unit tests that directly call a deleted router helper (`_provider_errors`, `_profile_errors`, `_refusal`, etc.) to assert against the error class or HTTP endpoint instead.