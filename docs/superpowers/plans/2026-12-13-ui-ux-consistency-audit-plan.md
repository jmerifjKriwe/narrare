# UI/UX Consistency Audit — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Audit every Narrare UI surface in browser and code, fix the remediation scope in a catalog at an owner gate (D1–D15), then lay DESIGN.md norm, token foundations, `web/ui/` primitives and proportionate gates before migrating shell and capability seams onto them.

**Architecture:** Three phases, eleven tasks. Phase 1 (Task 1) proves or strikes every provisional finding in `docs/superpowers/specs/2026-12-13-ui-ux-consistency-audit-design.md` Appendix A against the running app. Phase 2 (Task 2) turns confirmed findings into the Sanierungskatalog inside the spec and STOP-gates on the owner decisions. Phase 3 lands foundations (Task 3) and primitives (Task 4) with no capability migration, then migrates one seam per task (Tasks 5–10: shell, writing, knowledge, planning, settings+prompts, setup), with the forms/toast policy applied inside those seams. Task 11 is the whole-branch review and appendix closure.

**Tech Stack:** React + TypeScript + Vite, TanStack Router, TipTap, Tailwind, Vitest + Testing Library, Playwright + axe-core via `app/kernel/testing/a11y.py`, FastAPI/Postgres E2E legs, `just` gates.

**Spec:** docs/superpowers/specs/2026-12-13-ui-ux-consistency-audit-design.md

## Global Constraints

- Lane limits (AGENTS Frontend & UI): Lane B holds only with one capability folder (several only for pure test-only changes), at most 15 hand-edited files and 400 changed lines (insertions plus deletions; generated files do not count), no new route, no new endpoint, no schema or migration change, no new user-visible surface. In doubt, Lane A. Lane classification is estimated before start in the Task 2 catalog (a pre-start `git diff --stat` is empty by definition, so estimates come from the Task 1 report and inventory counts); after implementation each task verifies with `git diff --stat` on its own diff and records the counts. A task crossing a limit mid-flight is re-routed to Lane A on a fresh branch for the crossing part, not patched back.
- Capability E2E leg per touched capability must run green in its task (CONSTRAINTS rule 2); if the existing leg does not cover the change, the task is Lane A.
- Implementer model: `opencode-go/muse-ember-1.1-free`. Reviewer model: `zai-coding-plan/glm-5.4`, fallback `opencode-go/muse-ember-1.1-free`. Verify the reviewer ID at dispatch via the models list (`tools.opencode.models`); after one failed retry on a 429, quota or 5xx, switch to the fallback for the current task and record the switch in the task report. A dispatch naming no model is a defect, not a default.
- Nothing is committed before review is green. Conventional commits; the trailer `Assisted-by: OpenCode (<model>)` is added with `git commit --trailer` and names the implementer model actually used. Hidden types (`chore`, `refactor`, `test`, `ci`, `build`, `style`; development documentation is `chore(docs)`) for work no user can observe; `feat`, `fix`, `perf`, `docs` only with a real `User-visible:` line in the commit body.
- Push after each green task group to remote `narrare` (verify the remote name with `git remote` at Task 1 startup; if it differs, record the deviation in the task report and push to the verified remote for `feat/ui-ux-audit-and-remediation-scope`). `--no-verify` and force push are forbidden.
- Stitch is the sole design authority; `docs/design/system/DESIGN.md` is the canonical design reference, `web/globals.css` the implementation truth for tokens, `web/lib/tokens.test.ts` their gate (see spec D13, D15). No capability imports another capability; shared UI lives in the shell (`web/`, `web/ui/`) and is reached via `@shell/*`.
- Gates: `just check` is the fast gate (on BASE: lint, typecheck, check-brand, check-design-tokens; Task 3 inserts `check-ui-tokens` before `check-design-tokens`); `just verify` composes check, test, test-frontend, build and E2E (affected scope by default); capability E2E via `just test-e2e <capability>` (full scope, verified scope resolver in `scripts/e2e_run.py`) or `just test-e2e-file <file>` (single file, e.g. the shell-level file). A gate counts only when its output was read. No new standing gate without the governance-budget case in spec D12. The Task 3 corpus call-site ratchet is upper-bound only during Tasks 3–10: it fails only on new violations beyond the Task 1 baseline allowlist (a new site, or a count above baseline); cleaning an allowlisted site in a seam is always safe, never fails a seam, and never requires touching `web/lib/tokens.test.ts` from a capability seam (now-unused allowlist entries are tolerated mid-project); Task 11 empties/deletes the allowlist and asserts zero remaining violations including BookCover sites (fully tokenised under D11, no exception).
- English in code, tests, developer documentation and issues (CONSTRAINTS rule 5); user-visible text only through i18n catalogs.
- Owner decisions D1–D15 (spec) are STOP-gated in Task 2: no Task 3–10 work starts before they are recorded in the spec.

## Review Focus

- A rendered control overflows or becomes unreachable at the <1024px or 320px-floor viewport, or in dark theme, while the desktop width looked fine — Phase 1 screenshots/records and each seam's E2E leg must cover the changed surface at its breakpoints.
- Focus order, visible focus, the skip link or an sr-only h1 regresses invisibly: keyboard and screen-reader paths have no visual diff, so the reviewer checks the DOM/landmark contract (one banner header, one `main`, labelled controls) on every seam, not only the pixels.
- A shared primitive changes behaviour in a capability whose E2E leg does not exercise the migrated surface — the leg named in the task must pass, and a leg that does not cover the change re-routes the task to Lane A.
- A new gate passes vacuously (an exclusion that matches nothing, a grep for a pattern the corpus never contained) — every exemption must be exercised by a failing-then-passing case, as `assert_accessible` already requires for contrast exemptions.
- Dialog/Menu replacement removes the modal focus trap or the copied keyboard walks (Escape, arrow keys, return-focus) that the hand-rolled versions had — primitive tests must pin trap, Escape and focus return before any capability migrates onto them.

