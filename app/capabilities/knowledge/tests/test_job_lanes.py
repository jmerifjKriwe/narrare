"""The knowledge job lanes: one job per novel and kind, adopted only when safe.

Both enqueue doors — extraction and the consistency check — answer a queued
lane job instead of stacking a second one. A queued job is adopted only when
it is this request's own plan — same subject, and the stored digest and call
count equal the recomputed plan's; a queued job with another binding is never
rewritten. It is refused like a running job, which already captured its
inputs: HTTP 409 naming that job, and the caller retries after it settles.
Extraction adds the chapter rule: a queued job for the same chapter adopts,
while another chapter's queued job is refused.
The look and the insert ride one transaction-scoped lock per lane, so two
requests that arrive together still land on one row. A settled job frees the
lane, and neither another novel nor the other job kind is blocked by it.
"""

import asyncio
from typing import TYPE_CHECKING

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text, update

from app.api.main import app
from app.capabilities.knowledge import enqueues as knowledge_enqueues
from app.capabilities.knowledge.jobs import KIND, KIND_CHECK
from app.capabilities.knowledge.service import KnowledgeService, job_lane
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Chapter, Novel
from app.kernel.db.session import Session
from app.kernel.embeddings import FakeEmbeddingProvider
from app.kernel.jobs import Job, JobLaneBusyError
from app.kernel.jobs.models import DONE, FAILED, QUEUED, RUNNING

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.timeout(60)


def _client() -> AsyncClient:
    """Create an HTTP client that drives the real application through ASGI."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _novel_with_chapters(count: int = 1) -> tuple[UUID, list[UUID]]:
    """A novel and its chapters, seeded straight through the session.

    The lane contract is about rows that exist, not about how a chapter was
    written — writing's own tests pin that birth.
    """
    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Die Lanes")
        session.add(novel)
        await session.flush()
        chapters = [
            Chapter(
                user_id=LOCAL_USER_ID,
                novel_id=novel.id,
                title=f"Kapitel {index + 1}",
                position=index,
            )
            for index in range(count)
        ]
        session.add_all(chapters)
        await session.commit()
        return novel.id, [chapter.id for chapter in chapters]


async def _check(novel_id: UUID) -> Job:
    """One consistency enqueue in its own session and transaction."""
    async with Session() as session:
        service = KnowledgeService(session, LOCAL_USER_ID, FakeEmbeddingProvider())
        return await service.enqueue_consistency(novel_id)


async def _extract(novel_id: UUID, chapter_id: UUID) -> Job:
    """One extraction enqueue in its own session and transaction."""
    async with Session() as session:
        service = KnowledgeService(session, LOCAL_USER_ID, FakeEmbeddingProvider())
        return await service.enqueue_extraction(novel_id, chapter_id)


async def _jobs() -> list[Job]:
    """Every job row the test's database holds, owner and lane state included."""
    async with Session() as session:
        return list(await session.scalars(select(Job)))


async def _a_backend_waits_on_lane(lane: str) -> bool:
    """Whether a backend is parked on this lane's advisory lock.

    The competing enqueue runs in its own session; this reads the cluster's
    lock table, so the test observes the moment the guard makes it wait
    instead of trusting a fixed sleep's guess. The key is pinned the way the
    guard encodes it — ``hashtextextended``'s bigint split into
    ``pg_locks.classid`` (high 32 bits) and ``objid`` (low 32 bits), with
    ``objsubid = 1`` — so a waiter on any other advisory lock cannot answer
    for this lane.
    """
    statement = text(
        """
        WITH key AS (SELECT hashtextextended(:lane, 0) AS k)
        SELECT EXISTS (
            SELECT 1
            FROM pg_locks, key
            WHERE locktype = 'advisory'
              AND NOT granted
              AND objsubid = 1
              AND classid = ((key.k >> 32) & 4294967295)::oid
              AND objid = (key.k & 4294967295)::oid
        )
        """
    )
    for _ in range(300):
        async with Session() as probe:
            waiting = await probe.scalar(statement, {"lane": lane})
        if waiting:
            return True
        await asyncio.sleep(0.01)
    return False


