"""Every declared operation binds a mounted route owned by its capability.

The OpenAPI operation ID in a declaration is checked against the committed
document's operation IDs and the mounted FastAPI routes; the two pilots' HTTP
contracts are pinned as data so a change there asks for a version bump in
review. The route lookup is local to this test module until Task 4 moves it
into production as ``app/api/operations.py:bound_route``.
"""

from collections.abc import Iterable, Iterator, Mapping
from typing import cast

from fastapi.routing import APIRoute

from app.api.main import create_app
from app.generated.operations import OPERATIONS, OperationView

APP = create_app()

HTTP_METHODS = ("get", "post", "put", "patch", "delete", "options", "head", "trace")

Contract = tuple[
    tuple[str, ...],
    bool,
    str | None,
    int,
    str | None,
    str | None,
    str | None,
]

CONTRACT_FIELDS = (
    "path parameters",
    "body required",
    "body schema",
    "success status",
    "success schema",
    "task",
    "check target",
)

PINNED_CONTRACTS: Mapping[str, Contract] = {
    "writing.restore-scene-version": (
        ("scene_id", "version_id"),
        True,
        "SceneRestore",
        200,
        "SceneRead",
        None,
        None,
    ),
    "knowledge.check-consistency": (
        ("novel_id",),
        False,
        "ConsistencyRequest",
        202,
        "ConsistencyAccepted",
        "knowledge.check-consistency",
        "novel_id",
    ),
}


def _openapi_operations() -> dict[str, tuple[str, str, Mapping[str, object]]]:
    paths = cast("Mapping[str, Mapping[str, object]]", APP.openapi()["paths"])
    found: dict[str, tuple[str, str, Mapping[str, object]]] = {}
    for path, item in paths.items():
        for method, raw_document in item.items():
            if method not in HTTP_METHODS or not isinstance(raw_document, Mapping):
                continue
            operation = cast("Mapping[str, object]", raw_document)
            operation_id = operation.get("operationId")
            if isinstance(operation_id, str):
                found[operation_id] = (path, method, operation)
    return found


def _mounted_api_routes(entries: Iterable[object]) -> Iterator[APIRoute]:
    for entry in entries:
        if isinstance(entry, APIRoute):
            yield entry
            continue
        original = cast("object | None", getattr(entry, "original_router", None))
        if original is not None:
            nested = cast("Iterable[object]", getattr(original, "routes", ()))
            yield from _mounted_api_routes(nested)
            continue
        nested_routes = cast("Iterable[object] | None", getattr(entry, "routes", None))
        if nested_routes is not None:
            yield from _mounted_api_routes(nested_routes)


def _route(binding: str) -> APIRoute:
    found = _openapi_operations().get(binding)
    if found is None:
        raise AssertionError(f"OpenAPI document names no operation {binding!r}")
    path, method, _ = found
    for route in _mounted_api_routes(cast("Iterable[object]", APP.routes)):
        if route.path == path and route.methods is not None and method.upper() in route.methods:
            return route
    raise AssertionError(
        f"no mounted route at {method.upper()} {path} for OpenAPI operation {binding!r}"
    )


def _common_prefix_length(first: str, second: str) -> int:
    length = 0
    for left, right in zip(first, second, strict=False):
        if left != right:
            break
        length += 1
    return length


def _candidates(binding: str) -> list[str]:
    """OpenAPI operation IDs sharing a prefix with the stale binding."""
    scored = [
        (length, candidate)
        for candidate in _openapi_operations()
        if candidate != binding and (length := _common_prefix_length(binding, candidate)) >= 4
    ]
    return [candidate for _, candidate in sorted(scored, key=lambda item: (-item[0], item[1]))]


def _schema_name(schema: object) -> str | None:
    if not isinstance(schema, Mapping):
        return None
    schema = cast("Mapping[str, object]", schema)
    variants = schema.get("anyOf")
    if isinstance(variants, list) and {"type": "null"} in variants:
        non_null = [
            variant for variant in cast("list[object]", variants) if variant != {"type": "null"}
        ]
        if len(non_null) == 1:
            return _schema_name(non_null[0])
    ref = schema.get("$ref")
    if isinstance(ref, str):
        return ref.rsplit("/", 1)[-1].rsplit("__", 1)[-1]
    title = schema.get("title")
    return title if isinstance(title, str) else None


def _json_schema(holder: object) -> object:
    if not isinstance(holder, Mapping):
        return None
    content = cast("Mapping[str, object]", holder).get("content")
    if not isinstance(content, Mapping):
        return None
    media = cast("Mapping[str, object]", content).get("application/json")
    if not isinstance(media, Mapping):
        return None
    return cast("Mapping[str, object]", media).get("schema")


