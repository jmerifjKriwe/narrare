# Scene Lists and the Confirmed Scene Split — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the scene content profile to `scene-prose/2` with real bullet and ordered lists (including nesting), and add a confirmed, atomic, undoable "Szene teilen" command reachable by typing `## `, from the scene menu, and by keyboard shortcut.

**Architecture:** Lists already exist in the shared AST, normalizer and serializer; Change 2 only opens the profile gate (`lists: true`) and moves every scene consumer to `scene-prose/2`. The editor gains the TipTap list extensions and a profile bridge that maps lists both ways. The split command is a page-owned confirmation: the editor computes the canonical `before`/`after` slices and a title, the page flushes or discards the autosave draft, then calls one new backend endpoint that updates the old scene, inserts the new scene after it, renumbers under the novel lock and commits once. Undo is a second atomic endpoint that restores the original body and deletes the new scene; the page offers it once, until the next edit or dismissal.

**Tech Stack:** TypeScript/React 19, Vite, Vitest, TipTap 3 + ProseMirror, `mdast-util-from-markdown` 2.1.0; Python 3.14, FastAPI, `markdown-it-py` 4.2.0, SQLAlchemy async, Postgres.

**Spec:** `docs/superpowers/specs/2026-12-02-scene-and-entity-content-profiles-design.md` (accepted 2026-12-02), especially §4.2, §4.4, §4.5, §5.1, §5.3, §6.1–6.3, §7, §10, §11.1 Change 2, §13.

## Global Constraints

- Change 2 only: lists, the live split command, its endpoint/undo, editor affordances, i18n, a11y and E2E. No schema migration, no new table, no new route beyond the two split endpoints below.
- `scene-prose/2` = `scene-prose/1` plus bullet lists and ordered lists (nested), preserving ordered-list start numbers. Headings, links, images, code, tables, blockquotes and raw HTML stay out.
- A literal `-`, `+`, `1.`, `## ` or `---` authored as prose must never become a list, divider or split; the serializer escapes it and the corpus pins it.
- `---` stays a thematic break inside a scene, never a scene delimiter.
- The split creates nothing until confirmed. Cancel leaves the typed text as literal input. Paste and import never open the command.
- Split and undo are each one backend transaction. The client never chains two autosave PUTs to fake either.
- Scene bodies remain canonical text; no new content column or tree format.
- Conventional commits, hidden types for internal work, no `--no-verify`, no force push, `Assisted-by: OpenCode (deepseek-v4.1-flash)` trailer.
- Nothing is committed before its gates are green. Read every gate's output.
- New user-visible text goes to `app/capabilities/writing/web/i18n/{en,de,fr}.json`; every catalog carries the same keys.

## Review Focus

- A literal `- item`, `1. item`, `## ` or `---` authored as prose round-trips as prose, never becomes a list, divider or split. The corpus and the marker-soup property pin this.
- `Tab` inside a list item indents or outdents; `Tab` accepts the ghost only at its seat (document end, not inside a list); `Ctrl+Enter` accepts from anywhere. The pill's hint follows the context.
- A pending autosave body can neither resurrect pre-split content after the split nor be lost when the split is refused. The client discards/reschedules it around the one atomic call.
- Nested list structure survives editor ↔ canonical text → archive export → re-import, and ordered-list start numbers survive.
- Word count, search/excerpts and AI context strip list markers exactly as the parser's plain projection does; frontend and SQL stay corpus-pinned.

---

### Task 1: Declare `scene-prose/2` and pin the shared corpus

**Files:**
- Modify: `web/lib/content/ast.ts`, `web/lib/content/profiles.ts`, `web/lib/content/index.ts`, `web/lib/content/content.test.ts`
- Modify: `app/kernel/content/ast.py`, `app/kernel/content/profiles.py`, `app/kernel/content/tests/test_content_profiles.py`
- Modify: `app/kernel/content/corpus/corpus.json`

