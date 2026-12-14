# Proposal and Diff (Contract 2.2) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship roadmap contract 2.2 — a stored proposal with per-hunk explicit acceptance — with rewrite-selection (WRITE-004) as its first consumer, proven by a real-stack E2E leg.

**Architecture:** Three seams over one contract. The backend stores `proposals` + `proposal_hunks` in the writing capability and applies accepted hunks under the existing `body_version` CAS (flush-first on the client). The editor surface is a selection-bar entry plus a proposals panel whose geometry comes from a Stitch round with an owner checkpoint. Continuation's ghost path is untouched.

**Tech Stack:** Python · FastAPI · SQLAlchemy async · Alembic · React + TanStack Router + TipTap · Vitest · pytest + Playwright E2E · Stitch (design authority)

**Spec:** `docs/superpowers/specs/2026-12-12-proposal-and-diff-design.md` (contract 2.2, `ROADMAP.md:123`)

## Global Constraints

- Decisions D1–D9 in the spec (§13) are settled by the owner before Task 2 starts; the plan assumes the recommendations. Any change to D4 (coordinates) or D5 (conflict semantics) reopens the spec, not just the code.
- Lane A (AGENTS.md:114-117): one implementer and one independent reviewer per task, one whole-branch review, a new E2E leg. A task is a seam: surface + code + E2E leg land together (AGENTS.md:149-153). Nothing is committed before its task review is green.
- Capability boundary (CONSTRAINTS rule 1): no imports between capabilities; shared pure code (the paragraph diff) lives in the writing capability now and moves to kernel only at the second consumer (spec §5.1, ADR-105:114-116). All reads/writes go through the scoped repository base; no hand-written `user_id` comparisons outside it.
- Migration discipline: model + migration in the same commit; revision via `just db-revision` off the single head `bed4cdecd2b1`; downgrade raises `RuntimeError` (ADR-103). `app/kernel/db/tests/test_migrations.py` (single-head `:128`, empty-DB-equals-models `:211`) and `test_user_scoping_rule.py` must stay green.
- Generated artifacts are never hand-edited: run `just generate`, keep `just check-generated` green (justfile:275-280) whenever schemas/endpoints change.
- Every new user-visible string lands in all writing catalogs (`en`, `de`, `fr` under `app/capabilities/writing/web/i18n/`), keyed by owner namespace (`writing.workspace.…`), sorted; a missing key is a build error (CONSTRAINTS rule 5).
- The product fake is the only LLM fake and only under `NARRE_ALLOW_FAKE=1` (CONSTRAINTS rule 2). Unit tests use stub providers capturing the `CompletionRequest` (precedent `test_continuation.py:299,492-507`).
- Stitch is the sole design authority; never hand-edit archived HTML (`docs/design/stitch/README.md:60-61`); owner checkpoint in Stitch before export of any new geometry.
- Gates are read, not assumed (AGENTS.md:26-32): `just check` · `just test-file <path>` · `just test-e2e-file <path>` · `just verify` (affected suites) · `just verify all` at closeout. Conventional commits; `feat` carries a one-line `User-visible:`; agent commits end with trailer `Assisted-by: OpenCode (<model>)` via `git commit --trailer` (AGENTS.md:170-185).

## Review Focus

1. **Exactly-once:** a second accept/discard on a decided hunk is refused (409); concurrent accepts of two hunks of one proposal cannot double-apply (row locks, spec §7).
2. **Stale means untouched:** stamp mismatch on accept ⇒ scene body byte-identical, proposal `stale`, honest panel face. No stamp-less write path exists in the new code (spec §5.3).
3. **Scope:** another user's proposal/scene is invisible to every new endpoint (scoped repository, rule 4); the scoping test suite is the proof.
4. **Continuation untouched:** ghost accept, tail insert and autosave conflict faces behave as before; `test_continuation_e2e.py` and `test_editor_e2e.py` stay green.
5. **Canonical text:** replacements are stored and applied as opaque canonical `scene-prose/2`; no re-parsing, no marker invention (ADR-106, spec R2).

---

### Task 1: Stitch round — proposal panel geometry (hard gate)

**Files:**
- Stitch project per `docs/design/stitch/README.md` (writing workspace screens); both faces (light authoritative, dark via token ladder — corrections and dark face only as new generation).
- Archive on export: `docs/design/stitch/screens/writing/…` at the same screen names the round produces (recorded names/ids come from the generation response only).
- Modify if named: `docs/design/stitch/gaps/2026-11-16-w4.md` (ledger row for the workspace slot, interim status).

