"""The prompts surface: list, inspect, override, reset — broken templates named at save.

Every save-time refusal comes back named: the render's own reason
(``syntax``, ``undefined-variable``, ``include-cycle``, …), the contract's
``contract``, the scope rules' ``novel-scope``, and ``unknown-novel`` — a
``novel_id`` naming another user's novel is refused by name, never trusted.
The PUT path upserts atomically: two saves racing on an empty scope both
land, the loser as the update, never a 500.
"""

import asyncio
from time import monotonic
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.api.main import app
from app.capabilities.prompts.service import (
    SUMMARY_MARKER_PREFIXES,
    LiveTestRateLimitedError,
    PromptNotFoundError,
    PromptRefusedError,
    PromptService,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.prompts import PromptRegistry, get_registry
from app.kernel.prompts import registry as prompts_registry
from app.kernel.prompts.models import (
    PromptRevision,
    PromptRevisionRepository,
    PromptTemplate,
    PromptTemplateRepository,
    content_hash,
)

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.timeout(30)

CONTINUATION = "writing.continuation"
CHAT = "chat.ask"
EXTRACT = "knowledge.extract-entities"
CONSISTENCY = "knowledge.check-consistency"
INTERVIEW = "knowledge.entity-interview"
FREE_CHAT = "chat.free-chat"


def _client() -> AsyncClient:
    """An HTTP client that drives the real application through ASGI."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _novel(user_id: UUID = LOCAL_USER_ID, title: str = "Der Nebel") -> UUID:
    """One novel row, its id back."""
    async with Session() as session:
        novel = Novel(user_id=user_id, title=title)
        session.add(novel)
        await session.commit()
        return novel.id


async def _rows() -> list[tuple[str, UUID | None, str]]:
    """Every stored override row: key, novel tier, content."""
    async with Session() as session:
        found = (
            await session.execute(
                text("SELECT prompt_key, novel_id, content FROM prompt_templates")
            )
        ).all()
    return [(row.prompt_key, row.novel_id, row.content) for row in found]


# --- the happy paths -------------------------------------------------------


def test_the_refusal_classes_keep_their_stdlib_superclasses() -> None:
    """Cooperative inheritance (Spec §3.6): the migrated refusals stay
    catchable as the stdlib errors they were before the migration."""
    assert isinstance(PromptRefusedError("contract", "refused"), ValueError)
    assert isinstance(LiveTestRateLimitedError(5), RuntimeError)
    assert isinstance(PromptNotFoundError("unknown prompt key: 'x'"), LookupError)


async def test_a_valid_override_saves_and_shows_in_the_detail() -> None:
    """PUT stores the row in the global tier; GET detail shows it in force."""
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{CONTINUATION}",
            json={"content": "Novel: {{ novel_title }} — write on."},
        )
        assert saved.status_code == 200, saved.text
        body = saved.json()
        assert body["override"] == {
            "scope": "global",
            "content": "Novel: {{ novel_title }} — write on.",
        }
        assert body["effective_content"] == "Novel: {{ novel_title }} — write on."

        fetched = await client.get(f"/api/prompts/{CONTINUATION}")
        assert fetched.status_code == 200
        assert fetched.json()["override"]["scope"] == "global"
        assert fetched.json()["effective_content"] == "Novel: {{ novel_title }} — write on."

    rows = await _rows()
    assert len(rows) == 1
    assert rows[0][0] == CONTINUATION
    assert rows[0][1] is None  # the global tier


async def test_a_second_put_replaces_the_row_instead_of_stacking_one() -> None:
    """The upsert: the scope's row is rewritten in place, one row total."""
    async with _client() as client:
        first = await client.put(
            f"/api/prompts/{CONTINUATION}", json={"content": "First: {{ tail }}"}
        )
        second = await client.put(
            f"/api/prompts/{CONTINUATION}", json={"content": "Second: {{ tail }}"}
        )
        assert (first.status_code, second.status_code) == (200, 200)

    rows = await _rows()
    assert len(rows) == 1
    assert rows[0][2] == "Second: {{ tail }}"


async def test_a_novel_override_writes_the_novel_row_and_leaves_the_global_tier() -> None:
    """PUT with ``novel_id`` writes the novel row; the global tier stays empty."""
    novel_id = await _novel()
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{CONTINUATION}",
            json={"content": "Weiter: {{ tail }}", "novel_id": str(novel_id)},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["override"]["scope"] == "novel"

        listed = (await client.get("/api/prompts", params={"novel_id": str(novel_id)})).json()
        by_key = {row["key"]: row for row in listed}
        assert by_key[CONTINUATION]["override_novel"] is True
        assert by_key[CONTINUATION]["override_global"] is False

        plain = (await client.get("/api/prompts")).json()
        assert {row["key"]: row for row in plain}[CONTINUATION]["override_novel"] is False
        assert {row["key"]: row for row in plain}[CONTINUATION]["override_global"] is False


async def test_the_detail_shows_the_sample_variables_and_the_bundled_template() -> None:
    """The editor's inputs: the bundled source, the sample factory's legend."""
    async with _client() as client:
        detail = (await client.get(f"/api/prompts/{CONTINUATION}")).json()

    assert detail["bundled_content"] == get_registry().spec(CONTINUATION).template
    assert detail["override"] is None
    assert detail["effective_content"] == detail["bundled_content"]
    variables = {variable["name"]: variable["example"] for variable in detail["variables"]}
    assert set(variables) >= {"novel_title", "chapter_title", "tail"}
    assert all(variables.values())  # every example is a non-empty string


async def test_the_diff_shows_the_bundled_against_the_override() -> None:
    """No override: the diff names ``None``. After a save: the override's text."""
    content = "Q: {{ question }}\n{{ sources }}"
    async with _client() as client:
        clean = await client.get(f"/api/prompts/{CHAT}/diff")
        assert clean.status_code == 200
        assert clean.json()["override_content"] is None
        assert clean.json()["bundled_content"] == get_registry().spec(CHAT).template

        saved = await client.put(f"/api/prompts/{CHAT}", json={"content": content})
        assert saved.status_code == 200, saved.text

        changed = await client.get(f"/api/prompts/{CHAT}/diff")
        assert changed.json()["override_content"] == content


async def test_the_list_shows_all_six_keys_with_their_facts() -> None:
    """Six bundled keys; ``chat.ask`` alone carries no novel scope."""
    async with _client() as client:
        listed = (await client.get("/api/prompts")).json()

    by_key = {row["key"]: row for row in listed}
    assert set(by_key) == {CONTINUATION, CHAT, EXTRACT, CONSISTENCY, INTERVIEW, FREE_CHAT}
    assert by_key[CONTINUATION]["novel_scopable"] is True
    assert by_key[EXTRACT]["novel_scopable"] is True
    assert by_key[CONSISTENCY]["novel_scopable"] is True
    assert by_key[INTERVIEW]["novel_scopable"] is True
    assert by_key[FREE_CHAT]["novel_scopable"] is True
    assert by_key[CHAT]["novel_scopable"] is False
    for row in listed:
        assert row["override_global"] is False
        assert row["override_novel"] is False
        assert 0 < len(row["bundled_summary"]) <= 120
    assert by_key[CONTINUATION]["bundled_summary"].startswith("Novel:")


async def test_every_card_hides_its_purpose_marker() -> None:
    """One rule for every key: a summary starts at the first prose line, no marker."""
    async with _client() as client:
        listed = (await client.get("/api/prompts")).json()

    by_key = {row["key"]: row["bundled_summary"] for row in listed}
    assert by_key[CONTINUATION] == (
        "Novel: The Fog\nChapter: Arrival\n\nText so far:\nThe fog came in from the lake.\n\n"
        "Referenced entities:\n### Mira (character)\n"
    )
    assert by_key[CHAT] == (
        "Answer the question using only the sources below. Quote the passage that carries "
        "the answer verbatim, and do not add kno"
    )
    assert by_key[EXTRACT] == (
        "Extract the entities that appear in the chapter below. For each one judge a type — "
        "character|location|faction|object|sys"
    )
    assert by_key[CONSISTENCY] == (
        "Read the chapters below as one story and find where the text contradicts itself: "
        "an age that changes between chapters, a"
    )
    assert by_key[INTERVIEW].startswith("You are interviewing the writer")
    for summary in by_key.values():
        assert not summary.startswith(SUMMARY_MARKER_PREFIXES)
        assert "PURPOSE:" not in summary


async def test_deleting_the_global_tier_leaves_the_novel_row_in_place() -> None:
    """DELETE removes exactly its scope; the other tier survives."""
    novel_id = await _novel()
    async with _client() as client:
        await client.put(
            f"/api/prompts/{CONTINUATION}",
            json={"content": "Pro Roman: {{ tail }}", "novel_id": str(novel_id)},
        )
        await client.put(f"/api/prompts/{CONTINUATION}", json={"content": "Global: {{ tail }}"})

        deleted = await client.delete(f"/api/prompts/{CONTINUATION}")
        assert deleted.status_code == 204

        detail = await client.get(
            f"/api/prompts/{CONTINUATION}", params={"novel_id": str(novel_id)}
        )
        assert detail.json()["override"]["scope"] == "novel"

    rows = await _rows()
    assert len(rows) == 1
    assert rows[0][1] is not None  # the novel tier


async def test_deleting_an_absent_override_is_still_a_204() -> None:
    """The reset is idempotent: a scope with no row deletes to no content."""
    async with _client() as client:
        deleted = await client.delete(f"/api/prompts/{CONTINUATION}")
        assert deleted.status_code == 204


# --- the save-time gate ----------------------------------------------------


async def test_an_unknown_variable_is_refused_by_name() -> None:
    """A template naming a variable the render does not carry is a 422."""
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{CONTINUATION}", json={"content": "Hello {{ nope }}"}
        )
        assert saved.status_code == 422
        body = saved.json()["detail"]
        assert body["reason"] == "undefined-variable"
        assert body["name"] == "nope"
        assert "line" not in body
        assert list(body) == ["reason", "detail", "name"]
        assert "nope" in body["detail"]
        assert await _rows() == []  # nothing half-valid was stored


