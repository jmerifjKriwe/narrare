# Narrare — Evidence-based AI quality architecture: overall concept

- Status: direction approved by the product owner on 2026-11-30. The four rules
  in §6.4 are in force since 2026-12-03 as standing rules 6–9 in
  [`docs/_shared/CONSTRAINTS.md`](../../_shared/CONSTRAINTS.md) (ADR-105).
- Date: 2026-11-30 — German draft of 2026-11-26, aligned with owner decisions on
  2026-11-30, written up in English on 2026-11-30; the operating-model amendment of
  2026-12-01 and the coreference amendment of 2026-12-02 are referenced, not decided
  here
- Type: target architecture and decision basis
- Not an implementation plan: every building block gets its own Lane-A design with
  an E2E leg
- Durable target decision:
  [ADR-105](../../architecture/decisions/ADR-105-evidence-based-ai-quality-architecture.md)
- Owner decision: the manuscript text stays a separate analysis corpus for now and
  is not taken into document retrieval
- Dependency: the formatting wave's design doc of 2026-11-30 — marker syntax,
  marker-free normal form, character spans, continuation and rewriting — now in
  this repository as
  [2026-11-30-formatting-wave-design.md](2026-11-30-formatting-wave-design.md);
  its §5.8 defines the normal form

"Spec" in this document means the
[v2 architecture spec](2026-10-21-narrare-v2-architecture-design.md), the
architecture authority.

## Dated decisions (alignment of 2026-11-30, amended 2026-12-01 and 2026-12-02)

The draft was aligned with owner decisions taken after 2026-11-26, including the
operating-model amendment of 2026-12-01 and the coreference amendment of 2026-12-02.
The review blockers resolved in the draft stay resolved. The marker-free normal-form
rule (D1) and the instance-neutral wording (D4) were set by the lead for this
alignment; the owner reviews them with the approval.

- **D1 — storage form of the scene (Form 2), owner decision of 2026-11-30.**
  Formatting markers — italic and bold only — are part of the stored scene text:
  no TipTap JSON as storage, no separate marks column. Evidence and anchor
  resolution, deterministic metrics, word counts and the LLM inputs read a
  marker-free normal form (§3, §9.1, §9.2, §11.1 to §11.3, §13, §21).
- **D2 — coreference, provider-only, owner decision of 2026-12-02.** Coreference is
  a provider-only feature: with a model provider configured, one analysis job runs
  on all third-person pronouns of a scene with the character list; users without a
  provider get no coreference. There is no rule-based stage — two spikes measured
  candidate hits of 28.8/58.3/37.8 %, at best 59.3/86.1/68.9 % with the gold list,
  at a marking precision of 0 to 1.6 %, and missed the 90 % and 70 % bars. The
  first spike's full-coverage LLM arm, with the gold list as a stand-in, resolved
  96.6/100/98.7 % correctly at 2.6 to 3.4 % wrong merges. This amends the staged
  decision of 2026-11-30 and the 2026-12-01 decision to widen stage 2 and re-spike
  the rule stage (§6.2, §11.2, §11.4, §16, §17, §19).
- **D3 — pgvector: confirmed unchanged; no change.**
- **D4 — hosting.** The design does not decide the operating model. Instead of
  "local" it is instance-neutral: processing runs in the user's instance, whether
  on the user's machine or on a server they operate; external data flows stay
  deliberate opt-ins (goal 9, §7, §10.5, §10.6, §14.3, §19). The owner settled the
  operating model on 2026-11-30 — one user per instance, ADR-101 — and on
  2026-12-01 extended it to a server the user operates; that resolves the
  embedding-scope question under hosting (§10.3, §19).
- **References.** ADR-104 has been taken since 2026-11-29; the durable target
  decision is ADR-105. Reference drift into `CONSTRAINTS.md`, `ROADMAP.md` and
  `knowledge/service.py` was fixed in the draft and re-verified against the tree of
  2026-12-01.
- **Addendum.** The questions to the owner are in "Open questions" (§19). Two of
  them are lead decisions the owner reviews with the approval: the marker-free
  normal form binds the analyses of strand B, and the formatting wave's design doc
  decides for continuation and rewriting (§9.1, §11.3); the spaCy checklist
  continues to apply to the other linguistic features (§16).

## 1. Purpose of the concept

Narrare is to use AI support not as an automation that is hard to verify, but as a
traceable process of proposals and analysis.

The concept answers four questions:

1. Where does an AI statement come from?
2. On which source, model, prompt and analysis state is it based?
3. Who may derive canon or permanent changes from it?
4. How is the actual quality measured?

The technical lead decision is: PostgreSQL, pgvector, Narrare's own LLM contract,
the Postgres jobs and TipTap remain the foundation. Added are evidence, versioning,
hybrid retrieval, layered analyses and a small, measurable evaluation layer.

After the review, the design is explicitly not a second architecture record. It
names the existing decisions it adopts, sharpens or explicitly replaces.

## 2. Scope

The concept covers two separate subject-matter strands:

### Strand A: library retrieval

- Library documents and their chunks
- Embeddings and the full-text index
- Hybrid retrieval
- Chat answers over retrieved sources
- Answer and evidence quality

### Strand B: manuscript analysis

- Scene prose and canonical entities
- Deterministic text analysis
- LLM analyses and consistency checking
- Findings, review and canon changes
- Text anchors and analysis quality

Both strands use, in the long run, common contracts for source versions, evidence,
runs and decisions. They are not merged into a single retrieval corpus for now.

Not included:

- a complete UI or product roadmap design
- an implementation plan
- a concrete migration order
- the choice of a final embedding or judge model
- the introduction of new infrastructure without separate approval
- taking manuscript scenes into document retrieval

## 3. Starting point

The existing base is sound, but not yet complete for high-quality AI work.

### Present

- PostgreSQL with pgvector is the only server store.
- Retrieval lives centrally in the kernel and is user-scoped only
  (`app/kernel/retrieval.py:46-87`; `app/kernel/db/base.py:68-69`).
- Library documents are deliberately not attached to a novel and are visible across
  novels (`docs/superpowers/plans/2026-10-25-v2-foundation.md:670-672`;
  `app/kernel/contracts/knowledge.py:180-197`).
