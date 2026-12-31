// @vitest-environment jsdom
/**
 * The Lore & Graph dock face (#870) — the writing workspace's second dock
 * tab: a compact neighbourhood glance at the entity the route's `entity`
 * search param names (the URL is the selection's whole truth, the dock
 * discipline's own rule), deep-linking to the knowledge graph page, over
 * the shell's entity/relation reads. The context-sources card below it
 * carries the scene's attached passages (#1312): chips with the document
 * title and a truncated excerpt, the budget-overflow hint when the server
 * marks a passage excluded, a picker (library search or document browse)
 * that attaches one passage per open, and a detach confirm that removes
 * only the link. The target scene is the route's scene search param —
 * the graph's entity focus never retargets attachments.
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
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type {
  Chapter,
  Chunk,
  Entity,
  Hit,
  KnowledgeDocument,
  Relation,
  Scene,
  ScenePassage,
} from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { catalogText, de, en } from "@shell/lib/test/catalogs";

import { LoreGraphDock } from "./LoreGraphDock";

const api = apiMock();

async function returnedStatus(mock: Mock, index = 0): Promise<number> {
  const result = mock.mock.results[index];
  expect(result?.type).toBe("return");
  return ((await result!.value) as { response: Response }).response.status;
}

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
    scope: overrides.scope ?? "volume",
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

const SCENE_ID = "22222222-2222-2222-2222-222222222222";

const ATTACH_EXPECTATION = {
  params: { path: { scene_id: SCENE_ID } },
  body: { chunk_id: "chunk-2" },
};

const DETACH_EXPECTATION = {
  params: { path: { scene_id: SCENE_ID, passage_id: "sp-1" } },
};

function chapterRow(overrides: Partial<Chapter> = {}): Chapter {
  return {
    id: "c1",
    novel_id: NOVEL_ID,
    title: "Kapitel",
    position: 0,
    scene_count: 1,
    target_words: null,
    word_count: 0,
    created_at: "2026-11-18T10:00:00Z",
    updated_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

function sceneRow(overrides: Partial<Scene> = {}): Scene {
  return {
    id: SCENE_ID,
    chapter_id: "c1",
    title: "Szene",
    body: "Prosa",
    setting: null,
    story_time: null,
    position: 2,
    word_count: 1,
    body_version: "v-default",
    created_at: "2026-11-18T10:00:00Z",
    updated_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

let chapterQueue: Chapter[];
let sceneQueue: Scene[];
function passageRow(overrides: Partial<ScenePassage> = {}): ScenePassage {
  return {
    id: "sp-1",
    scene_id: SCENE_ID,
    chunk_id: "chunk-1",
    document_id: "doc-1",
    document_title: "Field Notes",
    text: "Ein langer Abschnitt über das Signal der Forschungsstation.",
    chunk_position: 0,
    position: 0,
    included: true,
    ...overrides,
  };
}

function documentRow(overrides: Partial<KnowledgeDocument> = {}): KnowledgeDocument {
  return {
    id: "doc-1",
    title: "Field Notes",
    byte_size: 1234,
    chunk_count: 2,
    stale: false,
    created_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

function chunkRow(overrides: Partial<Chunk> = {}): Chunk {
  return {
    id: "chunk-1",
    document_id: "doc-1",
    position: 0,
    text: "Ein langer Abschnitt über das Signal der Forschungsstation.",
    created_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

function hitRow(overrides: Partial<Hit> = {}): Hit {
  return {
    chunk_id: "chunk-2",
    document_id: "doc-1",
    document_title: "Field Notes",
    text: "Das Signal antwortet im selben Takt wie die Gezeiten.",
    score: 0.91,
    ...overrides,
  };
}

let passageQueue: ScenePassage[];
let passageList404 = false;
let passageListErrorStatus: 500 | undefined;
let passageListPending = false;
let failSearch = false;
let documentQueue: KnowledgeDocument[];
let chunkQueue: Chunk[];
let searchHits: Hit[];
let expectedSearchQuery: string | null = null;

/** The wire facts a POST attach resolves a chunk id against: its document
 *  and text, so the mock builds the attached row the way the server would. */
const chunkMeta = new Map<
  string,
  { document_id: string; document_title: string; text: string; chunk_position: number }