**Interfaces:**
- `ProfileId = "scene-prose/1" | "scene-prose/2" | "entity-dossier/1"` (both languages).
- TS: `SCENE_PROFILE_V1: Profile` (`lists: false`, id `scene-prose/1`), `SCENE_PROFILE: Profile` (`lists: true`, id `scene-prose/2`), `SCENE_PROFILE_ID: ProfileId = SCENE_PROFILE.id`, `PROFILES` carries all three; export `SCENE_PROFILE_ID` from `web/lib/content/index.ts`.
- Python: `SCENE_PROFILE_V1`, `SCENE_PROFILE` (v2), `SCENE_PROFILE_ID: ProfileId`, `PROFILES` carries all three. `SCENE_PROFILE` is the v2 profile; the v1 declaration stays for the corpus and for pinned degradation tests.
- No consumer changes in this task; every existing `"scene-prose/1"` call site keeps working.

- [ ] **Step 1: Add the failing corpus entries and the v2 marker-soup case.**

Add these entries to `app/kernel/content/corpus/corpus.json` (pinned values already produced by the shared serializer):

```json
{
  "name": "scene-v2-bullet-list",
  "profile": "scene-prose/2",
  "source": "- eins\n- zwei",
  "canonical": "- eins\n- zwei",
  "plain": "eins\nzwei",
  "normalizations": []
},
{
  "name": "scene-v2-nested-lists",
  "profile": "scene-prose/2",
  "source": "- eins\n    - zwei\n- drei",
  "canonical": "- eins\n\n    - zwei\n- drei",
  "plain": "eins\n\nzwei\ndrei",
  "normalizations": []
},
{
  "name": "scene-v2-ordered-list-start",
  "profile": "scene-prose/2",
  "source": "3. drei\n4. vier",
  "canonical": "3. drei\n4. vier",
  "plain": "drei\nvier",
  "normalizations": []
},
{
  "name": "scene-v2-literal-list-marker",
  "profile": "scene-prose/2",
  "source": "\\- keine Liste",
  "canonical": "\\- keine Liste",
  "plain": "- keine Liste",
  "normalizations": []
},
{
  "name": "scene-v2-heading-degrades",
  "profile": "scene-prose/2",
  "source": "## Ueberschrift\n\nText.",
  "canonical": "Ueberschrift\n\nText.",
  "plain": "Ueberschrift\n\nText.",
  "normalizations": [{ "surface": "scene", "construct": "heading", "action": "paragraph" }]
}
```

Add `"scene-prose/2"` to the marker-soup profile list in `content.test.ts` and `test_content_profiles.py`.

- [ ] **Step 2: Run the failing tests.**

Run: `pnpm --dir web exec vitest run lib/content/content.test.ts`  
Expected: FAIL — `scene-prose/2` is not a `ProfileId` / unknown profile.  
Run: `just test-file app/kernel/content/tests/test_content_profiles.py`  
Expected: FAIL — same.

- [ ] **Step 3: Implement the declarations.**

Use the existing `Profile` shape. `SCENE_PROFILE` becomes the v2 declaration (`lists: true`); `SCENE_PROFILE_V1` keeps `lists: false`. Update the docblocks in both profile files to say v2 adds lists and v1 remains the pinned earlier declaration. Do not change parser, normalizer or serializer logic — they already carry lists.

- [ ] **Step 4: Re-run both suites.**

Run: `pnpm --dir web exec vitest run lib/content/content.test.ts` — PASS.  
Run: `just test-file app/kernel/content/tests/test_content_profiles.py` — PASS.

- [ ] **Step 5: Commit.**

```bash
git add web/lib/content app/kernel/content
git commit -m "chore(content): declare scene-prose/2 with lists" --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)"
```

---

### Task 2: Move every scene consumer to `scene-prose/2` and fix the word-count projection

