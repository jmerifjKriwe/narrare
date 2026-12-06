# The de-DE document titles and prose are these tests' own seeds, asserted
# verbatim — intentional characters, not confusable typos.
"""The generation guard over the whole stack's HTTP API.

Browserless by design: the leg drives the stack's HTTP surface only — the
settings catalogue's download and activation doors, the knowledge documents
and embedding state reads — so it runs before any screen of PR 2b exists.

The walk: an installed instance uploads two documents under the fake
environment generation, downloads the pinned ``tiny-embedder-test`` entry
through the settings API and activates it (the real 8-dimensional onnx model
probes and serves), and the state read flips to ``profile`` with both
documents stale. ``POST /api/knowledge/reembed`` answers 202 and the lane in
the API process moves the corpus through the real model — the state read
answers ``stale_documents: 0`` afterwards and every document's ``stale``
flag is false. The second test activates the sentence-output entry, another
profile of the same width: the documents go stale again — ids before widths
— and the job moves them once more.
"""

from typing import TYPE_CHECKING, Any

import pytest

from app.capabilities.knowledge.e2e.conftest import api_client, upload_document
from app.kernel.testing.jobs import wait_for_job

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

ENTRY = "tiny-embedder-test"
SENTENCE_ENTRY = "tiny-sentence-test"

DOC_ONE = "Die Mühle am Fluss gehört der Familie Brandt."
DOC_TWO = "Der Leuchtturm schwieg, und Nebel zog über das Dorf."


def _documents(client: Any) -> list[dict[str, Any]]:
    response = client.get("/api/knowledge/documents")
    response.raise_for_status()
    documents: list[dict[str, Any]] = response.json()
    return documents


def _download_and_activate(client: Any, entry_id: str) -> dict[str, Any]:
    """Download the entry through the settings API, wait for the job, then
    activate it through the same doors the catalogue page drives. Returns
    the activation's answer."""
    job_id = client.post(
        f"/api/settings/embedding-catalog/{entry_id}/download",
        json={"accept_license": True},
    ).json()["job_id"]
    assert wait_for_job(client, job_id)["status"] == "done"
    activated = client.post(f"/api/settings/embedding-catalog/{entry_id}/activate", json={})
    assert activated.status_code == 200, activated.text
    result: dict[str, Any] = activated.json()
    return result


def _reembed_and_wait(client: Any) -> dict[str, Any]:
    """The 202 enqueue and the lane's settle, the way the product's own
    caller polls them. Returns the job row."""
    accepted = client.post("/api/knowledge/reembed")
    assert accepted.status_code == 202, accepted.text
    body: dict[str, Any] = accepted.json()
    assert set(body) == {"job_id"}
    job = wait_for_job(client, body["job_id"])
    return job


def test_a_switch_marks_counts_and_the_job_moves(installed_catalog: Stack) -> None:
    """Two documents under the environment generation go stale at the
    switch, the state read counts them, and the 202 job moves them back
    inside — stale flags and state read answer together."""
    upload_document("Erstes.md", DOC_ONE)
    upload_document("Zweites.md", DOC_TWO)
    with api_client() as client:
        before = client.get("/api/knowledge/embedding")
        assert before.status_code == 200
        state = before.json()
        assert state["source"] == "environment"
        assert state["generation"] is None
        assert state["stale_documents"] == 0
        assert state["total_documents"] == 2
        assert state["job"] is None

        result = _download_and_activate(client, ENTRY)
        assert result["profile"]["is_active"] is True
        assert result["stale_documents"] == 2

        after = client.get("/api/knowledge/embedding").json()
        assert after["source"] == "profile"
        assert after["profile_id"] == result["profile"]["id"]
        assert after["generation"] == result["profile"]["id"]
        assert after["stale_documents"] == 2
        assert after["total_documents"] == 2
        assert after["job"] is None
        assert [document["stale"] for document in _documents(client)] == [True, True]

        job = _reembed_and_wait(client)
        assert job["status"] == "done" and job["progress"] == 100

        moved = client.get("/api/knowledge/embedding").json()
        assert moved["source"] == "profile"
        assert moved["stale_documents"] == 0
        assert moved["total_documents"] == 2
        assert moved["job"]["status"] == "done"
        assert moved["job"]["total_documents"] == 2
        assert [document["stale"] for document in _documents(client)] == [False, False]

        # Nothing stale now: the next ask is the refusal, not a second job.
        refused = client.post("/api/knowledge/reembed")
        assert refused.status_code == 409


def test_a_second_profile_of_the_same_width_does_not_mix(installed_catalog: Stack) -> None:
    """The sentence-output entry is another 8-dimensional profile: the
    documents go stale again at the switch — the guard compares ids before
    widths — and the job moves them onto the new generation."""
    upload_document("Erstes.md", DOC_ONE)
    upload_document("Zweites.md", DOC_TWO)
    with api_client() as client:
        first = _download_and_activate(client, ENTRY)
        assert first["stale_documents"] == 2
        assert _reembed_and_wait(client)["status"] == "done"
        assert client.get("/api/knowledge/embedding").json()["stale_documents"] == 0

        second = _download_and_activate(client, SENTENCE_ENTRY)
        assert second["profile"]["id"] != first["profile"]["id"]
        assert second["stale_documents"] == 2

        state = client.get("/api/knowledge/embedding").json()
        assert state["source"] == "profile"
        assert state["generation"] == second["profile"]["id"]
        assert state["stale_documents"] == 2
        assert [document["stale"] for document in _documents(client)] == [True, True]

        job = _reembed_and_wait(client)
        assert job["status"] == "done"

        moved = client.get("/api/knowledge/embedding").json()
        assert moved["generation"] == second["profile"]["id"]
        assert moved["stale_documents"] == 0
        assert [document["stale"] for document in _documents(client)] == [False, False]
