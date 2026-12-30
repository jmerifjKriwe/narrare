"""Proposals: create under the flush stamp, decide per hunk exactly once (2.2).

The contract the panel stands on: a generation over a passage is stored
with paragraph hunks offset into the stored base; accepting hunks in any
order composes into the scene through the proposal's running CAS stamp;
an outside edit stales the proposal and its accept writes no prose; a
second decision on a decided hunk refuses on either door. The provider is
a stub at the boundary (the continuation suite's pattern) — everything
below it is the real stack, and one leg runs the product fake's own
rewrite branch under the suite's ``NARRE_ALLOW_FAKE=1``.
"""

import asyncio
from collections.abc import AsyncIterator  # noqa: TC003
from datetime import date  # noqa: TC003
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.api.main import app
from app.capabilities.writing import proposals as proposals_module
from app.capabilities.writing.repository import DailyWordsRepository
from app.capabilities.writing.schemas import CodedErrorRead
from app.capabilities.writing.service import WritingService
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.llm.contract import (
    DONE,
    PURPOSE_PREFIX,
    PURPOSE_REWRITE,
    SOURCE_PREFIX,
    CompletionEvent,
    CompletionRequest,
    Delta,
)
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.secrets import KeyUnavailableError

if TYPE_CHECKING:
    from app.kernel.llm.execution.policy import AttemptObserver

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")
BODY = "Alpha one.\n\nBeta two.\n\nGamma three."
PROPOSED = "Alpha ONE.\n\nBeta two.\n\nGamma THREE."


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


class _ScriptedProvider:
    """A provider boundary that answers one scripted passage and keeps the request."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.request: CompletionRequest | None = None

    def describe(self) -> str:
        return "stub"

    def configuration_problems(self) -> list[str]:
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        self.request = request
        yield Delta(text=self.answer)
        yield DONE

    async def list_models(self) -> list[str]:
        return []


def _install_stub(monkeypatch: pytest.MonkeyPatch, answer: str) -> _ScriptedProvider:
    provider = _ScriptedProvider(answer)
    resolved = ResolvedProvider(
        provider=provider,
        profile_id=None,
        kind="fake",
        model="stub",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )

    async def _resolve(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        assert task_key == "writing.rewrite"
        return resolved

    monkeypatch.setattr(proposals_module, "require_provider", _resolve)
    return provider


async def _setup_scene(
    client: AsyncClient, body: str = BODY
) -> tuple[str, str, str, dict[str, Any]]:
    """A novel, chapter and scene; returns ids and the scene read (stamp included)."""
    novel = await client.post("/api/writing/novels", json={"title": "Der Nebel"})
    assert novel.status_code == 201
    novel_id = novel.json()["id"]
    chapter = await client.post(
        f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ankunft"}
    )
    assert chapter.status_code == 201
    scene = await client.post(
        f"/api/writing/chapters/{chapter.json()['id']}/scenes", json={"body": body}
    )
    assert scene.status_code == 201
    read = scene.json()
    return novel_id, chapter.json()["id"], read["id"], read


def _proposals_path(novel_id: str, scene_id: str) -> str:
    return f"/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals"


async def _create(
    client: AsyncClient, novel_id: str, scene_id: str, read: dict[str, Any], **overrides: object
) -> dict[str, Any]:
    payload = {
        "passage": read["body"],
        "instruction": "Make the first and last sentences louder.",
        "expected_version": read["body_version"],
        **overrides,
    }
    response = await client.post(_proposals_path(novel_id, scene_id), json=payload)
    assert response.status_code == 201, response.text
    return response.json()["proposal"]


def _hunk_path(novel_id: str, scene_id: str, proposal_id: str, hunk_id: str, verb: str) -> str:
    return f"{_proposals_path(novel_id, scene_id)}/{proposal_id}/hunks/{hunk_id}/{verb}"


async def test_create_stores_paragraph_hunks_with_run_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _install_stub(monkeypatch, PROPOSED)
    async with _client() as client:
        novel_id, _chapter, scene_id, read = await _setup_scene(client)
        proposal = await _create(client, novel_id, scene_id, read)

        assert proposal["kind"] == "rewrite"
        assert proposal["status"] == "pending"
        assert proposal["novel_id"] == novel_id
        assert proposal["scene_id"] == scene_id
        assert proposal["body_version"] == read["body_version"]
        assert proposal["base_passage"] == read["body"]
        assert proposal["base_start"] == 0
        assert proposal["instruction"] == "Make the first and last sentences louder."
        assert len(proposal["prompt_version"]) == 64
        assert len(proposal["schema_version"]) == 64
        assert len(proposal["model_config_hash"]) == 64
        assert proposal["job_id"] is None
        assert proposal["run_id"] is None
        assert proposal["source_version_id"] is None
        # Two changed regions (Beta unchanged between them): two hunks.
        assert [hunk["ordinal"] for hunk in proposal["hunks"]] == [0, 1]
        assert proposal["hunks"][0]["quote"] == "Alpha one."
        assert proposal["hunks"][0]["replacement"] == "Alpha ONE."
        assert proposal["hunks"][1]["quote"] == "\n\nGamma three."
        assert proposal["hunks"][1]["replacement"] == "\n\nGamma THREE."
        assert all(hunk["status"] == "pending" for hunk in proposal["hunks"])
        assert all(hunk["decided_at"] is None for hunk in proposal["hunks"])

        listed = await client.get(_proposals_path(novel_id, scene_id), params={"status": "pending"})
        assert listed.status_code == 200
        assert [row["id"] for row in listed.json()] == [proposal["id"]]

    # The generation rode the purpose marker, the resolved limit and the source passage.
    assert provider.request is not None
    assert provider.request.max_tokens == 4_096
    prompt = provider.request.messages[0].content
    assert f"{PURPOSE_PREFIX}{PURPOSE_REWRITE}" in prompt
    assert f"{SOURCE_PREFIX}{read['body']}" in prompt
    async with Session() as session:
        audit = (
            await session.execute(
                text("SELECT task_key, calls, errors, cost_usd, priced_calls FROM llm_usage_daily")
            )
        ).one()
    assert audit.task_key == "writing.rewrite"
    assert (audit.calls, audit.errors) == (1, 0)
    assert audit.cost_usd == 0.0
    assert audit.priced_calls == 1


async def test_a_successful_rewrite_booking_stands_when_the_proposal_write_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The attempt is booked in its own short transaction: a failed proposal
    write leaves no proposal but keeps the anonymous count."""
    _install_stub(monkeypatch, PROPOSED)
    from app.capabilities.writing.proposal_repository import ProposalHunkRepository

    async def fail_hunks(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("proposal write failed")

    monkeypatch.setattr(ProposalHunkRepository, "create_many", fail_hunks)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        with pytest.raises(RuntimeError, match="proposal write failed"):
            await client.post(
                _proposals_path(novel_id, scene_id),
                json={"passage": read["body"], "expected_version": read["body_version"]},
            )
        listed = await client.get(_proposals_path(novel_id, scene_id))
    assert listed.json() == []
    async with Session() as session:
        count = await session.scalar(
            text("SELECT calls FROM llm_usage_daily WHERE task_key = 'writing.rewrite'")
        )
    assert count == 1


async def test_two_sequential_accepts_in_odd_order_compose(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_stub(monkeypatch, PROPOSED)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        proposal = await _create(client, novel_id, scene_id, read)
        first, second = proposal["hunks"]

        # The later hunk first: the stamp advances by the proposal's own
        # accept, so the earlier hunk is not stale.
        accepted_second = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], second["id"], "accept")
        )
        assert accepted_second.status_code == 200, accepted_second.text
        scene_after = accepted_second.json()
        assert scene_after["body"] == "Alpha one.\n\nBeta two.\n\nGamma THREE."
        assert scene_after["body_version"] != read["body_version"]

        partial = await client.get(
            _proposals_path(novel_id, scene_id), params={"status": "partially_applied"}
        )
        assert [row["id"] for row in partial.json()] == [proposal["id"]]
        assert partial.json()[0]["body_version"] == scene_after["body_version"]
        assert partial.json()[0]["hunks"][0]["status"] == "pending"
        assert partial.json()[0]["hunks"][1]["status"] == "accepted"
        assert partial.json()[0]["hunks"][1]["decided_at"] is not None

        accepted_first = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], first["id"], "accept")
        )
        assert accepted_first.status_code == 200, accepted_first.text
        assert accepted_first.json()["body"] == PROPOSED

        applied = await client.get(
            _proposals_path(novel_id, scene_id), params={"status": "applied"}
        )
        assert [row["id"] for row in applied.json()] == [proposal["id"]]
        pending = await client.get(
            _proposals_path(novel_id, scene_id), params={"status": "pending"}
        )
        assert pending.json() == []


