"""The central handler turns every DomainError into its wire response.

One FastAPI handler, registered once, must dispatch by MRO to any
``DomainError`` subclass — plain, coded, a grandchild, a dynamic status, a
custom header, a flat body — while a non-domain exception propagates as a
500 instead of being dressed up as a domain refusal.
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient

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
