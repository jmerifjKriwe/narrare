# Phase 2.5 Interchange Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Foreign manuscripts move both ways: DOCX, Scrivener (.scriv, zipped per D8) and ePub in as new novels through the existing interchange engine; PDF, ePub and DOCX out as browser downloads from the shelf — with the scoped round trip of design D7 as the contract's exit proof.

**Architecture:** Approach B of the design: one Python library per format in `app/kernel/interchange/` (python-docx, ebooklib, WeasyPrint) plus a custom Scrivener reader, all mapping to and from the canonical scene-prose/2 Markdown subset (ADR-106) and the existing NovelArchive/engine path (`serialize_archive` -> `engine.import_archive`, engine.py:173-234). The writing capability widens its two existing endpoints (export interchange_routes.py:25-74, import interchange_routes.py:77-127) — no new routes — and enables the shelf's disabled import door (ShelfPage.tsx:277-285). No new capability, no DB schema change, no second store.

**Tech Stack:** Python 3.14 · FastAPI · python-docx · ebooklib · WeasyPrint (+ native libraries and fonts in the container image; pypdf dev-only for PDF assertions) · React/TanStack (shelf surfaces) · pytest + Playwright E2E (`just verify`, capability E2E)

**Spec:** `docs/superpowers/specs/2026-12-12-phase2-25-interchange-design.md` (contract 2.5, ROADMAP.md:126). Decisions D1-D11 gate the tasks as marked per task ("Requires:"); the first dispatch needs the written D1-D11 stand from the owner report, not this plan's say-so.

## Global Constraints

- Lane A full protocol (AGENTS.md:114-117): design doc, this plan, one implementer + one reviewer per task, whole-branch review, new E2E leg per seam. A task is a seam: surface + code + E2E leg land in one task and one commit (AGENTS.md, "A task is a seam, not a file").
- The nine rules (docs/_shared/CONSTRAINTS.md) bind every task; in particular: converters live in the kernel interchange package, never in a capability (rule 1); exports/imports touch rows only through the engine's scoped repositories (rule 4); rendering never writes except the success-stamped `last_exported_at` (rule 3, writing/interchange.py:43-114 precedent).
- Every new user-visible string lands in **all** catalogs — de/en/fr (i18n/registry/locales.json) — writing-capability catalogs, plus shared catalogs where the text is the shell's (rule 5). Converter failure classes get stable error codes with catalog sentences in all three languages; the generic `errors.refused` mapping (web/lib/api/errors.ts:93) is not acceptable cover for a new class. ErrorCode/errorCodes regeneration rides the generator (`just generate`), never hand-edited.
- Container safety (design Surfaces): every foreign container (DOCX/EPUB ZIPs, zipped .scriv) is entry-pre-scanned (names, expanded sizes against tree.py-scale caps) **before** any library opens it — tree.py's caps guard only the Narrare archive path (tree.py:97-128), and the 20 MB upload cap bounds compressed bytes only. XML parsing is entity-expansion-safe; refusals are named errors.
- Fidelity language stays rule-6-honest: the only promises are the D7 assertions on fixtures (parsed structure/prose, never file bytes) and named ImportReport losses. The warnings field of ImportReport (report.py:59-82) is extended in Task 2 as a mandatory engine change — no task may treat it as optional.
- Gates per task: `just test-file <path>` (inner loop), the task's E2E leg via `just test-e2e-file <path>`, then `just verify` (affected suites) before commit. A gate counts only when its output was read (AGENTS.md:28-30). Nothing is committed before its task review is green; conventional commits, `feat` carries one-line `User-visible:`, agent commits end with `Assisted-by: OpenCode (<model>)` via `git commit --trailer`.

## Review Focus

1. Imported structure matches D1/D10, the title comes from D9's chain, and the ImportReport names every dropped element class (D2) — a silent loss is a review finding, not a nit; the E2E leg asserts at least one named loss is rendered.
2. Export stamps `last_exported_at` only after bytes exist (success-only trace, writing/interchange.py:68,97 pattern extended to the new formats).
3. The shelf import door's disabled-state pin (ShelfPage.test.tsx:532-549) is replaced by behavior tests, not deleted into silence; the welcome card (WelcomePage.tsx:213) stays disabled per D6.
4. Round-trip equality (D7) is asserted on parsed structure/prose with the empty-chapter exception named; PDF asserts via pypdf (pages/text), not headers alone and not screenshots.
5. Dependency additions stay minimal and per-format (python-docx, ebooklib, WeasyPrint; pypdf dev-only); a converter module that needs a sibling format's library has the wrong seam. WeasyPrint runs deny-all on resources (no url fetcher, no base URL) — tested, not assumed.

