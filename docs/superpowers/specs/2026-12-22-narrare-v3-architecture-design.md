# Narrare v3 — product and AI architecture

2026-12-22 · **Approved by the owner** · baseline `1bfa34e43`.
Architecture numbering is independent of product releases. This is the
target architecture and supersedes [v2](2026-10-21-narrare-v2-architecture-design.md).
The implementation baseline predates this decision. Adoption changes no running behavior.

## Purpose and decisions

An author can develop a character, approve the result, ask how it fits the
manuscript and resume the conversation later. Direct entry uses the same
specialist. Commands, help and Narratrix can describe the same operation
without each maintaining a separate definition. A plain writing task stays
cheap. Losing a connection must never force an author to guess what was saved.

**Owner decisions.** Adopt Pydantic AI for language-model execution and retire
equivalent custom machinery once its guarantees are covered. Support a
product-wide catalog, automatic and explicit specialist selection in one
conversation, configurable specialist profiles and bounded multi-step work.
Provide sensible defaults, overrides and visible consequences. Reuse versioned
analysis results on demand. Support personal, universe, series and novel
knowledge, explicit and inferred memories, including discarded ideas, and
voluntary community evaluation. Prefer maintainability over sunk investment.

**Additional owner decisions (2026-12-22).** Use decentralized operation
definitions and generated views (§B). Approve bounded work orders and confirm
concrete changes (§D). Allow one foreground dialogue per conversation alongside
multiple background orders (§D). Support explicit scoped exceptions and
review conflicting knowledge (§E).

**Scope.** The following sections define ownership, persistence, defaults
and acceptance criteria for future implementation. This design does
not introduce remote access, arbitrary user code, a public agent endpoint,
a workflow editor, a second store or automatic background reanalysis.
Alternate continuities and pseudonym profiles remain extension cases.

**Alternatives.** Keeping custom adapters and building a tool loop locally
minimizes disruption but duplicates generic execution. A separate workflow
runtime for all work adds another owner for progress and recovery even on
simple requests. The chosen direction uses direct requests and agents from
one library, with durable product state in Narrare. Reconsider a workflow
engine if measured recovery requirements exceed the PostgreSQL worker design.

## A. Product boundaries and retained foundations

Keep the modular monolith, Python/FastAPI, async scoped repositories,
PostgreSQL and pgvector, Vite/React served by the backend, TanStack Router,
TipTap, generated route tables and the generated OpenAPI client. Keep the
single-tenant service and local user identity seam. Every user-owned row and
lookup, including approvals, jobs and runtime profiles, is scoped to the user.
Knowing an ID never grants access. Preserve host, origin, endpoint and key
protections. Local deployment does not authorize an external caller.

Keep `api → capabilities → kernel`. Bind cross-domain use cases at the
application boundary under `app/api/`. Routers delegate immediately. A
coordinator receives narrow operations from owner services and a scoped
transaction. It sequences work in-process. No internal HTTP hops, kernel
imports of specialists, cross-capability imports or general-purpose event bus.
Kernel contracts and mechanisms serve at least two capabilities; keep other
logic local. The shell reaches features through generated views and features
use `@shell/*` for shared browser code.

Chat owns conversation history and interview proposals. Knowledge owns
entities, relationships, review decisions and analysis semantics. Writing
owns scene edits and proposal acceptance. Planning owns timelines and plans.
Settings owns provider configuration. Only owner services write their domain
data. A shared ORM model confers no write authority. The browser owns
presentation, selection, cursor and unsent drafts. Durable decisions survive
a different tab or process.

Preserve [standing constraints](../../_shared/CONSTRAINTS.md) and
[ADRs 100–106](../../architecture/decisions/INDEX.md) subject to the explicit
changes below. Keep reviewed Alembic history with guarded startup and backup;
data movement belongs in jobs. Preserve canonical `scene-prose/2` bytes,
the shared conformance corpus and marker-free text projection. Bind evidence
to versions and quote context; offsets alone cannot identify prose.

## B. Product catalog

A capability owns code. An operation is a stable product action such as
`knowledge.check-consistency`. A specialist is a profile that can use selected
operations. Prompts, model tasks, commands and help topics have their own
identities. Several prompts may share one task; some actions require no model.
Never infer one-to-one mappings from equal strings.

