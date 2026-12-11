# Writing statistics — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The shelf's "Statistiken öffnen" opens a statistics page that shows the activity window per day and per book, over a reading that carries one series per book.

**Architecture:** `GET /api/writing/activity` keeps its six aggregate fields and gains `novels`, one dense daily series per book that reconciles with the atelier series (Task 2). Three small shell touches prepare the page (Task 3). The page is one lazy route of the writing capability, `/statistics`: a pure model (`statistics.ts`) under four section components that each read their slice of the one reply (Task 4). A Stitch round with the owner's checkpoint precedes the port (Task 1).

**Tech Stack:** Python 3.14, FastAPI, Pydantic, SQLAlchemy async, PostgreSQL; TypeScript, React, TanStack Router and Query, Vitest with Testing Library; Playwright in Python; `just`.

**Spec:** `2026-12-11-writing-statistics-design.md`, in `~/.opencode/plan` until the build session moves it to `docs/superpowers/specs/`, with this plan for `docs/superpowers/plans/`. Issue #1037.

## Global Constraints

- Lane A (`AGENTS.md`): one implementer and one reviewer per task, a whole-branch review after Task 4, and the E2E leg lands with the surface.
- Drafts before code (`ROADMAP.md:46-47`, `:182-183`): no port code, in Task 3 or Task 4, before the owner's checkpoint in Task 1, Step 8.
- No UI decision by an implementer. The harmonized draft is ported. Every line marked **⟐ checkpoint** is filled from Task 1, Step 9 before Task 4 starts.
- `ActivityRead`'s six aggregate fields keep their name, type and meaning. `days` stays 1 to 365. No migration, no new query parameter, no state in the URL.
- Invariant: on every day of the window, the books' words sum to that day's `ActivityRead.points` value.
- The daily goal is the atelier's. No per-book figure is compared with it.
- The last point of a series is today. The page never computes "today"; days end at UTC midnight on the server.
- Windows are 7, 30, 90 and 365 days, 30 by default. A window change returns to all books.
- Text in all three catalogs, sorted, same key set (`docs/_shared/CONSTRAINTS.md:24-33`). German values come verbatim from the harmonized draft; en and fr are translations.
- Generated files are never hand-edited. Run `just generate` and commit what it writes. `just check-generated` is not part of `just verify`.
- Frontend tests mock only the API client (`vi.mock("@shell/lib/api/client", …)`). Backend tests run against real Postgres. E2E writes through the real API only.
- Commits (`AGENTS.md`, Git): conventional types; `feat` carries a one-line `User-visible:`; an agent's commit ends with `Assisted-by: OpenCode (<model>)`, added with `git commit --trailer`. Never `--no-verify`, never a force push, never a piped commit, and nothing is committed before the review is green.
- One E2E stack at a time. A gate counts only when its output was read.

## Review Focus

1. A window in which every day nets zero or below (deletions only): the chart keeps a baseline and a scale, and the strip names no best day. Pinned in Task 4 by "an all-zero window…" and "a window of deletions only…".
2. A book is selected and the window then changes to one where that book has no row: the page returns to all books instead of an empty chart under the book's name. Pinned in Task 4 by "a window change returns to all books".
3. Two window switches in quick succession, 7 then 90: the figures on screen are the 90-day ones. Pinned in Task 4 by "a late answer for an earlier window never replaces the newer one".
4. The window switch fails after a good load: the error face stands for the new window, and retry asks for that same window. Pinned in Task 4 by "a failed window switch shows the error face and retries the same window".
5. A reader west of Greenwich: a day's date is that day, not the one before. Pinned in Task 3 by "renders a calendar date as that day, west of Greenwich".

---

### Task 1: The Stitch round — the harmonized draft of the statistics page

Design, no product code. The session that holds the Stitch MCP runs it with the `generate-design` skill; the owner decides at Step 8. Spec §7 and §8 are the brief.

**Files:**
- Create: `docs/design/stitch/screens/writing/<name>.webp` and `<name>.html` for eight screens, four in light and four in dark; the names come from the generation response
- Modify: `docs/design/stitch/README.md` (index rows after `:131`)
- Create: `docs/design/stitch/gaps/2026-12-11-writing-statistics.md`
- Modify: the spec (a section "Owner decisions at the checkpoint") and this plan (every **⟐ checkpoint** line)
- Modify when D8 confirms: `docs/design/system/DESIGN.md:185`

**Interfaces:**
- Produces: the eight screens Task 4 ports; decisions D1–D8 (Step 8); the gap ledger.

- [ ] **Step 1: Move the documents into the repository.** On the build branch, move the spec to `docs/superpowers/specs/2026-12-11-writing-statistics-design.md` and this plan to `docs/superpowers/plans/2026-12-11-writing-statistics-plan.md`. Move, never copy. Commit `chore(docs): add the writing statistics design and plan`.

- [ ] **Step 2: Generate the four light screens.** In Stitch project `15314899202287259920`: `generate_screen_from_text`, `modelId: GEMINI_3_8_FLASH`, `deviceType: DESKTOP`, Literary Modernism light (`assets/485a76ff0aab4fafbc1a7ccf3a1e2deb`), framed by the app's chrome (rail, top bar „Atelier / Statistiken“), German copy in the app's du-tone. Prompts are built with `enhance-prompt` from:
  1. **The page with data.** Window switch, „30 Tage“ active. Atelier strip: „3.480 Wörter“ total, „116,0 W/Tag“ mean, best day „28. September“, „9“ active days, „4“ goal-met days, today „640 Wörter“ against „Tagesziel: 750 Wörter“, streak „3 Tage“. Chart: thirty columns, the goal line with its legend, today marked, one column with the readout „28. September · 640 Wörter“. The book choice „Alle Bücher“. A table: „Dead Signal“ 1.900 Wörter, 55 %, 6 days, best 28. September; „Klang der Gezeiten“ 1.200 Wörter, 34 %, 4 days, best 21. September; „Notizenbuch“ 380 Wörter, 11 %, 2 days, best 3. September.
  2. **The empty atelier.** Empty columns, zeros in the strip, no rows, the note that the first writing day begins with the first chapter.
  3. **One book selected.** „Dead Signal“: chart and the book's figures follow, the strip unchanged, no goal line.
  4. **The phone width.** The first screen at 390 px. How 365 columns fit is this screen's decision.

- [ ] **Step 3: Generate the four dark screens.** From each light screen, `edit_screens` with the Midnight Ink ladder (`docs/design/stitch/dark-tokens.md`, asset `assets/ca5cbb89adb2439894e462d599c80ac3`), the request „GENERIERE EINE NEUE VERSION DIESES SCREENS (vollständige Neuerzeugung mit komplettem HTML-Export)“ and „Layout, Texte, Elemente und Reihenfolge exakt gleich“. A colour instruction alone is never exported.

- [ ] **Step 4: Verify the eight screens.** Take each name from the generation response (`outputComponents[].design.screens[].name`), never from a truncated answer. Download through `get_screen`, `htmlCode.name`, `download_file`. In each HTML: no distorted entity (`&amp;`), and light and dark carry the same text. Audit what the round drew beyond spec §7; each such element goes to Step 7 and the owner decides it.

