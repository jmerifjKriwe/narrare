# Phase 2 Contract 2.10 — Help Content Closure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close contract 2.10's remaining gaps on top of the shipped Seam-3 remainder — land the stranded group-heading/AI-truth commit by hash, finish the six-item EN truth sweep (Narratrix, false tab/ring/quote claims, fr register) and the Lore-&-Graph-dock topic, author de/fr help topics against frozen EN (decision 3A), extend the shell E2E leg, land Seam 4 as a separate sequenced PR, and correct the ROADMAP/INDEX/CONSTRAINTS prose — without rebuilding the generator, registry, dialog or TopBar door.

**Architecture:** Four seams in fixed order: (1) rescue — cherry-pick `69f6f69c7` by hash (13 files: `shell.help.group.*` ×6×3 locales, dialog `GROUP_LABEL_KEYS`, de-promised setup/settings strings + topics) and a small truth sweep (Narratrix/drift fixes in the EN topics incl. the fr register slip, new `writing.lore-graph` topic); (2) separate — Seam 4's 9 stranded commits as their own PR, never bundled; (3) localize — 56 de/fr topic files (28 topics × 2 locales: 27 landed incl. `statistics`, plus the Task-2 dock topic) mirroring frozen EN frontmatter, coverage regenerating to 28/28/28, then E2E legs for fr, group headings and translated bodies; (4) truth-up — ROADMAP/INDEX/CONSTRAINTS corrections and whole-branch verification. Per-surface doors (34 declared surfaces, + `writing-lore` after Task 2 = 35) are a conditional seam activated only by owner decision 4B/C.

**Tech Stack:** Python capability generator (`scripts/generate_capabilities.py`, `scan_help`/`help_coverage`), TypeScript/React shell (`HelpCentreDialog`, generated `help.ts`), i18n catalogs (`i18n/{en,de,fr}.json`), pytest + Playwright-style shell E2E (`e2e/shell/test_help_centre_e2e.py`), just (`generate`, `check-generated`, `check`, `test-file`, `test-e2e-file`, `test-docs`, `verify`).

