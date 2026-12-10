# Follow-ups

Implementations leave no debts, so there is no `follow-up` label. Work that remains
is a `bug` (a defect in shipped behavior) or an `enhancement` (a deliberately later
improvement with a trigger). The open lists are:

    gh issue list --label bug --state open --limit 300
    gh issue list --label enhancement --state open --limit 300

Each issue carries exactly one `area:` label (writing, knowledge, planning, chat,
settings, prompts, setup, brand, kernel, web, tooling, ci, docs — where it lives) and,
where its nature is one, a `kind:` label (test-gap, docs-drift, flake, a11y, i18n,
race, security).
Only bugs carry `severity:`. `AGENTS.md` states the rule. Epics carry neither.

Each wave's issues sit under an epic that lists them by shared trigger or wave,
never by `area:` — that is a label. The epic carries `epic`, and it closes with its
last child. Every open issue's body names the id it carried on this page ("Formerly
`F-46`"), so the plans and commit messages that cite an open id still resolve; a
closed id is in the table the Archive section points to.

| Wave / trigger | Epic |
|---|---|
| WP1 entity depth | #305 closed with its last child |
| WP2b context budget | #306 closed |
| WP3 markdown, demo, export | #307 closed with its last child |
| Reviews and audits outside a wave | #308 closed with its last child |
| WP4 prompt overrides | #375 closed with its last child |
| v2 foundation deferrals (§11) | #407 closed 2026-12-01; its 8 still-open deferrals (#408, #409, #411–#413, #415, #417, #418) are standalone `enhancement` issues |
| WP5 UI coherence | #423 closed 2026-12-01 |
| Schema migrations | #487 closed with its last child |
| UI vocabulary purge (2026-10-31 plan) | #526 closed 2026-12-01 |
| Prose typography and UI surfaces (2026-11) | #587 closed with its last child |
| GitHub platform (2026-11-05) | #607 closed with its last child |
| WP6 chapter and novel management | #635 closed 2026-12-01 |
| Provider presets and model profiles (2026-11) | #732 closed 2026-12-01 |
| Literary Modernism shelf pilot (2026-11) | #780 closed with its last child |
| W0 frontend rebuild (2026-11-13) — closed the frontend/E2E batch: 123 issues (spec: `docs/superpowers/specs/2026-11-13-frontend-rebuild-design.md`); the wave's own eleven follow-ups hung under index #841 | #307, #487, #780, #815, #831 closed with their last children; #841 closed 2026-12-01 with its last child #844; #842, #843, #845–#847, #849, #850, #852 and #853 closed with #859's merge, #848 closed from `1d9a63c15` |
| Shelf rebuild W3 (2026-11-15) — the shelf at `/` with everything real (plan: `docs/superpowers/plans/2026-11-15-shelf-rebuild-w3.md`; ledger: `docs/design/stitch/gaps/2026-11-15-shelf.md`, 28 rows); two owner decisions hung under index #861 | #862 landing fate and #863 hero quick menu closed from `2b8080abc` and `7a99fb6af`; #861 closed with its last child |
| W2 welcome/setup rebuild (2026-11-14) — the procedural cover module's three findings were fixed in-wave (none deferred) | #855 closed with children #856–#858 (the branch landed as PR #859) |
| Frontend rebuild W4 (2026-11-16) — the scene-centric writing workspace, zen focus, book settings + series create, the goal setters and the dock close (spec: `docs/superpowers/specs/2026-11-16-frontend-rebuild-w4-design.md`, plan: `docs/superpowers/plans/2026-11-16-frontend-rebuild-w4.md`; ledger: `docs/design/stitch/gaps/2026-11-16-w4.md`, 24 rows). Five PRs: #888 drafts (+ #889 round-2 corrections), #894 scene model + workspace read, #897 editor, #901 continuation, #904 zen + settings + fidelity gate. The round audit's owner decisions and the shelf-ledger handover closed in-wave | #865 closed 2026-12-09; #868–#883 (gap rows, until their waves land) are standalone `enhancement` issues; #896, #898–#900 and #902 closed; #905 (inheritance source, owner decision) resolved with this change from `feat/905-atelier-settings` (the atelier answers live on the user row, W4 ledger row 24); #866 and #867 closed from `112fd9be3`, #903 closed from `1d9a63c15` (master frames), #884, #885 and #887 closed (round-2 #889), #886 closed from `98e2fd41b`, #890–#893 closed from their port commits, #895 closed from `adaa4a4d` (rode #904) |
| Knowledge rebuild W5 (2026-11-19) — the knowledge capability's four surfaces (dock, lore graph, dossiers, sources) on the complete existing backend (spec: `docs/superpowers/specs/2026-11-13-frontend-rebuild-design.md`, plan: `docs/superpowers/plans/2026-11-19-knowledge-rebuild-w5.md`; SDD ledger: `.superpowers/sdd/2026-11-19-knowledge-rebuild-w5/progress.md` (lost with the W5 worktree — substance lives in git history and the merged PRs #913/#912/#923); gap ledger: `docs/design/stitch/gaps/2026-11-19-knowledge.md`, 12 rows). Three PRs: A dock, B graph+dossiers, C sources+E2E. Opened with Task 1 (dock scaffolding + findings) | #907 closed 2026-12-09; #908 (zen guard test load flake), #919 (shelf hero lore door, area: writing), #920 (generated INDEX.md still advertises the dead `/knowledge` path), #921 (job enqueue concurrency guard, race) and #922 (surface scaffolding hook) closed; #915 (dossier profile areas), #916 (AI sparring), #917 (original-document view, a11y) and #918 (re-embed door) are standalone `enhancement` issues; #910 (last-relation focus drop, a11y) closed from `c9ffed559`, #911 (TopBar mobile overflow, area: web) closed from `e2333d239`, #914 (create-entity door) closed with W9's PR 1; #918 (re-embed door) closed as already-fixed from `58d19a87a` (via PR #1215; the shipped door, stale notes retired 2026-12-10) |
| Planning rebuild W6 (2026-11-20) — the planning capability's three surfaces (Chronologie, Storyboard, Kausalitätsleiste) on the complete existing backend (spec: `docs/superpowers/specs/2026-11-20-planning-rebuild-w6-design.md`, plan: `docs/superpowers/plans/2026-11-20-planning-rebuild-w6.md`; SDD ledger: `.superpowers/sdd/2026-11-20-planning-rebuild-w6/progress.md`; gap ledger: `docs/design/stitch/gaps/2026-11-20-planning.md`, 22 rows). Three PRs: A opener + chronology, B storyboard + scene drill-in, C causality strip + E2E + ledger. Opened with Task 7 (the gap ledger) | #927 closed 2026-12-09; #932 (remap-422 refusal face browser-unreachable, area: web, test-gap) is a standalone `enhancement` issue; #930 (GET→PUT last-writer-wins window, area: planning, race) closed from `d9181fe10`; #928 (route-leave dirty-copy loss, area: planning, a11y) closed from `442d03dfa`, #929 (structures registry read endpoint, area: planning) closed from `ddd7ce1ac`. #926 (knowledge viewport containment) was filed by this wave's review round, hung under the W5 index #907 (its area's home), and closed from `e18625cfe` |
| Settings Allgemein W7 (2026-11-21) — the settings capability's general surface (`/settings`: Sprache & Aussehen applied at once on the existing seams, the Autoren-Profil form, the offline card derived from the tasks read), plus the wave opener (#928/#929/#926 + the causality disclaimer) and the BookSettings profile section's retirement (spec: `docs/superpowers/specs/2026-11-21-settings-general-w7-design.md`, plan: `docs/superpowers/plans/2026-11-21-settings-general-w7.md`; SDD ledger: `.superpowers/sdd/2026-11-21-settings-general-w7/progress.md`; gap ledger: `docs/design/stitch/gaps/2026-11-21-settings.md`, 7 rows). One PR (the owner's PR-für-PR rule). Opened with Task 6 (the gap ledger) | W7 epic #934 closed with its last child — #933 (a profile save can carry a stale or null locale, area: settings, kind: race, closed with the W8 opener); the ledger's other rows carry later triggers (W8, model, owner calls) and no issue |
| Settings AI-Regeln & Prompts W8 (2026-11-22) — the AI-Regeln surface (`/settings/ai-regeln`: providers, keys, models, per-task assignment with output profiles, System-Diagnose, the BookSettings pointer door), the prompts surface (`/settings/prompts`: the four-key editor with diff, preview and live test), the preview + live-test endpoints, the output-profile build and the driver-kind read (spec: `docs/superpowers/specs/2026-11-22-settings-ai-rules-prompts-w8-design.md`, plan: `docs/superpowers/plans/2026-11-22-settings-ai-rules-prompts-w8.md`; SDD ledger: `.superpowers/sdd/2026-11-22-settings-ai-rules-prompts-w8/progress.md`; gap ledger: `docs/design/stitch/gaps/2026-11-22-settings-ai-rules.md`, 16 rows). Three PRs (PR-für-PR): #939 opener + the locale-carry fix, #944 AI-Regeln, #948 prompts + preview/live-test (merged `e93526e3`). Opened with Task 13 (the gap ledger) | W8 epic #947 closed 2026-12-01 — #945 (the catalog output limit is editor-only — raw writes and named profiles exceed it kernel-side, area: kernel) and #946 (a failed detail refetch tears down the prompts editor and its dirty draft) closed, as did #1077 (a failed background refetch tears down the AI-Regeln sections and their typed answers); #940 (an in-flight settings read landing after the optimistic locale patch can still serve a save the stale locale, area: web, kind: race) resolved by `335a533d1` (rode the W8 opener), closed by hand, #949 closed as deliberate Codacy retirement (inactive configuration removed, no reconnect); #933 closed with the W8 opener |
| Assistant sessions W9 (2026-11-24) — the entity interview on the lore-graph page plus the create-by-hand path it hands over to: the session tables and five turn-based endpoints, the `knowledge.entity-interview` prompt key as the editor's fifth, `POST /api/knowledge/entities`, the panel with its type chooser, transcript, composer, proposal card and failure faces, and the handover into the create dialog (spec: `docs/superpowers/specs/2026-11-20-assistant-sessions-design.md`, plan: `docs/superpowers/plans/2026-11-24-assistant-sessions-w9.md`; SDD ledger: `.superpowers/sdd/2026-11-24-assistant-sessions-w9/progress.md` (deleted at the wave's close — substance lives in git history and the merged PRs); gap ledger: `docs/design/stitch/gaps/2026-11-24-entity-interview.md`, 30 rows). Three PRs (PR-für-PR): #956 create an entity by hand (merged `38e1e58a4`), #973 the session substrate and the interview prompt key (merged `61f715fae`), #974 the interview panel and the handover (merged `53f462cd5`). Opened with Task 12 (the gap ledger) | W9 epic #975 closed with its last child — #966 (an asyncpg unclosed-connection `ResourceWarning` at interpreter shutdown in some test runs, area: kernel, kind: flake) and #969 (a generator accepts `nav: true` without a path, area: tooling) closed 2026-12-02; #951–#955, #957 and #958 closed with PR 3; #967, #968 and #970–#972 closed with PR 2; #914 closed with PR 1; the gap ledger's other rows carry named later triggers and no issue |
| Localization hardening (2026-11-25) — a fourth language as a data change: the ordered language registry with generator-derived views, the typed failure vocabulary translated where a face renders, structured facts on the refusal wire, catalogs loaded as lazy modules on demand, and `:lang()` manuscript font stacks for Han-script text (spec: `docs/superpowers/specs/2026-11-25-i18n-architecture-hardening-design.md`, plan: `docs/superpowers/plans/2026-11-25-i18n-architecture-hardening.md`). Two PRs: #993 Tasks 0–12 and the wave's first fix tasks, #1046 the rest of the fix wave. Opened with Task 0 | Localization hardening epic #992 closed with its last child — #998, #1002, #1006, #1045, #1051 closed with #1046's merge; #994–#997, #999–#1001, #1003–#1005, #1038 and #1039 closed with #993's merge; #1040 closed from `main` |
| Formatting wave (2026-12-03) — italic and bold in scene text: the scene text format (`em`/`strong` markers) and the formatting control (spec: `docs/superpowers/specs/2026-11-30-formatting-wave-design.md`; ledger: `docs/design/stitch/gaps/2026-12-03-formatting-wave.md`, 11 rows; two PRs per §14: #1203 the Stitch round's archive, #1206 the port (in 0.8.0)). The checkpoint decisions D1–D6 and Q1/Q3/Q4 are settled in the spec | #1194 closed 2026-12-09; #1201 is a standalone `enhancement` issue; #1195–#1200 and #1202 closed with the port |
| Connection setup PR 3 Stitch round (2026-12-07) — the wizard's fifth step, `/setup/connection` (plan: `docs/superpowers/plans/2026-12-07-real-ai-without-fakes-pr3-plan.md`; ledger: `docs/design/stitch/gaps/2026-12-07-connection-setup.md`; round complete and decided 2026-12-07: 4 feature gaps F1–F4 and 5 draft gaps D1–D5) | PR 3a #1217 and PR 3b #1218 built F1–F3; status update 2026-12-10: F4's 360 px proof merged with PR 3d #1220 (2026-12-09); no epic number is recorded yet |

A new wave opens its epic and adds a row here. A fix closes its issue from the
commit that lands it: `Closes #<n>`. A pure NIT with no effect on behavior, quality
or gates is discarded without an issue or further triage.

## Decided not to act

The ten rows below are the set settled before this page became an index, and they are
frozen — not a place to file new decisions. A finding decided against today closes as
an issue carrying the condition that re-opens it. `Trigger` carries that condition for
these ten; re-open one as a new issue and leave its row alone.

| ID | Opened | Topic | Trigger | Where | Severity | Origin | Status |
|---|---|---|---|---|---|---|---|
| F-35 | 2026-10-26 | `str()` coercion of corrupt proposals | `None`-typed proposals coerce to "None"; unreachable because the parse refuses non-strings. Re-open only if parsing loosens. | `—` | minor | WP1 final review | parked |
| F-36 | 2026-10-26 | `IntegrityError` fallbacks mislabel non-unique | Deadlocks are not `IntegrityError`, so the fallback labels them as absence; unreachable today. Re-open if the error mapping changes. | `—` | minor | WP1 final review | parked |
| F-37 | 2026-10-26 | `_resolve_proposals` 500 on a corrupt row | Unreachable; the parse refuses the row first. Re-open if parsing loosens. | `—` | minor | WP1 final review | parked |
| F-38 | 2026-10-26 | `add_relation` and Accept discriminate one constraint differently | The two paths handle the same constraint differently. Re-open if a path with a free-text type appears. | `—` | minor | WP1 final review | parked |
| F-39 | 2026-10-26 | Fake candidate "Der" | Ruling-accepted fake output. Re-open only if fake behavior changes. | `—` | minor | WP1 final review | parked |
| F-40 | 2026-10-26 | `entityTypeLabel` shares the prototype slot | Unreachable because types are validated. Re-open if free-text types are allowed. | `—` | minor | WP1 final review | parked |
| F-41 | 2026-10-26 | Direct-API note `""` stored verbatim | Backend normalization is out of scope. Re-open if a new consumer normalizes notes. | `—` | minor | WP1 final review | parked |
| F-42 | 2026-10-26 | Relations key without `novelId` | Entity UUIDs are global and the server scopes reads. Re-open with a new consumer of the key. | `—` | minor | WP1 final review | parked |
| F-43 | 2026-10-26 | Missing relations pending state | Cosmetic; no spinner while relations load. Re-open if the load becomes user-visible. | `—` | minor | WP1 final review | parked |
| F-44 | 2026-10-26 | E2E does not pin announced-once, queue order, the eight-type filter or merge fold | Covered unit- and API-side; an E2E regression would be silent. Re-open when the E2E covers the extraction surface. | `—` | minor | WP1 final review | parked |

## Archive

Until 2026-10-29 this page carried every finding as a table: 101 rows. The 26
closed ones name their fix commit in `Status`; the 65 open ones became issues
#309 to #373; the 10 parked ones are the rows under "Decided not to act" above.
The table is this file one commit before the commit that replaced it:
`git show <sha>^:docs/superpowers/follow-ups.md`, where `git log --diff-filter=M --
docs/superpowers/follow-ups.md` names the candidates, newest first.
