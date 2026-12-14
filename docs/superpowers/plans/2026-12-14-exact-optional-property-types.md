# Enable exactOptionalPropertyTypes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clear all 78 `exactOptionalPropertyTypes` errors folder by folder, then enable the flag in `web/tsconfig.json` as the final commit, closing #1385.

**Architecture:** One Lane A branch, eight tasks in the issue order (prompts, settings, setup, shell, planning, knowledge, writing, flag). Strict call sites: declarations stay `prop?: T`; callers conditionally spread (`{...(v !== undefined ? { prop: v } : {})}`) or omit the key. Only three widening exceptions (see Global Constraints). The flag flip is Task 8 only, when the captured count is 0.

**Tech Stack:** TypeScript strict, Vitest, Biome, pnpm, just, Playwright E2E via `scripts/e2e_run.py`.

**Spec:** docs/superpowers/specs/2026-12-14-exact-optional-property-types-design.md

## Global Constraints

- No behavior change: valid-path rendering, wire payloads, `null` vs absent, and cleared-value semantics are identical before and after. Absent stays absent; carried `null` stays carried `null`.
- Strict rule: do NOT widen optional declarations with `| undefined`, except exactly these three, each only at the named declaration:
  1. `web/components/markdownComponents.tsx` `MarkdownImage` props `alt`/`src` gain `| undefined` (React supplies them).
  2. `app/capabilities/setup/web/connectionSecrets.ts` `setSecrets` patch type accepts `undefined` values (explicit undefined clears the stored field through `{...store, ...patch}`).
  3. `app/capabilities/knowledge/web/entityCreate.ts` `EntityRelationRow.chosenId` gains `| undefined` (explicit undefined clears a stale pick in `updateRelation`).
- Everywhere else use conditional spreads or key omission at the call site, including JSX props (`{...(v !== undefined ? { refusal: v } : {})}` instead of `refusal={v}`) and object literals forwarded to hooks/helpers. Preserve `null`: spread when the value is `null`, omit only when `undefined`, unless the site's current falsy-means-absent behavior is noted in the task.
- Never hand-edit generated files: `web/lib/api/schema.d.ts` (generated from `web/lib/api/openapi.json`) and `web/lib/generated/**`. Generated-schema targets are fixed at call sites.
- No silencing: no new `as` casts to bypass the flag, no `any`, no `@ts-expect-error`/`@ts-ignore`. Pre-existing casts stay untouched.
- Counts always derive from ONE captured compiler output per verification: `mkdir -p /tmp/opencode && pnpm --dir web exec tsc --noEmit --exactOptionalPropertyTypes --incremental false > /tmp/opencode/eopt.txt 2>&1`; derive folder count, repo total, and path-less count from that single capture.
- Until Task 8, `web/tsconfig.json` is unchanged (the flag stays off repo-wide while errors remain).
- Heavy gates (`just check`, `just test-frontend`, E2E, build): run via `openchamber-heavy wait "<label>"` then `openchamber-heavy claim <ticket> -- <command>` in the foreground of the shell, per repo convention; if the helper is unavailable, note it and run directly.
- Implementer subagents edit and verify but do NOT commit and do NOT touch files outside their task's folder. The coordinator commits each task after independent review: conventional commit, hidden type (`refactor(web)` / `refactor(<capability>)`), trailer `Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)`, no `--no-verify`, no issue number in the subject. Task 8 commit body carries `Closes #1385`.
- Every newly changed production line must execute under existing tests (no dead conditional branches added without coverage); assertions and expected values in tests stay identical except where a task explicitly prescribes a value normalization (`ShelfPage.test.tsx` `?? null`).

## Review Focus