**Spec:** `docs/superpowers/specs/2026-12-12-phase-2-10-help-content-design.md` (audit evidence, approaches A/B/C, owner decisions 1–6). Contract: `ROADMAP.md:131`. Predecessor: `docs/superpowers/plans/2026-12-10-documentation-seam-3-in-app-help-plan.md` (Seam 3, PR #1277 — built, not reopened).

## Global Constraints

- Contract 2.10 format is fixed and already enforced: path `app/capabilities/<name>/web/help/<locale>/<topic-slug>.md`; frontmatter fields exactly `topic` (= filename stem), `title`, `surfaces`, optional `order`; first body heading equals `title` (`scripts/generate_capabilities.py:1154-1205`). No new fields, no generator change in the core tasks.
- en is mandatory; de/fr topics are optional per topic with en fallback flagged `fallback: true` in the generated registry. A locale dir outside `i18n/registry/locales.json` fails generation.
- Shell reaches capability content only through the generated table (`web/lib/generated/help.ts`, `helpFor`); the dialog imports nothing from capability folders. No raw HTML: markdown renders with the shared components, no rehype-raw.
- Generated files are never hand-edited: `web/lib/generated/help.ts`, `docs/user/help-coverage.md`, catalog views regenerate via `just generate` and must stay fresh under `just check-generated`.
- New shell strings land in **all three** catalogs in the same commit, keys sorted — catalog parity is generator-enforced (`generate_capabilities.py:292-306`); a partial locale edit stops `just generate`.
- **Hashes, never branch names, for stranded work.** Local `docs/doc-user-pages-seam-2` (`cec8edde3`) and `remotes/narrare/docs/doc-user-pages-seam-2` (`03b095909`) diverge; every rescue step pins full hashes and asserts expected file counts before applying.
- EN freezes before translation: Tasks 1–2 land before Task 4 writes any de/fr file, so translations never cement the G2 false promises (`ai-rules.md`, typography claim).
- de/fr prose authorship: agents write, owner reviews in the PR flow; terminology follows the existing de/fr UI catalogs; de uses du-forms (owner decision, `2026-12-10-documentation-design.md`, builder-check decisions §2).
- Lane routing (`AGENTS.md:125-129` caps Lane B at one capability folder, ≤15 hand-edited files, ≤400 changed lines, no new surface): Tasks 1, 2, 3, 4, 5 and (conditional) 6 are **Lane A** — one implementer + one reviewer per task, whole-branch review, E2E leg. Task 1 crosses shell + two capability folders; Task 2 touches four folders + shell catalogs; Task 3 is ~19 files / ~3,200 lines; Task 4 (3A/3B) is 56/28 new files across six folders at ~1,450/~725 lines. Only Task 7 (three prose files, no surface/E2E change) is Lane B. Generated files do not count toward the caps but do not rescue Tasks 1–6 either — their hand-edited remainders already exceed them.
- Commits: conventional commits; `feat`/`fix` user-visible commits carry the repo's one-line `User-visible:` per the commit hook; agent commits end with trailer `Assisted-by: OpenCode (<model>)` via `git commit --trailer`. A gate counts only when its output was read (`AGENTS.md` Verify).

## Review Focus

1. Cherry-pick by branch name lands the stale local Seam-2 ancestor instead of `69f6f69c7` — every step asserts the hash and the 13-file stat first.
2. A de/fr topic whose first heading ≠ frontmatter `title` (after stripping `*`/backticks) hard-fails generation (`:1189-1205`) — title/heading pairs are checked per file before `just generate`.
3. Partial-locale catalog edits (a `shell.help.group.*` key in en only) break parity at `just generate` — the 18 keys land atomically with the cherry-pick.
4. de/fr bodies written before the EN freeze re-publish the false AI promises in two more languages — task order is the control; reviewers reject any Task-4 diff against pre-Task-1 EN.
5. A contextual door (conditional Task 6) passing a surface string no topic declares renders the honest empty state — indistinguishable from "help exists but is empty" to a user; surface strings are checked against the frontmatter inventory (§ Task 6 list) before wiring.

---

### Task 0: Owner-decision gate and hash pinning

**Files:**
- Read: `docs/superpowers/specs/2026-12-12-phase-2-10-help-content-design.md` (Owner decisions, decisions 1–6)
- No files modified in this task.

**Interfaces:**
- Consumes: the lead report's numbered owner decisions.
- Produces: a recorded decision set (1A/B/C, 2A/B/C, 3A/B/C, 4A/B/C, 5A/B/C, 6A/B) that activates or skips Tasks 3, 4 (partial), 6 and the optional part of 5. Recommended set: 1A, 2A, 3A, 4A, 5A, 6A.

- [ ] **Step 1: Record decisions.** Get decisions 1–6 from the spec's Owner decisions answered (lead/owner). If any decision differs from the recommendation, note the plan consequence: 1B → Task 1 becomes a hand-written rewrite of the same 13 files; 1C → skip Task 1 and the group-heading E2E in Task 5; 2C → skip Task 3 entirely and state Seam-4 retirement in the closure note; 3B → Task 4 writes de only and fr becomes a staged follow-up task identical in shape; 3C → skip Task 4 and the translated-body legs in Task 5, closure note carries the en-only caveat; 4B → Task 6 wires only the owner-named pilot surfaces; 4C → Task 6 wires all 34 (+ `writing-lore`); 5B → add the § Task 6B search step; 5C → stop: needs a Stitch round and a new spec before any dialog rebuild; 6B → Task 2 edits `workspace.md` instead of creating `lore-graph.md`.
- [ ] **Step 2: Pin and assert hashes (no application).** Run:
  `git cat-file -t 69f6f69c7a920cc388d5292fb7fc35604e054244` → `commit`;
  `git merge-base --is-ancestor 69f6f69c7 main; echo $?` → `1` (not on main);
  `git show --stat 69f6f69c7 | tail -2` → `13 files changed, 86 insertions(+), 45 deletions(-)`.
  Branch the implementation from current main; do not work on any `docs/*seam*` branch name.
- [ ] **Step 3: Re-read issue #1276 and PR #1278 state** (`gh issue view 1276`, `gh pr view 1278`). Record the end state the closure note must correct (premature closure; merged-into-stale-base). Do not edit issues from product code commits.

### Task 1: Rescue `69f6f69c7` — localized group headings + AI-behaviour truth

**Files:**
- Cherry-pick: `69f6f69c7` — exactly these 13 files (asserted in Step 1):
  `app/capabilities/settings/web/help/en/atelier-settings.md`,
  `app/capabilities/settings/web/i18n/{de,en,fr}.json` (`settings.appearance.sub`),
  `app/capabilities/setup/web/help/en/ai-rules.md`,
  `app/capabilities/setup/web/i18n/{de,en,fr}.json` (9 `setup.aiRules.*` strings),
  `i18n/{de,en,fr}.json` (+6 `shell.help.group.*` keys each at `:81-86`),
  `web/components/HelpCentreDialog.tsx` (`GROUP_LABEL_KEYS`, `groupLabel(cap, t)` with raw-id fallback; generator untouched),
  `web/components/HelpCentreDialog.test.tsx` (+de-headings test: "Wissen"/"Schreiben" present, "Knowledge"/"Writing" absent)
- Regenerate: `web/lib/generated/*` catalog view, `docs/user/help-coverage.md` (unchanged content, freshness proof)

**Interfaces:**
- Consumes: Task 0 hash assertions; current main where none of the 13 files changed since merge-base `2e8f2b9c5` (replay-clean against the 2026-12-12 main; the setup/settings catalogs in the commit have since changed on main — re-assert the diff at implementation).
- Produces: localized group headings on the existing dialog (no prop/signature change: still `{ surface, open, onClose, returnFocusTo? }`, `HelpCentreDialog.tsx:60-72`); EN truth baseline that Task 4 freezes against.

- [ ] **Step 1: Assert the diff before applying.** `git show --stat 69f6f69c7` → 13 files listed above. If the stat differs, stop — do not cherry-pick a moving target.
- [ ] **Step 2: Cherry-pick the single commit by full hash** (`git cherry-pick 69f6f69c7a920cc388d5292fb7fc35604e054244`). Against the 2026-12-12 main this applied cleanly (replay-verified); against current main, conflicts in the setup/settings i18n files are possible because those catalogs changed since. On any conflict: stop and report per-file; resolve only from the stranded text — do not re-type strings.
- [ ] **Step 3: Regenerate and verify.** Run `just generate`, then `just check-generated` → PASS (18 new catalog keys keep parity; generated views fresh). Run `pnpm --dir web exec vitest run web/components/HelpCentreDialog.test.tsx` → PASS (incl. new de-headings test) and `just test-file scripts/tests/test_generate_help.py` → PASS. Read every output.
- [ ] **Step 4: Spot-check the truth baseline.** `grep -n "1.5 s\|Strict veto\|typography options take effect" app/capabilities/setup/web/help/en/ai-rules.md app/capabilities/settings/web/help/en/atelier-settings.md` → no matches. `grep -c "shell.help.group" i18n/en.json i18n/de.json i18n/fr.json` → 6 each.
- [ ] **Step 5: Commit.** The cherry-picked commit keeps its original message ("fix(help): state explicit AI behaviour in help and setup, localize group headings"); add the trailer per repo rules if the hook requires it for agent-landed commits, following the commit-hook guidance at implementation time. Which wins: the cherry-pick **preserves** `69f6f69c7`'s body verbatim, including its `Closes #1276` — do not amend it away and do not add further claims. The PR body must instead record the accurate end state (Task 0, Step 3): group headings land here; #1276's stated de/fr trigger remains open until Task 4 completes under decision 3A.

### Task 2: Truth sweep — Narratrix naming + Lore & Graph dock topic (EN freeze point)

**Files:**
- Modify (EN drift sweep, each fix verified against the live component/catalog named): `app/capabilities/knowledge/web/help/en/entity-interview.md:10,14` ("The assistant asks/warns…" → Narratrix); `app/capabilities/writing/web/help/en/ai-assistant.md:10` (remove the false **AI Assistant tab** claim — prompt-bar door only; keep `topic`/title) and its "When the assistant cannot continue" heading → Narratrix; `app/capabilities/writing/web/help/en/workspace.md:10,29` (name the Lore & Graph dock tab; daily-goal ring belongs to the left manuscript explorer per `ExplorerColumn.tsx` — re-verify placement before editing); `app/capabilities/setup/web/help/en/basis-and-structure.md:21` (quote "questions" verbatim per `setup/web/i18n/en.json:240`); `i18n/fr.json` `shell.help.fallback` (~line 80: "votre langue" → "ta langue", informal default `web/lib/formality.ts:4-10`) and, after Task 1, fr `shell.help.group.settings` "Réglages" → "Paramètres" to match `shell.nav.settings`/`shell.menu.settings` (separate one-line follow-up so the cherry-pick stays pure)
- Create: `app/capabilities/writing/web/help/en/lore-graph.md` — frontmatter exactly: `topic: lore-graph`, `title: Lore & Graph in the Writing Workspace`, `surfaces: [help-centre, writing-lore]`, `order: 25` (between `workspace` 20 and `zen-mode` 30); first body heading identical to the title; body describes the #1315 dock tab (`LoreGraphDock`, route path `lore`) and links the knowledge graph page topic conceptually, without duplicating `knowledge/lore-graph.md`
- Modify (one-line comment): `web/components/HelpCentreDialog.tsx:9` — "every topic lists all 26" → 28 (27 landed topics incl. `statistics`, plus the new dock topic)
- Regenerate: `web/lib/generated/help.ts`, `docs/user/help-coverage.md` (new row `writing | lore-graph | ✓ | — | —`, 28 topics total until Task 4)

**Interfaces:**
- Consumes: Task 1's frozen EN baseline; #1314 naming ("Narratrix"), #1315 dock surface `writing.dockTitle`.
- Produces: the EN freeze point for Task 4 (now 28 EN topics); the first topic declaring surface `writing-lore` (35th declared contextual surface — inventory in Task 6 grows by one).

- [ ] **Step 1: Apply the six-item drift sweep.** `entity-interview.md:10,14` → Narratrix (keep all other sentences byte-identical). `ai-assistant.md:10` → delete/rewrite the AI-Assistant-tab clause (the dock's tabs come from registering capabilities; no such tab ships) and rename the "When the assistant cannot continue" heading to Narratrix — `topic: ai-assistant` and title unchanged. `workspace.md:10` → add the Lore & Graph tab to the dock sentence; `:29` goals paragraph → place the daily-goal ring in the left explorer (verify in `app/capabilities/writing/web/ExplorerColumn.tsx` first; if the ring is elsewhere, the verified location wins and the commit body says so). `basis-and-structure.md:21` → "questions". `i18n/fr.json` fallback → "ta langue"; post-Task-1 group-settings label → "Paramètres" as its own one-line commit. `grep -rn "The assistant" app/capabilities/*/web/help/en/` afterwards → no persona hits (generic lowercase uses in other sentences, if any, are named in the commit body, not silently kept).
- [ ] **Step 2: Write the dock topic.** Create `lore-graph.md` with the exact frontmatter above; body ≤ ~35 lines, task-oriented, naming the tab's actual behaviour (entity neighbourhood glance + deep link to the graph page; honest empty states). Do not invent context-source features the dock does not ship.
- [ ] **Step 3: Regenerate and verify.** `just generate` (generator must accept: heading == title, slug matches `[a-z][a-z0-9-]*`); `just check-generated` → PASS; `pnpm --dir web exec vitest run web/lib/help.test.ts` → PASS; read `docs/user/help-coverage.md` — new `writing.lore-graph` row en ✓, de/fr —.
- [ ] **Step 4: Commit.** `git add web/components/HelpCentreDialog.tsx app/capabilities/knowledge/web/help/en/entity-interview.md app/capabilities/writing/web/help/en/ai-assistant.md app/capabilities/writing/web/help/en/workspace.md app/capabilities/setup/web/help/en/basis-and-structure.md app/capabilities/writing/web/help/en/lore-graph.md web/lib/generated/help.ts docs/user/help-coverage.md` plus `git add -p i18n/fr.json` selecting **only** the `shell.help.fallback` ("ta langue") hunk — the fr `shell.help.group.settings` alignment rides its own preceding one-line commit (`fix(i18n): align fr help group label for settings with the catalog term`), never bundled into either the cherry-pick or this sweep commit — message e.g. `fix(help): sweep EN topic drift and document the lore dock`; this commit is the EN freeze boundary named in Task 4.

### Task 3: Seam 4 separate landing (only under decision 2A — own PR, never bundled)

**Files:**
- Cherry-pick in order: `927efe807` (de prose mirror), `764feccb1` (fr prose mirror), `dae127c27` (doc-paths gate extension), `c292c399b` (hub links), `ed02692bc` (fr imperative fix), `24019fb4c` (backend/archive alignment), `0f4779aa9` (de term alignment), `dd389c198` (container/export fixes), `8be4b961f` (Seam-4 plan doc) — merge commit `3e63570f5` is **not** cherry-picked
- Resulting tree: `docs/user/{de,fr}/{glossary,guide,import-export,install,reverse-proxy,troubleshooting}.md` (12 files), `scripts/tests/test_doc_paths.py`, `README.md`, `docs/README.md`, `SECURITY.md`, en `docs/user/import-export.md` + `reverse-proxy.md` alignment, Seam-4 plan doc under `docs/superpowers/plans/`

**Interfaces:**
- Consumes: Task 0 hash assertions; a branch off current main **without** Task 1 (separate PR; may branch before Task 1 — merge order between the two PRs is irrelevant; land **before Task 4** so the Seam-4 glossaries exist as terminology sources). `main..69f6f69c7` = 11 commits incl. merge. Note: `dae127c27`'s gate content is partly superseded by main's `docs/user/**/*.md` glob (Step 2 names the expected conflict).
- Produces: `docs/user/{de,fr}/` on main + extended doc-paths gate. Explicitly does **not** change help coverage (0 de/fr topics — spec § Non-goals).

- [ ] **Step 1: Assert the range.** `git rev-list --count main..69f6f69c7` → `11`; `git log --oneline main..69f6f69c7` → the 9 commits above + `69f6f69c7` + merge `3e63570f5`. Stop if the list differs.
- [ ] **Step 2: Cherry-pick the 9 Seam-4 commits in listed order by hash** onto the separate Seam-4 branch. **Expected conflict at `dae127c27`** in `scripts/tests/test_doc_paths.py` (verified by replay: main has `"docs/user/**/*.md"` at line 39; `dae127c27` adds `"docs/user/*.md"` + `"docs/user/*/*.md"` on its older base). Resolution, in order: keep main's `docs/user/**/*.md` glob unchanged; drop `dae127c27`'s obsolete two-glob hunk; take the regression test in its **reconciled form from the `69f6f69c7` tree** (`_found()` helper + `test_regression_locale_glob_reaches_user_subfolders`, adjusted so the nested-path assertion matches `**` semantics as reconciled there — the pre-merge `dae127c27` version asserted the opposite for `de/nested/`). The remaining commits cherry-picked cleanly against the 2026-12-12 main (replay-verified); EN `docs/user/*` pages have changed on main since, so further drift conflicts in the range are possible. Any *other* conflict stops the task for a per-file report — do not re-author prose.
- [ ] **Step 3: Verify per the documentation-seam rule.** Run `just test-docs` (extended gate incl. `test_doc_paths.py`) → PASS with output read; run `just check` → PASS.
- [ ] **Step 4: Land as its own PR** whose body states: Seam 4 prose docs only; help-topic locales are Task 4 of the 2.10 closure plan, a different tree. Conventional commit messages are preserved from the original commits.

### Task 4: de/fr help topics — 27→28 topics × 2 locales against frozen EN (decision 3A; 3B = de only)

**Files:**
- Create: `app/capabilities/<cap>/web/help/de/<slug>.md` and `.../fr/<slug>.md` for every EN topic incl. `writing/lore-graph.md` from Task 2 (28 files per locale under 3A; 28 de-only under 3B) — capabilities/slugs: knowledge {dossiers, entity-interview, knowledge-dock, lore-graph, sources}, planning {causality, chronology, storyboard}, prompts {prompt-catalog, prompt-editor, prompt-validation}, settings {atelier-settings, diagnostics, embedding, models, providers, task-assignment}, setup {ai-rules, basis-and-structure, connection-and-provisioning, welcome}, writing {ai-assistant, book-settings, bookshelf, lore-graph, statistics, workspace, zen-mode}
- Regenerate: `web/lib/generated/help.ts` (per-locale `load` entries, `fallback: false` for translated locales), `docs/user/help-coverage.md` (target: every row `✓ | ✓ | ✓`)

**Interfaces:**
- Consumes: EN frozen at Task 2's commit (Tasks 1–2 landed); per-topic EN frontmatter as the structural template; terminology from `i18n/{de,fr}.json` + capability catalogs (UI labels quoted in topics must match the shipped UI strings); Seam-4 glossaries (Task 3 lands before Task 4 per decision 2A sequencing, so they exist; the trees are disjoint, but terminology comes from the glossaries when available).
- Produces: `helpFor(surface, 'de'|'fr')` resolving real bodies with `lang` set correctly in the dialog; coverage 28/28/28 (3A). `surfaces`/`order` continue to be read from EN only (`:1186-1188`) — de/fr files mirror the same fields for validation consistency, values unchanged.

- [ ] **Step 1: Freeze check.** `git log --oneline -3 -- app/capabilities/*/web/help/en` shows Task 1 + Task 2 commits at the head of EN content. If EN changed after the freeze commit, re-diff and update the translation source first — never translate a moving text.
- [ ] **Step 2: Author the de set (28 files).** Per file: frontmatter `topic` = slug; `title` = localized title; first body heading **byte-identical** to that title; `surfaces`/`order` copied from EN; body translated in du-register with UI terms verbatim from the de catalogs. Cross-check each title/heading pair against Review Focus 2 before generating.
- [ ] **Step 3: Regenerate + verify de.** `just generate` → `just check-generated` PASS; coverage shows de ✓ on all rows, fr —; `just test-file scripts/tests/test_generate_help.py` and `pnpm --dir web exec vitest run web/lib/help.test.ts` PASS. Commit de as one content commit (`feat(help): de topics for all help topics` + trailer/`User-visible:` per hook).
- [ ] **Step 4: Author the fr set (28 files, skip under 3B/3C).** Same rules as Step 2 against the fr catalogs; commit separately (`feat(help): fr topics for all help topics`).
- [ ] **Step 5: Final coverage assertion.** `find app/capabilities -path '*/web/help/de/*.md' | wc -l` → 28 (and fr → 28 under 3A); every `help-coverage.md` row `✓ | ✓ | ✓`. Any shortfall is reported as shortfall — coverage is the truth surface, not a claim to massage.

### Task 5: Shell E2E extensions — fr face, group headings, translated bodies

**Files:**
- Modify: `e2e/shell/test_help_centre_e2e.py` (228 lines; the three help tests unchanged at `:75` en, `:97` de-fallback, `:116` phone — later additions are skip-link/crumb legs, not help)
- No routing change: `scripts/affected.py:101-102,207-212` already owes the shell suite for help changes

**Interfaces:**
- Consumes: Task 1 (`shell.help.group.*` + dialog lookup), Task 4 (de/fr bodies; skip translated-body legs under 3C), existing a11y helper `assert_accessible(page)` and role-query pattern (`button`/`dialog`/`heading`, exact names).
- Produces: the E2E evidence that localized chrome, localized headings and translated bodies render in the running app; the en/de-fallback legs updated where Task 4 makes the de-fallback expectation obsolete (de body now present → assert German body + **no** fallback hint on the de leg).

- [ ] **Step 1: Update the de leg for translated bodies (3A/3B).** In `test_the_german_face_shows_the_english_body_under_the_fallback_hint` → renamed de-body test: stored `de` locale, chip "Hilfe", title "Hilfe-Zentrum", opens the same writing topic — **parameterize `_open_writing_topic(page, title)`** (`e2e/shell/test_help_centre_e2e.py:67-72` today clicks/asserts the English `WRITING_TOPIC` constant at `:54`; after Task 4 the de/fr topic *titles* are localized, so pass the exact de title from the Task-4 de `workspace.md` frontmatter) — asserts a German body sentence (exact string taken from the Task-4 de `workspace.md`), asserts the fallback hint is **absent**, `assert_accessible(page)`. Under 3C this leg stays as-is.
- [ ] **Step 2: Add the fr leg.** Mirror Step 1 for `fr` incl. `_open_writing_topic(page, <fr title>)` with the exact fr title from Task-4 fr `workspace.md`: chip "Aide", title "Centre d'aide", French body sentence, no fallback hint, axe-clean. The en leg keeps the English title constant unchanged. Under 3B, fr leg asserts the fallback face instead (French hint visible over the English body) — same shape, honest expectation per decision.
- [ ] **Step 3: Add the group-localization leg.** de locale → open dialog → assert headings "Wissen" and "Schreiben" visible and "Knowledge"/"Writing" absent as group headings; repeat fr spot-check ("Savoir"/"Écriture") if 3A. (Unit-level equivalent already landed in Task 1; this leg proves it in the running app.)
- [ ] **Step 4: Run and read.** `just test-e2e-file e2e/shell/test_help_centre_e2e.py` → all legs PASS, output read. A failing leg is diagnosed to its seam (catalog key, generated registry freshness, locale plumbing) — never re-rolled or skipped (`docs/_shared/CONSTRAINTS.md` flake rule).
- [ ] **Step 5: Commit.** `test(help): e2e legs for localized headings, fr face and translated bodies` incl. the modified test file only.

### Task 6 (CONDITIONAL — only under decision 4B/4C): contextual per-surface doors

**Files (readiness inventory — every surface a door may pass; dialog already filters by `surface`, `HelpCentreDialog.tsx:101-105`):**
- knowledge: `knowledge-dossiers`, `knowledge-dossier`, `knowledge-interview`, `knowledge-dock`, `knowledge-graph`, `knowledge-sources`
- planning: `planning-causality`, `planning-timeline`, `planning-storyboard`
- prompts: `prompts-catalog`, `prompts-editor`, `prompts-validation`, `prompts-live-test`, `settings-prompts`
- settings: `settings-general`, `settings-diagnostics`, `settings-embedding`, `settings-models`, `settings-providers`, `settings-tasks`
- setup: `setup-welcome`, `setup-basis`, `setup-structure`, `setup-connection`, `setup-provisioning`, `setup-ai-rules`
- writing: `writing-ai-dock`, `writing-prompt-bar`, `writing-book-settings`, `writing-bookshelf`, `writing-workspace`, `writing-editor`, `writing-zen`, `writing-statistics`, `writing-lore` (Task 2)

**Interfaces:**
- Consumes: decision 4B pilot subset (owner-named at Task 0) or 4C full list; the existing door pattern from `TopBar.tsx:532-544` (chip) and `:555-562` (mount) (chip semantics `aria-haspopup="dialog"`/`aria-expanded`, dialog props unchanged).
- Produces (4B/4C): one mounted `HelpCentreDialog` per wired surface in its host component; per-surface E2E/unit proof that the door opens its declared topics (non-empty). Under 4A: no code — produces the filed enhancement instead (Step 4).

- [ ] **Step 1 (4B/4C): Wire doors cluster by capability.** One Lane A task per capability cluster: add the help affordance in the surface's host component passing exactly the declared surface string; verify the string against the frontmatter inventory above (Review Focus 5) before writing the test. No generator or registry change.
- [ ] **Step 2 (4B/4C): Prove each cluster.** Capability unit test (door mounts dialog with its surface; topic list non-empty) + one shell E2E leg per cluster opening the door in the running app and asserting a declared topic title. `pnpm --dir web exec vitest run <cluster test file>` and `just test-e2e-file e2e/shell/test_help_centre_e2e.py` per cluster, outputs read. (`just test-file` is pytest-only, `justfile:146-147` — never point it at TS.)
- [ ] **Step 3 (4B/4C): Commit per cluster** (`feat(help): contextual help door on <surface>`), each with its own reviewer gate; whole-branch review sees all clusters together.
- [ ] **Step 4 (4A — recommended default): File the deferred-doors enhancement.** Exactly one `enhancement` issue (area `web`, no severity, per `AGENTS.md` Issues): body carries the 34-surface (+ `writing-lore` = 35) inventory above, the trigger ("first surface with proven contextual-help need"), and a link to this spec. No product file changes in this task. (Stitch authority for door placement is settled when the trigger fires, per decision 5A.)

### Task 6B (CONDITIONAL — only under decision 5B): dialog search/filter

**Files:**
- Modify: `web/components/HelpCentreDialog.tsx` (add a labelled search input filtering the already-loaded topic list by title/body heading), its test; catalog strings for the input placeholder in all three locales

- [ ] **Step 1:** Add `shell.help.search` (and any empty-result string) to `i18n/{en,de,fr}.json` in the same commit; regenerate; parity must hold.
- [ ] **Step 2:** Filter behaviour: query matches topic titles (and first heading) across **all** groups for the current surface; clearing restores the grouped list; selection/focus behaviour unchanged. Unit tests for match/no-match/clear; `pnpm --dir web exec vitest run web/components/HelpCentreDialog.test.tsx` PASS.
- [ ] **Step 3:** One E2E assertion in the shell leg (type a known title fragment, topic remains, others leave). Commit `feat(help): filter help topics by search`.

### Task 7: Documentation-drift corrections (named, exact)

**Files:**
- Modify: `ROADMAP.md:101-102` (Phase-1 context paragraph `:98-102`)
- Modify: `docs/features/INDEX.md:188`
- Modify: `docs/_shared/CONSTRAINTS.md` §"The shape of a capability" (`:67-86`)

**Interfaces:**
- Consumes: Tasks 1–5 landed (prose must not claim de/fr topics, doors or search that the chosen decisions did not build).
- Produces: prose that matches the shipped state — served by the docs gate, not by assertion.

- [ ] **Step 1: ROADMAP correction.** Rewrite the `:101-102` sentence: the help centre no longer "waits for the content" — state that Seam 3 shipped content + renderer (#1277) and that the 2.10 closure wave (this plan) lands the remaining gaps per the recorded decisions; remove the help centre from the still-waiting phrasing at `:98-102` without touching the command-palette/2.9 sentences. Leave the `:131` contract row text unchanged (contract record); a status marker there only if the owner asks at Task 0.
- [ ] **Step 2: Features index.** `docs/features/INDEX.md:188`: state `designed` → `live` (phase column `2` unchanged) **and narrow the row text in the same commit**: `live` means surface + backend + E2E (`INDEX.md:15-22`), and "per surface" is only true once doors exist. Under decision 4A write "The manual inside the app, grouped by capability (contextual doors deferred)"; under 4B/4C keep "per surface" only for the surfaces actually wired. Never flip the state without the matching words.
- [ ] **Step 3: Maintenance duty.** In `docs/_shared/CONSTRAINTS.md:67-86`, add to the capability-shape list: a UI capability ships its help topics (at least en) together with its surfaces — `web/help/en/`, generated registry + coverage visible, generation fails without them (`scripts/generate_capabilities.py:1085-1096`) — citing `docs/superpowers/specs/2026-12-10-documentation-design.md:147-148` as the duty's origin. One bullet; no new rule type, no new gate (CONSTRAINTS governance budget).
- [ ] **Step 4: Verify the docs.** Run the docs-facing gate available at implementation time (`just --list` to confirm; expected `just test-docs` and/or `just check`) → PASS, output read. Commit `docs: correct help-centre state in roadmap, features index and capability shape` (docs-only commit, trailer per hook).

### Task 8: Whole-branch verification and closure statement

**Files:**
- No new files; verifies the cumulative diff of Tasks 1, 2, 4, 5, 7 (+6/6B if activated) on the closure branch. Task 3 verified separately on its own PR.

**Interfaces:**
- Consumes: all prior tasks' commits on the branch.
- Produces: the evidence block for the PR/closure note; Lane A whole-branch review input.

- [ ] **Step 1: Clean-tree regeneration.** `just generate` → `git status --porcelain` empty (nothing hand-edited, nothing stale).
- [ ] **Step 2: Gates, each output read.** `just check-generated` PASS; `just check` PASS; `just test-file scripts/tests/test_generate_help.py` PASS; `pnpm --dir web exec vitest run web/components/HelpCentreDialog.test.tsx` PASS; `pnpm --dir web exec vitest run web/lib/help.test.ts` PASS; `just test-e2e-file e2e/shell/test_help_centre_e2e.py` PASS; `just verify` (touched suites incl. shell via affected routing) PASS.
- [ ] **Step 3: Truth assertions.** Filesystem counts: en/de/fr topic files = 28/28/28 under 3A (28/28/0 under 3B; 28/0/0 under 3C — reported as-is); `grep -c "shell.help.group" i18n/{en,de,fr}.json` = 6 each; `grep -rn "The assistant" app/capabilities/*/web/help/en/` = no persona hits; `grep -n "votre langue" i18n/fr.json` = no match; `grep -n "AI Assistant.*tab of the inspector" app/capabilities/writing/web/help/en/ai-assistant.md` = no match; `docs/user/help-coverage.md` rows match the filesystem counts exactly.
- [ ] **Step 4: Whole-branch review (Lane A).** Independent reviewer over the full branch diff against the spec's Owner decisions: hash-pinned rescue (no branch-name landings), EN-freeze order, no Seam-4 files in closure commits, no Stitch-search claims unless 5B built. Findings fixed in-branch before merge.
- [ ] **Step 5: Closure note in the PR body.** State: contract 2.10 closed per decisions (list them); #1276's accurate end state; Seam 4 landed separately (Task 3) or consciously deferred (2C); doors/search deferred with their enhancement/decision references if 4A/5A; coverage counts from Step 3 verbatim.

## Self-review against the spec

- **Spec coverage:** G1→Task 1; G2→Task 1; G3→Task 4 (decision-gated); G4→Task 6 (4A enhancement / 4B-C clusters); G5→Task 2 (+6A/B variant); G6→Task 2; G7→Task 3 (separate PR); G8→Task 7 (all three named corrections); G9→Task 5. Stitch divergences → decision 5 (Task 6B only under 5B; 5C stops for a new spec). No spec requirement is without a task; no task lacks a spec anchor.
- **Step scan:** every step names one checkable action with its exact command, file, hash or expected count. No step body prescribes code the tests already determine (Task 6B filter detail is the one behavioural choice, pinned by its tests).
- **Type/name consistency:** dialog props `{ surface, open, onClose, returnFocusTo? }`, `helpFor(surface, locale?)`, `shell.help.group.<capability>`, canonical `<capability>.<slug>`, surface strings, commit hashes and file paths are used identically in spec and plan; the one new identifier (`writing-lore` surface, `writing.lore-graph` topic) is coined once in Task 2 and referenced consistently thereafter.
- **Review Focus:** each of the five lines maps to a owning step — hashes (Tasks 0–1), heading==title (Task 4 Step 2), catalog parity (Tasks 1/6B), EN freeze (Tasks 2→4), empty-door surface strings (Task 6).
- **Proportion:** the plan carries hashes, file lists and expected counts (the decisions an implementer cannot re-derive) and no transcripts of already-written stranded code; length is proportionate to a closure wave whose largest cost is review, not invention.