---

### Task 1: Phase 1 — browser and code audit execution

**Files:**
- Create: `docs/superpowers/specs/2026-12-13-ui-ux-consistency-audit-report.md` (the audit report; path follows the `docs/superpowers/specs/2026-12-12-screenshot-video-audit.md` precedent of an audit report living beside the specs)
- No product code. Scratch audit scripts and captures stay outside the tree (under `/tmp/opencode/`); only the report is committed.

**Interfaces:**
- Consumes: spec Appendix A rows 1.1–7.8, N1–N8 (provisional verdicts), U1–U8; route contracts from rows 6.1–6.8; `app/kernel/testing/a11y.py` (`assert_accessible`, tags wcag2a/2aa/21a/21aa).
- Produces: the audit report with, per route/state, rendered evidence (viewport, theme, overflow, focus order, measured target sizes, axe verdict), per-row confirmation or strike of Appendix A, stated-regex recounts (U3), the FOCUS local-vs-import split (row 4.3 — no dedup count may be cited in the report until this recount exists), and the gate baseline (U1). Task 2 consumes the report verbatim; nothing enters the catalog without a report entry.

- [ ] **Step 1: Establish the baseline and the single stack**

Run: `git remote` — expect a remote named `narrare` (record the actual name either way); `git rev-parse HEAD` — expect `8881b88ec3629fc5768c67eeb12d6e020b1434ce` or a recorded descendant.
Run: `just test-docs` — expect PASS (BASE baseline was 867 passed; the count grows with newly covered documents — record the actual count).
Run: `just check` — expect PASS; then `just test-frontend` — expect PASS. Record all three outputs in the report (U1, row 7.8). A failure is a finding with its output quoted, not a Task 1 fix.
Stack: `just dev-setup` is first-time setup only (env, deps, Postgres via `just dev-services`, schema) and exits — it does not serve the app. If setup is needed, run it once, then start the single app stack with `just dev` (API+web together); if a stack is already running, reuse it. Never run two E2E/dev stacks on this machine at once. Record which stack served the audit.

- [ ] **Step 2: Fix the route/state matrix before driving anything**

In the report, tabulate the matrix and drive exactly it: writing `/`, `/novels/$novelId`, `/statistics` with tree/inspector/narratrix-chat dock panes and LoreGraphDock `/novels/$novelId/lore` (writing `dockRoutes` in `app/capabilities/writing/web/routes.tsx`, verified), ZenMode open, editor loading/error/empty states; knowledge dock `/novels/$novelId/knowledge` (KnowledgeDock, knowledge `dockRoutes` in `app/capabilities/knowledge/web/routes.tsx`, verified) plus graph, dossiers, sources; planning timeline, storyboard, causality; settings `/settings`, `/settings/ai-regeln`, `/settings/prompts`; standalone setup `/setup` with basis, structure, ai-rules, connection, provisioning steps and their empty/error states; every dialog/menu in open state (NewBookDialog, book settings, help centre, release notes, command palette, shelf search and quick menu, tree menu, language menu, TopBar and IconRail menus, AI-off dialog). Viewports: one width in each DESIGN.md band (≥1280px, 1024–1279px, <1024px) plus the 320px editor floor; themes: light and dark on every route.

- [ ] **Step 3: Fetch the Web Interface Guidelines fresh**

Obtain the current `command.md` of the `web-design-guidelines` skill at execution time (skill source, not a vendored copy). Record in the report: retrieval date, source identifier, and a checksum of the fetched file. Apply it as the code-level checklist beside the browser evidence; where WIG and DESIGN.md conflict, DESIGN.md governs for now and the conflict is listed as a finding for the Task 2 catalog under the relevant D item (D2/D6/D8 as applicable — not D13, which is only the Stitch-pixel question, excluded here: no Stitch pixel diff is performed, per D13).

- [ ] **Step 4: Drive the browser matrix with Playwright + axe**

For each matrix cell (U2): load the real stack, capture rendered evidence (screenshot to `/tmp/opencode/`, overflow check, focus-order walk from the skip position, bounding sizes of every interactive target, heading capture h1/h2 per route — closing U4), then run axe through the `assert_accessible` pattern in `app/kernel/testing/a11y.py` on the live DOM. Record per route: violations verbatim, or the clean verdict. Also record per route whether the two `<main id=main>` sites ever co-render (rows 5.14, N2) and how many banner `<header>` elements render (row 5.6, N1 in ZenMode).

- [ ] **Step 5: Close the code-side uncertainties with stated methods**

Run and record (each with its exact command and regex quoted in the report before its count — U3): the `assert_accessible` call inventory (`grep -rn assert_accessible app e2e --include='*.py'`) per page/route (U7); the full-forms `aria-describedby`/`aria-invalid` audit across every form file (U8, rows 5.10–5.11); a line-by-line read of every file under `.github/workflows/` (U6, rows 7.5, 7.7); recounts by row, each with its own stated method quoted before its count (U3): token/call-site rows 1.6, 2.11, 5.8 use `grep -rhoE '<pattern>' web app/capabilities --include='*.tsx' | sort | uniq -c | sort -rn` with the exact pattern per row stated first; row 4.1 icon keys use `grep -cE '^[[:space:]]*[A-Za-z0-9_]+:' web/ui/icons.tsx` (verified form: 70 on BASE); row 6.1 writing corpus uses `find app/capabilities/writing/web -name '*.tsx' | wc -l` with the inclusion rule stated (all tsx incl. tests, or non-test only — pick one, quote it, also record the other variant); the FOCUS split (local `const FOCUS` definitions vs `@shell` imports, row 4.3) and the shell INPUT-site check (local INPUT/inputClass definitions under `web/` — none found at plan revision, verify); the shell-file re-inventory including HelpCentreDialog, ReleaseNotesDialog, UpdateBanner, markdownComponents and `chrome.ts` (N8). Mark U5 accepted-without-blame in the report; it produces no causal claims.