async def _delete_waits_for_novel_lock(task: asyncio.Task[object]) -> bool:
    """Whether a delete backend is parked on the novel-row lock right now."""
    statement = text(
        """
        SELECT EXISTS (
            SELECT 1 FROM pg_stat_activity
            WHERE datname = current_database()
              AND pid <> pg_backend_pid()
              AND wait_event_type = 'Lock'
              AND query ILIKE '%FROM novels%'
        )
        """
    )
    for _ in range(300):
        if task.done():
            return False
        async with Session() as probe:
            waiting = await probe.scalar(statement)
        if waiting:
            return True
        await asyncio.sleep(0.01)
    return False


async def _mark(job: Job, status: str) -> None:
    """Move the lane's job to a state the test wants to meet."""
    async with Session() as session:
        row = await session.get(Job, job.id)
        assert row is not None
        row.status = status
        await session.commit()


async def test_two_concurrent_checks_adopt_one_lane_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two checks enqueued at once end on one owned, queued job — both answer
    its id. The first holds the lane's lock while it looks and inserts; the
    second waits, then adopts. The pause inside ``enqueue`` is the test's
    window: it proves the second request is serialized by the lane lock and
    not merely lucky about scheduling.
    """
    novel_id, _ = await _novel_with_chapters()
    entered = asyncio.Event()
    release = asyncio.Event()
    real_enqueue = knowledge_enqueues.enqueue

    async def paused_enqueue(
        session: AsyncSession, user_id: UUID, kind: str, payload: dict[str, object]
    ) -> Job:
        entered.set()
        await release.wait()
        return await real_enqueue(session, user_id, kind, payload)

    monkeypatch.setattr("app.capabilities.knowledge.enqueues.enqueue", paused_enqueue)

    first = asyncio.create_task(_check(novel_id))
    await asyncio.wait_for(entered.wait(), timeout=10)
    second = asyncio.create_task(_check(novel_id))
    waiting = await _a_backend_waits_on_lane(job_lane(LOCAL_USER_ID, KIND_CHECK, novel_id))
    release.set()
    first_job, second_job = await asyncio.gather(first, second)

    assert waiting is True, "the second enqueue must wait for the first's lane lock"
    assert second_job.id == first_job.id
    assert [(job.id, job.user_id, job.kind, job.status) for job in await _jobs()] == [
        (first_job.id, LOCAL_USER_ID, KIND_CHECK, QUEUED)
    ]


async def test_two_concurrent_extractions_for_one_chapter_adopt_one_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same chapter asked twice at once ends on one job and one id.

    The lane is the novel's; the chapter is the work. A matching request is
    adopted, and the race is serialized by the lane lock so both answers are
    the first job's id.
    """
    novel_id, [chapter_id] = await _novel_with_chapters()
    entered = asyncio.Event()
    release = asyncio.Event()
    real_enqueue = knowledge_enqueues.enqueue

    async def paused_enqueue(
        session: AsyncSession, user_id: UUID, kind: str, payload: dict[str, object]
    ) -> Job:
        entered.set()
        await release.wait()
        return await real_enqueue(session, user_id, kind, payload)

    monkeypatch.setattr("app.capabilities.knowledge.enqueues.enqueue", paused_enqueue)

    first = asyncio.create_task(_extract(novel_id, chapter_id))
    await asyncio.wait_for(entered.wait(), timeout=10)
    second = asyncio.create_task(_extract(novel_id, chapter_id))
    waiting = await _a_backend_waits_on_lane(job_lane(LOCAL_USER_ID, KIND, novel_id))
    release.set()
    first_job, second_job = await asyncio.gather(first, second)

    assert waiting is True, "the second enqueue must wait for the first's lane lock"
    assert second_job.id == first_job.id
    [stored] = await _jobs()
    assert (stored.id, stored.user_id, stored.kind, stored.status) == (
        first_job.id,
        LOCAL_USER_ID,
        KIND,
        QUEUED,
    )
    assert stored.payload["chapter_id"] == str(chapter_id)
    assert stored.payload["novel_id"] == str(novel_id)
    assert stored.payload["planned_calls"] == 1
    digest = stored.payload["plan_digest"]
    assert isinstance(digest, str) and len(digest) == 64