- The text LLM contract is configurable per user and task.
- Durable Postgres jobs with at-least-once semantics, one retry and
  `FOR UPDATE SKIP LOCKED` exist (`app/kernel/jobs/worker.py:31-41,83-98`).
- Canon and review exist for entities and relations.
- `llm_calls` is an append-only audit and already holds model, tokens, cost,
  latency, status, error class and the prompt and answer text
  (`app/kernel/llm/models.py:219-267`).
- The consistency check is implemented as a job with a review queue
  (`app/capabilities/knowledge/jobs.py:443-557`).
- TipTap has a transient focus-decoration plugin but no reusable text-anchor API
  (`app/capabilities/writing/web/SceneEditor.tsx:108-239`).

### Missing or incomplete

- Document search is purely vector-based; there is no hybrid path of full-text and
  vector search.
- There is no ANN index; exact cosine distance in a database scan is used today.
- Embeddings default to `fake` and are configured process-wide, not as a versioned
  profile (`app/kernel/embeddings/__init__.py:33-40`). Closed on 2026-12-02 by PR 1
  of the real-AI design: the default is none, the fake a development switch. Decided
  on 2026-12-06 for PR 2b: the catalogue is EmbeddingGemma int8 first, Granite fp32
  second, and the versioned profile becomes a setting on its own AI-rules section.
- `Document` has neither `novel_id` nor a content hash or source version
  (`app/kernel/contracts/knowledge.py:180-197`).
- `Chunk` has no text offsets, evidence spans or source versions; `position` is
  only an ordinal (`app/kernel/contracts/knowledge.py:200-212`).
- Manuscript analysis reads scene prose directly in jobs; the consistency check
  uses no retrieval (`app/capabilities/knowledge/jobs.py:288-312,443-557`). With
  the decided formatting markers in the stored scene text (D1), these readers
  inherit the markers; a rule for a marker-free normal form is still missing
  (§9.1).
- Canon has no continuous evidence and version history.
- `EntitySuggestion` and `ConsistencyFinding` change their status in place; a
  decision history is missing (`app/kernel/contracts/knowledge.py:130-177`;
  `app/capabilities/knowledge/service.py:520-559,636-649`).
- The user-triggered entity merge deletes the source without a merge record and
  without undo (`app/capabilities/knowledge/service.py:986-1099`).
- The analysis family beyond the consistency check is missing.
- Text anchors for entities, findings and evidence are missing as a domain
  concept.
- Embedding calls are not audited like LLM calls.
- Prompt overrides have no real version history.
- A versioned gold set for retrieval and answer quality is missing.
- `canon_strictness` is a setting without a demonstrated effect on retrieval,
  prompts or jobs.

## 4. Goals

1. Every relevant AI statement is traceable to a concrete source passage.
2. Library retrieval finds semantically and lexically matching passages.
3. Manuscript analysis and retrieval stay separate and measurable for now.
4. Deterministic analysis and LLM interpretation are separated but versioned
   together.
5. Canon changes stay review-based and traceable. Undo is promised only once merge
   recovery is specified.
6. Model, prompt, schema, embedding and analysis configurations are reproducible.
7. Quality is measured before new models or methods are introduced.
8. User scope is honoured at every level. Novel scope applies only to explicitly
   novel-scoped sources.
9. Processing runs in the user's instance, whether on the user's machine or on a
   server they operate; external data flows stay deliberate opt-ins. The operating
   model is settled — one user per instance, run by the user (ADR-101, amended
   2026-12-01); this design does not decide it further.
10. New technologies replace no load-bearing infrastructure without a demonstrated
    need.

## 5. Non-goals and anti-goals

### Non-goals

- No replacement of PostgreSQL, pgvector, TipTap or Narrare's own LLM contract.
- No graph database, second vector store, message broker or external tracing
  system.
- No mandatory use of LangChain, LlamaIndex or pydantic-ai.
- No automatic merge of canonical entries.
- No single universal AI quality score.
- No mandatory CI run with paid judge models.
- No automatic use of user manuscripts as an evaluation corpus.
- No inclusion of manuscript scenes in library retrieval in the current target
  picture.
- No new evaluation infrastructure that acts like the removed `eval-nightly` or the
  removed golden/VRT machinery.

### Anti-goals

- A high metric must not legitimise cross-user hits.
- A library source must not count as a novel leak when it is deliberately visible
  across novels.
- An answer must not count as correct only because it follows a wrong source.
- Evidence must not be silently carried over to another source version.
- An ineffective switch such as `canon_strictness` must not appear as a behaviour
  guarantee.
- A FakeProvider must not serve as evidence of production model quality.
- A small gold set must not be presented as a statistically sound model
  comparison.

## 6. Normative placement and record alignment

### 6.1 Existing project rules

The existing project rules apply unchanged:

- A capability does not import another capability
  (`docs/_shared/CONSTRAINTS.md:9-10`).
- Shared domain belongs in `app/kernel`.
- A second store, a broker or global infrastructure needs approval
  (`docs/_shared/CONSTRAINTS.md:58-61`).
- New rules, mandatory fields, gates, registries, hooks or documentation duties
  need approval (`docs/_shared/CONSTRAINTS.md:76-81`).
- Developer documentation in the repository is English
  (`docs/_shared/CONSTRAINTS.md:23-24`).

### 6.2 Alignment with the existing record