- [ ] **Step 6: Write the report and reconcile Appendix A**

Write the report: matrix results per route/state, then a per-row table (1.1–7.8, N1–N8) with verdict confirmed / struck / amended plus evidence, then the uncertainty closures (U1–U8: closed by step, or carried to Task 2 as explicit non-goals). Strike any claim the browser evidence contradicts; do not soften it into prose.
Run: `just test-docs` — expect PASS with the report in the tree.

- [ ] **Step 7: Reviewer gate (GLM), fix round, commit and push**

Dispatch the reviewer (model per Global Constraints; `zai-coding-plan/glm-5.4`) read-only against spec Appendix A: every row accounted, every strike evidenced, no count without its regex. Work the fix round; scoped re-review of the A→B diff only.
Commit: `git commit -m "chore(docs): add UI/UX consistency audit report" --trailer "Assisted-by: OpenCode (opencode-go/muse-ember-1.1-free)"` (trailer names the actual implementer). Push to `narrare` / `feat/ui-ux-audit-and-remediation-scope`.

### Task 2: Phase 2 — finalize the Sanierungskatalog; STOP gate on D1–D15

**Files:**
- Modify: `docs/superpowers/specs/2026-12-13-ui-ux-consistency-audit-design.md` (provisional seams become the catalog; D1–D15 answers recorded verbatim after the owner gate; Appendix A verdicts become confirmed)
- Modify: `docs/superpowers/specs/2026-12-13-ui-ux-consistency-audit-report.md` only to correct audit errors found by review

**Interfaces:**
- Consumes: Task 1 report (confirmed findings only); spec D1–D15 options.
- Produces: the catalog table (seam, findings, lane class with 15-file/400-line/new-surface test, file/line estimate, order and dependencies, severity, issue candidates per D14); the recorded owner decisions. Tasks 3–10 consume their catalog rows exactly; a finding with no catalog row does not enter remediation.

- [ ] **Step 1: Build the catalog from confirmed findings**

One row per seam (spec provisional list, adjusted only where Phase 1 evidence requires it, with the adjustment argued in the spec). Per seam record: finding IDs from Appendix A; lane class argued from the three tests (counts via the estimate, surface test by reachability); dependency order (foundations → primitives → shell → capabilities; forms/toast policy rows allocated to Tasks 4–10, never a standalone task); E2E leg per touched capability; issue candidates for anything deferred (proposed `bug`+`severity:`/`kind:` or `enhancement` labels per AGENTS Issues, `secure-issue-work` skill). Pre-start lane counts here are estimates from the Task 1 report (a pre-start `git diff --stat` is empty); post-implementation `git diff --stat` verification is per Global Constraints. For D12, draft the placement table now: per invariant kind, `just check` (via a private `check-ui-tokens` recipe, Task 3) vs `just test-frontend` (the current home of `tokens.test.ts`) vs `just verify`/E2E axe legs, plus the axe route-promotion table assigning every promoted route to exactly one owning task (Task 3 or Tasks 5–10).

- [ ] **Step 2: STOP GATE — owner Rücksprache on D1–D15 and the catalog**

Present the catalog and D1–D15 (options, recommendation, consequence from the spec) to the owner and wait. **STOP: no Task 3–10 step starts, and no code is written, before the owner answers are recorded.** If the owner directs filing of deferred items (D14), filing is the next step and this task's own step — English title/body, duplicate and state checks first, `status: in-progress` handling per the skill; if the owner does not direct it, record that and file nothing.
Record the answers in the spec's owner-decisions section (decision, date, any condition). For D12 also record in the spec D12 section the final placement table and the NEEDS-APPROVAL governance record for every new standing gate (failure it prevents, per-change effort, cheaper alternative — noting `tokens.test.ts` today runs only under `just test-frontend`, so wiring it into `just check` is the gate change being approved). Then adjust catalog rows the answers change (a D15 code-to-prose item joins the foundations seam with its own estimate; a D6 scope cut reduces Task 4).

- [ ] **Step 3: Review and commit**

Reviewer (GLM) checks: every confirmed Task 1 finding has exactly one catalog row or a filed/recorded deferral; every D1–D15 answer is recorded or the gate is explicitly still open (task not completable); lane classes argued with numbers.
Run: `just test-docs` — expect PASS.
Commit: `chore(docs): finalize remediation catalog and record owner decisions` with trailer; push after green.

### Task 3: Phase 3a — foundations (DESIGN.md norm, tokens, gate wiring, mechanical dedup)

