# UI/UX Consistency Audit — Phase 1 Evidence Report

**Date:** 2026-12-13
**Base:** `b775e915e9c9ff54bbe1b7a30749179bf1417d9d` (descendant of spec base `8881b88ec3629fc5768c67eeb12d6e020b1434ce`; docs-only diff between them)
**Branch:** `feat/ui-ux-audit-and-remediation-scope`
**Spec consumed:** `docs/superpowers/specs/2026-12-13-ui-ux-consistency-audit-design.md` Appendix A (rows 1.1–7.8, N1–N8, U1–U8). This report reconciles every row against browser evidence and stated-method recounts. Verdicts: **confirmed** / **amended** (claim stands with corrected numbers, scope or wording) / **struck** (evidence contradicts the claim). Task 2 consumes this report verbatim; nothing enters the remediation catalog without an entry here.

## 1. Baseline (Step 1, U1 / row 7.8)

- `git remote`: `narrare` → `https://github.com/jmerifjKriwe/narrare.git` (fetch/push) — as expected.
- `git rev-parse HEAD`: `b775e915e9c9ff54bbe1b7a30749179bf1417d9d` — recorded descendant of `8881b88`, as briefed.
Baseline outputs verbatim from the gates log (`gates-baseline.log`, kept in scratch evidence; command lines are the justfile recipes):

