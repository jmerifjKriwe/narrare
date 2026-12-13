# UI/UX Consistency Audit — Design

**Date:** 2026-12-13
**Status:** gate artefact before any remediation code. Owner decisions D1–D15 in this doc are STOP-gated in the plan; none is decided here.
**Base:** `8881b88ec3629fc5768c67eeb12d6e020b1434ce` (narrare/main, 2026-12-13), branch `feat/ui-ux-audit-and-remediation-scope`
**Size:** project (full design doc, not a short note). **Lane:** the project as a whole follows Weg 1 below; each remediation task is lane-classified in Phase 2 against the AGENTS Lane A / Lane B criteria before it starts.

## Intent and why

Narrare's UI has grown capability by capability. The code inventory of 2026-12-13 (HEAD `8881b88`, Appendix A) shows a product whose token layer is largely sound and gated, but whose surface patterns — page titles and headers, sub-navigation, buttons, inputs, dialogs, menus, empty/loading/error states, focus and touch geometry — are re-implemented per page and per capability, and whose design reference `docs/design/system/DESIGN.md` does not specify most of those patterns at all (rows 1.2, 3.1–3.17, 4.2–4.11, 5.6–5.13). A user moving between the shelf, the workspace, knowledge, planning, settings and setup meets a slightly different product each time, and a contributor has no norm to copy except the nearest page.

Weg 1 (owner-approved) fixes the cause in the only order that holds: first prove the current state in the running browser as well as in code, then fix one remediation scope (Sanierungskatalog, Phase 2), then lay the norm, the shared primitives and the gates that keep the scope from regrowing (Phase 3, prevention). This doc is the gate artefact before any remediation code: it records the provisional current state, the method, the provisional seams, and the fifteen owner decisions (D1–D15) that no remediation task may pre-empt.

## Goals

- A browser-plus-code audit of every reachable Narrare surface (routes, docks and panes, dialogs and menus in open state, empty/loading/error states) at the DESIGN.md breakpoints and in light and dark theme, with findings tied to rendered evidence and to `file:line` (Phase 1).
- One fixed remediation catalog (Sanierungskatalog) after Phase 1: every confirmed finding assigned to exactly one seam, lane-classified, ordered by dependency, with file/line estimates and issue candidates for anything deliberately deferred (Phase 2).
- Prevention that outlives the catalog: the missing patterns written into `docs/design/system/DESIGN.md` as norm, the token foundations the norm needs, the shared primitives in `web/ui/` that pages copy instead of re-spelling, and gates placed where their cost is proportionate (`just check` fast gate vs `just verify` / E2E) (Phase 3).
- No inventory row dropped: every row of the 2026-12-13 code inventory (1.1–7.8, N1–N8) and every uncertainty (U1–U8) is accounted for in Appendix A with a seam, a plan task, an owner decision, or an explicit non-goal.

## Non-goals and anti-goals

- No remediation code under this doc alone: Phase 1 and the Phase 2 owner gate come first. This doc and its plan are the only deliverables of the current task.
- No redesign and no new user-visible surface from the audit itself. Restyling or replacing what exists is remediation; a screen, dialog or element the user could not reach before is a new surface and makes its task Lane A (AGENTS Frontend & UI).
- No Stitch pixel comparison as the yardstick (see D13): Stitch is the sole design authority for design intent, but its screens are a superseded archive; the rendered UI is audited against `DESIGN.md` and `web/globals.css`.
- No visual-regression tooling without a concrete need argued at the Phase 2 gate (owner decision recorded in AGENTS.md; see D12).
- Anti-goal: a findings list that is fixed ad hoc, page by page, with no catalog — the known-findings path (Weg 2) — because it leaves the uninventoried surface and the regrowth cause untouched.
- Anti-goal: prevention machinery first (Weg 3) — new primitives and gates built against an unproven current state would freeze the wrong patterns.

## Constraints

- **Standing rules.** `docs/_shared/CONSTRAINTS.md` is normative: one capability is one folder and never imports another capability (rule 1, shared UI via the shell); a capability is done only with a green E2E through the real UI, backend and database, and developer-only tooling owes unit/integration tests instead (rule 2); English in code, tests, developer documentation and issues, user-visible text only through i18n catalogs (rule 5). A change violating a rule is a review finding, not a style question.
- **Lanes.** Lane A (capability change: new capability, route, endpoint, schema or user-visible surface) runs the full protocol with design doc, plan, per-task implementer and reviewer, whole-branch review and a new E2E leg. Lane B (bounded correction inside one capability folder, no surface change) holds only within at most 15 hand-edited files and 400 changed lines, no new route, endpoint, schema or surface; in doubt, Lane A. The capability's existing E2E leg must run green for every remediation task; if it does not cover the change, the task is Lane A. Lane B review loop: `REVIEW.md` Lane B section.
- **Design authority chain.** Stitch is the sole design authority (AGENTS.md, owner decision 2026-11-29). `docs/design/system/DESIGN.md` is the canonical, tool-neutral design reference; `web/globals.css` is the implementation truth for tokens, gated by `web/lib/tokens.test.ts`; `docs/design/system/tokens.css` is generated from it (`just design-tokens`, checked by `just check`). Where prose and code disagree today (rows 1.3–1.7), D15 decides per item whether prose or code moves.
- **Governance budget (spec §8).** No new standing gate, registry, hook or mandatory document without a recorded NEEDS-APPROVAL case naming the failure it prevents, the per-change effort, and the cheaper alternative. Phase 3 gate placements (D12) must argue proportionality.
- **UI review stack.** Code-level UI review uses the Web Interface Guidelines; behaviour proof uses Playwright plus axe (`app/kernel/testing/a11y.py`, WCAG 2A/AA/21A/21AA tags, row 7.5). These methods add no gate to `just check` by themselves.
- **Process.** Nothing is committed before review is green; conventional commits with the `Assisted-by:` trailer via `git commit --trailer`; hidden types for work no user can observe; `--no-verify` and force push are forbidden. Deferred work remaining after remediation is filed as exactly one `bug` (with `severity:`) or `enhancement` issue under the `secure-issue-work` skill — there is no follow-up label (D14).
- **Evidence discipline.** Code-inventory findings in this doc are provisional until Phase 1 confirms them in the browser (see Current state). Uncertainties U1–U8 are plan tasks or explicit non-goals, never silent.

## Approaches considered

