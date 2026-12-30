"""The central handler turns every DomainError into its wire response.

One FastAPI handler, registered once, must dispatch by MRO to any
``DomainError`` subclass — plain, coded, a grandchild, a dynamic status, a
custom header, a flat body — while a non-domain exception propagates as a
500 instead of being dressed up as a domain refusal.
"""

import ast
from pathlib import Path
from typing import Any, cast

from fastapi import FastAPI, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, model_validator
from pydantic_core import PydanticCustomError

from app.api import error_handlers
from app.kernel.errors import CodedError, DomainError, ErrorCode, coded


class _MissingError(DomainError):
    """A plain-sentence refusal: the detail is str(self)."""

    status = 404


class _CodedError(CodedError):
    status = 422
    code = ErrorCode.ENTITY_INVALID


class _CodedParentError(CodedError):
    status = 409
    code = ErrorCode.TARGET_NOT_EMPTY


class _CodedGrandchildError(_CodedParentError):
    """Dispatch must walk the MRO past the immediate CodedError parent."""


class _CodedFactsError(CodedError):
    """Facts without a sentence: payload() carries them, not a detail."""

    status = 422
    code = ErrorCode.ORDER_MISMATCH

    def payload(self) -> dict[str, object]:
        return coded(self.code, chapter_ids=["a", "b"])


class _DynamicStatusError(DomainError):
    """The status depends on instance state: 404 when missing, else 422."""

    def __init__(self, missing: bool) -> None:
        self.missing = missing
        super().__init__("thing missing" if missing else "thing invalid")

    @property
    def status(self) -> int:  # pyright: ignore[reportIncompatibleVariableOverride]
        return 404 if self.missing else 422


class _RateLimitedError(DomainError):
    status = 429

    @property
    def headers(self) -> dict[str, str]:
        return {"Retry-After": "7"}


class _FlatBodyError(DomainError):
    """A flat top-level body: no outer detail key at all."""

    status = 409

    def __init__(self, stored: str, found: str) -> None:
        self.stored = stored
        self.found = found
        super().__init__("embedding profile differs")

    def response_body(self) -> dict[str, object]:
        return {"code": ErrorCode.EMBEDDING_MISMATCH, "stored": self.stored, "found": self.found}


class _NotDomainError(ValueError):
    """A plain ValueError: the handler must not intercept it."""


class _ValidatedBody(BaseModel):
    """A body that can fail at model level, with an api_key field, or at a
    nested ordinary field."""

    title: str = Field(min_length=1)
    connection: dict[str, Any] | None = None
    api_key: str = Field(default="", max_length=5)

    @model_validator(mode="after")
    def _connection_refused(self) -> _ValidatedBody:
        if self.connection is not None:
            raise ValueError("connection is not allowed")
        return self


class _RequiredApiKeyBody(BaseModel):
    """A body whose required api_key can be missing."""

    api_key: str
    connection: dict[str, Any] | None = None


class _CtxBody(BaseModel):
    """A validator that puts values into the error's ctx."""

    @model_validator(mode="after")
    def _refuse(self) -> _CtxBody:
        raise PydanticCustomError("secret_ctx", "refused", {"api_key": "sk-ctx-secret"})