async def test_a_syntax_error_is_refused_by_name() -> None:
    """A broken ``{% %}`` is refused ``syntax`` before anything renders."""
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{CONTINUATION}",
            json={"content": "first line\nsecond line\n{% if entities %}"},
        )
        assert saved.status_code == 422
        body = saved.json()["detail"]
        assert body["reason"] == "syntax"
        assert body["line"] == 3
        assert "name" not in body
        assert list(body) == ["reason", "detail", "line"]
        assert await _rows() == []


async def test_an_override_that_drops_the_chat_contract_is_refused() -> None:
    """A re-voice that loses the marked sources fails ``chat.ask``'s contract."""
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{CHAT}", json={"content": "Question only: {{ question }}"}
        )
        assert saved.status_code == 422
        body = saved.json()["detail"]
        assert body["reason"] == "contract"
        assert "line" not in body
        assert "name" not in body
        assert list(body) == ["reason", "detail"]
        assert "contract" in body["detail"]
        assert await _rows() == []


async def test_an_override_that_drops_the_interview_request_marker_is_refused() -> None:
    """A re-voice that loses ``REQUEST:`` fails the interview's contract."""
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{INTERVIEW}",
            json={
                "content": (
                    "PURPOSE: entity-interview\n"
                    "TYPE: {{ entity_type }}\n"
                    "SLOTS: {{ slots }}\n"
                    "RELATIONS: {{ relations }}\n"
                    "TURNS:\n{{ transcript }}\n"
                    "ROSTER:\n{{ roster }}\n"
                )
            },
        )
        assert saved.status_code == 422
        assert saved.json()["detail"]["reason"] == "contract"
        assert await _rows() == []


