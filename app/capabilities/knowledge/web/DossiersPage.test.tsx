// @vitest-environment jsdom
/**
 * The dossiers page (W5 Task 5) — the harmonized `dossiers-2` draft on the
 * shell's tokens, driven through the real API seam (the client mocked at its
 * module boundary, the house pattern). The grid browses the novel's real
 * EntityRead rows: the contract's eight types as filter tabs, a search over
 * name AND body, and each card showing only real fields (type glyph, name,
 * the description excerpt, the honest relation count — never the draft's
 * invented „Aktiv" status). A card opens the shared EntityDossier (one
 * component, two homes); the draft's invented profile fields stand as honest
 * disabled areas with their gap notes. The `entity` search param is the deep
 * link, the subbar door and the rail's graph door connect the sibling
 * surfaces. The face speaks du-tone in all three catalogs.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Entity, Novel, Relation } from "@shell/lib/api/client";
import type { Catalog } from "@shell/lib/generated/catalogs";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { ToastProvider } from "@shell/ui/toast";
import { catalogText, de, en, fr, merged } from "@shell/lib/test/catalogs";

import { DossiersPage } from "./DossiersPage";

const api = apiMock();

// Disabled features carry a status, never a future promise (#979): the six
// remaining placeholder keys all say the feature is unavailable now.
const STATUS_NOTE = {
  en: "Not available yet.",
  de: "Noch nicht verfügbar.",
  fr: "Pas encore disponible.",
} as const;

// Wording that promises a future build, a wave, a later release or a place
// where content will appear is exactly what these status notes must not say.
const FUTURE_PROMISE =
  /build-out|aufbau|wave|welle|vague|appear|erschein|appara|coming soon|kommt mit|arrive avec|future|becomes available|later/i;

describe("the dossier gap note speaks to the reader", () => {
  it("is status-only in every catalog, never a wave or build-out", () => {
    for (const locale of ["en", "de", "fr"] as const) {
      const note = catalogText(merged[locale], "knowledge.dossiers.laterWaveNote");
      expect(note).toBe(STATUS_NOTE[locale]);
      expect(note).not.toMatch(FUTURE_PROMISE);
    }
  });
});

// The manuscript-excerpts area and the disabled jump door carried the same
// "not tracked yet" sentence; both now name the unavailable state. The
// excerpts key is the visible note in frame 25, the jump key is the door's
// tooltip — one contract, two sites.
describe("the manuscript-reference notes speak to the reader", () => {
  it("are status-only in every catalog, never unfinished tracking copy", () => {
    for (const locale of ["en", "de", "fr"] as const) {
      for (const key of [
        "knowledge.dossier.excerptsGap",
        "knowledge.dossier.jumpNote",
      ] as const) {
        const note = catalogText(merged[locale], key);
        expect(note).toBe(STATUS_NOTE[locale]);
        expect(note).not.toMatch(FUTURE_PROMISE);
        expect(note).not.toMatch(/not tracked|noch nicht erfasst|pas encore suivies/i);
      }
    }
  });
});

configure({ asyncUtilTimeout: 5000 });

const NOVEL_ID = "11111111-1111-1111-1111-111111111111";
const DOSSIERS_PATH = "/novels/$novelId/knowledge/dossiers";
const GRAPH_PATH = "/novels/$novelId/knowledge/graph";


function entityRow(overrides: Partial<Entity> & { id: string; name: string }): Entity {
  return {
    novel_id: NOVEL_ID,
    series_id: null,
    overrides_entity_id: null,
    scope: "volume",
    type: "character",
    aliases: [],
    tags: [],
    content: "",
    created_at: "2026-11-18T10:00:00Z",
    updated_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

const MAYA = entityRow({ id: "e1", name: "Dr. Maya Chen", content: "Leitende Bio-Physikerin." });
const ARIA = entityRow({ id: "e2", name: "ARIA", content: "Autonome Schiffs-KI." });
const STATION = entityRow({
  id: "e3",
  name: "Station 7",
  type: "location",
  content: "## Nevada Deep-Array\n\nThe **station** above the array.",
});
const RELIKT = entityRow({ id: "e4", name: "Relikt", type: "object", content: "" });

function relationRow(overrides: Partial<Relation> & { id: string }): Relation {
  return {
    from_entity_id: "e1",
    to_entity_id: "e2",
    relation_type: "ally_of",
    note: null,
    created_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

const R1 = relationRow({ id: "r1", from_entity_id: "e1", to_entity_id: "e2", relation_type: "ally_of", note: "Symbiotische Co-Pilotin." });
const R2 = relationRow({ id: "r2", from_entity_id: "e1", to_entity_id: "e3", relation_type: "located_in", note: "Suchziel." });
const R3 = relationRow({ id: "r3", from_entity_id: "e2", to_entity_id: "e3", relation_type: "related_to", note: null });

let entities: Entity[];
let relations: Relation[];

/** The novel's series for the canon doors (Contract 2.6): null stands a
 *  standalone book, a value offers promote on volume rows. */
const SERIES_ID = "22222222-2222-2222-2222-222222222222";
let novelSeriesId: string | null = null;

