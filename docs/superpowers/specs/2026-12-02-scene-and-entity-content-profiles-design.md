# Scene and Entity Content Profiles

> **Status:** Accepted — owner approval 2026-12-02
> **Date:** 2026-12-02
> **Issue:** #1025 — Markdown markers render literally in the editor and dossiers
> **Type:** Design spec (content contract and consequences, not a rulebook)
> **Implementation plan:** separate artefact, not this document

---

## 1. Context and question

Two content kinds show raw authoring syntax:

- `SceneEditor` treats the scene body as plain prose and escapes it
  (`app/capabilities/writing/web/SceneEditor.tsx:274-307`). Markdown that
  arrives from the demo or an archive therefore appears as `## Scene 1`,
  `**Station Management**`, `*...*` and `---`.
- `EntityDossier` renders `entity.content` in a plain
  `whitespace-pre-wrap` paragraph (`EntityDossier.tsx:190-199`), and
  `DossiersPage` uses the same raw string for the card excerpt and search
  (`DossiersPage.tsx:293-330`).

The contracts already differ:

- `Scene.body` is plain prose (`app/kernel/contracts/novel.py:135`).
- `Entity.content` is explicitly Markdown (`app/kernel/contracts/knowledge.py:68-70`).
- The demo archive writes Markdown into both. Chapter 7 contains
  `## Scene 1`, `## Scene 2` and a `---` divider; the KB files contain
  headings, bold and lists.
- The interchange engine currently creates **one scene per chapter**
  (`app/kernel/interchange/engine.py:603,618`), so scene headings in a
  chapter body become literal scene prose.

The issue asks for one content contract. The answer is not one syntax for
every surface. It is **one enforcement pipeline with a declared profile per
content kind**:

> Every content kind declares what it may carry; one parser, normalizer,
> renderer and serializer enforce that declaration; no read surface shows
> raw authoring syntax.

This document records that design. It also records the owner's decision to
extend scenes beyond plain prose with lists and a scene-split command, and
why those land as a separate Lane A change rather than inside #1025.

---

## 2. Goals, non-goals, anti-goals

### Goals

- No raw authoring syntax in read or display surfaces.
- Scenes carry paragraphs, hard breaks, emphasis, strong emphasis, bullet
  and ordered lists (nested), and thematic breaks.
- Entity dossiers carry a safe CommonMark subset: headings, paragraphs,
  lists, blockquotes, emphasis, strong emphasis, thematic breaks and links.
- Storage remains canonical text; no new content column, table or tree
  format.
- One parser/normalizer pipeline; the editor, renderer, export and word
  count cannot drift.
- Import maps structural Markdown to the story model instead of teaching
  the editor to render it.
- Future marks and blocks are profile extensions, not schema migrations.
- The existing manuscript surfaces (autosave, word count, continuation,
  zen mode, export) keep working.

### Non-goals

- Full Markdown in scenes: no headings, links, images, code, tables or raw
  HTML in the scene body.
- A WYSIWYG editor for entity content. The entity dialog may keep source
  editing; the dossier is the rendered view.
- Images, code blocks, inline code or tables in the entity profile.
- Automatic scene creation on `##` without confirmation.
- A second source of truth for plain text or word counts.
- Collaborative editing, comments or revision marks in this change.

### Anti-goals

- Stripping markers only at display time.
- Two parsers (frontend and backend) with independently invented rules.
- Silent data loss on import.
- Raw HTML or `dangerouslySetInnerHTML` for imported content.
- A serializer whose output depends on the editor instance, locale or
  whitespace accidents.

---

## 3. Approaches considered

### A. Full Markdown everywhere

One CommonMark surface for scenes and entities.

- Pros: one grammar, one library, familiar source.
- Cons: it makes headings, links, code, tables and images available in
  prose where the model has no home for them; it contradicts the
  scene-centric draft and the owner decision; it turns the editor into a
  general Markdown editor with a false affordance for every unsupported
  node.

Rejected.

### B. Plain prose, strip or normalize markers at import and display

Keep both surfaces plain text; remove unsupported syntax before it reaches
the UI.

- Pros: smallest parser surface.
- Cons: loses emphasis, lists and dividers that the product needs; destroys
  round-trip; display-time stripping hides data; export (DOCX, EPUB, PDF)
  loses structure.

