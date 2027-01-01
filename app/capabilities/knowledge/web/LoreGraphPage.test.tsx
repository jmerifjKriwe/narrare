// @vitest-environment jsdom
/**
 * The lore graph page (W5 Task 3) — the harmonized `lore-graph-2` draft on
 * the shell's tokens, driven through the real API seam (the client mocked at
 * its module boundary, the house pattern). The nodes are the novel's real
 * EntityRead rows, the edges its RelationRead rows; the layout is the pure
 * deterministic pass (pinned separately in graphLayout.test.ts). A node click
 * opens the dossier with the REAL fields and the invented ones as honest
 * disabled gaps; an edge click opens its note popover; the type chips and the
 * name search narrow the canvas client-side and compose; zoom and the honest
 * reset move the viewport; the empty canon, the loading and the outage each
 * answer with their own face. The `entity` search param is the dock chip's
 * deep link. The face speaks du-tone in all three catalogs.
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
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { AssistantSession, Entity, Relation } from "@shell/lib/api/client";
import type { Catalog } from "@shell/lib/generated/catalogs";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { ToastProvider } from "@shell/ui/toast";
import { catalogText, de, en, fr, merged } from "@shell/lib/test/catalogs";

import { fitTransform, graphBounds, layoutGraph } from "./graphLayout";
import { LoreGraphPage } from "./LoreGraphPage";

const api = apiMock();

configure({ asyncUtilTimeout: 5000 });

const NOVEL_ID = "11111111-1111-1111-1111-111111111111";
const GRAPH_PATH = "/novels/$novelId/knowledge/graph";


function entityRow(overrides: Partial<Entity> & { id: string; name: string }): Entity {
  return {
    novel_id: NOVEL_ID,
    type: "character",
    aliases: [],
    tags: [],
    content: "",
    created_at: "2026-11-18T10:00:00Z",
    updated_at: "2026-11-18T10:00:00Z",
    ...overrides,
    scope: overrides.scope ?? "volume",
  };
}

const MAYA = entityRow({ id: "e1", name: "Dr. Maya Chen", content: "Leitende Bio-Physikerin." });
const ARIA = entityRow({ id: "e2", name: "ARIA", content: "Autonome Schiffs-KI." });
const STATION = entityRow({ id: "e3", name: "Station 7", type: "location", content: "Nevada Deep-Array." });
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

/** An interview row the door counts; the graph only reads `closed_at`. */
function sessionSummary(id: string) {
  return {
    id,
    novel_id: NOVEL_ID,
    mode: "knowledge.entity",
    entity_type: "object",
    target_id: null,
    name: null,
    closed_at: null,
    created_at: "2026-11-24T14:00:00Z",
    updated_at: "2026-11-24T14:00:00Z",
  };
}

/** A full interview read with one named proposal, as the handover needs it. */
function sessionWithProposal(id: string, name: string): AssistantSession {
  return {
    ...sessionSummary(id),
    proposal: {
      name,
      name_suggested: false,
      aliases: [],
      tags: [],
      content: "",
      relations: [],
    },
    turns: [],
  } as AssistantSession;
}

function baseGet(path: string) {
  if (path === "/api/knowledge/novels/{novel_id}/entities") {
    return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/entities", 200, entities));
  }
  if (path === "/api/knowledge/novels/{novel_id}/relations") {
    return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/relations", 200, relations));
  }
  if (path === "/api/chat/sessions") {
    return Promise.resolve(reply.get("/api/chat/sessions", 200, { items: [] }));
  }
  throw new Error(`unexpected GET: ${path}`);
}

/** The page on a harness route whose id is the real graph path, so the
 *  page's useParams/useSearch/navigate all resolve against it. */
const harnessRoot = createRootRoute({ component: () => <Outlet /> });