- [ ] **Step 5: Archive.** Write the screens to `docs/design/stitch/screens/writing/`. Append eight index rows after `README.md:131`, in the format of `:111-131`.

- [ ] **Step 6: Check in Design Chamber.** Package the HTML locally and run `dc check` on each screen. Known findings in desktop drafts: overflow at phone width, chip contrast from 3.8:1 to 4.4:1, icon-ligature contrast. A finding the port would inherit is fixed by regenerating the screen, never by editing the archive (`README.md:50-53`).

- [ ] **Step 7: Write the gap ledger.** `docs/design/stitch/gaps/2026-12-11-writing-statistics.md`, with the header of `docs/design/stitch/gaps/2026-12-03-formatting-wave.md:1-30`: status, and an authority table of archive name, theme and screen ID. One row per module of `docs/design/stitch/screens/analysis/writing-analytics.html` that this wave leaves out — the time-of-day heatmap, words-per-hour velocity, chapter and scene distribution, sprint timer, completion prognosis, style metrics, month report, the deadline goal with its trajectory, a best streak and a routine index, the rail entry „Analytik & Metriken“ — each with its trigger (the fact that must be stored first) and its follow-up. Add a row for everything Step 4 found.

- [ ] **Step 8: Owner checkpoint.** Ask the owner and wait for:
  - **D1** the book choice: (A) a select above the chart, or (B) the table's own rows.
  - **D2** the readout: (A) on hover and focus of a column, or (B) a line that stands under the chart.
  - **D3** the narrow form: (A) an inner scroll container, or (B) fewer, aggregated columns.
  - **D4** the labels, verbatim from the draft: page title, four window buttons, the strip's figures, the chart's legend, the table's columns, the empty note.
  - **D5** a way back to the shelf: none, or the form the draft shows.
  - **D6** „Ziel anpassen“ as a link to the existing settings section, or not on this page.
  - **D7** the empty shelf keeps the door, or not.
  - **D8** the chart colour: `area-writing` is confirmed and `docs/design/system/DESIGN.md:185` gains the exception, or another token.

- [ ] **Step 9: Record.** Add "Owner decisions at the checkpoint (date)" to the spec with D1–D8. Fill every **⟐ checkpoint** line of Task 4 from them.

- [ ] **Step 10: Verify.** Run: `just test-docs` and `just check`. Expected: both exit 0.

- [ ] **Step 11: Commit.**

```bash
git add docs/design/stitch docs/design/system/DESIGN.md docs/superpowers
git commit -m "chore(docs): archive the writing statistics drafts and their gap ledger"
```

---

### Task 2: The reading gains `novels`

Waits for the approved spec, not for the checkpoint.

**Files:**
- Modify: `app/capabilities/writing/schemas.py:350-385`, `app/capabilities/writing/repository.py:607-643`, `app/capabilities/writing/service.py:404-460`, `web/lib/api/client.ts:14-15`
- Test: `app/capabilities/writing/tests/test_activity.py` (append after the last test)
- Generated: `web/lib/api/openapi.json`, `web/lib/api/schema.d.ts`

**Interfaces:**
- Consumes: nothing.
- Produces (Python): `ActivityNovel` with `novel_id: UUID`, `title: str`, `points: list[ActivityPoint]`; `ActivityRead.novels: list[ActivityNovel]`; `DailyWordsRepository.daily_totals_by_novel(self, since: date, through: date) -> dict[UUID, dict[date, int]]`.
- Produces (web): `ActivityNovel` exported from `@shell/lib/api/client`; `Activity.novels: ActivityNovel[]`.
- JSON: `novel_id` is a hyphenated UUID string, `date` is `YYYY-MM-DD`.

- [ ] **Step 1: Write the failing tests.** The comment on each `def` line is the setup: seed through the file's helpers inside `async with _client() as client:`, then read `body = await _activity(client, days=…)`.

```python
async def test_the_breakdown_sums_to_the_atelier_point_on_every_day() -> None:
    # three books. Today: first 300, second −100. Yesterday: second 450, third 50.
    # Forty days back: third 999 — outside a window of 30. days=30.
    by_novel = {entry["novel_id"]: entry for entry in body["novels"]}
    assert set(by_novel) == {first, second, third}
    for offset in range(30):
        assert (
            sum(entry["points"][offset]["words"] for entry in by_novel.values())
            == body["points"][offset]["words"]
        )
    assert [point["words"] for point in by_novel[second]["points"][-2:]] == [450, -100]
    assert [point["words"] for point in body["points"][-2:]] == [500, 200]

async def test_the_breakdown_is_dense_over_the_window_for_each_novel() -> None:
    # "Ein Band", 120 words three days back. days=7.
    assert _point_dates(body["novels"][0]) == _point_dates(body)
    assert [point["words"] for point in body["novels"][0]["points"]] == [0, 0, 0, 120, 0, 0, 0]

async def test_a_novel_without_words_in_the_window_is_absent_from_the_breakdown() -> None:
    # "Stiller Band" has its only row 60 days back; "Fleißiger Band" has 10 today. days=30.
    assert [entry["novel_id"] for entry in body["novels"]] == [writing]
    assert body["points"][-1]["words"] == 10

async def test_an_archived_novel_stays_in_the_breakdown_and_the_atelier_point() -> None:
    # "Archivierter Band", 250 words today; then PATCH {"archived_at": now} answers 200. days=7.
    assert body["points"][-1]["words"] == 250
    assert [(entry["novel_id"], entry["title"]) for entry in body["novels"]] == [(novel, "Archivierter Band")]

async def test_a_deleted_book_leaves_the_breakdown_with_its_rows() -> None:
    # "Gelöschter Band", 250 words today; then DELETE /api/writing/novels/{id} succeeds. days=7.
    assert body["novels"] == []
    assert body["points"][-1]["words"] == 0

async def test_the_breakdown_keeps_negative_nets_per_novel() -> None:
    # "Kürzungen", −120 today. days=1.
    assert body["novels"][0]["points"] == [{"date": body["points"][0]["date"], "words": -120}]
    assert body["points"][0]["words"] == -120

async def test_the_breakdown_never_counts_another_users_rows() -> None:
    # The foreign book and its 1000 words today as test_the_aggregate_never_counts_another_users_rows
    # seeds them (:389-396); "Mein" has 80 today. days=7.
    assert [(entry["novel_id"], entry["points"][-1]["words"]) for entry in body["novels"]] == [(novel, 80)]

async def test_the_breakdown_names_each_novel_by_its_current_title() -> None:
    # 20 words today; then PATCH {"title": "Neuer Titel"} answers 200. days=7.
    assert [(entry["novel_id"], entry["title"]) for entry in body["novels"]] == [(novel, "Neuer Titel")]

@pytest.mark.parametrize("days", [1, 7, 365])
async def test_the_breakdown_covers_the_requested_window(days: int) -> None:
    # "Ein Band", 5 words on the window's first day.
    assert _point_dates(body["novels"][0]) == _point_dates(body)
    assert sum(point["words"] for point in body["novels"][0]["points"]) == 5
```