Extend existing generation and capability-local declarations. Preserve
`capability.yaml` for folder facts. Derive a read-only product view from
operation descriptions and existing registries. Bind executable functions
at the API boundary. No hand-maintained master list. Catalog metadata never
contains credentials, executable code or manuscript text.

For exposed operations describe owner, stable ID, contract version, localized
title, purpose and limits, scope, input/result contract, prerequisites and
applicable effects. Distinguish reading, proposing, writing, transmitting data
and spending resources. Link task, prompt, command, help, route and settings
IDs where applicable. Derive facts already present in owner contracts. Retire
IDs explicitly. Old links must never invoke a different meaning.

- Commands: localize, search and check eligibility. Navigation can remain a link.
- Help, onboarding and errors: resolve current scope and safe next actions;
  keep teaching text editorial.
- Narratrix: expose relevant permitted descriptions; load specialist instructions
  and tools on demand. No unconditional full catalog in every prompt.
- A runtime profile is a user-defined specialist profile (§F). Shipped and
  personal specialists share the same contract with distinct IDs and ownership.
  Customizing a shipped profile creates a personal variant referencing its
  source revision. Provider profiles select models; they are separate records.
  External offers are third-party descriptions with separate namespaces and
  provenance. They cannot shadow built-ins or grant themselves access.

Distinguish ready, missing prerequisite, unavailable and forbidden. A missing
selection can prompt the author to select text. Hide forbidden operations.
`needs` and model claims alone cannot authorize execution. Revalidate actual
arguments, target, version, rights, effects and destination at execution.

Check duplicate IDs, broken references, owner/binding mismatches and missing
translations in existing tests and generation. Compare against independent
command, prompt and task inventories with explicit internal-only exceptions.
Report optional coverage separately. No promise of detecting operations
absent from every input or proving prose accuracy through ID validation.

## C. Model execution

Use Pydantic AI direct requests for fixed calls, typed outputs for structured
work, agents for adaptive choices and ordinary code for known sequences.
Avoid mirroring the library with another generic model interface. Retire
superseded adapters with their replacements. Keep only necessary endpoint,
credential, failure, accounting and client-stream integration.

Preserve ADR-102 provider rows, model profiles, origin binding and keychain
or encrypted storage. Keep keyless endpoints keyless on the wire. Verify
vendor-specific auth and schema differences. Preserve editable prompt contracts
and revisions. Derive the fingerprint and rendered prompt from the same
resolved templates and includes. Overrides, retrieved text and tool output
cannot widen permissions.

Reserve output before dispatch. Apply timeouts, output limits and approved
destinations to each attempt. One policy bounds SDK, validation, fallback
and job retries together. Disable unaccounted automatic retries. Never
silently replay an emitted stream or switch destinations. Validate repaired
outputs and record repairs. Preserve usable prose when optional suggestions
fail. Send versioned product events for sources, text, progress, decisions
and a terminal outcome; never display partial tool JSON as prose.

**Evidence boundary.** An isolated Python 3.14.6 trial with `pydantic-ai-slim`
2.83.0 added nine lock entries and updated the OpenAI SDK. With synthetic
responses it exercised streams, structured validation, approval and continuation.
The initial request with 24 synthetic tools fell from 8,174 to 969 bytes when
deferred. A 429 followed by success produced two HTTP attempts but one counted
request. A keyless client sent a placeholder bearer. Early close in the old
adapter produced a cleanup error with both SDK versions. Require regression
coverage. This proves neither real model quality nor total token savings,
database replay safety or vendor parity.

## D. Work, consistency and recovery

Conversation → optional work order → operations → technical attempts.
Standalone actions can start an order without a conversation. Persist orders
for resumable, costly or mutating work. Keep cheap reads synchronous. A job
executes durable work; an analysis run is its domain result. Do not copy
queues into agent history.

Request handlers commit only their own transaction. Accept an order and
enqueue durable work atomically. Never hold a database lock over a model call.
For metered work the worker records attempts independently of the domain
transaction. Interactive consumers follow live output. A lost subscription
does not determine the durable outcome. Preserve explicit stop. Keep statistics
and memory extraction off the request path.

Allocate a request ID before sending and retain it across retry and reload.
Enforce uniqueness per user and operation with a digest of canonical input,
target and versions. Same key and digest returns existing progress or result;
changed input conflicts. Regenerate deliberately uses a new key. Reconcile
ambiguous disconnects before resubmitting. Sequence numbers alone are insufficient.