**Files:**
- Modify: `app/kernel/interchange/engine.py`, `app/kernel/contracts/novel.py`
- Modify: `app/capabilities/writing/service.py`, `app/capabilities/writing/prompts.py`, `app/capabilities/writing/repository.py`
- Modify: `web/lib/content/index.ts`, `web/lib/words.ts`
- Modify: `app/capabilities/writing/tests/test_scenes.py`, `web/lib/words.test.ts`
- Modify: `app/kernel/tests/test_interchange_engine.py`, `app/capabilities/writing/tests/test_prompts_writing.py`

**Interfaces:**
- Python consumers import `SCENE_PROFILE_ID` from `app.kernel.content.profiles` and pass it to `canonicalize`/`project_text`/`serialize_document`.
- TS consumers import `SCENE_PROFILE_ID` from `@shell/lib/content`.
- `SceneRepository` word-count SQL gains one list-marker strip: a line-leading `-`/`+` or `1.`/`1)` marker followed by whitespace or end-of-line is removed before the existing whitespace count. The strip mirrors `projectText` for list structure, so `countWords("- eins\n- zwei") === 2` and the SQL count agrees.
- Archive import/export uses v2; a nested list survives import → scene rows → export → re-import with the same canonical bytes.

- [ ] **Step 1: Write the failing tests.**

In `app/capabilities/writing/tests/test_scenes.py`:
- Change `test_a_scene_write_stores_canonical_profile_text` to expect `- item` preserved as a list: a write of `"- item\n\n*soft*"` stores `"- item\n\n*soft*"`; a write of `"1. eins\n2. zwei"` stores the same.
- Add `test_scene_word_count_ignores_list_markers`: create a scene with `"- eins\n- zwei\n\n1. drei"`; assert `word_count == 3`.
- Change `test_scene_word_count_matches_the_shared_content_projection` to include every entry whose profile starts with `scene-prose/`.
- Add `test_a_split_scene_body_round_trips_lists_through_the_archive` (or extend the interchange test file) proving a chapter body `"## Szene\n\n- eins\n    - zwei"` imports as one scene with the nested list and exports the same canonical sequence.

In `web/lib/words.test.ts`, change the corpus filter to every `scene-prose/` entry and add an explicit list assertion (`countWords("- eins\n- zwei") === 2`).

In `app/kernel/tests/test_interchange_engine.py`, replace the two test-side `"scene-prose/1"` calls with `SCENE_PROFILE_ID` so the test's canonical expectation follows the app profile. Add the list round-trip test named above.

- [ ] **Step 2: Run them.**

Run: `just test-file app/capabilities/writing/tests/test_scenes.py` — FAIL on the list expectations and corpus filter.  
Run: `pnpm --dir web exec vitest run lib/words.test.ts` — FAIL.  
Run: `just test-file app/kernel/tests/test_interchange_engine.py` — FAIL on the list round-trip.

- [ ] **Step 3: Implement the swap and the SQL strip.**

Replace every production `"scene-prose/1"` string in the files above with `SCENE_PROFILE_ID`. Update the `Scene.body` model comment and the engine docblocks to `scene-prose/2`. In `repository.py`, add the list-marker regex next to `_RULE_LINE` and apply it in `_scene_projection` before the existing asterisk strip; document that the frontend projection is the authority and the strip is corpus-pinned.

- [ ] **Step 4: Re-run the touched suites.**

Run: `just test-file app/capabilities/writing/tests/test_scenes.py` — PASS.  
Run: `pnpm --dir web exec vitest run lib/words.test.ts lib/content/content.test.ts` — PASS.  
Run: `just test-file app/kernel/tests/test_interchange_engine.py` — PASS.  
Run: `just test-file app/capabilities/writing/tests/test_prompts_writing.py` — PASS.

- [ ] **Step 5: Commit.**

```bash
git add app/kernel web/lib app/capabilities/writing
git commit -m "feat(writing): carry scene lists through storage and projections" \
  --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)"
```

The commit body carries `User-visible: Scene bodies keep bullet and ordered lists through editing, saving, word count and archive export.`