| Topic | Existing decision | Handling in this design |
| --- | --- | --- |
| Text anchors | Quote plus short prefix/suffix, no offset; re-resolved on import (`docs/superpowers/plans/2026-10-25-v2-foundation.md:423-427`) | Adopted. Offsets are derived metadata, not anchor identity. |
| Finding anchors | The plan narrows the rule: findings stay out until they have real passage anchors (`…v2-foundation.md:487-490`) | Adopted. The design introduces no finding exports. |
| Runs | Uniform run: a job with stored results, findings and one usage record (`ROADMAP.md:114`) | `AnalysisRun` is the domain shape of it, not a second run mechanism. |
| Scene versions | Append-only scene versions with diffs (`ROADMAP.md:117`) | `SourceVersion` ties into it, including deduplication and retention. |
| Hybrid retrieval | Planned when vector search becomes visibly weak as the entity or document count grows; `simple` text search for multilingual corpora (`…v2-foundation.md:661-663`) | Adopted. The design does not reverse the WP1 non-goal decision. |
| ANN | No ANN, because `Vector()` without a dimension cannot be HNSW-indexed; revisit at about 100k chunks (`…v2-foundation.md:664-666`) | Adopted and re-examined by recall, latency and memory. |
| Novel scope | `Document.novel_id` with NULL = library is planned but not built (`…v2-foundation.md:670-672`; `app/kernel/contracts/knowledge.py:180-197`) | Not assumed as reality. The library stays user-wide for now. |
| Analysis order | Readability first (deterministic, without a model); coreference with a model provider, without a rule stage, then beta reader, sentiment, POV, voice and drift (`ROADMAP.md:138-140`) | Adopted. Coreference is provider-only (§11.4, owner decision 2026-12-02): one LLM job on all third-person pronouns with the character list; users without a provider get none. |
| Analysis return | Every deferred analysis must justify its permanent effort (spec §11) | Every analysis surface gets its own merit gate. |
| Evaluation | `eval-nightly` and the golden/VRT machinery were removed (spec §6) | Only optional, manual evaluation; no new CI gate and no baseline machinery. |

### 6.3 Form and ADR

The concept began as a German working draft outside the repository, dated
2026-11-26. Its adoption into the repository is this English developer
documentation (rule 5).

The v2 spec remains the architecture authority. A target picture that permanently
changes that authority needs a new ADR. ADR-105 was the next free number on
2026-11-30; the existing ADRs 100 to 104 do not own this subject
([INDEX](../../architecture/decisions/INDEX.md);
`docs/architecture/decisions/ADR-100-v2-greenfield-rebuild.md:43-45`).

The form, carried out on 2026-11-30:

1. [ADR-105](../../architecture/decisions/ADR-105-evidence-based-ai-quality-architecture.md)
   carries the durable target decision.
2. The spec change covers the affected sections: the evidence and run foundation
   (spec §3), evaluation (spec §6), analysis (spec §11) and the four rules, in
   force since 2026-12-03 (spec §13).
3. Every building block gets its own Lane-A design with an E2E leg.

The design is therefore neither the spec nor an ADR; it is the reasoning both are
built on.

### 6.4 The four rules — in force since 2026-12-03

> **Decided.** The product owner approved the direction on 2026-11-30 and the
> four rules on 2026-12-03. Each carries the three statements spec §8 demands;
> they stand here as the reasoning behind rules 6–9 in
> `docs/_shared/CONSTRAINTS.md`.

| Rule | (1) Failure it prevents | (2) Effort per change | (3) Cheaper alternative |
| --- | --- | --- | --- |
| Newly accepted statements need evidence or an explicit user origin | Unsubstantiated canon is taken over as truth | Every accept path must supply or resolve evidence; the existing stock must be classified | Leave evidence optional and visibly mark unverified entries |
| Prompt and schema version are mandatory metadata for new analyses | Runs cannot be reproduced or compared | Every producer must write stable versions; old data is marked `unknown` | Store only the prompt key and a configuration hash |
| A model or method change needs a versioned gold set | Optimisation by taste and overfitting | Curate cases, freeze splits, archive runs | A small blind A/B check without permanent infrastructure |
| Quality is measured before adoption | Expensive regressions are noticed only by users | Maintain harness and artefacts | Adoption with limited rollback and observation |

The four rules are in force since 2026-12-03 and stand as rules 6–9 in
`docs/_shared/CONSTRAINTS.md`; the exceedance of the spec's ≤ 5 target is
recorded as a deviation (spec §8, ADR-105).

## 7. Architecture approaches considered

| Approach | Advantages | Disadvantages | Placement |
| --- | --- | --- | --- |
| A: Evolve the existing stack | One store, data sovereignty in the user's instance, fits the capability boundaries, jobs and tests | Own evidence and run logic must be built cleanly | Recommended |
| B: External RAG or evaluation stack | Quick access to finished tools | Second data flow, vendor lock-in, additional infrastructure, conflict with project rules | Not as the foundation |
| C: Only Narrare's own minimal quality harness | Very lean, no Ragas dependencies | Retrieval, judge and answer metrics must be rebuilt | As the evaluative fallback layer |

### Recommendation

Approach A is the most consistent solution. Ragas is used optionally for
standardised RAG answer metrics. Narrare's own metrics stay responsible for
retrieval, scope safety and evidence quality.

**Decision of 2026-11-30:** the product owner approved this direction; ADR-105
records it. The four rules of §6.4 are in force since 2026-12-03 and stand as
rules 6–9 in `docs/_shared/CONSTRAINTS.md`.

## 8. Target architecture

```text
Shared core
  SourceVersion
  EvidenceSpan
  AnalysisRun / Uniform Run
  Statement / Finding
  ReviewDecision

Strand A: library retrieval
  Library document
    -> SourceVersion
    -> Chunk with offsets
    -> Embedding and full-text index
    -> Hybrid retrieval
    -> Chat answer
    -> EvidenceSpan
    -> Evaluation against the library gold set

Strand B: manuscript analysis
  Scene prose
    -> SourceVersion
    -> deterministic analysis
    -> LLM analysis / consistency check
    -> Finding with EvidenceSpan
    -> ReviewDecision
    -> accepted canon
    -> Evaluation against the manuscript gold set
```

There is one database store but two separate subject-matter corpus strands. A
later merger is its own architecture change, with novel scope, source versioning
and its own evaluations.

## 9. Evidence and run foundation

The evidence and run foundation is the most important new core. Without it, better
models remain hard to evaluate.

### 9.1 Source kinds and versioning granularity

Source kinds are:

- Library documents, including KB notes as documents
- Scene prose

Chapters have no text body of their own; chapter prose is a join over scenes
(`app/kernel/contracts/novel.py:83-146`;
`app/capabilities/knowledge/jobs.py:288-312`). Evidence must therefore not point at
an assumed chapter text when it was in fact assembled from scenes.

Formatting markers are part of the stored scene text: the scene carries only
italic and bold as marker characters in the text, not as TipTap JSON and not in a
separate marks column (owner decision, Form 2, 2026-11-30). Evidence and anchor
resolution, deterministic metrics, the word count and the LLM inputs of strand B's
analyses therefore read a marker-free normal form of the scene text, even when they
assemble chapter prose or hand over a scene body. Its definition belongs to the
formatting wave's design doc (§5.8) and is aligned there with the character spans;
this design fixes neither marker syntax nor stripping. For continuation and rewriting
this design likewise fixes nothing; the formatting wave's design doc decides that
(lead decision the owner reviews with the approval; see Open questions).

