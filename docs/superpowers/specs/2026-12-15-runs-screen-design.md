# Runs screen — run history in the knowledge dock (design)

> **Status:** Planning draft 2026-12-15 — design only, no implementation.
> Decisions D1-D6 (section 10) were settled in the design conversation of
> 2026-12-15; that settles the decisions only — implementation starts after
> the owner's separate release and a written plan.
> **Date:** 2026-12-15.
> **Type:** Planning for **Lane A** (`AGENTS.md`, Frontend & UI / two lanes):
> a new user-visible surface owes a design doc, a plan, one implementer and
> one reviewer per task, one whole-branch review and a new E2E leg. This
> document is the design doc; the plan follows in
> `docs/superpowers/plans/`.
> **Origin:** issue #1417 ("Runs screen: run history in the knowledge dock"):
> contract 2.1 shipped the runs read as `backend` state — the API serves it,
> no surface offers it. The first user who asks "where did this finding come
> from / what did that check cost" in the UI has no screen to answer it.
> **Authority:** the v2 architecture spec
> `docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md` and
> `docs/_shared/CONSTRAINTS.md` (nine standing rules; rule 2: a capability
> is done only with a green E2E through the real UI, backend and database;
> rule 5: user-visible text through the i18n catalogs).
> **Depends on:** the uniform-run contract design of 2026-12-12
> (`docs/superpowers/specs/2026-12-12-uniform-run-contract-design.md`),
> shipped as PR #1427 (merge `c63df3b0e`). Its D4 deferred the screen to a
> Stitch-first Lane A follow-up (this document); its D7 (:492-499) deferred
> keyset paging "to the first surface that needs it".
> **Verified:** 2026-12-15 against `c63df3b0e` (branch
> `feat/1417-runs-history`). Research: runs contract and knowledge-dock UI
> mapped with paths and line numbers; facts below are cited, not recalled.

## 1. Intent and why

Contract 2.1 made every knowledge analysis job record one run: prompt and
schema identity, model facts, input sources, stored outcome, findings
references and one usage record derived from `llm_calls` (2026-12-12
design, section 6.1). The two read endpoints serve it today. What a user
sees is only the result cards in the dock — findings and suggestions —
with no provenance: not which run produced a finding, when it ran, on
which model, or what it cost.