**Interfaces:**
- Consumes: spec §8 behaviour (selection entry, instruction prompt, per-hunk base/replacement list with Accept/Discard, stale face, decided states).
- Produces: approved geometry + copy that Task 3 implements verbatim in layout terms. Panel placement (dock tab vs. column) is settled here; if the dock registry needs the host-capability extension (precedent: lore-graph `dockRoutes`, `writing/web/routes.tsx:104`), that lands in Task 3, not here.

- [ ] **Step 1:** Generate/edit the corrected draft in Stitch, both faces. Keep screen names stable; do not rename (names/ids from the generation/edit response only).
- [ ] **Step 2 (HARD GATE):** Owner checkpoint in Stitch. Stop with status BLOCKED awaiting owner checkpoint, reporting screen identification and what to approve — no export, no UI code before approval.
- [ ] **Step 3:** After approval: owner exports; unpack into the archive at the same names.
- [ ] **Step 4:** Audit both faces against spec §8 (entry, prompt, per-hunk list, stale face, empty state with no pending proposal). Run `just check`; read the output.
- [ ] **Step 5:** Commit archive + ledger interim: `chore(docs): draw proposal panel geometry in the workspace draft` with trailer. The design spec and this plan ride along if not already committed.

### Task 2: Backend contract — proposal store, diff, accept engine, rewrite generation

**Files:**
- Extend: `app/capabilities/writing/models.py` (existing file) with `Proposal`, `ProposalHunk`; migration via `just db-revision "add proposals and proposal_hunks"` off `bed4cdecd2b1`.
- Create: pure paragraph-diff module in writing (e.g. `app/capabilities/writing/textdiff.py`) — canonical-text in, hunk list (offsets + replacement + quote/prefix/suffix) out; kernel-move seam noted in a comment citing ADR-105.
- Modify: `app/capabilities/writing/schemas.py` (create/read/accept/discard DTOs; `body_version` reuse at `:332-335`), `service.py` (proposal service: create under flush-stamp, accept-bottom-up under lock via the existing CAS update at `scenes.py:166-173`, discard, stale marking), `repository.py` if the capability has one (scoped base only), `router.py` (the five endpoints of spec §7, delegating immediately).
- Modify: `app/kernel/llm/fake.py` — rewrite-purpose branch (`:647-661`) returning a deterministic altered passage; purpose constant beside `PURPOSE_PREFIX` (`contract.py:23-29`) or `response_schema` (`contract.py:110-127`), builder picks one and records why.
- Modify: `app/capabilities/writing/capability.yaml` only if a generated view actually reads a new field (otherwise `just generate` produces no diff — correct).
- Tests: `app/capabilities/writing/tests/test_proposals.py` (new), `test_textdiff.py` (new) or the capability's naming equivalent; extend affected suites only where the new endpoints touch them.

**Interfaces:**
- Consumes: spec §6 fields, §7 endpoint table, D1–D5/D9 as decided. Create carries the client's flush-first `expected_version`; accept carries **no** client stamp — the server compares the proposal's stored `body_version` and uses it as the CAS `expected_version` (spec §7). No new code path writes stamp-less.
- Produces: `POST …/proposals` (generation + stored hunks), `GET …/proposals?status=pending`, per-hunk accept/discard, proposal discard; accept returns the updated scene read with the new `body_version`. Task 3 consumes exactly these shapes — no frontend-only fields.

- [ ] **Step 1:** Models + migration; `just db-revision`; run the migration tests (`test_migrations.py` single-head and empty-DB parity) and read the output.
- [ ] **Step 2:** Pure paragraph diff + unit tests (empty diff ⇒ no hunks; insertions/deletions; multi-paragraph; canonical markers preserved byte-exact).
- [ ] **Step 3:** Schemas + service + router; fake-purpose branch. Integration tests: exactly-once per hunk (409 `hunk_already_decided` on accept or discard), two sequential accepts of one proposal compose into the correct final passage, stale-stamp refusal with byte-identical body, accept after intervening edit refused, discard transitions, cross-user invisibility.
- [ ] **Step 4:** `just generate` + `just check-generated`; `just check`; `just test-file` on the touched suites; read every output.
- [ ] **Step 5:** Reviewer pass on the task diff (read-only). Fix findings at the cause. Commit under a hidden type (no user-visible surface yet, AGENTS.md:172-179): `chore(writing): store prose proposals and accept them per hunk`, no `User-visible:` line. `feat` is reserved for Task 3, where the surface ships. Trailer required.

### Task 3: Editor surface — selection entry, proposals panel, E2E leg