>();

function seedChunkMeta(): void {
  chunkMeta.clear();
  for (const passage of passageQueue) {
    chunkMeta.set(passage.chunk_id, {
      document_id: passage.document_id,
      document_title: passage.document_title,
      text: passage.text,
      chunk_position: passage.chunk_position,
    });
  }
  for (const chunk of chunkQueue) {
    chunkMeta.set(chunk.id, {
      document_id: chunk.document_id,
      document_title:
        documentQueue.find((doc) => doc.id === chunk.document_id)?.title ?? "Field Notes",
      text: chunk.text,
      chunk_position: chunk.position,
    });
  }
  for (const hit of searchHits) {
    chunkMeta.set(hit.chunk_id, {
      document_id: hit.document_id,
      document_title: hit.document_title,
      text: hit.text,
      chunk_position: 0,
    });
  }
}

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
    validateSearch: (search: Record<string, unknown>): { entity?: string; scene?: string } => {
      const entity = search.entity;
      const scene = search.scene;
      return {
        ...(typeof entity === "string" && entity !== "" ? { entity } : {}),
        ...(typeof scene === "string" && scene !== "" ? { scene } : {}),
      };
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
  chapterQueue = [chapterRow()];
  sceneQueue = [sceneRow()];
  passageQueue = [];
  passageList404 = false;
  passageListErrorStatus = undefined;
  passageListPending = false;
  failSearch = false;
  documentQueue = [documentRow()];
  chunkQueue = [chunkRow(), chunkRow({ id: "chunk-2", position: 1, text: "Das Signal antwortet im selben Takt wie die Gezeiten." })];
  searchHits = [];
  expectedSearchQuery = null;
  api.GET.mockImplementation(
    async (
      path: string,
      init?: { params?: { path?: Record<string, string> } },
    ) => {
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
      if (path === "/api/writing/scenes/{scene_id}/passages") {
        if (passageListPending) {
          return new Promise(() => {});
        }
        if (passageList404) {
          return reply.get(path, 404, { detail: "scene not found" });
        }
        if (passageListErrorStatus !== undefined) {
          return reply.get(path, passageListErrorStatus, undefined);
        }
        const sceneId = init?.params?.path?.scene_id;
        return reply.get(
          path,
          200,
          passageQueue.filter((passage) => passage.scene_id === sceneId),
        );
      }
      if (path === "/api/knowledge/documents") {
        return reply.get(path, 200, documentQueue);
      }
      if (path === "/api/writing/novels/{novel_id}/chapters") {
        return reply.get(path, 200, chapterQueue);
      }
      if (path === "/api/writing/chapters/{chapter_id}/scenes") {
        const chapterId = init?.params?.path?.chapter_id;
        return reply.get(
          path,
          200,
          sceneQueue.filter((scene) => scene.chapter_id === chapterId),
        );
      }
      if (path === "/api/knowledge/documents/{document_id}/chunks") {
        const documentId = init?.params?.path?.document_id;
        return reply.get(
          path,
          200,
          chunkQueue.filter((chunk) => chunk.document_id === documentId),
        );
      }
      throw new Error(`unexpected GET: ${path}`);
    },
  );
  api.POST.mockImplementation(
    async (
      path: string,
      init?: {
        params?: { path?: Record<string, string> };
        body?: { chunk_id?: string };
      },
    ) => {
      if (path === "/api/knowledge/search") {
        if (expectedSearchQuery === null) throw new Error(`unexpected search POST: ${path}`);
        const answer = failSearch
          ? reply.post("/api/knowledge/search", 500, undefined)
          : reply.post("/api/knowledge/search", 200, searchHits);
        return strictReply(answer, {
          body: { query: expectedSearchQuery, limit: 5 },
        })(path, init);
      }
      if (path === "/api/writing/scenes/{scene_id}/passages") {
        const sceneId = init?.params?.path?.scene_id ?? SCENE_ID;
        const chunkId = init?.body?.chunk_id ?? "";
        if (
          passageQueue.some(
            (passage) => passage.chunk_id === chunkId && passage.scene_id === sceneId,
          )
        ) {
          return strictReply(
            reply.post("/api/writing/scenes/{scene_id}/passages", 409, {
              detail: "this passage is already attached to this scene",
            }),
            ATTACH_EXPECTATION,
          )(path, init);
        }
        seedChunkMeta();
        const meta = chunkMeta.get(chunkId);
        const row: ScenePassage = {
          id: `sp-${chunkId}`,
          scene_id: sceneId,
          chunk_id: chunkId,
          document_id: meta?.document_id ?? "doc-1",
          document_title: meta?.document_title ?? "Field Notes",
          text: meta?.text ?? "",
          chunk_position: meta?.chunk_position ?? 0,
          position: passageQueue.length,
          included: true,
        };
        const answer = reply.post("/api/writing/scenes/{scene_id}/passages", 201, row);
        const validated = strictReply(answer, ATTACH_EXPECTATION)(path, init);
        passageQueue = [...passageQueue, row];
        return validated;
      }
      throw new Error(`unexpected POST: ${path}`);
    },
  );
  api.DELETE.mockImplementation(
    async (
      path: string,
      init?: { params?: { path?: Record<string, string> } },
    ) => {
      if (path === "/api/writing/scenes/{scene_id}/passages/{passage_id}") {
        const passageId = init?.params?.path?.passage_id ?? "";
        const answer = reply.delete(
          "/api/writing/scenes/{scene_id}/passages/{passage_id}",
          204,
          undefined,
        );
        const validated = strictReply(answer, DETACH_EXPECTATION)(path, init);
        passageQueue = passageQueue.filter((passage) => passage.id !== passageId);
        return validated;
      }
      throw new Error(`unexpected DELETE: ${path}`);
    },
  );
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
    expect(chips[1]).toBeDefined();
    fireEvent.click(chips[1]!); // ARIA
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
    fireEvent.click(within(card).getByRole("button", { name: catalogText(de, "writing.loreDock.openGraph") }));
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
    expect(within(card).getByText(catalogText(de, "writing.loreDock.noRelations"))).toBeTruthy();
  });

  it("an empty novel owes the empty face — no glance, no invented centre, graph door still open", async () => {
    entityQueue = [];
    relationQueue = [];
    const router = await renderFace();
    const card = await screen.findByTestId("lore-graph");
    expect(await within(card).findByText(catalogText(de, "writing.loreDock.empty"))).toBeTruthy();
    // No glance drawn (the empty face's own glyph aside).
    expect(card.querySelector("svg[viewBox='0 0 260 180']")).toBeNull();
    expect(within(card).queryAllByTestId("lore-neighbour-chip")).toHaveLength(0);
    // The graph door stays enabled on a settled empty canon and navigates
    // with no selection — the graph page validates `entity` optional.
    const open = within(card).getByRole("button", { name: catalogText(de, "writing.loreDock.openGraph") });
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
    expect(alert.textContent).toContain(catalogText(de, "writing.loreDock.failed"));
    failEntities = false;
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "writing.loreDock.retry") }));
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
    expect(alert.textContent).toContain(catalogText(de, "writing.loreDock.failed"));
    failRelations = false;
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "writing.loreDock.retry") }));
    const card = await screen.findByTestId("lore-graph");
    await waitFor(() =>
      expect(card.querySelector("svg")?.textContent).toContain("Forschungsstation 7"),
    );
    const chips = await within(card).findAllByTestId("lore-neighbour-chip");
    expect(chips.map((chip) => chip.textContent)).toEqual(["Maya Chen", "ARIA", "Horizon Station"]);
  });
});

