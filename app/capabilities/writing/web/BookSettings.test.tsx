// @vitest-environment jsdom
/**
 * The book-settings dialog (W4 Task 19; the atelier retired W7 Task 4) —
 * the round's dedicated `workspace-book-settings` draft ported onto the
 * shell's tokens: four sections (book & metadata, status & target, the
 * wizard's AI family, series), the explicit Speichern (the diff alone
 * rides the wire), the dirty-state rule the tree dialogs established, and
 * the modal discipline now shared through @shell/ui/modalKeys (#895).
 *
 * The fields read the REAL rows (novel + series — the settings row left
 * with the atelier section), the save round-trips through the novel PATCH
 * alone, the series create lands inline and selects itself, and the
 * inheritance notes tell the two scopes apart: this surface edits this book's
 * overrides, new books inherit the atelier standard. The profile's home is
 * /settings: the retired atelier section's door routes there at the profile
 * section's address, held while edits stand like every close path.
 */
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { useCallback, useState, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Novel, Series } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { BookSettings } from "./BookSettings";
import * as bookSettingsModel from "./bookSettings";
import {
  formatGoalInput,
  genresFromNovel,
  joinGenresWithRest,
  parseVolume,
  parseWordGoal,
} from "./bookSettings";
import { TARGET_WORDS_MAX } from "./newBook";

const api = apiMock();

/** The status a write mock answered at `index`, asserting it returned (not threw). */
async function returnedStatus(mock: typeof api.PATCH, index = 0): Promise<number> {
  const result = mock.mock.results[index];
  expect(result?.type).toBe("return");
  return ((await result!.value) as { response: Response }).response.status;
}

/** The repo's plain assertions (no jest-dom): the input's value and the
 *  radio's checked state read through the DOM's own faces; a radio card's
 *  visible text sits on the label that wraps the native input. */
function inputValue(el: HTMLElement): string {
  return (el as HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement).value;
}

function checked(el: HTMLElement): string | null {
  // A native radio carries its state on the input; a switch button (role="switch") on aria-checked.
  return el instanceof HTMLInputElement ? String(el.checked) : el.getAttribute("aria-checked");
}

function faceText(el: HTMLElement): string | null {
  return el.closest("label")?.textContent ?? null;
}

const NOVEL_ID = "11111111-1111-1111-1111-111111111111";

function novelRow(overrides: Partial<Novel> = {}): Novel {
  return {
    id: NOVEL_ID,
    title: "Dead Signal",
    genre: "Science Fiction & Speculative, Mystery & Noir",
    blurb: "Die Sensorenbatterie der Station Erebus schwieg seit drei Tagen.",
    author: "H. Calder",
    language: "de",
    chapter_count: 2,
    word_count: 15620,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-14T10:00:00Z",
    last_exported_at: null,
    status: "draft",
    series_id: "se2",
    series_title: "Tiefsee-Chroniken",
    series_volume: 1,
    archived_at: null,
    target_words: 65000,
    author_typology: "plantser",
    dramatic_form: "three-act",
    ai_role: "coautor",
    canon_strictness: 3,
    inherit_series_voice: true,
    ...overrides,
  };
}

const SERIES: Series[] = [
  {
    id: "se1",
    title: "Erebus-Expeditionen",
    description: null,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-01T10:00:00Z",
    volume_count: 0,
    canon_count: 0,
  },
  {
    id: "se2",
    title: "Tiefsee-Chroniken",
    description: null,
    created_at: "2026-11-02T10:00:00Z",
    updated_at: "2026-11-02T10:00:00Z",
    volume_count: 1,
    canon_count: 0,
  },
];

/** The opener the dialog returns focus to — the harness owns the open
 *  state the page owns: a close unmounts the dialog. The memory router
 *  carries a stub /settings face, so the profile door's landing is
 *  observable (path and hash). */