async function renderGraph(entry = `/novels/${NOVEL_ID}/knowledge/graph`) {
  const graph = createRoute({
    getParentRoute: () => harnessRoot,
    path: GRAPH_PATH,
    validateSearch: (search: Record<string, unknown>): { entity?: string; interview?: string } => {
      const next: { entity?: string; interview?: string } = {};
      if (typeof search.entity === "string" && search.entity !== "") next.entity = search.entity;
      if (typeof search.interview === "string" && search.interview !== "") next.interview = search.interview;
      return next;
    },
    component: LoreGraphPage,
  });
  // The dossiers stub the subbar's sibling door navigates to (W5 Task 5);
  // the dossiers page itself is pinned in its own file.
  const dossiers = createRoute({
    getParentRoute: () => harnessRoot,
    path: "/novels/$novelId/knowledge/dossiers",
    validateSearch: (search: Record<string, unknown>): { entity?: string } =>
      typeof search.entity === "string" && search.entity !== "" ? { entity: search.entity } : {},
    component: () => <p>dossiers face</p>,
  });
  // The sources stub the third sibling door navigates to (W5 Task 6); the
  // archive carries no entity selection, so the route takes no search param.
  const sources = createRoute({
    getParentRoute: () => harnessRoot,
    path: "/novels/$novelId/knowledge/sources",
    component: () => <p>sources face</p>,
  });
  const router = createRouter({
    routeTree: harnessRoot.addChildren([graph, dossiers, sources]),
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

/** The world layer's current scale, read off its transform. */
function worldScale(): number {
  const world = screen.getByTestId("graph-world");
  const match = /scale\(([^)]+)\)/.exec(world.style.transform);
  return match === null ? NaN : Number(match[1]);
}

/** The world layer's translate/scale, parsed from the serialized transform.
 *  jsdom 31's CSS engine re-serializes numbers to ~6 significant digits, so
 *  an exact string match against raw layout math is not a stable contract;
 *  compare the components with tolerance instead. */
function worldTransform(): { x: number; y: number; k: number } {
  const transform = screen.getByTestId("graph-world").style.transform;
  // jsdom omits a zero second translate coordinate (translate(5px) for y=0),
  // so the y group is optional and defaults to zero.
  const match =
    /translate\(\s*(-?[\d.]+)px(?:[ ,]+(-?[\d.]+)px)?\s*\)\s*scale\(\s*(-?[\d.]+)\s*\)/.exec(
      transform,
    );
  if (match === null) throw new Error(`unexpected graph transform: ${transform}`);
  return { x: Number(match[1]), y: Number(match[2] ?? 0), k: Number(match[3]) };
}

/** An edge's drawn curve — the first path inside its button group. */
function edgePath(edge: Element): string {
  return edge.querySelector("path")?.getAttribute("d") ?? "";
}

/** An edge's label position — the translate of its label group. */
function edgeLabel(edge: Element): string {
  return edge.querySelector("g[transform]")?.getAttribute("transform") ?? "";
}

/** Each card's seat, keyed by the text the reader sees on it — the graph's
 *  own visible identity, never the row's UUID. */
function nodeSeatsByText(): Record<string, string> {
  return Object.fromEntries(
    screen.getAllByTestId("graph-node").map((node) => [
      (node.textContent ?? "").trim(),
      `${(node as HTMLElement).style.left}/${(node as HTMLElement).style.top}`,
    ]),
  );
}

/** Each edge's drawn curve, keyed by its accessible label. */
function curvesByLabel(): Record<string, string> {
  return Object.fromEntries(
    screen
      .getAllByTestId("graph-edge")
      .map((edge) => [edge.getAttribute("aria-label") ?? "", edgePath(edge)]),
  );
}

/** Every x coordinate a geometry attribute carries (paths alternate x, y). */
function xValues(geometry: string): number[] {
  const numbers = (geometry.match(/-?\d+(?:\.\d+)?/g) ?? []).map(Number);
  return numbers.filter((_, at) => at % 2 === 0);
}

let canvasRect: MockInstance | null = null;

/** The canvas element reports a real viewport — jsdom's rects are all zero,
 *  so unstubbed the measure guard keeps the 800×600 default. Restored in
 *  afterEach, never at the test's end: a failing (RED) assertion must not
 *  leak the stub rect into the rest of the file (clearAllMocks clears
 *  calls, not spies). A second call re-points the same spy. */
function stubCanvasRect(width: number, height: number) {
  canvasRect ??= vi.spyOn(HTMLElement.prototype, "getBoundingClientRect");
  canvasRect.mockReturnValue({
    x: 0,
    y: 0,
    top: 0,
    left: 0,
    right: width,
    bottom: height,
    width,
    height,
    toJSON: () => ({}),
  } as DOMRect);
}

/** A ResizeObserver stand-in: jsdom ships none, and the page's typeof guard
 *  would skip the observer entirely. Each instance captures the callback it
 *  was given, so a test can drive a resize by hand. */
class ResizeObserverStub {
  callback: ResizeObserverCallback;
  observe = vi.fn();
  unobserve = vi.fn();
  disconnect = vi.fn();

  constructor(callback: ResizeObserverCallback) {
    this.callback = callback;
    resizeObservers.push(this);
  }
}
let resizeObservers: ResizeObserverStub[] = [];

/** An uncached load: the entities ask stays pending until the harness
 *  resolves it, so the page mounts its loading face first and the canvas
 *  appears only when the data lands. */
function deferredEntities(): (rows: Entity[]) => void {
  let resolveEntities: (value: ReturnType<typeof reply.get<"/api/knowledge/novels/{novel_id}/entities", 200>>) => void = () => {};
  api.GET.mockImplementation((path: string) => {
    if (path === "/api/knowledge/novels/{novel_id}/entities") {
      return new Promise((resolve) => {
        resolveEntities = resolve;
      });
    }
    return baseGet(path);
  });
  return (rows: Entity[]) => resolveEntities(reply.get("/api/knowledge/novels/{novel_id}/entities", 200, rows));
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  entities = [MAYA, ARIA, STATION, RELIKT];
  relations = [R1, R2, R3];
  api.GET.mockImplementation(baseGet);
});

afterEach(() => {
  cleanup();
  queryClient.clear();
  vi.clearAllMocks();
  canvasRect?.mockRestore();
  canvasRect = null;
  vi.unstubAllGlobals();
});

describe("the graph draws the novel's real web", () => {
  it("renders a node per entity and an edge per relation, with the real counts", async () => {
    await renderGraph();
    const nodes = await screen.findAllByTestId("graph-node");
    expect(nodes).toHaveLength(4);
    expect(screen.getAllByTestId("graph-edge")).toHaveLength(3);
    expect(within(nodes[0]!).getByText("Dr. Maya Chen")).toBeTruthy();
    // The legend counts the whole web in the locale's own plural.
    expect(screen.getByText("4 Entitäten • 3 Relationen")).toBeTruthy();
    // The reads carry the novel.
    expect(api.GET.mock.calls.some(([p]) => p === "/api/knowledge/novels/{novel_id}/entities")).toBe(true);
    expect(api.GET.mock.calls.some(([p]) => p === "/api/knowledge/novels/{novel_id}/relations")).toBe(true);
  });

  it("the type chips name the types the canon carries, with their counts", async () => {
    await renderGraph();
    // The subbar stands in every state now, so its All chip exists before
    // the web lands — the counts are owed the populated body, awaited first.
    await screen.findAllByTestId("graph-node");
    const chips = screen.getAllByTestId("type-chip");
    // All + character + location + object.
    expect(chips).toHaveLength(4);
    expect(within(chips[0]!).getByText(catalogText(de, "knowledge.graph.allTypes"))).toBeTruthy();
    expect(screen.getByText(`${catalogText(de, "knowledge.type.character")} (2)`)).toBeTruthy();
    expect(screen.getByText(`${catalogText(de, "knowledge.type.location")} (1)`)).toBeTruthy();
    expect(screen.getByText(`${catalogText(de, "knowledge.type.object")} (1)`)).toBeTruthy();
  });
});

describe("a node click opens the dossier with the real fields", () => {
  it("shows name, type, the body as description and the entity's relations", async () => {
    await renderGraph();
    const nodes = await screen.findAllByTestId("graph-node");
    fireEvent.click(within(nodes[0]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    expect(within(dossier).getByText("Dr. Maya Chen")).toBeTruthy();
    expect(within(dossier).getByText(catalogText(de, "knowledge.type.character"))).toBeTruthy();
    expect(within(dossier).getByText("Leitende Bio-Physikerin.")).toBeTruthy();
    // Maya's two edges (r1 outgoing to ARIA, r2 outgoing to Station 7).
    expect(within(dossier).getByText("ARIA")).toBeTruthy();
    expect(within(dossier).getByText("Station 7")).toBeTruthy();
    expect(within(dossier).getByText("Symbiotische Co-Pilotin.")).toBeTruthy();
    // The selection rides the URL — the clicked node wears the pressed face.
    expect(within(nodes[0]!).getByRole("button").getAttribute("aria-pressed")).toBe("true");
  });

  it("the invented fields stand as honest disabled gaps, never fake content", async () => {
    await renderGraph();
    const nodes = await screen.findAllByTestId("graph-node");
    fireEvent.click(within(nodes[0]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    // Manuscript excerpts: the gap note, no invented quotation.
    expect(within(dossier).getByText(catalogText(de, "knowledge.dossier.excerptsGap"))).toBeTruthy();
    // The status gap row (no model carries a status).
    expect(within(dossier).getByText(catalogText(de, "knowledge.dossier.status"))).toBeTruthy();
    // Edit is live now (Task 4's dialog); jump stays a disabled gap.
    const edit = within(dossier).getByRole("button", { name: new RegExp(catalogText(de, "knowledge.dossier.edit")) });
    expect((edit as HTMLButtonElement).disabled).toBe(false);
    const jump = within(dossier).getByRole("button", { name: new RegExp(catalogText(de, "knowledge.dossier.jump")) });
    expect((jump as HTMLButtonElement).disabled).toBe(true);
  });

  it("an empty body reads as empty, not an invented description", async () => {
    await renderGraph();
    const nodes = await screen.findAllByTestId("graph-node");
    // Relikt (e4) has an empty body.
    fireEvent.click(within(nodes[3]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    expect(within(dossier).getByText(catalogText(de, "knowledge.dossier.noDescription"))).toBeTruthy();
  });

  it("a relation card selects the other end", async () => {
    await renderGraph();
    const nodes = await screen.findAllByTestId("graph-node");
    fireEvent.click(within(nodes[0]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    fireEvent.click(within(dossier).getByText("ARIA"));
    await waitFor(() => expect(within(screen.getByTestId("entity-dossier")).getByText("Autonome Schiffs-KI.")).toBeTruthy());
  });

  it("the close door folds the dossier and clears the selection", async () => {
    await renderGraph();
    const nodes = await screen.findAllByTestId("graph-node");
    fireEvent.click(within(nodes[0]!).getByRole("button"));
    const dossier = await screen.findByTestId("entity-dossier");
    fireEvent.click(within(dossier).getByRole("button", { name: catalogText(de, "knowledge.dossier.close") }));
    await waitFor(() => expect(screen.queryByTestId("entity-dossier")).toBeNull());
  });

  it("the entity search param opens the dossier on arrival — the dock chip's deep link", async () => {
    await renderGraph(`/novels/${NOVEL_ID}/knowledge/graph?entity=e3`);
    const dossier = await screen.findByTestId("entity-dossier");
    expect(within(dossier).getByText("Station 7")).toBeTruthy();
    expect(within(dossier).getByText("Nevada Deep-Array.")).toBeTruthy();
  });
});

describe("an edge click opens the note popover", () => {
  it("shows the ends, the type and the note", async () => {
    await renderGraph();
    const edges = await screen.findAllByTestId("graph-edge");
    fireEvent.click(edges[0]!);
    const popover = await screen.findByTestId("edge-popover");
    expect(within(popover).getByText(/Dr\. Maya Chen → ARIA/)).toBeTruthy();
    expect(within(popover).getByText(catalogText(de, "knowledge.relation.ally_of"))).toBeTruthy();
    expect(within(popover).getByText("Symbiotische Co-Pilotin.")).toBeTruthy();
  });

  it("a null note reads as the honest no-note face", async () => {
    await renderGraph();
    const edges = await screen.findAllByTestId("graph-edge");
    // r3 (ARIA → Station 7) carries no note.
    fireEvent.click(edges[2]!);
    const popover = await screen.findByTestId("edge-popover");
    expect(within(popover).getByText(catalogText(de, "knowledge.graph.edgeNoNote"))).toBeTruthy();
  });

  it("the close door dismisses the popover", async () => {
    await renderGraph();
    const edges = await screen.findAllByTestId("graph-edge");
    fireEvent.click(edges[0]!);
    const popover = await screen.findByTestId("edge-popover");
    fireEvent.click(within(popover).getByRole("button", { name: catalogText(de, "knowledge.graph.closeNote") }));
    await waitFor(() => expect(screen.queryByTestId("edge-popover")).toBeNull());
  });
});

describe("the type filter and the name search compose client-side", () => {
  it("a type chip narrows the canvas to that type", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    fireEvent.click(screen.getByText(`${catalogText(de, "knowledge.type.location")} (1)`));
    await waitFor(() => expect(screen.getAllByTestId("graph-node")).toHaveLength(1));
    expect(screen.getByText("Station 7")).toBeTruthy();
    // Only edges between visible nodes survive — none here.
    expect(screen.queryAllByTestId("graph-edge")).toHaveLength(0);
    expect(screen.getByText("1 Entität • 0 Relationen")).toBeTruthy();
  });

  it("the name search narrows by substring, case-insensitive", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    fireEvent.change(screen.getByTestId("graph-search"), { target: { value: "maya" } });
    await waitFor(() => expect(screen.getAllByTestId("graph-node")).toHaveLength(1));
    expect(screen.getByText("Dr. Maya Chen")).toBeTruthy();
  });

  it("type and search compose — both must match", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    fireEvent.click(screen.getByText(`${catalogText(de, "knowledge.type.character")} (2)`));
    fireEvent.change(screen.getByTestId("graph-search"), { target: { value: "aria" } });
    await waitFor(() => expect(screen.getAllByTestId("graph-node")).toHaveLength(1));
    expect(screen.getByText("ARIA")).toBeTruthy();
    // A character filter plus a location name matches nothing.
    fireEvent.change(screen.getByTestId("graph-search"), { target: { value: "station" } });
    expect(await screen.findByTestId("graph-no-results")).toBeTruthy();
  });

  it("the no-results face clears both filters", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    fireEvent.change(screen.getByTestId("graph-search"), { target: { value: "zzz" } });
    const empty = await screen.findByTestId("graph-no-results");
    fireEvent.click(within(empty).getByRole("button", { name: catalogText(de, "knowledge.graph.clearFilters") }));
    await waitFor(() => expect(screen.getAllByTestId("graph-node")).toHaveLength(4));
  });
});

describe("zoom and the honest reset", () => {
  it("zoom in raises the scale, zoom out lowers it, reset returns to the fit", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const fit = worldScale();
    fireEvent.click(screen.getByTestId("zoom-in"));
    await waitFor(() => expect(worldScale()).toBeGreaterThan(fit));
    const zoomed = worldScale();
    fireEvent.click(screen.getByTestId("zoom-out"));
    await waitFor(() => expect(worldScale()).toBeLessThan(zoomed));
    fireEvent.click(screen.getByTestId("reset-view"));
    await waitFor(() => expect(worldScale()).toBeCloseTo(fit, 5));
  });
});

describe("the honest states", () => {
  it("an empty canon answers the empty face, not an outage", async () => {
    entities = [];
    relations = [];
    await renderGraph();
    const empty = await screen.findByTestId("graph-empty");
    expect(within(empty).getByText(catalogText(de, "knowledge.graph.empty"))).toBeTruthy();
    expect(within(empty).getByText(catalogText(de, "knowledge.graph.emptyNote"))).toBeTruthy();
    expect(screen.queryByTestId("graph-node")).toBeNull();
  });

  it("a pending ask shows the loading face, never an invented web", async () => {
    let resolveEntities: (value: ReturnType<typeof reply.get<"/api/knowledge/novels/{novel_id}/entities", 200>>) => void = () => {};
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return new Promise((resolve) => {
          resolveEntities = resolve;
        });
      }
      return baseGet(path);
    });
    await renderGraph();
    expect(await screen.findByTestId("graph-loading")).toBeTruthy();
    expect(screen.queryByTestId("graph-node")).toBeNull();
    resolveEntities(reply.get("/api/knowledge/novels/{novel_id}/entities", 200, [MAYA]));
    expect(await screen.findByTestId("graph-node")).toBeTruthy();
  });

  it("an unavailable web names itself and offers the retry", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/entities", 500, undefined));
      }
      return baseGet(path);
    });
    await renderGraph();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.graph.loadFailed"))).toBeTruthy();
    api.GET.mockImplementation(baseGet);
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.graph.retry") }));
    expect(await screen.findAllByTestId("graph-node")).toHaveLength(4);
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
    await renderGraph();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.graph.loadFailed"))).toBeTruthy();
    const entitiesBefore = asksFor("entities");
    const relationsBefore = asksFor("relations");
    // The swapped-in answer still records: the retry's re-asks must land in
    // `asked`, or the counts below could not see them.
    api.GET.mockImplementation((path: string) => {
      asked.push(path);
      return baseGet(path);
    });
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "knowledge.graph.retry") }));
    expect(await screen.findAllByTestId("graph-node")).toHaveLength(4);
    expect(asksFor("entities")).toBe(entitiesBefore + 1);
    expect(asksFor("relations")).toBe(relationsBefore + 1);
  });
});

