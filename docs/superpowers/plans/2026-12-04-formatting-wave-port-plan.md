# The formatting wave's port — commits 2, 3 and 4 (Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A scene carries italic and bold end to end on today's `main`: the reading side of the scene text format is finished (the projection named once for Python readers, the continuation's entity scan on it, a marked fake contract, the ADR), the author gets the Stitch-drafted floating formatting control, and the user guide teaches emphasis.

**Architecture:** The wave rides the world the scene-and-entity content profiles wave landed: canonical `scene-prose/2` text with one CommonMark-based pipeline per language (`app/kernel/content/`, `web/lib/content/`), the plain projection as the marker-free reading, and an editor whose marks, serializer, paste and ghost already work. Commit 2 finishes the format's *reading* contract — it does not rebuild the superseded grammar of the wave design §5. Commit 3 ports the eight archived drafts (placement A) over the editor's existing marks. Commit 4 is the guide.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy 2 async, pytest; Vite + React, TipTap 3 (StarterKit with bold/italic/lists), react-aria-components 1.22.1 (`Toolbar`), Playwright; mdast-util-from-markdown.

**Spec:** `docs/superpowers/specs/2026-11-30-formatting-wave-design.md` (owner-approved 2026-12-02; Q1/Q3/Q4 and D1–D6 decided 2026-12-03), its gap ledger `docs/design/stitch/gaps/2026-12-03-formatting-wave.md`, and the drafts under `docs/design/stitch/screens/writing/`. This plan argues from that spec **as amended by the re-pin below** — the spec's §3/§5/§7.1 describe a `main` that three landed waves have since replaced; §17 leaves the builder's names to this plan.

> **Amended 2026-12-04 in the port build (ruling R1, recorded with the SDD ledger):**
> the wave design's M4 prompt half is superseded by the landed tree — the
> continuation prompt has carried the plain-text projection, not the stored
> text, since the content-profiles wave (`ae11b6a0c`, content-profiles spec §8
> "AI context", pinned by `test_the_prompt_reads_the_plain_text_projection`).
> Step 4's `test_the_prompt_tail_keeps_the_markers` is dropped, Step 5's
> "prompt stays stored" sentence and Review Focus 2's marker half are struck,
> and commit 2's `User-visible:` line states the ranking improvement only.
> Rationale and cost: see "Ruling of the build session" at the bottom.

## Global Constraints

