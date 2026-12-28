# Phase 2.5 Interchange — Foreign Formats In and Out — Design

Date: 2026-12-12. Status: planning record for contract 2.5; implementation
waits for the owner's release per contract, decisions D1-D11 below first. Refreshed 2026-12-14 against main 249977625 (kernel/caller module split absorbed into citations; D1-D11 unchanged, owner-settled 2026-12-12).
Lane A (AGENTS.md: a new endpoint shape and a new reachable surface).

Contract 2.5 (ROADMAP.md:126): "DOCX, Scrivener and ePub in; PDF, ePub and
DOCX out, downloaded from the browser." Unlocks: import studio, export and
typesetting (ROADMAP.md:126). Phase 2 exit (ROADMAP.md:133-134): every family
below can be built as a variant of a contract, not as a new subsystem.
ROADMAP.md:117-118 asks each contract to be one small wave with its own E2E;
decision D11 names this contract's size honestly instead of hiding it.

## Intent and why

Writers arrive with manuscripts in other tools and leave with files for
agents, editors and readers. Today Narrare moves a project only as its own
ZIP archive (docs/features/INDEX.md:159-160): archive export is live from
the shelf quick menu, archive import is backend-only behind a disabled shelf
door. DOCX, Scrivener and ePub in, PDF/ePub/DOCX out, are designed but
unbuilt (INDEX.md:161-162); the typesetting studio that would dress them is
Phase 3 (:163), and the corpus pass that extracts canon from an import is
(:164). Contract 2.5 establishes the interchange contract under those later
waves: foreign files become chapters and scenes through the existing engine,
and books leave as finished files downloaded from the browser.

## Goals

- Import DOCX, Scrivener (.scriv) and ePub as a new novel through the
  existing engine, producing chapters, scenes and metadata (title derivation
  per D9) — no knowledge entities, no relations.
- Export an owned novel as DOCX, ePub and PDF, downloaded from the browser
  like today's ZIP (writing/interchange_routes.py:25-74 precedent).
- One conversion hub: every foreign format maps to and from the canonical
  scene-prose/2 Markdown subset (ADR-106; scene bodies are CommonMark text,
  app/kernel/contracts/novel.py:135-140), so fidelity claims are testable
  per format.
- Round-trip truth as precisely scoped in D7: parsed structure and subset
  prose, with named exceptions, never byte identity and never silent loss.
- The engine's ImportReport (app/kernel/interchange/report.py:59-82) gains a
  warnings channel, so every import states what it dropped (D2).

## Non-goals

- No knowledge extraction from imports (corpus pass IO-002, INDEX.md:164,
  Phase 3), no typesetting studio UI (trim size, fonts, front matter,
  preview; INDEX.md:163, Phase 3), no cover/book-design assets in exports.
- No preservation of foreign layout beyond the prose subset: page layout,
  fonts, images, tables, footnotes, comments and tracked changes are not
  imported in this contract (see decision D2).
- No new capability folder and no second data store: converters join the
  kernel interchange package. Justification beyond the D9 precedent: the
  Phase 3 consumers (import studio, typesetting studio, corpus pass) are
  second callers in waiting, which is the kernel test (v2 spec section 3).
- No merge-into-existing-novel UI in this contract (engine merge exists;
  the surface is part of the Phase 3 import studio). The API keeps the
  engine's novel_id door; the shelf door creates new novels (D6).

## Anti-goals

- No round-trip fidelity promise for foreign files: a DOCX that went
  Word -> Narrare -> Word is a clean manuscript, not the same document.
- No converter written for a format variant nobody's fixture exercises:
  each format ships with a generated fixture and edge-case fixtures first.

## Constraints

The nine standing rules (docs/_shared/CONSTRAINTS.md) applied here:

1. One capability is one folder; shared domain lives in the kernel.
   Converters live in app/kernel/interchange/ beside the split kernel modules
   (engine/report/repositories/merging/parsing/serializing/prose/archive; format.py is a facade); the writing capability stays the HTTP and UI caller, as today
   (writing/interchange.py:23-31 behind the service.py:24 facade; setup/service.py:38-39 reuses the kernel).