@pytest.mark.parametrize("operation", ["create", "accept"])
async def test_create_and_accept_compare_through_the_seam(
    monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """A proposal's creation and its hunk's acceptance each ask the compare seam
    (``scene_compare``) for the stamp verdict: the symbols the ``proposals``
    module binds are patched there, and each request is seen asking exactly in
    today's order -- the creation twice, once before and once after the
    generation, and never for a delta (it writes no prose); the acceptance once,
    then the word delta once -- with the carried or stored stamp and the
    committed prose."""
    real_stamp_differs, real_word_delta = (
        proposals_module.stamp_differs,
        proposals_module.word_delta,
    )
    seen: list[tuple[object, ...]] = []

    def stamp_differs(stamp: str | None, body: str) -> bool:
        seen.append(("stamp_differs", stamp, body))
        return real_stamp_differs(stamp, body)

    def word_delta(counts: list[int] | None) -> int:
        seen.append(("word_delta", counts))
        return real_word_delta(counts)

    _install_stub(monkeypatch, PROPOSED)
    async with _client() as client:
        novel_id, _chapter, scene_id, read = await _setup_scene(client)
        if operation == "create":
            monkeypatch.setattr(proposals_module, "stamp_differs", stamp_differs)
            monkeypatch.setattr(proposals_module, "word_delta", word_delta)
            response = await client.post(
                _proposals_path(novel_id, scene_id),
                json={"passage": read["body"], "expected_version": read["body_version"]},
            )
            asks = [
                ("stamp_differs", read["body_version"], BODY),
                ("stamp_differs", read["body_version"], BODY),
            ]
        else:
            # The proposal that stores the stamp runs unspied: only the accept's asks count.
            proposal = await _create(client, novel_id, scene_id, read)
            monkeypatch.setattr(proposals_module, "stamp_differs", stamp_differs)
            monkeypatch.setattr(proposals_module, "word_delta", word_delta)
            response = await client.post(
                _hunk_path(novel_id, scene_id, proposal["id"], proposal["hunks"][0]["id"], "accept")
            )
            asks = [("stamp_differs", read["body_version"], BODY), ("word_delta", [6, 6])]
            assert response.json()["body"] == "Alpha ONE.\n\nBeta two.\n\nGamma three."

    assert response.status_code == (201 if operation == "create" else 200), response.text
    assert seen == asks


async def test_a_decided_hunk_refuses_the_second_decision_on_either_door(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_stub(monkeypatch, PROPOSED)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        proposal = await _create(client, novel_id, scene_id, read)
        first, second = proposal["hunks"]

        accepted = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], first["id"], "accept")
        )
        assert accepted.status_code == 200
        discarded = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], second["id"], "discard")
        )
        assert discarded.status_code == 200, discarded.text
        assert discarded.json()["status"] == "applied"

        for hunk, verb in (
            (first, "accept"),
            (first, "discard"),
            (second, "accept"),
            (second, "discard"),
        ):
            refused = await client.post(
                _hunk_path(novel_id, scene_id, proposal["id"], hunk["id"], verb)
            )
            assert refused.status_code == 409, (verb, refused.text)
            detail = refused.json()["detail"]
            assert detail["code"] == "hunk_already_decided"
            assert detail["hunk_id"] == hunk["id"]
            assert detail["proposal_id"] == proposal["id"]

        # The refusals changed nothing: only the first replacement landed.
        scene = await client.get(f"/api/writing/scenes/{scene_id}")
        assert scene.json()["body"] == "Alpha ONE.\n\nBeta two.\n\nGamma three."