def _app() -> FastAPI:
    app = FastAPI()
    error_handlers.register(app)

    @app.get("/missing")
    def missing() -> None:
        raise _MissingError("thing missing")

    @app.get("/coded")
    def coded_with_detail() -> None:
        raise _CodedError("bad entity")

    @app.get("/coded-empty")
    def coded_empty() -> None:
        raise _CodedError()

    @app.get("/coded-grandchild")
    def coded_grandchild() -> None:
        raise _CodedGrandchildError("target occupied")

    @app.get("/coded-facts")
    def coded_facts() -> None:
        raise _CodedFactsError("order differs")

    @app.get("/dynamic-missing")
    def dynamic_missing() -> None:
        raise _DynamicStatusError(missing=True)

    @app.get("/dynamic-invalid")
    def dynamic_invalid() -> None:
        raise _DynamicStatusError(missing=False)

    @app.get("/rate-limited")
    def rate_limited() -> None:
        raise _RateLimitedError("slow down")

    @app.get("/flat")
    def flat() -> None:
        raise _FlatBodyError(stored="model-a", found="model-b")

    @app.get("/boom")
    def boom() -> None:
        raise _NotDomainError("boom")

    @app.post("/validate")
    def validate_body(body: _ValidatedBody) -> None:
        return None

    @app.post("/validate-ctx")
    def validate_ctx(body: _CtxBody) -> None:
        return None

    @app.get("/validate-query")
    def validate_query(api_key: str = Query()) -> None:
        return None

    @app.post("/validate-required")
    def validate_required(body: _RequiredApiKeyBody) -> None:
        return None

    return app


def test_a_plain_domain_error_answers_with_its_string_detail() -> None:
    response = TestClient(_app()).get("/missing")
    assert response.status_code == 404
    assert response.json() == {"detail": "thing missing"}


def test_a_coded_error_with_detail_carries_code_and_sentence() -> None:
    response = TestClient(_app()).get("/coded")
    assert response.status_code == 422
    assert response.json() == {
        "detail": {"code": "entity-invalid", "detail": "bad entity"},
    }


def test_a_coded_error_with_empty_string_has_no_detail_key() -> None:
    response = TestClient(_app()).get("/coded-empty")
    assert response.status_code == 422
    assert response.json() == {"detail": {"code": "entity-invalid"}}
    assert "detail" not in response.json()["detail"]


def test_a_grandchild_of_a_coded_error_dispatches_by_mro() -> None:
    response = TestClient(_app()).get("/coded-grandchild")
    assert response.status_code == 409
    assert response.json() == {
        "detail": {"code": "target_not_empty", "detail": "target occupied"},
    }


def test_a_coded_error_with_facts_carries_them_beside_the_code() -> None:
    response = TestClient(_app()).get("/coded-facts")
    assert response.status_code == 422
    assert response.json() == {
        "detail": {"code": "order_mismatch", "chapter_ids": ["a", "b"]},
    }


def test_a_dynamic_status_property_answers_by_instance_state() -> None:
    client = TestClient(_app())
    missing = client.get("/dynamic-missing")
    invalid = client.get("/dynamic-invalid")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "thing missing"}
    assert invalid.status_code == 422
    assert invalid.json() == {"detail": "thing invalid"}


def test_a_headers_property_emits_retry_after() -> None:
    response = TestClient(_app()).get("/rate-limited")
    assert response.status_code == 429
    assert response.headers["retry-after"] == "7"
    assert response.json() == {"detail": "slow down"}


def test_a_flat_response_body_has_no_outer_detail_key() -> None:
    response = TestClient(_app()).get("/flat")
    assert response.status_code == 409
    assert response.json() == {
        "code": "embedding-mismatch",
        "stored": "model-a",
        "found": "model-b",
    }
    assert "detail" not in response.json()


def test_a_non_domain_error_propagates_as_a_500() -> None:
    client = TestClient(_app(), raise_server_exceptions=False)
    response = client.get("/boom")
    assert response.status_code == 500


# ---------------------------------------------------------------------------
# Validation errors: the default wire shape loses only secret values.
# ---------------------------------------------------------------------------


def test_a_model_level_item_with_an_empty_loc_redacts_nested_secrets() -> None:
    """A hand-built model-level item (loc == ()) follows the same rule."""
    item = error_handlers._sanitize_validation_item(  # pyright: ignore[reportPrivateUsage]
        {
            "type": "value_error",
            "loc": (),
            "msg": "bad",
            "input": {
                "connection": {"llm": {"api_key": "sk-secret", "model": "m"}},
                "ai_disabled": True,
            },
        }
    )
    sanitized = cast("dict[str, Any]", item)
    assert sanitized["loc"] == ()
    assert sanitized["input"] == {
        "connection": {"llm": {"api_key": "[redacted]", "model": "m"}},
        "ai_disabled": True,
    }