async def test_an_interview_override_with_the_markers_but_no_payload_is_refused() -> None:
    """The markers alone are not enough: the sample payload must ride whole."""
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{INTERVIEW}",
            json={
                "content": (
                    "PURPOSE: entity-interview\n"
                    "TYPE: {{ entity_type }}\n"
                    "SLOTS: n/a\n"
                    "RELATIONS: {{ relations }}\n"
                    "TURNS:\n{{ transcript }}\n"
                    "ROSTER:\n{{ roster }}\n"
                    "REQUEST: {{ request }}\n"
                )
            },
        )
        assert saved.status_code == 422
        assert saved.json()["detail"]["reason"] == "contract"
        assert await _rows() == []


async def test_a_reworded_interview_override_saves() -> None:
    """The accept path: a re-voice that keeps every marker and variable saves.

    Beside the two refusals above: the author may rewrite the prose, reorder
    or drop the question tracks, as long as the purpose line, every marker
    and every variable the fake reads ride the render.
    """
    content = (
        "PURPOSE: entity-interview\n"
        "Du fragst die Schreibenden nach einer neuen Figur oder einem neuen Ort.\n"
        "TYPE: {{ entity_type }}\n"
        "SLOTS: {{ slots }}\n"
        "RELATIONS: {{ relations }}\n"
        "TURNS:\n{{ transcript }}\n"
        "ROSTER:\n{{ roster }}\n"
        "REQUEST: {{ request }}\n"
    )
    async with _client() as client:
        saved = await client.put(f"/api/prompts/{INTERVIEW}", json={"content": content})
        assert saved.status_code == 200, saved.text
        assert saved.json()["override"] == {"scope": "global", "content": content}

    rows = await _rows()
    assert len(rows) == 1
    assert rows[0][0] == INTERVIEW
    assert rows[0][1] is None  # the global tier
    assert rows[0][2] == content


async def test_a_novel_scoped_save_on_a_global_only_key_names_the_key() -> None:
    """``chat.ask`` carries no novel scope; the refusal names it."""
    novel_id = await _novel()
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{CHAT}",
            json={"content": "Q: {{ question }}\n{{ sources }}", "novel_id": str(novel_id)},
        )
        assert saved.status_code == 422
        body = saved.json()["detail"]
        assert body["reason"] == "novel-scope"
        assert CHAT in body["detail"]
        assert await _rows() == []


async def test_an_include_cycle_is_refused_by_name() -> None:
    """A template that includes itself is refused before it can loop forever."""
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{CONTINUATION}",
            json={"content": "{% include 'writing.continuation' %}"},
        )
        assert saved.status_code == 422
        assert saved.json()["detail"]["reason"] == "include-cycle"
        assert await _rows() == []


async def test_a_dynamic_include_is_refused_by_name_and_stores_nothing() -> None:
    """A computed include target is refused ``dynamic-include``; the existing
    override and the stored rows stay untouched."""
    dynamic = "{% set target = 'knowledge.extract-entities' %}{% include target %}"
    async with _client() as client:
        refused = await client.put(f"/api/prompts/{CONTINUATION}", json={"content": dynamic})
        assert refused.status_code == 422
        assert refused.json()["detail"]["reason"] == "dynamic-include"
        assert await _rows() == []

        current = "Current: {{ tail }}"
        await _put(client, current)
        refused_again = await client.put(f"/api/prompts/{CONTINUATION}", json={"content": dynamic})
        assert refused_again.status_code == 422
        assert refused_again.json()["detail"]["reason"] == "dynamic-include"
        detail = await client.get(f"/api/prompts/{CONTINUATION}")
        assert detail.json()["effective_content"] == current
    assert await _rows() == [(CONTINUATION, None, current)]


async def test_a_constant_include_still_saves_and_renders(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Literal single and list include targets pass the gate and render, on a
    test-local registry isolated from the bundled capability templates."""
    registry = PromptRegistry()
    registry.register("test.source", template="bundled source", sample_variables=lambda: {})
    registry.register("test.target", template="TEST-TARGET-OUTPUT", sample_variables=lambda: {})
    registry.register("test.other", template="OTHER-TARGET-OUTPUT", sample_variables=lambda: {})
    monkeypatch.setattr(prompts_registry, "_registry", registry)
    targets = (
        "{% include 'test.target' %}",
        "{% include ['test.target', 'test.other'] %}",
    )
    expected = "BEFORE TEST-TARGET-OUTPUT AFTER"
    async with _client() as client:
        for target in targets:
            content = f"BEFORE {target} AFTER"
            saved = await client.put("/api/prompts/test.source", json={"content": content})
            assert saved.status_code == 200, saved.text
            assert saved.json()["override"] == {"scope": "global", "content": content}
            preview = await client.post("/api/prompts/test.source/preview")
            assert preview.status_code == 200, preview.text
            assert preview.json()["rendered"] == expected
    rows = await _rows()
    assert [row[2] for row in rows] == [f"BEFORE {targets[-1]} AFTER"]


async def test_a_deeply_nested_draft_is_refused_runtime_and_stores_nothing() -> None:
    """A draft too deeply nested to parse is the render's named runtime
    refusal (422), never an uncaught RecursionError from the static include
    gate; the preview agrees and PUT stores nothing."""
    deep = "{{ " + "(" * 100 + "1" + ")" * 100 + " }}"
    async with _client() as client:
        saved = await client.put(f"/api/prompts/{CONTINUATION}", json={"content": deep})
        assert saved.status_code == 422
        assert saved.json()["detail"]["reason"] == "runtime"
        preview = await client.post(f"/api/prompts/{CONTINUATION}/preview", json={"content": deep})
        assert preview.status_code == 422
        assert preview.json()["detail"]["reason"] == "runtime"
    assert await _rows() == []


async def test_an_unknown_key_is_a_404_on_every_route() -> None:
    """The key set is closed: users override keys, they never invent them."""
    async with _client() as client:
        saved = await client.put("/api/prompts/nope.nope", json={"content": "anything at all"})
        assert saved.status_code == 404
        fetched = await client.get("/api/prompts/nope.nope")
        assert fetched.status_code == 404
        deleted = await client.delete("/api/prompts/nope.nope")
        assert deleted.status_code == 404


async def test_a_novel_id_of_another_user_is_a_named_422() -> None:
    """A foreign novel's id is never trusted: the authorized read refuses it."""
    await seed_user(UUID("00000000-0000-0000-0000-000000000002"))
    foreign = await _novel(UUID("00000000-0000-0000-0000-000000000002"), "Fremd")
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{CONTINUATION}",
            json={"content": "Weiter: {{ tail }}", "novel_id": str(foreign)},
        )
        assert saved.status_code == 422
        body = saved.json()["detail"]
        assert body["reason"] == "unknown-novel"
        assert str(foreign) in body["detail"]
        assert await _rows() == []


