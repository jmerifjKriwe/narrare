# Settings flag-only PATCH — design

Date: 2026-12-10. Issue: #1221 (bug, severity: minor, area: settings, kind: race).
Lane A (schema change). Owner approved the approach and this design on 2026-12-10.

## Intent and why

The AI master switch on the settings diagnose card writes `ai_disabled`
through `useSetAiDisabled`
(`app/capabilities/settings/web/aiRulesQuery.ts:249-263`), which reads
`GET /api/settings` and then PATCHes `{ locale: stored.data.locale, ai_disabled }`.
If the user changes the interface language in another tab between that GET
and PATCH, the switch writes the stale stored locale back and silently
reverts the concurrent choice. The flag itself is never wrong; the loss is
the atelier language setting, in a millisecond window.

Correction to the issue text, verified in git history: required-and-nullable
`locale` in `SettingsUpdate` predates PR #1217 — it was introduced
2026-10-22 (`8f76e2ad4`); #1217 (3a) only added `ai_disabled`. The 3a design
sentence "the same door that carries locale and theme" also conflicts with
the shipped code: theme has its own endpoint (`PATCH /api/settings/theme`,
`router.py:412`).

## Goals

- A flag-only PATCH `{ "ai_disabled": bool }` succeeds and leaves the stored
  locale untouched, regardless of what another tab does concurrently.
- Preserve every other established semantic of the door:
  - carried `locale` value: validated (`LOCALES`, width) and stored;
  - carried `locale: null`: stored `None` — "follow the browser";
  - carried `ai_disabled: null`: refused 422 (a switch has no third state);
  - all other fields: absent keeps, carried value/null applies as today.
- `{}` (no fields at all) stays refused 422 — it remains a client bug, not
  a silent no-op.
- All other PATCH callers (profile save, GoalSetter, language switch,
  provisioning, update interval, Python fixtures) keep carrying `locale`
  exactly as today; their #933 click-time freshness logic is out of scope.

## Non-goals

- No optimistic locking / version / ETag on the settings row.
- No dedicated `ai_disabled` endpoint.
- No change to `useUpdateSettings` (`web/lib/query.ts`) or any other caller.
- No migration; no stored-shape change.

## Constraints

- `docs/_shared/CONSTRAINTS.md` rules 1, 2, 5: one capability folder
  (settings), green E2E through real UI/backend/DB, English in code/tests.
- The load-bearing trap: `service.py:51` assigns `user.locale =
  update.locale` unconditionally while every other field is guarded by
  `"field" in update.model_fields_set` (`service.py:52-79`). Making the
  schema field optional without guarding that line would clear the stored
  language on every flag-only PATCH. Schema and service change land together.
- Generated clients are gated: `just generate` refreshes
  `web/lib/api/openapi.json` + `web/lib/api/schema.d.ts`; `just check-generated`
  (justfile:262-276) fails while they are stale. Generated files are never
  hand-edited.

## Approaches considered

- **A. Make `locale` optional; absent = unchanged (chosen).** Reuses the
  absent-vs-null machinery every other field already uses
  (`model_fields_set` guards). Frontend diff is one mutation; generated diff
  is exactly two files (`locale` leaves `required`, becomes
  `locale?: string | null`). Trade-off accepted: the
  "locale must be present" half of the present-and-nullable law is dropped;
  `{}` is kept refused by an explicit empty-body validator so the
  client-bug half of the law survives.
- **B. Dedicated `PATCH /api/settings/ai-disabled` endpoint.** Follows the
  theme precedent (`router.py:412`, kept out of `SettingsUpdate` precisely
  so a door does not carry a field it does not own,
  `2026-11-06-visual-identity-and-shell-design.md:276-285`). Rejected for
  now: a second door for one boolean where the existing door already has
  correct partial-update machinery for every sibling field; the owner
  picked A over B on 2026-12-10.
- **C. Optimistic locking / version.** Correct in general, disproportionate
  here: schema migration, conflict UX, and every settings writer touched,
  to resolve a severity-minor millisecond race on one field. Rejected.
- **D. Frontend-only narrowing** (freshest-cache read, shared write chain
  like #1002). Cannot close the cross-tab window: the other tab's write is
  invisible to this tab's cache/chain. Rejected as the fix (it remains the
  right shape for same-tab races, already shipped for #933/#940/#1002).

## The parts of the how, as decided

Backend, `app/capabilities/settings/`:

- `schemas.py` — `locale` gains a `None` default (stays
  `str | None`, max-length and `LOCALES` validators unchanged; validators
  do not run for absent fields, as already relied on by `ai_disabled`).
  A `model_validator(mode="after")` refuses a body whose
  `model_fields_set` is empty. Existing in-repo precedent for the pattern:
  `app/capabilities/chat/schemas.py:65-70` (import and `Self` style to
  follow). The law comment at `schemas.py:83-87` is rewritten:
  absent locale keeps, carried null hands back to the browser, `{}` is a
  client bug.
- `service.py` — `user.locale = update.locale` moves behind
  `if "locale" in update.model_fields_set:`, matching lines 52-79; the
  "locale is always carried" comment (service.py:37-38) is corrected.
- `router.py` — PATCH docstring (398-404) restates the new law.

Frontend, `app/capabilities/settings/web/`:

- `aiRulesQuery.ts` — `useSetAiDisabled` keeps its exact signature
  (`UseMutationResult<void, WireError, { ai_disabled: boolean }>`) and its
  success invalidation (`settings`, `settings-driver`, `settings-tasks`).
  The GET and its error gate are deleted; the PATCH body is
  `{ ai_disabled }` alone. The docblock (237-248) is rewritten, including
  dropping the false "same door that carries locale and theme" claim.
- `diagnoseSection.tsx` caller unchanged.

Generated: run `just generate`; commit `web/lib/api/openapi.json` and
`web/lib/api/schema.d.ts` as produced. Any other generated drift stops the
task for coordinator review.

## What is left to the builder

- Exact validator wording and import placement, following
  `chat/schemas.py` style.
- How the shared GET script in `diagnoseSection.test.tsx:40-57` is
  restructured, provided the switch tests assert a flag-only body and no
  pre-PATCH read on the mutation path.
- The stale `seed_settings` docstring in
  `app/capabilities/settings/e2e/conftest.py:109-111` ("the locale always
  carried (the schema's own rule)") is corrected in passing; its explicit
  `{"locale": None}` payload is unchanged.

## Proof

- Backend: flag-only PATCH preserves a stored locale; `{}` refused;
  explicit-`null` clearing unchanged; existing round-trip test unchanged.
- Frontend: switch PATCH bodies are exactly `{ ai_disabled: … }` in both
  directions; refused write still surfaces in the notice form.
- E2E (Lane A leg): in `test_the_writes_never_wipe_a_standing_sibling`
  (`test_settings_e2e.py:458`), after seeding a locale, a flag-only PATCH
  leaves it standing; `{}` joins the refusals test
  (`test_the_refusals_keep_every_answer`, :414) with every answer kept.
- Gates: `just check`, `just check-generated`, targeted Python tests,
  targeted vitest file, settings E2E file (exact commands in the plan).