**Files:**
- Modify: `docs/design/system/DESIGN.md` (norm additions for the decided patterns only: D1a breadcrumb/TopBar title hook consolidation, D2 visible-h1/one-banner + W1 German sentence case, D3 24px touch minimum + dense-row hit-area exception, D4 reduced-motion guard, D5 skip-link entry (settled chrome only; the element lands in Task 5), D8 form a11y primitive-enforced norm line, D9 toast transient/recoverable + error-tone vs inline-alert norm line, D10 bounded documented exclusion for genuinely secondary muted text with passing pairs for meaning-carrying text, dialog/empty/error patterns as decided; D15 drift corrections per item, each dated prose-to-code; D11 BookCover fully tokenised: every rgba() mixing site and the cover micro-type size tables as tokens, no exception block)
- Modify: `web/globals.css` (token definitions + the D4 reduced-motion guard — the guard lives here in foundations; Task 5 consumes/verifies it, no second edit there)
- Modify: `web/lib/tokens.test.ts` (token-definition cases + corpus call-site ratchet, upper-bound vs the Task 1 baseline allowlist); `justfile` (private `check-ui-tokens` recipe wired into `check:` before `check-design-tokens`, per D12)
- Modify: `web/lib/cover/BookCover.tsx` (D11 full tokenisation: all `rgba()` mixing sites and cover micro-type size tables, incl. its beside test pins) — zero raw literals remain for the ratchet and Task 11
- Regenerate: `docs/design/system/tokens.css` via `just design-tokens` (never hand-edit the generated file)
- Mechanical dedup (unconditional — needs no decision, spec D6): replace local FOCUS/SERIF definitions with the shared exports from the Task 1 recount list (SERIF alone is ~40 files). **Task 3 is Lane A whenever this dedup is included** — it spans several capability folders, so the one-folder Lane B test fails by construction — and Step 4 runs the full E2E scope of every capability folder the dedup touches.
- Axe promotions assigned to this task in the Task 2 catalog table: **none** — recorded explicitly (spec A8/D12 table: every route face has a Tasks 5-10 owner, so the Task 3 set is empty)

**Interfaces:**
- Consumes: D2, D3, D4, D5, D7, D10, D11, D12, D15 as recorded in Task 2; Task 1 recounts (2.10–2.12, 4.3, 4.4, 5.8).
- Produces: (1) token definitions — names/values exactly as recorded for D7 (spacing scale, type floor, shadow tiers, radii-by-role), the D3 24px floor + dense-row hit-area exception (a norm, not a token, unless a Task 4 primitive genuinely needs one), and the D4 guard in `web/globals.css`; (2) token-definition gates in `tokens.test.ts` (definitions only: token values/pairs, spacing presence, type-scale/shadow-tier/radii tokens) that fail before and pass after; (3) a corpus call-site ratchet in `tokens.test.ts` whose allowlist is today's violating corpus as an upper bound (arbitrary micro-type, banned shadows, radii-rule violations per Task 1 recounts) — during Tasks 3–10 it fails only on a new violation beyond that baseline (new site or count above baseline); cleaning an allowlisted site is always safe, never fails a seam, and never requires touching `tokens.test.ts` from a capability seam (now-unused allowlist entries are tolerated mid-project); Task 11 empties/deletes the allowlist and asserts zero remaining violations including BookCover sites, fully tokenised under D11 as decided (no D11 exception remains); (4) `just check` wiring via a private `check-ui-tokens` recipe (targeted `lib/tokens.test.ts` run) added to the `check:` composition before `check-design-tokens` — fact: `tokens.test.ts` today runs only under `just test-frontend`, so this wiring is the D12 gate change under the NEEDS-APPROVAL recorded in Task 2. Task 4 consumes the token names and D3 minimum; Tasks 5–10 consume the norm text and inherit the ratchet upper bound without editing it.

- [ ] **Step 1: Failing token-definition gate cases first**

Add `tokens.test.ts` cases for the decided definitions only (D7 token values, spacing presence, type-scale/shadow-tier/radii tokens, D10 pairs; D3 is norm-not-token unless genuinely needed, so no D3 token case). Explicitly no corpus call-site ban here: call sites (`text-[10px]`, `rounded-lg`, `shadow-sm` and kin) live in capability files migrated in Tasks 5–10, so a corpus-wide ban in this step could only pass after those tasks — the Step 3 ratchet is the honest mechanism instead.
Run: `pnpm --dir web exec vitest run lib/tokens.test.ts` — expect FAIL naming the new definition cases (pre-existing cases still pass).

- [ ] **Step 2: Implement definitions and norm**

Edit `web/globals.css` + DESIGN.md per the recorded decisions (incl. D3 24px-floor/dense-row-exception norm, D4 guard, D15 dated prose-to-code corrections, W1 casing line, D11 BookCover full tokenisation with no exception block); run `just design-tokens`, then the Step 1 vitest command — expect PASS; run `just check` — expect PASS (at this point `check:` still proves tokens only via its existing design-tokens leg; the `check-ui-tokens` wiring and its proof are Step 3).

- [ ] **Step 3: Corpus ratchet and gate wiring (D12)**

Add the ratchet test to `tokens.test.ts`: scans `web/` + capability `web/` sources for the decided banned call-site patterns (patterns quoted in the test), allowlist = Task 1 baseline per file+pattern as an upper bound (passes at-or-below baseline; removing a site never fails; now-unused entries tolerated). Run the targeted vitest — expect PASS at baseline. Prove it can fail: temporarily add one banned call-site locally — expect FAIL naming it — revert, expect PASS.
Wire `just check`: add private recipe `check-ui-tokens` (`pnpm --dir web exec vitest run lib/tokens.test.ts`) and add it to the `check:` composition in `justfile` before `check-design-tokens`, under the D12 conditions (local runs stay serial and fast; this gate changes no coverage recipe). Prove it can fail — with the ordering just specified, so the byte-for-byte export comparison cannot mask it: temporarily break one token value in `web/globals.css` — run `just check`, expect FAIL at `check-ui-tokens` (which runs before `check-design-tokens`) — revert, run `just check`, expect PASS. Record where the NEEDS-APPROVAL text lives (spec D12 section, Task 2) in the task report.
Axe (D12): **Task 3 axe promotions: none** — the Task 2 catalog table assigns every route face to Tasks 5-10 (spec A8), so there is no `assert_accessible` promotion to implement here; record the empty set explicitly in the task report.