describe("the subbar stands in every state — the sibling doors never vanish (PR #923 fix)", () => {
  it("the pending face keeps the doors — the loading answer still navigates", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return new Promise(() => {});
      }
      return baseGet(path);
    });
    await renderGraph();
    expect(await screen.findByTestId("graph-loading")).toBeTruthy();
    expect(screen.getByTestId("graph-dossiers-door")).toBeTruthy();
    expect(screen.getByTestId("graph-sources-door")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "knowledge.graph.title"))).toBeTruthy();
  });

  it("the failed face keeps the doors — the outage answer still navigates", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/entities", 500, undefined));
      }
      return baseGet(path);
    });
    await renderGraph();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(catalogText(de, "knowledge.graph.loadFailed"))).toBeTruthy();
    expect(screen.getByTestId("graph-dossiers-door")).toBeTruthy();
    expect(screen.getByTestId("graph-sources-door")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "knowledge.graph.title"))).toBeTruthy();
  });

  it("the empty canon keeps the doors beside the empty face", async () => {
    entities = [];
    relations = [];
    await renderGraph();
    expect(await screen.findByTestId("graph-empty")).toBeTruthy();
    expect(screen.getByTestId("graph-dossiers-door")).toBeTruthy();
    expect(screen.getByTestId("graph-sources-door")).toBeTruthy();
    expect(screen.getByText(catalogText(de, "knowledge.graph.title"))).toBeTruthy();
  });
});

describe("the face speaks du-tone in every catalog — no German fallback", () => {
  it("the English face speaks the English catalog's own copy", async () => {
    applyLocale("en");
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    expect(screen.getByText(en["knowledge.graph.allTypes"])).toBeTruthy();
    expect(screen.getByText("4 entities • 3 relations")).toBeTruthy();
    expect(screen.getByTestId("graph-search").getAttribute("placeholder")).toBe(en["knowledge.graph.search"]);
    expect(screen.queryByText(catalogText(de, "knowledge.graph.allTypes"))).toBeNull();
  });

  it("the French face counts zero as one — the locale's own plural rule", async () => {
    applyLocale("fr");
    entities = [];
    relations = [];
    await renderGraph();
    const empty = await screen.findByTestId("graph-empty");
    expect(within(empty).getByText(catalogText(fr, "knowledge.graph.empty"))).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "knowledge.graph.empty"))).toBeNull();
  });

  it("the three catalogs carry the graph's keys in parity, each translated", () => {
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog");
    const keys = Object.keys(deCatalog).filter((key) => key.startsWith("knowledge.graph.") || key.startsWith("knowledge.dossier."));
    expect(keys.length).toBeGreaterThan(0);
    for (const key of keys) {
      for (const locale of ["en", "fr"] as const) {
        expect(catalogText(merged[locale], key as keyof Catalog), `${locale}/${key}`).toBeTruthy();
      }
    }
    const translated = ["knowledge.graph.title", "knowledge.graph.allTypes", "knowledge.graph.empty", "knowledge.dossier.title", "knowledge.dossier.description"] as const;
    for (const key of translated) {
      expect(en[key], key).not.toBe(catalogText(de, key));
      expect(catalogText(fr, key), key).not.toBe(catalogText(de, key));
    }
  });

  it("the German copy keeps the du register — no Sie form sneaks in", () => {
    const deCatalog = de;
    if (deCatalog === undefined) throw new Error("missing catalog");
    for (const [key, value] of Object.entries(deCatalog)) {
      if (!key.startsWith("knowledge.graph.") && !key.startsWith("knowledge.dossier.")) continue;
      expect(value, key).not.toMatch(/\b(Sie|Ihnen|Ihr|Ihre)\b/);
    }
    expect(catalogText(de, "knowledge.graph.emptyNote")).toContain("deinem");
    expect(catalogText(de, "knowledge.graph.noResults")).toContain("deinem");
  });
});

describe("the edges speak to the keyboard (review fix — the a11y finding)", () => {
  it("an edge is a focusable button named by its ends and type, in an un-hidden layer", async () => {
    await renderGraph();
    const edges = await screen.findAllByTestId("graph-edge");
    expect(edges[0]!.getAttribute("role")).toBe("button");
    expect(edges[0]!.getAttribute("tabindex")).toBe("0");
    const label = edges[0]!.getAttribute("aria-label") ?? "";
    expect(label).toContain("Dr. Maya Chen → ARIA");
    expect(label).toContain(catalogText(de, "knowledge.relation.ally_of"));
    // The interactive layer is no longer hidden from assistive tech.
    expect(edges[0]!.closest("svg")?.getAttribute("aria-hidden")).toBeNull();
  });

  it("Enter opens the popover; Escape closes it and returns focus to the edge", async () => {
    await renderGraph();
    const edges = await screen.findAllByTestId("graph-edge");
    const edge = edges[0]!;
    edge.focus();
    expect(document.activeElement).toBe(edge);
    fireEvent.keyDown(edge, { key: "Enter" });
    const popover = await screen.findByTestId("edge-popover");
    expect(within(popover).getByText("Symbiotische Co-Pilotin.")).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("edge-popover")).toBeNull());
    expect(document.activeElement).toBe(edge);
  });

  it("opening the note moves focus into the dialog and contains Tab", async () => {
    await renderGraph();
    const edges = await screen.findAllByTestId("graph-edge");
    const edge = edges[0]!;
    edge.focus();
    fireEvent.keyDown(edge, { key: "Enter" });
    const popover = await screen.findByTestId("edge-popover");
    const close = within(popover).getByRole("button", {
      name: catalogText(de, "knowledge.graph.closeNote"),
    });
    // The dialog's own control owns the focus when it opens — not the edge.
    expect(document.activeElement).toBe(close);
    // Tab wraps between the dialog's controls; with one control it stays put.
    fireEvent.keyDown(close, { key: "Tab" });
    expect(document.activeElement).toBe(close);
    // The popover is non-modal: a Tab outside it is never pulled back in.
    edge.focus();
    fireEvent.keyDown(edge, { key: "Tab" });
    expect(document.activeElement).toBe(edge);
    // Escape from inside closes and hands the focus back to the opener.
    close.focus();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("edge-popover")).toBeNull());
    expect(document.activeElement).toBe(edge);
  });

  it("Shift+Tab at the first control wraps to the last, and Tab at the last wraps back", async () => {
    await renderGraph();
    const edges = await screen.findAllByTestId("graph-edge");
    const edge = edges[0]!;
    edge.focus();
    fireEvent.keyDown(edge, { key: "Enter" });
    const popover = await screen.findByTestId("edge-popover");
    const close = within(popover).getByRole("button", {
      name: catalogText(de, "knowledge.graph.closeNote"),
    });
    // The shipped popover carries a single control, so its first and last
    // control are one and the same; a second control in the test DOM makes
    // the wrap between them observable (jsdom runs no native Tab traversal).
    const last = document.createElement("button");
    last.type = "button";
    popover.appendChild(last);
    // Shift+Tab at the first control wraps backwards to the last.
    close.focus();
    fireEvent.keyDown(close, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(last);
    // Tab at the last control wraps forwards back to the first.
    fireEvent.keyDown(last, { key: "Tab" });
    expect(document.activeElement).toBe(close);
  });

  it("Tab in the interview composer is not stolen by an open edge popover", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions/{session_id}") {
        return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 200, sessionWithProposal("s1", "Nebelhaus")));
      }
      return baseGet(path);
    });
    await renderGraph(`/novels/${NOVEL_ID}/knowledge/graph?interview=s1`);
    const edges = await screen.findAllByTestId("graph-edge");
    fireEvent.click(edges[0]!);
    await screen.findByTestId("edge-popover");
    const composer = within(await screen.findByTestId("entity-interview-composer")).getByRole("textbox");
    composer.focus();
    expect(document.activeElement).toBe(composer);
    // The popover is non-modal: Tab belongs to the composer the user is in.
    fireEvent.keyDown(composer, { key: "Tab" });
    expect(document.activeElement).toBe(composer);
    // Escape from outside is the composer's too: the popover stays open and
    // never takes the focus back.
    fireEvent.keyDown(composer, { key: "Escape" });
    expect(document.activeElement).toBe(composer);
    expect(screen.getByTestId("edge-popover")).toBeTruthy();
  });

  it("Space opens the popover too", async () => {
    await renderGraph();
    const edges = await screen.findAllByTestId("graph-edge");
    fireEvent.keyDown(edges[1]!, { key: " " });
    expect(await screen.findByTestId("edge-popover")).toBeTruthy();
  });
});

describe("the HUD and legend never seize a pan (review fix)", () => {
  it("a drag starting on the HUD or the legend leaves the viewport put", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const canvas = screen.getByTestId("graph-canvas");
    const before = screen.getByTestId("graph-world").style.transform;
    for (const id of ["graph-hud", "graph-legend"]) {
      fireEvent.pointerDown(screen.getByTestId(id), { clientX: 100, clientY: 100 });
      fireEvent.pointerMove(canvas, { clientX: 400, clientY: 400 });
      fireEvent.pointerUp(canvas);
      expect(screen.getByTestId("graph-world").style.transform).toBe(before);
    }
    // The control: a drag on the open canvas DOES pan — the guard is the
    // HUD/legend's own, not a dead canvas.
    fireEvent.pointerDown(canvas, { clientX: 500, clientY: 500 });
    fireEvent.pointerMove(canvas, { clientX: 560, clientY: 520 });
    fireEvent.pointerUp(canvas);
    expect(screen.getByTestId("graph-world").style.transform).not.toBe(before);
  });

  it("a press on the no-results face never starts a pan — the clear button's click is its own", async () => {
    // The live defect this pins: the canvas captures the pointer on any
    // unguarded press, and the captured click never reaches the clear
    // button (the E2E's clear-filters leg owns the browser proof; jsdom
    // has no pointer capture, so this pin reads the pan state through the
    // transform a drag would have moved — a panned view is what the
    // remounted world would inherit after the filters clear).
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const canvas = screen.getByTestId("graph-canvas");
    const fit = screen.getByTestId("graph-world").style.transform;
    fireEvent.change(screen.getByTestId("graph-search"), { target: { value: "zzz" } });
    const empty = await screen.findByTestId("graph-no-results");
    fireEvent.pointerDown(empty, { clientX: 100, clientY: 100 });
    fireEvent.pointerMove(canvas, { clientX: 400, clientY: 400 });
    fireEvent.pointerUp(canvas);
    fireEvent.click(within(empty).getByRole("button", { name: catalogText(de, "knowledge.graph.clearFilters") }));
    await screen.findAllByTestId("graph-node");
    expect(screen.getByTestId("graph-world").style.transform).toBe(fit);
  });
});