def test_a_model_level_validation_error_redacts_nested_api_keys() -> None:
    """loc () echoes the whole body; every api_key at any depth is redacted
    while the input key and every non-secret sibling survive."""
    body = {
        "title": "Der Nebel",
        "connection": {
            "llm": {"api_key": "sk-llm-secret", "model": "vendor-max"},
            "embedding": {"api_key": "sk-embedding-secret", "model": "embed"},
            "providers": [
                {"name": "first", "api_key": "sk-list-secret"},
                {"name": "second"},
            ],
        },
    }
    response = TestClient(_app()).post("/validate", json=body)
    assert response.status_code == 422
    assert "sk-llm-secret" not in response.text
    assert "sk-embedding-secret" not in response.text
    assert "sk-list-secret" not in response.text
    items = response.json()["detail"]
    assert len(items) == 1
    item = items[0]
    assert item["loc"] == ["body"]
    assert "input" in item
    assert item["input"] == {
        "title": "Der Nebel",
        "connection": {
            "llm": {"api_key": "[redacted]", "model": "vendor-max"},
            "embedding": {"api_key": "[redacted]", "model": "embed"},
            "providers": [
                {"name": "first", "api_key": "[redacted]"},
                {"name": "second"},
            ],
        },
    }
    assert item["type"] == "value_error"
    assert item["msg"] == "Value error, connection is not allowed"


def test_a_field_level_api_key_error_redacts_its_input() -> None:
    """A constraint error on api_key carries the secret itself as input."""
    response = TestClient(_app()).post(
        "/validate", json={"title": "Der Nebel", "api_key": "sk-field-secret"}
    )
    assert response.status_code == 422
    assert "sk-field-secret" not in response.text
    items = response.json()["detail"]
    assert len(items) == 1
    item = items[0]
    assert item["loc"] == ["body", "api_key"]
    assert "input" in item
    assert item["input"] == "[redacted]"


def test_a_missing_required_api_key_query_keeps_its_none_input() -> None:
    """A missing query api_key has no submitted value: input stays None."""
    response = TestClient(_app()).get("/validate-query")
    assert response.status_code == 422
    items = response.json()["detail"]
    assert len(items) == 1
    item = items[0]
    assert item["loc"] == ["query", "api_key"]
    assert item["type"] == "missing"
    assert "input" in item
    assert item["input"] is None


def test_a_missing_required_api_key_body_keeps_its_body_input() -> None:
    """A missing body api_key keeps the body dict as input, nested secrets
    still redacted."""
    response = TestClient(_app()).post(
        "/validate-required", json={"connection": {"api_key": "sk-nested-secret"}}
    )
    assert response.status_code == 422
    assert "sk-nested-secret" not in response.text
    items = response.json()["detail"]
    assert len(items) == 1
    item = items[0]
    assert item["loc"] == ["body", "api_key"]
    assert item["type"] == "missing"
    assert "input" in item
    assert item["input"] == {"connection": {"api_key": "[redacted]"}}


def test_a_raw_text_string_input_redacts_embedded_api_keys() -> None:
    """A text/plain body reaches validation as a raw string and is redacted."""
    response = TestClient(_app()).post(
        "/validate",
        content='{"api_key":"sk-text-secret"}',
        headers={"content-type": "text/plain"},
    )
    assert response.status_code == 422
    assert "sk-text-secret" not in response.text
    item = response.json()["detail"][0]
    assert item["loc"] == ["body"]
    assert "input" in item
    assert item["input"] == '{"api_key": "[redacted]"}'


