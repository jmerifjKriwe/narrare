"""The OpenAI-shaped embedding strategy: a real socket, real JSON, no vendor key.

The response shape is the one the vendors share — ``{"data": [{"embedding": [...],
"index": n}]}``. The width is whatever the model answers: the column stores any
width, and the corpus guard — not the schema — keeps one knowledge base
consistent. A configured ``dimensions`` is a truncation hint for vendors that
support one, never a requirement.
"""

import json

import pytest

from app.kernel.embeddings import FakeEmbeddingProvider
from app.kernel.embeddings.openai_compat import (
    DEFAULT_BATCH_SIZE,
    OpenAICompatibleEmbeddingProvider,
    OpenAIEmbeddingSettings,
)
from app.kernel.errors import SafeRuntimeError
from app.kernel.tests.vendor_server import vendor_server

TEXTS = ["Der Leuchtturm war dunkel.", "Der Nebel hob sich vom See."]


def _vector(seed: float, width: int) -> list[float]:
    return [seed] * width


def _response(vectors: list[list[float]], *, indices: list[int] | None = None) -> str:
    order = indices if indices is not None else list(range(len(vectors)))
    return json.dumps(
        {
            "data": [
                {"object": "embedding", "index": index, "embedding": vector}
                for index, vector in zip(order, vectors, strict=True)
            ],
            "model": "test-embedding-model",
        }
    )