function novelRow(): Novel {
  return {
    id: NOVEL_ID,
    title: "Der Nebel",
    genre: null,
    blurb: null,
    author: null,
    language: null,
    chapter_count: 3,
    word_count: 1200,
    created_at: "2026-11-18T10:00:00Z",
    updated_at: "2026-11-18T10:00:00Z",
    last_exported_at: null,
    series_id: novelSeriesId,
    series_title: novelSeriesId !== null ? "Echo" : null,
    series_volume: novelSeriesId !== null ? 1 : null,
    inherit_series_voice: true,
  };
}

const CANON = entityRow({
  id: "c1",
  name: "Alpha Kanon",
  content: "Der Kanon.",
  novel_id: null,
  series_id: SERIES_ID,
  scope: "series",
});
const OVERLAY = entityRow({
  id: "o1",
  name: "Alpha Kanon",
  content: "Bandfassung.",
  novel_id: NOVEL_ID,
  overrides_entity_id: "c1",
});

function baseGet(path: string) {
  if (path === "/api/knowledge/novels/{novel_id}/entities") {
    return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/entities", 200, entities));
  }
  if (path === "/api/knowledge/novels/{novel_id}/relations") {
    return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/relations", 200, relations));
  }
  if (path === "/api/writing/novels/{novel_id}") {
    return Promise.resolve(reply.get("/api/writing/novels/{novel_id}", 200, novelRow()));
  }
  if (path === "/api/knowledge/entities/{entity_id}/voice-profile") {
    return Promise.resolve(reply.get("/api/knowledge/entities/{entity_id}/voice-profile", 404, { detail: "voice profile not found" }));
  }
  throw new Error(`unexpected GET: ${path}`);
}

/** The page on a harness route whose id is the real dossiers path, beside a
 *  graph stub the sibling doors navigate to (the graph page itself is pinned
 *  in its own file). */
const harnessRoot = createRootRoute({ component: () => <Outlet /> });

function validateEntitySearch(search: Record<string, unknown>): { entity?: string } {
  return typeof search.entity === "string" && search.entity !== "" ? { entity: search.entity } : {};
}

