# Narrare — Formatting wave: italic and bold in scene text (design)

- Status: approved by the product owner on 2026-12-02 — the document as a whole,
  with Q2's decision of 2026-12-01 (the two-hard-break limit stays). Amended
  on 2026-12-03 after the Stitch round: the owner decided Q1, Q3 and Q4 (§16),
  and §10 carries the round's outcome with the checkpoint decisions D1–D6.
  §7.1's word-count treatment is this
  document's call (M3), resting on the quality concept's rule D1; the
  `SourceVersion` content hash stays that concept's open question (§5.8), and
  this document only recommends the stored text.
- Date: 2026-11-30 — drafted in the plan session; completed and verified on
  2026-12-01 against `main` (`9e8ff6001`); revised the same day after the
  independent review; approved by the owner on 2026-12-02.
- Corrected: 2026-12-02, after the PR review — §7.2 (the continuation's entity
  scan reads the normal form) and §7.3 (marker costs).
- Amended: 2026-12-03 — the Stitch round's archive and the owner's checkpoint
  (§10); Q1, Q3 and Q4 decided (§16).
- Type: Wave design, **Lane A** — a new user-visible surface (the formatting
  control), so: design doc, plan, one implementer and one reviewer per task, one
  whole-branch review, a new E2E leg (`AGENTS.md:112-115`).
- Design authority: Stitch. The formatting control's drafts were drawn by the
  2026-12-03 round and are archived under `docs/design/stitch/screens/writing/`
  (§10); the port follows them for the control's design.
- Depends on:
  [the AI quality architecture concept](2026-11-30-evidence-based-ai-quality-architecture-design.md)
  (its rule D1): evidence and anchor resolution, deterministic metrics, the word
  count and the LLM inputs of the analyses read a
  **marker-free normal form** of the scene. This document defines that form and
  its character spans (§5.8, §7); the concept leaves continuation and rewriting
  to this document.
- Origin: owner decisions of 2026-11-30 — a scene must carry at least italic and
  bold; storage form 2: emphasis as characters in the stored text, `em` and
  `strong` only (rejected: pure prose, TipTap JSON as storage, a prose column
  plus mark ranges).
- Verified: 2026-12-01 against `main` (`9e8ff6001`) and the installed packages
  (`@tiptap/*` 3.35.0, `marked` 17.0.6, `prosemirror-view` 1.43.0): every
  `path:line` below was read, every API claim re-run (Appendix A), the grammar
  of §5 re-implemented as a probe (§5.5); re-verified the same day after the
  independent review (R2 split, R5 corrected for marked bodies, the live tests
  added as readers, the knowledge leg extended); every `path:line` re-read on
  2026-12-02 at the PR head (`2a9b26272`, rebased onto `main` `e8c776bd2`), and
  the PR-review corrections re-checked the same day.

---

## 1. Intent and why

A novel emphasises. Today a Narrare scene cannot: the editor is plain prose with
marks switched off, and an asterisk an author writes is shown, counted, exported
and fed to the model as an asterisk (`app/capabilities/writing/web/SceneEditor.tsx:1-19`,
`:251-269`). The wave lets a scene carry **italic** and **bold**, stored as marker
characters in `Scene.body`, and gives the author a control for it.

The storage form is the owner's. This document fixes what that form still leaves
open: the marker syntax, the one reader every text goes through, what every
counter and cutter does with markers, and what the wave proves.

A dependency is decided and binds this wave: the AI quality architecture concept
(rule D1) has the analyses, the metrics, the word count and the evidence read a
scene as a marker-free **normal form**, and leaves its definition to this
document. So the wave does not only put markers *in* — it also defines how the
server reads them *out* again (§5.8), and the knowledge jobs and their two live
tests read through that form from the first commit that carries markers (§7.2).

## 2. Goals, non-goals, anti-goals

**Goals**

- G1 — A scene carries italic and bold; it survives autosave, reload, duplicate,
  export and import unchanged.