def _provider(
    base_url: str,
    model: str = "test-embedding-model",
    api_key: str = "test-key",
    dimensions: int | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> OpenAICompatibleEmbeddingProvider:
    return OpenAICompatibleEmbeddingProvider(
        OpenAIEmbeddingSettings(
            base_url=base_url,
            model=model,
            api_key=api_key,
            dimensions=dimensions,
            batch_size=batch_size,
        )
    )


async def test_one_vector_per_text_comes_back_in_the_order_of_the_texts() -> None:
    # The vendor answers in its own order and at its native width; the strategy
    # owes the caller the order of its input, because the caller pairs vectors
    # with chunks by index.
    reversed_indices = [1, 0]
    with vendor_server(
        body=_response([_vector(2.0, 768), _vector(1.0, 768)], indices=reversed_indices)
    ) as vendor:
        vectors = await _provider(vendor.base_url).embed(TEXTS)

    assert len(vectors) == 2
    assert all(len(vector) == 768 for vector in vectors)
    assert vectors[0][0] == 1.0
    assert vectors[1][0] == 2.0


async def test_no_dimensions_hint_means_the_models_native_width() -> None:
    with vendor_server(body=_response([_vector(1.0, 1536), _vector(2.0, 1536)])) as vendor:
        vectors = await _provider(vendor.base_url).embed(TEXTS)
        sent = vendor.last

    assert all(len(vector) == 1536 for vector in vectors)
    assert "dimensions" not in sent["body"]


async def test_a_configured_dimensions_hint_is_sent_to_the_vendor() -> None:
    # A truncation-capable vendor (OpenAI's v3 models) can be asked for less
    # than its native width; that is a storage choice, not a schema constraint.
    with vendor_server(body=_response([_vector(1.0, 384), _vector(2.0, 384)])) as vendor:
        await _provider(vendor.base_url, dimensions=384).embed(TEXTS)

    assert vendor.last["body"]["dimensions"] == 384


async def test_the_request_carries_model_input_and_key() -> None:
    with vendor_server(body=_response([_vector(1.0, 384), _vector(2.0, 384)])) as vendor:
        await _provider(vendor.base_url).embed(TEXTS)
        sent = vendor.last

    assert sent["path"] == "/v1/embeddings"
    assert sent["body"]["model"] == "test-embedding-model"
    assert sent["body"]["input"] == TEXTS
    assert sent["headers"]["Authorization"] == "Bearer test-key"


async def test_texts_go_out_in_batches_and_come_back_in_input_order() -> None:
    # A document's chunks arrive as one list; a slow local model would outlast
    # the read timeout if the whole list went in one request. Three requests
    # here: 16, 16 and the last 3 — and the vectors still line up by position.
    texts = [f"Absatz {index}" for index in range(35)]
    bodies = [
        _response([_vector(float(offset + index), 768) for index in range(size)])
        for offset, size in ((0, 16), (16, 16), (32, 3))
    ]
    with vendor_server(bodies=bodies) as vendor:
        vectors = await _provider(vendor.base_url, batch_size=16).embed(texts)

    assert [request["body"]["input"] for request in vendor.received] == [
        texts[0:16],
        texts[16:32],
        texts[32:35],
    ]
    assert [vector[0] for vector in vectors] == [float(index) for index in range(35)]


async def test_a_batch_size_of_one_is_one_request_per_text() -> None:
    texts = [*TEXTS, "Der Damm hielt."]
    bodies = [_response([_vector(float(index), 384)]) for index in range(len(texts))]
    with vendor_server(bodies=bodies) as vendor:
        vectors = await _provider(vendor.base_url, batch_size=1).embed(texts)

    assert [request["body"]["input"] for request in vendor.received] == [[text] for text in texts]
    assert [vector[0] for vector in vectors] == [0.0, 1.0, 2.0]


async def test_a_refusal_in_a_later_batch_stops_the_call() -> None:
    # The loop is the only place with partial state: the first batch is
    # accepted, the second is refused, and nothing reaches the caller.
    texts = [f"Absatz {index}" for index in range(3)]
    refusal = json.dumps({"error": {"message": "Incorrect API key provided"}})
    with (
        vendor_server(
            bodies=[_response([_vector(1.0, 384), _vector(2.0, 384)])],
            body=refusal,
            statuses=[200, 401],
        ) as vendor,
        pytest.raises(RuntimeError, match="401"),
    ):
        await _provider(vendor.base_url, batch_size=2).embed(texts)

    assert len(vendor.received) == 2


async def test_a_width_change_between_batches_raises() -> None:
    # One width inside a batch is already a refusal; a vendor that switches
    # width between batches would put both in one column, so that is too.
    texts = [f"Absatz {index}" for index in range(3)]
    bodies = [
        _response([_vector(1.0, 384), _vector(2.0, 384)]),
        _response([_vector(3.0, 768)]),
    ]
    with (
        vendor_server(bodies=bodies) as vendor,
        pytest.raises(RuntimeError, match="width"),
    ):
        await _provider(vendor.base_url, batch_size=2).embed(texts)


async def test_a_response_of_mixed_widths_raises() -> None:
    # The caller stores the vectors in one column and compares them against one
    # query; two widths in one batch would corrupt the corpus silently.
    mixed = json.dumps(
        {
            "data": [
                {"index": 0, "embedding": _vector(1.0, 384)},
                {"index": 1, "embedding": _vector(1.0, 768)},
            ]
        }
    )
    with (
        vendor_server(body=mixed) as vendor,
        pytest.raises(RuntimeError, match="width"),
    ):
        await _provider(vendor.base_url).embed(TEXTS)


async def test_a_response_of_another_count_than_the_texts_raises() -> None:
    short = _response([_vector(1.0, 384)])
    with (
        vendor_server(body=short) as vendor,
        pytest.raises(RuntimeError, match="2 texts"),
    ):
        await _provider(vendor.base_url).embed(TEXTS)


async def test_no_texts_means_no_request() -> None:
    with vendor_server(body=_response([])) as vendor:
        assert await _provider(vendor.base_url).embed([]) == []
        assert vendor.received == []


async def test_a_refused_request_raises() -> None:
    marker = "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18"
    refusal = json.dumps({"error": {"message": marker}})
    with (
        vendor_server(body=refusal, status=401) as vendor,
        pytest.raises(RuntimeError, match="401") as raised,
    ):
        await _provider(vendor.base_url).embed(TEXTS[:1])
    assert marker not in str(raised.value)
    assert raised.value.__cause__ is None


@pytest.mark.parametrize(
    "payload",
    [
        "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18",
        {"data": "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18"},
        {"data": [None]},
        {"data": [{"index": 0}]},
        {"data": [{"index": True, "embedding": [0.1]}]},
        {"data": [{"index": 0, "embedding": "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18"}]},
        {"data": [{"index": 0, "embedding": [0.1, "SENTINEL-PROSE-18"]}]},
    ],
)
async def test_a_response_of_an_unexpected_shape_is_a_safe_refusal(payload: object) -> None:
    """A well-formed JSON body of the wrong shape is a fixed safe refusal.

    It never leaks a raw TypeError/KeyError (or the payload's text) out of
    the adapter: the sentence is ours, with no chained cause.
    """
    marker_key, marker_prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    with (
        vendor_server(body=json.dumps(payload)) as vendor,
        pytest.raises(SafeRuntimeError) as raised,
    ):
        await _provider(vendor.base_url).embed(TEXTS[:1])
    failure = raised.value
    assert str(failure) == "the embedding endpoint answered an unexpected shape"
    assert marker_key not in str(failure) and marker_prose not in str(failure)
    assert failure.__cause__ is None
    assert failure.__context__ is None


def test_a_remote_provider_without_a_key_reports_what_it_needs() -> None:
    settings = OpenAIEmbeddingSettings(
        base_url="https://api.openai.com/v1", model="", api_key="", dimensions=None
    )
    assert any("NARRE_EMBEDDING_MODEL" in problem for problem in settings.problems())
    assert any("NARRE_EMBEDDING_API_KEY" in problem for problem in settings.problems())


def test_a_local_provider_needs_no_key() -> None:
    settings = OpenAIEmbeddingSettings(
        base_url="http://localhost:11434/v1",
        model="nomic-embed-text",
        api_key="",
        dimensions=None,
    )
    assert settings.problems() == []


@pytest.mark.parametrize("value", [None, "  "])
def test_an_unset_or_blank_batch_size_keeps_the_default(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv("NARRE_EMBEDDING_BATCH_SIZE", raising=False)
    else:
        monkeypatch.setenv("NARRE_EMBEDDING_BATCH_SIZE", value)
    assert OpenAIEmbeddingSettings.from_environment().batch_size == DEFAULT_BATCH_SIZE


def test_a_configured_batch_size_is_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.kernel.network import endpoint_origin

    monkeypatch.setenv("NARRE_EMBEDDING_BATCH_SIZE", "1")
    assert OpenAIEmbeddingSettings.from_environment().batch_size == 1
    default = "https://api.openai.com"
    monkeypatch.delenv("NARRE_EMBEDDING_BASE_URL", raising=False)
    assert endpoint_origin(OpenAIEmbeddingSettings.from_environment().base_url) == default
    for value, expected in (
        ("", default),
        ("http://127.0.0.1:11434/v1/", "http://127.0.0.1:11434"),
    ):
        monkeypatch.setenv("NARRE_EMBEDDING_BASE_URL", value)
        assert endpoint_origin(OpenAIEmbeddingSettings.from_environment().base_url) == expected


@pytest.mark.parametrize("value", ["0", "-4", "zwölf", "1.5"])
def test_a_batch_size_that_is_not_a_whole_number_of_one_or_more_fails_fast(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    # Like the other settings here: a value that could only fail on the first
    # upload refuses startup instead, naming the variable.
    monkeypatch.setenv("NARRE_EMBEDDING_BATCH_SIZE", value)
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_BATCH_SIZE"):
        OpenAIEmbeddingSettings.from_environment()


@pytest.mark.parametrize("value", [None, "  "])
def test_an_unset_or_blank_dimensions_hint_means_no_hint(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv("NARRE_EMBEDDING_DIMENSIONS", raising=False)
    else:
        monkeypatch.setenv("NARRE_EMBEDDING_DIMENSIONS", value)
    assert OpenAIEmbeddingSettings.from_environment().dimensions is None


def test_a_configured_dimensions_hint_is_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_DIMENSIONS", "384")
    assert OpenAIEmbeddingSettings.from_environment().dimensions == 384


@pytest.mark.parametrize("value", ["0", "-4", "768px", "zwölf", "1.5"])
def test_a_dimensions_hint_that_is_not_a_whole_number_of_one_or_more_fails_fast(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    # The hint is sent as ``dimensions`` on the first request; a number below 1
    # would only be refused there, so startup refuses it first, naming it.
    monkeypatch.setenv("NARRE_EMBEDDING_DIMENSIONS", value)
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_DIMENSIONS") as refused:
        OpenAIEmbeddingSettings.from_environment()
    assert value in str(refused.value)


def test_the_description_names_the_model_and_the_endpoint() -> None:
    # The whole line, not the pieces: `"api.openai.com" in described` is the
    # URL-substring shape a sanitizer would use, and static analysis reads it
    # as one. The exact text pins more anyway.
    described = _provider("https://api.openai.com/v1", model="text-embedding-3-small").describe()
    assert described == (
        "openai-compatible model=text-embedding-3-small base_url=https://api.openai.com/v1"
    )


def test_the_description_names_a_configured_batch_size() -> None:
    # The startup line is the one place an operator sees the value that decides
    # how much text one request carries.
    described = _provider("https://api.openai.com/v1", batch_size=4).describe()
    assert described.endswith(" batch_size=4")


def test_the_description_names_a_configured_truncation_hint() -> None:
    described = _provider(
        "https://api.openai.com/v1", model="text-embedding-3-small", dimensions=384
    ).describe()
    assert "dimensions=384" in described


async def test_the_http_adapter_accepts_a_role_and_ignores_it() -> None:
    with vendor_server(body=_response([_vector(1.0, 768)])) as vendor:
        provider = _provider(vendor.base_url)
        plain = await provider.embed(["ein Text"])
        queried = await provider.embed(["ein Text"], role="query")
    assert plain == queried


async def test_the_fake_adapter_accepts_a_non_default_role_and_keeps_its_vectors() -> None:
    """The runtime witness for the fake's ``role`` parameter: it works and ignores.

    The contract now carries the role through every adapter; without a call
    that passes a non-default one, a signature that drops it would pass every
    test while changing no behavior this suite could see.
    """
    provider = FakeEmbeddingProvider()
    assert await provider.embed(["x"], role="query") == await provider.embed(["x"])