describe("an unchanged graph keeps your zoom (review fix)", () => {
  it("an identical-rows refetch preserves the current transform", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const fit = worldScale();
    fireEvent.click(screen.getByTestId("zoom-in"));
    await waitFor(() => expect(worldScale()).toBeGreaterThan(fit));
    const zoomed = screen.getByTestId("graph-world").style.transform;
    // A background refetch: fresh rows, the same set (only updated_at moves,
    // so the cache takes the new identity but the signature does not change).
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/entities", 200, entities.map((row) => ({ ...row, updated_at: "2026-11-19T00:00:00Z" }))));
      }
      if (path === "/api/knowledge/novels/{novel_id}/relations") {
        return Promise.resolve(reply.get("/api/knowledge/novels/{novel_id}/relations", 200, relations.map((row) => ({ ...row }))));
      }
      return baseGet(path);
    });
    const before = api.GET.mock.calls.filter(([p]) => p === "/api/knowledge/novels/{novel_id}/entities").length;
    await queryClient.invalidateQueries({ queryKey: ["knowledge"] });
    await waitFor(() =>
      expect(api.GET.mock.calls.filter(([p]) => p === "/api/knowledge/novels/{novel_id}/entities").length).toBeGreaterThan(before),
    );
    // The refetch landed and re-rendered; the zoom is the user's still.
    await waitFor(() => expect(screen.getByTestId("graph-world").style.transform).toBe(zoomed));
    expect(worldScale()).toBeGreaterThan(fit);
  });
});

