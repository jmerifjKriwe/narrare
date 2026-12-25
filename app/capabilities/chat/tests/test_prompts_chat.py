"""`chat.ask` docks: the sources stay marked.

The golden pins today's prompt for a fixed question and two passages — every
rewrite must hold it byte for byte. The override tests then walk the effective
chain: a global override re-voices the frame, the marked source line survives
it and the fake still quotes the passage; a render that loses the marker is
what the contract refuses.
"""

from uuid import uuid4

import pytest

from app.capabilities.chat.prompts import CHAT_KEY, chat_prompt
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.session import Session
from app.kernel.llm import SOURCE_PREFIX
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.prompts import (
    LiveTestContext,
    get_registry,
    no_includes,
    render,
    render_source,
)
from app.kernel.retrieval import Passage
from app.kernel.testing.streams import RecordingEmbeddings

QUESTION = "Where was the lighthouse?"
FIRST_PASSAGE = "The lighthouse on the horizon had been dark for years."
SECOND_PASSAGE = "Mira entered the old house by the lake."


def _passage(text: str) -> Passage:
    return Passage(
        chunk_id=uuid4(),
        document_id=uuid4(),
        document_title="Notizen",
        text=text,
        score=0.1,
    )


PASSAGES = [_passage(FIRST_PASSAGE), _passage(SECOND_PASSAGE)]


@pytest.fixture
def recording_embeddings() -> RecordingEmbeddings:
    return RecordingEmbeddings()


async def test_the_live_test_embeds_the_sample_question_as_a_query(
    recording_embeddings: RecordingEmbeddings,
) -> None:
    """The chat live test's retrieval rides the query half: role ``query``."""
    resolved = ResolvedProvider(
        provider=FakeProvider(),
        profile_id=None,
        kind="fake",
        model="fake",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )
    async with Session() as session:
        context = LiveTestContext(
            session=session,
            user_id=LOCAL_USER_ID,
            novel_id=None,
            source=None,
            resolved=resolved,
            embeddings=recording_embeddings,
        )
        assemble = get_registry().spec(CHAT_KEY).assemble
        assert assemble is not None
        await assemble(context)
    assert recording_embeddings.roles == ["query"]


# Today's output for the input above, captured before the docking: the
# regression pin the rewrite must hold byte for byte.
GOLDEN = (
    "Answer the question using only the sources below. Quote the passage that "
    "carries the answer verbatim, and do not add knowledge from outside them.\n"
    "\n"
    f"Question: {QUESTION}\n"
    "\n"
    "Sources:\n"
    f"{SOURCE_PREFIX}{FIRST_PASSAGE}\n"
    f"{SOURCE_PREFIX}{SECOND_PASSAGE}\n"
)


def test_the_bundled_prompt_is_pinned_byte_for_byte() -> None:
    """The golden: today's arrangement, pinned against the docking."""
    assert chat_prompt(question=QUESTION, passages=PASSAGES) == GOLDEN


async def test_the_bundled_chain_renders_the_pinned_prompt() -> None:
    """No override at either tier: the registry render is the pinned prompt."""
    from app.capabilities.chat.prompts import CHAT_KEY, sources_block
    from app.kernel.db.session import Session

    async with Session() as session:
        prompt = await render(
            session,
            LOCAL_USER_ID,
            CHAT_KEY,
            {"question": QUESTION, "sources": sources_block(PASSAGES)},
        )
    assert prompt == GOLDEN


def test_the_key_is_registered_global_only() -> None:
    """chat.ask carries no novel scope; the contract rides the spec."""
    from app.capabilities.chat.prompts import CHAT_KEY, chat_contract

    spec = get_registry().spec(CHAT_KEY)
    assert spec.novel_scopable is False
    assert spec.contract is chat_contract