# --- the atomic upsert ------------------------------------------------------


async def _waiting_advisory_locks() -> int:
    """The advisory locks some transaction is waiting for right now."""
    async with Session() as session:
        waiting = await session.scalar(
            text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted")
        )
    return int(waiting or 0)


async def _race_two_saves(
    monkeypatch: pytest.MonkeyPatch,
    *,
    before: str | None,
    held: str,
    blocked: str,
    series_id: UUID | None = None,
) -> None:
    """Freeze one save right after its scope read while a sibling save starts.

    The frozen session has taken the scope's advisory lock and read the
    override; the sibling's save then has to wait on that lock — observed in
    ``pg_locks`` — and resumes on the committed text once the frozen save
    lands. Real ASGI requests serialize too narrowly to hit this window on
    demand, so the read is held, the way the settings suite freezes its
    create race.
    """
    from app.kernel.prompts.models import PromptTemplateRepository

    original_row = PromptTemplateRepository._row  # pyright: ignore[reportPrivateUsage]  the frozen read is the seam the save reads through
    frozen: list[AsyncSession] = []
    read_held = asyncio.Event()
    release = asyncio.Event()

    async def held_row(
        self: PromptTemplateRepository,
        prompt_key: str,
        novel_id: UUID | None = None,
        *,
        series_id: UUID | None = None,
        fresh: bool = False,
    ) -> object:
        snapshot = await original_row(self, prompt_key, novel_id, series_id=series_id, fresh=fresh)
        if frozen and self.session is frozen[0] and not read_held.is_set():
            # Only the frozen save's first read waits; its re-read after the
            # upsert already stands past the decision.
            read_held.set()
            await release.wait()
        return snapshot

    monkeypatch.setattr(PromptTemplateRepository, "_row", held_row)

    if before is not None:
        async with Session() as seed:
            await PromptService(seed, LOCAL_USER_ID).save(
                CONTINUATION, before, None, series_id=series_id
            )

    async with Session() as first, Session() as second:
        frozen.append(first)
        first_save = asyncio.create_task(
            PromptService(first, LOCAL_USER_ID).save(CONTINUATION, held, None, series_id=series_id)
        )
        await asyncio.wait_for(read_held.wait(), 5)
        second_save = asyncio.create_task(
            PromptService(second, LOCAL_USER_ID).save(
                CONTINUATION, blocked, None, series_id=series_id
            )
        )
        deadline = monotonic() + 5
        while await _waiting_advisory_locks() == 0:
            assert monotonic() < deadline, "the sibling save never waited on the scope lock"
            await asyncio.sleep(0.05)
        assert not second_save.done()  # held at the lock, not merely slow
        release.set()
        await asyncio.wait_for(first_save, 10)
        await asyncio.wait_for(second_save, 10)


async def _revision_contents(series_id: UUID | None = None) -> list[str]:
    """The continuation key's revision texts for a scope, newest first.

    The history list leaves the texts unloaded, so this reads them
    itself. No scope named means the global tier: a series row's
    ``novel_id`` is NULL too, so the series scope is named explicitly.
    """
    async with Session() as session:
        rows = await session.scalars(
            select(PromptRevision.content)
            .where(
                PromptRevision.user_id == LOCAL_USER_ID,
                PromptRevision.prompt_key == CONTINUATION,
                PromptRevision.novel_id.is_(None),
                PromptRevision.series_id.is_(None)
                if series_id is None
                else PromptRevision.series_id == series_id,
            )
            .order_by(PromptRevision.created_at.desc(), PromptRevision.id.desc())
        )
    return list(rows.all())


async def _series_scope_rows(series_id: UUID) -> list[tuple[str, str]]:
    """The series scope's stored overrides: prompt key and content."""
    async with Session() as session:
        found = (
            await session.execute(
                text(
                    "SELECT prompt_key, content FROM prompt_templates WHERE series_id = :series_id"
                ),
                {"series_id": series_id},
            )
        ).all()
    return [(row.prompt_key, row.content) for row in found]


async def test_two_saves_racing_on_an_empty_scope_land_in_order_and_leave_two_revisions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both saves land — one row, never a 500 — each change with its revision.

    The second save waits for the first one's commit and lands as the
    update, so the final row is the later save's, deterministically.
    """
    await _race_two_saves(
        monkeypatch, before=None, held="the first save", blocked="the second save"
    )

    rows = await _rows()
    assert len(rows) == 1
    assert rows[0][2] == "the second save"
    assert await _revision_contents() == ["the second save", "the first save"]


async def test_a_save_that_reverts_a_racing_change_leaves_its_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A save writing the text it read must still record the change it makes.

    Both saves read ``start``; the frozen one commits ``held`` first. The
    sibling writes ``start`` again — a real change against the committed
    text — and its revision must exist, or the history ends at ``held``
    with no active entry.
    """
    await _race_two_saves(monkeypatch, before="start", held="held", blocked="start")

    rows = await _rows()
    assert rows[0][2] == "start"
    assert await _revision_contents() == ["start", "held", "start"]