---

### Task 3: Edit and render lists in the scene editor

**Files:**
- Modify: `app/capabilities/writing/web/sceneDoc.ts`, `app/capabilities/writing/web/SceneEditor.tsx`, `app/capabilities/writing/web/SceneProse.tsx`, `app/capabilities/writing/web/sceneClipboard.ts`
- Modify: `web/globals.css`
- Modify: `app/capabilities/writing/web/i18n/{en,de,fr}.json`
- Test: `app/capabilities/writing/web/SceneEditor.test.tsx`, `app/capabilities/writing/web/sceneClipboard.test.ts`, `app/capabilities/writing/web/sceneClipboard.dom.test.ts`

**Interfaces:**
- `sceneDocFromText` maps a `list` block to `bulletList`/`orderedList` + `listItem` JSON, preserving `start`; `sceneTextFromDoc` walks those nodes back into `Block[]`, preserving nested items and `start`.
- `SceneEditor` enables `bulletList`, `orderedList`, `listItem` and `listKeymap` in the StarterKit paring; headings, blockquotes, links, code, images and tables stay disabled.
- Toolbar gains named bullet-list and ordered-list buttons with `aria-pressed`, calling `toggleBulletList()`/`toggleOrderedList()`.
- `SceneProse` renders `list` as semantic `<ul>`/`<ol start>` with nested lists inside `<li>`.
- `SceneEditor` exports/uses a helper `ghostTabAccepts(state: EditorState): boolean` = selection empty, at document end, and `$from.depth === 1` with a paragraph parent. The capture-phase Tab handler accepts only when it is true; `Ctrl+Enter` still accepts from anywhere in the prose. The pending pill shows `Tab` only when true, otherwise `Ctrl+Enter`; `aria-keyshortcuts` follows.
- Clipboard: leaves lists to ProseMirror's slice when the rich HTML carries only supported formatting; plain text `- ` / `1. ` becomes real lists. `list` is no longer a reported unsupported construct.

- [ ] **Step 1: Write the failing tests.**

In `SceneEditor.test.tsx`:
- Bridge: `sceneDocFromText("- eins\n- zwei")` has a `bulletList` with two `listItem`s; nested input produces a nested list; an ordered list with start `3` keeps `attrs.start === 3`; `sceneTextFromDoc(sceneDocFromText(body)) === body` for bullet, ordered and nested list bodies.
- Editor schema: `bulletList`, `orderedList`, `listItem` are defined; `heading`, `blockquote`, `codeBlock` and the `link` mark are not.
- Toolbar: the toolbar has the four commands (bold, italic, bullet list, ordered list, divider); clicking bullet list on a paragraph emits `- text`; ordered emits `1. text`; the list buttons carry `aria-pressed`.
- Tab: with a pending ghost, Tab inside a list item does not accept and the list indents; Tab at the end of the last top-level paragraph accepts; the pill shows `Ctrl+Enter` when the caret is in a list and `Tab` at the seat.
- Paste: a plain-text `- eins\n- zwei` paste produces a real list with no “Liste” report; a rich HTML list with only supported marks keeps the slice.
- Ghost preview: a pending list body renders `<ul>`/`<ol>`, not literal markers.

In `sceneClipboard` tests, remove the list from the expected degradation constructs and add the plain-text list preservation case.

- [ ] **Step 2: Run them.**

Run: `pnpm --dir web exec vitest run app/capabilities/writing/web/SceneEditor.test.tsx app/capabilities/writing/web/sceneClipboard.test.ts app/capabilities/writing/web/sceneClipboard.dom.test.ts` — FAIL.

- [ ] **Step 3: Implement the bridge, extensions, toolbar, Tab rule, renderer and CSS.**

Use `SCENE_PROFILE_ID` for both directions. `SceneProse` keeps the trailing pill after the last block, also when the last block is a list. In `web/globals.css`, add list styles scoped to `.workspace-prose-live .ProseMirror` and the `SceneProse` classes: disc/decimal markers, left padding, tight item margins, no drop cap on a list item's first paragraph, and no zen text indent inside list items.