| Weg | Shape | Tradeoff | Verdict |
| --- | --- | --- | --- |
| 1 — Audit, then catalog, then prevention (chosen, owner-approved) | Phase 1 browser+code audit, Phase 2 fixed Sanierungskatalog with lane classification and owner gate, Phase 3 norm + foundations + primitives + gates, then seam-by-seam remediation | Slowest to first visible fix; needs a real Phase 1. In return the scope is complete before money is spent, every finding has one owner seam, and prevention is designed against proven findings | **Chosen** |
| 2 — Fix the known findings directly | Remediate Appendix A rows as they stand, page by page | Fastest visible progress. But the inventory is code-only (U2): rendered overflow, focus order and live axe are unverified; uninventoried states (dialogs open, error states) stay unproven; and without the norm and primitives the same drift regrows | Rejected: speed bought with an incomplete scope and no prevention |
| 3 — Prevention first, then migrate | Write the DESIGN.md norm, build `web/ui/` primitives and gates, then migrate capabilities onto them | The end state is clean and migration is mechanical | Rejected for now: primitives and gates designed before the browser audit would encode guesses (touch minimum, h1 pattern, dialog pattern are all open, D2–D7); Weg 1 still lands prevention first inside Phase 3, before the capability seams migrate |

Why Weg 1: it is the only order in which the remediation scope can be *fixed* (Phase 2 gate) before implementation spend, and in which prevention (Phase 3) is sized by evidence instead of taste. Its cost — one audit phase with no product-code change — is the price of not re-auditing mid-remediation.

## Current state on BASE 8881b88 (provisional until Phase 1)

The 2026-12-13 code inventory is the evidence base; Appendix A accounts for every row. Headline reading, by theme:

- **Design reference and tokens (rows 1.1–1.7, 2.1–2.12).** `DESIGN.md` (271 lines) specifies colours, typography, frontmatter spacing, radii, layout, elevation, buttons and focus, but not breadcrumb/topbar title, page header, h1 hierarchy, sub-nav, skip link, touch minimum, empty/loading/error/toast/dialog patterns, aria/keyboard beyond focus, reduced-motion or forced-colors (1.2). Token code is gated (`tokens.test.ts`, 28 text pairs, 13 graphics pairs, dimmed-cover gate); prose/code drift remains at radii (1.3), rail width (1.4), `--card` (1.5), button ladder (1.6, now 28/32/36/40) and hero size (1.7). There are no spacing tokens in code (2.2), no Tailwind palette classes (2.8), and arbitrary micro-type is widespread: `text-[11px]` ×150, `text-[10px]` ×114 (2.10).
- **Chrome, titles and headers (3.1–3.17).** No Breadcrumb component (3.1); the TopBar computes four page faces (3.2) while `usePageTitleValue()` has zero production consumers despite `pageTitle.ts` claiming the TopBar reads through it (3.3, N6); the workspace ribbon is a second breadcrumb (3.4). h1 presence and style vary per page (3.5–3.13, N1, N7): shelf and statistics `text-3xl`, sources `text-2xl/lg:text-3xl`, settings-family `text-hero`, lore graph, dossiers, timeline, storyboard and causality have no h1, setup steps carry their own h1s beside `WizardHeader`. Subbar/SettingsHub headers are re-implemented per page (3.14–3.16), and primary-action geometry varies (3.17).
- **Shared UI (4.1–4.11).** `web/ui/` holds exactly six non-test files; there is no shared Button, Input, generic Select, Dialog, Menu, Spinner, Empty or Error (4.2). Focus is now uniform through the shared `FOCUS` export (53 occurrences, 48 importers; 4.3, 5.1) — a dedup count for local remnants is *not* cited here and is a Phase 1 recount. `SERIF` is re-spelled in 40 files (4.4). Dialogs, menus, inputs and empty/loading/error states are hand-rolled per capability (4.6–4.10); toast has only three consumers and success/warning tones, though the provider is now mounted globally (4.11, N3).
- **Accessibility (5.1–5.14).** The focus ring and the modal-key trap are shared and sound (5.1, 5.3); menu keyboard walks are copied (5.4); landmarks are inconsistent (multiple `<header>` per page possible, 5.6; two `<main id=main>` source sites, boot vs settled, 5.14/N2); there is no touch-target rule (5.8), no `prefers-reduced-motion` anywhere (5.12) and no skip link (5.13); muted-on-soft contrast sits below AA under a documented gate exclusion (5.7, = 2.4); form wiring (`aria-invalid`, `aria-describedby`) is present but inconsistent (5.10, 5.11, U8).
- **Capabilities and routes (6.1–6.8).** All six capabilities share one `routes.tsx` contract (lazy page, setup gate redirect, `as const` routes, 6.8). Writing mounts home/novel/statistics and builds the narratrix (chat) dock (6.1); chat has no `web/` folder of its own (6.7). Knowledge, planning, settings, prompts and setup routes hold as inventoried (6.2–6.6).
- **Gates (7.1–7.8).** `just check` is lint + typecheck + brand + design-tokens; `test-frontend` is separate; `just verify` composes check, tests, frontend, build and affected E2E (7.1, 7.2). axe exists per face with no route-matrix references (7.5); there is no visual regression (7.6); the screenshots workflow regenerates README images with no baseline diff (7.7). Gate pass/fail on HEAD beyond `just test-docs` is unknown (7.8, U1).
- **New since the previous inventory:** shadow vocabulary widened (2.12, N4), token gate surface grew (2.3, N5), workspace h1s now exist (3.6), `ToastProvider` mounted globally (N3), five pre-existing shell files were missing from the old component inventory (N8). **GONE-FIXED: none** — no inventoried finding has been removed since 2026-12-12; two rows changed shape (1.6 button ladder gained the 32px rung; 4.3 focus string rewritten) without closing.
- **Commits since 2026-12-12** touching `web/`, capability web folders and `docs/design/`: 18, including the shell query-hub split, the settings router split, compile-time catalog keys, the screenshots/setup copy fix (`c41f311cd`) and release 0.10.0. No new UI component, dialog, button, input or layout file was added; six query-lib files and `catalogs.test.ts` were.

Everything in this section is **provisional**: it is a code inventory. Rendered behaviour — viewport overflow, focus order, live target sizes, live axe — is unverified until Phase 1 (U2), and several counts depend on unstated regexes (U3).

## Method

### Phase 1 — Browser and code audit (plan Task 1)

Execute the audit against the running app, route by route, and re-verify the code inventory where Phase 1 can settle it. Route matrix: every route from rows 6.1–6.8 including standalone `/setup` and its steps, the writing docks/panes (tree, inspector, narratrix/chat dock, ZenMode), and every dialog/menu in open state, plus empty, loading and error states. Viewports from DESIGN.md breakpoints (desktop ≥1280px, laptop 1024–1279px, tablet/mobile <1024px) and both themes. Method: fresh copy of the Web Interface Guidelines `command.md` fetched at execution time (record retrieval date and source; do not rely on a vendored older copy), Playwright driving, axe through `app/kernel/testing/a11y.py`. Phase 1 explicitly closes the uncertainties it can: h2 per route (U4), per-page `assert_accessible` inventory (U7), full-form `aria-describedby` audit (U8), CI workflows read line by line (U6), gate baseline beyond test-docs (U1), recounts with stated regexes (U3) and the `FOCUS` local/import split (4.3). Output is a committed audit report; the reviewer gates this task. One stack at a time on this machine: `just dev-setup` only if first-time setup is needed (it exits after Postgres + schema), then the single `just dev` API+web stack — or reuse a running one.

