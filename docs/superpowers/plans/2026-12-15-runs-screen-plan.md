# Runs Screen Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show a novel's run history in the knowledge dock — list, per-run detail (outcome, sources, calls, findings references), and a door from each finding card to its run — over the contract-2.1 read endpoints that already ship.

**Architecture:** A fifth scrolling section in the existing `KnowledgeDock` (no new route, tab or page). Two new TanStack Query hooks in the dock-local `knowledgeQuery.ts` read the generated-schema runs endpoints; a new `RunHistory.tsx` renders list, filter chips and detail; selection state lives in `KnowledgeDock` so the finding-card door and the list share one detail view that fetches independently of list membership. Stitch designs the face first (Task 1, owner picks the direction); Task 2 ports the approved screen as one seam with its component tests and E2E leg.

**Tech Stack:** React + TanStack Query via `web/lib/api/client.ts` (openapi-typesafe-fetch over generated `schema.d.ts`), Vitest component tests, Playwright/Python E2E in `app/capabilities/knowledge/e2e/`, Stitch (google-stitch MCP) for the design round.

**Spec:** `docs/superpowers/specs/2026-12-15-runs-screen-design.md` (decisions D1-D6; builder-check calls in its section 11). This plan argues from the spec; executors read both.

## Global Constraints

- Endpoints exist, no backend change in this plan (D3 gate only): `GET /api/knowledge/novels/{novel_id}/runs` (bare array, newest first; query `analysis?: string | null`, `limit` default 50, max 200, above-max 422) and `GET /api/knowledge/runs/{run_id}` (`app/capabilities/knowledge/runs_routes.py:23-54`).
- Exact `analysis` filter values: `"knowledge.check-consistency"` for checks, `"knowledge.extract-entities"` for extractions (constants at `app/capabilities/knowledge/prompts.py:46-47`; frontend carries the literals).
- Wire shapes from `app/capabilities/knowledge/schemas.py:506-586`: `RunRead` (id, analysis, novel_id, job_id, status, prompt_key, prompt_version, schema_version, provider_kind, model, model_revision, outcome, sources_count, findings_count, usage, created_at); `RunDetailRead` adds `sources` (scene_id, content_hash, char_count), `calls` (task_key, prompt_key, provider_kind, model, status, error_code, input_tokens, output_tokens, cost_usd, latency_ms, created_at), `findings` (id, summary, status — always empty for extraction runs). `UsageRead` figures are `null` when any counted call omitted them; unrecorded renders as unrecorded, never 0 (D4).
- Outcome dict by kind: check `{"findings": N, "run_id": ...}`, extraction `{"suggestions": N, "truncated": bool, "run_id": ...}`.
- `SuggestionRead` (`schemas.py:438-449`) carries NO run linkage — verified 2026-12-15. The card door therefore ships on finding cards only; the gap is recorded in the help text, not closed with backend scope.
- No new route, inspector tab, page or `capability.yaml` change (D1). Read-only surface: no re-run/retry/cancel actions (D6). No prompt or response text anywhere (the reads carry none).
- i18n: new keys in `app/capabilities/knowledge/web/i18n/{de,en,fr}.json`, same keys every catalog, sorted (standing rule 5). English in code, tests, commits and GitHub text.
- Lane A (`AGENTS.md`): one implementer and one reviewer for the seam, whole-branch review at the end; heavy gates only via `heavy-slot run "<label>" -- <command>`; a gate counts only when its output was read.
- Branch: `feat/1417-runs-history`. Commit for Task 2 is the seam's single commit, type `feat(knowledge)` with a real `User-visible:` line and trailer `Assisted-by: OpenCode (<model>)` via `git commit --trailer`; no `--no-verify`, no force push.

## Review Focus

1. A finding whose run sits outside the loaded 200, behind the active analysis filter, or unreachable while the list fetch fails: the card door must still open that run's detail, filter untouched (spec section 11, builder-check call 1). Pinned in Task 2 component tests and the E2E leg's final step.
2. An extraction run: row shows the suggestions count (never 0 findings), detail findings list is empty and renders nothing broken, outcome shows suggestions + truncation flag. Pinned in Task 2 tests.
3. Unrecorded figures: deterministic run (calls 0, all figures null), a run with omitted cost, and `status: null` — every face renders "unrecorded"/unknown, never 0, NaN or a guessed badge. Pinned in Task 2 tests.
4. List fetch fails while the rest of the dock works: only the history section shows its outage face; check/findings/entities/extraction unaffected; the finding door still opens a detail by id. Pinned in Task 2 tests.
5. Stale references: a findings reference whose card was dismissed renders as text; a detail fetch 404 renders the error face inside the detail only. Pinned in Task 2 tests. Boundary: exactly 200 runs returned shows the truncation note; 199 does not.