**Files:**
- Modify: `app/capabilities/writing/web/SceneEditor.tsx` — Rewrite entry in the selection bar (`selectionStands` `SceneEditor.tsx:553-588` incl. its `sinkProposal === null` gate, floating-bar pattern `:1109-1181`, `preventDefault` `:1137/:1161`), instruction prompt face per Task 1 geometry.
- Create/modify: proposals panel component in `app/capabilities/writing/web/` (placement per Task 1; dock extension via `dockRoutes` pattern `routes.tsx:104` if the draft puts it in the dock).
- Modify: `app/capabilities/writing/web/WorkspacePage.tsx` — flush-first gates before create/accept (precedent `WorkspacePage.tsx:414`), pending-proposal loading per scene, stamp adoption + `documentEpoch` remount on accept response; hooks in `writing/web/writingQuery.ts` (where writing mutations live since the query split; shell `web/lib/query.ts` is now a façade over `queryCore.ts` and domain modules), builder names the exact module in the report.
- Modify: `app/capabilities/writing/web/i18n/{en,de,fr}.json` — all new keys (`writing.workspace.proposals.*` or the namespace the builder verifies against existing keys), sorted, plural categories complete.
- Tests: panel/editor unit tests beside the components (precedent `SceneEditor.test.tsx`); E2E leg `app/capabilities/writing/e2e/test_proposal_e2e.py` (new) with `writing/e2e/helpers.py` reuse.

**Interfaces:**
- Consumes: Task 1 geometry verbatim (layout terms), Task 2 endpoint shapes exactly as shipped, autosave flush contract (`useAutosave.ts` `flush()` outcome before any mutation).
- Produces: the user-reachable path — select → instruct → proposal → per-hunk accept/discard → reload shows accepted text only; stale proposal refuses with an honest face; continuation untouched.

- [ ] **Step 1:** Panel + entry + prompt per approved geometry; i18n in all three catalogs.
- [ ] **Step 2:** Wire hooks; flush-first before create and accept; accept response adopts stamp via existing remount path. Unit tests for entry visibility, panel states (pending/stale/decided/empty), stamp adoption.
- [ ] **Step 3:** E2E leg: rewrite a selected passage under the fake provider, accept two hunks, reload, assert both accepted replacements present; edit the scene, try to accept the still-pending third hunk, assert refusal (stale) and unchanged body, then discard it. Run `just test-e2e-file` on the new leg plus `test_editor_e2e.py`, `test_continuation_e2e.py`, `test_workspace_e2e.py`; read the output.
- [ ] **Step 4:** `just check` + `just verify` (affected writing suites); read the output. Reviewer pass; fix at the cause.
- [ ] **Step 5:** Commit surface + leg together (one seam, one commit): `feat(writing): rewrite a selection as a proposal, accepted per hunk` + real `User-visible:` line + trailer.

### Task 4: Whole-branch review and closeout

**Files:**
- Modify: `docs/features/INDEX.md` — WRITE-004 row (`idea` → `live`, phase stays 2) only when Task 3's leg is green; Draft variants row (`:214`) stays `later` until its own condition beyond this contract is met — this wave changes its precondition text only if the owner asks.
- Modify: `docs/superpowers/follow-ups.md` only if an epic row exists for this wave (builder checks; no new list).

**Interfaces:**
- Consumes: Tasks 1–3 as landed. Produces: the whole-branch verdict and the inventory truth `just test-docs` checks (`test_feature_inventory.py`, `test_doc_paths.py`).

- [ ] **Step 1:** Whole-branch review (independent reviewer, read-only): contract fidelity (per-hunk explicitness, no stamp-less path, capability boundary), E2E leg honesty (real UI/backend/DB, fake only at the provider boundary).
- [ ] **Step 2:** `just test-docs`, `just check-generated`, `just verify` affected, then `just verify all`; read every output. A red gate is fixed at its cause — never skipped or re-rolled (CONSTRAINTS.md, Flakes).
- [ ] **Step 3:** INDEX status update in the same commit as the closeout if Task 3 changed the inventory truth; `feat`/`docs` typing follows AGENTS.md (user-readable docs are `docs`, dev docs `chore(docs)`), `User-visible:` where required, trailer on agent commits.
- [ ] **Step 4:** Push after every green task group (AGENTS.md: keep the PR updated); no PR from this plan — integration follows the owner's branch process.

## Sequencing and gates

Order is forced: Task 1's owner checkpoint gates Task 3's geometry; Task 2's endpoint shapes gate Task 3's wiring; the E2E leg lands inside Task 3, never as cleanup. Task 2 may start before Task 1 finishes only if D1–D5 are already decided (geometry does not change the contract). Gates per task: read `just check` output, run the touched test files, and for Task 3 the writing E2E set; closeout adds `just verify all`. Estimated size and risks: spec §12 and §9 (R1 bottom-up apply, R2 canonical generation, R3 flush race, R5 migration parity).