async def test_stale_accept_writes_no_prose_and_marks_the_proposal_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_stub(monkeypatch, PROPOSED)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        proposal = await _create(client, novel_id, scene_id, read)
        first = proposal["hunks"][0]

        # An intervening autosave edit moves the scene stamp.
        edited_body = read["body"] + "\n\nAn edited tail."
        edited = await client.put(
            f"/api/writing/scenes/{scene_id}",
            json={"body": edited_body, "expected_version": read["body_version"]},
        )
        assert edited.status_code == 200, edited.text

        refused = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], first["id"], "accept")
        )
        assert refused.status_code == 409, refused.text
        detail = refused.json()["detail"]
        assert detail["code"] == "proposal-stale"
        assert detail["proposal_id"] == proposal["id"]
        assert detail["scene"]["body"] == edited_body

        # Byte-identical prose: the refusal wrote nothing.
        scene = await client.get(f"/api/writing/scenes/{scene_id}")
        assert scene.json()["body"] == edited_body

        stale = await client.get(_proposals_path(novel_id, scene_id), params={"status": "stale"})
        assert [row["id"] for row in stale.json()] == [proposal["id"]]

        # Accept stays refused on the stale proposal; discard is allowed.
        refused_again = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], first["id"], "accept")
        )
        assert refused_again.status_code == 409
        assert refused_again.json()["detail"]["code"] == "proposal-stale"

        discarded = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], first["id"], "discard")
        )
        assert discarded.status_code == 200, discarded.text
        assert discarded.json()["status"] == "stale"  # the sibling still pends
        last = discarded
        for hunk in discarded.json()["hunks"][1:]:
            last = await client.post(
                _hunk_path(novel_id, scene_id, proposal["id"], hunk["id"], "discard")
            )
            assert last.status_code == 200
        assert last.json()["status"] == "discarded"
        scene = await client.get(f"/api/writing/scenes/{scene_id}")
        assert scene.json()["body"] == edited_body


async def test_create_with_a_moved_stamp_refuses_before_any_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _install_stub(monkeypatch, PROPOSED)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        response = await client.post(
            _proposals_path(novel_id, scene_id),
            json={
                "passage": read["body"],
                "expected_version": "0" * 64,
            },
        )
        assert response.status_code == 409, response.text
        assert response.json()["detail"]["code"] == "scene_conflict"
        assert response.json()["detail"]["scene"]["body"] == read["body"]
        listed = await client.get(_proposals_path(novel_id, scene_id))
        assert listed.json() == []
    assert provider.request is None


async def test_an_ambiguous_selection_refuses_and_stores_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _install_stub(monkeypatch, "Same-ish.\n\nSame.")
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client, body="Same.\n\nSame.")
        response = await client.post(
            _proposals_path(novel_id, scene_id),
            json={"passage": "Same.", "expected_version": read["body_version"]},
        )
        assert response.status_code == 409, response.text
        absent = await client.post(
            _proposals_path(novel_id, scene_id),
            json={"passage": "Not in the scene.", "expected_version": read["body_version"]},
        )
        assert absent.status_code == 409
        listed = await client.get(_proposals_path(novel_id, scene_id))
        assert listed.json() == []
    assert provider.request is None


async def test_a_no_change_generation_stores_no_proposal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_stub(monkeypatch, BODY)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        response = await client.post(
            _proposals_path(novel_id, scene_id),
            json={"passage": read["body"], "expected_version": read["body_version"]},
        )
        assert response.status_code == 201, response.text
        assert response.json() == {"proposal": None}
        listed = await client.get(_proposals_path(novel_id, scene_id))
        assert listed.json() == []