Rejected.

### C. Named profiles on canonical text

One CommonMark-based pipeline, two profiles with explicit allowlists;
storage stays text.

- Pros: precise, testable, no schema change; semantic lists and headings;
  export adapters can map the same AST; future marks are profile
  extensions; unsupported input can be reported instead of guessed.
- Cons: a real parser/serializer is required; escaping and canonical
  stability are work; the scene editor's "plain prose" docblock and
  `getText()` serializer must be retired.

Chosen.

### D. Store ProseMirror JSON or HTML

- Pros: the editor's tree is the truth; no Markdown serializer.
- Cons: the tree becomes the storage contract, every text reader needs a
  projection, and it adds a fourth format beside HTML, Markdown and prose.
  The owner decision already rejected this shape.

Rejected.

---

## 4. The contract

### 4.1 One pipeline, two profiles

```
source text
  → parser (CommonMark engine, profile options)
  → profile filter (allowed nodes/marks only)
  → normalizer (canonical markers, escapes, headings, lists)
  → typed AST
      → React renderer
      → ProseMirror editor document
      → export adapter (HTML/DOCX/EPUB/PDF)
      → plain-text projection (word count, search, AI context)
  → serializer (AST → canonical text)
```

The pipeline is the contract. A consumer that reads `Scene.body` or
`Entity.content` as a raw string for display is a defect.

### 4.2 `scene-prose`

| Kind | Allowed | Notes |
|---|---|---|
| Block | paragraph | blank line between paragraphs |
| Block | hard break | a single newline is a hard break (`breaks: true`) |
| Block | bullet list (v2) | nested; canonical bullet `-` |
| Block | ordered list (v2) | nested; preserve start number, sequential numbers |
| Block | thematic break | `---`; rendered as the house ornament |
| Inline | emphasis | `*...*` |
| Inline | strong emphasis | `**...**`; may nest with emphasis |
| Not allowed | headings, links, images, code, tables, blockquotes, raw HTML | normalized with a report on import |