async def test_a_global_override_revoices_the_frame_and_the_fake_still_quotes_the_passage() -> None:
    """The override owns the frame; the marked source line survives it.

    The rendered prompt drives the fake provider the way the kernel tests do:
    its answer quotes the passage, so a re-voice cannot strand retrieval.
    """
    from app.capabilities.chat.prompts import CHAT_KEY, chat_contract
    from app.capabilities.chat.service import ChatService
    from app.kernel.contracts.models import Chunk, Document
    from app.kernel.db.session import Session
    from app.kernel.embeddings import FakeEmbeddingProvider
    from app.kernel.llm.contract import CompletionRequest, Delta
    from app.kernel.llm.fake import FakeProvider
    from app.kernel.prompts.models import PromptTemplateRepository

    override = (
        "Answer strictly from the sources.\n\n"
        "Asked: {{ question }}\n\n"
        "The sources:\n{{ sources }}\n"
    )
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(CHAT_KEY, override, None)
        await session.commit()
        # One document, one chunk: retrieval returns exactly this passage.
        [vector] = await FakeEmbeddingProvider().embed([FIRST_PASSAGE])
        document = Document(user_id=LOCAL_USER_ID, title="Notizen", embedding_width=len(vector))
        session.add(document)
        await session.flush()
        session.add(
            Chunk(
                user_id=LOCAL_USER_ID,
                document_id=document.id,
                position=0,
                text=FIRST_PASSAGE,
                embedding=vector,
            )
        )
        await session.commit()
        prompt, passages = await ChatService(
            session, LOCAL_USER_ID, FakeEmbeddingProvider()
        ).prepare(QUESTION, 5)

    assert prompt.startswith("Answer strictly from the sources.")
    assert SOURCE_PREFIX + FIRST_PASSAGE in prompt
    # The accept side of the contract pair: the override as rendered passes
    # the gate it saved under, not only GOLDEN and the sample. FIRST_PASSAGE
    # equals _SAMPLE_PASSAGE deliberately (the sample payload), so this pins
    # the bundled render; a distinct re-voice is exercised by the save tests.
    assert chat_contract(prompt) is True
    assert [passage.text for passage in passages] == [FIRST_PASSAGE]
    events = [event async for event in FakeProvider().stream(CompletionRequest.user(prompt))]
    answer = "".join(event.text for event in events if isinstance(event, Delta))
    assert FIRST_PASSAGE in answer


def test_the_contract_refuses_a_render_without_the_source_marker() -> None:
    """A render that lost the marked sources is refused; the pinned one passes."""
    from app.capabilities.chat.prompts import chat_contract

    dropped = render_source("Asked: {{ question }}", {"question": QUESTION}, include=no_includes)
    assert chat_contract(dropped) is False
    assert chat_contract(GOLDEN) is True


def test_the_contract_refuses_a_bare_marker_without_the_sample_payload() -> None:
    """A marker line the payload never follows is refused, prefix and all.

    ``SOURCE: `` alone is the prefix, not the sources: a re-voice that keeps
    a literal marker line but drops ``{{ sources }}`` renders it bare, and
    the contract binds the sample's own marked payload whole.
    """
    from app.capabilities.chat.prompts import chat_contract

    bare = f"The sources follow.\n{SOURCE_PREFIX}\nAsked: {QUESTION}"
    assert chat_contract(bare) is False


def test_the_marker_mentioned_in_prose_alone_does_not_pass_the_contract() -> None:
    """The prefix-only false positive: marker words, no payload — refused.

    A frame that only mentions the marker (``each source line begins with
    SOURCE: -- read them.``) satisfied the prefix check while carrying no
    sources at all — the render's answer drew on nothing. The content bound
    refuses it, at the save gate the contract runs under.
    """
    from app.capabilities.chat.prompts import chat_contract

    repro = (
        "Answer using the sources. Each source line begins with "
        f"{SOURCE_PREFIX}-- read them.\n\nQuestion: {QUESTION}"
    )
    assert SOURCE_PREFIX in repro  # the prefix-only contract accepted this
    assert chat_contract(repro) is False