### Phase 2 — Sanierungskatalog (plan Task 2, STOP gate)

Finalize the remediation catalog from the Phase 1 report: confirmed findings only, each assigned to exactly one seam (below), each seam lane-classified (15-file / 400-line / new-surface tests; in doubt Lane A), ordered by dependency (foundations and primitives before capability migrations), with file/line estimates, severity, and issue candidates for deferred items (D14). Update this spec (appendix verdicts become confirmed; provisional seams are finalized or struck). **STOP GATE:** present the catalog and D1–D15 to the owner (Rücksprache). No remediation task starts before the owner decisions are recorded in this spec. Filing deferred items, if the owner directs it, is its own step under `secure-issue-work` — not part of writing this doc.

### Phase 3 — Prevention, then remediation seams (plan Tasks 3–10; Task 11 closes the branch)

In the chosen order: (a) the DESIGN.md norm additions for the decided patterns, the token foundations they need (spacing, type floor, shadow vocabulary, radii call-site rule), their `tokens.test.ts` gates, and the mechanical `FOCUS`/`SERIF` dedup, which needs no decision (D6) and makes Task 3 Lane A whenever it is included (D6, D7, D15); (b) the shared primitives in `web/ui/` within the decided scope (D6), each with a beside-file test; (c) per-capability seam migrations (shell chrome, writing, knowledge, planning, settings+prompts, setup) with the forms policy (D8: primitive in Task 4, applied in Tasks 6–10) and toast policy (D9: tone in Task 4, applied in Tasks 5–7) inside the seams that own those files; (d) gate placement per D12 — token-definition gates and the corpus call-site ratchet (upper-bound only during Tasks 3–10: fails only on new violations beyond the Task 1 baseline, cleaning a site never fails a seam; Task 11 empties the baseline and asserts zero apart from D11 exceptions) wired into `just check` by Task 3 under the recorded NEEDS-APPROVAL (fact: `tokens.test.ts` today runs only under `just test-frontend`, not `just check`), behaviour proof in `just verify` / capability E2E, axe route matrix promoted per route as argued in the catalog. Every seam task runs its capability E2E leg green, `just check`, and the affected frontend tests before its commit.

## Provisional seam list (finalized only at the Phase 2 gate)

| Seam | Content | Plan task |
| --- | --- | --- |
| Foundations | DESIGN.md norm additions; spacing/type/shadow/radii token foundations; token-definition gates + corpus call-site ratchet (upper-bound vs Task 1 baseline during Tasks 3–10; emptied at Task 11) wired into `just check` (D12); reduced-motion guard (D4); mechanical FOCUS/SERIF dedup — unconditional, no decision needed (D6), Task 3 is Lane A whenever the dedup is included | Task 3 |
| Shared primitives | `web/ui/` Button, Input, Select, Dialog, Menu, Spinner, Empty/Error, SubBar as decided (D6); no capability migration in this task | Task 4 |
| Shell chrome | Breadcrumb/title pattern, page-header/h1 pattern, landmark rule, skip link (new focusable element: Task 5 is Lane A for it, D5); consumes and verifies the Task 3 reduced-motion guard (D4) — no globals.css guard edit here | Task 5 |
| Writing workspace | Editor column, ribbon second level, ZenMode (N1), narratrix/chat dock, workspace states | Task 6 |
| Knowledge | Graph, dossiers, sources; subbar migration | Task 7 |
| Planning | Timeline, storyboard, causality; subbar migration | Task 8 |
| Settings + prompts | Settings AI rules, prompts page, hub pattern adoption | Task 9 |
| Setup | Standalone wizard chrome, step h1s vs WizardHeader, provisioning states | Task 10 |
| Forms / toast feedback policy (cross-cutting) | Form a11y standard (D8: applied in Tasks 6–10) and toast-vs-inline policy (D9: applied in Tasks 5–7); decided in Phase 2, primitive/tone support in Task 4 — not a standalone task, because the files it touches belong to the capability seams | Tasks 4–10 (support 4; D8 in 6–10, D9 in 5–7) |

## Owner decisions (STOP-gated — none decided by this doc)

Each entry: the point, options, a recommendation *for the owner to decide*, and the consequence. The plan's Task 2 STOP gate presents D1–D15 with the catalog and records the answers here before any remediation starts.

### D1 — Breadcrumb and TopBar page-title pattern
Point: no Breadcrumb component (3.1); TopBar computes four faces (3.2); `usePageTitleValue()` has zero consumers while `pageTitle.ts` claims otherwise (3.3); the workspace ribbon is a second breadcrumb (3.4, N6). Options: (a) consolidate the four faces onto `usePageTitleValue()` and fix the dead claim by consuming it; (b) remove the claim and the unused hook, keep computed faces; (c) build a dedicated Breadcrumb component for the shell, with the ribbon kept, nested or retired as the workspace second level. Recommendation: (a) plus a Breadcrumb component only if Phase 1 shows the ribbon and TopBar titles genuinely duplicating hierarchy information (c); otherwise (a) alone. Consequence: determines shell-chrome seam scope and whether the ribbon survives as designed second level or as a duplicate to remove.

### D2 — Page-header / h1 pattern
Point: h1 presence, visibility and size vary (3.5–3.13); ZenMode owns an h1 and two headers (N1); multiple `<header>` per page are possible (5.6); setup steps carry own h1s beside `WizardHeader` (N7). Options: visible h1 per page vs sr-only h1 with visible page-header styling vs hub-owned h1; a ZenMode exception; a landmark rule (at most one banner `<header>` per view); setup step h1s kept, demoted or owned by the wizard header. Recommendation: one visible-h1 pattern for hub+subbar pages, WizardHeader owns the setup h1 (steps demoted to step titles), ZenMode keeps its h1 as a documented exception, and exactly one banner header per view. Consequence: every capability seam touches its page headers; the landmark rule becomes a DESIGN.md norm and a Phase 1 checklist item.

### D3 — Touch-target minimum
Point: no minimum rule in DESIGN.md or gates (5.8); dense `h-6/h-8/h-9` controls are widespread (97 by the fresh regex, 161 including width variants; method in U3); the button ladder runs 28–40px (1.6). Options: minimum rung 24px (WCAG 2.5.8 AA target size), 32px or 40px; exceptions for dense rows (tree rows, icon clusters) with larger hit area via padding vs strict minimum. Recommendation: 24px as the floor for every interactive target with a documented dense-row exception that keeps the *hit area* at the minimum even when the glyph box is smaller; revisit 32px if Phase 1 rendered sizes show widespread sub-24px targets. Consequence: Task 3 writes the minimum and the dense-row exception into DESIGN.md and the token foundations; Task 4 primitives enforce it in default heights/hit areas with target-size tests; Tasks 5–10 migrations inherit it; any static enforcement is placed per D12 (Task 3 gate wiring).

