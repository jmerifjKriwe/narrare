# Narrare — Standing Constraints

The nine rules every change obeys, the shape of a capability, and where to read
what. The architecture authority — reasoning, boundaries and the governance
budget — is the [v2 architecture spec](../superpowers/specs/2026-10-21-narrare-v2-architecture-design.md).

## The nine rules

1. **One capability is one folder** under `app/capabilities/<name>/`. A capability
   never imports another capability; shared domain lives in `app/kernel/`.
2. **A capability is done only with a green E2E** that proves a user-reachable
   path through the real UI, the real backend and the real database. A
   maintainer- or developer-only tool — a demo, a generator, screenshot or
   showcase tooling, a CI hook — has no user-reachable path: it owes unit or
   integration tests, never an E2E. The narrow exception is a change to
   `.github/workflows/` or `.github/actions/`, which owes the smoke suite
   `settings` — not every capability suite — as proof the harness runs. The
   only permitted fakes are the two providers at their boundaries — LLM and
   embeddings — of kind `fake`, chosen by configuration under the development
   switch `NARRE_ALLOW_FAKE=1`, never a test branch, never a default.
3. **No side effect in the request path** beyond the request's own transaction.
4. **Every user-owned row carries `user_id`**; data access goes through the scoped
   repository base.
5. **English in code, tests, developer documentation and GitHub issues;
   user-visible text in every catalog the app carries** through `i18n/<code>.json`
   for shared text and `app/capabilities/<id>/web/i18n/<code>.json` for capability
   text. Ownership follows the key's namespace, not the component that renders
   it. The languages and their display order come from
   `i18n/registry/locales.json`, never from a list in code. Every catalog is
   sorted, carries the same keys, and writes every plural category its language
   has — except a lone `many` where the language's set is exactly
   `one/many/other`; `other` remains the runtime fallback. A missing key is a
   build error.
6. **Newly accepted statements need evidence or an explicit user origin.**
   (design §14 rule 1, ADR-105; in force since 2026-12-03)
7. **Prompt and schema version are mandatory metadata for new analyses.**
   (design §14 rule 2, ADR-105; in force since 2026-12-03)
8. **A model or method change needs a versioned gold set.**
   (design §14 rule 3, ADR-105; in force since 2026-12-03)
9. **Quality is measured before adoption.**
   (design §14 rule 4, ADR-105; in force since 2026-12-03)

The four rules of 2026-12-03 exceed the architecture spec's end-state target of
at most five rules (spec §8). This is the deviation ADR-105 foresaw and records:
deliberate, dated and recorded here rather than hidden.

**NEEDS-APPROVAL** — rule 2, amended for the embedding fake (D1 of the
[real-AI design](../superpowers/specs/2026-12-02-real-ai-without-fakes-design.md),
2026-12-02). The failure it prevents is E2E and unit suites that cannot run
offline: without an offline embedding, every ingesting stack needs a network
model. The effort is none per change; the sentence changes once. The cheaper
alternative weighed and not taken is deleting the embedding fake and starting
the HTTP stand-in vendor (`app/kernel/testing/vendor.py`) from
`app/conftest.py:39-40` and every ingesting stack.

## Flakes

A failing or flaky test is never ignored, skipped or re-rolled. The root cause
is found and fixed — a flaky assertion is a real defect in the code or the
test's assumptions, not a CI inconvenience. Skipping, `xit`, `@pytest.mark.skip`,
re-rolling snapshots or raising timeouts without understanding why counts as a
review finding. Wall-clock exceptions are frozen by the `check-flake-baseline`
ratchet: new or increased waits/timeouts are blocked and the baseline may only
shrink relative to the target branch — see
[TESTING.md](../../TESTING.md#test-hardening-and-shared-helpers). A flake in the
task's own scope blocks completion.
Only a larger flake with a clearly different subject becomes a `bug` issue
(`severity:` + `kind: flake`), hung under its wave's epic, and closed from the
commit that lands the fix.

## The shape of a capability

- Its facts are in `capability.yaml` — `id`, `title`, `path`, `needs`, `nav` — and
  a field exists only while two generated views read it. Views are written by
  `just generate` and never edited by hand.
- Its code is `router.py` (delegates immediately), `service.py` (the logic),
  `repository.py` where it owns tables, `schemas.py`, `tests/`, `e2e/`, and its UI in
  `web/` with the `routes.tsx` the shell mounts.
- Imports point one way: `api → capabilities → kernel`. A capability reaches the
  shell through `@shell/*` — the shared UI lives there; the shell reaches a
  capability only through the generated tables.
- A provider is a row (`llm_providers`: endpoint, API shape, vendor, key); models
  hang off it (`provider_profiles`), assigned per user and task in `/settings`. A
  new vendor on a known API shape needs no code; a new API shape is an adapter
  plus one `PROVIDER_KINDS` value. Keys and their two storage tiers are decided
  in [ADR-102](../architecture/decisions/ADR-102-provider-profiles-and-key-storage.md).
- A second data store, a global store or a migration tool crosses a boundary and
  needs the product owner's explicit approval (spec §8). The migration tool's
  approval exists: it is recorded in
  [ADR-103](../architecture/decisions/ADR-103-schema-migrations.md).

## Read this in this order

1. [`README.md`](../../README.md) — what the product is, and how to run it.
2. This page — the rules and the shape.
3. One capability folder end to end: `app/capabilities/setup/` (the smallest), then
   `app/capabilities/writing/` for the prompt and streaming path.
4. [`TESTING.md`](../../TESTING.md) — the layers, the gates and how to run them.
5. The [architecture spec](../superpowers/specs/2026-10-21-narrare-v2-architecture-design.md)
   — why, not how — then the [ADRs](../architecture/decisions/INDEX.md) for the
   choices that are expensive to reverse. The dated designs under
   `docs/superpowers/specs/` are the records of finished work packages; read one
   only when a comment points at it.

## Changing a rule

Adding a tenth rule, a registry, a check script, a hook, a required field or a
mandatory document is forbidden by default: report `NEEDS-APPROVAL` with the
failure it prevents, the effort it creates per change, and the cheaper
alternative (spec §8).