---

## File Structure

- Create: `app/capabilities/knowledge/web/RunHistory.tsx` — the history section: filter chips, list rows, detail view (outcome, facts, sources, calls, usage, findings references), all section faces (loading/outage/empty/truncation).
- Modify: `app/capabilities/knowledge/web/KnowledgeDock.tsx` — mount the section below extraction; own the detail selection state (`selectedRunId`) shared with `FindingCard`; add the card door.
- Modify: `app/capabilities/knowledge/web/knowledgeQuery.ts` — `Run`/`RunDetail` type aliases from the generated schema, `ANALYSIS` filter constants, `useRunsQuery`, `useRunDetailQuery`.
- Modify: `app/capabilities/knowledge/web/i18n/{de,en,fr}.json` — section, chips, row/detail labels, door label, empty/outage/truncation/unrecorded texts.
- Modify: `app/capabilities/knowledge/web/help/en/knowledge-dock.md`, `docs/user/guide.md` (:144, :328), `docs/features/INDEX.md:91` (`backend` → shipped state).
- Create (Stitch): `docs/design/stitch/screens/knowledge/knowledge-runs-list.html` (+ `.webp`), `knowledge-runs-detail.html` (+ `.webp`); Modify: `docs/design/stitch/gaps/2026-11-19-knowledge.md` (runs row).
- Test: `app/capabilities/knowledge/web/KnowledgeDock.test.tsx` (runs describes); Create or extend: `app/capabilities/knowledge/e2e/` leg (builder's call per spec section 11 — extend `test_evidence_e2e.py` helpers or own file, same folder).

### Task 1: Stitch round — runs list, run detail, finding-card door

**Files:**
- Create: `docs/design/stitch/screens/knowledge/knowledge-runs-list.html`, `knowledge-runs-detail.html` (+ rendered `.webp` companions, following the `knowledge-ai-dock.html` pattern already in that folder)
- Modify: `docs/design/stitch/gaps/2026-11-19-knowledge.md`

**Interfaces:**
- Consumes: the existing knowledge design context — `docs/design/stitch/screens/knowledge/knowledge-ai-dock.html` and the workspace dock drafts (`docs/design/stitch/screens/writing/workspace-ai-dock.html`); DESIGN authority `docs/design/system/DESIGN.md`.
- Produces: the approved visual spec Task 2 ports — list face (row anatomy: time, kind, status badge, kind-count, sources count, usage line; chips All/check/extraction; truncation note), detail face (expanding within the narrow panel: outcome by kind, prompt/model facts, sources, calls, usage, findings references), and the finding-card door placement. The owner picks the direction before Task 2 starts (spec D5).

- [ ] **Step 1: Generate the two screens in Stitch** (google-stitch MCP via execute: search `tools["google-stitch"]` first, then generate screens in the existing knowledge project context the dock draft came from)

Prompts must carry the real data shape verbatim from the spec (section 4): a check row and an extraction row (suggestions count, never 0 findings), one detail with sources/calls/findings, unrecorded cost shown as such, null status as an unknown. Narrow inspector panel width; stacked rows, no wide tables.

- [ ] **Step 2: Save screens into the repo and record the gap**

Copy the generated HTML + screenshot into `docs/design/stitch/screens/knowledge/` as above; add the runs row to `docs/design/stitch/gaps/2026-11-19-knowledge.md` naming what the approved screen covers and what it deliberately does not (no scene titles, no cursor paging).

- [ ] **Step 3: Show the owner and get the direction picked**

Present both screens. **Gate:** Task 2 does not start until the owner has picked the direction (or sent the screens back once with corrections). Record the pick in the gap ledger row.

- [ ] **Step 4: Commit**

```bash
git add docs/design/stitch/screens/knowledge/knowledge-runs-list.html docs/design/stitch/screens/knowledge/knowledge-runs-detail.html docs/design/stitch/screens/knowledge/*.webp docs/design/stitch/gaps/2026-11-19-knowledge.md
git commit -m "chore(design): add Stitch screens for the runs history" -m "List and detail faces for issue #1417 in the knowledge dock, generated against the contract-2.1 read shapes. Owner direction picked before the port." --trailer "Assisted-by: OpenCode (<model>)"
```

### Task 2: Run history seam — hooks, section, detail, finding door, i18n/help, tests, E2E leg

**Files:**
- Create: `app/capabilities/knowledge/web/RunHistory.tsx`
- Modify: `app/capabilities/knowledge/web/knowledgeQuery.ts`, `app/capabilities/knowledge/web/KnowledgeDock.tsx`, `app/capabilities/knowledge/web/i18n/{de,en,fr}.json`, `app/capabilities/knowledge/web/help/en/knowledge-dock.md`, `docs/user/guide.md`, `docs/features/INDEX.md`
- Test: `app/capabilities/knowledge/web/KnowledgeDock.test.tsx`; E2E leg in `app/capabilities/knowledge/e2e/`

**Interfaces:**
- Consumes: `client.GET("/api/knowledge/novels/{novel_id}/runs", ...)` and `client.GET("/api/knowledge/runs/{run_id}", ...)` over the generated schema (`web/lib/api/client.ts`, operations at `schema.d.ts:7609-7639` and `:7837-7854`); `refused()` error helper pattern from `web/lib/knowledgeQueries.ts:152-164`; section faces from `web/ui/feedback.tsx` and the dock's `OutageFace`.
- Produces (exact):
  - `export type Run = components["schemas"]["RunRead"]` and `export type RunDetail = components["schemas"]["RunDetailRead"]` in `knowledgeQuery.ts`, imported the way that file already imports schema component types.
  - `export const RUN_ANALYSES = { all: null, check: "knowledge.check-consistency", extraction: "knowledge.extract-entities" } as const` in `knowledgeQuery.ts`.
  - `useRunsQuery(novelId: string, analysis: string | null): UseQueryResult<Run[]>` — key `["knowledge", "runs", novelId, analysis]`, GET list with `query: { limit: 200, ...(analysis ? { analysis } : {}) }`, throws via `refused("runs unavailable", ...)` on non-OK like `useFindingsQuery`.
  - `useRunDetailQuery(runId: string | null): UseQueryResult<RunDetail>` — key `["knowledge", "run", runId]`, `enabled: runId !== null`, GET detail by id. No `refetchInterval` on either hook (spec section 5: no polling).
  - `RunHistory` component props: `{ novelId: string; selectedRunId: string | null; onSelectRun: (runId: string | null) => void; onJumpToFinding: (findingId: string) => void }` — the dock owns selection and the finding cards, so the section only reports upward: row/door clicks call `onSelectRun`, detail findings references call `onJumpToFinding` (dock scrolls the card into view + transient highlight). The section renders the detail for `selectedRunId` fetched via `useRunDetailQuery`, independent of list membership.
  - `FindingCard` grows one optional prop `onViewRun?: (runId: string) => void`; renders the door button (label key `knowledge.dock.viewRun`) only when `finding.run_id` is present and the prop is given. Suggestion cards unchanged (no linkage exists).

- [ ] **Step 1: Write the failing component tests**

Add describes to `KnowledgeDock.test.tsx` beside the existing findings/check/extraction blocks, fixtures shaped like `test_runs.py` payloads (check run with findings + full usage; extraction run with `outcome.suggestions`; deterministic run calls 0 / null figures; `status: null` run). Test names and assertions:

```tsx
it("lists runs newest-first with the kind's count and usage line")
  // fixture [check(findings 2, cost 0.004), extraction(suggestions 3)] ->
  // row 1 shows check label + "2" findings + cost; row 2 shows extraction label + "3" suggestions, never "0"
it("filters by analysis chip via the literal analysis value")
  // click extraction chip -> query called with analysis "knowledge.extract-entities"
it("shows the truncation note only at the 200 cap")
  // 200 fixtures -> note visible; 199 -> absent
it("opens a run's detail: outcome by kind, sources, calls, findings references")
  // click row -> detail GET /runs/{id}; asserts outcome line, source scene id + short hash + chars,
  // a call row (model, status, tokens, latency), findings ref summary+status; no "SECRET" text anywhere
it("renders unrecorded figures as unrecorded, never 0")
  // deterministic fixture -> calls 0 shown; cost/tokens show the unrecorded label; status null -> unknown badge text
it("opens a run from the finding card even when it is not in the loaded list")
  // findings fixture with run_id not among list fixtures (and list query failing in a variant) ->
  // click door -> detail renders for that id; active filter unchanged
it("jumps from a findings reference to its card, and renders text when the card is gone")
it("shows empty and outage faces for the section only")
  // empty list -> "no runs recorded yet" face; list error -> outage face while findings section still renders
it("shows the error face inside the detail on a stale run id (404)")
```

- [ ] **Step 2: Run the component tests to verify they fail**

Run: `pnpm vitest run app/capabilities/knowledge/web/KnowledgeDock.test.tsx`
Expected: FAIL — runs describes fail (section/hooks/door do not exist yet); all pre-existing describes still pass.

- [ ] **Step 3: Implement hooks + aliases + constants in `knowledgeQuery.ts`**

Exactly the Interfaces block above, following `usePendingSuggestionsQuery` (`knowledgeQuery.ts:190-197`) for key/params shape and `useFindingsQuery` for the refused-error pattern.

- [ ] **Step 4: Implement `RunHistory.tsx`**

Section with eyebrow heading; chips in a `role="group"` (pattern `DossiersPage.tsx:191-213`) bound to `RUN_ANALYSES`; rows per spec section 5 (localized created_at via the dock's existing date formatting, status badge with honest unknown, kind count from `findings_count` for checks / `outcome.suggestions` for extractions, sources count, compact usage line with unrecorded labels); detail expands inline below the selected row area (one open at a time) rendering outcome by kind, prompt/model facts, sources, calls, usage record, findings references wired to `onJumpToFinding`; loading/empty/outage faces from `web/ui/feedback.tsx` + dock `OutageFace` pattern; truncation note at exactly 200 returned rows. Visuals follow the Task 1 approved screen.

- [ ] **Step 5: Wire the dock — mount section, selection state, finding door**

In `KnowledgeDock.tsx`: mount `RunHistory` below the extraction section; hold `selectedRunId` state here; pass `onViewRun` to `FindingCard` (new optional prop, door rendered only when `finding.run_id`); the door sets selection and scrolls the history section into view; detail close clears selection back to the list as it was. Findings-reference jump: scroll the card (`data-testid="knowledge-finding"` roots, `:207-209`) into view + transient highlight; absent card → reference stays text.

- [ ] **Step 6: i18n, help, guide, INDEX**

New keys in all three catalogs (sorted, parity): section heading, chip labels (All/check/extraction), result-count labels (findings/suggestions), usage labels incl. unrecorded, status-unknown, empty ("no runs recorded yet"), outage reuse, truncation note, door label `knowledge.dock.viewRun`, detail field labels (outcome, sources, calls, findings, prompt, model). Help: `knowledge-dock.md` gains a run-history paragraph incl. the suggestions-have-no-door gap; `docs/user/guide.md:144,328` updated; `docs/features/INDEX.md:91` flips `backend` → shipped.

- [ ] **Step 7: Run component tests to verify they pass**

Run: `pnpm vitest run app/capabilities/knowledge/web/KnowledgeDock.test.tsx`
Expected: PASS incl. pre-existing describes (i18n parity, a11y floor unchanged green).

- [ ] **Step 8: Write the E2E leg**

In `app/capabilities/knowledge/e2e/` (extend `test_evidence_e2e.py` helpers at :296-353 or own file — builder's call): drive the real dock — trigger a consistency check, wait for settle, assert the history section lists the run (findings count > 0, usage calls ≥ 1, cost matches the `llm_calls` SQL sum where reported), open the detail and assert sources/call/findings reference render and no prompt text appears in the page, click the findings reference → card highlighted, then open the same run from the finding card's door (clear/filter-independent path: set the extraction filter first, door still opens the check run's detail). Dark/axe concerns follow the existing legs' patterns.

- [ ] **Step 9: Run the gates (heavy via heavy-slot)**

```bash
heavy-slot run "knowledge runs e2e" -- just test-e2e-file app/capabilities/knowledge/e2e/<leg-file>
heavy-slot run "knowledge verify" -- just verify
```
Expected: E2E leg PASS; verify green for touched suites. Read the output; a red gate blocks the commit (root-cause, never re-roll).

- [ ] **Step 10: Commit the seam**

```bash
git add app/capabilities/knowledge/web/RunHistory.tsx app/capabilities/knowledge/web/KnowledgeDock.tsx app/capabilities/knowledge/web/knowledgeQuery.ts app/capabilities/knowledge/web/KnowledgeDock.test.tsx app/capabilities/knowledge/web/i18n/ app/capabilities/knowledge/web/help/en/knowledge-dock.md app/capabilities/knowledge/e2e/ docs/user/guide.md docs/features/INDEX.md
git commit -m "feat(knowledge): show run history in the knowledge dock" -m "Fifth dock section listing a novel's runs with inline detail (outcome, sources, calls, findings references) over the contract-2.1 reads, plus a door from each finding card to its run. Closes part of #1417; visuals follow the approved Stitch screens." -m "User-visible: The knowledge dock now shows the history of consistency checks and extractions per novel; open any run to see its outcome, sources, model calls and costs, or jump from a finding straight to the run that produced it." --trailer "Assisted-by: OpenCode (<model>)"
```

Note for the commit step: the subject carries no issue-number-as-change and no phase name; if the implementation fully satisfies #1417 it closes from this commit (`Closes #1417` in the body instead of the partial wording above — implementer's call at commit time, recorded in the task report).

## Open gates (stop-and-ask points, not builder guesses)

- Task 1 direction pick (owner) gates Task 2.
- If the built screen proves the 200-cap list insufficient for a real novel: keyset paging becomes a scoped backend addition decided at that point (spec D3) — it does not silently join Task 2.
- Any `capability.yaml`, registry or route change discovered mid-build stops the task and returns as a question (spec section 5/6 forbid them).