describe("the subbar's CRUD doors (Task 4)", () => {
  function countGets(path: string): number {
    return api.GET.mock.calls.filter(([p]) => p === path).length;
  }

  it("addEdge, merge and the new-entity door are live", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const add = screen.getByRole("button", { name: catalogText(de, "knowledge.graph.addEdge") });
    expect((add as HTMLButtonElement).disabled).toBe(false);
    const merge = screen.getByRole("button", { name: catalogText(de, "knowledge.graph.merge") });
    expect((merge as HTMLButtonElement).disabled).toBe(false);
    const newEntity = screen.getByRole("button", { name: catalogText(de, "knowledge.graph.newEntity") });
    expect((newEntity as HTMLButtonElement).disabled).toBe(false);
    // The door opens the interview on its chooser; «Von Hand anlegen» is the
    // quiet second path onto the same hand-made create — one dialog for both.
    fireEvent.click(newEntity);
    const panel = await screen.findByTestId("entity-interview");
    fireEvent.click(within(panel).getByTestId("entity-interview-manual"));
    const dialog = await screen.findByTestId("entity-create-dialog");
    expect(within(dialog).getByText(catalogText(de, "knowledge.create.title"))).toBeTruthy();
  });

  it("the door's spoken name carries the open interviews it stands for", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions") {
        return Promise.resolve(reply.get("/api/chat/sessions", 200, { items: [sessionSummary("s1"), sessionSummary("s2")] }));
      }
      return baseGet(path);
    });
    await renderGraph();
    await screen.findAllByTestId("graph-node");

    // The count is in the accessible name, not only in the aria-hidden badge.
    const door = await screen.findByRole("button", { name: "Neue Entität, 2 offene Interviews" });
    expect(door).toBe(screen.getByTestId("graph-new-entity"));
    // The title repeats none of it: assistive technology hears the count once.
    expect(door.getAttribute("title")).toBe(catalogText(de, "knowledge.graph.newEntity"));
    expect(screen.getByTestId("graph-new-entity-count").textContent).toBe("2");
    expect(screen.getByTestId("graph-new-entity-count").getAttribute("aria-hidden")).toBe("true");
  });

  it("closing the panel returns focus to the door that opened it", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const door = screen.getByTestId("graph-new-entity");
    fireEvent.click(door);
    const panel = await screen.findByTestId("entity-interview");
    const close = within(panel).getByTestId("entity-interview-close");
    (close as HTMLElement).focus();
    fireEvent.click(close);

    await waitFor(() => expect(screen.queryByTestId("entity-interview")).toBeNull());
    expect(document.activeElement).toBe(door);
  });

  it("a saved row confirms in the shell's toast with its landed relation count", async () => {
    api.POST.mockImplementation(async (path: string, init?: unknown) =>
      strictReply(
        reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "Nebelhaus", type: "location" })),
        {
          body: {
            novel_id: NOVEL_ID,
            name: "Nebelhaus",
            type: "location",
            aliases: [],
            tags: [],
            content: "",
            relations: [],
          },
        },
      )(path, init),
    );
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "knowledge.graph.newEntity") }));
    const panel = await screen.findByTestId("entity-interview");
    fireEvent.click(within(panel).getByTestId("entity-interview-manual"));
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
    // A polite live region, not an interruptive alert.
    expect(toast.parentElement?.getAttribute("aria-live")).toBe("polite");
  });

  it("the addEdge door opens the create dialog; a save refetches the edges", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/knowledge/entities/{entity_id}/relations", 201, R1), {
        params: { path: { entity_id: "e1" } },
        body: { to_entity_id: "e2", relation_type: "ally_of" },
      }),
    );
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const before = countGets("/api/knowledge/novels/{novel_id}/relations");
    fireEvent.click(document.getElementById("graph-add-edge") as HTMLElement);
    const dialog = await screen.findByRole("dialog");
    // No selection stands, so the from end is selectable too.
    fireEvent.change(within(dialog).getByLabelText(catalogText(de, "knowledge.crud.fromLabel")), { target: { value: "e1" } });
    fireEvent.change(within(dialog).getByLabelText(catalogText(de, "knowledge.crud.toLabel")), { target: { value: "e2" } });
    fireEvent.change(within(dialog).getByLabelText(catalogText(de, "knowledge.crud.relationTypeLabel")), { target: { value: "ally_of" } });
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "knowledge.crud.save") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/entities/{entity_id}/relations", {
      params: { path: { entity_id: "e1" } },
      body: { to_entity_id: "e2", relation_type: "ally_of", note: undefined },
    });
    // The settled mutation invalidates the edges — the canvas refetches truth.
    await waitFor(() => expect(countGets("/api/knowledge/novels/{novel_id}/relations")).toBeGreaterThan(before));
  });

  it("the merge door opens the merge dialog; a merge refetches the canon and selects the survivor", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/knowledge/entities/{entity_id}/merge", 200, ARIA), {
        params: { path: { entity_id: "e1" } },
        body: { target_id: "e2" },
      }),
    );
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const before = countGets("/api/knowledge/novels/{novel_id}/entities");
    fireEvent.click(document.getElementById("graph-merge") as HTMLElement);
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.change(within(dialog).getByLabelText(catalogText(de, "knowledge.crud.mergeSourceLabel")), { target: { value: "e1" } });
    fireEvent.change(within(dialog).getByLabelText(catalogText(de, "knowledge.crud.mergeTargetLabel")), { target: { value: "e2" } });
    fireEvent.click(within(dialog).getByRole("button", { name: catalogText(de, "knowledge.crud.mergeConfirm") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/entities/{entity_id}/merge", {
      params: { path: { entity_id: "e1" } },
      body: { target_id: "e2" },
    });
    await waitFor(() => expect(countGets("/api/knowledge/novels/{novel_id}/entities")).toBeGreaterThan(before));
    // The survivor is selected — the dossier follows the merge's truth.
    expect(await screen.findByTestId("entity-dossier")).toBeTruthy();
    expect(within(screen.getByTestId("entity-dossier")).getByText("ARIA")).toBeTruthy();
  });

  it("the merge door is disabled with its note when fewer than two entities stand", async () => {
    entities = [MAYA];
    relations = [];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const merge = screen.getByRole("button", { name: new RegExp(catalogText(de, "knowledge.graph.merge")) });
    expect((merge as HTMLButtonElement).disabled).toBe(true);
    expect(merge.getAttribute("title")).toContain(catalogText(de, "knowledge.crud.mergeNeedsTwo"));
  });

  it("the addEdge door is disabled with its note on the empty canon — no dead-end dialog (PR #923 follow-up)", async () => {
    entities = [];
    relations = [];
    await renderGraph();
    expect(await screen.findByTestId("graph-empty")).toBeTruthy();
    const door = document.getElementById("graph-add-edge") as HTMLButtonElement;
    expect(door.disabled).toBe(true);
    expect(door.getAttribute("title")).toContain(catalogText(de, "knowledge.crud.relationNeedsTwo"));
  });

  it("the addEdge door stays disabled with its note at one entity", async () => {
    entities = [MAYA];
    relations = [];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const door = document.getElementById("graph-add-edge") as HTMLButtonElement;
    expect(door.disabled).toBe(true);
    expect(door.getAttribute("title")).toContain(catalogText(de, "knowledge.crud.relationNeedsTwo"));
  });

  it("the addEdge door opens the create dialog once two entities stand", async () => {
    entities = [MAYA, ARIA];
    relations = [];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const door = document.getElementById("graph-add-edge") as HTMLButtonElement;
    expect(door.disabled).toBe(false);
    fireEvent.click(door);
    expect(await screen.findByRole("dialog")).toBeTruthy();
  });

  it("a door returns focus to its trigger on a pristine Escape", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const trigger = document.getElementById("graph-add-edge") as HTMLElement;
    trigger.focus();
    fireEvent.click(trigger);
    await screen.findByRole("dialog");
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.activeElement).toBe(trigger);
  });

  it("an entity delete folds the dossier and lands focus on the graph page (review fix)", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/knowledge/entities/{entity_id}", 204, undefined), {
        params: { path: { entity_id: "e1" } },
      }),
    );
    await renderGraph();
    const nodes = await screen.findAllByTestId("graph-node");
    fireEvent.click(within(nodes[0]!).getByRole("button"));
    await screen.findByTestId("entity-dossier");
    fireEvent.click(document.getElementById("dossier-delete") as HTMLElement);
    const confirm = await screen.findByRole("alertdialog");
    fireEvent.click(within(confirm).getByRole("button", { name: catalogText(de, "knowledge.crud.deleteConfirm") }));
    // The dossier folds (the selection clears); focus lands on the surviving
    // page container, never the body. The focus return rides the unmount's
    // passive cleanup, so it is awaited alongside the fold.
    await waitFor(() => {
      expect(screen.queryByTestId("entity-dossier")).toBeNull();
      expect(document.activeElement).toBe(document.getElementById("graph-page"));
    });
    expect(api.DELETE.mock.calls[0]![0]).toBe("/api/knowledge/entities/{entity_id}");
    expect(api.DELETE.mock.calls[0]![1]).toEqual({ params: { path: { entity_id: "e1" } } });
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect(
      ((await api.DELETE.mock.results[0]!.value) as { response: Response }).response.status,
    ).toBe(204);
  });

  it("a close that fails after the handover keeps the panel and names the failure", async () => {
    let session = sessionWithProposal("s1", "Nebelhaus");
    let closeCalls = 0;
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions/{session_id}") {
        return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 200, session));
      }
      return baseGet(path);
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/entities") {
        return Promise.resolve(strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "Nebelhaus", type: "object" })), { body: { novel_id: NOVEL_ID, name: "Nebelhaus", type: "object", aliases: [], tags: [], content: "", relations: [] } })(path, init));
      }
      if (path === "/api/chat/sessions/{session_id}/close") {
        closeCalls += 1;
        if (closeCalls === 1) {
          return Promise.resolve(
            strictReply(reply.post("/api/chat/sessions/{session_id}/close", 500, undefined), { params: { path: { session_id: "s1" } }, body: undefined })(path, init),
          );
        }
        session = { ...session, closed_at: "2026-11-24T14:30:00Z" };
        return Promise.resolve(strictReply(reply.post("/api/chat/sessions/{session_id}/close", 200, session), { params: { path: { session_id: "s1" } }, body: undefined })(path, init));
      }
      throw new Error(`unexpected POST: ${path}`);
    });

    const router = await renderGraph(`/novels/${NOVEL_ID}/knowledge/graph?interview=s1`);
    const panel = await screen.findByTestId("entity-interview");
    const saveDoor = (await within(panel).findByTestId("entity-interview-save")) as HTMLButtonElement;
    await waitFor(() => expect(saveDoor.disabled).toBe(false));
    fireEvent.click(saveDoor);
    const dialog = await screen.findByTestId("entity-create-dialog");
    fireEvent.click(within(dialog).getByTestId("entity-create-save"));

    // The row landed and confirmed, but the close failed: the panel stays
    // open beside the freshly selected row and names the failed end.
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/entities", { body: { novel_id: NOVEL_ID, name: "Nebelhaus", type: "object", aliases: [], tags: [], content: "", relations: [] } });
    expect((await screen.findByTestId("toast")).textContent).toContain("Entität angelegt");
    const stayed = screen.getByTestId("entity-interview");
    expect(await within(stayed).findByText(catalogText(de, "knowledge.interview.endFailed"))).toBeTruthy();
    // The close really went out with the expected params and returned 500 —
    // a thrown strictReply or a skipped call could not produce this face.
    const closeIndex = api.POST.mock.calls.findIndex(
      ([callPath]) => callPath === "/api/chat/sessions/{session_id}/close",
    );
    expect(closeIndex).toBeGreaterThanOrEqual(0);
    expect(api.POST.mock.calls[closeIndex]).toEqual([
      "/api/chat/sessions/{session_id}/close",
      { params: { path: { session_id: "s1" } } },
    ]);
    expect(api.POST.mock.results[closeIndex]?.type).toBe("return");
    expect(
      ((await api.POST.mock.results[closeIndex]!.value) as { response: Response }).response.status,
    ).toBe(500);
    expect(router.state.location.search).toMatchObject({ entity: "e9", interview: "s1" });

    // The proposal is already an entity: while the failed end stands, the save
    // door is shut so a second press cannot create the same row again.
    expect((within(stayed).getByTestId("entity-interview-save") as HTMLButtonElement).disabled).toBe(
      true,
    );

    // The end action is the retry; its success reaches the ended face, where
    // the design lets an ended interview's proposal stay savable.
    const end = within(stayed).getByTestId("entity-interview-end");
    fireEvent.click(end);
    await screen.findByText(catalogText(de, "knowledge.interview.endedBanner"));
    await waitFor(() =>
      expect(screen.queryByText(catalogText(de, "knowledge.interview.endFailed"))).toBeNull(),
    );
    expect((within(stayed).getByTestId("entity-interview-save") as HTMLButtonElement).disabled).toBe(
      false,
    );
  });

  it("the save door is shut while the handover's end request is in flight", async () => {
    const session = sessionWithProposal("s1", "Nebelhaus");
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions/{session_id}") {
        return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 200, session));
      }
      return baseGet(path);
    });
    // The end request stands until the test settles it — exactly once.
    let releaseClose: (value: ReturnType<typeof reply.post<"/api/chat/sessions/{session_id}/close", 200>>) => void = () => {};
    const heldClose = new Promise<ReturnType<typeof reply.post<"/api/chat/sessions/{session_id}/close", 200>>>((resolve) => {
      releaseClose = resolve;
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/entities") {
        return Promise.resolve(strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "Nebelhaus", type: "object" })), { body: { novel_id: NOVEL_ID, name: "Nebelhaus", type: "object", aliases: [], tags: [], content: "", relations: [] } })(path, init));
      }
      if (path === "/api/chat/sessions/{session_id}/close") return heldClose.then((answer) => strictReply(answer, { params: { path: { session_id: "s1" } }, body: undefined })(path, init));
      throw new Error(`unexpected POST: ${path}`);
    });

    await renderGraph(`/novels/${NOVEL_ID}/knowledge/graph?interview=s1`);
    const panel = await screen.findByTestId("entity-interview");
    const saveDoor = (await within(panel).findByTestId("entity-interview-save")) as HTMLButtonElement;
    await waitFor(() => expect(saveDoor.disabled).toBe(false));
    fireEvent.click(saveDoor);
    const dialog = await screen.findByTestId("entity-create-dialog");
    fireEvent.click(within(dialog).getByTestId("entity-create-save"));

    // The row landed; the end request is still out. The door must already be
    // shut, so a repeated Enter on it cannot open the handover again.
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    const staying = await screen.findByTestId("entity-interview");
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/entities", { body: { novel_id: NOVEL_ID, name: "Nebelhaus", type: "object", aliases: [], tags: [], content: "", relations: [] } });
    expect(api.POST).toHaveBeenCalledWith("/api/chat/sessions/{session_id}/close", { params: { path: { session_id: "s1" } } });
    // The held request is settled exactly once, whatever the assertions do.
    let released = false;
    const finish = async () => {
      if (released) return;
      released = true;
      await act(async () => {
        releaseClose(
          reply.post("/api/chat/sessions/{session_id}/close", 200, { ...session, closed_at: "2026-11-24T14:30:00Z" }),
        );
      });
    };
    try {
      expect(
        (within(staying).getByTestId("entity-interview-save") as HTMLButtonElement).disabled,
      ).toBe(true);
    } finally {
      await finish();
    }
    await waitFor(() => expect(screen.queryByTestId("entity-interview")).toBeNull());
  });

  it("hiding or re-selecting the handed-over interview keeps the door shut", async () => {
    const session = sessionWithProposal("s1", "Nebelhaus");
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions/{session_id}") {
        return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 200, session));
      }
      if (path === "/api/chat/sessions") {
        return Promise.resolve(reply.get("/api/chat/sessions", 200, { items: [sessionSummary("s1")] }));
      }
      return baseGet(path);
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/entities") {
        return Promise.resolve(strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "Nebelhaus", type: "object" })), { body: { novel_id: NOVEL_ID, name: "Nebelhaus", type: "object", aliases: [], tags: [], content: "", relations: [] } })(path, init));
      }
      if (path === "/api/chat/sessions/{session_id}/close") {
        return Promise.resolve(strictReply(reply.post("/api/chat/sessions/{session_id}/close", 500, undefined), { params: { path: { session_id: "s1" } }, body: undefined })(path, init));
      }
      throw new Error(`unexpected POST: ${path}`);
    });

    await renderGraph(`/novels/${NOVEL_ID}/knowledge/graph?interview=s1`);
    const panel = await screen.findByTestId("entity-interview");
    const saveDoor = (await within(panel).findByTestId("entity-interview-save")) as HTMLButtonElement;
    await waitFor(() => expect(saveDoor.disabled).toBe(false));
    fireEvent.click(saveDoor);
    const dialog = await screen.findByTestId("entity-create-dialog");
    fireEvent.click(within(dialog).getByTestId("entity-create-save"));
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    const stayed = await screen.findByTestId("entity-interview");
    await within(stayed).findByText(catalogText(de, "knowledge.interview.endFailed"));

    // Hiding never closes the session: the graph's door reopens the same open
    // interview, and the mark the handover left still shuts its save door.
    fireEvent.click(within(stayed).getByTestId("entity-interview-close"));
    await waitFor(() => expect(screen.queryByTestId("entity-interview")).toBeNull());
    fireEvent.click(screen.getByTestId("graph-new-entity"));
    const reopened = await screen.findByTestId("entity-interview");
    await waitFor(() =>
      expect(
        (within(reopened).getByTestId("entity-interview-save") as HTMLButtonElement).disabled,
      ).toBe(true),
    );

    // Re-selecting it from the list is the same interview: the door stays shut.
    fireEvent.click(within(reopened).getByTestId("entity-interview-sessions"));
    const list = await within(reopened).findByTestId("entity-interview-list");
    fireEvent.click(
      await within(list).findByRole("button", { name: catalogText(de, "knowledge.interview.resume") }),
    );
    await waitFor(() =>
      expect(
        (within(screen.getByTestId("entity-interview")).getByTestId(
          "entity-interview-save",
        ) as HTMLButtonElement).disabled,
      ).toBe(true),
    );
  });

  it("two handed-over interviews are both shut, each until its own end", async () => {
    let first = { ...sessionWithProposal("s1", "Nebelhaus"), name: "Nebelhaus" };
    const second = { ...sessionWithProposal("s2", "Leuchtturm"), name: "Leuchtturm" };
    const closeCalls: Record<string, number> = {};
    api.GET.mockImplementation(
      (path: string, init?: { params?: { path?: { session_id?: string } } }) => {
        if (path === "/api/chat/sessions/{session_id}") {
          return Promise.resolve(
            reply.get("/api/chat/sessions/{session_id}", 200, init?.params?.path?.session_id === "s2" ? second : first),
          );
        }
        if (path === "/api/chat/sessions") {
          return Promise.resolve(reply.get("/api/chat/sessions", 200, { items: [first, second] }));
        }
        return baseGet(path);
      },
    );
    const createOrder = ["Nebelhaus", "Leuchtturm"];
    const closeOrder = ["s1", "s2", "s1"];
    let createSeq = 0;
    let closeSeq = 0;
    api.POST.mockImplementation((path: string, init?: unknown) => {
        if (path === "/api/knowledge/entities") {
          const name = createOrder[createSeq++] ?? "Nebelhaus";
          return Promise.resolve(strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: name === "Leuchtturm" ? "e10" : "e9", name })), { body: { novel_id: NOVEL_ID, name, type: "object", aliases: [], tags: [], content: "", relations: [] } })(path, init));
        }
        if (path === "/api/chat/sessions/{session_id}/close") {
          const id = closeOrder[closeSeq++] ?? "s1";
          closeCalls[id] = (closeCalls[id] ?? 0) + 1;
          // Each handover's close fails; only s1's later end succeeds.
          if (id === "s1" && closeCalls[id] === 2) {
            first = { ...first, closed_at: "2026-11-24T14:30:00Z" };
            return Promise.resolve(strictReply(reply.post("/api/chat/sessions/{session_id}/close", 200, first), { params: { path: { session_id: id } }, body: undefined })(path, init));
          }
          return Promise.resolve(
            strictReply(reply.post("/api/chat/sessions/{session_id}/close", 500, undefined), { params: { path: { session_id: id } }, body: undefined })(path, init),
          );
        }
        throw new Error(`unexpected POST: ${path}`);
    });

    const saveProposal = async (): Promise<HTMLElement> => {
      const panel = screen.getByTestId("entity-interview");
      const door = (await within(panel).findByTestId("entity-interview-save")) as HTMLButtonElement;
      await waitFor(() => expect(door.disabled).toBe(false));
      fireEvent.click(door);
      const dialog = await screen.findByTestId("entity-create-dialog");
      fireEvent.click(within(dialog).getByTestId("entity-create-save"));
      await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
      const stayed = await screen.findByTestId("entity-interview");
      await within(stayed).findByText(catalogText(de, "knowledge.interview.endFailed"));
      // The row landed; only the end failed, so this interview's door is shut.
      expect((within(stayed).getByTestId("entity-interview-save") as HTMLButtonElement).disabled).toBe(
        true,
      );
      return stayed;
    };
    const selectFromList = async (index: number): Promise<HTMLElement> => {
      const panel = screen.getByTestId("entity-interview");
      fireEvent.click(within(panel).getByTestId("entity-interview-sessions"));
      const list = await within(panel).findByTestId("entity-interview-list");
      const open = within(list).getAllByRole("button", {
        name: catalogText(de, "knowledge.interview.resume"),
      });
      fireEvent.click(open[index]!);
      return screen.getByTestId("entity-interview");
    };

    await renderGraph(`/novels/${NOVEL_ID}/knowledge/graph?interview=s1`);
    await screen.findByTestId("entity-interview");
    await saveProposal();

    // The second interview hands over too and its close fails likewise. Its
    // mark must not replace the first one's: two saved proposals, two shut
    // doors.
    let panel = await selectFromList(1);
    await within(panel).findByText("Leuchtturm");
    await saveProposal();

    // Hiding and reopening the panel opens the list's newest open interview
    // (s1): its door is still shut.
    fireEvent.click(within(panel).getByTestId("entity-interview-close"));
    await waitFor(() => expect(screen.queryByTestId("entity-interview")).toBeNull());
    fireEvent.click(screen.getByTestId("graph-new-entity"));
    panel = await screen.findByTestId("entity-interview");
    await within(panel).findByText("Nebelhaus");
    expect(
      (within(panel).getByTestId("entity-interview-save") as HTMLButtonElement).disabled,
    ).toBe(true);

    // Re-selecting either row finds its own door still shut.
    panel = await selectFromList(1);
    await within(panel).findByText("Leuchtturm");
    await waitFor(() =>
      expect(
        (within(panel).getByTestId("entity-interview-save") as HTMLButtonElement).disabled,
      ).toBe(true),
    );
    panel = await selectFromList(0);
    await within(panel).findByText("Nebelhaus");
    await waitFor(() =>
      expect(
        (within(panel).getByTestId("entity-interview-save") as HTMLButtonElement).disabled,
      ).toBe(true),
    );

    // Ending s1 succeeds: its ended face re-livens its own door and spends its
    // own mark, while s2's door stays shut.
    fireEvent.click(within(panel).getByTestId("entity-interview-end"));
    await within(panel).findByText(catalogText(de, "knowledge.interview.endedBanner"));
    await waitFor(() =>
      expect(
        (within(panel).getByTestId("entity-interview-save") as HTMLButtonElement).disabled,
      ).toBe(false),
    );
    // The list's refresh has landed: s1 is closed, s2 is the one open row.
    await waitFor(() =>
      expect(
        queryClient
          .getQueryData<{ id: string; closed_at: string | null }[]>([
            "chat",
            "sessions",
            NOVEL_ID,
            "knowledge.entity",
          ])
          ?.find((row) => row.id === "s1")?.closed_at,
      ).not.toBeNull(),
    );
    fireEvent.click(within(panel).getByTestId("entity-interview-sessions"));
    const list = await within(panel).findByTestId("entity-interview-list");
    fireEvent.click(
      within(list).getByRole("button", { name: catalogText(de, "knowledge.interview.resume") }),
    );
    const reopenedSecond = screen.getByTestId("entity-interview");
    await within(reopenedSecond).findByText("Leuchtturm");
    await waitFor(() =>
      expect(
        (within(reopenedSecond).getByTestId("entity-interview-save") as HTMLButtonElement)
          .disabled,
      ).toBe(true),
    );
  });

  it("the manual create returns focus to the chooser's own button", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    fireEvent.click(screen.getByTestId("graph-new-entity"));
    const panel = await screen.findByTestId("entity-interview");
    const manual = within(panel).getByTestId("entity-interview-manual");
    fireEvent.click(manual);
    const dialog = await screen.findByTestId("entity-create-dialog");
    fireEvent.click(within(dialog).getByTestId("entity-create-cancel"));

    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    // The panel the writer was in stays open, and focus lands on the control
    // that opened the dialog — not on the door that opened the panel.
    expect(screen.getByTestId("entity-interview")).toBeTruthy();
    expect(document.activeElement).toBe(document.getElementById("entity-interview-manual"));
  });

  it("the handover create returns focus to the end door, not the shut save door", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions/{session_id}") {
        return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 200, sessionWithProposal("s1", "Nebelhaus")));
      }
      return baseGet(path);
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/entities") {
        return Promise.resolve(strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "Nebelhaus", type: "object" })), { body: { novel_id: NOVEL_ID, name: "Nebelhaus", type: "object", aliases: [], tags: [], content: "", relations: [] } })(path, init));
      }
      if (path === "/api/chat/sessions/{session_id}/close") {
        return Promise.resolve(strictReply(reply.post("/api/chat/sessions/{session_id}/close", 500, undefined), { params: { path: { session_id: "s1" } }, body: undefined })(path, init));
      }
      throw new Error(`unexpected POST: ${path}`);
    });
    await renderGraph(`/novels/${NOVEL_ID}/knowledge/graph?interview=s1`);
    const panel = await screen.findByTestId("entity-interview");
    const saveDoor = (await within(panel).findByTestId("entity-interview-save")) as HTMLButtonElement;
    await waitFor(() => expect(saveDoor.disabled).toBe(false));
    fireEvent.click(saveDoor);
    const dialog = await screen.findByTestId("entity-create-dialog");
    fireEvent.click(within(dialog).getByTestId("entity-create-save"));

    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    const stayed = screen.getByTestId("entity-interview");
    await within(stayed).findByText(catalogText(de, "knowledge.interview.endFailed"));
    // The proposal became a row: the dialog puts focus on the live end action
    // before it closes, and the modal's return to the now-shut save door
    // no-ops, so the keyboard stands beside the failed end.
    expect((within(stayed).getByTestId("entity-interview-save") as HTMLButtonElement).disabled).toBe(
      true,
    );
    await waitFor(() =>
      expect(document.activeElement).toBe(document.getElementById("entity-interview-end")),
    );
  });

  it("a cancelled handover returns focus to the save door that opened it", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions/{session_id}") {
        return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 200, sessionWithProposal("s1", "Nebelhaus")));
      }
      return baseGet(path);
    });
    await renderGraph(`/novels/${NOVEL_ID}/knowledge/graph?interview=s1`);
    const panel = await screen.findByTestId("entity-interview");
    const saveDoor = (await within(panel).findByTestId("entity-interview-save")) as HTMLButtonElement;
    await waitFor(() => expect(saveDoor.disabled).toBe(false));

    // No create happened, so the door is still live: cancelling the prefilled
    // dialog must return the keyboard to the control that opened it, not to
    // «Interview beenden» beside it (Enter there would end the interview).
    fireEvent.click(saveDoor);
    let dialog = await screen.findByTestId("entity-create-dialog");
    fireEvent.click(within(dialog).getByTestId("entity-create-cancel"));
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    expect(screen.getByTestId("entity-interview")).toBeTruthy();
    expect((saveDoor as HTMLButtonElement).disabled).toBe(false);
    expect(document.activeElement).toBe(document.getElementById("entity-interview-save"));

    // A second cancel lands there again: the opener's contract is per opening.
    fireEvent.click(saveDoor);
    dialog = await screen.findByTestId("entity-create-dialog");
    fireEvent.click(within(dialog).getByTestId("entity-create-cancel"));
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());
    expect(document.activeElement).toBe(document.getElementById("entity-interview-save"));
  });

  it("the ended interview's handover dialog returns focus to the live save door", async () => {
    let session = sessionWithProposal("s1", "Nebelhaus");
    let closeCalls = 0;
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions/{session_id}") {
        return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 200, session));
      }
      return baseGet(path);
    });
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/entities") {
        return Promise.resolve(strictReply(reply.post("/api/knowledge/entities", 201, entityRow({ id: "e9", name: "Nebelhaus", type: "object" })), { body: { novel_id: NOVEL_ID, name: "Nebelhaus", type: "object", aliases: [], tags: [], content: "", relations: [] } })(path, init));
      }
      if (path === "/api/chat/sessions/{session_id}/close") {
        closeCalls += 1;
        if (closeCalls === 1) {
          session = { ...session, closed_at: "2026-11-24T14:30:00Z" };
          return Promise.resolve(strictReply(reply.post("/api/chat/sessions/{session_id}/close", 200, session), { params: { path: { session_id: "s1" } }, body: undefined })(path, init));
        }
        return Promise.resolve(strictReply(reply.post("/api/chat/sessions/{session_id}/close", 500, undefined), { params: { path: { session_id: "s1" } }, body: undefined })(path, init));
      }
      throw new Error(`unexpected POST: ${path}`);
    });

    await renderGraph(`/novels/${NOVEL_ID}/knowledge/graph?interview=s1`);
    const panel = await screen.findByTestId("entity-interview");
    const saveDoor = (await within(panel).findByTestId("entity-interview-save")) as HTMLButtonElement;
    await waitFor(() => expect(saveDoor.disabled).toBe(false));

    // The interview ends first; the ended face keeps the proposal savable.
    fireEvent.click(within(panel).getByTestId("entity-interview-end"));
    await within(panel).findByText(catalogText(de, "knowledge.interview.endedBanner"));
    await waitFor(() => expect(saveDoor.disabled).toBe(false));

    // The ended interview hands its proposal over: the row lands, the close
    // fails, and the panel stays on the ended face — the end action is gone.
    fireEvent.click(saveDoor);
    const dialog = await screen.findByTestId("entity-create-dialog");
    fireEvent.click(within(dialog).getByTestId("entity-create-save"));
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());

    const stayed = screen.getByTestId("entity-interview");
    expect(within(stayed).queryByTestId("entity-interview-end")).toBeNull();
    // The save door is the one live control the writer acts on next, so the
    // dialog names it, not the end door the ended face does not render.
    await waitFor(() =>
      expect(document.activeElement).toBe(document.getElementById("entity-interview-save")),
    );
  });

  it("a closed interview dialog leaves no prefill for the next manual door", async () => {
    api.GET.mockImplementation((path: string) => {
      if (path === "/api/chat/sessions/{session_id}") {
        return Promise.resolve(reply.get("/api/chat/sessions/{session_id}", 200, sessionWithProposal("s1", "Nebelhaus")));
      }
      if (path === "/api/chat/sessions") {
        // Production's shape: the open session is the list's, so the door's
        // truth and the URL agree on it.
        return Promise.resolve(reply.get("/api/chat/sessions", 200, { items: [sessionSummary("s1")] }));
      }
      return baseGet(path);
    });
    await renderGraph(`/novels/${NOVEL_ID}/knowledge/graph?interview=s1`);
    const panel = await screen.findByTestId("entity-interview");
    const saveDoor = (await within(panel).findByTestId("entity-interview-save")) as HTMLButtonElement;
    await waitFor(() => expect(saveDoor.disabled).toBe(false));

    fireEvent.click(saveDoor);
    const prefilled = await screen.findByTestId("entity-create-dialog");
    expect(within(prefilled).getByText(catalogText(de, "knowledge.create.sourceInterview"))).toBeTruthy();
    fireEvent.click(within(prefilled).getByTestId("entity-create-cancel"));
    await waitFor(() => expect(screen.queryByTestId("entity-create-dialog")).toBeNull());

    // Closing the handover dialog drops its draft. The door then opens the
    // open session the list carries, as production does; the list's «Neues
    // Interview» is the manual door's path to the chooser. It must open the
    // empty form, not the interview's proposal again.
    fireEvent.click(within(screen.getByTestId("entity-interview")).getByTestId("entity-interview-close"));
    await waitFor(() => expect(screen.queryByTestId("entity-interview")).toBeNull());
    fireEvent.click(screen.getByTestId("graph-new-entity"));
    const reopened = await screen.findByTestId("entity-interview");
    expect(within(reopened).queryByTestId("entity-interview-start")).toBeNull();
    expect(within(reopened).getByTestId("entity-interview-proposal").textContent).toContain(
      "Nebelhaus",
    );
    fireEvent.click(within(reopened).getByTestId("entity-interview-sessions"));
    const list = await within(reopened).findByTestId("entity-interview-list");
    fireEvent.click(within(list).getByRole("button", { name: catalogText(de, "knowledge.interview.newInterview") }));
    const chooser = await screen.findByTestId("entity-interview");
    fireEvent.click(within(chooser).getByTestId("entity-interview-manual"));
    const manual = await screen.findByTestId("entity-create-dialog");
    expect(within(manual).getByText(catalogText(de, "knowledge.create.manualBadge"))).toBeTruthy();
    expect((within(manual).getByTestId("entity-create-name") as HTMLInputElement).value).toBe("");
  });
});