async function renderDossiers(entry = `/novels/${NOVEL_ID}/knowledge/dossiers`) {
  const dossiers = createRoute({
    getParentRoute: () => harnessRoot,
    path: DOSSIERS_PATH,
    validateSearch: validateEntitySearch,
    component: DossiersPage,
  });
  const graph = createRoute({
    getParentRoute: () => harnessRoot,
    path: GRAPH_PATH,
    validateSearch: validateEntitySearch,
    component: () => <p>graph face</p>,
  });
  // The sources stub the third sibling door navigates to (W5 Task 6); the
  // archive carries no entity selection, so the route takes no search param.
  const sources = createRoute({
    getParentRoute: () => harnessRoot,
    path: "/novels/$novelId/knowledge/sources",
    component: () => <p>sources face</p>,
  });
  const router = createRouter({
    routeTree: harnessRoot.addChildren([dossiers, graph, sources]),
    history: createMemoryHistory({ initialEntries: [entry] }),
  });
  await router.load();
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <RouterProvider router={router} />
      </ToastProvider>
    </QueryClientProvider>,
  );
  return router;
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  entities = [MAYA, ARIA, STATION, RELIKT];
  relations = [R1, R2, R3];
  novelSeriesId = null;
  api.GET.mockImplementation(baseGet);
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("the grid browses the novel's real cast", () => {
  it("renders a card per entity with the real fields and the honest relation count", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    expect(cards).toHaveLength(4);
    expect(within(cards[0]!).getByText("Dr. Maya Chen")).toBeTruthy();
    expect(within(cards[0]!).getByText(catalogText(de, "knowledge.type.character"))).toBeTruthy();
    expect(within(cards[0]!).getByText("Leitende Bio-Physikerin.")).toBeTruthy();
    // Maya stands in two edges (r1, r2) — the count is the real number,
    // in the locale's own plural.
    expect(within(cards[0]!).getByText("2 verknüpfte Relationen")).toBeTruthy();
    // Relikt stands in none — zero reads as zero, never hidden.
    expect(within(cards[3]!).getByText("0 verknüpfte Relationen")).toBeTruthy();
    // The reads carry the novel.
    expect(api.GET.mock.calls.some(([p]) => p === "/api/knowledge/novels/{novel_id}/entities")).toBe(true);
    expect(api.GET.mock.calls.some(([p]) => p === "/api/knowledge/novels/{novel_id}/relations")).toBe(true);
  });

  it("every card carries its own accessible name — entity and type, never the excerpt", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    const expected = [
      { name: "Dr. Maya Chen", type: catalogText(de, "knowledge.type.character"), excerpt: "Leitende Bio-Physikerin." },
      { name: "ARIA", type: catalogText(de, "knowledge.type.character"), excerpt: "Autonome Schiffs-KI." },
      { name: "Station 7", type: catalogText(de, "knowledge.type.location"), excerpt: "Nevada Deep-Array station above the array." },
      { name: "Relikt", type: catalogText(de, "knowledge.type.object"), excerpt: "" },
    ];
    cards.forEach((card, index) => {
      const name = within(card).getByRole("button").getAttribute("aria-label");
      expect(name, `card ${index}`).toBeTruthy();
      expect(name).toContain(expected[index]!.name);
      expect(name).toContain(expected[index]!.type);
      // The longer body excerpt stays out of the name; the card still shows it.
      if (expected[index]!.excerpt !== "") {
        expect(name).not.toContain(expected[index]!.excerpt);
      }
    });
  });

  it("the cards show only real fields — no invented status, no invented excerpt", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    for (const card of cards) {
      // The draft's „Aktiv" footer is invented — no model carries a status.
      expect(within(card).queryByText(/Aktiv/)).toBeNull();
    }
    // An empty body invents no excerpt (Relikt, e4).
    expect(within(cards[3]!).queryByText(catalogText(de, "knowledge.dossier.noDescription"))).toBeNull();
    expect(within(cards[3]!).getByText("Relikt")).toBeTruthy();
  });

  it("the type tabs name the contract's eight types with their real counts", async () => {
    await renderDossiers();
    // The subbar stands in every state now, so its tabs exist before the
    // cast lands — the counts are owed the populated body, awaited first.
    await screen.findAllByTestId("dossier-card");
    const tabs = screen.getAllByTestId("dossier-type-tab");
    // All + the contract's eight (character, location, faction, object,
    // system, timeline, event, generic) — the real set, not the draft's four.
    expect(tabs).toHaveLength(9);
    expect(within(tabs[0]!).getByText(catalogText(de, "knowledge.graph.allTypes"))).toBeTruthy();
    expect(within(tabs[1]!).getByText(catalogText(de, "knowledge.type.character"))).toBeTruthy();
    expect(within(tabs[1]!).getByText("2")).toBeTruthy();
    expect(within(tabs[2]!).getByText(catalogText(de, "knowledge.type.location"))).toBeTruthy();
    expect(within(tabs[2]!).getByText("1")).toBeTruthy();
    // A type the canon does not carry stands at zero — honest, not hidden.
    expect(within(tabs[3]!).getByText(catalogText(de, "knowledge.type.faction"))).toBeTruthy();
    expect(within(tabs[3]!).getByText("0")).toBeTruthy();
  });

  it("a type tab narrows the grid; a second press restores the whole cast", async () => {
    await renderDossiers();
    const tabs = await screen.findAllByTestId("dossier-type-tab");
    fireEvent.click(within(tabs[2]!).getByText(catalogText(de, "knowledge.type.location")));
    await waitFor(() => expect(screen.getAllByTestId("dossier-card")).toHaveLength(1));
    expect(screen.getByText("Station 7")).toBeTruthy();
    expect(tabs[2]!.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(within(tabs[2]!).getByText(catalogText(de, "knowledge.type.location")));
    await waitFor(() => expect(screen.getAllByTestId("dossier-card")).toHaveLength(4));
  });

  it("the search narrows by name, case-insensitive", async () => {
    await renderDossiers();
    await screen.findAllByTestId("dossier-card");
    fireEvent.change(screen.getByTestId("dossier-search"), { target: { value: "maya" } });
    await waitFor(() => expect(screen.getAllByTestId("dossier-card")).toHaveLength(1));
    expect(screen.getByText("Dr. Maya Chen")).toBeTruthy();
  });

  it("the search reads the body too — name or text, as the draft's placeholder promises", async () => {
    await renderDossiers();
    await screen.findAllByTestId("dossier-card");
    // „Nevada" stands only in Station 7's body, never in its name.
    fireEvent.change(screen.getByTestId("dossier-search"), { target: { value: "nevada" } });
    await waitFor(() => expect(screen.getAllByTestId("dossier-card")).toHaveLength(1));
    expect(screen.getByText("Station 7")).toBeTruthy();
  });

  it("the search never matches an authoring marker — it reads the projection", async () => {
    await renderDossiers();
    await screen.findAllByTestId("dossier-card");
    // Station 7's body carries `##` and `**`; neither is a searchable word.
    for (const marker of ["##", "**"]) {
      fireEvent.change(screen.getByTestId("dossier-search"), { target: { value: marker } });
      await waitFor(() => expect(screen.queryAllByTestId("dossier-card")).toHaveLength(0));
    }
    fireEvent.change(screen.getByTestId("dossier-search"), { target: { value: "station" } });
    await waitFor(() => expect(screen.getAllByTestId("dossier-card")).toHaveLength(1));
    expect(screen.getByText("Station 7")).toBeTruthy();
  });

  it("the card excerpt is plain text — headings and bold lose their markers", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    const station = cards.find((card) => within(card).queryByText("Station 7") !== null);
    expect(station).toBeTruthy();
    const text = station?.textContent ?? "";
    expect(text).toContain("Nevada Deep-Array");
    expect(text).not.toContain("##");
    expect(text).not.toContain("**");
  });

  it("the search box is named once — the label, not a doubled mechanism", async () => {
    await renderDossiers();
    await screen.findAllByTestId("dossier-card");
    const box = screen.getByRole("searchbox", { name: catalogText(de, "knowledge.dossiers.searchLabel") });
    // One naming mechanism: the wrapping label's text, no redundant aria-label.
    expect(box.getAttribute("aria-label")).toBeNull();
    expect(screen.getByLabelText(catalogText(de, "knowledge.dossiers.searchLabel"))).toBe(box);
  });

  it("a self-loop counts once on the card — the same single edge the dossier lists", async () => {
    relations = [relationRow({ id: "r4", from_entity_id: "e1", to_entity_id: "e1", relation_type: "related_to", note: null })];
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    expect(within(cards[0]!).getByText("1 verknüpfte Relation")).toBeTruthy();
    fireEvent.click(within(cards[0]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    expect(within(dossier).getByText(`${catalogText(de, "knowledge.dossier.relations")} (1)`)).toBeTruthy();
  });

  it("the excerpt clamps to two lines — no display utility overrides the clamp", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    const excerpt = within(cards[0]!).getByText("Leitende Bio-Physikerin.");
    expect(excerpt.className).toContain("line-clamp-2");
    // `block` sets display:block and defeats the clamp's -webkit-box — the
    // live look caught exactly that override (a whole body in one card).
    expect(excerpt.className.split(/\s+/)).not.toContain("block");
  });

  it("type and search compose — both must match; the no-results face clears both", async () => {
    await renderDossiers();
    const tabs = await screen.findAllByTestId("dossier-type-tab");
    fireEvent.click(within(tabs[1]!).getByText(catalogText(de, "knowledge.type.character")));
    fireEvent.change(screen.getByTestId("dossier-search"), { target: { value: "aria" } });
    await waitFor(() => expect(screen.getAllByTestId("dossier-card")).toHaveLength(1));
    expect(screen.getByText("ARIA")).toBeTruthy();
    // A character filter plus a location's body matches nothing.
    fireEvent.change(screen.getByTestId("dossier-search"), { target: { value: "nevada" } });
    const empty = await screen.findByTestId("dossiers-no-results");
    expect(within(empty).getByText(catalogText(de, "knowledge.graph.noResults"))).toBeTruthy();
    fireEvent.click(within(empty).getByRole("button", { name: catalogText(de, "knowledge.graph.clearFilters") }));
    await waitFor(() => expect(screen.getAllByTestId("dossier-card")).toHaveLength(4));
    expect((screen.getByTestId("dossier-search") as HTMLInputElement).value).toBe("");
  });
});