async def test_a_concurrent_cross_chapter_extraction_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another chapter waiting on the lane gets the holding job, not a 202.

    The second request is parked behind the first by the lane lock; when it
    proceeds it finds the other chapter's job and must refuse, carrying that
    job, because adopting it would report work for chapter B as accepted.
    """
    novel_id, [first_chapter, second_chapter] = await _novel_with_chapters(count=2)
    entered = asyncio.Event()
    release = asyncio.Event()
    real_enqueue = knowledge_enqueues.enqueue

    async def paused_enqueue(
        session: AsyncSession, user_id: UUID, kind: str, payload: dict[str, object]
    ) -> Job:
        entered.set()
        await release.wait()
        return await real_enqueue(session, user_id, kind, payload)

    monkeypatch.setattr("app.capabilities.knowledge.enqueues.enqueue", paused_enqueue)

    first = asyncio.create_task(_extract(novel_id, first_chapter))
    await asyncio.wait_for(entered.wait(), timeout=10)
    second = asyncio.create_task(_extract(novel_id, second_chapter))
    waiting = await _a_backend_waits_on_lane(job_lane(LOCAL_USER_ID, KIND, novel_id))
    release.set()
    first_job, second_result = await asyncio.gather(first, second, return_exceptions=True)

    assert waiting is True, "the second enqueue must wait for the first's lane lock"
    assert isinstance(first_job, Job)
    assert isinstance(second_result, JobLaneBusyError)
    assert second_result.job.id == first_job.id
    [stored] = await _jobs()
    assert stored.id == first_job.id
    assert stored.payload["chapter_id"] == str(first_chapter)
    assert stored.payload["novel_id"] == str(novel_id)
    assert stored.payload["planned_calls"] == 1
    digest = stored.payload["plan_digest"]
    assert isinstance(digest, str) and len(digest) == 64


async def test_a_queued_check_is_adopted_instead_of_stacked() -> None:
    """The second plain click answers the first job's id; no second row."""
    novel_id, _ = await _novel_with_chapters()

    first = await _check(novel_id)
    second = await _check(novel_id)

    assert second.id == first.id
    assert [(job.id, job.kind, job.status) for job in await _jobs()] == [
        (first.id, KIND_CHECK, QUEUED)
    ]


async def test_a_running_check_is_refused_with_the_job() -> None:
    """A running job already read its inputs: the request is refused, not adopted.

    Adopting it would answer 202 for text the job captured before this
    request, so edits saved in between would never be analysed.
    """
    novel_id, _ = await _novel_with_chapters()
    first = await _check(novel_id)
    await _mark(first, RUNNING)

    with pytest.raises(JobLaneBusyError) as busy:
        await _check(novel_id)

    assert busy.value.job.id == first.id
    assert [(job.id, job.status) for job in await _jobs()] == [(first.id, RUNNING)]


async def test_a_running_extraction_is_refused_with_the_job() -> None:
    """The same chapter does not rescue a running job: its read is already past."""
    novel_id, [chapter_id] = await _novel_with_chapters()
    first = await _extract(novel_id, chapter_id)
    await _mark(first, RUNNING)

    with pytest.raises(JobLaneBusyError) as busy:
        await _extract(novel_id, chapter_id)

    assert busy.value.job.id == first.id
    assert [job.id for job in await _jobs()] == [first.id]


@pytest.mark.parametrize("settled", [DONE, FAILED])
async def test_a_settled_check_frees_the_lane(settled: str) -> None:
    """A done or failed job is history: the next request is a fresh check."""
    novel_id, _ = await _novel_with_chapters()
    first = await _check(novel_id)
    await _mark(first, settled)

    second = await _check(novel_id)

    assert second.id != first.id
    assert sorted(job.id for job in await _jobs()) == sorted([first.id, second.id])


async def test_the_other_kind_is_a_lane_of_its_own() -> None:
    """A queued check does not refuse or absorb an extraction on the same novel."""
    novel_id, [chapter_id] = await _novel_with_chapters()

    check = await _check(novel_id)
    extraction = await _extract(novel_id, chapter_id)

    assert extraction.id != check.id
    assert sorted(job.kind for job in await _jobs()) == sorted([KIND, KIND_CHECK])