describe("the subbar's sibling door (W5 Task 5 — the two surfaces connect)", () => {
  it("the dossiers door opens the dossiers page, carrying the selection across", async () => {
    const router = await renderGraph();
    const nodes = await screen.findAllByTestId("graph-node");
    fireEvent.click(within(nodes[0]!).getByRole("button"));
    await screen.findByTestId("entity-dossier");
    fireEvent.click(screen.getByTestId("graph-dossiers-door"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/dossiers`));
    expect(router.state.location.search).toEqual({ entity: "e1" });
  });

  it("with no selection the door opens the dossiers unscoped", async () => {
    const router = await renderGraph();
    await screen.findAllByTestId("graph-node");
    fireEvent.click(screen.getByTestId("graph-dossiers-door"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/dossiers`));
    expect(router.state.location.search).toEqual({});
  });

  it("a dead id on the URL never travels — the door carries only a living selection", async () => {
    const router = await renderGraph(`/novels/${NOVEL_ID}/knowledge/graph?entity=ghost`);
    await screen.findAllByTestId("graph-node");
    // The unresolvable param opens no dossier; the door must not hand the
    // ghost to the sibling surface.
    expect(screen.queryByTestId("entity-dossier")).toBeNull();
    fireEvent.click(screen.getByTestId("graph-dossiers-door"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/dossiers`));
    expect(router.state.location.search).toEqual({});
  });

  it("the sources door opens the archive unscoped — documents are the library's, not an entity's (Task 6)", async () => {
    const router = await renderGraph();
    const nodes = await screen.findAllByTestId("graph-node");
    fireEvent.click(within(nodes[0]!).getByRole("button"));
    await screen.findByTestId("entity-dossier");
    fireEvent.click(screen.getByTestId("graph-sources-door"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/novels/${NOVEL_ID}/knowledge/sources`));
    expect(router.state.location.search).toEqual({});
  });
});