function renderWithOpener(makeUi: (openerId: string, onClose: () => void) => ReactNode) {
  function Harness() {
    const [open, setOpen] = useState(true);
    const close = useCallback(() => setOpen(false), []);
    return (
      <div>
        <button type="button" id="opener">
          opener
        </button>
        {open && makeUi("opener", close)}
      </div>
    );
  }
  const rootRoute = createRootRoute({
    component: () => (
      <>
        <Harness />
        <Outlet />
      </>
    ),
  });
  const settingsRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: "/settings",
    component: () => <p>settings</p>,
  });
  const seriesRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: "/series/$seriesId",
    component: () => <p>series canvas</p>,
  });
  const router = createRouter({
    routeTree: rootRoute.addChildren([settingsRoute, seriesRoute]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

function mockReads(series: Series[] = SERIES) {
  // No /api/settings ask: the settings row left with the atelier section —
  // a read here would be the retired surface's corpse.
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/writing/series") return reply.get("/api/writing/series", 200, series);
    throw new Error(`unexpected GET: ${path}`);
  });
}

/** The live harness (#1360): the page's novel read is a stateful prop on
 *  the mounted dialog, so a refetch landing after a save is exactly the
 *  workspace's re-render — a new `novel` object, the same form state. */
function renderLive(novel: Novel) {
  mockReads();
  const live = { setNovel: (_row: Novel) => {} };
  function Harness() {
    const [row, setRow] = useState(novel);
    live.setNovel = setRow;
    return <BookSettings novel={row} openerId="live-opener" onClose={() => {}} />;
  }
  const rootRoute = createRootRoute({ component: Harness });
  const seriesRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: "/series/$seriesId",
    component: () => <p>series canvas</p>,
  });
  const router = createRouter({
    routeTree: rootRoute.addChildren([seriesRoute]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return live;
}

async function openDialog(novel: Novel = novelRow()) {
  mockReads();
  const router = renderWithOpener((openerId, onClose) => <BookSettings novel={novel} openerId={openerId} onClose={onClose} />);
  await screen.findByLabelText(catalogText(de, "writing.settings.titleLabel"));
  return router;
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("the pure model", () => {
  it("parseWordGoal reads the locale's separators and the column's bounds", () => {
    expect(parseWordGoal("65.000")).toBe(65000);
    expect(parseWordGoal("65,000")).toBe(65000);
    expect(parseWordGoal("65 000")).toBe(65000);
    expect(parseWordGoal("70000")).toBe(70000);
    expect(parseWordGoal("")).toBeNull();
    expect(parseWordGoal("   ")).toBeNull();
    expect(parseWordGoal("0")).toBe("invalid");
    expect(parseWordGoal("-5")).toBe("invalid");
    expect(parseWordGoal("abc")).toBe("invalid");
    expect(parseWordGoal(String(TARGET_WORDS_MAX))).toBe(TARGET_WORDS_MAX);
    expect(parseWordGoal(String(TARGET_WORDS_MAX + 1))).toBe("invalid");
  });

  it("formatGoalInput opens on the grouped figure, the unset on empty", () => {
    expect(formatGoalInput(65000)).toBe("65.000");
    expect(formatGoalInput(null)).toBe("");
  });

  it("the genre pills round-trip the joined string without losing free text", () => {
    const { pills, rest } = genresFromNovel("Science Fiction & Speculative, Mystery & Noir");
    expect(pills).toEqual(["Science Fiction & Speculative", "Mystery & Noir"]);
    expect(rest).toBe("");
    expect(joinGenresWithRest(pills, rest)).toBe("Science Fiction & Speculative, Mystery & Noir");

    const custom = genresFromNovel("Mystery & Noir, Eigene Gattung");
    expect(custom.pills).toEqual(["Mystery & Noir"]);
    expect(custom.rest).toBe("Eigene Gattung");
    expect(joinGenresWithRest(custom.pills, custom.rest)).toBe("Mystery & Noir, Eigene Gattung");
    expect(joinGenresWithRest([], "")).toBeNull();
    expect(genresFromNovel(null)).toEqual({ pills: [], rest: "" });
  });

  it("the title-based series lookup is retired — the id binds the link", () => {
    expect("seriesIdForTitle" in bookSettingsModel).toBe(false);
  });

  it("parseVolume counts from one, empty is the unset, the column's ceiling holds", () => {
    expect(parseVolume("1")).toBe(1);
    expect(parseVolume("12")).toBe(12);
    expect(parseVolume("")).toBeNull();
    expect(parseVolume("0")).toBe("invalid");
    expect(parseVolume("I")).toBe("invalid");
    expect(parseVolume("2147483647")).toBe(2147483647);
    expect(parseVolume("2147483648")).toBe("invalid");
  });
});

describe("the fields read the real rows", () => {
  it("opens on the novel's metadata and the wizard answers — no settings row ask", async () => {
    await openDialog();
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")))).toBe("Dead Signal");
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.authorLabel")))).toBe("H. Calder");
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.blurbLabel")))).toBe(
      "Die Sensorenbatterie der Station Erebus schwieg seit drei Tagen.",
    );
    // The draft's grouped figure — the input opens on the locale's face.
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.targetLabel")))).toBe("65.000");

    // The settings row left with the atelier section (W7): the dialog asks
    // the series list alone — a settings read here would be the corpse.
    const asked = api.GET.mock.calls.map((call) => call[0]);
    expect(asked).toEqual(["/api/writing/series"]);

    // The retired section's door stands in its place: the note names the
    // profile's home, the action carries the walk.
    expect(screen.getByText(catalogText(de, "writing.settings.profileDoor.note"))).toBeTruthy();
    expect(
      screen.getByRole("button", { name: catalogText(de, "writing.settings.profileDoor.action") }),
    ).toBeTruthy();

    // The segments and radio families read the stored answers.
    expect(checked(screen.getByRole("radio", { name: "Entwurf" }))).toBe("true");
    expect(checked(screen.getByRole("radio", { name: "DE" }))).toBe("true");
    expect(checked(screen.getByRole("radio", { name: "Plantser" }))).toBe("true");
    expect(checked(screen.getByRole("radio", { name: catalogText(de, "writing.settings.roleCoautorLabel") }))).toBe("true");
    expect(inputValue(screen.getByRole("slider", { name: catalogText(de, "writing.settings.canonLabel") }))).toBe("3");
    expect(screen.getByText(catalogText(de, "writing.settings.canonBadgeNamed").replace("{n}", "3").replace("{name}", catalogText(de, "writing.settings.canonBalanced")))).toBeTruthy();

    // The genre pills: the two known parts selected, the rest offered.
    const scifi = screen.getByRole("button", { name: catalogText(de, "writing.shelf.dialog.genre.scifi") });
    expect(scifi.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: catalogText(de, "writing.shelf.dialog.genre.mystery") }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: catalogText(de, "writing.shelf.dialog.genre.historical") }).getAttribute("aria-pressed")).toBe("false");

    // The series select carries the link and the volume.
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.seriesLabel")))).toBe("se2");
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.volumeLabel")))).toBe("1");

    // The progress line is the book's own count against its target.
    expect(screen.getByText(catalogText(de, "writing.settings.targetWritten").replace("{count, number}", "15.620"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.settings.targetPercent").replace("{percent}", "24"))).toBeTruthy();

    // The header chip names the book; the footer note stands verbatim.
    expect(screen.getByText(catalogText(de, "writing.settings.inheritance"))).toBeTruthy();
  });

  it("the manuscript segment offers the registry's languages in its order", async () => {
    await openDialog();
    const segment = screen.getByRole("radiogroup", { name: catalogText(de, "writing.settings.languageLabel") });
    const options = within(segment).getAllByRole("radio");
    expect(options.map(faceText)).toEqual(["DE", "EN", "FR"]);
  });

  it("shows a stored language outside the list as its own selected option", async () => {
    await openDialog(novelRow({ language: "ja" }));
    const segment = screen.getByRole("radiogroup", { name: catalogText(de, "writing.settings.languageLabel") });
    const options = within(segment).getAllByRole("radio");
    expect(options.map(faceText)).toEqual(["DE", "EN", "FR", "JA"]);
    expect(options.map(checked)).toEqual([
      "false",
      "false",
      "false",
      "true",
    ]);
    expect(options.map((option) => option.tabIndex)).toEqual([-1, -1, -1, 0]);

    // A pristine save carries no language: the stored tag is not a change.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("a listed language replaces a stored tag outside the list", async () => {
    await openDialog(novelRow({ language: "ja" }));
    const segment = screen.getByRole("radiogroup", { name: catalogText(de, "writing.settings.languageLabel") });
    fireEvent.click(within(segment).getByRole("radio", { name: "DE" }));

    expect(checked(within(segment).getByRole("radio", { name: "DE" }))).toBe("true");
    expect(within(segment).queryByRole("radio", { name: "JA" })).toBeNull();
  });

  it("names a long stored tag whole while its label truncates in the cell", async () => {
    await openDialog(novelRow({ language: "zh-Hans-CN" }));
    const segment = screen.getByRole("radiogroup", { name: catalogText(de, "writing.settings.languageLabel") });
    const option = within(segment).getByRole("radio", { name: "ZH-HANS-CN" });
    expect(faceText(option)).toBe("ZH-HANS-CN");
    expect(option.closest("label")?.getAttribute("title")).toBe("ZH-HANS-CN");
  });


  it("binds the series link by series_id across a rename, and opens the canvas", async () => {
    // The joined title is stale ("Ehemaliger Name" names no listed series):
    // only the id binds the link — the retired title lookup would unlink.
    const router = await openDialog(novelRow({ series_title: "Ehemaliger Name" }));
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.seriesLabel")))).toBe("se2");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.series.open") }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/series/se2"));
  });
  it("holds the canvas door while the draft stands dirty — like every close path", async () => {
    await openDialog();
    const door = () =>
      screen.getByRole("button", { name: catalogText(de, "writing.series.open") }) as HTMLButtonElement;
    // Clean, the door stands open.
    expect(door().disabled).toBe(false);
    // A typed draft holds it: leaving here would discard the edit, so the
    // door answers like the dialog's dirty hold — disabled, never a
    // silent close.
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")), {
      target: { value: "Dead Signal II" },
    });
    expect(door().disabled).toBe(true);
    // Returning the draft to pristine releases the door again.
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")), {
      target: { value: "Dead Signal" },
    });
    expect(door().disabled).toBe(false);
  });

  it("an unset book keeps the honest neutrals — no goal, no status, no series", async () => {
    await openDialog(
      novelRow({
        status: null,
        target_words: null,
        series_id: null,
        series_title: null,
        series_volume: null,
        author_typology: null,
        dramatic_form: null,
        ai_role: null,
        canon_strictness: null,
        language: null,
        genre: null,
        author: null,
      }),
    );
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.targetLabel")))).toBe("");
    expect(screen.getByText(catalogText(de, "writing.shelf.noTarget"))).toBeTruthy();
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.seriesLabel")))).toBe("");
    expect(checked(screen.getByRole("radio", { name: "Entwurf" }))).toBe("false");
    expect(screen.getByText(catalogText(de, "writing.settings.canonUnset"))).toBeTruthy();
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.formLabel")))).toBe("");
  });
});