A `SourceVersion` is not created on every autosave. The editor sends the complete
scene body after 800 ms of quiet
(`app/capabilities/writing/web/useAutosave.ts:39,143-154`). One version per save
would be unaffordable.

Instead:

- A source version is materialised when a run, evidence or an answer references
  it.
- Identical content is deduplicated by a content hash (stored text with markers or
  normal form: see Open questions).
- Referenced versions are kept.
- Unreferenced versions can be removed under a defined retention rule.
- The model is aligned with the planned append-only scene versions and diffs
  (`ROADMAP.md:117`).

### 9.2 Anchor form and resolution

The primary anchor identity follows the existing plan: quote plus short prefix and
suffix, not offset
(`docs/superpowers/plans/2026-10-25-v2-foundation.md:423-427`). For scene prose,
quote, prefix and suffix are resolved against the marker-free normal form (§9.1),
not against the stored text with markers.

An `EvidenceSpan` therefore holds:

- SourceVersion
- The original quote
- A short prefix and suffix
- Optionally resolved start and end offsets; for scene prose their relation to
  the normal form and to the stored text is fixed in the formatting wave's design
  doc (§5.8) together with the character spans (see Open questions)
- A resolution state: current, shifted, ambiguous or stale

Models deliver quotes, not reliably counted offsets. The server resolves a quote
in the concrete source version, for scene prose in its marker-free normal form
(§9.1):

1. Exact text comparison with whitespace normalised only.
2. On multiple hits, use prefix and suffix to resolve uniquely.
3. If still ambiguous or not found: create no evidence.
4. Store offsets as derived metadata only after a successful resolution.
5. Resolve again on import or on a new source version; report unresolvable
   anchors, never drop them silently.

Evidence always names a concrete source version.

### 9.3 Logical objects

The names are conceptual and not final table names.

| Object | Purpose | Key invariant |
| --- | --- | --- |
| SourceVersion | Immutable, referenced version of a scene or a library document | Materialised only on demand and deduplicated by content hash |
| EvidenceSpan | Resolved quote with prefix/suffix and source version | Identity is quote plus context, not offset |
| Statement | Claim, entity, relation or interpretation | Starts as a proposal, not as truth |
| StatementEvidence | Link between a statement and evidence | Newly accepted statements need an origin (rule 1, §6.4, in force since 2026-12-03) |
| AnalysisRun | Domain shape of the Uniform Run | Holds input, method and configuration |
| Finding | Result of a run | Has evidence, severity and uncertainty |
| ReviewDecision | Append-only accept, reject, correct or supersede | Decisions are never overwritten in place |
| MergeRecord | Before/after state and recovery data of a merge | Required before undo is promised |

### 9.4 Handling the existing stock

The existing `EntitySuggestion` and `ConsistencyFinding` tables hold only a
current status, no decision history
(`app/kernel/contracts/knowledge.py:130-177`).

The target state is:

- New decisions are written append-only.
- The previous status becomes the readable projection of this history.
- Existing rows stay readable through a legacy adapter.
- A physical migration is its own change; there is no permanent dual-write truth.
- Already accepted canon entries without evidence are led as `legacy_accepted`
  or `evidence_missing`. No evidence is invented after the fact.

### 9.5 Binding rules

- A newly accepted statement has at least one piece of evidence or an explicitly
  marked user origin. (This is rule 1 of §6.4, in force since 2026-12-03.)
- Evidence always names a concrete source version.
- Text changes do not create a new source version automatically; only a reference
  does.
- Old findings stay visible historically or are marked as stale.
- Repeated analyses create new runs; results are never overwritten.
- Confidence is not truth. It steers prioritisation and review only.
- Destructive mutations, canon merges above all, always require a human decision.
- A merge without a `MergeRecord` counts as not undoable.

### 9.6 Placement in the code

When used by several capabilities, SourceVersion, EvidenceSpan, Statement,
AnalysisRun and ReviewDecision belong in the kernel as shared domain.

The subject-matter flows stay in the capabilities:

- Knowledge: library sources, chunks, search, canon and review
- Writing: scene sources, text anchors and the analysis display
- Chat: answer, sources and answer quality
- Settings: model, prompt and embedding profiles

No capability-to-capability dependency arises.

## 10. Retrieval and embeddings

### 10.1 Corpus and scope

In the current target picture, retrieval concerns the library corpus only.

- The scope stays user-based.
- Library documents are deliberately visible across novels.
- A novel filter is not assumed.
- The planned but unbuilt `Document.novel_id` decision stays a separate open point
  (`docs/superpowers/plans/2026-10-25-v2-foundation.md:670-672`).
- Manuscript scenes are not taken into the chunks or the vector index of this
  strand.

### 10.2 Target pipeline

1. Normalise the source version.
2. Produce chunks with stable IDs and offsets.
3. Build semantic embeddings and a lexical PostgreSQL index.
4. Search within the user scope.
5. Determine vector and full-text hits independently.
6. Fuse by Reciprocal Rank Fusion.
7. Optionally run a cross-encoder over the fused candidates.
8. Keep chunk ID, document ID, score and evidence location up to the answer.

For the full-text index, the `simple` configuration planned for multilingual
corpora is adopted
(`docs/superpowers/plans/2026-10-25-v2-foundation.md:661-663`).

### 10.3 Embedding profile

Production installations need a real, multilingual embedding profile with a fixed
dimension. `fake` remains a test and development tool only.

An embedding profile holds at least:

- Provider and model
- Model version or provider-side revision
- Dimension
- Normalisation and prefix rules
- Language range
- Configuration hash
- Active index generation

The scope is installation-wide at first for the library index. The owner's
operating-model decision — one user per instance, ADR-101, confirmed on 2026-11-30
and amended on 2026-12-01 to include a server the user operates — resolves the open
question of §19: an installation-wide profile is the profile of that instance's one
user. A later per-user or per-task scope would be its own index and data-model
change.

The profile is kept as a versioned snapshot beside the existing provider
configuration. The mutable provider row alone is no sufficient reproducibility.

