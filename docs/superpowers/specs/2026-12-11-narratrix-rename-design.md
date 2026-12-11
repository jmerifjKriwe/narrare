# Narratrix — the assistant's name as its own change

> **Date:** 2026-12-11 · **Status:** approved by the product owner on 2026-12-11 (the name and the
> change below). Issue: #1308. Artifact location was ~/.opencode/plan; the build session moved this
> document to docs/superpowers/specs/ and its implementation plan to docs/superpowers/plans/ and commits both.
> **Measured against:** `narrare/main` = `42841ee904137c8a4a32dd4c67c654ce89a07be1` (merge of PR #1307,
> 2026-12-11 20:25 +0100); every path:line read through `git show narrare/main:<path>` at that hash.

## 1. Intent and why

The owner set the assistant's name on 2026-12-11: **Narratrix** — Latin for the female narrator, the same stem as
Narrare. The name applies everywhere: in the free chat and in the entity interview. It was chosen over Fabula and
Fabel; **Aria was rejected** — it does not fit Narrare. The name is a brand fact the owner set, the same class of
fact as the product's own name (brief, «The name — Narratrix»).

What is live today names the assistant two other ways, and neither is Narratrix: the writing capability's streaming
ghost says **ARIA** (seven catalog keys per locale, §5.1; the help page, §5.2), and the entity interview says the
generic **«Assistent»** (three catalog keys per locale, §5.3). This change carries the rename of all of them, the
glossary entry the vocabulary authority owes, and the reopened ledger row 4 — as one small, reviewable change,
separate from the free chat's build (stage 1 assumes it has landed).

## 2. Goals

- Every user-visible string that names the assistant reads **Narratrix**: the writing ghost's face and error titles,
  the help page's one persona line, the interview's transcript label, its type-chooser hint and its thinking row.
- The glossary (`docs/user/glossary.md` — it defines itself as the vocabulary the interface and the user guide
  use) carries the entry.
- The W9 ledger row 4 (`docs/design/stitch/gaps/2026-11-24-entity-interview.md:84`) is settled by the change that
  lands it — the ledger's own rule: the row is updated in the same commit.
- The name is identical in German, English and French; nothing else changes.

## 3. Non-goals

- **Nothing about the chat surface.** The free chat's screens, dock tab and behavior are stage 1's and stage 2's
  work (`2026-12-11-free-chat-stage1-design.md`); this change draws no surface and wires nothing.