describe("the context-sources card carries the scene's attached passages (#1312)", () => {
  it("with a scene param and an empty list the attach door stands open over the neutral placeholder — no invented chips", async () => {
    passageQueue = [];
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    expect(within(contexts).getByText(catalogText(de, "writing.loreDock.contexts"))).toBeTruthy();
    const attach = within(contexts).getByRole("button", {
      name: catalogText(de, "writing.loreDock.attachSource"),
    });
    await waitFor(() => expect(attach.hasAttribute("disabled")).toBe(false));
    // The standing neutral placeholder — and no chip invented for an empty scene.
    expect(await within(contexts).findByText("—")).toBeTruthy();
    expect(within(contexts).queryAllByTestId("lore-passage-chip")).toHaveLength(0);
    expect(within(contexts).queryByText(catalogText(de, "writing.loreDock.passageTargetUnavailable"))).toBeNull();
  });

  it("chips render the document title and a truncated excerpt, the full text on the chip", async () => {
    const longText = "A".repeat(140);
    passageQueue = [passageRow({ text: longText })];
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    const chip = await within(contexts).findByTestId("lore-passage-chip");
    expect(chip.textContent).toContain("Field Notes");
    expect(chip.textContent).toContain(`${"A".repeat(80)}…`);
    expect(chip.textContent).not.toContain("A".repeat(140));
    // The full passage stays reachable: tooltip and accessible label.
    expect(chip.getAttribute("title")).toContain(longText);
    expect(within(chip).getByTestId("lore-passage-detach")).toBeTruthy();
  });

  it("a passage the server marks excluded shows the budget-overflow hint openly", async () => {
    passageQueue = [
      passageRow(),
      passageRow({ id: "sp-2", chunk_id: "chunk-2", position: 1, included: false }),
    ];
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    expect(await within(contexts).findAllByTestId("lore-passage-chip")).toHaveLength(2);
    expect(
      within(contexts).getByText(catalogText(de, "writing.loreDock.passageOverflowHint")),
    ).toBeTruthy();
  });

  it("without a scene param the attach door is disabled, the target names itself unavailable, and no passages query fires", async () => {
    await renderFace(`/novels/${NOVEL_ID}/lore?entity=${STATION.id}`);
    const contexts = await screen.findByTestId("lore-contexts");
    const attach = within(contexts).getByRole("button", {
      name: catalogText(de, "writing.loreDock.attachSource"),
    });
    expect(attach.hasAttribute("disabled")).toBe(true);
    expect(
      within(contexts).getByText(catalogText(de, "writing.loreDock.passageTargetUnavailable")),
    ).toBeTruthy();
    expect(within(contexts).queryAllByTestId("lore-passage-chip")).toHaveLength(0);
    const calls = api.GET.mock.calls.filter(
      (call) => call[0] === "/api/writing/scenes/{scene_id}/passages",
    );
    expect(calls).toHaveLength(0);
  });

  it("a 404 passages list (a scene the server no longer holds) shows the target-unavailable state with the door disabled", async () => {
    passageList404 = true;
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    expect(
      await within(contexts).findByText(catalogText(de, "writing.loreDock.passageTargetUnavailable")),
    ).toBeTruthy();
    const attach = within(contexts).getByRole("button", {
      name: catalogText(de, "writing.loreDock.attachSource"),
    });
    expect(attach.hasAttribute("disabled")).toBe(true);
    expect(within(contexts).queryAllByTestId("lore-passage-chip")).toHaveLength(0);
  });

  it("a 500 passages list shows the outage face with a retry that refetches — not target-unavailable", async () => {
    passageListErrorStatus = 500;
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    const alert = await within(contexts).findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "writing.loreDock.passageFailed"));
    expect(
      within(contexts).queryByText(catalogText(de, "writing.loreDock.passageTargetUnavailable")),
    ).toBeNull();
    const attach = within(contexts).getByRole("button", {
      name: catalogText(de, "writing.loreDock.attachSource"),
    });
    expect(attach.hasAttribute("disabled")).toBe(true);
    passageListErrorStatus = undefined;
    fireEvent.click(within(alert).getByRole("button", { name: catalogText(de, "writing.loreDock.retry") }));
    expect(await within(contexts).findByText("—")).toBeTruthy();
  });

  it("while the passages query is pending the card shows loading, not the empty-scene placeholder", async () => {
    passageListPending = true;
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    expect(await within(contexts).findByText(catalogText(de, "writing.loreDock.loading"))).toBeTruthy();
    expect(within(contexts).queryByText("—")).toBeNull();
    expect(
      within(contexts).queryByText(catalogText(de, "writing.loreDock.passageTargetUnavailable")),
    ).toBeNull();
  });

  it("a neighbour chip recentres without retargeting the scene — the scene param survives", async () => {
    passageQueue = [];
    const router = await renderFace(
      `/novels/${NOVEL_ID}/lore?entity=${STATION.id}&scene=${SCENE_ID}`,
    );
    const card = await screen.findByTestId("lore-graph");
    const chips = await within(card).findAllByTestId("lore-neighbour-chip");
    expect(chips[1]).toBeDefined();
    fireEvent.click(chips[1]!); // ARIA
    await waitFor(() =>
      expect(router.state.location.search).toEqual({ entity: ARIA.id, scene: SCENE_ID }),
    );
  });
});

