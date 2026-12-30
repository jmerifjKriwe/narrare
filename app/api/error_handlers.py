"""The shared HTTP error handlers: DomainError and request validation.

Registering a single handler for ``DomainError`` catches every subclass by
MRO — plain, coded and deeper — so a capability adds a typed error by
declaring its class and raising it, with no router translation and no
registry here. Anything that is not a ``DomainError`` propagates to
Starlette's server-error handling untouched.

FastAPI's default 422 handler echoes the submitted value in every validation
item's ``input``; on a model-level error (``loc == ()``) that is the whole
request body, so a write-only secret such as ``api_key`` would come back in
cleartext. The validation handler keeps the default wire shape and every
``input`` key, redacting only the evidenced secret field
(``_SECRET_FIELDS``).
"""

import json
import re
from typing import TYPE_CHECKING, cast

from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.kernel.errors import DomainError

if TYPE_CHECKING:
    from fastapi import FastAPI, Request

_REDACTED = "[redacted]"
"""The repository's redaction sentinel (``app/kernel/db/roles.py``)."""

_SECRET_FIELDS = frozenset({"api_key"})
"""Write-only request fields that must never be echoed in a 422. ``api_key``
is the only secret-bearing field across the capability schemas (setup's
connection halves and the settings provider/embedding payloads); display
masks (``api_key_hint``, ``api_key_mask``) are not secrets."""

_QUOTED_API_KEY = re.compile(
    r'(?P<prefix>(?P<keyquote>["\'])api_key(?P=keyquote)\s*:\s*(?P<valquote>["\']))'
    r"(?:\\.|(?!(?P=valquote)).)*(?P=valquote)"
)
"""A quoted JSON-ish ``"api_key" : "value"`` assignment inside plain text."""

_ASSIGNED_API_KEY = re.compile(
    r"(?P<prefix>\bapi_key\s*=\s*)"
    r"(?:(?P<quote>[\"'])(?:\\.|(?!(?P=quote)).)*(?P=quote)|[^\s&,;}\]]+)"
)
"""An unquoted ``api_key=value`` assignment inside plain text."""


def _redact_string(value: str) -> str:
    """Redact api_key values embedded in a string input.

    A valid JSON object/array is structurally redacted and re-serialized only
    when something changed, so an ordinary non-secret string passes through
    byte-identical. Unparseable strings fall back to narrow assignment regexes.
    """
    stripped = value.strip()
    if stripped.startswith(("{", "[")):
        try:
            parsed: object = json.loads(value)
        except json.JSONDecodeError:
            pass
        else:
            if isinstance(parsed, (dict, list)):
                container = cast("dict[object, object] | list[object]", parsed)
                redacted = _redact_secrets(container)
                if redacted != container:
                    return json.dumps(redacted, ensure_ascii=False)
                return value
    value = _QUOTED_API_KEY.sub(
        lambda match: match.group("prefix") + _REDACTED + match.group("valquote"),
        value,
    )
    return _ASSIGNED_API_KEY.sub(
        lambda match: (
            match.group("prefix")
            + (match.group("quote") or "")
            + _REDACTED
            + (match.group("quote") or "")
        ),
        value,
    )


def _redact_secrets(value: object) -> object:
    """Recursively replace every ``api_key`` value with the sentinel.

    Non-secret values and structure pass through unchanged, so over-redaction
    never hides ordinary validation input. JSON-safe values arrive through
    ``jsonable_encoder``, which may leave tuples and mappings; handle them
    generically.
    """
    if isinstance(value, dict):
        mapping = cast("dict[object, object]", value)
        return {
            key: _REDACTED if key in _SECRET_FIELDS else _redact_secrets(item)
            for key, item in mapping.items()
        }
    if isinstance(value, list):
        listed = cast("list[object]", value)
        return [_redact_secrets(item) for item in listed]
    if isinstance(value, tuple):
        tupled = cast("tuple[object, ...]", value)
        return tuple(_redact_secrets(item) for item in tupled)
    if isinstance(value, str):
        return _redact_string(value)
    if isinstance(value, bytes):
        try:
            decoded = value.decode("utf-8")
        except UnicodeDecodeError:
            return value
        redacted = _redact_string(decoded)
        return redacted if redacted != decoded else value
    return value


def _sanitize_validation_item(item: object) -> object:
    """Redact secret values from one validation item, keeping its wire keys."""
    if not isinstance(item, dict):
        return item
    sanitized = dict(cast("dict[str, object]", item))
    field_is_secret = False
    loc = sanitized.get("loc")
    if isinstance(loc, (list, tuple)):
        loc_parts = cast("list[object] | tuple[object, ...]", loc)
        field_is_secret = bool(loc_parts) and loc_parts[-1] in _SECRET_FIELDS
    if "input" in sanitized:
        replace_whole_input = field_is_secret and sanitized.get("type") != "missing"
        sanitized["input"] = (
            _REDACTED if replace_whole_input else _redact_secrets(sanitized["input"])
        )
    if "ctx" in sanitized:
        ctx = sanitized["ctx"]
        sanitized["ctx"] = (
            _REDACTED if field_is_secret and isinstance(ctx, str) else _redact_secrets(ctx)
        )
    return sanitized


async def _handle_validation_error(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise exc
    # Mirror FastAPI's default handler (jsonable_encoder) before redacting, so
    # non-secret errors keep their exact bytes and shape.
    items = cast("list[object]", jsonable_encoder(exc.errors()))
    return JSONResponse(
        status_code=422,
        content={"detail": [_sanitize_validation_item(item) for item in items]},
    )


async def _handle_domain_error(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DomainError):
        raise exc
    return JSONResponse(
        status_code=exc.status,
        content=exc.response_body(),
        headers=exc.headers,
    )


def register(app: FastAPI) -> None:
    """Register the DomainError handler and the redacting validation handler."""
    app.add_exception_handler(DomainError, _handle_domain_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