Persist pending, running, awaiting input/approval, succeeded, failed, cancelled
and uncertain states. Bind approval to the exact proposal, target, version,
effects and budget. Recheck permissions and versions at commit. A changed
target invalidates approval. Serialize competing decisions. Record domain
write, consumed approval and result reference atomically. After lost
acknowledgement return the existing result. A new copy requires a new request.

Example: Knowledge creates the approved character while Chat records the
handoff in one transaction. Enqueue a requested follow-on analysis only with
valid authorization. Its failure leaves the approved character intact. Reload
shows order, proposal, committed character and job outcome. Rejection preserves
author-written fields. Failed dependencies block downstream work. Cancellation
never undoes a commit.

Retain PostgreSQL claims, heartbeats and bounded retries. Fence completion
with the current claim generation; stale workers cannot publish results.
Count process-loss recoveries toward a finite budget. Checkpoint versioned
units of expensive work. Reuse committed results by job identity; distinguish
this from reuse across orders (§E). Persist an attempt ID before external
dispatch; settle with reported usage, failure or unknown outcome. Unknown
cost never means zero. Reconcile uncertain external effects before retry or
ask the author. No exactly-once claim for external services. Propagate the
original order budget to every child and retry.

**Approved: authorize work and confirm changes.** Approval of an order covers
listed reads, analyses, draft generation and their declared stored results
within the disclosed scope, destinations and budget. It does not accept a
future manuscript change or canon entry. Present each concrete change for
review; a single confirmation may cover a visible, explicitly selected batch
of versioned changes. Reject the entire selected batch on any stale target
before applying any part. A refused write cannot trigger dependent actions.
Revised scope or budget needs renewed authorization before work continues.

**Approved: one active dialogue per conversation.** One foreground dialogue per
conversation, multiple independent background orders. Switching tasks parks
an unfinished dialogue, preserving its draft, order ID and pending decision.
Resume explicitly and revalidate. Give every reply, approval and job event an
order ID. Ambiguous replies require clarification. No timeout implies consent
or completion. Close on successful completion, cancellation or terminal failure;
release explicit specialist selection when that foreground task ends or parks.
Background completion never switches the active specialist.

## E. Knowledge, context and memory

Retain PostgreSQL, local ONNX embeddings, generation-separated vector search
and ADR-105's distinction between library retrieval and manuscript coverage.
Similarity search cannot establish a full manuscript review. Keep deterministic
measurements distinguishable from model interpretations.

Separate scope (personal, universe, series, novel), subject (entity, passage,
event, relationship) and status (evidence, accepted fact, inference, idea,
alternative, rejected idea, preference). A universe can include several series
and standalone novels. Membership enables shared canon; it does not share
private notes or conversations. A world dossier describes the fiction;
universe membership controls sharing. Existing projects retain their scope
until explicitly linked. Preserve series defaults and novel overlays. Validate
relationships against effective scope. Show conflicting facts for review.
Narrative time, point of view and reader knowledge differ from author knowledge.
Keep speculative branches out of active canon.

**Approved: explicit exceptions and conflict review.** Personal preferences never establish
fictional truth. Resolve applicable preferences from the most specific explicit
setting, then inherited defaults. For facts, compare only assertions applicable
to the same subject, time, viewpoint and continuity. Preserve explicit approved
overlays, including existing novel overrides, as scoped exceptions with a link
to the underlying version. A narrower scope alone cannot replace another fact.
Unexplained conflicts retain both sources and require review before using either
as settled truth. Recheck exceptions when their source changes.

Record actual projected inputs: source versions, effective entity and
relationship revisions, overlay resolution, query scope and membership,
method, prompt, schema and relevant model settings. Include collection
dependencies where additions, deletions or order matter. A digest detects
change; retained versions or immutable projections enable reconstruction.
Truncated audit prompts cannot substitute. Label older runs with incomplete
provenance; never invent history.

Reuse only results whose scope, completeness, relevant versions, permissions
and purpose still match. Mark affected outputs suspect and verify again at use.
Recompute on demand within approved limits. Refresh only independent units
when supported; otherwise repeat the affected whole analysis. Keep historical
evidence explicitly historical.