- [ ] **Step 4: Re-run the tests.**

Run the same Vitest command — PASS.  
Run: `pnpm --dir web exec vitest run lib/content/content.test.ts lib/words.test.ts` — PASS.

- [ ] **Step 5: Commit.**

```bash
git add app/capabilities/writing/web web/globals.css
git commit -m "feat(writing): edit and render scene lists" \
  --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)"
```

The commit body carries `User-visible: Bullet and ordered lists, including nested lists, are editable in the scene editor and count and save correctly.`

---

### Task 4: Add the atomic split and undo endpoints

**Files:**
- Modify: `app/capabilities/writing/schemas.py`, `app/capabilities/writing/repository.py`, `app/capabilities/writing/service.py`, `app/capabilities/writing/router.py`
- Test: `app/capabilities/writing/tests/test_scenes.py`, `app/capabilities/writing/tests/test_activity.py`

**Interfaces:**
- `SceneSplitCreate`: `title: str = ""` (max 200), `before: str = ""`, `after: str = ""`, `expected_version: str | None` (max 64).
- `SceneSplitRead`: `scene: SceneRead`, `created: SceneRead`.
- `SceneSplitUndo`: `body: str`, `next_scene_id: UUID`, `expected_version: str | None`, `next_expected_version: str | None`.
- `SceneRepository.create_at(chapter_id, novel_id, title, body, position, setting=None, story_time=None) -> Scene` (or `create(..., position: int | None = None)`); no allocator, caller holds `lock_novel`.
- `WritingService.split_scene(scene_id, payload) -> tuple[SceneRead, SceneRead]`; `undo_scene_split(scene_id, payload) -> SceneRead`.
- Routes: `POST /api/writing/scenes/{scene_id}/split` → 201 `SceneSplitRead`; `POST /api/writing/scenes/{scene_id}/split/undo` → 200 `SceneRead`. Both 404 absent/unowned; both 409 `SceneConflictRead` when a version moved or the next scene is no longer adjacent.

**Split transaction:** scope scene and chapter, `lock_novel`, re-read the committed body, compare `expected_version` when carried, canonicalize `before`/`after` through `SCENE_PROFILE_ID`, set the old body to `before`, insert the new scene at the old position + 1, renumber the chapter with the new id after the old, add the word-count delta (old body words vs `before + after`), `touch_novel`, commit once. The old scene keeps its title and labels; the new scene carries the requested title and empty labels.
**Undo transaction:** scope, lock, re-read both committed bodies, verify the next scene is the immediate successor in the chapter, compare both stamps when carried, canonicalize `body`, restore the old body, delete the next scene, renumber survivors, add the word-count delta (`restored` vs `old + next`), commit once.

- [ ] **Step 1: Write the failing tests.**

In `test_scenes.py`:
- `test_split_updates_the_old_scene_and_inserts_the_new_one_after_it`: three scenes; split the middle with `before`, `after`, title; assert old body/title, new title/body/position, the following scene moved down, word counts, and `GET` list order.
- `test_split_keeps_list_structure`: before/after carry nested lists; stored bodies are canonical.
- `test_split_refuses_a_stale_expected_version`: save once, split with the old stamp; 409 carries the stored scene; nothing moved.
- `test_split_at_the_end_creates_the_last_scene`: after empty; new position last.
- `test_split_requires_an_owned_scene`: foreign scene → 404.
- `test_undo_restores_the_original_body_and_removes_the_new_scene`: split then undo; body restored, new row gone, positions contiguous, word counts and activity delta restored.
- `test_undo_refuses_when_the_next_scene_moved`: split, edit the new scene (or delete it), undo with the stale stamp → 409; nothing written.
- `test_undo_refuses_a_non_adjacent_next_scene`: 409, nothing deleted.