---

### Task 0: Draft and State Gates (Import Door and Export Menu)

**Requires:** D6.
**Files:**
- Read/verify: `docs/design/stitch/screens/io/manuscript-lore-import.html`, `docs/design/stitch/screens/production/export-typesetting.html` (both drafts exist), `docs/design/stitch/README.md` (design authority rules)
- Create: `docs/design/stitch/gaps/2026-12-12-import-export-states.md` (the states verdict; no import-studio gap file exists today — this task creates it, named here)
- Modify only if geometry must change: Stitch screens (sole design authority; archived HTML never hand-edited)

**Interfaces:**
- Consumes: design D6 (minimal surface = enable the shelf door, format choices in the export menu) and the two existing drafts.
- Produces: a recorded verdict covering both faces — import door states (idle/uploading/report-with-losses/error) and export-menu format choices — or corrected drafts. Tasks 1-2 may not start surface work without it.

- [ ] **Step 1:** Audit both drafts against D6's minimal surfaces. List intentional exclusions (studio extras stay Phase 3).
- [ ] **Step 2 (HARD GATE):** Owner checkpoint if any state lacks draft geometry. Stop and report DONE_WITH_CONCERNS with the screen identifications and what to approve — no surface code before the checkpoint clears.
- [ ] **Step 3:** Write the verdict into the gaps file created above; discharge ROADMAP.md:218's design-debt line in the same change (inventory is authority, ROADMAP.md:8-10).
- [ ] **Step 4:** Commit `chore(docs): record import and export surface states for contract 2.5` with trailer (docs/Stitch-records only; no code).

---

### Task 1: DOCX Export — Engine Factor-Out, Kernel Writer, Shelf Download (E2E leg)

**Requires:** D1 (mirror image), D11 seam awareness.
**Files:**
- Modify: `app/kernel/interchange/engine.py` (factor archive construction out of `export_novel` engine.py:112-170 so ZIP and foreign exports share one NovelArchive reading; `export_novel` keeps its signature and behavior — existing tests pin it)
- Modify: `pyproject.toml` (+ `python-docx`; note it pulls lxml — wheel proof below), `uv.lock` via `uv`
- Create: `app/kernel/interchange/docx.py` (hub -> DOCX bytes writer: core properties title/author from novel metadata; Heading 1 = chapter, Heading 2 = scene; Markdown subset -> runs: paragraphs, bold/italic runs, hard breaks, lists, thematic break), `app/kernel/tests/test_interchange_docx.py`, fixtures under `app/kernel/tests/fixtures/interchange/` (small generated DOCX + golden assertions)
- Modify: `app/capabilities/writing/schemas.py:426-430` (`ExportRequest.mode` widens to `Literal["path","zip","docx","epub","pdf"]` — decided in design Surfaces, not delegated; path stays archive-only), `app/capabilities/writing/interchange_routes.py:25-74` (DOCX branch: Word media type, Content-Disposition `<slug>.docx`), `app/capabilities/writing/interchange.py:43-114` (format dispatch after the shared engine read; success-only stamp)
- Modify: `app/capabilities/writing/web/ShelfQuickMenu.tsx` (format choices; tests live in `ShelfPage.test.tsx:1362ff` — there is no ShelfQuickMenu.test.tsx), de/en/fr catalogs; `app/capabilities/writing/web/writingQuery.ts:207-229` (`useExportNovel` gains a format parameter, default ZIP unchanged)
- Test: `app/capabilities/writing/tests/test_interchange_api.py` (DOCX branch), new E2E leg in `app/capabilities/writing/e2e/test_shelf_e2e.py` (download captured, re-opened with python-docx in-test)

**Interfaces:**
- Consumes: the factored archive construction; subset Markdown semantics from `app/kernel/content/` (ADR-106).
- Produces: `write_docx(archive) -> bytes` kernel function; `POST /novels/{id}/export` with mode "docx"; the format seam Tasks 3/5 extend.

- [ ] **Step 1 (HARD GATE):** Image/library proof before converter code: in the production image (`docker build` per repo practice), import python-docx and ebooklib-to-come's lxml requirement class, save/reopen a tiny DOCX. Add a `just` recipe for the proof if the suite needs it rerunnable, and read its output. A red image stops this task with evidence, per design Risks.
- [ ] **Step 2:** Engine factor-out + kernel writer + unit tests (subset mapping asserted per element class; untitled scenes named behavior).
- [ ] **Step 3:** Endpoint + service branch; API tests (404 unowned, DOCX bytes assertions, stamp only on success).
- [ ] **Step 4:** Shelf menu choices + de/en/fr strings; web tests in ShelfPage.test.tsx beside the quick-menu block.
- [ ] **Step 5:** E2E leg; `just test-e2e-file`, then `just verify`.
- [ ] **Step 6:** Task review green, then commit `feat(writing): export a novel as DOCX from the shelf` with `User-visible:` line + trailer.