`scene-prose/1` (Change 1, #1025) carries paragraphs, hard breaks,
emphasis, strong emphasis and thematic breaks. `scene-prose/2` (Change 2,
Lane A) adds bullet and ordered lists with nesting. The table describes the
target after Change 2; the v1 parser rejects list markers with a report
until the extension lands.

**Scene structure is not scene prose.** A line starting with `## ` is a
scene delimiter in the chapter archive format, never a heading inside a
scene. `###` and deeper headings are unsupported prose and are normalized
with a report.

**`---` is a thematic break**, not a scene delimiter. It renders as the
house divider and exports as the matching DOCX/EPUB separator.

### 4.3 `entity-dossier`

| Kind | Allowed | Notes |
|---|---|---|
| Block | paragraph | CommonMark soft breaks between source lines |
| Block | heading | levels 1-6; shifted to the dossier's outline |
| Block | bullet list | nested |
| Block | ordered list | nested; preserve start |
| Block | blockquote | nested |
| Block | thematic break | `---` |
| Inline | emphasis, strong emphasis | `*...*`, `**...**` |
| Inline | link | `http:`, `https:`, `mailto:` only; sanitized |
| Not allowed | images, code blocks, inline code, tables, raw HTML, footnotes | normalized with a report |

A leading H1 whose text equals `entity.name` is dropped during
normalization: the dossier already shows the name in its header. Other
headings remain and are rendered with a level shift so the page keeps one
heading hierarchy: the highest remaining content heading maps to page H3,
the next level to H4, and so on. A content body that starts with H2 after
the duplicate H1 is dropped therefore starts at H3, not H4.

Entity links open with `rel="noopener noreferrer"`; `javascript:`,
`data:` and protocol-relative URLs are refused.

### 4.4 Canonical text rules

The serializer is a contract of its own. Same AST must produce the same
bytes every time.

- Paragraphs are separated by one blank line.
- A single newline inside a scene paragraph is a hard break; entity
  paragraphs use CommonMark soft breaks and explicit hard breaks only.
- Bullet lists use `-`; ordered lists use the start number first and
  sequential numbers afterwards.
- Nested lists and nested block content indent by four spaces.
- Lists are tight: no blank line between items; one blank line before and
  after the list.
- A thematic break is `---` on its own line, one blank line before and
  after.
- Literal text that would be read as syntax is escaped: a line beginning
  with `- `, `1. `, `## ` or `---`, and inline `*`/`_` where the profile
  would treat them as emphasis. The exact escape set is pinned by the
  round-trip corpus, not by ad-hoc regexes.
- No trailing spaces; no tabs in serialized block structure.
- Canonical output never contains a syntax marker that the UI would show
  as prose.

### 4.5 Profile evolution

The profile is declared in one shared module and mirrored by the shared
golden corpus. The versions are deliberate:

- `scene-prose/1` — paragraph, hard break, emphasis, strong emphasis,
  thematic break (Change 1, #1025).
- `scene-prose/2` — adds bullet and ordered lists, including nesting
  (Change 2, Lane A).
- `entity-dossier/1` — the subset in §4.3 (Change 1).

Adding a mark or block is a profile extension:

1. add it to the profile declaration;
2. add parser/filter/serializer support;
3. add renderer, editor and export support;
4. add round-trip and golden-corpus tests.

No schema or API change is needed because storage stays text. Removing a
node would be a migration and is out of scope.

---

## 5. Rendering and editing

### 5.1 Scene editor

`SceneEditor` becomes a profile-aware editor, not a plain-text box.

- TipTap extensions in `scene-prose/1`: paragraph, hard break, bold,
  italic, horizontal rule, undo/redo, zen focus. Headings, links, code,
  blockquote, images and tables stay disabled. Change 2 adds bullet list,
  ordered list and list item.
- `onUpdate` emits canonical text through the scene serializer. `getText()`
  is no longer the save format: it loses marks and (from Change 2) list
  structure.
- Input rules and a discoverable, keyboard-accessible formatting
  affordance create emphasis and thematic breaks in Change 1, and lists in
  Change 2. Typing `- ` must produce a real list, not literal prose.
- Paste and drop go through the normalizer; unsupported nodes degrade with
  a visible report.
- The ghost preview and acceptance use the same parser and serializer.
  Streaming text renders as a tolerant plain projection; the pending face
  renders the parsed profile; accepted text is normalized before insertion.
- The autosave chain continues to own the write; an unchanged AST must
  serialize to identical bytes, so no phantom save is scheduled.

**Keyboard conflict — Tab.** Tab is currently the ghost's acceptance key
(`SceneEditor.tsx:684-706`), but Tab is also the standard list indent key.
The contract:

- inside a list item, Tab/Shift-Tab indent and outdent;
- at the ghost's seat (document end, not inside a list), Tab accepts the
  proposal;
- `Ctrl+Enter` accepts from anywhere in the prose and is the alternative
  shown by the pill when Tab has a list meaning.

The pill's hint and `aria-keyshortcuts` follow the context. This must be
covered by editor tests, including a pending proposal while the caret is in
a list.

### 5.2 Entity dossier

- `EntityDossier` renders the typed AST into React nodes; it never renders
  `entity.content` as a raw paragraph.
- `DossiersPage` uses the plain-text projection for the card excerpt and
  for `matchesNameOrBody`; search must not match Markdown markers.
- Empty content is decided from the plain-text projection, not from raw
  trimming.
- The edit dialog may keep a source textarea, but it is an explicit
  authoring surface. It gains the same rendered preview if the plan keeps
  source editing; a WYSIWYG entity editor is not required.
- Headings are shifted to fit the dossier outline; lists are semantic
  `<ul>`/`<ol>`; links are sanitized.

### 5.3 Accessibility

- Lists render as real lists; headings keep a monotonic hierarchy.
- The scene editor keeps its labelled textbox, `aria-multiline` and
  `aria-label`.
- The thematic break is decorative and exposes no text.
- The ghost's live-region behaviour stays as it is; the formatting
  affordance is keyboard reachable and has a name.
- Axe checks cover a dossier with headings, lists and links, and a scene
  with a list, emphasis and a divider.

---

## 6. Scene structure and the split command

### 6.1 Archive semantics

The chapter archive body becomes an explicit scene sequence:

```
## Scene 1: Title

Scene one prose.

---

Scene one continuation.

## Scene 2: Title

Scene two prose.
```

- A line matching `## ` at the start of a line starts a new scene; the
  rest of the line is the scene title.
- A bare `##` starts an untitled scene.
- Content before the first `##` becomes an untitled scene when non-empty.
- `---` stays inside the current scene as a thematic break.
- Export joins scenes with `## <title>` (or `##` for an untitled scene),
  one blank line before and after the heading.

This is backward compatible: an archive with no `##` headings remains one
scene. It fixes the demo without teaching the editor that `##` is prose.

The interchange engine changes from one `scenes.create(chapter.body)` call
to a scene-sequence import/export. `ChapterFile.body` stays a string; the
serialized scene sequence is its Markdown form.

### 6.2 Live split command

Typing `## ` at the start of an empty block opens an inline **Szene
teilen** command. It does not create anything until confirmed.

- The command previews the new scene title (the text after `## `).
- On confirm, the current scene is split at the command line: content
  before the line stays, the line becomes the new scene title, content
  after the line moves to the new scene.
- The new scene is inserted after the current scene and receives focus.
- The operation is atomic: one backend transaction or split endpoint, not
  two independent autosaves.
- A single undo action is offered for the session; it restores the original
  scene body and removes the new scene. The implementation must define
  whether this is a compensating client action or a dedicated merge
  endpoint.
- Cancel leaves the typed text in place. It is literal user input, not
  imported syntax; the serializer escapes it so export cannot invent a
  scene.
- The command is also reachable from the scene menu and a keyboard
  shortcut; `##` is an accelerator, never the only door.
- Paste and import never trigger the live command; they use the structural
  import path.

### 6.3 Why not automatic

Automatic creation would be a cross-scene write inside autosave, with
position shifts, focus moves and an undo problem. It would also make `##`
a hidden syntax that writers must know. The confirmed command keeps the
smart part and makes the consequence visible.

---

## 7. Import, export and backfill

### 7.1 Chapter import

1. Split front matter as today.
2. Split the body into scene sections at `## ` / `##` lines.
3. Parse each section with `scene-prose`.
4. Create one scene per section with its title, position and canonical body.
5. Report every normalized unsupported construct through a dedicated
   `normalizations` array on the import report; do not overload
   `conflicts` with a degradation that is not a contradiction.

### 7.2 Entity import

1. Parse front matter as today.
2. Parse the body with `entity-dossier`.
3. Drop a leading H1 equal to the entity name.
4. Store the canonical Markdown body.
5. Report every normalized unsupported construct.

### 7.3 Chapter export

1. Serialize each scene with `scene-prose`.
2. Join scenes with their `##` headings.
3. Keep the existing front matter and chapter metadata.
4. A single untitled scene exports as its plain body, without a `##`
   heading. This keeps the old one-scene archive shape byte-compatible. A
   titled scene or a chapter with more than one scene uses headings; an
   untitled scene among them is a bare `##` line.

### 7.4 Degradation rules

Unsupported constructs are never silently dropped. The import report names
the file and the construct. The default degradation is deterministic:

| Source | Scene profile | Entity profile |
|---|---|---|
| heading | unsupported; paragraph text + report | rendered; leading duplicate H1 dropped |
| link | link text + report (URL dropped) | rendered and sanitized |
| image | alt text + report | alt text + report |
| code block / inline code | text + report | text + report |
| table | flattened cell text + report | flattened cell text + report |
| raw HTML | text as authored + report | text as authored + report |
| blockquote | text + report | rendered |

The exact mapping is pinned by tests; this table is the default, not a
license to guess per file. The parsers are CommonMark, not GFM: a pipe table
is paragraph text under this pipeline, so the table row is the fallback for a
source dialect that carries table nodes — the cells survive as text, and no
table node is rendered or reported.

The import report gains a dedicated `normalizations` array with one entry
per degraded construct (`file`, `surface`, `construct`, `action`). It is a
report, not a second content store; if the public receipt shape cannot
carry it, the API grows that one field rather than hiding the degradation
in logs.

Round-trip guarantees are about canonical text, not the source file's
bytes. Dropping a leading duplicate H1, normalizing list markers or
escaping a literal marker are intentional canonical changes. The source
byte round-trip is not a goal; the canonical round-trip is.

### 7.5 Backfill

No schema migration. A one-time normalizer is part of Change 1:

- normalizes existing scene and entity text to the canonical profile;
- drops a leading duplicate H1 in entity content;
- reports scenes that still contain structural `##` headings instead of
  silently splitting them;
- supports a dry run with a diff report;
- is not part of the read path.

The demo is re-seeded or re-imported after the import path changes; that is
the clean way to repair the demo's scene structure. The normalizer is a
CLI/management command, not a UI surface; if its scope grows beyond a
narrow script, it becomes its own chore rather than widening #1025.

---

## 8. Word count, search and AI context

All three read the **plain-text projection** of the AST, never the raw
canonical text.

- **Word count:** inline marks do not affect token boundaries; block
  markers (`-`, `1.`, `---`) are stripped. The SQL expression in
  `app/capabilities/writing/repository.py:26-51` and the web
  `countWords` helper move together, as they do today.
- **Search:** `DossiersPage` searches the projection, not
  `entity.content`. The database `search_text` column remains
  name/aliases/tags only; content search is client-side.
- **AI context:** continuation and extraction prompts receive the
  plain-text projection. Model output is normalized to the scene profile
  before preview or insertion, so a model that emits Markdown cannot leak
  raw markers into the prose.
- **Model-output boundary:** the streaming preview is a tolerant parsed
  face; the editor normalizes at acceptance, and the scene service
  re-validates/normalizes on write. One boundary for the stored body, not
  a client-only rule that a second consumer can bypass.

---

## 9. Technology

- **Parser family:** CommonMark engines on both sides, with `breaks: true`
  for the scene profile and default CommonMark for the entity profile.
  The repo already carries `@tiptap/markdown` and `react-markdown` on the
  web side; the plan reuses them where they fit instead of adding a second
  parser family. The backend gets one CommonMark engine for export and
  parity (`markdown-it-py` is the candidate; add it only when the backend
  actually parses, not before).
- **Editor bridge:** `@tiptap/markdown`/`prosemirror-markdown` for the
  TipTap document, wrapped by a custom canonical serializer. The library
  parser is not the contract; the profile filter and canonical serializer
  are. If the bridge cannot guarantee profile enforcement, a thin
  `markdown-it` layer is added and the existing bridge stays the editor
  transport.
- **React renderer:** `react-markdown` with an explicit allowed-elements
  set, or `markdown-it` tokens rendered to React nodes. No raw HTML.
- **Parity:** one shared golden corpus (input, expected AST or expected
  canonical text, expected plain text) read by TypeScript and Python
  tests. No hand-rolled regex parser in either language.
- **No new runtime dependency in the kernel** unless the backend must
  parse for export. The word-count projection may be implemented as a
  narrow SQL/regex strip, with tests proving it matches the parser's
  projection for the corpus; that strip is the only allowed duplicate and
  it is corpus-pinned.

---

## 10. Testing and evidence

- **Golden corpus:** the Dead Signal demo (chapter 7, KB files) plus the
  persistence/import fixtures.
- **Round-trip:** parse → serialize → parse is AST-identical; serialize →
  parse → serialize is byte-identical. Property tests include literal
  `*`, `_`, `-`, `1.`, `##` and `---`.
- **Profile tests:** every allowed node renders; every disallowed node is
  reported and degraded deterministically.
- **Parity tests:** TypeScript and Python produce the same plain text and
  the same canonical text for the corpus.
- **Editor tests:** emphasis/strong/thematic-break input rules and the
  formatting affordance (Change 1); list input rules, Tab inside a list vs
  ghost acceptance, and the split command (Change 2); paste normalization,
  autosave emits canonical text, unchanged AST emits identical bytes.
- **Scene split tests:** archive import/export, title/empty title, `---`
  inside a scene, literal `##` escaping, atomic split, undo, cancel
  (archive import/export in Change 1; the live split in Change 2).
- **E2E:** chapter 7 shows two scenes with titles and a divider, no raw
  `##`, `---`, `*` or `**`; dossier shows headings, lists, links and no
  raw markers; card excerpt and search use plain text.
- **Accessibility:** axe on the dossier and the scene editor; heading
  hierarchy and list semantics.
- **Word count:** marker-only lines do not count; inline marks do not
  split tokens; frontend and SQL agree.
- **Gates:** `just check`, the touched test files, the writing and
  knowledge E2E legs, `just verify` for the touched scope. A gate counts
  only when its output is read.

---

## 11. Delivery shape and consequences

### 11.1 Delivery

- **Change 1 — #1025, bounded rendering/import fix:** entity dossier
  renderer; scene profile v1 (paragraph, hard break, emphasis, strong,
  thematic break); chapter import maps `##` scenes and `---` dividers;
  demo re-seed; word count/search projections; the one-time normalizer
  command. No scene lists, no split command.
- **Change 2 — Lane A:** scene lists (bullet/ordered, nested), the live
  split command and its endpoint/undo, profile extension, editor
  affordances and E2E. This is a new user-visible surface and gets the
  full Lane A protocol.

Change 1 is Lane A in practice: it touches writing, knowledge and
interchange, and its diff will exceed the Lane B file/line guard. It adds
no new route, endpoint or schema migration, but it still gets the design
doc, the plan, an independent review and the capability E2E legs. Calling
it "bounded" describes the scope, not the lane.

The shared parser/profile infrastructure used by both changes is the same
module; it lands with Change 1 and is extended in Change 2.

### 11.2 Consequences

- `SceneEditor`'s "plain prose" docblock is obsolete and must be rewritten.
- `getText()` is retired as the save serializer; a canonical serializer
  takes its place.
- Scene bodies become richer text; every consumer that displays or counts
  them must use the projection.
- Chapter archives gain scene-sequence semantics; import/export tests
  change.
- Entity content is rendered, not shown as source, in the dossier.
- The 2026-11-30 owner decision (em/strong only) is extended by lists and
  thematic breaks; this document is the record of that extension.
- Canonical stability is now a compatibility contract: a serializer change
  that alters bytes for the same AST is a breaking change.
- Tab's ghost/list conflict is resolved explicitly, not by accident.
- The demo data proves the contract end to end; it is not a special case
  in the UI.

---

## 12. Decisions and open points

### Decided here

- Two profiles on one pipeline: `scene-prose`, `entity-dossier`.
- Scene profile includes lists and thematic breaks; no headings, links,
  code, tables, images or raw HTML.
- Entity profile is the proposed CommonMark subset, no raw HTML.
- `##` opens a confirmed split command; no automatic scene creation.
- `---` is a thematic break, not a scene delimiter.
- Leading duplicate H1 in entity content is dropped in normalization.
- #1025 and the lists/split change are separate deliveries.
- A single untitled scene exports as its plain body, without a `##`
  heading; titled or multi-scene chapters use headings.
- The import report carries a dedicated `normalizations` array.
- The streaming preview is tolerant; acceptance and the service write are
  the normalization boundary.
- The one-time normalizer is part of Change 1; it is not a read-path
  rewrite.
- #1025 is Lane A because of its cross-capability, multi-layer diff.
- Canonical round-trip is the guarantee; source-byte round-trip is not.

### Left to the implementation plan

- Exact split endpoint shape and undo mechanics (compensating action vs
  merge endpoint).
- Whether the entity edit dialog gains a preview in Change 1 or a later
  polish change.
- Exact escape set for literal marker characters, pinned by the corpus.
- Whether blockquotes belong in the scene profile later; they are not in
  it now.
- Exact visual treatment of the thematic break in editor, reading view
  and export.
- Which existing TS markdown bridge is kept, and whether a backend
  CommonMark dependency is needed for export; both are decided by the
  golden-corpus parity tests, not by preference.

---

## 13. Review checklist

- [ ] No display surface reads `Scene.body` or `Entity.content` raw.
- [ ] Every allowed profile node renders semantically.
- [ ] Every disallowed node is reported and degraded deterministically.
- [ ] Canonical serializer is byte-stable.
- [ ] Word count, search and AI context use the plain-text projection.
- [ ] Chapter import/export round-trips scenes and dividers.
- [ ] The live split is confirmed, atomic and undoable.
- [ ] Tab works in lists and still accepts the ghost at its seat.
- [ ] The demo shows no raw authoring syntax.
- [ ] Gates and E2E evidence are read, not assumed.
