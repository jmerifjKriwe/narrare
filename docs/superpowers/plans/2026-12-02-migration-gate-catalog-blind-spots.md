# Migration Gate Catalog Blind Spots Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make migration drift detection see schema objects Alembic `compare_metadata` cannot compare, in both the D3.2 equality gate and the startup drift refusal.

**Architecture:** Add one catalog-inspection helper in `app/kernel/db/migrate.py` that compares `Base.metadata` to Postgres catalogs for PK structure, FK referential actions/match/deferrability, unique deferrability, check constraints, and nullable columns. `diff_against_models` returns Alembic diffs plus catalog diffs and enables `compare_nullable=True`, so existing callers (`test_migrations.py` equality gate, `_bootstrap_or_refuse`) enforce the same invariant without signature changes.

**Tech Stack:** Python 3.14, SQLAlchemy 2.1.x, Alembic 1.20.x, asyncpg, PostgreSQL pg_catalog/information_schema, pytest.

**Spec:** `docs/superpowers/specs/2026-12-02-migration-gate-catalog-blind-spots-design.md`

## Global Constraints

- One capability/folder boundary: change is confined to `app/kernel/db/migrate.py` and `app/kernel/db/tests/test_migrations.py`; no schema/migration change, no new route, no new user-visible surface.
- No new check script, hook, registry, required field, or mandatory document (spec §8 proposal is in the design doc; approval of that doc is the approval to implement).
- `diff_against_models(config, connection, metadata=None) -> list[Any]` signature stays compatible; callers must not need changes.
- Catalog diff tuples must be describable by `_describe()` (`" ".join(str(part) for part in op if part is not None) for op in diff`) and must not be misread as Alembic unique-rename pairs by `_rename_unique_constraint_pairs`.
- Tests run against the real test Postgres database (module fixture `url` in `app/kernel/db/tests/conftest.py`, DB `narrare_v2_migrations`).

## Review Focus

- **Check-constraint definition normalization.** Postgres normalizes check expressions (`email <> ''::text`); a naive string compare against model-compiled SQL will false-positive on real constraints. Expect the helper to compare a Postgres-normalized form, or fall back to name+presence with an explicit reason.
- **Bootstrap normalization ordering.** `_bootstrap_or_refuse` normalizes legacy PK/FK names before comparing; catalog diffs must not refuse a database whose names bootstrap already repairs.
- **Catalog diff shape / rename-pair confusion.** A catalog diff that accidentally looks like `("remove_constraint", UniqueConstraint(...))` / `("add_constraint", ...)` would be consumed by `_rename_unique_constraint_pairs` or misdescribed.
- **Nullable comparison duplication.** `compare_nullable=True` covers column nullability through Alembic; do not also report the same nullability drift as a catalog diff, or the gate will report duplicates.
- **Existing ad-hoc pins.** `test_migrations.py` has catalog pins for deferrability, FK delete action, expression index, and composite marks index; the new check must not make them false-green/false-red or silently contradict them.

---

## File Structure

- Modify: `app/kernel/db/migrate.py` — add `catalog_diffs(...)` helper; enable `compare_nullable=True` and append catalog diffs in `diff_against_models`.
- Modify: `app/kernel/db/tests/test_migrations.py` — add blind-spot tests that prove the gate catches PK structure, FK referential action, unique deferrability, check constraint drift, and nullable drift; add at least one startup refusal assertion that names a catalog diff.

No new files.

## Task 1: Catalog blind-spot detection

**Files:**
- Modify: `app/kernel/db/migrate.py`
- Test: `app/kernel/db/tests/test_migrations.py`

**Interfaces:**
- Consumes: `Base.metadata` (canonical model schema), SQLAlchemy sync `Connection` (run_sync facade), existing `_describe()` refusal formatting, existing bootstrap flow in `_bootstrap_or_refuse`.
- Produces: `catalog_diffs(metadata: MetaData, connection: Connection) -> list[tuple[object, ...]]` (or equivalent name; returns empty list when DB matches metadata for covered objects). `diff_against_models` continues to return `list[Any]` containing Alembic diffs followed by catalog diffs. Each catalog diff is a tuple like `("catalog_<kind>", "public", <table>, <detail>)` so `_describe()` renders a readable refusal and `_rename_unique_constraint_pairs` ignores it.