Each operation declares required sources, optional ranked sources and budget.
Reserve instructions, tools and output first. Disclose insufficient coverage
or split safely. Preserve provenance during summarization. Measure all calls
and tokens including tool loading. Keep active proposals even beyond the
recent turn window.

Allow explicit remembering and opt-out automatic inference. Default inferred
memories to the current novel, with source, scope, status and correction or
removal. Broader sharing requires explicit choice. Exclude rejected ideas
from normal suggestions; retrieve on request. Only review with evidence or
explicit author origin establishes canon. Removing a source invalidates
dependent memories and cached results. Book deletion removes book-owned
texts, history and identifying audit data, leaving anonymous usage totals;
preserve independent shared canon. Recheck deletion at worker completion and
prevent resurrection through retries or derived copies.

## F. Narratrix and specialists

Conversation identity persists across tasks. Specialist state belongs to an
active order. Retire the invariant that a conversation uses one mode. Preserve
novel history and map earlier interviews to resumable work with proposals
intact. Never replay a past tool call during migration. Direct entry and chat
invoke the same owner service.

Select automatically or honor an explicit choice such as `@Lektor`. Selection
duration: the current task including follow-up questions. If unavailable,
explain why and offer alternatives. Ask when target or intent is ambiguous.
A profile references an editable prompt, model preference, permitted operations
and context policy. Effective rights intersect user grants, current scope and
profile restrictions. User profiles contain data only.

An order may adapt to intermediate results. Show scope and expected costs
before substantial multi-call work. Pause for broader data access, new effects
or additional spend. A plan authorizes bounded work. Apply edits through the
owner's acceptance path. Rewrite uses versioned hunks; continuation remains
a preview until inserted. Consistency is currently book-wide. Never turn a
chapter request into a silent book-wide scan. Reconfirm a changed passage.

## G. Configuration and extensions

Expose effective value, origin, valid scopes, reset effect and consequences.
Preserve existing explicit choices. Resolve prompts by novel, series, global
override, then bundled default. Respect AI-disabled first, then explicit task
assignment, permitted specialist preference, segment, user default and
configured environment. Development fakes require the existing switch.
Recommend suitable models within the permitted pool based on technical needs
and task-specific quality evidence. Distinguish unknown suitability from
proven lack of support. No silent external fallback.

Reset removes the chosen override and previews inherited changes including
data destinations and cost. Confirm consequential resets; offer a local
restorable snapshot before bulk reset. Exclude credentials, preserve references
and report missing keys. Restore revalidates destinations and permissions.
Defaults can be overridden with clear warnings. Tenancy, version checks,
authorization and truthful reporting stay enforced. No mandatory external
telemetry.

Future MCP clients may import selected resources and tools. Exposing Narrare
as a server and delegating to remote agents via A2A require separate trust,
authentication and retention decisions. Registration never exposes an operation
externally by itself.

## H. Evaluation and adoption evidence

Keep versioned, separate retrieval and manuscript gold sets, the embedding
benchmark and ADR-105 quality-before-adoption requirements. A portable suite
should run on contributor hardware independently of the app. Compare Pydantic
Evals to the current runner before selecting one. Keep model judging optional,
paid calls outside CI and fixtures redistributable. Isolate held-out evaluation.

Record dataset, task, prompt, schema, scorer, model artifact, quantization,
tokenizer, runtime, settings, language and repetitions. Separate quality,
abstention, latency, cost and uncertainty. Compare compatible runs only.
Recompute aggregates from case results. Accept voluntary data-only GitHub
submissions after validation; never execute contributed code or ingest private
endpoints, keys or manuscripts. Distinguish local, community, independently
reproduced and curated results. A single report cannot change shipped defaults.

## Authority, compatibility and acceptance

Adopted 2026-12-22 together with the references in `AGENTS.md` and
`docs/_shared/CONSTRAINTS.md`. Earlier numbered section references retain
meaning in their original dated specifications. Use the named sections of
this reference for new architecture citations.

**Governance budget.** Explicit approval by the owner is required before
adding rules, registries, check scripts, hooks, mandatory fields or documents.
Record the failure prevented, recurring effort and cheaper alternative under
`NEEDS-APPROVAL`. Record approval for boundary changes, including a second
data store, global store or migration tool. A gate must address an observed
failure the compiler cannot catch. Keep the nine rules, their documented budget deviation, the
[testing policy](../../../TESTING.md), migration checks and existing CI.
Retain v2 governance targets (at most five standing rules, fifteen ADRs,
ten hooks, three check scripts; deviations recorded explicitly), the merit
test for features and gates, no mandatory per-feature document and the
dependency proof in the introducing PR. Keep developer text English and
product text localized by namespace in every registered locale. Preserve
generated user documentation, design authority and historical rationale.