def test_a_json_string_body_redacts_embedded_api_keys() -> None:
    """A JSON-string body carrying a JSON object redacts its api_key."""
    response = TestClient(_app()).post("/validate", json='{"api_key":"sk-string-secret"}')
    assert response.status_code == 422
    assert "sk-string-secret" not in response.text
    item = response.json()["detail"][0]
    assert item["loc"] == ["body"]
    assert "input" in item
    assert item["input"] == '{"api_key": "[redacted]"}'


def test_an_unparseable_string_input_redacts_api_key_assignments() -> None:
    """The narrow regex fallback covers api_key=value forms."""
    response = TestClient(_app()).post(
        "/validate",
        content="api_key=sk-assignment-secret&title=x",
        headers={"content-type": "text/plain"},
    )
    assert response.status_code == 422
    assert "sk-assignment-secret" not in response.text
    item = response.json()["detail"][0]
    assert "input" in item
    assert item["input"] == "api_key=[redacted]&title=x"


def test_a_non_secret_string_input_passes_through_byte_identical() -> None:
    """Text and JSON-like strings without secrets keep their exact bytes."""
    client = TestClient(_app())
    for raw in ("Der Nebel", '{ "title" : "Der Nebel" }'):
        response = client.post(
            "/validate",
            content=raw,
            headers={"content-type": "text/plain"},
        )
        assert response.status_code == 422
        item = response.json()["detail"][0]
        assert "input" in item
        assert item["input"] == raw


def test_an_ordinary_field_error_keeps_its_input_verbatim() -> None:
    """Non-secret validation input is not over-redacted."""
    response = TestClient(_app()).post(
        "/validate",
        json={"title": "", "connection": None, "api_key": "short"},
    )
    assert response.status_code == 422
    items = response.json()["detail"]
    assert len(items) == 1
    item = items[0]
    assert item["loc"] == ["body", "title"]
    assert "input" in item
    assert item["input"] == ""
    assert item["type"] == "string_too_short"


def test_validation_ctx_redacts_secret_keys() -> None:
    """ctx can carry values and is sanitized by the same secret-field rule."""
    response = TestClient(_app()).post("/validate-ctx", json={})
    assert response.status_code == 422
    assert "sk-ctx-secret" not in response.text
    item = response.json()["detail"][0]
    assert item["ctx"] == {"api_key": "[redacted]"}


# ---------------------------------------------------------------------------
# Router anti-regression gate (Spec 5.7 item 3)
#
# Rule, stated narrowly: a violation is an ExceptHandler in a scanned
# router whose caught type names a DomainError/CodedError descendant
# (resolved statically, see _domain_error_names, plus any per-file import
# alias of a domain name) and whose handler subtree
# constructs HTTPException (by imported name, alias, or attribute).
# Direct guards outside any except block (upload size, blank title,
# job-not-found) and the Spec 5.6 local catches -- SSE/streaming handlers
# that build StreamingResponse frames, and non-domain catches such as the
# prompts live-test first-token except Exception -- construct no such
# pairing and must not trip the gate. No file is allow-listed.
# ---------------------------------------------------------------------------

_APP_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _scanned_routers() -> list[Path]:
    return [
        *sorted((_APP_DIR / "capabilities").glob("*/router.py")),
        *sorted((_APP_DIR / "capabilities").glob("*/*_routes.py")),
        *sorted(
            (_APP_DIR / "capabilities").glob("*/*/*_routes.py")
        ),  # nested route modules (settings)
        _APP_DIR / "kernel" / "embeddings" / "dependency.py",
        _APP_DIR / "kernel" / "updates" / "router.py",
    ]


def _base_names(node: ast.expr) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            names.add(sub.attr)
    return names


def _domain_error_names() -> set[str]:
    definitions: list[tuple[str, set[str]]] = []
    for path in sorted(_APP_DIR.rglob("*.py")):
        if "tests" in path.parts or path.name.startswith("test_"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef):
                bases: set[str] = set()
                for base in node.bases:
                    bases |= _base_names(base)
                definitions.append((node.name, bases))
    names = {"DomainError", "CodedError"}
    changed = True
    while changed:
        changed = False
        for class_name, bases in definitions:
            if class_name not in names and bases & names:
                names.add(class_name)
                changed = True
    return names