def test_the_sample_renders_through_the_contract() -> None:
    """The sample the editor's legend renders is a valid prompt by the contract."""
    from app.capabilities.chat.prompts import CHAT_TEMPLATE, chat_contract, sample_variables

    rendered = render_source(CHAT_TEMPLATE, sample_variables(), include=no_includes)
    assert "Question: Where was the lighthouse?" in rendered
    assert SOURCE_PREFIX in rendered
    assert chat_contract(rendered) is True


async def test_a_refused_override_ends_the_stream_with_the_one_error_frame(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A render the chain refuses is the one error frame — no call, no audit row.

    The refusal happens where a dead provider's lost key is refused, before any
    provider is touched: the stream ends the same way, and the log names the
    refusal the way the resolution branch names its own.
    """
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import text as sql_text

    from app.api.main import app
    from app.capabilities.chat.prompts import CHAT_KEY
    from app.kernel.db.session import Session
    from app.kernel.prompts.models import PromptTemplateRepository

    override = "Asked: {{ question }} {{ ghost }}"  # an unknown variable: refused
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(CHAT_KEY, override, None)
        await session.commit()

    import logging
    from logging import Handler, LogRecord, getLogger

    logger = getLogger("narrare")
    captured: list[LogRecord] = []

    class _Capture(Handler):
        def emit(self, record: LogRecord) -> None:
            captured.append(record)

    handler = _Capture(level=logging.ERROR)
    logger.addHandler(handler)
    try:
        with caplog.at_level(logging.ERROR, logger="narrare"):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://localhost"
            ) as client:
                response = await client.post("/api/chat/ask", json={"question": QUESTION})
    finally:
        logger.removeHandler(handler)

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "prompt-refused"}\n\n'
    async with Session() as session:
        assert await session.scalar(sql_text("SELECT count(*) FROM llm_usage_daily")) == 0
    refusals = [record for record in captured if record.getMessage() == "chat prompt refused"]
    assert len(refusals) == 1
    assert refusals[0].exc_info is not None


def test_roster_block_keeps_an_entry_with_line_breaks_on_one_line() -> None:
    """A name carrying any ``splitlines()`` break still renders one ROSTER entry.

    Entity names, types and aliases are user text and may carry a line break;
    the roster is rendered one entity per line behind the ``ROSTER:`` marker,
    so an unnormalized break would start a forged line (and a forged entry).
    Every part passes ``single_line``, so the entry stays on its one line.
    """
    from app.capabilities.chat.prompts import roster_block
    from app.kernel.contracts.models import Entity

    entity = Entity(
        name="Mira\ndie\x0bWanderin\x0c",
        type="character",
        aliases=["Die Wanderin", "Herrin\x1cdes Sees"],
    )

    block = roster_block([entity])

    assert block == "Mira die Wanderin (character; Die Wanderin, Herrin des Sees)"
    assert len(block.splitlines()) == 1


FREE_GOLDEN = (
    "PURPOSE: free-chat\n"
    "\n"
    'You are in a free conversation with the writer about the novel "The Fog"'
    " in the genre Mystery.\n"
    "Answer from the sources below when they carry the answer: quote the passage that "
    "carries it verbatim and do not add knowledge from outside them. When the sources "
    "carry no answer, answer conversationally from the conversation so far.\n"
    "\n"
    "TURNS:\n"
    f"USER: {QUESTION}\n"
    "ASSISTANT: On the horizon, past the point.\n"
    "Sources:\n"
    f"{SOURCE_PREFIX}{FIRST_PASSAGE}\n"
    f"Question: {QUESTION}\n"
)


def test_the_free_key_is_registered_on_chat_ask_with_novel_scope() -> None:
    """The sixth key rides the chat.ask task and may carry a novel override."""
    from app.capabilities.chat.prompts import (
        FREE_CHAT_KEY,
        FREE_CHAT_TEMPLATE,
        free_chat_contract,
    )

    spec = get_registry().spec(FREE_CHAT_KEY)
    assert spec.template == FREE_CHAT_TEMPLATE
    assert spec.novel_scopable is True
    assert spec.task_key == "chat.ask"
    assert spec.contract is free_chat_contract
    assert spec.assemble is not None


def test_the_bundled_free_template_is_pinned_byte_for_byte() -> None:
    """The golden: the free frame around one turn pair, pinned byte for byte."""
    from app.capabilities.chat.prompts import FREE_CHAT_TEMPLATE

    rendered = render_source(
        FREE_CHAT_TEMPLATE,
        {
            "novel_title": "The Fog",
            "novel_genre": "Mystery",
            "transcript": f"USER: {QUESTION}\nASSISTANT: On the horizon, past the point.",
            "sources": f"{SOURCE_PREFIX}{FIRST_PASSAGE}",
            "question": QUESTION,
        },
        include=no_includes,
    )
    assert rendered == FREE_GOLDEN


def test_the_free_sample_renders_through_its_contract() -> None:
    """The sample the editor's legend renders carries purpose and sources whole."""
    from app.capabilities.chat.prompts import (
        FREE_CHAT_TEMPLATE,
        free_chat_contract,
        free_chat_sample_variables,
    )

    variables = free_chat_sample_variables()
    assert set(variables) >= {"question", "sources", "transcript", "novel_title", "novel_genre"}
    rendered = render_source(FREE_CHAT_TEMPLATE, variables, include=no_includes)
    assert rendered.startswith("PURPOSE: free-chat\n")
    assert rendered == FREE_GOLDEN
    assert free_chat_contract(rendered) is True


def test_the_free_contract_refuses_a_dropped_sources_line() -> None:
    """A render that lost the sample's marked sources line fails the contract."""
    from app.capabilities.chat.prompts import free_chat_contract

    dropped = render_source(
        "PURPOSE: free-chat\n\nQuestion: {{ question }}\n",
        {"question": QUESTION},
        include=no_includes,
    )
    assert free_chat_contract(dropped) is False


def test_the_free_contract_refuses_a_dropped_purpose_line() -> None:
    """Sources whole but no purpose line: the fake could not dispatch — refused."""
    from app.capabilities.chat.prompts import free_chat_contract

    dropped = f"Sources:\n{SOURCE_PREFIX}{FIRST_PASSAGE}\nQuestion: {QUESTION}\n"
    assert free_chat_contract(dropped) is False


async def _seed_series_volume(title: str, inherit: bool) -> tuple[object, object]:
    """One series and one volume of it, straight through the session."""
    from app.kernel.contracts.models import Novel, Series

    async with Session() as session:
        series = Series(user_id=LOCAL_USER_ID, title=f"Echo {inherit}")
        session.add(series)
        await session.flush()
        novel = Novel(
            user_id=LOCAL_USER_ID,
            title=title,
            series_id=series.id,
            inherit_series_voice=inherit,
        )
        session.add(novel)
        await session.commit()
        return series.id, novel.id


async def test_the_chat_live_previews_resolve_the_series_tier_like_production(
    recording_embeddings: RecordingEmbeddings,
) -> None:
    """Contract 2.6 fix round: the chat live previews ride the series tier.

    At a novel scope the interview and free-chat assemblies resolve the

    chain at the series tier while the volume inherits the series

    voice, as their production turns do; a volume that opted out

    previews the bundled frame instead.

    """
    from uuid import UUID as _UUID

    from app.capabilities.chat.prompts import FREE_CHAT_KEY, INTERVIEW_KEY
    from app.kernel.prompts.models import PromptTemplateRepository

    series_id, inherit_id = await _seed_series_volume("Heir", True)
    _other_series_id, optout_id = await _seed_series_volume("Optout", False)
    # Both volumes share one series for the override: point the opt-out at it.
    async with Session() as session:
        from sqlalchemy import text as _text

        await session.execute(
            _text("UPDATE novels SET series_id = :series_id WHERE id = :novel_id"),
            {"series_id": series_id, "novel_id": optout_id},
        )
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            INTERVIEW_KEY, "SERIENINTERVIEW {{ transcript }}", None, series_id=_UUID(str(series_id))
        )
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            FREE_CHAT_KEY,
            "SERIENCHAT {{ question }} {{ transcript }}",
            None,
            series_id=_UUID(str(series_id)),
        )
        await session.commit()

    resolved = ResolvedProvider(
        provider=FakeProvider(),
        profile_id=None,
        kind="fake",
        model="fake",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )

    async def assemble(key: str, novel_id: object) -> str:
        async with Session() as session:
            context = LiveTestContext(
                session=session,
                user_id=LOCAL_USER_ID,
                novel_id=_UUID(str(novel_id)),
                source=None,
                resolved=resolved,
                embeddings=recording_embeddings,
            )
            spec = get_registry().spec(key)
            assert spec.assemble is not None
            assembled = await spec.assemble(context)
        return assembled.prompt

    assert "SERIENINTERVIEW" in await assemble(INTERVIEW_KEY, inherit_id)
    assert "SERIENCHAT" in await assemble(FREE_CHAT_KEY, inherit_id)
    assert "SERIENINTERVIEW" not in await assemble(INTERVIEW_KEY, optout_id)
    assert "SERIENCHAT" not in await assemble(FREE_CHAT_KEY, optout_id)


