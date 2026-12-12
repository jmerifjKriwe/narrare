"""First-run logic: one user, one novel, once.

The local build has exactly one user, fixed in the kernel's auth boundary. Setup
creates that row and the first novel in one transaction, so a crash leaves either
an untouched instance or a finished one. With a connection, that transaction also
provisions the models: the whole connection is proven by value before any row
exists — the LLM gated, probed and its key store checked, the catalogue entry
re-proven through the kernel's own check — and the kernel creation functions
write inside the same transaction. A failure anywhere rolls everything back, and
a key that was already stored is erased: no orphaned secret behind rows that
never landed. Continuing without AI is the explicit exception (``ai_disabled``).
"""

import contextlib
from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.setup.repository import NovelRepository
from app.capabilities.setup.schemas import (
    ConnectionEmbedding,
    ConnectionLLM,
    ConnectionRequest,
    EmbeddingCatalogConnection,
    SetupResult,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel, User
from app.kernel.embeddings.provision import (
    EmbeddingProbeFailedError,
    probe_catalog_entry,
    probe_endpoint,
    provision_catalog_profile,
    provision_endpoint_profile,
)
from app.kernel.errors import DomainError
from app.kernel.interchange.demos import demo_tree
from app.kernel.interchange.engine import import_archive
from app.kernel.llm.presets import PRESETS
from app.kernel.llm.provision import (
    create_default_profile,
    create_provider,
    erase_provisioned_key,
    gate_endpoint,
    probe_provider,
    store_key,
)
from app.kernel.secrets import NoKeyStoreError, can_store_key

if TYPE_CHECKING:
    from uuid import UUID


NAME_COLUMN_WIDTH = 120
"""The name columns' width (``String(120)`` on the provider, profile and
embedding rows): derived display names are truncated to it, so a long
model identifier cannot kill the provisioning flush."""


def _bounded_name(value: str) -> str:
    """A derived display name, truncated to the name columns' width.

    Only derived names run through here — a user-supplied name keeps its
    own schema validation, and the model string itself is never
    truncated: it flows to the adapter in full.
    """
    return value[:NAME_COLUMN_WIDTH]


class AlreadySetUpError(DomainError):
    """The instance has a local user; setup runs once."""

    status = 409

    def __init__(self, message: str = "setup already complete") -> None:
        super().__init__(message)


class ConnectionRefusedError(DomainError):
    """The connection's re-prove failed: the sentence names what answered.

    The kernel gate refusals travel as their own classes (their field lists
    answer centrally); this one carries the by-value checks' language-model
    and preset refusals — a red language model, an unknown preset — so the
    surface answers 422 with one sentence. The embedding endpoint's red
    answer is the kernel probe's own :class:`EmbeddingProbeFailedError`.
    """

    status = 422


class SetupService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def is_complete(self) -> bool:
        return await self.session.get(User, LOCAL_USER_ID) is not None

    def _llm_display_name(self, llm: ConnectionLLM) -> str:
        """The display name: the form's, the preset's label, or the model.

        Frage 3 (2026-12-07): the name is a sentence on the screen, never a
        raw preset id; an absent name falls back to the preset's label when
        the form named one, else the typed model string. A derived name is
        bounded to the name column's width — a 200-character identifier is
        a legal model string and must provision, with the screen name
        truncated and the adapter still receiving the identifier whole. A
        user-supplied name keeps its own schema validation.
        """
        if llm.name is not None:
            return llm.name
        if llm.preset_id is not None:
            for preset in PRESETS:
                if preset.id == llm.preset_id:
                    return _bounded_name(preset.label)
            raise ConnectionRefusedError(f"unknown preset: {llm.preset_id!r} is not a preset")
        return _bounded_name(llm.model)

    async def _prove_llm(self, llm: ConnectionLLM) -> None:
        """The language-model half, proven by value before any row exists.

        The key store stands guard first (call 14): a carried key with no
        place to be stored is the 503 the probe cannot replace — the race
        between the wizard's probe and this commit is exactly what it
        guards. Then the gate (the same refusal the create answers with)
        and one short completion through an adapter built from the values.
        A red answer refuses the provisioning by sentence.
        """
        if llm.api_key and not can_store_key():
            raise NoKeyStoreError(
                "no OS keychain is available and NARRE_SECRET_KEY is not set; "
                "an API key cannot be stored"
            )
        base_url = llm.base_url.rstrip("/") if llm.base_url else None
        gate_endpoint(kind=llm.kind, base_url=base_url, has_key=bool(llm.api_key))
        outcome = await probe_provider(
            kind=llm.kind,
            base_url=base_url,
            api_key=llm.api_key or None,
            model=llm.model,
        )
        if not outcome.ok:
            raise ConnectionRefusedError(
                f"the language model did not answer: {outcome.error or 'unknown failure'}"
            )

    async def _prove_embedding(self, embedding: ConnectionEmbedding) -> None:
        """The embedding half, proven by value before any row exists.

        The catalogue branch runs the activation's own check
        (:func:`app.kernel.embeddings.provision.probe_catalog_entry` — the
        refusals, then load and embed; Frage 2: the server re-proves the
        entry); its kernel errors carry the activation's own statuses. The
        endpoint branch runs the kernel gate, the key store's remedy (the
        same sentence the language model's probe names) and one short embed
        by value.
        """
        if isinstance(embedding, EmbeddingCatalogConnection):
            await probe_catalog_entry(embedding.catalog_id)
            return
        problem = await probe_endpoint(
            base_url=embedding.base_url,
            api_key=embedding.api_key,
            model=embedding.model,
            dimensions=embedding.dimensions,
        )
        if problem is not None:
            raise EmbeddingProbeFailedError(problem)

    async def complete(
        self,
        novel_title: str,
        demo: str | None = None,
        *,
        genre: str | None = None,
        target_words: int | None = None,
        author_typology: str | None = None,
        dramatic_form: str | None = None,
        ai_role: str | None = None,
        canon_strictness: int | None = None,
        connection: ConnectionRequest | None = None,
        ai_disabled: bool = False,
    ) -> SetupResult:
        if await self.is_complete():
            raise AlreadySetUpError
        # The connection is proven before any row exists: a bypassed client
        # cannot trade a red answer for a half-provisioned instance, and a
        # failure here leaves the instance exactly as it was.
        provider_id: UUID | None = None
        embedding_key_id: UUID | None = None
        if connection is not None:
            await self._prove_llm(connection.llm)
            await self._prove_embedding(connection.embedding)
        user = User(id=LOCAL_USER_ID, ai_disabled=ai_disabled)
        self.session.add(user)
        try:
            # Flush the user first: the novel's key reaches it, and the insert
            # order is a fact of this transaction, not of the unit of work's sort.
            await self.session.flush()
        except IntegrityError as error:
            # A concurrent complete() passed its own is_complete() and
            # committed the fixed-id user first: the loser's insert dies on
            # the primary key — the instance is set up, which is the named
            # 409, not an unhandled 500. The constraint name (asyncpg
            # carries it in the message text, not as an attribute) keeps
            # unrelated database failures unmasked.
            await self.session.rollback()
            if "pk_users" in str(error.orig):
                raise AlreadySetUpError from None
            raise
        try:
            # The guarded span opens before the provider's creation: from the
            # flush on, a failure rolls the transaction back — and once
            # save_key has run, it also erases the stored key before
            # re-raising, the one side effect no rollback covers.
            if connection is not None:
                llm = connection.llm
                display_name = self._llm_display_name(llm)
                provider = await create_provider(
                    self.session,
                    LOCAL_USER_ID,
                    name=display_name,
                    kind=llm.kind,
                    base_url=llm.base_url,
                    models_url=llm.models_url,
                    vendor=llm.vendor,
                    api_key=llm.api_key,
                )
                provider_id = provider.id
                await create_default_profile(
                    self.session, LOCAL_USER_ID, provider, name=display_name, model=llm.model
                )
            if demo is None:
                novel = await NovelRepository(self.session, LOCAL_USER_ID).create(
                    novel_title, genre=genre
                )
                chapters = 0
            else:
                # A demo is the archive's own novel: import creates it from the
                # bundled metadata (title, author, language) inside this same
                # transaction, so the user row and the demo rows commit together.
                # `novel_title` and `genre` are the blank path's inputs, not the
                # demo's — the archive's identity wins.
                report = await import_archive(self.session, LOCAL_USER_ID, demo_tree(demo), None)
                novel = await self.session.get(Novel, report.novel_id)
                if novel is None:
                    # Unreachable while the engine reports what it created in this
                    # same session; an explicit named error, not an assert that
                    # `python -O` strips into an AttributeError.
                    raise RuntimeError(
                        "demo import reported novel"
                        f" {report.novel_id} but it is not in this session"
                    )
                # A new-novel import lands every archive chapter as new: the
                # report's tally is the count that landed, no re-read needed.
                chapters = report.chapters_new
            # The wizard's per-novel settings bind onto the blank novel and the
            # imported demo alike; only the demo's title/genre/chapters stay its own.
            novel.target_words = target_words
            novel.author_typology = author_typology
            novel.dramatic_form = dramatic_form
            novel.ai_role = ai_role
            novel.canon_strictness = canon_strictness
            # The same four answers are the atelier's defaults (#905): the setup
            # novel keeps its own answer, and the user row is what a new book
            # inherits later. Both writes commit together.
            user.author_typology = author_typology
            user.dramatic_form = dramatic_form
            user.ai_role = ai_role
            user.canon_strictness = canon_strictness
            if connection is not None:
                # The embedding half provisions inside this same transaction: the
                # catalogue branch re-runs the activation core (the settings
                # one-click activation's own function — the rule written once),
                # the endpoint branch runs the kernel's gate, create and flip.
                # B2: there is no move — the download already verified the files
                # into ``model_dir()``, which the activation reads as it stands.
                if isinstance(connection.embedding, EmbeddingCatalogConnection):
                    await provision_catalog_profile(
                        self.session,
                        LOCAL_USER_ID,
                        connection.embedding.catalog_id,
                        name=connection.embedding.name,
                    )
                else:
                    branch = connection.embedding
                    endpoint_profile = await provision_endpoint_profile(
                        self.session,
                        LOCAL_USER_ID,
                        {
                            "name": branch.name or _bounded_name(branch.model),
                            "kind": "openai-compatible",
                            "base_url": branch.base_url,
                            "model": branch.model,
                            "dimensions": branch.dimensions,
                            "normalisation": "",
                            "prefix_rules": "",
                            "language_range": "",
                            "batch_size": None,
                            # The carried key rides the values for the gate's
                            # has_key; the kernel strips it before the column
                            # is written, and the two-tier store happens below.
                            "api_key": branch.api_key,
                        },
                    )
                    if branch.api_key:
                        # The carried key is stored on the flushed profile,
                        # the settings create's own ordering — the column
                        # holds what the two-tier store returned, the hint
                        # the last four characters. The id is remembered for
                        # the failed-commit erasure beside the provider's.
                        column, hint = store_key(endpoint_profile.id, branch.api_key)
                        endpoint_profile.api_key = column
                        endpoint_profile.api_key_hint = hint
                        embedding_key_id: UUID | None = endpoint_profile.id
            # The one commit: user, provider, default profile, embedding profile,
            # novel and defaults land together or not at all.
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            for key_id in (provider_id, embedding_key_id):
                if key_id is not None:
                    with contextlib.suppress(Exception):
                        erase_provisioned_key(key_id)
            raise
        return SetupResult(
            novel_id=novel.id,
            novel_title=novel.title,
            genre=novel.genre,
            target_words=novel.target_words,
            author_typology=novel.author_typology,
            dramatic_form=novel.dramatic_form,
            ai_role=novel.ai_role,
            canon_strictness=novel.canon_strictness,
            chapters=chapters,
        )