### D4 — `prefers-reduced-motion` scope
Point: zero occurrences corpus-wide and in `globals.css` (5.12); motion exists in rail glide, drawers, streaming text and pulse loaders. Options: one global CSS guard in `globals.css` (media query neutralising animation/transition durations) vs per-component handling in each primitive. Recommendation: global guard plus primitive-level respect for behaviour that CSS cannot reach (JS-driven motion). Consequence: one foundations change (Task 3) and a norm line in DESIGN.md; per-component motion work only where Phase 1 finds JS-driven animation.

### D5 — Skip link
Point: no skip link (5.13); the `<main id=main tabIndex={-1}>` target exists, but there are two `<main>` source sites — boot branch and settled chrome (5.14, N2). Options: skip link in the settled chrome only vs in both branches, pointing at the existing `#main` target. Recommendation: render the skip link wherever the settled `<main>` renders; the boot branch is transient and gets none, but both sites keep the single `id=main` contract (mutually exclusive, already true). Consequence: the DESIGN.md pattern entry lands in Task 3 (foundations norm), the element in shell-chrome Task 5. A skip link is a new focusable element — a new user-visible surface by the AGENTS test — so Task 5 is Lane A for that element regardless of counts, with an E2E assertion that the first Tab reaches it and activation moves focus to `#main`. Phase 1 verifies no route ever renders both mains.

### D6 — Shared primitives scope and order
Point: `web/ui/` has six files and no Button/Input/Select/Dialog/Menu/Spinner/Empty/Error (4.1, 4.2); inputs diverge in 12 local definitions (4.6); dialogs and menus are hand-rolled (4.7, 4.9). Options: full set now vs a first tranche (Button, Input, Dialog, SubBar) with the rest following per seam; migration per capability seam vs big-bang. Recommendation: first tranche in Task 4 (Button, Input, Select, Dialog, Menu, Spinner, SubBar, Empty/Loading/Error as one feedback family), migration strictly per capability seam (Tasks 5–10); the mechanical `FOCUS`/`SERIF` import dedup needs no decision — it is unconditional in Task 3, which is Lane A whenever the dedup is included (40-file SERIF scope across several capability folders). Consequence: Task 4 size and every later seam's file counts (lane classification at Phase 2 uses these estimates).

### D7 — Token foundations
Point: DESIGN.md frontmatter spacing is unimplemented (2.2); arbitrary `text-[10px]`/`text-[11px]` number 264 sites (2.10); shadow vocabulary has widened beyond `shadow-sm/card/overlay` (2.12, N4); radii call sites mix `rounded`, `rounded-lg` and `rounded-[var(--radius-*)]` ×151 (1.3, 2.11, regex-dependent). Options: implement spacing frontmatter as tokens or strike it from DESIGN.md; a type floor banning arbitrary micro-type (BookCover size tables as a documented exception vs tokenised); shadow tiers tokenised vs a banned list (`shadow-sm/md/lg/2xl/inner/xs`); radii call-site rule (controls vs surfaces mapping). Recommendation: implement the spacing tokens actually used (`space-*`, rail, dock), set a type floor at the smallest DESIGN.md step with the BookCover tables under D11, tokenise three shadow tiers (card, overlay, floating) and ban the rest by gate, and rule radii by role (control 4px, surface 8px, `xl` 12px only where DESIGN.md names it). Consequence: foundations task (Task 3) is the largest single lever on visual consistency; each sub-choice is independently reversible in the catalog.

### D8 — Form accessibility standard
Point: `aria-invalid` in 9 files (5.10), `aria-describedby` ×26 and inconsistent — `GoalSetter.tsx:168-169` describes the hint only when there is no error (5.11, U8). Options: a standard (invalid state + describedby always wired to hint *and* error elements, error placement beside the field) enforced by the shared Input primitive vs per-form convention. Recommendation: the primitive enforces it (D6), the norm states it, Phase 1 audits every form (U8) so the catalog lists the violations. Consequence: forms policy lands inside Task 4 (primitive) and Tasks 6–10 (application; Task 5 has no form-field files); no standalone form task.

### D9 — Toast vs inline-alert policy
Point: toast tones are success/warning only (4.11); three consumers (4.11) but the provider is now global (N3); capability error/empty states are per-page inline (4.10). Options: toast for transient operation results, inline for field/page errors, plus an error tone; or toast as the general feedback channel. Recommendation: toast for transient confirmations and recoverable operation failures (add the error tone), inline exclusively for form-field and page-state errors; document in DESIGN.md. Consequence: `web/ui/toast` change in Task 4, policy applied in Tasks 5–7 (the tasks owning the toast consumers and workspace inline states; Tasks 8–10 have no toast consumers).

### D10 — Contrast exclusions (muted-on-soft, outline)
Point: muted-on-soft 4.46/3.99 and outline 4.05/2.25 sit below the bar and are expressly excluded from the gate (2.4, 5.7). Options: keep the documented exclusion (with the axe `contrast_exempt_selector` mechanism naming the sanctioned feature, row 7.5) vs change the tokens to pass AA. Recommendation: keep the exclusion only where the muted text is genuinely secondary (hints, meta) and document that bound in DESIGN.md; anything carrying meaning moves to a passing pair. Consequence: possible token change in Task 3; the exclusion stays a named, exercised exemption, never a silent moat.

### D11 — BookCover exceptions
Point: `rgba()` literals survive in `BookCover.tsx` ×18 of 22 corpus-wide (2.9) and cover typography uses size tables; hex literals exist only in comments (2.7). Options: documented exception (procedural cover colour mixing is not tokenisable by the surface scale) vs tokenise the cover palette including the dimmed-cover gate that already exists (N5). Recommendation: documented exception for the mixing arithmetic, tokenised values for the palette stops; micro-type inside covers follows D7's floor with the table as the exception. Consequence: a named exception block in DESIGN.md instead of unexplained literals; no BookCover rewrite.

