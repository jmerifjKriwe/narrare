# Phase 2 Contract 2.10 — Help Content: Closure of the Remaining Gaps — Design

Spec for contract 2.10 (`ROADMAP.md:131`). Planning only: this document and its
plan (`docs/superpowers/plans/2026-12-12-phase-2-10-help-content-plan.md`) are the
deliverable of this wave. No product code, tests or E2E legs change until the
owner has decided the Owner decisions below and given a separate implementation release.

Lane: the built remainder (Seam 3) was Lane A — a new user-visible surface
(`docs/superpowers/plans/2026-12-10-documentation-seam-3-in-app-help-plan.md:11`,
Lane A per `AGENTS.md` "Two lanes"). The closure tasks in this spec are Lane A
wherever they exceed Lane B's caps (`AGENTS.md:125-129`: one capability
folder, ≤15 hand-edited files, ≤400 changed lines) — that is Tasks 1–6
(shell + multi-capability catalogs, 56 translation files, Seam 4's range,
conditional doors). Only Task 7 (three prose files, no surface change) is
Lane B. Per-task routing is stated in the plan's Global Constraints.

## Intent and why

Contract 2.10 reads (`ROADMAP.md:131`):

> Content for the per-capability help registry the generator already scans, plus
> a renderer over it, with coverage visible | The help centre