- [ ] **Step 2: Run to verify the new tests fail.** Run: `just test-file app/capabilities/writing/tests/test_activity.py`. Expected: the new tests fail with `KeyError: 'novels'`; the 33 existing tests pass.

- [ ] **Step 3: Add the schema.** In `schemas.py`, between `ActivityPoint` and `ActivityRead`: `class ActivityNovel(BaseModel)` with the three fields and a docstring saying the series are dense over the window and reconcile with `ActivityRead.points` on every day. In `ActivityRead`, after `goal_remaining`: `novels: list[ActivityNovel]`, and one docstring sentence: books with a row inside the window, archived ones included, ordered by `novel_id`.

- [ ] **Step 4: Add `daily_totals_by_novel` to `DailyWordsRepository` in `repository.py`, after `daily_totals`.** One grouped query over `DailyWords.novel_id`, `DailyWords.date` and `func.sum(DailyWords.words)`, where `self.owned()` and `since <= date <= through`, grouped by novel and date. The user predicate rides the activity row, with no join through the novel, as `daily_totals` does.

- [ ] **Step 5: Extend `activity` in `service.py`.** After `points` is built:

```python
        per_novel = await self.daily_words.daily_totals_by_novel(start, today)
        titles = {novel.id: novel.title for novel in await self.novels.list(include_archived=True)}
        window = [start + timedelta(days=offset) for offset in range(days)]
        novels = [
            ActivityNovel(
                novel_id=novel_id,
                title=titles[novel_id],
                points=[ActivityPoint(date=day, words=per_novel[novel_id].get(day, 0)) for day in window],
            )
            for novel_id in sorted(per_novel)
        ]
```

  Pass `novels=novels` to `ActivityRead`. Extend the method's docstring by one sentence for `novels`.

- [ ] **Step 6: Run to verify they pass.** Run: `just test-file app/capabilities/writing/tests/test_activity.py`. Expected: all pass, the 33 existing and the new ones.

- [ ] **Step 7: Export the type and regenerate.** In `web/lib/api/client.ts` after `:15`: `export type ActivityNovel = components["schemas"]["ActivityNovel"];`. Run: `just generate`. Expected: `ActivityNovel` in `web/lib/api/schema.d.ts` and `novels` in `web/lib/api/openapi.json`. Run: `just check` and `just check-generated`. Expected: both exit 0.

- [ ] **Step 8: Commit.**

```bash
git add app/capabilities/writing web/lib/api
git commit -m "chore(writing): the activity reading returns a series per book"
```

---

### Task 3: The shell learns the page

Waits for the checkpoint: the crumb's label is the page title the draft names (D4).

**Files:**
- Modify: `web/lib/format.ts:17-23`. Test: `web/lib/format.test.ts`
- Modify: `web/components/IconRail.tsx:199-210`, `:705-708`. Test: `web/components/IconRail.test.tsx:246-284`
- Modify: `web/components/TopBar.tsx:347-353`, `:412-432`. Test: `web/components/TopBar.test.tsx:170-187`
- Modify: `web/i18n/de.json`, `en.json`, `fr.json` (one key), and whatever `just generate` writes for them

**Interfaces:**
- Produces: `formatDay(value: string, options?: Intl.DateTimeFormatOptions): string` from `@shell/lib/format`; the shelf door with `aria-current="page"` on `/statistics`; the crumb „Atelier / Statistiken“ on `/statistics`, from the shell key `shell.topbar.statistics`.

**3a. The formatter**

- [ ] **Step 1: Write the failing test.** In `format.test.ts`: `formatDay` in the import, `afterAll` and `beforeAll` in the vitest import, and

```ts
describe("formatDay", () => {
  const originalTz = process.env.TZ;
  beforeAll(() => {
    process.env.TZ = "America/Los_Angeles";
  });
  afterAll(() => {
    if (originalTz === undefined) delete process.env.TZ;
    else process.env.TZ = originalTz;
  });

  it("renders a calendar date as that day, west of Greenwich", () => {
    // The precondition that makes this test mean something: a bare parse
    // reads the string as UTC midnight and lands on the day before.
    expect(new Date("2026-12-11").getDate()).toBe(10);
    applyLocale("en");
    expect(formatDay("2026-12-11", { day: "numeric", month: "short" })).toBe("Dec 11");
    expect(formatDay("2026-01-01", { day: "numeric", month: "short" })).toBe("Jan 1");
  });
});
```

- [ ] **Step 2: Run to verify it fails.** Run: `pnpm --dir web exec vitest run format.test`. Expected: FAIL, `formatDay` is not a function.

- [ ] **Step 3: Implement `formatDay` in `web/lib/format.ts`, after `formatDate`.** The string names a day, not an instant.

```ts
export function formatDay(value: string, options?: Intl.DateTimeFormatOptions): string {
  const [year, month, day] = value.split("-").map(Number);
  return new Intl.DateTimeFormat(formattingLocale(), { ...options, timeZone: "UTC" }).format(
    new Date(Date.UTC(year, month - 1, day)),
  );
}
```

- [ ] **Step 4: Run to verify it passes.** Run: `pnpm --dir web exec vitest run format.test`. Expected: PASS. If the precondition line fails, the timezone pin did not take effect in this worker: report it and keep the line.

**3b. The rail**

- [ ] **Step 5: Write the failing test.** In `IconRail.test.tsx`: a `statisticsRoute` beside `aiRulesRoute` (`:246-255`), the same shape at `/statistics`, listed in `renderRail` (`:269-282`). Then

```ts
it("the shelf door marks the statistics page as the writing area (#1037)", async () => {
  renderRail("/statistics");
  const current = await screen.findByRole("link", { name: de["shell.nav.shelf"] });
  expect(current.getAttribute("aria-current")).toBe("page");
  expect(current.getAttribute("href")).toBe("/");
  expect(
    screen.getByRole("link", { name: de["shell.nav.settings"] }).getAttribute("aria-current"),
  ).toBeNull();
});
```

- [ ] **Step 6: Run to verify it fails.** Run: `pnpm --dir web exec vitest run IconRail.test`. Expected: FAIL, `aria-current` is `null`.

- [ ] **Step 7: Implement in `IconRail.tsx`.** Beside `settingsActive` (`:202-210`): `const statisticsActive = useRouterState({ select: (state) => state.matches.some((match) => match.routeId === "/statistics") });`, with a comment naming #1037. At `:705-708`, the shelf entry is current when `statisticsActive || pathname === entry.to`; the settings and plain entries stay as they are.

- [ ] **Step 8: Run to verify it passes.** Run: `pnpm --dir web exec vitest run IconRail.test`. Expected: PASS.

**3c. The crumb**

- [ ] **Step 9: Add the shell key** `shell.topbar.statistics` to `web/i18n/de.json`, `en.json` and `fr.json`, in sorted position: de „Statistiken“, en „Statistics“, fr „Statistiques“. The value is the page title D4 names; if the draft titles the page differently, the three values follow.

- [ ] **Step 10: Write the failing test.** In `TopBar.test.tsx`: a `statisticsRoute` beside `settingsRoute`, a test route at `/statistics` whose component renders the marker text `statistics`, listed in `renderTopBar` (`:172-178`). Then