describe("the passage picker attaches from search and from browse", () => {
  it("typing in the search attaches the clicked hit — POST body names the chunk", async () => {
    passageQueue = [];
    searchHits = [hitRow()];
    expectedSearchQuery = "Gezeiten";
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    fireEvent.click(
      await within(contexts).findByRole("button", {
        name: catalogText(de, "writing.loreDock.attachSource"),
      }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(catalogText(de, "writing.loreDock.pickPassageTitle"))).toBeTruthy();
    const box = within(dialog).getByLabelText(catalogText(de, "writing.loreDock.passageSearchLabel"));
    fireEvent.change(box, { target: { value: "Gezeiten" } });
    const hit = await within(dialog).findByTestId("passage-hit");
    expect(hit.textContent).toContain("Field Notes");
    fireEvent.click(
      within(hit).getByRole("button", { name: catalogText(de, "writing.loreDock.attachSource") }),
    );
    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith("/api/writing/scenes/{scene_id}/passages", {
        params: { path: { scene_id: SCENE_ID } },
        body: { chunk_id: "chunk-2" },
      }),
    );
    // The picker closes on the landed attach and the chip stands in the card.
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    const chip = await within(contexts).findByTestId("lore-passage-chip");
    expect(chip.textContent).toContain("Field Notes");
    const searchIndex = api.POST.mock.calls.findIndex(([p]) => p === "/api/knowledge/search");
    expect(api.POST.mock.calls[searchIndex]![1].body).toEqual({ query: "Gezeiten", limit: 5 });
    const attachIndex = api.POST.mock.calls.findIndex(
      ([p]) => p === "/api/writing/scenes/{scene_id}/passages",
    );
    expect(await returnedStatus(api.POST, attachIndex)).toBe(201);
  });

  it("the browse path selects a document, lists its chunks, and attaches one", async () => {
    passageQueue = [];
    documentQueue = [documentRow()];
    chunkQueue = [
      chunkRow(),
      chunkRow({ id: "chunk-2", position: 1, text: "Das Signal antwortet im selben Takt wie die Gezeiten." }),
    ];
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    fireEvent.click(
      await within(contexts).findByRole("button", {
        name: catalogText(de, "writing.loreDock.attachSource"),
      }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText(catalogText(de, "writing.loreDock.passageBrowseDocuments")),
    ).toBeTruthy();
    fireEvent.click(await within(dialog).findByRole("button", { name: "Field Notes" }));
    const chunks = await within(dialog).findAllByTestId("passage-chunk");
    expect(chunks).toHaveLength(2);
    fireEvent.click(
      within(chunks[1]!).getByRole("button", { name: catalogText(de, "writing.loreDock.attachSource") }),
    );
    await waitFor(() =>
      expect(api.POST).toHaveBeenCalledWith("/api/writing/scenes/{scene_id}/passages", {
        params: { path: { scene_id: SCENE_ID } },
        body: { chunk_id: "chunk-2" },
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await within(contexts).findByTestId("lore-passage-chip")).toBeTruthy();
    const attachIndex = api.POST.mock.calls.findIndex(
      ([p]) => p === "/api/writing/scenes/{scene_id}/passages",
    );
    expect(await returnedStatus(api.POST, attachIndex)).toBe(201);
  });

  it("an already-attached passage is marked and not attachable again — in search and in browse", async () => {
    passageQueue = [passageRow()];
    searchHits = [hitRow({ chunk_id: "chunk-1", text: "Ein langer Abschnitt über das Signal der Forschungsstation." })];
    expectedSearchQuery = "Signal";
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    fireEvent.click(
      await within(contexts).findByRole("button", {
        name: catalogText(de, "writing.loreDock.attachSource"),
      }),
    );
    const dialog = await screen.findByRole("dialog");
    const box = within(dialog).getByLabelText(catalogText(de, "writing.loreDock.passageSearchLabel"));
    fireEvent.change(box, { target: { value: "Signal" } });
    const hit = await within(dialog).findByTestId("passage-hit");
    expect(within(hit).getByText(catalogText(de, "writing.loreDock.passageAlreadyAttached"))).toBeTruthy();
    const hitAttach = within(hit).getByRole("button", {
      name: catalogText(de, "writing.loreDock.attachSource"),
    });
    expect(hitAttach.hasAttribute("disabled")).toBe(true);
    // The browse column marks the same chunk the same way.
    fireEvent.click(await within(dialog).findByRole("button", { name: "Field Notes" }));
    const chunks = await within(dialog).findAllByTestId("passage-chunk");
    expect(within(chunks[0]!).getByText(catalogText(de, "writing.loreDock.passageAlreadyAttached"))).toBeTruthy();
    expect(
      within(chunks[0]!)
        .getByRole("button", { name: catalogText(de, "writing.loreDock.attachSource") })
        .hasAttribute("disabled"),
    ).toBe(true);
    const attachCalls = api.POST.mock.calls.filter(
      (call) => call[0] === "/api/writing/scenes/{scene_id}/passages",
    );
    expect(attachCalls).toHaveLength(0);
    const searchCalls = api.POST.mock.calls.filter(([p]) => p === "/api/knowledge/search");
    expect(searchCalls).toHaveLength(1);
    expect(searchCalls[0]![1].body).toEqual({ query: "Signal", limit: 5 });
  });

  it("a failing search shows the generic passage failure copy, not the graph sentence", async () => {
    failSearch = true;
    passageQueue = [];
    expectedSearchQuery = "Gezeiten";
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    fireEvent.click(
      await within(contexts).findByRole("button", {
        name: catalogText(de, "writing.loreDock.attachSource"),
      }),
    );
    const dialog = await screen.findByRole("dialog");
    const box = within(dialog).getByLabelText(catalogText(de, "writing.loreDock.passageSearchLabel"));
    fireEvent.change(box, { target: { value: "Gezeiten" } });
    const alert = await within(dialog).findByRole("alert");
    expect(alert.textContent).toContain(catalogText(de, "writing.loreDock.passageFailed"));
    expect(alert.textContent).not.toContain(catalogText(de, "writing.loreDock.failed"));
    expect(api.POST.mock.calls[0]![1].body).toEqual({ query: "Gezeiten", limit: 5 });
    expect(await returnedStatus(api.POST, 0)).toBe(500);
  });

  it("a fresh 409 marks the row already-attached instead of crying outage", async () => {
    passageQueue = [];
    searchHits = [hitRow()];
    expectedSearchQuery = "Gezeiten";
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    fireEvent.click(
      await within(contexts).findByRole("button", {
        name: catalogText(de, "writing.loreDock.attachSource"),
      }),
    );
    const dialog = await screen.findByRole("dialog");
    const box = within(dialog).getByLabelText(catalogText(de, "writing.loreDock.passageSearchLabel"));
    fireEvent.change(box, { target: { value: "Gezeiten" } });
    const hit = await within(dialog).findByTestId("passage-hit");
    // The card does not carry this link: the row starts open, not marked.
    expect(within(hit).queryByText(catalogText(de, "writing.loreDock.passageAlreadyAttached"))).toBeNull();
    const hitAttach = within(hit).getByRole("button", {
      name: catalogText(de, "writing.loreDock.attachSource"),
    });
    expect(hitAttach.hasAttribute("disabled")).toBe(false);
    // The server names the duplicate the card had not seen yet.
    api.POST.mockImplementationOnce(
      strictReply(
        reply.post("/api/writing/scenes/{scene_id}/passages", 409, {
          detail: "this passage is already attached to this scene",
        }),
        ATTACH_EXPECTATION,
      ),
    );
    fireEvent.click(hitAttach);
    await waitFor(() =>
      expect(
        within(hit).getByText(catalogText(de, "writing.loreDock.passageAlreadyAttached")),
      ).toBeTruthy(),
    );
    expect(
      within(hit)
        .getByRole("button", { name: catalogText(de, "writing.loreDock.attachSource") })
        .hasAttribute("disabled"),
    ).toBe(true);
    // The duplicate is named; the generic outage line never takes its place.
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(within(dialog).queryByRole("alert")).toBeNull();
    expect(within(dialog).queryByText(catalogText(de, "writing.loreDock.passageFailed"))).toBeNull();
    const searchIndex = api.POST.mock.calls.findIndex(([p]) => p === "/api/knowledge/search");
    expect(api.POST.mock.calls[searchIndex]![1].body).toEqual({ query: "Gezeiten", limit: 5 });
    const attachIndex = api.POST.mock.calls.findIndex(
      ([p]) => p === "/api/writing/scenes/{scene_id}/passages",
    );
    expect(api.POST.mock.calls[attachIndex]![1].body).toEqual({ chunk_id: "chunk-2" });
    expect(await returnedStatus(api.POST, attachIndex)).toBe(409);
  });
});

describe("the detach confirm removes only the link", () => {
  it("Escape and Abbrechen send nothing; the confirm sends DELETE and the chip goes", async () => {
    passageQueue = [passageRow()];
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    const chip = await within(contexts).findByTestId("lore-passage-chip");

    // Escape cancels without a write.
    fireEvent.click(within(chip).getByTestId("lore-passage-detach"));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog.textContent).toContain("Field Notes");
    expect(dialog.textContent).toContain("Ein langer Abschnitt");
    // The dialog names the scene it detaches from - its written-out
    // label (K1-S2, Kapitel 1, Szene 2), never the raw scene id.
    expect(dialog.textContent).toContain("K1-S2");
    expect(dialog.textContent).toContain("Kapitel 1, Szene 2");
    expect(dialog.textContent).not.toContain(SCENE_ID);
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.DELETE).not.toHaveBeenCalled();
    expect(within(contexts).getByTestId("lore-passage-chip")).toBeTruthy();

    // Abbrechen cancels without a write.
    fireEvent.click(within(chip).getByTestId("lore-passage-detach"));
    const again = await screen.findByRole("alertdialog");
    fireEvent.click(
      within(again).getByRole("button", { name: catalogText(de, "writing.workspace.crud.cancel") }),
    );
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(api.DELETE).not.toHaveBeenCalled();
    expect(within(contexts).getByTestId("lore-passage-chip")).toBeTruthy();

    // The confirm detaches: DELETE names scene and passage link.
    fireEvent.click(within(chip).getByTestId("lore-passage-detach"));
    const third = await screen.findByRole("alertdialog");
    fireEvent.click(
      within(third).getByRole("button", { name: catalogText(de, "writing.loreDock.passageDetachConfirm") }),
    );
    await waitFor(() =>
      expect(api.DELETE).toHaveBeenCalledWith(
        "/api/writing/scenes/{scene_id}/passages/{passage_id}",
        { params: { path: { scene_id: SCENE_ID, passage_id: "sp-1" } } },
      ),
    );
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    await waitFor(() =>
      expect(within(contexts).queryByTestId("lore-passage-chip")).toBeNull(),
    );
    expect(api.DELETE.mock.calls[0]![1].body).toBeUndefined();
    expect(await returnedStatus(api.DELETE, 0)).toBe(204);
  });

  it("focus lands on the safe answer — the cancel button", async () => {
    passageQueue = [passageRow()];
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    const chip = await within(contexts).findByTestId("lore-passage-chip");
    fireEvent.click(within(chip).getByTestId("lore-passage-detach"));
    const dialog = await screen.findByRole("alertdialog");
    const cancel = within(dialog).getByRole("button", {
      name: catalogText(de, "writing.workspace.crud.cancel"),
    });
    expect(document.activeElement).toBe(cancel);
  });

  it("the scrim mousedown does not dismiss and writes nothing", async () => {
    passageQueue = [passageRow()];
    await renderFace(`/novels/${NOVEL_ID}/lore?scene=${SCENE_ID}`);
    const contexts = await screen.findByTestId("lore-contexts");
    const chip = await within(contexts).findByTestId("lore-passage-chip");
    fireEvent.click(within(chip).getByTestId("lore-passage-detach"));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.mouseDown(dialog.parentElement as Element);
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(api.DELETE).not.toHaveBeenCalled();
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