async def test_discard_transitions_and_the_proposal_discard_precedence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _install_stub(monkeypatch, PROPOSED)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        proposal = await _create(client, novel_id, scene_id, read)
        first, second = proposal["hunks"]

        # Discarding one hunk while another pends leaves the status alone.
        after = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], first["id"], "discard")
        )
        assert after.json()["status"] == "pending"
        assert after.json()["hunks"][0]["status"] == "discarded"
        assert after.json()["hunks"][0]["decided_at"] is not None

        # Accept the rest: the last pending decision lands it applied.
        accepted = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], second["id"], "accept")
        )
        assert accepted.status_code == 200

        # A second proposal, discarded whole after one accept: the
        # precedence rule lands it applied, never discarded.
        read_now = (await client.get(f"/api/writing/scenes/{scene_id}")).json()
        second_proposal = await _create(client, novel_id, scene_id, read_now)
        lead = second_proposal["hunks"][0]
        accepted_lead = await client.post(
            _hunk_path(novel_id, scene_id, second_proposal["id"], lead["id"], "accept")
        )
        assert accepted_lead.status_code == 200, accepted_lead.text
        whole = await client.post(
            f"{_proposals_path(novel_id, scene_id)}/{second_proposal['id']}/discard"
        )
        assert whole.status_code == 200, whole.text
        assert whole.json()["status"] == "applied"
        assert all(hunk["status"] != "pending" for hunk in whole.json()["hunks"])

        # And a proposal discarded whole with no accept lands discarded.
        provider.answer = "Alpha ONE.\n\nBeta TWO.\n\nGamma THREE."
        read_now = (await client.get(f"/api/writing/scenes/{scene_id}")).json()
        third = await _create(client, novel_id, scene_id, read_now)
        whole = await client.post(f"{_proposals_path(novel_id, scene_id)}/{third['id']}/discard")
        assert whole.json()["status"] == "discarded"


async def _seed_foreign_lineage() -> tuple[str, str]:
    """A novel and scene another user owns — the boundary's other side."""
    await seed_user(OTHER_USER)
    novel_id, chapter_id, scene_id = uuid4(), uuid4(), uuid4()
    async with Session() as session:
        await session.execute(
            text(
                "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                "VALUES (:id, :user_id, 'Fremd', now(), now())"
            ),
            {"id": str(novel_id), "user_id": str(OTHER_USER)},
        )
        await session.execute(
            text(
                "INSERT INTO chapters "
                "(id, user_id, novel_id, title, position, created_at, updated_at) "
                "VALUES (:id, :user_id, :novel_id, '', 0, now(), now())"
            ),
            {"id": str(chapter_id), "user_id": str(OTHER_USER), "novel_id": str(novel_id)},
        )
        await session.execute(
            text(
                "INSERT INTO scenes "
                "(id, user_id, chapter_id, position, title, body, created_at, updated_at) "
                "VALUES (:id, :user_id, :chapter_id, 1, '', 'Foreign prose.', now(), now())"
            ),
            {"id": str(scene_id), "user_id": str(OTHER_USER), "chapter_id": str(chapter_id)},
        )
        await session.commit()
    return str(novel_id), str(scene_id)


async def test_another_users_lineage_is_invisible_to_every_door(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_stub(monkeypatch, PROPOSED)
    foreign_novel, foreign_scene = await _seed_foreign_lineage()
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        proposal = await _create(client, novel_id, scene_id, read)
        hunk_id = proposal["hunks"][0]["id"]
        stamp = read["body_version"]

        # The foreign novel/scene pair answers the scoped absences everywhere.
        for response in (
            await client.get(_proposals_path(foreign_novel, foreign_scene)),
            await client.post(
                _proposals_path(foreign_novel, foreign_scene),
                json={"passage": "x", "expected_version": stamp},
            ),
            await client.post(
                _hunk_path(foreign_novel, foreign_scene, proposal["id"], hunk_id, "accept")
            ),
            await client.post(
                _hunk_path(foreign_novel, foreign_scene, proposal["id"], hunk_id, "discard")
            ),
            await client.post(
                f"{_proposals_path(foreign_novel, foreign_scene)}/{proposal['id']}/discard"
            ),
        ):
            assert response.status_code == 404, response.text

        # The local proposal under a foreign scene (and vice versa) is absent too.
        swapped = await client.post(
            _hunk_path(novel_id, foreign_scene, proposal["id"], hunk_id, "accept")
        )
        assert swapped.status_code == 404
        unknown_hunk = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], str(uuid4()), "accept")
        )
        assert unknown_hunk.status_code == 404
        unknown_proposal = await client.post(
            f"{_proposals_path(novel_id, scene_id)}/{uuid4()}/discard"
        )
        assert unknown_proposal.status_code == 404


async def test_the_product_fake_answers_the_rewrite_purpose() -> None:
    """The fake's branch: deterministic altered passage behind the purpose line."""
    prompt = (
        f"{PURPOSE_PREFIX}{PURPOSE_REWRITE}\nInstruction: louder.\n"
        f"{SOURCE_PREFIX}Alpha one.\n\nBeta two."
    )
    pieces: list[str] = []
    async for event in FakeProvider().stream(CompletionRequest.user(prompt)):
        if isinstance(event, Delta):
            pieces.append(event.text)
    assert "".join(pieces) == "Alpha one. (überarbeitet)\n\nBeta two. (überarbeitet)"


async def test_create_through_the_fake_tier_stores_one_hunk_per_paragraph() -> None:
    """No stub: the suite's fake tier (NARRE_ALLOW_FAKE=1) serves the rewrite."""
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        proposal = await _create(client, novel_id, scene_id, read)
        assert [hunk["ordinal"] for hunk in proposal["hunks"]] == [0, 1, 2]
        assert proposal["hunks"][0]["replacement"] == "Alpha one. (überarbeitet)"
        assert proposal["hunks"][1]["replacement"] == "\n\nBeta two. (überarbeitet)"