```ts
it("reads Atelier / Statistiken on the statistics page (#1037)", async () => {
  renderTopBar("/statistics");
  await screen.findByText("statistics");
  expect(screen.getByText(de["shell.topbar.statistics"])).toBeTruthy();
  expect(screen.queryByText(de["shell.topbar.shelf"])).toBeNull();
});
```

- [ ] **Step 11: Run to verify it fails.** Run: `pnpm --dir web exec vitest run TopBar.test`. Expected: FAIL, the crumb reads „Bücherregal“.

- [ ] **Step 12: Implement in `TopBar.tsx`.** After `:353`: `const statisticsFace = !bookFace && pathname === "/statistics";`, with a comment that the shelf's face would name the wrong place. In the breadcrumb, a branch between the settings face (`:412-421`) and the shelf fallback (`:422-431`), shaped like the settings branch and ending in `{t("shell.topbar.statistics")}`.

- [ ] **Step 13: Run to verify it passes.** Run: `pnpm --dir web exec vitest run TopBar.test`. Expected: PASS.

- [ ] **Step 14: Regenerate and gate.** Run: `just generate`, `just check`, `just check-generated`, `pnpm --dir web exec vitest run format.test IconRail.test TopBar.test`. Expected: all exit 0.

- [ ] **Step 15: Commit.** `git status` names everything `just generate` wrote; add it.

```bash
git add web/lib/format.ts web/lib/format.test.ts web/components web/i18n web/lib/generated
git commit -m "chore(web): the shell knows the writing statistics page"
```

---

### Task 4: The surface — route, page, door, E2E leg, record

Waits for the checkpoint: every **⟐ checkpoint** line is filled first (Task 1, Step 9).

**Files:**
- Create: `app/capabilities/writing/web/statistics.ts` (test `statistics.test.ts`); `StatisticsPage.tsx`, `StatisticsWindowSwitch.tsx`, `StatisticsStrip.tsx`, `StatisticsChart.tsx`, `StatisticsBooks.tsx` (test `StatisticsPage.test.tsx`)
- Modify: `routes.tsx:10-17`, `:65-73` (test `routes.test.tsx:32-37`); `ShelfBanner.tsx:28-29`, `:159`, `:236-250`; `ShelfPage.tsx:119`, `:369` (tests `ShelfBanner.test.tsx:44-64`, `:98-104`, `:188-197`, `:364-368`; `ShelfPage.test.tsx:575-583`)
- Modify: `app/capabilities/writing/web/i18n/de.json`, `en.json`, `fr.json`
- Create: `app/capabilities/writing/web/help/en/statistics.md`
- Modify: `app/capabilities/writing/e2e/helpers.py:173-178`, `app/capabilities/writing/e2e/test_mobile_e2e.py`. Create: `app/capabilities/writing/e2e/test_statistics_e2e.py`
- Modify: `docs/features/INDEX.md:195`; `docs/design/stitch/gaps/2026-11-15-shelf.md:72`, `:98-105`, `:162-170`; `docs/user/guide.md:130`
- Generated: whatever `just generate` writes

**Interfaces:**
- Consumes: `Activity.novels` (Task 2); `formatDay` (Task 3); the eight screens and D1–D8 (Task 1).
- Produces, the pure model in `statistics.ts` (no React, no i18n, no requests):

```ts
export const WINDOWS = [7, 30, 90, 365] as const;
export type WindowDays = (typeof WINDOWS)[number];
export type Scale = { zero: number; unit: number };
export function scale(points: readonly ActivityPoint[], height: number, goal?: number | null): Scale;
export type Column = { day: string; words: number; x: number; y: number; width: number; height: number; today: boolean };
export function columns(points: readonly ActivityPoint[], box: { width: number; height: number; gap: number }, goal?: number | null): Column[];
export function goalY(scale: Scale, goal: number): number;
export type AtelierFigures = { total: number; meanPerDay: number; bestDay: ActivityPoint | null; activeDays: number; goalMetDays: number | null };
export function atelierFigures(points: readonly ActivityPoint[], goal: number | null): AtelierFigures;
export type BookRow = { novelId: string; title: string; total: number; share: number | null; activeDays: number; bestDay: ActivityPoint | null };
export function bookRows(novels: readonly ActivityNovel[], atelierTotal: number): BookRow[];
export function seriesFor(activity: Activity, novelId: string | null): readonly ActivityPoint[];
```

- Produces, the markup the tests read: a column `data-day="YYYY-MM-DD" data-words="<net>"`, the last one also `data-today="true"`; the goal line `data-goal-line`; the readout `data-readout`; the chart `role="img"` with `aria-label` `writing.statistics.chart.label` and `tabIndex={0}`; the strip a `<dl data-atelier-strip>` of `dt` label and `dd` value; the table a `<table>` whose `<caption>` is `writing.statistics.books.label`; the window buttons carry `aria-pressed`.

**4a. The model**

- [ ] **Step 1: Write the failing tests** in `statistics.test.ts`. `points(words)` maps each number to `{ date: "2026-12-" + two-digit index, words }`.

```ts
const MIXED = points([0, 25, 50, -25]);
const BOX = { width: 46, height: 83, gap: 2 };

it("scales around one baseline, places every day, marks the last as today, lays a negative net below the line", () => {
  expect(scale(MIXED, 83)).toEqual({ zero: 54, unit: 1 });
  expect(columns(MIXED, BOX)).toEqual([
    { day: "2026-12-01", words: 0, x: 0, width: 10, y: 54, height: 0, today: false },
    { day: "2026-12-02", words: 25, x: 12, width: 10, y: 29, height: 25, today: false },
    { day: "2026-12-03", words: 50, x: 24, width: 10, y: 4, height: 50, today: false },
    { day: "2026-12-04", words: -25, x: 36, width: 10, y: 54, height: 25, today: true },
  ]);
});

it("an all-zero window keeps a baseline at the bottom and no scale", () => {
  expect(scale(points([0, 0, 0]), 58)).toEqual({ zero: 54, unit: 0 });
  expect(columns(points([0, 0, 0]), { ...BOX, height: 58 }).map((c) => [c.y, c.height])).toEqual([[54, 0], [54, 0], [54, 0]]);
});

it("a window of deletions only scales below the baseline", () => {
  expect(scale(points([-10, -40, -20]), 58)).toEqual({ zero: 4, unit: 1.25 });
});

it("the goal line lies inside the chart and takes part in the scale", () => {
  expect(goalY(scale(points([0, 0, 0]), 58, 50), 50)).toBe(4);
});

it("one day fills the box, 365 days still get a column each", () => {
  expect(columns(points([30]), BOX)[0]).toMatchObject({ x: 0, width: 46, today: true });
  expect(columns(points(Array<number>(365).fill(3)), { width: 730, height: 58, gap: 0 })).toHaveLength(365);
});
```

  Geometry: a 4-unit pad at the top and the bottom; `top` is the greatest of 0, the nets and the goal; `bottom` the least of 0 and the nets; `unit` is `(height - 8) / (top - bottom)`, or 0 when `top === bottom`; `zero` is `4 + top × unit`, or `height - 4` when `top === bottom`; a column's `y` is `zero - max(words, 0) × unit`, its `height` `|words| × unit`, its `width` `(box.width - (n - 1) × gap) / n` and its `x` `index × (width + gap)`.

