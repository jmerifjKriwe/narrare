# Phase 2.8 Stats and cost — design

Date: 2026-12-12. Lane: A (new read endpoint, new user-visible surface,
`AGENTS.md:114-117`). Contract: `ROADMAP.md:129` — "One read endpoint over
the model-call audit; the activity read already exists, and Phase 1 gives
it a surface"; unlocks "Cost view, per-task spend". Status of the
2026-11-09 LLM-usage-view spec this design supersedes: Proposed, never
executed. This document is the planning record for the contract; the
implementation plan is
`docs/superpowers/plans/2026-12-12-phase2-28-stats-and-cost.md`. No code
is written by this planning step (which itself lands as a `chore(docs)`
commit containing only this design and its plan — that commit is the
planner's, not a task in the plan). Owner decisions O1–O6 below were
settled on 2026-12-12 exactly as recommended here; that settlement is
not an implementation release. Refreshed 2026-12-14 against merged main
(`b478c6d92`): moved facts only, O1–O6 unchanged.

## Intent and why

Every model call already leaves a user-scoped audit row — priced when
reported usage and the catalog permit, unpriced (NULL) otherwise — and
the writer has run since Phase 1. What no surface answers is the owner's
plain question: *what did my AI use cost, which task spent it, and on
which model?* The data exists; the read does not. `docs/features/INDEX.md:196`
registers exactly that as STATS-002 ("What the model calls cost, per task
and model", state `idea`, phase `2`), and `ROADMAP.md:219` carries the
same gap as design debt ("Stats — A cost and usage view — Contract 2.8").
2.8 closes it with the smallest thing that answers the question: one
user-scoped aggregate read over `llm_calls`, and one settings surface
that renders it. Per-token and per-call detail already exist as rows;
2.8 adds no recording.

## Goals

- One read endpoint over the model-call audit (`llm_calls`), scoped to
  the requesting user, returning totals plus per-task and per-model
  aggregates for a selectable period.
- Money shown as recorded: `cost_usd` is already written per call from
  the vendored catalog, so the read sums recorded prices and reports
  how many calls carry none. Tokens stay split input/output.
- A Cost view in Settings (the "Cost view" the contract unlocks),
  reachable from the settings hub, showing totals, the per-task table
  ("per-task spend"), the per-model table, and the period switch.
- A green settings E2E leg proving the populated page, the period
  filter, and the empty state (rule 2); user scoping (rule 4) is
  proven by the backend test seeded with a second user, since the
  joined page path cannot show another user's rows to begin with.
- The stale records corrected in the same wave: the 2026-11-09 spec's
  false premises (below), and the Phase-1 "no surface shows activity"
  claim in `ROADMAP.md:91-92` (INDEX already corrected STATS-001 to
  `live` upstream; the ROADMAP text and its exit residue at `:111-113`
  still lag).

## Non-goals

- No per-call list, drill-down, or export; no prompt/response text ever
  leaves the audit through this surface (the 2026-11-09 spec's non-goal,
  kept).
- No new recording, table, retention, or pricing configuration. Prices
  stay the vendored catalog's, written at call time.
- No charts, sparklines, period-over-period comparison, or daily time
  series in this wave; time enters only as the period filter.
- No join to runs (`job_id`/`run_id` values) or to novels. The contract
  scopes the read to the audit; 2.1's run query is a different read.
- No second stats surface. The Shelf banner's statistics door (now a
  link to the writing statistics page) and the writing-activity surfaces
  are not rewired by this contract (owner decision O6).

## Anti-goals

- Not a billing system: no budgets, alerts, caps, or per-user price
  editing. A price the catalog does not know stays visibly unpriced,
  never estimated into existence.
- Not a generic analytics product: no aggregation language, no
  user-defined groupings, no dashboard framework.
- Not a merge of writing activity and model spend into one blended
  "stats" number or endpoint (see the delimitation below).

## Constraints — the nine rules (`docs/_shared/CONSTRAINTS.md`)

1. **One capability is one folder.** The read is kernel machinery over a
   kernel table, so it belongs in `app/kernel/llm/` beside the writer,
   mounted beside the jobs router — the precedent `app/kernel/jobs/router.py:1-8`
   states for exactly this shape. The page belongs to `settings`; it
   imports the kernel only through the generated client, never another
   capability.
2. **Done only with a green E2E.** The settings E2E grows a usage leg:
   real UI, real backend, real database. The only fake permitted is the
   LLM provider kind `fake` under `NARRE_ALLOW_FAKE=1`, should the leg
   drive a call instead of seeding audit rows.
3. **No side effect in the request path.** The endpoint is a pure read
   inside the request's own transaction; nothing is recorded, queued,
   or scheduled.
4. **Every user-owned row carries `user_id`.** `LlmCall` is `UserOwned`
   (`app/kernel/llm/models.py:221`); the query goes through a
   `ScopedRepository[LlmCall]` subclass so scoping is structural, and
   the tests seed a second user and assert absence.
5. **English in code, user-visible text in every catalog.** Page keys in
   the settings capability catalogs (`app/capabilities/settings/web/i18n/{en,de,fr}.json`),
   the hub label in the shared catalogs (`i18n/*.json`); sorted, same
   keys, all locales.
6. **Evidence or explicit user origin for newly accepted statements.**
   The cost semantics below are evidence from the writer and catalog
   code, cited by line; the owner decisions are this document's record
   of where evidence runs out.
7. **Prompt and schema version are mandatory metadata for new
   analyses.** Not triggered: 2.8 adds no analysis.
8. **A model or method change needs a versioned gold set.** Not
   triggered: no model or method changes.
9. **Quality is measured before adoption.** Not triggered as a quality
   gate; the verification plan below instead measures the read against
   a seeded audit before the page is called done.

Plus Lane A (`AGENTS.md:114-117`): design doc, plan, one implementer and
one reviewer per task, one whole-branch review, a new E2E leg. And the
Git rules: conventional commits, `User-visible:` lines for `feat`, and
the docs-only commit for this planning step as `chore(docs)`.

## IST-Stand (measured 2026-12-12; refreshed 2026-12-14 against main `b478c6d92`)

Three premises in the starting brief and the older records do not
survive measurement; they shape the design, so they are stated first.

1. **The settings capability is split, and nothing in it reads usage.**
   At planning time the router was 1,143 lines; since then it became a
   54-line facade (`app/capabilities/settings/router.py:49-54`) composing
   five sub-routers, each `APIRouter(prefix="/api/settings")` in its own
   `*_routes.py` (`settings_routes.py:18`, `models_routes.py:22`,
   `providers_routes.py:30`, `assignments_routes.py:23`,
   `embedding_routes.py:41`); `schemas.py` (145 lines) and
   `models_service.py` (52 lines) are likewise re-export/composition
   facades over `*_schemas.py` and mixin modules. There is still no
   usage route in any of them — but any design that assumes an empty
   (or a monolithic) router misplaces the work.
2. **The activity read has surfaces — and since the refresh, a dedicated
   writing-statistics page.** `ROADMAP.md:91-92` still says no surface
   shows `GET /api/writing/activity`, and the Phase-1 exit (`:111-113`)
   still counts that loose door open; both lag the tree (the ROADMAP
   itself defers to INDEX on disagreement, `ROADMAP.md:8-10`). The Shelf
   banner renders the live aggregate, the shelf streak chip and the
   explorer daily ring read the same query — now capability-local at
   `app/capabilities/writing/web/writingQuery.ts:43-55` (the shell's
   `web/lib/query.ts` is a re-export facade since the split) — and the
   banner's statistics door is now a link to the writing statistics
   page (`ShelfBanner.tsx:28-29` comment, `:236` link; route
   `/statistics` at `app/capabilities/writing/web/routes.tsx:85-93`,
   in the route tuple at `:135`; E2E door test
   `app/capabilities/writing/e2e/test_statistics_e2e.py:76-92`). INDEX:195
   accordingly marks STATS-001 `live`. What remains true for 2.8: the
   statistics page shows writing output (words), never model spend —
   no cost surface exists anywhere.
3. **Calls are already priced.** The 2026-11-09 spec (and the stale
   comment at `app/kernel/llm/models.py:260`) say `cost_usd` stays NULL
   until a catalog prices it. Today the vendored catalog prices calls:
   `compute_cost` (`app/kernel/llm/catalog.py:223-255`) is called by the
   one writer (`app/kernel/llm/audit.py:110-116`), a priced remote call
   is pinned at `cost_usd == 0.033`
   (`app/kernel/tests/test_llm_audit.py:235`), fake and local calls are
   `0.0`, and unknown prices stay NULL — never 0. "Tokens only, no
   cost" is therefore no longer a necessity; it is a choice the owner
   may still make (O2), but not for the 2026-11-09 reason.

What stands, verified:

- **The audit table.** `LlmCall(UserOwned)`, `llm_calls`,
  `app/kernel/llm/models.py:221-275`: `user_id` (`:238`), `novel_id`,
  `profile_id`, `job_id`, `run_id` as plain values without FK (`:242-250`,
  "a log row outlives its novel/profile"), `task_key` (`:253`),
  `prompt_key`, `provider_kind`, `model`, nullable `input_tokens` /
  `output_tokens` (`:258-259`), nullable `cost_usd` (`:261`),
  `latency_ms`, `status` (`ok`/`error`, `:36-39`), `error_code`,
  `prompt_text`/`response_text`, `truncated`, `created_at`. No
  relationships. One index:
  `ix_llm_calls_user_id_profile_id_created_at` (`:231-233`).
- **One writer.** `record_call` adds to the caller's session and never
  commits (`app/kernel/llm/audit.py:1-6,46-118`); `audited_stream`
  writes through its own shielded session (`:121-204`). Tokens are the
  provider-reported `Usage` (`app/kernel/llm/contract.py:138`);
  absent usage stores NULL tokens, never an estimate.
- **Prices are catalog-only.** `ModelInfo` price fields
  (`app/kernel/llm/catalog.py:47-57`), snapshot parsed once per process
  (`:30,85-105`), lookup tiers where "prices and capabilities are the
  catalog's or nobody's" (`:154-191`). No price fields exist on
  `ProviderProfile` (`app/kernel/llm/models.py:149-173`) or in any
  settings schema; `ModelRead` exposes `in_catalog` and failure marks but no price field
  (`app/capabilities/settings/provider_schemas.py:123`,
  `in_catalog` at `:148`). Past costs stay as
  recorded (evidence-based-AI spec history:
  `docs/superpowers/specs/2026-11-04-provider-presets-and-model-profiles-design.md:81-83`).
- **No aggregate read exists.** `app/kernel/llm/` has no `router.py`
  and no `usage.py`. The app mounts capability routers plus the jobs
  and updates kernel routers only (`app/api/main.py:207,213-214`); the
  generated OpenAPI (`web/lib/api/openapi.json`) carries no
  llm-calls/usage/cost path. The one internal audit read is
  `ModelService._last_failure` — newest status/error per profile for
  the failure mark (`app/capabilities/settings/models_crud.py:335-358`,
  select at `:350-352` — the model service is a 52-line facade since the
  capability split), never tokens or cost.
- **The settings surface today.** Two routes, `/settings` and
  `/settings/ai-regeln` (`app/capabilities/settings/web/routes.tsx:39-69`);
  the shell-owned hub chrome has exactly three items (`/settings`,
  `/settings/ai-regeln`, `/settings/prompts`,
  `web/components/SettingsHub.tsx:31-39`), labels in the shared catalogs.
  Capability-local strict query seams are the precedent
  (`app/capabilities/settings/web/aiRulesQuery.ts:1-6` — "only this
  surface reads them, so they do not join the shell's shared seam").
  The 2026-11-09 spec's `SettingsLayout.tsx`/`CLUSTERS` route
  (`2026-11-09-llm-usage-view-design.md:135-140`) no longer exists.
- **The 2026-11-09 spec, still Proposed** (`:3-5`), never executed (no
  usage module, endpoint, page, or report in the tree). Its durable
  parts — user-scoped aggregation semantics, `days ∈ {0,7,30,90}`,
  totals-from-groups invariant, the prompt-text exclusion — this
  design keeps; its false premises — cost excluded because NULL,
  the "only a single-column index exists" premise at `:119-124` (false
  since issue #749 replaced it with the composite above — which does not
  index `created_at` without `profile_id`, so a dedicated index remains
  a live option, O5), the CLUSTERS frontend home — are replaced. Its companion plan
  (`docs/superpowers/plans/2026-11-09-llm-usage-view-plan.md`) is
  evidence of shape, not to be executed.

### Delimitation against the writing-activity read

|  | Writing activity (exists) | This contract (2.8) |
|---|---|---|
| Endpoint | `GET /api/writing/activity?days=` (`app/capabilities/writing/novels_routes.py:161-176`) | `GET /api/llm-calls/summary?days=` (new) |
| Source | `daily_words`: net prose words per novel per day (`app/capabilities/writing/models.py:26`, `daily_words_repository.py:20-66`) | `llm_calls`: one row per provider call (`app/kernel/llm/models.py:221-275`) |
| Unit | words/day, streak, weekly average, today vs. goal, per-book series (`novels.py:283`, `schemas.py:373,396`) | calls, errors, input/output tokens, recorded USD per task/model |
| Dimensions | date only | `task_key`, `model`, `provider_kind`, period |
| Surface | `/statistics` writing page (`web/routes.tsx:85-93`) | `/settings/usage` page (new, O1) |
| Owner | writing capability | kernel (read) + settings (surface) |

They share only the shape "user-scoped grouped read over a window".
Neither substitutes for the other; the contract line itself separates
them ("the activity read already exists", `ROADMAP.md:129`). No code,
schema, or surface is shared between them in this wave.

## Approaches considered

### A — Kernel summary endpoint + dedicated settings page (recommended)

New `app/kernel/llm/usage.py` (scoping + aggregation) and
`app/kernel/llm/router.py` (one route), mounted beside the jobs router
in `app/api/main.py:213-214`. One endpoint,
`GET /api/llm-calls/summary?days=`, answers totals, `by_task`, and
`by_model` in one payload. The settings capability gains a hub page
(e.g. `/settings/usage`) with a capability-local query seam over the
generated client, period switch, and the two tables. *For:* matches
the jobs-router precedent for shared kernel reads; the read stays
reusable by later surfaces (the evidence/run foundation already
defers run reads toward this contract's neighbourhood,
`docs/superpowers/specs/2026-12-01-evidence-run-foundation-design.md:618,1027-1028`);
the read sits beside the table it reads; the surface gets the
hub prominence "Cost view" implies. (The growth argument changed
shape with the capability split — the settings router is now a 54-line
facade — but the kernel home still wins on reuse and ownership.) *Against:* a new kernel file pair
and one mount line; the hub grows a fourth item.

### B — Settings-capability endpoint + panel inside AI rules

`GET /api/settings/usage` as a new `*_routes.py` + `*_schemas.py` pair
inside the settings capability, service delegating to the same kernel query; the view renders as a section
beside System-Diagnose on `AiRulesPage` (the `diagnoseSection.tsx`
precedent — it already reads audit failure state). *For:* no new
mount in `main.py`, no hub change; smallest diff. *Against:* spend
history mixes into a configuration-and-diagnostics page that is
already the longest settings surface; a period filter and two tables
fit it poorly; discoverability is low precisely where the contract
promises a "Cost view"; the endpoint then lives under a capability
that does not own the table, inviting the next kernel read to
duplicate the pattern in the wrong place.

### C — One unified stats endpoint (activity + audit) — rejected

A single `/api/stats` merging writing activity and model spend.
*Rejected on structure, not taste:* merging requires either the kernel
to read the writing capability's `daily_words` table or one capability
importing another — both violate rule 1 (one capability is one folder;
imports point `api → capabilities → kernel`,
`docs/_shared/CONSTRAINTS.md:75-76`). It would also force two
unrelated units (words, USD) into one payload and one surface,
blurring the delimitation the contract draws. The two reads coexist;
they do not merge.

Also considered and rejected: a per-call list endpoint with filters
(raw rows invite prompt/response exposure and pagination machinery the
contract does not ask for — "one read endpoint" over aggregates, per
`ROADMAP.md:129` and INDEX:196 "per task and model").

## Recommended design (approach A; O1–O6 settled 2026-12-12 as recommended)

**Endpoint.** `GET /api/llm-calls/summary?days=30` in
`app/kernel/llm/router.py`, following `app/kernel/jobs/router.py`:
prefix `/api/jobs` is the pattern, `SessionDep`/`UserDep` via
`get_session`/`current_user_id`, schemas beside the route. `days` is a
`Literal[0, 7, 30, 90]` query parameter (other values → 422), default
30; `0` means all time.

**Query.** `app/kernel/llm/usage.py` holds a
`ScopedRepository[LlmCall]` subclass and one `summarise` function.
Semantics, stated once (carried from the 2026-11-09 spec §4.1, which
got these right):

- Scope: only the requesting user's rows (rule 4, structural).
- Period: `created_at >= now(UTC) - days`, cutoff computed in Python;
  `days=0` adds no bound.
- Errors: `count(*) FILTER (WHERE status = ERROR)`.
- Tokens: `sum` per group; a group whose rows are all NULL yields
  `null`, never `0`; input and output never summed together.
- Cost: `sum(cost_usd)` over non-NULL rows only; a group with no priced
  row yields `null`, never `0`. Every group also reports
  `priced_calls` and `unpriced_calls` so the reader sees coverage, not
  just a number. A group of priced-at-zero rows (fake/local) sums to
  `0.0` with `unpriced_calls = 0` — a real zero, distinguishable from
  unknown.
- Ordering: `calls DESC`, then the group key ascending.
- Totals: summed in Python from the grouped rows, so
  `sum(by_task.calls) == totals.calls` holds by construction; token
  totals are `null` only when every group is `null`.
- Empty period: `by_task: []`, `by_model: []`, totals zero with token
  and cost totals `null`.
- The query never selects `prompt_text`/`response_text`.

**Response shape.**

```json
{
  "period_days": 30,
  "totals":    {"calls": 42, "errors": 3, "input_tokens": 120000,
                "output_tokens": 80000, "cost_usd": 1.234567,
                "priced_calls": 40, "unpriced_calls": 2},
  "by_task":   [{"task_key": "writing.continuation", "calls": 20,
                 "errors": 1, "input_tokens": 60000, "output_tokens": 40000,
                 "cost_usd": 0.9, "priced_calls": 20, "unpriced_calls": 0}],
  "by_model":  [{"model": "…", "provider_kind": "…", "calls": 15,
                 "errors": 2, "input_tokens": 45000, "output_tokens": 30000,
                 "cost_usd": 0.334567, "priced_calls": 13, "unpriced_calls": 2}]
}
```

**Surface.** A settings page at `/settings/usage`: lazy route in
`app/capabilities/settings/web/routes.tsx` beside the two existing
routes, a fourth `SettingsHub` item (`web/components/SettingsHub.tsx`,
shared-catalog label `shell.hub.usage`), a capability-local strict
query seam (`usageQuery.ts`, key outside the `["settings"]` prefix per
the `aiRulesQuery.ts` precedent), and `UsagePage.tsx`: period switch
(7/30/90/all), totals row in `<tfoot>`, the per-task table (task,
calls, errors, input/output tokens, cost, unpriced mark where
applicable), the per-model table (model, provider kind, same measures),
and loading/error/empty states with their own texts. Keys
`settings.usage.*` in the settings catalogs; the page reuses the
settings table patterns, no new component system. No Stitch round is
planned: the page is a table in an established chrome, unlike drafted
feature surfaces — but see O1.

**Copy (key set).** The implementer invents no strings; this table is the
key set, in en/de/fr, sorted into the catalogs named above (the formal
German overlay needs no entry where both registers read identically —
the implementer confirms by reading, as the 2026-11-09 spec §4.5 required):

| Key | en | de | fr |
|---|---|---|---|
| `shell.hub.usage` | Usage | Nutzung | Utilisation |
| `settings.usage` | Usage | Nutzung | Utilisation |
| `settings.usage.period` | Period | Zeitraum | Période |
| `settings.usage.last7` | Last 7 days | Letzte 7 Tage | 7 derniers jours |
| `settings.usage.last30` | Last 30 days | Letzte 30 Tage | 30 derniers jours |
| `settings.usage.last90` | Last 90 days | Letzte 90 Tage | 90 derniers jours |
| `settings.usage.allTime` | All time | Gesamt | Depuis le début |
| `settings.usage.byTask` | By task | Nach Aufgabe | Par tâche |
| `settings.usage.byModel` | By model | Nach Modell | Par modèle |
| `settings.usage.task` | Task | Aufgabe | Tâche |
| `settings.usage.model` | Model | Modell | Modèle |
| `settings.usage.provider` | Provider | Anbieter | Fournisseur |
| `settings.usage.calls` | Calls | Aufrufe | Appels |
| `settings.usage.errors` | Errors | Fehler | Erreurs |
| `settings.usage.inputTokens` | Input tokens | Eingabe-Tokens | Tokens d'entrée |
| `settings.usage.outputTokens` | Output tokens | Ausgabe-Tokens | Tokens de sortie |
| `settings.usage.cost` | Cost (USD) | Kosten (USD) | Coût (USD) |
| `settings.usage.unpriced` | Unpriced calls | Nicht bepreiste Aufrufe | Appels non tarifés |
| `settings.usage.total` | Total | Gesamt | Total |
| `settings.usage.costNote` | Costs cover priced calls only; unpriced calls are counted separately. | Kosten gelten nur für bepreiste Aufrufe; nicht bepreiste Aufrufe werden gesondert gezählt. | Les coûts ne couvrent que les appels tarifés ; les appels non tarifés sont comptés séparément. |
| `settings.usage.empty` | No calls in this period. | In diesem Zeitraum wurden keine Aufrufe aufgezeichnet. | Aucun appel sur cette période. |
| `settings.usage.error` | The usage summary could not be loaded. | Die Nutzungsübersicht konnte nicht geladen werden. | Le résumé d'utilisation n'a pas pu être chargé. |

**Index.** No schema change in the recommended shape. The existing
composite (`user_id, profile_id, created_at`) leads with `user_id`, so
the summary scans only the caller's slice; under ADR-101 (one user per
instance) that slice is the author's own call volume. Adding
`(user_id, created_at)` would tax every audit write (the hot path) for
a read-side gain nobody has measured. The measurement belongs to the
verification plan; the index returns as its own migration decision if
the numbers demand it (O5).

## Owner decisions

Each decision is the owner's; the recommendation is this design's. The
plan is written against the recommendations — a contrary decision
reopens the named section before implementation, it does not silently
drift.

- **O1 — Surface home and shape.** (a) Dedicated hub page
  `/settings/usage` with period switch and both tables — **recommended**;
  it is the "Cost view" the contract unlocks, uses the hub precedent,
  and keeps AI rules a configuration page. (b) Panel inside AI rules
  beside Diagnose: smaller diff, poorer fit and discoverability
  (approach B). (c) Section on the general settings page: wrong
  neighbourhood — spend is AI-configuration evidence, not profile.
  Sub-question: route spelling `/settings/usage` (2026-11-09 precedent)
  vs. a German `/settings/nutzung` beside `/settings/ai-regeln`.
- **O2 — Money.** (a) Show recorded `cost_usd` sums with priced/
  unpriced coverage per group — **recommended**; the prices are
  already recorded truth at call time, NULL stays visibly unpriced,
  fake/local zeros stay real zeros. (b) Tokens only, no money: simpler
  and currency-free, but then the surface cannot be a cost view and
  ROADMAP:129's "per-task spend" goes unanswered. (c) Re-price
  unpriced rows at read time from the current catalog: rewrites
  history, contradicts "costs of past calls stay as recorded", and
  makes the page disagree with the audit. (d) Editable price fields on
  provider profiles: a second price truth beside the vendored catalog,
  stale by construction; rejected unless the owner wants manual
  pricing as a feature of its own.
- **O3 — Aggregations shown.** (a) Totals + by-task + by-model tables,
  period filter only — **recommended**; matches INDEX:196 ("per task
  and model") and the unlocks ("per-task spend"). (b) Totals + by-task
  only (the 2026-11-09 scope, plus cost): smaller, but the per-model
  question ("which model is expensive?") is half the point of a cost
  view. (c) Plus a daily series/charts: deferrable without loss; adds
  a third grouping, chart chrome, and empty-series states to a wave
  whose contract is one read endpoint.
- **O4 — Endpoint home.** (a) Kernel `GET /api/llm-calls/summary`
  mounted beside jobs — **recommended** (approach A). (b) Settings
  `GET /api/settings/usage` (approach B's backend half): defensible if
  O1(b) wins, weaker as a reusable read.
- **O5 — Index.** (a) No schema change; measure first —
  **recommended**. (b) Add `(user_id, created_at)` with a migration in
  this wave (the 2026-11-09 D3, revisited): costs a write-side index
  on the audit hot path and the migration gate, justified only by a
  measured scan problem. (Single head now `673054bb2970`: 2.1's
  `(user_id, run_id)` / `(user_id, job_id)` audit indexes
  (`models.py:235-236`) were present in the measured schema but inert
  for this query — `summarise` filters by user and `created_at` and
  groups by task/model, so neither index serves it; a 2.8 revision
  would revise `673054bb2970`.)
- **O6 — Neighbour surfaces.** (a) Leave the Shelf banner's statistics
  door — now a link to the writing statistics page — and writing
  activity untouched — **recommended**; the usage page is a cost view,
  not the writing-statistics page that door promises, and wiring it
  would blur the delimitation. (b) Point the
  door at `/settings/usage`: honest only with relabelled copy, and it
  makes a writing surface vouch for an AI-cost page.

## Touched surfaces (implementation wave)

- **Schema:** none recommended (O5a). If O5(b): one Alembic revision
  plus the model index; migration gate
  (`app/kernel/db/tests/test_migrations.py`) proves replay equals
  models.
- **Backend:** create `app/kernel/llm/usage.py`,
  `app/kernel/llm/router.py`; modify `app/api/main.py` (one import, one
  `include_router` beside `:213`); tests in
  `app/kernel/tests/test_llm_usage.py` (new), alongside the existing
  `test_llm_audit.py`.
- **Generated:** `just generate` refreshes `web/lib/api/openapi.json`
  and the TS client/types; committed, never hand-edited.
- **Frontend:** create `app/capabilities/settings/web/UsagePage.tsx`
  (+ test) and `usageQuery.ts`; modify `routes.tsx` (lazy route),
  `web/components/SettingsHub.tsx` (fourth item), settings i18n
  en/de/fr (`settings.usage.*`), shared i18n en/de/fr (`shell.hub.usage`).
- **E2E leg:** new settings usage case under
  `app/capabilities/settings/e2e/` proving populated page, period
  switch, empty state, and axe (rule 2); second-user absence is
  asserted in the kernel test (rule 4).
- **Records (same wave):** `docs/features/INDEX.md` — STATS-002
  `idea` → `live` (STATS-001 already became `live` upstream with the
  writing statistics page); `ROADMAP.md:91-92,111-113` — close the
  activity loose door in the text (the statistics page exists; the
  Structure view remains the other loose door).

## Dependencies to other Phase-2 contracts

- **2.1 Uniform run:** `llm_calls.job_id`/`run_id` exist
  (`models.py:249-250`), but 2.8 reads none of those columns and does
  not join them in this wave. Its refreshed design (branch
  `feat/phase2-21-uniform-run`, §9) proposes that 2.8 lift 2.1's
  standalone `usage_for_run(session, user_id, run_id, job_id)`
  aggregation unchanged so both contracts share one NULL-cost reading.
  Verified against that branch (2026-12-14): the *shape* is compatible
  (standalone kernel-table read, `user_id` filter in every clause), the
  *arithmetic* was not — 2.1 §6.3 makes a whole figure NULL when any
  counted call lacks it, while settled O2 here sums the non-NULL rows
  and reports priced/unpriced coverage. **Alignment settled by the
  owner 2026-12-14 (card p2-null-alignment): O2 governs the shared
  aggregation.** At 2.8 build time, 2.1's `usage_for_run` is
  expanded/parameterized to the O2 semantics (known sums + coverage
  numbers); until then, 2.1's runs-read keeps its current behaviour in
  flight. The O5 index re-check below is unchanged by this alignment.
  2.1 §7 also
  proposed `(user_id, run_id)` / `(user_id, job_id)` indexes revising
  head `bed4cdecd2b1`; 2.1 has landed with them (single head now
  `673054bb2970`). They were present in the measured schema but inert
  for this query, which filters by user and `created_at` and groups by
  task/model. The
  evidence spec's deferral of a runs/stats read to
  2.8 (`2026-12-01-…:618,1027-1028`) is honoured by keeping the read
  reusable, not by expanding scope.
- **Phase 1 (landed, plus the writing statistics page):** the settings
  hub, the generated client seam, and the activity/statistics surfaces
  2.8's page sits beside — a different surface for a different unit
  (words, in writing; spend, in settings).
- **2.2–2.7, 2.9, 2.10:** no dependency in either direction
  (`ROADMAP.md:120-131`); task keys are free text, so new tasks from
  later contracts appear in the per-task table without a migration.
- **Phase 3 wave 8 ("Series and stats", `ROADMAP.md:165`):** the likely
  consumer of a fuller statistics surface; 2.8 deliberately ships the
  table-shaped read it can build on.

## Risks and later verification plan

- **Misleading money.** A summed USD figure over partly unpriced rows
  reads as a total it is not. Mitigation: priced/unpriced coverage in
  every group and totals (the response shape above), UI copy that
  names unpriced calls, and a test pinning a mixed group (priced +
  NULL + fake-zero) to its exact sums.
- **NULL means three things.** Unpriced, unreported tokens, and
  genuinely zero are distinct states the columns already encode
  (NULL vs. 0.0, `catalog.py:223-255`); the aggregation must not
  collapse them. Totals invariant and per-group null rules are tested
  directly.
- **Two NULL-cost readings (2.1 vs. settled O2) — settled.** 2.1 §6.3
  (per-run: any unreported figure nulls the sum) and O2 (per-period:
  sum priced rows, report coverage) answer different questions, and
  2.1 §9 proposed one shared reading. **Owner decision 2026-12-14: O2
  governs the shared aggregation** — at 2.8 build time `usage_for_run`
  is expanded/parameterized to known sums plus coverage numbers, and
  until then 2.1's runs-read keeps its current (strict) behaviour in
  flight (Dependencies).
- **Audit growth vs. the existing index.** Unmeasured. The
  verification plan seeds a large audit slice (tens of thousands of
  rows for one user, a second user's rows beside them) and times the
  summary before/after; only a measured problem reopens O5.
- **Task keys are free text.** A capability can mint a new `task_key`
  any time; the table grows a row, no migration. Accepted — the
  intended shape since 2026-11-09 §6.
- **A fourth hub item's precedent.** The hub has had three items since
  W8; a fourth changes shell chrome and shared catalogs. Small, but it
  is the kind of change the hub comment (`SettingsHub.tsx:1-19`)
  governs: door and surface land together, never a door to nowhere.

Later verification (the implementation wave's gates, per `AGENTS.md:28-32`):
`just test-file app/kernel/tests/test_llm_usage.py` (aggregates,
scoping against a second user, periods, empty, NULL tokens, unpriced
and fake-zero costs, invalid `days` → 422);
`just test-frontend` (page states, period refetch);
`just test-e2e settings` incl. the new usage leg (title, hub
`aria-current`, tables, period switch refetch, empty state,
`assert_accessible`); period exclusion of old rows is proven by the
backend period test, not claimed by the E2E;
`just generate` + `just check-generated`; `just check`; `just build`;
and `just verify` on the touched suites before the branch is called
green. A gate counts only when its output was read.

## Size estimate

One small Lane-A wave: 2 implementation tasks (each a vertical slice —
endpoint + page + E2E leg together) plus a whole-branch verification
task. Hand-edited surface: 2 new backend files, 1 mount edit, 1 new
backend test file; 3 new frontend files (page, query seam, page test),
2 edited frontend files (routes, hub), 6 i18n files (3 settings + 3
shared), 1 new E2E file — roughly 600–800 changed lines excluding
generated files. No migration in the recommended shape. This is the
smallest contract in Phase 2 by design: the writer, the prices, the
hub, and the client seam all already exist.