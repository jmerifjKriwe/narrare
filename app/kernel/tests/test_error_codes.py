"""The kernel's error codes: one typed list the generator writes to TypeScript.

A code serializes as its own string on the wire — in a refusal's detail and in
the stream's terminal frame — and every stream failure maps to the closed set
rather than prose. The types are the contract; the bytes are pinned in
``test_llm_streaming.py``.
"""

import ast
import json
from pathlib import Path

from app.kernel.errors import (
    CLEARTEXT_REFUSAL_TYPE,
    DomainError,
    ErrorCode,
    NotConfiguredError,
    coded,
    field_refusal_detail,
)
from app.kernel.llm.contract import ModelNotFoundError, ProviderAuthError, error_code
from app.kernel.llm.streaming import error_frame


def test_a_code_serializes_as_its_string() -> None:
    assert (
        json.dumps(coded(ErrorCode.ORDER_MISMATCH, chapter_ids=["a"]))
        == '{"code": "order_mismatch", "chapter_ids": ["a"]}'
    )


def test_the_stream_error_frame_carries_the_code() -> None:
    assert error_frame(ErrorCode.KEY_UNAVAILABLE) == (
        'event: error\ndata: {"code": "key-unavailable"}\n\n'
    )


def test_the_three_stream_failures_map_to_their_codes() -> None:
    assert error_code(ModelNotFoundError("m")) is ErrorCode.MODEL_NOT_FOUND
    assert error_code(ProviderAuthError()) is ErrorCode.PROVIDER_AUTH
    assert error_code(RuntimeError("x")) is ErrorCode.UNKNOWN


def test_the_not_configured_payload_carries_its_detail() -> None:
    error = NotConfiguredError(ErrorCode.EMBEDDING_NOT_CONFIGURED, detail="model.onnx: missing")
    assert error.payload()["detail"] == "model.onnx: missing"
    assert "model.onnx" in str(error)


def test_the_not_configured_error_is_a_409_domain_error() -> None:
    error = NotConfiguredError(ErrorCode.EMBEDDING_NOT_CONFIGURED)
    assert isinstance(error, DomainError)
    assert error.status == 409
    assert error.code is ErrorCode.EMBEDDING_NOT_CONFIGURED
    assert error.detail == ""
    assert error.payload() == {"code": ErrorCode.EMBEDDING_NOT_CONFIGURED}
    assert "detail" not in error.payload()
    assert error.response_body() == {"detail": {"code": ErrorCode.EMBEDDING_NOT_CONFIGURED}}


def test_the_kernel_errors_module_imports_no_web_framework() -> None:
    source = (Path(__file__).resolve().parent.parent / "errors.py").read_text()
    tree = ast.parse(source)
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    assert not [name for name in imported if name.split(".")[0] in {"fastapi", "starlette"}]


def test_field_refusal_detail_defaults_to_value_error() -> None:
    detail = field_refusal_detail(["name", "base_url"], lambda field: f"bad {field}")
    assert detail == [
        {"loc": ["body", "name"], "msg": "bad name", "type": "value_error"},
        {"loc": ["body", "base_url"], "msg": "bad base_url", "type": "value_error"},
    ]


def test_field_refusal_detail_uses_the_type_for_each_field() -> None:
    def type_for(field: str) -> str:
        return CLEARTEXT_REFUSAL_TYPE if field == "base_url" else "value_error"

    detail = field_refusal_detail(["name", "base_url"], lambda field: f"bad {field}", type_for)
    assert detail == [
        {"loc": ["body", "name"], "msg": "bad name", "type": "value_error"},
        {"loc": ["body", "base_url"], "msg": "bad base_url", "type": CLEARTEXT_REFUSAL_TYPE},
    ]
