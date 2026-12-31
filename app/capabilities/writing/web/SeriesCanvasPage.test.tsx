// @vitest-environment jsdom
/**
 * The series canvas (Contract 2.6 Task 1): the shelf-adjacent overview at
 * /series/$seriesId — editable title and description, the volumes in
 * number order with their word progress, the volume-number editor and
 * unlink, the honest duplicate feedback (409 title, 409 volume), the
 * delete flow with its canon choice (Task 3), and the series voice
 *  panel (Task 5). The API
 * client is mocked at its module boundary; the real stack's proof is
 * the E2E leg.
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
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import type { Entity, Novel, SeriesDetail } from "@shell/lib/api/client";
import { applyLocale } from "@shell/lib/locale";
import { queryClient } from "@shell/lib/query";
import { apiMock, reply, strictReply, type ExpectedCall } from "@shell/lib/test/api";
import { catalogText, de } from "@shell/lib/test/catalogs";

import { SeriesCanvasPage } from "./SeriesCanvasPage";

const api = apiMock();

type WriteMethod = "PATCH" | "PUT" | "DELETE";

const expectedWrites: Record<WriteMethod, ExpectedCall[]> = { PATCH: [], PUT: [], DELETE: [] };

function expectWrite(method: WriteMethod, expected: ExpectedCall): void {
  expectedWrites[method].push(expected);
}

function settleWrite<T extends object>(
  method: WriteMethod,
  answer: T,
  path: string,
  init: unknown,
): T {
  const expected = expectedWrites[method].shift();
  if (expected === undefined) throw new Error(`unexpected ${method}: ${path}`);
  return strictReply(answer, expected)(path, init);
}

async function returnedStatus(mock: Mock, index = 0): Promise<number> {
  const result = mock.mock.results[index];
  expect(result?.type).toBe("return");
  return ((await result!.value) as { response: Response }).response.status;
}

function freshDetail(): SeriesDetail {
  return {
    id: "se1",
    title: "Tiefsee-Chroniken",
    description: "Neblig und tief.",
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-02T10:00:00Z",
    volume_count: 2,
    canon_count: 0,
    volumes: [
      {
        id: "n1",
        title: "Band Eins",
        series_volume: 1,
        status: "draft",
        word_count: 1200,
        target_words: 65000,
        blurb: "Der Anfang.",
        inherit_series_voice: true,
      },
      {
        id: "n2",
        title: "Band Zwei",
        series_volume: 2,
        status: "revision",
        word_count: 3400,
        target_words: 65000,
        blurb: null,
        inherit_series_voice: false,
      },
    ],
  };
}

let detailState: SeriesDetail;
let promptOverride: string | null = null;
let promptEffective: string | null = null;
let promptPutStatus = 200;

function promptDetail() {
  return {
    bundled_content: "Bundled {{ tail }}",
    variables: [],
    override:
      promptOverride !== null
        ? { scope: "series" as const, content: promptOverride }
        : null,
    effective_content: promptOverride ?? promptEffective ?? "Bundled {{ tail }}",
  };
}
let patchSeriesStatus = 200;
let patchNovelStatus = 200;
let getStatus = 200;
let canonRows: Entity[] = [];
let deleteStatus = 204;
let patchNovelBlocked = false;
let deleteBareCanon = false;
let deleteTargetOnly = false;
let deleteMixedBlockers = false;
let deleteTargetMulti = false;
let canonGetStatus = 200;
let seriesDeleted = false;

function canonRow(overrides: Partial<Entity> & { id: string; name: string }): Entity {
  return {
    novel_id: null,
    series_id: "se1",
    overrides_entity_id: null,
    scope: "series",
    type: "character",
    aliases: [],
    tags: [],
    content: "",
    created_at: "2026-11-18T10:00:00Z",
    updated_at: "2026-11-18T10:00:00Z",
    ...overrides,
  };
}

function novelReply(overrides: Partial<Novel> = {}): Novel {
  return {
    id: "n1",
    title: "Band Eins",
    genre: null,
    blurb: null,
    author: null,
    language: null,
    chapter_count: 1,
    word_count: 1200,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-02T10:00:00Z",
    last_exported_at: null,
    inherit_series_voice: true,
    ...overrides,
  };
}

function mockApi() {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/prompts/{key}") {
      if (seriesDeleted) {
        return reply.get("/api/prompts/{key}", 404, { detail: "prompt unavailable" });
      }
      return reply.get("/api/prompts/{key}", 200, promptDetail());
    }
    if (path === "/api/knowledge/series/{series_id}/entities") {
      if (canonGetStatus !== 200 || seriesDeleted) {
        return reply.get("/api/knowledge/series/{series_id}/entities", 404, { detail: "canon unavailable" });
      }
      return reply.get("/api/knowledge/series/{series_id}/entities", 200, canonRows);
    }
    if (getStatus !== 200 || seriesDeleted) {
      return reply.get("/api/writing/series/{series_id}", 404, { detail: "series not found" });
    }
    return reply.get("/api/writing/series/{series_id}", 200, structuredClone(detailState));
  });
  api.PATCH.mockImplementation(
    async (
      path: string,
      init?: {
        body?: Record<string, unknown>;
        params?: { path: { novel_id?: string; series_id?: string } };
      },
    ) => {
      if (path === "/api/writing/series/{series_id}") {
        if (patchSeriesStatus === 409) {
          return settleWrite("PATCH", reply.patch("/api/writing/series/{series_id}", 409, {
            detail: "series title already exists",
          }), path, init);
        }
        const body = init?.body ?? {};
        if (typeof body.title === "string") detailState = { ...detailState, title: body.title };
        if ("description" in body) {
          detailState = {
            ...detailState,
            description: typeof body.description === "string" ? body.description : null,
          };
        }
        const { volumes: _volumes, ...series } = detailState;
        return settleWrite("PATCH", reply.patch("/api/writing/series/{series_id}", 200, series), path, init);
      }
      if (path === "/api/writing/novels/{novel_id}") {
        if (patchNovelBlocked) {
          return settleWrite("PATCH", reply.patch("/api/writing/novels/{novel_id}", 409, {
            detail: "novel still references series canon",
            canon_count: 2,
            blockers: [
              { novel_id: "n1", count: 2, overlay_count: 1, relation_count: 1 },
            ],
          }), path, init);
        }
        if (patchNovelStatus === 409) {
          return settleWrite("PATCH", reply.patch("/api/writing/novels/{novel_id}", 409, {
            detail: "series volume already exists",
          }), path, init);
        }
        const body = init?.body ?? {};
        const novelId = init?.params?.path.novel_id ?? "";
        if (body.series_id === null) {
          detailState = {
            ...detailState,
            volumes: (detailState.volumes ?? []).filter((v) => v.id !== novelId),
            volume_count: (detailState.volume_count ?? 1) - 1,
          };
        } else if (typeof body.series_volume === "number") {
          detailState = {
            ...detailState,
            volumes: (detailState.volumes ?? []).map((v) =>
              v.id === novelId ? { ...v, series_volume: body.series_volume as number } : v,
            ),
          };
        }
        return settleWrite("PATCH", reply.patch("/api/writing/novels/{novel_id}", 200, novelReply({ id: novelId })), path, init);
      }
      throw new Error(`unexpected PATCH: ${path}`);
    },
  );
  api.PUT.mockImplementation(
    async (path: string, init?: { body?: { content?: string; series_id?: string } }) => {
      if (path === "/api/prompts/{key}") {
        if (promptPutStatus !== 200) {
          return settleWrite("PUT", reply.put("/api/prompts/{key}", 422, {
            detail: { reason: "contract", detail: "refused" },
          }), path, init);
        }
        promptOverride = init?.body?.content ?? null;
        return settleWrite("PUT", reply.put("/api/prompts/{key}", 200, promptDetail()), path, init);
      }
      throw new Error(`unexpected PUT: ${path}`);
    },
  );
  api.DELETE.mockImplementation(async (path: string, init?: unknown) => {
    if (path === "/api/prompts/{key}") {
      promptOverride = null;
      return settleWrite("DELETE", reply.delete("/api/prompts/{key}", 204, undefined), path, init);
    }
    if (path === "/api/writing/series/{series_id}") {
      if (deleteBareCanon) {
        detailState = { ...detailState, canon_count: 2 };
        return settleWrite("DELETE", reply.delete("/api/writing/series/{series_id}", 409, {
          detail: "series still owns canon",
          canon_count: 2,
          blockers: [],
        }), path, init);
      }
      if (deleteStatus === 409) {
        if (deleteTargetOnly) {
          return settleWrite("DELETE", reply.delete("/api/writing/series/{series_id}", 409, {
            detail: "series canon is still referenced by the demote target volume",
            canon_count: 2,
            blockers: [
              { novel_id: "n1", count: 1, overlay_count: 1, relation_count: 0 },
            ],
          }), path, init);
        }
        if (deleteTargetMulti) {
          return settleWrite("DELETE", reply.delete("/api/writing/series/{series_id}", 409, {
            detail: "series canon is still referenced by the demote target volume",
            canon_count: 2,
            blockers: [
              { novel_id: "n1", count: 2, overlay_count: 2, relation_count: 0 },
            ],
          }), path, init);
        }
        if (deleteMixedBlockers) {
          return settleWrite("DELETE", reply.delete("/api/writing/series/{series_id}", 409, {
            detail: "series still owns canon",
            canon_count: 2,
            blockers: [
              { novel_id: "n1", count: 1, overlay_count: 1, relation_count: 0 },
              {
                novel_id: "22222222-2222-2222-2222-222222222222",
                count: 2,
                overlay_count: 0,
                relation_count: 2,
              },
            ],
          }), path, init);
        }
        return settleWrite("DELETE", reply.delete("/api/writing/series/{series_id}", 409, {
          detail: "series still owns canon",
          canon_count: 2,
          blockers: [
            {
              novel_id: "22222222-2222-2222-2222-222222222222",
              count: 2,
              overlay_count: 1,
              relation_count: 1,
            },
          ],
        }), path, init);
      }
      seriesDeleted = true;
      return settleWrite("DELETE", reply.delete("/api/writing/series/{series_id}", 204, undefined), path, init);
    }
    throw new Error(`unexpected DELETE: ${path}`);
  });
}

function renderCanvas(options: { homeLoader?: () => Promise<void> } = {}) {
  mockApi();
  const rootRoute = createRootRoute({ component: () => <Outlet /> });
  const homeRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: "/",
    ...(options.homeLoader === undefined ? {} : { loader: options.homeLoader }),
    component: () => <p>shelf home</p>,
  });
  const seriesRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: "/series/$seriesId",
    component: SeriesCanvasPage,
  });
  const novelRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: "/novels/$novelId",
    component: () => <p>workspace face</p>,
  });
  const router = createRouter({
    routeTree: rootRoute.addChildren([homeRoute, seriesRoute, novelRoute]),
    history: createMemoryHistory({ initialEntries: ["/series/se1"] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

function volumeRow(title: string): HTMLElement {
  const row = screen
    .getAllByRole("listitem")
    .find((item) => within(item).queryByRole("link", { name: title }) !== null);
  if (row === undefined) throw new Error(`no volume row for ${title}`);
  return row;
}

beforeEach(() => {
  applyLocale("de");
  vi.stubGlobal("navigator", { language: "de-DE", languages: ["de-DE"] });
  detailState = freshDetail();
  promptOverride = null;
  promptEffective = null;
  promptPutStatus = 200;
  patchSeriesStatus = 200;
  patchNovelStatus = 200;
  getStatus = 200;
  canonRows = [];
  deleteStatus = 204;
  patchNovelBlocked = false;
  deleteBareCanon = false;
  deleteTargetOnly = false;
  deleteMixedBlockers = false;
  deleteTargetMulti = false;
  canonGetStatus = 200;
  seriesDeleted = false;
  expectedWrites.PATCH.length = 0;
  expectedWrites.PUT.length = 0;
  expectedWrites.DELETE.length = 0;
});

afterEach(() => {
  expect(expectedWrites.PATCH).toHaveLength(0);
  expect(expectedWrites.PUT).toHaveLength(0);
  expect(expectedWrites.DELETE).toHaveLength(0);
  cleanup();
  queryClient.clear();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("the series canvas", () => {
  it("opens on the series with its volumes in order and word progress", async () => {
    renderCanvas();
    expect(
      await screen.findByLabelText(catalogText(de, "writing.series.titleLabel")),
    ).toBeTruthy();
    const titleInput = screen.getByLabelText(
      catalogText(de, "writing.series.titleLabel"),
    ) as HTMLInputElement;
    expect(titleInput.value).toBe("Tiefsee-Chroniken");
    const description = screen.getByLabelText(
      catalogText(de, "writing.series.descriptionLabel"),
    ) as HTMLTextAreaElement;
    expect(description.value).toBe("Neblig und tief.");

    expect(screen.getByRole("heading", { name: catalogText(de, "writing.series.volumes.heading") })).toBeTruthy();
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByRole("link", { name: "Band Eins" }).getAttribute("href")).toContain(
      "/novels/n1",
    );
    expect(rows[0]!.textContent).toContain("1.200");
    expect(rows[0]!.textContent).toContain(catalogText(de, "writing.shelf.status.draft"));
    expect(rows[1]!.textContent).toContain("3.400");

    // The canon slot stands honestly empty; the voice panel reads its
    // (empty) series prompt beside it.
    expect(screen.getByText(catalogText(de, "writing.series.canon.heading"))).toBeTruthy();
    expect(screen.getByText(catalogText(de, "writing.series.voice.heading"))).toBeTruthy();
  });

  it("shows the empty state for a series without volumes", async () => {
    detailState = { ...freshDetail(), volumes: [], volume_count: 0 };
    renderCanvas();
    expect(await screen.findByText(catalogText(de, "writing.series.empty"))).toBeTruthy();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });

  it("saves the title and description inline — only the carried fields ride", async () => {
    expectWrite("PATCH", {
      params: { path: { series_id: "se1" } },
      body: { title: "Tiefsee-Chroniken II", description: "Weniger Nebel." },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.series.titleLabel")), {
      target: { value: "Tiefsee-Chroniken II" },
    });
    fireEvent.change(
      screen.getByLabelText(catalogText(de, "writing.series.descriptionLabel")),
      { target: { value: "Weniger Nebel." } },
    );
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(1));
    expect(api.PATCH.mock.calls[0]![0]).toBe("/api/writing/series/{series_id}");
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({
      title: "Tiefsee-Chroniken II",
      description: "Weniger Nebel.",
    });
    expect(await returnedStatus(api.PATCH)).toBe(200);
  });

  it("answers a duplicate title with its own note — nothing is saved", async () => {
    patchSeriesStatus = 409;
    expectWrite("PATCH", {
      params: { path: { series_id: "se1" } },
      body: { title: "Erebus-Expeditionen" },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.series.titleLabel")), {
      target: { value: "Erebus-Expeditionen" },
    });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.workspace.crud.save") }));
    expect(
      await screen.findByText(catalogText(de, "writing.settings.seriesDuplicate")),
    ).toBeTruthy();
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ title: "Erebus-Expeditionen" });
    expect(await returnedStatus(api.PATCH)).toBe(409);
  });

  it("answers a duplicate volume number with its own note", async () => {
    patchNovelStatus = 409;
    expectWrite("PATCH", {
      params: { path: { novel_id: "n2" } },
      body: { series_volume: 1 },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    const row = volumeRow("Band Zwei");
    fireEvent.change(
      within(row).getByLabelText(`${catalogText(de, "writing.settings.volumeLabel")}: Band Zwei`),
      { target: { value: "1" } },
    );
    fireEvent.click(
      within(row).getByRole("button", {
        name: catalogText(de, "writing.series.volumeSaveLabel").replace("{title}", "Band Zwei"),
      }),
    );
    expect(
      await screen.findByText(catalogText(de, "writing.series.errorDuplicateVolume")),
    ).toBeTruthy();
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ series_volume: 1 });
    expect(await returnedStatus(api.PATCH)).toBe(409);
  });

  it("unlinks a volume — the number goes with the link", async () => {
    expectWrite("PATCH", {
      params: { path: { novel_id: "n1" } },
      body: { series_id: null, series_volume: null },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    const row = volumeRow("Band Eins");
    fireEvent.click(
      within(row).getByRole("button", {
        name: catalogText(de, "writing.series.unlinkLabel").replace("{title}", "Band Eins"),
      }),
    );
    await waitFor(() => expect(api.PATCH).toHaveBeenCalledWith("/api/writing/novels/{novel_id}", expect.objectContaining({ body: { series_id: null, series_volume: null } })));
    expect(await returnedStatus(api.PATCH)).toBe(200);
    await waitFor(() => expect(screen.queryByRole("link", { name: "Band Eins" })).toBeNull());
  });

  it("deletes the series through its confirm and lands on the shelf", async () => {
    expectWrite("DELETE", { params: { path: { series_id: "se1" } } });
    let releaseHome: () => void = () => {};
    const homePending = new Promise<void>((resolve) => {
      releaseHome = resolve;
    });
    const router = renderCanvas({ homeLoader: () => homePending });
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    await screen.findByTestId("series-canon-empty");
    await screen.findByLabelText(catalogText(de, "writing.series.voice.label"));
    const detailPath = "/api/writing/series/{series_id}";
    const canonPath = "/api/knowledge/series/{series_id}/entities";
    const promptPath = "/api/prompts/{key}";
    const getCount = (path: string) =>
      api.GET.mock.calls.filter(([called]) => called === path).length;
    const detailBefore = getCount(detailPath);
    const canonBefore = getCount(canonPath);
    const promptBefore = getCount(promptPath);
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.series.delete") }));
    const dialog = await screen.findByRole("alertdialog");
    expect(
      within(dialog).getByText(
        catalogText(de, "writing.series.delete.body").replace("{title}", "Tiefsee-Chroniken"),
      ),
    ).toBeTruthy();
    fireEvent.click(
      within(dialog).getByRole("button", { name: catalogText(de, "writing.series.deleteConfirm") }),
    );
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(1));
    expect(api.DELETE.mock.calls[0]![1].body).toBeUndefined();
    expect(await returnedStatus(api.DELETE)).toBe(204);
    // The deferred home loader keeps navigation pending, so the canvas
    // stays mounted while delete success re-renders its observers: flush
    // the pending render/effects and check the gone reads stay gated.
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.queryByText("shelf home")).toBeNull();
    expect(getCount(detailPath)).toBe(detailBefore);
    expect(getCount(canonPath)).toBe(canonBefore);
    expect(getCount(promptPath)).toBe(promptBefore);
    expect(screen.getByLabelText(catalogText(de, "writing.series.titleLabel"))).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "writing.series.loading"))).toBeNull();
    expect(screen.queryByText(catalogText(de, "writing.series.loadError"))).toBeNull();
    expect(screen.queryByText(catalogText(de, "writing.series.canon.loadError"))).toBeNull();
    expect(screen.queryByText(catalogText(de, "writing.series.voice.error"))).toBeNull();
    releaseHome();
    expect(await screen.findByText("shelf home")).toBeTruthy();
    expect(router.state.location.pathname).toBe("/");
  });

  it("answers a failed load with its error face", async () => {
    getStatus = 404;
    renderCanvas();
    expect(await screen.findByText(catalogText(de, "writing.series.loadError"))).toBeTruthy();
  });

  it("lists the shared series canon rows fetched through the client", async () => {
    canonRows = [canonRow({ id: "c1", name: "Alpha Kanon", content: "Der Kanon." })];
    detailState = { ...freshDetail(), canon_count: 1 };
    renderCanvas();
    const row = await screen.findByTestId("series-canon-row");
    expect(within(row).getByText("Alpha Kanon")).toBeTruthy();
    expect(screen.getByTestId("series-canon-badge").textContent).toBe(
      catalogText(de, "writing.series.canon.badge"),
    );
    const link = within(row).getByRole("link", { name: "Alpha Kanon" });
    expect(link.getAttribute("href")).toContain("/novels/n1/knowledge/dossiers");
    expect(api.GET.mock.calls.some(([p]) => p === "/api/knowledge/series/{series_id}/entities")).toBe(true);
  });

  it("shows the honest empty canon face when the series owns none", async () => {
    renderCanvas();
    expect(await screen.findByTestId("series-canon-empty")).toBeTruthy();
    expect(screen.getByTestId("series-canon-empty").textContent).toBe(
      catalogText(de, "writing.series.canon.empty"),
    );
  });

  it("offers the demote-or-delete canon choice and sends it", async () => {
    detailState = { ...freshDetail(), canon_count: 2 };
    expectWrite("DELETE", {
      params: { path: { series_id: "se1" } },
      body: { canon_action: "demote", demote_to_novel_id: "n1" },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.series.delete") }));
    const dialog = await screen.findByRole("alertdialog");
    expect(
      within(dialog).getByText(
        catalogText(de, "writing.series.delete.canonHeading").replace("{count}", "2"),
      ),
    ).toBeTruthy();
    expect(screen.getByTestId("series-delete-canon-demote")).toBeTruthy();
    expect(screen.getByTestId("series-delete-canon-delete")).toBeTruthy();
    fireEvent.click(
      within(dialog).getByRole("button", { name: catalogText(de, "writing.series.deleteConfirm") }),
    );
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(1));
    const call = api.DELETE.mock.calls[0]!;
    expect(call[1].body).toEqual({ canon_action: "demote", demote_to_novel_id: "n1" });
    expect(await returnedStatus(api.DELETE)).toBe(204);
  });

  it("names the blockers when the demote refuses with 409", async () => {
    detailState = { ...freshDetail(), canon_count: 2 };
    deleteStatus = 409;
    expectWrite("DELETE", {
      params: { path: { series_id: "se1" } },
      body: { canon_action: "demote", demote_to_novel_id: "n1" },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.series.delete") }));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: catalogText(de, "writing.series.deleteConfirm") }),
    );
    const blocked = await screen.findByTestId("series-delete-blocked");
    expect(blocked.textContent).toBe(
      "Blockiert durch 2 Verweise. Entferne sie zuerst oder lösche den Kanon ausdrücklich.",
    );
    // The dialog stays open on the refusal - nothing was silently deleted.
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(api.DELETE.mock.calls[0]![1].body).toEqual({
      canon_action: "demote",
      demote_to_novel_id: "n1",
    });
    expect(await returnedStatus(api.DELETE)).toBe(409);
  });

  it("names the demote target itself when only its overlay blocks (round 2)", async () => {
    detailState = { ...freshDetail(), canon_count: 2 };
    deleteStatus = 409;
    deleteTargetOnly = true;
    expectWrite("DELETE", {
      params: { path: { series_id: "se1" } },
      body: { canon_action: "demote", demote_to_novel_id: "n1" },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.series.delete") }));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: catalogText(de, "writing.series.deleteConfirm") }),
    );
    const blocked = await screen.findByTestId("series-delete-blocked");
    // The localized target line stands where the count line would
    // falsely claim other volumes (Rule 5: catalog copy, never the
    // API's English detail sentence the mock still carries).
    // HeyDeer N1: the de catalog renders the target line's singular
    // ICU branch at count 1.
    expect(blocked.textContent).toBe(
      "Blockiert durch die Band-Fassung von «Band Eins». Entferne sie zuerst oder lösche den Kanon ausdrücklich.",
    );
    expect(blocked.textContent).not.toContain("anderen Bänden");
    expect(blocked.textContent).not.toContain("demote target volume");
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(api.DELETE.mock.calls[0]![1].body).toEqual({
      canon_action: "demote",
      demote_to_novel_id: "n1",
    });
    expect(await returnedStatus(api.DELETE)).toBe(409);
  });

  it("names the target's own overlays in the plural when only they block (HeyDeer N1)", async () => {
    detailState = { ...freshDetail(), canon_count: 2 };
    deleteStatus = 409;
    deleteTargetMulti = true;
    expectWrite("DELETE", {
      params: { path: { series_id: "se1" } },
      body: { canon_action: "demote", demote_to_novel_id: "n1" },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.series.delete") }));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: catalogText(de, "writing.series.deleteConfirm") }),
    );
    const blocked = await screen.findByTestId("series-delete-blocked");
    expect(blocked.textContent).toBe(
      "Blockiert durch die Band-Fassungen von «Band Eins». Entferne sie zuerst oder lösche den Kanon ausdrücklich.",
    );
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(api.DELETE.mock.calls[0]![1].body).toEqual({
      canon_action: "demote",
      demote_to_novel_id: "n1",
    });
    expect(await returnedStatus(api.DELETE)).toBe(409);
  });

  it("renders the neutral count line when the target and another volume both block (HeyDeer N1)", async () => {
    detailState = { ...freshDetail(), canon_count: 2 };
    deleteStatus = 409;
    deleteMixedBlockers = true;
    expectWrite("DELETE", {
      params: { path: { series_id: "se1" } },
      body: { canon_action: "demote", demote_to_novel_id: "n1" },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.series.delete") }));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: catalogText(de, "writing.series.deleteConfirm") }),
    );
    const blocked = await screen.findByTestId("series-delete-blocked");
    // Neutral over all three references: the target's own overlay is
    // inside the count, never attributed to "other volumes" alone.
    expect(blocked.textContent).toBe(
      "Blockiert durch 3 Verweise. Entferne sie zuerst oder lösche den Kanon ausdrücklich.",
    );
    expect(blocked.textContent).not.toContain("anderen Bänden");
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(api.DELETE.mock.calls[0]![1].body).toEqual({
      canon_action: "demote",
      demote_to_novel_id: "n1",
    });
    expect(await returnedStatus(api.DELETE)).toBe(409);
  });

  it("names the blockers when the unlink refuses with a canon 409", async () => {
    patchNovelBlocked = true;
    expectWrite("PATCH", {
      params: { path: { novel_id: "n1" } },
      body: { series_id: null, series_volume: null },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    const row = volumeRow("Band Eins");
    fireEvent.click(
      within(row).getByRole("button", {
        name: catalogText(de, "writing.series.unlinkLabel").replace("{title}", "Band Eins"),
      }),
    );
    const blocked = await screen.findByTestId("series-volume-unlink-blocked");
    expect(blocked.textContent).toBe(
      "Lösen blockiert: Dieser Band verweist noch mit 2 Verweisen auf den Reihen-Kanon. Entferne zuerst die Band-Fassungen und Relationen dorthin.",
    );
    // The duplicate sentence does not stand beside the named blockers.
    expect(within(row).queryByText(catalogText(de, "writing.series.errorDuplicateVolume"))).toBeNull();
    expect(api.PATCH.mock.calls[0]![1].body).toEqual({ series_id: null, series_volume: null });
    expect(await returnedStatus(api.PATCH)).toBe(409);
  });

  it("shows the canon load error when the shared canon list fails to load", async () => {
    canonGetStatus = 404;
    renderCanvas();
    expect(
      await screen.findByText(catalogText(de, "writing.series.canon.loadError"), {}, { timeout: 5000 }),
    ).toBeTruthy();
    expect(screen.queryByText(catalogText(de, "writing.series.error"))).toBeNull();
  });

  it("defaults to deleting the canon and hides demote when no volume can keep it", async () => {
    detailState = { ...freshDetail(), volumes: [], volume_count: 0, canon_count: 1 };
    expectWrite("DELETE", {
      params: { path: { series_id: "se1" } },
      body: { canon_action: "delete", demote_to_novel_id: null },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.series.delete") }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).queryByTestId("series-delete-canon-demote")).toBeNull();
    const deleteRadio = within(dialog).getByTestId("series-delete-canon-delete") as HTMLInputElement;
    expect(deleteRadio.checked).toBe(true);
    fireEvent.click(
      within(dialog).getByRole("button", { name: catalogText(de, "writing.series.deleteConfirm") }),
    );
    await waitFor(() => expect(api.DELETE).toHaveBeenCalledTimes(1));
    expect(api.DELETE.mock.calls[0]![1].body).toEqual({ canon_action: "delete", demote_to_novel_id: null });
    expect(await returnedStatus(api.DELETE)).toBe(204);
  });

  it("refetches the detail after a bare delete meets unseen canon, so the choice appears", async () => {
    deleteBareCanon = true;
    expectWrite("DELETE", { params: { path: { series_id: "se1" } } });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.titleLabel"));
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.series.delete") }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).queryByTestId("series-delete-canon-demote")).toBeNull();
    fireEvent.click(
      within(dialog).getByRole("button", { name: catalogText(de, "writing.series.deleteConfirm") }),
    );
    const heading = await within(dialog).findByText(
      catalogText(de, "writing.series.delete.canonHeading").replace("{count}", "2"),
      {},
      { timeout: 5000 },
    );
    expect(heading).toBeTruthy();
    expect(within(dialog).getByTestId("series-delete-canon-demote")).toBeTruthy();
    expect(api.DELETE.mock.calls[0]![1].body).toBeUndefined();
    expect(await returnedStatus(api.DELETE)).toBe(409);
  });

  it("saves and resets the series prompt override through the prompts door", async () => {
    expectWrite("PUT", {
      params: { path: { key: "writing.continuation" } },
      body: { content: "Serien-Stimme {{ tail }}", series_id: "se1" },
    });
    expectWrite("DELETE", {
      params: { path: { key: "writing.continuation" }, query: { series_id: "se1" } },
    });
    renderCanvas();
    await screen.findByLabelText(catalogText(de, "writing.series.voice.label"));
    const state = screen.getByTestId("series-voice-state");
    expect(state.textContent).toBe(catalogText(de, "writing.series.voice.none"));
    const save = screen.getByRole("button", {
      name: catalogText(de, "writing.series.voice.save"),
    }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);

    fireEvent.change(screen.getByLabelText(catalogText(de, "writing.series.voice.label")), {
      target: { value: "Serien-Stimme {{ tail }}" },
    });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(api.PUT).toHaveBeenCalledTimes(1));
    expect(api.PUT.mock.calls[0]![1].body).toEqual({
      content: "Serien-Stimme {{ tail }}",
      series_id: "se1",
    });
    expect(await returnedStatus(api.PUT)).toBe(200);
    expect(await screen.findByText(catalogText(de, "writing.series.voice.saved"))).toBeTruthy();
    // No empty flash: the saved text stands in the draft once the PUT
    // answer seeds the cache and the local draft clears.
    expect(
      (screen.getByLabelText(catalogText(de, "writing.series.voice.label")) as HTMLTextAreaElement).value,
    ).toBe("Serien-Stimme {{ tail }}");
    expect(screen.getByTestId("series-voice-state").textContent).toBe(
      catalogText(de, "writing.series.voice.active"),
    );

    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "writing.series.voice.reset") }),
    );
    await waitFor(() =>
      expect(screen.getByTestId("series-voice-state").textContent).toBe(
        catalogText(de, "writing.series.voice.none"),
      ),
    );
    expect(api.DELETE.mock.calls.some(([p]) => p === "/api/prompts/{key}")).toBe(true);
    expect(api.DELETE.mock.calls[0]![1].body).toBeUndefined();
    expect(await returnedStatus(api.DELETE)).toBe(204);
  });

  it("keeps the draft and shows the error line when the gate refuses the save", async () => {
    promptPutStatus = 422;
    expectWrite("PUT", {
      params: { path: { key: "writing.continuation" } },
      body: { content: "Kaputt {{ missing }}", series_id: "se1" },
    });
    renderCanvas();
    const field = await screen.findByLabelText(catalogText(de, "writing.series.voice.label"));
    fireEvent.change(field, { target: { value: "Kaputt {{ missing }}" } });
    fireEvent.click(screen.getByRole("button", { name: catalogText(de, "writing.series.voice.save") }));
    expect(await screen.findByText(catalogText(de, "writing.series.voice.error"))).toBeTruthy();
    expect((field as HTMLTextAreaElement).value).toBe("Kaputt {{ missing }}");
    expect(api.PUT.mock.calls[0]![1].body).toEqual({
      content: "Kaputt {{ missing }}",
      series_id: "se1",
    });
    expect(await returnedStatus(api.PUT)).toBe(422);
  });

  it("seeds the draft from the effective template and saves only edits (Greptile F4)", async () => {
    promptEffective = "Global-Stimme {{ tail }}\n\n{{ entities_section }}";
    renderCanvas();
    const field = (await screen.findByLabelText(
      catalogText(de, "writing.series.voice.label"),
    )) as HTMLTextAreaElement;
    // No series override stands, yet the field opens on the effective
    // (global) template — never empty — and the untouched seed is not
    // dirty: Save stays disabled until the text actually changes.
    expect(field.value).toBe(promptEffective);
    const save = screen.getByRole("button", {
      name: catalogText(de, "writing.series.voice.save"),
    }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    expect(screen.getByTestId("series-voice-state").textContent).toBe(
      catalogText(de, "writing.series.voice.none"),
    );
    expect(await screen.findByText(catalogText(de, "writing.series.voice.replacesNote"))).toBeTruthy();
    fireEvent.change(field, { target: { value: `${promptEffective} Mehr.` } });
    expect(save.disabled).toBe(false);
  });

  it("returns to the inherited effective template after a reset (round 2)", async () => {
    promptOverride = "Series {{ tail }}";
    promptEffective = "Global {{ tail }}";
    expectWrite("DELETE", {
      params: { path: { key: "writing.continuation" }, query: { series_id: "se1" } },
    });
    renderCanvas();
    const field = (await screen.findByLabelText(
      catalogText(de, "writing.series.voice.label"),
    )) as HTMLTextAreaElement;
    expect(field.value).toBe("Series {{ tail }}");
    fireEvent.click(
      screen.getByRole("button", { name: catalogText(de, "writing.series.voice.reset") }),
    );
    await waitFor(() =>
      expect(screen.getByTestId("series-voice-state").textContent).toBe(
        catalogText(de, "writing.series.voice.none"),
      ),
    );
    // The series override is gone and the draft cleared: the field
    // stands on the inherited effective template, not the reset text.
    expect(field.value).toBe("Global {{ tail }}");
    expect(api.DELETE.mock.calls[0]![1].body).toBeUndefined();
    expect(await returnedStatus(api.DELETE)).toBe(204);
  });
});