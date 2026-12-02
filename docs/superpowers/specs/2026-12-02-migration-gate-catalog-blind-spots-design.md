# Migration gate catalog blind spots

**Status:** proposed — awaiting product owner approval
**Date:** 2026-12-02
**Issue:** [#523](https://github.com/jmerifjKriwe/narrare/issues/523)
**Boundary:** extends gate D3.2 and the startup drift refusal (ADR-103 / design `2026-10-30-schema-migrations-design.md`); no schema or migration change, no new surface. The §8 three statements below are the governance-budget proposal the issue asks for.

---

## 1. Intent

The migration equality gate (`app/kernel/db/tests/test_migrations.py`, D3.2) asserts that an empty database replayed to head is indistinguishable from the models by running `diff_against_models` and expecting `[]`. `diff_against_models` (`app/kernel/db/migrate.py`) uses Alembic `compare_metadata` with `compare_type=True` and `compare_server_default=True`. Alembic autogenerate cannot compare some schema objects, and the gate currently does not ask for `compare_nullable`.

A throwaway spike against Alembic 1.20.1 / SQLAlchemy 2.1.1 (2026-12-02, fresh DB upgraded to head, model metadata mutated one object at a time) confirmed these blind spots:

| Mutation | `compare_metadata` diff |
| --- | --- |
| Remove a column from a composite primary key | missed |
| Add a column to a primary key | missed |
| Change a foreign key `ondelete` | missed |
| Remove a foreign key | detected |
| Add a `CHECK` constraint | missed |
| Remove an index | detected |
| Remove `DEFERRABLE INITIALLY DEFERRED` from a unique constraint | missed |
| Flip a column `nullable` | missed (config gap: Alembic can compare it, the gate does not enable `compare_nullable`) |

The same `diff_against_models` is used by `_bootstrap_or_refuse` at startup (`migrate.py`), so the same blindness affects production drift refusal, not only the test.

## 2. Goals

- A drifted primary key, foreign-key action, unique deferrability, check constraint, or nullable column is refused by name — in the equality gate and in startup drift refusal.
- The comparison lives in one place; the gate and bootstrap do not grow a second set of ad-hoc pins.
- The check covers what the models declare today and is cheap to extend when a new blind spot is found.

## 3. Non-goals

- Comparing every possible Postgres object. Indexes remain under Alembic's comparison; the existing expression/partial index pins stay as they are unless this work proves them redundant.
- Reworking the migration authoring flow, revision format, or snapshot/bootstrap design.
- Adding a check script, hook, registry, or mandatory document.

## 4. Approaches considered

| Approach | Shape | Tradeoff | Verdict |
| --- | --- | --- | --- |
| A. Test-only catalog check | New catalog comparison in `test_migrations.py` only; production drift refusal unchanged | Small and directly closes #523, but leaves the identical blindness in `_bootstrap_or_refuse` — a known risk carried forward | Rejected: mitigates the test, not the cause |
| B. Shared catalog check in `migrate.py` | One helper used by `diff_against_models`, so gate and startup refusal both see it | Touches production code and is a deliberate behavior change (hosted DB with such drift is refused at startup); fixes the invariant in one place | **Chosen** |
| C. Config flags + more pins | Enable flags Alembic has, add pins for the rest | Keeps the one-pin-per-surprise shape that produced #523 | Rejected: documents the boundary instead of removing it |

Approach B was chosen because the equality gate and startup drift refusal enforce the same invariant and should share the same comparison. Leaving the production path blind would carry a known risk, which this project does not do.

## 5. Design

### Helper

Add `catalog_diffs(metadata, connection) -> list[tuple[...]]` in `app/kernel/db/migrate.py`, beside `diff_against_models`. It reads Postgres catalogs through the SQLAlchemy sync connection and compares them to `metadata` (default `Base.metadata`) for:

- **Primary keys** — column names and order per table.
- **Foreign keys** — constrained columns, referred table/columns, `confdeltype`, `confupdtype`, `confmatchtype`, deferrability/initially deferred where declared.
- **Unique constraints** — columns, `condeferrable`, `condeferred`.
- **Check constraints** — presence per table by name; definition compared in a Postgres-normalized form (`pg_get_constraintdef`) against the model's compiled check expression for the same dialect. If normalization proves brittle in implementation, fall back to name+presence and record the reason in the test/docstring.

Each difference is returned as a tuple whose first elements make `_describe()` produce a named refusal line, e.g. `("missing_pk_column", "public", table, column)` / `("unexpected_fk_ondelete", ...)`, consistent with the existing refusal formatting.

### Wiring

`diff_against_models` keeps its current signature and Alembic comparison, adds `compare_nullable=True` to `MigrationContext.configure(...)`, then returns `alembic_diffs + catalog_diffs(...)`. Callers do not change:

- the equality gate keeps asserting `== []`;
- `_bootstrap_or_refuse` keeps refusing on any diff after its normalization/rename pass.

### Bootstrap order

`_bootstrap_or_refuse` already normalizes legacy PK/FK names before comparing and applies unique rename pairs when Alembic reports remove+add. The catalog check runs inside `diff_against_models`, so it runs on every comparison after normalization has happened for the bootstrap flow. The helper compares canonical model names/shape; it must not reintroduce refusals for legacy names that bootstrap already repairs.

### Behavior change

A hosted database whose PK, FK referential action/match/deferrability, unique deferrability, check constraint, or nullable shape drifted from the models will be refused at startup with a named refusal. This is the same failure mode as column drift today. It is deliberate and correct; the refusal message names the object so the operator can align or reset the schema.

## 6. Tests

Extend `app/kernel/db/tests/test_migrations.py`:

- Add catalog-diff coverage for the spike-confirmed blind spots: PK structure, FK `ondelete` (and cover `onupdate`/`match` through the same FK catalog path), unique deferrability, check constraint presence/definition, nullable.
- Keep the existing D3.2 equality assertion green (`test_empty_database_migrated_equals_the_models`).
- Keep existing ad-hoc pins unless a pin becomes a strict subset of the new check and removing it makes the test clearer; do not remove a pin just to reduce lines.
- Add a focused refusal-path assertion where the bootstrap/startup refusal should name the catalog diff, if not already covered by the existing drift-refusal tests.

The change is test-only in effect on schema, but it touches production code in `migrate.py`; verification runs the migration test file, then the kernel/db tests, then the affected broader suites as needed.

## 7. §8 governance-budget proposal

The issue asks for this check to be proposed through the governance budget before implementation. This design doc is that proposal.

1. **Concrete failure prevented.** A schema object Alembic `compare_metadata` cannot compare (primary keys, FK referential actions/match/deferrability, unique deferrability, check constraints) or that the gate does not ask about (`nullable`) can drift from the models while the equality gate stays green and, today, while startup drift refusal also stays green. That lets running code meet a schema it does not expect.
2. **Effort created for every future change.** One helper in `migrate.py` owns the catalog comparison. A future blind spot extends that helper and its tests; it does not add a new check script, hook, registry, or required document. The per-change cost is a small extension in one place, lower than the current one-pin-per-surprise pattern.
3. **Cheaper alternative.** Enable `compare_nullable` and keep adding ad-hoc catalog pins in `test_migrations.py`. Rejected because it leaves the production startup path blind, keeps the same failure mode for the next object kind, and grows the pin set without a single owner.

This adds no rule, registry, check script, hook, required field, or mandatory document. It extends an existing gate and its production enforcement path. Approval of this design doc is the approval to implement it.

## 8. Verification

- `just test-file app/kernel/db/tests/test_migrations.py`
- `just test-file app/kernel/db/tests` (or the kernel db test set covering migrate/testsupport)
- `just check`
- Broader `just verify` scope as required by touched files; read gate output, do not assume green.

## 9. Open implementation detail

Check-constraint definition comparison is the noisiest catalog field because Postgres normalizes expressions. The implementation should prefer `pg_get_constraintdef(oid, true)` (or equivalent normalized form) compared against a model-compiled expression; if that produces false positives on existing constraints, narrow to name+presence and document the constraint in a test comment. The spike did not find existing check constraints in the model set; implementation must confirm against the real tree before choosing the stricter form.