```ts
const WEEK = points([0, 300, -100, 0, 450, 50, 200]);
const DEAD = novel("11111111-1111-4111-8111-111111111111", "Dead Signal", [600, 0, 0, 0, 0, 0, 0]);
const KLANG = novel("22222222-2222-4222-8222-222222222222", "Klang der Gezeiten", [0, 0, 0, 0, 300, 0, 0]);
const NOTES = novel("33333333-3333-4333-8333-333333333333", "Notizenbuch", [0, 0, 0, 0, 0, 100, 0]);

it("derives the atelier figures from the window's series, with the server's one-decimal mean", () => {
  expect(atelierFigures(WEEK, 200)).toEqual({ total: 900, meanPerDay: 128.6, bestDay: WEEK[4], activeDays: 5, goalMetDays: 3 });
});

it("counts no goal-met day without a goal and names no best day when nothing is net positive", () => {
  expect(atelierFigures(WEEK, null).goalMetDays).toBeNull();
  expect(atelierFigures(points([0, -5, -20]), 100)).toEqual({ total: -25, meanPerDay: -8.3, bestDay: null, activeDays: 2, goalMetDays: 0 });
});

it("matches the reading's weekly average on the thirty-day window", () => {
  const month = points(Array<number>(30).fill(0).map((_, index) => (index === 29 ? 100 : 0)));
  expect(atelierFigures(month, null).meanPerDay).toBe(3.3);
});

it("orders the books by window total and shares the atelier total", () => {
  const [first, second, third] = bookRows([NOTES, KLANG, DEAD], 1000);
  expect([first.total, second.total, third.total]).toEqual([600, 300, 100]);
  expect([first.share, second.share, third.share]).toEqual([60, 30, 10]);
  expect([first.title, first.activeDays, first.bestDay?.words]).toEqual(["Dead Signal", 1, 600]);
});

it("withholds the share when it would mislead", () => {
  expect(bookRows([DEAD], 0)[0].share).toBeNull();
  expect(bookRows([novel("44444444-4444-4444-8444-444444444444", "Kürzungen", [0, -50, 0, 0, 0, 0, 0])], 40)[0].share).toBeNull();
});

it("reads the atelier's series for all books and the book's own for one", () => {
  const activity = row(WEEK, [DEAD], 200);
  expect(seriesFor(activity, null)).toBe(WEEK);
  expect(seriesFor(activity, DEAD.novel_id)).toBe(DEAD.points);
  expect(seriesFor(activity, "55555555-5555-4555-8555-555555555555")).toEqual([]);
});
```

  `novel(id, title, words)` builds an `ActivityNovel`; `row(points, novels, goal, weeklyAverage = 128.6)` an `Activity` with streak 3, today's words from the last point, the goal fields derived from `goal` as the reading derives them, and that `weekly_average`. Rules: `meanPerDay` is `Math.round(total * 10 / points.length) / 10`, the server's `round(sum / days, 1)`; `bestDay` is the first day with the greatest net when that net is above zero, else `null`; an active day has a net that is not zero; `share` is percent with one decimal, only when the atelier total is above zero and the book's total is not below zero, else `null`; ties in `bookRows` go by title.

- [ ] **Step 2: Run to verify they fail.** Run: `pnpm --dir web exec vitest run statistics.test`. Expected: FAIL, the module is not found.

- [ ] **Step 3: Implement `statistics.ts`** with the signatures above and the rules beside the tests.

- [ ] **Step 4: Run to verify they pass.** Run: `pnpm --dir web exec vitest run statistics.test`. Expected: PASS.

**4b. The route**

- [ ] **Step 5: Write the failing tests.** In `routes.test.tsx`: `vi.mock("./StatisticsPage", () => ({ StatisticsPage: () => <p>statistics placeholder</p> }))` after `:37`, and

```ts
describe("the /statistics gate", () => {
  it("redirects an unconfigured instance to the welcome at /setup", async () => {
    scriptStatus(async () => reply.get("/api/setup/status", 200, { complete: false }));
    const router = renderTree("/statistics");
    expect(await screen.findByRole("heading", { level: 1, name: t("setup.welcome.heroTitle") })).toBeTruthy();
    expect(router.state.location.pathname).toBe("/setup");
    expect(screen.queryByText("statistics placeholder")).toBeNull();
  });

  it("shows the statistics page once setup is complete", async () => {
    scriptStatus(async () => reply.get("/api/setup/status", 200, { complete: true }));
    renderTree("/statistics");
    expect(await screen.findByText("statistics placeholder")).toBeTruthy();
  });
});
```

- [ ] **Step 6: Run to verify they fail.** Run: `pnpm --dir web exec vitest run routes.test`. Expected: FAIL, the path is not matched.

- [ ] **Step 7: Add the route in `routes.tsx`.** A lazy `StatisticsPage` like `ShelfPage` (`:10-13`). `statisticsRoute`: `createRoute` under `rootRoute` at `/statistics`, the `beforeLoad` gate of `novelRoute` (`:58-61`), `component: StatisticsPage`. `export const routes = [homeRoute, novelRoute, statisticsRoute] as const;`.

- [ ] **Step 8: Run to verify they pass.** Run: `pnpm --dir web exec vitest run routes.test`. Expected: PASS.

**4c. The catalogs**

- [ ] **Step 9: Add the keys** to all three capability catalogs, sorted as plain strings (`window.30`, `window.365`, `window.7`, `window.90`, then `window.label`). German verbatim from the draft (D4); en and fr translated.

| Keys | Name |
| --- | --- |
| `writing.statistics.title` | the page's heading and tab title |
| `writing.statistics.window.label`, `.window.7`, `.window.30`, `.window.90`, `.window.365` | the switch's group and its four buttons |
| `writing.statistics.strip.label`, `.total`, `.meanPerDay`, `.bestDay`, `.activeDays`, `.goalMetDays`, `.streak` | the atelier strip |
| `writing.statistics.chart.label` (with `{days}`; names the window, the net and the UTC day boundary, as `writing.shelf.banner.sparkline` does), `.goalLine`, `.readout` | the chart |
| `writing.statistics.books.label`, `.title`, `.total`, `.share`, `.activeDays`, `.bestDay`, `.all`, `.empty`, `.shareUnavailable` | the table |
| `writing.statistics.books.pick` | the choice's name (D1-A) |
| `writing.statistics.strip.adjustGoal` | the goal link's label (D6) |

  The error face and today's goal block reuse the banner's keys: `writing.shelf.banner.error.title`, `.body`, `writing.shelf.error.retry`, `.retrying`, `writing.shelf.banner.dailyGoal`, `.dailyMet`, `.dailyRemaining`, `.noGoal`.

**4d. The page**