async def test_racing_saves_of_the_same_text_leave_one_new_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second save finds its own text already in force: nothing to record."""
    await _race_two_saves(monkeypatch, before="start", held="held", blocked="held")

    assert await _revision_contents() == ["held", "start"]


async def test_two_saves_racing_on_a_series_scope_land_in_order_and_leave_two_revisions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The series tier upserts the same way: one row, two revisions.

    The global races never reach the series branch of the upsert, with
    its own partial index and advisory lane, so this pins that branch on
    a real series: the loser lands as the update against the winner's
    committed text, never a second row, never a 500.
    """
    series_id = await _series()
    await _race_two_saves(
        monkeypatch,
        before=None,
        held="the first series save",
        blocked="the second series save",
        series_id=series_id,
    )

    assert await _series_scope_rows(series_id) == [(CONTINUATION, "the second series save")]
    assert await _revision_contents(series_id) == [
        "the second series save",
        "the first series save",
    ]
    # One row in all, carrying the series scope: the race never leaked
    # into the global tier beside it.
    assert await _rows() == [(CONTINUATION, None, "the second series save")]


# --- revision history: list, compare, restore ------------------------------


async def _list_revisions(
    client: AsyncClient, novel_id: UUID | None = None, series_id: UUID | None = None
) -> list[dict[str, Any]]:
    """The scope's revision summaries, in wire order: a novel's, a series', or the global tier's."""
    scope: dict[str, str] = {}
    if novel_id is not None:
        scope["novel_id"] = str(novel_id)
    if series_id is not None:
        scope["series_id"] = str(series_id)
    response = await client.get(f"/api/prompts/{CONTINUATION}/revisions", params=scope or None)
    assert response.status_code == 200, response.text
    return response.json()


async def _put(client: AsyncClient, content: str, novel_id: UUID | None = None) -> None:
    """One valid global-or-novel save of the continuation key."""
    payload: dict[str, object] = {"content": content}
    if novel_id is not None:
        payload["novel_id"] = str(novel_id)
    saved = await client.put(f"/api/prompts/{CONTINUATION}", json=payload)
    assert saved.status_code == 200, saved.text


async def test_revisions_list_summaries_newest_first_without_content() -> None:
    """Two saves list two summaries, newest first, active marked, no text leaked."""
    async with _client() as client:
        await _put(client, "First: {{ tail }}")
        await _put(client, "Second: {{ tail }}")
        summaries = await _list_revisions(client)
        assert len(summaries) == 2
        newest, oldest = summaries
        assert newest["content_hash"] == content_hash("Second: {{ tail }}")
        assert oldest["content_hash"] == content_hash("First: {{ tail }}")
        assert newest["source"] == oldest["source"] == "save"
        assert newest["is_active"] is True
        assert oldest["is_active"] is False
        assert newest["restored_from"] is None
        assert "content" not in newest

        deleted = await client.delete(f"/api/prompts/{CONTINUATION}")
        assert deleted.status_code == 204
        after_reset = await _list_revisions(client)
        assert [row["content_hash"] for row in after_reset] == [
            newest["content_hash"],
            oldest["content_hash"],
        ]
        assert all(row["is_active"] is False for row in after_reset)


async def test_revisions_are_user_and_scope_scoped() -> None:
    """Another user's revisions never list; the novel tier lists its own only."""
    novel_id = await _novel()
    other = UUID("00000000-0000-0000-0000-000000000003")
    await seed_user(other)
    async with Session() as session:
        await PromptRevisionRepository(session, other).record(
            CONTINUATION, "Foreign: {{ tail }}", "save"
        )
        await session.commit()

    async with _client() as client:
        await _put(client, "Global: {{ tail }}")
        await _put(client, "Novel: {{ tail }}", novel_id)
        global_rows = await _list_revisions(client)
        assert [row["content_hash"] for row in global_rows] == [content_hash("Global: {{ tail }}")]
        novel_rows = await _list_revisions(client, novel_id)
        assert [row["content_hash"] for row in novel_rows] == [content_hash("Novel: {{ tail }}")]
        assert novel_rows[0]["novel_id"] == str(novel_id)


async def test_a_series_override_keeps_its_history_in_the_series_scope() -> None:
    """Series saves list, restore and outlive their reset in the series scope only.

    The series revision answers with ``series_id`` and no novel; the
    global tier's history does not list it; restoring writes the series
    tier back, also after the series reset; and a revision of the global
    tier does not compare against one of the series tier.
    """
    series_id = await _series()
    async with _client() as client:
        first = "Series one: {{ novel_title }}"
        second = "Series two: {{ novel_title }}"
        for prompt_text in (first, second):
            saved = await client.put(
                f"/api/prompts/{CONTINUATION}",
                json={"content": prompt_text, "series_id": str(series_id)},
            )
            assert saved.status_code == 200, saved.text
        series_rows = await _list_revisions(client, series_id=series_id)
        assert [row["content_hash"] for row in series_rows] == [
            content_hash(second),
            content_hash(first),
        ]
        assert all(
            row["series_id"] == str(series_id) and row["novel_id"] is None for row in series_rows
        )
        assert await _list_revisions(client) == []

        older = series_rows[1]["id"]
        restored = await client.post(f"/api/prompts/{CONTINUATION}/revisions/{older}/restore")
        assert restored.status_code == 200, restored.text
        assert restored.json()["override"] == {"scope": "series", "content": first}

        reset = await client.delete(
            f"/api/prompts/{CONTINUATION}", params={"series_id": str(series_id)}
        )
        assert reset.status_code == 204
        assert len(await _list_revisions(client, series_id=series_id)) == 3
        restored = await client.post(f"/api/prompts/{CONTINUATION}/revisions/{older}/restore")
        assert restored.status_code == 200, restored.text
        assert restored.json()["override"]["scope"] == "series"

        await _put(client, "Global: {{ tail }}")
        global_id = (await _list_revisions(client))[0]["id"]
        crossed = await client.get(
            f"/api/prompts/{CONTINUATION}/revisions/compare",
            params={"from": global_id, "to": older},
        )
        assert crossed.status_code == 422
        assert crossed.json()["detail"]["reason"] == "revision-scope"


