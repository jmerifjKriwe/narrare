# ADR-106 — The scene text format is canonical `scene-prose/2`

> **Status:** ✅ Accepted
> **Date:** 2026-12-04
> **Deciders:** Product owner (supersession and maps deferral decided 2026-12-04)
> **Supersedes:** the wave design §5 grammar — the 2026-11-30 formatting
> wave design's normative scene text grammar (§5.2–§5.8), replaced by the
> landed CommonMark pipeline; the design's §7 reading rules stay in force
> **Related:** [ADR-100](ADR-100-v2-greenfield-rebuild.md); the
> [2026-11-30 formatting wave design](../../superpowers/specs/2026-11-30-formatting-wave-design.md),
> [2026-12-02 scene and entity content profiles design](../../superpowers/specs/2026-12-02-scene-and-entity-content-profiles-design.md)
> (§11.2, the extension record), the
> [2026-12-04 formatting wave port plan](../../superpowers/plans/2026-12-04-formatting-wave-port-plan.md)
> (Task 1 delivers both symbols; the build session's ruling supersedes the
> prompt half of M4)

---

## Context

The formatting wave design (owner-approved 2026-12-02) wrote a scene text
grammar of its own in its §5 — delimiter runs, escape sets and the two
stored-side maps of §5.8 — because at design time the stored scene text was
plain prose. Between its verification and the wave's build, the
content-profiles wave landed (owner-approved 2026-12-02): canonical
`scene-prose/2` text with one CommonMark-based pipeline per language
(`app/kernel/content/` for Python, `web/lib/content/` for TypeScript), the
shared corpus `app/kernel/content/corpus/corpus.json` as the conformance
fixture, and the plain projection as the marker-free reading. The wave
design's §3/§5/§7.1 describe a `main` that no longer exists; its §14's
commit-2 items are landed except the ones this record decides. What remained
open: which artifact IS the scene text format's authority, what later readers
must fold, and whether the wave's two stored-side maps (stored text ↔ normal
form offsets) get built now.

---

## Decision Drivers

- One format, one authority: two candidate grammars (the wave design's §5
  walk and the landed CommonMark pipeline) cannot both bind readers.
- The corpus is the conformance fixture both language pipelines already read
  (pytest and vitest); a drift on either side turns one suite red.
- Evidence PR 2 stores its spans in normal-form coordinates only (evidence
  design §6.2) — offsets are derived metadata, never written — so no consumer
  of the stored-side maps exists in either wave.
- Readers beyond the projection (quote resolution, deterministic metrics)
  fold whitespace; every home of that rule must name the same class.

---

## Options Considered

### Option A — Build the wave design's §5 grammar as a second reader

Re-derive the delimiter-run walk, escape set and stored-side maps for the
CommonMark storage.

**Pros:** the design's §5 conformance tables would hold verbatim.

**Cons:** a second parser family beside the landed one, two normal forms to
keep in step, and specification work with no consumer (the maps' edge rules
are written against the superseded grammar).

### Option B — The landed pipeline is the format; no new reader

`scene-prose/2` as canon: canonical bytes as the compatibility contract, the
plain projection as the marker-free reading, one compiled whitespace class
exported once for Python readers. The stored-side maps stay unbuilt until
their first consumer specifies them.

**Pros:** one pipeline per language, already corpus-pinned; the reading
contract is a name, not a reimplementation.

**Cons:** the wave design's §5 conformance tables are superseded (they yield
to the shared corpus); the maps' eventual consumer inherits the
specification work.

---

## Decision

**We choose Option B.** The scene text format is canonical `scene-prose/2`:
one CommonMark-based pipeline per language, the canonical bytes are the
compatibility contract (a serializer change that alters bytes for the same
AST is breaking — content-profiles spec §11.2), the plain projection
`project_text(text, SCENE_PROFILE_ID)` is the marker-free reading, and
`app.kernel.content.WHITESPACE` is its Python whitespace class (Python's
`\s` on `str`; `web/lib/words.ts:20` and the two SQL strips are its other
homes). The wave design §5's grammar is superseded; §11.2 of the
content-profiles design is the record of the storage extension. The two
stored-side maps of §5.8 are deferred, not dropped, to their first consumer
(owner decision of 2026-12-04) — evidence PR 2 needs neither.

---

## Rationale

The format authority question answers itself once the content-profiles wave
landed: the corpus-pinned CommonMark pipeline is in force on both sides, and
a second reader would reintroduce exactly the drift the corpus exists to
kill. The maps deferral follows from the consumer picture: PR 2 derives
offsets from the normal form and stores spans in N coordinates only, so
building the stored-side maps now would specify edge rules nobody exercises.
The first consumer (the metrics/anchor wave) specifies them against this
record's interface — the normal form plus `WHITESPACE`.

---

## Consequences

**Positive:**
- Every Python reader folds one compiled class; every web reader uses the
  same rule through `web/lib/words.ts`; the corpus pins both languages.
- A reader's interface is two symbols: the normal form
  (`project_text(body, SCENE_PROFILE_ID)`) and `app.kernel.content.WHITESPACE`
  — what a dependent plan can gate on.

**Negative / Tradeoffs:**
- The wave design's §5 conformance tables and §5.8's maps are superseded;
  their return needs a new specification from their first consumer.

**Constraints introduced:**
- No reader defines a second whitespace class, a second projection or a
  second reader; the corpus is the only conformance fixture.

---

## Implementation Notes

- The class lives in `app/kernel/content/whitespace.py`, re-exported from
  `app.kernel.content` (`__all__`); the reading-side commit (formatting wave
  port, Task 1) delivers both symbols with the corpus rows
  (`escape-literal`, `unclosed-opener`, `underscore-emphasis`, `entity-marked`,
  `ws-*`).
- The continuation's entity scan reads the projected tail
  (`app/capabilities/writing/service.py`); the knowledge join reads the
  normal form (`app/capabilities/knowledge/jobs.py`).

**ADR status:** ✅ Accepted once the decision is in force; the record is a
one-time decision, not a standing rule. Evidence belongs in the commit that
implements the decision, not in the record itself.

---

## Review Trigger

*When should this decision be revisited?*

- [ ] When the first consumer of the stored-side maps (the metrics/anchor
      wave) specifies them — the deferral ends there.
- [ ] When a serializer change must alter bytes for the same AST — the
      compatibility contract demands a migration plan first.