async def test_a_paused_check_does_not_block_another_novels_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The lock is the lane's: a check parked mid-enqueue blocks no other book.

    A global enqueue mutex would pass the adoption tests and still make every
    writer wait for an unrelated novel. Here the first check holds its lane
    and pauses, and the second book's check must finish without waiting for
    it.
    """
    first_novel, _ = await _novel_with_chapters()
    second_novel, _ = await _novel_with_chapters()
    entered = asyncio.Event()
    release = asyncio.Event()
    real_enqueue = knowledge_enqueues.enqueue

    async def paused_enqueue(
        session: AsyncSession, user_id: UUID, kind: str, payload: dict[str, object]
    ) -> Job:
        if kind == KIND_CHECK and payload.get("novel_id") == str(first_novel):
            entered.set()
            await release.wait()
        return await real_enqueue(session, user_id, kind, payload)

    monkeypatch.setattr("app.capabilities.knowledge.enqueues.enqueue", paused_enqueue)

    first = asyncio.create_task(_check(first_novel))
    await asyncio.wait_for(entered.wait(), timeout=10)
    second = asyncio.create_task(_check(second_novel))
    done, _ = await asyncio.wait({second}, timeout=10)
    finished_while_paused = second in done
    release.set()
    second_job = await second
    first_job = await first

    assert finished_while_paused is True, "another novel's check must not wait on this lane"
    assert second_job.id != first_job.id
    assert len(await _jobs()) == 2


async def test_a_paused_check_does_not_block_the_same_novels_extraction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The lock names the kind too: a parked check blocks no extraction.

    Both kinds write the same table and answer the same poll; they are
    different jobs over the same book, so one never waits for the other.
    """
    novel_id, [chapter_id] = await _novel_with_chapters()
    entered = asyncio.Event()
    release = asyncio.Event()
    real_enqueue = knowledge_enqueues.enqueue

    async def paused_enqueue(
        session: AsyncSession, user_id: UUID, kind: str, payload: dict[str, object]
    ) -> Job:
        if kind == KIND_CHECK:
            entered.set()
            await release.wait()
        return await real_enqueue(session, user_id, kind, payload)

    monkeypatch.setattr("app.capabilities.knowledge.enqueues.enqueue", paused_enqueue)

    check_task = asyncio.create_task(_check(novel_id))
    await asyncio.wait_for(entered.wait(), timeout=10)
    extraction_task = asyncio.create_task(_extract(novel_id, chapter_id))
    done, _ = await asyncio.wait({extraction_task}, timeout=10)
    finished_while_paused = extraction_task in done
    release.set()
    extraction = await extraction_task
    check = await check_task

    assert finished_while_paused is True, "an extraction must not wait on the check's lane"
    assert extraction.id != check.id
    assert sorted(job.kind for job in await _jobs()) == sorted([KIND, KIND_CHECK])


async def test_another_novel_is_a_lane_of_its_own() -> None:
    """The guard is per novel: a queued check on one book never blocks another."""
    first_novel, _ = await _novel_with_chapters()
    second_novel, _ = await _novel_with_chapters()

    first = await _check(first_novel)
    second = await _check(second_novel)

    assert second.id != first.id
    assert len(await _jobs()) == 2


async def test_a_cross_chapter_extraction_answers_409_with_the_holding_job() -> None:
    """Another chapter's extraction is a conflict, never a silent adoption.

    Answering the other chapter's job id would pretend the requested chapter
    was accepted while it never runs; the surface must say 409 and name the
    job that holds the lane. No second row appears.
    """
    novel_id, [first_chapter, second_chapter] = await _novel_with_chapters(count=2)
    holding = await _extract(novel_id, first_chapter)

    async with _client() as client:
        refused = await client.post(
            f"/api/knowledge/extraction/{novel_id}",
            json={"chapter_id": str(second_chapter)},
        )

    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "job-lane-busy", "job_id": str(holding.id)}
    assert [job.id for job in await _jobs()] == [holding.id]


async def test_a_running_extraction_answers_409_for_the_same_chapter() -> None:
    """The same chapter is refused while the job runs: its read is already past."""
    novel_id, [chapter_id] = await _novel_with_chapters()
    running = await _extract(novel_id, chapter_id)
    await _mark(running, RUNNING)

    async with _client() as client:
        refused = await client.post(
            f"/api/knowledge/extraction/{novel_id}",
            json={"chapter_id": str(chapter_id)},
        )

    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "job-lane-busy", "job_id": str(running.id)}
    assert [job.id for job in await _jobs()] == [running.id]