async def test_compare_returns_both_texts_in_parameter_order() -> None:
    """from/to answer as first/second — the order the caller asked in."""
    async with _client() as client:
        await _put(client, "First: {{ tail }}")
        await _put(client, "Second: {{ tail }}")
        summaries = await _list_revisions(client)
        newest, oldest = summaries
        compared = await client.get(
            f"/api/prompts/{CONTINUATION}/revisions/compare",
            params={"from": oldest["id"], "to": newest["id"]},
        )
        assert compared.status_code == 200, compared.text
        body = compared.json()
        assert body["first"]["content"] == "First: {{ tail }}"
        assert body["second"]["content"] == "Second: {{ tail }}"
        assert body["first"]["id"] == oldest["id"]


async def test_compare_refuses_other_scope_and_unknown_or_foreign_ids() -> None:
    """Cross-scope compare is the named 422; unknown and foreign ids are 404."""
    novel_id = await _novel()
    other = UUID("00000000-0000-0000-0000-000000000004")
    await seed_user(other)
    async with Session() as session:
        foreign = await PromptRevisionRepository(session, other).record(
            CONTINUATION, "Foreign: {{ tail }}", "save"
        )
        foreign_id = foreign.id
        await session.commit()

    async with _client() as client:
        await _put(client, "Global: {{ tail }}")
        await _put(client, "Novel: {{ tail }}", novel_id)
        global_id = (await _list_revisions(client))[0]["id"]
        novel_rev_id = (await _list_revisions(client, novel_id))[0]["id"]

        crossed = await client.get(
            f"/api/prompts/{CONTINUATION}/revisions/compare",
            params={"from": global_id, "to": novel_rev_id},
        )
        assert crossed.status_code == 422
        assert crossed.json()["detail"]["reason"] == "revision-scope"

        unknown = await client.get(
            f"/api/prompts/{CONTINUATION}/revisions/compare",
            params={"from": global_id, "to": str(uuid4())},
        )
        assert unknown.status_code == 404

        foreign_compare = await client.get(
            f"/api/prompts/{CONTINUATION}/revisions/compare",
            params={"from": global_id, "to": str(foreign_id)},
        )
        assert foreign_compare.status_code == 404

        foreign_restore = await client.post(
            f"/api/prompts/{CONTINUATION}/revisions/{foreign_id}/restore"
        )
        assert foreign_restore.status_code == 404


async def test_restore_creates_a_new_revision_with_provenance() -> None:
    """Restoring the older text writes it back and stamps the new revision."""
    async with _client() as client:
        await _put(client, "First: {{ tail }}")
        await _put(client, "Second: {{ tail }}")
        summaries = await _list_revisions(client)
        newest, oldest = summaries

        restored = await client.post(
            f"/api/prompts/{CONTINUATION}/revisions/{oldest['id']}/restore"
        )
        assert restored.status_code == 200, restored.text
        assert restored.json()["effective_content"] == "First: {{ tail }}"

        after = await _list_revisions(client)
        assert len(after) == 3
        assert after[0]["source"] == "restore"
        assert after[0]["restored_from"] == oldest["id"]
        assert after[0]["content_hash"] == oldest["content_hash"]
        assert after[0]["is_active"] is True
        assert after[1]["id"] == newest["id"]


async def test_restore_after_reset_recreates_the_override() -> None:
    """Reset removes the row, not the history: the revision restores it."""
    async with _client() as client:
        await _put(client, "Kept: {{ tail }}")
        revision_id = (await _list_revisions(client))[0]["id"]
        deleted = await client.delete(f"/api/prompts/{CONTINUATION}")
        assert deleted.status_code == 204
        restored = await client.post(f"/api/prompts/{CONTINUATION}/revisions/{revision_id}/restore")
        assert restored.status_code == 200, restored.text
        assert restored.json()["override"] == {"scope": "global", "content": "Kept: {{ tail }}"}


async def test_restore_of_now_invalid_text_is_refused_and_changes_nothing() -> None:
    """A revision seeding invalid text restores through the gate — and is refused.

    The invalid revision is seeded directly (the API could never have
    accepted it): restore must run the same validation as save, refuse
    by name, and leave the current override and the history untouched.
    """
    async with Session() as session:
        invalid = await PromptRevisionRepository(session, LOCAL_USER_ID).record(
            CONTINUATION, "Hello {{ nope }}", "save"
        )
        invalid_id = invalid.id
        await session.commit()

    async with _client() as client:
        await _put(client, "Current: {{ tail }}")
        before = await _list_revisions(client)
        refused = await client.post(f"/api/prompts/{CONTINUATION}/revisions/{invalid_id}/restore")
        assert refused.status_code == 422
        assert refused.json()["detail"]["reason"] == "undefined-variable"
        detail = await client.get(f"/api/prompts/{CONTINUATION}")
        assert detail.json()["effective_content"] == "Current: {{ tail }}"
        assert await _list_revisions(client) == before