- **The format authority is `scene-prose/2`, not the wave design's §5 grammar.** Between the wave design's verification and today, the content-profiles wave (spec `2026-12-02-scene-and-entity-content-profiles-design.md`, owner-approved 2026-12-02, landed) replaced the plain-prose editor with the canonical CommonMark-based pipeline in both languages and extended storage by lists and thematic breaks — its §11.2 is the record of that extension. Superseded, and not rebuilt: the own delimiter-run walk (§5.2–§5.4), `_` is never a marker (it is one under CommonMark), and §7.1's count-the-stored-string rule (the count reads the projection, content-profiles spec §8). The conformance tables of §5.6 yield to the shared corpus `app/kernel/content/corpus/corpus.json`, read by pytest and vitest. The spec's leg 4 survives as written: typed `* * *` fires no input rule (the mark rules' lookaheads block any run that whitespace follows or precedes — `(?!\s+\*)` on both sides; `*a *` does fire, its inner content carries the space — and the horizontal rule fires on `---` and on `***` only with a trailing space, the installed rule `/^(?:---|—-|___\s|\*\*\*\s)$/` — so typed `* * *` fires nothing), and a paragraph of literal stars serializes escaped (`\* \* \*` — probed against the serializer), so three asterisks survive a reload; only import- and paste-path `* * *` reads as the thematic break `---`.
- **The two stored-side maps of §5.8 are deferred, not dropped** (owner decision of 2026-12-04). Their edge rules are written against the superseded grammar; re-deriving them for CommonMark is specification work with no consumer in either wave: evidence PR 2 stores spans in N coordinates only — offsets are derived metadata, never written (evidence design §6.2). The first consumer (the metrics/anchor wave) specifies and corpus-pins them. The decision is recorded in ADR-106.
- **Test stand: `narrare/main` `540a764439ddc7494ef68b34bf9c07f8a370614b`.** Every `path:line` below was read there, and every behavioral claim probed, on 2026-12-04. `main` moves; re-read a cited range when `git log` shows it moved, and never work from a stale checkout.
- **Lane A** (`AGENTS.md:112-115`): design (landed, #1203), plan (this file), one implementer and one reviewer per task, one whole-branch review, a new E2E leg. **A task is a seam** (`AGENTS.md:160-164`): three seams, three tasks, three commits — the reading side of the format, the control, the guide. Nothing is committed before the task's review is green.
- **Model rule of the owner** (recorded 2026-12-04; the concrete pins live in the owner's local OpenCode config and are named per dispatch, `AGENTS.md:95-100`): the implementer runs on the owner's GLM flash seat (`zai-coding-plan/glm-5.3-flash`), the task reviewer and the whole-branch review on `opencode-go/deepseek-v4.1-flash`, read-only. The coordinator dispatches and reviews; it never implements inline.
- **Commits.** Conventional; agent commits end with `git commit --trailer "Assisted-by: OpenCode (<model>)"`; author and committer stay the human; `--no-verify` and force push are forbidden. `feat(writing)` (commits 2 and 3) and `docs` (commit 4) are release-notes types and carry the exact `User-visible:` line given in their task. Commit 3 lands together with the gap ledger's row updates and closes the rows' children from that commit (`Closes #1195 #1196 #1197 #1198 #1199 #1200 #1202`). ADR and corpus are part of commit 2; nothing lands in a follow-up.
- **No route, no endpoint, no schema change, no migration** in any commit — `just generate` rides nothing and `just check-generated` stays green. `Scene.body`'s column is unchanged; the ADR records the format, the service already normalizes every write.
- **Commands** (a gate counts only when its output was read): `just check` · `just test-file <path>` · `just test-e2e-file <path>` · `just test-e2e <scope>` · `just verify <scope>` · `just test-docs` · web units with `CI=true pnpm --dir web exec vitest run <paths>` (from the repo root; `lib/content` resolves inside the web package, capability paths as `../app/capabilities/<cap>/web`).
- **E2E and the full gate.** One E2E stack at a time — never two `just test-e2e*` invocations concurrently, including another session's. Both tasks touch shared surfaces (`scripts/affected.py:36-47`: commit 2 `app/kernel/`, commit 3 `web/`), so `just verify` resolves every suite either way; each task runs `CI=true just verify all` once, alone on the 9-GB machine, before its review. After a review fix, rerun only the gate the fix touched.
- **G0 for evidence PR 2.** The evidence plan (`docs/superpowers/plans/2026-12-03-evidence-run-foundation-plan.md`, Task 2 precondition) opens PR 2 once the kernel reader is proven on `main`. After commit 2, G0 reads: **the normal form plus `app.kernel.content.WHITESPACE`** — module `app/kernel/content/`, the normal form of a `Scene.body` is `project_text(body, SCENE_PROFILE_ID)` (landed at `knowledge/jobs.py:308`, corpus-pinned), and the whitespace class is the one Python export this plan adds (`web/lib/words.ts:20` and the two SQL strips are the other homes of the same class). The stored-side maps are not part of G0 (owner decision of 2026-12-04): commit 2 itself amends the evidence plan's Task-2 precondition and G0 wording to the same two symbols — the commit that delivers the symbols pulls the dependent plan along, dated 2026-12-04 — because its own steps never consume the maps (evidence design §6.2). The evidence plan's clause "if the reader does not export the whitespace class, add it in PR 2" becomes moot. Commit 2 lands before evidence PR 2 opens; the owner owns that order.
- **Rule 5 (catalogs).** Every catalog key this wave adds exists in `de`, `en` and `fr`, sorted, same keys; a missing key is a build error. The languages come from `i18n/registry/locales.json`.
- **Governance budget** (spec §8): no new rule, registry, check script or mandatory document. The ADR is the existing convention (index holds six of fifteen; this wave takes ADR-106, the next free number); the corpus is an existing fixture; the catalogs are the existing mechanism. Nothing needs `NEEDS-APPROVAL`.

## What `main` already carries — the re-pin (do not rebuild)

| Wave design §14 commit-2 item | State at `540a76444` | Where |
|---|---|---|
| TypeScript parser/serializer module | **Landed** — the CommonMark pipeline, corpus-pinned both languages | `web/lib/content/` (parse/serialize/project/profiles), `sceneDoc.ts` (the editor bridge), `web/lib/content/content.test.ts` + `app/kernel/content/tests/test_content_profiles.py` over `corpus.json` |
| Editor reads and writes marks (§6) | **Landed** — StarterKit keeps bold/italic/lists/hr; loads through the parser, emits `sceneTextFromDoc(instance.getJSON())` | `SceneEditor.tsx:316-331` (profile), `:752` (emission), `:109` (`sceneDoc` import) |
| Q1: typing converts | **Landed** — the stock asterisk input rules ride the un-disabled extensions; commit 2 pins them with tests | `SceneEditor.tsx:316-331` (bold/italic not disabled) |
| Paste through the parser; the pending ghost face renders marks; acceptance parses | **Landed** — the streaming face stays the tolerant plain projection | `sceneClipboard.ts`; `GhostPending` at `SceneEditor.tsx:367-405` (`canonicalize` → `SceneProse`); `GhostStreaming` at `:338-357` (`scenePlainText`); `accept` at `:902-927` (`sceneDocFromText`) |
| Knowledge join behind both jobs and both live tests; `BODY_LIMIT` measures the normal form | **Landed** — the join projects each scene | `knowledge/jobs.py:308`, `:370-381` (extraction), `:439-451` (groups); the live tests read the same join at `knowledge/prompts.py:281-307` (`chars` at `:307`) and `:310-340` |
| Word count on the projection (supersedes §7.1) | **Landed** — SQL strip both capabilities + client, corpus-pinned | `writing/repository.py:36-71`, `planning/repository.py:36-62`, `web/lib/words.ts:26-33` (marked fixture at `words.test.ts:56`), SQL parity `writing/tests/test_scenes.py:1240-1259` |
| Interchange on canonical text | **Landed** — scene-sequence import/export, round-trip and degradation tests | `app/kernel/tests/test_interchange_engine.py:236-630` |
| `Scene.body` comment pointer | **Landed, points at the pipeline** — commit 2 adds the ADR pointer | `app/kernel/contracts/novel.py:135-139` |
| E2E: import renders emphasis; lists round trip; paste normalizes | **Landed** | `app/capabilities/writing/e2e/test_editor_e2e.py:475-630` |
| A staged formatting affordance (not the drafts) | **Landed** — a static toolbar row above the prose: Fett, Kursiv, lists, divider | `SceneEditor.tsx:1041-1118`; catalogs `writing/web/i18n/{de,en,fr}.json:297-301` |

What genuinely remains of commit 2: the projection named once for Python readers (the whitespace class), the entity scan on the projection, a marked fake contract, the Q1 pins, the ADR, the dependency drop, and E2E legs 1–4 (leg 1 extended) plus the knowledge leg's marked case.

## Review Focus

1. **A stored body with a foreign star layout** (`_em_` rides `*em*`, an unclosed `*` is escaped; `2*3*4` is already its own canonical fixed point) is re-laid-out in bytes at its first saving edit and never in meaning; the word count does not move (Q4). Pinned in Task 1 by the corpus rows (`underscore-emphasis`, `escape-literal`, `unclosed-opener`) and by leg 4's typed-stars round trip; the reader pins are `test_content_profiles.py`.
2. **An entity name split by marks** (`**Captain** Mira`) must still be ranked by the continuation's scan (M4's ranking half; the prompt-marker half is struck by ruling R1 — the prompt carries the projection since `ae11b6a0c`). Pinned in Task 1, Step 4 (`test_a_name_split_by_marks_is_still_scanned`; `test_a_tail_cut_inside_a_pair_never_leaks_marks`).
3. **A budget cut landing inside a marker pair** must not raise and must not leak emphasis into the scan text — a dangling opener projects as literal characters. Pinned in Task 1, Step 4 (`test_a_tail_cut_inside_a_pair_never_leaks_marks`).
4. **A typed pair the stock rule does not fire for** (`(*x*)`, `un*glaublich*`) stays literal, is stored escaped, and reads back literal — what was typed is what is seen (Q1). Pinned in Task 1, Step 6 (`SceneEditor.test.tsx` typing-converts describe).
5. **The control in the dark theme over a marked span at a hard break**: pressed follows the caret, the bar floats above the selection, the axe floor holds with bar and focus tooltip visible, zen draws no bar in any preset, a locked scene draws the note instead. Pinned in Task 2, Step 1 (the unit describe) and Step 3 (the E2E leg, including the placement proof).

---

## Task 1: commit 2 — the scene text format's reading side (`feat(writing)`)

**Files:**
- Create: `app/kernel/content/whitespace.py`; Modify: `app/kernel/content/__init__.py`
- Modify: `app/kernel/content/corpus/corpus.json` (nine new entries, Step 3)
- Modify: `app/kernel/content/tests/test_content_profiles.py` (one new test)
- Modify: `app/capabilities/writing/service.py:45` (import), `:562-568` (the scan reads the projection)
- Modify: `app/kernel/llm/fake.py:422-426`, `:461-465`, `:640-643` (the marked contract)
- Modify: `web/package.json:19` (drop `@tiptap/markdown`) and `pnpm-lock.yaml` (`pnpm install`)
- Modify: `app/kernel/contracts/novel.py:135-139` (the comment gains the ADR pointer)
- Create: `docs/architecture/decisions/ADR-106-scene-text-format.md`; Modify: `docs/architecture/decisions/INDEX.md`
- Modify: `docs/superpowers/plans/2026-12-03-evidence-run-foundation-plan.md` — Task 2's precondition and G0 text (its lines 475 and 486) to the two-symbol interface, amended 2026-12-04 (owner decision O1). The two replacements, verbatim:
  - Line 475 (the precondition paragraph) is replaced by: "PR 2 builds on the formatting wave's **second commit** (`feat(writing)` — the scene text format's reading side; the port plan `2026-12-04-formatting-wave-port-plan.md`, Task 1). **Amended 2026-12-04 (owner decision O1):** G0 names two symbols, no longer the two stored-side maps of §5.8 — the maps are deferred to their first consumer, and PR 2 stores its spans in N coordinates only (evidence design §6.2), so it needs neither map. The interface: the normal form of a `Scene.body` is `project_text(body, SCENE_PROFILE_ID)` from `app.kernel.content` (corpus-pinned), and **the whitespace class** is `app.kernel.content.WHITESPACE` — both delivered by that commit 2."
  - Line 486 (the Expected paragraph) is replaced by: "Expected: the commit, the reader module, the shared conformance fixture, and its tests are present and green. Record in the task notes: `project_text(body, SCENE_PROFILE_ID)` as the normal-form symbol and `app.kernel.content.WHITESPACE` as **the whitespace class** — never define a copy in `quotes.py`; the resolver must fold exactly the class the normal form names. If the commit, the symbol or the export is missing, stop: PR 2 does not open; PR 1 remains the wave's delivery. Nothing in PR 2 may define a second normal form or a second reader."
- Test: `app/capabilities/writing/tests/test_continuation.py`, `app/kernel/tests/test_fake_provider.py`, `app/capabilities/writing/web/SceneEditor.test.tsx`
- E2E: `app/capabilities/writing/e2e/test_editor_e2e.py` (legs 1, 2, 4), `app/capabilities/writing/e2e/test_continuation_e2e.py` (leg 3), `app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py` (marked case a), `app/capabilities/prompts/e2e/test_prompts_e2e.py` (marked case b)

**Interfaces:**
- Consumes: `project_text(text: str, profile: ProfileId) -> str` and `SCENE_PROFILE_ID` (`app/kernel/content/__init__.py`, landed); `canonicalize` already imported at `service.py:45`; `scaffold_length` and `allocate` in `writing/service.py`.
- Produces (evidence PR 2's G0 and later readers rely on these):
  - `app.kernel.content.WHITESPACE: re.Pattern[str]` — the word rule's class compiled once for Python (`\s+`); exported in `__all__` with a docblock naming its three homes (`web/lib/words.ts:20`, the two SQL strips) and that Python's `\s` on `str` is that class.
  - Fake contract: `MARKED_CONTINUATION_INSTRUCTION: str` (public, the instruction line the E2E types) and `FakeProvider.MARKED_CHUNKS: tuple[str, ...]` (the streamed pieces), mirroring `DEMO_CONTINUATION_INSTRUCTION`/`CHUNKS`; the answer carries `*` and `**` pairs, and its first chunk boundary falls inside the first pair.
  - Corpus entries: `escape-literal`, `unclosed-opener`, `underscore-emphasis`, `entity-marked`, `ws-tab`, `ws-nbsp`, `ws-figure`, `ws-narrow-nbsp`, `ws-ideographic` — each `{name, profile: "scene-prose/2", source, canonical, plain, normalizations: []}`.

- [ ] **Step 1: Write the failing whitespace-class test**

`app/kernel/content/tests/test_content_profiles.py`:

```python
def test_the_whitespace_class_is_the_one_python_reader_names() -> None:
    from app.kernel.content import WHITESPACE

    assert WHITESPACE.pattern == r"\s+"
    for space in ("\t", "\n", "\u00a0", "\u2007", "\u202f", "\u3000"):
        assert WHITESPACE.sub(" ", f"Mira{space}ist") == "Mira ist"
```

- [ ] **Step 2: Export the class**

`app/kernel/content/whitespace.py`: `WHITESPACE = re.compile(r"\s+")` with the docblock from the Interfaces block. Re-export from `app/kernel/content/__init__.py` (`__all__`). One class, one name — `resolve_quote` (evidence PR 2) and the metrics wave fold exactly this pattern; no reader defines a copy.

- [ ] **Step 3: Add the corpus entries**

`app/kernel/content/corpus/corpus.json` — nine entries, `normalizations: []` each (canonical and plain values probed against the landed pipeline):

- `escape-literal`: source/canonical `Der Stern \*wörtlich\* bleibt.`, plain `Der Stern *wörtlich* bleibt.` (an escape reads as its character; the reading is never stored back, N3).
- `unclosed-opener`: source `*offen bleibt offen`, canonical `\*offen bleibt offen`, plain `*offen bleibt offen` (the serializer escapes an opener without its closer so prose cannot become syntax on read-back).
- `underscore-emphasis`: source `_em_`, canonical `*em*`, plain `em` (the §12/Q4 foreign layout: re-laid-out in bytes at its first canonical pass, never in meaning).
- `entity-marked`: source/canonical `**Captain** Mira ist 34.`, plain `Captain Mira ist 34.` (a name split by marks reads whole).
- `ws-tab`, `ws-nbsp`, `ws-figure`, `ws-narrow-nbsp`, `ws-ideographic`: single-paragraph sources carrying `\t`, U+00A0, U+2007, U+202F, U+3000 between two words; canonical equals source, plain keeps the character byte for byte (the projection deletes markup, never whitespace).

The existing corpus tests (`test_canonical_text_matches_the_corpus`, `test_plain_projection_matches_the_corpus`, the byte-stability and soup tests) cover every new entry in both languages — no new fixture file, and the TS suite gains the rows by reading the same JSON.

- [ ] **Step 4: Write the failing entity-scan tests**

`app/capabilities/writing/tests/test_continuation.py`, beside the existing ranking tests:

- `test_a_name_split_by_marks_is_still_scanned` — a scene whose body ends `**Captain** Mira spricht.` ranks the entity `Captain Mira`; assert the rendered continuation's `entities` contains it.
- `test_the_prompt_tail_keeps_the_markers` — **dropped, amended 2026-12-04 (ruling R1):** the rendered prompt carries the projection, not the stored text — landed by the content-profiles wave (`ae11b6a0c`, content-profiles spec §8, pinned by `test_the_prompt_reads_the_plain_text_projection`). Restoring markers would overturn a shipped, owner-approved decision outside this seam (`prompts.py` is not in the file list); the plan's premise is superseded. The scan-side tests above carry the seam.
- `test_a_tail_cut_inside_a_pair_never_leaks_marks` — two levels. The reader pin: `project_text` over the front-cut fragments `"ptain** Mira spricht."` and `"ain** Captain"` answers plain text carrying the literal stars, never an emphasis mark (a tail that begins inside a pair has no opener on its own stack — probed). The service-level case reuses the file's existing ranking fixture's pinned instruction and budgets (the `:1053-1070` shape, so `scan_window` is deterministic) with a body whose `**Captain**` pair straddles `len(body) - scan_window` — the tail slice begins `ptain** Mira …`: the scan neither raises nor ranks a phantom, and the projected tail keeps the literal stars.

- [ ] **Step 5: Read the scan window through the projection**

`app/capabilities/writing/service.py`: extend the import at `:45` to `from app.kernel.content import canonicalize, project_text` (SCENE_PROFILE_ID already rides `:46`). Then, at the scan (`:562-568`), project the stored cut before folding:

```python
tail = scene.body[-scan_window:] if scan_window > 0 else ""
folded = project_text(tail, SCENE_PROFILE_ID).casefold()
```

The prompt reads the projection (content-profiles spec §8; amended 2026-12-04, ruling R1 — the stored body rides in `render_continuation(..., body=scene.body, ...)` at `:588-600` and is projected inside `render_continuation`, untouched). A cut inside a pair is naturally tolerant — CommonMark reads a dangling opener as text — which the reader-level pin of Step 4 locks.

- [ ] **Step 6: Write the failing Q1 pins (typing converts)**

`app/capabilities/writing/web/SceneEditor.test.tsx`, a new `describe("typing converts — Q1", ...)` over the mounted editor:

- `*wort* ` converts `wort` to italic at the space after a paragraph start; `**wort** ` converts to bold.
- `(*x*)` and `un*glaublich*` stay literal — the emitted canonical text carries the escaped stars (`\*`), and a reload of that text shows the literal characters.
- Undo (`editor.commands.undo()`) restores the typed stars; the conversion is its own history event.
- a space-delimited or whole-run both-marks span emits `__*…*__` — the serializer's underscore-safe wrap, strong outer and em inner; a span glued to word characters emits `***…***` (`a***b***c` is the canonical fixed point — both probed), so the Step 6 assertion pins the select-all case's `__*…*__`; the parse-side canonical of `***both***` is `_**both**_`.

These are pins of the stock rules the profile already rides (`SceneEditor.tsx:316-331`); a pin that fails is a finding against the profile, not license to add a rule of our own.

- [ ] **Step 7: Write the failing marked fake contract**

`app/kernel/tests/test_fake_provider.py`, beside the demo-continuation tests: `test_the_marked_contract_answers_its_exact_text` — a prompt whose final line is `MARKED_CONTINUATION_INSTRUCTION` answers exactly `_MARKED_CONTINUATION_TEXT` (carrying `*` and `**` pairs), chunked as `MARKED_CHUNKS` whose first boundary falls inside the first pair (the piece ends mid-pair, e.g. `*Mira`); the plain demo instruction still answers the plain text, and no other prompt matches the marked contract.

- [ ] **Step 8: Implement the marked contract**

`app/kernel/llm/fake.py`: mirror the demo contract — `MARKED_CONTINUATION_INSTRUCTION` (public), `_MARKED_CONTINUATION_TEXT` (a continuation beginning `*Mira flüstert …` and carrying one `**…**` pair, its pieces cut so `MARKED_CHUNKS[0]` ends mid-pair), `_demo_marked_continuation(prompt)` checked in the dispatch chain at `:640-643` before the plain contract, `FakeProvider.MARKED_CHUNKS` mirroring `CHUNKS`. A catalog entry chosen by its exact instruction line — never a test branch.

- [ ] **Step 9: E2E legs 1, 2, 4 — the editor**

`app/capabilities/writing/e2e/test_editor_e2e.py` (helpers `installed`, `await_stored_body`, `_stored_body`, `assert_accessible` are the file's own):

- **Leg 1a (extend `test_the_dead_signal_chapter_seven_imports_as_two_scenes`, `:475-515`):** after the existing `em` assertion (`:511`), reload the workspace, then click scene 2 again — the page reopens the last-edited scene (`WorkspacePage.tsx:13`) and a click does not move `updated_at`, so the reloaded selection is not necessarily scene 2 — and expect `em` visible and the editor foot's word figure equal to scene 2's server `word_count` (`GET /api/writing/scenes/{id}`). Chapter 7 carries no `**`, so `strong` is not asserted here.
- **Leg 1b (new `test_an_archive_with_every_form_imports_reloads_and_exports_byte_identical`):** the leg's own small archive fixture — one chapter carrying `*…*`, `**…**`, `***…***`, `\*…\*`, the inline literal `2 * 3 * 4`, and a `---` line mid-prose (the §8 forms) — imported the way the dead-signal leg imports (`POST /api/writing/novels/import`, `:482-490`). The scene shows `em`, `strong`, both marks on one span and the literal asterisks; the word chip equals the server's `word_count`; a reload shows the same; export through `POST /api/writing/novels/{novel_id}/export` (`router.py:308`, `:326`) to a temp path, and the exported chapter's scene bodies are byte-identical to the stored bodies (the engine-level pin is `test_export_then_import_as_new_is_identical`, `test_interchange_engine.py:236`). The `***…***` fixture canonicalizes at import to `_**…**_` (probed) — the stored bodies and the export compare against that form; a later edit re-emits `__*…*__`, the one-time `_**` → `__*` byte re-layout of Q4, same marks.
- **Leg 2 (new `test_keyboard_toggles_save_marks_and_survive_a_reload`):** type two words, select all (`Control+a`), `Control+i`, `Control+b`; `await_stored_body` carries the both-marks span in the serializer's canonical form — a select-all span emits `__*…*__`, never `***…***` (the emission form is pinned in Step 6); the reload shows `em` and `strong` on the span; the foot's word figure and the server's `word_count` are unchanged.
- **Leg 4 (new `test_typed_stars_stay_literal_through_a_reload`):** type `* * *` in the prose mid-sentence (amended 2026-12-04, ruling R2: at a block start `* ` fires StarterKit's bullet-list input rule — the lists wave's landed behavior — so the pin types after existing prose, where the mark-rule lookaheads this leg proves govern; the guide words it the same way: "stars typed into a sentence stay letters") — no mark rule fires on it; the autosave lands on the serializer's escaped paragraph (`\* \* \*`); a reload shows three literal asterisks, never a divider. **Plus the escape leg** `test_an_escape_stays_literal_through_a_reload`: a body `Ein \* Stern.` seeded through the API shows the literal `*`; a typed word and a landed autosave keep `\*` in the stored body; a reload shows the literal star.

- [ ] **Step 10: E2E leg 3 — the ghost with markers**

`app/capabilities/writing/e2e/test_continuation_e2e.py`: the writing stack already holds each stream open (`STREAM_CHUNK_DELAY_ENV` rides the stack env, `conftest.py:274`), so reuse `_await_streaming_face`'s pattern (`:139-169`) — `_continue` at `:128` waits for the resting pill and would miss the stream — waiting on `MARKED_CHUNKS[0]` instead of `CHUNKS[0]`. Send the continuation with `MARKED_CONTINUATION_INSTRUCTION` as the instruction; the tolerant streaming face shows that first piece with its literal `*` (the opener has no closer yet). Then the pending face shows `em`/`strong` inside `ghost-preview`; Tab accepts; `await_stored_body` carries the `*`/`**` markers; a reload shows them.

- [ ] **Step 11: The knowledge leg's marked case (§11.3, both halves)**

- **(a)** Extend `app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py`: one case seeds a chapter with exactly one scene carrying `*Mira* ist 34. **Kavic** wartet.` (stored length 32, projection 26), runs the extraction from the dock, and asserts both suggestions still arrive — the job survives a marked scene.
- **(b)** Extend `app/capabilities/prompts/e2e/test_prompts_e2e.py`: the live test for `knowledge.extract-entities` on that chapter shows its `chars` fact as `26` — the `chars` fact is the length of the chapter's joined prose (`prompts.py:307`), so the fixture stays at one scene per chapter; the stored `32` never appears. Both legs are the gate; the fine-grained proof stays in `test_prompts_knowledge.py`'s existing assembly tests, which already read the join.

- [ ] **Step 12: ADR-106 and the pointers**

`docs/architecture/decisions/ADR-106-scene-text-format.md` per `_TEMPLATE.md`, status ✅ Accepted, date 2026-12-04: the scene text format is canonical `scene-prose/2` — one CommonMark-based pipeline per language, canonical bytes as the compatibility contract, the plain projection `project_text` as the marker-free reading, `WHITESPACE` as its Python class; the supersession of the wave design §5 grammar and the extension record (content-profiles spec §11.2) cited; the stored-side maps deferred to their first consumer (owner decision of 2026-12-04). `INDEX.md` gains the row above ADR-105. `novel.py:135-139`'s comment gains one line: the format decision is ADR-106.

- [ ] **Step 13: Drop `@tiptap/markdown`**

Remove `"@tiptap/markdown": "3.35.0"` from `web/package.json:19`; run `pnpm install` so `pnpm-lock.yaml` follows. `grep -r "@tiptap/markdown" web/ app/` answers nothing before the commit.

- [ ] **Step 14: Run every touched test to green**

Run: `just test-file app/kernel/content/tests/test_content_profiles.py`, `just test-file app/capabilities/writing/tests/test_continuation.py`, `just test-file app/kernel/tests/test_fake_provider.py`, and `CI=true pnpm --dir web exec vitest run lib/content ../app/capabilities/writing/web`
Expected: PASS.

- [ ] **Step 15: Gates**

Run: `just check`; `just test-e2e-file app/capabilities/writing/e2e/test_editor_e2e.py`; `just test-e2e-file app/capabilities/writing/e2e/test_continuation_e2e.py`; `just test-e2e-file app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py`; `just test-e2e-file app/capabilities/prompts/e2e/test_prompts_e2e.py`; `just check-generated`. Then, once before the review: `CI=true just verify all` (kernel is shared — every suite). One E2E stack at a time. Read every output.

- [ ] **Step 16: Commit (after the task review is green)**

```bash
git add app/kernel/content/ app/capabilities/writing/service.py app/kernel/llm/fake.py \
  app/kernel/contracts/novel.py app/kernel/tests/test_fake_provider.py \
  app/capabilities/writing/tests/test_continuation.py app/capabilities/writing/web/SceneEditor.test.tsx \
  app/capabilities/writing/e2e/ app/capabilities/knowledge/e2e/ app/capabilities/prompts/e2e/ \
  docs/architecture/decisions/ docs/superpowers/plans/2026-12-03-evidence-run-foundation-plan.md \
  web/package.json pnpm-lock.yaml
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(writing): finish the scene text format's reading side

User-visible: The continuation suggests characters whose names emphasis
splits in the stored text (such as **Captain** Mira).

The dependent evidence plan's G0 precondition follows the delivered
symbols (normal form plus app.kernel.content.WHITESPACE), amended
2026-12-04 by owner decision O1."
```

(The `User-visible:` line above is the amended 2026-12-04 form, ruling R1:
the original second sentence — "while the prompt keeps showing the author's
emphasis unchanged" — described a stored-text prompt that the tree replaced
in the content-profiles wave; the line states only what this commit does.)

(This commit's `git add` list names the evidence plan, not this plan: the
port plan itself — `2026-12-04-formatting-wave-port-plan.md` — lands in its
own `chore(docs)` commit immediately BEFORE the `feat(writing)` commit (the
build session moved it into the repository per plan mode), so ADR-106's
relative link resolves on main.)

---

## Task 2: commit 3 — the floating formatting control (`feat(writing)`)

The port of the eight archived drafts (`docs/design/stitch/screens/writing/`, IDs authoritative in the gap ledger): `a-floating-light`/`-dark` are the control, `states-light`/`-dark` its faces, `faces-*` the prose faces, `ghost-*` the ghost faces. The drafts' palette is never read — tokens only (ledger row 1). The environment (sidebar, ribbon, dock) comes from the app, the light face wins where the drafts disagree (row 3).

**Files:**
- Modify: `app/capabilities/writing/web/SceneEditor.tsx` — the toolbar block `:1041-1118` becomes the floating RAC toolbar behind a `showControl` prop; the static row drops to `role="group"` with its own catalog name; the pending ghost prose container `:386` gains the `scene-ghost-prose` class
- Modify: `app/capabilities/writing/web/ZenMode.tsx:373` (pass `showControl={false}`); Test: `app/capabilities/writing/web/ZenMode.test.tsx`
- Modify: `web/globals.css` — the control's faces and the prose/ghost mark faces, tokens only
- Modify: `app/capabilities/writing/web/i18n/de.json`, `en.json`, `fr.json` — two new keys, sorted and carried by all three catalogs: the read-only note (D6) and the static row's own name `writing.workspace.editor.blockFormatting` (de „Blockformatierung", en "Block formatting", fr "Formatage des blocs"); the floating bar keeps `writing.workspace.editor.formatting` (row 11: the catalogs decide — the existing key wins over the drafts' disagreement)
- Modify: `docs/design/stitch/gaps/2026-12-03-formatting-wave.md` — rows 1, 2, 3, 5, 7, 8, 11 to their ported state
- Test: `app/capabilities/writing/web/SceneEditor.test.tsx` — the formatting-affordance describe is rewritten for the floating bar
- E2E: `app/capabilities/writing/e2e/test_editor_e2e.py` (leg 5)
- Modify: `app/capabilities/writing/e2e/test_continuation_e2e.py` — the pending-ghost computed-style pin (the D4 cascade proof, added in the port's fix round) (amended 2026-12-04 in the port build)
- Modify: `pnpm-workspace.yaml` — the react-aria-components hoist entry that makes the capability's new import resolve (amended 2026-12-04 in the port build)

**Interfaces:**
- Consumes Task 1's corpus (no code), the editor's pressed-state selector (`format` at `SceneEditor.tsx:822-831`: `bold`, `italic`, `bulletList`, `orderedList`, `tabAccepts`), `react-aria-components`' `Toolbar` (1.22.1 exports it), the self-hosted EB Garamond cuts 400/600/400-italic/600-italic (`web/globals.css:636-669`).
- Produces: `SceneEditor`'s `showControl: boolean` prop (default `true`); the static row as `role="group"` under its own name key `writing.workspace.editor.blockFormatting`; the `scene-ghost-prose` class on the pending ghost's prose container; the read-only note key `writing.workspace.editor.readOnly`.

**Decisions the port lands (each from the drafts or the checkpoint):**

- **D1 — placement A:** the bar floats above the selection. It shows while the selection is non-empty and the prose is editable; it hides on an empty caret, in zen (all three presets, through `showControl`), and when the editor is locked. Placement is proven by the E2E leg's bounding-box assertion (Step 3) — jsdom cannot check geometry.
- **D2 — keycaps on the toggles:** `Strg+B` / `Strg+I` per the draft (`modShortcutKey()` for the platform-correct glyph, as `aria-keyshortcuts` already does at `:1053`). The states sheets draw the keyboard-focus tooltip „Kursiv (Strg + I)" beside the focused toggle (gap row 7): it ships as drawn (owner decision of 2026-12-04), composed from the existing catalog keys (`writing.workspace.editor.italic` + the keycap), shown on `focus-visible`; leg 5's axe runs cover keycap and tooltip.
- **D3 — pressed faces ride the primary token pair:** `var(--primary)` on `var(--primary-foreground)` — the dark tokens' `#D39562`/`#1D140D` (7.12:1, the draft's massive amber button), the light tokens' `#743B1F`/`#FAF8F5`; the draft's tinted alternative would fail AA with the token and is not ported (row 1: tokens, never screens).
- **D4 — the ghost's pending faces as drafted:** in the italic pending face, `em` turns upright and `strong` becomes the heavier italic (600 italic); after Tab the normal faces apply. The streaming face stays the tolerant plain projection (`scenePlainText`) — the content-profiles spec's approved decision (§5.1, §12), and D4's "a literal asterisk while streaming" is already satisfied: the projection keeps an unclosed opener as text (`project_text("*Mira") == "*Mira"`, probed; owner decision of 2026-12-04).
- **D5 — 600 stays the bold cut** (`.ProseMirror strong` at `:1001` is already 600; nothing changes). The one new prose rule: both marks on one span render 600 italic. The ghost face rules scope under the new `scene-ghost-prose` class — `GHOST_PROSE` (`:148`) is a Tailwind string, there is no `.ghost-prose` class today.
- **D6 — the read-only note verbatim** where the drafts draw it, instead of the bar, on a locked scene: `writing.workspace.editor.readOnly` — de `„Nur lesen — diese Szene ist gesperrt“` (glyphs as the draft draws them), en `Read-only — this scene is locked`, fr `Lecture seule — cette scène est verrouillée`.
- **The static row keeps the list and divider commands** (owner decision of 2026-12-04). The bullet/ordered/divider buttons (`:1080-1116`) are the lists wave's landed affordance and keep their static row.
- **Focus ring:** the tokens' focus amber — `#8F4622` light, `#F2AD73` dark (`DESIGN.md`, `dark-tokens.md`); the draft's `#743B1F` face is not ported (row 2). Keycap and caption inks ride the token inks so the axe floor holds (rows 5, 8).

- [ ] **Step 1: Rewrite the unit tests for the floating bar (failing)**

`SceneEditor.test.tsx` — replace the `describe("the formatting affordance ...")` block (`:479` ff.) with:

- `is a named toolbar that floats over a selection` — a `role="toolbar"` with the floating bar's catalog name (`writing.workspace.editor.formatting`) appears over a non-empty selection and is absent on an empty caret (jsdom cannot prove geometry — Step 3 does); the static row answers to its own name instead — `role="group"`, `writing.workspace.editor.blockFormatting` — so the two bars never share a name, and every test and leg addresses each bar by its name.
- `the toggles carry names, keycaps and pressed state` — Fett/Kursiv with `aria-pressed`, `aria-keyshortcuts`, and the keyboard-focus tooltip on `focus-visible`, composed from the existing catalog keys.
- `the pressed state follows the caret` — caret inside a marked span presses its toggle; outside, it releases.
- `a locked scene shows the note, never the bar` — `editable=false` renders the D6 note (the catalog test asserts the key exists in de/en/fr).
- `zen shows no formatting chrome in all three presets` — `showControl=false` (passed by `ZenMode`, whose preset state defaults to `paragraph`, `:146`) hides the floating bar and the static list/divider row: no `role=toolbar` and no static row for paragraph, sentence and normal; `Mod-b`/`Mod-i` still toggle.
- `the pending ghost wears the drafted faces` — `em` upright inside the italic ghost, `strong` the heavier italic, scoped by `scene-ghost-prose`.
- `the streaming ghost keeps the tolerant literal-asterisk projection` — a partial pair's opener shows as a literal `*` (no change to `GhostStreaming`).

- [ ] **Step 2: Port the control**

`SceneEditor.tsx`: replace `:1041-1118` with the RAC `Toolbar` (`react-aria-components`) positioned above the selection (selection-change driven, as the pressed state already is via `useEditorState`); the two toggles call `toggleBold`/`toggleItalic` as today. The whole formatting chrome renders only under `showControl` (default `true`): the floating bar and the static row both disappear in zen — today the static row stays visible there with enabled buttons (`canEdit = editable && splitDraft === null` at `:860`; zen passes `editable={!zenBusy}`, so outside the swap window nothing disables them), so this is a deliberate behavior change of commit 3 (the zen drafts draw no formatting — Stitch is the design authority — and the owner decided shortcuts only). `ZenMode.tsx:373` passes `showControl={false}`. The locked face renders the D6 note instead of the bar. The focus tooltip renders on `focus-visible`, as drawn. The static row keeps its list/divider commands under its own name: it drops from `role="toolbar"`/`formatting` (`:1046-1047` today) to `role="group"` with `writing.workspace.editor.blockFormatting`. Add the `scene-ghost-prose` class at `:386`. CSS in `globals.css`: the floating bar's faces (Tier 3 floating surface per `DESIGN.md` — card ground, hairline border, the tier's shadow), the D3 pressed faces on the primary token pair, the focus ring on the tokens (row 2), keycaps and the tooltip in token inks, `.ProseMirror em strong`/`.ProseMirror strong em` as 600 italic, and under `.scene-ghost-prose`: `em` upright, `strong` heavier italic (600 italic).

- [ ] **Step 3: E2E leg 5 — the control**

`app/capabilities/writing/e2e/test_editor_e2e.py`, new `test_the_floating_control_toggles_presses_and_clears_axe_in_both_themes`: type a sentence, select the middle words by keyboard (`Shift` + arrow presses so the bar's geometry is real); the floating bar appears — queried by its own name (`getByRole("toolbar")` with `writing.workspace.editor.formatting`, never by role alone: the static row answers to `Blockformatierung`) — and the placement is asserted: the selection's rect (`getSelection().getRangeAt(0).getBoundingClientRect()`) versus the bar's `boundingBox()` — the bar's bottom sits at or above the selection's top (a few pixels' tolerance) and nears it horizontally. `Control+i` toggles (pressed state visible), pointer-click `Fett` on the floating bar joins bold; `await_stored_body` carries the both-marks span (`__*…*__`, the form Task 1's unit test pins); the pressed state follows the caret to an unmarked word (both release); keyboard focus on a toggle shows the tooltip; axe passes with the bar and the tooltip visible in light, then `set_theme("dark")` and again (the `:424` leg is the pattern); a locked scene (the split panel open) shows the note and no bar; zen shows no formatting chrome in all three presets — no `role=toolbar`, no static row — and the shortcuts still save marks.

- [ ] **Step 4: Run the tests and the gates**

Run: `CI=true pnpm --dir web exec vitest run ../app/capabilities/writing/web`, `just check`, `just test-e2e-file app/capabilities/writing/e2e/test_editor_e2e.py`, then once before the review: `CI=true just verify all` (`web/` is shared — every suite). Read every output.

- [ ] **Step 5: Commit (after the task review is green)**

```bash
git add app/capabilities/writing/web/ app/capabilities/writing/e2e/test_editor_e2e.py \
  web/globals.css docs/design/stitch/gaps/2026-12-03-formatting-wave.md
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "feat(writing): float the formatting control over the selection

User-visible: A selection in the editor floats the formatting bar with
bold and italic (Ctrl+B / Ctrl+I, keycaps and the drafted focus tooltip,
the massive amber pressed face in the dark theme); a locked scene shows
the read-only note instead, the ghost's emphasis wears the drafted
pending faces, and zen shows no formatting chrome — the shortcuts keep
working. The static list/divider row carries its own name
(Blockformatierung) so the two bars never share one.

The port answers the gap ledger's rows 1, 2, 3, 5, 7, 8 and 11 and
updates them in the same commit.

Closes #1195 #1196 #1197 #1198 #1199 #1200 #1202"
```

---

## Task 3: commit 4 — the user guide (`docs`)

**Files:**
- Modify: `docs/user/guide.md` — the workspace section (`:112-146`) and the shortcuts table (`:192-200`)

- [ ] **Step 1: Write the emphasis paragraph**

In "The writing workspace", after the editor prose: emphasis works two ways — select words and press **Fett** or **Kursiv** (or `Strg+B` / `Strg+I`, `Cmd` on macOS), or type `*Wort*` / `**Wort**` and the pair converts as it is typed. A single `*` in a sentence is plain text; a literal asterisk is written `\*` when it would otherwise pair. `---` on its own line makes the house divider; a typed `***` joins in as soon as a space follows it, and pasted or imported `***` and `* * *` lines are dividers too. Stars typed into a sentence stay letters. The marks survive autosave, reload and export unchanged.

- [ ] **Step 2: Add the two shortcuts to the table**

Two rows in the `:192` table, matching its voice: `` `Strg`+`B` `` / `` `Strg`+`I` `` (`Cmd` on macOS) — toggle bold / italic on the selection in the editor.

- [ ] **Step 3: Gates and commit**

Run: `just test-docs`, `just check`. Expected: PASS (prose-only static checks).

```bash
git add docs/user/guide.md
git commit --trailer "Assisted-by: OpenCode (<model>)" -m "docs: teach the guide emphasis and the two formatting shortcuts

User-visible: The user guide explains emphasis in the editor — the
floating bar, typing *pairs*, literal asterisks and the Ctrl+B and
Ctrl+I shortcuts."
```

---

## Whole-branch review and the PR

- [ ] **Review 1 (per task).** One reviewer (`opencode-go/deepseek-v4.1-flash`, read-only) reads the task's whole diff and runs the gates the diff could change; findings are answered in one consolidated fix round, nothing deferred; after the fix, rerun only the gate the fix touched.
- [ ] **Whole-branch review.** One reviewer reads the whole branch against `main` after both `CI=true just verify all` runs went green: no second whitespace class or second projection (the reader is `app/kernel/content`, the class is `WHITESPACE`); the entity scan projects the cut tail (the prompt carries the plain-text projection, per ruling R1); the fake's marked contract is an instruction-line catalog entry whose first chunk ends mid-pair; no `_`-rule removal and no grammar revival (the supersession holds); the ADR's deferral of the stored-side maps is recorded (owner decision of 2026-12-04); the control matches the archived drafts with tokens, placement proven by the leg's bounding-box assertion; every gap row the port answers is updated in the ledger in the control's commit; the catalogs carry the same keys in de/en/fr; `docs/user/guide.md` claims nothing the control does not do.
- [ ] **Push after each green task group** so review never faces a wall of commits. One PR carries commits 2, 3 and 4 (commit 1 landed as the design PR #1203).
- [ ] **PR title** (plain sentence, not conventional): "The formatting control floats over the selection, and the scene format's reading side is finished". Body: the wave design, this plan, the supersession note (content-profiles spec as the format authority), the gap rows answered in commit 3 (1, 2, 3, 5, 7, 8, 11) and left open (4, 6, 9, 10), and the G0 statement for evidence PR 2 — the normal form plus `app.kernel.content.WHITESPACE`, the stored-side maps deferred (owner decision of 2026-12-04), the evidence plan's Task-2 precondition amended at its place to the same wording.
- [ ] **Merge order:** the owner merges, never the lead: this PR first, then evidence PR 2 (whose G0 this PR's commit 2 satisfies).

## Decisions of the owner (2026-12-04)

1. **O1 — the stored-side maps of §5.8 stay unbuilt.** Deferred to their first consumer; ADR-106 records the decision, and G0 reads the normal form plus `app.kernel.content.WHITESPACE`.
2. **O2 — the streaming ghost stays tolerant.** `scenePlainText` stays; D4's literal asterisk is already satisfied by the projection, and the parsing change stays struck.
3. **O3 — the static list/divider row stays.** The drafts draw only Fett and Kursiv on the floating bar; the row remains the lists wave's landed affordance.
4. **O4 — gap row 7's focus tooltip ships as drawn.** The control closes #1199, and leg 5's axe runs prove the tooltip and the keycaps.

## Ruling of the build session (2026-12-04)

Recorded by the coordinator during the port build; every deviation is
reported to the lead with the final report.

- **R1 — the continuation prompt carries the projection, and M4's prompt half
  is superseded.** The wave design §7.2/§7.4 (M4) pins a stored-text prompt
  tail; the tree pins the opposite: `ae11b6a0c` ("AI continuation context
  reads plain text", a shipped `User-visible:` line of the content-profiles
  wave, landed before this plan's stand `540a7644`) projects the body at
  `prompts.py:314` and `:376`, content-profiles spec §8 records the decision,
  and `test_the_prompt_reads_the_plain_text_projection` pins it. Two
  owner-approved documents conflict; the newer, landed, shipped one governs.
  Restoring markers would silently overturn shipped behavior and reach
  `prompts.py`, a file outside this commit's seam. Cost if wrong: contained —
  an owner ruling can restore M4 via `prompts.py` in a later change.
- **R2 — Task 1's leg 4 types the stars mid-sentence.** At a block start, `* `
  fires StarterKit's bullet-list input rule (the lists wave's landed,
  intended behavior for the scene-prose/2 format, which carries lists); the
  leg pins the mark-rule lookaheads the plan actually means, where they
  govern. The user guide's wording ("typed into a sentence") already matches.
