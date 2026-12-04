"""The files vendor: a Hub-shaped file server for the download tests and the E2E.

The downloader speaks the Hub's file shape — ``{source}/{repo}/resolve/main/{file}``,
``Content-Length``, ``Range`` — and its tests point it at this vendor instead of
huggingface.co: real HTTP framing, real truncation, real sockets, no network.
The mirror directory carries ``<repo>/<file>``; the ``/resolve/main/`` segment
between them is the Hub's routing, not the disk's. ``truncate`` closes a
matching response after so many bytes while ``Content-Length`` still names the
whole file — the wire shape of a connection dying mid-stream, which is how a
resume test interrupts a download deterministically.
"""

import shutil
from collections.abc import Generator  # noqa: TC003
from pathlib import Path

import httpx
import pytest

from app.kernel.testing.vendor import FilesVendor, files_vendor

TINY_ASSETS = Path(__file__).resolve().parents[1] / "testing" / "assets" / "tiny-embedder"
REPO = "test/tiny-embedder"
MODEL_PATH = f"/{REPO}/resolve/main/model.onnx"
TOKENIZER_PATH = f"/{REPO}/resolve/main/tokenizer.json"


@pytest.fixture
def vendor(tmp_path: Path) -> Generator[FilesVendor]:
    """The vendor over a mirror of the committed tiny assets."""
    target = tmp_path / REPO
    target.mkdir(parents=True)
    shutil.copy(TINY_ASSETS / "model.onnx", target / "model.onnx")
    shutil.copy(TINY_ASSETS / "tokenizer.json", target / "tokenizer.json")
    with files_vendor(tmp_path) as vendor:
        yield vendor


@pytest.fixture
def client() -> Generator[httpx.Client]:
    with httpx.Client() as client:
        yield client


def test_the_base_url_is_the_bare_origin(vendor: FilesVendor) -> None:
    """The Hub's file URLs hang off the host root: no ``/v1`` suffix."""
    assert vendor.base_url.startswith("http://127.0.0.1:")
    assert not vendor.base_url.endswith("/v1")


def test_a_hub_path_serves_the_mirrored_file_with_content_length(
    vendor: FilesVendor, client: httpx.Client
) -> None:
    data = (TINY_ASSETS / "model.onnx").read_bytes()
    response = client.get(f"{vendor.base_url}{MODEL_PATH}")
    assert response.status_code == 200
    assert response.content == data
    assert response.headers["Content-Length"] == str(len(data))
    assert response.headers["Accept-Ranges"] == "bytes"


def test_a_range_request_answers_206_with_content_range_and_the_slice(
    vendor: FilesVendor, client: httpx.Client
) -> None:
    data = (TINY_ASSETS / "model.onnx").read_bytes()
    response = client.get(f"{vendor.base_url}{MODEL_PATH}", headers={"Range": "bytes=100-"})
    assert response.status_code == 206
    assert response.headers["Content-Range"] == f"bytes 100-{len(data) - 1}/{len(data)}"
    assert response.headers["Content-Length"] == str(len(data) - 100)
    assert response.content == data[100:]


def test_every_request_is_recorded_with_path_and_headers(
    vendor: FilesVendor, client: httpx.Client
) -> None:
    client.get(f"{vendor.base_url}{MODEL_PATH}", headers={"Range": "bytes=0-"})
    client.get(f"{vendor.base_url}{TOKENIZER_PATH}")
    assert [request.path for request in vendor.requests] == [MODEL_PATH, TOKENIZER_PATH]
    first = vendor.requests[0]
    # The record reads by any spelling of a header's name: the tests spell
    # ``Range``, httpx sends ``range`` on the wire.
    assert first.headers["Range"] == "bytes=0-"
    assert first.headers["range"] == "bytes=0-"
    assert first.headers["host"].startswith("127.0.0.1:")


def test_truncate_closes_a_matching_response_early(
    vendor: FilesVendor, client: httpx.Client
) -> None:
    data = (TINY_ASSETS / "model.onnx").read_bytes()
    tokenizer = (TINY_ASSETS / "tokenizer.json").read_bytes()
    vendor.truncate, vendor.truncate_path = 100, "model.onnx"
    with client.stream("GET", f"{vendor.base_url}{MODEL_PATH}") as response:
        # The declared length still names the whole file — that lie is what
        # makes the client's read fail with a RemoteProtocolError, and what
        # the downloader's resume tests ride on.
        assert response.headers["Content-Length"] == str(len(data))
        received = bytearray()
        with pytest.raises(httpx.RemoteProtocolError):
            for chunk in response.iter_bytes():
                received += chunk
        assert bytes(received) == data[:100]
    assert client.get(f"{vendor.base_url}{TOKENIZER_PATH}").content == tokenizer
    vendor.truncate, vendor.truncate_path = 5, None
    with client.stream("GET", f"{vendor.base_url}{TOKENIZER_PATH}") as response:
        received = bytearray()
        with pytest.raises(httpx.RemoteProtocolError):
            for chunk in response.iter_bytes():
                received += chunk
        assert bytes(received) == tokenizer[:5]


def test_a_missing_file_answers_404_and_is_recorded(
    vendor: FilesVendor, client: httpx.Client
) -> None:
    response = client.get(f"{vendor.base_url}/{REPO}/resolve/main/nope.onnx")
    assert response.status_code == 404
    assert [request.path for request in vendor.requests] == [f"/{REPO}/resolve/main/nope.onnx"]


def test_ignore_ranges_answers_the_whole_file(vendor: FilesVendor, client: httpx.Client) -> None:
    """A plain static mirror: the ``Range`` header arrives and is ignored."""
    data = (TINY_ASSETS / "model.onnx").read_bytes()
    vendor.ignore_ranges = True
    response = client.get(f"{vendor.base_url}{MODEL_PATH}", headers={"Range": "bytes=100-"})
    assert response.status_code == 200
    assert response.content == data