async def test_restore_of_now_dynamic_include_is_refused_and_changes_nothing() -> None:
    """A revision seeding a dynamic include restores through the gate — and is
    refused: the restore path traverses the same validate gate as PUT."""
    dynamic = "{% set target = 'knowledge.extract-entities' %}{% include target %}"
    async with Session() as session:
        seeded = await PromptRevisionRepository(session, LOCAL_USER_ID).record(
            CONTINUATION, dynamic, "save"
        )
        seeded_id = seeded.id
        await session.commit()

    async with _client() as client:
        await _put(client, "Current: {{ tail }}")
        before = await _list_revisions(client)
        refused = await client.post(f"/api/prompts/{CONTINUATION}/revisions/{seeded_id}/restore")
        assert refused.status_code == 422
        assert refused.json()["detail"]["reason"] == "dynamic-include"
        detail = await client.get(f"/api/prompts/{CONTINUATION}")
        assert detail.json()["effective_content"] == "Current: {{ tail }}"
        assert await _list_revisions(client) == before


async def test_restore_of_current_content_is_a_noop() -> None:
    """Restoring the text already in force adds no revision."""
    async with _client() as client:
        await _put(client, "Only: {{ tail }}")
        revision_id = (await _list_revisions(client))[0]["id"]
        restored = await client.post(f"/api/prompts/{CONTINUATION}/revisions/{revision_id}/restore")
        assert restored.status_code == 200, restored.text
        assert len(await _list_revisions(client)) == 1


async def _override_updated_at() -> datetime | None:
    """The global override row's last write time."""
    async with Session() as session:
        return await session.scalar(
            text(
                "SELECT updated_at FROM prompt_templates "
                "WHERE prompt_key = :key AND novel_id IS NULL"
            ),
            {"key": CONTINUATION},
        )


async def test_restoring_the_text_in_force_writes_nothing() -> None:
    """The identical restore is a true no-op: the override's timestamp stays."""
    async with _client() as client:
        await _put(client, "Only: {{ tail }}")
        before = await _override_updated_at()
        revision_id = (await _list_revisions(client))[0]["id"]

        restored = await client.post(f"/api/prompts/{CONTINUATION}/revisions/{revision_id}/restore")
        assert restored.status_code == 200, restored.text
        assert await _override_updated_at() == before
        assert len(await _list_revisions(client)) == 1


async def test_restoring_the_text_in_force_runs_no_gate() -> None:
    """A revision equal to the override needs no validation: nothing changes.

    The in-force text is seeded the way an older rule set allowed it (the
    API could not save it today). Restoring its own revision must not run
    the gate against a text nobody changes — the no-op answers the current
    detail.
    """
    stale = "Hello {{ nope }}"
    async with Session() as session:
        session.add(
            PromptTemplate(
                user_id=LOCAL_USER_ID,
                novel_id=None,
                prompt_key=CONTINUATION,
                content=stale,
            )
        )
        stale_revision = await PromptRevisionRepository(session, LOCAL_USER_ID).record(
            CONTINUATION, stale, "save"
        )
        stale_id = stale_revision.id
        await session.commit()

    async with _client() as client:
        restored = await client.post(f"/api/prompts/{CONTINUATION}/revisions/{stale_id}/restore")
        assert restored.status_code == 200, restored.text
        assert restored.json()["effective_content"] == stale
        assert len(await _list_revisions(client)) == 1


async def test_restore_and_compare_under_another_key_read_as_not_found() -> None:
    """A revision of one key addressed under another key is a 404, never a write.

    The cross-key ruling (spec §6: addressed under a different key reads
    as not found) guards the restore path in particular: without it, one
    key's text would validate under another key's rules and land as that
    key's override.
    """
    async with _client() as client:
        await _put(client, "First: {{ tail }}")
        revision_id = (await _list_revisions(client))[0]["id"]

        restored = await client.post(f"/api/prompts/{CHAT}/revisions/{revision_id}/restore")
        assert restored.status_code == 404

        compared = await client.get(
            f"/api/prompts/{CHAT}/revisions/compare",
            params={"from": revision_id, "to": revision_id},
        )
        assert compared.status_code == 404

        chat = await client.get(f"/api/prompts/{CHAT}")
        assert chat.json()["override"] is None


async def test_compare_a_revision_against_itself_is_refused() -> None:
    """Comparing a revision with itself is the named revision-scope 422."""
    async with _client() as client:
        await _put(client, "Only: {{ tail }}")
        revision_id = (await _list_revisions(client))[0]["id"]
        compared = await client.get(
            f"/api/prompts/{CONTINUATION}/revisions/compare",
            params={"from": revision_id, "to": revision_id},
        )
        assert compared.status_code == 422
        assert compared.json()["detail"]["reason"] == "revision-scope"


# --- the series tier (Contract 2.6 Task 5) ----------------------------------


async def _series(user_id: UUID = LOCAL_USER_ID, title: str = "Echo") -> UUID:
    """One series row for ``user_id``, its id back."""
    from app.kernel.contracts.models import Series

    async with Session() as session:
        series = Series(user_id=user_id, title=title)
        session.add(series)
        await session.commit()
        return series.id