BGE-M3 is a sensible first candidate, but not yet a decision. Decided on
2026-12-06 (the real-AI design's D4 measurement and owner decision O4): the
catalogue is EmbeddingGemma int8 first, Granite fp32 second, with the per-entry
minimums in `docs/superpowers/reports/embedding-eval/minimums.md`. (2026-12-10,
#1208: the catalogue is now three entries — EmbeddingGemma int8 first, Granite
fp32 second, Qwen3-Embedding-0.6B fp32 third — and the minimums page carries
Qwen3's derived minimums, 3328 MiB RAM and 2557 MiB disk; the preselection
stays EmbeddingGemma.)

### 10.4 Re-embedding

Today's re-embedding path overwrites vectors and `embedding_width` synchronously in
place (`app/capabilities/knowledge/service.py:316-337`).

The target state is:

1. Build the new profile generation beside the active generation.
2. Produce all chunks with the new profile.
3. Check recall, latency and scope against the active generation.
4. Only after a successful check, switch the active generation atomically.
5. Remove old generations only after the retention rule expires.

This way no mixed vectors of two models arise in one active column.

### 10.5 Reranking

Reranking is optional. A multilingual cross-encoder scores only the already fused
candidate pool.

FastEmbed supports a BGE-M3-based INT8 reranker. The actual suitability must be
checked by recall, MRR, latency, RAM and licence.

An in-process model is its own runtime and data flow. Today's only real embedding
adapter is an OpenAI-compatible endpoint; an endpoint in the instance currently
means a model server in the instance (`app/kernel/embeddings/__init__.py:20-23`).

### 10.6 ANN and scaling

Today's exact vector search is appropriate for small corpora.

The existing plan names about 100k chunks as the revisit trigger and explains that
a fixed dimension per corpus is needed first
(`docs/superpowers/plans/2026-10-25-v2-foundation.md:664-666`).

Therefore:

- No ANN before a fixed dimension.
- The 100k value is a planning trigger, not a law of nature.
- Before ANN is introduced, recall, p95 latency, memory and write load are
  measured.
- Filtered ANN searches are checked against exact search; iterative scan
  behaviour is part of the measurement.

### 10.7 Retrieval metrics

- Recall@5
- MRR@5
- Precision@5
- Exact-name and alias hits
- Cross-user leaks: null
- Novel leaks: defined only once novel-scoped sources are introduced
- p95 latency
- Index size
- Re-embedding time
- Write load

## 11. Analysis architecture

### 11.1 Separate manuscript corpus

Manuscript analysis reads scene prose and canon directly, in the target picture in
the marker-free normal form of the scene (§9.1). It currently uses no retrieval
(`app/capabilities/knowledge/jobs.py:288-312,443-557`).

That stays so in the target picture. Retrieval quality and analysis quality are
two separate strands, each with its own gold set.

### 11.2 Deterministic base

Suitable building blocks are:

- Readability and sentence rhythm
- Dialogue share
- Repetitions
- Word and paragraph distribution
- POS and dependency features
- POV and persistence indicators
- Own, language-specific style metrics

All deterministic metrics, the word count and the input to spaCy read the
marker-free normal form of the scene text (§9.1); formatting markers are not
counted.

textstat and spaCy are candidates. Their concrete models, language packages,
versions and resource costs must be checked before introduction. Coreference uses
no spaCy stage (§11.4); spaCy remains a candidate for the other linguistic
features.

### 11.3 LLM interpretation

Interpretative tasks are, for example:

- Subtext
- Character voice
- Beta-reader feedback
- Contradictions
- Scene function and dramatic development

LLM analyses deliver structured results with:

- Finding type
- Affected source version
- Quotes plus prefix/suffix
- Uncertainty
- Model and prompt version
- Schema version

The server produces the EvidenceSpans from them. Unresolvable quotes stay without
evidence. The LLM input of these analyses of strand B is the marker-free normal
form of the scene text (§9.1); the quotes are resolved against this normal form.
For continuation and rewriting this design fixes nothing; the formatting wave's
design doc decides that (lead decision the owner reviews with the approval; see
Open questions).

### 11.4 Order and merit gate

The existing roadmap decides: readability first, deterministic and without a model;
coreference follows with a model provider, without a rule stage; then beta reader,
sentiment, POV, voice and drift (`ROADMAP.md:138-140`).

This design adopts that order. Coreference is a provider-only feature (owner
decision of 2026-12-02, amending the decisions of 2026-11-30 and 2026-12-01):

- With a model provider configured, one analysis job runs on all third-person
  pronouns of a scene with the character list. It resolves each pronoun to a
  character, delivers its evidence and stays bound to the merit gate.
- Users without a provider get no coreference. There is no rule-based stage and no
  deterministic fallback.
- Two spikes measured the rule stage: candidate hits of 28.8/58.3/37.8 % and,
  with the gold character list and every lever, at best 59.3/86.1/68.9 %, at a
  marking precision of 0 to 1.6 %. Both miss the working bars of 90 % candidate
  hits and 70 % marking precision. The LLM values come from the first spike's
  full-coverage arm, with the gold character list as a stand-in, one model, one
  prompt, one endpoint and an AI annotator; that arm resolved 96.6/100/98.7 %
  correctly at 2.6 to 3.4 % wrong merges. The second spike measured no LLM (§16).
- Ambiguous means: more than one character comes into question as the referent.
- Coreferee, Maverick-coref-de and CorPipe stay rejected because of size, runtime
  and licence.
- The first spike measured Python 3.14, RAM and latency; the second re-measured
  the rule variants on Python 3.14 and recorded their duration. The first supplies
  the LLM accuracy and resource evidence; the second supplies the rule-stage
  accuracy and duration evidence. The provider-only LLM job still passes the merit
  gate in its Lane-A design, with model and update cost, review effort, language
  coverage, reproducibility and the cost of a later correction outstanding. On a
  third language see Open questions.

Every returning analysis surface must answer per spec §11 whether it justifies its
permanent effort. The merit gate covers:

- Benefit over a cheaper deterministic alternative
- Model and update cost
- RAM and latency
- Review effort
- Language coverage
- Reproducibility
- Cost of a later correction

### 11.5 No opaque overall score

Both layers deliver findings with evidence and uncertainty. They are not pressed
into one opaque overall score.

Sentiment is not covered by English-optimised standard models such as VADER or
TextBlob.

### 11.6 Existing consistency check

The existing consistency check is the first natural consumer of the evidence and
run model. It can be moved step by step to versioned scene sources, evidence spans
and comparable analysis runs.

It stays a manuscript-analysis job and is not merged with library retrieval.

## 12. Canon and review

The existing canon of accepted entities and relations remains the basis.

Added are:

- Duplicate suggestions instead of automatic merge
- Visible contradictions between sources
- Append-only review history
- Versioned decisions
- Evidence for newly accepted canon changes
- Merge record with recovery data

A wrong merge is more destructive in a novel than a duplicate that is visible at
first. Therefore: no automatic canon mutation.

Today's user-triggered merge is destructive and has neither a merge record nor
undo (`app/capabilities/knowledge/service.py:986-1099`). The goal "undoable" is
therefore raised only once a separate merge-recovery change is designed.

The existing setting `canon_strictness` must become effective in the target
picture or be removed. Removal is recommended until a versioned policy with a
clear behavioural effect exists.

## 13. TipTap text anchors

TipTap has no general anchor system. The existing decoration plugin serves only
the focus dimming (`app/capabilities/writing/web/SceneEditor.tsx:108-239`).

A reusable text anchor therefore needs its own, narrow API:

- Anchor identifier
- SourceVersion
- Quote plus prefix/suffix
- Decoration type
- Resolution state

The rendering uses decorations, not new ProseMirror marks. Offsets are stored only
as derived metadata. The resolution reads the marker-free normal form of the scene
text (§9.1); how a position of the normal form maps to the position in the editor
document with markers is fixed in the formatting wave's design doc (§5.8) together
with the character spans (see Open questions).

On text changes the anchor is resolved again or marked as stale. A silent carry-over
to another source version is not permitted.

Findings are exported only once they have real passage anchors; that corresponds to
the restriction in the foundation plan
(`docs/superpowers/plans/2026-10-25-v2-foundation.md:487-490`).

## 14. Operation and observability

### 14.1 Jobs

Today's worker claims exactly one job, FIFO, with `SKIP LOCKED` and one retry
(`app/kernel/jobs/worker.py:41,83-98`). Polling is already non-blocking. There is
no batch claim.

Re-embedding, index building and larger analyses use the existing Postgres jobs.
Because the worker works at-least-once, these handlers must be idempotent.

A run over the whole corpus must not block extraction and the consistency check
uncontrollably. Therefore:

- Corpus-wide work is split into checkpointable, resumable units.
- Progress is stored per unit.
- A separate lane or a batch claim is designed only on a measured blockade.
- No broker is introduced.

### 14.2 `llm_calls` and the embedding audit

`llm_calls` already holds model, tokens, cost, latency, status, error class and the
prompt and answer text (`app/kernel/llm/models.py:219-267`). These fields are not
duplicated.

Only the following are added:

- Analysis or run ID
- Job ID
- Prompt version
- Schema version
- Retrieval configuration
- Embedding profile and generation
- Resolved model version or configuration hash

A model version is the resolved model identifier plus the provider-side revision,
where available; otherwise a stable configuration hash. Where the information is
missing, it is led as `unknown`, not guessed.

Embedding calls become auditable too. An external telemetry system is not needed.

### 14.3 Data flow

Processing runs in the user's instance, whether on the user's machine or on a
server they operate. A judge or generator outside the instance is permitted only as
a deliberate opt-in. User manuscripts are not transferred automatically to external
providers or into evaluation corpora.

An embedding adapter in the instance currently means an OpenAI-compatible model
server in the instance. An in-process FastEmbed model would be its own runtime
path with its own resource and data flow.

## 15. Evaluation and Ragas

### 15.1 Two gold sets

Evaluation is not treated as one single data stream.

**Library gold set:**

- Questions
- Relevant chunk IDs
- Retrieval configuration
- Answers
- Reference answers, where standard metrics are used
- Scope and evidence traps

**Manuscript gold set:**

- Versioned scenes (see Open questions: with or without formatting markers)
- Expected findings
- Expected EvidenceSpans
- Canon and contradiction cases
- Deterministic reference values

A case does not belong to both sets automatically.

### 15.2 Own metrics

These remain Narrare's primary quality foundation:

- Recall@5, MRR@5 and Precision@5
- Cross-user leaks
- Evidence-span validity
- Claim-to-evidence precision
- Entity and relation F1
- Duplicate-suggestion precision
- False-merge rate
- Abstention on unanswerable questions
- Conflict detection on contradictory sources
- Latency, RAM and cost

Unanswerable questions and contradictory sources need their own metrics; recall or
faithfulness alone do not capture them.

### 15.3 Optional Ragas suite

Ragas complements answer quality.

| Metric | Use | Requirement |
| --- | --- | --- |
| QuotedSpansAlignment | Detects invented verbatim quotes | No LLM |
| Faithfulness | Checks the answer's binding to the retrieved contexts | Judge LLM |
| AnswerRelevancy | Checks whether the answer answers the question | Judge LLM plus embeddings |
| ContextPrecision, standard | Measures retrieval against a reference answer | Judge LLM plus reference |
| ContextRecall, standard | Measures against a reference answer | Judge LLM plus reference |
| IDBasedContextPrecision / IDBasedContextRecall | Measures retrieval over relevant IDs | Annotated chunk IDs, no judge |
| NonLLMContextPrecision / NonLLMContextRecall | Measures retrieval over text similarity | Reference contexts, no judge |
| AnswerCorrectness | Compares with a reference answer | Judge LLM, embeddings and reference |

Important limits:

- Faithfulness measures not truth but agreement with the context. A wrong source
  can produce a perfectly faithful answer.
- The FakeProvider essentially copies the first source in chat and is unsuitable
  for meaningful scores.
- Because of its dependency footprint, Ragas runs in a separate, optional
  evaluation environment.
- Results are stored as JSONL plus a compact Markdown overview.
- No new mandatory CI gate arises.
- The standard variants of ContextPrecision and ContextRecall and AnswerCorrectness
  follow only once annotated reference answers exist.

### 15.4 Language limits of QuotedSpansAlignment

`QuotedSpansAlignment` is not readily usable multilingually:

- The current regex recognises ASCII and curly quotes, but not French guillemets.
- Quotes with fewer than three words are ignored by default.
- Without recognised quotes the metric yields 1.0.

Therefore:

- German and French evidence cases are checked separately.
- For French guillemets, an own quote extraction or a checked pre-processing is
  needed.
- Quote coverage and evidence-span precision are mandatory companion metrics.
- An empty or evasive answer must not win on a high quote metric alone.

### 15.5 Sample and held-out set

20 to 30 cases suffice for a harness smoke test, rule checks and a first human
calibration. They do not suffice for claiming a small effect such as 0.05 Recall@5.

Therefore:

- Development set: about 20 to 30 curated cases.
- Held-out set: frozen before the decision and not used repeatedly for tuning.
- For small effects, a sample-size or power estimate is made beforehand.
- All retrieval variants use the same real embedding profile.
- Comparing two embedding models is its own run and is not mixed with the hybrid
  comparison.

### 15.6 Environment, runner and chat capture

Ragas 0.4.4 declares `requires-python >=3.9`. That does not exclude Python 3.14,
but it is no explicit proof of compatibility. An installation and import smoke in
an isolated environment remains required.

The runner lies outside the production imports in its own, versioned evaluation
area. Cases, configuration and results are kept as files; JSONL and Markdown are
the result formats.

Proposed structure, not yet approved:

```text
evals/
  cases/library/
  cases/manuscript/
  runs/<run-id>/
  ragas/
```

The optional Ragas dependency goes into its own uv group, modelled on the existing
fuzz group, not into the normal development or production dependencies. The final
repository path and the group configuration are fixed in the Lane-A design.

The specific endpoint `/api/chat/ask` is currently not called by a UI. Answers are
however stored in `llm_calls.response_text`; interview answers lie in
`assistant_turns.text`. For the evaluation the service or ASGI path must still be
called directly, because the stored audit rows do not form the complete structured
evaluation data set of question, passage IDs, scores and retrieval configuration.
Question, passages, answer and configuration are therefore captured as their own
run artefact.

Before model-based decisions, 10 to 20 outputs are blind-rated by humans and
calibrated with the automatic metrics. Judge and generator model are documented
separately. On stochastic results, several runs and their spread are reported.

## 16. Technology candidates

| Area | Candidate | Status |
| --- | --- | --- |
| Embeddings | BGE-M3 or another real multilingual profile | To check |
| Reranking | BGE-M3 INT8 via FastEmbed or an endpoint | Optional, to check |
| Deterministic analysis | textstat | Suitable candidate |
| Linguistic features | spaCy with German and French pipelines | Suitable candidate for the other linguistic features; not used for coreference (§11.4) |
| Sentiment | VADER / TextBlob | Unsuitable for German and French literature |
| Coreference | One LLM job on all third-person pronouns with the character list | Provider-only (owner decision 2026-12-02); no rule stage |
| ANN | HNSW, later other methods | Benchmark-driven |
| RAG evaluation | Ragas | Optional complement |

No candidate is adopted for a high score alone. Beforehand, Python 3.14 support,
licence, data flow, RAM, latency, cost and reproducibility must be checked.

For coreference the first spike measured Python 3.14, RAM and latency and supplies
the LLM accuracy and resource evidence; the second re-measured the rule variants on
Python 3.14 and recorded their duration. The remaining merit-gate items for the
provider-only job are completed in its Lane-A design (§11.4). The checklist
continues to apply to the other spaCy features.

## 17. Order of decisions

This is not implementation planning but the order of subject-matter dependencies:

1. Design the record alignment, ADR-105 and the spec change — carried out on
   2026-11-30 (this document, ADR-105, the spec change).
2. Specify the SourceVersion, EvidenceSpan and Uniform-Run foundation.
3. Establish the library retrieval baseline and the library gold set.
4. Introduce hybrid retrieval on the basis of the measurement.
5. Specify the manuscript-analysis separation and the manuscript gold set.
6. Begin the deterministic analysis with readability.
7. Coreference after readability: one provider-only LLM job on all third-person
   pronouns with the character list, without a rule stage (§11.4). The first spike
   supplies its LLM accuracy and resource evidence, the second records the rejected
   rule stage, and its Lane-A design completes the merit gate (§16).
8. Add LLM analyses with review and evidence.
9. Only then decide on reranker, ANN, batch and further analysis surfaces.
10. Use Ragas optionally and outside the normal CI.

The first direct retrieval comparison should run between:

- Baseline: today's vector search with the same real embedding profile
- Candidate: real hybrid search with RRF
- Optional: the same candidate plus a measured reranker

All variants use the same cases, chunks, filters and profiles.

## 18. Success criteria

### Invariants

- Cross-user leaks: null.
- No automatic canon merges.
- EvidenceSpans lie entirely within the referenced source version.
- Unresolvable quotes create no evidence.
- `fake` is not a production profile.
- Manuscript scenes are no part of library retrieval.

### Metrics

- Recall@5, MRR@5 and Precision@5 against a fixed baseline.
- p95 latency within the previously defined budget.
- Index size, re-embedding time and write load.
- Claim-to-evidence precision and quote coverage.
- Entity and relation F1.
- Abstention and conflict detection.
- Faithfulness only with a real judge and human calibration.

Recall or MRR thresholds are set only after the gold-set size, distribution and
desired effect are fixed. A fixed value such as 0.05 is no sound threshold for 20
to 30 cases.

## 19. Decisions

### Decided

The product owner approved the direction on 2026-11-30; where a single decision has
its own date, it is named.

- Manuscript text stays a separate analysis corpus for now.
- PostgreSQL and pgvector stay.
- No second store, broker or external telemetry system.
- Review stays the only way into the canon.
- Evaluation is a small, optional, manual layer with two versioned gold sets
  (library, manuscript) and Narrare's own metrics; Ragas is an optional complement
  outside the normal CI, and no mandatory CI run with paid judge models arises.
- The hybrid-retrieval target picture and the ANN triggers follow the existing
  plan.
- Readability comes before coreference, which comes before beta reader.
  Coreference is a provider-only feature (owner decision 2026-12-02, amending the
  decisions of 2026-11-30 and 2026-12-01): with a model provider configured, one
  analysis job runs on all third-person pronouns of a scene with the character
  list; users without a provider get no coreference. There is no rule-based stage:
  the rule stage missed the 90 % candidate-hit and 70 % marking-precision bars
  (candidate hits 28.8/58.3/37.8 %, at best 59.3/86.1/68.9 % with the gold list;
  marking precision 0 to 1.6 %). The first spike's full-coverage LLM arm, with the
  gold list as a stand-in, resolved 96.6/100/98.7 % correctly at 2.6 to 3.4 %
  wrong merges (§11.4, §16). Ambiguous means: more than one character comes into
  question as the referent. Every analysis surface, coreference included, needs a
  merit gate.

### Recommended preliminary decisions

These are the concept's recommendations. They are not among the decided items
above; each is specified and decided in the Lane-A design of the building block it
belongs to, unless the owner decides it earlier.

- Processing runs in the user's instance, the judge included; a judge outside the
  instance is a deliberate opt-in.
- The embedding profile is installation-wide at first; with one user per instance
  (ADR-101, confirmed 2026-11-30, amended 2026-12-01) that is the profile of this
  one user, on their machine or on a server they operate.
- The consistency check is the first transformation path for runs and evidence.
- `canon_strictness` is removed until an effective policy exists.
- Merge undo is promised only once `MergeRecord` and recovery are designed.
- ADR-105 carries the durable target decision; the spec is changed accordingly —
  carried out on 2026-11-30 (ADR-105; spec §3, §6, §11, §13).

### Open questions

Questions to the owner. Resolved questions name their date.

- Which real embedding profile is examined first?
- Which judge endpoint is used, one that fits the operating model of the instance?
- Which analysis surface passes the merit gate first after the consistency check?
- Is merge recovery part of the first canon change, or is it delivered later?
- Who curates the first library and manuscript gold sets?
- Does the content hash of a scene SourceVersion cover the stored text with
  formatting markers or the marker-free normal form? (§9.1) — The formatting
  wave's design doc recommends the stored text (§5.8) and leaves the decision here.
- Is the decision in which coordinates evidence offsets count for scene prose
  (normal form or stored text) left to the formatting wave's design doc? (§9.2,
  §13) — That document's §5.8 counts them in the normal form and derives the
  stored span; it is now in this repository
  ([2026-11-30-formatting-wave-design.md](2026-11-30-formatting-wave-design.md)).
