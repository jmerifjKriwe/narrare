# Product Capability Catalog Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Two existing product functions — restoring a saved scene version and the consistency check — are described once by their owner, and their real screens run from that description; the dock offers the check only when a current check says it can run; every other registered model task and prompt key is listed as not yet described.

**Architecture:** A capability declares an operation in `app/capabilities/<id>/operations.py` beside its code. `just generate` derives a typed TypeScript view and a Python registry, compares the declarations with the registered task and prompt keys and the help topics, and stops on a dangling link. The versions panel reads its operation's texts. The knowledge dock reads its operation's texts and asks, before the click, whether the check can run for the open novel — one new read-only route that uses the existing model resolution and the user-scoped novel repository. The existing handlers stay the authority at execution and are pinned, not replaced.

**Tech Stack:** Python 3.14 · FastAPI · Pydantic · the existing generator `scripts/generate_capabilities.py` · TypeScript, openapi-fetch, Vitest · the existing i18n catalogs.

**Spec:** [Narrare v3](../specs/2026-12-22-narrare-v3-architecture-design.md), §B with its governance approval, compatibility and evidence paragraphs · [adoption plan](2026-12-22-narrare-v3-adoption.md), item 1 · [standing constraints](../../_shared/CONSTRAINTS.md) · the Owner's decision U2 of 2026-12-23 (C13).

## Global Constraints

- Baseline `1bfa34e43` (this branch equals `narrare/main` after `git fetch narrare` on 2026-12-23). Python 3.14, FastAPI, Pydantic, the existing generator.
- "Catalog metadata never contains credentials, executable code or manuscript text."
- "No hand-maintained master list."
- "Preserve `capability.yaml` for folder facts."
- "Bind executable functions at the API boundary."
- "Retire IDs explicitly. Old links must never invoke a different meaning."
- "Never infer one-to-one mappings from equal strings."
- "No new required manifest field, check script, global store or standing rule is proposed."
- "Existing non-AI commands work offline with AI disabled."
- "Registration never exposes an operation externally by itself."
- Every catalog "is sorted, carries the same keys" and "A missing key is a build error"; the languages come from `i18n/registry/locales.json` (constraints rule 5).
- "The only permitted fakes are the two providers at their boundaries — LLM and embeddings — of kind `fake`, chosen by configuration under the development switch `NARRE_ALLOW_FAKE=1`, never a test branch, never a default." (constraints rule 2)
- English in code, tests and developer documentation.
- No owner handler, no owner check, no prompt, no task key and no setting changes. A task that finds it must change one stops and reports to the coordinator.
- No second model resolution: the availability route uses `resolve_provider` (`app/kernel/llm/resolution.py:196`), the function the handlers and Settings already use.
- No existing text changes. Both pilots keep today's label and confirmation texts. U2 adds exactly two new dock texts, in every catalog (C13).
- U2's five rules (C13) hold in every dock test and every E2E leg that touches the check.

## Review Focus

1. A handler function is renamed, so its OpenAPI operation ID changes while the product action stays the same: the web build stops (the binding is checked against the generated client) and the binding test names the operation and the stale ID (Tasks 1, 2).
2. AI is switched off, or the provider is removed, after the dock listed the check as ready: the answer on screen is stale until it refetches, and the real enqueue is still refused by the handler — no job, no audit row (Task 3; Task 4 repeats the two refusal cases after a real `ready` answer through the route).
3. A novel that is unknown, deleted or someone else's: the route answers the same `forbidden` for all three before any model is read; the enqueue route answers 404 with a serving model and 409 with AI off, as its contract documents, and no job is written (Tasks 3, 4).
4. A task or prompt key is renamed, or a link in a declaration is damaged: generation stops, a damaged binding stops the build, and the inventory test names the key (Tasks 1, 5).
5. One locale lacks a text: generation stops, naming key and locale. The TypeScript compiler alone would not notice — it checks the English catalog only; the parity of the other languages is the generator's check (Task 1).

---

## Scope

**In scope — two vertical pilots.** Each is one declaration, its generated row, the real screen that reads it, the proof that the screen follows the declaration, and the proof that execution still refuses what it must refuse.

- **Restore** — `writing.restore-scene-version`, offline, read by the versions panel.
- **Consistency check** — `knowledge.check-consistency`, model-backed, read by the knowledge dock, which asks before the click whether it can run.

**Shared by both.** The contract, the generator stage, the two generated views, the inventory comparison, the binding tests.

**Not in this delivery.**

- Descriptions for the other registered keys. They are listed under "Honest inventory" with the facts a later declaration must respect.
- `missing_prerequisite` and forbidden checks for scenes, versions, proposals or sessions: no consumer of this delivery can reach such a target.
- The command palette (2.9), help doors and dialog search (2.10), Narratrix reading descriptions, specialist tools, runtime profiles, external offers, MCP.
- A committed inventory report. The comparison is printed by the generator in separate groups and pinned by a test.

## Baseline facts (checked on this branch)

| Fact | Evidence |
|---|---|
| The versions panel labels the restore door and its confirm button `writing.versions.restore` ("Restore"), the door's `aria-label` included, and explains the clean case with `writing.versions.restoreBody`. | `app/capabilities/writing/web/VersionHistory.tsx:303,370-383` |
| The dock's check control is disabled only while busy; a refusal after the click shows through existing faces: setup family, lane busy, failed, poll failed. | `app/capabilities/knowledge/web/KnowledgeDock.tsx:526-538,816-841` |
| The setup notice shows `CODE_KEY[code]` and a link only when `aiSetupPath(code)` is not null; a path exists for `ai-disabled`, `llm-not-configured` and `embedding-not-configured`, not for `key-unavailable`. The three sentences exist: `errors.aiDisabled`, `errors.llmNotConfigured`, `errors.keyUnavailable`. | `KnowledgeDock.tsx:380-395`, `web/lib/api/errors.ts:92-139` |
| Queries do not retry and are fresh for thirty seconds; the AI switch invalidates `settings`, `settings-driver` and `settings-tasks`. | `web/lib/queryCore.ts:17-22`, `app/capabilities/settings/web/aiRulesQuery.ts:233-245` |
| `knowledge.dock.check` is read by the dock, three E2E files and its unit test (18 places). | `test_evidence_e2e.py:107`, `test_knowledge_flow_e2e.py:186`, `test_series_canon_e2e.py:254`, `KnowledgeDock.test.tsx` |
| The unconfigured E2E leg expects exactly one alert in the dock after an extraction click. | `app/capabilities/knowledge/e2e/test_unconfigured_e2e.py:95-102` |
| The enqueue refuses without a model first, then names an absent or unowned novel. | `app/capabilities/knowledge/enqueues.py:137-138`, documented at `consistency_routes.py:47-53` |
| Chapters over a fixed limit of 20 000 characters are skipped and listed, not read; no model context is measured. | `app/capabilities/knowledge/prompts.py:60`, `prose.py:100-106` |
| Resolution raises `KeyUnavailableError` when a provider's key cannot be produced. | `app/kernel/llm/resolution.py:210-212` |
| A novel's owner is a kernel fact any layer can read through a user-scoped repository. | `app/kernel/contracts/novel.py:114-122` |
| The generated client keys its `operations` interface by operation ID. | `web/lib/api/schema.d.ts:8388` |
| Every model call leaves an `LlmCall` row with its user and novel; the fake provider counts nothing. | `app/kernel/llm/models.py:221`, `app/kernel/llm/fake.py` |
| The app refuses to start when capability folders and the generated register disagree; no inactive capability exists today. | `app/api/main.py:206-235` |
| `just check` runs lint, typecheck and token checks, no tests; a standalone `just typecheck` is slot-gated. | `justfile:61,107-109` |
| PR #1519 is open (head `f90ac5dde`) and adds 38 lines to each of the three writing catalogs. | GitHub, read on 2026-12-23 |
| The dock's design reference is the `knowledge-ai-dock` draft family and the gap ledger; its AI-dock faces were last superseded on 2026-12-11. | `docs/design/stitch/README.md:46-52` |

