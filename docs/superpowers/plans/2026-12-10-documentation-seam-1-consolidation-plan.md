# Seam 1: Documentation Consolidation and Link Gate — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every duplicated rule has one owning file (all other mentions are one-line pointers), no hand-kept numbers remain in hub pages, the 13 dead links are fixed, and the doc-link gate covers every living tree with dated records exempted from the tree check only.

**Architecture:** Text moves only: normative blocks are deleted at copy sites and replaced by a pointer to the owner. The gate change is confined to `scripts/tests/test_doc_paths.py`: wider EXPLICIT/GLOBS coverage plus a second exemption dict, modelled on the existing `PLANNED` dict, applied inside `_tree_problems` for dated plans/reports.

**Tech Stack:** Markdown, Python/pytest (`scripts/tests/test_doc_paths.py`), just recipes (`test-docs`, `check`).

**Spec:** `docs/superpowers/specs/2026-12-10-documentation-design.md` (Seam 1; owner decisions: dated records exempt from tree check only, links stay mandatory).

## Global Constraints

- `docs/_shared/CONSTRAINTS.md` owns the nine rules, the i18n rules and the maintainer-tool rule; `AGENTS.md` owns dispatch, lanes, issues and the issue taxonomy; `REVIEW.md` owns the review protocol and the Lane-B procedure; CONTRIBUTING keeps practice (how-to), not rules.
- `docs/archive/` stays outside the gate; do not edit it.
- No new gate type and no new just recipe: the extended coverage runs inside the existing `test-docs` recipe (justfile:131-132).
- Routing note: as one change this seam touches more than the Lane-B file limit (15 hand-edited files). Execution either splits at the Task 2/3 boundary into two Lane-B changes or runs as Lane A under the design doc. The executing coordinator decides before the first dispatch; the tasks below are ordered so both splits work.

## Review Focus

- A dedupe pointer targets a heading that does not exist (anchor rot while deleting nearby headings) — the extended link test must catch it.
- The tree exemption accidentally also exempts links: links in plans/reports must still fail when dead.
- Extending coverage to `docs/design/` pulls Stitch tree blocks into the tree check; a red there is a content fix in living docs, not an exemption case.
- A deleted copy carried normative detail the owner never had (e.g. follow-ups gh-list lines) — owners are checked as supersets before deletion.
- `just test-docs` also runs screenshot-asset and feature-inventory tests (justfile:132); a docs change must not break them.

---

### Task 1: Dedupe rules to single owners

**Files:**
- Modify: `AGENTS.md:34-78,111-166` (keep: dispatch, lanes framing, issues, taxonomy owner text; remove the Lane-B procedure copy at 147-160, replace with pointer to REVIEW.md)
- Modify: `REVIEW.md:9-29,41-52,71-72,93-115` (becomes sole owner of review protocol + Lane-B procedure; remove taxonomy copy at 47-52 and maintainer-tool copies at 41-44, 71-72, replace with pointers)
- Modify: `docs/superpowers/follow-ups.md:5-14,51-53` (taxonomy lists become pointer to AGENTS.md; keep only lists of open items)
- Modify: `docs/_shared/CONSTRAINTS.md:11-32` (verify owner texts for maintainer-tool rule and rule 5 are complete supersets; add nothing unless a copy holds detail the owner lacks)
- Modify: `TESTING.md:50-56,86-87,114-115,156-158` (maintainer-tool copies become pointers to CONSTRAINTS rule 2)
- Modify: `CONTRIBUTING.md:94-140` (i18n narrative practice stays; normative rule statements become pointers to CONSTRAINTS rule 5)
- Modify: `README.md:151-197`, `CONTRIBUTING.md:8-36`, `docs/dev/QUICKSTART.md:16-36` (quickstart/requirements triples collapse to QUICKSTART as the pointer hub; README keeps product intro and links, CONTRIBUTING keeps branch/commit/PR process)

**Interfaces:**
- Consumes: owner texts in CONSTRAINTS.md (rules 2 and 5), AGENTS.md taxonomy (34-78), REVIEW.md Lane-B procedure (93-115).
- Produces: pointer lines of the form "Owner: <file>#<anchor>" that Tasks 3-4's gate tests will resolve.

- [ ] **Step 1: Verify each owner text is a superset of its copies**

Compare line ranges above against the owner; note any sentence that exists only in a copy. Expected: list of additions the owner needs before deletion.

- [ ] **Step 2: Rewrite copy sites to pointers**