describe("the save round-trip", () => {
  it("carries the novel diff alone — untouched fields never ride the wire", async () => {
    await openDialog();
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow()), { params: { path: { novel_id: NOVEL_ID } }, body: { title: "Dead Signal II", target_words: 70000, status: "revision" } }),
    );
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")), { target: { value: "Dead Signal II" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.targetLabel")), { target: { value: "70.000" } });
    fireEvent.click(screen.getByRole("radio", { name: "Überarbeitung" }));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));

    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({
      title: "Dead Signal II",
      target_words: 70000,
      status: "revision",
    });
    expect(await returnedStatus(api.PATCH)).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("the save carries the novel diff alone — no settings write rides this surface", async () => {
    await openDialog();
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow()), { params: { path: { novel_id: NOVEL_ID } }, body: { title: "Dead Signal II" } }),
    );
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")), { target: { value: "Dead Signal II" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));

    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ title: "Dead Signal II" });
    // The settings PATCH left with the atelier section (W7): the profile's
    // home is /settings, and no second write family stands here.
    expect(api.PATCH.mock.calls.every((call) => call[0] !== "/api/settings")).toBe(true);
    expect(await returnedStatus(api.PATCH)).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("a cleared target carries null — the honest unset, not a zero", async () => {
    await openDialog();
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow({ target_words: null })), { params: { path: { novel_id: NOVEL_ID } }, body: { target_words: null } }),
    );
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.targetLabel")), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));

    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ target_words: null });
    expect(api.PATCH.mock.calls.every((call) => call[0] !== "/api/settings")).toBe(true);
    expect(await returnedStatus(api.PATCH)).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("an empty author clears to null on the book's level", async () => {
    await openDialog();
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow({ author: null })), { params: { path: { novel_id: NOVEL_ID } }, body: { author: null } }),
    );
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.authorLabel")), { target: { value: "  " } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ author: null });
    expect(await returnedStatus(api.PATCH)).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("a pristine save closes without a wire ask", async () => {
    await openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("the wizard answers ride the patch when changed", async () => {
    await openDialog();
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow({ author_typology: "plotter", ai_role: "lektor", canon_strictness: 5, dramatic_form: "five-act" })), { params: { path: { novel_id: NOVEL_ID } }, body: { author_typology: "plotter", ai_role: "lektor", canon_strictness: 5, dramatic_form: "five-act" } }),
    );
    fireEvent.click(screen.getByRole("radio", { name: "Plotter" }));
    fireEvent.click(screen.getByRole("radio", { name: catalogText(de, "writing.settings.roleLektorLabel") }));
    fireEvent.change(screen.getByRole("slider", { name: catalogText(de, "writing.settings.canonLabel") }), { target: { value: "5" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.formLabel")), { target: { value: "five-act" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));

    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({
      author_typology: "plotter",
      ai_role: "lektor",
      canon_strictness: 5,
      dramatic_form: "five-act",
    });
    expect(await returnedStatus(api.PATCH)).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("shows an out-of-vocabulary stored form so it is visible and clearable", async () => {
    await openDialog(novelRow({ dramatic_form: "opera-cycle" }));
    const select = screen.getByLabelText(catalogText(de, "writing.settings.formLabel"));
    expect(inputValue(select)).toBe("opera-cycle");
    expect(
      screen.getByRole("option", {
        name: catalogText(de, "writing.settings.formCustom").replace("{form}", "opera-cycle"),
      }),
    ).toBeTruthy();

    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow({ dramatic_form: null })), { params: { path: { novel_id: NOVEL_ID } }, body: { dramatic_form: null } }),
    );
    fireEvent.change(select, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ dramatic_form: null });
    expect(await returnedStatus(api.PATCH)).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("a refetch landing mid-draft never rides the save — only the typed diff", async () => {
    const live = renderLive(novelRow());
    await screen.findByLabelText(catalogText(de, "writing.settings.titleLabel"));
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.authorLabel")), {
      target: { value: "Eigene Feder" },
    });

    // The workspace's refetch lands while the draft stands dirty: the row's
    // `status` moves to revision, the form does not adopt it.
    act(() => {
      live.setNovel(novelRow({ status: "revision" }));
    });
    expect(checked(screen.getByRole("radio", { name: "Entwurf" }))).toBe("true");

    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow({ author: "Eigene Feder" })), { params: { path: { novel_id: NOVEL_ID } }, body: { author: "Eigene Feder" } }),
    );
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}");
    // The PATCH carries the writer's one change alone: the arriving status
    // is not reverted into the diff, and no unchanged field rides along.
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ author: "Eigene Feder" });
    expect(await returnedStatus(api.PATCH)).toBe(200);
    expect(screen.queryByText(catalogText(de, "writing.settings.error"))).toBeNull();
  });
});