- A dialog's `refusal` is `undefined` (no escape hold): every hop page -> primitive -> `useModalKeys` omits the key; a refusal string still reaches the hook unchanged, and Escape behavior is identical.
- A patch payload carries `null` or omits a field deliberately (`RelationPatch` clear vs untouched, `expected_version` overwrite vs guarded save, setup `connection` mutually-exclusive fields): omission happens only for `undefined`, carried `null`/values are byte-identical on the wire.
- `setSecrets` / `chosenId` clear-via-undefined paths: clearing still clears (exceptions); omission at those sites would be a behavior change and must be rejected in review.
- Router search params: clearing `scene` removes the URL key (delete/omit), setting a value still sets it; a leftover `scene=` or `scene=undefined` in the URL is a failure.
- React-supplied props (`MarkdownImage` `alt`/`src`) and test-harness props (`onReady`, `size`, `options`): undefined flows are handled by the destructuring/default or conditional spread, never by a crash on destructure.

---

### Task 1: Prompts (2 errors, total 76)

**Files:**
- Modify: `app/capabilities/prompts/web/liveTest.tsx` (`LivePhase` failed variant, setPhase site ~line 87, TS2345 `retryAfter`)
- Modify: `app/capabilities/prompts/web/promptsQuery.ts` (`WireError` enrich site ~line 49, TS2375 `status`)

**Interfaces:**
- Consumes: none.
- Produces: prompts folder at 0 under the CLI flag; repo total 76. `WireError` declaration (`status?: number; body?: unknown`) unchanged.

- [ ] **Step 1: Capture baseline once.** Run the Global Constraints capture; confirm prompts contributes 2, repo total 78, path-less 0. List both sites with source lines.
- [ ] **Step 2: Fix strictly at call sites.** `liveTest.tsx`: build the failed phase object with `retryAfter` (and `code`, if conditionally present at that site) via conditional spread so `undefined` retry hints omit the key; the `LivePhase` declaration is unchanged. `promptsQuery.ts`: in the enrich/`Object.assign` construction, assign `status` only when `response?.status !== undefined` (conditional spread into the target object), preserving `body` handling exactly. No declaration widening.
- [ ] **Step 3: Verify.** Re-capture once: prompts 0, repo total 76, path-less 0. Run targeted vitest for touched prompts test files (if any) or `pnpm --dir web exec vitest run ../app/capabilities/prompts/web` scoped to existing suites — PASS. Run `just check` — PASS. Run prompts E2E leg: `just test-e2e prompts` — PASS.
- [ ] **Step 4: Report.** Return before/after counts from the single captures, files changed, and gate results. Do not commit.

### Task 2: Settings (3 errors, total 73)

**Files:**
- Modify: `app/capabilities/settings/web/aiRulesQuery.ts` (`WireError` enrich ~line 50)
- Modify: `app/capabilities/settings/web/embeddingQuery.ts` (`WireError` enrich ~line 51)
- Modify: `app/capabilities/settings/web/ai-rules/modelsSection.tsx` (`FamilyFace` `family` prop ~line 462; declaration in `providerShared.tsx:127` unchanged)

**Interfaces:**
- Consumes: Task 1 pattern for `WireError` enrich sites.
- Produces: settings folder at 0; repo total 73.

- [ ] **Step 1: Capture baseline once** (expect settings 3, total 76).
- [ ] **Step 2: Fix strictly.** Both `WireError` enrich sites: assign `status`/`detail` only when defined (conditional spread), consumers' `?.`/`??` reads unchanged. `modelsSection.tsx`: pass `family` by conditional JSX spread so an intentionally-undefined family (coded refusals speak) omits the prop; `providerShared.tsx` declaration unchanged.
- [ ] **Step 3: Verify.** Re-capture: settings 0, total 73. Targeted vitest for touched settings files — PASS. `just check` — PASS. Settings E2E leg: `just test-e2e settings` — PASS.
- [ ] **Step 4: Report.** Counts, files, gates. Do not commit.

### Task 3: Setup (5 errors, total 68)