2. Done only with a green E2E through real UI, backend and database, one
   leg per seam (AGENTS.md: a task is a seam). Import needs that reachable
   surface — the shelf door exists but is disabled today
   (writing/web/ShelfPage.tsx:277-285) — so the contract enables it (D6),
   and Scrivener's delivery shape (D8) must be one a browser file pick can
   actually produce, or the leg cannot exist.
3. No side effect in the request path beyond its own transaction. Rendering
   reads rows; the export trace (last_exported_at) commits only on success,
   exactly as writing/interchange.py:43-114 does for ZIP. A job, if ever,
   enqueues inside the request transaction (kernel/jobs/models.py:103).
4. Every user-owned row carries user_id through the scoped repository base;
   imports create rows only via the engine (repositories.py:20-173 Entities/Novels/Chapters/Scenes/Edges), exports read scoped (engine.py:112-170).
5. English in code and this doc; every new user-visible string in **all**
   catalogs the app carries — de/en/fr (i18n/registry/locales.json) — for
   the writing capability and, where the text belongs to the shell, the
   shared catalogs. A missing key fails generation. Converter failures also
   obey this rule: each new failure class gets a stable error code plus a
   catalog sentence (the archive_invalid precedent maps to the generic
   errors.refused today, web/lib/api/errors.ts:93; the new classes must not
   hide behind it).
6. Newly accepted statements need evidence or an explicit user origin:
   fidelity claims per format rest on the fixture corpus, not on library
   brochures.
7-9. Rules 7-9 govern analyses (prompt/schema versions, gold sets, quality
   measurement). No model or method is introduced here; they bind only if a
   later corpus pass (IO-002) classifies imported text — out of scope.
   Recorded so the mapping is explicit, not skipped.

Governance (CONSTRAINTS.md, capability shape): no new store, no new registry,
no new mandatory document. New dependencies: python-docx and ebooklib are
wheel-installable but pull lxml (and ebooklib further small helpers);
WeasyPrint pulls cffi/Pillow/fonttools/pydyf-class helpers and needs native
rendering libraries **and fonts** in the container image. The image proof
is a plan gate, not an assumption (see Risks).

## IST: what exists (verified 2026-12-12)

