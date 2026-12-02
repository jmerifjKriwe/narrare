# Scene and Entity Content Profiles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enforce one content pipeline with two declared profiles so no read surface shows raw authoring syntax, scenes carry a canonical prose subset, and dossiers render a sanitized CommonMark subset.

**Architecture:** Canonical text stays the storage format. A shared TypeScript module (`web/lib/content`) parses canonical text with `mdast-util-from-markdown`, filters it through a profile, serializes it deterministically, and projects it to plain text. A mirrored Python module (`app/kernel/content`) parses with `markdown-it-py` and implements the same filter, serializer and projection. A golden corpus in `app/kernel/content/corpus/` is read by both suites, so the two languages cannot drift. Consumers (dossier renderer, excerpt, search, editor, word count, AI context, import/export) read the projection or the typed AST, never the raw string.

**Tech Stack:** TypeScript/React 19, Vite, Vitest, TipTap 3 + ProseMirror, `mdast-util-from-markdown` 2.1.0; Python 3.14, FastAPI, `markdown-it-py` 4.2.0; Postgres.

**Spec:** `docs/superpowers/specs/2026-12-02-scene-and-entity-content-profiles-design.md`

## Global Constraints

- Change 1 only: no scene lists, no live `##` split command, no new route, endpoint or migration.
- `scene-prose/1`: paragraph, hard break (a single newline), emphasis, strong emphasis, thematic break. Nothing else.
- `entity-dossier/1`: paragraph, heading, nested bullet/ordered list, blockquote, emphasis, strong, thematic break, `http:`/`https:`/`mailto:` links. Nothing else.
- No raw HTML, `dangerouslySetInnerHTML`, code, tables or images in either profile; they degrade with a report.
- Canonical text is byte-stable: `serialize(parse(serialize(ast))) === serialize(ast)`.
- Word count, search, excerpts and AI context read the plain-text projection.
- Conventional commits, hidden types for internal work, no `--no-verify`, no force push, `Assisted-by: OpenCode (deepseek-v4.1-flash)` trailer.
- Nothing is committed before its gates are green.

## Review Focus

- A literal `*`, `_`, `-`, `1.`, `##` or `---` authored as prose must round-trip as prose, never become a mark, list or divider.
- A lone `---` line inside a scene is a thematic break, never a scene delimiter.
- A scene that begins with `## Scene 1` splits; a chapter without `##` stays one untitled scene.
- A single untitled scene exports without a `##` heading (old archive byte shape).
- An entity body whose leading H1 equals the entity name loses exactly that heading; the next heading rendering starts at page H3.
- `javascript:`, `data:` and protocol-relative links never render as links.
- An unchanged editor document emits identical bytes (no phantom autosave).

---

### Task 1: Shared TypeScript content core

**Files:**
- Create: `web/lib/content/ast.ts`, `web/lib/content/profiles.ts`, `web/lib/content/parse.ts`, `web/lib/content/normalize.ts`, `web/lib/content/serialize.ts`, `web/lib/content/project.ts`, `web/lib/content/index.ts`
- Create: `web/lib/content/content.test.ts`
- Create: `app/kernel/content/corpus/*.json` (shared with Task 2)

**Interfaces:**
- Consumes: `mdast-util-from-markdown` 2.1.0.
- Produces:
  - `type ProfileId = "scene-prose/1" | "entity-dossier/1"`
  - `type Document = { type: "document"; children: Block[] }`
  - `type Block = Paragraph | Heading | ThematicBreak | Blockquote | List`
  - `type Inline = Text | Break | Emphasis | Strong | Link`
  - `parseDocument(text: string, profile: ProfileId): Document` (unfiltered mdast projection)
  - `normalizeDocument(doc: Document, profile: ProfileId, options?: { name?: string }): { document: Document; normalizations: Normalization[] }`
  - `serializeDocument(doc: Document, profile: ProfileId): string`
  - `projectDocument(doc: Document): string`
  - `canonicalize(text: string, profile: ProfileId, options?: { name?: string }): { text: string; document: Document; plain: string; normalizations: Normalization[] }`
  - `projectText(text: string, profile: ProfileId): string`
  - `type Normalization = { surface: "scene" | "entity"; construct: string; action: string }`

- [ ] **Step 1: Write the corpus and the failing test.** Add corpus entries for: scene paragraph + hard break + em/strong; scene thematic break; scene literal `*`, `_`, `##`, `---`; scene heading/link/image/code/table/blockquote degradation; entity headings/list/blockquote/link/thematic break; entity unsafe link; entity leading duplicate H1; entity image/code/table degradation. Each entry has `profile`, `source`, `canonical`, `plain`, `normalizations`. The test reads every file and asserts `canonicalize`.
- [ ] **Step 2: Run `pnpm --dir web exec vitest run lib/content/content.test.ts`.** Expected: FAIL (module missing).
- [ ] **Step 3: Implement the module.** mdast mapping, profile filter, deterministic serializer, projection.
- [ ] **Step 4: Re-run the test.** Expected: PASS. Add serialize→parse→serialize byte-stability over the corpus.
- [ ] **Step 5: Commit** `feat(web): add scene and entity content profiles`.