- `just test-docs` → `uv run pytest --noconftest scripts/tests/test_doc_paths.py app/kernel/tests/test_screenshot_assets.py app/kernel/tests/test_feature_inventory.py -q` → `873 passed in 1.89s`, `EXIT_TEST_DOCS=0` (coordinator BASE baseline was 867; +6 from the spec/plan documents added since).
- `just check` → `All checks passed!` (ruff), `673 files already formatted` (ruff format), `Checked 344 files in 1756ms. No fixes applied.` (biome), `0 errors, 0 warnings, 0 informations` (pyright; `tsc --noEmit` clean between), `brand: 4 SVGs and 5 PNGs match the generator`, design-tokens check clean, `EXIT_CHECK=0`.
- `just test-frontend` → `Test Files  132 passed (132)`, `Tests  2757 passed (2757)`, `EXIT_TEST_FRONTEND=0` (162.98s).
- Final `just test-docs` **with this report in the tree: 876 passed** — this is the with-report final count, distinct from the 873 baseline above (873 + 3 tests added by the spec/plan/report documents); it was re-run identically at the end of each fix round (command and output quoted in the task report's fix sections).

All three gates ran under `openchamber-heavy run audit-gates` (one claim, sequential) and their outputs were read. **U1 is closed: every baseline gate passes on this BASE.** Row 7.8's "unknown" is struck as a statement of fact and replaced by these counts.

Setup notes (recorded deviations, no silent skips):

- This worktree had no `.env` and no `web/node_modules`. `just dev-setup` ran once under a heavy claim: `.env` copied from `.env.example`, `uv sync` OK, `pnpm install` OK (359 packages), pre-commit hooks installed. It then **failed at `dev-services`**: docker could not bind ports 5432/5433 because another session's Postgres containers (`fix-scene-conflict-*`) already hold them, and the compose project name derives from the worktree directory (`ui-ux-audit`), so this worktree's containers cannot reuse theirs by name. Node warning recorded: `.nvmrc` names Node 26, the machine runs v24.16.0; setup proceeded on Node 24 (pnpm install and all gates passed).
- Remedy, within "exactly one stack": the audit stack ran its own Postgres via the compose port knobs (`NARRE_DEV_DB_PORT=55432`, `NARRE_TEST_DB_PORT=55433` in `docker-compose.dev.yml`), project `ui-ux-audit`, container `ui-ux-audit-postgres-1`, database `narrare_v2_dev` initialised with `just db-init` (alembic to head `bed4cdecd2b1`). API+web were served by a single `just dev` supervisor (dev-services with the overridden ports, `dev-api` on 8000, `dev-web` on 3100), started and killed by the drive scripts only — ports 8000/3100 were verified free before every start, and only processes the drive started were signalled (process-group TERM to the supervisor). **The stack that served the audit is that isolated `just dev` stack; no other session's stack or database was used or modified.**

## 2. Method (R-A … R-E rulings as executed)

- **R-A axe method (deviation recorded):** `app/kernel/testing/a11y.py::assert_accessible` is an E2E-harness helper (pytest + Playwright `Page`); it cannot run outside a pytest E2E leg. The audit therefore used option (ii): a scratch Playwright script under `/tmp/opencode/` implementing the **same run configuration** — inject `web/node_modules/axe-core/axe.min.js`, `axe.run(document.body, {runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}})` (a11y.py `_AXE_RUN`). **Deviation:** the `contrast_exempt_selector` exemption logic was *not* reused (no exemption on any cell). The only exemption in the tree is ZenMode's `DIM_EXEMPT` (`app/capabilities/writing/e2e/test_zen_e2e.py:152,170,182,355`), whose stale-exemption guard therefore could not be exercised here; ZenMode axe colour-contrast nodes on the dimmed feature are reported verbatim and read against that named exemption in §6. Every browser cell's axe verdict comes from this stated method; E2E-harness legs were not re-run as audit cells (their inventory is §7/U7).
- **R-B seed data (recorded seeding; creation account corrected in fix round 1):** the fresh audit database seeded nothing. Setup completion was achieved by genuine wizard click-through (Welcome → Basis → Structure → AI-Rules → Connection no-AI confirm dialog → Provisioning → finish link), creating book "Audit Roman" (novel id in §4) with zero chapters; "Kapitel 1" and the first scene were then created through the workspace's own controls ("+ Erstes Kapitel anlegen", "+ Szene 1 anlegen"). No API back-doors, no fabricated rows. **Correction:** the original drive's Phase A visited `/setup/provisioning` at the first (desktop-light) combo, and that visit itself completed setup in the database (ProvisioningStep side effect), silently redirecting the remaining 24 setup combo cells to `/` — those 24 redirected records (plus the 6 desktop-light Phase-A records superseded by fix1; 30 excluded Phase-A records total) are excluded from all counts (§4.6) and the setup matrix was re-driven pre-completion on a fresh DB, provisioning per-combo on separate fresh DBs, with completion re-done by click-through (fix-post). Cells that remained unreachable are marked **BLOCKED-DATA** with the exact missing prerequisite (§4.5/§10).
- **R-C heavy resources:** every gate run, dev-stack start and browser drive ran as one `openchamber-heavy run` claim at a time; scratch scripts, screenshots and logs live only under `/tmp/opencode/ui-ux-audit-evidence/` and `/tmp/opencode/ui-ux-audit-evidence-fix1/` (fix round 1). The single in-tree artifact of this task is this report.
- **R-D gate failures:** none at baseline (§1). The setup failure is quoted above; the audit continued on the isolated stack rather than skipping Step 4.
- **R-E scope:** no product code and no spec/plan edits in this task. Appendix A reconciliation is asserted in §6 of this report only.
- **Themes:** light = Playwright `color_scheme='light'`, dark = `color_scheme='dark'` (system). On the fresh database the server theme row is `null`, so boot adopts "system" (`web/lib/theme.ts::adoptServerTheme`, `web/routes/__root.tsx:70`); `data-theme` stays unset and `light-dark()` resolves from the emulated scheme. Each cell records `dataTheme`/`schemeDark` proof. The app's own appearance toggle (IconRail "Erscheinungsbild: System. Wechseln zu Hell.") was observed but not used to persist a server theme, so no cell depends on a mutated settings row.
- **Viewports:** `desktop1440` (≥1280 band), `laptop1100` (1024–1279 band), `tablet800` (<1024 band), `floor320` (320px editor floor) × light, plus `desktop1440` × dark — 5 combos per route (§4).
- **Targets:** every visible interactive element (`a[href],button,input,select,textarea,[role=button|menuitem|radio|checkbox|switch]`) measured by `getBoundingClientRect`; sub-24px counts in either dimension are reported (24px = WCAG 2.5.8 AA floor, the D3 candidate minimum). **Focus order:** 14 Tab presses from page top on the desktop-light pass of every route cell; first stops tabled in §4. **Overflow:** `documentElement.scrollWidth`/`body.scrollWidth` vs `innerWidth`, plus elements crossing the right viewport edge.

## 3. Web Interface Guidelines (Step 3) and conflicts

Fresh fetch at execution time (skill source, not a vendored copy):

- Source: `.agents/skills/web-design-guidelines/SKILL.md` → `https://raw.githubusercontent.com/vercel-labs/web-interface-guidelines/main/command.md`
- Retrieved: 2026-12-13T16:50:23+00:00, 191 lines, sha256 `d246b026f4f29b5823a9cc857f9edf3d2507002e055e32040cadeaf3b38e0234` (saved as scratch evidence `wig-command.md`).

WIG was applied as the code-level checklist beside the browser evidence. Where WIG and DESIGN.md conflict, DESIGN.md governs for now and the conflict is catalogued for Task 2 under the relevant owner decision (not D13; no Stitch pixel diff was performed):

| # | WIG rule | Narrare today (evidence) | Catalog under |
|---|---|---|---|
| W1 | Headings/buttons Title Case (Chicago) | German UI uses sentence case throughout (e.g. h1 "Das Bücherregal", buttons "Neues Buch anlegen"); DESIGN.md silent on casing | D2 |
| W2 | Specific button labels ("Save API Key" not "Continue") | Wizard continues are generic "Weiter" / "Weiter zu Schritt N — …"; DESIGN.md §Buttons specifies heights/colours, not labels | D6 |
| W3 | Placeholders end with `…` and show a pattern | Basis title placeholder ends with three dots: "z. B. Der Klang des Eises..." (seen live, §4 setup cells) | D8 |
| W4 | Inputs need `autocomplete` and a meaningful `name` | `autocomplete=` occurs **0 times** in `web/` + capability tsx; inputs carry `id`s but no `name` (only `dramaticFormSelect` forwards a name prop) | D8 |
| W5 | Never `transition: all` | Tailwind `transition-all` ×73 in tsx (0 in `globals.css`); DESIGN.md silent | D6 |
| W6 | Modals/drawers `overscroll-behavior: contain`; `touch-action: manipulation`; intentional tap highlight | `overscroll` 0 hits, `touch-action` 0 hits corpus-wide; DESIGN.md silent | D6 |
| W7 | Full-bleed layouts need `env(safe-area-inset-*)` | 0 hits corpus-wide; DESIGN.md silent | D6 |
| W8 | Submit stays enabled until request starts; spinner during request; focus first error on submit | Wizard continues are *disabled* until valid (probe dumps §4) — direct tension with WIG; DESIGN.md silent on submit-state policy | D8 |
| W9 | Errors inline next to fields; focus first error on submit | Mixed: BasisStep wires invalid+error-described-by; GoalSetter drops the description on error (§8) | D8 |
| W10 | `…` not `...`; loading states end with `…` | Basis placeholder (W3) is the visible counterexample; loading copy goes through i18n (`shell.loading`) | D8 |
| — | WIG sets **no pixel touch minimum** (only checkbox/radio single-hit-target) | D3's 24/32/40px question is *not* settled by WIG; §4 measurements are the evidence | D3 (unchanged) |
| — | WIG: honour `prefers-reduced-motion`; skip link; visible `focus-visible` rings; icon buttons need `aria-label`; `<button>` for actions | Align with rows 5.1/5.12/5.13 and D2/D4/D5 — no conflict; §4 tests them | D2/D4/D5 |
| — | WIG: `color-scheme: dark` on `<html>` in dark theme | App always sets `color-scheme: light dark` with `light-dark()` pairs — a superset mechanism, no outcome conflict | none |

Code-level WIG greps (stated patterns over `web app/capabilities`): `transition-all` ×73 (tsx), `overscroll` ×0, `touch-action` ×0, `safe-area-inset` ×0, `autocomplete=` ×0, `Intl.DateTimeFormat` ×10 (date formatting centralised, no conflict found), `prefers-reduced-motion` ×0 (§6 row 5.12). `outline-none` appears on 24 non-test tsx lines — in sampled cases paired with a `focus:`/`focus-visible:` ring replacement (the FOCUS string, §5.4); the one documented bare exception is the editor's `.ProseMirror:focus` (row 5.2).
## 4. Browser matrix (Step 4, U2/U4)

Corrected in fix rounds 1-2: the original Phase-A setup pass visited `/setup/provisioning` at the first combo, and that visit itself completed setup in the database, silently redirecting the other 24 setup combo cells to `/`. Those 24 redirected records (plus 6 desktop-light Phase-A records superseded by fix1; 30 excluded total, §4.6) are excluded (§4.6). Setup routes were re-driven on a fresh DB before any provisioning visit, provisioning per-combo on separate fresh DBs, and completion redone by genuine wizard click-through. Post-setup route cells from the original drive were on-route and are retained.

### 4.1 Matrix as planned vs driven (corrected arithmetic)

Planned route grid: 21 routes x 5 combos = **105 distinct route-combo cells**. Driven on the correct route: setup 30/30 (25 pre-completion cells + 5 provisioning cells, each combo on its own fresh database because a provisioning visit completes setup) and post-setup 75/75 distinct cells — **105/105 distinct cells**, recorded as 106 route-combo records because the natural workspace-empty desktop state is one extra record (§4.4). Dialog/menu/state cells are in §4.4; the single final BLOCKED-DATA cell is in §4.5.

### 4.2 Per-route evidence (desktop1440-light pass)

`<header>` raw count and ARIA **banner** count are separate columns (HTML-AAM: a header inside article/aside/main/nav/section content is generic, not a banner). Banner counts: setup routes from the fix1 collect, post-setup routes from the fix-post banner pass. `minW`/`minH` are independent minima (usually different elements); the worst-target column names the single smallest element by area. Overflow column lists elements crossing the right viewport edge; `docSW` is the page-level scroll width (equal to vw everywhere except the one cell marked in §4.3).

| Route cell | Final URL path | h1 | h2 (count: first) | header raw / banner | main | overflowEls | targets n / under 24px | minW / minH (independent minima) | worst target | axe |
|---|---|---|---|---|---|---|---|---|---|---|
| setup-welcome@desktop1440-light | /setup | Tritt ein. Dein ungeschriebenes Werk wartet. | 3: Neues Werk aufschlagen | 1 / 0 | main | none | 10 / 6 | 27px (Français) / 17px (Wie Narrare arbeitet (Kontext-Handbuch)) | Français (button) 27x21px, fix collect | clean |
| setup-basis@desktop1440-light | /setup/basis | Wie möchtest du dein literarisches Werk beginnen? | 2: Unbeschriebenes Manuskript konfigurieren | 1 / 0 | main | none | 17 / 3 | 31px (Français) / 21px (Deutsch) | Français (button) 31x21px, fix collect | clean |
| setup-structure@desktop1440-light | /setup/structure | Dramaturgisches Gerüst & Erzählarchitektur | 2: Autoren-Typologie (Mental Model) | 2 / 0 | main | none | 16 / 4 | 31px (Français) / 8px (Zielumfang Manuskript) | Français (button) 31x21px, fix collect | clean |
| setup-ai-rules@desktop1440-light | /setup/ai-rules | Wie soll dein KI-Partner mit dir arbeiten? | 2: KI-Rolle & Interaktionsgrad | 2 / 0 | main | none | 13 / 3 | 31px (Français) / 21px (Deutsch) | Français (button) 31x21px, fix collect | clean |
| setup-connection@desktop1440-light | /setup/connection | Sprachmodell und Einbettung verbinden | 2: Sprachmodell | 2 / 0 | main | none | 27 / 10 | 16px (role=radio indicator div (owner not recorded in cell JSON)) / 16px (role=radio indicator div (owner not recorded in cell JSON)) | role=radio indicator div (owner not recorded in cell JSON) (div) 16x16px, fix collect | clean |
| setup-provisioning@desktop1440-light | /setup/provisioning | Dein Atelier für „Audit Roman“ wird gebunden. | 0: (none) | 1 / 0 | main | none | 11 / 3 | 31px (Français) / 21px (Deutsch) | Français (button) 31x21px, fix collect | clean |
| shelf@desktop1440-light | / | Das Bücherregal | 1: Audit Roman | 1 / 1 | main | none | 23 / 2 | 28px / 17px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Atelier (a) 38x17px, smallest-area element, original collect | clean |
| workspace@desktop1440-light | /novels/26b06e74-46bb-4ad1-9023-47c7c162409a | Erste Szene starten | 2: Audit Roman | 1 / 1 | main | none | 28 / 7 | 14px / 14px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Kapitel 1 einklappen (button) 14x14px, smallest-area element, original collect | clean |
| knowledge-dock-wissen@desktop1440-light | /novels/26b06e74-46bb-4ad1-9023-47c7c162409a/knowledge | Erste Szene starten | 2: Audit Roman | 1 / 1 | main | none | 30 / 7 | 14px / 14px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Kapitel 1 einklappen (button) 14x14px, smallest-area element, original collect | clean |
| lore-dock@desktop1440-light | /novels/26b06e74-46bb-4ad1-9023-47c7c162409a/lore | Erste Szene starten | 2: Audit Roman | 1 / 1 | main | none | 30 / 7 | 14px / 14px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Kapitel 1 einklappen (button) 14x14px, smallest-area element, original collect | clean |
| narratrix-dock@desktop1440-light | /novels/26b06e74-46bb-4ad1-9023-47c7c162409a/narratrix | Erste Szene starten | 3: Audit Roman | 1 / 1 | main | none | 32 / 7 | 14px / 14px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Kapitel 1 einklappen (button) 14x14px, smallest-area element, original collect | clean |
| statistics@desktop1440-light | /statistics | Statistiken | 1: Tagesverlauf (30 Tage) | 1 / 1 | main | none | 18 / 1 | 36px / 17px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Atelier (a) 38x17px, smallest-area element, original collect | clean |
| knowledge-graph@desktop1440-light | /novels/26b06e74-46bb-4ad1-9023-47c7c162409a/knowledge/graph | (none) | 0: (none) | 1 / 1 | main | none | 20 / 2 | 36px / 17px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Atelier (a) 38x17px, smallest-area element, original collect | clean |
| knowledge-dossiers@desktop1440-light | /novels/26b06e74-46bb-4ad1-9023-47c7c162409a/knowledge/dossiers | (none) | 0: (none) | 1 / 1 | main | none | 25 / 1 | 36px / 17px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Atelier (a) 38x17px, smallest-area element, original collect | clean |
| knowledge-sources@desktop1440-light | /novels/26b06e74-46bb-4ad1-9023-47c7c162409a/knowledge/sources | Quellen & Recherche | 3: Semantische Suche über Textpassagen | 2 / 1 | main | none | 20 / 2 | 36px / 17px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Atelier (a) 38x17px, smallest-area element, original collect | clean |
| planning-timeline@desktop1440-light | /novels/26b06e74-46bb-4ad1-9023-47c7c162409a/planning/timeline | (none) | 0: (none) | 1 / 1 | main | none | 20 / 4 | 36px / 17px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Atelier (a) 38x17px, smallest-area element, original collect | clean |
| planning-storyboard@desktop1440-light | /novels/26b06e74-46bb-4ad1-9023-47c7c162409a/planning/storyboard | (none) | 0: (none) | 1 / 1 | main | none | 22 / 7 | 36px / 17px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Atelier (a) 38x17px, smallest-area element, original collect | clean |
| planning-causality@desktop1440-light | /novels/26b06e74-46bb-4ad1-9023-47c7c162409a/planning/causality | (none) | 0: (none) | 1 / 1 | main | none | 18 / 1 | 36px / 17px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Atelier (a) 38x17px, smallest-area element, original collect | clean |
| settings@desktop1440-light | /settings | Atelier-Einstellungen | 4: Sprache & Erscheinungsbild | 2 / 1 | main | none | 43 / 19 | 1px / 1px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Deutsch (input) 1x1px, smallest-area element, original collect | clean |
| settings-ai-rules@desktop1440-light | /settings/ai-regeln | KI-Regeln & Modell-Architektur | 5: 1. Provider & Schnittstellen | 2 / 1 | main | 6 els, max right 1604px vs vw 1440px | 51 / 5 | 16px / 16px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | on (input) 16x16px, smallest-area element, original collect | clean |
| settings-prompts@desktop1440-light | /settings/prompts | KI-Prompts anpassen | 2: Prompt-Katalog | 2 / 1 | main | none | 38 / 1 | 36px / 17px (independent scalar minima; owners not recorded in original collect — see worst target for the smallest element) | Atelier (a) 38x17px, smallest-area element, original collect | clean |

Two-`<main>` check: every valid route-combo record above renders exactly one `<main id=main>` (106/106 records; §4.6). Zero-main captures exist only in loading/error records itemised in §4.4.

### 4.3 Viewport/theme deviations (per route, vs desktop-light)

A row appears when a combo differs from desktop-light by any of: overflowEls non-empty, sub-24px count differs, or docSW differs from vw. Dark proof: all 21 dark-combo cells record schemeDark=true with dataTheme unset (system adoption on a null server theme row, §2); light cells record schemeDark=false (verified over merged JSONs, §4.6).

| Cell | overflowEls | docSW vs vw | axe (vs desktop-light) | targets under 24px (desktop -> this) |
|---|---|---|---|---|
| setup-welcome@tablet800-light | 2 els, max right 807px vs vw 800px | docSW 800 vs vw 800 | same: clean | 6 -> 6 of 10 |
| setup-welcome@floor320-light | 2 els, max right 327px vs vw 320px | docSW 320 vs vw 320 | same: clean | 6 -> 5 of 10 |
| setup-connection@tablet800-light | none | docSW 800 vs vw 800 | same: clean | 10 -> 9 of 27 |
| setup-connection@floor320-light | 1 els, max right 326px vs vw 320px | docSW 326 vs vw 320 **page-level horizontal scroll** | same: clean | 10 -> 7 of 24 |
| workspace@tablet800-light | none | docSW 800 vs vw 800 | same: clean | 7 -> 1 of 9 |
| workspace@floor320-light | none | docSW 320 vs vw 320 | same: clean | 7 -> 0 of 7 |
| knowledge-dock-wissen@tablet800-light | none | docSW 800 vs vw 800 | same: clean | 7 -> 1 of 9 |
| knowledge-dock-wissen@floor320-light | none | docSW 320 vs vw 320 | same: clean | 7 -> 0 of 7 |
| lore-dock@tablet800-light | none | docSW 800 vs vw 800 | same: clean | 7 -> 1 of 9 |
| lore-dock@floor320-light | none | docSW 320 vs vw 320 | same: clean | 7 -> 0 of 7 |
| narratrix-dock@tablet800-light | none | docSW 800 vs vw 800 | same: clean | 7 -> 1 of 9 |
| narratrix-dock@floor320-light | none | docSW 320 vs vw 320 | same: clean | 7 -> 0 of 7 |
| statistics@laptop1100-light | none | docSW 1100 vs vw 1100 | same: clean | 1 -> 2 of 18 |
| statistics@tablet800-light | none | docSW 800 vs vw 800 | same: clean | 1 -> 2 of 11 |
| statistics@floor320-light | none | docSW 320 vs vw 320 | same: clean | 1 -> 2 of 10 |
| knowledge-graph@floor320-light | none | docSW 320 vs vw 320 | same: clean | 2 -> 1 of 11 |
| knowledge-dossiers@floor320-light | none | docSW 320 vs vw 320 | same: clean | 1 -> 0 of 16 |
| knowledge-sources@floor320-light | none | docSW 320 vs vw 320 | same: clean | 2 -> 1 of 11 |
| planning-timeline@floor320-light | none | docSW 320 vs vw 320 | same: clean | 4 -> 3 of 11 |
| planning-storyboard@floor320-light | none | docSW 320 vs vw 320 | same: clean | 7 -> 6 of 13 |
| planning-causality@floor320-light | none | docSW 320 vs vw 320 | same: clean | 1 -> 0 of 9 |
| settings@floor320-light | 3 els, max right 374px vs vw 320px | docSW 320 vs vw 320 | same: clean | 19 -> 18 of 35 |
| settings-ai-rules@desktop1440-dark | 6 els, max right 1604px vs vw 1440px | docSW 1440 vs vw 1440 | same: clean | 5 -> 5 of 51 |
| settings-ai-rules@laptop1100-light | 6 els, max right 1396px vs vw 1100px | docSW 1100 vs vw 1100 | same: clean | 5 -> 5 of 51 |
| settings-ai-rules@tablet800-light | none | docSW 800 vs vw 800 | same: clean | 5 -> 4 of 44 |
| settings-ai-rules@floor320-light | 6 els, max right 374px vs vw 320px | docSW 320 vs vw 320 | same: clean | 5 -> 4 of 43 |
| settings-prompts@floor320-light | 6 els, max right 374px vs vw 320px | docSW 320 vs vw 320 | same: clean | 1 -> 1 of 30 |

27 deviation rows. Cells not listed match desktop-light on overflowEls, docSW and sub-24px count. Overflow categories across valid route cells: **9 cells with overflowEls** (6 settings-family + 3 setup), of which **exactly 1** also scrolls the page itself (setup-connection@floor320-light, docSW 326 vs vw 320, span “Empfohlen” at right 326px); the other 8 have docSW == vw (content clipped in overflow containers). Dialog/state overflow cells are separate and listed in §4.4 and appendix row 5.8 (§6).

Worst single targets overall (distinct smallest elements by area across all route cells):

- Deutsch (input) 1x1px — e.g. `settings@desktop1440-light`
- Kapitel 1 einklappen (button) 14x14px — e.g. `workspace@desktop1440-light`
- on (input) 13x16px — e.g. `setup-connection@floor320-light`
- Tagesziel anpassen (button) 16x16px — e.g. `workspace-empty@desktop1440-light`
- on (input) 16x16px — e.g. `settings-ai-rules@desktop1440-light`
- role=radio indicator div (owner not recorded in cell JSON) (div) 16x16px — e.g. `setup-connection@desktop1440-light`
- Français (button) 27x21px — e.g. `setup-welcome@desktop1440-light`
- Atelier (a) 38x17px — e.g. `shelf@desktop1440-light`
- Français (button) 31x21px — e.g. `setup-basis@desktop1440-light`
- Alle (button) 42x21px — e.g. `planning-timeline@floor320-light`
- Modell im Katalog wählen (a) 149x17px — e.g. `knowledge-sources@floor320-light`
- Entitäten durchsuchen (input) 160x17px — e.g. `knowledge-graph@floor320-light`

Focus order (14 Tab presses on desktop-light passes): first-stop distribution over 22 walked cells: a/Atelier x16, a/Projekt-Basis & Vorlage x4, button/Deutsch x2. No first stop is a skip link (none exists, §5.5 row 5.13).

### 4.4 Dialogs, menus and state cells (deduplicated)

| Cell | Final status | Trigger | Evidence |
|---|---|---|---|
| dialog-setup-noai-confirm | driven (shared AiOffDialog via ConnectionStep) | Ohne KI fortfahren button | Dialog opened with heading “Ohne KI fortfahren?” and buttons Zurück, Weiter. Axe clean. Does not continue the wizard. |
| dialog-ai-off-settings | driven | settings: KI wieder einschalten, then master switch off | Einschalten clicked “KI wieder einschalten”; switch then showed checked with label “KI ausschalten”; clicking the master switch (no aria-label recorded on the switch element; click succeeded) opened the shared AiOffDialog titled “Ohne KI fortfahren?”. Overflow: 8 els, max right 1604px vs vw 1440px. Axe clean. |
| state-palette-interim | driven-interim (intentional, not blocked) | measured TopBar search chip | Search chip disabled: yes; label “Suchen Ctrl+K”; note text “Befehlspalette kommt später”. INTERIM #882 (TopBar.tsx:19-21) — no palette dialog exists in this wave. Axe clean. |
| dialog-newbook | driven | Neues Buch anlegen button | Dialog visible: “ATELIER • SCHNELLSTART”. Header elements raw 2, ARIA banner 1. Axe clean. |
| dialog-booksettings | driven | Buch-Einstellungen button | Dialog visible: “Buch-Einstellungen”. Header elements raw 2, ARIA banner 1. Axe clean. |
| dialog-helpcentre | driven | Hilfe button | Help Centre dialog visible; dialogs at collect: 1, menus at collect: 0. Axe clean. |
| menu-shelf-quickmenu | driven | Projekt-Optionen button | quick menu/dialog visible at collect; dialogs at collect: 1, menus at collect: 0. Axe clean. |
| menu-language | driven | Sprache chip | language menu visible; dialogs at collect: 0, menus at collect: 1. Axe clean. |
| menu-topbar-user | driven | Benutzerprofil button | user menu visible; dialogs at collect: 0, menus at collect: 1. Axe clean. |
| state-shelf-search-filtered | driven | shelf search input typed “Audit” | shelf filtered state; dialogs at collect: 0, menus at collect: 0. Axe clean. |
| menu-tree | driven (collect-time dialog; later re-check raced auto-close) | Kapitel-Optionen button | Tree-row candidates included “Kapitel-Optionen”; at collect the dialog “Kapitel-Optionen” was present. Axe clean. |
| menu-iconrail-bookswitcher | driven (collect-time menu; later re-check raced auto-close) | Aktives Buch rail button | At collect one menu was present (menus value 1). Axe clean. |
| state-zenmode | driven | ribbon Fokus (F9) button after scene creation | fix-post zen: header elements raw 3, ARIA banner 1, h1 “Kapitel 1 — Unbenanntes Kapitel”, editor present. retry2 zen: raw headers 3, editorProbe hasEditor yes, below-24 targets 3. Axe clean in both (no exemption used). |
| dialog-goalsetter-invalid-retry2 | driven | Tagesziel dialog: type abc, click Speichern | After submit: aria-invalid yes; aria-describedby dropped (no value); error alert text “Das Ziel muss eine ganze Zahl zwischen 1 und 2.147.483.647 sein.” has no id (alert id absent). Axe clean. |
| setup-basis-whitespace-error | driven | fill spaces into basis title, then Tab | aria-invalid: true; aria-describedby present and its target element exists: yes. Error wiring works (contrast GoalSetter). Axe clean. |
| setup-provisioning-complete-clickthrough | driven | genuine wizard click-through on fresh DB | Reached provisioning heading “Dein Atelier für „Audit Roman“ wird gebunden.” at /setup/provisioning after clicking through every step. Axe clean. |
| state-error-settings-fix | driven | abort /api/settings**; waited for page h1/error face | settings error face appeared in 907ms with alert “Die Einstellungen sind gerade nicht erreichbar.” (see fix-loading JSON faceProbe). Mains: exactly one main. Axe: clean. |
| state-loading-editor-fix2 | driven | delay /api/writing/** 6s; waited WorkspaceLoading face | WorkspaceLoading face (role=status, sr-only h1) appeared in 1414ms. Mains: exactly one main. Axe: clean. |
| state-error-workspace-fix2 | driven | abort /api/writing/**; waited WorkspaceStates alert | error face appeared in 1418ms; axe 1 serious color-contrast violation (verbatim in §4.6). Mains: exactly one main. Axe: 1 serious violation (§4.6 verbatim). |
| state-loading-editor-fix | superseded | delay all /api/** 6s; waited shell-boot/status | superseded by fix2 writing-only delay; all-API delay starved the boot before the workspace face could render. Mains: no main element. |
| state-error-workspace-fix | superseded | abort /api/novels/** (wrong pattern); waited alert | wrong abort pattern (workspace API is /api/writing/**): page settled to the normal editor, no error face — superseded by fix2. Mains: exactly one main. |
| state-loading-route-fix | settled-not-loading-evidence | delay all /api/** then navigate to /statistics | shell-route-loading never observed in 9s; page settled to Statistiken (one main) after the delay. Mains: exactly one main. |
| state-loading-route-fix2 | settled-not-loading-evidence | delay /api/writing/** then navigate to /statistics | shell-route-loading never observed in 10s; page settled to Statistiken (one main). Mains: exactly one main. |
| state-loading-shelf-boot-fix | observed-blank | delay all /api/** 6s; waited shell-boot 9s | blank page throughout the wait: no main, no h1 (dev-stack first-paint caveat, §10). Mains: no main element. |
| state-error-shelf-fix | observed-blank | abort all /api/**; waited h1 15s | blank page throughout: no h1, no main within 15s (settings retries pending; dev-stack caveat). Mains: no main element. |
| workspace-empty@desktop1440-light | driven (natural empty-book state) | direct route before chapter creation | h1 “Ein unbeschriebenes Werk”; one main. Axe clean. |

Superseded records (kept in JSON, excluded from totals in §4.6): original state-zenmode + retry (no Zen door in empty-chapter state), goalsetter original + blur-only retry (replaced by submit retry2), original loading/error cells (sync-sleep handler, blank captures), and the 30 excluded Phase-A setup records (24 redirected to /, 6 desktop-light on-route superseded by fix1).

### 4.5 BLOCKED-DATA (final)

- `dialog-releasenotes` — **BLOCKED-DATA**: the sole ReleaseNotesDialog mount is UpdateBanner (`UpdateBanner.tsx:126`, rendered when `dialogOpen` on an available update); HelpCentre has no release-notes entry (28 topics enumerated in evidence). Prerequisite: update-check state presenting a newer release. Not driven in any drive.
- No other final BLOCKED-DATA cells. The command palette is driven-interim by design (§4.4), AiOffDialog is driven on both paths (§4.4), and ZenMode is driven (§4.4).

### 4.6 Axe totals, mains arithmetic, dark proof (category breakdown)

Category definitions (every record in every drive JSON falls in exactly one bucket):

| Category | Records |
|---|---|
| valid route-combo records (105 distinct cells + 1 extra workspace-empty record) | 106 |
| excluded Phase-A setup records (24 redirected to /, 6 desktop-light on-route superseded by fix1) | 30 |
| original dialog/menu/state records | 21 |
| original info records | 2 |
| fix setup dialog/error records | 2 |
| fix banner-pass records | 15 |
| fix post dialog/state records | 9 |
| loading/error records (fix drives) | 9 |
| retry records (original drive) | 4 |
| **Total** | **198 (buckets sum: 198)** |

**Scope of the next sentence:** “valid cells” = the 106 valid route-combo records (105 distinct route-combo cells + 1 extra workspace-empty record). In that scope axe found **0 violations**. Across all driven cells including dialogs/states there is exactly **one** violation, in the editor-error state cell, quoted verbatim:

- state-error-workspace-fix2: [serious] color-contrast: Elements must meet minimum color contrast ratio thresholds — nodes: 1; firstTarget: .leading-relaxed; firstHtml: <p class="mt-1 text-meta leading-relaxed text-muted">Deine Änderungen bleiben im Editor, bis sie gesichert sind.</p>

Mains: 106 of 106 valid route-combo records render exactly one `<main id=main>`; never two. Zero-main captures: exactly 3 of the 9 loading/error records (state-loading-shelf-boot-fix, state-loading-editor-fix, state-error-shelf-fix — all observed-blank or superseded; §4.4 lists mains per row, the other 6 loading/error records render exactly one main).

Dark proof: 21 dark-combo cells; 21 record schemeDark true with dataTheme unset (system adoption on a null server theme row, §2). All light cells record schemeDark false. Verified programmatically over the merged JSONs.

## 5. Code uncertainties with stated methods (Step 5)

Every count below quotes its exact command/regex **before** the count (U3). Unless stated otherwise the corpus is `web app/capabilities` with `--include='*.tsx'` (tests included where the spec's method included them; non-test variants are given whenever they differ materially). Full outputs were kept as scratch evidence (`recounts-part1/2/3.log`, `focus-split.log`, `forms-audit.log`, `axe-inventory.log`).

### 5.1 Token and call-site recounts (rows 1.6, 2.10, 2.11, 2.12, 5.8, 3.17)

- **1.6 button ladder** — `grep -rhoE '\bh-(7|8|9|10)\b' web app/capabilities --include='*.tsx' | sort | uniq -c`: **h-8 ×47, h-9 ×26, h-7 ×21, h-10 ×20** (non-test occurrences via `find web app/capabilities -name '*.tsx' ! -name '*.test.tsx' -exec grep -hoE '\bh-(7|8|9|10)\b' {} + | sort | uniq -c | sort -rn`: h-7 21, h-8 47, h-9 26, h-10 20 = 114 — identical to the incl-tests occurrence counts because test files contain none of these rungs. By LINES there are 111 non-test lines (`grep -rnE '\bh-(7|8|9|10)\b' web app/capabilities --include='*.tsx' | grep -v '.test.' | wc -l`): per-rung line counts are 21/45/26/20 = 112 because web/components/IconRail.tsx:451 carries h-10 plus h-8 three times on one line — counted in two rung line-counts but once in the 111 distinct lines, and its three h-8 occurrences explain 47 occurrences vs 45 lines for h-8). Ladder 28/32/36/40px confirmed; DESIGN.md:243 still says 28px only.
- **2.10 arbitrary micro-type** — `grep -rhoE 'text-\[[0-9]+px\]' web app/capabilities --include='*.tsx' | sort | uniq -c | sort -rn`: **text-[11px] ×150, text-[10px] ×115**, text-[9px] ×22, text-[8px] ×4, text-[7px] ×4, text-[13px] ×3, text-[6px] ×2, plus 2× each of 12/14/18/21/24/28px. Spec said ×114 for 10px: **amended to ×115 by this regex on this BASE** (test files contribute 1× text-[10px] and 0× text-[11px], so the delta is not tests; stated regex governs from here).
- **2.11 radii call sites** — `grep -rhoE 'rounded-\[var\(--radius-[a-z0-9-]+\)\]' web app/capabilities --include='*.tsx' | sort | uniq -c`: **rounded-[var(--radius-*)] ×151** (control ×86, surface ×65); `grep -rhoF 'rounded-full' web app/capabilities --include='*.tsx' | wc -l` **×204**; `grep -rhoE '\brounded-lg\b' web app/capabilities --include='*.tsx' | wc -l` = **176**; standalone word `rounded` by `grep -rhoE '(^|[^A-Za-z0-9-])rounded([^A-Za-z0-9-]|$)' web app/capabilities --include='*.tsx' | wc -l` **×457** by this method (spec's 461/1069 range was method-dependent). Task 1 ratchet baseline: 151 var-spelled (136 non-test lines), 176 lg, 204 full, 457 bare.
- **2.12/N4 shadows** — `grep -rhoE 'shadow-(sm|card|overlay|md|lg|xl|2xl|inner|xs|none)' web app/capabilities --include='*.tsx'`: **shadow-sm ×182, shadow-card ×66, shadow-overlay ×37, shadow-md ×9, shadow-none ×5, shadow-lg ×5, shadow-xs ×4, shadow-inner ×2, shadow-2xl ×1** (with `--include='*.ts' --include='*.tsx'` instead of tsx-only, shadow-card rises to 69: `grep -rhoE 'shadow-(sm|card|overlay|md|lg|xl|2xl|inner|xs|none)' web app/capabilities --include='*.ts' --include='*.tsx' | sort | uniq -c | sort -rn`). Wider-than-three-tier vocabulary confirmed.
- **5.8 touch heights** — `grep -rhoE '\bh-(6|8|9)\b' web app/capabilities --include='*.tsx'`: **×102** (h-8 ×47, h-6 ×29, h-9 ×26); incl. width variants `grep -rhoE '\b[hw]-(6|8|9)\b' web app/capabilities --include='*.tsx' | sort | uniq -c | sort -rn` (h-8 47, w-8 33, h-6 29, w-6 27, h-9 26, w-9 10) **×172** (`grep -rhoE '\b[hw]-(6|8|9)\b' web app/capabilities --include='*.tsx' | wc -l` = 172) (w-8 ×33, w-6 ×27, w-9 ×10). Spec's 97/161 were unstated-regex counts; **amended: 102 / 172 by the stated regexes.** No DESIGN.md or gate minimum exists (`touch` in DESIGN.md = 0 hits) — rule absence confirmed; rendered sizes in §4 are the D3 evidence.
- **3.17 primary-action geometry** — fixed-string occurrence counts via `for p in 'px-3 py-1' 'py-1.5' 'px-3 py-2' 'px-4 py-2' 'opacity-95' 'bg-primary/90'; do printf '%s: ' "$p"; grep -rhoF "$p" web app/capabilities --include='*.tsx' | wc -l; done` (non-test-line variant for py-1.5: `grep -rn 'py-1\.5' web app/capabilities --include='*.tsx' | grep -v '.test.' | wc -l` = 160): `px-3 py-1` **×116**, `py-1.5` **×161 occurrences / ×160 non-test lines** (spec said ×89 — **amended**: by occurrence and by non-test-line methods alike the count is ~160; the old ×89 is struck as a method artefact), `px-3 py-2` **×30**, `px-4 py-2` **×24**, `opacity-95` **×71**, `bg-primary/90` **×1**. Geometry variance confirmed, one count corrected.

### 5.2 Token rows (2.1–2.9, drift rows 1.3–1.7)

- **1.2 census** — `for t in breadcrumb 'skip link' touch 'prefers-reduced-motion' 'forced-colors' 'empty state' 'loading state' 'error state' toast dialog sub-nav 'page header' h1; do printf '%s: ' "$t"; grep -ci "$t" docs/design/system/DESIGN.md; done` = breadcrumb 0, skip link 0, touch 0, prefers-reduced-motion 0, forced-colors 0, empty state 0, loading state 0, error state 0, toast 0, sub-nav 0, page header 0, h1 0; `dialog` 2 hits only: `:208` "AI dialogue" (the substring) and `:236` "dialog frames" — no general dialog pattern; the one specific sheet is Command Palette `:269-271` (named without the word dialog). (This census is the §5 home of row 1.2's evidence.)
- **2.1** `grep -o 'light-dark(' web/globals.css | wc -l` = **52** ✓.
- **2.2** `grep -c -- '--space' web/globals.css` = **0**; only `--rail-width` spacing-ish tokens exist (`globals.css:24` 64px, `:307` 168px, `:318` 0px) ✓.
- **2.3** `web/lib/tokens.test.ts` is 495 lines; TEXT_PAIRS enumerated at `:290-323` = **28 entries**, GRAPHICS_PAIRS at `:325-339` = **13 entries**; cover aliases (`cover-slate/fantasy/romance/thriller/fallback` + inks) at `:239-252`, dimmed-cover AA gate `:452-495` ✓ (N5 confirmed).
- **2.4/5.7** Exclusion comment at `tokens.test.ts:281-287` keeps muted-on-soft (4.46/3.99) and outline (4.05/2.25) below-bar pairs expressly out of the gate ✓.
- **2.5** `grep -nE 'font-size|--text-|line-height' web/lib/tokens.test.ts` = 0 hits — type scale/spacing not gated ✓.
- **2.6** `docs/design/system/tokens.css` = 199 lines, generated header ("Generated from web/globals.css by scripts/export_design_tokens.py") ✓; `just check` includes `check-design-tokens` (`justfile:61`) ✓.
- **2.7** `grep -rnE '#[0-9A-Fa-f]{6}\b' web app/capabilities --include='*.tsx'` = 9 hits, **all in comments** (`WelcomePage.tsx:18-19`, `BasisStep.tsx:42`, `StructureStep.tsx:42`, `NewBookDialog.tsx:42-43`) ✓ no live literal.
- **2.8** `grep -rhoE '(bg|text|border|ring)-(slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-[0-9]+' web app/capabilities --include='*.tsx'` = **0** ✓.
- **2.9** per-file occurrence commands `grep -o 'rgba(' web/lib/cover/BookCover.tsx | wc -l`, `grep -o 'rgba(' app/capabilities/writing/web/ShelfEmpty.tsx | wc -l`, `grep -o 'rgba(' app/capabilities/setup/web/steps/BasisStep.tsx | wc -l` (corpus check: `grep -rho 'rgba(' web app/capabilities --include='*.ts' --include='*.tsx' | wc -l` = 33 incl. tests): **BookCover.tsx ×18 occurrences on 5 lines** (`web/lib/cover/BookCover.tsx:143,145,148,152,162`; line 162 alone carries 8), **ShelfEmpty.tsx ×3**, **BasisStep.tsx ×1**; corpus non-test total ×22 ✓ (spec's "18 of 22" confirmed as *occurrences*; by line-oriented grep it reads 5+2+1 lines — method now stated).
- **1.3 radii drift:** tokens `--radius-sm:4px / --radius-control:8px / --radius-surface:12px` (`web/globals.css:162-164`, gated `tokens.test.ts:262-271` RADII ladder) vs DESIGN.md prose "controls 4 / surfaces 8" (`DESIGN.md:235-236`) and frontmatter `xl: 0.75rem` (`:140`) ✓ drift confirmed.
- **1.4 rail:** `--rail-width: 64px` (`web/globals.css:24`, comment `:20-23` records 64/168 as deliberate) vs DESIGN 48px (`DESIGN.md:150` frontmatter `rail-collapsed: 3rem`, `:205` prose) ✓.
- **1.5 --card:** `--card: light-dark(#FFF8F2, #211F1A)` (`web/globals.css:48`, comment `:44-47` "the screen wins") vs DESIGN `#FFFFFF` (`DESIGN.md:53`) ✓ deliberate drift.
- **1.7 hero:** `--text-hero: 1.875rem` = 30px (`web/globals.css:432`) vs DESIGN 28px (`DESIGN.md:99`); `text-hero` used exactly 3× (`SettingsPage.tsx:99`, `AiRulesPage.tsx:111`, `PromptsPage.tsx:169`) ✓.

### 5.3 Headings, titles, chrome (rows 3.1–3.17, N1, N6, N7)

- **3.1** `grep -rni 'breadcrumb' web app/capabilities --include='*.tsx' --include='*.ts'` (non-test) = **14 hits, all comments** (`ChromeFrame.tsx:8,112`, `chrome.ts:3`, `TopBar.tsx:6,15,384`, `pageTitle.ts:15`, `SourcesPage.tsx:185`, `knowledge/routes.tsx:66`, `EditorColumn.tsx:3,113,145`, `ShelfPage.tsx:32`, `planning/routes.tsx:44`); no Breadcrumb component ✓.
- **3.2** TopBar faces at `TopBar.tsx:347` (book), `:353` (settings), `:356` (statistics), shelf fallback `:443-445` ✓.
- **3.3/N6** `grep -rn 'usePageTitleValue' web app/capabilities` (prod+test): definition `pageTitle.ts:101`, claim comment `:87-88` ("the top bar under it reads through `usePageTitleValue`"), **zero production consumers** (only `pageTitle.test.tsx:20,98`). `usePageTitle(` call sites — `grep -rn 'usePageTitle' web app/capabilities --include='*.tsx' --include='*.ts' | grep -v '.test.'` enumerated: **20** — `__root.tsx:133,157`, the six setup pages, Prompts, Settings, AiRulesPage, Sources, LoreGraph, Dossiers, WorkspacePage, Statistics, Shelf, Timeline, Storyboard, Causality ✓ both halves confirmed.
- **3.4** Ribbon breadcrumb in `EditorColumn.tsx` (component doc `:113-115`, fold comment `:145-146`) ✓.
- **3.5–3.13 h1 inventory** — `grep -rnE '<h1' web app/capabilities --include='*.tsx'` (non-test): ShelfPage `:252` text-3xl ✓ (3.5); StatisticsPage `:40` text-3xl ✓ (3.7); SourcesPage `:330` text-2xl/lg:text-3xl ✓ (3.10); Settings/AiRules/Prompts text-hero ✓ (3.12); EditorColumn `:366` (chapter title), `:552` (empty-chapter state), `:575` (empty-book state) + WorkspaceStates `:46` sr-only loading h1, `:113` error h1 ✓ (3.6; `:552/:575` are state h1s inside EditorColumn, WorkspaceStates carries its own loading/error h1s — mutually exclusive states); **no `<h1` in LoreGraphPage, DossiersPage, TimelinePage, StoryboardPage, CausalityPage** ✓ (3.8, 3.9, 3.11 h1-absence code-confirmed; rendered capture in §4 closes U4).
- **U4 h2 per file** — `grep -rcE '<h2' web app/capabilities --include='*.tsx' | grep -v ':0$' | grep -v '.test.'`: LoreGraphPage **0** own-file h2, DossiersPage 0 own-file (EntityDossier carries 1), TimelinePage ×2, StoryboardPage ×1, CausalityPage ×1, SourcesPage ×5; full per-file table in evidence. Rendered per-route h1/h2 verdicts are §4's.
- **3.13/N7 setup:** own `WizardHeader` (`WizardHeader.tsx:70` header, `:98` nav) and step-owned h1s at `WelcomePage.tsx:110`, `BasisStep.tsx:228`, `AiRulesStep.tsx:192`, `StructureStep.tsx:253`, `ConnectionStep.tsx:97`, `ProvisioningStep.tsx:455,488` ✓. Browser note (§4): rendered Welcome shows **1** `<header>` (its own, `WelcomePage.tsx:73`) — WizardHeader does not co-render there.
- **3.14** subbar blocks at `SourcesPage.tsx:283`, `LoreGraphPage.tsx:545`, `DossiersPage.tsx:138`, `TimelinePage.tsx:291`, `StoryboardPage.tsx:340`, `CausalityPage.tsx:402` — six hand-rolled subbars, no shared SubBar component ✓.
- **3.15/3.16** `SettingsHub.tsx:48` header + `:49` nav shared ✓; WizardHeader separate ✓.
- **N1 ZenMode:** two `<header>` sites (`ZenMode.tsx:256` fixed top bar, `:338` article header) + h1 `:344` (`text-[2rem]`) ✓ code-confirmed; rendered count is §4's Zen cell.

### 5.4 Shared UI (rows 4.1–4.11, N3, N8)

- **4.1** `grep -cE '^[[:space:]]*[A-Za-z0-9_]+:' web/ui/icons.tsx` = **70** ✓. `find web/ui -type f ! -name '*.test.*'` = **6 files**: `aiOffDialog.tsx, card.tsx, dramaticFormSelect.tsx, icons.tsx, modalKeys.tsx, toast.tsx` ✓.
- **4.2** No Button/Input/Select/Dialog/Menu/Spinner/Empty/Error in `web/ui/` (file list above); `web/components/` holds only shell pieces: ChromeFrame, HelpCentreDialog, IconRail, ReleaseNotesDialog, SettingsHub, ShellStatus, TopBar, UpdateBanner, markdownComponents ✓.
- **4.3 FOCUS split (stated method):** shared definition `web/ui/card.tsx:18`. Current-string occurrences `grep -rhoF 'focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus' web app/capabilities --include='*.tsx' --include='*.ts'` = **53 occurrences in 50 files** ✓. **Local definitions:** `grep -rnE '(export )?const FOCUS =' web app/capabilities --include='*.tsx' --include='*.ts' | grep -v '.test.'` = 46 incl. the shared export ⇒ **45 local re-definitions**, every one byte-identical to the shared string (python parse `python3 /tmp/opencode/ui-ux-audit-evidence-fix2/focus_parse.py` — script kept as fix-round-2 evidence; definition regex `(export\s+)?const\s+FOCUS\s*=\s*(.*?);` with re.S over every non-test tsx/ts under web/ + app/capabilities/: 46 identical, 0 divergent). Of the 45: 4 are `export const` for intra-capability reuse (`providerShared.tsx:16`, `embeddingShared.tsx:16`, `explorerCards.tsx:23`, `ghostFaces.tsx:21`), 41 file-local. Full file:line list in evidence (`focus-split.log`) — that list is the Task 3 dedup scope. **Importers:** the same script's multiline-aware import parse (regex `import\s+([^;]*?)\s+from\s+[^"']*["']` with re.S, word-boundary FOCUS excluding FOCUSABLE) = **46 files** (output in focus_parse.out, list in evidence). Spec said 48 importers — **amended to 46 by the stated parse** (single-line greps also find 46 import lines; 48 is not reproducible under either method and is struck as a count). Old string: 0 hits ✓. **No dedup count beyond these stated-method numbers may be cited.**
- **4.4 SERIF:** `grep -rnE '(export )?const SERIF' web app/capabilities --include='*.tsx' --include='*.ts' | grep -v '.test.'` = **40 files**, all `"[font-family:var(--font-serif)]"` ✓.
- **4.6 INPUT definitions:** `grep -rnE '(const|export const|let) (INPUT|inputClass)' web app/capabilities --include='*.tsx' --include='*.ts' | grep -v '.test.'` = **12 definitions**: `knowledge/dialogPrimitives.tsx:23`, `planning/storyboardPrimitives.tsx:23`, `planning/timelinePrimitives.tsx:27` (all three `"w-full rounded border border-border bg-surface-container-low px-2.5 py-1.5 text-body text-foreground"` — **no focus styling at all**, strings read verbatim); `writing/BookSettings.tsx:77`, `setup/steps/connection/LlmFace.tsx:43`, `setup/steps/connection/EmbeddingFace.tsx:52` (spec named only LlmFace — EmbeddingFace is a further identical with-ring variant, **amendment**), `settings/ai-rules/providerShared.tsx:20`, `embeddingShared.tsx:20`, `modelsSection.tsx:62` (identical string `h-9 w-full rounded border border-border bg-surface-container-lowest px-3 text-body text-foreground outline-none transition-shadow focus:border-focus focus:ring-1 focus:ring-focus`); `settings/profileForm.tsx:152` + `UpdatesSection.tsx:142` (`inputClass` with `${FOCUS}` + `focus:border-primary`); `settings/AtelierDefaultsForm.tsx:47` (`INPUT` with `${FOCUS}`). **Shell check:** `grep -rnE '(const|export const) (INPUT|inputClass)' web --include='*.tsx' --include='*.ts' | grep -v '.test.'` = **0** — no shell-local INPUT/inputClass definitions ✓.
- **4.7 dialogs:** `grep -rn 'backdrop-blur' web app/capabilities --include='*.tsx' | cut -d: -f1 | sort | uniq -c | sort -rn` = 16 files; scrims hand-rolled per dialog (`NewBookDialog.tsx` carries the `[4px]` variant) ✓; rendered evidence in §4.
- **4.8** `grep -rln 'useModalKeys' web app/capabilities --include='*.tsx' --include='*.ts'` (definition+tests incl.) = 18 files incl. `web/ui/modalKeys.tsx` + its test ⇒ **17 consumer files** ✓.
- **4.9 menus:** hand-rolled in `ChromeFrame`, `IconRail` (book switcher), `TopBar` (user menu), `language.tsx` (LanguageChip `:593-650`), `ShelfSearch`, `ShelfQuickMenu`, `TreeMenu` ✓; open-state evidence in §4.
- **4.10 states:** `animate-pulse` = **×40 occurrences** (`grep -rho 'animate-pulse' web app/capabilities --include='*.tsx' | wc -l`) incl. tests / **×35 non-test lines** (`grep -rn 'animate-pulse' web app/capabilities --include='*.tsx' | grep -v '.test.' | wc -l`) ✓ (spec ×35 = non-test lines). `role="alert"` = **×86 occurrences** (`grep -rho 'role="alert"' web app/capabilities --include='*.tsx' | wc -l`) incl. tests / **×74 non-test lines** (`grep -rn 'role="alert"' web app/capabilities --include='*.tsx' | grep -v '.test.' | wc -l`); spec ×83 sits between methods — **amended**: non-test production count is 74 lines. ShellStatus renders at exactly two sites: boot `__root.tsx:104` and route-loading Suspense fallback `ChromeFrame.tsx:185` ✓.
- **4.11/N3 toast:** consumers (non-test) = `LoreGraphPage.tsx:54,128`, `DossiersPage.tsx:47,75` (`useToast`), `language.tsx:66,95` (`useOptionalToast`) = **3 consumer files** ✓; tones success/warning only (`toast.tsx:142-148`, no error tone) ✓; `ToastProvider` mounted globally `__root.tsx:22,111,119` ✓ (N3).
- **N8 shell re-inventory:** `web/components/` = ChromeFrame, HelpCentreDialog, IconRail, ReleaseNotesDialog, SettingsHub, ShellStatus, TopBar, UpdateBanner, markdownComponents (+ `chrome.ts` in `web/components/`); all five previously-omitted files exist and pre-date this audit ✓ — they are in §4's dialog/menu cells.

### 5.5 Accessibility code rows (5.1–5.14)

- **5.1** FOCUS uniformity = §5.4 (53 occurrences; the 45 identical local defs are dedup debt, not divergence) ✓.
- **5.2** `.ProseMirror:focus { outline-style:none }` at `web/globals.css:846-848`, forced-colors exception `:853-858` ✓ verbatim.
- **5.3** modalKeys trap shared (§5.4/4.8) ✓.
- **5.4** menu walks copied: `TopBar.tsx:149-162` (`triggerKey`/`itemKey`) and `IconRail.tsx:354-366` (same Arrow/Home/End/Enter shape) ✓.
- **5.5** `grep -rn 'aria-current' web app/capabilities --include='*.tsx' | grep -v '.test.' | wc -l` = **16 lines** (`grep -rln 'aria-current' web app/capabilities --include='*.tsx' | grep -v '.test.' | wc -l` = 7 files); `grep -rn 'aria-pressed' web app/capabilities --include='*.tsx' | grep -v '.test.' | wc -l` = **32 lines** (19 files by the same -rln form) ✓ spec counts reproduced exactly as *non-test line* counts (incl. tests: 65/85 occurrences). Per-route correctness is §4's axe/focus evidence.
- **5.6/N1 headers:** `grep -rnE '<header' web app/capabilities --include='*.tsx' | grep -v '.test.'` = **12 sites**: `SettingsHub:48, TopBar:380, WizardHeader:70, WelcomePage:73, AiRulesStep:187, StructureStep:244, ConnectionStep:93, SourcesPage:318, NewBookDialog:214, ZenMode:256+338, BookSettings:496` (spec named 8 + the ZenMode pair; the four setup-step headers are additional — **amended site list, claim confirmed**). Rendered (fix round 1, §4.2/§4.4): raw <header> counts — post-setup routes 1 (2 on settings family, sources, and inside the NewBook/BookSettings dialogs), setup routes 1–2, ZenMode 3; **ARIA banner counts — exactly 1 on every post-setup settled route (TopBar), 0 on every standalone setup route, 1 in ZenMode** (the other two Zen headers are scoped in main/article).
- **5.8** see §5.1 (102/172) + §4 measurements ✓.
- **5.9** `grep -rho 'htmlFor' web app/capabilities --include='*.tsx'` = **42** ✓.
- **5.10** `aria-invalid` non-test sites enumerated in evidence: **9 production files** (`grep -rn 'aria-invalid' web app/capabilities --include='*.tsx' --include='*.ts' | grep -v '.test.'` enumerated in evidence) (`BasisStep`, `profileForm`, `UpdatesSection`, `tasksSection`, `RelationRows` ×2, `NewBookDialog`, `PromptBar`, `GoalSetter`, `BookSettings` ×3) = 12 attribute sites (+1 doc-comment mention in PromptBar) — spec's "13 hits in 9 files" ≈ this enumeration (method now stated).
- **5.11/U8** see §8.
- **5.12** `grep -rn 'prefers-reduced-motion' web app/capabilities --include='*.tsx' --include='*.ts' --include='*.css' | wc -l` = **0** and, separately because --include excludes the .md file argument (verified with a positive-control term present in DESIGN.md), `grep -c 'prefers-reduced-motion' docs/design/system/DESIGN.md` = **0** ✓.
- **5.13** `grep -rniE 'skip link|skip to' web app/capabilities --include='*.tsx' --include='*.ts' | grep -v '.test.'` = **0 hits**; target exists: `<main id="main" tabIndex={-1}>` at `ChromeFrame.tsx:179-181` ✓. §4 focus walks record the first Tab stop per route (no skip link anywhere).
- **5.14/N2** two source sites: boot `__root.tsx:103` (while `!ready`) and settled `ChromeFrame.tsx:179-181`, mutually exclusive by the `ready` branch (`__root.tsx:102-119`) ✓ code-confirmed; §4 asserts no rendered cell shows 2 `<main>`.

### 5.6 Routes and capabilities (6.1–6.8)

- **6.1** `find app/capabilities/writing/web -name '*.tsx' | wc -l` = **58 incl. tests**; non-test = **36**, tests = 22. Inclusion rule stated: spec's "36" is the *non-test* count — **confirmed under that rule; all-tsx count 58** (both recorded for Task 3 estimates). `routes.tsx:135` `[homeRoute, novelRoute, statisticsRoute] as const`; dock children `:104-131` (LoreGraphDock `lore`, ChatDock `narratrix`) ✓.
- **6.2** knowledge `routes.tsx:137` as const; KnowledgeDock dock child `path:"knowledge"` `:50-53` ✓. **6.3** planning `routes.tsx:90` three routes as const ✓. **6.4** settings `routes.tsx:69` `[settingsRoute, aiRulesRoute] as const` (`/settings`, `/settings/ai-regeln`) ✓. **6.5** prompts `routes.tsx:48` as const, path `/settings/prompts` `:36` ✓. **6.6** setup `routes.tsx:115-121` five steps as const ✓.
- **6.7** `ls app/capabilities/chat/` — **no `web/` folder**; chat UI in writing (`writing/web/chat/ChatDock.tsx`) ✓.
- **6.8** all six `routes.tsx`: per-file verified by `grep -nE 'lazy\(async|setupStatusQueryOptions|beforeLoad|as const' app/capabilities/*/web/routes.tsx` — every routes.tsx shows React.lazy faces (`const X = lazy(async () => { const page = await import("./Page"); return { default: page.Page }; })`), the beforeLoad setup gate, and `export const routes = [...] as const` at the lines cited in 6.1–6.6 ✓.

### 5.7 Gates and CI (rows 7.1–7.8, U6)

- **7.1** `justfile:61` `check: lint typecheck check-brand check-design-tokens`; `test-frontend` separate (`justfile:171`), **not** in `check` ✓. Nuance from the workflow read: CI compensates — `ci.yml` has a required `frontend` job (`ci.yml:473`, runs `just test-package-cov web`) and `nightly.yml:189` runs `just test-frontend`; `tokens.test.ts` runs in CI on every PR, just not inside the local fast gate. D12's placement question for `just check` is unchanged.
- **7.2** `justfile:88` `verify scope="affected": check test test-frontend build (test-e2e scope)` ✓.
- **7.3** `web/lib/tokens.test.ts` (495 lines) + `web/lib/fontStacks.test.ts` present ✓.
- **7.4** beside-file tests: `web/ui/*.test.tsx` ×6, `web/components/*.test.tsx` ×7 (ChromeFrame, HelpCentreDialog, IconRail, ShellStatus, TopBar, UpdateBanner, markdownComponents) ✓.
- **7.5/U7** see §7.
- **7.6** `grep -rnE 'toHaveScreenshot|pixelmatch|Chromatic|visual.*regression' web app e2e .github/workflows justfile --include='*.tsx' --include='*.ts' --include='*.py' --include='*.yml' --include='*.json' --include='justfile' | grep -v node_modules` = **0 hits** (source-extension restriction plus explicit justfile inclusion — verified with a positive-control term present in justfile — so web/node_modules cannot pollute the count and justfile is actually scanned) ✓.
- **7.7/U6** `.github/workflows/screenshots.yml` (221 lines, read in full): triggers workflow_dispatch + weekly cron + push to main; `decide` job (`scripts/screenshots_decide.py`) skips when no UI path changed; `screenshots` job regenerates `assets/screenshots` + `docs/screenshots/README.md` via `just screenshots` (`justfile:206`) and opens a PR **only if regenerated images differ** — **no baseline comparison gate** (a visual change never reddens a check; the file's own header: "deliberately not a required check") ✓ row confirmed with mechanism spelled out.
- **U6 full workflow read (completed in fix round 1 — every file read line-by-line, 4,109 lines total):**

| File | Lines (all read) | Gate-relevant verdicts (rows 7.5/7.7) |
|---|---|---|
| `ci.yml` | 679 | Required aggregator `ci-required`; frontend job runs `just test-package-cov web` (required, :473-501); e2e via `_e2e.yml` matrix by affected capabilities; **no axe/assert_accessible or visual-regression reference anywhere** |
| `_lint.yml` | 92 | Single definition of `just check` + check-generated + gitleaks; docs-only path test-docs + standalone design-tokens |
| `_test.yml` | 111 | `just test` / `just test-cov` only |
| `_e2e.yml` | 138 | Per-capability `just test-e2e "$CAPABILITY" 2`; comment :88 “no test compares pixels”; screenshots only as failure artifacts — no visual gate |
| `screenshots.yml` | 221 | Regenerate-to-PR only if images differ; header: “deliberately not a required check”; **no baseline diff** (row 7.7 confirmed) |
| `nightly.yml` | 350 | Full sweep incl. `just test-frontend` (:189) and every E2E capability; no axe/visual refs |
| `demo-videos.yml` | 308 | Regenerate-to-PR, deliberately not required; renderer gated by ci `video-check` |
| `_container-gates.yml` | 371 | Container e2e drives only the chat suite (`just test-e2e chat` attached); upgrade/external artefact gates; no visual refs |
| `publish.yml` | 596 | Release promotion via `_container-gates.yml`; no UI/visual refs |
| `release-gates.yml` | 275 | Approval-triggered artefact gates; `just check-generated` (:86) |
| `release-please.yml` | 101 | Release automation only |
| `codeql.yml` | 144 | Advisory SAST (python/js-ts/actions); no UI/visual content |
| `fuzz.yml` | 102 | Advisory Atheris parser fuzz |
| `mutation.yml` | 410 | Advisory kernel mutation rotation |
| `pins.yml` | 91 | Tool-pin currency check |
| `scorecard.yml` | 120 | Advisory OSSF scorecard (SARIF upload via codeql-action; not a visual gate) |

Verdict for rows 7.5/7.7 across all 16 files: **no workflow references axe or `assert_accessible` directly** (axe runs inside the E2E legs `_e2e.yml` invokes), **no visual-regression mechanism exists** (the two regeneration workflows are explicitly non-gating), and **no route-matrix artifact** exists (capability matrices are CI fan-out, not an axe route list). **U6 closed (genuinely, fix round 1).**
- **7.8/U1** closed by §1 ✓.

## 6. Per-row verdicts (Appendix A reconciliation)

Reading aid: **confirmed** = claim holds on this BASE by the stated code method and/or rendered cell; **amended** = claim stands with corrected count/scope/wording (old value struck); **struck** = evidence contradicts the claim as stated. Browser aggregates behind the verdicts (corrected fix round 1, §4.6 for the full category breakdown): 105/105 distinct route-combo cells driven on the correct route (106 records incl. the extra workspace-empty desktop cell), 0 axe violations in the 106 valid route-combo cells (one further violation exists in the editor-error *state* cell, §4.4), overflowEls non-empty in 9 valid route cells (6 settings-family + 3 setup, listed in 5.8; exactly 1 of them also scrolls the page itself by 6px — setup-connection@floor320 docSW 326 vs vw 320 — the other 8 are clipped content with docSW == vw), exactly one `<main id=main>` in all 106 valid route-combo records (0-main captures exist only in loading/error cells, itemised in §4.4), first Tab stop is never a skip link (16× brand `Atelier` link, 4× setup breadcrumb link, 2× `Deutsch` button over 22 walked cells).

| ID | Verdict | Evidence (section) |
|---|---|---|
| 1.1 | amended (minor) | DESIGN.md contents as spec'd; 270 lines by `wc -l` (271st line unterminated) vs spec's 271 — editor-line counting. §5.2 |
| 1.2 | confirmed | Term census: breadcrumb/skip/touch/reduced-motion/forced-colors/empty/loading/error/toast/sub-nav/page-header/h1 all 0 in DESIGN.md; dialog only as frames/palette sheet. §5 |
| 1.3 | confirmed | Tokens 4/8/12 (`globals.css:162-164`) vs prose 4/8 (`DESIGN.md:235-236`). §5.2 |
| 1.4 | confirmed | Code 64px (`globals.css:24`) vs DESIGN 48px (`DESIGN.md:150,205`). §5.2 |
| 1.5 | confirmed | `--card #FFF8F2` (`globals.css:48`) vs DESIGN `#FFFFFF` (`DESIGN.md:53`), deliberate per comment+gate. §5.2 |
| 1.6 | confirmed | h-7×21/h-8×47/h-9×26/h-10×20 stated regex; DESIGN 28px-only prose. §5.1 |
| 1.7 | confirmed | `--text-hero` 30px (`globals.css:432`) vs DESIGN 28px (`:99`); text-hero ×3 sites. §5.2 |
| 2.1 | confirmed | `light-dark(` ×52 in globals.css. §5.2 |
| 2.2 | confirmed | `--space` ×0; only `--rail-width` tokens. §5.2 |
| 2.3 | confirmed | TEXT_PAIRS 28, GRAPHICS_PAIRS 13 enumerated; cover aliases + dimmed gate `:452-495`. §5.2 |
| 2.4 | confirmed | Excluded below-bar pairs documented `tokens.test.ts:281-287`. §5.2 |
| 2.5 | confirmed | No type-scale/spacing gating in tokens.test (0 hits). §5.2 |
| 2.6 | confirmed | tokens.css 199 lines generated; in `just check`. §5.2 |
| 2.7 | confirmed | 9 hex hits, all comments, no live literal. §5.2 |
| 2.8 | confirmed | Tailwind palette classes ×0. §5.2 |
| 2.9 | confirmed (occurrences) | rgba occurrences: BookCover ×18 (5 lines), ShelfEmpty ×3, BasisStep ×1 = 22. §5.2 |
| 2.10 | **amended** | text-[11px] ×150, text-[10px] **×115** (spec ×114 struck). §5.1 |
| 2.11 | **amended (method)** | var-spelled ×151, rounded-lg ×176, rounded-full ×204 confirmed; bare `rounded` ×457 by stated word regex (spec's 461/1069 range was method-dependent). §5.1 |
| 2.12 | confirmed | sm182/card66/overlay37/md9/none5/lg5/xs4/inner2/2xl1 stated regex. §5.1 |
| 3.1 | confirmed | 14 `breadcrumb` comment hits (case-insensitive), 0 components. §5.3 |
| 3.2 | confirmed | TopBar faces book/settings/statistics/shelf `TopBar.tsx:347,353,356,443`. §5.3 |
| 3.3 | confirmed | `usePageTitleValue` 0 production consumers vs claim `pageTitle.ts:87-88,101`. §5.3 |
| 3.4 | confirmed | Ribbon breadcrumb `EditorColumn.tsx:113-159`; rendered in editor-with-scene retry2 cells. §5.3/§4.4 |
| 3.5 | confirmed | Shelf h1 text-3xl rendered "Das Bücherregal". §4.2 |
| 3.6 | confirmed (states enumerated) | Rendered: empty-book "Ein unbeschriebenes Werk", empty-chapter "Erste Szene starten", editor "Unbenannte Szene"; code `:366,552,575` + WorkspaceStates sr-only/error h1s. §4.2/§4.4 |
| 3.7 | confirmed | Statistics h1 rendered "Statistiken" text-3xl. §4.2 |
| 3.8 | confirmed, strengthened | LoreGraph rendered: **no h1 and no h2** (empty-graph state) — stronger than the code-only claim. §4.2 |
| 3.9 | confirmed | Dossiers rendered: no h1, no h2 in empty state (code: no h1 anywhere; EntityDossier h2 only with an entity selected — that filled state was not seeded, §10). §4.2 |
| 3.10 | confirmed | Sources h1 `text-2xl/lg:text-3xl` rendered + h2×3; 2 headers. §4.2 |
| 3.11 | confirmed | Timeline/Storyboard/Causality rendered: no h1, no h2 (empty states). §4.2 |
| 3.12 | confirmed | Settings/AiRules/Prompts h1 text-hero rendered. §4.2 |
| 3.13 | confirmed | WizardHeader + per-step h1s code-enumerated; rendered (fix1): raw <header> welcome/basis/provisioning 1, structure/ai-rules/connection 2 — and **banner 0 on all six setup routes** (every setup header is scoped inside `<main>`, generic not banner). §4.2/§5.3 |
| 3.14 | confirmed | Six hand-rolled subbar blocks code-enumerated; no SubBar component. §5.3 |
| 3.15 | confirmed | SettingsHub shared header/nav; rendered 2 headers on settings routes (TopBar+hub). §4.2 |
| 3.16 | confirmed | WizardHeader separate from SettingsHub. §5.3 |
| 3.17 | **amended** | px-3 py-1 ×116, px-3 py-2 ×30, px-4 py-2 ×24 confirmed; **py-1.5 ×161** (spec ×89 struck as method artefact); opacity-95 ×71 vs bg-primary/90 ×1. §5.1 |
| 4.1 | confirmed | Icons key-colon ×70 stated regex; web/ui exactly 6 non-test files. §5.4 |
| 4.2 | confirmed | No shared Button/Input/Select/Dialog/Menu/Spinner/Empty/Error; web/components = shell pieces only. §5.4 |
| 4.3 | **amended** | FOCUS string ×53 confirmed; **45 local definitions (all byte-identical, 0 divergent) vs 46 importing files** by stated parses — spec's "48 importers" struck, no dedup count beyond this may be cited. §5.4 |
| 4.4 | confirmed | SERIF const in 40 files. §5.4 |
| 4.5 | confirmed | opacity-95 ×71 vs bg-primary/90 ×1. §5.1 |
| 4.6 | **amended (scope)** | 12 INPUT/inputClass definitions; no-focus trio verbatim-confirmed; **EmbeddingFace addition** to the with-ring variant (spec named LlmFace only); shell `web/` verified **none**. §5.4 |
| 4.7 | confirmed | backdrop-blur hand-rolled in 16 files; all driven dialogs axe-clean. §5.4/§4.4 |
| 4.8 | confirmed | useModalKeys 17 consumer files. §5.4 |
| 4.9 | confirmed | Menus hand-rolled per site; driven open: language, user, quick-menu, tree dialog, book-switcher menu. The command palette is **not** a blocked-data defect: the TopBar search chip is an intentional INTERIM #882 disabled chip (TopBar.tsx:19-21,464-479; measured disabled with note “Befehlspalette kommt später”, §4.4 state-palette-interim). §4.4 |
| 4.10 | **amended (method)** | animate-pulse ×35 non-test lines confirmed; role=alert **×74 non-test lines** (spec ×83 struck; ×86 incl. tests). ShellStatus exactly 2 render sites. §5.4 |
| 4.11 | confirmed | 3 toast consumer files; success/warning only; provider global (N3). §5.4 |
| 5.1 | confirmed | Identical FOCUS string everywhere (45 local copies are debt, not divergence); focus walks completed on all routes. §5.4/§4 |
| 5.2 | confirmed | `.ProseMirror:focus` none + forced-colors exception `globals.css:846-858`; editor cells axe-clean. §5.5 |
| 5.3 | confirmed | modalKeys shared trap, 17 consumers. §5.4 |
| 5.4 | confirmed | Copied menu walks `TopBar.tsx:149-162` ≈ `IconRail.tsx:354-366`. §5.5 |
| 5.5 | confirmed (method stated) | aria-current 16 / aria-pressed 32 **non-test lines** reproduced exactly; all valid route cells axe-clean (one violation in the editor-error state cell, §4.4). §5.5 |
| 5.6 | **amended (site list)** | **12** `<header>` sites code-enumerated (spec named 8 + Zen pair; four setup-step headers are additional). Rendered raw counts: 2 on settings family/sources/setup-structure/ai-rules/connection **and inside the NewBook and BookSettings dialogs**, 3 in ZenMode, 1 elsewhere settled. **ARIA banner counts (nesting-aware, fix round 1): exactly 1 on every post-setup settled route and dialog, 0 on every standalone setup route, 1 in ZenMode** — raw `<header>` count is not the banner count. §5.5/§4.2/§4.4 |
| 5.7 | confirmed | = 2.4 exclusion. §5.2 |
| 5.8 | **amended (counts)** | No minimum rule (confirmed); counts **102** (h-6/8/9) / **172** incl. widths by stated regexes (97/161 struck). Rendered: sub-24px targets widespread — settings 19/43 measured (incl. eight 1×1 sr-only radios whose label carries the hit area), workspace tree 14×14 buttons ×7 cells, connection 16×16 role=radio indicator divs (empty text; the surrounding card is the hit target). **OverflowEls accounting (categories stated once, no double-count):** valid route-combo cells with overflowEls = **9** (settings-family 6: settings@floor320-light, settings-ai-rules@desktop1440-light, settings-ai-rules@desktop1440-dark, settings-ai-rules@laptop1100-light, settings-ai-rules@floor320-light, settings-prompts@floor320-light; setup 3: setup-welcome@tablet800-light, setup-welcome@floor320-light, setup-connection@floor320-light) = **8 clipped (docSW == vw) + 1 page-scroll (setup-connection@floor320-light, docSW/bodySW 326 vs vw 320, span “Empfohlen” right edge 326px)**. Dialog/state overflow cells are **separate** from the 9 and not added to it: superseded dialog-ai-off (original drive, 6 els, right 1604), driven dialog-ai-off-settings (8 els, right 1604), and the banner-settings-ai-rules banner-pass record (8 els, right 1604 — a re-measurement of the settings-ai-rules desktop route, not a distinct route cell, not counted in the 9). D3 evidence. §5.1/§4.3 |
| 5.9 | confirmed | htmlFor ×42. §5.5 |
| 5.10 | confirmed | aria-invalid in 9 production files (12 sites + 1 doc comment), enumerated. §5.5/§8 |
| 5.11 | confirmed, generalised | 23 describedby attributes (26 lines); GoalSetter proven live on submit: invalid=true, describedby dropped (null), alert without id (§8, §4.4 retry2). Three corpus patterns, no standard. |
| 5.12 | confirmed | prefers-reduced-motion ×0 corpus + DESIGN. §5.5 |
| 5.13 | confirmed | No skip link (0 hits); focus walks: first stop never a skip link on any route. §5.5/§4.3 |
| 5.14 | confirmed | Two source sites mutually exclusive; **never 2 mains rendered** (all 106 valid route-combo records exactly 1 `<main id=main>`; 0-main captures exist only in itemised loading/error cells, §4.4). §5.5/§4.2 |
| 6.1 | **amended (inclusion rule)** | Writing tsx: **36 non-test / 58 all** (spec's 36 = non-test, now stated); routes/docks as inventoried and driven; **scope caveat aligned with §10:** the matrix workspace cells ran in the empty-chapter state (h1 “Erste Szene starten”) — the editor-with-scene state (`.ProseMirror`, ribbon) is evidenced only by the desktop-light retry/fix-post cells, not across the matrix. §5.6/§10 |
| 6.2 | confirmed | Knowledge routes + KnowledgeDock child driven (graph/dossiers/sources + dock pane). §4 |
| 6.3 | confirmed | Planning three routes driven. §4 |
| 6.4 | confirmed | Settings routes driven. §4 |
| 6.5 | confirmed | Prompts route driven. §4 |
| 6.6 | confirmed | Setup route + 5 steps driven. §4 |
| 6.7 | confirmed | chat/ has no web/; ChatDock in writing driven via narratrix dock. §5.6/§4 |
| 6.8 | confirmed | Lazy + setup-gate + as-const contract in all six; matrix basis held (redirects observed live pre-setup). §5.6/§4 |
| 7.1 | confirmed (+nuance) | `just check` excludes test-frontend; **CI compensates** with required frontend job (`ci.yml:473`) + nightly — local fast-gate question for D12 unchanged. §5.7 |
| 7.2 | confirmed | verify composition `justfile:88`. §5.7 |
| 7.3 | confirmed | tokens.test.ts 495 lines + fontStacks.test.ts present. §5.7 |
| 7.4 | confirmed | Beside-file tests web/ui ×6, web/components ×7. §5.7 |
| 7.5 | **amended** | axe helper tags confirmed; **270 call sites in 34 files** (per-flow, no route-matrix artifact — promotion gap stands, "per face" gloss understates coverage); sole exemption = Zen DIM_EXEMPT ×4. Driven totals corrected in §4.6 (106 valid route-combo records, 0 violations; 1 violation in the editor-error state cell). §7 |
| 7.6 | confirmed | Visual-regression greps ×0 everywhere incl. workflows. §5.7 |
| 7.7 | confirmed | Screenshots workflow regenerates + PR-if-diff, deliberately not a gate, no baseline diff. §5.7 |
| 7.8 | **struck as unknown → replaced** | Baseline now measured: test-docs 873 PASS, check PASS, test-frontend 2757/132 PASS (§1). |
| N1 | confirmed | ZenMode: 2 own headers + h1 code-proven; rendered Zen view = **3 headers** (TopBar + Zen fixed + Zen article), h1 "Kapitel 1 — Unbenanntes Kapitel" (the editorProbe h1 “Unbenannte Szene” in the retry JSONs is the editor-with-scene heading, a different element), axe **clean without exemption** in this state. §4.4 |
| N2 | confirmed | = 5.14 boot-branch second main site. §5.5 |
| N3 | confirmed | ToastProvider global mount; consumers still 3 files. §5.4 |
| N4 | confirmed | Shadow widening enumerated incl. xs×4/inner×2 beyond spec list. §5.1 |
| N5 | confirmed | Cover aliases + dimmed-cover gate present (`tokens.test.ts:239-252,452-495`). §5.2 |
| N6 | confirmed | 20 `usePageTitle()` sites vs 0 consumers of `usePageTitleValue()`. §5.3 |
| N7 | confirmed | Step-owned h1s beside WizardHeader, rendered per step. §4.2/§5.3 |
| N8 | confirmed | Five shell files exist pre-audit; HelpCentre driven, ReleaseNotesDialog only via UpdateBanner (BLOCKED-DATA, no update on fresh DB), markdownComponents/chrome.ts code-inventoried. §5.4/§4.5 |

**Headline browser result for Task 2 (corrected fix rounds 1-2):** on the axe axis the rendered app is clean on every valid route cell at both themes and all widths (0 violations in 106 route-combo records) with exactly one violation in a state cell (editor error face, §4.4); on geometry it is worse than inventoried (sub-24px targets routine incl. 14×14 tree buttons and 16×16 radio-indicator divs, and 9 valid route cells have elements crossing the right edge at 320px/settings widths (8 clipped with docSW == vw; 1 — setup-connection@floor320 — scrolls the page itself by 6px, docSW 326 vs vw 320)); on headings/landmarks, 5 routes render neither h1 nor h2 in empty states, raw `<header>` counts of 2 are routine but the ARIA **banner** count is exactly 1 on every post-setup route and **0 on every standalone setup route** (all setup headers are scoped inside main), and ZenMode renders 3 raw headers of which 1 is banner. The prose-vs-code drifts (1.3–1.7) and pattern absences (1.2) stand exactly as inventoried. Nothing in Appendix A needed striking except counts whose methods were unstated (U3 amendments above) and row 7.8's unknown.

## 7. U7 — `assert_accessible` inventory per page/route

Method: `grep -rn assert_accessible app e2e --include='*.py'` (full output in evidence). **270 call sites** matching the literal prefix `assert_accessible(page` across **33 E2E files + 1 shell file (34 importers)**, plus the definition at `app/kernel/testing/a11y.py:82`. Per file (calls): writing — editor 27, chat_dock 25, shelf 23, crud 21, continuation 14, workspace 12, statistics 8, zen 8, mobile 4; knowledge — entity_interview 16, entity_create 10, evidence 7, knowledge_flow 6, dossiers 3, embedding_generation 3, graph 3, sources 2; planning — causality 3, storyboard 3, timeline 3, manuscript_scenes 2, drill_in 1; settings — ai_rules 13, settings 6, embedding_profiles 3, provider_models 1, updates 1; prompts 7; chat leg 1; setup — setup 15, no_ai_ai_rules 8, connection 5, no_ai 3; shell — help_centre 3. **Exemptions:** only `test_zen_e2e.py` passes `contrast_exempt_selector=DIM_EXEMPT` (4 sites: `:152,170,182,355`). **Reading for D12:** coverage is per-*flow*, not per-*route*; no file enumerates a route matrix, and several dialogs (§4) are reached inside flows rather than asserted as standalone faces — row 7.5's "NO route-matrix references" is confirmed in that precise sense, while its "per face" gloss understates 270 existing call sites (**amended** in §6). Task 2's promotion table should map §4's cells against this list. **U7 closed.**

## 8. U8 — full-forms `aria-describedby`/`aria-invalid` audit (rows 5.10–5.11)

Method: (a) `grep -rn 'aria-describedby' web app/capabilities --include='*.tsx'` non-test enumeration; (b) a python census of every non-test `.tsx` containing `<input|<textarea|<select` (40 files) counting controls vs `aria-describedby`/`aria-invalid`/`htmlFor` per file (`forms-audit.log`).

- **Census (non-test):** 26 lines mention `aria-describedby`, of which 3 are comments (`TopBar.tsx:467`, `RelationRows.tsx:20`, `ShelfHero.tsx:176`) ⇒ **23 real attributes**. Spec's "×26" counted lines incl. comments — **amended to 23 attributes / 26 lines**.
- **Patterns:**
  - *error-only wiring* (describedby → error when invalid, nothing otherwise): `BasisStep.tsx:291`, `NewBookDialog.tsx:277`, `PromptBar.tsx:135` (error elements exist and are referenced).
  - *hint-only wiring — GoalSetter defect confirmed:* `GoalSetter.tsx:169` `aria-describedby={fieldError ? undefined : hintId}`; the error is `<p role="alert">` **without an id** (`GoalSetter.tsx:176-180`), so on error the field is `aria-invalid` with *no* description and the hint unmounts. §4's goal-dialog cell re-proves this live.
  - *static wiring:* `UpdatesSection.tsx:186`, `endpointFormCard.tsx:99`, `RelationRows.tsx:129,142`, plus dialog-panel `aria-describedby` (`dialogPrimitives.tsx:123`, `storyboardPrimitives.tsx:133`, `timelinePrimitives.tsx:146`, `passageDialogs.tsx:149`, `TreeDialogs.tsx:369`, `WorkspaceStates.tsx:195`, `DeleteConfirmDialog.tsx:74`).
  - *conditional note:* `EntityCreateDialog.tsx:410`, `tasksSection.tsx:380`, `TopBar.tsx:487`, `WelcomePage.tsx:251`, `SceneEditor.tsx:1136,1160`, `ShelfPage.tsx:286`, `ShelfEmpty.tsx:119`.
- **Files with controls but no `aria-describedby` anywhere (27 of 40):** DossiersPage, LoreGraphPage, SourcesPage, ChipInput, Composer, StoryboardPage, eventDialogs, sceneEditDialog, PromptEditor, PromptsPage, AtelierDefaultsForm, SettingsPage, catalogCard, modelsSection, providersSection, profileForm (has aria-invalid, no describedby), AiRulesStep, StructureStep, EmbeddingFace, LlmFace, BookSettings (×3 aria-invalid, no describedby), SceneSplit, ShelfSearch, StatisticsBooks, ChatDock, `web/ui/aiOffDialog`, `web/ui/dramaticFormSelect`. Caveat: absence is a defect only where a hint/error text exists unreferenced; several files render no per-field hint/error. The census is the disposition list for D8 — **not** a claim of 27 violations.
- **Files with controls but no `htmlFor` (24 of 40):** may wrap controls in `<label>` or use `aria-label`; §4's axe label rules give the per-route verdict.
- Row 5.11 **confirmed and generalised**: three wiring patterns (error-only ×3, hint-only ×1, static ×rest), no shared standard — D8's point, now with the full census behind it.

**U8 closed** (audit complete; the standard itself is D8/Task 4).

## 9. Uncertainty closures (U1–U8)

| ID | Closure |
|---|---|
| U1 | **Closed** — §1: test-docs 873 passed, check PASS, test-frontend 2757 tests / 132 files PASS on this BASE. |
| U2 | **Closed for the driven matrix (as corrected in fix round 1)** — §4 browser cells: 105/105 distinct route-combo cells on the correct route (setup re-driven pre-completion + provisioning per-combo fresh DBs in fix1), dialogs/menus, and loading/error faces re-driven with selector waits (settings error, editor loading, editor error driven; boot/shelf-error observed-blank; route-loading fallback never observed — §4.4/§10). The single final BLOCKED-DATA cell is named in §4.5. |
| U3 | **Closed** — §5 states every recount's exact regex/command before its count; amended counts (2.10 ×115, 3.17 py-1.5 ×161, 5.5 method split 16/32 non-test lines, 5.8 102/172, 4.3 importers 46, 6.1 36 non-test / 58 all) supersede the unstated-method numbers. |
| U4 | **Closed** — §4 captures h1/h2 per rendered route/state; §5.3 gives the code-side per-file inventory (incl. LoreGraphPage 0 own-file h1 and h2). |
| U5 | **Accepted without blame (explicit non-goal):** no per-line blame for deltas; CHANGED shapes/counts are recorded without causal claims. |
| U6 | **Closed** — §5.7: all 16 workflow files (4,109 lines) read line-by-line in fix round 1, per-file gate verdicts tabled there. (The original “closed” claim covered only 451/4,109 lines — corrected.) |
| U7 | **Closed** — §7 (270 sites / 34 files / 1 exemption feature). |
| U8 | **Closed** — §8 (40 control-bearing files censused; 23 describedby attributes classified). |
## 10. Method deviations, limitations and concerns

- **R-A deviation (restated):** axe ran via scratch script with a11y.py's exact tag config but **without** its `contrast_exempt_selector` logic. Consequence: had the dimmed Zen feature flagged colour-contrast, it would have been reported verbatim — in the driven Zen state it did not flag (0 violations), so the exemption question is neither confirmed nor refuted by this audit; the E2E leg remains its only exercised proof. No other exemption exists in the tree to diverge from.
- **Loading/error faces re-driven in fix round 1 (async delays, selector waits; original sync-sleep captures superseded and excluded from axe totals):** settings error **driven** (abort `/api/settings**` -> page error face with `role=alert` “Die Einstellungen sind gerade nicht erreichbar” in 907ms); editor loading **driven** (6s delay on `/api/writing/**` -> WorkspaceLoading face, sr-only h1, at 1414ms); editor error **driven** (abort `/api/writing/**` -> WorkspaceStates `role=alert` at 1418ms) **with one serious axe colour-contrast violation** on the muted body text .leading-relaxed (danger-tint background) — the only axe violation in any valid cell; boot loading **observed-blank** (`[data-testid=shell-boot]` never appeared within 9s under a 6s all-API delay; blank parchment, dev-stack caveat applies); shelf all-abort **observed-blank** (no h1/main within 15s, settings retries pending); the shell-route-loading Suspense fallback was **never observed** in two attempts (statistics settles after the delay; fallback may flash faster than polling or the route does not suspend on that query). Blank cells are recorded as observed-blank with timings in §4.4, never as axe-clean coverage.
- **BLOCKED-DATA (final, 1 cell):** `dialog-releasenotes` only — ReleaseNotesDialog's sole mount is UpdateBanner on an available update (`UpdateBanner.tsx:126`); prerequisite: update-check state presenting a newer release. **Reclassified, not blocked:** `dialog-command-palette` is an intentional INTERIM #882 disabled chip (measured: disabled, note “Befehlspalette kommt später” — TopBar.tsx:19-21,464-479; no palette dialog exists in this wave, by design); `dialog-ai-off` is **driven** via settings (“KI wieder einschalten” PATCHes `ai_disabled:false` with no confirmation -> master switch off -> the same shared AiOffDialog as setup's ConnectionStep) and via setup's no-AI dialog (§4.4).
- **Filled-data states not seeded:** knowledge graph/dossiers, planning pages and statistics were driven in their natural empty states (0 entities/events/words). Entity-filled dossiers/graph states (e.g. EntityDossier's own h2) are code-proven only. Creating entities via the driven dialogs would have been possible real-UI seeding but was out of this drive's scope; Task 2 should not read empty-state heading counts as filled-state counts where §6 says so.
- **Workspace matrix state:** matrix route cells ran in the empty-chapter state (no scene editor, no ribbon/Zen door); the editor-with-scene state (`.ProseMirror`, ribbon Fokus/Verlauf/Export, Zen door) is evidenced desktop-light-only by the retry2 and fix-post cells. Scene text entry/typing and streaming were not driven.
- **Theme method:** dark cells are system-scheme emulation on a null server theme row (§2); the persisted-theme path (appearance toggle → server row → `data-theme`) was observed (settings radios "Hell/Dunkel/Systemstandard" measured as 1×1 sr-only inputs) but not switched, so no cell depends on a mutated settings row.
- **Target measurement caveat:** the collector counts sr-only native radios/checkboxes (1×1px) whose visible hit area is the wrapping label — settings' 19 sub-24 measures include eight such inputs. Counts are reported raw with this caveat; the non-sr-only residue (14×14 tree buttons, 16×16 role=radio indicator divs (owner not recorded in cell JSON), 17px-high text buttons) is the D3 substance.
- **Environment:** Node v24.16.0 vs `.nvmrc` 26 (recorded §1); all gates and drives passed on Node 24. Audit Postgres/API/web ran on non-default DB ports (55432) with default API/web ports (8000/3100) — see §1 for why.
- **Evidence location:** screenshots (68 original + fix1 shots), cell JSONs (198 records across original + fix1 drives; category breakdown in §4.6), recount/form/workflow logs live under `/tmp/opencode/ui-ux-audit-evidence/` and `/tmp/opencode/ui-ux-audit-evidence-fix1/` on this machine (scratch per R-E, not committed). The coordinator may copy them aside before scratch cleanup if Task 2 wants them preserved.
- **No product defect was fixed or softened in this task (R-E):** findings above (sub-24 targets, overflowEls clipping at 320px/settings, missing h1/h2 on five routes, banner-less setup routes and raw-header sprawl elsewhere, GoalSetter describedby drop, editor-error contrast violation, py-1.5/geometry sprawl, transition-all ×73, zero autocomplete) are stated as measured for the Phase 2 catalog.