- [ ] **Step 4: Mechanical dedup (unconditional; Lane A with dedup)**

Replace the Task 1 list's local FOCUS/SERIF definitions with shared imports; behaviour identical. Run: `just test-frontend` — expect PASS; `just check` — expect PASS (now including `check-ui-tokens`); and `just test-e2e <capability>` for every capability folder the dedup touched — expect PASS each (full scopes). Lane argument recorded in the report with post-implementation `git diff --stat` counts: Task 3 is Lane A whenever the dedup is included (multi-folder by construction); if the Task 1 recount finds an empty dedup list, record that and the foundations-only remainder takes its Task 2 catalog class.

- [ ] **Step 5: Review, commit, push**

Reviewer checks: norm text matches recorded decisions (no undecided pattern smuggled in); definition gates (Steps 1–2) are separated from the corpus ratchet (Step 3, upper-bound only — no unused-entry failure) with can-fail evidence for both; NEEDS-APPROVAL recorded before the `just check` wiring; dedup lane argument present; BookCover zero remaining raw `rgba()`/micro-type sites.
Commit (one commit for the seam): `refactor(web): token foundations and shared-export dedup` with trailer; `fix` + `User-visible:` only where the catalog records a visible change. Push after green.

### Task 4: Phase 3b — shared primitives in web/ui (decided scope only)

**Files:**
- Create/Modify: `web/ui/` (only the primitives D6 decided, e.g. Button, Input, Select, Dialog, Menu, SubBar, Spinner, Empty/Error family, toast error tone under D9)
- Create: beside-file tests `web/ui/<primitive>.test.tsx` per `web/ui/*.test.tsx` precedent (row 7.4)
- No file under `app/capabilities/` in this task

**Interfaces:**
- Consumes: Task 3 tokens/norm; D3 touch minimum + dense-row exception, D6 scope, D8 form standard, D9 toast policy as recorded; D12 placement for any primitive-adjacent static check; existing `FOCUS` export (`web/ui/card.tsx:18`) and `useModalKeys` (row 4.8).
- Produces: each primitive's exact name and props as recorded in the Task 2 catalog row for this task (the catalog is the signature source; this plan does not invent props). Tasks 5–10 consume the names verbatim.

- [ ] **Step 1: Failing beside-file tests per primitive**

For each decided primitive, write its test first (rendering, variants by token, focus visible, keyboard behaviour for Dialog/Menu: trap, Escape, focus return; form a11y wiring for Input under D8; rendered target/hit-area sizes at or above the D3 minimum for default sizes, dense-variant hit area per the D3 exception). Run: `pnpm --dir web exec vitest run ui/<primitive>.test.tsx` per primitive — expect FAIL (not exported yet).

- [ ] **Step 2: Implement the primitives**

Build each primitive on Task 3 foundations only (no new arbitrary micro-type, no shadow outside the tier tokens, radii by role, interactive heights/hit areas per D3). Run the Step 1 commands — expect PASS each; then `just test-frontend` — expect PASS (full web suite); `just check` — expect PASS.
Guard: `git diff --stat` must show only `web/ui/` (plus DESIGN.md if the catalog recorded a norm line here). Any capability file in the diff stops the task — migration belongs to Tasks 5–10.

- [ ] **Step 3: Review, commit, push**

Reviewer (GLM) checks keyboard/focus behaviour tests exist and fail without the trap (Review Focus line 5), and that no primitive grew beyond the D6 scope.
Commit: `refactor(web): add shared UI primitives` with trailer (hidden type: unused primitives are not user-visible). Push after green.

### Task 5: Shell chrome seam — breadcrumb/title, headers, skip link (consumes the Task 3 reduced-motion guard)

**Files:**
- Modify: `web/components/` (ChromeFrame, TopBar, IconRail, ShellStatus), `web/routes/__root.tsx`, `web/lib/pageTitle.ts` (and its test), `web/lib/language.tsx` (toast consumer, D9)
- Modify (skip-link E2E assertion host — the Task 2 catalog chooses the host file; default is the only shell-level E2E file, verified in tree): `e2e/shell/test_help_centre_e2e.py`
- No `web/globals.css` edit: the D4 reduced-motion guard is a Task 3 foundation; this task consumes and verifies it on shell surfaces.
- E2E legs: `just test-e2e-file e2e/shell/test_help_centre_e2e.py`, `just test-e2e writing`, `just test-e2e settings`

**Interfaces:**
- Consumes: D1, D2 (landmark/header pattern), D4 (Task 3 guard — applied/verified here, not re-implemented), D5 (skip link, Lane A surface), D9 (toast policy for the `language.tsx` consumer in Files), D12 (axe promotions assigned to shell routes); Task 4 primitives where the catalog assigns them (SubBar n/a here).
- Produces: the decided title/breadcrumb pattern (including the `usePageTitleValue()` claim made true or removed — row 3.3, N6), the one-banner-header landmark rule applied to the shell, the skip-link element to `#main` (rows 5.13, 5.14, N2), and ShellStatus as the shell-level loading/error pattern other seams adopt.
- Lane: the skip link is a new focusable element, hence a new user-visible surface by the AGENTS test — **Task 5 is Lane A for that element regardless of counts** (spec D5); the remaining shell changes take their Task 2 catalog class. Post-implementation `git diff --stat` counts recorded in the report.

- [ ] **Step 1: Failing tests for the pattern, including skip-link reachability**