describe("a card opens the shared dossier — one component, two homes", () => {
  it("shows the real fields, wears the pressed face and rides the URL", async () => {
    const router = await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    expect(within(dossier).getByText("Dr. Maya Chen")).toBeTruthy();
    expect(within(dossier).getByText("Leitende Bio-Physikerin.")).toBeTruthy();
    expect(within(dossier).getByText("ARIA")).toBeTruthy();
    expect(within(dossier).getByText("Station 7")).toBeTruthy();
    expect(within(cards[0]!).getByRole("button").getAttribute("aria-pressed")).toBe("true");
    expect(router.state.location.search).toEqual({ entity: "e1" });
  });

  it("the entity search param opens the dossier on arrival — the deep link", async () => {
    await renderDossiers(`/novels/${NOVEL_ID}/knowledge/dossiers?entity=e3`);
    const dossier = await screen.findByTestId("entity-dossier");
    expect(within(dossier).getByText("Station 7")).toBeTruthy();
    expect(within(dossier).getByText("Nevada Deep-Array")).toBeTruthy();
  });

  it("a relation card selects the other end", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    fireEvent.click(within(dossier).getByText("ARIA"));
    await waitFor(() => expect(within(screen.getByTestId("entity-dossier")).getByText("Autonome Schiffs-KI.")).toBeTruthy());
  });

  it("the close door folds the dossier and clears the selection", async () => {
    const router = await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    fireEvent.click(within(dossier).getByRole("button", { name: catalogText(de, "knowledge.dossier.close") }));
    await waitFor(() => expect(screen.queryByTestId("entity-dossier")).toBeNull());
    expect(router.state.location.search).toEqual({});
  });

  it("with no selection the detail stands an honest prompt, not an invented dossier", async () => {
    await renderDossiers();
    await screen.findAllByTestId("dossier-card");
    expect(screen.getByTestId("dossiers-no-selection")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "knowledge.dossiers.noSelection"))).toBeTruthy();
    expect(screen.queryByTestId("entity-dossier")).toBeNull();
    expect(screen.queryByTestId("dossier-overview")).toBeNull();
  });

  it("an entity delete folds the dossier and lands focus on the dossiers page", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/knowledge/entities/{entity_id}", 204, undefined), {
        params: { path: { entity_id: "e1" } },
      }),
    );
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    await screen.findByTestId("entity-dossier");
    fireEvent.click(document.getElementById("dossier-delete") as HTMLElement);
    const confirm = await screen.findByRole("alertdialog");
    fireEvent.click(within(confirm).getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    // The focus return rides the unmount's passive cleanup — awaited with the fold.
    await waitFor(() => {
      expect(screen.queryByTestId("entity-dossier")).toBeNull();
      expect(document.activeElement).toBe(document.getElementById("dossiers-page"));
    });
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(204);
  });
});