In `test_activity.py`, add a split/undo pair that proves today's word row returns to its starting value.

- [ ] **Step 2: Run them.**

Run: `just test-file app/capabilities/writing/tests/test_scenes.py` — FAIL (routes/schema absent).  
Run: `just test-file app/capabilities/writing/tests/test_activity.py` — FAIL.

- [ ] **Step 3: Implement schemas, repository, service and router.**

Follow the existing `update_scene` lock/`committed_body`/`SceneConflictError` pattern. Do not commit inside a helper; one `await self.session.commit()` per service method. Keep the old scene's `updated_at` the real write and pin survivors' timestamps in `renumber`.

- [ ] **Step 4: Re-run, then regenerate the typed client.**

Run: `just test-file app/capabilities/writing/tests/test_scenes.py` — PASS.  
Run: `just test-file app/capabilities/writing/tests/test_activity.py` — PASS.  
Run: `just generate` — writes `openapi.json`, capability views and `web/lib/api/client` types.  
Run: `just check-generated` — PASS (committed generated files match).

- [ ] **Step 5: Commit.**

```bash
git add app/capabilities/writing app/generated web/lib/api web/lib/generated openapi.json
git commit -m "feat(writing): split a scene atomically" \
  --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)"
```

The commit body carries `User-visible: A scene can be split into two at a chosen line, and the split can be undone in one step.`

---

### Task 5: Wire the confirmed split command, menu, shortcut and undo bar

**Files:**
- Create: `app/capabilities/writing/web/SceneSplit.tsx`
- Modify: `app/capabilities/writing/web/SceneEditor.tsx`, `EditorColumn.tsx`, `ZenMode.tsx`, `ExplorerColumn.tsx`, `TreeMenu.tsx`, `WorkspacePage.tsx`, `workspace.ts`
- Modify: `app/capabilities/writing/web/i18n/{en,de,fr}.json`
- Test: `app/capabilities/writing/web/SceneEditor.test.tsx`, `TreeMenu.test.tsx`, `ExplorerColumn.test.tsx`, `WorkspacePage.test.tsx`, `ZenMode.test.tsx`

**Interfaces:**
- `SceneSplit.tsx` exports:
  - `type SceneSplitRequest = { title: string; before: string; after: string; originalBody: string; expectedVersion: string | null }`.
  - `splitDraftFromEditor(editor: Editor, source: "accelerator" | "shortcut" | "menu"): SceneSplitDraft | null` where `SceneSplitDraft = { defaultTitle: string; before: string; after: string; marker: boolean }`.
  - `isSplitAcceleratorInput(state: EditorState, from: number, to: number, text: string): boolean` — true only for a space after `##` at the start of a top-level empty paragraph.
  - `SceneSplitPanel({ draft, busy, error, onConfirm, onCancel })` rendering a labelled non-modal `role="dialog"` with a title input (`maxLength=200`), preview line, confirm/cancel buttons and the shortcut hint.
- Semantics: for a paragraph, the paragraph becomes the title and is removed from the body when the title is non-empty; an empty title keeps the paragraph in the new scene (no text is lost). For the `## ` marker, the marker paragraph is always removed. For a non-paragraph top-level block, the split happens before the block and the title is the input.
- `SceneEditor` props add `onSplit?: (request: SceneSplitRequest) => Promise<MessageKey | null>` and `splitRequest?: { token: number; sceneId: string }`. A `null` result closes the panel; a message key keeps it open and shows the localized error. The `## ` accelerator uses a `handleTextInput` ProseMirror prop, so paste and drop never trigger it. The keyboard shortcut is `Mod-Shift-Enter` (`Control+Shift+Enter` / `Meta+Shift+Enter`) and respects `overlayOpen`.
- `WorkspacePage` owns `useSplitScene` and `useUndoSplit`, the split-undo state, the focus handoff and the page-level undo bar. On confirm it calls `autosave.discard()` before the one request and re-schedules the original body if the request fails. On success it writes both returned scenes into the `["scenes", chapterId]` cache, selects the new scene and focuses its editor. Any subsequent `handleBodyChange` dismisses the undo offer.
- `TreeMenu` gains an optional `onSplit` row labelled `writing.workspace.tree.splitScene`, shown after Edit and before Delete. `ExplorerColumn` threads `onSplitScene(entry, openerId)`; the page selects an inactive scene first, then opens the command via the request token.
- `ZenMode` passes the same split props and keys its `SceneEditor` by `entry.scene.id`, so a split inside the room shows the new scene.