The audit (earlier premises, verified and corrected in the 2026-12-12 audit)
shows the contract was **largely built** by Seam 3 (PR #1277, `9c3099636`, on
main): content, renderer, coverage and E2E leg all exist. What remains is not a
new build. It is a short, honest list of stranded or never-landed remainders —
localized group headings and truthful AI-behaviour copy that landed on a
stranded branch (PR #1278), de/fr help topics (0/27 each), contextual doors that
the registry already declares but nothing wires, one undocumented new surface
(the Lore & Graph dock, #1315), one missed rename sweep (#1314), and prose that
still describes the help centre as unbuilt. This spec closes exactly those gaps
and explicitly refuses to rebuild what Seam 3 shipped.

## Goals

- Land the stranded help fix `69f6f69c7` **by hash** (localized group headings +
  de-promised AI-behaviour copy), not by branch name and not by re-typing it.
- Finish the truth sweep on main: Narratrix naming in `entity-interview.md`,
  the remaining verified EN prose drift (AI-assistant tab claim, workspace
  dock/goal-ring placement, a misquoted catalog string — § Content), the
  fr register slip in `shell.help.fallback`, and an honest topic for the
  Lore & Graph dock surface (#1315).
- Decide de/fr help topics on evidence (0/27 today) and, if the owner picks
  completion, author them against frozen EN by agents with owner review in the
  normal PR flow — the authorship rule the owner already set on 2026-12-10
  (`docs/superpowers/specs/2026-12-10-documentation-design.md`, owner decisions
  after builder check, 2: agents write the de/fr prose; register and terminology
  follow the catalogs, du-forms in de).
- Correct the documentation drift (ROADMAP, features index, CONSTRAINTS
  maintenance duty) so the prose stops claiming the help centre does not exist.
- Extend the shell E2E leg to the faces the closure actually adds (fr, localized
  group headings, translated bodies), within the existing affected-suite mapping.

## Non-goals

- **No rebuild of the built remainder.** Generator `scan_help`, the canonical
  `<capability>.<slug>` registry shape, `HelpCentreDialog`, the TopBar door and
  `docs/user/help-coverage.md` all ship; the plan touches them only as listed.
- **No new help-search, drawer, tour, video or support surface.** The Stitch
  draft draws those (`docs/design/stitch/screens/shell/help-center.html`); the
  shipped dialog diverges from it deliberately in Seam 3. Closing that Stitch
  gap is a separate design decision (owner decision 5), not 2.10's text.
- **No conflation of Seam 4 with help-topic translation.** Seam 4 is de/fr
  *prose user documentation* under `docs/user/{de,fr}/`; help topics live
  per-capability under `web/help/<locale>/`. Landing Seam 4 does not move the
  0/27 help coverage, and translating help topics does not land Seam 4. The two
  are separate decisions (2 and 3 below) with separate tasks in the plan.
- No generator redesign, no new gate type, no `capabilities.json` (none exists;
  the manifest is `capability.yaml` facts plus filesystem discovery — 2026-12-12 audit).

## IST — verified state on main (2026-12-12)

Base: `f7fb302ec` (main tip at audit time, PR #1315 merge), branch for this
planning wave `feat/phase2-210-help-content`. **Refresh 2026-12-14:** the
branch merged current main (`ba590083f`, merge `371a21024`, clean, no
conflicts); moved facts below are updated to the merged tree (EN topics now
27 incl. the landed `statistics` topic, ROADMAP lines +1, TopBar door at
`:555-562`, generator starts shifted). Generator-internal line refs not
updated here (in either file) still cite the planning base — re-grep at
implementation.
Decisions 1–6 below are unchanged; counts that derive from the topic
baseline moved with it (3A now reads 28×2: 27 landed + dock topic). Every line reference below was
verified in the 2026-12-12 audit and spot-checked again before writing this spec.

### Generator and registry — built

- `scripts/generate_capabilities.py:1048` (`scan_help`, was `:1030` at planning base): a capability
  carries help iff `app/capabilities/<id>/web/help/` exists (`:1058-1062`).
  Enforced rules, all via `HelpScanError` (`:987`): stray files or an unknown
  locale directory fail (`:1090-1103`); topic without `en/` fails (`:1121-1126`
  — en is the mandatory source); frontmatter fields are exactly `topic, title,
  surfaces, order` (`:1136-1146`); `topic` equals the filename stem (`:1147-1152`);
  `title` non-empty (`:1153-1155`); `surfaces` a string list, may be empty
  (`:1156-1162`); `order` an int if present, `bool` rejected (`:1163-1167`); the
  body's first heading must equal the frontmatter `title` (`:1189-1205`).
- **Hardening gate** (raise at `:1094`): every capability with `capability.yaml` and
  `web/` must ship `web/help/en/` or generation stops, naming each missing
  capability. Non-UI capabilities owe nothing.
- Locales come from `i18n/registry/locales.json` (`:159-212`); `surfaces` and
  `order` are read **only from the en file** (`:1186-1188`), title/body per
  locale. A topic exists in a locale iff the file exists.
- Generated registry `web/lib/generated/help.ts` (`HelpGroup`/`HelpTopic`
  `:10-28`): canonical id `<capability>.<slug>`, lazy `?raw` bodies with
  `stripFrontmatter`, `helpFor(surface, locale?)` sorts by `order`
  (default 1000, `:1206`) then slug and falls back to en with `fallback: true`.
- Coverage: `help_coverage` (`:1357`) → `docs/user/help-coverage.md`
  (generated, DO NOT EDIT, `:1-2` header), freshness-gated by
  `just check-generated`. Verified counts on main: **en 27, de 0, fr 0** (refresh: writing gained `statistics`);
  `docs/user/help-coverage.md` shows `✓ | — | —` on all 27 rows (statistics at `:61`).
- Generator tests: `scripts/tests/test_generate_help.py` (477 lines), plus the
  real-body test `web/lib/help.test.ts:13-37`. No generator change is needed
  for any core task in the plan.

### Content — 27 EN topics, with six stale spots

Topics live at `app/capabilities/<cap>/web/help/en/<slug>.md` (not under
`docs/user/` — corrected in the 2026-12-12 audit). Distribution (6 UI
capabilities): knowledge 5 (`dossiers`, `entity-interview`, `knowledge-dock`,
`lore-graph`, `sources`), planning 3, prompts 3, settings 6, setup 4, writing
6 (`ai-assistant`, `book-settings`, `bookshelf`, `statistics` (landed since
planning, order 15), `workspace`, `zen-mode`). The two planning topics
`causality`/`storyboard` were rewritten on main since the audit — current
EN is what Task 4 freezes against.
Every topic declares `help-centre` first in `surfaces`, plus one or two
contextual surface ids — **34 distinct contextual surfaces** in total (35
unique strings including `help-centre`; recounted 2026-12-14 after the
`statistics` topic landed with `writing-statistics`. Listed in the plan,
Task 6), none of them wired (§ Renderer). The
six UI capabilities are those with `web/`; a seventh capability without `web/`
owes no topics.

Stale on main:

1. `app/capabilities/knowledge/web/help/en/entity-interview.md:10,14` still says
   "The assistant asks/warns…". PR #1314 renamed the persona to Narratrix and
   swept only `writing/web/help/en/ai-assistant.md:15`; this file was missed.
2. `app/capabilities/setup/web/help/en/ai-rules.md:10,16-18,33` promises
   unimplemented behaviour (ghost text "after a 1.5 s pause", background
   causality checking, "Strict veto architecture active", Socratic questions
   during pauses). The same promises live in the setup UI strings
   (`app/capabilities/setup/web/i18n/{en,de,fr}.json`, `setup.aiRules.*`).
3. `app/capabilities/writing/web/help/en/ai-assistant.md:10` claims an
   **AI Assistant tab** in the inspector dock; the dock has no such tab (only a
   disabled foot chip), and the section heading reads "When the assistant
   cannot continue" instead of Narratrix. Keep `topic: ai-assistant` and the
   title unchanged (canonical id `writing.ai-assistant`).
4. `app/capabilities/writing/web/help/en/workspace.md:10,29` never mentions
   #1315's Lore & Graph dock tab, and places the daily-goal ring "in the dock";
   the ring lives in the left manuscript explorer
   (`app/capabilities/writing/web/ExplorerColumn.tsx`, re-verify at fix time).
5. `app/capabilities/setup/web/help/en/basis-and-structure.md:21` misquotes the
   catalog string as "how your writing assistant phrases its suggestions"; the
   shipped string (`setup/web/i18n/en.json:240`) says "questions".
6. `app/capabilities/settings/web/help/en/atelier-settings.md:14` claims
   "typography options take effect immediately"; twin string
   `settings.appearance.sub` in `app/capabilities/settings/web/i18n/{en,de,fr}.json:241`.
   Items 2 and 6 are fixed only in `69f6f69c7` (§ Stranded work); items 1 and
   3–5 are unconditional main-side fixes in the plan's Task 2.

Missing surface documentation: the Lore & Graph inspector-dock tab shipped by
#1315 (`app/capabilities/writing/web/LoreGraphDock.tsx`, `writing.dockTitle` at
`app/capabilities/writing/web/i18n/en.json:42`) has **no topic and no surface**.
The existing `knowledge/web/help/en/lore-graph.md` documents the knowledge
capability's graph *page* (`knowledge-graph`), a different surface.

### Renderer — built, one door only

`web/components/HelpCentreDialog.tsx` (305 lines; props `{ surface, open,
onClose, returnFocusTo? }` `:60-72`) is the only renderer. It groups
`helpFor(surface, locale)` topics by capability (`:101-122`), lazy-loads bodies
with stale-load dropping and click-to-retry (`:128-161,249-254`), marks
untranslated topics with the `shell.help.fallback` hint and `lang` attributes
(`:247,277,281-295`), renders markdown via the shared components with no
raw-HTML plugin (`:296`), and carries the accessibility hooks the tests use
(dialog semantics `:199-205`, focus return `:83-97`). There is **no
search/filter input** in the component.

The sole production caller is the TopBar chip:
`web/components/TopBar.tsx:555-562`, mounting
`<HelpCentreDialog surface="help-centre" … />` at `:556-557`. The dialog's own
comment (`HelpCentreDialog.tsx:7-11`) defers contextual doors: "a contextual
door later passes its own surface". No F1 binding, no other mount, no other
`helpFor` caller outside tests (verified by grep, 2026-12-12 audit).

**Group headings are not localized on main.** `groupLabel()`
(`HelpCentreDialog.tsx:54-58`, rendered `:237-239`) capitalises the capability
id, so a German reader sees "Knowledge", "Planning", … The unit test asserts
those English words under en (`HelpCentreDialog.test.tsx:130-131`).

### i18n catalogs — chrome localized, groups not

Register note: the product default is informal in both languages
(`web/lib/formality.ts:4-10` — du/tu; overlays carry only deviations), yet
`i18n/fr.json` `shell.help.fallback` (line 80) says "votre langue" — a
formal-register slip fixed in the plan's Task 2. The stranded commit also
sets fr `shell.help.group.settings` to "Réglages" while the live catalogs
say "Paramètres" (`shell.nav.settings`/`shell.menu.settings`); Task 2 aligns
the group label to the catalog term in a separate one-line commit so the
cherry-pick itself stays pure.

Central catalogs `i18n/{en,de,fr}.json:76-82` carry 7 `shell.help.*` keys per
locale (`button, close, empty, error, fallback, loading, title`), all present
in en/de/fr. The 6 group keys `shell.help.group.<capability>` exist only in the
stranded commit (2026-12-12 audit) — verified absent on main. Catalog parity is
generator-enforced (`generate_capabilities.py:292-306`): keys must land in all
three locales or `just generate` stops, so landing them is parity-safe.

### E2E — one shell leg, three help tests, two faces

`e2e/shell/test_help_centre_e2e.py` (228 lines since refresh; the three help
tests are unchanged at `:75`, `:97`, `:116` — later additions are skip-link
and crumb legs, no fr/coverage leg) asserts: en TopBar door → topic
body without frontmatter leakage, no fallback hint, axe-clean; the
German face shows the English body under the German fallback hint;
chip and dialog fit a 390px phone. It does **not** cover fr,
group-heading localization, any per-surface door (none exists), the
empty/loading/error states, or any translated body (none exists). Routing is
already wired: `scripts/affected.py:101-102,207-212` owes the shell suite for
changes to the dialog or any `web/help/**` file.

### Stitch draft — reference with conflicting authority status

`docs/design/stitch/screens/shell/help-center.html` (+ `.webp`, indexed at
`docs/design/stitch/README.md:191`) draws a right-hand drawer plus fullscreen
toggle, a search input, a floating "Hilfe (F1)" button, FAQ accordion, guided
tours, a shortcut card, a video card and a support box. The shipped modal
shares only the grouped-list-plus-body idea. Authority status conflicts in-repo:
`docs/design/stitch/README.md:3-8` calls screens a proposal record, "not a
decision and not a specification" (specs decide), while the Seam-3 spec
(`2026-12-10-documentation-design.md:133-137`) and plan put the renderer "under
Stitch authority" starting from this draft. Treat the gap as a Stitch-conformance
question (owner decision 5), not as a 2.10 contract gap: ROADMAP:130's text
(content, renderer, visible coverage) is met without search or a drawer.

### Stranded work — PR #1278, commit `69f6f69c7`, and Seam 4

PR #1278 (`03b095909`) is **merged but not on main**: `gh pr view 1278` shows
base `docs/doc-user-pages-seam-2`, head `docs/user-docs-translations`.
`git merge-base --is-ancestor 03b095909 main` exits 1. It merged into the
already-merged Seam-2 branch ~6.5 h after that branch's PR #1272 landed on
main, so GitHub recorded a merge whose content never reached main. Warning for
the implementer: the *local* branch `docs/doc-user-pages-seam-2` (`cec8edde3`)
is a stale ancestor of main via #1272, while `remotes/narrare/docs/doc-user-pages-seam-2`
is `03b095909`. **Branch names are ambiguous here; pin hashes.**

Commit `69f6f69c7` ("fix(help): state explicit AI behaviour in help and setup,
localize group headings", 13 files, 86+/45−; verified with `git show --stat`)
changes: `settings` atelier topic + `settings.appearance.sub` (de/en/fr);
`setup` ai-rules topic + 9 `setup.aiRules.*` strings (de/en/fr);
`i18n/{de,en,fr}.json` (+6 `shell.help.group.*` each: Wissen/Savoir,
Planung/Planification, Einstellungen/Réglages, Einrichtung/Configuration,
Schreiben/Écriture, Prompts/Prompts); `HelpCentreDialog.tsx`
(`GROUP_LABEL_KEYS` → `t("shell.help.group.<id>")`, raw-id fallback) and its
test (de headings assert "Wissen"/"Schreiben", no English headings).
Issue #1276 was closed referencing this commit — but #1276's own trigger was
"when de/fr topics land", which has still not happened; the closure is
premature as written and becomes accurate for group headings only once the
commit is on main. `69f6f69c7` cherry-picked cleanly against the 2026-12-12 main (verified by
replay, exit 0). Refresh note: the setup/settings catalogs it touches have
since changed on main, so implementation must re-assert the diff and expect
possible conflicts in those i18n files (resolve from the stranded text —
plan Task 1 Step 2). The clean
`git merge-tree --write-tree main 69f6f69c7` covers only the tip merge
`3e63570f5`, which already reconciled main once — it does **not** validate a
9-commit Seam-4 replay: replaying the series conflicts at `dae127c27` in
`scripts/tests/test_doc_paths.py` (main's `docs/user/**/*.md` glob vs the
commit's older `*.md` + `*/*.md` pair). The plan's Task 3 names the
resolution (keep main's `**`, take the reconciled regression test from the
`69f6f69c7` tree). The other 9 commits in `main..69f6f69c7` are Seam 4:
`docs/user/{de,fr}/{glossary,guide,import-export,install,reverse-proxy,troubleshooting}.md`
(`927efe807`, `764feccb1`, then alignment fixes `ed02692bc`, `24019fb4c`,
`0f4779aa9`, `dd389c198`), the doc-paths gate extension (`dae127c27`), hub
links (`c292c399b`) and the Seam-4 plan (`8be4b961f`). **Seam 4 contains zero
help-topic translations** — even at `69f6f69c7`, help de/fr counts are 0.

### Documentation drift — prose still says "unbuilt"

- `ROADMAP.md:101-102`: "The help centre has a content contract and no
  renderer; it waits for the content." False since #1277; the paragraph
  (`:98-102`) still lists the help centre under "Not in this phase".
- `docs/features/INDEX.md:188`: Help centre row state `designed` — should be
  `live` (the unit of `2` is the phase, which stays), **with the row text
  narrowed in the same commit**: `live` is defined at `INDEX.md:15-22` as
  surface + backend + E2E, and the row's "per surface" wording is only true
  once doors exist — under decision 4A the honest text is "grouped by
  capability, per-surface doors deferred" (plan Task 7 Step 2).
- `docs/_shared/CONSTRAINTS.md:67-86` ("The shape of a capability") has no help
  duty at all (`grep -i help` → no matches), although the documentation design
  required one (`2026-12-10-documentation-design.md:147-148`: "a capability
  ships its help topics (at least en) together with its surfaces"). The
  generator half of that duty shipped (`:1085-1096`); the CONSTRAINTS half did
  not.

## What is already built — and therefore not rebuilt

EN content for all 6 UI capabilities (27 topics after the refresh merge), the hardened generator with a
failing gate for UI capabilities without en topics, the generated registry and
`helpFor` with honest en fallback, the `HelpCentreDialog` renderer with
grouping, fallback marking, error/empty states and focus discipline, the TopBar
door, the visible and CI-gated coverage report, the shell E2E leg, and the
affected-suite routing. Any approach below starts from these facts; none
reopens them.

## Remaining gaps after the audit

| # | Gap | Evidence |
|---|---|---|
| G1 | Localized group headings absent (`shell.help.group.*` × 6 × 3 locales + dialog lookup) | § i18n; only in `69f6f69c7` |
| G2 | False AI-behaviour promises in `ai-rules.md` + setup strings; typography promise in `atelier-settings.md` + `settings.appearance.sub` | § Content; only in `69f6f69c7` |
| G3 | de/fr help topics 0/27 each (en fallback shown honestly) | § Generator counts |
| G4 | 34 declared contextual surfaces unwired; only the global `help-centre` door exists | § Renderer, § Content |
| G5 | Lore & Graph dock (#1315) undocumented: no topic, no surface | § Content |
| G6 | Remaining EN drift: "The assistant" ×2 in `entity-interview.md` (missed by #1314), false AI-assistant-tab claim + assistant heading in `ai-assistant.md`, workspace dock/goal-ring errors, misquoted string in `basis-and-structure.md`; fr `votre langue` register slip in `shell.help.fallback` | § Content, § i18n |
| G7 | Seam 4 prose docs stranded in PR #1278 (12 files + gate + links) — *separate from G3* | § Stranded work |
| G8 | Doc drift: `ROADMAP.md:101-102`, `docs/features/INDEX.md:188`, missing duty in `docs/_shared/CONSTRAINTS.md:67-86` | § Documentation drift |
| G9 | E2E gaps that become testable only as G1/G3/G4 land: no fr leg, no group-localization leg, no translated-body or per-surface leg | § E2E |

Stitch-only divergences (drawer, F1, search, tours, video, support box) are
**not** listed as gaps against ROADMAP:130; see owner decision 5.

## Approaches considered

The three approaches differ in how much of G1–G9 they close in this wave. The
sub-decisions (cherry-pick vs rewrite; de/fr authorship; per-surface yes/no) are
decided inside them and numbered as owner decisions below.

### A — Recommended closure: stranded fix + truth + full de/fr, doors deferred

Cherry-pick `69f6f69c7` by hash (G1, G2); sweep G6 and add the dock topic (G5);
author de/fr for all 27 landed topics (incl. `statistics`) plus the new dock topic (28 total)
against frozen EN (G3) by agents, owner-reviewed (G9 fr/de legs follow); land Seam 4 as its own sequenced PR (G7, separate);
correct the prose (G8). Per-surface doors (G4) are inventoried, filed as one
`enhancement` with its trigger, and **not** wired in this wave — the registry
readiness Seam 3 built is the contract's "renderer over it", and each door is
new user-visible surface (Lane A per door cluster) that references no broken
behaviour today.

Trade-offs: closes every contract-visible gap except doors/search; de/fr is the
only large new authoring (56 short files, ~1,450 lines) with terminology-review
cost. Risk is bounded because the EN truth fixes (Task 1–2) land *before* the
freeze translations are written against.

### B — Minimal en-only closure: stranded fix + truth, locales deferred

Cherry-pick `69f6f69c7` (G1, G2), sweep G6/G5, correct prose (G8), extend E2E
for group localization only (G9 partial). De/fr topics stay at 0/27 with the
honest fallback hint; G3/G4 become filed enhancements.

Trade-offs: smallest wave, and defensible on the Seam-3 spec text — de/fr topics
were called "optional per contract; coverage report shows the state"
(`2026-12-10-documentation-design.md`, Seam 3). But it declares 2.10 complete
while the help centre's bodies remain English-only inside a trilingual UI, and
it leaves #1276's stated trigger ("when de/fr topics land") permanently
unmet while its symptom (English group headings) is fixed. Honest only if the
closure statement says so explicitly.

### C — Maximal: A plus all doors and Stitch conformance — rejected

Everything in A, plus wiring all 34 contextual doors (+ `writing-lore` from Task 2) (G4) and rebuilding the
dialog to the Stitch drawer/search/F1 model (decision 5C).

Trade-offs: rejected as disproportionate for 2.10. It turns a closure wave into
a second renderer wave: 34 new doors across 6 capabilities (each a Lane A task
cluster with its own review and E2E), plus a Stitch harmonization round to
resolve the authority conflict in § Stitch, before a single door's need is
proven by usage. The plan keeps C's door inventory ready (Task 6 conditional
clusters) so the owner can still pick it with eyes open.

Recommendation: **A**, with decisions 4–5 as stated (doors deferred with an
inventory-backed enhancement; Stitch conformance not part of 2.10).

Sub-decision: cherry-pick vs rewrite `69f6f69c7`. **Cherry-pick** (recommended):
the commit is reachable, its tests are written, overlap analysis and
`merge-tree` simulation are clean, and re-typing 13 files only to re-derive the
same strings invites drift from the reviewed stranded text. Rewrite would be
justifiable only if review of the stranded diff itself fails. Pin the hash —
never the branch name (§ Stranded work).

Sub-decision: de/fr authorship. Specifying "translate" as an external,
separate step vs "agents author, owner reviews" is already decided for de/fr
prose by the owner (2026-12-10, cited under Goals). This spec applies that rule
to help topics: agents author de/fr against the frozen EN topics, terminology
and register follow the existing catalogs (du-forms in de), the owner reviews in
the PR flow. No machine-translation-only shortcut: a translated topic whose
first heading differs from its frontmatter `title` fails generation anyway
(`:1189-1205`), and UI-term consistency is a review item, not a generator item.

Sub-decision: per-surface doors yes/no. **No for this closure** (approach A):
the dialog already filters by `surface` (proven by unit fixtures), so readiness
is real, but no surface today has a broken or missing path to help — the TopBar
door reaches every topic. If the owner later picks pilot doors (decision 4B),
the mechanism choice — one mounted door per surface vs. a single TopBar door
with shell-context pre-selection of the active surface — is made at that gate
and recorded in Task 6; this wave decides neither. Doors are filed, inventoried, and triggered by the
first surface that proves the need (the enhancement's body states this).

## Owner decisions

Numbered for the lead report. Each states options and the recommendation; the
plan's conditional tasks key off these numbers.

1. **Stranded commit `69f6f69c7` (13 files: G1+G2).**
   - A (recommended): cherry-pick by hash onto main as the first implementation
     task; verify the 13-file diff, regenerate, run the dialog + generator
     tests; keep the original message and verify #1276's state at landing time.
   - B: rewrite the same change by hand. *Rejected: duplicate effort, drift risk.*
   - C: drop it and keep English group headings + the false promises. *Rejected.*
2. **Seam 4 in PR #1278 (9 further commits, G7 — prose docs, not help topics).**
   - A (recommended): land as a **separate, sequenced** cherry-pick series by
     hash in its own PR (may branch before decision 1 — merge order between the
     two is irrelevant; land before plan Task 4 so the Seam-4 glossaries exist
     as terminology sources), each commit's docs gate run in order; never
     bundled into the help-closure commits.
   - B: bundle with decision 1. *Rejected: mixes a ~3,000-line prose-docs range
     into a 13-file help fix and hides both diffs in review.*
   - C: defer/drop Seam 4 and re-author de/fr prose docs later. Acceptable only
     if the owner consciously retires the Seam-4 scope; the stranded commits
     then stay reachable-but-unlanded, which must be said in the closure note.
3. **de/fr help topics (G3, 0/27 each).**
   - A (recommended): author all 28 × 2 topics (`web/help/{de,fr}/` — 27 landed incl. `statistics`, plus the Task-2 dock topic) by agents
     against EN frozen after decisions 1–2 of the plan's Tasks 1–2; owner
     reviews in PR flow; coverage ends 28/28/28 (27 landed + dock topic).
   - B: de first (28 files), fr as a staged follow-up. Halves the authoring
     step; leaves a visible fr hole and a second wave.
   - C: defer; keep en fallback + coverage honesty and declare 2.10 closed on
     the Seam-3 "optional per contract" reading (approach B above). Only honest
     with an explicit closure caveat.
4. **Contextual per-surface doors (G4, 34 declared surfaces).**
   - A (recommended): defer; file exactly one `enhancement` (area `web`) whose
     body carries the 34-surface (+ `writing-lore`) inventory and the trigger "first surface with
     proven contextual-help need"; no door wired in this wave.
   - B: pilot doors on a small owner-named subset (e.g. writing workspace,
     knowledge graph, one settings cluster) as proof, rest deferred as in A.
   - C: wire all 34 doors now (+ `writing-lore`) (plan Task 6 activates per-capability Lane A
     clusters; largest option, needs its own sizing at the gate).
5. **Stitch conformance beyond the shipped modal (search input, drawer, F1,
   tours/video/support).**
   - A (recommended): out of scope for 2.10; record the divergence in the
     closure note. The draft remains a proposal record per
     `docs/design/stitch/README.md:3-8`.
   - B: add the dialog search/filter only (bounded UI change, its own task).
   - C: full conformance — requires a Stitch harmonization round first to
     settle the authority conflict; separate wave, separate spec.
6. **Lore & Graph dock documentation shape (G5).**
   - A (recommended): new EN topic `writing/web/help/en/lore-graph.md`
     ("Lore & Graph in the Writing Workspace", surfaces `help-centre`,
     `writing-lore`, order between `workspace` and `zen-mode`), de/fr under
     decision 3A. Distinct canonical id `writing.lore-graph` from the knowledge
     graph-page topic.
   - B: fold a section into the existing `writing` `workspace.md`. Cheaper, but
     the dock surface stays unaddressable by `helpFor('writing-lore')` and the
     future door (decision 4) has no topic to open.

## Affected surfaces and files (recommended approach A)

| Area | Files | Tasks (plan) |
|---|---|---|
| Dialog + group headings | `web/components/HelpCentreDialog.tsx`, its test; `i18n/{en,de,fr}.json` (+6 keys each) | 1 |
| AI-behaviour truth | `setup` ai-rules topic + `setup/web/i18n/{de,en,fr}.json`; `settings` atelier topic + `settings.appearance.sub` ×3 | 1 |
| EN truth sweep | `entity-interview.md:10,14`; `ai-assistant.md:10` + assistant heading; `workspace.md:10,29`; `basis-and-structure.md:21`; `i18n/fr.json:80` (register) + fr group-settings label alignment | 2 |
| Dock topic | create `writing/web/help/en/lore-graph.md`; generated `help.ts` + coverage regenerate | 2 (de/fr in 4) |
| Seam 4 (separate PR) | `docs/user/{de,fr}/*.md` (12), `scripts/tests/test_doc_paths.py`, `README.md`, `docs/README.md`, `SECURITY.md`, en `import-export.md`/`reverse-proxy.md`, Seam-4 plan doc | 3 |
| de/fr topics | create 56 files `app/capabilities/*/web/help/{de,fr}/*.md` (28×2); coverage regenerates to 28/28/28 | 4 |
| E2E | `e2e/shell/test_help_centre_e2e.py` (+fr leg, group-heading leg, translated-body leg) | 5 |
| Doc drift | `ROADMAP.md:101-102`, `docs/features/INDEX.md:188`, `docs/_shared/CONSTRAINTS.md:67-86` | 7 |
| Conditional doors | per capability hosts for the 34 surfaces (+ `writing-lore`) (decision 4B/C only) | 6 |

Generated files (`web/lib/generated/help.ts`, `docs/user/help-coverage.md`,
catalogs view) are never hand-edited; they regenerate via `just generate`.

## Dependencies

- Seam 3 on main (#1277) — landed; this wave builds on it, never reopens it.
- EN freeze point: decisions 1 (G1/G2) and Task 2 (G5/G6) must land **before**
  any de/fr authoring, or translations cement the false promises they replace.
- #1314 (Narratrix name) and #1315 (Lore & Graph dock) — landed; Tasks 2/6
  reference their surfaces and naming.
- Catalog parity (`generate_capabilities.py:292-306`) — group keys land in all
  three locales in one commit (Task 1 does this by construction).
- Affected-suite routing (`scripts/affected.py:101-102,207-212`) — already maps help
  changes to the shell E2E suite; Task 5 extends that leg, no routing change.
- Issue #1276 state — to be re-read at implementation time; its closure
  premise ("when de/fr topics land") is only satisfied under decision 3A.
- Stitch: only decisions 4B/C or 5B/C create Stitch obligations; the
  recommended path needs none.

## Risks

- **Branch-name ambiguity (highest operational risk).** Local vs remote
  `docs/doc-user-pages-seam-2` point at different commits (§ Stranded work). A
  cherry-pick or merge by name can land the stale ancestor or nothing. Mitigation
  in the plan: every stranded-range step pins full hashes and asserts the
  expected `git show --stat` file counts before applying anything.
- **Translating against unfrozen EN** cements G2's false promises in two more
  languages. Mitigation: hard ordering Tasks 1–2 → freeze → Task 4.
- **Terminology/register drift across 52 files** (UI terms differ from catalogs;
  de Sie-forms creep in). Mitigation: catalogs are the terminology source, the
  generator catches heading/title mismatches, and the owner review is the
  register gate — budgeted in the size estimate, not assumed away.
- **Partial-locale edits break generation.** Adding a `shell.help.group.*` key
  to only some catalogs fails `just generate` (parity `:292-306`). Mitigation:
  Task 1 lands all 18 keys atomically via the cherry-pick.
- **Silent empty doors (only under decision 4B/C).** A door passing a surface
  string no topic declares renders `shell.help.empty` — visible, not broken,
  but a review finding. Mitigation: Task 6 checks each door's surface against
  the frontmatter inventory before wiring.
- **Premature #1276 closure reused as completion evidence.** The issue was
  closed on a stranded branch with its trigger unmet. Mitigation: the closure
  note (plan Task 8 Step 5) states the accurate end state instead of citing the closure.
- **Scope creep toward the Stitch draft.** Search/drawer/tours are attractive
  and unbounded. Mitigation: decision 5A keeps them out; anything else is a
  new decision, not a task-side addition.

## Size

Recommended approach A, excluding the separately-gated Seam-4 PR:

- Task 1: already written (13 files, 86+/45−) — review + regenerate + gates.
- Task 2: ≈8–10 line edits across 5 EN help topics + 2 fr catalog lines,
  1 new EN topic (~30 lines) + regeneration.
- Task 4 (decision 3A): 56 new files × 20–36 lines ≈ 1,450 lines of prose,
  authored in two locale commits; the review surface, not the writing, is the
  cost driver. Decision 3B halves the first step (de only); 3C removes it.
- Task 5: E2E additions to one 228-line file (est. +60–100 lines).
- Task 7: three prose edits, each a few lines.
- Seam 4 as its own PR (decision 2A): 9 already-written commits, ~3,000 lines
  of prose docs + gate; cost is sequencing and gate runs, not authoring.
- Decision 4C (all doors) is the only option that changes the order of
  magnitude: 34 doors (+ `writing-lore` = 35) × 6 capability clusters, each Lane A —
  sized separately at the gate if chosen, not pre-estimated here beyond
  "largest option".

Total for A without 4C/5C: one moderate implementation wave — no new
subsystem, no schema, no generator change, no new gate type.

## Verification strategy (for the implementation wave, not this planning wave)

Per `AGENTS.md` ("Verify": a gate counts only when its output was read):
`just generate` → `just check-generated` (coverage freshness), `just check`,
`just test-file scripts/tests/test_generate_help.py` (pytest only —
`justfile:146-147`) and `pnpm --dir web exec vitest run
web/components/HelpCentreDialog.test.tsx web/lib/help.test.ts`, `just test-e2e-file
e2e/shell/test_help_centre_e2e.py`, and `just verify` for the suites the change
touches (affected routing already owes the shell suite). Final evidence:
topic counts per locale from the filesystem, `help-coverage.md` rows,
`shell.help.group.*` present in all three catalogs, and a grep showing no
remaining "The assistant" persona reference in help topics. Lane A requires one
reviewer per task and one whole-branch review before merge.

## Left to the builder (implementation wave)

- Exact commit sequencing at landing (cherry-pick preserves `69f6f69c7`'s
  message; the repo's commit trailer/hook rules apply at implementation time).
- The enhancement issue text for decision 4A (inventory is § Content / plan
  Task 6; trigger wording per `AGENTS.md` Issues rules).
- Whether `ROADMAP.md:131`'s contract row gains a status marker at closure —
  the row is contract text; the `:100-101` correction is the mandatory drift fix.