## Decisions

**Contract.**

- **C1 — only fields with a reader.** `Operation` has `id`, `binding`, `effects`, `version`, `task`, `prompts`, `check_target`, `help` and `limits`; the availability route reads `check_target`. Input and result schemas, scope, prerequisites, command and settings-page links have no reader and are not fields.
- **C2 — one maintained direction per relation; the reverse is derived.**

  | Relation | Maintained in | Reverse derived by |
  |---|---|---|
  | operation → route | the declaration's `binding` | the binding test's index |
  | operation → model task | the declaration's `task` | the inventory comparison and test |
  | operation → prompt keys | the declaration's `prompts` | the inventory comparison |
  | operation → help topic | the declaration's `help` | the inventory comparison |
  | operation → texts | derived keys `<id>.title`, `<id>.purpose`, `<id>.limits` | none |
  | command → operation | none yet: 2.9 owns it when it adds a command that acts | the generator, from 2.9's real contract |

- **C3 — the binding is an OpenAPI operation ID**, a static check and nothing more in this delivery: the compiler checks it against the generated client (`binding: keyof operations`), which protects the shipped bundle, and a test checks it against the mounted app and adds the owner module and the pinned contract facts. Neither screen reads it at run time.
- **C4 — the ID grammar is two segments**, `^[a-z][a-z0-9]*\.[a-z0-9]+(-[a-z0-9]+)*$`, matched with `re.fullmatch`; the first segment must equal the declaring capability, which the generator checks against the owner it recorded. Task and prompt links follow the same grammar. Nothing restricts IDs across the command and operation spaces.
- **C5 — a contract version per operation.** The binding test pins each pilot's path parameters, whether a body is required, its schema name, the success status and schema, and for a model operation its task and check target. A change there fails the test and asks for a version bump in review.
- **C6 — the handler's order stays.** The enqueue resolves the provider before it looks at the novel. That is the owner's documented contract; changing it is the knowledge owner's decision. It leaks nothing about a target: with AI off, own and foreign novels both answer 409, and the 409 states only the caller's own switch.

**Labels and accessibility.**

- **C11 — U1, unchanged labels.** The restore door's visible text, its accessible name and the confirm button's text read `titleKey` with today's text "Restore"; the clean-case confirmation reads `purposeKey` with today's text. The title "Restore this version?", the dirty-case text and the buttons' behavior stay. Nothing a user sees changes.
- **C12 — U3, accessible description.** The check control's accessible description is the operation's purpose and its limits, in the attribute the implementer chooses. Nothing is painted on the card for it.

**Inventory — no committed report.**

- **C10 — the comparison is printed and pinned, not committed.** `operation_gaps(...)` sorts each registry key, help topic and operation into exactly one of four groups: described, not yet described, help topic without an operation, operation without a help topic. After writing the views, the generator prints the four groups under four headings. The inventory test pins the second group and asserts the exceptions list is empty. No file is added, `GENERATED_PATHS` is unchanged, and nothing has to be kept current by hand. This is inside the v3 approval for generated views and needs no new rule.

**U2 — the Owner's decision of 2026-12-23, binding.**

- **C13 — five rules, and what each one means in the dock.**

  | Rule | In the dock |
  |---|---|
  | The check is checked before the click | the control is enabled only while the latest answer is `ready` |
  | Missing setup is explained understandably | every `unavailable` reason shows its existing sentence, and the existing link where one exists (`ai-disabled`, `llm-not-configured`); a lost key shows its sentence and no link, because no existing page helps it |
  | When the request fails the start stays locked, and a reachable action checks again without starting an analysis | the control stays disabled, one sentence says the check cannot be evaluated yet, and a `Check again` control re-runs only the availability request — it never enqueues |
  | Only a current positive check releases the start | `ready` releases only while it is the latest completed answer for the open novel, with no refetch pending and no failed request since; the answer is asked again on mount, on a novel change, after the AI switch, after a refused enqueue and on window focus |
  | The start is validated again on the server | the enqueue and the job keep their checks unchanged (C6); Task 3 pins them |

- **C14 — the retry control is a new reachable element.** Its look follows the design authority: before Task 4 is dispatched, the dock's Stitch reference and gap ledger are checked for a retry affordance on this card; if there is none, the screen is regenerated with the locked state and the `Check again` control (a correction is a regeneration, never a patch), and the ledger gets its row. The Owner's decision settles the behavior; the reference settles the appearance.

**The availability route (Lane A: a new API endpoint).**

- **C7 — one read-only route**, `GET /api/operations/{operation_id}/availability?novel_id=…`, answering `{operation_id, state, reason}`. `state` is `ready`, `unavailable` or `forbidden`; `reason` carries an existing `ErrorCode` value, so the dock maps nothing: `ready` and `forbidden` go with `null`, `unavailable` with `ai-disabled`, `llm-not-configured` or `key-unavailable`; the response model refuses every other pairing. 404 for an unknown ID, a retired ID, an operation that offers no check, and an operation whose bound route is not mounted — one answer for all four. 422 for a malformed or missing `novel_id`; a missing target is never a state. No key, destination, model name or internal message leaves the route.
- **C8 — who offers a check, and in what order it is answered.** An operation offers the availability check if and only if it declares `check_target`; the generator refuses `check_target` without `task` and `task` without `check_target`, so a model operation cannot be declared without a checkable target. In this delivery only the consistency check qualifies; the restore answers 404 like an unknown ID. Order: registry lookup; mounted binding; ownership of the target through `NovelRepository(session, user_id).get(...)` — absent, deleted and foreign are one answer, `forbidden`, given before any model is read; then one call to `resolve_provider` — the AI-off sentinel is `unavailable/ai-disabled`, `None` is `unavailable/llm-not-configured`, `KeyUnavailableError` is `unavailable/key-unavailable`. `ready` is reached only through a resolved provider.
- **C9 — listing advises, handlers decide.** The route reads and authorizes nothing. The enqueue keeps its own checks; Task 3 proves they still refuse; Task 4 repeats the proof after a real `ready` answer.
- **C15 — the mounted-binding lookup is production code.** `bound_route(app, binding)` lives in `app/api/operations.py` and serves the route; the tests use it or check the binding independently. No production code imports a test module.

## Pilot 1 — Restore (offline)