- [ ] **Step 1: Write the failing tests.**

In `SceneEditor.test.tsx`:
- `splitDraftFromEditor` on a paragraph returns before/after/defaultTitle and removes only that paragraph; on an empty title the paragraph stays in `after`; on a list block the split is before the list with an empty default title.
- `isSplitAcceleratorInput` is true only for the `##` + space at the start of a top-level paragraph; false inside a paragraph and inside a list.
- Panel: opened via a `splitRequest` token, it shows the preview, is labelled, focuses the title input, and Cancel closes it without calling `onSplit` or changing the body.
- Confirm: calls `onSplit` with the canonical before/after/original body and the title; `null` closes; an error key stays open and renders the localized message.
- Shortcut: `Mod-Shift-Enter` opens the panel; it does nothing while `overlayOpen`.
- The `## ` accelerator is not triggered by a programmatic paste; the pure detector test pins the guard.

In `TreeMenu.test.tsx` / `ExplorerColumn.test.tsx`: the scene menu shows “Szene teilen” between Edit and Delete and hands off the opener id; chapter menus do not show it.

In `WorkspacePage.test.tsx`: a split menu action calls the split endpoint with the expected body, selects and focuses the new scene, shows the undo bar, and the undo button calls the undo endpoint and restores the selection; a failed split keeps the editor body and shows the error; a typing edit removes the undo bar.

- [ ] **Step 2: Run them.**

Run: `pnpm --dir web exec vitest run app/capabilities/writing/web/SceneEditor.test.tsx app/capabilities/writing/web/TreeMenu.test.tsx app/capabilities/writing/web/ExplorerColumn.test.tsx app/capabilities/writing/web/WorkspacePage.test.tsx app/capabilities/writing/web/ZenMode.test.tsx` — FAIL.

- [ ] **Step 3: Implement the panel, accelerator, shortcut, menu, page wiring and undo bar.**

Add the i18n keys in all three catalogs: `writing.workspace.editor.bulletList`, `orderedList`, `writing.workspace.tree.splitScene`, and `writing.workspace.split.*` (title, body, preview, titleLabel, titlePlaceholder, confirm, cancel, busy, failed, conflict, undoBody, undoAction, undoFailed, dismiss). Keep the German copy in the draft's voice („Szene teilen", „Nichts wird gespeichert, bis du bestätigst.").

The panel is non-modal and does not join `openRowMenus`; its own Escape cancels and returns focus to the editor. The undo bar is page-level over both desk and zen, `role="status"`, with the undo and dismiss buttons. Register the split request/focus state in the existing `novelId` reset effect.

- [ ] **Step 4: Re-run the tests.**

Run the same Vitest command — PASS.  
Run: `pnpm --dir web exec vitest run app/capabilities/writing/web/useAutosave.test.tsx` — PASS (the discard/reschedule path).

- [ ] **Step 5: Commit.**

```bash
git add app/capabilities/writing/web
git commit -m "feat(writing): confirm the scene split from the editor" \
  --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)"
```

The commit body carries `User-visible: Typing ## or using the scene menu or shortcut opens a confirmed split; cancel keeps the text and the split can be undone once.`

---

### Task 6: Prove the surface end to end and run the whole-scope gates

**Files:**
- Modify: `app/capabilities/writing/e2e/test_editor_e2e.py`
- Possibly: `app/capabilities/writing/e2e/conftest.py`