- [ ] **Step 10: Write the failing tests** in `StatisticsPage.test.tsx`. Harness as `ShelfBanner.test.tsx:14-42` and `:98-125`: only the API client is mocked, `applyLocale("de")`, `navigator` stubbed `de-DE`. One `api.GET` implementation in `beforeEach` answers `/api/writing/activity` for the window asked (`init?.params?.query?.days ?? 30`) from three controls the tests set: `answers: Record<number, Activity>`; `held: Record<number, Promise<Activity>>`, a window whose answer waits; `refused: number[]`, windows answered with `failed(path)`, a 500 reply built as the banner's error family builds it (`ShelfBanner.test.tsx:376-433`). Helpers: `renderPage()`, `pick(days)` (clicks `t("writing.statistics.window." + days)`), `shows(label, value)` (waits until the figure reads `value`), `figure(label)` (the `dd` after the `dt` with that text), `strip()`, `chart()`, `readout()`, `dayColumns()`, `column(day)`, `table()`, `zeros(days, words = 0)`, `late` (`{ promise, resolve }`), and the model tests' `points`, `novel`, `row(points, novels, goal, weeklyAverage = 128.6)`.

```ts
it("asks for the window the reader picks", async () => {
  renderPage();
  await screen.findByRole("heading", { level: 1, name: de["writing.statistics.title"] });
  pick(7);
  await waitFor(() => expect(api.GET).toHaveBeenCalledWith("/api/writing/activity", { params: { query: { days: 7 } } }));
});

it("the strip reads the window's series and the reading's current figures", async () => {
  answers = { 7: row(WEEK, [DEAD], 200) };
  renderPage();
  pick(7);
  await shows(de["writing.statistics.strip.total"], "900");
  expect(figure(de["writing.statistics.strip.meanPerDay"])).toBe("128,6");
  expect(figure(de["writing.statistics.strip.activeDays"])).toBe("5");
  expect(figure(de["writing.statistics.strip.goalMetDays"])).toBe("3");
  expect(figure(de["writing.statistics.strip.streak"])).toBe("3");
  expect(figure(de["writing.statistics.strip.bestDay"])).toContain(formatDay("2026-12-05", { day: "numeric", month: "long" }));
  expect(strip().textContent).toContain(de["writing.shelf.banner.dailyMet"]);
});

it("the chart names its window, marks today, keeps a zero day visible and a negative day below the line", async () => {
  answers = { 7: row(WEEK, [DEAD], 200) };
  renderPage();
  pick(7);
  await waitFor(() => expect(dayColumns()).toHaveLength(7));
  expect(chart().getAttribute("aria-label")).toBe(t("writing.statistics.chart.label", { days: 7 }));
  expect(column("2026-12-07").getAttribute("data-today")).toBe("true");
  expect(column("2026-12-03").getAttribute("data-words")).toBe("-100");
  expect(Number(column("2026-12-01").querySelector("rect")?.getAttribute("height"))).toBeGreaterThan(0);
  expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(1);
});

it("without a goal the goal figures are absent, not zero", async () => {
  answers = { 7: row(WEEK, [], null) };
  renderPage();
  pick(7);
  await waitFor(() => expect(dayColumns()).toHaveLength(7));
  expect(strip().textContent).not.toContain(de["writing.statistics.strip.goalMetDays"]);
  expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(0);
});

it("a window's figures never wear another window's label, and the streak does not move", async () => {
  answers = { 30: row(points(zeros(30)), [], 200), 90: row(points(zeros(90, 11)), [], 200) };
  renderPage();
  pick(90);
  await shows(de["writing.statistics.strip.total"], "990");
  expect(dayColumns()).toHaveLength(90);
  expect(figure(de["writing.statistics.strip.streak"])).toBe("3");
});

it("the thirty-day mean is the reading's weekly average", async () => {
  answers = { 30: row(points(zeros(30).map((_, index) => (index === 29 ? 100 : 0))), [], null, 3.3) };
  renderPage();
  await shows(de["writing.statistics.strip.meanPerDay"], "3,3");
});

it("a late answer for an earlier window never replaces the newer one", async () => {
  answers = { 30: row(points(zeros(30)), [], 200), 90: row(points(zeros(90, 11)), [], 200) };
  held = { 7: late.promise };
  renderPage();
  await shows(de["writing.statistics.strip.total"], "0");
  pick(7);
  pick(90);
  late.resolve(row(WEEK, [], 200));
  await act(async () => {});
  expect(figure(de["writing.statistics.strip.total"])).toBe("990");
  expect(dayColumns()).toHaveLength(90);
});

it("a failed window switch shows the error face and retries the same window", async () => {
  answers = { 30: row(points(zeros(30)), [], null), 7: row(WEEK, [], null) };
  refused = [7];
  renderPage();
  await shows(de["writing.statistics.strip.total"], "0");
  pick(7);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.getByText(de["writing.shelf.banner.error.title"])).toBeTruthy();
  expect(dayColumns()).toHaveLength(0);
  refused = [];
  fireEvent.click(screen.getByRole("button", { name: de["writing.shelf.error.retry"] }));
  await waitFor(() => expect(dayColumns()).toHaveLength(7));
});

it("selecting a book narrows the chart and not the strip", async () => {
  answers = { 7: row(WEEK, [DEAD], 200) };
  renderPage();
  pick(7);
  await shows(de["writing.statistics.strip.total"], "900");
  fireEvent.change(screen.getByRole("combobox", { name: de["writing.statistics.books.pick"] }), { target: { value: DEAD.novel_id } });
  await waitFor(() => expect(column("2026-12-07").getAttribute("data-words")).toBe("0"));
  expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(0);
  expect(table().textContent).toContain("600");
  expect(figure(de["writing.statistics.strip.total"])).toBe("900");
});

it("a window change returns to all books", async () => {
  answers = { 7: row(WEEK, [DEAD], 200), 30: row(points(zeros(30).map((_, i) => (i === 29 ? 40 : 0))), [DEAD30], 200) };
  renderPage();
  pick(7);
  await shows(de["writing.statistics.strip.total"], "900");
  // choose DEAD as in the test above: the goal line is gone
  expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(0);
  pick(30);
  await waitFor(() => expect(dayColumns()).toHaveLength(30));
  expect(column("2026-12-30").getAttribute("data-words")).toBe("40");
  expect(document.querySelectorAll("[data-goal-line]")).toHaveLength(1);
});

it("the readout names the focused and the hovered day", async () => {
  answers = { 7: row(WEEK, [], 200) };
  renderPage();
  pick(7);
  await waitFor(() => expect(dayColumns()).toHaveLength(7));
  fireEvent.keyDown(chart(), { key: "ArrowLeft" });
  expect(readout().textContent).toContain(formatDay("2026-12-06", { day: "numeric", month: "long" }));
  expect(readout().textContent).toContain("50");
  fireEvent.mouseOver(column("2026-12-03"));
  expect(readout().textContent).toContain(formatDay("2026-12-03", { day: "numeric", month: "long" }));
  expect(readout().textContent).toContain(formatNumber(-100));
});

it("the strip links to the settings where the goal is set", async () => {
  answers = { 30: row(points(zeros(30)), [], 200) };
  renderPage();
  await shows(de["writing.statistics.strip.total"], "0");
  expect(screen.getByRole("link", { name: de["writing.statistics.strip.adjustGoal"] }).getAttribute("href")).toBe("/settings");
});

it("the loading face shows no figure", async () => {
  held = { 30: new Promise(() => {}) };
  renderPage();
  await act(async () => {});
  expect(strip()).toBeNull();
  expect(dayColumns()).toHaveLength(0);
});

it("a fresh atelier shows an honest zero window", async () => {
  answers = { 30: row(points(zeros(30)), [], null) };
  renderPage();
  await shows(de["writing.statistics.strip.total"], "0");
  expect(screen.getByText(de["writing.statistics.books.empty"])).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});
```

  `DEAD30` is `DEAD` with thirty points, all zero; the book's last day nets zero, hence `"0"`. The best day of `WEEK` is its fifth point.

