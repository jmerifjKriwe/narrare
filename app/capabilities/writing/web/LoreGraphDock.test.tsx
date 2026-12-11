// @vitest-environment jsdom
/**
 * The Lore & Graph dock face (#870) — the writing workspace's second dock
 * tab: a compact neighbourhood glance at the entity the route's `entity`
 * search param names (the URL is the selection's whole truth, the dock
 * discipline's own rule), deep-linking to the knowledge graph page, over
 * the shell's entity/relation reads. The context-sources card below it is
 * honest empty geometry: no scene-attached source data exists, so the
 * attach door stays disabled and no example chip is invented.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Entity, Relation } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply } from "@shell/lib/test/api";
import { de, en } from "@shell/lib/test/catalogs";

import { LoreGraphDock } from "./LoreGraphDock";

const api = apiMock();

const NOVEL_ID = "11111111-1111-1111-1111-111111111111";

function entityRow(overrides: Partial<Entity> = {}): Entity {
  return {
    id: "e-station",
    novel_id: NOVEL_ID,
    name: "Forschungsstation 7",
    type: "location",
    aliases: [],
    tags: [],
    content: "",
    created_at: "2026-11-18T10:00:00Z",
    updated_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

const STATION = entityRow();
const MAYA = entityRow({ id: "e-maya", name: "Maya Chen", type: "character" });
const ARIA = entityRow({ id: "e-aria", name: "ARIA", type: "character" });
const HORIZON = entityRow({ id: "e-horizon", name: "Horizon Station", type: "location" });
const ORPHAN = entityRow({ id: "e-orphan", name: "Signalfrequenz", type: "object" });

function relationRow(overrides: Partial<Relation> = {}): Relation {
  return {
    id: "r1",
    from_entity_id: MAYA.id,
    to_entity_id: STATION.id,
    relation_type: "related_to",
    note: null,
    created_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

// The station's web: Maya and Aria and Horizon touch it; the signal's edge
// runs to Aria only — never to the centre, so it must never list here.
const RELATIONS: Relation[] = [
  relationRow({ id: "r1", from_entity_id: MAYA.id, to_entity_id: STATION.id }),
  relationRow({ id: "r2", from_entity_id: STATION.id, to_entity_id: ARIA.id }),
  relationRow({ id: "r3", from_entity_id: STATION.id, to_entity_id: HORIZON.id }),
  relationRow({ id: "r4", from_entity_id: ORPHAN.id, to_entity_id: ARIA.id }),
  // The same pair, reversed: a neighbour once, never twice.
  relationRow({ id: "r5", from_entity_id: STATION.id, to_entity_id: MAYA.id }),
];

let entityQueue: Entity[];
let relationQueue: Relation[];
let failEntities = false;
let failRelations = false;

const harnessRoot = createRootRoute({ component: () => <Outlet /> });

async function renderFace(entryPath = `/novels/${NOVEL_ID}/lore`) {
  const workspace = createRoute({
    getParentRoute: () => harnessRoot,
    path: "/novels/$novelId",
    component: () => <Outlet />,
  });
  const lore = createRoute({
    getParentRoute: () => workspace,
    path: "lore",
    validateSearch: (search: Record<string, unknown>): { entity?: string } => {
      const entity = search.entity;
      return typeof entity === "string" && entity !== "" ? { entity } : {};
    },
    component: LoreGraphDock,
  });
  // The graph page the face deep-links to, standing in for the capability's
  // own page (its surface is pinned in the knowledge capability's tests).
  const graph = createRoute({
    getParentRoute: () => harnessRoot,
    path: "/novels/$novelId/knowledge/graph",
    validateSearch: (search: Record<string, unknown>): { entity?: string } => {
      const entity = search.entity;
      return typeof entity === "string" && entity !== "" ? { entity } : {};
    },
    component: () => <div data-testid="graph-stub" />,
  });
  const router = createRouter({
    routeTree: harnessRoot.addChildren([workspace.addChildren([lore]), graph]),
    history: createMemoryHistory({ initialEntries: [entryPath] }),
  });
  await router.load();
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  entityQueue = [STATION, MAYA, ARIA, HORIZON, ORPHAN];
  relationQueue = [...RELATIONS];
  failEntities = false;
  failRelations = false;
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/knowledge/novels/{novel_id}/entities") {
      return failEntities
        ? reply.get("/api/knowledge/novels/{novel_id}/entities", 422, {
            detail: [{ loc: ["query", "q"], msg: "entities unavailable", type: "value_error" }],
          })
        : reply.get("/api/knowledge/novels/{novel_id}/entities", 200, entityQueue);
    }
    if (path === "/api/knowledge/novels/{novel_id}/relations") {
      return failRelations
        ? reply.get("/api/knowledge/novels/{novel_id}/relations", 422, {
            detail: [{ loc: ["query", "q"], msg: "relations unavailable", type: "value_error" }],
          })
        : reply.get("/api/knowledge/novels/{novel_id}/relations", 200, relationQueue);
    }
    throw new Error(`unexpected GET: ${path}`);
  });
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("the mini-graph centres the selected entity and lists its neighbours only", () => {
  it("centres the ?entity= selection with its own neighbours — deduped, relation order kept", async () => {
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    // The centre stands on its plate in the drawn glance (once the reads
    // settle — the card stands in its loading face first).
    await waitFor(() => {
      const svg = card.querySelector("svg");
      expect(svg?.textContent).toContain("Forschungsstation 7");
      expect(svg?.textContent).toContain("Maya Chen");
      expect(svg?.textContent).toContain("ARIA");
      expect(svg?.textContent).toContain("Horizon Station");
    });
    // The edge that never touches the centre lists nothing of its far end.
    expect(within(card).queryByText("Signalfrequenz")).toBeNull();
    // The neighbour chips: each neighbour once, oldest edge first.
    const chips = await within(card).findAllByTestId("lore-neighbour-chip");
    expect(chips.map((chip) => chip.textContent)).toEqual(["Maya Chen", "ARIA", "Horizon Station"]);
  });

  it("without a selection the first entity stands centre — the list's own order", async () => {
    await renderFace();
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(card.querySelector("svg")?.textContent).toContain("Forschungsstation 7"),
    );
    const chips = await within(card).findAllByTestId("lore-neighbour-chip");
    expect(chips).toHaveLength(3);
  });

  it("a stale selection naming no row falls back to the first entity", async () => {
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=e-gone`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(card.querySelector("svg")?.textContent).toContain("Forschungsstation 7"),
    );
  });

  it("a neighbour chip recentres through the search param — the URL stays the truth", async () => {
    const router = await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    const chips = await within(card).findAllByTestId("lore-neighbour-chip");
    fireEvent.click(chips[1]); // ARIA
    await waitFor(() =>
      expect(router.state.location.search).toEqual({ entity: ARIA.id }),
    );
    await waitFor(() =>
      expect(card.querySelector("svg")?.textContent).toContain("ARIA"),
    );
    // Aria's own neighbours now: the station and the signal.
    const next = await within(card).findAllByTestId("lore-neighbour-chip");
    expect(next.map((chip) => chip.textContent)).toEqual(["Forschungsstation 7", "Signalfrequenz"]);
  });

  it("\"Graph öffnen\" deep-links to the graph page with the centre selected", async () => {
    const router = await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    // Settled first: during the reads the door stands disabled.
    await within(card).findAllByTestId("lore-neighbour-chip");
    fireEvent.click(within(card).getByRole("button", { name: de["writing.loreDock.openGraph"] }));
    expect(await screen.findByTestId("graph-stub")).toBeTruthy();
    expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/graph`);
    expect(router.state.location.search).toEqual({ entity: STATION.id });
  });
});

describe("glance label containment — long names stay inside their seats", () => {
  // The draft seats: centre (130, 88) on a 140-wide plate (x 60..200);
  // neighbours NW (74, 34), NE (186, 34), E (216, 88) in a 260-wide box.
  // The NE edge from (130, 88) to (186, 34) reaches x≈165 at the east
  // label's band (y 54–66) — an east label must start right of it and end
  // inside the box.
  function glanceTexts(card: HTMLElement): SVGTextElement[] {
    return [...card.querySelectorAll<SVGTextElement>("svg text")];
  }

  it("a long name at the eastern seat is clamped clear of the NE edge and the viewport edge", async () => {
    const east = entityRow({ id: "e-east", name: "Forschungsstation Sieben", type: "location" });
    const northEast = entityRow({ id: "e-ne", name: "Himmelskörperstation", type: "location" });
    entityQueue = [STATION, MAYA, northEast, east];
    relationQueue = [
      relationRow({ id: "r1", from_entity_id: MAYA.id, to_entity_id: STATION.id }),
      relationRow({ id: "r2", from_entity_id: STATION.id, to_entity_id: northEast.id }),
      relationRow({ id: "r3", from_entity_id: STATION.id, to_entity_id: east.id }),
    ];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() => expect(glanceTexts(card).some((t) => t.textContent === "Forschungsstation…")).toBe(true));
    const texts = glanceTexts(card);
    const eastLabel = texts.find((t) => t.getAttribute("x") === "216");
    expect(eastLabel?.textContent).toBe("Forschungsstation…");
    expect(eastLabel?.getAttribute("textLength")).toBe("86");
    expect(eastLabel?.getAttribute("lengthAdjust")).toBe("spacingAndGlyphs");
    const eastHalf = Number(eastLabel?.getAttribute("textLength")) / 2;
    expect(216 - eastHalf).toBeGreaterThan(165); // clear of the NE edge in its band
    expect(216 + eastHalf).toBeLessThanOrEqual(259); // inside the 260 box
    // The NE seat's long label clamps to its own budget (132..240).
    const neLabel = texts.find((t) => t.getAttribute("x") === "186");
    expect(neLabel?.textContent).toBe("Himmelskörperstat…");
    expect(neLabel?.getAttribute("textLength")).toBe("108");
    // A short neighbour label stands untouched — no clamp forced on it.
    const nwLabel = texts.find((t) => t.getAttribute("x") === "74");
    expect(nwLabel?.textContent).toBe("Maya Chen");
    expect(nwLabel?.getAttribute("textLength")).toBeNull();
  });

  it("two long top neighbours never overlap — each clamped label keeps a gap at the midpoint", async () => {
    // The top seats centre 112 units apart (x=74 and x=186, midpoint 130):
    // two clamped labels must leave a positive gap there, or the glance
    // prints one name over the other.
    const northWest = entityRow({ id: "e-nw", name: "Forschungsstation Nord", type: "location" });
    const northEast = entityRow({ id: "e-ne2", name: "Himmelskörperstation West", type: "location" });
    entityQueue = [STATION, northWest, northEast];
    relationQueue = [
      relationRow({ id: "r1", from_entity_id: northWest.id, to_entity_id: STATION.id }),
      relationRow({ id: "r2", from_entity_id: STATION.id, to_entity_id: northEast.id }),
    ];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(glanceTexts(card).some((t) => t.getAttribute("x") === "74" && t.textContent === "Forschungsstation…")).toBe(true),
    );
    const texts = glanceTexts(card);
    const nwLabel = texts.find((t) => t.getAttribute("x") === "74");
    const neLabel = texts.find((t) => t.getAttribute("x") === "186");
    expect(nwLabel?.getAttribute("textLength")).toBe("108");
    expect(neLabel?.getAttribute("textLength")).toBe("108");
    const nwRight = 74 + Number(nwLabel?.getAttribute("textLength")) / 2;
    const neLeft = 186 - Number(neLabel?.getAttribute("textLength")) / 2;
    expect(nwRight).toBeLessThan(neLeft);
    expect(nwRight).toBe(128); // 20..128 and 132..240 — a 4-unit gap at x=130
    expect(neLeft).toBe(132);
  });

  it("a long centre name is clamped to its 140-wide plate", async () => {
    const centre = entityRow({ id: "e-centre", name: "Forschungsstation Sieben West", type: "location" });
    entityQueue = [centre];
    relationQueue = [];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${centre.id}`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(glanceTexts(card).some((t) => t.getAttribute("y") === "118")).toBe(true),
    );
    const centreLabel = glanceTexts(card).find((t) => t.getAttribute("y") === "118");
    expect(centreLabel?.textContent).toBe("Forschungsstation Sie…");
    expect(centreLabel?.getAttribute("textLength")).toBe("132");
    const half = Number(centreLabel?.getAttribute("textLength")) / 2;
    expect(130 - half).toBeGreaterThanOrEqual(60); // inside the plate (x 60..200)
    expect(130 + half).toBeLessThanOrEqual(200);
  });

  it("the draft's own names stand natural — the 19-char centre name unclamped, full-length", async () => {
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(glanceTexts(card).some((t) => t.textContent === "Forschungsstation 7")).toBe(true),
    );
    const centreLabel = glanceTexts(card).find((t) => t.getAttribute("y") === "118");
    expect(centreLabel?.textContent).toBe("Forschungsstation 7");
    expect(centreLabel?.getAttribute("textLength")).toBeNull();
    // Horizon Station (15 chars) at the east seat keeps its full string.
    const eastLabel = glanceTexts(card).find((t) => t.getAttribute("x") === "216");
    expect(eastLabel?.textContent).toBe("Horizon Station");
  });
});

describe("neighbour chips stay inside the inspector width", () => {
  it("a 100-character unbroken neighbour name is constrained, fully named, and still navigates", async () => {
    const longName = "X".repeat(100);
    const long = entityRow({ id: "e-long", name: longName, type: "character" });
    entityQueue = [STATION, long];
    relationQueue = [relationRow({ id: "r-long", from_entity_id: long.id, to_entity_id: STATION.id })];
    const router = await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    // The accessible name is the full entity name, whatever the glance shows.
    const chip = await within(card).findByRole("button", { name: longName });
    expect(chip.getAttribute("aria-label")).toBe(longName);
    // The chip and its name span are constrained to the container width:
    // a whole-chip move between flex rows never breaks an unbroken name.
    expect(chip.className).toContain("max-w-full");
    const span = chip.querySelector("span");
    expect(span?.className).toContain("min-w-0");
    expect(span?.className).toContain("truncate");
    expect(chip.parentElement?.className).toContain("min-w-0");
    fireEvent.click(chip);
    await waitFor(() => expect(router.state.location.search).toEqual({ entity: long.id }));
  });
});

describe("wide-glyph labels engage the width clamp below the old character thresholds", () => {
  function glanceTexts(card: HTMLElement): SVGTextElement[] {
    return [...card.querySelectorAll<SVGTextElement>("svg text")];
  }

  it("WWWWWWWWWWWW at the east seat (12 chars) engages the 86 clamp", async () => {
    const east = entityRow({ id: "e-w12", name: "WWWWWWWWWWWW", type: "location" });
    entityQueue = [STATION, MAYA, ARIA, east];
    relationQueue = [
      relationRow({ id: "r1", from_entity_id: MAYA.id, to_entity_id: STATION.id }),
      relationRow({ id: "r2", from_entity_id: STATION.id, to_entity_id: ARIA.id }),
      relationRow({ id: "r3", from_entity_id: STATION.id, to_entity_id: east.id }),
    ];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(glanceTexts(card).some((t) => t.getAttribute("x") === "216")).toBe(true),
    );
    const eastLabel = glanceTexts(card).find((t) => t.getAttribute("x") === "216");
    expect(eastLabel?.textContent).toBe("WWWWWWWWWWWW");
    expect(eastLabel?.getAttribute("textLength")).toBe("86");
  });

  it("WWWWWWWWWWWW at a top seat (12 chars) engages the 108 clamp", async () => {
    const northWest = entityRow({ id: "e-wnw", name: "WWWWWWWWWWWW", type: "location" });
    entityQueue = [STATION, northWest, MAYA];
    relationQueue = [
      relationRow({ id: "r1", from_entity_id: northWest.id, to_entity_id: STATION.id }),
      relationRow({ id: "r2", from_entity_id: STATION.id, to_entity_id: MAYA.id }),
    ];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(glanceTexts(card).some((t) => t.getAttribute("x") === "74")).toBe(true),
    );
    const nwLabel = glanceTexts(card).find((t) => t.getAttribute("x") === "74");
    expect(nwLabel?.textContent).toBe("WWWWWWWWWWWW");
    expect(nwLabel?.getAttribute("textLength")).toBe("108");
  });

  it("a wide-glyph centre name below 20 chars engages the 132 plate clamp", async () => {
    const centre = entityRow({ id: "e-wcentre", name: "WWWWWWWWWWWWWW", type: "location" });
    entityQueue = [centre];
    relationQueue = [];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${centre.id}`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(glanceTexts(card).some((t) => t.getAttribute("y") === "118")).toBe(true),
    );
    const centreLabel = glanceTexts(card).find((t) => t.getAttribute("y") === "118");
    expect(centreLabel?.textContent).toBe("WWWWWWWWWWWWWW");
    expect(centreLabel?.getAttribute("textLength")).toBe("132");
  });
});

describe("all-caps labels price at uppercase width, not average width", () => {
  function glanceTexts(card: HTMLElement): SVGTextElement[] {
    return [...card.querySelectorAll<SVGTextElement>("svg text")];
  }

  it("a 13-character all-caps east name engages the 86 clamp", async () => {
    const east = entityRow({ id: "e-caps13", name: "HORIZONSTATIO", type: "location" });
    entityQueue = [STATION, MAYA, ARIA, east];
    relationQueue = [
      relationRow({ id: "r1", from_entity_id: MAYA.id, to_entity_id: STATION.id }),
      relationRow({ id: "r2", from_entity_id: STATION.id, to_entity_id: ARIA.id }),
      relationRow({ id: "r3", from_entity_id: STATION.id, to_entity_id: east.id }),
    ];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(glanceTexts(card).some((t) => t.getAttribute("x") === "216")).toBe(true),
    );
    const eastLabel = glanceTexts(card).find((t) => t.getAttribute("x") === "216");
    expect(eastLabel?.textContent).toBe("HORIZONSTATIO");
    expect(eastLabel?.getAttribute("textLength")).toBe("86");
  });

  it("two 16-character all-caps top names engage 108 and keep the midpoint gap", async () => {
    const northWest = entityRow({ id: "e-capsnw", name: "NORDSTATIONOST12", type: "location" });
    const northEast = entityRow({ id: "e-capsne", name: "SUEDSTATIONWEST1", type: "location" });
    entityQueue = [STATION, northWest, northEast];
    relationQueue = [
      relationRow({ id: "r1", from_entity_id: northWest.id, to_entity_id: STATION.id }),
      relationRow({ id: "r2", from_entity_id: STATION.id, to_entity_id: northEast.id }),
    ];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(glanceTexts(card).some((t) => t.getAttribute("x") === "74")).toBe(true),
    );
    const texts = glanceTexts(card);
    const nwLabel = texts.find((t) => t.getAttribute("x") === "74");
    const neLabel = texts.find((t) => t.getAttribute("x") === "186");
    expect(nwLabel?.getAttribute("textLength")).toBe("108");
    expect(neLabel?.getAttribute("textLength")).toBe("108");
    const nwRight = 74 + Number(nwLabel?.getAttribute("textLength")) / 2;
    const neLeft = 186 - Number(neLabel?.getAttribute("textLength")) / 2;
    expect(nwRight).toBeLessThan(neLeft);
  });

  it("a 17-character all-caps centre name engages the 132 plate clamp, string intact", async () => {
    const centre = entityRow({ id: "e-capscentre", name: "FORSCHUNGSSTATION", type: "location" });
    entityQueue = [centre];
    relationQueue = [];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${centre.id}`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(glanceTexts(card).some((t) => t.getAttribute("y") === "118")).toBe(true),
    );
    const centreLabel = glanceTexts(card).find((t) => t.getAttribute("y") === "118");
    expect(centreLabel?.textContent).toBe("FORSCHUNGSSTATION");
    expect(centreLabel?.getAttribute("textLength")).toBe("132");
  });
});

describe("the honest empties", () => {
  it("a relationless centre stands alone — named, chipped with nobody", async () => {
    entityQueue = [entityRow({ id: "e-solo", name: "Signalfrequenz", type: "object" })];
    relationQueue = [];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=e-solo`);
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(card.querySelector("svg")?.textContent).toContain("Signalfrequenz"),
    );
    expect(within(card).queryAllByTestId("lore-neighbour-chip")).toHaveLength(0);
    expect(within(card).getByText(de["writing.loreDock.noRelations"])).toBeTruthy();
  });

  it("an empty novel owes the empty face — no glance, no invented centre, graph door still open", async () => {
    entityQueue = [];
    relationQueue = [];
    const router = await renderFace();
    const card = await screen.findByTestId("lore-graph");
    expect(await within(card).findByText(de["writing.loreDock.empty"])).toBeTruthy();
    // No glance drawn (the empty face's own glyph aside).
    expect(card.querySelector("svg[viewBox='0 0 260 180']")).toBeNull();
    expect(within(card).queryAllByTestId("lore-neighbour-chip")).toHaveLength(0);
    // The graph door stays enabled on a settled empty canon and navigates
    // with no selection — the graph page validates `entity` optional.
    const open = within(card).getByRole("button", { name: de["writing.loreDock.openGraph"] });
    expect(open.hasAttribute("disabled")).toBe(false);
    fireEvent.click(open);
    expect(await screen.findByTestId("graph-stub")).toBeTruthy();
    expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/graph`);
    expect(router.state.location.search).toEqual({});
  });

  it("an unavailable read names the outage and its retry refetches", async () => {
    failEntities = true;
    await renderFace();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(de["writing.loreDock.failed"]);
    failEntities = false;
    fireEvent.click(within(alert).getByRole("button", { name: de["writing.loreDock.retry"] }));
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(card.querySelector("svg")?.textContent).toContain("Forschungsstation 7"),
    );
  });
});

describe("the neighbour filter's edge paths", () => {
  it("a stale far end naming no row lists nothing and breaks nothing after it", async () => {
    entityQueue = [STATION, MAYA];
    relationQueue = [
      relationRow({ id: "r-stale", from_entity_id: STATION.id, to_entity_id: "e-gone" }),
      relationRow({ id: "r1", from_entity_id: MAYA.id, to_entity_id: STATION.id }),
    ];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    const chips = await within(card).findAllByTestId("lore-neighbour-chip");
    expect(chips.map((chip) => chip.textContent)).toEqual(["Maya Chen"]);
  });

  it("a self-loop centres the entity once — it never lists itself as its own neighbour", async () => {
    entityQueue = [STATION, MAYA];
    relationQueue = [
      relationRow({ id: "r-self", from_entity_id: STATION.id, to_entity_id: STATION.id }),
      relationRow({ id: "r1", from_entity_id: MAYA.id, to_entity_id: STATION.id }),
    ];
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    const chips = await within(card).findAllByTestId("lore-neighbour-chip");
    expect(chips.map((chip) => chip.textContent)).toEqual(["Maya Chen"]);
  });

  it("a relations-only outage names the face's outage even with entities loaded — and retry settles", async () => {
    failRelations = true;
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(de["writing.loreDock.failed"]);
    failRelations = false;
    fireEvent.click(within(alert).getByRole("button", { name: de["writing.loreDock.retry"] }));
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(card.querySelector("svg")?.textContent).toContain("Forschungsstation 7"),
    );
    const chips = await within(card).findAllByTestId("lore-neighbour-chip");
    expect(chips.map((chip) => chip.textContent)).toEqual(["Maya Chen", "ARIA", "Horizon Station"]);
  });
});

describe("the context-sources card stays honest empty geometry", () => {
  it("the attach door is disabled and invents no source chips", async () => {
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const contexts = await screen.findByTestId("lore-contexts");
    expect(within(contexts).getByText(de["writing.loreDock.contexts"])).toBeTruthy();
    const attach = within(contexts).getByRole("button", {
      name: de["writing.loreDock.attachSource"],
    });
    expect(attach.hasAttribute("disabled")).toBe(true);
    // The standing neutral placeholder — and nothing named like a source.
    expect(within(contexts).getByText("—")).toBeTruthy();
    expect(within(contexts).queryByText("Forschungsstation 7")).toBeNull();
    expect(within(contexts).queryByText("Maya Chen")).toBeNull();
  });
});

describe("the face speaks du-tone", () => {
  it("the English face speaks the English catalog's own copy", async () => {
    applyLocale("en");
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const card = await screen.findByTestId("lore-graph");
    expect(within(card).getByText(en["writing.loreDock.title"])).toBeTruthy();
    expect(
      within(card).getByRole("button", { name: en["writing.loreDock.openGraph"] }),
    ).toBeTruthy();
    expect(screen.queryByText("Graph öffnen")).toBeNull();
  });
});