### Task 2: Python content core and parity

**Files:**
- Create: `app/kernel/content/__init__.py`, `profiles.py`, `ast.py`, `parse.py`, `normalize.py`, `serialize.py`, `project.py`
- Create: `app/kernel/content/tests/test_content_profiles.py`

**Interfaces:**
- Consumes: `markdown_it.MarkdownIt("commonmark")`.
- Produces: `parse_document(text, profile)`, `normalize_document(document, profile, name=None)`, `serialize_document(document, profile)`, `project_document(document)`, `canonicalize(text, profile, name=None) -> Canonicalized(text, document, plain, normalizations)`.
- Parity: both suites read `app/kernel/content/corpus/*.json`.

- [ ] **Step 1: Write the failing parity test** reading the corpus and asserting canonical, plain and normalizations.
- [ ] **Step 2: Run `just test-file app/kernel/content/tests/test_content_profiles.py`.** Expected: FAIL (module missing).
- [ ] **Step 3: Implement the Python module** to the same contract.
- [ ] **Step 4: Re-run.** Expected: PASS.
- [ ] **Step 5: Commit** `chore(content): add backend content profiles and corpus parity`.

### Task 3: Entity dossier, excerpt, search and empty state

**Files:**
- Modify: `app/capabilities/knowledge/web/EntityDossier.tsx`
- Modify: `app/capabilities/knowledge/web/DossiersPage.tsx`
- Modify: `app/capabilities/knowledge/web/LoreGraphPage.tsx`
- Test: `EntityDossier.test.tsx`, `DossiersPage.test.tsx`, `LoreGraphPage.test.tsx`
- i18n: `app/capabilities/knowledge/web/i18n/{en,de,fr}.json`

**Interfaces:**
- Consumes: `canonicalize`, `projectText` from `@shell/lib/content`.
- Produces: `<DossierBody document={Document} />` in `EntityDossier.tsx` rendering headings (shifted so the minimum level maps to H3), paragraphs, nested `ul`/`ol`, `blockquote`, `em`/`strong`, `hr`, and `a` with `rel="noopener noreferrer"`; excerpt/search/empty state use `projectText(entity.content, "entity-dossier/1")`.

- [ ] **Step 1: Write failing tests**: headings render with the H3 shift and no raw `##`; lists are `ul`/`ol`; a `javascript:` link renders as text; card excerpt has no markers; search does not match `##` but matches body words; empty state follows the projection; LoreGraph snippet has no markers.
- [ ] **Step 2: Run the three test files.** Expected: FAIL.
- [ ] **Step 3: Implement the renderer and projections.**
- [ ] **Step 4: Re-run.** Expected: PASS. Add axe coverage for a dossier with headings, lists and links.
- [ ] **Step 5: Commit** `fix(knowledge): render the dossier content profile`.

### Task 4: Scene editor profile integration

**Files:**
- Modify: `app/capabilities/writing/web/SceneEditor.tsx`
- Create: `app/capabilities/writing/web/sceneDoc.ts`
- Test: `app/capabilities/writing/web/SceneEditor.test.tsx`, `sceneDoc.test.ts`
- i18n: `app/capabilities/writing/web/i18n/{en,de,fr}.json`

**Interfaces:**
- Consumes: `canonicalize`, `normalizeDocument`, `serializeDocument`, `projectText`.
- Produces: `sceneDocFromText(text: string): JSONContent`; `sceneTextFromDoc(doc: JSONContent): string`; `SceneEditor` emits canonical text through `onChange`, keeps the textbox role/label, the ghost live region, zen focus, overlay stand-down, `editable` lock, autofocus and autosave unchanged; adds B/I/divider toolbar buttons and input rules for `**`, `*`, `---`; the pending ghost renders the parsed profile; acceptance inserts the normalized document.

- [ ] **Step 1: Write failing tests**: initializing `**bold**` renders bold and emits the same canonical bytes unchanged; typing `**x**` and `---` produces marks/rule and canonical output; literal `*` stays escaped and round-trips; the toolbar buttons have names and `aria-pressed`; the pending ghost shows emphasis without markers; acceptance inserts normalized text; the live region still announces.
- [ ] **Step 2: Run the editor tests.** Expected: FAIL.
- [ ] **Step 3: Implement the bridge and editor changes.**
- [ ] **Step 4: Re-run.** Expected: PASS.
- [ ] **Step 5: Commit** `fix(writing): edit scene prose through its content profile`.