| | |
|---|---|
| Declaration | `app/capabilities/writing/operations.py`: `id="writing.restore-scene-version"`, `binding="restore_scene_version_api_writing_scenes__scene_id__versions__version_id__restore_post"`, `effects=(Effect.WRITE,)`, `help="writing.workspace"`; no model task, no check target |
| Texts | `writing.restore-scene-version.title` "Restore" · `.purpose` "This version will replace the current scene text. You can recover the previous text from history." — today's texts |
| Productive caller | `VersionHistory.tsx`: the restore door of a version row, the confirm button, the clean-case confirmation |
| Generated contract it reads | `titleKey`, `purposeKey` |
| Static check | `binding`: compiler and binding test |
| Known at display | `scene_id` (the open scene) and, per row, a `version_id` the owner's scoped list returned |
| Checked at execution | the handler: the scene for this user, the version for this scene, `expected_version` — `app/capabilities/writing/scenes.py:377-414`; pinned by `test_versions.py:135,339` and Task 3's cross-scene case |
| No availability request | the panel is rendered only inside an owned scene; the route answers 404 for this operation |

## Pilot 2 — Consistency check (model-backed)

| | |
|---|---|
| Declaration | `app/capabilities/knowledge/operations.py`: `id="knowledge.check-consistency"`, `binding="start_consistency_api_knowledge_consistency__novel_id__post"`, `effects=(Effect.READ, Effect.SPEND, Effect.TRANSMIT)`, `task=CONSISTENCY_KEY`, `prompts=(CONSISTENCY_KEY,)`, `check_target="novel_id"`, `help="knowledge.knowledge-dock"`, `limits=True` |
| Texts | `knowledge.check-consistency.title` "Run consistency check" (today's label) · `.purpose` "Compares the accepted knowledge of this novel with its manuscript and reports contradictions as findings for review." · `.limits` "Chapters exceeding the analysis limit are skipped and listed in the run history." |
| Productive caller | `KnowledgeDock.tsx`, the check control of the open novel's dock |
| Generated contract it reads | `titleKey`, `purposeKey`, `limitsKey`; the registry row behind the route: `task`, `check_target` |
| Known at display | `novel_id` (the open novel) |
| Checked at execution | the enqueue: a serving model, then an owned novel — `enqueues.py:137-138`; the job resolves the provider again for the owner — `consistency.py:245`; pinned by `test_consistency.py:337,1132,1175` and `test_knowledge.py:858` |

**Key loss speaks its own sentence (Task 3).** A refused enqueue with `key-unavailable` shows `errors.keyUnavailable` and no link. No new text is written for it.

**The check control's states (Task 4).**

| Situation | Control | What the author sees |
|---|---|---|
| First answer pending, or a refetch pending | disabled | nothing |
| `ready` | enabled, unless `checkBusy` | nothing |
| `unavailable` with `ai-disabled` or `llm-not-configured` | disabled | today's setup sentence and link, as a persistent block associated to the control |
| `unavailable` with `key-unavailable` | disabled | `errors.keyUnavailable`, no link |
| `forbidden` | not rendered, with its hints; the findings view stays | nothing |
| The request failed, or a refetch failed after an older answer | disabled, and an older `ready` no longer releases | `knowledge.dock.checkUnevaluated` "The check cannot be evaluated right now." and `knowledge.dock.checkAgain` "Check again" — the only new texts |
| `checkBusy`, lane busy, poll failed | as today | as today; no second hint beside them |

Refresh: on mount and on a novel change; after the AI switch (the operations query key joins the three keys `aiRulesQuery.ts:242` invalidates); after a refused enqueue, so the control's state catches up with the refusal — the refused enqueue's face shows until the fresh answer replaces it, never both; on window focus. A late answer for the previous novel does not change the control. Focus does not move on a ready or unavailable change; a change to forbidden moves it to the section heading; `Check again` is the next tab stop. The persistent block is not an alert, so the unconfigured extraction leg keeps its single alert.

**U2 in the proofs.**

| Rule | Unit test (Task 4) | E2E leg (Task 4) | Server side |
|---|---|---|---|
| Check before the click | `enables the check only while the answer is ready` | `test_the_check_control_runs_only_after_a_ready_answer` | route tests; binding test |
| Missing setup explained | `an unavailable check keeps its control, disabled, and shows the existing setup sentence with its link`; `an unavailable check whose key is lost shows that sentence without a link` | `test_the_check_control_is_disabled_with_the_setup_sentence_when_ai_is_switched_off`; `test_the_check_control_is_disabled_with_the_setup_notice_on_a_bare_instance` | `test_ai_switched_off_answers_unavailable_ai_disabled`, `test_no_serving_tier_answers_unavailable_llm_not_configured`, `test_a_key_that_cannot_be_produced_answers_unavailable_key_unavailable` |
| Request failure locks the start; the action checks again only | `a failed first answer disables the check, says so and offers the retry`; `the retry asks again and never enqueues` | `test_a_failed_check_request_keeps_the_start_locked_and_check_again_only_asks` | — |
| Only a current positive check releases | `a failed refetch does not keep an older ready answer enabled`; `a pending refetch locks the control until the answer arrives`; `the answer is asked again after the ai switch and after a refused enqueue`; `a late answer for the previous novel does not change the control` | `test_a_ready_answer_does_not_outlive_a_switched_off_ai` | — |
| Server-side validation at start | — | — | Task 3: the two refusal tests and the two foreign-novel cases; Task 4 repeats the two refusal tests after a real `ready` answer through the route |

## Honest inventory — not described in this delivery

The machine comparison covers registered task keys, registered prompt keys and help topics. It cannot see an action that has no registry entry of its own. The following actions are therefore researched notes in this plan, not comparison output, and no list of them is added anywhere:

| Registered key or known action | Why it is not declared yet |
|---|---|
| task and prompt `writing.continuation`, task `writing.rewrite` | the route streams; the contract cannot yet tell a stream from a JSON answer |
| task and prompt `knowledge.extract-entities` | takes a request body with the chapter; no consumer is chosen |
| task `chat.ask` with the prompts `chat.ask`, `chat.free-chat`, `knowledge.entity-interview` — three actions share one task | sessions are the target; no session check exists in the contract |
| task `settings.test` (audit-only) | the probe tests the model the user clicked, not the cascade's answer |
| the embedding-profile probe and the prompt live-test (no registry key) | the probe has no model task; the live-test resolves whichever prompt is under test |

After Tasks 1 and 3 the inventory test pins exactly these ten registered keys as not yet described. None is an internal exception; `INTERNAL_ONLY_TASKS` stays empty.

## Reconciliation with Phase 2.9 and Phase 2.10

Both waves exist as plan and spec only, on their own branches, and neither is on `main`. Line references in both have drifted; the v3 compatibility paragraph applies to each.

| | Phase 2.9 commands | Phase 2.10 help |
|---|---|---|
| Where | branch `feat/phase2-29-command-and-search` @ `be540977e`; `docs/superpowers/specs/2026-12-12-command-and-search-design.md` and the plan of the same date | branch `feat/phase2-210-help-content` @ `af431dc12`; its design and plan dated 2026-12-12 |
| Implemented | nothing; the TopBar search chip is still disabled (`web/components/TopBar.tsx:374`) | nothing beyond what `main` ships: 29 English topics, no de/fr |
| Takes from the catalog | the ID grammar; when it adds a command that acts, the typed `OperationId` and the availability route | the `help` link on each operation and the generator's printed list of topics without an operation |
| Gives to the catalog | nothing yet: navigation stays a link and needs no operation | topic IDs, which the generator validates against |

A command module will point at an operation with the typed `OperationId`, and the compiler will check it. That is the single maintained direction; this delivery declares nothing on the operation's side.

## Parallel coordination

The reliability review is run by session `ses_d77cd5909ffeXWGaYPMHFDpXjh` from its plans in `~/.opencode/plan/2026-12-18-gesamtbericht-*.md`. Its lead confirmed on 2026-12-22, 21:43 UTC, that none of the areas below overlap with work that is running or pushed. The standing rule, recorded there: before touching C/05–07, C/16–18, D/14–15, D/25, E/26–27 or the model, prompt and task registries, align with that session.

| Work | Overlap | What this plan does |
|---|---|---|
| PR #1519, offline draft recovery (open) | the three writing catalogs, which Tasks 1 and 2 edit | compare or merge before Task 1; before the writing E2E runs, the integrated tree includes the draft recovery; its recovery logic is not touched |
| Gesamtbericht 30, registration | `app/api/main.py`; the owner set | one `include_router` line in `create_app()` (Task 4); the owner set comes from `facts()`; see below |
| Gesamtbericht 22, readiness route | `app/api/main.py`, the OpenAPI outputs, the app contract tests | before Task 4 compare all three; after a merge, both routes and the generated client files are checked together |
| Gesamtbericht 14, analysis scope | the same action and control: 14 adds a confirmation between the click and the enqueue | when merged, the order stays: the availability answer before the click, 14's confirmation after it, the handler's checks at the enqueue |
| Gesamtbericht 06, destinations | none | the route answers state and reason only; 06 may extend that answer from the same resolution |
| Gesamtbericht 07, 15, 18; 16, 17; 20, 26 | provider adapters, keys, knowledge analysis | never imported, never edited |
| Lint hardening | any file | a purely local type correction continues after the file comparison; a changed contract, registration or behavior is aligned first |

**Gesamtbericht 30, assessed on its actual plan.** It moves `fakes_allowed` out of `app/kernel/configuration.py`, makes router, job and hook collection follow the generated register, and refuses a duplicated job kind. None of it is a prerequisite here, and this plan adopts none of its code:

- The catalog takes its owner set from `facts()`, the registry's own source, never from a folder walk. An `operations.py` in a folder without `capability.yaml` stops generation.
- No inactive capability exists today: the app refuses to start on a mismatch. That is not enough once 30 distinguishes active from inactive modules: a mounted availability route reads its generated table whatever happened to the owner's screens. So the route answers 404 whenever the bound route is not in the mounted app — a missing binding can never be answered positively, whatever 30 decides. The generated TypeScript view follows the active set only once 30 defines one; that is the point to re-check with 30 at dispatch, not solved here.
- 30 keeps discovery, the configuration cycle and job collisions. The catalog adds no second assembly.
- Import orders are proved from fresh processes (Task 5), not inferred from one isolated import.

**Registry keys.** Task assignments and registered keys are compared by their full key wherever the file lives: `knowledge.entity-interview` is a chat prompt, `settings.test` an audit-only task.

## File structure

| File | Responsibility |
|---|---|
| `app/kernel/operations.py` | the contract: `Effect`, `Operation`, `RetiredOperation`, `OPERATION_ID` |
| `app/capabilities/writing/operations.py`, `app/capabilities/knowledge/operations.py` | the owners' declarations |
| `app/capabilities/<id>/web/i18n/<code>.json` | the operation texts; the dock's two new texts |
| `scripts/generate_capabilities.py` | load, validate, compare, print, emit |
| `app/generated/operations.py`, `web/lib/generated/operations.ts` | generated, committed, never edited |
| `web/lib/operations.ts` | `operationById` for both screens |
| `app/api/operations.py`, `app/api/operations_router.py` | the availability answer and its one route |
| `app/kernel/tests/test_operations.py`, `app/api/test_operation_{views,bindings,execution,availability,inventories}.py`, `web/lib/operations.test.ts` | the proofs |

---

### Task 1: Contract, generator, views and the restore declaration

**Before the first step:** compare the three writing catalogs with PR #1519 (open, head `f90ac5dde`); merge or reconcile, and record the outcome.

**Files:**
- Create: `app/kernel/operations.py`, `app/kernel/tests/test_operations.py`, `app/capabilities/writing/operations.py`, `app/api/test_operation_views.py`
- Modify: `scripts/generate_capabilities.py` (docstring at :10, functions beside `typescript_commands` :1651, the output map in `main()` :1831-1849), `app/capabilities/writing/web/i18n/{en,de,fr}.json`
- Generated by `just generate`: `app/generated/operations.py`, `web/lib/generated/operations.ts`

**Interfaces:**
- Produces (kernel): `Effect` (read, propose, write, transmit, spend); the frozen `Operation(id, binding, effects, version=1, task=None, prompts=(), check_target=None, help=None, limits=False)` and `RetiredOperation(id, replaced_by, reason)`; `OPERATION_ID`, the pattern of C4. `__post_init__` raises `ValueError` for an ID, task, prompt or check-target name outside its grammar, a version below 1, an empty or unsorted or repeated effect, and a retired ID equal to its replacement.
- Produces (generator):
  - `load_operations(root: Path, facts: tuple[Facts, ...]) -> dict[str, OperationsModule]`, owner ID to `OperationsModule(operations, retired)`. Each file is loaded on its own with `importlib.util.spec_from_file_location`, so a temp repository loads the same way. It stops with `SystemExit` naming the file when the module lacks `OPERATIONS`, fails to import, or sits in a folder that `facts` does not list.
  - `task_inventory() -> tuple[str, ...]`, `prompt_inventory() -> dict[str, str]` (prompt key to its task), both importing the registries inside the function; `INTERNAL_ONLY_TASKS: dict[str, str] = {}`.
  - `validate_operations(declared, *, tasks, prompt_tasks, help_ids, catalog_keys) -> list[str]`: an ID whose first segment is not the recorded owner, a duplicate ID naming both owners, a task outside the inventory, a prompt outside the registry, a linked prompt whose task differs from the operation's task, `check_target` without `task` or the reverse, a dangling help link, a derived text key missing from a locale (naming key and locale), a retired ID declared again, a retired ID with an unknown replacement. `main()` stops when the list is not empty.
  - `operation_gaps(declared, tasks, prompts, help_ids) -> OperationGaps(described, undescribed, help_without_operation, operations_without_help)`, and the four headings `main()` prints after writing the views.
  - `python_operations(declared) -> str`, `typescript_operations(declared) -> str`. Rows are ordered by owner, then name.
- Produces (views): the Python registry `OPERATIONS` of `OperationView` with `str`, `int` and `tuple[str, ...]` fields — `id`, `owner`, `binding`, `effects`, `version`, `task`, `check_target`, `prompts`, `help`, `title_key`, `purpose_key`, `limits_key` — and `RETIRED`. The TypeScript view exports `type OperationId`, `interface Operation`, `operations` and `retiredOperations` as `const` satisfying a readonly array, `binding: keyof operations` from `../api/schema`, text keys `keyof typeof catalogs.en` the way `settingsPages.ts` does, absent links `null` and never optional.

- [ ] **Step 1: Write the failing contract tests, then the contract**

`test_an_id_with_a_wrong_separator_is_refused` (parametrized: `knowledge..check-consistency`, `knowledge.check_consistency`, `knowledge.check-consistency.extra`, `Knowledge.check-consistency`), `test_a_task_or_prompt_key_outside_the_grammar_is_refused`, `test_effects_must_be_sorted_unique_and_nonempty`, `test_a_check_target_requires_a_task_and_the_reverse`, `test_a_retired_id_may_not_equal_its_replacement`, `test_the_module_imports_nothing_from_configuration_or_llm`.
Run `just test-file app/kernel/tests/test_operations.py`: FAIL at collection (`ModuleNotFoundError: app.kernel.operations`). Implement; the same command passes.

- [ ] **Step 2: Write the failing view tests in `app/api/test_operation_views.py`** — temp-repository layout of `app/api/test_capability_views.py:625-698`, one capability, a catalog with the derived keys, an `operations.py` with one fixture operation

`test_committed_views_match_the_declarations` (compares both committed views with the builders' output, in the style of `:59`), `test_an_id_whose_prefix_is_not_the_owner_stops_generation`, `test_a_dangling_help_link_stops_generation`, `test_a_task_outside_the_registry_stops_generation`, `test_a_prompt_whose_task_differs_stops_generation`, `test_a_check_target_without_a_task_stops_generation`, `test_a_missing_translation_is_named_with_key_and_locale` (the fixture has a de catalog lacking the key), `test_two_owners_of_one_id_stop_generation_naming_both`, `test_a_retired_id_cannot_be_redeclared`, `test_an_operations_module_outside_the_registry_stops_the_scan`, `test_the_views_carry_data_only` (executes the emitted Python: every `OperationView` annotation is `str`, `int`, `tuple[str, ...]` or `str | None`; neither view contains `api_key` or `sk-`), `test_the_printed_inventory_puts_each_key_in_one_group`, `test_an_unreferenced_registry_key_is_listed_not_excused`, `test_internal_only_exceptions_are_explicit` (each has a non-empty reason and is a known task key).
Run `just test-file app/api/test_operation_views.py`: FAIL, `AttributeError` for the missing builder functions.

- [ ] **Step 3: Implement the generator stage; the same command passes for every test but the comparison**

Expected after this step: every test passes except `test_committed_views_match_the_declarations`, which fails because the two views do not exist yet — it compares files, and they are first written in Step 5.

- [ ] **Step 4: Declare the restore operation and add its two keys to each of the three writing catalogs**

`writing.restore-scene-version.title` "Restore" and `.purpose` with today's texts, German and French included, each at its sorted position.

- [ ] **Step 5: Generate, then run the tests**

Run: `just generate && just test-file app/kernel/tests/test_operations.py && just test-file app/api/test_operation_views.py && just test-file app/api/test_capability_views.py`
Expected: PASS. Both views hold one row; the printed comparison lists all six task keys (`settings.test` included, the audit-only one) and all six prompt keys as not yet described. A second `just generate` changes nothing.

- [ ] **Step 6: Commit**

`git add app/kernel/operations.py app/kernel/tests/test_operations.py scripts/generate_capabilities.py app/api/test_operation_views.py app/capabilities/writing/operations.py app/capabilities/writing/web/i18n app/generated/operations.py web/lib/generated/operations.ts && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "chore(catalog): describe the scene restore once and generate its views"`

### Task 2: The versions panel runs from the description

**Files:**
- Create: `web/lib/operations.ts`, `web/lib/operations.test.ts`, `app/api/test_operation_bindings.py`
- Modify: `app/capabilities/writing/web/VersionHistory.tsx`, `VersionHistory.test.tsx`, `WorkspacePage.test.tsx`, `app/capabilities/writing/e2e/test_versions_e2e.py` (key references and one leg), `app/capabilities/writing/web/i18n/{en,de,fr}.json`

**Interfaces:**
- Consumes: Task 1's row and views.
- Produces: `operationById(id: OperationId): Operation` in `web/lib/operations.ts`, reached as `@shell/lib/operations`; a total lookup for a typed ID that throws for any other string.

- [ ] **Step 1: Write the failing unit tests**

In `VersionHistory.test.tsx`: `labels the restore door, its accessible name and the confirm button from the operation description`, `explains the clean-case confirmation from the operation description`, `a changed catalog text reaches the door` (the title key's value is overridden; the door shows it), `a changed text reference reaches the door` (`@shell/lib/operations` is mocked to a row with another valid `titleKey`; the door shows that key's text), `the dirty-case confirmation and the conflict notice are unchanged`. In `web/lib/operations.test.ts`: `lists each id once, ordered by owner then name`, `resolves every text key in every locale` (walks `locales`, never a written list of languages), `maps every binding to one path of the committed OpenAPI document`, `links only generated help topics`, `gives absent links null, never an optional property`.
Run `pnpm --dir web vitest run lib/operations.test.ts app/capabilities/writing/web/VersionHistory.test.tsx`: FAIL — the helper module is missing.

- [ ] **Step 2: Write the binding tests in `app/api/test_operation_bindings.py`**

One `create_app()` per module. `_route(binding)` finds the method and path in `app.openapi()["paths"]` and returns the matching `APIRoute`. It is a helper of this test module only; no production code imports it. Task 4 moves the lookup into `app/api/operations.py` as `bound_route`, and this module switches to that function.

`test_the_registry_is_not_empty` (its message names `just generate`), `test_every_operation_binds_a_route_of_its_owner` (or the message names the operation, the stale ID and the candidates sharing its prefix; `route.endpoint.__module__` starts with `app.capabilities.<owner>.`), `test_the_pilot_contract_is_pinned`: a table `{operation_id: (path parameters, body required, body schema, success status, success schema, task, check target)}` reads restore as `(("scene_id", "version_id"), True, "SceneRestore", 200, "SceneRead", None, None)`, compared with the openapi document and the registry — the correct row is green at once; `test_a_damaged_pinned_contract_is_reported` passes a wrong table entry to the comparison and names the mismatch. Run `just test-file app/api/test_operation_bindings.py`: PASS.

- [ ] **Step 3: Implement**

`web/lib/operations.ts`; `VersionHistory.tsx` reads `titleKey` for the door's text, its `aria-label` and the confirm button, and `purposeKey` for the clean-case confirmation (C11). Remove `writing.versions.restore` and `writing.versions.restoreBody` from the three catalogs; switch the key references in the two unit-test files and the E2E file to `writing.restore-scene-version.title`. The texts are identical.

- [ ] **Step 4: Run the unit tests and the typecheck, then add the E2E leg**

Run: `pnpm --dir web vitest run lib/operations.test.ts app/capabilities/writing/web/VersionHistory.test.tsx app/capabilities/writing/web/WorkspacePage.test.tsx && just test-file app/api/test_operation_bindings.py`, then `heavy-slot run "catalog typecheck" -- just typecheck`. Expected: green.
In `app/capabilities/writing/e2e/test_versions_e2e.py`: `test_restore_runs_with_ai_switched_off_and_survives_a_reload` — switch AI off with `PATCH /api/settings` `{"ai_disabled": true}` through the helper's client, open the version list, assert the door's accessible name is `t("writing.restore-scene-version.title")` and the clean-case confirmation shows `t("writing.restore-scene-version.purpose")`, restore, reload, assert the text; assert the version list clears the axe floor.
Run: `heavy-slot run "E2E writing" -- just test-e2e writing`. Expected: green, output read; exit 75 from the slot means blocked — report it, never run the command directly.

- [ ] **Step 5: Negative proof — record the outputs, then return**

Start from a clean tree (`git status --short` empty except the task's files). Comment out the restore row, run `just generate`, then:
`heavy-slot run "catalog typecheck" -- just typecheck` — Expected: errors that name the operation or its two screens; which file reports them is not part of the criterion.
`just test-file app/api/test_operation_bindings.py` — Expected: FAIL naming the missing operation.
Return: `git checkout -- app/capabilities/writing/operations.py && just generate`, then `git status --short` shows the tree as before and Step 4's commands are green again.

- [ ] **Step 6: Commit**

`git add web/lib/operations.ts web/lib/operations.test.ts app/api/test_operation_bindings.py app/capabilities/writing/web/VersionHistory.tsx app/capabilities/writing/web/VersionHistory.test.tsx app/capabilities/writing/web/WorkspacePage.test.tsx app/capabilities/writing/web/i18n app/capabilities/writing/e2e/test_versions_e2e.py app/generated/operations.py web/lib/generated/operations.ts && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "refactor(writing): read the restore texts from its operation description"`

### Task 3: The consistency declaration, the dock's texts, the execution proofs

**Files:**
- Create: `app/capabilities/knowledge/operations.py`, `app/api/test_operation_execution.py`
- Modify: `app/capabilities/knowledge/web/KnowledgeDock.tsx`, `KnowledgeDock.test.tsx`, `app/capabilities/knowledge/web/i18n/{en,de,fr}.json`, the three E2E files of the baseline table, `app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py` (one leg added), `app/api/test_operation_bindings.py` (one table row)

- [ ] **Step 1: Declare the operation and add its three keys to each of the three knowledge catalogs**

With the texts under Pilot 2, `check_target="novel_id"` included. Add the row to the pinned-contract table: `(("novel_id",), False, None, 202, "ConsistencyAccepted", "knowledge.check-consistency", "novel_id")`, and `test_the_declared_check_target_is_a_path_parameter_of_the_bound_route` for every row that declares one. Run `just generate && just test-file app/api/test_operation_bindings.py`: PASS.

- [ ] **Step 2: Write the failing unit tests, then implement**

In `KnowledgeDock.test.tsx`: `labels the check control from the operation description`, `a changed text reference reaches the check control`, `describes the check by its purpose and limits`, `a refused check whose key is lost names the key and offers no link`. The existing busy, polling, lane and failure cases keep running with the new label source.
Run `pnpm --dir web vitest run app/capabilities/knowledge/web/KnowledgeDock.test.tsx`: FAIL. Implement: the control reads `titleKey`; its accessible description is purpose and limits (C12); `key-unavailable` after a refused enqueue shows `errors.keyUnavailable` without a link; remove `knowledge.dock.check` and switch the 21 references in the three E2E files and the unit test to `knowledge.check-consistency.title`. Run the same command: green.

- [ ] **Step 3: Write the execution tests in `app/api/test_operation_execution.py`** — real routes; evidence by rows, since the fake provider counts nothing

`test_a_check_is_refused_when_the_model_disappears_first` (the real enqueue answers 409 `llm-not-configured`; no job row and no `LlmCall` row for the user since the test began), `test_a_check_is_refused_when_ai_is_switched_off_first` (409 `ai-disabled`; same two assertions), `test_a_foreign_novel_answers_404_once_a_model_serves` (no job), `test_ai_switched_off_and_a_foreign_novel_answer_409_as_the_handler_documents` (no job, no `LlmCall` row), `test_a_restore_of_a_version_that_belongs_to_another_scene_is_refused` (404; the scene body and both version lists unchanged).
Run `just test-file app/api/test_operation_execution.py && just test-file app/api/test_operation_bindings.py && just test-file app/api/test_operation_views.py`: PASS.

- [ ] **Step 4: Add the E2E leg that holds before and after Task 4, and run the suite**

In `app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py`: `test_the_check_control_is_named_and_described_from_the_operation` — installed stack; the name is `t("knowledge.check-consistency.title")`; the computed accessible description is purpose and limits; the click starts a check (Playwright waits for the control to be enabled); the dock card clears the axe floor.
Run `pnpm --dir web vitest run app/capabilities/knowledge/web/KnowledgeDock.test.tsx app/capabilities/writing/web/VersionHistory.test.tsx && heavy-slot run "E2E knowledge" -- just test-e2e knowledge`. Expected: green, output read.

- [ ] **Step 5: Commit**

`git add app/capabilities/knowledge/operations.py app/capabilities/knowledge/web/KnowledgeDock.tsx app/capabilities/knowledge/web/KnowledgeDock.test.tsx app/capabilities/knowledge/web/i18n app/capabilities/knowledge/e2e app/api/test_operation_execution.py app/api/test_operation_bindings.py app/generated/operations.py web/lib/generated/operations.ts && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "refactor(knowledge): read the check texts from its operation description"`

### Task 4: The availability route and the pre-check (U2)

**Before the first step:** with Gesamtbericht 22, compare `app/api/main.py`, the OpenAPI outputs and `app/api/test_main.py`; with Gesamtbericht 30, the assembly; record the outcome. Then C14: check the dock's Stitch reference and gap ledger for a retry affordance; if there is none, regenerate the screen with the locked state and the `Check again` control and commit the reference and its ledger row first, as their own `chore(docs)` commit.

**Files:**
- Create: `app/api/operations.py`, `app/api/operations_router.py`, `app/api/test_operation_availability.py`, `app/capabilities/knowledge/e2e/test_operation_availability_e2e.py`
- Modify: `app/api/test_operation_bindings.py` (its lookup switches to `bound_route`), `app/api/test_operation_execution.py` (the two refusal tests of Task 3 gain the preceding `ready` answer), `app/api/main.py` (one `include_router` line in `create_app()` after `updates_router`), `app/capabilities/knowledge/web/knowledgeQuery.ts`, its `knowledgeQuery.test.ts`, `KnowledgeDock.tsx`, `KnowledgeDock.test.tsx`, `app/capabilities/knowledge/web/i18n/{en,de,fr}.json` (the two new keys), `app/capabilities/settings/web/aiRulesQuery.ts:242`

**Interfaces:**
- Consumes: the registry; `resolve_provider`, `AI_DISABLED`; `KeyUnavailableError` (`app/kernel/secrets.py`); `NovelRepository` (`app/kernel/contracts/novel.py:114`); `get_session`, `current_user_id` the way `app/kernel/jobs/router.py:25-26` uses them; the dock's `SetupNotice`, `CODE_KEY` and `aiSetupPath`.
- Produces: `app/api/operations.py` with `async def availability(session: AsyncSession, app: FastAPI, *, user_id: UUID, operation_id: str, target_id: UUID | None) -> Availability | None` answering C7 and C8, `Availability(state, reason)` built so that an inconsistent pairing cannot exist; `app/api/operations_router.py` with the route of C7, delegating immediately. `bound_route(app: FastAPI, binding: str) -> APIRoute | None` lives in `app/api/operations.py`: the one lookup of a mounted binding, by the operation ID in `app.openapi()` and its matching route; the route answers 404 when it returns `None`. No production code imports a test module. `useOperationAvailability(operationId: OperationId, novelId: string)` in `knowledgeQuery.ts` — `client.GET("/api/operations/{operation_id}/availability", { params: { path: { operation_id }, query: { novel_id } } })`, query key `["operations", operationId, "availability", novelId]`, refetched on mount and on focus, no previous-novel data kept, enabled only while the latest answer is `ready` and nothing is pending or failed since. `SetupNotice` gains a persistent variant: same text and link, a plain block with an `id` for `aria-describedby`, no `role="alert"`.

- [ ] **Step 1: Write the failing route tests** — real app, real test database, provider fakes only under the development switch

`test_a_serving_model_answers_ready`, `test_ai_switched_off_answers_unavailable_ai_disabled`, `test_no_serving_tier_answers_unavailable_llm_not_configured` (environment cleared as `app/kernel/tests/test_llm_resolution.py` does), `test_a_key_that_cannot_be_produced_answers_unavailable_key_unavailable` (set up as `app/capabilities/knowledge/tests/test_consistency.py:1175` does), `test_an_unknown_a_deleted_and_a_foreign_novel_answer_the_same_forbidden` (three setups, identical bodies), `test_a_forbidden_target_reads_no_model` (`resolve_provider` wrapped by a counter that stays at zero), `test_an_operation_without_a_check_answers_404` (the restore row), `test_an_unknown_a_retired_and_an_unmounted_operation_answer_404`, `test_a_missing_or_malformed_target_answers_422`, `test_an_inconsistent_pairing_cannot_be_built` (`ready` or `forbidden` with a reason, `unavailable` without one, each raises `ValidationError`), `test_the_answer_carries_only_id_state_and_reason`.
Run `just test-file app/api/test_operation_availability.py`: FAIL at collection. Then implement, add the two keys to the three catalogs, regenerate, run it with `app/api/test_operation_bindings.py` and `app/api/test_main.py`: PASS. A second `just generate` changes nothing.
Then the revalidation through the real pre-check: extend `test_a_check_is_refused_when_the_model_disappears_first` and `test_a_check_is_refused_when_ai_is_switched_off_first` in `app/api/test_operation_execution.py` so that each first asks the availability route and asserts `ready`, then changes the condition — the serving model's assignment is removed, or AI is switched off — then sends the real enqueue POST and asserts the refusal, no job row and no `LlmCall` row. Run `just test-file app/api/test_operation_execution.py`: PASS.

- [ ] **Step 2: Write the failing dock tests, then implement the state table**

The test setup answers `ready` by default, so the existing busy, polling, lane and failure cases run on an available check. The tests of the table under "U2 in the proofs", plus `a forbidden check and its hints are not rendered while the findings stay`, `focus stays on the control across a ready change, and the retry is the next tab stop`, `the persistent reason is associated to the control and is not an alert`. In `knowledgeQuery.test.ts`: `asks availability for the described operation and the open novel`, `keeps no data of the previous novel`.
Run `pnpm --dir web vitest run app/capabilities/knowledge/web/KnowledgeDock.test.tsx app/capabilities/knowledge/web/knowledgeQuery.test.ts`: FAIL, then green.

- [ ] **Step 3: Add the E2E legs and run everything**

In `app/capabilities/knowledge/e2e/test_operation_availability_e2e.py`, with the stack fixtures of `app/capabilities/knowledge/e2e/conftest.py:50,76`: `test_the_check_control_runs_only_after_a_ready_answer` (installed stack; disabled until the answer, then the click starts a check), `test_the_check_control_is_disabled_with_the_setup_sentence_when_ai_is_switched_off` (`PATCH /api/settings {"ai_disabled": true}` as `helpers.py:55` does; sentence visible and associated, no request reaches the enqueue route), `test_the_check_control_is_disabled_with_the_setup_notice_on_a_bare_instance` (bare stack), `test_a_failed_check_request_keeps_the_start_locked_and_check_again_only_asks` (the availability request is aborted through `page.route`; the control stays disabled, the sentence shows; the route is released, `Check again` is clicked, the control is enabled, and the job list is unchanged), `test_a_ready_answer_does_not_outlive_a_switched_off_ai` (enabled with AI on; AI switched off through the API; a window-focus event; the control is disabled with its sentence). Each leg asserts the dock card clears the axe floor. The unconfigured extraction leg runs unchanged as the proof that the persistent block is not an alert.
Run `pnpm --dir web vitest run app/capabilities/knowledge/web app/capabilities/settings/web app/capabilities/writing/web/VersionHistory.test.tsx lib/operations.test.ts && just test-file app/api/test_operation_bindings.py && just test-file app/api/test_operation_availability.py && just test-file app/api/test_operation_execution.py && just test-file app/api/test_operation_views.py`, then `heavy-slot run "E2E knowledge" -- just test-e2e knowledge` and `heavy-slot run "E2E settings" -- just test-e2e settings` — Task 4 edits `aiRulesQuery.ts`, so Settings is a touched capability. Expected: green, output read.

- [ ] **Step 4: Negative proof, then return**

From a clean tree, damage the declaration three times, each followed by `just generate` or the named check, and return each time with `git checkout -- <file> && just generate`: set `task="knowledge.extract-entities"` — generation stops, the linked prompt's task differs. Remove `check_target` — generation stops, a task without a check target. Change one character of the binding — `heavy-slot run "catalog typecheck" -- just typecheck` reports an error that names the operation, and the binding test fails naming the stale ID. After each return, Step 3's unit-test command is green.

- [ ] **Step 5: Commit**

`git add app/api/operations.py app/api/operations_router.py app/api/main.py app/api/test_operation_availability.py app/api/test_operation_bindings.py app/api/test_operation_execution.py app/capabilities/knowledge/web/knowledgeQuery.ts app/capabilities/knowledge/web/knowledgeQuery.test.ts app/capabilities/knowledge/web/KnowledgeDock.tsx app/capabilities/knowledge/web/KnowledgeDock.test.tsx app/capabilities/knowledge/web/i18n app/capabilities/knowledge/e2e/test_operation_availability_e2e.py app/capabilities/settings/web/aiRulesQuery.ts app/generated/operations.py web/lib/generated/operations.ts web/lib/api && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(knowledge): offer the consistency check only while a current check says it can run" -m "User-visible: the knowledge dock offers the consistency check only while a current check says a model can run it, explains why not, and lets the author check again"`

### Task 5: The inventory is honest, the import orders hold, the branch is proved

**Files:**
- Create: `app/api/test_operation_inventories.py`
- Modify: `app/api/test_operation_views.py` (one test)

- [ ] **Step 1: Write the inventory tests**

`test_the_undescribed_inventory_is_exactly_the_recorded_one` — tasks `writing.continuation`, `writing.rewrite`, `chat.ask`, `knowledge.extract-entities`, `settings.test`; prompts `chat.ask`, `chat.free-chat`, `knowledge.entity-interview`, `knowledge.extract-entities`, `writing.continuation`. `test_internal_only_exceptions_are_empty`. `test_each_registered_key_sits_in_exactly_one_group`.
Run `just test-file app/api/test_operation_inventories.py`: PASS once Tasks 1 and 3 have run; before Task 3 it fails naming the consistency keys.

- [ ] **Step 2: Write the import-order test in `app/api/test_operation_views.py`**

`test_the_generator_the_registries_and_the_app_import_in_either_order`: two fresh processes import `app.api.main` and the generator module, read `get_registry().keys()`, once in each order; both exit 0.
Run `just test-file app/api/test_operation_views.py`: PASS.

- [ ] **Step 3: Commit, then prove the branch with the tests named, not `just check`, which runs none**

`git add app/api/test_operation_inventories.py app/api/test_operation_views.py && git commit --trailer "Assisted-by: OpenCode (<model>)" -m "test(api): record which registered keys have no operation yet"`
Then, in this order: `heavy-slot run "catalog check" -- just check && just check-generated && just test-docs && git diff --check`; then `just test-file app/kernel/tests/test_operations.py && just test-file app/api/test_operation_views.py && just test-file app/api/test_operation_bindings.py && just test-file app/api/test_operation_availability.py && just test-file app/api/test_operation_execution.py && just test-file app/api/test_operation_inventories.py`; then `pnpm --dir web vitest run lib/operations.test.ts app/capabilities/writing/web/VersionHistory.test.tsx app/capabilities/knowledge/web/KnowledgeDock.test.tsx app/capabilities/knowledge/web/knowledgeQuery.test.ts app/capabilities/settings/web`; then `heavy-slot run "E2E writing" -- just test-e2e writing` and `heavy-slot run "E2E knowledge" -- just test-e2e knowledge` and `heavy-slot run "E2E settings" -- just test-e2e settings`.
Expected: exit 0 for each, output read; `just check-generated` reports a clean tree after generating. Read the generator's printed comparison: both pilots under described, the ten keys above under not yet described.

---

## Pull requests, Lane A routing and proof

| PR | Tasks | Title (plain language, not a commit subject) |
|---|---|---|
| 1 | 1–2 | Read the scene restore's texts from one description |
| 2 | 3–4 | Read the consistency check's texts from one description and offer it only while a current check says it can run |
| 3 | 5 | Record which registered actions have no description yet |

- **Lane A.** PR 2 adds an API endpoint, changes when the dock's control can be used and adds the `Check again` control. The behavior is decided (C13); the control's appearance follows the Stitch reference (C14) before Task 4 is dispatched, with its own E2E leg. PR 1 and Task 3 change no visible text and add nothing reachable, so they need no new Stitch screen. v3 §B, this plan and C13 are the design record.
- **E2E owed and named.** Each changed product path has its leg: `test_versions_e2e.py` (PR 1), the legs of Tasks 3 and 4 (PR 2). Each touched capability's suite runs green: writing and knowledge, and settings too, because Task 4 edits `aiRulesQuery.ts`.
- **Re-run on every extension.** A task that adds or changes a declaration runs both screens' unit tests, the binding tests and the API tests, not only its own.
- Commit types: `feat` with a real `User-visible:` line for Task 4, the commit that changes behavior; `refactor` for the two text-source moves, whose texts are identical; `chore` and `test` elsewhere. No `--no-verify`, no force push, nothing committed before the review is green, the `Assisted-by` trailer on every agent commit.
- Every step's gate counts only when its output was read. Exit 75 from `heavy-slot` means blocked: report it, never run the gated command directly.

## ID continuity and migration

No existing identifier changes: help topic IDs, command IDs, task keys, prompt keys, route operation IDs, dock IDs and error codes stay as they are. Three label keys move into the operations' keys with identical texts and are removed when nothing else reads them; U2 adds two dock keys. Nothing is persisted, so there is no data or schema migration. New IDs enter in one place, the owner's module. An ID leaves it in one place too: a `RetiredOperation` row keeps the old ID out of the executable registry and refuses its redeclaration. This delivery retires nothing; Task 1 proves the mechanism with fixtures.

## Where the second review's findings are answered

| Finding | Answer | Where |
|---|---|---|
| R1 — ready for an unchecked restore | a check is offered if and only if `check_target` is declared; restore has none and answers 404; restore is proved through its own screen and handler | C8, Tasks 3, 4 |
| R2 — the dock could stay unusable | the state table with retry, refresh after the AI switch and after a refused enqueue, previous-novel answers, focus, and the existing busy faces kept — binding since the Owner's decision | C13, C14, Pilot 2, Task 4 |
| R3 — key and setup notice | reasons are existing error codes; the existing sentences and paths are reused; key loss shows `errors.keyUnavailable` and no link; no new text for it | C7, C13, Tasks 3, 4 |
| R4 — existing knowledge tests | all 21 references listed and switched; the test setup answers `ready` so the existing cases run on an available check; the persistent block is not an alert, and the unconfigured extraction leg runs unchanged as the proof | Baseline facts, Tasks 3, 4 |
| R5 — causal proof | productive reading and static check separated per pilot; changed text and changed reference are followed to the control; negative proofs require an error attributable to the operation, not to a file, and return to the untouched tree | Pilot 1, C3, Tasks 2, 3, 4 |
| R6 — accessibility | visible text equals accessible name; computed description; reasons associated to the control; forbidden removes its hints, findings stay; focus; the retry is the next tab stop; axe floor in each leg | C11, C12, C13, Tasks 2, 3, 4 |
| R7 — limits text | names the analysis limit, not a model context | Pilot 2 |
| R8 — inventory scope | the comparison covers registered keys and help topics; other actions are notes in this plan; the Goal promises no more | Goal, Honest inventory, C10 |
| R9 — test order | tests before implementation in every task; the comparison after Task 1 lists all keys; the pinned contract is green at once with a damaged fixture as negative case; slot-gated typecheck; full re-runs; positive Vitest before commit; Task 5 names the tests; evidence by job and audit rows | Tasks 1–5 |
| R10 — API contract | pairings enforced and tested; `operation_id` in every expectation; 404 for unknown, retired, unchecked and unmounted; 422 for missing or malformed target; owner prefix in the validation list; task and check target only together | C4, C7, C8, Task 4 |

## Self-review against the spec

- **§B.** Identities kept apart, no 1:1 inference (C2) · existing generation extended, `capability.yaml` untouched, read-only view, binding at the API boundary, no master list (Task 1) · the described fields (C1) · links where applicable · retirement (Task 1) · commands: the grammar is provided, the palette is 2.9's · help and errors: the existing sentences and links name the dock's refusals; the doors are 2.10's · Narratrix: deliberately not wired · states: `ready`, `unavailable` and `forbidden` for their one caller; `missing_prerequisite` waits for its first consumer · revalidation at execution (Task 3) · duplicate IDs, broken references, owner mismatches and missing translations (Tasks 1, 2) · inventory comparison with separate output and no exceptions (C10, Task 5).
- **Required evidence.** "One declaration reaches its consumers": both screens, proven by unit tests, E2E and the negative proofs · "a dangling link fails generation": Task 1 · "existing non-AI commands work offline with AI disabled": the restore leg of Task 2.
- **U2.** Each of the Owner's five rules has its dock behavior (C13), its unit tests and its E2E leg (Task 4), and its server-side proof (Tasks 3 and 4).
- **What this delivery does not claim.** It does not describe the other registered keys, does not list forbidden targets beyond the novel, and does not detect an action absent from every registry.
- **Open for the reviewer.** Whether the Stitch reference needs the regeneration of C14 — a check at dispatch, not a decision of this plan.