### D12 — Gate placement and the axe route matrix
Point: `just check` is fast (lint, types, brand, design tokens); `test-frontend` sits outside it; `just verify` carries suites and affected E2E (7.1, 7.2). Options: static invariants (type floor, shadow/radii call-site rules, FOCUS-only focus ring) into `just check`; behaviour (axe route matrix, touch sizes, focus order) into `just verify` / E2E legs; visual regression explicitly out unless a concrete need is argued. Recommendation: exactly that split, and the axe route matrix as Phase 1 output promoted into E2E only for routes Phase 1 shows uncovered (U7). Keep visual regression out (standing owner decision, row 7.6). Consequence: each new gate argues its place under the governance budget; a gate that cannot go red is a review finding. Fact on BASE: `tokens.test.ts` runs under `just test-frontend`, not `just check` (row 7.1), so wiring token invariants into `just check` is itself a gate change: the Task 2 gate records the NEEDS-APPROVAL case in this section (failure prevented, per-change effort, cheaper alternative) before Task 3 wires a private `check-ui-tokens` recipe into `check:`. Axe route-matrix promotions are catalogued per route in Task 2 and land in the owning seam task (Task 3 for routes assigned there, Tasks 5–10 otherwise). The corpus call-site ratchet is upper-bound only during Tasks 3–10 (new violations beyond the Task 1 baseline fail; cleaning a site never does); Task 11 empties the baseline and asserts zero apart from D11 exceptions.

### D13 — Browser audit vs Stitch pixel comparison
Point: Stitch is the sole design authority, but its screens are superseded archive material (rows 1.1, 7.7 context; AGENTS UI review stack). Options: audit the rendered UI against DESIGN.md + `web/globals.css` (recommended) vs pixel-diff rendered screens against Stitch exports. Recommendation: DESIGN.md is the yardstick; Stitch screens are consulted only where DESIGN.md is silent and a screen clearly carries intent — and then the intent is written into DESIGN.md, not diffed. Consequence: Phase 1 needs no Stitch export pipeline; D2/D6 patterns get their authority from the norm text Phase 3 adds.

