# Documentation consolidation and closing the two holes — design

Status: approved by the owner, 2026-12-10 (path B from the audit; all six
capabilities at once, help renderer included, maintenance duty documented).
Date of audit: 2026-12-10.

## Intent and why

The audit found a documentation set that is healthy at its core — hubs exist
(`docs/README.md`), the user path exists (`README.md` → `docs/user/install.md`
→ `guide.md` → `troubleshooting.md` → `glossary.md`), all cited `just`
commands exist, and the doc-link gate is green where it covers — but with
three problems:

1. Rules live in several files at once and drift (e.g.
   `docs/dev/QUICKSTART.md:10` still says "the five standing rules"; there are
   nine). Hand-kept numbers rot silently (`docs/README.md:59` claims 78
   screens; there are ~89).
2. The link gate (`scripts/tests/test_doc_paths.py:12-30`) covers only part of
   the living tree; 13 dead links sit outside it (12 root-relative links in
   `docs/superpowers/plans/`, 1 mis-computed relative path in
   `docs/design/stitch/gaps/2026-12-07-connection-setup.md`).
   Correction (2026-12-10, Seam-1 Task 3 review): of the 12 plan occurrences
   only 1 is gate-live dead; the other 11 are fence/inline-code quotes the
   gate masks and that are correct relative to their destination files. Raw
   count 13, gate-live 2 (1 plan + 1 gap).
3. Two real holes: in-app help has a complete generator and gate but zero
   content and zero renderer (`web/lib/generated/help.ts` has no consumer;
   `docs/user/help-coverage.md:8-15` lists all six UI capabilities as without
   help), and the user prose docs exist only in English although the spec
   (§3:150, §14:575) promises en/de/fr.

## Goals

- Every rule has exactly one owning file; all other mentions are one-line
  pointers.
- The doc-link gate covers every living tree; the archive stays explicitly
  excluded.
- No hand-kept counts in hub pages.
- Two missing user pages exist: reverse-proxy/TLS operations and
  import/export along the reachable surface.
- In-app help is visible in the product: contract-2.10 topics (en mandatory)
  for all six UI capabilities plus the Help Centre renderer.
- The four existing user pages plus the two new ones exist in de and fr.
- New features ship their help topics: this duty is written into the
  capability shape and enforced by the existing generator gate.

## Non-goals and anti-goals

- No docs site, no prose-docs generator, no locale framework beyond mirror
  folders (the 2026-11-30 docs package named these non-goals; only the
  translations themselves are added now).
- No index over `docs/superpowers/plans/` — "read one only when a comment
  points at it" (`docs/README.md:54-56`) stays.
- No changes under `docs/archive/`; its dead links are declared history.
- No manuscript-import UI (SETUP-003 is a separate feature) and no onboarding
  tour (designed, phase 3, separate feature).
- Anti-goal: a bigger documentation surface. This change removes duplication
  and adds only the named missing pieces.

## Constraints

- The v2 architecture spec (`docs/superpowers/specs/2026-10-21-...`) is the
  single authority for structure; `docs/_shared/CONSTRAINTS.md` owns the
  nine standing rules. `AGENTS.md` states rules by pointer, not by copy.
- Stitch is the sole design authority for the Help Centre surface; the draft
  `docs/design/stitch/screens/shell/help-center.webp` is the starting point.
- No new gate type (spec §8 governance budget): the maintenance duty hardens
  the existing `check-generated` path, it does not add a gate.
- Help prose follows Contract 2.10, not rule 5 in full: en mandatory,
  de/fr optional with fallback flag and coverage report
  (`docs/superpowers/specs/2026-11-12-capability-help-content-design.md:140-143`).
  This deviation is deliberate and already argued in that spec.

## Approaches considered

- **A — Surgical cleanup only.** Dedupe, gate extension, link/number fixes,
  two new pages. Small and reviewable, but leaves the invisible-help and
  translation holes open.
- **B — Cleanup plus closing both holes (chosen).** A, plus in-app help
  content and renderer for all six capabilities, plus de/fr user docs.
  Owner decisions inside B: all six capabilities at once (no pilot);
  renderer included in this wave — content without a renderer would be
  invisible; the maintenance duty is documented and gate-hardened.
- **C — Radical restructure.** Re-cut `docs/`, generate indexes including
  plans, gate everything. Contradicts the deliberate plans rule, breaks
  deep links from old comments, largest churn for the least gain. Rejected.

## Seam 1 — Consolidation (docs + link-gate test)

Ownership after dedupe; every other file keeps a one-line pointer:

| Topic | Owner | Loses its copy |
|---|---|---|
| The nine rules, i18n rules, maintainer-tool rule | `docs/_shared/CONSTRAINTS.md` | TESTING.md, REVIEW.md, CONTRIBUTING.md (i18n practice stays in CONTRIBUTING) |
| Dispatch, lanes, issues, issue taxonomy (area:/kind:) | `AGENTS.md` | `docs/superpowers/follow-ups.md`, `REVIEW.md` |
| Review protocol and Lane-B procedure | `REVIEW.md` | `AGENTS.md` |
| Setup and day-to-day commands | `docs/dev/QUICKSTART.md` pointers into owners | README/CONTRIBUTING keep only their owned parts |