- [ ] **Step 11: Run to verify they fail.** Run: `pnpm --dir web exec vitest run StatisticsPage.test`. Expected: FAIL, the module is not found.

- [ ] **Step 12: Build the page from the eight screens.** `StatisticsPage` is the route component: `useActivityQuery(days)`; the state `days: WindowDays` (30) and `novelId: string | null` (null); a window change sets `days` and `novelId` to null together; `usePageTitle(t("writing.statistics.title"))`; the three faces after `ShelfBanner.tsx` (`Bone` while loading, the error face with retry, the page). The sections:
  - `StatisticsWindowSwitch({ days, onPick })`: four buttons with `aria-pressed`, in a group named `window.label`.
  - `StatisticsStrip({ points, activity })`: the `dl`; then today's goal block in the banner's copy, through `goalState` and `todayState` from `./activity`, a link labelled `strip.adjustGoal` to `/settings` beside it (D6), and the streak figure labelled independent of the window (D4).
  - `StatisticsChart({ series, goal, days })`: `columns`, `scale` and `goalY` on the draft's box; `goal` is null unless a goal is set and all books are shown; one tab stop; ArrowLeft and ArrowRight move the focused day, Home and End jump; the readout starts on today; a zero day gets the draft's visible tick; the marks wear `area-writing` (D8); the card is clamped inside the chart on a narrow viewport. The readout is a card at the focused or hovered column (D2-A).
  - `StatisticsBooks({ novels, atelierTotal, novelId, onSelect })`: the choice and the table. The choice is a select above the chart (D1-A), labelled `books.pick`, with `books.all` as its first option. The narrow form is an inner scroll container (D3-A): the columns keep the draft's box inside a horizontally scrolling chart region, and the page itself never overflows. No way back of its own (D5). The strip carries „Ziel anpassen“ as a link to `/settings` (D6).

- [ ] **Step 13: Run to verify they pass.** Run: `pnpm --dir web exec vitest run StatisticsPage.test`. Expected: PASS.

**4e. The door**

- [ ] **Step 14: Turn the pinned tests around.** In `ShelfBanner.test.tsx`: delete `STATUS_NOTE`, `FUTURE_PROMISE` and the describe block at `:44-64`; wrap `renderBanner()` (`:98-104`) in a memory router under `rootRoute`, as `ShelfPage.test.tsx:47-51` and `:288-296` do; replace the test at `:188-197` and the loading assertion at `:364-368` with

```ts
const door = () => screen.getByRole("link", { name: de["writing.shelf.banner.stats"] });

it("the statistics door is a link to the statistics page", async () => {
  renderBanner();
  await screen.findByText(goalHeading());
  expect(door().getAttribute("href")).toBe("/statistics");
  expect(document.getElementById("banner-note")).toBeNull();
});

it("the door stays a link on the loading face and on the error face", async () => {
  // activityAnswer takes the failing answer the error family builds (:376-433)
  renderBanner();
  expect(door().getAttribute("href")).toBe("/statistics");
  await screen.findByRole("alert");
  expect(door().getAttribute("href")).toBe("/statistics");
});
```

  In `ShelfPage.test.tsx:575-583`: replace the last assertion and its comment with `expect(screen.getByRole("link", { name: de["writing.shelf.banner.stats"] }).getAttribute("href")).toBe("/statistics");`.

- [ ] **Step 15: Run to verify they fail.** Run: `pnpm --dir web exec vitest run ShelfBanner.test ShelfPage.test`. Expected: FAIL, the door is a disabled button.

- [ ] **Step 16: Rebuild the door in `ShelfBanner.tsx`.** The button at `:238-245` becomes `<Link to="/statistics">` with the label `writing.shelf.banner.stats`, styled as the shelf draft's enabled button (`docs/design/stitch/screens/library/shelf.html:393-395`) with the banner's `FOCUS` ring. Delete the note at `:236-237` and `:248-250`, the `noteId` prop (`:159`) and its uses, and rewrite the header comment at `:28-29`. In `ShelfPage.tsx`: delete `bannerNoteId` (`:119`) and mount `<ShelfBanner />` (`:369`). Remove `writing.shelf.banner.statsNote` from all three catalogs.

- [ ] **Step 17: Run to verify they pass.** Run: `pnpm --dir web exec vitest run ShelfBanner.test ShelfPage.test`. Expected: PASS.

**4f. Help and guide**

- [ ] **Step 18: Write the help topic** `app/capabilities/writing/web/help/en/statistics.md`, in the shape of `en/bookshelf.md:1-15`: frontmatter `topic: statistics`, `title: Writing statistics`, `surfaces: [help-centre, writing-statistics]`, `order: 15`. The body says, in four short paragraphs: **Open Statistics** in the activity banner opens the page; the chart shows each day's net words for 7, 30, 90 or 365 days, an empty bar for a day without writing, a bar below the line for a day that removed more than it added, the last bar is today and days end at UTC midnight; the figures above the chart are the window's total, mean per day, best day, active days and, with a daily goal, the goal-met days, beside today's words and the current streak, which do not change with the window; the table lists each book with words in the window, and choosing a book narrows the chart and that book's figures while the figures above stay and the goal line steps aside, because the daily goal is the atelier's. It ends: the daily goal is set in **Settings**.

- [ ] **Step 19: Write the user-guide section** `## Writing statistics` in `docs/user/guide.md`, before `:130`, in the voice of „The bookshelf“ (`:103-128`): **Open Statistics** in the activity banner opens the statistics page; one bar per day for 7, 30, 90 or 365 days; the window's total, mean per day, best day and active days; per book the window total, share, active days and best day; choosing a book narrows the chart and that book's figures while the atelier-wide figures stay; the daily goal is atelier-wide, so its line appears only with all books shown; days end at UTC midnight, as on the banner.

**4g. The E2E leg**

- [ ] **Step 20: Extend the helper.** In `app/capabilities/writing/e2e/helpers.py:173-178`: `def get_activity(days: int | None = None) -> dict[str, Any]:`, sending `params={"days": days}` only when `days` is not `None`, so the default ask stays bare.

- [ ] **Step 21: Write the leg** `app/capabilities/writing/e2e/test_statistics_e2e.py`: function style, `pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]`, `BASE = WEB_URL`, the fixtures of `e2e/conftest.py`, and the imports of `test_shelf_e2e.py:60-69`. Its docstring: the leg compares the page with the reading and with the ledger and hard-codes no figure, because a row stamped today is yesterday after UTC midnight. Helpers: `_goto(page)`, `_column(page, day)` for `[data-day='<day>']`, `_figure(page, label)` for the `dd` after the `dt` with that text, `_number(value)` as `f"{value:,}".replace(",", ".")`, `_decimal(value)` as `f"{value:.1f}".replace(".", ",")`. Every test ends in `assert_accessible(page)`.