async def test_a_running_check_answers_409_with_the_job() -> None:
    """The consistency route shares the rule: a running check is refused."""
    novel_id, _ = await _novel_with_chapters()
    running = await _check(novel_id)
    await _mark(running, RUNNING)

    async with _client() as client:
        refused = await client.post(f"/api/knowledge/consistency/{novel_id}")

    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "job-lane-busy", "job_id": str(running.id)}
    assert [job.id for job in await _jobs()] == [running.id]


async def test_asking_again_for_the_same_chapter_answers_202_with_that_job() -> None:
    """The same chapter is adopted through the API: 202 and the same job id."""
    novel_id, [chapter_id] = await _novel_with_chapters()
    queued = await _extract(novel_id, chapter_id)

    async with _client() as client:
        adopted = await client.post(
            f"/api/knowledge/extraction/{novel_id}",
            json={"chapter_id": str(chapter_id)},
        )

    assert adopted.status_code == 202
    assert adopted.json()["job_id"] == str(queued.id)
    assert [job.id for job in await _jobs()] == [queued.id]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("plan_digest", "another-plan"),
        ("planned_calls", 2),
        ("planned_calls", True),
        ("planned_calls", 1.0),
    ],
)
@pytest.mark.parametrize("kind", [KIND, KIND_CHECK])
async def test_a_queued_job_with_another_binding_is_refused_and_left_as_is(
    kind: str,
    field: str,
    value: object,
) -> None:
    """A request whose plan differs from the queued job's binding is refused; the
    row stays.

    The queued row's digest and call count are the confirmation it was given.
    A request that computes another plan — another digest, another call count —
    cannot rewrite them: it answers 409 naming the queued job, the payload
    stays as it was, and no second row appears.
    """
    novel_id, [chapter_id] = await _novel_with_chapters()
    queued = await (_extract(novel_id, chapter_id) if kind == KIND else _check(novel_id))
    given: dict[str, object] = {
        **queued.payload,
        field: value,
    }
    async with Session() as session:
        # Write the JSON value explicitly: ORM assignment can treat
        # booleans and floats as equal to the original integer.
        await session.execute(update(Job).where(Job.id == queued.id).values(payload=given))
        await session.commit()

    async with _client() as client:
        refused = (
            await client.post(
                f"/api/knowledge/extraction/{novel_id}", json={"chapter_id": str(chapter_id)}
            )
            if kind == KIND
            else await client.post(f"/api/knowledge/consistency/{novel_id}")
        )

    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "job-lane-busy", "job_id": str(queued.id)}
    [stored] = await _jobs()
    assert stored.id == queued.id
    assert stored.payload == given
    assert type(stored.payload[field]) is type(value)


async def test_a_concurrent_delete_waits_for_enqueue_and_removes_its_committed_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enqueue holds the novel's FOR KEY SHARE lock through commit; a delete
    starting meanwhile waits for it, then deletes the committed job with the
    book, never leaving an orphan job for a deleted book."""
    novel_id, _ = await _novel_with_chapters()
    entered = asyncio.Event()
    release = asyncio.Event()
    real_enqueue = knowledge_enqueues.enqueue

    async def paused_enqueue(
        session: AsyncSession, user_id: UUID, kind: str, payload: dict[str, object]
    ) -> Job:
        entered.set()
        await release.wait()
        return await real_enqueue(session, user_id, kind, payload)

    monkeypatch.setattr("app.capabilities.knowledge.enqueues.enqueue", paused_enqueue)

    enqueue_task = asyncio.create_task(_check(novel_id))
    await asyncio.wait_for(entered.wait(), timeout=10)
    async with _client() as client:
        delete_task = asyncio.create_task(client.delete(f"/api/writing/novels/{novel_id}"))
        waiting = await _delete_waits_for_novel_lock(delete_task)
        assert waiting is True, "delete must wait for the enqueue's novel key-share lock"
        assert not delete_task.done()
        release.set()
        job = await asyncio.wait_for(enqueue_task, timeout=10)
        response = await asyncio.wait_for(delete_task, timeout=10)

    assert response.status_code == 204, response.text
    assert job.payload["novel_id"] == str(novel_id)
    assert await _jobs() == []