**Files:**
- Modify: `app/capabilities/setup/web/connectionSecrets.ts` (exception 2: `setSecrets` patch type ~line 36)
- Modify: `app/capabilities/setup/web/steps/connection/EmbeddingFace.tsx` (`embedKey` patch ~188 TS2379; probe `dimensions` ~222 TS2322)
- Modify: `app/capabilities/setup/web/steps/connection/LlmFace.tsx` (`llmKey` patch ~183; `api_key` body ~199)
- Modify: `app/capabilities/setup/web/steps/ProvisioningStep.tsx` (setup body `connection` ~246/259/272 TS2412)

**Interfaces:**
- Consumes: generated `SetupCreate`/`EmbeddingEndpointProbeRequest`/`ProviderCreate` shapes from `schema.d.ts` (read-only).
- Produces: setup folder at 0; repo total 68. `setSecrets` patch accepts `undefined` values — the only widening in this task.

- [ ] **Step 1: Capture baseline once** (expect setup 5, total 73).
- [ ] **Step 2: Fix.** (a) Exception 2: widen the `setSecrets` patch parameter type so each patch field accepts `undefined` (mapped type over `Omit<ConnectionSecrets, "ready">` with optional `| undefined` values, `ready?: boolean` kept); callers in `EmbeddingFace`/`LlmFace` keep passing explicit `undefined` to clear — do NOT conditional-spread there. (b) `EmbeddingFace` probe body: conditional-spread `dimensions` only when defined (generated target; absent is the wire meaning). (c) `LlmFace` body: conditional-spread `api_key` only when defined. (d) `ProvisioningStep`: build `connection` without `as const` on the parts needing omission; conditional-spread `preset_id` (llm branch) and `dimensions` (embedding branch) only when defined; `ai_disabled: connection === undefined`, the exactly-one-model-field rule, and `?? ""` fallbacks at their existing sites stay byte-identical.
- [ ] **Step 3: Verify.** Re-capture: setup 0, total 68. Targeted vitest for setup connection/provisioning files — PASS. `just check` — PASS. `just check-generated` — PASS (no generated file touched). Setup E2E leg: `just test-e2e setup` — PASS.
- [ ] **Step 4: Report.** Counts, files, gates, and explicit confirmation that clear-via-undefined for secrets is preserved. Do not commit.

### Task 4: Shell / web shared (7 errors, total 61)

**Files:**
- Modify: `web/components/TopBar.tsx` (router `hash` ~119 TS2379)
- Modify: `web/components/markdownComponents.tsx` (exception 1: `MarkdownImage` props ~53, TS2322 at ~118)
- Modify: `web/lib/cover/BookCover.tsx` (`coverModel` call ~274, `genre`/`author`)
- Modify: `web/lib/cover/cover.test.ts` (`coverModel` call ~213)
- Modify: `web/lib/knowledgeQueries.ts` (list-entities query params ~68)
- Modify: `web/ui/icons.test.tsx` (`Icon` `size` ~150)
- Modify: `web/ui/modalKeys.test.tsx` (harness `refusal` ~51/55)

**Interfaces:**
- Consumes: `coverModel` signature in `web/lib/cover/cover.ts` (unchanged); `useModalKeys` in `web/ui/modalKeys.tsx` (unchanged here — capability callers fix their forwarding in their own tasks).
- Produces: `web/` at 0; repo total 61.