describe("the new-dossier door and the honest gaps", () => {
  it("the new-dossier door opens the hand-made create", async () => {
    await renderDossiers();
    await screen.findAllByTestId("dossier-card");
    const door = screen.getByRole("button", { name: catalogText(de, "knowledge.dossiers.newDossier") });
    expect((door as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(door);
    const dialog = await screen.findByTestId("entity-create-dialog");
    expect(within(dialog).getByText(catalogText(de, "knowledge.create.title"))).toBeTruthy();
  });

  it("a saved row confirms in the shell's toast with its landed relation count", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "Nebelhaus", type: "location" })), {
        body: {
          novel_id: NOVEL_ID,
          name: "Nebelhaus",
          type: "location",
          aliases: [],
          tags: [],
          content: "",
          relations: [],
        },
      })(path, init),
    );
    await renderDossiers();
    await screen.findAllByTestId("dossier-card");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.dossiers.newDossier") }));
    const dialog = await screen.findByTestId("entity-create-dialog");
    fireEvent.change(within(dialog).getByTestId("entity-create-name"), {
      target: { value: "Nebelhaus" },
    });
    fireEvent.change(within(dialog).getByTestId("entity-create-type"), {
      target: { value: "location" },
    });
    fireEvent.click(within(dialog).getByTestId("entity-create-save"));
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    const toast = await screen.findByTestId("toast");
    expect(toast.textContent).toContain("Entität angelegt · 0 Beziehungen verknüpft");
    expect(toast.parentElement?.getAttribute("aria-live")).toBe("polite");
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(((await api.POST.mock.results[0]!.value) as { response: Response }).response.status).toBe(201);
  });

  it("a character dossier carries the editable voice profile — blank form, no gap areas", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    // The disabled gap areas retire: the profile cards are real fields.
    expect(within(dossier).queryByTestId("dossier-psych-gap")).toBeNull();
    expect(within(dossier).queryByTestId("dossier-linguistic-gap")).toBeNull();
    const psych = await screen.findByTestId("dossier-voice-psych");
    expect(within(psych).getByText(catalogText(de, "knowledge.dossiers.psychProfile"))).toBeTruthy();
    const linguistic = await screen.findByTestId("dossier-voice-linguistic");
    expect(within(linguistic).getByText(catalogText(de, "knowledge.dossiers.linguisticProfile"))).toBeTruthy();
    // No row yet (404): the honest blank form — every field empty, never
    // example content dressed as the character's own voice.
    for (const key of [
      "knowledge.voiceProfile.want",
      "knowledge.voiceProfile.need",
      "knowledge.voiceProfile.lie",
      "knowledge.voiceProfile.diction",
      "knowledge.voiceProfile.syntaxHabits",
      "knowledge.voiceProfile.rhythmCadence",
      "knowledge.voiceProfile.speechHabits",
      "knowledge.voiceProfile.addressForms",
      "knowledge.voiceProfile.catchphrases",
      "knowledge.voiceProfile.tabooWords",
      "knowledge.voiceProfile.exampleLines",
    ] as const) {
      const field = within(dossier).getByLabelText(catalogText(de, key)) as HTMLTextAreaElement;
      expect(field.value, key).toBe("");
    }
    expect(within(dossier).getByTestId("dossier-voice-profile-save")).toBeTruthy();
  });

  it("a non-character dossier carries no voice profile cards at all (D9)", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    // Station 7 (e3) is a location: no Want/Need/Lie, no speech habits.
    fireEvent.click(within(cards[2]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    expect(within(dossier).getByText("Station 7")).toBeTruthy();
    await waitFor(() => expect(screen.queryByTestId("dossier-voice-psych")).toBeNull());
    expect(within(dossier).queryByTestId("dossier-voice-linguistic")).toBeNull();
    expect(within(dossier).queryByTestId("dossier-psych-gap")).toBeNull();
    expect(within(dossier).queryByLabelText(catalogText(de, "knowledge.voiceProfile.want"))).toBeNull();
  });

  it("the shared dossier keeps its own honesty on the second home — status row, excerpts, export", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    expect(within(dossier).getByText(catalogText(de, "knowledge.dossier.status"))).toBeTruthy();
    // Three gap areas now share the same status note, so scope the excerpts
    // assertion to the excerpts block rather than the whole dossier.
    const excerptsHeading = within(dossier).getByText(catalogText(de, "knowledge.dossier.excerpts"));
    const excerptsArea = excerptsHeading.parentElement as HTMLElement;
    expect(within(excerptsArea).getByText(catalogText(de, "knowledge.dossier.excerptsGap"))).toBeTruthy();
    const exportDoor = within(dossier).getByRole("button", { name: new RegExp(catalogText(de, "knowledge.dossier.export")) });
    expect((exportDoor as HTMLButtonElement).disabled).toBe(true);
  });

  it("the AI-sparring area stands disabled with its note — never a fake simulation", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    const area = await screen.findByTestId("dossier-ai-gap");
    expect(area.getAttribute("aria-disabled")).toBe("true");
    expect(within(area).getByText(catalogText(de, "knowledge.dossiers.aiSparring"))).toBeTruthy();
    expect(within(area).getByText(catalogText(de, "knowledge.dossiers.laterWaveNote"))).toBeTruthy();
  });
});