Gate: extend `scripts/tests/test_doc_paths.py` EXPLICIT/GLOBS to
`docs/README.md`, `docs/dev/`, `docs/design/`, `docs/superpowers/plans/`,
`docs/superpowers/reports/`; `docs/archive/` stays out. Fix the 13 dead
links (12 plans links written repo-root-relative instead of file-relative,
1 wrong `../../` in the stitch gap ledger). Remove hand numbers: "five" →
nine in QUICKSTART, the screen count in `docs/README.md:59` goes (or is
generated — builder settles which, hand-kept is out). Correct
`docs/features/INDEX.md:160`: export is reachable via the shelf quick menu
(`ShelfQuickMenu.tsx`, ZIP mode); only import is `backend`.

## Seam 2 — Two user pages (docs)

- Reverse-proxy/TLS operations page in `docs/user/`: the recommendation in
  `SECURITY.md:33-36` and `install.md:130-135,269-271` becomes a worked
  setup (TLS-terminating, authenticating proxy, `NARRE_ALLOWED_ORIGINS`).
- Import/export page in `docs/user/`, scoped to reality: ZIP export via the
  shelf quick menu as the user path; archive import/export
  (`POST /api/writing/novels/import`, `.../export`, `app/kernel/interchange/`)
  described as the operator/API path it is today. No import UI is promised.

## Seam 3 — In-app help (Lane A, new surface)

Contract 2.10 facts the builder plans from:

- Topics live at `app/capabilities/<name>/web/help/<locale>/<topic-slug>.md`
  with YAML frontmatter; required `topic` (= filename), `title`, `surfaces`;
  optional `order`; canonical ID `<capability>.<slug>`
  (spec 2026-11-12, lines 58-109).
- `scripts/generate_capabilities.py` `scan_help()` (lines 1025-1153) already
  validates locale folders against `i18n/registry/locales.json`, requires
  `en/<slug>.md` per topic, restricts frontmatter fields, and emits
  `web/lib/generated/help.ts` (`helpFor(surface, locale?)` with en fallback
  and `fallback: true`) plus `docs/user/help-coverage.md`.
- Today `help.ts` has no consumer: no component, route, or i18n keys. The
  renderer is new UI work under Stitch authority, starting from
  `docs/design/stitch/screens/shell/help-center.webp`; entry point, panel
  behaviour and markdown rendering follow that design (builder settles the
  markdown approach from what the frontend already uses).
- Content: en topics for all six UI capabilities (knowledge, planning,
  prompts, settings, setup, writing), mapped to their surfaces via the
  `surfaces` field. de/fr topics optional per contract; coverage report
  shows the state.
- Proof: generated files fresh under `just check-generated`, the hardened
  duty below, and a new E2E leg that reaches help in the running app.

### Maintenance duty (owner requirement)

- `docs/_shared/CONSTRAINTS.md` capability shape gains: a capability ships
  its help topics (at least en) together with its surfaces.
- The generator hardens: a UI capability without en help topics fails the
  `check-generated` path instead of only appearing in the coverage report.
  Existing machinery, no new gate type.
- `docs/user/help-coverage.md` remains the visible register.

## Seam 4 — de/fr user docs (docs)

Mirror folders `docs/user/de/` and `docs/user/fr/` containing de/fr versions
of guide, install, troubleshooting, glossary and the two Seam-2 pages.
English stays canonical; translations are made against the frozen EN texts
after Seams 1-2. The extended link gate covers all locales. No generator,
no docs site. The generated trilingual `docs/user/INDEX.md` mechanism stays
as it is.

## Order and verification

Seams land in order 1 → 2 → 3 → 4; each stabilises the next (stable rules
and gate, then content, then translation of frozen text). Per seam:
`just test-docs` for 1/2/4 (extended coverage must be green, including the
13 fixed links), `just check` plus `just check-generated` and the new E2E
leg for 3. Lane routing per seam is settled in the plan (Seam 3 is Lane A
by definition; Seams 1/2/4 by the size/surface limits in `AGENTS.md`).

## Evidence base (audit, 2026-12-10)

Inventory: root docs (README 277 lines, AGENTS 209, CONTRIBUTING 322,
TESTING 166, REVIEW 115, ROADMAP 244, SECURITY 84); `docs/` 598 files /
323 md; `docs/user/` 6 md; `docs/dev/` QUICKSTART only; specs 69, plans 95;
archive 106 md. Duplication pairs with line refs and the dead-link method
(745 links scanned outside the gate, 112 dead of which 99 in the declared
archive and 13 living) are recorded in the builder brief for the plan.

## Owner decisions after builder check (2026-12-10)

Answers to the builder-check questions, all picked by the owner:

1. **Renderer home:** the Help Centre renderer and its E2E leg get their own
   shell-level home (new structure precedent under spec §3); help topics stay
   per capability. Not folded into a capability folder, shell does not become
   a capability.
2. **Translation authorship:** agents write the de/fr prose; the owner reviews
   in the normal PR flow. Register follows the catalogs (du-forms in de);
   terminology follows the catalogs.
3. **Gate fallout:** if extending the gate surfaces tree-check violations in
   dated plans/reports beyond the measured dead links, dated records are
   exempted from the directory-tree check only. Link checking stays mandatory
   for plans/reports, and the 13 dead links are fixed regardless. Dated
   records are not edited to satisfy the tree check.

## Open for the builder

- Renderer specifics against the Stitch draft (entry affordance, list/detail
  behaviour, markdown rendering choice) and the per-capability topic
  inventory from each capability's surfaces.
- Whether de/fr help topics ship in this wave or follow via the coverage
  report (contract allows either; en is mandatory).
- Screen-count handling in `docs/README.md` (drop vs generate) and the
  filenames/nav treatment of the two new user pages.
- Lane routing and commit seams for Seams 1, 2 and 4 under the `AGENTS.md`
  limits.