- G2 — Every body stored before the wave that contains neither `*` nor `\` reads
  as it does today and is its own normal form. A body with paired `*…*` gains the
  emphasis its author wrote — the demo corpus does (§3); a body with `\*` or `\\`
  loses that backslash (§12). No migration, no change to any stored word count;
  stored text is rewritten in bytes only where §12 names it, never in meaning.
- G3 — One reader: the text the editor loads, the text the model streams, the
  text pasted in and the text imported all go through one parser with one grammar.
  One grammar, two implementations — TypeScript for the editor, Python for the
  server's readers (§5.8) — pinned to one shared fixture, never two grammars.
- G4 — What the author sees is what is stored: a document serializes to text that
  reads back as the same text with the same marks (§5.5), except the one old
  limit of §5.7, two consecutive hard breaks.
- G5 — The formatting control exists as a harmonized Stitch draft before any
  control code, in light and dark, and is operable by keyboard and assistive
  technology.
- G6 — A green E2E leg drives the real path: format, autosave, reload, export.
- G7 — Every server reader of a scene body reads the form this document names for
  it (§7.2): the analyses the normal form, as the quality architecture decided;
  the count the stored string, which is the normal form's count.

**Non-goals** (later work or never — §13)

Headings, lists, links, code, underline, strikethrough, `_` markers, a scene
separator as a construct, formatting in knowledge documents (already Markdown).

**Anti-goals**

- A second grammar: Markdown parsed by a library for one path and by our own code
  for another — or two grammars, one per language.
- A word count that changes for any existing body, or differs between SQL and the
  client.
- A stored normal form: a second column, a cache, a hash input (§5.8 N3). The
  normal form is computed by reading, never persisted.
- A locally invented control. Stitch alone designs it.
- Escapes or marker characters appearing in a paragraph that had none, in a
  stored body the author did not edit.

**Constraints**

- The five standing rules (`docs/_shared/CONSTRAINTS.md`): rule 1 (a capability
  never imports another — the Python reader lives in `app/kernel/`, §5.8), rule 2
  (green E2E per capability: the new writing leg, the knowledge leg extended with
  a marked scene), rule 5 (de/en/fr catalogs, sorted, same keys).
- The v2 architecture spec stays the structural authority; the wave is **Lane A**
  (`AGENTS.md:112-115`): design doc, one implementer and one reviewer per task,
  one whole-branch review, a new E2E leg.
- Governance budget (spec §8): no new rule, registry, check script or mandatory
  document (Appendix B).
- Stitch is the sole design authority; "No undrafted code" and "Drafts before
  code" (`ROADMAP.md:45-46`, `:171-172`) make the round the first task.
- UI work by subagents, models named per dispatch (`AGENTS.md:95-100`); conventional
  commits with real `User-visible:` lines; plain PR titles; one E2E stack at a
  time on the 9-GB machine.
- The quality architecture's rule D1 (header): the normal form is not this
  document's to question, only to define.

## 3. Where `main` stands

| Fact | Where |
|---|---|
| `Scene.body` is `Text`, no format stated | `app/kernel/contracts/novel.py:135` |
| Editor: StarterKit with `bold: false`, `italic: false`; loads `bodyToHtml(body)`; emits `editor.getText()` with no options | `SceneEditor.tsx:251-269`, `:582-586` |
| Ghost: streaming face renders text in one `<p>`; pending face splits with `proseBlocks`; accept inserts `bodyToHtml(proposal.text)` | `SceneEditor.tsx:316-333`, `:346-379`, `:648-671` |
| Word rule: one whitespace class, trim then split, in SQL — twice, writing's and planning's own copy (gap row 20's standing precedent) — and in JS; counts the raw string | `app/capabilities/writing/repository.py:32-51`, used at `:150`, `:421`, `:429` (`count_words`), `:465`; `committed_body` (`:443-457`) reads the body the day's diff counts from; `app/capabilities/planning/repository.py:25-44`, used at `:167`; `web/lib/words.ts:19-32`, used at `app/capabilities/writing/web/EditorColumn.tsx:329`, `:375`, `workspace.ts:1032-1034` |
| Continuation: the active scene's tail and entity scan, the predecessors' tails and the prompt budgets cut the stored body by character offset | `app/capabilities/writing/service.py:562`, `:588`, `:640`, `:649`; `app/capabilities/writing/prompts.py:195`, `:224-231`, `:425-437` |
| Knowledge jobs join the scene bodies per chapter, cut at `BODY_LIMIT = 20_000` characters, and feed the entity extraction and the consistency check; the prompt page's two live tests read the same join | `app/capabilities/knowledge/jobs.py:288-312`, `:347-358`, `:408-442`, `:491-492`; `app/capabilities/knowledge/prompts.py:59`, `:281-310`, `:313-340` |
| Interchange joins and writes the chapter body as-is; the import stores an archive's body as-is and compares prose with prose | `app/kernel/interchange/engine.py:285-295`, `:602-603`, `:607`, `:618`; `app/kernel/interchange/format.py:258-295`, `:303-308`, `:679` |
| `@tiptap/markdown` 3.35.0 is declared and never imported | `web/package.json:19` |
| Demo chapters already use `*…*` as emphasis | `app/kernel/interchange/demos/*/chapters/*.md` — 13 files, 270 asterisks, 135 single-asterisk pairs; no `**`, no `***`, no `* * *`, no `_`, no `\`, no unbalanced line |
| Stitch: the conceptual architecture names a floating toolbar with formatting; no archived writing screen — no archived screen of any area — draws a formatting control; "kursiv" appears only in comments | `docs/design/stitch/documents/screen-architecture.md:77`; `screens/writing/workspace-scene-centric.html:339`, `:377` |
| Gap row 22 defers consecutive hard breaks to "a formatting wave choosing a richer storage format" | `docs/design/stitch/gaps/2026-11-16-w4.md:115` |
| The quality architecture concept's rule D1: analyses, metrics, word count and evidence read a marker-free normal form whose definition belongs to this document; continuation and rewriting are this document's to decide | [AI quality architecture concept](2026-11-30-evidence-based-ai-quality-architecture-design.md): §9.1, §11.2, §11.3, §13 |

## 4. Approaches considered

**Storage form — owner chose (2026-11-30):** markers in the stored text, `em` and
`strong` only. Rejected: pure prose (cannot emphasise); TipTap JSON as storage
(readers outside the editor would need the editor to count, cut and export); a
prose column plus mark ranges (two homes for one text).

**Marker syntax — this document's call, three real alternatives:**

| Alternative | Trades off | Verdict |
|---|---|---|
| **Asterisk runs: `*em*`, `**strong**`, `***both***`** with a small own grammar (§5) | Needs our own parser (~80 lines) and a serializer that verifies itself | **Chosen.** Authors, models and every Markdown tool already write it; the demo corpus is already in it; exports stay readable Markdown; the grammar is ours, so the serializer can be made total (§5.5). |
| HTML tags `<em>`, `<strong>` | Unambiguous, trivial to count; but hostile to hand-edited files, not what models emit, and the 135 demo pairs would need rewriting | Rejected. |
| CommonMark through `marked` (shipped inside `@tiptap/markdown`) | Battle-tested emphasis, no code of ours; but it is block Markdown — `# Kapitel` is a heading, `- Punkt` a list, and a `---`, `***` or `* * *` line is a thematic break; with `horizontalRule` switched off, as a prose schema must, `@tiptap/markdown` drops the line without replacement (the probe in Appendix A shows both) — and its punctuation rules leave editor states it cannot serialize (italic quotes directly after a word: `x*"foo"*` is plain text in CommonMark) | Rejected as the engine; kept as the compatibility oracle (§5.6). |

## 5. The scene text format (normative)

One grammar, one home. The module that implements it (in
`app/capabilities/writing/web/`, name is the builder's) carries this section as
its docblock and the conformance tables as its test fixture — one fixture file,
shared with the Python reader of §5.8. The decision is recorded as an ADR (§14);
`Scene.body`'s comment points at it.

### 5.1 Blocks — unchanged

Paragraphs are separated by a blank line (`\n`, optional spaces or tabs, `\n` —
`proseBlocks`, `SceneEditor.tsx:285-291`); a single `\n` inside a paragraph is a
hard break. Blocks are trimmed; empty blocks are dropped — in the editor's
document. The normal form of §5.8 keeps the stored whitespace as it is and only
resets a paragraph's pairing stack at a blank line. Nothing in this wave changes
the block rule.

### 5.2 Inline characters

- A backslash followed by `*` is an escape: a literal asterisk. A backslash
  followed by a backslash is an escape: a literal backslash. Every other backslash
  is an ordinary character.
- A maximal run of `*` is a **delimiter run**. A part of length 1 means `em`, 2
  means `strong`, 3 means both. A run is walked as §5.4 says: what it closes, it
  closes from its start; a remainder of 1 to 3 that may open opens; every other
  star is text. A run of four or more is therefore text unless it closes
  something first — `****` on its own is four asterisks, `*a****b*****c**` is
  em, both, strong. No run longer than three opens.
- Everything else, `_` included, is text.

### 5.3 When a run opens or closes

- A run **may close** when the character before it is not whitespace. The start
  of the paragraph counts as whitespace.
- A run **may open** when the character after it is not whitespace. The end of the
  paragraph counts as whitespace.
- Whitespace is the word rule's class. Within one language it is shared by
  reference, never repeated: `web/lib/words.ts:19` for TypeScript; the kernel
  reader names the same class once for Python, because a capability never
  imports another and the shell's `web/lib` is not Python's to import either
  (the `_word_count_expression` pair is the standing precedent). The shared
  fixture of §5.8 pins both with rows over tab, newline, U+00A0, U+2007, U+202F
  and U+3000.

### 5.4 Pairing

Runs are walked left to right over a stack of open runs, one stack per paragraph.

1. If the run may close and the stack is not empty, take the top open run `T`.
   The run closes `T` when it is at least as long as `T` **and** the rule of 3
   allows it: the run does not close `T` if it may also open, the length of what
   is still left of the run and the length of `T` sum to a multiple of 3, and
   they are not both multiples of 3. Closing consumes `T`'s length from the start
   of the run and switches `T`'s marks off. Repeat with the remainder and the
   next open run.
2. A remainder that may open and is 1 to 3 long opens with its own marks.
3. Any other remainder is text.
4. At the end of the paragraph, open runs that never closed are text.

The rule of 3 is CommonMark's. It is what makes a strong inside an italic with no
space nest instead of closing: `*a**b**c*` reads as italic over all three with
`b` also strong. The walk is total: every star is markup or text, nothing is
pending at the end of a paragraph.

### 5.5 Serialization and its invariants

A document becomes text paragraph by paragraph: hard breaks are `\n`, paragraphs
join with `\n\n`. The serializer works per paragraph over the characters and their
mark sets, with a stack of open runs, and is **total** — every document the editor
can hold has a text. Three rules carry it (one reference implementation of §5,
checked over the generated set of §11.2 — 115,400 documents, none without a text
— and the thirteen demo chapters):

- **Whitespace is expelled at every boundary.** Each whitespace character
  carries the marks the document gives it, clipped to the next non-whitespace
  character's: a mark is kept only where the open stack holds it as a prefix and
  the next non-whitespace character carries it too, and every other mark closes
  before the whitespace. Two spans with an unmarked space between them
  stay two spans (`*a* *a*`); a mark over `a b` keeps its space (`*a b*`). A
  mark therefore never covers the whitespace at the edge of its span, a delimiter
  always has a word character on its inner side, and a boundary that falls on a
  space closes before the space and opens after it. A mark that spans a hard
  break keeps it: `*Zeile eins\nZeile zwei*`.
- **At a set change between two non-whitespace characters, change as little as
  reads back.** Keep the open runs that still hold, close the rest innermost
  first, open one run for the marks that are new; where no prefix of the stack
  fits the new set, close everything and open anew (`*a***b**`). The serializer
  tries the shortest emission and re-reads it — the rule of 3 can read a short
  one differently — and falls back to the longer. This is why a run may act as
  closer and opener at once (§5.2).
- **Literal stars and backslashes are emitted verbatim first** and escaped only
  when the verbatim paragraph does not read back as the document. The serializer
  decides by re-reading its own paragraph; a paragraph that does not read back is
  never saved silently.

**Invariants — the acceptance of every implementation:**

- **R1 Read-back.** For every document the editor can hold, `parse(serialize(doc))`
  has the same text and the same mark on every non-whitespace character. The one
  exception is old and stays (§5.7): two consecutive hard breaks.
- **R2 Stored identity** — two claims, kept apart.
  - *R2a Meaning, universal:* for every stored body, whatever its whitespace
    shape, `serialize(parse(body))` reads back exactly as `body` does — same
    text, same marks on every non-whitespace character. The markup may be laid
    out differently.
  - *R2b Bytes:* byte identity holds for every body this serializer writes (it is
    a fixed point — the next serialization of the same document changes nothing),
    for the demo corpus (916 blocks) and for every body without `*` and `\` that
    is in the editor's whitespace shape (§5.1: blocks trimmed, empty ones
    dropped). A body outside that shape — `  Hallo  ` — is trimmed by its first
    saving edit. A stored paragraph is rewritten in bytes — never in meaning —
    when its layout is not the serializer's: an escape the grammar does not need
    is dropped (a `\*` before a star that would be text anyway, a `\\` before a
    backslash that would be text anyway), an implicit one is made explicit
    (`\\*` → `\\\*`), a run left open across a space and reopened is closed
    (`*a *a**` → `*a a*`), or runs longer than the shortest emission shrink
    (`*a****b*****c**` → `*a**b*****c**`). Over 175,782 generated stored
    paragraphs: 78,056 rewritten in bytes — 57,261 dropped an escape, 20,779
    made one explicit, 16 re-laid a foreign layout; meaning changed in none,
    no paragraph gained a backslash that had none, no drift on a second pass
    (§12).
- **R3 Old bodies.** A body without `*` and `\` in the editor's whitespace shape
  serializes byte-identically to today's `editor.getText()` — and is its own
  normal form (§5.8). An untrimmed body (`  Hallo  `) keeps that normal form and
  loses its edge whitespace at the first saving edit, exactly as today.
- **R4 Count.** The word count is the count of the normal form, which equals the
  count of the stored string (§7.1); neither changes.
- **R5 Positions.** The parse yields the three maps of §5.8: every position of
  the normal form to the stored text, every position of the stored text back to
  the normal form, and every position of the normal form to the editor's
  document. The editor
  holds the normal form with marks, never the stored text: `N[p]` sits at
  ProseMirror position *open(k) + 1 + (p − first(k))* — the open position of its
  paragraph *k* plus its index inside the paragraph — where the paragraphs are
  the editor's blocks (§5.1: trimmed, empty ones dropped) and a hard break's
  `\n` is the `hardBreak` node's one position. A position in whitespace the
  editor trims has no position of its own and maps to the paragraph edge §5.8
  gives — a span start to the next content start, a span end to the previous
  content end — so a span wholly inside that whitespace is empty at the edge,
  never inverted. Verified on the installed schema with
  `*Hallo* Welt` (the `W` is `N[6]`, position 7, stored offset 8), `a\*b`, a
  hard break inside a mark, and a body with trimmed edges and two paragraphs.

### 5.6 Conformance tables

Parsing (verified with a reference implementation against the thirteen demo
chapters and the `marked` 17.0.6 shipped with `@tiptap/markdown`):

| Text | Reads as |
|---|---|
| `*Welcome,* flüsterte der Kompass.` | `em` over `Welcome,` |
| `*"Maya."*` | `em` over `"Maya."` |
| `**"Du *wirst* gehorchen."**` | `strong` over the quote, `em` over `wirst` |
| `***Warnung***` | `em` and `strong` |
| `*a**b**c*` | `em` over all, `strong` over `b` (as CommonMark) |
| `(*aside*)`, `„*Nein*“`, `x*"foo"*`, `un*glaublich*` | `em` over the word |
| `2*3*4` | `em` over `3` — as CommonMark; write `2\*3\*4` for a product |
| `* * *`, `***`, `---`, `* Punkt`, `# Kopf` | text — a separator is prose |
| `snake_case __init__ [1] ~x~` | text |
| `*offen`, `a * b * c` | text |
| `*a **b* c**` | text `*a `, then `strong` over `b* c` |
| `*a**b*` | text — where CommonMark reads `em` over `a**b` |
| `\*wörtlich\*` | text `*wörtlich*` |
| `*—END—*`, `*Epilog:*` | `em` |
| `*a****b*****c**` | `em` over `a`, both over `b`, `strong` over `c` — the long runs close first, then open |

Serializing documents that did **not** come from a parse — the states an author
reaches by toggling marks. One conforming text each; any text that reads back
with the same marks is conforming, and the builder's may differ:

| Document | Text | Reads back |
|---|---|---|
| `em` and `strong` on one span | `***Warnung***` | as written |
| `em` on `a` and `c`, `strong` alone on `b`, no spaces | `*a***b***c*` | as written — as CommonMark |
| `strong` on `a` and `c`, `em` alone on `b`, no spaces | `**a***b***c**` | as written |
| `em` on `a`, `em`+`strong` on `b`, `strong` on `c`, no spaces | `*a**b*****c**` | as written: the five-star run closes strong and em, then opens strong |
| `em` on `a`, `em`+`strong` on `b`, `strong` on `c`, with spaces | `*a **b*** **c**` | as written: the space after `b` carries no mark, the strong run reopens after it |
| crossing: `em` over `a b`, `strong` over `b c` | `*a **b*** **c**` | the same document — `b` carries both, which is the crossing |
| `em` on `a` and `c`, `strong` alone on `b`, with spaces | `*a* **b** *c*` | whitespace expelled |
| `em` around ` foo ` | `x  *foo*  y` | whitespace expelled |
| `em` across a hard break | `*Zeile eins\nZeile zwei*` | as written |
| typed ` *b* c` after `em` on `a` | `*a* \*b\* c` | escaped |
| a literal star glued before `em` on `b` | `a\**b*` | escaped |
| typed `2*3*4` next to `em` on `x` | `2\*3\*4 *x*` | escaped — verbatim would pair `3` |
| typed `C:\*` | `C:\\*` | escaped |

**Relation to CommonMark.** On the ordinary emphasis rows of the parse table —
the forms authors and models write — the grammar reads as CommonMark does,
checked against the installed `marked` 17.0.6 lexer, and so do the toggled
layouts `*a***b***c*`, `**a***b***c**` and `*a* *a*`. It differs deliberately in
four places: there is no block structure (`#`, `-`, `---`, `* * *` are prose,
not headings, lists or rules); `_` is not a marker (`__init__` is text where
CommonMark makes it strong); emphasis may open and close next to punctuation
without whitespace (`x*"foo"*`), which CommonMark cannot express but an editor
can produce; and a run of four or more stars is walked as closer then opener —
`*a**b*****c**` is em, both, strong here, where CommonMark reads `em` over all
three, `strong` over `b` and two literal stars. (`*a****b*****c**`, by
contrast, reads the same in both.) Exotic inputs such as `*a **b* c**`
(CommonMark: a nest of italics) or `*a**b*` read deterministically here. An
export is valid Markdown in any CommonMark reader (§8); Narrare's own import is
the authority for its archives.

### 5.7 The known limit stays

Two consecutive hard breaks still serialize as `\n\n` and read back as a
paragraph gap. Content and word count are preserved; only the visual distinction
is lost. Fixing it needs a marker for "hard break after a hard break" — a
marker-syntax decision within form 2 (form 2 named `em` and `strong` only).
**The owner decided on 2026-12-01 that the limit stays** (§16 Q2): the wave adds
no third marker, and W4's gap row 22 stays unchanged.

### 5.8 The normal form (normative) — reading a scene without markers

**Decided elsewhere, defined here.** The quality architecture's rule D1 (header,
§3) has decided that evidence and anchor resolution, deterministic metrics, the
word count and the LLM inputs of the analyses read the scene as a marker-free
**normal form**; its definition and its character spans belong to this document.
Whether the continuation and a later rewrite also read it is this document's
call (§7.4).

**Definition.** The normal form `N(body)` of a stored body is the body read
through the grammar of §5 with every markup character removed and nothing else
changed: the stars of paired runs are dropped, `\*` reads `*` and `\\` reads `\`,
and every other character — text, unmatched stars, ordinary backslashes, all
whitespace, every line break — stays byte for byte. The blank-line rule ends a
paragraph's pairing stack but is not itself normalized: `N` deletes, it never
rewrites. Therefore:

- **N1 Old bodies.** A body without `*` and `\` is its own normal form.
- **N2 Count.** `N(body)` has the word count of `body` under the one whitespace
  rule, for every body. Markup never contains whitespace, an escape pair keeps
  its second character, and a paired run always has a kept word character on its
  inner side (§5.3, §5.5), so no token is ever emptied or split and no token
  boundary moves. Checked over every string of `a`, space, `*`, `\` and newline up
  to length six, and over the demo chapters.
- **N3 Not for storing.** The normal form is a reading, never a stored form. It
  is not marker text (`\*wörtlich\*` reads `*wörtlich*`, which the grammar would
  pair), so it is never written back, never a column, never a cache.
- **N4 Linear.** One pass, no backtracking; the knowledge jobs' 20 000-character
  cut costs nothing measurable.

**Spans.** The same walk yields the maps a reader needs, so nothing walks twice.
Three coordinates: *N* — the normal form, where quotes are resolved and offsets
count; *stored* — the body as persisted and exported; *editor* — the ProseMirror
document, which holds *N* with marks and never the stored text.

- **N → stored.** For a position *p* of `N` (`0 ≤ p ≤ len(N)`), `stored(p)` is
  the offset where the stored form of `N[p]` begins — the backslash of an escape
  pair, not its second character; where a delimiter leads, it is 1 (`*Hallo*`:
  `stored(0) = 1`). The span edge and the character offset are different
  coordinates: the stored span of the whole normal form `[0, len(N))` is the
  whole body `[0, len(body))`, and the right edge of a span ending at `len(N)` is
  `len(body)`, even where the markup makes `stored(0)` or `end(len(N) − 1)`
  differ from the body's edges. A normal-form span `[*a*, *b*)` maps to the stored
  span `[stored(a), end(b − 1))`, where `end(q)` is the offset past the stored
  form of `N[q]`. Interior edges widen over markup: a delimiter run between
  `N[a − 1]` and `N[a]` moves the start to the run's first star, a run between
  `N[b − 1]` and `N[b]` moves the end past its last star. The quote `wirst` in
  `**"Du *wirst* gehorchen."**` is the stored span `*wirst*`; the whole sentence
  is the whole body.
- **stored → N, the inverse.** A stored offset outside markup is `stored(p)` for
  exactly one *p*. An offset inside markup maps to the boundary the markup
  stands for: inside a closing part, to the position before the run's first
  star; inside an opening part, to the position after its last star; inside an
  escape, to its character.
- **N → editor.** The editor's paragraphs are the blocks of §5.1 — trimmed,
  empty ones dropped; the blank-line separators and every trimmed edge are
  whitespace without a position. Let `first(k)` be the N position of the first
  character of paragraph *k*'s content and `open(k)` the paragraph's open
  position (`open(0) = 0`; `open(k + 1) = open(k) + 2 + length(k)`, a hard
  break counting one). A content character `N[p]` sits at ProseMirror position
  `open(k) + 1 + (p − first(k))`; a position in whitespace the editor trims
  has none of its own — a span start there maps to the start of the next
  paragraph's content, a span end there to the end of the previous one's; a span
  that lies wholly in that whitespace is empty at the edge (start and end on the
  same side), never inverted. A decoration computes in N coordinates over this
  map, never over a stored offset (R5).
- **Coordinates (document's call, M6).** An offset the quality architecture keeps
  with a quote counts in N, where the quote was resolved. The stored span is
  derived through the first map only where storage or export needs it and is
  never persisted as a second truth. A `SourceVersion`'s content hash is that
  concept's question; this document recommends the stored text, since the normal
  form is a function of it and two stored texts can share one normal form.

**Who computes it.** One Python reader in `app/kernel/`: knowledge's jobs and
live tests read the normal form today, writing's metrics and the anchor
resolution will read it later — two capabilities, and a capability never imports
another (rule 1; gap row 20 names the precedent). It implements §5's parser,
`N` and this section's two stored-side maps, N → stored and stored → N, and
nothing else — the N → editor map is the TypeScript module's. No serializer, no
Python word count: the SQL expressions stay (§7.1). The TypeScript module of the
editor is the second implementation of the same grammar. **One conformance
fixture file** under `app/kernel/`, read by
vitest and by pytest, pins both to the tables of §5.6, to R1's generated set and
to the demo chapters.

## 6. The editor

- **Marks on.** StarterKit keeps document, paragraph, text, hard break and
  undo/redo, and gains `bold` and `italic`. `Mod-b` and `Mod-i` come with the
  extensions and are the wave's keyboard commands; the Stitch round may name
  more.
- **One reader.** `bodyToHtml` is retired. Loading, the ghost's two faces, the
  Tab acceptance and a plain-text paste all read through the TypeScript parser of
  §5. HTML paste keeps ProseMirror's own parsing: the schema has only `em` and
  `strong`, so nothing else can arrive.
- **One writer.** `editor.getText()` as the emission is retired: it has no mark
  hook (Appendix A). `onUpdate` emits `serialize(editor.getJSON())` under §5.5.
  `getText()` stays where only text matters (the emptiness test before an
  acceptance). If the serializer cannot make a paragraph read back (§5.5 — it is
  total, so this is a defect, not a state), `onUpdate` emits nothing for that
  edit and reports the refused serialization to the status owner — the page's
  autosave, whose `status` and `onRetry` `EditorColumn` renders
  (`EditorColumn.tsx:240-245`, `:396-402`); `SceneEditor` itself receives only
  `onChange`, so it cannot set that state. The owner goes to its existing
  `failed` face with Wiederholen (`:267-280`), keeps the last body that
  serialized, the leave guard holds and Undo restores the readable text. The
  author's words are never replaced by a text that does not read back.
- **Underscore and paste rules removed.** The stock extensions ship input and
  paste rules for `_em_` and `__strong__`
  (`@tiptap/extension-italic/dist/index.js:14-18`,
  `@tiptap/extension-bold/dist/index.js:16-20`) and paste rules for the stars
  (`:10`, `:12`). The format has no underscore, and the parser owns every paste
  (below); the editor extends both marks so that only the asterisk **input**
  rules remain.
- **Typing Markdown converts (decided, §16 Q1).** TipTap's stock asterisk
  input rules stay, as installed (`italic :6`, `bold :8`; the regexes were run
  over the typed forms): they convert `*word*` and `**word**` when the opening
  stars follow a space or the paragraph's start, and nothing else. `***word***`,
  `(*x*)` and `un*glaublich*` stay literal; a nested form converts step by step
  as it is typed (`*a *` turns `a ` italic the moment the fourth character
  lands). The conversion is its own history event (`closeHistory`,
  `@tiptap/core/dist/index.js:5206`), so Undo restores the typed stars, and an
  immediate Backspace does the same through `undoInputRule` (`:3201-3215`). A
  pair typed where the stock rule does not fire stays literal, is stored escaped,
  and reads back literal — what was typed is what is seen. Typed text is the one
  input that does not go through the parser: the stock rules are TipTap's own,
  narrower than §5 (`(*x*)` pasted is `em`, typed it is literal). Decided by
  the owner (2026-12-03, §16 Q1): typing converts.
- **Paste.** A plain-text paste goes through the parser instead of the stock
  paste rules, so pasted text, imported text and model text mean the same thing.
  The installed `prosemirror-view` 1.43.0 offers `handlePaste`,
  `transformPastedText` and `clipboardTextParser` for it
  (`prosemirror-view/dist/index.d.ts:708`, `:761`, `:771`); which one is the
  builder's (§17).
- **The zen dimming** reads text positions (`SceneEditor.tsx:122-163`); marks do
  not move them. No change.

## 7. Readers, cutters and the model

After this wave a scene exists in two forms: the **stored text** with its markers
and the **normal form** of §5.8 without. Every reader of `Scene.body` on `main`
is listed in §7.2 with the form it reads; a reader missing from that table is a
finding.

### 7.1 The word count does not change — it is defined on the normal form

The quality architecture's rule D1 defines the word count over the normal form
(owner decision, D4 in §16). N2 (§5.8) says the normal form has the word count of
the stored string, for every body: markup never contains whitespace, a paired run
always has a kept word character on its inner side, so removing it never empties
or splits a token, and an escape never moves a token boundary. Therefore
**counting the stored string is counting the normal form**: the two SQL
expressions (`app/capabilities/writing/repository.py:37-51`,
`app/capabilities/planning/repository.py:31-44`) and the client
(`web/lib/words.ts:29-32`) keep counting the stored string, byte for byte as
today — no stripping in SQL, no Python count, no drift. An unmatched star —
`* * *` — still counts as three words, as it does today. Tests add marker fixtures
with the same expectation on all three sides and against the Python reader's
normal form (§11.2).

### 7.2 Who reads which form

| Reader | Reads | Change |
|---|---|---|
| Word count — the shelf's and the chapter's SQL sums and `count_words` (`writing/repository.py:37-51`, `:150`, `:421`, `:429`, `:465`; `planning/repository.py:31-44`, `:167`), `committed_body` (`:443-457`) for the day's diff, the client (`web/lib/words.ts:29-32`) | stored string — equal to the normal form's count (§7.1) | none; marker fixtures |
| Knowledge jobs **and live tests** — the per-chapter join `prose_by_chapter` (`knowledge/jobs.py:288-312`) behind the entity extraction (`:347-358`), the consistency check (`:491-492`, `chapter_groups` `:408-442`) and the prompt page's two live tests (`knowledge/prompts.py:281-310`, `:313-340`), reached from the prompt editor | **normal form** — rule D1 | **changes:** the join reads each scene through the kernel reader, so all four callers get one text; `BODY_LIMIT` measures the normal form, so a cut never lands inside a marker; each live preview shows exactly what its job sends, and the extraction preview's `chars` fact counts the normal form (`prompts.py:307`; the consistency context has no `chars`, only novel, chapters and entities, `:360-364`) |
| Continuation — the active scene's tail and entity scan (`writing/service.py:562`), the prompt's tail (`:588` → `prompts.py:195`, `:224-231`), the predecessors (`:640`, `:649` → `prompts.py:437`) | prompt tail and predecessors: stored text with markers (document's call, M4); the entity scan: **normal form** of the budgeted tail | **changes:** the entity scan reads the tail through the kernel reader, so an entity split by markers still matches; the prompt text stays stored |
| Export — the join (`interchange/engine.py:285-295`), the chapter file (`format.py:679`) | stored text | none |
| Import — the prose compare and the scene write (`engine.py:602-603`, `:607`, `:618`) | stored text | none |
| Duplicate (`writing/repository.py:519`, `SceneRepository.copy_into`) | stored text | none |
| The readers the quality architecture will add — deterministic metrics, the spaCy input, quote and anchor resolution | normal form, through the kernel reader and this section's maps (the reader's two stored-side ones, the editor's N → editor one) | none now; they are born on it |

**The live tests read the normal form too (this document's call).** The join
returns the normal form, so the prompt page's previews show exactly what their
job sends and a writer tests the prompt that will run. The alternative — a raw
join, each job normalizing at its call site — would leave four call sites to
keep in step and let a preview show a text the job never sends.

### 7.3 Cutters

The continuation's cuts slice the stored text by character offset
(`writing/service.py:562`, `prompts.py:195`, `:224-231`, `:437`). A cut can land
inside a marker; the remainder is a dangling run of one to four `*` that the
model sees as characters. For bodies this editor serialized, marker characters
count toward the continuation's budgets — up to five per boundary (a run may
close three and open two more), one per escape; an imported foreign layout stays
as it is (§8, §12) and can be longer. The cuts themselves need no code changes;
the entity scan does (§7.2): it reads the normal form of the cut tail through the
kernel reader, so a marker-split name still matches, while the prompt keeps the
stored text. The knowledge jobs cut the normal form (§7.2), so nothing dangles
there once the join reads through the kernel reader.

### 7.4 What the model sees — flagged as requested

**The continuation sees markers and its markers are accepted (document's call,
M4); the analyses see the normal form (owner decision, D4).**

- The continuation prompt receives the scene tail and the earlier scenes as
  stored, markers included. The quality architecture leaves continuation and
  rewriting to this document. The bundled instruction already says "Continue the
  chapter in the same voice" (`prompts.py:92-93`): a model that sees the author's
  italics keeps them. `CONTINUATION_TEMPLATE` is not changed, so overrides and
  the pinned prompt tests stay as they are.
- The entity extraction and the consistency check receive the chapter prose
  without markers (§7.2), as rule D1 decides.
- The model's answer is read by the same parser (§9). Any other Markdown it emits
  — `#`, `-`, `_x_`, backticks — is literal text, as everything is today.

Rejected for the continuation: stripping its markers (the model would no longer
see the author's emphasis, and the prompt's measured scaffold would move);
instructing the model about the two markers (shifts the measured scaffold,
diverges from every override).

## 8. Interchange

Export and import are unchanged: the chapter body is written and read as-is
(`format.py:258-295`, `:303-308`). What the wave defines is what an imported
chapter means:

- A pair the grammar matches is emphasis. `*…*` is italic, `**…**` bold,
  `***…***` both.
- Anything the grammar leaves unmatched is literal prose: `* * *`, `***`, `---`,
  a footnote star, `2 * 3 * 4`.
- An author who wants a literal pair writes `\*…\*`.
- One exception is not the grammar's: a chapter file's first line is not prose.
  A `---` first line with a later `---` line is frontmatter, as today; a `---`
  first line without a closer is prose (`format.py:258-268`). A `---` line
  mid-prose stays in the body; no test pins that today, the new test of §11.2
  adds one.

An archive exported after the wave is valid Markdown. Its asterisk emphasis
reads as emphasis in any CommonMark reader except in the two layouts §5.6 names.
Everything else in the prose is exported as-is, as today: `_`, `[`, `]` and
backticks are not escaped and read as Markdown there (`__init__` as bold); `~x~`
is strikethrough in GFM, not in CommonMark, and the wave neither introduces nor
changes either reading. Narrare's own import is the authority for its archives.
A new test pins a byte-identical round trip of a chapter carrying all forms.

## 9. Ghost text and proposals

A continuation may contain markers. Both ghost faces render through the parser as
React elements — text stays escaped, never an HTML string — so the pending
preview shows what Tab will insert. Mid-stream, an opener whose closer has not
arrived is literal until it closes. The acceptance inserts the parsed content and
rides autosave as today (`SceneEditor.tsx:648-671`). There is no other proposal
type on `main`; "Writing AI" is a later wave (`ROADMAP.md:141-142`), and the
parser is the seam it will reuse.

## 10. Surface — the Stitch round is Task 1

**Finding.** `screen-architecture.md:77` names a floating toolbar with formatting,
a scene separator and AI actions for the writing workspace. That is the
exploration's text, not a screen: none of the thirteen archived writing screens
contains a formatting control, no archived screen of any area draws a
text-formatting toolbar (every `screens/**/*.html` was searched), and the
harmonized authority for the workspace (`workspace-scene-centric`, light and
dark; `zen-focus-2`; `workspace-states`) draws none. The W4 design listed no
toolbar (`2026-11-16-frontend-rebuild-w4-design.md` §6.3) and the editor's own
docblock says the draft draws paragraphs only.

**Consequence.** No harmonized draft exists. Per ROADMAP "No undrafted code" and
"Drafts before code" (`ROADMAP.md:45-46`, `:171-172`) the round is the wave's
first task, not a follow-up. This document designs no surface.

**Inputs to the round:** `workspace-scene-centric` (+ dark) as the authority,
`zen-focus-2` (+ dark), `workspace-states`, `DESIGN.md`, `dark-tokens.md`, and
this section.

**The round produces:** the formatting control in light and dark; its states
(inactive, pressed for each mark, both pressed, selection across a hard break,
read-only and zen faces); the prose faces of `em` and `strong` in a paragraph, in
dialogue, as a whole italic paragraph and nested; the ghost preview carrying
`em` and `strong` (the ghost is italic by design — an `em` inside it needs a
face or a decision); and a gap ledger for what the control's neighbourhood shows
but the wave does not build.

**The round and the checkpoint (2026-12-03).** The round ran on 2026-12-03 —
21 Stitch calls (18 in phase 1, 3 in the correction round) — and produced the
eight authoritative screens archived under `docs/design/stitch/screens/writing/`:
`a-floating-light`/`a-floating-dark` (the control over a selection),
`states-light`/`states-dark`, `faces-light`/`faces-dark` and
`ghost-light`/`ghost-dark`. Placement variants B (a fixed row under the ribbon)
and C (the toggles in the ribbon) were generated, audited and rejected —
considered, not chosen; the wave's gap ledger records them and the rounds'
scatter. Decided at the owner's checkpoint, which gates the port:

- **D1** — placement A: the floating bar above the selection.
- **D2** — the shortcuts ride the toggles as keycaps.
- **D3** — pressed in the dark theme: the massive amber button.
- **D4** — the ghost preview's faces as drafted: `em` upright in the italic
  ghost, `strong` a heavier italic; after Tab the normal faces; a literal
  asterisk while streaming.
- **D5** — 600 stays the bold cut.
- **D6** — the read-only note verbatim: „Nur lesen — diese Szene ist gesperrt“.

The wave's gap ledger:
[`../../design/stitch/gaps/2026-12-03-formatting-wave.md`](../../design/stitch/gaps/2026-12-03-formatting-wave.md).

**Requirements on the draft — not a design:**

- *Placement* was the round's, behind the owner's checkpoint: the checkpoint
  before the port was decided yes (§16 Q3), and it decided the placement
  (D1): the selection-floating bar, the architecture's suggestion. A toolbar
  row (variant B) and the ribbon (variant C) were generated and rejected; a
  combination was considered and not generated.
- *Keyboard:* the toggles are reachable and operable by keyboard alone; `Mod-b`
  and `Mod-i` work everywhere the prose does; the ghost's Tab-accepts contract
  and the leave guard's Esc stay intact (`SceneEditor.tsx:684-705`). The
  keycaps are decided (D2): they ride the toggles.
- *Accessibility:* the toolbar is a React Aria Components `Toolbar`
  (`2026-10-22-frontend-design.md:148-156`); each toggle has a name and a pressed
  state; names are spoken in the manuscript's or the interface's language per the
  catalogs; AA contrast in both themes, as the existing axe legs enforce.
- *Faces:* `em` is EB Garamond italic 400 and `strong` is the heaviest upright
  cut shipped (600) — both already self-hosted, with a 600 italic cut for both
  marks on one span (`web/globals.css:558-603`); the draft shows them at those
  cuts and decides whether 600 reads as bold enough. Decided (D4, D5): the
  ghost faces as drafted; 600 stays.
- *Zen:* shows no control unless the round drafts one; the shortcuts work
  there. Decided: no control; the shortcuts only.
- *Copy:* the round may draw German labels; the three catalogs carry the names
  (§11.3).

## 11. Tests and proof

### 11.1 Existing tests that change

- `app/capabilities/writing/web/SceneEditor.test.tsx:71-86` — the `bodyToHtml`
  block is replaced by the parser's tests; the ghost preview tests (`:440-460`)
  gain marker cases; the emission assertions (`:139`, `:160`, `:428`) stay for
  plain prose and gain marked bodies. `editor.getText()` at `:935` stays.
- `app/kernel/tests/test_fake_provider.py` — one new deterministic contract
  (§11.2).
- `app/capabilities/knowledge/tests/test_extraction.py` and `test_consistency.py`
  — the prompt body and the `BODY_LIMIT` judgement are asserted on a chapter
  whose scenes carry markers (§7.2): no `*` reaches the model, the limit measures
  the normal form.
- `app/capabilities/knowledge/tests/test_prompts_knowledge.py` — the two live
  tests' assembled contexts on the same marked chapter: both previews carry the
  normal form, and only the extraction context's `chars` fact counts it (the
  consistency context's facts are novel, chapters and entities,
  `prompts.py:307`, `:360-364`).
- Nothing else is expected to change: `EditorColumn.test.tsx:340` (the word chip),
  `useAutosave.test.tsx:95` (the wire body), `workspace.test.tsx:1098` (the zen
  sentence splitter — marks do not move its positions) and the Python body and
  word-count assertions (`test_scenes.py:762`, `test_activity.py:435`,
  `test_chapter_management.py:312`, `test_novel_management.py:77`,
  `test_novel_duplicate.py:196`, `test_scene_contract.py:122`) are the regression
  proof of R3 and R4. A change in one of them is a finding, not an edit.

### 11.2 New tests

- **Grammar conformance** (vitest): both tables of §5.6, R1 over a generated set
  of documents (every combination of the two marks over one to four runs, with
  and without spaces, with a hard break), R2a over a generated set of stored
  paragraphs (the Appendix A alphabet of `a`, space, `*`, `\` and newline),
  R2b for the thirteen demo chapters read from the repo — the only real-world
  fixture there is — and for the named rewrites (`*a *a**` → `*a a*`,
  `*a****b*****c**` → `*a**b*****c**`, `\*` → `*`), and R5's editor map on the
  installed schema with a marked body (`*Hallo* Welt`), an escape (`a\*b`), a
  hard break inside a mark (`*Zeile eins\nZeile zwei*`) and a body with trimmed
  edges and two paragraphs.
- **The same fixture in Python** (pytest): the kernel reader's normal form,
  marks and the N → stored map over every row of §5.6 and the demo chapters, and
  N1, N2 and the map rules of §5.8. The fixture carries whitespace rows over
  tab, newline, U+00A0, U+2007, U+202F and U+3000, so both implementations and
  the SQL class are pinned to one class (§5.3).
- **Word parity:** the same marker fixtures counted in both SQL expressions
  (`writing` and `planning`), in `countWords` and in the normal form — all four
  equal, and equal to today's figure for the stored string.
- **Continuation entity scan:** a stored tail with `**Captain** Mira` names the
  entity `Captain Mira` through the normal form, while the prompt's tail keeps
  the markers — `app/capabilities/writing/tests/test_continuation.py`.
- **Interchange:** import → export byte identity for a chapter with `*…*`,
  `**…**`, `***…***`, `\*…\*`, `* * *` and a `---` line mid-prose.
- **Fake provider:** a second exact-instruction contract beside the single one
  that exists, `_demo_continuation` (`app/kernel/llm/fake.py:461-467`), whose
  answer carries markers, so an E2E can stream a marked continuation through the
  real wire. The fake stays a catalog entry, never a test branch.
- **User guide** (`docs/user/guide.md:112`, `:192-199`): a paragraph on emphasis
  and literal asterisks, and the two shortcuts in the table.

### 11.3 The E2E leg — Lane A owes a new one

`app/capabilities/writing/e2e/test_formatting_e2e.py` (name is the builder's),
real UI, real backend, real database, the fake provider:

1. **Import → render → reload → export.** An archive whose chapter carries every
   form of §8: the scene shows `<em>`, `<strong>` and the literal asterisks; the
   word chip equals the server's `word_count`; a reload shows the same; the
   exported chapter is byte-identical.
2. **Toggle by keyboard → autosave → reload.** Type, select, `Control+I`, then
   bold on the same span: the stored body reads `*…*` and `***…***`; a reload
   shows them; the word count did not move.
3. **A ghost with markers.** With the new fake contract: the pending preview
   shows the marks, Tab accepts, the saved body carries them, a reload shows them.
4. **Literal stays literal.** A typed `* * *` is three asterisks after reload.
5. **The control** (lands with Task 3): toggles by pointer and by keyboard, the
   pressed state follows the caret, axe in light and dark with the control
   visible, the names in the catalog language.

Catalogs: `app/capabilities/writing/web/i18n/{de,en,fr}.json` gain a name for
each toggle and, if the draft has one, for the toolbar group — the exact keys
follow the draft; sorted, same keys in all three, a missing key is a build error
(rule 5).

**The knowledge leg covers its own change.** Commit 2 changes knowledge's join
(§7.2), so knowledge's existing leg, `app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py`,
gains one case with a marked scene; a green run of the old cases alone would
prove nothing about markers. The fake's extraction is marker-insensitive by
design (`CAPITALIZED` finds `Mira` in `*Mira*` too, `app/kernel/llm/fake.py:60`),
so the case needs two observations: (a) extraction run from the dock on
`*Mira* ist 34. **Kavic** wartet.` is green and still proposes Mira and Kavic —
the job survives a marked scene; (b) the prompt editor's live test for
`knowledge.extract-entities` shows its `chars` fact as the normal form's length
(26), not the stored length (32) — the join stripped the markers on the path the
job shares. The live-test half may live in the prompts leg
(`app/capabilities/prompts/e2e/test_prompts_e2e.py`, which already drives the
live test); then both legs are the gate. The integration tests of §11.1 stay the
fine-grained proof.

## 12. Rollout

No migration. Every stored body is valid marker text: a body without `*` and `\`
is unchanged in meaning and count and is its own normal form (§5.8 N1), and the
demo corpus reads as its authors wrote it and serializes byte-identically (§3,
§5.5). Two named exceptions, neither migrated:

- A body that contains `\*` or `\\` — the demo corpus has no backslash — reads as
  an escaped star or backslash after the wave, so that backslash no longer shows.
  Rare in prose; such a body is corrected by its author if they notice it.
- A stored paragraph whose stars and backslashes are not laid out as this
  serializer lays them out is rewritten in bytes on the first save that edits
  its scene (R2b): a redundant escape is dropped, an implicit one is made
  explicit (`\\*` → `\\\*`), `*a *a**` becomes `*a a*`, `*a****b*****c**`
  becomes `*a**b*****c**`. Same text, same marks; what the author sees does not
  change. The serializer does not preserve such layouts on purpose: it would
  have to remember each paragraph's original characters across edits, which the
  document model does not carry, for layouts no author writes and no model
  emits. Bodies without `*` and `\` in the editor's whitespace shape, the demo
  corpus and everything the editor writes are byte-identical; an untrimmed body
  loses its edge whitespace at its first saving edit, as it already does today.

A body written after the wave and read by an older build shows its asterisks
literally — a safe rollback: the older build keeps every character as it is, so
nothing is lost; only the emphasis is not shown. The demo files are not
touched. The user guide gains its paragraph with the control.

## 13. Out of scope

Headings, lists, links, code, underline, strikethrough; `_` as a marker; a scene
separator as a construct (`* * *` stays prose; the toolbar's separator and AI
actions are the round's gap rows); a marker for consecutive hard breaks (§5.7);
the clipboard's plain-text flavour (TipTap's clipboard serializer has the same
text-only `getTextBetween` underneath — a copy-out stays marker-free); formatting
in knowledge documents; any change to the continuation prompt; a stored normal
form or a hash over it (§5.8 N3); the metrics, the spaCy input and the anchor
resolution themselves — they read the normal form when their own wave builds them.

## 14. Seams and commits

A task is a seam: the surface, the code it retires and the leg that proves it are
one commit. Two PRs, each honestly usable alone, sequential to `main`; the PR
titles are plain sentences, not conventional.

| # | Commit | Content | Proof |
|---|---|---|---|
| 1 | `chore(design)` — PR 1 | The Stitch round: new drafts and their archive rows, the wave's gap ledger, W4's gap row 22 unchanged (Q2: the limit stays), the wave's follow-up index issue. Design only. | Archive sanity, README parity; the owner's checkpoint in Stitch (Q3) |
| 2 | `feat(writing)` — the scene text format | The TypeScript parser/serializer module; the kernel's Python reader (normal form and the two stored-side maps, §5.8) and the one shared conformance fixture; the knowledge join on that reader (§7.2) behind the two jobs and the two live tests; the continuation's entity scan on that reader (§7.2); the editor reads and writes marks (§6); the ghost's two faces and the acceptance; paste through the parser; `Scene.body`'s comment pointer; the ADR and its INDEX row; the unused `@tiptap/markdown` dependency dropped; word parity, reader, interchange, fake-provider, continuation, knowledge and live-test tests; E2E legs 1–4; the knowledge leg's marked-scene case (§11.3) | vitest, pytest, `just check`, the new E2E file, `just verify writing`, the knowledge leg with its new case green, and — where the live-test half of §11.3 sits in the prompts leg — that leg too, so both legs are the gate |
| 3 | `feat(writing)` — the formatting control | The port of the harmonized draft: the RAC toolbar and its toggles, the pressed state, the prose and ghost faces in CSS, the three catalogs, E2E leg 5 | vitest, the E2E file, axe both themes |
| 4 | `docs` — the user guide | Emphasis, literal asterisks, the two shortcuts | Static checks for prose |

Commit 2 changes `app/kernel` (the reader, the fixture, the fake, a comment),
`app/capabilities/knowledge/` (one join) and `app/capabilities/writing/service.py`
(the entity scan), so the branch runs `CI=true just verify all` once before the
whole-branch review. Commits 2 and 3 share `SceneEditor.tsx`
but not a seam: 2 is "the body carries marks", 3 is "the author has a control";
2 is reachable without 3 through import and the keyboard. The ADR takes the next
free number — 106 today: the quality architecture concept landed first and took
105 (ADR-105), so the formatting ADR takes the next free number at its landing.

## 15. Verification

- Per task: `just check`, `just test-file` on the touched Python tests,
  `pnpm vitest` for the web, `just test-e2e-file` on the new leg.
- Before the whole-branch review: `CI=true just verify all` once. One E2E stack at
  a time.
- The demo chapters, the editor tests of §11.1 and the word-count assertions are
  the proof that nothing stored changed in meaning — the layouts §12 names are
  re-laid out, never re-meant.
- UI tasks run through the UI Agent and the Reviewer as subagents, models named
  per dispatch from the local assignment (`AGENTS.md:95-100`).

## 16. Decisions

Three marks: **owner** — decided by the owner; **document** — this document's
call, the owner checks it while reading; **open** — only the owner decides, the
document's proposal stands in brackets.

**Owner (2026-11-30):**

- **D1** (owner) — A scene carries at least italic and bold.
- **D2** (owner) — Storage form 2: emphasis as characters in the stored text; `em`
  and `strong` only.
- **D3** (owner) — A design doc first; a plan only on request.
- **D4** (owner, through the quality architecture concept's rule D1, which the
  owner approves with that concept) — Evidence and anchor resolution, deterministic
  metrics, the word count and the LLM inputs of the analyses read a marker-free
  normal form; its definition and spans are this document's to make. Continuation
  and rewriting are this document's to decide.

**This document's calls:**

- **M1** (document) — Asterisk markers `*`, `**`, `***` with the grammar of §5, a
  run of any length walked as closer then opener; escapes `\*` and `\\`; `_` is
  never a marker.
- **M2** (document) — Our own parser and serializer, not `@tiptap/markdown`; the
  dependency goes. The grammar stays `em` and `strong` only, and the known limit
  of two consecutive hard breaks stays with it, as the owner confirmed (§5.7,
  §16 Q2).
- **M3** (document) — Word counts keep counting the stored string, which is the
  normal form's count (§7.1); no stripping anywhere.
- **M4** (document) — The continuation sees markers and its markers are accepted;
  no prompt change. The analyses read the normal form (D4), and so do the
  prompt page's two live tests, through the same join (§7.2).
- **M5** (document) — The underscore input rules and every stock paste rule go; a
  plain-text paste goes through the parser. Typing converts (Q1, decided
  2026-12-03).
- **M6** (document) — The normal form deletes and never rewrites (§5.8); quote
  offsets count in its coordinates; the editor maps them to its own positions
  directly; the stored span is derived, never stored.
- **M7** (document) — The serializer changes as little as reads back, escapes
  verbatim-first, is a fixed point and does not preserve a foreign layout (§5.5,
  §12).
- **M8** (document) — Two PRs, four commits (§14); an ADR records the format.
- **M9** (document) — The user guide gains a paragraph in this wave.

**Decided by the owner on 2026-12-01:**

- **Q2** (owner) — The known limit of two consecutive hard breaks stays; the wave
  adds no third marker (§5.7), and W4's gap row 22 stays unchanged.

**Decided by the owner on 2026-12-03:**

- **Q1** (owner) — Typing converts: `*wort*` becomes italic as it is typed, the
  stock rules of §6 with their limits.
- **Q3** (owner) — A checkpoint before the port, as in W4; the checkpoint of
  2026-12-03 decided the placement (§10).
- **Q4** (owner) — No preservation: a foreign star layout is re-laid-out at the
  first saving edit (§12).

## 17. Left to the builder and the plan

- Module and file names — the TypeScript module, the kernel reader, the one
  fixture file and where under `app/kernel/` it lives; the parser's and
  serializer's exact code, as long as §5.5's invariants hold over §5.6 and the
  generated set.
- How a plain-text paste is intercepted (`handlePaste`, `transformPastedText` or
  `clipboardTextParser`).
- The fake's new exact instruction and answer.
- The port's components, classes and keys, from the draft.
- The ADR's wording and number (§14); the gap ledger's rows.
- Exact E2E steps and selectors.

---

## Appendix A — Evidence from the installed packages (3.35.0)

Paths are relative to the package under `node_modules/.pnpm/`.

- `@tiptap/core/dist/index.js:1822-1845` — `getTextBetween` emits node text, the
  block separator and a serializer per **node type**; marks have no hook.
  `:7066-7075` — `editor.getText(options)` takes `blockSeparator` and
  `textSerializers` only. Probe (re-run 2026-12-01 on an `Editor` under jsdom): a
  document with `em` and `strong` yields `"Tom & Jerry, snake_case, quietly
  \"Stop.\""`; two hard breaks yield `a\n\nb`.
- `@tiptap/extension-hard-break/dist/index.js:26-28` — `renderText` is `"\n"`.
- `@tiptap/markdown/src/MarkdownManager.ts:1199`, `:1211-1213` — every text node
  is HTML-encoded (`&`, `<`, `>`; `@tiptap/core/dist/index.js:4264-4266`) and
  backslash-escaped for `` \ ` * _ [ ] ~ ``. `:29` of the hard-break extension —
  a hard break serializes as two spaces and `\n`. Probe: the same document yields
  `"Tom &amp; Jerry, snake\\_case, *quietly* **\"Stop.\"**"`; a round trip of
  `Tom & Jerry, snake_case` does not return its own bytes.