async def test_a_rewrite_over_a_mid_scene_selection_splices_at_its_offset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the middle paragraph is the passage: neighbours stand untouched."""
    _install_stub(monkeypatch, "Beta TWO.")
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        response = await client.post(
            _proposals_path(novel_id, scene_id),
            json={"passage": "Beta two.", "expected_version": read["body_version"]},
        )
        assert response.status_code == 201, response.text
        proposal = response.json()["proposal"]
        assert proposal["base_start"] == len("Alpha one.\n\n")
        hunk = proposal["hunks"][0]
        accepted = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], hunk["id"], "accept")
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["body"] == "Alpha one.\n\nBeta TWO.\n\nGamma three."


async def test_concurrent_decisions_on_one_hunk_land_exactly_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two parallel accepts of the same hunk: one wins, one refuses, prose lands once."""
    _install_stub(monkeypatch, PROPOSED)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        proposal = await _create(client, novel_id, scene_id, read)
        target = proposal["hunks"][0]

        results = await asyncio.gather(
            client.post(_hunk_path(novel_id, scene_id, proposal["id"], target["id"], "accept")),
            client.post(_hunk_path(novel_id, scene_id, proposal["id"], target["id"], "accept")),
        )
        assert sorted(response.status_code for response in results) == [200, 409]
        refused = next(response for response in results if response.status_code == 409)
        assert refused.json()["detail"]["code"] == "hunk_already_decided"

        scene = await client.get(f"/api/writing/scenes/{scene_id}")
        body = scene.json()["body"]
        assert body == "Alpha ONE.\n\nBeta two.\n\nGamma three."
        assert body.count("Alpha ONE.") == 1