- [ ] **Step 1: Update the existing paste expectation and add the E2E legs.**

- `test_paste_and_drop_normalize_with_a_visible_report`: a pasted `- eins\n- zwei` becomes a real list; the report no longer names “Liste”; the stored body keeps the list markers. The heading/code/link labels stay.
- `test_a_scene_list_round_trips_in_the_editor`: type a bullet, Enter, a second bullet, Tab, a nested bullet; assert `<ul>` and a nested `<ul>`, no literal `-` in the prose, and the stored canonical body. Reload and assert the same. `assert_accessible(page)`.
- `test_the_hash_accelerator_previews_and_creates_nothing_until_confirmed`: seed “Vorher.\n\nNachher.”, place the caret at the start of “Nachher.”, press Enter, type `## `; assert the split panel with the preview and the scene row count unchanged; cancel; assert the `## ` text remains, no split panel, no new scene, and the stored body escapes the marker.
- `test_confirming_the_split_moves_the_tail_and_focuses_the_new_scene`: same setup, confirm with the title; assert the original body is “Vorher.”, the new scene follows with title and body “Nachher.”, the editor has focus, and the scene rows show the new order. `assert_accessible(page)`.
- `test_the_split_undo_restores_the_original_scene`: after a split, click the undo bar; assert the new scene is gone, the original body is restored and the focus is back. `assert_accessible(page)`.
- `test_the_scene_menu_and_shortcut_reach_the_split`: open the scene row menu, click “Szene teilen”, assert the panel; cancel; place the caret in a paragraph, press `Control+Shift+Enter`, assert the panel.
- `test_pasting_a_hash_line_never_opens_the_split`: paste `## Titel` text; assert the panel does not appear and the paste report handles it as before.

- [ ] **Step 2: Run the writing E2E file.**

Run: `just test-e2e-file app/capabilities/writing/e2e/test_editor_e2e.py`  
Expected: PASS. Read the output; a red or flaky leg is fixed, never re-rolled.

- [ ] **Step 3: Run the whole-scope gates and read every output.**

```bash
just check
just test-file app/kernel/content/tests/test_content_profiles.py
just test-file app/capabilities/writing/tests/test_scenes.py
just test-file app/kernel/tests/test_interchange_engine.py
pnpm --dir web exec vitest run lib/content/content.test.ts lib/words.test.ts app/capabilities/writing/web/SceneEditor.test.tsx app/capabilities/writing/web/WorkspacePage.test.tsx
just build
just check-generated
just test-e2e-file app/capabilities/writing/e2e/test_editor_e2e.py
just verify
```

`just verify` covers the touched scope (check, suites, build, affected E2E). Do not use `just verify all` for this change; the targeted set above is the full proof.

- [ ] **Step 4: Commit.**

```bash
git add app/capabilities/writing/e2e
git commit -m "test(e2e): prove scene lists and the split command" \
  --trailer "Assisted-by: OpenCode (deepseek-v4.1-flash)"
```

---

## Self-Review

- Spec §4.2/§4.5 lists and profile evolution → Tasks 1, 2, 3.
- Spec §4.4 canonical text (list markers, nesting, escapes) → Tasks 1, 2.
- Spec §5.1 editor lists, input rules, Tab conflict, pill hint → Task 3.
- Spec §5.3 a11y (semantic lists, named controls) → Tasks 3, 5, 6.
- Spec §6.2 confirmed split, preview, cancel, menu/shortcut, atomicity, undo → Tasks 4, 5, 6.
- Spec §7 import/export scene sequences with lists → Task 2 and Task 6.
- Spec §8 word count/search/AI context projection → Task 2.
- Spec §10 testing and evidence → every task; E2E in Task 6.
- Spec §13 review checklist → whole-branch review.
- No schema or migration change; no DOCX/EPUB adapter exists in v2, so “export” means the interchange archive canonical body, as spec §7.3 defines it.
