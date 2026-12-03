# ADR-105 — AI quality is built on evidence, on the existing platform

> **Status:** ✅ Accepted — the direction, approved by the product owner on
> 2026-11-30. The four rules decided on 2026-12-03 are in force since that day
> (Decision 8).
> **Date:** 2026-11-30
> **Amended:** 2026-12-02 — coreference is provider-only (Decision 6);
> embeddings default to none and the fake serves only under
> `NARRE_ALLOW_FAKE=1` (PR 1 of the real-AI design);
> 2026-12-03 — the four rules are in force (Decision 8)
> **Deciders:** Product owner
> **Related:** [ADR-100](ADR-100-v2-greenfield-rebuild.md),
> [ADR-101](ADR-101-local-service.md), spec §3, §6, §8, §9, §11, §13; the
> reasoning is the
> [2026-11-30 evidence-based AI quality design](../../superpowers/specs/2026-11-30-evidence-based-ai-quality-architecture-design.md)

---

## Context

Narrare's AI work — library retrieval and the chat answers built on it, the
consistency check and the analyses planned after it — cannot say today where an AI
statement comes from, which source, model, prompt and analysis state it rests on,
or how good it actually is. The base is sound but incomplete: document search is
vector-only with no ANN index; embeddings default to `fake` and are configured
process-wide; `Chunk` carries no offsets and `Document` no content hash or source
version; `EntitySuggestion` and `ConsistencyFinding` change their status in place;
the user-triggered entity merge deletes the source without a record and without
undo; embedding calls are not audited; `canon_strictness` has no demonstrated
effect; no versioned gold set exists. The removed `eval-nightly` and the
golden/VRT machinery (spec §6) are not to return.

The owner decided on 2026-11-26 that the manuscript text stays a separate
analysis corpus, and on 2026-11-30 the scene storage form (Form 2: italic and bold
markers in the stored scene text). On 2026-12-02 the owner decided that coreference
is provider-only, amending the staged decision of 2026-11-30 and the 2026-12-01
decision to widen stage 2 and re-spike the rule stage. The owner settled the
operating model on 2026-11-30 — one user per instance — and amended ADR-101 on
2026-12-01 to include a server the user operates; the design therefore says "the
user's instance", not "local". The owner approved the overall direction on
2026-11-30 and left four proposed rules open; the owner decided all four on
2026-12-03. The design carries the reasoning, the alternatives inside the
direction and the open questions; this record states the decision, its scope and
its cost.

---

## Decision Drivers

- An AI statement that cannot be traced to a source passage cannot be reviewed,
  and a canon built on it is not truth.
- PostgreSQL + pgvector, the LLM contract, the Postgres jobs and TipTap are proven
  (ADR-100, ADR-101, ADR-103). A second store, a broker or an external tracing
  system crosses a boundary (spec §8) and buys nothing that is missing.
- Quality that is not measured cannot justify a new model or method; a small gold
  set cannot either.
- No new mandatory gate, no paid judge in CI, no baseline machinery (spec §6, §8);
  user manuscripts are never an evaluation corpus by default.
- The governance budget (spec §8): a new rule is proposed with three statements
  and built only after the owner's approval.

---

## Options Considered

### Option A — Evolve the existing stack

Evidence, versioning, hybrid retrieval, layered analyses and a small evaluation
layer on PostgreSQL, pgvector, the LLM contract, the Postgres jobs and TipTap.
Ragas optionally for standardised RAG answer metrics; Narrare's own metrics for
retrieval, scope safety and evidence quality.

**Pros:** one store; data sovereignty in the user's instance; fits the capability
boundaries, the jobs and the tests.

**Cons:** Narrare's own evidence and run logic must be built cleanly — source
versioning, anchor resolution, the legacy projection.

### Option B — External RAG or evaluation stack

A hosted or third-party RAG and evaluation platform.

**Pros:** quick access to finished tools.

**Cons:** a second data flow, vendor lock-in, additional infrastructure, conflict
with the project rules. **Rejected as the foundation.**

### Option C — Only Narrare's own minimal quality harness

No Ragas at all; every metric built in-house.

**Pros:** very lean, no Ragas dependency footprint.

**Cons:** retrieval, judge and answer metrics must be rebuilt. **Kept as the
evaluative fallback layer** if Ragas proves unsuitable.

---

## Decision

**We choose Option A.** Narrare's AI quality becomes a quality architecture on the
existing platform, not a new AI stack.

**Decided — in force since 2026-11-30, coreference since 2026-12-02:**

1. PostgreSQL and pgvector stay the only store; the LLM contract, the Postgres
   jobs and TipTap stay the foundation. No second store, no broker, no external
   telemetry system.
2. Two strands stay separate: library retrieval and manuscript analysis, each
   with its own gold set. Manuscript scenes do not enter document retrieval.