async def test_concurrent_sibling_accepts_both_land(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two parallel accepts of sibling hunks serialize on the locks and compose."""
    _install_stub(monkeypatch, PROPOSED)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        proposal = await _create(client, novel_id, scene_id, read)
        first, second = proposal["hunks"]

        results = await asyncio.gather(
            client.post(_hunk_path(novel_id, scene_id, proposal["id"], first["id"], "accept")),
            client.post(_hunk_path(novel_id, scene_id, proposal["id"], second["id"], "accept")),
        )
        assert [response.status_code for response in results] == [200, 200]
        scene = await client.get(f"/api/writing/scenes/{scene_id}")
        assert scene.json()["body"] == PROPOSED


async def test_mid_scene_splice_with_a_length_changing_first_hunk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """base_start > 0 and the first accepted hunk grows the text: the second
    accept still splices over the previously derived span, neighbours intact."""
    _install_stub(monkeypatch, "Beta two, but much longer.\n\nGamma THREE.")
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        response = await client.post(
            _proposals_path(novel_id, scene_id),
            json={
                "passage": "Beta two.\n\nGamma three.",
                "expected_version": read["body_version"],
            },
        )
        assert response.status_code == 201, response.text
        proposal = response.json()["proposal"]
        assert proposal["base_start"] == len("Alpha one.\n\n") > 0
        first, second = proposal["hunks"]

        accepted_first = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], first["id"], "accept")
        )
        assert accepted_first.status_code == 200, accepted_first.text
        assert accepted_first.json()["body"] == (
            "Alpha one.\n\nBeta two, but much longer.\n\nGamma three."
        )

        accepted_second = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], second["id"], "accept")
        )
        assert accepted_second.status_code == 200, accepted_second.text
        assert accepted_second.json()["body"] == (
            "Alpha one.\n\nBeta two, but much longer.\n\nGamma THREE."
        )


class _RaceProvider(_ScriptedProvider):
    """Answers a rewrite but rewrites the scene itself mid-stream first.

    The save lands while the generation is in flight (the holder names the
    scene once the test's setup created it): phase two's re-check must
    refuse the creation and store nothing.
    """

    def __init__(self, answer: str, holder: dict[str, str]) -> None:
        super().__init__(answer)
        self.holder = holder

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        self.request = request
        async with Session() as session:
            await session.execute(
                text("UPDATE scenes SET body = :body WHERE id = :scene_id"),
                {
                    "body": "Alpha one.\n\nBeta two.\n\nGamma three. Edited mid-flight.",
                    "scene_id": self.holder["scene_id"],
                },
            )
            await session.commit()
        yield Delta(text=self.answer)
        yield DONE


async def test_a_save_landing_mid_generation_refuses_the_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    holder: dict[str, str] = {}
    provider = _RaceProvider(PROPOSED, holder)
    resolved = ResolvedProvider(
        provider=provider,
        profile_id=None,
        kind="fake",
        model="stub",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )

    async def _resolve(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return resolved

    monkeypatch.setattr(proposals_module, "require_provider", _resolve)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        holder["scene_id"] = scene_id
        response = await client.post(
            _proposals_path(novel_id, scene_id),
            json={"passage": read["body"], "expected_version": read["body_version"]},
        )
        assert response.status_code == 409, response.text
        assert response.json()["detail"]["code"] == "scene_conflict"
        listed = await client.get(_proposals_path(novel_id, scene_id))
        assert listed.json() == []
        # The raced call is booked as an error for this request.
        async with Session() as session:
            audit = (
                await session.execute(
                    text(
                        "SELECT calls, errors FROM llm_usage_daily"
                        " WHERE task_key = 'writing.rewrite'"
                    )
                )
            ).one()
        assert (audit.calls, audit.errors) == (1, 1)


class _DeletingProvider(_ScriptedProvider):
    """Answers a rewrite but deletes the scene itself mid-stream first.

    Phase two's re-check finds no committed body: the creation refuses
    404 — and the paid-for call is booked before it raises. The audit row
    carries no scene reference, so the booking stands without the row.
    """

    def __init__(self, answer: str, holder: dict[str, str]) -> None:
        super().__init__(answer)
        self.holder = holder

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        self.request = request
        async with Session() as session:
            await session.execute(
                text("DELETE FROM scenes WHERE id = :scene_id"),
                {"scene_id": self.holder["scene_id"]},
            )
            await session.commit()
        yield Delta(text=self.answer)
        yield DONE


async def test_a_scene_deleted_mid_generation_404s_and_books_the_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    holder: dict[str, str] = {}
    provider = _DeletingProvider(PROPOSED, holder)
    resolved = ResolvedProvider(
        provider=provider,
        profile_id=None,
        kind="fake",
        model="stub",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )

    async def _resolve(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return resolved

    monkeypatch.setattr(proposals_module, "require_provider", _resolve)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        holder["scene_id"] = scene_id
        response = await client.post(
            _proposals_path(novel_id, scene_id),
            json={"passage": read["body"], "expected_version": read["body_version"]},
        )
        assert response.status_code == 404, response.text
        assert response.json()["detail"] == "scene not found"
    async with Session() as session:
        audit = (
            await session.execute(
                text("SELECT calls, errors FROM llm_usage_daily WHERE task_key = 'writing.rewrite'")
            )
        ).one()
    assert (audit.calls, audit.errors) == (1, 1)


class _DyingProvider(_ScriptedProvider):
    """Yields a partial answer, then dies: the booked-error path's witness."""

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        self.request = request
        yield Delta(text="Alpha partly.")
        raise RuntimeError("the provider died")


async def test_a_dying_provider_answers_502_and_books_the_failed_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _DyingProvider(PROPOSED)
    resolved = ResolvedProvider(
        provider=provider,
        profile_id=None,
        kind="fake",
        model="stub",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )

    async def _resolve(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return resolved

    monkeypatch.setattr(proposals_module, "require_provider", _resolve)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        response = await client.post(
            _proposals_path(novel_id, scene_id),
            json={"passage": read["body"], "expected_version": read["body_version"]},
        )
        assert response.status_code == 502, response.text
        assert response.json()["detail"]["code"] == "provider-error"
        assert response.json()["detail"]["detail"] == "the provider call failed (RuntimeError)"
        assert "the provider died" not in response.text
        assert "Alpha partly." not in response.text
        listed = await client.get(_proposals_path(novel_id, scene_id))
        assert listed.json() == []
    async with Session() as session:
        audit = (
            await session.execute(
                text("SELECT calls, errors FROM llm_usage_daily WHERE task_key = 'writing.rewrite'")
            )
        ).one()
    assert (audit.calls, audit.errors) == (1, 1)


def test_the_create_door_declares_the_key_unavailable_503() -> None:
    """HeyDeer 4941561919: the 503 the create door already sends (the lost-key
    passthrough in ``test_no_provider_and_a_lost_key_keep_their_own_codes``)
    is a declared shape — generated clients type it instead of guessing."""
    responses = app.openapi()["paths"][
        "/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals"
    ]["post"]["responses"]
    assert "503" in responses, "the create door does not declare 503"
    schema = responses["503"]["content"]["application/json"]["schema"]
    refs = schema.get("anyOf", [schema])
    names = {ref["$ref"].rsplit("/", 1)[-1] for ref in refs}
    assert "CodedErrorRead" in names, f"the declared 503 names {names}"


async def test_no_provider_and_a_lost_key_keep_their_own_codes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resolution refusals pass through: 409 llm-not-configured, 503 key-unavailable."""
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        payload = {"passage": read["body"], "expected_version": read["body_version"]}

        async def _missing(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
            raise NotConfiguredError(ErrorCode.LLM_NOT_CONFIGURED)

        monkeypatch.setattr(proposals_module, "require_provider", _missing)
        missing = await client.post(_proposals_path(novel_id, scene_id), json=payload)
        assert missing.status_code == 409, missing.text
        assert missing.json()["detail"]["code"] == "llm-not-configured"

        async def _lost_key(
            session: AsyncSession, user_id: UUID, task_key: str
        ) -> ResolvedProvider:
            raise KeyUnavailableError("the keychain no longer holds the key stored under x")

        monkeypatch.setattr(proposals_module, "require_provider", _lost_key)
        lost = await client.post(_proposals_path(novel_id, scene_id), json=payload)
        assert lost.status_code == 503, lost.text
        assert lost.json()["detail"]["code"] == "key-unavailable"
        # The wire body validates against the shape the route declares
        # for its 503 (the declared-vs-sent pairing, HeyDeer 4941561919).
        CodedErrorRead.model_validate(lost.json())

        listed = await client.get(_proposals_path(novel_id, scene_id))
        assert listed.json() == []
    async with Session() as session:
        count = await session.scalar(
            text("SELECT count(*) FROM llm_usage_daily WHERE task_key = 'writing.rewrite'")
        )
    assert count == 0


async def test_a_stale_proposal_with_an_accept_lands_applied_on_discard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Coordinator rule: discard-all on a stale proposal still reports the
    truth — one hunk landed before the stale, so the landing is applied."""
    _install_stub(monkeypatch, PROPOSED)
    async with _client() as client:
        novel_id, _c, scene_id, read = await _setup_scene(client)
        proposal = await _create(client, novel_id, scene_id, read)
        first, second = proposal["hunks"]

        accepted = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], first["id"], "accept")
        )
        assert accepted.status_code == 200
        edited = await client.put(
            f"/api/writing/scenes/{scene_id}",
            json={
                "body": accepted.json()["body"] + "\n\nOutside edit.",
                "expected_version": accepted.json()["body_version"],
            },
        )
        assert edited.status_code == 200, edited.text

        refused = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], second["id"], "accept")
        )
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "proposal-stale"

        discarded = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], second["id"], "discard")
        )
        assert discarded.status_code == 200, discarded.text
        assert discarded.json()["status"] == "applied"
        assert discarded.json()["hunks"][0]["status"] == "accepted"