describe("the overview rail names the real model", () => {
  it("shows the selection's real name, type and relation count — nothing invented", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    const overview = await screen.findByTestId("dossier-overview");
    expect(within(overview).getByText(catalogText(de, "knowledge.dossiers.overview"))).toBeTruthy();
    expect(within(overview).getByText("Dr. Maya Chen")).toBeTruthy();
    expect(within(overview).getByText(catalogText(de, "knowledge.type.character"))).toBeTruthy();
    expect(within(overview).getByText("2 verknüpft")).toBeTruthy();
    // No status row — the taxonomy is invented.
    expect(within(overview).queryByText(catalogText(de, "knowledge.dossier.status"))).toBeNull();
  });

  it("the graph area is a live door — the graph went live this wave, so it opens with the selection", async () => {
    const router = await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    const door = await screen.findByTestId("dossier-open-graph");
    fireEvent.click(door);
    await waitFor(() => expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/graph`));
    expect(router.state.location.search).toEqual({ entity: "e1" });
  });
});

describe("the subbar's sibling door connects the two surfaces", () => {
  it("the graph door carries the selection across", async () => {
    const router = await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    // The selection's navigate commits before the door reads it — the
    // dossier's presence is the settled state (the graph test's discipline).
    await screen.findByTestId("entity-dossier");
    fireEvent.click(screen.getByTestId("dossiers-graph-door"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/graph`));
    expect(router.state.location.search).toEqual({ entity: "e1" });
  });

  it("with no selection the door opens the graph unscoped", async () => {
    const router = await renderDossiers();
    await screen.findAllByTestId("dossier-card");
    fireEvent.click(screen.getByTestId("dossiers-graph-door"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/graph`));
    expect(router.state.location.search).toEqual({});
  });

  it("a dead id on the URL never travels — the door carries only a living selection", async () => {
    const router = await renderDossiers(`/novels/${NOVEL_ID}/knowledge/dossiers?entity=ghost`);
    await screen.findAllByTestId("dossier-card");
    // The unresolvable param opens no dossier; the door must not hand the
    // ghost to the sibling surface.
    expect(screen.queryByTestId("entity-dossier")).toBeNull();
    fireEvent.click(screen.getByTestId("dossiers-graph-door"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/graph`));
    expect(router.state.location.search).toEqual({});
  });

  it("the sources door opens the archive unscoped — documents are the library's, not an entity's (Task 6)", async () => {
    const router = await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    await screen.findByTestId("entity-dossier");
    fireEvent.click(screen.getByTestId("dossiers-sources-door"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/sources`));
    expect(router.state.location.search).toEqual({});
  });
});

describe("the honest states", () => {
  it("an empty canon answers the empty face, not an outage", async () => {
    entities = [];
    relations = [];
    await renderDossiers();
    const empty = await screen.findByTestId("dossiers-empty");
    expect(within(empty).getByText(catalogText(de, "knowledge.graph.empty"))).toBeTruthy();
    expect(within(empty).getByText(catalogText(de, "knowledge.graph.emptyNote"))).toBeTruthy();
    expect(screen.queryByTestId("dossier-card")).toBeNull();
  });

  it("a pending ask shows the loading face, never an invented cast", async () => {
    let resolveEntities: (value: ReturnType<typeof reply.get<"/api/knowledge/novels/{novel_id}/entities", 200>>) => void = () => {};
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return new Promise((resolve) => {
          resolveEntities = resolve;
        });
      }
      return baseGet(path);
    });
    await renderDossiers();
    expect(await screen.findByTestId("dossiers-loading")).toBeTruthy();
    expect(screen.queryByTestId("dossier-card")).toBeNull();
    resolveEntities(reply.get("/api/knowledge/novels/{novel_id}/entities", 200, [MAYA]));
    expect(await screen.findByTestId("dossier-card")).toBeTruthy();
  });

  it("an unavailable cast names itself and offers the retry", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/entities", 500, undefined));
      }
      return baseGet(path);
    });
    await renderDossiers();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dossiers.loadFailed"))).toBeTruthy();
    api.GET.mockImplementation(baseGet);
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.graph.retry") }));
    expect(await screen.findAllByTestId("dossier-card")).toHaveLength(4);
  });

  it("an unavailable relation read names the outage, and the retry re-asks both reads", async () => {
    const asked: string[] = [];
    const asksFor = (read: string) => asked.filter((path) => path.endsWith(`/${read}`)).length;
    api.GET.mockImplementation((path: string) => {
      asked.push(path);
      if (path === "/api/knowledge/novels/{novel_id}/relations") {
        return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/relations", 500, undefined));
      }
      return baseGet(path);
    });
    await renderDossiers();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dossiers.loadFailed"))).toBeTruthy();
    const entitiesBefore = asksFor("entities");
    const relationsBefore = asksFor("relations");
    // The swapped-in answer still records: the retry's re-asks must land in
    // `asked`, or the counts below could not see them.
    api.GET.mockImplementation((path: string) => {
      asked.push(path);
      return baseGet(path);
    });
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.graph.retry") }));
    expect(await screen.findAllByTestId("dossier-card")).toHaveLength(4);
    expect(asksFor("entities")).toBe(entitiesBefore + 1);
    expect(asksFor("relations")).toBe(relationsBefore + 1);
  });
});

describe("the subbar stands in every state — the sibling doors never vanish (PR #923 fix)", () => {
  it("the empty canon still offers both sibling doors beside the empty face", async () => {
    entities = [];
    relations = [];
    await renderDossiers();
    expect(await screen.findByTestId("dossiers-empty")).toBeTruthy();
    expect(screen.getByTestId("dossiers-graph-door")).toBeTruthy();
    expect(screen.getByTestId("dossiers-sources-door")).toBeTruthy();
    // The view label stands too — the bar names the surface it is on.
    expect(screen.getByText(catalogText(de, "knowledge.dossiers.title"))).toBeTruthy();
  });

  it("the pending face keeps the doors — the loading answer still navigates", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return new Promise(() => {});
      }
      return baseGet(path);
    });
    await renderDossiers();
    expect(await screen.findByTestId("dossiers-loading")).toBeTruthy();
    expect(screen.getByTestId("dossiers-graph-door")).toBeTruthy();
    expect(screen.getByTestId("dossiers-sources-door")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "knowledge.dossiers.title"))).toBeTruthy();
  });

  it("the failed face keeps the doors — the outage answer still navigates", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/entities", 500, undefined));
      }
      return baseGet(path);
    });
    await renderDossiers();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.dossiers.loadFailed"))).toBeTruthy();
    expect(screen.getByTestId("dossiers-graph-door")).toBeTruthy();
    expect(screen.getByTestId("dossiers-sources-door")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "knowledge.dossiers.title"))).toBeTruthy();
  });
});

describe("the face speaks du-tone in every catalog — no German fallback", () => {
  it("the English face speaks the English catalog's own copy", async () => {
    applyLocale("en");
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    expect(screen.getByTestId("dossier-search").getAttribute("placeholder")).toBe(en["knowledge.dossiers.search"]);
    expect(within(cards[0]!).getByText("2 linked relations")).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "knowledge.dossiers.search"))).toBeNull();
  });

  it("the French face counts zero as one — the locale's own plural rule", async () => {
    applyLocale("fr");
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    // CLDR fr puts 0 in the „one" category — the catalog's plural carries
    // the rule, never a hard-coded German zero.
    expect(within(cards[3]!).getByText("0 relation liée")).toBeTruthy();
    expect(screen.getByTestId("dossier-search").getAttribute("placeholder")).toBe(catalogText(fr, "knowledge.dossiers.search"));
    expect(screen.queryByText(catalogText(de, "knowledge.dossiers.search"))).toBeNull();
  });

  it("the three catalogs carry the dossiers' keys in parity, each translated", () => {
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog");
    const keys = Object.keys(deCatalog).filter((key) => key.startsWith("knowledge.dossiers."));
    expect(keys.length).toBeGreaterThan(0);
    for (const key of keys) {
      for (const locale of ["en", "fr"] as const) {
        expect(catalogText(merged[locale], key as keyof Catalog), `${locale}/${key}`).toBeTruthy();
      }
    }
    const translated = [
      "knowledge.dossiers.search",
      "knowledge.dossiers.listHint",
      "knowledge.dossiers.loadFailed",
      "knowledge.dossiers.psychProfile",
    ] as const;
    for (const key of translated) {
      expect(en[key], key).not.toBe(catalogText(de, key));
      expect(catalogText(fr, key), key).not.toBe(catalogText(de, key));
    }
  });

  it("the German copy keeps the du register — no Sie form sneaks in", () => {
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog");
    for (const [key, value] of Object.entries(deCatalog)) {
      if (!key.startsWith("knowledge.dossiers.")) continue;
      expect(value, key).not.toMatch(/\b(Sie|Ihnen|Ihr|Ihre)\b/);
    }
    expect(catalogText(de, "knowledge.dossiers.listHint")).toContain("deinem");
    expect(catalogText(de, "knowledge.dossiers.noSelection")).toContain("Wähle");
  });
});

describe("Task 7: the dossiers page carries one visible h1", () => {
  it("the empty canon stands under one h1 on the shared subbar strip", async () => {
    entities = [];
    relations = [];
    await renderDossiers();
    await screen.findByTestId("dossiers-empty");
    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(headings[0]!.textContent).toContain(catalogText(de, "knowledge.dossiers.title"));
    const strip = headings[0]!.closest("div");
    expect(strip?.className).toContain("bg-surface-container-low");
  });

  it("a filled dossier hangs under the page h1 as the h2", async () => {
    await renderDossiers();
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[0]!).getByRole("button"));
    await screen.findByTestId("entity-dossier");
    const h1 = screen.getAllByRole("heading", { level: 1 });
    expect(h1).toHaveLength(1);
    expect(h1[0]!.textContent).toContain(catalogText(de, "knowledge.dossiers.title"));
    expect(screen.getByRole("heading", { level: 2, name: MAYA.name })).toBeTruthy();
  });
});

describe("series canon badges and doors (Contract 2.6 Task 3)", () => {
  async function selectCard(index: number): Promise<void> {
    const cards = await screen.findAllByTestId("dossier-card");
    fireEvent.click(within(cards[index]!).getByRole("button"));
    await screen.findByTestId("entity-dossier");
  }

  it("badges series canon and volume overlays on the cards and in the dossier", async () => {
    entities = [CANON, OVERLAY, MAYA];
    relations = [];
    await renderDossiers();
    expect((await screen.findByTestId("dossier-card-series-badge")).textContent).toBe(
      catalogText(de, "knowledge.canon.seriesBadge"),
    );
    expect(screen.getByTestId("dossier-card-overlay-badge").textContent).toBe(
      catalogText(de, "knowledge.canon.overlayBadge"),
    );
    await selectCard(0);
    expect(screen.getByTestId("dossier-series-badge").textContent).toBe(
      catalogText(de, "knowledge.canon.seriesBadge"),
    );
    expect(screen.queryByTestId("dossier-overlay-badge")).toBeNull();
    await selectCard(1);
    expect(screen.getByTestId("dossier-overlay-badge").textContent).toBe(
      catalogText(de, "knowledge.canon.overlayBadge"),
    );
  });

  it("offers promote on a volume row only while the novel stands in a series", async () => {
    api.POST.mockImplementation(strictReply(
      reply.post("/api/knowledge/entities/{entity_id}/promote", 200,
        entityRow({ id: "e1", name: MAYA.name, novel_id: null, series_id: SERIES_ID, scope: "series" })),
      { params: { path: { entity_id: "e1" } }, body: undefined },
    ));
    novelSeriesId = SERIES_ID;
    await renderDossiers();
    await selectCard(0);
    const promoteButton = await screen.findByTestId("dossier-promote");
    expect(promoteButton.textContent).toContain(catalogText(de, "knowledge.canon.promote"));
    fireEvent.click(promoteButton);
    await waitFor(() =>
      expect(api.POST.mock.calls.some(([p]) => p === "/api/knowledge/entities/{entity_id}/promote")).toBe(
        true,
      ),
    );
    expect(api.POST.mock.calls[0]![1].body).toBeUndefined();
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
  });

  it("hides promote on a standalone novel", async () => {
    await renderDossiers();
    await selectCard(0);
    await waitFor(() => expect(screen.queryByTestId("dossier-promote")).toBeNull());
  });

  it("customize creates the overlay and selects it", async () => {
    entities = [CANON, OVERLAY, MAYA];
    relations = [];
    novelSeriesId = SERIES_ID;
    api.POST.mockImplementation(strictReply(
      reply.post("/api/knowledge/novels/{novel_id}/entities/{canon_entity_id}/override", 201, OVERLAY),
      { params: { path: { novel_id: NOVEL_ID, canon_entity_id: CANON.id } }, body: {} },
    ));
    await renderDossiers();
    await selectCard(0);
    fireEvent.click(await screen.findByTestId("dossier-customize"));
    // The overlay stands selected afterwards: its badge replaces the canon face.
    expect(await screen.findByTestId("dossier-overlay-badge")).toBeTruthy();
    expect(
      api.POST.mock.calls.some(
        ([p]) => p === "/api/knowledge/novels/{novel_id}/entities/{canon_entity_id}/override",
      ),
    ).toBe(true);
    expect(api.POST.mock.calls[0]![1].body).toEqual({});
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(201);
  });

  it("surfaces the demote 409 conflict with its blocker count", async () => {
    entities = [CANON, MAYA];
    relations = [];
    novelSeriesId = SERIES_ID;
    api.POST.mockImplementation(
      strictReply(
        reply.post("/api/knowledge/entities/{entity_id}/demote", 409, {
          detail: "series canon is still referenced by other volumes",
          canon_count: 1,
          blockers: [
            {
              novel_id: "33333333-3333-3333-3333-333333333333",
              count: 2,
              overlay_count: 1,
              relation_count: 1,
            },
          ],
        }),
        {
          params: { path: { entity_id: CANON.id } },
          body: { target_novel_id: NOVEL_ID },
        },
      ),
    );
    await renderDossiers();
    await selectCard(0);
    fireEvent.click(await screen.findByTestId("dossier-demote"));
    const conflict = await screen.findByTestId("dossier-canon-conflict");
    expect(conflict.textContent).toBe(
      "Herabstufen blockiert: 2 Verweise zeigen noch auf diesen Kanon. Entferne sie zuerst.",
    );
  });

  it("names the demote target's novel in the conflict", async () => {
    entities = [CANON, MAYA];
    relations = [];
    novelSeriesId = SERIES_ID;
    api.POST.mockImplementation(
      strictReply(
        reply.post("/api/knowledge/entities/{entity_id}/demote", 409, {
          detail: "series canon is still referenced by the demote target volume",
          canon_count: 1,
          blockers: [
            { novel_id: NOVEL_ID, count: 1, overlay_count: 1, relation_count: 0 },
          ],
        }),
        {
          params: { path: { entity_id: CANON.id } },
          body: { target_novel_id: NOVEL_ID },
        },
      ),
    );
    await renderDossiers();
    await selectCard(0);
    fireEvent.click(await screen.findByTestId("dossier-demote"));
    const conflict = await screen.findByTestId("dossier-canon-conflict");
    expect(conflict.textContent).toBe(
      "Herabstufen blockiert: die Band-Fassung von «Der Nebel» auf dem Kanon. Entferne sie zuerst.",
    );
  });
});