def _observed_contract(operation: OperationView) -> Contract:
    found = _openapi_operations().get(operation.binding)
    if found is None:
        raise AssertionError(
            f"{operation.id}: stale binding {operation.binding!r} names no OpenAPI operation; "
            f"candidates sharing its prefix: {_candidates(operation.binding)}"
        )
    _, _, document = found
    raw_parameters = document.get("parameters")
    parameters: list[object] = (
        cast("list[object]", raw_parameters) if isinstance(raw_parameters, list) else []
    )
    path_parameters = tuple(
        cast("str", cast("Mapping[str, object]", parameter)["name"])
        for parameter in parameters
        if isinstance(parameter, Mapping)
        and cast("Mapping[str, object]", parameter).get("in") == "path"
    )
    raw_body = document.get("requestBody")
    request_body: Mapping[str, object] | None = (
        cast("Mapping[str, object]", raw_body) if isinstance(raw_body, Mapping) else None
    )
    body_required = bool(request_body.get("required", False)) if request_body is not None else False
    body_schema = _schema_name(_json_schema(request_body))
    raw_responses = document.get("responses")
    responses: Mapping[str, object] = (
        cast("Mapping[str, object]", raw_responses) if isinstance(raw_responses, Mapping) else {}
    )
    success_keys = sorted(key for key in responses if key.startswith("2"))
    if not success_keys:
        raise AssertionError(f"{operation.id}: operation has no success response")
    success_key = success_keys[0]
    success_status = int(success_key)
    success_schema = _schema_name(_json_schema(responses[success_key]))
    return (
        path_parameters,
        body_required,
        body_schema,
        success_status,
        success_schema,
        operation.task,
        operation.check_target,
    )


def _contract_mismatches(table: Mapping[str, Contract]) -> list[str]:
    registry = {operation.id: operation for operation in OPERATIONS}
    mismatches: list[str] = []
    for operation_id in sorted(set(registry) | set(table)):
        if operation_id not in registry:
            mismatches.append(
                f"{operation_id}: pinned contract names an operation absent from the registry"
            )
            continue
        if operation_id not in table:
            mismatches.append(f"{operation_id}: no pinned contract row")
            continue
        expected = table[operation_id]
        observed = _observed_contract(registry[operation_id])
        for name, want, got in zip(CONTRACT_FIELDS, expected, observed, strict=True):
            if want != got:
                mismatches.append(f"{operation_id}: {name}: pinned {want!r}, observed {got!r}")
    return mismatches


def test_the_registry_is_not_empty() -> None:
    assert OPERATIONS, "the operation registry is empty: run `just generate`"


def test_every_operation_binds_a_route_of_its_owner() -> None:
    for operation in OPERATIONS:
        try:
            route = _route(operation.binding)
        except AssertionError as missing:
            raise AssertionError(
                f"{operation.id}: stale binding {operation.binding!r} is not a mounted "
                f"OpenAPI operation; candidates sharing its prefix: "
                f"{_candidates(operation.binding)}"
            ) from missing
        module = route.endpoint.__module__
        assert module.startswith(f"app.capabilities.{operation.owner}."), (
            f"{operation.id}: {operation.binding} is handled by {module}, "
            f"not owner {operation.owner}"
        )


def test_the_pilot_contract_is_pinned() -> None:
    assert _contract_mismatches(PINNED_CONTRACTS) == []


def test_a_damaged_pinned_contract_is_reported() -> None:
    damaged: Mapping[str, Contract] = {
        "writing.restore-scene-version": (
            ("scene_id",),
            False,
            "SceneRestore",
            200,
            "SceneRead",
            None,
            None,
        ),
    }
    mismatches = _contract_mismatches(damaged)
    assert any(
        "writing.restore-scene-version" in mismatch and "path parameters" in mismatch
        for mismatch in mismatches
    ), mismatches
    assert any(
        "writing.restore-scene-version" in mismatch and "body required" in mismatch
        for mismatch in mismatches
    ), mismatches


def test_the_declared_check_target_is_a_path_parameter_of_the_bound_route() -> None:
    registry = {operation.id: operation for operation in OPERATIONS}
    declared = [
        (operation_id, contract[6])
        for operation_id, contract in PINNED_CONTRACTS.items()
        if contract[6] is not None
    ]
    assert declared, "no pinned contract declares a check target"
    for operation_id, check_target in declared:
        route = _route(registry[operation_id].binding)
        path_parameters = {parameter.name for parameter in route.dependant.path_params}
        assert check_target in path_parameters, (
            f"{operation_id}: check target {check_target!r} is not a path parameter of "
            f"{route.path}; route carries {sorted(path_parameters)}"
        )


def test_consistency_accepts_an_optional_nullable_confirmation_digest() -> None:
    document = _openapi_operations()["start_consistency_api_knowledge_consistency__novel_id__post"][
        2
    ]
    body = cast("Mapping[str, object]", document["requestBody"])
    assert body.get("required", False) is False
    schema = cast("Mapping[str, object]", _json_schema(body))
    assert schema["anyOf"] == [
        {"$ref": "#/components/schemas/ConsistencyRequest"},
        {"type": "null"},
    ]
    components = cast(
        "Mapping[str, Mapping[str, Mapping[str, object]]]", APP.openapi()["components"]
    )
    request = components["schemas"]["ConsistencyRequest"]
    assert request.get("required", []) == []
    properties = cast("Mapping[str, Mapping[str, object]]", request["properties"])
    assert set(properties) == {"plan_digest"}
    assert properties["plan_digest"]["anyOf"] == [{"type": "string"}, {"type": "null"}]