describe("the series section", () => {
  it("creates a series inline and selects it — the link rides the save", async () => {
    await openDialog();
    api.POST.mockImplementationOnce(
      strictReply(reply.post("/api/writing/series", 201, { id: "se3", title: "Neue Chroniken", description: null, created_at: "2026-11-18T10:00:00Z", updated_at: "2026-11-18T10:00:00Z", volume_count: 0, canon_count: 0 }), { body: { title: "Neue Chroniken" } }),
    );
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow({ series_id: "se3" })), { params: { path: { novel_id: NOVEL_ID } }, body: { series_id: "se3" } }),
    );
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.settings.seriesCreate") }));
    const nameInput = screen.getByLabelText(catalogText(de, "writing.settings.seriesCreateLabel"));
    fireEvent.change(nameInput, { target: { value: "Neue Chroniken" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.settings.seriesCreateConfirm") }));

    await waitFor(() => expect(api.POST).toHaveBeenCalledTimes(1));
    expect(api.POST.mock.calls[0]![0]).toBe("/api/writing/series");
    expect(api.POST.mock.calls[0]![1].body).toEqual({ title: "Neue Chroniken" });
    expect(await returnedStatus(api.POST)).toBe(201);
    // The fresh row is selected at once; the list refetch carries it.
    await waitFor(() => expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.seriesLabel")))).toBe("se3"));

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ series_id: "se3" });
    expect(await returnedStatus(api.PATCH)).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("linking another series carries the id and the volume together", async () => {
    await openDialog();
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow({ series_id: "se1", series_volume: 3 })), { params: { path: { novel_id: NOVEL_ID } }, body: { series_id: "se1", series_volume: 3 } }),
    );
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.seriesLabel")), { target: { value: "se1" } });
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.volumeLabel")), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ series_id: "se1", series_volume: 3 });
    expect(await returnedStatus(api.PATCH)).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("unlinking takes the volume with it — the number belongs to the link", async () => {
    await openDialog();
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow({ series_id: null, series_volume: null })), { params: { path: { novel_id: NOVEL_ID } }, body: { series_id: null, series_volume: null } }),
    );
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.seriesLabel")), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ series_id: null, series_volume: null });
    expect(await returnedStatus(api.PATCH)).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("names the blockers when the unlink refuses with a canon 409", async () => {
    await openDialog();
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 409, { detail: "novel still references series canon", canon_count: 2, blockers: [{ novel_id: NOVEL_ID, count: 2, overlay_count: 1, relation_count: 1 }] }), { params: { path: { novel_id: NOVEL_ID } }, body: { series_id: null, series_volume: null } }),
    );
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.seriesLabel")), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    expect(
      await screen.findByText(
        "Lösen noch nicht möglich: Dieses Buch verweist noch mit 2 Verweisen auf den Reihen-Kanon. Entferne zuerst die Band-Fassungen und Relationen dorthin.",
      ),
    ).toBeTruthy();
    // The generic line does not stand beside the named blockers, and the
    // dialog stays open with every answer kept.
    expect(screen.queryByText(catalogText(de, "writing.settings.error"))).toBeNull();
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.seriesLabel")))).toBe("");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ series_id: null, series_volume: null });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(409);
  });

  it("the series-voice switch rides the save only when it moves", async () => {
    await openDialog(novelRow({ inherit_series_voice: false }));
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow({ inherit_series_voice: true })), { params: { path: { novel_id: NOVEL_ID } }, body: { inherit_series_voice: true } }),
    );
    const toggle = screen.getByRole("switch", {
      name: catalogText(de, "writing.settings.inheritSeriesVoice"),
    });
    expect(checked(toggle)).toBe("false");
    fireEvent.click(toggle);
    expect(checked(toggle)).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/novels/{novel_id}");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ inherit_series_voice: true });
    expect(await returnedStatus(api.PATCH)).toBe(200);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("a standalone book's series-voice switch rests disabled", async () => {
    await openDialog(novelRow({ series_id: null, series_volume: null, series_title: null }));
    const toggle = screen.getByRole("switch", {
      name: catalogText(de, "writing.settings.inheritSeriesVoice"),
    }) as HTMLButtonElement;
    expect(toggle.disabled).toBe(true);
    expect(
      screen.getByText(catalogText(de, "writing.settings.inheritSeriesVoiceStandalone")),
    ).toBeTruthy();
  });

  it("a duplicate name answers with its own note — the link stands unchanged", async () => {
    await openDialog();
    api.POST.mockImplementationOnce(
      strictReply(reply.post("/api/writing/series", 409, { detail: "duplicate series title" }), { body: { title: "Tiefsee-Chroniken" } }),
    );
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.settings.seriesCreate") }));
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.seriesCreateLabel")), {
      target: { value: "Tiefsee-Chroniken" },
    });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.settings.seriesCreateConfirm") }));
    expect(await screen.findByText(catalogText(de, "writing.settings.seriesDuplicate"))).toBeTruthy();
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.seriesLabel")))).toBe("se2");
    expect(api.POST.mock.calls[0]![1].body).toEqual({ title: "Tiefsee-Chroniken" });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(409);
  });

  it("Speichern waits for the inline create — one write family at a time", async () => {
    await openDialog();
    // The node reference stays valid while its label flips to the busy
    // face — the guard is the disabled state, not the name.
    const save = screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }) as HTMLButtonElement;
    const created = reply.post("/api/writing/series", 201, {
      id: "se3",
      title: "Neue Chroniken",
      description: null,
      created_at: "2026-11-18T10:00:00Z",
      updated_at: "2026-11-18T10:00:00Z",
      volume_count: 0,
      canon_count: 0,
    });
    const strictCreate = strictReply(created, { body: { title: "Neue Chroniken" } });
    let settleCreate: () => void = () => {};
    api.POST.mockImplementationOnce((path: string, init?: unknown) => {
      const answer = strictCreate(path, init);
      return new Promise((resolve) => {
        settleCreate = () => resolve(answer);
      });
    });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.settings.seriesCreate") }));
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.seriesCreateLabel")), {
      target: { value: "Neue Chroniken" },
    });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.settings.seriesCreateConfirm") }));
    await waitFor(() => expect(save.disabled).toBe(true));
    settleCreate();
    await waitFor(() => expect(save.disabled).toBe(false));
    expect(api.POST.mock.results[0]?.type).toBe("return");
    const delivered = await (api.POST.mock.results[0]?.value as Promise<{ response: Response }>);
    expect(delivered).toBe(created);
    expect(delivered.response.status).toBe(201);
  });
});

