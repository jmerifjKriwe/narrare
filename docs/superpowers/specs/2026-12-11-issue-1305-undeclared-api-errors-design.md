# #1305 Undeclared error responses — Lane A design

Date: 2026-12-11. Issue: https://github.com/jmerifjKriwe/narrare/issues/1305
Branch: `fix/1305-undeclared-api-errors`. Classification: **Lane A** (owner decision,
relayed 2026-12-11: one pass across settings, knowledge, chat; every shape of every
touched route declared, including adjacent shapes found in verification).

## Intent and why

Several routes send error responses their OpenAPI declaration does not describe.
The published contract (`web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`, and
the typed web client built on it) is therefore incomplete: consumers cannot see
these refusal bodies. Shipped behaviour is correct — handlers, status codes and
wire bodies are right; only the declaration is missing. #1264 fixed this drift for
setup and the settings embedding probe/activate routes (PR #1291, PR #1292); the
shapes in #1305 are the remainder recorded on #1264 and deliberately left there.

## Evidence (verified against current main, 2026-12-11)

Every item in #1305 re-checked by tracing sending line → wire shape → declaration
site → generated contract, with the wire-pin test for each shape. Headlines:

- **Settings** (`app/capabilities/settings/router.py`): all listed items confirmed
  UNDECLARED or PARTIALLY (PATCH model declares only its coded 409). Correction to
  the issue text: PATCH embedding profile sends **two different 409 bodies** — a
  `{detail, count}` dict (line 378-379) and a plain sentence (380-381) — so its
  409 needs a union of two models, not one declaration.
- **Knowledge** (`app/capabilities/knowledge/router.py`): all listed items
  confirmed. Correction in detail: POST /reembed's 409 union is missing **three**
  bodies, not one status — coded not-configured (221-222), setup-required sentence
  (223-224), nothing-stale sentence (225-226); only job-lane-busy (227-231) is
  declared. POST /entities 404 is coded `not-found`; extraction 503
  `key-unavailable` is declared on consistency only, as the issue says.
- **Chat** (`app/capabilities/chat/router.py`): open-session coded 422s
  (mode-unknown, entity-type-required, entity-type-unknown) undeclared; GET
  sessions coded 404 undeclared. The turns route in the same file already declares
  its full vocabulary (245-263) and is the local pattern to mirror.
- **Jobs**: nothing to do. `GET /api/jobs/{job_id}` 404/500 already declared
  (`app/kernel/jobs/router.py:52-55`).

Adjacent undeclared shapes on routes #1305 already touches (owner decision:
declare them in this pass so every touched route ends fully contracted):
extraction sentence 404 (knowledge router 310-311, directly below the 503 line);
consistency 404 (463-464); suggestion-discard 409 (417-418); PATCH entity 404
(607-608); merge 404 (pinned by test, sending line to confirm — see open points);
novel-list 404s on entities/suggestions/findings/relations GETs (341-342, 362-363,
492-493, 644-645); relations POST/PATCH 404s (683-684, 714-715); entity-relations
GET 404 (658-659). Two further adjacent findings are recorded as open points, not
silently scoped in or out: the missing 500 declarations on DELETE relations and
GET entity-relations, and their exact resolution rule in the plan.

All shapes are declaration-only: no handler sends a shape that cannot be declared,
and every multi-shape status fits the established pydantic-union pattern.

## Goals / non-goals

Goals: every error body sent by the 31 routes in the plan tables is declared
exactly as sent; the contract is regenerated and committed; existing wire-pin
tests stay unchanged and green; each new declaration is bound to the wires by a
declaration test in the PR #1291 style (`app/capabilities/setup/tests/test_error_declarations.py`).

Non-goals: no handler, status-code, wire-body or UI behaviour change; no new
route/endpoint/schema/migration (hence no new E2E leg — the existing legs of the
three capabilities are the E2E proof and must run green); no `capability.yaml` or
`ErrorCode` change (every code sent already exists in the vocabulary); no new
gate (governance budget, CONSTRAINTS.md:103-106); NOT in scope: the two routes'
missing literal-500 declarations beyond the sibling-mirror rule in the plan's
open points, and any route outside the 31.

## Constraints (docs/_shared/CONSTRAINTS.md)

- Rule 1 (9-10): one capability is one folder; a capability never imports another
  capability; shared domain lives in `app/kernel/`. → new body models go in each
  capability's own `schemas.py`; no cross-capability imports. There is no shared
  error-body module; the per-capability copy pattern is deliberate (settings
  `JobLaneBusyBody`, schemas.py:242-246, docstring says so).
- Rule 2 (11-20): a capability is done only with a green E2E. → existing E2E legs
  for settings, knowledge, chat run green; a declaration adds no reachability.
- Shape of a capability (72-74): `router.py` delegates; `schemas.py` is where
  shapes live. → models in `schemas.py`, declarations in `router.py` decorators.
- Governance budget (103-106): no new rule/registry/check script/hook.
- Flakes (58-62): wire-pins stay green, never skipped.

## Approaches considered

1. **One Lane A branch/PR, three capability commits (settings → knowledge →
   chat), contract regenerated in each commit.** (Owner-chosen cut, recommended
   here.) Lane A is forced by classification — three capability folders breach
   Lane B's one-folder rule — and the generated contract is a single shared
   artifact: one PR keeps it atomic, while per-capability commits preserve the
   slice-sized review diffs of the precedent PRs. `Closes #1305` rides only the
   final (chat) commit, so the issue closes when the complete round lands.