Apply the deletions/replacements per file. Keep every heading that other files link to (anchors are load-bearing: AGENTS.md#issues, AGENTS.md#frontend--ui, CONTRIBUTING anchors used from QUICKSTART:40-51).

- [ ] **Step 3: Run the doc tests**

Run: `just test-docs`
Expected: PASS (the not-yet-extended gate still covers AGENTS.md, CONTRIBUTING.md, TESTING.md, REVIEW.md, follow-ups.md explicitly).

- [ ] **Step 4: Commit**

```bash
git add AGENTS.md REVIEW.md CONTRIBUTING.md TESTING.md README.md docs/dev/QUICKSTART.md docs/superpowers/follow-ups.md docs/_shared/CONSTRAINTS.md
git commit -m "chore(docs): one owner per rule, copies become pointers"
```

### Task 2: Remove stale hand-numbers and the stale export state

**Files:**
- Modify: `docs/dev/QUICKSTART.md:10-11` ("the five standing rules" — corrected by Task 1's rewrite or fixed here)
- Modify: `docs/README.md:59` (drop the hand-counted "78 screens"; no replacement number)
- Modify: `docs/features/INDEX.md:159-160` (export state `backend` → reachable via shelf quick menu; import stays `backend`)

**Interfaces:**
- Consumes: Task 1's rewritten QUICKSTART.
- Produces: `docs/features/INDEX.md` export line states the shelf-menu ZIP path (`ShelfQuickMenu.tsx`).

- [ ] **Step 1: Apply the three corrections**

QUICKSTART wording follows CONSTRAINTS ("nine standing rules" or a pointer without a number — pointer preferred). `docs/README.md:59` loses the count. INDEX export line: state that ZIP export is offered in the shelf quick menu; keep import as `backend`.

- [ ] **Step 2: Run the doc tests**

Run: `just test-docs`
Expected: PASS (INDEX.md is covered by the `docs/features/*.md` glob).

- [ ] **Step 3: Commit**

```bash
git add docs/dev/QUICKSTART.md docs/README.md docs/features/INDEX.md
git commit -m "chore(docs): drop hand-kept counts, correct export state"
```

### Task 3: Fix the 13 dead links

**Files:**
- Modify: the 12 files under `docs/superpowers/plans/` returned by `grep -rln "](docs/" docs/superpowers/plans/` (root-relative links rewritten file-relative, e.g. `2026-11-28-capability-aware-gates.md:11`)
- Modify: `docs/design/stitch/gaps/2026-12-07-connection-setup.md:4` (`../../superpowers/...` → `../../../superpowers/...`)

**Interfaces:**
- Consumes: Task 4's extended coverage (this task lands first so the gate goes green when extended).
- Produces: zero root-relative `](docs/` links in plans; gap-ledger link resolves.

- [ ] **Step 1: List every root-relative plan link**

Run: `grep -rn "](docs/" docs/superpowers/plans/`
Expected: the 12 hits from the audit; record file:line for each.

- [ ] **Step 2: Rewrite each link file-relative**

Link resolution is file-relative (`(ROOT / doc.parent / target)` in `_link_problems`, test_doc_paths.py:141): `docs/superpowers/specs/X.md` from `docs/superpowers/plans/P.md` becomes `../specs/X.md`. Fix the gap-ledger path depth.

- [ ] **Step 3: Verify no root-relative links remain**

Run: `grep -rn "](docs/" docs/superpowers/plans/ docs/design/stitch/gaps/`
Expected: no hits.

- [ ] **Step 4: Commit**

```bash
git add docs/superpowers/plans docs/design/stitch/gaps/2026-12-07-connection-setup.md
git commit -m "chore(docs): make plan and gap-ledger links file-relative"
```

### Task 4: Extend the gate; exempt dated records from the tree check only

**Files:**
- Modify: `scripts/tests/test_doc_paths.py` (EXPLICIT at 12-23, GLOBS at 24-30, `PLANNED` pattern at 30-33, `_tree_problems` at 176-181)
- Test: `scripts/tests/test_doc_paths.py` (regression tests at 201-247 are the pattern)

**Interfaces:**
- Consumes: Tasks 1-3 (pointers, numbers, links already green under wider coverage).
- Produces: `DOCUMENTS` includes docs/README.md, docs/dev/*.md, docs/design/**/*.md, docs/superpowers/plans/**/*.md, docs/superpowers/reports/**/*.md; a `DATED_RECORDS` exemption (doc-path based) consulted only in `_tree_problems`; link test unchanged.

- [ ] **Step 1: Write the failing regression test**

Add a regression test beside `test_documented_directory_trees_exist` (195-198) asserting a tree entry inside a fixture plan under `docs/superpowers/plans/` is NOT reported, while the same fixture under `docs/dev/` IS reported. Model the fixture style on `test_regression_missing_tree_directory_is_reported` (216).

Run: `just test-file scripts/tests/test_doc_paths.py`
Expected: FAIL (no exemption exists yet).

- [ ] **Step 2: Extend coverage**

Add `docs/README.md` to EXPLICIT; add globs `docs/dev/*.md`, `docs/design/**/*.md`, `docs/superpowers/plans/**/*.md`, `docs/superpowers/reports/**/*.md`. `docs/archive/` stays out.

- [ ] **Step 3: Add the dated-records exemption to the tree check**

Add a `DATED_RECORDS` container next to `PLANNED` (30-33) naming the dated trees (`docs/superpowers/plans`, `docs/superpowers/reports`); in `_tree_problems` (176-181) skip tree problems only when the doc is under those trees. The link test `test_relative_targets_resolve` (189-192) is untouched.

- [ ] **Step 4: Run the doc tests**

Run: `just test-docs`
Expected: PASS, including the new regression test and all previously covered files. If `docs/design/` tree blocks turn red: fix the living doc's tree, do not widen the exemption (design Review Focus).

- [ ] **Step 5: Run the fast gate**

Run: `just check`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add scripts/tests/test_doc_paths.py
git commit -m "test(docs): gate covers all living trees, dated records exempt from tree check"
```
