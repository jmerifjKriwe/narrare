# Architecture Decision Records — Index

> One-time architecture decisions, newest first. Standing rules live in
> [`docs/_shared/CONSTRAINTS.md`](../../_shared/CONSTRAINTS.md); the architecture
> authority is the [v2 spec](../../superpowers/specs/2026-10-21-narrare-v2-architecture-design.md).
> New records follow [`_TEMPLATE.md`](_TEMPLATE.md) and are numbered from 100 up.

| ADR | Decision | Status | Date |
|-----|----------|--------|------|
| [ADR-107](ADR-107-postgresql-major-upgrade.md) | Move installations to PostgreSQL 19 by explicit dump and restore — an isolated migration tool with a release boundary, lossless return before `release`, and the adopted pilot findings: prepared-server restore removes only the three extension-comment TOC entries (all others retained; abort on unexpected); NOT NULL compared structurally (18/19 record them, 17 does not), CHECK predicates never inferred from names; F1 class S keeps Tasks 4–6 stopped until the guide/test amendment and separate pre-gate proof | 🔄 | 2026-12-24 |
| [ADR-106](ADR-106-scene-text-format.md) | The scene text format is canonical `scene-prose/2` — one CommonMark-based pipeline per language, canonical bytes as the compatibility contract, the plain projection as the marker-free reading, `WHITESPACE` as its Python class; the wave design §5 grammar superseded, the stored-side maps deferred to their first consumer | ✅ | 2026-12-04 |
| [ADR-105](ADR-105-evidence-based-ai-quality-architecture.md) | AI quality on the existing platform — evidence and versioning, two separate strands (library retrieval, manuscript analysis), hybrid retrieval by measurement, analyses through a merit gate, an optional evaluation layer; the four rules are in force since 2026-12-03 | ✅ | 2026-11-30 |
| [ADR-104](ADR-104-single-coverage-source.md) | SonarCloud is the single coverage source; `scripts/` is in scope and Codecov is removed | ✅ | 2026-11-29 |
| [ADR-103](ADR-103-schema-migrations.md) | Schema migrations: Alembic with human-reviewed revisions, applied by the migration command before the app starts, behind a lock and a backup — the models stay the schema's single declaration | ✅ | 2026-10-31 |
| [ADR-102](ADR-102-provider-profiles-and-key-storage.md) | Providers are per-user profiles with per-task assignment and two key-storage tiers — the hand-edited catalog is gone | ✅ | 2026-10-28 |
| [ADR-101](ADR-101-local-service.md) | Local-first means a local service on Postgres + pgvector — single-tenant, fixed local user, packaging ladder; SQLite+sqlite-vec is the last resort | ✅ | 2026-10-22 |
| [ADR-100](ADR-100-v2-greenfield-rebuild.md) | v2 greenfield rebuild — old app, tests and gates deleted in one cutover; the spec is the authority; supersedes ADR-001–099 | ✅ | 2026-10-21 |