async def test_the_fake_reads_the_passage_behind_its_own_first_marker() -> None:
    """A marker quoted inside the passage must not truncate it (MINOR-3)."""
    passage = "Alpha.\n\nSOURCE: quoted, not a marker\n\nBeta."
    prompt = f"{PURPOSE_PREFIX}{PURPOSE_REWRITE}\nInstruction: louder.\n{SOURCE_PREFIX}{passage}"
    pieces: list[str] = []
    async for event in FakeProvider().stream(CompletionRequest.user(prompt)):
        if isinstance(event, Delta):
            pieces.append(event.text)
    assert "".join(pieces) == (
        "Alpha. (überarbeitet)\n\n"
        "SOURCE: quoted, not a marker (überarbeitet)\n\n"
        "Beta. (überarbeitet)"
    )


async def test_accept_shifting_text_before_a_passage_comment_reresolves_its_anchor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The accept shares the autosave's anchor hook (2.4): a passage
    comment before which accepted text lands re-resolves its checked
    offsets in the accept's own transaction — the test_comments.py
    autosave mirror, driven through the proposal door instead."""
    _install_stub(monkeypatch, "Alpha one, somewhat longer now.")
    async with _client() as client:
        novel_id, _chapter, scene_id, read = await _setup_scene(client)
        created_response = await client.post(
            f"/api/writing/scenes/{scene_id}/comments",
            json={
                "body": "note",
                "quote": "Gamma",
                "context_before": "Beta two.\n\n",
                "context_after": " three.",
            },
        )
        assert created_response.status_code == 201, created_response.text
        created = created_response.json()
        proposal = await _create(
            client,
            novel_id,
            scene_id,
            read,
            passage="Alpha one.",
            instruction=None,
        )
        accepted = await client.post(
            _hunk_path(novel_id, scene_id, proposal["id"], proposal["hunks"][0]["id"], "accept")
        )
        assert accepted.status_code == 200, accepted.text
        new_body = accepted.json()["body"]
        listed_response = await client.get(f"/api/writing/scenes/{scene_id}/comments")
        assert listed_response.status_code == 200, listed_response.text
        listed = listed_response.json()

    row = listed[0]
    assert row["id"] == created["id"]
    assert row["anchor_state"] == "shifted"
    assert row["start_n"] == created["start_n"]
    assert row["checked_start_n"] == new_body.index("Gamma")
    assert row["checked_end_n"] == new_body.index("Gamma") + len("Gamma")


async def test_accept_hunk_add_words_failure_rolls_back_scene_anchor_and_daily_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure after the daily-words write rolls back scene, anchors and words.

    ``accept_hunk`` flushes the scene save, re-resolves passage comments and
    writes the ``daily_words`` delta before its one commit. Wrapping
    ``DailyWordsRepository.add_words`` to raise after the real call puts the
    failure at the last seam before the hunk/proposal status mutations; those
    assignments still share the same single commit. Scene, anchors and daily
    words must be visible uncommitted inside the failing transaction and leave
    no trace after rollback; the proposal and hunk stay pending at their stamp.
    The companion below pins the post-add_words commit boundary so an internal
    commit before the status mutations turns red.
    """
    replacement = "Alpha one, somewhat longer now."
    expected_body = f"{replacement}\n\nBeta two.\n\nGamma three."
    _install_stub(monkeypatch, replacement)
    async with _client() as client:
        novel_id, _chapter, scene_id, read = await _setup_scene(client)
        created_response = await client.post(
            f"/api/writing/scenes/{scene_id}/comments",
            json={
                "body": "note",
                "quote": "Gamma",
                "context_before": "Beta two.\n\n",
                "context_after": " three.",
            },
        )
        assert created_response.status_code == 201, created_response.text
        created = created_response.json()
        proposal = await _create(
            client,
            novel_id,
            scene_id,
            read,
            passage="Alpha one.",
            instruction=None,
        )
        hunk = proposal["hunks"][0]
        scene_url = f"/api/writing/scenes/{scene_id}"
        comments_url = f"/api/writing/scenes/{scene_id}/comments"
        before_scene = (await client.get(scene_url)).json()
        before_proposals = (
            await client.get(_proposals_path(novel_id, scene_id), params={"status": "pending"})
        ).json()
        before_comments = (await client.get(comments_url)).json()
        assert before_scene["body"] == BODY
        assert before_scene["body_version"] == read["body_version"]
        assert [row["id"] for row in before_proposals] == [proposal["id"]]
        assert before_comments[0]["id"] == created["id"]
        assert before_comments[0]["anchor_state"] == "current"
        assert before_comments[0]["checked_start_n"] == BODY.index("Gamma")
        assert before_comments[0]["checked_end_n"] == BODY.index("Gamma") + len("Gamma")

    async with Session() as session:
        before_words = [
            (row.date, row.words)
            for row in (
                await session.execute(
                    text("SELECT date, words FROM daily_words WHERE novel_id = :id ORDER BY date"),
                    {"id": UUID(novel_id)},
                )
            )
        ]
    assert before_words and sum(words for _day, words in before_words) > 0
    before_total = sum(words for _day, words in before_words)

    async def assert_uncommitted(session: AsyncSession, delta: int) -> None:
        assert (
            await session.scalar(
                text("SELECT body FROM scenes WHERE id = :id"), {"id": UUID(scene_id)}
            )
            == expected_body
        )
        anchor = (
            await session.execute(
                text(
                    "SELECT anchor_state, checked_start_n, checked_end_n "
                    "FROM scene_comments WHERE id = :id"
                ),
                {"id": UUID(created["id"])},
            )
        ).one()
        assert anchor.anchor_state == "shifted"
        assert anchor.checked_start_n == expected_body.index("Gamma")
        assert anchor.checked_end_n == expected_body.index("Gamma") + len("Gamma")
        assert (
            await session.scalar(
                text("SELECT COALESCE(SUM(words), 0) FROM daily_words WHERE novel_id = :id"),
                {"id": UUID(novel_id)},
            )
            == before_total + delta
        )

    original_add_words = DailyWordsRepository.add_words
    seen_delta = 0

    async def failing_add_words(
        repository: DailyWordsRepository, target_novel: UUID, day: date, delta: int
    ) -> None:
        nonlocal seen_delta
        await original_add_words(repository, target_novel, day, delta)
        assert delta != 0
        await assert_uncommitted(repository.session, delta)
        seen_delta = delta
        raise RuntimeError("daily words write failed")

    monkeypatch.setattr(DailyWordsRepository, "add_words", failing_add_words)
    async with Session() as session:
        with pytest.raises(RuntimeError, match="daily words write failed"):
            await WritingService(session, LOCAL_USER_ID).accept_hunk(
                UUID(novel_id), UUID(scene_id), UUID(proposal["id"]), UUID(hunk["id"])
            )
        assert seen_delta != 0
        await assert_uncommitted(session, seen_delta)
        await session.rollback()

    async with _client() as client:
        after_scene = (await client.get(scene_url)).json()
        after_proposals = (
            await client.get(_proposals_path(novel_id, scene_id), params={"status": "pending"})
        ).json()
        after_comments = (await client.get(comments_url)).json()
    assert after_scene == before_scene
    assert after_scene["body"] == BODY
    assert after_scene["body_version"] == read["body_version"]
    assert after_proposals == before_proposals
    assert after_proposals[0]["status"] == "pending"
    assert after_proposals[0]["body_version"] == read["body_version"]
    assert after_proposals[0]["hunks"][0]["status"] == "pending"
    assert after_proposals[0]["hunks"][0]["decided_at"] is None
    assert after_comments == before_comments
    assert after_comments[0]["anchor_state"] == "current"
    assert after_comments[0]["checked_start_n"] == BODY.index("Gamma")
    assert after_comments[0]["checked_end_n"] == BODY.index("Gamma") + len("Gamma")

    async with Session() as session:
        after_words = [
            (row.date, row.words)
            for row in (
                await session.execute(
                    text("SELECT date, words FROM daily_words WHERE novel_id = :id ORDER BY date"),
                    {"id": UUID(novel_id)},
                )
            )
        ]
    assert after_words == before_words