Extend the beside-file tests (`pageTitle.test.tsx`, ChromeFrame/IconRail/TopBar tests) for the decided pattern first, and add the skip-link E2E assertion (first Tab lands on the skip link; activation moves focus to the `#main` target) to the catalog-chosen shell E2E host file. Run the targeted vitest files and the shell E2E file — expect FAIL.

- [ ] **Step 2: Migrate the shell**

Apply D1/D2/D5 inside the listed files, and D9 for the `language.tsx` toast consumer; verify shell motion (rail glide, drawers) respects the Task 3 D4 guard. Run targeted vitest — PASS; `just test-frontend` — PASS; `just check` — PASS.

- [ ] **Step 3: E2E legs, review, commit, push**

Run: `just test-e2e-file e2e/shell/test_help_centre_e2e.py` (incl. the new skip-link assertion), `just test-e2e writing`, `just test-e2e settings` — expect PASS each (full scopes; the shell renders in both). `just test-e2e all` is deliberately not run here: Task 11 `just verify all` is the named repo-wide shell-regression gate at close, not a silently omitted one.
Reviewer checks: exactly one `<main id=main>` per rendered branch, skip link reaches it, no page renders two banner headers via the shell, D4 guard honoured on shell motion.
Commit per catalog type (`fix(web):` + `User-visible:` for the skip-link surface, else `refactor(web):` — one commit, catalog picks the single type), trailer, push after green.

### Task 6: Writing workspace seam (+ ZenMode, ribbon, chat dock)

**Files:**
- Modify: `app/capabilities/writing/web/` (EditorColumn incl. ribbon rows 3.4/3.6, WorkspaceStates, ZenMode N1, ShelfPage h1 row 3.5, StatisticsPage h1 row 3.7, narratrix/chat dock rows 6.1/6.7, LoreGraphDock route `/novels/$novelId/lore`, `BookSettings.tsx` INPUT row 4.6, `ShelfEmpty.tsx` rgba sites row 2.9) and `web/ui/` primitives only via consumption
- E2E legs: `just test-e2e writing` (full scope — all 10 files under `app/capabilities/writing/e2e/`, glob-verified at plan revision, incl. mobile/crud/continuation/unconfigured) and `just test-e2e chat` (`app/capabilities/chat/e2e/test_chat_e2e.py`; chat UI lives in writing, row 6.7)

**Interfaces:**
- Consumes: Task 4 primitives; D1 ribbon ruling, D2 h1/header pattern and ZenMode exception, D8/D9 form/toast rows for this capability.
- Produces: the writing surface on the shared pattern (one h1 rule incl. workspace states, ribbon as decided, ZenMode exception documented in DESIGN.md if D2 granted it).

- [ ] **Step 1: Failing tests** — extend writing web tests for the migrated surfaces (headings/landmarks, dialog/menu keyboard paths touched). Targeted vitest — expect FAIL.
- [ ] **Step 2: Migrate** this capability only, to Task 4 primitives and Task 3 tokens (headers per D2 pattern; forms per D8; feedback per D9). Targeted vitest — PASS; `just test-frontend` — PASS; `just check` — PASS.
- [ ] **Step 3: E2E legs, review, commit, push** — run `just test-e2e writing` and `just test-e2e chat` — expect PASS each (full scopes). Reviewer checks the chat dock leg specifically (chat has no folder of its own, row 6.7). Commit per catalog type with trailer; push after green.

### Task 7: Knowledge seam

**Files:**
- Modify: `app/capabilities/knowledge/web/` (LoreGraphPage subbar row 3.14 and h1 row 3.8, DossiersPage rows 3.9/3.14, SourcesPage rows 3.10/3.14, `dialogPrimitives.tsx` row 4.6, KnowledgeDock surfaces for route `/novels/$novelId/knowledge`)
- E2E legs: `just test-e2e knowledge` (full scope — all 10 files under `app/capabilities/knowledge/e2e/`, glob-verified at plan revision, incl. entity_create/entity_interview/evidence/knowledge_flow/embedding_generation/unconfigured)

**Interfaces:**
- Consumes: Task 4 primitives (SubBar, Input, Dialog, Empty/Error), D2, D8 rows for knowledge dialogs, D9 for the LoreGraphPage/DossiersPage toast consumers (row 4.11).
- Produces: knowledge pages on the shared subbar/header/input/dialog pattern; the no-focus dialog INPUT (row 4.6) retired into the shared Input.

- [ ] **Step 1: Failing tests** — extend knowledge web tests (subbar landmark, dialog focus, form wiring). Targeted vitest — expect FAIL.
- [ ] **Step 2: Migrate** this capability only (incl. D9 for its toast consumers). Targeted vitest — PASS; `just test-frontend` — PASS; `just check` — PASS.
- [ ] **Step 3: E2E legs, review, commit, push** — run `just test-e2e knowledge` — expect PASS (full scope). Commit per catalog type with trailer; push after green.

### Task 8: Planning seam

**Files:**
- Modify: `app/capabilities/planning/web/` (TimelinePage, StoryboardPage, CausalityPage subbars/h1 rows 3.11/3.14, `storyboardPrimitives.tsx` + `timelinePrimitives.tsx` row 4.6)
- E2E legs: `just test-e2e planning` (full scope — all 5 files under `app/capabilities/planning/e2e/`, glob-verified at plan revision, incl. drill_in/manuscript_scenes)

**Interfaces:**
- Consumes: Task 4 primitives, D2, D8 planning rows.
- Produces: planning pages on the shared pattern; both no-focus INPUT definitions retired (row 4.6).

