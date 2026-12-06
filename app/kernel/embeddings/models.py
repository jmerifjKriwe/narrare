"""The embedding profile: one configured embedding model, saved per user.

The knowledge base's generation lives here (spec §5.4): the active row names
the model every new document embeds with, and the documents carry the row's
id, so retrieval searches exactly one generation. The row is a **snapshot**
of a configuration — the hashed columns (model, revision, dimensions,
normalisation, prefix rules, language range) are immutable at the write
gate; a changed model is a new profile, because the vectors already stored
answer the old one. Name, key and base URL stay editable: a rotated key does
not change a vector. ``configuration_hash`` is the snapshot's fingerprint —
sha256 over exactly the hashed fields, never the endpoint, the key or the
batch size — and the catalogue activation's reuse lookup reads it.

The last check is a stamp, not a health claim (A6): ``last_checked_at`` and
``last_check_ok`` name one probe and its outcome, and the table CHECK keeps
the pair from drifting — null exactly together, so a row never claims an
outcome it never asked for. ``is_active`` carries exactly-one-per-user
semantics through the partial unique index, the same shape the LLM
profiles' default flip uses: old-false before new-true in one transaction,
and the database is the last word.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import UserOwned

EMBEDDING_KINDS = ("onnx", "openai-compatible")
"""The kinds a profile can carry and still serve. ``fake`` is a development
provider: a stored row of that kind serves nothing (resolution), like every
unknown kind — validating what a create request may store is the settings
schema's gate, not the database's."""


class EmbeddingProfile(UserOwned):
    """One user's saved embedding model: the snapshot retrieval resolves to.

    ``model`` is the catalog entry's id (``onnx``) or the endpoint's model
    string; ``model_revision`` is the graph file's sha256 for ``onnx`` —
    the pin resolution compares against the catalog's, so a changed catalog
    pin invalidates the row by name instead of serving another file. The
    key columns follow ``llm_providers`` exactly: ``api_key`` is what
    :func:`app.kernel.secrets.save_key` returned, ``""`` when the OS
    keychain keeps the plaintext.
    """

    __tablename__ = "embedding_profiles"
    __table_args__ = (
        # One active profile per user, decided by the database: the flip
        # runs old-false before new-true, and two concurrent activations
        # cannot both leave a row active.
        Index(
            "uq_embedding_profiles_one_active_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("is_active"),
        ),
        # The stamp's two columns say one check together or nothing at all:
        # a written time with no outcome (or the reverse) is a row the
        # screen cannot render honestly, so the pair cannot drift apart.
        CheckConstraint(
            "(last_checked_at IS NULL) = (last_check_ok IS NULL)",
            name="last_check_pair",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120))
    # An EMBEDDING_KINDS value or "fake"; free text to the database.
    kind: Mapped[str] = mapped_column(String(40))
    # The endpoint's base URL; empty (NULL) for an onnx profile — the
    # entry's files are local.
    base_url: Mapped[str | None] = mapped_column(String(500))
    # Exactly what secrets.save_key returned: "" (keyring tier) or
    # ciphertext; "" for an onnx profile, which stores no key.
    api_key: Mapped[str] = mapped_column(Text, default="")
    api_key_hint: Mapped[str | None] = mapped_column(String(8))
    # Hashed. The catalog entry's id, or the endpoint's model string.
    model: Mapped[str] = mapped_column(String(200))
    # Hashed. For onnx the graph file's pinned sha256; for an endpoint
    # what it reports.
    model_revision: Mapped[str | None] = mapped_column(String(200))
    # Hashed. NULL means "what the model answers".
    dimensions: Mapped[int | None] = mapped_column(Integer)
    # Hashed. The pooling/normalisation rule the entry or the user chose.
    normalisation: Mapped[str] = mapped_column(String(40), default="")
    # Hashed. The role prefixes as canonical JSON.
    prefix_rules: Mapped[str] = mapped_column(String(500), default="")
    # Hashed. The languages the model serves, as the user scoped them.
    language_range: Mapped[str] = mapped_column(String(60), default="")
    # The snapshot's fingerprint: sha256 over the hashed fields above,
    # never over base_url, api_key or batch_size.
    configuration_hash: Mapped[str] = mapped_column(String(64))
    # When the user accepted the model's terms (spec §5.7); the catalogue
    # activation copies the manifest's record here.
    license_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Performance, not hashed: the in-process runtime's batch size, an
    # endpoint profile's override of NARRE_EMBEDDING_BATCH_SIZE.
    batch_size: Mapped[int | None] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    # The last check's stamp (A6): one probe and its outcome, null
    # together — the table CHECK above keeps the pair from drifting.
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_check_ok: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