- Does the lead decision hold that the marker-free normal form binds only the
  analyses of strand B and that the formatting wave's design doc decides on
  continuation and rewriting? (§9.1, §11.3) — That document's §7.4 keeps
  continuation and rewriting on the stored text with markers.
- Should the versioned scenes of the manuscript gold set carry formatting markers,
  so that the normal form and the metrics are checked under them? (§15.1)
- Does English join German and French as a language for the coreference LLM job,
  or does the job stay with German and French? (§11.4)
- Where the four rules of §6.4 live — **resolved 2026-12-03**: as standing rules
  6–9 in `docs/_shared/CONSTRAINTS.md`, which exceeds the spec's end-state
  target of at most five rules (spec §8); the deviation is recorded there and in
  ADR-105. (Raised with the English transfer on 2026-11-30, not in the draft of
  2026-11-26.)
- Resolved 2026-11-30 (amended 2026-12-01): in hosted operation, is an installation
  for the embedding profile the whole instance across all users or the single
  user? (§10.3) — One user per instance, whether on the user's machine or on a
  server they operate (ADR-101, amended 2026-12-01), so the two coincide.

## 20. Review findings and their resolution

| Review finding | Resolution in the design |
| --- | --- |
| Concept stands beside the existing record | §6.2 names every adopted, sharpened or replaced decision. |
| Place, language and ADR unclear | §6.3 fixes the German working draft, the English repository version and ADR-105. |
| SourceVersion without granularity and retention | §9.1 introduces reference-based materialisation, hash deduplication and retention. |
| Origin of evidence and existing stock unclear | §9.2 and §9.4 define quote resolution, the legacy projection and `evidence_missing`. |
| Novel scope and two data flows ignored | §2, §8, §10.1 and §11.1 separate library retrieval and manuscript analysis explicitly. |
| Merge without recovery | §12 and §9.3 demand a MergeRecord before undo is promised. |
| Batch and job statement too broad | §14.1 describes the actual one-job claim and checkpointable work. |
| Embedding profile incomplete | §10.3 and §10.4 define scope, snapshot, generation and re-embedding. |
| `llm_calls` described twice | §14.2 names only the actually new metadata. |
| Ragas requirements imprecise | §15.3 separates the standard, IDBased and NonLLM variants. |
| Ragas language limits missing | §15.4 covers guillemets, minimum length and empty quotes. |
| Gold set too small for effect thresholds | §15.5 and §18 separate smoke test, calibration and the held-out decision. |
| Chat evaluation without UI or structured run artefact | §15.6 takes the existing answer storage into account but captures the complete evaluation data set directly via service/ASGI. |
| TipTap decoration overstated | §13 names the focus plugin and the missing anchor API. |