async def test_a_series_override_saves_shows_in_the_detail_and_resets() -> None:
    """PUT with ``series_id`` writes the series tier; the reset removes only it.

    The detail at series scope answers scope ``series``; a volume read
    carrying both ids resolves novel -> series -> global; the list
    facts name the series tier; and after the series reset the volume
    falls back to the global row, which the series writes never touched.
    """
    series_id = await _series()
    volume_id = await _novel()
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{CONTINUATION}",
            json={
                "content": "Series: {{ novel_title }} — write on.",
                "series_id": str(series_id),
            },
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["override"]["scope"] == "series"

        await client.put(
            f"/api/prompts/{CONTINUATION}",
            json={"content": "Global: {{ novel_title }} — write on."},
        )
        at_series = await client.get(
            f"/api/prompts/{CONTINUATION}", params={"series_id": str(series_id)}
        )
        assert at_series.json()["override"]["scope"] == "series"
        at_volume = await client.get(
            f"/api/prompts/{CONTINUATION}",
            params={"novel_id": str(volume_id), "series_id": str(series_id)},
        )
        assert at_volume.json()["override"]["scope"] == "series"
        assert "Series:" in at_volume.json()["effective_content"]

        listed = await client.get("/api/prompts", params={"series_id": str(series_id)})
        assert listed.status_code == 200
        summary = next(row for row in listed.json() if row["key"] == CONTINUATION)
        assert summary["override_series"] is True
        assert summary["override_global"] is True

        reset = await client.delete(
            f"/api/prompts/{CONTINUATION}", params={"series_id": str(series_id)}
        )
        assert reset.status_code == 204
        after = await client.get(
            f"/api/prompts/{CONTINUATION}",
            params={"novel_id": str(volume_id), "series_id": str(series_id)},
        )
        assert after.json()["override"]["scope"] == "global"
        assert "Global:" in after.json()["effective_content"]


async def test_a_series_id_of_another_user_is_a_404() -> None:
    """A foreign series id names nothing the caller may read or write.

    The kernel's ``get_series`` is the ownership read: another user's
    series answers the same 404 as an invented one, on the write and
    on the read alike, and no row is stored.
    """
    await seed_user(UUID("00000000-0000-0000-0000-000000000003"))
    foreign = await _series(UUID("00000000-0000-0000-0000-000000000003"), "Fremd")
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{CONTINUATION}",
            json={
                "content": "Series: {{ novel_title }} — write on.",
                "series_id": str(foreign),
            },
        )
        assert saved.status_code == 404
        fetched = await client.get(
            f"/api/prompts/{CONTINUATION}", params={"series_id": str(foreign)}
        )
        assert fetched.status_code == 404
        deleted = await client.delete(
            f"/api/prompts/{CONTINUATION}", params={"series_id": str(foreign)}
        )
        assert deleted.status_code == 404
    assert await _rows() == []


async def test_naming_both_scopes_in_one_write_is_a_named_422() -> None:
    """An override lives in one scope: novel and series together refuse."""
    series_id = await _series()
    volume_id = await _novel()
    async with _client() as client:
        saved = await client.put(
            f"/api/prompts/{CONTINUATION}",
            json={
                "content": "Both: {{ novel_title }} — write on.",
                "novel_id": str(volume_id),
                "series_id": str(series_id),
            },
        )
        assert saved.status_code == 422
        assert saved.json()["detail"]["reason"] == "series-scope"
    assert await _rows() == []


async def test_editor_reads_resolve_the_series_tier_per_key_for_an_opted_out_volume() -> None:
    """Greptile round 2 minor: every editor read resolves the series
    tier by the key's production rule. For an opted-out volume the
    knowledge key reads its series override (list mark, detail scope,
    diff content, preview render) while the gated continuation key
    reads straight past the series tier on all four."""
    from app.capabilities.prompts.e2e import helpers
    from app.kernel.testing import fixtures

    assert helpers.set_theme is fixtures.set_theme
    series_id = await _series()
    async with Session() as session:
        volume = Novel(
            user_id=LOCAL_USER_ID,
            title="Opt-out",
            series_id=series_id,
            inherit_series_voice=False,
        )
        session.add(volume)
        await session.commit()
        volume_id = volume.id
    async with Session() as session:
        templates = PromptTemplateRepository(session, LOCAL_USER_ID)
        await templates.save(
            CONTINUATION, "SeriesCont: {{ novel_title }}", None, series_id=series_id
        )
        await templates.save(
            EXTRACT, "SERIES-EXTRACT {{ chapter_title }}", None, series_id=series_id
        )
        await session.commit()

    scope = {"novel_id": str(volume_id), "series_id": str(series_id)}
    async with _client() as client:
        listed = await client.get("/api/prompts", params=scope)
        assert listed.status_code == 200, listed.text
        by_key = {row["key"]: row for row in listed.json()}
        assert by_key[EXTRACT]["override_series"] is True
        assert by_key[CONTINUATION]["override_series"] is False
        # HeyDeer N3: the declared policy rides the list row — the two
        # knowledge keys unconditional (declared in knowledge's own
        # registration), the gated continuation key inheriting.
        assert by_key[EXTRACT]["series_inheritance"] == "unconditional"
        assert by_key["knowledge.check-consistency"]["series_inheritance"] == "unconditional"
        assert by_key[CONTINUATION]["series_inheritance"] == "inherit"

        extract_detail = await client.get(f"/api/prompts/{EXTRACT}", params=scope)
        assert extract_detail.status_code == 200, extract_detail.text
        assert extract_detail.json()["override"]["scope"] == "series"
        cont_detail = await client.get(f"/api/prompts/{CONTINUATION}", params=scope)
        assert cont_detail.status_code == 200, cont_detail.text
        assert cont_detail.json()["override"] is None

        extract_diff = await client.get(f"/api/prompts/{EXTRACT}/diff", params=scope)
        assert extract_diff.status_code == 200, extract_diff.text
        assert extract_diff.json()["override_content"] == "SERIES-EXTRACT {{ chapter_title }}"
        cont_diff = await client.get(f"/api/prompts/{CONTINUATION}/diff", params=scope)
        assert cont_diff.status_code == 200, cont_diff.text
        assert cont_diff.json()["override_content"] is None

        extract_preview = await client.post(f"/api/prompts/{EXTRACT}/preview", params=scope)
        assert extract_preview.status_code == 200, extract_preview.text
        assert "SERIES-EXTRACT" in extract_preview.json()["rendered"]
        cont_preview = await client.post(f"/api/prompts/{CONTINUATION}/preview", params=scope)
        assert cont_preview.status_code == 200, cont_preview.text
        assert "SeriesCont" not in cont_preview.json()["rendered"]