- [ ] **Step 1: Capture baseline once** (expect web/ 7, total 68).
- [ ] **Step 2: Fix strictly, one exception.** `markdownComponents.tsx`: widen `MarkdownImage` props only — `alt?: string | undefined`, `src?: string | undefined`. `TopBar.tsx`: `navigate({ to: "/settings", ...(hash !== undefined ? { hash } : {}) })` (third-party `NavigateOptions.hash` unchanged). `BookCover.tsx` and `cover.test.ts`: conditional-spread `genre`/`author` when `!== undefined`, preserving carried `null`. `knowledgeQueries.ts`: conditional-spread `type`/`tag`/`q` only when the current `filters.x || undefined` would have produced a value (empty/missing omits the param). `icons.test.tsx`: conditional-spread `size` when the test value is `undefined`. `modalKeys.test.tsx`: conditional-spread `refusal` in the harness forwarding to `useModalKeys`; harness declaration unchanged.
- [ ] **Step 3: Verify.** Re-capture: web/ 0, total 61. Targeted vitest: `pnpm --dir web exec vitest run lib/cover/cover.test.ts ui/icons.test.tsx ui/modalKeys.test.tsx` plus any touched suites — PASS. `just check` — PASS. Shell E2E leg (`e2e/shell`) via `just test-e2e shell` or the affected resolver — PASS.
- [ ] **Step 4: Report.** Counts, files, gates. Do not commit.

### Task 5: Planning (11 errors, total 50)

**Files:**
- Modify: `app/capabilities/planning/web/eventDialogs.tsx` (refusal to timeline `Modal` ~96/179/362)
- Modify: `app/capabilities/planning/web/remapDialog.tsx` (failed-state `status` ~81 TS2345; refusal ~101)
- Modify: `app/capabilities/planning/web/sceneEditDialog.tsx` (refusal ~150)
- Modify: `app/capabilities/planning/web/storyboardPrimitives.tsx` (`Modal` props ~98; forwarding to `useModalKeys` ~110)
- Modify: `app/capabilities/planning/web/timelinePrimitives.tsx` (`Modal` props ~99; forwarding ~115)
- Modify: `app/capabilities/planning/web/planningQuery.ts` (`SceneAggregateUpdate.expected_version` ~377)

**Interfaces:**
- Consumes: `useModalKeys` refusal handling (undefined = no hold) read-only.
- Produces: planning folder at 0; repo total 50. Primitive declarations unchanged (`refusal?: string`).

- [ ] **Step 1: Capture baseline once** (expect planning 11, total 61). Confirm the exact site list against the capture; adjust file list in your report if the capture disagrees.
- [ ] **Step 2: Fix strictly.** Every `refusal={...}` JSX prop with a possibly-undefined value becomes a conditional spread; both primitives forward with a conditional-spread object argument to `useModalKeys` (`{...(refusal !== undefined ? { refusal } : {})}`), preserving `enabled` handling. `remapDialog.tsx`: construct the failed state with `status` omitted when the caught error has no status (conditional spread); `failed?.status === 422` read unchanged. `planningQuery.ts`: conditional-spread `expected_version` — omitted on overwrite, carried when guarded; never `undefined`.
- [ ] **Step 3: Verify.** Re-capture: planning 0, total 50. Targeted vitest for touched planning files — PASS. `just check` — PASS. Planning E2E leg: `just test-e2e planning` — PASS.
- [ ] **Step 4: Report.** Counts, files, gates. Do not commit.

### Task 6: Knowledge (24 errors, total 26)

**Files:**
- Modify: `app/capabilities/knowledge/web/dialogPrimitives.tsx` (`Modal` props ~90; forwarding ~100)
- Modify: `app/capabilities/knowledge/web/documentDialogs.tsx` (~66), `entityDialogs.tsx` (~71/144), `relationDialogs.tsx` (~98/207/293/387), `entityCreate/EntityCreateDialog.tsx` (refusal ~263; `chosenId` updater ~181 TS2345; `prefill` ~105 TS2379; `createdFocusId` via `LoreGraphPage.tsx` ~1058; `suggestedValues` ~364/375)
- Modify: `app/capabilities/knowledge/web/entityCreate.ts` (exception 3: `chosenId` ~35; strict sites: `type` ~108, `note` ~120 TS2322, `suggested` ~136, `createFormState` input ~133)
- Modify: `app/capabilities/knowledge/web/interview/useInterview.ts` (`detail`/`cause` ~187/199)
- Modify: `app/capabilities/knowledge/web/interview/EntityInterview.tsx` (`returnFocusId` JSX ~103 TS2719)
- Modify: `app/capabilities/knowledge/web/interview/EntityInterview.test.tsx` (`asked[].options` ~1548/1554)
- Modify: `app/capabilities/knowledge/web/knowledgeQuery.ts` (`RelationCreate.note` ~117; `RelationPatch.note`/`relation_type` ~151)
- Modify: `app/capabilities/knowledge/web/entityCreate.test.ts` (only if the capture still flags it after exception 3 — expect resolved by the widening)