describe("the viewport wakes on an uncached load (Codacy fix — PR #912)", () => {
  it("frames the late-mounting canvas by its measured size, not the 800×600 default", async () => {
    stubCanvasRect(1200, 900);
    const resolve = deferredEntities();
    await renderGraph();
    expect(await screen.findByTestId("graph-loading")).toBeTruthy();
    resolve([MAYA, ARIA, STATION, RELIKT]);
    expect(await screen.findAllByTestId("graph-node")).toHaveLength(4);
    // The framing must be the pure fit of the same web in the MEASURED
    // viewport — the bug framed for the 800×600 default because the
    // measure pass ran while the container did not exist yet, then never
    // again. 72 is the page's fit padding; 1200×900 the stubbed canvas.
    const layout = layoutGraph([MAYA, ARIA, STATION, RELIKT], relations);
    const expected = fitTransform(graphBounds(layout.values()), 1200, 900, 72);
    const actual = worldTransform();
    expect(actual.x).toBeCloseTo(expected.x, 2);
    expect(actual.y).toBeCloseTo(expected.y, 2);
    expect(actual.k).toBeCloseTo(expected.k, 4);
  });

  it("the wheel listener installs on the late-mounting canvas — the wheel zooms", async () => {
    stubCanvasRect(1200, 900);
    const resolve = deferredEntities();
    await renderGraph();
    expect(await screen.findByTestId("graph-loading")).toBeTruthy();
    resolve([MAYA, ARIA, STATION, RELIKT]);
    expect(await screen.findAllByTestId("graph-node")).toHaveLength(4);
    const before = worldScale();
    fireEvent.wheel(screen.getByTestId("graph-canvas"), { deltaY: -240, clientX: 500, clientY: 400 });
    await waitFor(() => expect(worldScale()).toBeGreaterThan(before));
  });
});

describe("a resize keeps your zoom (review fix — round 2)", () => {
  it("the observer's new size updates the measure and the honest reset, never the user's view", async () => {
    resizeObservers = [];
    vi.stubGlobal("ResizeObserver", ResizeObserverStub);
    stubCanvasRect(1200, 900);
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    // Exactly one observer watches the canvas.
    expect(resizeObservers).toHaveLength(1);
    const fit = worldScale();
    fireEvent.click(screen.getByTestId("zoom-in"));
    await waitFor(() => expect(worldScale()).toBeGreaterThan(fit));
    const zoomed = screen.getByTestId("graph-world").style.transform;
    // A resize arrives: the new rect reaches the measure, and the view
    // keeps the user's zoom — only the first-ever measure reframes.
    stubCanvasRect(900, 700);
    act(() => {
      resizeObservers[0]!.callback([], resizeObservers[0]! as unknown as ResizeObserver);
    });
    expect(screen.getByTestId("graph-world").style.transform).toBe(zoomed);
    // The honest reset frames with the MEASURED new size, not the stale one.
    fireEvent.click(screen.getByTestId("reset-view"));
    const layout = layoutGraph(entities, relations);
    const expected = fitTransform(graphBounds(layout.values()), 900, 700, 72);
    await waitFor(() => {
      const actual = worldTransform();
      expect(actual.x).toBeCloseTo(expected.x, 2);
      expect(actual.y).toBeCloseTo(expected.y, 2);
      expect(actual.k).toBeCloseTo(expected.k, 4);
    });
  });
});

describe("parallel edges between the same pair separate (Codacy fix — PR #912)", () => {
  it("two relations on one pair bow apart — distinct curves, distinct labels, both notes reachable", async () => {
    relations = [
      R1,
      relationRow({ id: "r4", from_entity_id: "e1", to_entity_id: "e2", relation_type: "related_to", note: "Zweite Sicht." }),
    ];
    await renderGraph();
    const edges = await screen.findAllByTestId("graph-edge");
    expect(edges).toHaveLength(2);
    expect(edgePath(edges[0]!)).not.toBe(edgePath(edges[1]!));
    expect(edgeLabel(edges[0]!)).not.toBe(edgeLabel(edges[1]!));
    // Each curve still opens its own popover — the anchor follows each
    // curve's own midpoint, so the earlier note is reachable again.
    fireEvent.click(edges[0]!);
    expect(await screen.findByTestId("edge-popover")).toBeTruthy();
    fireEvent.click(within(screen.getByTestId("edge-popover")).getByRole("button", { name: catalogText(de, "knowledge.graph.closeNote") }));
    await waitFor(() => expect(screen.queryByTestId("edge-popover")).toBeNull());
    fireEvent.click(edges[1]!);
    const popover = await screen.findByTestId("edge-popover");
    expect(within(popover).getByText("Zweite Sicht.")).toBeTruthy();
  });

  it("a single edge on a pair keeps the straight centre line", async () => {
    await renderGraph();
    for (const edge of await screen.findAllByTestId("graph-edge")) {
      expect(edgePath(edge)).toMatch(/^M -?\d+(?:\.\d+)? -?\d+(?:\.\d+)? L /);
      expect(edgePath(edge)).not.toContain(" Q ");
    }
  });

  it("reciprocal pairs — A→B and B→A — separate too", async () => {
    relations = [
      R1,
      relationRow({ id: "r4", from_entity_id: "e2", to_entity_id: "e1", relation_type: "related_to", note: null }),
    ];
    await renderGraph();
    const edges = await screen.findAllByTestId("graph-edge");
    expect(edges).toHaveLength(2);
    expect(edgePath(edges[0]!)).not.toBe(edgePath(edges[1]!));
    expect(edgeLabel(edges[0]!)).not.toBe(edgeLabel(edges[1]!));
  });

  it("two same-direction parallels end in distinct arrowheads (review fix — round 2)", async () => {
    relations = [
      R1,
      relationRow({ id: "r4", from_entity_id: "e1", to_entity_id: "e2", relation_type: "related_to", note: null }),
    ];
    await renderGraph();
    const edges = await screen.findAllByTestId("graph-edge");
    expect(edges).toHaveLength(2);
    const arrows = edges.map((edge) => edge.querySelector("polygon")?.getAttribute("points") ?? "");
    expect(arrows[0]).not.toBe(arrows[1]);
  });
});