### Task 5: Word count, AI context and write normalization

**Files:**
- Modify: `web/lib/words.ts`
- Modify: `app/capabilities/writing/repository.py`
- Modify: the continuation prompt/context builder and scene service write path
- Test: `web/lib/words.test.ts`, `app/capabilities/writing/tests/test_word_count.py` (or the existing count test), the prompt test and the scene service test.

**Interfaces:**
- `countWords(text)` projects with `projectText(text, "scene-prose/1")` before counting.
- SQL: strip `*` and standalone `---` lines before the existing whitespace count.
- Prompts and predecessor context receive `projectText(scene.body, "scene-prose/1")`.
- `create_scene`/`update_scene` canonicalize the body before storing.

- [ ] **Step 1: Write failing tests** for marker-only lines counting zero, `**word**` counting one, frontend/SQL agreement over the corpus, prompt context free of markers, and a service write storing canonical text.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Re-run.** Expected: PASS.
- [ ] **Step 5: Commit** `fix(writing): count, prompt and store the scene projection`.

### Task 6: Chapter archive scene sequence and report

**Files:**
- Modify: `app/kernel/interchange/engine.py`, `app/capabilities/writing/schemas.py`
- Test: `app/kernel/tests/test_interchange_engine.py`, `app/capabilities/writing/tests/*import*`
- Fixtures: demo chapter 7 and the archive fixtures.

**Interfaces:**
- `split_scene_sequence(body: str) -> list[SceneSection]` with `title` and `body`.
- `join_scene_sequence(scenes) -> str` using `## <title>` (bare `##` for untitled), no heading for a single untitled scene.
- `ImportReport.normalizations: list[Normalization]` and `ImportReportRead.normalizations`.

- [ ] **Step 1: Write failing tests**: chapter 7 imports as two scenes with titles and keeps `---` inside scene two; an archive without `##` stays one untitled scene; a single untitled scene exports as its plain body; a titled scene exports with `## Title`; degradations land in `normalizations`, not `conflicts`; entity import stores canonical text and drops the duplicate H1.
- [ ] **Step 2: Run the interchange tests.** Expected: FAIL.
- [ ] **Step 3: Implement split/join, import, export, report field.**
- [ ] **Step 4: Re-run.** Expected: PASS.
- [ ] **Step 5: Commit** `fix(interchange): import and export scene sequences`.

### Task 7: One-time normalizer CLI

**Files:**
- Create: `scripts/normalize_content.py`, `scripts/tests/test_normalize_content.py`

**Interfaces:**
- `python -m scripts.normalize_content --dry-run` prints a per-row diff and writes nothing; without `--dry-run` it writes canonical scene bodies and entity bodies.
- Reports scenes still containing structural `##` headings instead of splitting them.

- [ ] **Step 1: Write failing tests** with a real database row: dry run writes nothing and prints the diff; a real run canonicalizes and drops a duplicate H1; a `##` scene is reported, not split.
- [ ] **Step 2: Run `just test-file scripts/tests/test_normalize_content.py`.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Re-run.** Expected: PASS.
- [ ] **Step 5: Commit** `chore(tooling): add the content normalizer`.

### Task 8: E2E, demo re-seed and whole-scope gates

**Files:**
- Modify: `app/capabilities/writing/e2e/test_editor_e2e.py`
- Modify: `app/capabilities/knowledge/e2e/test_dossiers_e2e.py`
- Possibly: `app/capabilities/writing/e2e/conftest.py`

- [ ] **Step 1: Add E2E legs**: chapter 7 shows two scenes with titles and a divider, no raw `##`, `---`, `*` or `**`; a dossier shows a heading, a list, a link and no raw markers; the card excerpt and the search use plain text; axe on both.
- [ ] **Step 2: Re-import the Dead Signal demo** into the dev database and confirm chapter 7 holds two scenes.
- [ ] **Step 3: Run the gates** and read every output: `just check`, the touched `just test-file` set, `just test-e2e writing`, `just test-e2e knowledge`, `just verify`.
- [ ] **Step 4: Commit** `test(e2e): prove the content profiles end to end`.

---

## Self-Review

- Spec §4.2/§4.3 profiles → Tasks 1–4.
- Spec §4.4 canonical text → Tasks 1–2 (byte-stability test).
- Spec §5.1 editor → Task 4.
- Spec §5.2/5.3 dossier and a11y → Task 3.
- Spec §6.1/7.1–7.3 import/export → Task 6.
- Spec §7.5 backfill → Task 7.
- Spec §8 word count/search/AI → Tasks 3 and 5.
- Spec §10 tests → every task; E2E in Task 8.
- Out of scope confirmed: no lists in `scene-prose/1`, no split command, no new endpoint.