- `@tiptap/markdown` parses with `marked`'s **block** lexer
  (`MarkdownManager.ts:382-408`). Probe: `# Kapitel` → `heading`, `- Punkt` →
  `list`, `* * *`, `***`, `---` → `hr`. With `horizontalRule` disabled the token
  has no handler and the line is dropped (`:936-981`). Probe: `Erster Satz.`,
  a `* * *` line, `Zweiter Satz.` parse to two paragraphs — the separator is
  gone. That alone disqualifies the package as the reader of stored prose.
- `@tiptap/extension-italic/dist/index.js:6-18`, `:79-96` and
  `@tiptap/extension-bold/dist/index.js:8-20`, `:83-100` — asterisk **and
  underscore** input and paste rules; `Mod-i` (`:73-78`) and `Mod-b` (`:77-82`).
  The asterisk opener must follow a space or the start (`(?:^|\s)`).
- `@tiptap/core/dist/index.js:7340-7365` — `markInputRule`; `undoable` defaults
  to `true` (`:5132`); `undoInputRule` restores the typed text (`:3201-3215`).
  `applyRule` (`:5171-5207`) dispatches the typed text first and the conversion
  as its own history event (`closeHistory`, `:5206`).
- The stock asterisk input rules, run over the typed forms as installed
  (`extension-italic/dist/index.js:6`, `extension-bold/dist/index.js:8`): `*word*`
  and `**word**` convert after a space or at the paragraph's start; `***word***`,
  `(*x*)` and `un*glaublich*` never convert; `*a *` converts `a ` italic at the
  fourth character.