3. Evidence and versioning are added: a source version (materialised by a
   reference, deduplicated by content hash), an evidence span (quote plus
   prefix/suffix; offsets are derived metadata), a statement or finding, an
   analysis run (the domain shape of a job, not a second run mechanism) and an
   append-only review decision. They become kernel domain once two capabilities
   use them.
4. Review stays the only way into the canon. No automatic canon merge;
   destructive mutations always need a human decision. Already accepted entries
   without evidence are led as `legacy_accepted` or `evidence_missing`; no
   evidence is invented after the fact.
5. Hybrid retrieval (full-text plus vector, Reciprocal Rank Fusion, the `simple`
   text-search configuration) and the ANN triggers follow the existing plan: no
   ANN before a fixed dimension; about 100k chunks is the planning trigger,
   decided by recall, latency, memory and write load.
6. Readability comes before coreference, which comes before the other analyses.
   Coreference is a provider-only feature (owner decision 2026-12-02, amending
   2026-11-30 and 2026-12-01): with a model provider configured, one analysis job
   runs on all third-person pronouns of a scene with the character list; users
   without a provider get no coreference, and there is no rule-based stage. The
   rule stage missed the 90 % candidate-hit and 70 % marking-precision bars; the
   first spike's full-coverage LLM arm, with the gold character list as a stand-in,
   one model, one prompt, one endpoint and an AI annotator, resolved
   96.6/100/98.7 % correctly at 2.6 to 3.4 % wrong merges (design §11.4, §16).
   Every analysis surface, coreference included, passes the merit gate
   (spec §11).
7. Evaluation is a small, optional, manual layer: two gold sets and Narrare's own
   metrics, with no mandatory CI run with paid judge models. Ragas is an optional
   complement for RAG answer quality (design §15).
8. The four rules below are in force since 2026-12-03: newly accepted statements
   need evidence or an explicit user origin; prompt and schema version are
   mandatory metadata for new analyses; a model or method change needs a
   versioned gold set; quality is measured before adoption. They stand as rules
   6–9 in `docs/_shared/CONSTRAINTS.md`.

**Decided on 2026-12-03 — the four rules, in force since that day.** The owner
approved each on the basis of the design (§6.4); the three statements spec §8
demands:

| Rule | (1) Failure it prevents | (2) Effort per change | (3) Cheaper alternative |
|---|---|---|---|
| Newly accepted statements need evidence or an explicit user origin | Unsubstantiated canon is taken over as truth | Every accept path must supply or resolve evidence; the existing stock must be classified | Leave evidence optional and visibly mark unverified entries |
| Prompt and schema version are mandatory metadata for new analyses | Runs cannot be reproduced or compared | Every producer must write stable versions; old data is marked `unknown` | Store only the prompt key and a configuration hash |
| A model or method change needs a versioned gold set | Optimisation by taste and overfitting | Curate cases, freeze splits, archive runs | A small blind A/B check without permanent infrastructure |
| Quality is measured before adoption | Expensive regressions are noticed only by users | Maintain harness and artefacts | Adoption with limited rollback and observation |

The four rules stand in `docs/_shared/CONSTRAINTS.md` as rules 6–9, in the
design's §14 wording, with the origin "design §14, ADR-105" and the date
2026-12-03. The form exceeds the spec's target of at most five rules; that
deviation is recorded in spec §8 and in the constraints page, as this record's
review trigger foresaw.

**Lead decisions the owner confirms with the approval.** The marker-free normal
form for the analyses of strand B (design D1, §9.1) and the instance-neutral wording
of the operating model (D4) were set by the lead for the alignment. The owner
confirms them with the approval; they are not this record's own decisions. The two
coreference spikes are done: their results decided the surface, and on their
evidence the owner dropped the rule stage (design §11.4, §16).

**Not decided — left to the Lane-A designs.** The design's recommendations (design
§19: the consistency check as the first transformation path, removal of
`canon_strictness`, merge undo only once a merge record and recovery exist, the
installation-wide embedding profile) and its open questions (the first real
embedding profile, the judge endpoint, the first analysis surface after the
consistency check, merge recovery, who curates the gold sets, the content hash and
offset coordinates of scene prose, the languages of the coreference LLM job).

---

## Rationale

The distinguishing question was what is actually missing. The storage, the LLM
contract, the job lane and the editor work and are tested; what is missing is the
trace from an AI statement to a source passage, the version of what produced it,
and a measurement that says whether a change made things better. An external stack
adds a second data flow and an infrastructure obligation to obtain tools whose
results would still rest on Narrare's own sources and scopes — and the second store it
needs crosses the boundary spec §8 names. Option C gives up
standardised answer metrics that are free to take optionally. Option A keeps one
store and one set of tests and spends the effort where the gap is: the evidence
and run foundation, built as kernel domain only where two capabilities need it.

The trade accepted deliberately: the foundation is real work — source versioning
granularity, quote resolution, a legacy projection without a second truth — and
until it exists, better models remain hard to judge. The four rules were kept out
of the 2026-11-30 decision because each creates effort on every future change,
and spec §8 wants that effort weighed by the owner, statement by statement, not
carried in with a direction. The owner weighed and approved them on 2026-12-03.

