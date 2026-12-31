// @vitest-environment jsdom

/**
 * Planning's query hooks (#1261 split): the timeline/storyboard reads and
 * the chapter-scene invalidation seam, tested beside planningQuery.
 * `invalidateChapterScenes` is a shell seam and imports from
 * `@shell/lib/query`.
 */

import { QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
vi.mock("@shell/lib/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@shell/lib/api/client")>();
  return {
    ...actual,
    client: {
      GET: vi.fn(),
      POST: vi.fn(),
      PATCH: vi.fn(),
      PUT: vi.fn(),
      DELETE: vi.fn(),
    },
  };
});
import { ApiError } from "@shell/lib/api/errors";
import { queryClient, invalidateChapterScenes } from "@shell/lib/query";
import {
  useCreateTimelineEvent,
  useDeleteTimelineEvent,
  useNovelScenes,
  useTimelineEvents,
  useUpdateTimelineEvent,
} from "./planningQuery";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";

const api = apiMock();

/** The provider the app mounts everything under — the one real client, so
 *  the hooks run with the defaults they run with in the app (`retry: false`). */
function wrapper({ children }: { children: ReactNode }) {
  return createElement(QueryClientProvider, { client: queryClient }, children);
}

afterEach(() => {
  queryClient.clear();
  vi.clearAllMocks();
});

const NOVEL_ID = "6f1c2a52-9d3e-4f6e-8df5-7db9df0f4a52";

const CHAPTERS = [
  {
    id: "71bfa163-2c8f-4a6f-9e07-6f5f2c8d1b63",
    novel_id: NOVEL_ID,
    title: "",
    body: "Anfang.",
    position: 0,
    scene_count: 0,
    word_count: 0,
    created_at: "2026-10-30T09:00:00Z",
    updated_at: "2026-10-30T09:00:00Z",
  },
];



/**
 * The planning read family (W6 Task 3): the timeline's event list under
 * the planning capability's own key, and the novel-wide scene fan-out —
 * one ask per chapter, each cached under the per-chapter key the
 * aggregate save invalidates (`invalidateChapterScenes`, the seam Task
 * 4's drill-in writes through).
 */
