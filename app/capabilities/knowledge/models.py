"""Knowledge's tables: the evidence and run foundation.

The capability's own rows (spec §3, §6): ``source_versions`` are the stored
texts a run read, immutable and deduplicated by content; ``analysis_runs``
are the durable record of one analysis — what it read, what it asked under,
what it ran on, what it answered; ``run_sources`` links a run to the exact
versions it read. PR 2 adds the span half: ``evidence_spans`` anchor a
finding's quotes where they resolved, ``finding_evidence`` links a finding
to the spans it rests on. This module is imported for its registration side
effect (:func:`app.kernel.db.migrate.register_models`) and imports nothing
but the kernel base and SQLAlchemy at module level — a capability's models
module must stay import-free of capability code, or every schema comparison
drags the capability in (issue #497).

``scene_id`` on a version, ``job_id`` on a run and ``run_id`` on
:class:`app.kernel.contracts.knowledge.ConsistencyFinding` are values, not
foreign keys: the record outlives the thing it names, and the kernel's
contracts must not reach into a capability's tables.

Retention (design §6.1): a version lives while a ``run_sources`` row names
it; the link cascades from the version, so a referenced version cannot
vanish under its reference. Only a reference creates a version, so this
wave produces nothing unreferenced and has no purge. Deleting a novel
cascades its versions, runs and links; deleting a scene leaves its versions
(Q2) — the scene is a value on the version, and the finding survives a
scene delete today, so its evidence must too.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import UserOwned


class SourceVersion(UserOwned):
    """One stored text a run read: the scene's body, byte for byte.

    Materialised only by a reference — knowledge's writer creates a row
    inside the transaction that links it — and immutable after insert. The
    unique key ``(user_id, scene_id, content_hash)`` is the dedup: an
    unchanged scene referenced again answers with the row that exists, and a
    scene that returns to an earlier text (A→B→A) answers that earlier row.
    ``scene_id`` is a value, no FK (Q2): a scene delete leaves its versions,
    the finding's evidence survives with the finding.
    """

    __tablename__ = "source_versions"
    __table_args__ = (
        UniqueConstraint("user_id", "scene_id", "content_hash"),
        # The scene's versions, newest first — the read the resolution and
        # any history view make. The composite leads with user_id, so the
        # base's single-column index would answer no read it does not: its
        # write doubles for nothing (issue #749).
        Index(
            "ix_source_versions_user_id_scene_id_created_at",
            "user_id",
            "scene_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # Overrides ``UserOwned.user_id`` to drop the inherited ``index=True``:
    # the composite above already leads with user_id (issue #749).
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    novel_id: Mapped[UUID] = mapped_column(ForeignKey("novels.id", ondelete="CASCADE"))
    # The scene the text came from, as a value (Q2) — no FK.
    scene_id: Mapped[UUID] = mapped_column(Uuid)
    # :func:`app.kernel.evidence.content_hash` of ``text`` — writing's
    # body_version, so a version cites exactly what the editor's read carried.
    content_hash: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    char_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class AnalysisRun(UserOwned):
    """One analysis's durable record: what it read, asked under, ran on, answered.

    ``job_id`` is unique and carries no foreign key: one job drives at most
    one run, and the run outlives the lane's row — a value's own
    pattern. Postgres treats NULLs as distinct, so runs the lane does not
    drive can coexist. No status of its own: where a job drives the run, the
    job's status is the run's, reached through ``job_id``. A provider run
    records the prompt identity, the model facts and their hash; a
    deterministic analysis (no provider) leaves those NULL and keeps its
    schema fingerprint. ``outcome`` is the handler's result dict, written
    once, in the run's terminal commit — an idempotent re-run reads it back.
    """

    __tablename__ = "analysis_runs"
    __table_args__ = (
        # The runs list read: one novel's runs, newest first.
        Index(
            "ix_analysis_runs_user_id_novel_id_created_at",
            "user_id",
            "novel_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # No FK on purpose: the run outlives the lane's row (§6.3).
    job_id: Mapped[UUID | None] = mapped_column(Uuid, unique=True)
    novel_id: Mapped[UUID | None] = mapped_column(ForeignKey("novels.id", ondelete="CASCADE"))
    # The task key, e.g. "knowledge.check-consistency".
    analysis: Mapped[str] = mapped_column(String(100))
    prompt_key: Mapped[str | None] = mapped_column(String(100))
    # :func:`app.kernel.prompts.prompt_fingerprint` of the effective sources.
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    # :func:`app.kernel.evidence.schema_fingerprint` of the response schema.
    schema_version: Mapped[str | None] = mapped_column(String(64))
    # NULL reads as a deterministic analysis: no provider was involved.
    provider_kind: Mapped[str | None] = mapped_column(String(40))
    model: Mapped[str | None] = mapped_column(String(200))
    # NULL reads as unknown — no adapter captures one today (§9.3).
    model_revision: Mapped[str | None] = mapped_column(String(200))
    # What shapes the request, never the endpoint or the key (§9.3).
    model_config: Mapped[dict[str, object] | None] = mapped_column(JSON)
    model_config_hash: Mapped[str | None] = mapped_column(String(64))
    # The handler's result, written once in the terminal commit.
    outcome: Mapped[dict[str, object] | None] = mapped_column(JSON)
    # The run's aggregated usage snapshot, written once with its outcome.
    # Token and cost sums are strict: NULL when any counted attempt did not
    # report the figure (or there were no calls); counts are never NULL.
    usage_calls: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    usage_errors: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    usage_input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    usage_output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    usage_cost_usd: Mapped[float | None] = mapped_column(Float)
    usage_latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class RunSource(UserOwned):
    """One link: the run read exactly this version of this scene.

    The pair is the primary key — a run cites a version once. Both ends
    cascade: a deleted version cannot leave a link behind, and a deleted run
    takes its input record with it. The versions themselves stay (they
    cascade from the novel, not from the run): a later run or span may cite
    the same text again.
    """

    __tablename__ = "run_sources"

    # ``user_id`` rides :class:`UserOwned` — the owner index included: no
    # composite on this table leads with it, so the single-column index
    # answers the scoped reads the other two tables' reads do not.
    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE"), primary_key=True
    )
    source_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("source_versions.id", ondelete="CASCADE"), primary_key=True
    )


class EvidenceSpan(UserOwned):
    """One finding's quote, anchored where it resolved (design §6.2, §6.5).

    The cited half — ``source_version_id``, ``start_n``, ``end_n`` — is the
    quote's home and never moves: the span cites the version whose text
    carried the reading at those offsets, in N coordinates (the normal form
    the formatting reader names). The checked half — ``resolution``,
    ``checked_start_n``, ``checked_end_n`` — is the re-check's verdict, the
    writer's to refresh on every new read of the scene: ``current`` at the
    cited offsets, ``shifted`` elsewhere, ``ambiguous`` when the context
    cannot decide, ``stale`` when the text no longer carries the quote.
    ``quote``, ``prefix`` and ``suffix`` keep the source's own characters —
    the cut the resolver answered, context `CONTEXT_CHARACTERS` either side.
    """

    __tablename__ = "evidence_spans"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # The version the quote was read from; the versions cascade from the
    # novel, so a novel delete takes its spans with it (§6.1's retention).
    source_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("source_versions.id", ondelete="CASCADE"), index=True
    )
    quote: Mapped[str] = mapped_column(Text)
    prefix: Mapped[str] = mapped_column(String(64))
    suffix: Mapped[str] = mapped_column(String(64))
    start_n: Mapped[int] = mapped_column(Integer)
    end_n: Mapped[int] = mapped_column(Integer)
    resolution: Mapped[str] = mapped_column(String(16))
    # The re-check's offsets; NULL while the quote has no home in the
    # scene's current text (``ambiguous``, ``stale``).
    checked_start_n: Mapped[int | None] = mapped_column(Integer)
    checked_end_n: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class FindingEvidence(UserOwned):
    """One link: the finding rests on exactly this span.

    The pair is the primary key — a finding cites a span once. Both ends
    cascade: a deleted finding or span cannot leave a link behind, and the
    link's ``user_id`` rides :class:`UserOwned`, the owner index included —
    no composite on this table leads with it.
    """

    __tablename__ = "finding_evidence"

    finding_id: Mapped[UUID] = mapped_column(
        ForeignKey("consistency_findings.id", ondelete="CASCADE"), primary_key=True
    )
    span_id: Mapped[UUID] = mapped_column(
        ForeignKey("evidence_spans.id", ondelete="CASCADE"), primary_key=True
    )