| Piece | Where | State |
|---|---|---|
| Archive format (files + frontmatter) | interchange/archive.py:15 (ArchiveError), :75 (NovelArchive), parsing.py:201 (parse_archive), serializing.py:69 (serialize_archive); format.py is now a 70-line facade | Live |
| Archive tree / ZIP bytes | interchange/tree.py:46 (ArchiveTree), :27 (MAX_UNCOMPRESSED_BYTES = 100_000_000), :97 (open_zip), :162 (zip_bytes, byte-deterministic) | Live |
| Engine export (novel -> files) | interchange/engine.py:112-170 (export_novel returns slug + file dict at :170; no NovelArchive is handed out) | Live |
| Engine import + merge + ImportReport | report.py:59-82 (ImportReport: conflicts :80, metadata_conflicts :81, normalizations :82 — **no warnings channel yet**), engine.py:173-234 (import_archive), :190-191 (new novel refuses an empty title) | Live (backend) |
| Scene section split/join (## headings) | prose.py:23 (split_scene_sections; empty body -> one empty untitled section, :46), prose.py:64 (join_scene_sequence) | Live |
| Canonical prose subset | contracts/novel.py:135-140: scene-prose/2 CommonMark text — paragraphs, breaks, emphasis, strong, thematic breaks, lists (ADR-106; pipeline app/kernel/content/) | Live |
| Export endpoint (path or ZIP download) | writing/interchange_routes.py:25-74; schemas.py:426-430 (ExportRequest.mode: Literal["path","zip"]); writing/interchange.py:43-114 | Live |
| Import endpoint (upload or server path) | interchange_routes.py:77-127 (20 MB cap precheck :123-124; Starlette buffering note :120-122); interchange.py:33 (MAX_ARCHIVE_BYTES = 20_000_000), :116-178 (import_novel) | Backend |
| Export UI (shelf quick menu) | writing/web/ShelfQuickMenu.tsx:53,176; writing/web/writingQuery.ts:207-229 (useExportNovel; web/lib/query.ts is now a facade) | Live |
| Import doors (disabled) | writing/web/ShelfPage.tsx:277-285 (pinned disabled by ShelfPage.test.tsx:532-549); setup/web/WelcomePage.tsx:51 (formats named), :213,245-256 (card disabled, SETUP-003); writing/web/EditorColumn.tsx:210-218 (ribbon export disabled, INTERIM #876) | Stubs awaiting this contract |
| Jobs substrate | kernel/jobs/models.py:55 (Job), :103 (enqueue in request transaction); kernel/jobs/router.py:23 (prefix), :57-62 (GET /{job_id}) | Live; no interchange caller today |
| DB migrations | head bed4cdecd2b1 (merge of 85e7c943bc2e scene_passages + 9f2c7a1b4e60 scene_plans.scene_id; FKs onto scenes.id (scene_passages also references chunks/users; scene_plans gains scene_id) — no novels/chapters/scenes column change) | Live |
| Foreign formats | INDEX.md:161-162 "designed"; no converter code and no docx/epub/pdf dependency in pyproject.toml; no manuscript fixture files in tree | Designed |
| WP3 interchange design | specs/2026-10-28-wp3-markdown-demo-export-design.md:20-23 ("a data format, not a final novel format: no PDF, EPUB, DOCX"); :202-208 (D9 homes: engine in kernel, HTTP in writing, UI at shelf) | The archive's founding record; this contract builds the final-format side it deferred |
| Drafts | Stitch screens/io/manuscript-lore-import.html, production/export-typesetting.html (INDEX "designed" = draft exists); ROADMAP.md:218 design debt ("states for the import studio") gates wave 3.6 | Drafts exist, states verdict open |
| User documentation | docs/user/import-export.md:3-8 ("there is no import button in this build"), :143-151 | Today's truth; rewritten at implementation |
| v1 precedent (archive only) | docs/archive/v1/features/io/IO-001-export.md:48,80-90 — pandoc+Typst shipped PDF/ePub/MD/DOCX (ADR-081, not in current decisions index); old code deleted (AGENTS.md:6-9) | Historical evidence for approach A, not current code |
| Tests | kernel/tests/test_interchange_engine.py (1137 lines), test_interchange_format.py (838), writing/tests/test_interchange_api.py (637) | Live |

The v2 architecture spec (2026-10-21) names the kernel and jobs boundaries
(spec sections 3 and 9; kernel/jobs resolved :550) but has no interchange
chapter; section 11 (:462) even lists importing/exporting on the deletion
list until the kernel exists — which it now does. This contract is written
against CONSTRAINTS.md and the code.

## Approaches considered

### A. One external converter binary (pandoc) for every format

Pandoc reads and writes DOCX and ePub and, with a PDF engine, PDF; Scrivener
would still need the custom .scrivx reader. v1 shipped exactly this shape
(pandoc + Typst, docs/archive/v1/features/io/IO-001-export.md:48,80-90), so
the approach carries operating evidence — and a deleted codebase whose
lessons (reference.docx styling) a fixture corpus would have to re-earn.
Trade-offs: strongest foreign fidelity in principle, but a new binary in
the container, subprocess management (timeouts, temp dirs, error mapping),
and the PDF leg still needs a typesetting engine. Decisive against A under
this contract's own D2: pandoc's fidelity advantage (styles, tables,
images surviving) is exactly what the prose-subset hub drops on import, so
the advantage buys nothing the contract promises — while the subprocess
cost stays.

### B. Per-format Python libraries around the prose-subset hub (recommended)

- DOCX in/out: python-docx (read/write Word 2007+; paragraphs, runs with
  bold/italic, Heading styles — Context7 /python-openxml/python-docx).
- ePub in/out: ebooklib (EPUB2/EPUB3 read/write, spine/toc/items, metadata —
  Context7 /aerkalov/ebooklib).
- PDF out: WeasyPrint (Markdown-subset HTML + CSS paged media -> PDF, @page
  rules; in-memory strings — Context7 /kozea/weasyprint). The Markdown ->
  HTML step uses markdown-it-py (already a dependency) or the content
  pipeline's renderer, whichever the build proves against the corpus.
- Scrivener in: a small custom reader — .scriv is a **folder package** (sent
  around as a folder or a ZIP of it) whose binder outline lives in .scrivx
  XML (titles, order, folder/document kind) and whose documents live as RTF/
  RTFD or text files. No maintained, packaged Python library for it was
  found in this planning research (loose scripts exist but do not cover the
  binder); the reader maps binder folders -> chapters, documents -> scenes,
  and parses the RTF subset that carries paragraphs and emphasis.

Each converter maps foreign <-> the hub (NovelArchive-shaped tree + Markdown
subset per scene). Import converters serialize through the format facade (serializing.py) and call
engine.import_archive, so merge rules, conflict reporting and the scoped
repositories are reused, not duplicated. Trade-offs: DOCX import fidelity
is bounded by what python-docx exposes (styles/runs; footnotes need raw
package-part inventory), so Word documents degrade to the subset — reported
per D2. Dependencies are per format and each converter stays deletable.

### C. Browser-side conversion (JavaScript libraries in the web app)

Rejected: the browser cannot own validation (size caps, scoped ownership,
the engine's refusals), error text would bypass the de/en/fr catalogs, E2E
determinism suffers, and PDF rendering still needs a server engine. The
repo's pattern is server conversion with browser download (ZIP today).

## Recommendation

Approach B: per-format Python libraries in the kernel interchange package,
hub = scene-prose/2 Markdown subset + the existing NovelArchive/engine path.
One library per format keeps each converter deletable; the hub keeps every
fidelity argument in one place; WeasyPrint's CSS seam is where the Phase 3
typesetting studio later attaches without touching the contract.

## Owner decisions

Numbered for the release discussion; each carries the recommendation.
Implementation waits for these calls. Tasks name the decisions they require.

- D1 — DOCX structure mapping on import. Options: (a) Heading 1 = chapter,
  Heading 2 = scene, preamble before first heading becomes an untitled
  scene of a first chapter; (b) whole document = one chapter, Heading 2
  splits scenes; (c) paragraphs only, one scene per document. Recommendation:
  (a) — it mirrors the archive's own ## scene convention (prose.py:23)
  and real manuscript habits (part/chapter/scene). Export writes the mirror
  image, so the round trip is exact by construction.
- D2 — Import fidelity depth and the loss channel. Options: (a) prose
  subset only (paragraphs, breaks, em/strong, lists, thematic breaks);
  tables, images, footnotes, comments, tracked changes dropped and named
  in a new ImportReport warnings channel (report.py:59-82 gains the
  field; schemas.py:475-496 exposes it; the shelf door renders the lines,
  and an E2E leg asserts a named loss is visible); (b) also carry images as
  scene attachments (no such model exists); (c) also flatten tables to
  text. Recommendation: (a). No attachment model exists (rule 1/
  governance), and a named loss beats a silent one — which requires the
  channel to be mandatory in the engine, not optional per task.
- D3 — Scrivener scope. Options: (a) full binder read: folders -> chapters,
  documents -> scenes, RTF-subset parse, metadata from .scrivx; (b) binder
  structure with plain-text extraction only, formatting dropped silently
  where RTF is rich; (c) defer Scrivener to Phase 3, ship DOCX/ePub in 2.5.
  Recommendation: (a) with warnings (b)'s losses named in the report; the
  fixture corpus decides the RTF subset. If the golden .scriv fixture shows
  RTFD structures beyond the subset, the fallback inside (a) is (b) with a
  report line — not silent (c).
- D4 — PDF preset. Options: (a) one manuscript preset (A4, generous margins,
  serif, chapter page breaks); (b) preset + trim-size choice now (front
  door to the studio, INDEX.md:163); (c) A5 trade paperback preset.
  Recommendation: (a), with size/margin as named CSS variables in the
  stylesheet so the studio (b) is a data change later, not a rewrite. The
  preset also pins which fonts the container image must carry (Risks).
- D5 — Synchronous or job. Options: (a) synchronous in-request like today's
  ZIP (interchange.py:43-114): bytes for export, ImportReport for import,
  20 MB upload cap already mounted (interchange_routes.py:123-124); (b) background job
  via kernel/jobs (models.py:103) + poll + download endpoint.
  Recommendation: (a) for the contract. Moving to (b) later is a new door
  (job id + poll + download endpoint), i.e. an API change a successor
  contract makes deliberately — it is not breakage-free, and the docs must
  not claim it is. Measure with the largest fixture; a timeout reopens
  this decision with evidence (rule 6).
- D6 — UI surface inside the contract. Options: (a) minimal reachable
  surface: enable the shelf's existing disabled import door
  (ShelfPage.tsx:277-285) — file pick, format detected server-side, report
  shown; the door accepts foreign formats **and** a Narrare archive as a
  new novel (same engine path), so INDEX.md:159 flips backend -> live at
  the contract exit with its own E2E assertion; export menu gains format
  choices. Full import studio stays Phase 3; (b) build the studio now
  (INDEX.md:161-163 scope, drafts exist); (c) API-only. Recommendation:
  (a) — rule 2 demands a user-reachable path and the disabled door is
  already drawn and test-pinned; (c) cannot prove import, (b) rebuilds a
  Phase 3 wave inside a contract. The welcome card
  (WelcomePage.tsx:213,245-256, SETUP-003) stays disabled until the studio
  wave unless the owner pulls it forward.
- D7 — Round-trip guarantee, precisely scoped (the contract's exit test).
  Options: (a) adopted with these boundaries: Narrare -> DOCX/ePub ->
  Narrare preserves chapters, scenes and subset prose **as parsed
  structure** (never file bytes: DOCX/EPUB writers stamp times), for
  chapters holding at least one scene. A chapter with zero scenes is a
  real state (contracts/novel.py:113-118) but re-imports as one empty
  scene (split_scene_sections("") -> [("","")], prose.py:46;
  create_sequence, repositories.py:141-144) — that 0 -> 1 transformation is
  asserted as a named exception, or D7 fails on every empty chapter.
  Foreign -> Narrare -> foreign preserves the subset; its losses are
  named by the ImportReport **at import time** — at re-export they no
  longer exist to be reported, so no such promise is made. (b) best-effort
  visual smoke only. Recommendation: (a) with the boundaries written
  here, because it is mechanically checkable and is the only fidelity
  sentence rule 6 allows.
- D8 — Scrivener delivery shape. A .scriv is a folder package; a browser
  file pick cannot hand over a folder, and the import endpoint takes
  exactly one upload (interchange_routes.py:103-107). Options: (a) the user uploads a
  ZIP of the .scriv package (the server-path door already reads packages;
  the converter accepts ZIP bytes or a directory tree); (b) browser
  directory upload (webkitdirectory) widening the endpoint to a multipart
  tree; (c) server-path only — then no UI-reachable leg exists for this
  format and rule 2 fails it. Recommendation: (a) — one file, one upload,
  E2E-leg-able through the same shelf door; the door's hint text says
  "zip the .scriv folder first" (catalog string, de/en/fr). (b) stays a
  studio-wave improvement.
- D9 — Title and metadata derivation on import. The engine refuses a
  new-novel import without a non-empty title (engine.py:190-191), and
  foreign files routinely lack one. Options: (a) source metadata first
  (DOCX core properties title, EPUB dc:title, .scrivx project title), then
  the upload's filename stem, then the literal "Untitled manuscript"
  (localized catalog string); author/genre/language likewise best-effort
  present-or-absent, never invented. (b) refuse title-less files with a
  named error. Recommendation: (a) — refusing the normal case (a Word file
  saved without properties) to keep the data pure inverts the feature's
  purpose; the chosen source is asserted per fixture.
- D10 — ePub structure mapping. Options: (a) spine order = chapter order,
  one spine document with prose or a heading = one chapter (an image-only
  cover document opens none; its images stay the named loss with that part
  as source), nav/toc titles name chapters when present (else D9
  fallback), Heading 1/2 inside a document split scenes like D1; (b) toc
  entries = chapters regardless of spine; (c) whole book = one chapter.
  Recommendation: (a) — the spine is the reading order every reader
  honors, and toc-less EPUBs still import sensibly. This is a product
  decision recorded here, not in a test name.
- D11 — Wave size. ROADMAP.md:117 wants one small wave per contract; this
  plan carries 8 tasks. Options: (a) one contract wave of 8 tasks with a
  natural split seam after Task 4 (both formats of the two library-based
  pairs done; PDF + Scrivener separable); (b) split now into 2.5a
  (DOCX/ePub in+out) and 2.5b (PDF out, Scrivener in) as two releases.
  Recommendation: (a), with the split seam named so the owner can cut
  there without replanning — the seam is real because Tasks 5-6 share no
  files with 1-4 except the export menu.

## Affected surfaces (at implementation)

- Schema: none expected. Imports write novels/chapters/scenes through the
  engine; exports stamp last_exported_at as today. The ImportReport gains
  a warnings field (API schema, not a DB migration).
- Kernel: app/kernel/interchange/ gains one module per converter (docx.py,
  epub.py, scrivener.py, pdf.py) beside the split kernel modules (engine/report/repositories/merging/parsing/serializing/prose/archive; format.py now a facade); engine.py is
  factored so archive construction is shared by ZIP and foreign exports
  (today export_novel returns only slug + file dict, engine.py:112-170 —
  the factor-out is a named task file, not an assumption). Converters
  pre-scan container entries (entry names/sizes against tree.py-scale caps)
  **before** any library opens the container: the tree.py caps guard only
  the Narrare archive path (tree.py:97-128), while python-docx/ebooklib
  open their own ZIPs and the 20 MB upload cap bounds compressed bytes
  only — an un-scanned 20 MB ZIP can expand far past memory.
- Endpoints (writing capability, widened — no new routes): export's
  existing `mode` field widens from Literal["path","zip"] to
  Literal["path","zip","docx","epub","pdf"] (schemas.py:426-430), decided
  here rather than delegated: one field, download modes carry
  Content-Disposition like ZIP (interchange_routes.py:69-73), path mode stays
  archive-only. Import (interchange_routes.py:77) gains content-based format
  detection on the same upload door; each failure class gets a stable
  error code + de/en/fr catalog sentence (rule 5).
- UI: shelf quick-menu format choices + the enabled import door (D6) in
  app/capabilities/writing/web/, writing query hooks in app/capabilities/writing/web/writingQuery.ts (web/lib/query.ts is a facade),
  de/en/fr catalog strings. The export-typesetting draft is audited with
  the import draft before surface work (plan Task 0).
- E2E legs (one per seam, AGENTS.md): DOCX export download; DOCX import ->
  shelf -> chapter prose; ePub export download; ePub import; PDF download;
  Scrivener (zipped) import; contract round trip (export DOCX -> re-import
  -> open). Plus the D2 assertion inside the import legs: a named loss is
  visible in the rendered report.
- Fixtures: golden foreign files under app/kernel/tests/fixtures/
  interchange/ (none exist today) — generated where licensing allows
  (script-generated DOCX/EPUB and a synthetic minimal .scriv package built
  by a committed generator script, so CI can regenerate rather than trust
  a foreign binary artifact), each pinned by assertions.

## Dependencies on other Phase 2 contracts

- 2.1 Uniform run: not blocking. If long imports later need jobs, they ride
  kernel/jobs (built) under a new door per D5; 2.1's read shape can absorb
  them then.
- 2.4 Versions and comments: imported scenes start at version one under
  whatever 2.4 lands; no import-specific versioning. The engine merge
  (merging.py:39 merge_chapters) already produces revised-vs-current reports that
  2.4's diffs can later render.
- 2.6 Series: exports stay per-novel (per volume); series-level export is a
  Phase 3 consumer of this contract, not a change to it.
- 2.9 Command and search: export/import actions register in the command
  registry when 2.9 fills it; the widened endpoints here are the actions
  it will name.
- Phase 3 consumers (INDEX.md:161-164): import studio, typesetting studio
  (D4's CSS seam), corpus pass IO-002 (reads imported novels like any
  other). ROADMAP.md:218's design-debt line (import-studio states) is
  discharged by plan Task 0, before wave 3.6 needs it.

## Risks and verification plan

- Formatting fidelity erodes silently. Counter: D7 round-trip assertions on
  fixtures plus ImportReport warnings for every dropped element class;
  visual diffing is explicitly not the gate (rule 6).
- Scrivener variance: .scrivx schema and RTFD payloads differ across
  Scrivener versions and OSes. Counter: the synthetic-pinned fixture plus a
  real-world sample checked at build time drive the parser's subset;
  unknown structures refuse with a named error or a named loss — never a
  silent empty import (engine.py:185-201 refusal precedent).
- Hostile containers: DOCX/ePub are ZIP+XML; .scriv is a folder package
  (transported as ZIP per D8). Counter: entry pre-scan before any library
  opens the container (see Surfaces — the tree.py caps do NOT cover these
  paths), entity-expansion-safe XML parsing, refusals as named errors; the
  20 MB upload cap (interchange_routes.py:123-124) bounds compressed input only, and
  the Starlette buffering note (interchange_routes.py:120-122) is inherited, not solved.
- Container image carries neither the libraries nor the fonts by default:
  python:3.14-slim-class bases lack WeasyPrint's native stack (Pango/
  fontconfig-class libraries) and any serif font, so PDF could render
  blank. Counter: image proofs are plan gates with a `just` recipe the
  builder adds and reads (libs-only proof in Task 1, full native+font proof
  at the start of the PDF task, before converter code) — `just verify`'s
  local stack does not prove the image, and the release gate today runs
  only the chat suite in-image, so the proof must be explicit.
- WeasyPrint strict-typing and resource access: pyproject.toml:74 sets
  reportMissingTypeStubs = true and WeasyPrint ships no py.typed — pdf.py
  needs a stub/override or a confining typed wrapper, named in the plan.
  WeasyPrint's default URL fetcher can read files and fetch http(s): the
  renderer runs with a deny-all fetcher and no base URL, tested with a
  stylesheet/resource that must not load.
- PDF assertions need a reader: WeasyPrint cannot read PDFs back. Counter:
  pypdf joins the dev dependencies for test-side page-count/text assertions
  (reviewed like any dependency); headers alone are not accepted as proof.
- Validators: exports must open in stock readers. Counter: fixture exports
  asserted by re-parsing with the same libraries (python-docx/ebooklib read
  back) plus the pypdf assertions for PDF; no external validator service.

Verification later (implementation time, per TESTING.md gates): kernel unit
tests per converter (fixture in -> hub tree; hub tree -> file -> re-parse),
engine-level round-trip tests (D7 with its named empty-chapter exception),
writing API tests beside test_interchange_api.py, web unit tests for
menu/door, and the E2E legs named above. Gates: just check, just verify
(affected), capability E2E.

## Size estimate

Medium-large for a contract wave: 8 plan tasks, kernel converters + fixtures
(the bulk; Scrivener is the long pole), one endpoint widening, one minimal
import surface, seven E2E legs. D11 names the split seam after Task 4. The
pandoc alternative (A) would not shrink Scrivener or the PDF engine leg —
and under D2 its fidelity edge is discarded by the hub — which is why it
loses despite v1's operating evidence.