**Interfaces:**
- Consumes: `ChipInput` declaration (unchanged), `InterviewFailure` in `interviewState.ts` (unchanged), generated relation shapes (read-only).
- Produces: knowledge folder at 0; repo total 26. Exception 3 widening on `chosenId` only.

- [ ] **Step 1: Capture baseline once** (expect knowledge 24, total 50). List every site; this task is the largest — work subfolder by subfolder (dialogs/primitives, entityCreate, interview, queries) and re-derive the folder count from the same capture pattern after each group.
- [ ] **Step 2: Fix strictly, one exception.** Exception 3: `EntityRelationRow.chosenId?: string | undefined` in `entityCreate.ts`; `EntityCreateDialog` updater and `entityCreate.test.ts` keep explicit-undefined clearing. Strict elsewhere: dialog `refusal` JSX props and `dialogPrimitives` forwarding become conditional spreads; `entityCreate.ts` constructions omit `type`/`note`/`suggested` keys when undefined (conditional spreads in the object literals at ~108/120/136) and the `LoreGraphPage` -> dialog `createdFocusId` prop is conditional-spread; `ChipInput` `suggestedValues` props conditional-spread at both dialog sites; `useInterview` builds `InterviewFailure` with `detail`/`cause` omitted when undefined; `EntityInterview` passes `returnFocusId` by conditional JSX spread (outer declaration unchanged — this also resolves TS2719 without touching either declaration); `EntityInterview.test.tsx` builds `asked` entries with `options` omitted when undefined; `knowledgeQuery.ts` conditional-spreads `note` on create (omit when the trimmed note is empty) and both `note` and `relation_type` on patch (absent = untouched, carried `null` = cleared — preserve the existing null-producing expressions exactly, spread only the value-carrying form).
- [ ] **Step 3: Verify.** Re-capture: knowledge 0, total 26. Targeted vitest: `entityCreate.test.ts`, `interview/EntityInterview.test.tsx`, and suites for touched dialog files — PASS. `just check` — PASS. Knowledge E2E leg: `just test-e2e knowledge` — PASS.
- [ ] **Step 4: Report.** Counts, files, gates, confirmation that `chosenId` clear-via-undefined and `RelationPatch` absent-vs-null semantics are preserved. Do not commit.

### Task 7: Writing (26 errors, total 0)

**Files:**
- Modify: `app/capabilities/writing/web/ShelfPage.test.tsx` (`archived_at` mocks ~1622/1648/1721/2056/2084/2107/2636 — value normalization `body.archived_at ?? null`)
- Modify: `app/capabilities/writing/web/EditorColumn.tsx` (`onReady` ~382, `onSplit` ~527), `ZenMode.tsx` (`onSplit` ~366), `WorkspacePage.tsx` (`splitRequest` ~1097/1240), `SceneEditor.test.tsx` (`onReady` harness ~462/1673/2554) — declarations in `SceneEditor.tsx` (~274/317/322) unchanged
- Modify: `app/capabilities/writing/web/BookSettings.tsx` (~413), `GoalSetter.tsx` (~97), `NewBookDialog.tsx` (~156 refusal; `genre` body ~175), `TreeDialogs.tsx` (~199/345), `passageDialogs.tsx` (props ~122, forwarding ~129, call sites ~259/435)
- Modify: `app/capabilities/writing/web/InspectorDock.tsx` (router search `scene` ~117 TS2322 functional updater, ~205 TS2322 object form; `routes.tsx` validator ~109 unchanged)
- Modify: `app/capabilities/writing/web/NewBookDialog.tsx` (`NovelCreate.genre` conditional spread)