- [ ] **Step 1: Failing tests** — extend planning web tests. Targeted vitest — expect FAIL.
- [ ] **Step 2: Migrate** this capability only. Targeted vitest — PASS; `just test-frontend` — PASS; `just check` — PASS.
- [ ] **Step 3: E2E legs, review, commit, push** — run `just test-e2e planning` — expect PASS (full scope). Commit per catalog type with trailer; push after green.

### Task 9: Settings + prompts seam

**Files:**
- Modify: `app/capabilities/settings/web/` (SettingsPage, AiRulesPage h1 row 3.12; settings INPUT variants row 4.6 as catalogued, incl. `profileForm.tsx:152` inputClass — LlmFace is setup/Task 10 and BookSettings is writing/Task 6, verified ownership) and `app/capabilities/prompts/web/` (PromptsPage h1 row 3.12)
- E2E legs: `just test-e2e settings` (full scope — all 7 files under `app/capabilities/settings/e2e/`, glob-verified at plan revision, incl. embedding_catalog/embedding_profiles/provider_models/updates/unconfigured) and `just test-e2e prompts` (`app/capabilities/prompts/e2e/test_prompts_e2e.py`)

**Interfaces:**
- Consumes: Task 4 primitives, D2 (`text-hero` h1s conformed to the pattern), D8 rows for the settings/prompts forms the catalog lists.
- Produces: settings hub, AI rules and prompts pages on the shared pattern. Two capability folders in one seam: the Task 2 catalog row must argue the lane (two folders fails the Lane B one-folder test, so this task is Lane A unless the catalog splits it into two tasks at the Phase 2 gate — if split, Tasks 9a/9b keep these exact files and legs).

- [ ] **Step 1: Failing tests** — extend settings and prompts web tests. Targeted vitest — expect FAIL.
- [ ] **Step 2: Migrate** both folders per the catalog row. Targeted vitest — PASS; `just test-frontend` — PASS; `just check` — PASS.
- [ ] **Step 3: E2E legs, review, commit, push** — run `just test-e2e settings` and `just test-e2e prompts` — expect PASS each (full scopes). Commit per catalog type with trailer; push after green.

### Task 10: Setup seam