This enhancement is the surface that makes the contract user-reachable
(issue #1417): a run-history face in the knowledge dock from which a run's
outcome, sources, calls and findings references can be read, so the two
questions the issue names — "where did this finding come from" and "what
did that check cost" — are answerable in the UI.

## 2. Goals, non-goals, anti-goals

**Goals**

- G1 — List a novel's runs in the knowledge dock, newest first, filterable
  by analysis kind, each row carrying time, status, the result count by
  kind (findings for a check, suggestions for an extraction) and the run's
  usage summary.
- G2 — Read one run in place: outcome, source metadata, per-call
  identification with per-call usage, and the findings references it
  produced.
- G3 — Reach a run from its finding: a finding card whose payload carries
  the run id offers opening that run's detail — the second door into the
  same view (D2).
- G4 — Honest absence: figures no call reported stay visibly unrecorded
  (never 0), truncation at the list cap is stated, and an empty history
  has an explicit empty face.
- G5 — A green E2E leg proves the user-reachable path: trigger a check in
  the real dock, find the run in the history, open its detail, and reach
  it again from the finding card (standing rule 2).

**Non-goals**

- Backend work beyond what 2.1 shipped — except keyset paging, and only
  if the built screen proves it needs it (D3 gate in the plan). The two
  endpoints, their schemas and their tests exist and are verified
  (section 4).
- A finding detail page or dialog. Findings remain cards in the dock;
  the run detail links to the card, not to a new surface.
- Scene titles for run sources. The detail read carries scene id,
  content hash and char count only (2026-12-12 design D6: metadata only,
  never prompt or response text). The screen shows what exists and fills
  no gap with invented labels.
- Re-running, retrying or cancelling a run from the history. The surface
  is read-only (D6); the dock's existing trigger flows stay the way runs
  are started.
- A cost dashboard or aggregate spend view. Contract 2.8 owns per-task
  spend over time; this screen reads one novel's runs.

**Anti-goals**

- No second truth beside `llm_calls`: usage figures come from the 2.1
  read, never re-aggregated in the frontend.
- No prompt or response text anywhere on the surface — the detail read
  carries none by design, and the screen must not ask for it.
- No new route, tab or page that pulls the user out of the writing
  workspace context the dock lives in (approaches, section 3).

## 3. Approaches

Three placements were weighed in the design conversation; the dock
structure today is one scrolling face with four sections and no internal
tab bar (`KnowledgeDock.tsx` sections at :751-788 check, :790-824
findings queue, :826-893 entity chips, :895-980 extraction), reached as a
child route and as an inspector tab (`routes.tsx:48-55`,
`InspectorDock.tsx:184-240`).

- **A — Fifth section in the existing dock (chosen, D1).** The history
  sits below the extraction section; a run's detail opens in place;
  finding cards live in the adjacent section and link into the same
  detail. No new route, no context switch; provenance is two clicks from
  the finding, in the same panel. Cost: the dock grows longer, and the
  narrow inspector panel must stack cost and source rows compactly —
  the Stitch round owns that layout problem.
- **B — Own page `/novels/$novelId/knowledge/runs`** after the pattern
  of dossiers and sources (master/detail, deep-linkable). Rejected: it
  leaves the writing context, the finding-card link would navigate away
  from the workspace, and issue #1417 names the knowledge dock as the
  place. The room it buys is not worth the context switch.
- **C — Own inspector tab "Runs"** beside knowledge/lore/narratrix.
  Rejected: the heaviest intrusion into the dock gerüst for a surface
  whose questions start on finding cards that live in the knowledge tab;
  it recreates B's context switch one level up.

## 4. Current state (verified 2026-12-15)

**Backend — complete, no frontend consumer.**

- Routes: `app/capabilities/knowledge/runs_routes.py:20-54` —
  `GET /api/knowledge/novels/{novel_id}/runs` (query `analysis`,
  `limit` default 50, max 200, above-max is 422) returns a bare JSON
  array, newest first (`created_at DESC, id DESC`); no cursor, offset
  or envelope. `GET /api/knowledge/runs/{run_id}` returns the detail.
- Schemas: `app/capabilities/knowledge/schemas.py:506-586` —
  `UsageRead` (calls, errors, input/output tokens, cost_usd, latency_ms;
  figures `null` when any counted call omitted them), `RunSourceRead`
  (scene_id, content_hash, char_count), `RunCallRead` (task_key,
  prompt_key, provider_kind, model, status, error_code, tokens, cost,
  latency, created_at — never prompt/response text), `FindingRefRead`
  (id, summary, status), `RunRead` (identity, analysis, novel_id,
  job_id, job status, prompt/model facts, outcome dict, sources_count,
  findings_count, usage, created_at), `RunDetailRead` = `RunRead` +
  sources/calls/findings. Outcome is a stored dict: check
  `{"findings": N, "run_id": ...}`, extraction
  `{"suggestions": N, "truncated": bool, "run_id": ...}`.
- `FindingRead` already carries `run_id` (`schemas.py:495-503`) — the
  finding card's second door needs no backend change.
- Tests: `app/capabilities/knowledge/tests/test_runs.py` (full detail
  shape, usage exactness, no-text-leak, attribution, limit 422, 404s);
  E2E assertions in `e2e/test_evidence_e2e.py:296-353` and
  `e2e/test_knowledge_flow_e2e.py:258-287`.
- Generated client types already exist (`web/lib/api/schema.d.ts` paths
  :538-550 and :642-654, components :3499-4900); no hand-written runs
  hooks or types yet (`web/lib/knowledgeQueries.ts` has none).

**Frontend — dock today.** `KnowledgeDock`
(`app/capabilities/knowledge/web/KnowledgeDock.tsx`) reads the novel id
from the workspace route (:412), fetches via TanStack Query through the
shell seam and dock-local hooks (`web/knowledgeQuery.ts`: job polling
:41, pending suggestions :190, enqueue mutations :307/:331). Patterns to
reuse: filter chips with `role="group"` (`DossiersPage.tsx:191-213`),
loading/empty/error faces (`web/ui/feedback.tsx`, dock-local
`OutageFace` :389-406), badges (`InspectorDock.tsx:227-235`). There is
no runs/history placeholder, no finding-detail link anywhere, and no
Stitch runs draft (`docs/design/stitch/screens/knowledge/` holds the
dock draft only; gap ledger `docs/design/stitch/gaps/2026-11-19-knowledge.md`).

**Docs state to flip.** `docs/features/INDEX.md:91` marks "Run history
(contract 2.1)" as `backend`; `ROADMAP.md:115-122` defines the contract.
Help text lives in `app/capabilities/knowledge/web/help/en/knowledge-dock.md`
and `docs/user/guide.md:144,328`.

## 5. The surface (decided)

**Placement.** Fifth section of `KnowledgeDock`, below extraction (D1),
headed in the dock's eyebrow style, with the section's own honest faces:
loading, outage (the dock's `OutageFace` pattern), and empty — one
neutral wording ("no runs recorded yet") for a new novel and a
pre-record one alike: the reads carry no signal to tell them apart, so
the face claims neither (section 11).

**List.** One fetch per novel with `limit=200`, newest first as served.
Each row: created_at (localized), analysis kind, status badge (the job
status from `RunRead.status`; `null` renders as an honest unknown, not
a guess), the kind's result count — findings for a check, suggestions
for an extraction, labelled as such (an extraction run's
`findings_count` is 0 by construction; its number lives in
`outcome.suggestions`), sources count, and a compact usage line
(calls/errors; cost and tokens only where recorded). Filter chips
(All / check / extraction, labels via i18n) map to the endpoint's
`analysis` parameter — the exact `analysis` values are read from the
seeded-run fixtures (`test_runs.py` `_seed_run`) during implementation,
not assumed here. When the returned list hits the 200 cap, the section
states that older runs are not shown (D3); there is no load-more without
a cursor.

**Detail.** Opening a row fetches `GET /runs/{run_id}` and shows, in
place: outcome rendered from the stored dict by analysis kind (findings
count for a check; suggestions count and truncation flag for an
extraction — the dict shape is the 2.1 contract, section 4), the run's
prompt/model facts, sources (scene id, short hash, char count), the
calls list (per-call model, status, error code where present, tokens,
cost, latency), the usage record, and findings references (summary +
status). A findings reference leads to its card in the findings section
(scroll into view, transient highlight); a reference whose card is gone
still renders as text. Unrecorded figures render as unrecorded, never as
0 (D4); a deterministic run's zero-call usage reads as such.

**Second door (D2).** `FindingCard` (`KnowledgeDock.tsx:185-259`)
shows a "view run" affordance when the finding's `run_id` is present,
opening the same detail view for that run. The door fetches the detail
by run id independently of list membership: a run outside the loaded
200, hidden by the active analysis filter, or unreachable while the
list fetch fails still opens — in the history section, without changing
the filter; closing the detail returns to the list as it was. Detail
selection is therefore not only an expanded row; it can outlive list
membership (section 11). Whether suggestion cards get
the same door depends on whether their read already carries the linkage
without a backend change — checked during implementation; if it does
not, the door ships on findings only and the gap is recorded, not papered
over with new backend scope.

**States and errors.** 404 on a run id (stale link) renders the dock's
error face inside the detail, not a page failure; a failed list fetch
degrades only this section — check, findings, entities and extraction
keep working. Polling is not introduced: runs are historical records,
and the existing job lanes already refetch findings on settle
(`KnowledgeDock.tsx:524-539`); the history refetches with the dock's
normal query invalidation where the hooks already provide it.

## 6. Data and code shape

- New query hooks beside the dock's existing ones in
  `app/capabilities/knowledge/web/knowledgeQuery.ts` (runs list per
  novel + analysis filter; run detail per id), over the generated client
  (`web/lib/api/client.ts`) and the shell query seam, following the
  existing hook conventions there. Types come from the generated schema;
  no hand-rolled wire types.
- The section and its components live in the capability's `web/` folder
  with the dock (standing rule 1: one capability, one folder). No new
  route file, no registry change, no `capability.yaml` change.
- i18n: new keys in `app/capabilities/knowledge/web/i18n/{de,en,fr}.json`
  (dock keys today at `en.json:87-125`), same keys in every catalog,
  sorted (standing rule 5). Help: `knowledge-dock.md` gains the history
  section; `docs/user/guide.md` entries at :144/:328 are updated in the
  same seam.
- `docs/features/INDEX.md:91` flips `backend` → the shipped state in
  the implementation change; screenshots stay as-is unless the owner asks.

## 7. Design round (Stitch first)

Stitch is the sole design authority (`AGENTS.md`). No runs draft exists,
so the first task of the plan is a Stitch round in the existing knowledge
context (`docs/design/stitch/screens/knowledge/`): list face, detail
face (outcome, sources, calls, findings), and the finding-card door —
framing the narrow-panel constraint honestly (stacked rows, no wide
tables). The owner picks the direction; the port then follows the
approved screen. The gap ledger
(`docs/design/stitch/gaps/2026-11-19-knowledge.md`) gains its runs row
in that round.

## 8. Tests and verification

Standing rule 2: evidence through the real UI, backend and database.

- Component tests in `KnowledgeDock.test.tsx` (today 1,741 lines; runs
  describes beside the findings/check/extraction blocks): list rendering
  from fixture payloads, analysis filter, cap/truncation note, detail
  open (outcome by kind, sources, calls, findings refs), null-figure
  faces, empty and outage faces, and the finding-card door. Mocked
  payloads follow the `test_runs.py` shapes; i18n parity and the a11y
  floor describes already in the file must stay green.
- One new E2E leg driving the real dock flow: run a consistency check,
  open the history, assert the run appears with its findings count and
  usage, open the detail and assert findings references and no prompt
  text, then open the run from the finding card. It extends the evidence
  leg's helpers (`e2e/test_evidence_e2e.py:296-353`) or stands as its own
  file in `app/capabilities/knowledge/e2e/` — builder's call, same folder.
- Gates per `AGENTS.md`: `just test-file` for the inner loop, the
  capability E2E, and `just verify` for the touched suites (heavy gates
  via `heavy-slot`). A gate counts only when its output was read.

## 9. Task shape (Lane A)

One seam, one task, one commit: the surface, the code it touches and the
E2E leg that proves it land together — Stitch round first (owner picks
the direction), then section + detail + finding door + i18n/help/INDEX +
component tests + E2E leg as the implementation task, one implementer
and one reviewer, then the whole-branch review. If the Stitch/build step
proves the 200-cap list insufficient for a real novel, keyset paging
becomes a scoped backend addition decided at that point (D3) — it does
not silently join this task.

## 10. Decisions

- D1 — Placement: fifth section in the existing knowledge dock
  (approach A, section 3). No new route or tab.
- D2 — Second door: the finding card links to the run detail when the
  payload carries `run_id`; same view as the history's detail. No
  finding detail page.
- D3 — List paging: single fetch at the 200 cap with an honest
  truncation note; keyset paging only if the built screen proves the
  need (2026-12-12 D7 gate), decided then, never assumed now.
- D4 — Honest data: sources shown as served (id/hash/chars, no invented
  titles); unrecorded usage figures shown as unrecorded, never 0.
- D5 — Stitch first: design round and owner pick precede the port; the
  approved screen is the visual authority for list, detail and door.
- D6 — Read-only surface: no re-run/retry/cancel actions in the history.

## 11. What's left to the builder

Settled here as the coordinator's calls unless the Stitch round says
otherwise:

- Detail presentation default: expands inline below the row, one open at
  a time, inside the dock section. Stitch owns the visuals within the
  narrow panel; routes and data do not change.
- Findings-reference click: scroll the card into view with a transient
  highlight; missing card renders the reference as text.
- Suggestion-card door: included only if the existing read already
  carries the run linkage; otherwise findings only, gap recorded.
- Exact `analysis` filter values and outcome-dict keys: read from
  `test_runs.py` fixtures and the generated schema during implementation.
- E2E file placement (extend evidence leg vs. own file) and test naming,
  following the folder's existing conventions.
- Whether the history query joins existing dock invalidations or stands
  alone — either way, no polling loop is introduced.
- Finding-card door vs. list membership (builder check 2026-12-15,
  coordinator's call): the door fetches the detail by run id
  independently of the loaded list — outside the 200 cap, behind the
  active filter, or while the list fetch fails. The detail renders in
  the history section, the filter is untouched, closing returns to the
  list as it was.
- Empty face (builder check 2026-12-15, coordinator's call): one neutral
  wording for "no runs recorded yet"; the reads offer no signal between
  a new novel and a pre-record one, so no backend signal is added and
  the face claims neither.
- Extraction row count (builder check 2026-12-15, coordinator's call):
  rows show the kind's result count with the kind's label — findings for
  a check, suggestions for an extraction (from `outcome.suggestions`);
  never a bare 0 findings count on an extraction row.

Anything else the build finds underspecified stops and returns as a
question; a wrong guess that changes what gets built is not the
builder's to make silently.