2. Three sequential PRs, one per capability (mirrors PR #1291 setup /
   PR #1292 settings / the #1264 knowledge slice `f4a1985e4`). Rejected for this
   issue: each PR regenerates and merge-conflicts the same two generated files,
   main's contract stays knowingly incomplete between merges, and review/CI
   overhead triples for a verified, mechanical declaration pass. The commit
   granularity of option 1 keeps its reviewability without those costs.
3. Three Lane B slices. Not available: Lane B holds one capability folder only.
4. Strictly the issue's listed items, adjacent shapes filed separately.
   Rejected by owner decision: routes touched for one shape would remain
   incompletely contracted on their sibling shape.

Precedent for subjects/bodies: `74681dc40 fix(setup): declare the error responses
the setup endpoints already send`, `a89616032 fix(settings): declare the error
responses the settings embedding endpoints already send`, `f4a1985e4
fix(knowledge): declare the refusal bodies as sent`. All are `fix(<capability>)`
with a declaration-only body paragraph, a real one-line `User-visible:` line, and
the `Assisted-by:` trailer.

## The how (as decided)

- Per-route `responses={...}` on the decorator, naming per-capability pydantic
  bodies from that capability's `schemas.py` (the PR #1292 pattern, settings
  router 868-882 / 1025-1038; setup router 66-85).
- Sentence bodies reuse the existing `<Cap>ErrorRead` (`detail: str`); coded
  bodies reuse existing models where the shape already matches
  (`DefaultProfileBody`, `EmbeddingDeleteGuardBody`, `KeyUnavailableBody`,
  `JobLaneBusyBody`, `SessionNotFoundBody` — last one conditional, see plan).
- Where one status answers several bodies, a pydantic union (precedent:
  knowledge `upload`, router 126-142). Where a custom 422 body exists, the
  union also names the framework-mirror body (`SettingsValidationBody` /
  `KnowledgeValidationBody` / `InterviewValidationBody`) so malformed-request
  422s stay declared (precedent: setup router 66-85, knowledge upload).
- New models only where no existing model matches the sent shape (4 definite,
  1 conditional — enumerated in the plan). Naming follows the local convention:
  `<Thing>Detail` (facts) wrapped by `<Thing>Body` (`detail: <Detail>`), code
  fields as `Literal[...]` of exactly the codes that call site sends.
- Declaration tests: one new `test_error_declarations.py` per capability,
  mirroring `app/capabilities/setup/tests/test_error_declarations.py` — each test
  produces the real response and binds its body to the schema its status
  declares. This also pins shapes that today have no wire-pin test.
- Regeneration per task commit: `just generate` (justfile:292-295) →
  `web/lib/api/openapi.json` + `web/lib/api/schema.d.ts` committed with that
  task. Drift gate: `just check-generated` (justfile:300-311; CI `_lint.yml`,
  `release-gates.yml`) — not part of `just check`.
- Gates per task: `just test-file` for the touched test files, then
  `just verify` scoped before first review per AGENTS.md; whole-branch:
  `just check`, `just check-generated`, scoped `just verify`, and the existing
  E2E legs of settings, knowledge, chat.

## Risks

- A `Literal` code list that does not match the strings a handler actually sends
  (e.g. knowledge's existing `LlmNotConfiguredBody` codes are
  `llm-not-configured`/`ai-disabled`, but reembed sends
  `embedding-not-configured` — hence a new model, not a reuse). Mitigation:
  the plan's step 1 verifies every code against `app/kernel/errors.py` and the
  sending lines before any model is written; declaration tests validate real
  responses against the declared schemas.
- Forgetting the framework-422 mirror in a custom-422 union silently undeclares
  malformed-request bodies. Mitigation: enumerated per route in the plan.
- Hand-editing generated files or forgetting regeneration — caught by
  `just check-generated` in CI and in the plan's per-task gate.
- Behaviour drift sneaking in as a "declaration" edit — prevented by the
  unchanged wire-pin tests; any pin change is a review finding.

## Open points (explicit)

1. Merge-404 sending line/shape: test-pinned (`test_entity_crud.py:568-569,575`)
   but the exact `raise` line was not in the verification extract. Plan T2 step 1
   locates it and confirms sentence vs coded before declaring (expected:
   `KnowledgeErrorRead` sentence).
2. Chat GET sessions 404: verify `SessionNotFoundDetail` (chat/schemas.py:46-58)
   code literal against the sent `not-found` code. If it mismatches, one extra
   small model in chat (conditional 5th new model); if it matches, reuse.
3. Missing literal-500 declarations on DELETE /api/knowledge/relations/{id} and
   GET /api/knowledge/entities/{id}/relations: T2 mirrors the sibling 500
   declaration (DELETE entity route, knowledge router 614-618) if one exists as a
   named body; if siblings declare 500 without a body model, record that and
   leave both routes' 500s as-is rather than inventing a shape.
4. Exact existing E2E spec file paths per capability: T1 step 1 records them
   from the repo e2e layout; T4 runs them.
5. Reembed not-configured payload: confirm code literals from
   `NotConfiguredError.payload()` (`app/kernel/errors.py:77-81`) against the new
   model's `Literal` before writing it.