- Retain v2 D2, D5, D7–D13 and D15 with current ADR amendments. D4 and
  D16 describe historical scope and the completed v1 cutover.
- D3: supersede the earlier removal of Pydantic AI for the tool and orchestration
  use case. Keep the burden of proof for other dependencies.
- D14: request handlers retain their own transaction only. Durable attempts
  and auxiliary effects run under worker ownership as described in D.
- Replace the fixed session mode and exclusion of tools in the
  [assistant design](2026-11-20-assistant-sessions-design.md) and extend
  [free chat](2026-12-11-free-chat-stage1-design.md) with specialist work.
  Keep Knowledge as writer, source labeling, stop and regenerate behavior.
  Retain ADR-105 review and measurement requirements and ADR-106 prose bytes.

**Owner approved 2026-12-22 — catalog contributions and generated views (B).**
Failure prevented: commands, assistant tools and help disagree about what
exists. Cost: one owner-maintained description per exposed operation and
typed references in applicable consumers; validate through existing tests.
Cheaper alternative: link only palette and help IDs. It leaves availability,
execution scope and assistant references unchecked. No new required manifest
field, check script, global store or standing rule is proposed.

**Compatibility.** Phase 2.9 and 2.10 depend on stable operation IDs and links,
not on completion of the AI migration. Reconcile inventories against generated
main before resuming them. Coordinate audit, deletion, key storage, limits,
retries and streaming with the parallel reliability review (Gesamtbericht,
2026-12-18). The following boundaries stand independently of that work's timing:

- C/05–07: Settings and the execution layer own provider visibility, usage
  retention, output limits and attempt accounting. Book deletion must invoke
  cleanup irrespective of the selected model library.
- C/16–18: Settings owns credential storage, rollback on failure and safe
  errors. Never put secrets into specialist configuration or backups.
- D/04, D/14–15 and E/26–27: Writing owns unsent drafts; Knowledge owns
  chunking and analysis scope; execution owns budget checks and transport
  deadlines; the application owns progress, cancellation and reconciliation.
  Respect D/25's measurement requirement before restructuring.
- Before replacing a path, reconcile its merged and in-flight changes with
  these guarantees. Carry over behavioral tests; do not build a parallel
  implementation of an already delivered guarantee.

Keep old archives readable; never silently omit shared dependencies from a
claimed full export. Preserve prior IDs, overrides, history and active jobs
across upgrades. Refuse unsafe downgrade; prove backup restoration on
representative data. Remove superseded paths when replacements take over.

**Required evidence for affected behavior:**

- Catalog: one declaration reaches its consumers; a dangling link fails
  generation. Existing non-AI commands work offline with AI disabled.
- Execution: compare auth, retries, invalid output, cancellation, limits and
  usage at the provider boundary. Measure quality and cost by task. No unhandled
  close errors.
- Conversation: real UI/backend/database proof of free chat → interview →
  review → entity → analysis → reload in one conversation, including denial,
  concurrent tabs, lost acknowledgement, stale target and explicit selection.
- Jobs: kill before and after the domain commit; verify one domain effect,
  no lost attempt record, recovery limits and safe uncertain outcomes.
- Knowledge: change a relationship without changing prose, add a relevant
  entity, then delete a source. Verify invalidation, authorized reuse,
  historical reconstruction where retained and deletion across derivatives.
- Settings and evaluation: reset and restore without secrets or new grants;
  reject manipulated aggregates. No paid calls in mandatory CI. Only configured
  LLM and embedding provider fakes at the application boundary; never replace
  internal services in E2E tests.

Specialist selection, review, recovery, profile configuration and reset require
user-facing interactions. Prefer existing Chat, Knowledge and Settings surfaces
when usable. Treat new reachable elements as Lane A with their own UI design,
approval and end-to-end proof. This architecture sets behavior without approving
screen layouts or authorizing other branches, integrations or releases.
Leave type names, indexes, component placement within the owning boundary and
exact library calls to implementation.