**Interfaces:**
- Consumes: `validateSearch` result shape in `routes.tsx` (read-only, it already omits empty params), generated `NovelRead`/`NovelCreate` shapes (read-only).
- Produces: writing folder at 0; repo total 0 under the CLI flag (tsconfig still off until Task 8).

- [ ] **Step 1: Capture baseline once** (expect writing 26, total 26).
- [ ] **Step 2: Fix strictly.** `ShelfPage.test.tsx`: mocks return `{ ...SECOND, archived_at: body.archived_at ?? null }` (test-only value normalization; archive branch supplies a string, reader sees absent-equivalent `null` — assertions unchanged). Editor props: conditional-spread `onReady`/`onSplit`/`splitRequest` at every JSX site in `EditorColumn`/`ZenMode`/`WorkspacePage` and the `SceneEditor.test.tsx` harnesses; `SceneEditor.tsx` declarations unchanged. Refusal chain: conditional-spread `refusal` at `BookSettings`/`GoalSetter`/`NewBookDialog`/`TreeDialogs` call sites and in `passageDialogs` forwarding; primitive declaration unchanged. `NewBookDialog`: conditional-spread `genre` into the `NovelCreate` body only when a pill is selected (preserve the existing ternary value exactly when present). `InspectorDock`: functional updater deletes/omits `scene` from the copied params instead of setting `undefined`; object-form navigate conditional-spreads `scene` only when an entry exists — clearing removes the URL key.
- [ ] **Step 3: Verify.** Re-capture: writing 0, repo total 0, path-less 0. Targeted vitest: `ShelfPage.test.tsx`, `SceneEditor.test.tsx`, plus suites for touched dialogs — PASS. `just check` — PASS. Writing E2E leg: `just test-e2e writing` — PASS, with explicit inspector navigation/clear coverage from the existing suite.
- [ ] **Step 4: Report.** Counts (total 0 reached), files, gates, URL-param clearing confirmation. Do not commit.

### Task 8: Flag flip and whole-branch verification

**Files:**
- Modify: `web/tsconfig.json` (add `"exactOptionalPropertyTypes": true` beside `"noUncheckedIndexedAccess": true`)

**Interfaces:**
- Consumes: Task 7's captured total 0.
- Produces: plain `pnpm --dir web typecheck` enforces the flag permanently; PR closes #1385.

- [ ] **Step 1: Capture pre-flip proof once.** CLI-flag capture: total 0, path-less 0.
- [ ] **Step 2: Flip.** Add the one line to `web/tsconfig.json` `compilerOptions`. No other config change.
- [ ] **Step 3: Verify under the flag.** `pnpm --dir web typecheck` — exit 0. `just check` — PASS. `just check-generated` — PASS. `just test-frontend` — PASS (full web suite). `just build` (`pnpm --dir web build`) — PASS. E2E: `just verify all` or the eight capability legs (prompts, settings, setup, shell, planning, knowledge, writing, chat) — PASS; record which was run.
- [ ] **Step 4: Report.** Flag-on plain typecheck result, every gate outcome, and the 78 -> 0 ledger. Do not commit — the coordinator commits Task 8 with `Closes #1385` in the body after whole-branch review.

## Self-Review Notes

- Spec coverage: intent, trigger override, one-change shape, strict rule with three exceptions, generated-schema handling, per-folder counts, flag-last invariant, and non-goals each map to tasks above; no-auto-silencing and single-capture counting are Global Constraints repeated per task.
- Review Focus items (refusal chain, null-vs-absent payloads, clear-via-undefined exceptions, router param deletion, React-supplied props) each have an owning task whose verification step exercises them.
- Type consistency: declarations named as unchanged are the strict-rule targets; the three widened declarations are named identically in the spec, the constraints, and their tasks.