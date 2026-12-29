# Narrare v3 Reference Adoption Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give contributors one current architecture reference and preserve the historical design record.

**Architecture:** Adopt v3 in one documentation change. Keep the dated v2 document available for historical citations. Plan product changes separately.

**Tech Stack:** Markdown, Git, existing documentation tests.

**Spec:** [Narrare v3](../specs/2026-12-22-narrare-v3-architecture-design.md), Authority, compatibility and acceptance.

## Global Constraints

- Keep `api → capabilities → kernel` and the nine standing rules.
- Keep the existing CI and documentation tests unchanged.
- Keep developer text English. Architecture numbering is independent of product releases.

## Review Focus

- A new contributor following any current entry point reaches v3.
- Historical section numbers still identify the dated source.
- The Stitch overview preserves the design context tested by the documentation suite.
- Governance changes still require explicit approval.
- A reader can distinguish target behavior from shipped capabilities.

---

### Task 1: Adopt the approved reference atomically

**Files:** `AGENTS.md`, `docs/_shared/CONSTRAINTS.md`, `CONTRIBUTING.md`,
`TESTING.md`, `ROADMAP.md`, `docs/README.md`, `docs/architecture/decisions/INDEX.md`,
`docs/design/stitch/README.md`, `REVIEW.md`, `.github/ISSUE_TEMPLATE/needs_approval.md`,
the linked spec and this plan.

**Interfaces:** Existing Markdown links and governance references. No runtime interface changes.

- [ ] Run the following from the repository root before adoption. Expect a missing current reference, then success after the edits.

```bash
set -eu
v3=2026-12-22-narrare-v3-architecture-design.md
v2=2026-10-21-narrare-v2-architecture-design.md
for f in AGENTS.md docs/_shared/CONSTRAINTS.md CONTRIBUTING.md TESTING.md ROADMAP.md docs/README.md docs/architecture/decisions/INDEX.md docs/design/stitch/README.md; do
  grep -Fq "$v3" "$f"
done
test -s "docs/superpowers/specs/$v2"
grep -Fq "$v2" docs/design/stitch/README.md
grep -Fq 'NEEDS-APPROVAL' docs/_shared/CONSTRAINTS.md
grep -Fq 'Explicit approval' "docs/superpowers/specs/$v3"
grep -Fq 'target architecture' "docs/superpowers/specs/$v3"
```

- [ ] Record approval dated 2026-12-22. Point the eight entry points above at v3, retain v2 as historical context in Stitch and identify the current governance section in review and issue guidance.
- [ ] Repeat the assertions and run `just test-docs` and `git diff --check`. Require zero failures and no whitespace errors.
- [ ] Review the entire documentation change, including new files. After green review and publication authorization, stage only the listed files and commit with subject `chore(docs): adopt the Narrare v3 architecture reference` and the required `Assisted-by` trailer.

## Product work after adoption

Plan each deliverable against the then-current main and its active worktrees.
These are planning boundaries and proof obligations, not authorization to
implement them. The letters refer to the architecture, not release numbers.

1. **Catalog (§A/B).** Trace one existing offline command and one model-backed
   operation through owner definitions, generated views and availability.
   Reject broken links and forbidden exposure. Reconcile the Phase 2.9 command
   and 2.10 help inventories here. Neither needs a running agent.
2. **Evaluation baseline (§H).** Freeze separate versioned task fixtures and
   current quality, usage and latency measurements before switching methods.
   Keep the portable submission validator independent of production imports.
   Prove incompatible reports and fabricated aggregates cannot change defaults.
3. **Durable work (§A/D).** First prove retry after lost acknowledgement for
   one approved entity handoff. Exercise stale versions, competing tabs and
   deletion. Then prove bounded claims and recovery around a worker crash,
   including uncertain spend. Reconcile overlap with the reliability review.
4. **Model execution and settings (§C/G).** Use the baseline and durable
   attempt accounting to replace one existing call path at a time. Compare
   credentials, cancellation, usage, output validation and quality before
   removing its predecessor. Test resets without new permissions or secrets.
5. **Knowledge and context (§E).** Prove run provenance and invalidation on a
   relationship-only edit before reusing results. Then exercise universe
   membership, explicit exceptions, conflict review and deletion across
   derived memories. Verify independent series and novel privacy.
6. **Integrated conversation (§F).** Combine the prior contracts in one
   reachable flow: automatic or explicit specialist, interview, confirmation,
   creation, analysis and reload. Prove a parked dialogue retains its draft
   while a background completion leaves the active dialogue untouched.
   Include direct entry and a personal profile with restricted permissions.

Catalog, evaluation and durable work can be planned independently. The
conversation proof needs the relevant contracts from all three plus execution
and versioned knowledge. Keep remote integrations outside this scope.