## 21. Open review questions

The next review should pay particular attention to these points:

- Is the reference-based SourceVersion formation consistent with the planned scene
  versions and diffs?
- Are quote plus prefix/suffix and derived offsets sufficient for every kind of
  evidence contemplated, also with formatting markers in the stored scene text?
- Is the installation-wide embedding profile scope the right first stage?
- Is the existing stock migrated soundly without a second truth and without
  invented evidence?
- Is the separation of library retrieval and manuscript analysis extensible in the
  long run without creating two competing domain models?
- Which analysis surface justifies its permanent effort first?
- Are the four governance rules and their cheaper alternatives soundly reasoned?
  (Decided by the owner on 2026-12-03.)

## 22. Overall verdict

The most sound concept is not a new AI stack but a quality architecture on the
existing platform:

- PostgreSQL and pgvector stay.
- Library retrieval and manuscript analysis stay separate for now.
- Evidence and versioning are added.
- Anchors follow the existing quote-plus-context model.
- Retrieval becomes hybrid and measurable.
- Analyses are layered and led through a merit gate.
- Canon stays human-controlled.
- Observability becomes run-based.
- Ragas becomes a small optional complement for RAG answer quality.

The design is thereby not a second architecture record but the reasoned basis for
ADR-105, the spec change and the later Lane-A designs. It introduces no new
infrastructure; the four rules were approved on 2026-12-03.