**Files:**
- Modify: `app/capabilities/setup/web/` (WizardHeader rows 3.13/3.16, step pages' own h1s N7: WelcomePage, BasisStep, AiRulesStep, StructureStep, ConnectionStep, ProvisioningStep; `steps/connection/LlmFace.tsx` INPUT row 4.6; BasisStep rgba site row 2.9)
- E2E legs: `just test-e2e setup` (full scope — all 4 files under `app/capabilities/setup/e2e/`, glob-verified at plan revision)

**Interfaces:**
- Consumes: D2 setup ruling (WizardHeader owns the h1 or the recorded alternative), D8 form standard (LlmFace INPUT row 4.6, BasisStep `aria-invalid` row 5.10), Task 4 primitives as catalogued for the wizard.
- Produces: standalone setup on the decided header pattern with no shell chrome (row 3.13 retained as the wizard's defining trait).

- [ ] **Step 1: Failing tests** — extend setup web tests (step heading structure per D2, form wiring per D8 for LlmFace/BasisStep). Targeted vitest — expect FAIL.
- [ ] **Step 2: Migrate** this capability only. Targeted vitest — PASS; `just test-frontend` — PASS; `just check` — PASS.
- [ ] **Step 3: E2E legs, review, commit, push** — run `just test-e2e setup` — expect PASS (full scope). Commit per catalog type with trailer; push after green.

### Task 11: Whole-branch review, finishing, appendix closure

**Files:**
- Modify: `docs/superpowers/specs/2026-12-13-ui-ux-consistency-audit-design.md` (Appendix A: every row closed by seam + commit, or by a filed issue number, or by an explicit retained/non-goal verdict — no row left pointing at a future task)
- Modify: `web/lib/tokens.test.ts` (Step 2: empty/delete the Task 3 baseline allowlist; the ratchet ends as a plain zero-tolerance ban or is removed with the baseline gone). `web/` is `scripts/affected.py` SHARED surface, so this edit owes every suite — Steps 2–4 scaffold it end-to-end (edit first, gates, scoped re-review, commit) and nothing after it runs ungated or uncommitted.
- Modify: `docs/superpowers/specs/2026-12-13-ui-ux-consistency-audit-report.md` only if the whole-branch review finds an audit error

**Interfaces:**
- Consumes: Tasks 1–10 commits and their E2E/gate evidence; the uncommitted Step 1 fix-round edits (Appendix closure) that Step 4 commits.
- Produces: the closed project — spec appendix as the no-point-dropped proof, the ratchet baseline emptied and gated at zero, both closing edits committed and pushed, ready for `finishing-a-development-branch`.

- [ ] **Step 1: Whole-branch review (reviewer `zai-coding-plan/glm-5.4`)**

Reviewer reads the whole branch diff against base `8881b88ec3629fc5768c67eeb12d6e020b1434ce`: lane classes held (diff counts per task), no undecided D-item implemented, every Appendix A row closed, no gate that cannot fail, issue filing (D14) matches AGENTS rules. Work the consolidated fix round (edits stay uncommitted until Step 4); scoped re-review A→B only.
- [ ] **Step 2: Empty the ratchet baseline first, then final gates**

Edit FIRST, before any final gate: empty/delete the Task 3 baseline allowlist in `web/lib/tokens.test.ts` and assert zero remaining corpus violations including BookCover sites, fully tokenised under D11 as decided — no D11 exception remains (the ratchet ends as a plain zero-tolerance ban or is removed with the baseline gone — state which in this task's report; unused mid-project entries never gated a seam).
Then run in order: `just check` — expect PASS (incl. `check-ui-tokens` against the emptied baseline). Run: `just verify all` — expect PASS (everything; the affected-scope default is not sufficient for the closing claim, and the Step 2 edit is SHARED surface owing every suite). Run: `just test-docs` — expect PASS. Then run an ID-completeness check over spec Appendix A (every row 1.1–7.8, N1–N8, U1–U8 present exactly once with its closure recorded) and record the counts in this task's report.
- [ ] **Step 3: Scoped re-review of the closing edits**

Reviewer (`zai-coding-plan/glm-5.4`) re-reads only the diff since Step 1: the Step 2 `tokens.test.ts` edit plus the Appendix closure edits from the Step 1 fix round — one scoped re-review A→B, no whole-branch re-read. If it finds anything: work the fix round, then re-run only the gate covering the fixed path (`just check` for the tokens edit, `just test-docs` for prose) and read its output; re-run `just verify all` only if a fix touches beyond those paths.
- [ ] **Step 4: Commit the closing edits and push**

Two commits, each ending with the trailer via `git commit --trailer`, nothing committed before Step 3 is green: (1) `chore(docs): close audit appendix at branch end` (the spec Appendix closure edits); (2) `test(web): empty ratchet baseline at zero violations` (the `tokens.test.ts` edit — hidden `test` type, test-file change with no user-visible line). Push to `narrare` / `feat/ui-ux-audit-and-remediation-scope` after green, before Step 5, so the remote branch carries the closing commits.
- [ ] **Step 5: Finish the branch**

Follow `finishing-a-development-branch`: merge landing on `main` as a merge commit, PR title in plain language (never conventional, never naming the programme), commits unchanged. No `--no-verify`, no force push at any point.


## Self-Review

- Spec coverage: Intent/goals/non-goals → Global Constraints + Task 1 scope; constraints (nine rules, lanes, Stitch/DESIGN.md/globals.css/tokens gate, governance budget) → Global Constraints and Tasks 2–3; Approaches (Weg 1 chosen, 2/3 rejected) → Architecture; Current state → Task 1 consumes Appendix A verbatim and strikes what the browser contradicts; Method Phase 1 → Task 1, Phase 2 + STOP gate → Task 2, Phase 3 prevention order → Tasks 3–4 before seams 5–10; provisional seams → Tasks 3–10 one-to-one (forms/toast cross-cutting inside Tasks 4–10, as the spec states). D-items, by consuming task (each verified present inside Tasks 1–11, not only in Global Constraints/Self-Review): D1 Task 5 (+ Task 6 ribbon), D2 Tasks 5–10, D3 Tasks 3–4 (seams 5–10 inherit the minimum through the Task 4 primitives — no D3 tag there, a wording choice stated here rather than tags added), D4 Task 3 guard + Task 5 consumption, D5 Task 3 norm + Task 5 element (Lane A), D6 Task 4 primitives + Task 3 unconditional dedup (Lane A with dedup), D7/D10/D11/D15 Task 3, D8 Task 4 + Tasks 6–10 (Task 5 excluded: its Files contain no form-field migration — `language.tsx` is touched for its toast consumer only), D9 Task 4 + Task 5 (`language.tsx` consumer) + Task 6 (workspace inline states) + Task 7 (LoreGraph/Dossiers consumers, row 4.11; Tasks 8–10 excluded: no toast consumers in those trees at plan revision, grep-verified), D12 Task 2 placement table + NEEDS-APPROVAL record, Task 3 `just check` wiring, and axe promotions owned by Task 3 and Task 5 per the Task 2 catalog allocation (Tasks 6–10 execute catalog rows without a D12 tag where the catalog assigns them a promotion), D13 Task 1 Step 3 (no Stitch pixel diff), D14 Task 2. U1–U8 → Task 1 steps (U5 explicit non-goal); verification summary → Task 11 Step 2.
- Step scan: every task has checkbox steps with exact commands and expected outcomes; audit/research tasks (1–2) use checklists and commands, implementation tasks use failing-test-first steps; no transcribed code bodies (signatures and values are consumed from the spec/catalog by interface, per the plan's proportion rule).
- Type/name consistency: primitive and token names are consumed from Task 2/3 records rather than invented here, so downstream tasks cannot drift from upstream signatures. E2E legs are full capability scopes (`just test-e2e <capability>`, scope resolver verified in `scripts/e2e_run.py`) plus the shell-level file — no enumerated subset list can drift from the tree (all capability `e2e/` inventories were glob-verified at plan revision: writing 10, knowledge 10, planning 5, settings 7, prompts 1, setup 4, chat 1, shell 1).
- Gate ordering: token-definition gates land in Task 3 Steps 1–2; corpus call-site enforcement is the Step 3 ratchet (upper-bound only during Tasks 3–10 — fails only on violations beyond the Task 1 baseline, cleaning a site never fails a seam and never touches `tokens.test.ts` from a capability seam; Task 11 empties/deletes the allowlist and asserts zero including BookCover, fully tokenised under D11 with no exception) — no step expects a corpus-wide call-site ban to pass before the migrations that remove the sites.
- Review Focus ownership: overflow/breakpoints → Task 1 matrix + each seam's full-scope E2E; focus/landmarks/skip-link → Reviewer checks in Tasks 1, 4, 5 (skip-link reachability assertion in Task 5 Step 1/3); primitive-without-leg → per-task full-scope E2E steps and Lane A re-route rule; vacuous gates → Task 3 can-fail proofs (Steps 1 and 3) and Task 11 review; dialog trap/keyboard → Task 4 Step 1 tests before Tasks 5–10 migration.
- Proportion: the plan describes check steps, signatures and commands, not code bodies; file lists name seams, the catalog (Task 2) owns exact per-file estimates.