def _http_exception_names(tree: ast.Module) -> set[str]:
    names = {"HTTPException"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in {
            "fastapi",
            "starlette",
            "starlette.exceptions",
        }:
            for alias in node.names:
                if alias.name == "HTTPException":
                    names.add(alias.asname or alias.name)
    return names


def _domain_alias_names(tree: ast.Module, domain_names: set[str]) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.asname is not None and alias.name in domain_names:
                    names.add(alias.asname)
    return names


def _is_http_exception_call(node: ast.Call, names: set[str]) -> bool:
    if isinstance(node.func, ast.Name):
        return node.func.id in names
    return isinstance(node.func, ast.Attribute) and node.func.attr == "HTTPException"


def _translation_violations(
    tree: ast.Module, domain_names: set[str], *, source: str = "<router>"
) -> list[str]:
    http_names = _http_exception_names(tree)
    effective_domain = domain_names | _domain_alias_names(tree, domain_names)
    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler) or node.type is None:
            continue
        caught = _base_names(node.type) & effective_domain
        if not caught:
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call) and _is_http_exception_call(sub, http_names):
                violations.append(
                    f"{source}:{node.lineno}: except {', '.join(sorted(caught))} "
                    f"constructs HTTPException at line {sub.lineno}"
                )
    return violations


def test_no_router_translates_a_domain_error() -> None:
    capability_routers = sorted((_APP_DIR / "capabilities").glob("*/router.py"))
    assert capability_routers, "the anti-regression gate scanned no capability routers"
    scanned = _scanned_routers()
    assert scanned, "the anti-regression gate scanned no routers - its scope is broken"
    for path in scanned:
        assert path.is_file(), f"scanned router missing from the tree: {path}"
    domain_names = _domain_error_names()
    assert {
        "DomainError",
        "CodedError",
        "NotConfiguredError",
        "NotFoundError",
        "KeyUnavailableError",
    } <= domain_names
    violations: list[str] = []
    for path in scanned:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        violations.extend(
            _translation_violations(tree, domain_names, source=str(path.relative_to(_REPO_ROOT)))
        )
    assert not violations, (
        "routers must not hand-translate a DomainError into HTTPException; "
        "let it propagate to the central handler:\n" + "\n".join(violations)
    )


def test_the_gate_flags_a_synthetic_domain_translation() -> None:
    domain_names = {"DomainError", "CodedError", "NotFoundError", "KeyUnavailableError"}
    translated = ast.parse(
        "\n".join(
            [
                "try:",
                "    raise NotFoundError('missing')",
                "except NotFoundError:",
                "    raise HTTPException(status_code=404, detail='missing')",
            ]
        )
    )
    assert _translation_violations(translated, domain_names)

    aliased = ast.parse(
        "\n".join(
            [
                "from app.capabilities.knowledge.service import NotFoundError as MissingEntity",
                "try:",
                "    raise MissingEntity('missing')",
                "except MissingEntity:",
                "    raise HTTPException(status_code=404, detail='missing')",
            ]
        )
    )
    assert _translation_violations(aliased, domain_names)

    streamed = ast.parse(
        "\n".join(
            [
                "try:",
                "    resolve()",
                "except KeyUnavailableError:",
                "    return StreamingResponse('event: error')",
            ]
        )
    )
    assert _translation_violations(streamed, domain_names) == []

    non_domain = ast.parse(
        "\n".join(
            [
                "try:",
                "    first = await anext(events)",
                "except Exception:",
                "    raise HTTPException(status_code=502, detail='failed')",
            ]
        )
    )
    assert _translation_violations(non_domain, domain_names) == []