```python
def test_the_door_opens_the_statistics_page(page: Page, installed: Stack) -> None:
    page.goto(f"{BASE}/")
    door = page.get_by_role("link", name=t("writing.shelf.banner.stats"))
    expect(door).to_be_enabled()
    door.click()
    expect(page).to_have_url(f"{BASE}/statistics")
    expect(page.get_by_role("heading", level=1, name=t("writing.statistics.title"))).to_be_visible()
    expect(page.get_by_role("link", name=t("shell.nav.shelf"))).to_have_attribute("aria-current", "page")
    expect(page.get_by_text(t("shell.topbar.statistics"), exact=True)).to_be_visible()
    assert_page_fits(page)
    assert_accessible(page)


def test_the_page_shows_each_books_words_as_the_ledger_keeps_them(page: Page, installed: Stack) -> None:
    # FIRST gets 150 words today through write_scene, SECOND 210.
    _goto(page)
    by_novel = {entry["novel_id"]: entry for entry in get_activity()["novels"]}
    ledger = rows(DATABASE, "SELECT novel_id::text, SUM(words) FROM daily_words GROUP BY novel_id ORDER BY novel_id")
    assert ledger == [(key, value["points"][-1]["words"]) for key, value in sorted(by_novel.items())]
    table = page.get_by_role("table", name=t("writing.statistics.books.label"))
    for title, words in ((FIRST, 150), (SECOND, 210)):
        expect(table.get_by_role("row", name=re.compile(title))).to_contain_text(_number(words))
    today = get_activity()["points"][-1]
    expect(_column(page, today["date"])).to_have_attribute("data-words", str(today["words"]))


def test_the_window_switch_shows_the_window_it_names(page: Page, installed: Stack) -> None:
    # FIRST gets 150 words today.
    _goto(page)
    for days in (7, 365):
        page.get_by_role("button", name=t(f"writing.statistics.window.{days}"), exact=True).click()
        aggregate = get_activity(days=days)
        expect(page.locator("[data-day]")).to_have_count(days)
        expect(_column(page, aggregate["points"][-1]["date"])).to_have_attribute(
            "data-words", str(aggregate["points"][-1]["words"])
        )
        expect(_figure(page, t("writing.statistics.strip.meanPerDay"))).to_have_text(
            _decimal(aggregate["weekly_average"])
        )
        expect(_figure(page, t("writing.statistics.strip.total"))).to_have_text(
            _number(sum(point["words"] for point in aggregate["points"]))
        )
    assert_accessible(page)
```

  Five more tests, in the same shape:

```python
def test_choosing_a_book_narrows_the_chart_and_not_the_strip(page: Page, installed: Stack) -> None:
    # Two books as above. The strip's inner_text() is read before the choice.
    page.get_by_role("combobox", name=t("writing.statistics.books.pick")).select_option(label=FIRST)
    # then: today's column carries the book's last point from the reading; [data-goal-line] count 0; the strip's text is unchanged.

def test_the_goal_line_follows_the_ateliers_goal(page: Page, installed: Stack) -> None:
    # set_daily_goal(500) and a reload: one [data-goal-line] and the legend t("writing.statistics.chart.goalLine") visible.
    # set_daily_goal(None) and a reload: none.

def test_the_page_opens_directly_and_needs_setup(page: Page, uninstalled: Stack) -> None:
    # /statistics lands on /setup with the heading t("setup.welcome.heroTitle").

def test_a_fresh_atelier_shows_an_honest_zero_window(page: Page, installed: Stack) -> None:
    # Thirty columns, the window total reads "0", t("writing.statistics.books.empty") is visible, no goal line.

def test_a_failed_reading_shows_the_error_face_and_recovers(page: Page, installed: Stack) -> None:
    # page.route("**/api/writing/activity", …) fulfils a 500: the alert and t("writing.shelf.banner.error.title")
    # stand and no column exists. page.unroute, click t("writing.shelf.error.retry"): thirty columns.
```

- [ ] **Step 22: Run the leg.** Run: `just test-e2e-file app/capabilities/writing/e2e/test_statistics_e2e.py`. Expected: 8 passed. Read the output.

- [ ] **Step 23: Add the phone leg** to `test_mobile_e2e.py`, after `:248`:

```python
@pytest.mark.parametrize("width", [360, 390])
def test_the_statistics_page_fits_a_phone(page: Page, installed: Stack, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{BASE}/statistics")
    expect(page.get_by_role("heading", name=t("writing.statistics.title"))).to_be_visible()
    assert_page_fits(page)
    page.get_by_role("button", name=t("writing.statistics.window.365"), exact=True).click()
    expect(page.locator("[data-day]")).to_have_count(365)
    assert_page_fits(page)
    assert_accessible(page)
```

- [ ] **Step 24: Run the touched legs.** Run: `just test-e2e-file app/capabilities/writing/e2e/test_mobile_e2e.py app/capabilities/writing/e2e/test_shelf_e2e.py`. Expected: all pass. Read the output.

**4h. The record**

- [ ] **Step 25: Set the inventory row.** `docs/features/INDEX.md:195` becomes `| Writing activity (STATS-001) | Words per day and per book, streaks, against the goal — the statistics page | `live` | `1` |`.

- [ ] **Step 26: Close gap row 6.** In `docs/design/stitch/gaps/2026-11-15-shelf.md`, rewrite row 6 (`:72`) as resolved, in the form row 4 (`:70`) uses for #919: the door is a link to `/statistics`, #1037, the note is gone. At `:98-105`, row 6 leaves the feature gaps. Under "What is not a placeholder" (`:162-170`), add the statistics door as a link to `/statistics` (#1037). D7 keeps the door on the empty shelf, so the empty face's sentence stands.

- [ ] **Step 27: Regenerate and gate.** Run: `just generate`, `just check`, `just check-generated`, `pnpm --dir web exec vitest run statistics.test StatisticsPage.test routes.test ShelfBanner.test ShelfPage.test`. Expected: all exit 0.

- [ ] **Step 28: The branch's one full gate.** Run: `just verify`. `web/` is a shared prefix (`scripts/affected.py:43-55`), so all seven E2E suites run. Expected: exit 0. Read the output. Not repeated for a small fix.

- [ ] **Step 29: Commit.**

```bash
git add app/capabilities/writing docs/features/INDEX.md docs/design/stitch/gaps/2026-11-15-shelf.md docs/user web/lib/generated
git commit -m "feat(writing): open the statistics door on a real statistics page" -m "User-visible: \"Statistiken öffnen\" on the shelf opens a statistics page with a per-day chart, the window's figures and a breakdown per book for 7, 30, 90 or 365 days." -m "Closes #1037"
```

---

After Task 4: the whole-branch review against `REVIEW.md`, the reviewer running the whole existing test modules. Push after every green task. The owner merges.