- `prosemirror-view@1.43.0/dist/index.d.ts:708` (`handlePaste`), `:761`
  (`transformPastedText`), `:771` (`clipboardTextParser`) — the three doors a
  plain-text paste can take through the parser.
- Positions, probed on the installed StarterKit schema with documents built by
  the parser (re-run for the review): the editor holds the normal form with
  marks. `*Hallo* Welt` — `W` is `N[6]` and sits at position 7 (its stored
  offset is 8); `a\*b` — `b` is `N[2]`, position 3; `  *Hallo* Welt  \n\n
  *Zweiter* Satz` — the second paragraph opens at 12 and its `Z` (`N[18]`) sits
  at 13; `*Zeile eins\nZeile zwei*` — the hard break is position 11, one per
  character. For every content character `N[p]`: position = open(k) + 1 +
  (p − first(k)) (R5). A marker-free body alone suggests the stored-offset rule
  the first draft stated; marked bodies refute it.
- `marked` 17.0.6 on the toggled layouts: `*a***b***c*`, `**a***b***c**`,
  `*a* *a*` and `*a****b*****c**` read as the grammar does; `*a**b*****c**` reads
  `em` over all three, `strong` over `b` and two literal stars; `*a ***b*** **c**`
  reads a literal `*a `.
- A reference implementation of §5 (a probe, not the product): R1 over 115,400
  generated documents — none without a text once a run of any length closes from
  its start; with the earlier "four or more is text" rule 11,480 of them had
  none, among them em–both–strong without spaces. R2a/R2b over 175,782 generated
  stored paragraphs of `a`, space, `*`, `\` and newline up to length eight:
  meaning changed in none, no paragraph gained a backslash that had none, no
  drift on a second pass; 78,056 rewritten in bytes — 57,261 dropped an escape,
  20,779 made one explicit, 16 re-laid a foreign layout (`*a *a**`). The 916
  demo blocks byte-identical. The count lemma N2 up to length six — no mismatch.
- `@tiptap/starter-kit/dist/index.d.ts:27`, `:82` — `bold` and `italic` take
  `Partial<Options> | false`.
- `@tiptap/react/package.json:41`, `:74-75` — a `./menus` export with bubble and
  floating menu extensions, if the round chooses a floating toolbar.

## Appendix B — Governance budget

This design proposes no new rule, registry, check script, hook, required field or
mandatory document. The conformance tables are tests, the E2E leg is what Lane A
already owes, the ADR is the existing convention for an expensive-to-reverse
choice (the index holds six, the budget is fifteen; the number is §14's note),
the kernel reader is shared domain in the one place the rules allow it, and the
catalogs are the existing mechanism. Nothing needs `NEEDS-APPROVAL`.

---

*Drafted 2026-11-30 (plan session); completed and verified 2026-12-01 against
`main` `9e8ff6001`, and revised the same day after the independent review (R2
split into meaning and bytes, R5 corrected for marked bodies, the live tests
added as readers, the knowledge leg extended). Corrected 2026-12-02 after the PR
review: §7.2 (the continuation's entity scan reads the normal form) and §7.3
(marker costs). Approved by the owner on 2026-12-02; the plan
(superpowers:writing-plans) is written only on request (D3).*