- **No persona beyond the name.** No model badge, no model name, no invented figure — the model-badge half of ledger
  row 4 stays forbidden (owner decision 5 of the brief; the brief's omission table).
- **No renaming of user content, fixtures or archives.** The demo novel's character ARIA
  (`app/kernel/interchange/demos/dead-signal/`; `app/capabilities/setup/tests/test_demo_load.py:46-50`), the
  knowledge and planning test fixtures that use ARIA as entity data (`DossiersPage.test.tsx:106` and siblings),
  and the archived Stitch screens that draw the novel (`docs/design/stitch/screens/**`) are novel content, not the
  persona — they need nothing. The superseded dock drafts stay archived reference until the porting round replaces
  them.
- **The ⌘J chip keeps «KI-Assistent»** (`writing.workspace.dock.assistant`,
  `app/capabilities/writing/web/i18n/de.json:284`) — the owner's call for the dock foot.

## 4. Constraints that bind

- **User-visible text in all three catalogs** (rule 5, `docs/_shared/CONSTRAINTS.md:33-40`): de, en, fr per
  `i18n/registry/locales.json`; the catalogs are sorted, carry the same keys; a missing key is a build error. All
  ten keys below exist in all three locales at identical line numbers.
- **The transcript is user content and is never localized**
  (`docs/superpowers/specs/2026-11-20-assistant-sessions-design.md:147-148`) — no stored conversation changes; the
  rename touches catalogs and documents only.
- **Narratrix is a proper noun: identical in the German, English and French catalogs, never translated, never given
  an article.** The rewrites below therefore drop the article the generic word carried («Der Assistent überlegt …» →
  «Narratrix überlegt …»; «L'assistant réfléchit …» → «Narratrix réfléchit …»).
- **Ownership follows the key's namespace** (rule 5): the writing keys change in writing's catalogs, the knowledge
  keys in knowledge's — the change crosses two capability folders, which decides the routing (§6).
- Nothing is committed before the review is green; a user-visible change carries a real `User-visible:` line
  (AGENTS.md, git rules).

## 5. The exact strings and places the change touches

### 5.1 The writing capability's seven keys per locale

`app/capabilities/writing/web/i18n/{de,en,fr}.json` — the six ghost error titles and the ghost face, **identical
line numbers in all three locales** (measured):

| Line | Key | de (today) | en (today) | fr (today) |
|---|---|---|---|---|
| `:346` | `writing.workspace.ghost.errorClientTitle` | «ARIA konnte nicht fortfahren.» | ARIA could not continue. | ARIA n'a pas pu continuer. |
| `:349` | `writing.workspace.ghost.errorEmptyTitle` | «ARIA hat nichts geschickt.» | ARIA sent nothing. | ARIA n'a rien envoyé. |
| `:352` | `writing.workspace.ghost.errorFallbackTitle` | «ARIA konnte nicht weiterschreiben.» | ARIA could not continue. | ARIA n'a pas pu continuer. |
| `:355` | `writing.workspace.ghost.errorKeyTitle` | «ARIA hat keinen Zugang zum Modell.» | ARIA has no access to the model. | ARIA n'a pas accès au modèle. |
| `:359` | `writing.workspace.ghost.errorRefusedTitle` | «ARIA konnte die Anfrage nicht annehmen.» | ARIA could not accept the request. | ARIA n'a pas pu accepter la demande. |
| `:360` | `writing.workspace.ghost.errorTitle` | «ARIA konnte nicht weiterschreiben.» | ARIA could not continue writing. | ARIA n'a pas pu poursuivre l'écriture. |
| `:363` | `writing.workspace.ghost.writing` | «ARIA schreibt …» | ARIA is writing … | ARIA écrit … |

New value in every case: the same sentence with **ARIA → Narratrix** («Narratrix schreibt …» / «Narratrix is
writing …» / «Narratrix écrit …»; en «Narratrix could not continue.» and so on). A repo-wide grep at the tip finds
no other live ARIA occurrence beyond §5.2 and the non-persona mentions of §5.7.

### 5.2 The writing help page

`app/capabilities/writing/web/help/en/ai-assistant.md:15` — «While the model answers, the editor shows "ARIA is
writing …".» → «… shows "Narratrix is writing …".» The help tree exists only in English (measured:
`help/en/{ai-assistant,book-settings,bookshelf,workspace,zen-mode}.md`), so there is no de/fr help line to change.
The page's other sentences are generic («the AI Assistant», `:3`, `:10`) and stay; the dock-tab enumeration at
`:10` is stage 1's documentation duty once a second tab exists — not the rename's (my proposal to leave it here).

### 5.3 The interview's three label keys per locale

`app/capabilities/knowledge/web/i18n/{de,en,fr}.json` — **identical line numbers in all three locales** (measured):

| Line | Key | de (today) | en (today) | fr (today) | Renders at |
|---|---|---|---|---|---|
| `:190` | `knowledge.interview.assistant` | «Assistent» | Assistant | Assistant | the transcript's assistant label and the thinking row's label — `Transcript.tsx:244,268,292` |
| `:191` | `knowledge.interview.chooserHint` | «Der Assistent stellt Fragen passend zum Typ. Der Typ lässt sich danach nicht mehr ändern.» | The assistant asks questions that fit the type. You cannot change the type afterwards. | L'assistant pose des questions adaptées au type. Tu ne peux plus changer le type ensuite. | the type chooser — `TypeChooser.tsx:65` |
| `:249` | `knowledge.interview.thinking` | «Der Assistent überlegt ...» | The assistant is thinking ... | L'assistant réfléchit ... | the thinking row — `Transcript.tsx:300` |

New values: `assistant` → **Narratrix** in all three locales; `chooserHint` → de «Narratrix stellt Fragen
passend zum Typ. Der Typ lässt sich danach nicht mehr ändern.», en «Narratrix asks questions that fit the type. You
cannot change the type afterwards.», fr «Narratrix pose des questions adaptées au type. Tu ne peux plus changer le
type ensuite.»; `thinking` → de «Narratrix überlegt ...», en «Narratrix is thinking ...», fr «Narratrix
réfléchit ...» — the articles drop with the generic word (§4).

### 5.4 The glossary entry

`docs/user/glossary.md` — alphabetical insert **after the `**Model**` entry (`:79-82`), before
`**Output profile**` (`:83`). Proposed entry text (my proposal, for the owner's read):

> **Narratrix** — the writing assistant's own name: the persona behind the entity interview on the lore graph, the
> editor's continuation ghost, and the free chat in the workspace dock. A proper noun, identical in every language;
> never translated, never given an article.

(The stage-1 clause of the entry names a surface that does not exist yet; the wording is final once stage 1 lands.
My proposal: the rename lands first and carries the first two clauses, or the entry is written complete if the
rename lands after stage 1 — either order reads true at its moment.)

### 5.5 The reopened W9 ledger row 4

`docs/design/stitch/gaps/2026-11-24-entity-interview.md:84` — row 4, «The chat persona and its tabs»: its trigger
— «a persona and a model fact the wire carries, or a corrected draft that drops them» — fires with the owner's name
decision: the persona arrives as the owner-set name, a brand fact, not a wire fact. The row is updated in the same
commit that lands the rename (the ledger's own rule); its model-badge half stays forbidden (the row's «Prosa-
Architekt» badge and the tabs remain not ported).

### 5.6 What asserts the old strings — tests, E2E leg, help page

Searched for `ARIA` at the tip (`git grep -n "ARIA" narrare/main`). **No test, E2E leg or help page asserts the
literal string ARIA**: the ghost-face assertions ride the catalog key, so they keep passing across the rename —

- `app/capabilities/writing/web/EditorColumn.test.tsx:553` — `screen.getByText(de["writing.workspace.ghost.writing"])`
  (the key's new value is what it reads).
- `app/capabilities/writing/web/WorkspacePage.test.tsx:1485-1489` — the same key, scoped to the chip.
- `app/capabilities/writing/e2e/test_continuation_e2e.py:140-142` — the leg's `CHIP = t("writing.workspace.ghost.writing")`,
  a live catalog read.

Three test names/comments carry the persona's old name and go stale (no assertion, no behavior):

- `app/capabilities/writing/web/SceneEditor.test.tsx:1005` — test title «the ARIA chip pulses …».
- `app/capabilities/writing/web/EditorColumn.test.tsx:547` — test title «the streaming ghost renders at the tail
  with the ARIA chip».
- `app/capabilities/writing/web/WorkspacePage.test.tsx:1480` — comment «the ARIA chip over the growing preview».

Production comments that name the persona: `app/capabilities/writing/web/SceneEditor.tsx:41`, `:392`, `:885`;
`app/capabilities/writing/web/PromptBar.tsx:23` (a historical note about the genericized pills). **My proposal:**
update the three test titles and these comments in the same change — cheap, keeps the codebase honest, no behavior;
a pure NIT on its own would be discarded, but here the names become actively misleading.

### 5.7 What looks like it but must not change

- `app/capabilities/writing/web/SceneSplit.tsx:85-87` — «The ARIA modifier token for `aria-keyshortcuts`» is
  WAI-ARIA, the accessibility standard, not the persona.
- The `ARIA` fixtures in `app/capabilities/knowledge/web/*.test.*` and `app/capabilities/planning/web/*.test.*`
  — novel-content fixtures (an entity named ARIA), not the persona.
- `app/kernel/interchange/demos/dead-signal/` and `app/capabilities/setup/tests/test_demo_load.py:46-50` — the
  demo novel's own character.
- `docs/design/stitch/screens/**` — drawn novel text and archived drafts.
- The ⌘J chip's label «KI-Assistent» (`writing.workspace.dock.assistant`, `:284`) — stays (§3).

## 6. Routing — Lane A, and why

The change edits two capability folders — writing (seven keys × 3 locales + the help page + test titles/comments)
and knowledge (three keys × 3 locales). Lane B holds only inside one capability folder (AGENTS.md, the two-lane
rule of 2026-11-22), so this is **Lane A** with the full protocol: this short design, a plan, one implementer and
one independent reviewer per task, one whole-branch review — and the **existing E2E legs of writing and knowledge
green** (`app/capabilities/writing/e2e/`, `app/capabilities/knowledge/e2e/`; rule 2,
`docs/_shared/CONSTRAINTS.md:13-20`). No new E2E leg is owed: a rename adds no user-reachable path that did not
exist, so the existing legs are the proof — the same reasoning the streaming-seams routing used for a refactor that
adds no reachability (`docs/superpowers/specs/2026-11-29-streaming-seams-design.md:78`). No new route, endpoint,
schema or user-visible surface; the lane's limits are not at risk.

Filing and processing follow `secure-issue-work` (one issue, English title and body, a triage classification
before code, `status: in-progress` while worked); the issue carries exactly one `area:` label — my proposal:
`area: writing`, the persona's home whose strings are the majority and whose ghost is the visible face — with the
knowledge ride-along named in the body.

## 7. What is left to the builder

1. Apply the ten key rewrites across the three locales (§5.1, §5.3 — the new values are written out above) and the
   help line (§5.2), keeping the catalogs sorted and key-parallel.
2. Write the glossary entry (§5.4's proposed text is mine to be corrected) at its alphabetical place.
3. Update ledger row 4 in the same commit (§5.5).
4. Update the three test titles and the persona comments (§5.6 — my proposal), keeping every assertion untouched.
5. Commit shape: conventional commit; the change is user-visible, so a real `User-visible:` line — my proposal:
   `feat: name the assistant Narratrix` with `User-visible: Die Assistentin heißt jetzt Narratrix.` The
   `Closes`/row update and the rename land as one commit.

## 8. Questions for the owner

None. The name is decided; every string, place and line number is measured at the tip; the only judgment call is
the glossary entry's wording, which the owner reads in review (§5.4).