- [ ] **Step 1: Write failing blind-spot tests**

Add tests to `app/kernel/db/tests/test_migrations.py` near the D3.2 gate / catalog-pin tests. Use the existing module `url` fixture, `drop_every_table`, `alembic_config`, `command.upgrade`, `_models_diff`, `create_async_engine`, and `text`.

Add a test `test_catalog_blind_spots_are_reported_by_the_models_diff` (name may vary, keep it specific) that:

```python
async def test_catalog_blind_spots_are_reported_by_the_models_diff(url: str) -> None:
    await drop_every_table(url)
    await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
    assert await _models_diff(url) == []

    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            # PK structure: change composite PK columns on daily_words.
            await connection.execute(text(
                'ALTER TABLE "daily_words" DROP CONSTRAINT "pk_daily_words"'
            ))
            await connection.execute(text(
                'ALTER TABLE "daily_words" ADD PRIMARY KEY ("novel_id")'
            ))
            # FK action: change llm_calls.user_id ondelete CASCADE -> RESTRICT is current;
            # flip to CASCADE by recreate.
            await connection.execute(text(
                'ALTER TABLE "llm_calls" DROP CONSTRAINT "fk_llm_calls_user_id_users"'
            ))
            await connection.execute(text(
                'ALTER TABLE "llm_calls" ADD CONSTRAINT "fk_llm_calls_user_id_users" '
                'FOREIGN KEY ("user_id") REFERENCES "users" ("id") ON DELETE CASCADE'
            ))
            # Unique deferrability: make chapters position constraint NOT DEFERRABLE.
            await connection.execute(text(
                'ALTER TABLE "chapters" DROP CONSTRAINT "uq_chapters_novel_id_position"'
            ))
            await connection.execute(text(
                'ALTER TABLE "chapters" ADD CONSTRAINT "uq_chapters_novel_id_position" '
                'UNIQUE ("novel_id", "position")'
            ))
            # Nullable: make users.email nullable.
            await connection.execute(text(
                'ALTER TABLE "users" ALTER COLUMN "email" DROP NOT NULL'
            ))
            # Check constraint: add a DB-only check constraint not declared by models.
            await connection.execute(text(
                'ALTER TABLE "users" ADD CONSTRAINT "ck_users_email_not_empty" '
                "CHECK (email <> '')"
            ))
    finally:
        await engine.dispose()

    diff = await _models_diff(url)
    rendered = " ".join(str(part) for op in diff for part in op if part is not None)
    assert "daily_words" in rendered
    assert "pk_daily_words" in rendered or "primary_key" in rendered
    assert "fk_llm_calls_user_id_users" in rendered
    assert "uq_chapters_novel_id_position" in rendered
    assert "email" in rendered
    assert "ck_users_email_not_empty" in rendered
```

Adjust the exact assertion tokens to the catalog-diff shape you implement, but keep the assertions specific to object identity (table + constraint/column name), not just "diff is non-empty".

Add a startup-refusal test that proves `prepare_database` surfaces a catalog diff by name:

```python
async def test_blind_spot_drift_is_refused_by_name(url: str) -> None:
    await reset_schema(url)
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text(
                'ALTER TABLE "llm_calls" DROP CONSTRAINT "fk_llm_calls_user_id_users"'
            ))
            await connection.execute(text(
                'ALTER TABLE "llm_calls" ADD CONSTRAINT "fk_llm_calls_user_id_users" '
                'FOREIGN KEY ("user_id") REFERENCES "users" ("id") ON DELETE CASCADE'
            ))
    finally:
        await engine.dispose()

    with pytest.raises(MigrationRefused) as refused:
        await prepare_database(url)

    message = str(refused.value)
    assert "fk_llm_calls_user_id_users" in message
    assert "llm_calls" in message
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `just test-file app/kernel/db/tests/test_migrations.py -k catalog_blind_spots`
Expected: FAIL because the current gate does not report these drifts (spike confirmed PK/FK action/deferrability/check/nullable are missed).

- [ ] **Step 3: Implement catalog diff detection in `migrate.py`**

In `app/kernel/db/migrate.py`:

- Add `catalog_diffs(metadata: MetaData, connection: Connection) -> list[tuple[object, ...]]`.
- Inspect actual schema through the sync `connection` using `pg_constraint`, `pg_class`, `pg_namespace`, `pg_attribute`, and `information_schema.columns` / `pg_get_constraintdef` as needed. Compare against `metadata.tables` for tables present in metadata (ignore tables not in metadata the same way Alembic scope behaves for model comparison; be careful not to flag `alembic_version`).
- Cover: primary key columns/order; foreign keys (columns, referred table/columns, `confdeltype`, `confupdtype`, `confmatchtype`, and deferrability if declared by models); unique constraints (columns, `condeferrable`, `condeferred`); check constraints (name+normalized definition). Do **not** report nullable as a catalog diff if you enable `compare_nullable=True` in Alembic.
- Return descriptive tuples that `_describe()` can render, e.g. `("catalog_primary_key", "public", table_name, "expected ... actual ...")`. First element must not be `add_constraint`/`remove_constraint` with a `UniqueConstraint` object.
- In `diff_against_models`, change configure opts to include `compare_nullable=True` and return `list(compare_metadata(...)) + catalog_diffs(...)`.

Keep the helper small and readable. Prefer explicit SQL queries over ORM reflection magic. Normalize check definitions with `pg_get_constraintdef(oid, true)` where possible; compare case/whitespace-insensitively only if needed and document it. If no check constraints exist in models today, still implement the path — the test adds a DB-only check constraint to prove detection.

- [ ] **Step 4: Run the new tests**

Run: `just test-file app/kernel/db/tests/test_migrations.py -k catalog_blind_spots`
Expected: PASS.

- [ ] **Step 5: Run the full migration test file**

Run: `just test-file app/kernel/db/tests/test_migrations.py`
Expected: PASS, including `test_empty_database_migrated_equals_the_models`, bootstrap refusal tests, and pre-convention normalization tests. If a test fails because the new check is stricter in a legitimate way, fix the helper (not the test) unless the test encodes the old blind spot.

- [ ] **Step 6: Run adjacent kernel db tests**

Run: `just test-file app/kernel/db/tests`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add app/kernel/db/migrate.py app/kernel/db/tests/test_migrations.py
git commit --trailer "Assisted-by: OpenCode (iceman-contributor-free)" -m "test(db): catch migration catalog blind spots

The equality gate and startup drift refusal compared schemas through
Alembic compare_metadata, which cannot see primary key structure,
foreign key referential actions, unique deferrability, or check
constraints, and the gate did not enable compare_nullable.

Add a catalog diff helper in migrate.py and wire it into
diff_against_models so both the D3.2 gate and bootstrap refusal see
the same structural drifts.

Closes #523

User-visible: none"
```

If implementation also required a small production-code commit split, keep commits coherent; do not commit before the relevant tests are green.

## Self-Review

- Spec coverage: §5 helper/wiring/bootstrap/behavior/tests all mapped to Task 1. §8 is in design doc, not code.
- Placeholder scan: no TBD; file paths, signatures, command lines, and expected failure mode named. Check-constraint normalization leaves a narrow implementation choice with an explicit fallback — intentional.
- Type consistency: `catalog_diffs(metadata, connection) -> list[tuple[object, ...]]`, `diff_against_models` keeps `-> list[Any]`.
- Review Focus: each item has a corresponding test or explicit assertion in Task 1.

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-12-02-migration-gate-catalog-blind-spots.md`. Please review the plan. Does it capture what you want, and which execution approach would you prefer?

- **Subagent-driven** - A fresh subagent implements each task and a fresh reviewer checks it before the next one starts, then a whole-branch review at the end. Most thorough; costs a fresh context per task and per review.
- **Native** - I implement every task myself in this session, the way this harness runs work, then one fresh reviewer on the most capable model checks the whole branch. Cheapest and fastest; no independent review until the end. Runs well with a mid-tier session model, since the plan carries the design.

For this plan I recommend **Native**, because it is one small seam with clear interfaces and low coordination cost; a whole-branch review at the end gives the independent check without paying subagent overhead per step.