async def test_the_free_live_test_embeds_the_sample_question_as_a_query(
    recording_embeddings: RecordingEmbeddings,
) -> None:
    """The free key's live assembly resolves on chat.ask with real retrieval."""
    from app.capabilities.chat.prompts import FREE_CHAT_KEY

    resolved = ResolvedProvider(
        provider=FakeProvider(),
        profile_id=None,
        kind="fake",
        model="fake",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )
    async with Session() as session:
        context = LiveTestContext(
            session=session,
            user_id=LOCAL_USER_ID,
            novel_id=None,
            source=None,
            resolved=resolved,
            embeddings=recording_embeddings,
        )
        assemble = get_registry().spec(FREE_CHAT_KEY).assemble
        assert assemble is not None
        assembled = await assemble(context)
    assert recording_embeddings.roles == ["query"]
    assert assembled.prompt.startswith("PURPOSE: free-chat")
    assert assembled.facts == {"question": QUESTION, "passages": "0", "turns": "2"}


async def test_the_free_live_test_at_a_novel_scope_rides_that_novels_heading(
    recording_embeddings: RecordingEmbeddings,
) -> None:
    """The free live assembly at a novel scope replaces the sample heading
    with that novel own -- genre when it has one, no genre clause when it
    does not -- while the sample question still drives retrieval."""
    from uuid import UUID

    from app.capabilities.chat.prompts import FREE_CHAT_KEY
    from app.kernel.contracts.models import Novel

    resolved = ResolvedProvider(
        provider=FakeProvider(),
        profile_id=None,
        kind="fake",
        model="fake",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )

    async def assemble_at(novel_id: UUID) -> str:
        async with Session() as session:
            context = LiveTestContext(
                session=session,
                user_id=LOCAL_USER_ID,
                novel_id=novel_id,
                source=None,
                resolved=resolved,
                embeddings=recording_embeddings,
            )
            assemble = get_registry().spec(FREE_CHAT_KEY).assemble
            assert assemble is not None
            assembled = await assemble(context)
        assert assembled.facts == {"question": QUESTION, "passages": "0", "turns": "2"}
        return assembled.prompt

    async with Session() as session:
        with_genre = Novel(user_id=LOCAL_USER_ID, title="Sea of Glass", genre="Adventure")
        without_genre = Novel(user_id=LOCAL_USER_ID, title="Second Title", genre=None)
        session.add_all([with_genre, without_genre])
        await session.commit()
        with_id, without_id = with_genre.id, without_genre.id

    prompt = await assemble_at(with_id)
    assert 'about the novel "Sea of Glass" in the genre Adventure.' in prompt
    assert '"The Fog"' not in prompt

    prompt = await assemble_at(without_id)
    assert 'about the novel "Second Title".' in prompt
    assert "in the genre" not in prompt

    # An absent novel keeps the sample heading rather than inventing one.
    prompt = await assemble_at(uuid4())
    assert 'about the novel "The Fog" in the genre Mystery.' in prompt