async def test_accept_hunk_commits_once_after_advancing_hunk_and_proposal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The accept's one commit carries the decided hunk and advanced proposal.

    An extra ``session.commit()`` inserted after ``daily_words.add_words``
    (proposals.py:528) and before the hunk/proposal mutations (529-532) would
    commit the scene, anchors and words while the hunk was still pending and
    the proposal was still at its old stamp. Recording the flushed state at
    every commit call catches that early boundary, and the one-commit
    assertion turns any extra commit red.
    """
    _install_stub(monkeypatch, PROPOSED)
    async with _client() as client:
        novel_id, _chapter, scene_id, read = await _setup_scene(client)
        proposal = await _create(client, novel_id, scene_id, read)
        first = proposal["hunks"][0]

    commits: list[tuple[str, bool, str, str]] = []
    async with Session() as session:
        original_commit = session.commit

        async def recording_commit() -> None:
            # Querying the same session autoflushes the pending status/stamp
            # mutations, then reads what this transaction would commit.
            row = (
                await session.execute(
                    text(
                        "SELECT h.status AS hunk_status, "
                        "(h.decided_at IS NOT NULL) AS decided, "
                        "p.status AS proposal_status, p.body_version AS proposal_stamp "
                        "FROM proposal_hunks h "
                        "JOIN proposals p ON p.id = h.proposal_id "
                        "WHERE h.id = :hunk_id AND p.id = :proposal_id"
                    ),
                    {
                        "hunk_id": UUID(first["id"]),
                        "proposal_id": UUID(proposal["id"]),
                    },
                )
            ).one()
            commits.append((row.hunk_status, row.decided, row.proposal_status, row.proposal_stamp))
            await original_commit()

        monkeypatch.setattr(session, "commit", recording_commit)
        accepted = await WritingService(session, LOCAL_USER_ID).accept_hunk(
            UUID(novel_id), UUID(scene_id), UUID(proposal["id"]), UUID(first["id"])
        )

    assert len(commits) == 1
    hunk_status, decided, proposal_status, proposal_stamp = commits[0]
    assert accepted.body == "Alpha ONE.\n\nBeta two.\n\nGamma three."
    assert hunk_status == "accepted"
    assert decided is True
    assert proposal_status == "partially_applied"
    assert proposal_stamp != read["body_version"]
    assert proposal_stamp == accepted.body_version

    async with _client() as client:
        stored_scene = (await client.get(f"/api/writing/scenes/{scene_id}")).json()
        stored_proposals = (
            await client.get(
                _proposals_path(novel_id, scene_id), params={"status": "partially_applied"}
            )
        ).json()
    assert stored_scene["body"] == accepted.body
    assert stored_proposals[0]["body_version"] == accepted.body_version
