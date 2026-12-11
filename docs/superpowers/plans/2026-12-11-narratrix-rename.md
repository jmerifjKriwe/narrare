# Narratrix Rename Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The assistant is called Narratrix in every live string that names it: the writing ghost's seven catalog keys per locale, the help page's one persona line, the interview's three label keys per locale, the glossary entry, and the reopened W9 ledger row 4 (#1308). Nothing else in behavior changes.

**Architecture:** A pure copy change in three i18n catalogs twice over (writing, knowledge), one English help page line, two markdown records (glossary, gap ledger), and the stale persona names in three test titles and two production comments. Every assertion already rides the catalog key, so no test body changes. The whole change is one seam — the rename — and lands as one commit.

**Tech Stack:** JSON catalogs, Markdown, TSX test titles/comments. Gates: `just check`, `just test-frontend-changed`, the existing E2E suites `writing` and `knowledge`.

**Spec:** `docs/superpowers/specs/2026-12-11-narratrix-rename-design.md` (§ numbers below refer to it; executors read both).

## Global Constraints

- **Narratrix is a proper noun**: identical in the German, English and French catalogs; never translated, never given an article. The rewrites drop the article the generic word carried (§4).
- **Rule 5** (`docs/_shared/CONSTRAINTS.md`): all three catalogs de/en/fr per `i18n/registry/locales.json`; sorted, same keys; a missing key is a build error. The rename changes values only — key paths, order and line positions stay identical.
- **The transcript is user content and is never localized** (§4): no stored conversation, fixture or demo data changes.
- **Do not touch** (§5.7): the demo novel's character ARIA (`app/kernel/interchange/demos/dead-signal/`, `app/capabilities/setup/tests/test_demo_load.py`), the ARIA entity fixtures in knowledge/planning tests, the WAI-ARIA terms (`SceneSplit.tsx:85`, `SceneEditor.tsx:885` — the design's §5.6 mis-lists :885; it names the `aria-keyshortcuts` token, not the persona), `PromptBar.tsx:23` (its ARIA names the draft novel's own facts — novel content), the archived Stitch screens, and the ⌘J chip label `writing.workspace.dock.assistant` («KI-Assistent», `de.json:284`).
- **No new route, endpoint, schema or user-visible surface**: the existing E2E legs of writing and knowledge are the proof; no new leg is owed (§6).
- **One commit** for the whole rename (§7.5): `feat: name the assistant Narratrix`, subject carries no issue number, body carries `Closes #1308` and the real, single-line `User-visible: Die Assistentin heißt jetzt Narratrix.`, trailer `Assisted-by: OpenCode (<implementer model>)` via `git commit --trailer`. No `--no-verify`, no force push. Nothing is committed before the review is green.
- **Machine**: only one E2E stack runs at a time; before starting a leg, check for a stack that belongs to another session and never stop or clean up anything foreign — wait. `TMPDIR=/home/kiesow/.tmp-narrare-1212` on every pytest/E2E command. Large logs stay in the worktree.

## Review Focus

1. **A missed locale**: one of the ten keys updated in de but not en/fr (or vice versa) — a person switching language sees the old name. Pinned by `just check`'s catalog-parallelism gate plus the key-listing step in Task 1 Step 5 (all three locales list the key with the Narratrix value).
2. **The article creeps back**: a locale renders «Der Narratrix», «The Narratrix», «Le Narratrix». Pinned by Task 1 Step 5's exact-value check — every new value is listed in full; the reviewer reads the diff against it.
3. **Protected ARIA strings caught in the sweep**: an edit to the WAI-ARIA token comment, `PromptBar.tsx:23`, a knowledge fixture or the demo novel. Pinned by the protected-paths check in Task 1 Step 6 — `git diff --name-only` may list only the task's thirteen files.
4. **An assertion edited to match the new name**: a test body changed where only its title may change. Pinned by Task 1 Step 6 — the diff on the three test files touches only the `it(...)` title line / the one comment line, never an `expect`.
5. **Punctuation drift**: «Narratrix schreibt …» keeps the ellipsis character `…`, «Narratrix überlegt ...» keeps three ASCII dots, the French apostrophes stay typographic. Pinned by the exact-value lists in Task 1 Steps 1–3.

---

### Task 1: The rename — catalogs, help line, records, stale names

**Files:**
- Modify: `app/capabilities/writing/web/i18n/de.json` (lines 346, 349, 352, 355, 359, 360, 363)
- Modify: `app/capabilities/writing/web/i18n/en.json` (same lines)
- Modify: `app/capabilities/writing/web/i18n/fr.json` (same lines)
- Modify: `app/capabilities/writing/web/help/en/ai-assistant.md` (line 15)
- Modify: `app/capabilities/knowledge/web/i18n/de.json` (lines 190, 191, 249)
- Modify: `app/capabilities/knowledge/web/i18n/en.json` (same lines)
- Modify: `app/capabilities/knowledge/web/i18n/fr.json` (same lines)
- Modify: `docs/user/glossary.md` (insert after line 82, before line 83)
- Modify: `docs/design/stitch/gaps/2026-11-24-entity-interview.md` (line 84, row 4)
- Modify: `app/capabilities/writing/web/SceneEditor.test.tsx` (line 1005, title only)
- Modify: `app/capabilities/writing/web/EditorColumn.test.tsx` (line 547, title only)
- Modify: `app/capabilities/writing/web/WorkspacePage.test.tsx` (line 1480, comment only)
- Modify: `app/capabilities/writing/web/SceneEditor.tsx` (lines 41 and 392, comments only)

**Interfaces:**
- Consumes: nothing from earlier tasks (single-task plan).
- Produces: the same ten key paths with new values (`writing.workspace.ghost.{errorClientTitle,errorEmptyTitle,errorFallbackTitle,errorKeyTitle,errorRefusedTitle,errorTitle,writing}`, `knowledge.interview.{assistant,chooserHint,thinking}`). No consumer changes: every render site and assertion reads the keys (`interview/Transcript.tsx:244,268,292,300`, `interview/TypeChooser.tsx:65`, `EditorColumn.test.tsx:553`, `WorkspacePage.test.tsx:1484-1489`, `e2e/test_continuation_e2e.py:141`).

- [ ] **Step 1: Apply the seven writing keys in the German catalog**

Exact new values (only ARIA → Narratrix changes; everything else byte-identical):

| Line | Key | New value |
|---|---|---|
| 346 | `writing.workspace.ghost.errorClientTitle` | `Narratrix konnte nicht fortfahren.` |
| 349 | `writing.workspace.ghost.errorEmptyTitle` | `Narratrix hat nichts geschickt.` |
| 352 | `writing.workspace.ghost.errorFallbackTitle` | `Narratrix konnte nicht weiterschreiben.` |
| 355 | `writing.workspace.ghost.errorKeyTitle` | `Narratrix hat keinen Zugang zum Modell.` |
| 359 | `writing.workspace.ghost.errorRefusedTitle` | `Narratrix konnte die Anfrage nicht annehmen.` |
| 360 | `writing.workspace.ghost.errorTitle` | `Narratrix konnte nicht weiterschreiben.` |
| 363 | `writing.workspace.ghost.writing` | `Narratrix schreibt …` |

- [ ] **Step 2: Apply the seven writing keys in the English catalog**

| Line | Key | New value |
|---|---|---|
| 346 | `errorClientTitle` | `Narratrix could not continue.` |
| 349 | `errorEmptyTitle` | `Narratrix sent nothing.` |
| 352 | `errorFallbackTitle` | `Narratrix could not continue.` |
| 355 | `errorKeyTitle` | `Narratrix has no access to the model.` |
| 359 | `errorRefusedTitle` | `Narratrix could not accept the request.` |
| 360 | `errorTitle` | `Narratrix could not continue writing.` |
| 363 | `writing` | `Narratrix is writing …` |

- [ ] **Step 3: Apply the seven writing keys in the French catalog**

| Line | Key | New value |
|---|---|---|
| 346 | `errorClientTitle` | `Narratrix n'a pas pu continuer.` |
| 349 | `errorEmptyTitle` | `Narratrix n'a rien envoyé.` |
| 352 | `errorFallbackTitle` | `Narratrix n'a pas pu continuer.` |
| 355 | `errorKeyTitle` | `Narratrix n'a pas accès au modèle.` |
| 359 | `errorRefusedTitle` | `Narratrix n'a pas pu accepter la demande.` |
| 360 | `errorTitle` | `Narratrix n'a pas pu poursuivre l'écriture.` |
| 363 | `writing` | `Narratrix écrit …` |

- [ ] **Step 4: Apply the three knowledge keys per locale, and the help line**

`knowledge.interview.*` — line 190 → value `Narratrix` in all three locales. Line 191:

- de: `Narratrix stellt Fragen passend zum Typ. Der Typ lässt sich danach nicht mehr ändern.`
- en: `Narratrix asks questions that fit the type. You cannot change the type afterwards.`
- fr: `Narratrix pose des questions adaptées au type. Tu ne peux plus changer le type ensuite.`

Line 249:

- de: `Narratrix überlegt ...`
- en: `Narratrix is thinking ...`
- fr: `Narratrix réfléchit ...`

Help line `app/capabilities/writing/web/help/en/ai-assistant.md:15`: «… the editor shows "ARIA is writing …".» → «… the editor shows "Narratrix is writing …".» — that one word only; the help tree exists in English alone. The page's other sentences («the AI Assistant», lines 3 and 10) stay.

- [ ] **Step 5: Verify every touched catalog line reads Narratrix**

Run: `grep -n "Narratrix" app/capabilities/writing/web/i18n/{de,en,fr}.json app/capabilities/knowledge/web/i18n/{de,en,fr}.json`
Expected: exactly 30 hits — 7 writing keys + 3 knowledge keys per locale, at the lines named in Steps 1–4. Run also `git grep -n "ARIA" -- app/capabilities/writing`: the only remaining hits are the five protected lines — `SceneSplit.tsx:85` and `SceneEditor.tsx:885` (WAI-ARIA `aria-keyshortcuts` token), `SceneEditor.test.tsx:707` (the ARIA tooltip pattern), `e2e/test_mobile_e2e.py:436` (ARIA wiring), `PromptBar.tsx:23` (the draft novel's own facts) — anything beyond these five lines stops the task until read. The help page no longer matches.

- [ ] **Step 6: Update the stale persona names — titles and comments only, no assertion**

- `SceneEditor.test.tsx:1005`: `the ARIA chip pulses over the accumulating preview, outside the document` → `the Narratrix chip pulses over the accumulating preview, outside the document`
- `EditorColumn.test.tsx:547`: `the streaming ghost renders at the tail with the ARIA chip` → `the streaming ghost renders at the tail with the Narratrix chip`
- `WorkspacePage.test.tsx:1480` (comment): `the ARIA chip over the growing preview` → `the Narratrix chip over the growing preview`
- `SceneEditor.tsx:41` (comment): `the pulsing „ARIA schreibt …" chip` → `the pulsing „Narratrix schreibt …" chip`
- `SceneEditor.tsx:392` (comment): `the pulsing ARIA chip over the growing` → `the pulsing Narratrix chip over the growing`

**Do not edit**: `SceneEditor.tsx:885` (WAI-ARIA `aria-keyshortcuts` token — the spec §5.6 mis-lists it; §5.7 protects it) and `PromptBar.tsx:23` (its ARIA names the draft novel's own facts — novel content, §5.7). Run `git diff --name-only`: exactly the thirteen files of this task, nothing else.

- [ ] **Step 7: Write the glossary entry at its alphabetical place**

Insert into `docs/user/glossary.md` after the `**Model**` entry (ends line 82), before `**Output profile**` (line 83), as one paragraph followed by a blank line:

> **Narratrix** — the writing assistant's own name: the persona behind the entity interview on the lore graph and the editor's continuation ghost. A proper noun, identical in every language; never translated, never given an article.

(The spec §5.4's third clause — the free chat in the workspace dock — names a surface that does not exist yet; the rename lands first, so the entry carries the first two clauses. Stage 1 extends the entry when the chat lands.)

- [ ] **Step 8: Update the W9 ledger row 4 in the same commit**

`docs/design/stitch/gaps/2026-11-24-entity-interview.md:84` — replace row 4 (keep the table's format):

| Nr | Element | Drafted | Shipped in W9 | Trigger | Wave/issue |
|---|---|---|---|---|---|
| 4 | The chat persona and its tabs | „Narrare Muse 4.5", the model badge „Prosa-Architekt", the tabs „Lore-Genesis / Kausalitäts-Graph / Kanon-Zitate" | the persona's name is settled (2026-12-11): the assistant's own name is Narratrix, live in the catalogs — a brand fact the owner set, not a wire fact; no per-turn model fact exists, and the interview has one mode; the header names the panel and the session's type; the badge „Prosa-Architekt" and the tabs stay not ported (owner decision 5: no invented model badge) | — (resolved: #1308 sets the name; the badge half stays forbidden) | resolved · #1308 |

- [ ] **Step 9: Gate — `just check`**

Run: `just check`
Expected: exit 0 — ruff, Biome, pyright, tsc, and the i18n gates (sorted, key-parallel, no missing key) pass. Read the output.

- [ ] **Step 10: Gate — the touched frontend tests**

Run: `TMPDIR=/home/kiesow/.tmp-narrare-1212 just test-frontend-changed`
Expected: exit 0 — the touched vitest files (SceneEditor.test.tsx, EditorColumn.test.tsx, WorkspacePage.test.tsx) pass with their assertions riding the unchanged key paths. Read the output.

- [ ] **Step 11: Task review, then the single commit**

One independent reviewer reads the whole diff (Lane A's per-task review; dispatch names the reviewer's model). After the review is green — and only then:

```bash
git add -A
git commit -m "feat: name the assistant Narratrix" -m "User-visible: Die Assistentin heißt jetzt Narratrix." -m "The assistant's name is the owner's decision of 2026-12-11: Narratrix, a proper noun, identical in German, English and French. The writing ghost's seven keys per locale, the interview's three label keys per locale, the help page's persona line, the glossary entry, the W9 ledger row 4, and the stale persona names in test titles and comments take it; assertions ride the catalog keys and the existing E2E legs stay the proof. Design: docs/superpowers/specs/2026-12-11-narratrix-rename-design.md; plan: docs/superpowers/plans/2026-12-11-narratrix-rename.md." -m "Closes #1308" --trailer "Assisted-by: OpenCode (<implementer model>)"
```

---

## Branch-level verification (after Task 1's commit)

- [ ] **Whole-branch review** — one independent reviewer per REVIEW.md against `narrare/main`, whole diff, tree hash recorded; one consolidated fix round answers every finding; scoped re-review of the diff A→B only.
- [ ] **E2E leg, writing** — `TMPDIR=/home/kiesow/.tmp-narrare-1212 just test-e2e writing`. One stack at a time; check for a foreign stack first and never touch it. Expected: exit 0, output read — `test_continuation_e2e.py` reads the chip through the live catalog.
- [ ] **E2E leg, knowledge** — `TMPDIR=/home/kiesow/.tmp-narrare-1212 just test-e2e knowledge`, after the writing stack is down. Expected: exit 0, output read.
- [ ] **Push and PR** — push the branch (no force), open the PR: plain-language title (not a commit subject), body lists #1308, the evidence, and the verification commands with their results. Stop before merging — the owner merges.