---

### Task 2: DOCX Import — Warnings Channel, Kernel Reader, Shelf Import Door (E2E leg)

**Requires:** D1, D2, D6, D7, D9, Task 0 verdict.
**Files:**
- Modify: `app/kernel/interchange/engine.py` (ImportReport gains warnings — mandatory per Global Constraints; reuse Conflict/Normalization shapes report.py:25,44 where they fit, name the deviation if a new shape is needed), `app/kernel/interchange/report.py` (ImportReport's home since the kernel split; fields at :59-82)
- Create/extend: `app/kernel/interchange/docx.py` (reader: entry pre-scan; Heading styles per D1; runs -> Markdown subset; core-properties title per D9 chain; tables/images/footnotes/comments/tracked-changes counted as named losses — footnotes via raw package-part inventory, since python-docx has no footnote API), fixtures incl. a footnote-part DOCX and a table+image DOCX under `app/kernel/tests/fixtures/interchange/`, `app/kernel/tests/test_interchange_docx.py`
- Modify: `app/capabilities/writing/interchange_routes.py:77-127` (content-based format detection on the existing upload door: Narrare archive vs DOCX vs later formats; same 20 MB cap; new stable error codes for converter refusal classes), `app/capabilities/writing/interchange.py:116-178` (dispatch: converter -> hub -> `serialize_archive` tree -> `engine.import_archive(tree, novel_id)` — the API passes novel_id through when given; the shelf UI always creates new), `app/capabilities/writing/schemas.py` (ImportReportRead exposes warnings; new error-code literals + regeneration)
- Modify: `app/capabilities/writing/web/ShelfPage.tsx:277-285` (enable the door: file pick with format hint, busy state, report incl. named loss lines, error line from catalog code), `app/capabilities/writing/web/writingQuery.ts` (new useImportNovel hook), de/en/fr catalogs; replace the disabled pin in `ShelfPage.test.tsx:532-549` with behavior tests
- Test: API tests in test_interchange_api.py (incl. archive-at-door acceptance as new novel per D6, cap, setup-required 409 unchanged); E2E import leg: DOCX with a table -> novel on shelf -> chapter prose visible -> **loss line for the table rendered in the report**; plus the D9 assertion (title-less DOCX imports as filename-stem title)

**Interfaces:**
- Consumes: Task 1 hub mapping (import is its mirror), Task 0 verdict.
- Produces: user-reachable DOCX (and archive) import; `read_docx(bytes) -> (hub tree, warnings)`; the warnings channel Tasks 4/6 reuse.

- [ ] **Step 1:** Warnings channel (engine + schemas) with tests first — no reader code lands on a report that cannot name a loss.
- [ ] **Step 2:** Reader + fixtures (each loss class pinned: table, image, footnote part, comment part; malformed DOCX refuses by named code; oversized expanded entries refused by the pre-scan, asserting the compressed-cap hole stays shut).
- [ ] **Step 3:** Detection + dispatch + error codes (de/en/fr sentences; `just generate` green); API tests.
- [ ] **Step 4:** Shelf door enablement + hook + catalogs; web tests (success report renders counts and loss lines; refusal renders its sentence).
- [ ] **Step 5:** E2E leg; `just test-e2e-file`, `just verify`. Confirm the welcome-card door remains disabled (D6).
- [ ] **Step 6:** Task review green, then commit `feat(writing): import a DOCX manuscript from the shelf` + `User-visible:` + trailer.

---

### Task 3: ePub Export (E2E leg)

**Requires:** D10 (export mirror), Task 1 seam.
**Files:**
- Modify: `pyproject.toml` (+ `ebooklib` — pulls lxml; Task 1's image proof covers the class, this task re-proves ebooklib itself in-image)
- Create: `app/kernel/interchange/epub.py` (hub -> EPUB bytes: dc:title/creator/language, one EpubHtml per chapter, scene headings inside chapter documents, Nav + NCX toc, deterministic manifest/spine), `app/kernel/tests/test_interchange_epub.py` (write -> ebooklib re-read: metadata, spine order, subset text survives)
- Modify: writing schemas/interchange_routes.py/interchange.py (mode "epub" branch; `application/epub+zip` download), ShelfQuickMenu + de/en/fr catalogs, `writingQuery.ts`
- Test: API branch tests; E2E leg extending Task 1's download capture (`<slug>.epub` re-parsed in-test)

**Interfaces:**
- Consumes: Task 1's factored archive construction and export-mode seam.
- Produces: `write_epub(archive) -> bytes`; EPUB download from shelf.

- [ ] **Step 1:** Writer + re-read unit tests (unicode titles, empty chapters, untitled scenes).
- [ ] **Step 2:** Endpoint/menu/hook branches; API + web tests.
- [ ] **Step 3:** E2E leg; `just verify`. Review, commit `feat(writing): export a novel as ePub from the shelf` + trailer.

---

### Task 4: ePub Import (E2E leg)

**Requires:** D2, D9, D10; Tasks 2's channel and dispatch.
**Files:**
- Modify: `app/kernel/interchange/epub.py` (reader: entry pre-scan; spine order = chapter order per D10, nav/toc titles name chapters, dc metadata + D9 fallback chain for title, XHTML -> Markdown subset with named losses for images/scripts/tables)
- Fixtures: generated EPUBs (multi-chapter with toc, toc-less, metadata-poor — the D9 fallback case) under `app/kernel/tests/fixtures/interchange/`
- Modify: writing router/service detection (ePub joins DOCX in content sniffing; same shelf door, no new surface), tests + E2E import case reusing Task 2's door

**Interfaces:**
- Consumes: Task 2 import dispatch verbatim (converter -> serialize -> engine).
- Produces: `read_epub(bytes) -> (hub tree, warnings)`; ePub import as new novel.

- [ ] **Step 1:** Reader + fixture tests (spine honored over toc order — the D10 decision asserted here, recorded in the design, not invented by the test; hostile entry sizes refused by pre-scan).
- [ ] **Step 2:** Detection branch + API tests (D9 title fallback asserted).
- [ ] **Step 3:** E2E case; `just verify`. Review, commit `feat(writing): import an ePub manuscript from the shelf` + trailer.

**Branch cut seam (D11):** after this task the contract can ship as 2.5a; Tasks 5-6 continue as 2.5b without replanning if the owner cuts here.

---

### Task 5: PDF Export — WeasyPrint Manuscript Preset (E2E leg)

**Requires:** D4, D5; Task 1 seam.
**Files:**
- Modify: `pyproject.toml` (+ `weasyprint` runtime; + `pypdf` **dev** for test assertions), `Dockerfile` (native rendering libraries **and a serif font** — enumerated by the proof step), pyproject pyright config or a stubs module for weasyprint (reportMissingTypeStubs = true, pyproject.toml:74; WeasyPrint ships no py.typed — the conforming mechanism is named in the task commit, confined to pdf.py's import site)
- Create: `app/kernel/interchange/pdf.py` (hub -> Markdown-subset HTML via markdown-it-py or the content pipeline's renderer, whichever the corpus proves -> WeasyPrint with deny-all url fetcher and no base_url; D4 stylesheet: A4, margins, serif stack, chapter page breaks, size/margins as CSS variables), `app/kernel/tests/test_interchange_pdf.py` (pypdf: page count sane, subset text extractable, dense-resource stylesheet provably not fetched)
- Modify: writing schemas/interchange_routes.py/interchange.py (mode "pdf" branch; `application/pdf` download), ShelfQuickMenu + de/en/fr catalogs, `writingQuery.ts`
- Test: API branch tests; E2E leg (download `<slug>.pdf` captured in browser test)

**Interfaces:**
- Consumes: Task 1 export seam; the stylesheet variables are the Phase 3 typesetting studio's future input (INDEX.md:163) — no studio UI here.
- Produces: `write_pdf(archive) -> bytes`; PDF download from shelf.

- [ ] **Step 1 (HARD GATE):** Native-library + font proof in the production image before any pdf.py code: import weasyprint under the strict gate config, render a one-page PDF with the pinned serif font, read it back with pypdf. If the image cannot carry it acceptably, stop and report DONE_WITH_CONCERNS with measured fallback options (design Risks) — no converter code on a broken leg.
- [ ] **Step 2:** Renderer + stylesheet + stub/wrapper decision + unit tests (incl. the deny-all fetcher test).
- [ ] **Step 3:** Endpoint/menu branches; API + web tests.
- [ ] **Step 4:** E2E leg; `just verify` incl. re-running the image proof. Review, commit `feat(writing): export a novel as PDF from the shelf` + trailer.

---

### Task 6: Scrivener Import — .scrivx Binder Reader (E2E leg)

**Requires:** D2, D3, D8, D9; Task 2 dispatch.
**Files:**
- Create: `app/kernel/interchange/scrivener.py` (accepts ZIP bytes per D8 or a directory tree via the server-path door; entry pre-scan; `.scrivx` XML parse: binder folders -> chapters, documents -> scenes, titles/order/kind from XML, project title into the D9 chain; document files (.rtf / .rtfd text payloads / plain text) -> Markdown subset via a bounded RTF-subset parser; unknown structures -> named refusal or named loss per D3)
- Create: `app/kernel/tests/fixtures/interchange/generate_scriv_fixture.py` (committed generator building a minimal synthetic .scriv package — nested folders, ordered documents, emphasis, one unsupported construct — so CI regenerates it; no foreign binary artifact), generated package under fixtures, `app/kernel/tests/test_interchange_scrivener.py`
- Modify: writing router/service detection (zipped .scriv joins sniffing; shelf door hint text per D8 in de/en/fr), tests + E2E import leg through the same door

**Interfaces:**
- Consumes: Task 2/4 import dispatch and warnings channel; D8 delivery shape (decided — the builder does not choose it in review).
- Produces: `read_scriv(bytes-or-tree) -> (hub tree, warnings)`; Scrivener import as new novel.

- [ ] **Step 1:** Generator + golden expectation first: the fixture script and the expected hub tree (chapters/scenes/subset text/loss list) exist before the parser.
- [ ] **Step 2:** Binder parser + RTF-subset parser against the fixture; every unsupported RTF construct either maps or lands on the named-loss list — assertion per construct class.
- [ ] **Step 3:** Detection branch + API tests (corrupt package, missing .scrivx, empty binder refused by named code; title from .scrivx asserted per D9).
- [ ] **Step 4:** E2E leg (zip the fixture package in-test -> shelf door -> novel appears); `just verify`. If the fixture defeats the RTF subset beyond named losses, invoke the D3 fallback explicitly (binder + text extraction, losses named) and record it in the commit body — never silent degradation. Review, commit `feat(writing): import a Scrivener project from the shelf` + trailer.

---

### Task 7: Contract Exit — Scoped Round-Trip Proof and Records

**Requires:** D7 (as scoped), D6 (INDEX flip).
**Files:**
- Create: round-trip suite `app/kernel/tests/test_interchange_roundtrip.py` (hub -> DOCX -> hub and -> ePub -> hub: parsed chapter/scene structure and subset prose equal, D7; empty-chapter 0 -> 1 empty-scene transformation asserted as the named exception)
- Modify: `app/capabilities/writing/e2e/` (contract leg: export DOCX from shelf, re-import through the shelf door, open the new novel — user-visible round trip; PDF asserted export-only)
- Modify: `docs/features/INDEX.md:159-164` (flips only where surface+backend+E2E exist: archive import backend -> live per D6, foreign import live, PDF/ePub/DOCX export live; typesetting studio and corpus pass stay designed), `docs/user/import-export.md` (rewrite: import button exists, formats incl. zipped .scriv per D8, named-loss honesty, exports out), ROADMAP.md untouched unless the owner directs (inventory-first rule, ROADMAP.md:8-10)

**Interfaces:**
- Consumes: Tasks 1-6 converters and legs.
- Produces: the D7 exit evidence; honest inventory states; user documentation matching the build.

- [ ] **Step 1:** Kernel round-trip suite green (both formats, both directions of the scoped claim; empty-chapter exception asserted, not skipped).
- [ ] **Step 2:** E2E contract leg green through real UI both ways.
- [ ] **Step 3:** INDEX + user-doc updates in the same change; `just verify` (docs gates included).
- [ ] **Step 4:** Whole-branch review (Lane A): fixtures committed and regenerable, no generated file hand-edited, no format promised beyond its fixture, no catalog missing fr. Review green, then commit `feat(writing): prove the interchange round trip and record the formats` + `User-visible:` + trailer. Push after every green task group per AGENTS.md; no PR before the branch review is green.

## Sequencing and gates

Tasks 1-6 are sequential where they share files (endpoint mode seam, shelf menu, query hook, warnings channel); Tasks 3 and 5 (exports) may run in any order after Task 1, and Task 6 last (its parser risk is independent but its dispatch depends on Task 2). Decision gates: every task's Requires line must be approved before dispatch; the written D1-D11 stand from the owner report is the precondition for Task 1. Hard gates: Task 0 owner checkpoint, Task 1 Step 1 image proof, Task 5 Step 1 native+font proof, Task 6 Step 4 D3 fallback clause. D11 split seam after Task 4. After Task 7 the branch gets the Lane A whole-branch review before any PR; merge stays the owner's (no auto-merge).