describe("the canon's names seat the web, never the server's fresh UUIDs (#978)", () => {
  const FRESH_MAYA = entityRow({
    id: "f0e1d2c3-b4a5-4968-8778-99aabbccddee",
    name: "Dr. Maya Chen",
    content: "Leitende Bio-Physikerin.",
  });
  const FRESH_ARIA = entityRow({
    id: "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
    name: "ARIA",
    content: "Autonome Schiffs-KI.",
  });
  const FRESH_STATION = entityRow({
    id: "9f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a",
    name: "Station 7",
    type: "location",
    content: "Nevada Deep-Array.",
  });
  const FRESH_RELIKT = entityRow({
    id: "4a5b6c7d-8e9f-4a0b-8c1d-2e3f4a5b6c7d",
    name: "Relikt",
    type: "object",
    content: "",
  });

  it("draws every card in the same seat when the rows carry fresh ids", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const before = nodeSeatsByText();
    expect(Object.keys(before)).toHaveLength(4);

    cleanup();
    queryClient.clear();
    entities = [FRESH_MAYA, FRESH_ARIA, FRESH_STATION, FRESH_RELIKT];
    relations = [
      relationRow({ id: "aaaaaaaa-1111-4111-8111-111111111111", from_entity_id: FRESH_MAYA.id, to_entity_id: FRESH_ARIA.id, relation_type: "ally_of", note: "Symbiotische Co-Pilotin." }),
      relationRow({ id: "bbbbbbbb-2222-4222-8222-222222222222", from_entity_id: FRESH_MAYA.id, to_entity_id: FRESH_STATION.id, relation_type: "located_in", note: "Suchziel." }),
      relationRow({ id: "cccccccc-3333-4333-8333-333333333333", from_entity_id: FRESH_ARIA.id, to_entity_id: FRESH_STATION.id, relation_type: "related_to", note: null }),
    ];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    expect(nodeSeatsByText()).toEqual(before);
  });

  it("seats distinguishable parallel arcs by content when their ids swap", async () => {
    const ally = relationRow({
      id: "aaaaaaaa-1111-4111-8111-111111111111",
      from_entity_id: "e1",
      to_entity_id: "e2",
      relation_type: "ally_of",
      note: "Erste Sicht.",
    });
    const related = relationRow({
      id: "bbbbbbbb-2222-4222-8222-222222222222",
      from_entity_id: "e1",
      to_entity_id: "e2",
      relation_type: "related_to",
      note: "Zweite Sicht.",
    });
    relations = [ally, related];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const before = curvesByLabel();

    cleanup();
    queryClient.clear();
    relations = [
      { ...ally, id: related.id },
      { ...related, id: ally.id },
    ];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    expect(curvesByLabel()).toEqual(before);
  });

  it("keeps each direction's bow when the pair's UUID order reverses", async () => {
    // ARIA sorts before Dr. Maya Chen by name; the two UUID sets put the
    // pair in opposite raw orders, which is exactly what used to mirror
    // the arcs. Two edges run each way, so the slot order and the side
    // cannot cancel out as they would for a lone pair.
    const mayaFirst = entityRow({
      id: "11111111-1111-4111-8111-111111111111",
      name: "Dr. Maya Chen",
      content: "Leitende Bio-Physikerin.",
    });
    const ariaFirst = entityRow({
      id: "22222222-2222-4222-8222-222222222222",
      name: "ARIA",
      content: "Autonome Schiffs-KI.",
    });
    const forthAlly = relationRow({
      id: "aaaaaaaa-1111-4111-8111-111111111111",
      from_entity_id: mayaFirst.id,
      to_entity_id: ariaFirst.id,
      relation_type: "ally_of",
      note: "Hin, verbündet.",
    });
    const forthPlace = relationRow({
      id: "bbbbbbbb-2222-4222-8222-222222222222",
      from_entity_id: mayaFirst.id,
      to_entity_id: ariaFirst.id,
      relation_type: "located_in",
      note: "Hin, verortet.",
    });
    const backRelated = relationRow({
      id: "cccccccc-3333-4333-8333-333333333333",
      from_entity_id: ariaFirst.id,
      to_entity_id: mayaFirst.id,
      relation_type: "related_to",
      note: "Zurück, verwandt.",
    });
    const backEnemy = relationRow({
      id: "dddddddd-4444-4444-8444-444444444444",
      from_entity_id: ariaFirst.id,
      to_entity_id: mayaFirst.id,
      relation_type: "enemy_of",
      note: "Zurück, feindlich.",
    });
    entities = [mayaFirst, ariaFirst];
    relations = [forthAlly, forthPlace, backRelated, backEnemy];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const before = curvesByLabel();
    expect(Object.keys(before)).toHaveLength(4);
    expect(new Set(Object.values(before)).size).toBe(4);

    cleanup();
    queryClient.clear();
    const mayaLast = { ...mayaFirst, id: "99999999-9999-4999-8999-999999999999" };
    const ariaLast = { ...ariaFirst, id: "00000000-0000-4000-8000-000000000000" };
    entities = [mayaLast, ariaLast];
    relations = [
      { ...forthAlly, id: "eeeeeeee-5555-4555-8555-555555555555", from_entity_id: mayaLast.id, to_entity_id: ariaLast.id },
      { ...forthPlace, id: "ffffffff-6666-4666-8666-666666666666", from_entity_id: mayaLast.id, to_entity_id: ariaLast.id },
      { ...backRelated, id: "77777777-7777-4777-8777-777777777777", from_entity_id: ariaLast.id, to_entity_id: mayaLast.id },
      { ...backEnemy, id: "88888888-8888-4888-8888-888888888888", from_entity_id: ariaLast.id, to_entity_id: mayaLast.id },
    ];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    // Same labeled arcs, same sides: the canonical pair order and the
    // canonical direction decide the bow, never the raw UUIDs.
    expect(curvesByLabel()).toEqual(before);
  });
});

describe("a self-loop clears its node card (Codacy fix — PR #912)", () => {
  // The card's render carries its width from NODE_CARD_WIDTH — 240px,
  // half-width 120. The test pins the literal on purpose: it is the drift
  // guard that keeps whatever the geometry derives from honest against the
  // render's real width.
  const CARD_HALF = 120;

  function selfLoopEdge(): Element {
    const loop = screen
      .getAllByTestId("graph-edge")
      .find((edge) => edge.getAttribute("data-edge-id") === "r9");
    expect(loop).toBeTruthy();
    return loop as Element;
  }

  it("the loop's arc, arrow and label stand outside the card's real bounds", async () => {
    entities = [MAYA, ARIA];
    relations = [
      R1,
      relationRow({ id: "r9", from_entity_id: "e1", to_entity_id: "e1", relation_type: "related_to", note: "Selbstbezug." }),
    ];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const loop = selfLoopEdge();
    const home = layoutGraph(entities, relations).get("e1");
    expect(home).toBeTruthy();
    // Every x of the drawn arc clears the card's half-width — the card
    // renders OVER the svg, so anything inside its bounds is unreachable.
    for (const x of xValues(edgePath(loop))) expect(x).toBeGreaterThan((home as { x: number }).x + CARD_HALF);
    for (const x of xValues(loop.querySelector("polygon")?.getAttribute("points") ?? "")) {
      expect(x).toBeGreaterThan((home as { x: number }).x + CARD_HALF);
    }
    const translate = /translate\(([-\d.]+), ([-\d.]+)\)/.exec(edgeLabel(loop));
    expect(translate).toBeTruthy();
    expect(Number(translate?.[1])).toBeGreaterThan((home as { x: number }).x + CARD_HALF);
  });

  it("the looped edge stays a reachable button that opens its note", async () => {
    entities = [MAYA, ARIA];
    relations = [
      R1,
      relationRow({ id: "r9", from_entity_id: "e1", to_entity_id: "e1", relation_type: "related_to", note: "Selbstbezug." }),
    ];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const loop = selfLoopEdge();
    expect(loop.getAttribute("role")).toBe("button");
    expect(loop.getAttribute("tabindex")).toBe("0");
    expect(loop.getAttribute("aria-label")).toContain("Dr. Maya Chen → Dr. Maya Chen");
    fireEvent.click(loop);
    const popover = await screen.findByTestId("edge-popover");
    expect(within(popover).getByText("Selbstbezug.")).toBeTruthy();
  });

  it("a lone self-loop keeps the round's exact pinned shape", async () => {
    entities = [MAYA, ARIA];
    relations = [
      R1,
      relationRow({ id: "r9", from_entity_id: "e1", to_entity_id: "e1", relation_type: "related_to", note: "Selbstbezug." }),
    ];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const home = layoutGraph(entities, relations).get("e1") as { x: number; y: number };
    const standX = home.x + CARD_HALF + 10;
    const bowX = home.x + CARD_HALF + 84;
    // The fan must not move the lone loop: standX, bowX and the cubic's
    // true t=0.5 midpoint stay exactly the round's constants.
    expect(edgePath(selfLoopEdge())).toBe(
      `M ${standX} ${home.y - 30} C ${bowX} ${home.y - 88}, ${bowX} ${home.y + 88}, ${standX} ${home.y + 30}`,
    );
    expect(edgeLabel(selfLoopEdge())).toBe(`translate(${(standX + 3 * bowX) / 4}, ${home.y})`);
  });
});

describe("multiple self-loops on one node fan apart (review fix — round 2)", () => {
  const CARD_HALF = 120;

  function edgeById(id: string): Element {
    const edge = screen.getAllByTestId("graph-edge").find((candidate) => candidate.getAttribute("data-edge-id") === id);
    expect(edge).toBeTruthy();
    return edge as Element;
  }

  it("two loops on one node draw distinct arcs and distinct labels, both clear of the card", async () => {
    entities = [MAYA, ARIA];
    relations = [
      R1,
      relationRow({ id: "r9", from_entity_id: "e1", to_entity_id: "e1", relation_type: "related_to", note: "Selbstbezug." }),
      relationRow({ id: "r10", from_entity_id: "e1", to_entity_id: "e1", relation_type: "ally_of", note: null }),
    ];
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const first = edgeById("r9");
    const second = edgeById("r10");
    expect(edgePath(first)).not.toBe(edgePath(second));
    expect(edgeLabel(first)).not.toBe(edgeLabel(second));
    // Both arcs stay outside the card's real half-width — the fan moves
    // them apart, never back under the card.
    const home = layoutGraph(entities, relations).get("e1") as { x: number };
    for (const x of [...xValues(edgePath(first)), ...xValues(edgePath(second))]) {
      expect(x).toBeGreaterThan(home.x + CARD_HALF);
    }
  });
});

describe("Task 7: the graph page carries one visible h1 in every state", () => {
  it("the empty canon still stands under the h1, on the shared subbar strip", async () => {
    entities = [];
    relations = [];
    await renderGraph();
    await screen.findByTestId("graph-empty");
    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(headings[0]!.textContent).toContain(catalogText(de, "knowledge.graph.title"));
    const strip = headings[0]!.closest("div");
    expect(strip?.className).toContain("bg-surface-container-low");
    // The search hit area meets the 24px floor (D3): the input itself,
    // not only its wrapping label, carries the minimum height.
    expect(screen.getByTestId("graph-search").className).toContain("min-h-6");
  });

  it("the filled graph keeps exactly one h1 above the dossier h2", async () => {
    await renderGraph();
    await screen.findAllByTestId("graph-node");
    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    // The node cards name their transitioned properties (#1388).
    const nodeButton = within(screen.getAllByTestId("graph-node")[0]!).getByRole("button");
    expect(nodeButton.className).not.toContain("transition-all");
    expect(nodeButton.className).toContain("transition-[border-color,box-shadow]");
  });
});

describe("Task 7 fix round 1: the edge's click stroke meets the floor (D3)", () => {
  it("the transparent click stroke is 24px wide", async () => {
    await renderGraph();
    const edge = (await screen.findAllByTestId("graph-edge"))[0]!;
    const widths = [...edge.querySelectorAll("path")].map((path) => path.getAttribute("stroke-width"));
    expect(widths).toContain("24");
  });
});