---

## Consequences

**Positive:**
- Every relevant AI statement becomes traceable to a concrete source version, and
  every run reproducible in its input, method and configuration.
- Better models become judgeable: retrieval, answers and analyses can be measured
  against versioned gold sets before and after a change.
- One store, one job lane, one editor stay; no capability imports another.
- No new mandatory gate and no paid judge in CI.

**Negative / Tradeoffs:**
- Narrare's own evidence and run logic must be built cleanly, one Lane-A design
  and one E2E leg per building block.
- Scene-prose readers inherit the formatting markers of Form 2 until the
  marker-free normal form of the formatting wave's design doc is implemented (its
  §5.8); the design depends on that document for marker syntax, normal form and
  character spans.
- An optional, manual evaluation layer only measures what its gold sets cover;
  20 to 30 cases do not prove small effects, and without a mandatory gate a
  regression can go unnoticed between two manual runs.
- Re-embedding becomes a generation switch instead of an in-place overwrite:
  two generations coexist and cost storage until the retention rule expires.
- The existing stock is carried as `legacy_accepted` / `evidence_missing` — made
  visible, not repaired.

**Constraints introduced:**
- Four standing rules were added on 2026-12-03 (rules 6–9 in
  `docs/_shared/CONSTRAINTS.md`); the nine rules exceed the spec's target of at
  most five, and the deviation is recorded in spec §8.
- Data moves such as an embedding generation go through the `jobs` table, never
  through a revision (ADR-103, D8); their handlers are idempotent because the
  lane is at-least-once.
- `fake` is never a production embedding profile, and a fake provider is never
  evidence of production model quality.

---

## Implementation Notes

Nothing is built by this record. The building blocks and their order are design
§17; each gets its own Lane-A design with an E2E leg:

1. The SourceVersion, EvidenceSpan and Uniform-Run foundation.
2. The library retrieval baseline and the library gold set; hybrid retrieval on
   the basis of the measurement.
3. The manuscript-analysis separation and the manuscript gold set.
4. The deterministic analysis, beginning with readability; coreference after it
   as one provider-only LLM job on all third-person pronouns with the character
   list. The first spike supplies the LLM accuracy and resource evidence, the
   second records the rejected rule stage; the Lane-A design still completes the
   merit gate.
5. LLM analyses with review and evidence; only then reranker, ANN and batch
   decisions; Ragas optionally and outside the normal CI.

Dependencies the designs must honour:

- The formatting wave's design doc of 2026-11-30 — marker syntax, marker-free
  normal form, character spans, continuation and rewriting — now in the
  repository as
  [2026-11-30-formatting-wave-design.md](../../superpowers/specs/2026-11-30-formatting-wave-design.md);
  its §5.8 defines the normal form.
- The planned append-only scene versions with diffs (ROADMAP contract 2.4), which
  `SourceVersion` ties into for deduplication and retention.

The spec changes shipped with this record: §3 (the evidence and run foundation),
§6 (evaluation), §11 (analysis surfaces and the merit gate) and §13 (the four
rules, resolved on 2026-12-03). The operating-model lines of spec §9 and §13
are not touched by this record.

**ADR status:** ✅ Accepted — the direction is in force since 2026-11-30; the
four rules are in force since 2026-12-03.

---

## Review Trigger

*When should this decision be revisited?*

- [ ] When the corpus approaches about 100k chunks with a fixed embedding
      dimension — measured recall, p95 latency, memory and write load decide on
      an ANN index (design §10.6).
- [ ] When a novel-scoped source is introduced (`Document.novel_id`): merging the
      two strands is then its own architecture change with its own evaluations
      (design §8, §10.1).
- [ ] When the operating model of ADR-101 changes — more than one user per
      instance reopens the installation-wide embedding profile and the scope
      assumptions (design §10.3).
- [x] The formatting wave's design doc landed on 2026-12-02 — it fixes marker
      syntax, the marker-free normal form (§5.8) and the character spans, and
      settles the offset coordinates. The content-hash question (design §9.1; the
      formatting design recommends the stored text) and the gold-set marker
      question (design §15.1) stay with the evidence foundation.
- [ ] When a rule-based or local-model coreference stage becomes credible — the rule
      stage reached a marking precision of 0 to 1.6 % in the two spikes; a new
      measurement reopens it (design §11.4, §16).
- [x] The owner decided the four rules on 2026-12-03 — this record is updated
      and `docs/_shared/CONSTRAINTS.md` carries them as rules 6–9; the form
      exceeds the spec's target of at most five rules and is recorded as a
      deviation (spec §8).
- [ ] When a measured blockade of the single worker appears — a separate lane or
      a batch claim is designed only then (design §14.1).
- [ ] When Ragas proves unsuitable in the isolated-environment smoke on Python
      3.14 — Option C, Narrare's own harness, takes over (design §15.6).