### D14 — Filing deferred findings
Point: whatever the catalog defers must be filed under AGENTS issue rules (exactly one `bug`+`severity:` with `kind:` where applicable, or `enhancement` with trigger and place; pure NITs discarded; `secure-issue-work` skill; Lane B-origin issues hang under the worked issue's epic). Options: file at the Phase 2 gate as its own plan step vs file per seam at remediation time. Recommendation: candidates listed in the catalog with proposed labels; filing is one explicit step in plan Task 2 *if and when* the owner directs it — this doc files nothing. Consequence: nothing deferred silently, and nothing filed without the owner's direction at the gate.

### D15 — DESIGN.md drift corrections, per item
Point: prose/code drift at radii (1.3), rail 64px vs 48px (1.4), `--card` `#FFF8F2` vs `#FFFFFF` (1.5, deliberate per `tokens.test.ts`), hero 30px vs 28px (1.7), button ladder 28/32/36/40 vs 28px-only prose (1.6). Options per item: align prose to logged code reality (docs-drift fix) vs change code to prose. Recommendation: prose-to-code for `--card` (already deliberate and gated), the 32/36/40 rungs (observed ladder is the de facto system, subject to D3's floor), rail 64px and hero 30px (both long-lived in code and gated by usage), and radii 4/8/12 (code already implements three tiers the prose collapses to two) — each recorded as a dated docs-drift correction in DESIGN.md, not a silent edit. Consequence: Task 3 norm additions carry the corrections; if the owner prefers code-to-prose on any item, that item joins the foundations seam as a code change with its own estimate.

## What is left to the builder

- After Phase 1: exact task splits per seam (a task is a seam, not a file), final file/line estimates, and the lane classification of every seam — all frozen at the Phase 2 catalog, not here.
- Gate implementation details (which static rule lands in `tokens.test.ts` vs a Biome rule vs a grep-style test beside the tokens) follow D12's placement decision and the governance budget.
- The audit report path and format follow repo precedent at execution time; the plan (Task 1) fixes the choice point, not a transcribed template.
- Anything Phase 1 finds that this inventory did not: it enters the catalog with the same evidence standard (`file:line` plus rendered proof) or it does not enter.

## Verification summary

- Baseline on BASE: `just test-docs` — 867 passed (coordinator baseline, docs gate only; row 7.8, U1). Nothing else has been run on HEAD yet; Phase 1 Task 1 establishes the wider baseline.
- Per-task gates live in the plan: `just check`, affected frontend tests, and the touched capability's E2E leg (`just test-e2e-file` / `just verify` affected) must be green and read before any commit.
- This doc's own gate: `just test-docs` green with both deliverables present, and `git diff --stat` showing exactly the two files.

## Appendix A — Inventory accounting (every row, none dropped)

Verdicts: HOLDS = still true on BASE; CHANGED = shape or count changed since 2026-12-12, finding stands; NEW = first recorded here/in the fresh inventory. Target names the seam, plan task, owner decision or uncertainty that owns the row. Rows marked Retain need no remediation unless Phase 1 contradicts them.

| ID | Finding (evidence) | Verdict | Target |
| --- | --- | --- | --- |
| 1.1 | DESIGN.md 271 lines specifies colours/typography/spacing-frontmatter/radii/layout/elevation/button/focus (`docs/design/system/DESIGN.md` frontmatter 3-78/79-134/135-141/142-155, workbench 204-208, elevation 215-226, buttons 242-246) | HOLDS | Retain as norm base — Task 3 extends it |
| 1.2 | DESIGN.md does not specify breadcrumb/topbar-title, page-header, h1 hierarchy, sub-nav, skip link, touch minimum, empty/loading/error/toast/dialog patterns, aria/keyboard beyond focus, reduced-motion, forced-colors (only hits: dialog frames :236, AI dialogue :208, command-palette keys :271 — the one specific Command Palette sheet at :269-271 is not a general dialog pattern) | HOLDS | D1, D2, D3, D4, D5, D6, D9 — Tasks 3–5 |
| 1.3 | Radii code 4/8/12 (`web/globals.css:162-166`) vs DESIGN prose controls 4 / surfaces 8 (`DESIGN.md:235-236`; frontmatter xl 0.75rem :140); gated `tokens.test.ts:262-271,379-391` | HOLDS | D7, D15 — Task 3 (token definitions + call-site ratchet as upper bound vs Task 1 baseline; radii call sites migrate in Tasks 5–10, zero asserted at Task 11) |
| 1.4 | Rail code 64px (`web/globals.css:24`) vs DESIGN 48px (`DESIGN.md:150,205`) | HOLDS | D15 — Task 3 |
| 1.5 | `--card` light `#FFF8F2` (`web/globals.css:48`) vs DESIGN `#FFFFFF` (`DESIGN.md:53`); deliberate per `tokens.test.ts:10-12,191` | HOLDS | D15 (prose-to-code recommended) — Task 3 |
| 1.6 | Button ladder observed 28/32/36/40 (`h-7` ×21, `h-8` ×47, `h-9` ×26, `h-10` ×20) vs DESIGN 28px only (`DESIGN.md:243`) | CHANGED (32px rung new) | D3, D15 — Tasks 3–4 |
| 1.7 | Hero code 30px (`web/globals.css:432`) vs DESIGN 28px (`DESIGN.md:99`); `text-hero` used 3× (`SettingsPage:99`, `AiRulesPage:111`, `PromptsPage:169`) | HOLDS | D15 — Task 3 |
| 2.1 | `:root` `light-dark()` pairs, 52 occurrences in `web/globals.css`; surface tokens gated `tokens.test.ts:36-50` | HOLDS | Retain — gated baseline |
| 2.2 | No spacing tokens: `--space` grep = 0 in `web/globals.css`; DESIGN frontmatter `DESIGN.md:142-155` unimplemented; only `--rail-width` (`web/globals.css:24,307,318`) | HOLDS | D7 — Task 3 |
| 2.3 | `tokens.test.ts` gates colour pairs/radii/shadow-card/serif/cover aliases/contrast; TEXT_PAIRS now 28 (`tokens.test.ts:290-322`), GRAPHICS_PAIRS 13 (`:325-339`); pairs added since: muted/surface-container-lowest `:301`, cover-slate/fantasy/romance/thriller/fallback `:317-321`; dimmed-cover AA gate `:452-495` | CHANGED (surface grew) | Retain + extend — Task 3; see N5 |
| 2.4 | muted-on-soft 4.46/3.99 + outline 4.05/2.25 below bar, expressly excluded from gate (`tokens.test.ts:279-287`) | HOLDS | D10 — Task 3 |
| 2.5 | `tokens.test.ts` does not gate type scale/spacing/shadows beyond card/call-site usage | HOLDS | D7, D12 — Task 3 (token-definition gates + D12 wiring into `just check`; call-site ratchet as upper bound on the Task 1 baseline, zero asserted at Task 11) |
| 2.6 | `docs/design/system/tokens.css` generated, 199 lines (header :1-2); `just check-design-tokens` `justfile:73-81` | HOLDS | Retain — `just check` |
| 2.7 | Hex literals: 9 raw `#RRGGBB`, all in comments (`WelcomePage.tsx:18-19`, `BasisStep.tsx:42`, `StructureStep.tsx:42`, `NewBookDialog.tsx:42-43`); no live literal | HOLDS (effectively) | Retain — no seam action |
| 2.8 | Tailwind palette classes = 0 | HOLDS | Retain — no seam action |
| 2.9 | `rgba()`: `BookCover.tsx` now 18 (was 21); corpus 22 (`ShelfEmpty.tsx` 3, `BasisStep.tsx` 1) | CHANGED | D11 — Task 3 (BookCover exception/token stops — 18 of 22 in `web/lib/cover/BookCover.tsx`); ShelfEmpty 3 → Task 6; BasisStep 1 → Task 10 |
| 2.10 | Arbitrary micro-type: `text-[11px]` ×150, `text-[10px]` ×114 | HOLDS | D7 type floor — Task 3, migrations Tasks 5–10 |
| 2.11 | `rounded-[var(--radius-*)]` now 151 (was 137); `rounded-full` 204, `rounded-lg` 176 unchanged; standalone `rounded` regex-dependent (461 or 1069) | CHANGED/mixed | D7 radii rule — Task 3 token definitions + ratchet upper-bound vs Task 1 baseline; call-site migrations Tasks 5–10 (like 2.10), zero asserted at Task 11; recount Task 1 (U3) |
| 2.12 | Shadows: `shadow-sm` 182 (was 174), `shadow-card` 66 (was 60), `shadow-overlay` 37; also `shadow-md` 9, `shadow-none` 5, `shadow-lg` 5, `shadow-2xl` 1, `shadow-inner`, `shadow-xs` | CHANGED (wider) | D7 shadow vocabulary — Task 3 tier tokens + ratchet upper-bound vs Task 1 baseline; call-site migrations Tasks 5–10 (like 2.10), zero asserted at Task 11; see N4 |
| 3.1 | No Breadcrumb component; 14 corpus hits all comments (`ChromeFrame.tsx:8,112`, `TopBar.tsx:6,15,384`, `EditorColumn.tsx:3,113,145`, `ShelfPage.tsx:32`) | HOLDS | D1 — Task 5 |
| 3.2 | TopBar 4 faces computed: book/settings/statistics/shelf (`TopBar.tsx` bookFace 347, settingsFace 353, statisticsFace 356, fallback 443) | HOLDS | D1 — Task 5 |
| 3.3 | `usePageTitleValue()` zero production consumers (only `pageTitle.test.tsx:98`) while `pageTitle.ts:87-88` claims TopBar reads through it; definition `:101-103`. But `usePageTitle()` now at 20 sites incl. `__root.tsx:133,157` | HOLDS (claim) / CHANGED (context) | D1 — Task 5; see N6 |
| 3.4 | Workspace second ribbon breadcrumb (`EditorColumn.tsx` Ribbon :116, breadcrumb :141-159) | HOLDS | D1 — Task 6 |
| 3.5 | Shelf h1 Serif `text-3xl` (`ShelfPage.tsx:252`) | HOLDS | D2 — Task 5 pattern, Task 6 shelf |
| 3.6 | Workspace h1s now exist: `EditorColumn.tsx:366,552,575`; `WorkspaceStates.tsx:46` sr-only loading, `:113` error h1 | CHANGED | D2 — Task 6 |
| 3.7 | Statistics h1 `text-3xl` (`StatisticsPage.tsx:40`) | HOLDS | D2 — Task 6 |
| 3.8 | LoreGraph no h1 (h2 per-route not counted) | HOLDS (h1 only) | D2 — Task 7; h2 verification Task 1 (U4) |
| 3.9 | Dossiers no h1 | HOLDS | D2 — Task 7 |
| 3.10 | Sources h1 `text-2xl/lg:text-3xl` (`SourcesPage.tsx:330`), header `:318` | HOLDS | D2 — Task 7 |
| 3.11 | Timeline/Storyboard/Causality no h1 | HOLDS | D2 — Task 8 |
| 3.12 | Settings/AiRules/Prompts h1 `text-hero` (`SettingsPage:99`, `AiRulesPage:111`, `PromptsPage:169`) | HOLDS | D2 — Task 9 |
| 3.13 | Setup: own `WizardHeader` (`WizardHeader.tsx:56`, header :70, nav :98), no shell chrome (`ChromeFrame.tsx:137`) AND own h1 per step (`WelcomePage:110`, `BasisStep:228`, `AiRulesStep:192`, `StructureStep:253`, `ConnectionStep:97`, `ProvisioningStep:455,488`) | HOLDS+CHANGED | D2 — Task 10; see N7 |
| 3.14 | Subbar re-implemented per page, no shared SubBar (`SourcesPage:283`, `LoreGraphPage:545`, `DossiersPage:138`, `TimelinePage:291,305`, `StoryboardPage:340`, `CausalityPage:402`) | HOLDS | D6 SubBar — Task 4, migrations Tasks 7–8 |
| 3.15 | SettingsHub shared (`SettingsHub.tsx:43`, header :48, nav :49) | HOLDS | Retain as pattern source — Task 9 |
| 3.16 | WizardHeader separate from SettingsHub | HOLDS | D2 — Tasks 5, 10 |
| 3.17 | Primary action geometry varies (`px-3 py-1` ×116, `py-1.5` ×89, `px-3 py-2` ×30, `px-4 py-2` ×24; `h-7/8/9/10` per 1.6; `opacity-95` ×71 vs `bg-primary/90` ×1) | HOLDS | D3, D6 Button — Task 4, migrations Tasks 5–10 |
| 4.1 | `web/ui/` exactly 6 non-test files (icons/card/modalKeys/toast tones `toast.tsx:142-148`/aiOffDialog/dramaticFormSelect); icon keys 70 by key-colon regex (old said 72, method may differ) | HOLDS (nuance) | Task 4 placement; recount method Task 1 (U3) |
| 4.2 | No shared Button/Input/generic Select/Dialog/Menu/Spinner/Empty/Error; `web/components/` only shell pieces | HOLDS | D6 — Task 4 |
| 4.3 | FOCUS: shared export `web/ui/card.tsx:18` now `focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus` (old string 0 hits); current string 53 occurrences, FOCUS imports 48 | CHANGED | Task 3 mechanical dedup (unconditional, no decision needed — D6; Lane A with dedup); local-vs-import split recounted in Task 1 before any dedup count is cited |
| 4.4 | SERIF const in 40 files (`TopBar.tsx:61`, `IconRail.tsx:81`, `BookCover.tsx:134`, `WizardHeader.tsx:40`, `PromptsPage.tsx:43`) | HOLDS | Task 3 mechanical dedup (unconditional, no decision needed — D6; Lane A with dedup) |
| 4.5 | Primary buttons re-spelled; hover `opacity-95` ×71 vs `bg-primary/90` ×1 | HOLDS | D6 Button — Task 4 |
| 4.6 | Inputs: 12 local INPUT definitions diverge; no-focus ones: knowledge `dialogPrimitives.tsx:24`, planning `storyboardPrimitives.tsx:24` + `timelinePrimitives.tsx:28`; with-ring and via-FOCUS variants (setup `steps/connection/LlmFace.tsx:43` verified, writing `BookSettings.tsx:77` verified, settings `profileForm.tsx:152` inputClass verified…) | HOLDS | D6 Input, D8 — Task 4; migrations: BookSettings Task 6 (writing), knowledge/planning primitives Tasks 7–8, profileForm Task 9 (settings), LlmFace Task 10 (setup); no shell-local INPUT definitions in `web/` (Task 1 verifies) |
| 4.7 | Dialogs hand-roll scrim/panel; `backdrop-blur-[1px]` 14 files vs `NewBookDialog.tsx:198` [4px] | HOLDS | D6 Dialog — Task 4, migrations per seam |
| 4.8 | `useModalKeys` in 17 files | HOLDS | Retain — consumed by Task 4 Dialog |
| 4.9 | Menus re-implemented (ChromeFrame, IconRail, TopBar, language.tsx, ShelfSearch, ShelfQuickMenu, TreeMenu) | HOLDS | D6 Menu — Task 4, migrations Tasks 5–6 |
| 4.10 | Empty/loading/error per capability: ShellStatus only `ChromeFrame.tsx:185` + `__root.tsx:104` boot; `animate-pulse` ×35; `role=alert` ×83 | HOLDS | D6 Empty/Error family — Task 4, migrations Tasks 5–10 |
| 4.11 | Toast consumers remain 3 (`LoreGraphPage:128`, `DossiersPage:75` useToast; `language.tsx:66,95,143` useOptionalToast); ToastProvider now mounted `__root.tsx:22,111,119` | HOLDS + NEW infra | D9 — Task 4 tone; applied Task 5 (`language.tsx`), Task 6 (workspace inline states), Task 7 (graph/dossiers consumers); see N3 |
| 5.1 | Focus ring uniform via shared FOCUS (48 importers), gated `tokens.test.ts:198,326-327` | HOLDS | Retain — Task 3 dedup completes it |
| 5.2 | `.ProseMirror:focus` outline none `web/globals.css:846-848`, forced-colors exception `:850-858` | HOLDS | Retain — editor exception documented in Task 3 norm |
| 5.3 | modalKeys shared trap, 17 consumers | HOLDS | Retain — Task 4 Dialog consumes |
| 5.4 | Menu keyboard walks copied (`IconRail.tsx:354-366`, `TopBar.tsx:151-162`) | HOLDS | D6 Menu — Task 4 |
| 5.5 | `aria-current` ×16, `aria-pressed` ×32 | HOLDS | Retain — Phase 1 spot-checks correctness per route |
| 5.6 | Multiple `<header>` per page possible: 12 sites (`SettingsHub:48`, `TopBar:380`, `WizardHeader:70`, `SourcesPage:318`, `NewBookDialog:214`, `BookSettings:496`, `ZenMode:256+338`) | HOLDS | D2 landmark rule — Task 5; see N1 |
| 5.7 | muted-on-soft below bar (= 2.4) | HOLDS | D10 — Task 3 |
| 5.8 | No touch-target minimum rule in DESIGN.md or gates; `h-6\|h-8\|h-9` pattern 97 by fresh regex (old 65, regex unstated), incl. width variants = 161 | HOLDS (rule) / CHANGED (count, method) | D3 — Task 1 recount (stated regex, U3), Task 3 norm/token, Task 4 primitive enforcement, Tasks 5–10 migrations |
| 5.9 | Labels wired `htmlFor` ×42 | HOLDS | Retain — D8 standard audits the rest |
| 5.10 | `aria-invalid` 13 hits in now 9 files (BasisStep, profileForm, UpdatesSection, tasksSection, RelationRows, NewBookDialog, PromptBar, GoalSetter, BookSettings) | CHANGED (8→9 files) | D8 — Task 4 primitive; applied Tasks 6–10 |
| 5.11 | `aria-describedby` ×26, inconsistent (`GoalSetter.tsx:168-169` describes hint only when no error) | HOLDS (spot-checked) | D8 — Task 1 full audit (U8); Task 4 primitive, applied Tasks 6–10 |
| 5.12 | `prefers-reduced-motion` = 0 (corpus + `web/globals.css`) | HOLDS | D4 — Task 3 |
| 5.13 | No skip link (only comment `ChromeFrame.tsx:169`); `<main id=main tabIndex={-1}>` target `ChromeFrame.tsx:179-181` | HOLDS | D5 — Task 3 norm entry, Task 5 element (Lane A, E2E reachability assertion) |
| 5.14 | Two `<main id=main>` source sites: `__root.tsx:103` (boot branch) + `ChromeFrame.tsx:179-180`, mutually exclusive | CHANGED | D5 — Task 5; see N2 |
| 6.1 | Writing corpus 36 tsx (old 33; method may differ); `routes.tsx:135` home/novel/statistics; narratrix dock built by writing | CHANGED (count) | Task 6 seam incl. LoreGraphDock `/novels/$novelId/lore`; recount method Task 1 (U3) |
| 6.2 | Knowledge `routes.tsx:137` graph/dossiers/sources; KnowledgeDock :11 | HOLDS | Task 7 seam incl. KnowledgeDock `/novels/$novelId/knowledge` (route contract retained) |
| 6.3 | Planning `routes.tsx:90` three routes | HOLDS | Task 8 seam (route contract retained) |
| 6.4 | Settings `routes.tsx:69` settings/aiRules (router split `088427583`, count unchanged) | HOLDS | Task 9 seam (route contract retained) |
| 6.5 | Prompts `routes.tsx:36` path `/settings/prompts`, `:48` as const | HOLDS | Task 9 seam (route contract retained) |
| 6.6 | Setup `routes.tsx:122` as const, 5 steps, WizardHeader | HOLDS | Task 10 seam (route contract retained) |
| 6.7 | Chat has no `web/` folder; UI in writing | HOLDS | Task 6 seam owns chat dock + `just test-e2e chat` leg |
| 6.8 | All `routes.tsx` same contract (lazy page, `setupStatusQueryOptions` gate → redirect `/setup`, as const routes) in all six capabilities | HOLDS | Retain — Phase 1 route matrix basis |
| 7.1 | `just check` = lint typecheck check-brand check-design-tokens (`justfile:59-61`); `test-frontend` separate (`:169-172`), not in check | HOLDS | D12 — Task 2 placement table + NEEDS-APPROVAL record; Task 3 wires decided invariants into `just check` (private `check-ui-tokens` recipe) — `tokens.test.ts` today runs only under `just test-frontend` |
| 7.2 | `just verify` = check+test+test-frontend+build+test-e2e(affected) (`justfile:84-88`) | HOLDS | D12 — Task 2 placement table; per-seam affected `just verify` + full-scope E2E legs Tasks 5–10, `just verify all` Task 11 |
| 7.3 | `tokens.test.ts` (495 lines) + `fontStacks.test.ts` present | HOLDS | Retain — Task 3 extends tokens gate |
| 7.4 | Component tests beside files (`web/ui/*.test.tsx`, `web/components/*.test.tsx` incl. ChromeFrame/IconRail/TopBar/ShellStatus) | HOLDS | Task 4 beside-file test pattern |
| 7.5 | axe helper `app/kernel/testing/a11y.py` (`:39-41` wcag2a/2aa/21a/21aa, `assert_accessible` :82-116), per-face, NO route-matrix references in `app/`, `e2e/`, `.github/`, `justfile` | HOLDS | D12 — Task 1 matrix + call inventory (U7), promotion table Task 2, promoted `assert_accessible` legs in owning seam Tasks 3/5–10 |
| 7.6 | No visual regression (no toHaveScreenshot/pixelmatch/Chromatic) | HOLDS | D12 — stays out without concrete need |
| 7.7 | Screenshots workflow regenerates README images (`.github/workflows/screenshots.yml`, `justfile:203-207`), no baseline diff | HOLDS | Retain — not a gate; D13 yardstick note |
| 7.8 | Gates pass/fail on HEAD unknown from research (no suites run there); coordinator baseline: `just test-docs` 867 passed on BASE (docs gate only) | HOLDS (unknown) | Task 1 baseline step (U1) |
| N1 | ZenMode owns h1 (`ZenMode.tsx:344` text-[2rem]) + two `<header>` (`:256` fixed top, `:338` inner) | NEW | D2 exception ruling — Task 6 |
| N2 | Second `<main id=main>` source site in boot branch (`__root.tsx:103`) — see 5.14 | NEW | D5 — Task 5 |
| N3 | ToastProvider globally mounted (`__root.tsx:22,111,119`; `toast.tsx:50,119`) though consumers remain 3 | NEW | D9 — Task 4 |
| N4 | Wider shadow vocabulary: shadow-md 9 / none 5 / lg 5 / 2xl 1 / inner / xs beyond sm/card/overlay | NEW | D7 — Task 3 (with 2.12) |
| N5 | Tokens gate surface grew: cover-slate/fantasy/romance/thriller/fallback aliases + dimmed-cover gate `tokens.test.ts:452-495` | NEW | Retain + D11 — Task 3 (with 2.3) |
| N6 | 20 `usePageTitle()` sites vs `usePageTitleValue()` zero consumers (see 3.3) | NEW | D1 — Task 5 |
| N7 | Setup step pages carry own h1s besides WizardHeader (see 3.13) | NEW | D2 — Task 10 |
| N8 | Old component inventory omitted pre-existing shell files: HelpCentreDialog, ReleaseNotesDialog, UpdateBanner, markdownComponents, chrome.ts (not added since Dec 12) | NEW | Task 1 re-inventory of shell files; no remediation unless Phase 1 faults them |
| U1 | Gate pass/fail beyond test-docs unknown on HEAD | UNCERTAINTY | Plan Task 1 baseline step (with 7.8) |
| U2 | No browser run: viewport/overflow/focus order/rendered target sizes/live axe unverified | UNCERTAINTY | Plan Task 1 (whole task); all Current-state findings provisional until then |
| U3 | Some Dec-12 regexes unstated (rounded, touch pattern, glyphs) — count deltas may be method, not code | UNCERTAINTY | Plan Task 1: every recount states its regex (rows 1.6, 2.11, 4.1, 5.8, 6.1) |
| U4 | h2 counted corpus-wide only (65), not per route — LoreGraph h2 claim unverified | UNCERTAINTY | Plan Task 1 per-route heading capture (row 3.8/D2) |
| U5 | No per-line blame for deltas (FOCUS rewrite, added h1s, text pairs) | UNCERTAINTY | Accepted: deltas are recorded as CHANGED without causal claims; no plan task — explicit non-goal beyond Task 1 recounts |
| U6 | CI workflows keyword-checked only, not read line-by-line | UNCERTAINTY | Plan Task 1 line-read of `.github/workflows/` (rows 7.5, 7.7) |
| U7 | Per-page `assert_accessible` invocation not inventoried | UNCERTAINTY | Plan Task 1 inventory; D12 promotion decision in Task 2 |
| U8 | `aria-describedby` spot-checked (GoalSetter) only, not all forms | UNCERTAINTY | Plan Task 1 full-forms audit (rows 5.10, 5.11; D8) |

Commits since 2026-12-12 touching the UI trees (18; shell query-hub split, settings router split, catalog compile-time keys, screenshots/setup copy fix `c41f311cd`, release 0.10.0; no new UI component/dialog/button/input/layout file; six query-lib files + `catalogs.test.ts` added) are recorded in Current state and accounted as context for rows 6.4 and 7.7; no row is closed by them.