describe("the refusals stay client-side before the wire", () => {
  it("an empty title is refused by name — no PATCH runs", async () => {
    await openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")), { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    expect(await screen.findByText(catalogText(de, "writing.settings.titleRequired"))).toBeTruthy();
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("a goal outside the bounds is refused — the field names itself", async () => {
    await openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.targetLabel")), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    expect(await screen.findByText(catalogText(de, "writing.settings.targetInvalid"))).toBeTruthy();
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("a volume without a number is refused", async () => {
    await openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.volumeLabel")), { target: { value: "I" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    expect(await screen.findByText(catalogText(de, "writing.settings.volumeInvalid"))).toBeTruthy();
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("a volume beyond the column's ceiling is refused before the wire", async () => {
    await openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.volumeLabel")), { target: { value: "2147483648" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    expect(await screen.findByText(catalogText(de, "writing.settings.volumeInvalid"))).toBeTruthy();
    expect(api.PATCH).not.toHaveBeenCalled();
  });

  it("a refused volume names its error beside the field (D8)", async () => {
    await openDialog();
    const field = screen.getByLabelText(catalogText(de, "writing.settings.volumeLabel"));
    fireEvent.change(field, { target: { value: "I" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    expect(await screen.findByText(catalogText(de, "writing.settings.volumeInvalid"))).toBeTruthy();
    expect(field.getAttribute("aria-invalid")).toBe("true");
    const ids = (field.getAttribute("aria-describedby") ?? "").split(" ");
    expect(ids.some((id) => document.getElementById(id)?.textContent === catalogText(de, "writing.settings.volumeInvalid"))).toBe(true);
  });

  it("a refused target names its hint and its error together (D8)", async () => {
    await openDialog();
    const field = screen.getByLabelText(catalogText(de, "writing.settings.targetLabel"));
    fireEvent.change(field, { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    expect(await screen.findByText(catalogText(de, "writing.settings.targetInvalid"))).toBeTruthy();
    expect(field.getAttribute("aria-invalid")).toBe("true");
    const ids = (field.getAttribute("aria-describedby") ?? "").split(" ");
    expect(ids.some((id) => document.getElementById(id)?.textContent === catalogText(de, "writing.settings.targetNote"))).toBe(true);
    expect(ids.some((id) => document.getElementById(id)?.textContent === catalogText(de, "writing.settings.targetInvalid"))).toBe(true);
  });

  it("the author field names its hint (D8)", async () => {
    await openDialog();
    const field = screen.getByLabelText(catalogText(de, "writing.settings.authorLabel"));
    const ids = (field.getAttribute("aria-describedby") ?? "").split(" ");
    expect(ids.some((id) => document.getElementById(id)?.textContent === catalogText(de, "writing.settings.authorNote"))).toBe(true);
  });
});

describe("a refused save keeps the answers", () => {
  it("the error line stands, the retry re-runs the very ask", async () => {
    await openDialog();
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 422, { detail: "refused" }), { params: { path: { novel_id: NOVEL_ID } }, body: { title: "Neu" } }),
    ).mockImplementationOnce(
      strictReply(reply.patch("/api/writing/novels/{novel_id}", 200, novelRow({ title: "Neu" })), { params: { path: { novel_id: NOVEL_ID } }, body: { title: "Neu" } }),
    );
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")), { target: { value: "Neu" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));

    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.settings.error"))).toBeTruthy();
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")))).toBe("Neu");
    expect(screen.queryByRole("dialog")).not.toBeNull();
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ title: "Neu" });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(422);

    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.shelf.error.retry") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.PATCH).toHaveBeenCalledTimes(2);
    expect(api.PATCH.mock.calls[1]![1].body).toEqual({ title: "Neu" });
    expect(api.PATCH.mock.results[1]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[1]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(200);
  });
});

describe("the modal discipline", () => {
  it("focus lands on the title field; every close returns it to the opener", async () => {
    await openDialog();
    expect(document.activeElement).toBe(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "opener" })));
  });

  it("Tab wraps inside the panel at both ends", async () => {
    await openDialog();
    const panel = screen.getByRole("dialog");
    const focusables = Array.from(
      panel.querySelectorAll<HTMLElement>(
        'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
      ),
    );
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    expect(last).toBeDefined();
    last!.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(first);
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(last);
  });

  it("arrow keys cycle the segmented radios and focus follows", async () => {
    await openDialog();
    const draft = screen.getByRole("radio", { name: "Entwurf" });
    expect(checked(draft)).toBe("true");
    fireEvent.keyDown(draft, { key: "ArrowRight" });
    const revision = screen.getByRole("radio", { name: "Überarbeitung" });
    expect(checked(revision)).toBe("true");
    expect(document.activeElement).toBe(revision);
  });

  it("pristine: Escape and the scrim close; dirty: both are held and the cross waits", async () => {
    await openDialog();
    // The scrim is the dismissal surface, not a control of its own.
    const scrim = screen.getByRole("dialog").parentElement as HTMLElement;
    expect(scrim.className).toContain("bg-scrim");
    expect(scrim.getAttribute("role")).toBe("presentation");
    // Pristine — Escape closes.
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    // Reopen dirty — Escape holds, the scrim holds, Fertig is unavailable.
    await openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")), { target: { value: "Anders" } });
    // The region is mounted (the announcement needs it) but silent and
    // spacing-free until the press.
    const silent = screen.getByTestId("modal-hold");
    expect(silent.className).toContain("sr-only");
    expect(silent.parentElement?.className).not.toContain("pt-");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeNull();
    // The held key names its reason in the dialog itself (#1024), on the
    // panel's fixed axis: a writer deep in the sections still sees it, so
    // the notice must not live inside the scrolling body.
    const hold = screen.getByTestId("modal-hold");
    expect(hold.textContent).toBe(catalogText(de, "shell.modal.dirtyHold"));
    expect(hold.closest(".overflow-y-auto")).toBeNull();
    // The wrapper pads only horizontally and the sentence brings its own top
    // margin once visible: the dirty-but-silent region took no height.
    expect(hold.parentElement?.className).not.toContain("pt-");
    expect(hold.className).not.toContain("sr-only");
    expect(hold.className).toContain("mt-3");
    const done = screen.getByRole("button", { name: `${catalogText(de, "writing.settings.close")} (${catalogText(de, "writing.workspace.crud.close")})` });
    expect(done.hasAttribute("disabled")).toBe(true);
    // Abbrechen still answers — the named discard.
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("a returned field is pristine again — the comparison, not a latch", async () => {
    await openDialog();
    const title = screen.getByLabelText(catalogText(de, "writing.settings.titleLabel"));
    fireEvent.change(title, { target: { value: "Anders" } });
    fireEvent.change(title, { target: { value: "Dead Signal" } });
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("the dialog is labelled and modal, the radio families are groups", async () => {
    await openDialog();
    const panel = screen.getByRole("dialog");
    expect(panel.getAttribute("aria-modal")).toBe("true");
    expect(panel.getAttribute("aria-labelledby")).toBeTruthy();
    expect(screen.getByRole("radiogroup", { name: catalogText(de, "writing.settings.statusLabel") })).toBeTruthy();
    expect(screen.getByRole("radiogroup", { name: catalogText(de, "writing.settings.languageLabel") })).toBeTruthy();
    expect(screen.getByRole("radiogroup", { name: catalogText(de, "writing.settings.typologyLabel") })).toBeTruthy();
    expect(screen.getByRole("radiogroup", { name: catalogText(de, "writing.settings.roleLabel") })).toBeTruthy();
  });
});

describe("the profile's door (W7)", () => {
  it("the atelier's fields are gone — the dialog's textboxes are the book's own", async () => {
    await openDialog();
    // The retired section left no corpse: title, author, target and volume
    // are the dialog's only text inputs (the blurb is the textarea).
    const textboxes = screen.getByRole("dialog").querySelectorAll("input[type=text]");
    expect(textboxes.length).toBe(4);
  });

  it("the door routes to /settings at the profile section's address, the dialog closed", async () => {
    const router = await openDialog();
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.settings.profileDoor.action") }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings"));
    expect(router.state.location.hash).toBe("profil-sektion");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("settings")).toBeTruthy();
  });

  it("the door answers the dirty rule both ways — enabled clean, held while edits stand", async () => {
    await openDialog();
    const door = screen.getByRole("button", { name: catalogText(de, "writing.settings.profileDoor.action") }) as HTMLButtonElement;
    // The clean dialog answers: the door is a live choice at rest.
    expect(door.disabled).toBe(false);
    // Any typed change holds it — only Abbrechen and Speichern answer.
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")), { target: { value: "Anders" } });
    expect(door.disabled).toBe(true);
    // And back: the reverted field is pristine again, the door answers.
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")), { target: { value: "Dead Signal" } });
    expect(door.disabled).toBe(false);
  });

  it("the door's section is named for the scan — the short label, not the sentence", async () => {
    await openDialog();
    // A named section is a region: its accessible name is the scannable
    // word („Profil"), the note stays the visible secondary text.
    expect(screen.getByRole("region", { name: catalogText(de, "writing.settings.profileDoor.label") })).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.settings.profileDoor.note"))).toBeTruthy();
  });
});

describe("Task 8 pins: the loaded face and the loading exception (written pre-swap)", () => {
  it("loaded panel, scrim, header, heading and Fertig cross carry their exact bespoke strings", async () => {
    await openDialog();
    const dialog = screen.getByRole("dialog");
    // Task 8 sanctioned delta (§3(e)): panel and scrim gain
    // overscroll-behavior: contain; every other string is byte-identical.
    expect(dialog.className).toBe(
      "flex max-h-[calc(100vh-2rem)] w-full max-w-5xl flex-col overflow-hidden rounded-[var(--radius-surface)] border border-border bg-surface-container-low shadow-overlay [overscroll-behavior:contain]",
    );
    const scrim = dialog.parentElement as HTMLElement;
    expect(scrim.className).toBe(
      "fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 backdrop-blur-[1px] [overscroll-behavior:contain]",
    );

    // The pinned header: tune chip, title and book chip left; the Fertig
    // cross right, its composite name carrying the visible word.
    const heading = screen.getByRole("heading", { name: catalogText(de, "writing.settings.title") });
    expect(heading.className).toBe("text-title font-semibold text-foreground");
    expect(dialog.getAttribute("aria-labelledby")).toBe(heading.id);
    // The header row is the panel's first element child (the shared
    // Dialog renders the row as a div in the bespoke header string).
    const header = dialog.firstElementChild as HTMLElement;
    expect(header.className).toBe(
      "flex shrink-0 items-center justify-between gap-3 border-b border-border bg-panel px-7 py-4",
    );
    expect(header.contains(heading)).toBe(true);
    const cross = screen.getByRole("button", {
      name: `${catalogText(de, "writing.settings.close")} (${catalogText(de, "writing.workspace.crud.close")})`,
    });
    expect(cross.className.trim()).toBe(
      "flex shrink-0 items-center gap-2 rounded-[var(--radius-sm)] border border-border bg-surface-container-lowest px-3 py-1.5 text-label text-muted transition-colors hover:bg-surface-container hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
    expect(cross.textContent).toContain(catalogText(de, "writing.settings.close"));
    expect(cross.querySelector("svg")).toBeTruthy();

    // Footer doors: the shared Button pair at md, the save carrying its
    // check icon while pristine.
    const save = screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") });
    expect(save.className.trim()).toBe(
      "inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 bg-primary font-semibold text-primary-foreground hover:bg-primary/90 h-9 px-3.5 text-label focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
    expect(save.querySelector("svg")).toBeTruthy();
    const cancel = screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") });
    expect(cancel.className.trim()).toBe(
      "inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 border border-border bg-card text-foreground hover:bg-soft h-9 px-3.5 text-label focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus",
    );
  });

  it("dirty holds the Fertig cross with its held classes", async () => {
    await openDialog();
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.settings.titleLabel")), { target: { value: "Anders" } });
    const cross = screen.getByRole("button", {
      name: `${catalogText(de, "writing.settings.close")} (${catalogText(de, "writing.workspace.crud.close")})`,
    }) as HTMLButtonElement;
    expect(cross.disabled).toBe(true);
    expect(cross.className.trim()).toBe(
      "flex shrink-0 items-center gap-2 rounded-[var(--radius-sm)] border border-border bg-surface-container-lowest px-3 py-1.5 text-label text-muted transition-colors hover:bg-surface-container hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-focus cursor-not-allowed opacity-50",
    );
  });

  it("the loading face binds no keys — no trap, no Escape, no scrim answer (the §4 exception)", async () => {
    // The series read never settles: the bespoke LoadingPanel stands.
    api.GET.mockImplementation(() => new Promise(() => {}));
    const onClose = vi.fn();
    render(
      <QueryClientProvider client={queryClient}>
        <BookSettings novel={novelRow()} openerId="opener" onClose={onClose} />
      </QueryClientProvider>,
    );
    const dialog = await screen.findByRole("dialog");
    expect(dialog.getAttribute("aria-busy")).toBe("true");
    expect(dialog.className).toBe(
      "w-full max-w-sm rounded-[var(--radius-control)] border border-border bg-panel p-6 text-center shadow-overlay",
    );
    expect(screen.queryByTestId("modal-hold")).toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.keyDown(document, { key: "Tab" });
    fireEvent.mouseDown(dialog.parentElement as HTMLElement);
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });
});

describe("a refetch landing while the dialog stands (#1360)", () => {
  it("adopts the arriving row — the untouched form reads clean and the door answers", async () => {
    const live = renderLive(novelRow());
    await screen.findByLabelText(catalogText(de, "writing.settings.titleLabel"));
    const door = screen.getByRole("button", {
      name: catalogText(de, "writing.settings.profileDoor.action"),
    }) as HTMLButtonElement;
    expect(door.disabled).toBe(false);

    // The post-save refetch lands: the same mounted dialog sees a newer row.
    act(() => {
      live.setNovel(
        novelRow({
          author: "M. Voss",
          status: "revision",
          target_words: 70000,
          series_volume: 3,
          updated_at: "2026-11-15T09:00:00Z",
        }),
      );
    });

    // Every untouched field adopts the arriving values...
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.authorLabel")))).toBe("M. Voss");
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.targetLabel")))).toBe("70.000");
    expect(inputValue(screen.getByLabelText(catalogText(de, "writing.settings.volumeLabel")))).toBe("3");
    expect(checked(screen.getByRole("radio", { name: "Überarbeitung" }))).toBe("true");
    // ...and the form is clean against the baseline it just adopted: the
    // clean-only doors answer again (the CI flake's 30 s click timeout).
    expect(door.disabled).toBe(false);
  });

  it("keeps a typed answer when the row changes — the draft is not clobbered", async () => {
    const live = renderLive(novelRow());
    await screen.findByLabelText(catalogText(de, "writing.settings.titleLabel"));
    const author = screen.getByLabelText(catalogText(de, "writing.settings.authorLabel"));
    const door = screen.getByRole("button", {
      name: catalogText(de, "writing.settings.profileDoor.action"),
    }) as HTMLButtonElement;
    fireEvent.change(author, { target: { value: "Eigene Feder" } });

    act(() => {
      live.setNovel(novelRow({ author: "M. Voss", status: "revision" }));
    });

    // The typed answer stands, still measured against the baseline the
    // writer started from — the arriving row is not adopted over it.
    expect(inputValue(author)).toBe("Eigene Feder");
    expect(door.disabled).toBe(true);
    // Nor is any unrelated arriving field adopted piecemeal: the arriving
    // `status: "revision"` never reached the segment — adoption is the
    // whole snapshot or nothing.
    expect(checked(screen.getByRole("radio", { name: "Entwurf" }))).toBe("true");
    expect(checked(screen.getByRole("radio", { name: "Überarbeitung" }))).toBe("false");
  });
});