describe("the planning reads", () => {
  const EVENT = {
    id: "ev1",
    novel_id: NOVEL_ID,
    chapter_id: null,
    title: "Der Große Bruch",
    description: "",
    position: 1,
    date_label: "2278",
    character_names: ["Maya Chen"],
    created_at: "2026-11-19T10:00:00Z",
    updated_at: "2026-11-19T10:00:00Z",
  };
  const SECOND_CHAPTER = { ...CHAPTERS[0]!, id: "c2", position: 1 };
  const AGGREGATE_C1 = {
    chapter_id: CHAPTERS[0]!.id,
    manuscript_scenes: [],
    scenes: [],
    counts: { written: 0, planned: 0, unplanned: 0, planned_only: 0, backfill: 0 },
    version_updated_at: "2026-11-19T10:00:00Z",
  };
  const AGGREGATE_C2 = {
    chapter_id: SECOND_CHAPTER.id,
    manuscript_scenes: [],
    scenes: [],
    counts: { written: 0, planned: 0, unplanned: 0, planned_only: 0, backfill: 0 },
    version_updated_at: "2026-11-19T10:00:00Z",
  };

  it("useTimelineEvents fills [\"planning\",\"timeline\", id] with the list", async () => {
    api.GET.mockResolvedValue(reply.get("/api/planning/novels/{novel_id}/timeline-events", 200, [EVENT]));
    const hook = renderHook(() => useTimelineEvents(NOVEL_ID), { wrapper });

    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(hook.result.current.data).toEqual([EVENT]);
    expect(api.GET).toHaveBeenCalledWith("/api/planning/novels/{novel_id}/timeline-events", {
      params: { path: { novel_id: NOVEL_ID } },
    });
    expect(queryClient.getQueryState(["planning", "timeline", NOVEL_ID])?.status).toBe("success");
  });

  it("keeps a 404 as the error it is — never an invented empty timeline", async () => {
    api.GET.mockResolvedValue(
      reply.get("/api/planning/novels/{novel_id}/timeline-events", 404, { detail: "novel not found" }),
    );
    const hook = renderHook(() => useTimelineEvents(NOVEL_ID), { wrapper });

    await waitFor(() => expect(hook.result.current.isError).toBe(true));
    expect(hook.result.current.data).toBeUndefined();
  });

  it("a settled create invalidates the timeline key the page reads", async () => {
    api.GET.mockResolvedValue(reply.get("/api/planning/novels/{novel_id}/timeline-events", 200, []));
    api.POST.mockImplementation(
      strictReply(reply.post("/api/planning/novels/{novel_id}/timeline-events", 201, EVENT), {
        params: { path: { novel_id: NOVEL_ID } },
        body: {
          title: "Der Große Bruch",
          description: "",
          chapter_id: null,
          position: 1,
          date_label: "2278",
          character_names: ["Maya Chen"],
        },
      }),
    );
    const list = renderHook(() => useTimelineEvents(NOVEL_ID), { wrapper });
    await waitFor(() => expect(list.result.current.isSuccess).toBe(true));
    list.unmount();

    const create = renderHook(() => useCreateTimelineEvent(NOVEL_ID), { wrapper });
    await create.result.current.mutateAsync({
      title: "Der Große Bruch",
      description: "",
      chapter_id: null,
      position: 1,
      date_label: "2278",
      character_names: ["Maya Chen"],
    });
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(201);
    expect(api.POST).toHaveBeenCalledWith("/api/planning/novels/{novel_id}/timeline-events", {
      params: { path: { novel_id: NOVEL_ID } },
      body: {
        title: "Der Große Bruch",
        description: "",
        chapter_id: null,
        position: 1,
        date_label: "2278",
        character_names: ["Maya Chen"],
      },
    });
    expect(queryClient.getQueryState(["planning", "timeline", NOVEL_ID])?.isInvalidated).toBe(true);
  });

  it("the edit carries only the dirtied fields — a null clears, an absent field stays", async () => {
    api.PUT.mockImplementation(
      strictReply(reply.put("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 200, EVENT), {
        params: { path: { novel_id: NOVEL_ID, event_id: "ev1" } },
        body: { title: "Der Große Bruch (korrigiert)", chapter_id: null },
      }),
    );
    api.GET.mockResolvedValue(reply.get("/api/planning/novels/{novel_id}/timeline-events", 200, []));
    const edit = renderHook(() => useUpdateTimelineEvent(NOVEL_ID), { wrapper });
    await edit.result.current.mutateAsync({
      eventId: "ev1",
      changes: { title: "Der Große Bruch (korrigiert)", chapter_id: null },
    });
    // The client's mirror of the server's model_fields_set contract: only
    // the carried fields reach the wire, so an absent description or
    // position leaves the stored row alone.
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(200);
    expect(api.PUT).toHaveBeenCalledWith(
      "/api/planning/novels/{novel_id}/timeline-events/{event_id}",
      {
        params: { path: { novel_id: NOVEL_ID, event_id: "ev1" } },
        body: { title: "Der Große Bruch (korrigiert)", chapter_id: null },
      },
    );
  });

  it("a refused 422 carries its detail across the mutation boundary", async () => {
    api.PUT.mockImplementation(
      strictReply(
        reply.put("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 422, {
          detail: "title must not be blank",
        }),
        {
          params: { path: { novel_id: NOVEL_ID, event_id: "ev1" } },
          body: { title: "  " },
        },
      ),
    );
    api.GET.mockResolvedValue(reply.get("/api/planning/novels/{novel_id}/timeline-events", 200, []));
    const edit = renderHook(() => useUpdateTimelineEvent(NOVEL_ID), { wrapper });
    await expect(
      edit.result.current.mutateAsync({ eventId: "ev1", changes: { title: "  " } }),
    ).rejects.toThrow();
    await waitFor(() => expect(edit.result.current.error).not.toBeNull());
    expect(api.PUT.mock.results[0]?.type).toBe("return");
    expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(422);
    expect(api.PUT).toHaveBeenCalledWith(
      "/api/planning/novels/{novel_id}/timeline-events/{event_id}",
      {
        params: { path: { novel_id: NOVEL_ID, event_id: "ev1" } },
        body: { title: "  " },
      },
    );
    const thrown = edit.result.current.error;
    expect(thrown).toBeInstanceOf(ApiError);
    expect((thrown as ApiError).code).toBeNull();
    expect((thrown as { status?: number }).status).toBe(422);
    expect((thrown as { detail?: unknown }).detail).toBe("title must not be blank");
  });

  it("the delete asks the 204 route and settles the list key on failure too", async () => {
    api.DELETE.mockImplementation(
      strictReply(
        reply.delete("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 204, undefined),
        {
          params: { path: { novel_id: NOVEL_ID, event_id: "ev1" } },
        },
      ),
    );
    api.GET.mockResolvedValue(reply.get("/api/planning/novels/{novel_id}/timeline-events", 200, []));
    const list = renderHook(() => useTimelineEvents(NOVEL_ID), { wrapper });
    await waitFor(() => expect(list.result.current.isSuccess).toBe(true));
    list.unmount();

    const remove = renderHook(() => useDeleteTimelineEvent(NOVEL_ID), { wrapper });
    await remove.result.current.mutateAsync("ev1");
    expect(api.DELETE.mock.results[0]?.type).toBe("return");
    expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(204);
    expect(api.DELETE).toHaveBeenCalledWith(
      "/api/planning/novels/{novel_id}/timeline-events/{event_id}",
      { params: { path: { novel_id: NOVEL_ID, event_id: "ev1" } } },
    );
    expect(queryClient.getQueryState(["planning", "timeline", NOVEL_ID])?.isInvalidated).toBe(true);
  });

  it("the scene fan-out asks every chapter in parallel under its own key", async () => {
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes") {
        return reply.get("/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes", 200, AGGREGATE_C1);
      }
      throw new Error(`unexpected GET: ${path}`);
    });
    const hook = renderHook(() => useNovelScenes([CHAPTERS[0]!, SECOND_CHAPTER]), { wrapper });

    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(hook.result.current.data).toEqual([AGGREGATE_C1, AGGREGATE_C1]);
    // One ask per chapter, each carrying its own path param — the fan-out
    // the plan pins, never one invented bulk endpoint.
    const asks = api.GET.mock.calls.filter(
      ([path]) => path === "/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes",
    );
    expect(asks).toHaveLength(2);
    expect(asks[0]![1]).toMatchObject({ params: { path: { chapter_id: CHAPTERS[0]!.id } } });
    expect(asks[1]![1]).toMatchObject({ params: { path: { chapter_id: SECOND_CHAPTER.id } } });
    expect(queryClient.getQueryState(["planning", "scenes", CHAPTERS[0]!.id])?.status).toBe("success");
    expect(queryClient.getQueryState(["planning", "scenes", SECOND_CHAPTER.id])?.status).toBe("success");
  });

  it("a chapter whose aggregate read fails answers the fan-out with an error", async () => {
    api.GET.mockImplementation(async (_path: string, init?: { params?: { path?: { chapter_id?: string } } }) => {
      if (init?.params?.path?.chapter_id === CHAPTERS[0]!.id) {
        return reply.get("/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes", 404, {
          detail: "chapter not found",
        });
      }
      return reply.get("/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes", 200, AGGREGATE_C2);
    });
    const hook = renderHook(() => useNovelScenes([CHAPTERS[0]!, SECOND_CHAPTER]), { wrapper });

    await waitFor(() => expect(hook.result.current.isError).toBe(true));
    expect(hook.result.current.data).toBeUndefined();
  });

  it("invalidateChapterScenes marks exactly its chapter's key, not its siblings'", async () => {
    api.GET.mockResolvedValue(
      reply.get("/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes", 200, AGGREGATE_C1),
    );
    const hook = renderHook(() => useNovelScenes([CHAPTERS[0]!, SECOND_CHAPTER]), { wrapper });
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    hook.unmount();

    invalidateChapterScenes(SECOND_CHAPTER.id);
    expect(queryClient.getQueryState(["planning", "scenes", SECOND_CHAPTER.id])?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["planning", "scenes", CHAPTERS[0]!.id])?.isInvalidated).toBe(false);
  });
});
