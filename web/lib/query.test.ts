// @vitest-environment jsdom
/**
 * The entity list's placeholder patience (the pure part), and the two
 * workspace hooks: a 200 fills the cache under the key the workbench and the
 * palette read; a 404 is kept as the failure it is — an answer that is not ok
 * throws, so the cache holds either the answer or the error, never an empty
 * book dressed up as data. The client is mocked at its module boundary — the
 * requests themselves are the backend's and the E2Es' to verify.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import { renderHook, waitFor, act } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api/client")>();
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

import { isModelChange } from "./api/client";
import { ApiError } from "./api/errors";
import {
  queryClient,
  sameNovelPlaceholder,
  useAssistantSessionsQuery,
  useChaptersQuery,
  useDocumentsQuery,
  useNovelQuery,
  useNovelsQuery,
  useSettings,
  useSettingsQuery,
  useTheme,
  invalidateChapterScenes,
} from "./query";
import {
  useActivityQuery,
  useArchiveNovel,
  usePassageSearch,
  useScenePassagesQuery,
} from "../../app/capabilities/writing/web/writingQuery";
import {
  useCreateTimelineEvent,
  useDeleteTimelineEvent,
  useNovelScenes,
  useTimelineEvents,
  useUpdateTimelineEvent,
} from "../../app/capabilities/planning/web/planningQuery";
import {
  useDeleteDocument,
  useSourceSearch,
  useUploadDocument,
} from "../../app/capabilities/knowledge/web/knowledgeQuery";
import { useUpdateSettings } from "../../app/capabilities/settings/web/settingsQuery";
import { apiMock, reply } from "./test/api";
import { novel, settings } from "./test/fixtures";

const api = apiMock();

const NOVEL_ID = "6f1c2a52-9d3e-4f6e-8df5-7db9df0f4a52";

const NOVEL = novel({
  id: NOVEL_ID,
  title: "Das erreichbare Buch",
  created_at: "2026-10-30T09:00:00Z",
  updated_at: "2026-10-30T09:00:00Z",
});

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

/** The provider the app mounts everything under — the one real client, so
 *  the hooks run with the defaults they run with in the app (`retry: false`). */
function wrapper({ children }: { children: ReactNode }) {
  return createElement(QueryClientProvider, { client: queryClient }, children);
}

afterEach(() => {
  queryClient.clear();
  vi.clearAllMocks();
});

describe("useNovelQuery", () => {
  it("fills [\"novels\", id] with the row a 200 carried", async () => {
    api.GET.mockResolvedValue(reply.get("/api/writing/novels/{novel_id}", 200, NOVEL));
    const hook = renderHook(() => useNovelQuery(NOVEL_ID), { wrapper });

    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(hook.result.current.data).toEqual(NOVEL);
    expect(api.GET).toHaveBeenCalledWith("/api/writing/novels/{novel_id}", {
      params: { path: { novel_id: NOVEL_ID } },
    });
    // The key is part of the contract: the shelf's writes invalidate this
    // row through the ["novels"] prefix, and the palette reads the same key.
    expect(queryClient.getQueryState(["novels", NOVEL_ID])?.status).toBe("success");
  });

  it("keeps a 404 as an error, never as an empty book", async () => {
    api.GET.mockResolvedValue(reply.get("/api/writing/novels/{novel_id}", 404, { detail: "novel not found" }));
    const hook = renderHook(() => useNovelQuery(NOVEL_ID), { wrapper });

    await waitFor(() => expect(hook.result.current.isError).toBe(true));
    expect(hook.result.current.data).toBeUndefined();
    expect(hook.result.current.error?.message).toContain("404");
  });
});

describe("useNovelsQuery — the shelf's list, the archive toggle a real refetch", () => {
  const ACTIVE = [{ ...NOVEL, title: "Das aktive Buch" }];
  const ARCHIVED = [{ ...NOVEL, id: "archived-row", title: "Das archivierte Buch" }];

  it("the default asks without a parameter and caches under the false key", async () => {
    api.GET.mockResolvedValue(reply.get("/api/writing/novels", 200, ACTIVE));
    const hook = renderHook(() => useNovelsQuery(), { wrapper });

    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(hook.result.current.data).toEqual(ACTIVE);
    // The default ask keeps its bare shape — include_archived=false is the
    // server's own default, no parameter sent.
    expect(api.GET).toHaveBeenCalledWith("/api/writing/novels");
    expect(queryClient.getQueryState(["novels", { include_archived: false }])?.status).toBe("success");
  });

  it("includeArchived asks the parameter and caches under its own key", async () => {
    api.GET.mockResolvedValue(reply.get("/api/writing/novels", 200, [...ACTIVE, ...ARCHIVED]));
    const hook = renderHook(() => useNovelsQuery(true), { wrapper });

    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(api.GET).toHaveBeenCalledWith("/api/writing/novels", {
      params: { query: { include_archived: true } },
    });
    expect(queryClient.getQueryState(["novels", { include_archived: true }])?.status).toBe("success");
  });

  it("the toggle holds the previous list while the new ask is in flight", async () => {
    // The archive toggle must not flash the skeleton: the shelf keeps the
    // answer it has until the widened (or narrowed) list lands.
    let resolveArchived!: (answer: ReturnType<typeof reply.get<"/api/writing/novels", 200>>) => void;
    api.GET.mockImplementation(async (_path: string, init?: { params?: { query?: { include_archived?: boolean } } }) => {
      if (init?.params?.query?.include_archived) {
        return new Promise<ReturnType<typeof reply.get<"/api/writing/novels", 200>>>((resolve) => {
          resolveArchived = resolve;
        });
      }
      return reply.get("/api/writing/novels", 200, ACTIVE);
    });
    const hook = renderHook(({ archived }: { archived: boolean }) => useNovelsQuery(archived), {
      wrapper,
      initialProps: { archived: false },
    });
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));

    hook.rerender({ archived: true });
    await waitFor(() => expect(hook.result.current.isPlaceholderData).toBe(true));
    expect(hook.result.current.data).toEqual(ACTIVE);
    expect(hook.result.current.isPending).toBe(false);

    resolveArchived(reply.get("/api/writing/novels", 200, [...ACTIVE, ...ARCHIVED]));
    await waitFor(() => expect(hook.result.current.isPlaceholderData).toBe(false));
    expect(hook.result.current.data).toEqual([...ACTIVE, ...ARCHIVED]);
  });

  it("the writes' [\"novels\"] prefix invalidation reaches both list keys", async () => {
    api.GET.mockResolvedValue(reply.get("/api/writing/novels", 200, ACTIVE));
    const off = renderHook(() => useNovelsQuery(false), { wrapper });
    const on = renderHook(() => useNovelsQuery(true), { wrapper });
    await waitFor(() => expect(off.result.current.isSuccess).toBe(true));
    await waitFor(() => expect(on.result.current.isSuccess).toBe(true));

    // Unmounted, the queries hold the invalidated state instead of
    // refetching it away at once — the prefix's reach is what is pinned.
    off.unmount();
    on.unmount();
    await queryClient.invalidateQueries({ queryKey: ["novels"] });
    expect(queryClient.getQueryState(["novels", { include_archived: false }])?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["novels", { include_archived: true }])?.isInvalidated).toBe(true);
  });
});

describe("useChaptersQuery", () => {
  it("fills [\"chapters\", id] with the list a 200 carried", async () => {
    api.GET.mockResolvedValue(reply.get("/api/writing/novels/{novel_id}/chapters", 200, CHAPTERS));
    const hook = renderHook(() => useChaptersQuery(NOVEL_ID), { wrapper });

    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(hook.result.current.data).toEqual(CHAPTERS);
    expect(api.GET).toHaveBeenCalledWith("/api/writing/novels/{novel_id}/chapters", {
      params: { path: { novel_id: NOVEL_ID } },
    });
    expect(queryClient.getQueryState(["chapters", NOVEL_ID])?.status).toBe("success");
  });

  it("keeps a 404 as an error, never as an empty list", async () => {
    api.GET.mockResolvedValue(
      reply.get("/api/writing/novels/{novel_id}/chapters", 404, { detail: "chapter not found" }),
    );
    const hook = renderHook(() => useChaptersQuery(NOVEL_ID), { wrapper });

    await waitFor(() => expect(hook.result.current.isError).toBe(true));
    expect(hook.result.current.data).toBeUndefined();
    expect(hook.result.current.error?.message).toContain("404");
  });
});

describe("useActivityQuery — the atelier's aggregate, the banner's read", () => {
  const ACTIVITY = {
    points: [
      { date: "2026-11-15", words: 0 },
      { date: "2026-11-16", words: 412 },
    ],
    streak_days: 1,
    weekly_average: 13.7,
    today_words: 412,
    daily_goal_words: 750,
    goal_met: false,
    goal_remaining: 338,
    novels: [],
  };

  it("the default ask keeps its bare shape and caches under the days key", async () => {
    api.GET.mockResolvedValue(reply.get("/api/writing/activity", 200, ACTIVITY));
    const hook = renderHook(() => useActivityQuery(), { wrapper });

    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(hook.result.current.data).toEqual(ACTIVITY);
    // days=30 is the server's own default — the ask sends no parameter,
    // the novels list's bare-shape convention.
    expect(api.GET).toHaveBeenCalledWith("/api/writing/activity");
    expect(queryClient.getQueryState(["activity", { days: 30 }])?.status).toBe("success");
  });

  it("a narrower window asks its parameter and caches under its own key", async () => {
    api.GET.mockResolvedValue(reply.get("/api/writing/activity", 200, ACTIVITY));
    const hook = renderHook(() => useActivityQuery(7), { wrapper });

    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(api.GET).toHaveBeenCalledWith("/api/writing/activity", {
      params: { query: { days: 7 } },
    });
    expect(queryClient.getQueryState(["activity", { days: 7 }])?.status).toBe("success");
  });

  it("keeps a refusal as an error with its status — never an empty window", async () => {
    api.GET.mockResolvedValue(
      reply.get("/api/writing/activity", 422, {
        detail: [{ loc: ["query", "days"], msg: "down", type: "value_error" }],
      }),
    );
    const hook = renderHook(() => useActivityQuery(), { wrapper });

    await waitFor(() => expect(hook.result.current.isError).toBe(true));
    expect(hook.result.current.data).toBeUndefined();
    expect(hook.result.current.error?.message).toContain("422");
  });
});

describe("the shelf's invalidation family — the list and the aggregate move together", () => {
  it("a novel write invalidates the activity key beside the novels prefix", async () => {
    // Both reads stand cached, then unmount — an invalidated query holds
    // its state instead of refetching it away, the prefix-reach pin's shape.
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/writing/activity") {
        return reply.get("/api/writing/activity", 200, {
          points: [],
          streak_days: 0,
          weekly_average: 0,
          today_words: 0,
          daily_goal_words: null,
          goal_met: false,
          goal_remaining: 0,
          novels: [],
        });
      }
      return reply.get("/api/writing/novels", 200, []);
    });
    const activity = renderHook(() => useActivityQuery(), { wrapper });
    const novels = renderHook(() => useNovelsQuery(), { wrapper });
    await waitFor(() => expect(activity.result.current.isSuccess).toBe(true));
    await waitFor(() => expect(novels.result.current.isSuccess).toBe(true));
    activity.unmount();
    novels.unmount();

    // A shelf write through the family's door: the archive PATCH succeeds.
    api.PATCH.mockResolvedValue(
      reply.patch("/api/writing/novels/{novel_id}", 200, { ...NOVEL, archived_at: "2026-11-16T08:00:00Z" }),
    );
    const archive = renderHook(() => useArchiveNovel(), { wrapper });
    await archive.result.current.mutateAsync({ novelId: NOVEL_ID, archived: true });

    // The banner's aggregate is asked again — a chapter write moves it the
    // same way, through the same door (the workspace wave's save hook).
    expect(queryClient.getQueryState(["activity", { days: 30 }])?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["novels", { include_archived: false }])?.isInvalidated).toBe(true);
  });
});

describe("the shared [\"knowledge\", \"passages\"] family — one cache, one refusal shape", () => {
  /** The 409 the corpus answers when its embeddings are another model's. */
  function mismatch() {
    return reply.post("/api/knowledge/search", 409, {
      detail: { code: "embedding-mismatch", stored: 1536, found: 768 },
    });
  }

  it("the dock's door throws the enriched refusal — a cached 409 is the mismatch, never an outage", async () => {
    api.POST.mockResolvedValue(mismatch());
    const dock = renderHook(() => usePassageSearch("Echo"), { wrapper });

    await waitFor(() => expect(dock.result.current.isError).toBe(true));
    // The refusal carries its status, code and detail — `isModelChange` is
    // the very predicate the sources face keys its mismatch face on.
    expect(dock.result.current.error).toBeInstanceOf(ApiError);
    expect((dock.result.current.error as ApiError).code).toBe("embedding-mismatch");
    expect(isModelChange(dock.result.current.error)).toBe(true);
    expect((dock.result.current.error as { status?: number }).status).toBe(409);
    // The failure is cached under the family key both doors read.
    expect(queryClient.getQueryState(["knowledge", "passages", "Echo"])?.status).toBe("error");

    // The sources door, mounted on the same cached entry, meets the same
    // enriched refusal — whichever door asked, the face names the mismatch.
    dock.unmount();
    const sources = renderHook(() => useSourceSearch("Echo"), { wrapper });
    await waitFor(() => expect(sources.result.current.isError).toBe(true));
    expect(isModelChange(sources.result.current.error)).toBe(true);
  });
});

describe("the document mutations' invalidation family — the archive and the corpus move together", () => {
  it("a settled delete refetches a standing passage query — a deleted document must not survive a same-string resubmit", async () => {
    api.POST.mockResolvedValue(reply.post("/api/knowledge/search", 200, []));
    api.GET.mockImplementation((path: string) =>
      path === "/api/writing/scenes/{scene_id}/passages"
        ? Promise.resolve(reply.get("/api/writing/scenes/{scene_id}/passages", 200, []))
        : Promise.resolve(reply.get("/api/knowledge/documents", 200, [])),
    );
    api.DELETE.mockResolvedValue(reply.delete("/api/knowledge/documents/{document_id}", 204, undefined));
    const passages = renderHook(() => useSourceSearch("Echo"), { wrapper });
    await waitFor(() => expect(passages.result.current.isSuccess).toBe(true));
    const asks = () => api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/search").length;
    expect(asks()).toBe(1);
    // A dock's scene-passages list stands in the same cache: the chunk
    // cascade empties it server-side, so the settle must invalidate it
    // too — unmounted, the entry holds the invalidated state.
    const scenePassages = renderHook(() => useScenePassagesQuery("s1"), { wrapper });
    await waitFor(() => expect(scenePassages.result.current.isSuccess).toBe(true));
    scenePassages.unmount();

    const del = renderHook(() => useDeleteDocument(), { wrapper });
    await del.result.current.mutateAsync("d1");
    // The settle invalidates the passages family: the standing same-string
    // query asks the corpus again, so a just-deleted document's chunks are
    // not replayed from the cache.
    await waitFor(() => expect(asks()).toBeGreaterThan(1));
    expect(queryClient.getQueryState(["writing", "scene-passages", "s1"])?.isInvalidated).toBe(true);
  });

  it("a settled upload invalidates the passages family beside the documents list", async () => {
    api.POST.mockImplementation((path: string) => {
      if (path === "/api/knowledge/documents") {
        return Promise.resolve(
          reply.post("/api/knowledge/documents", 201, {
            id: "d1",
            title: "Neue Quelle.txt",
            created_at: "2026-11-19T10:00:00Z",
            byte_size: 1,
            chunk_count: 0,
            stale: false,
          }),
        );
      }
      return Promise.resolve(reply.post("/api/knowledge/search", 200, []));
    });
    api.GET.mockResolvedValue(reply.get("/api/knowledge/documents", 200, []));
    const passages = renderHook(() => useSourceSearch("Echo"), { wrapper });
    const documents = renderHook(() => useDocumentsQuery(), { wrapper });
    await waitFor(() => expect(passages.result.current.isSuccess).toBe(true));
    // Unmounted, the entries hold the invalidated state instead of
    // refetching it away — the prefix-reach pin's shape.
    passages.unmount();
    documents.unmount();

    const upload = renderHook(() => useUploadDocument(), { wrapper });
    await upload.result.current.mutateAsync(new File(["x"], "Neue Quelle.txt", { type: "text/plain" }));
    expect(queryClient.getQueryState(["knowledge", "passages", "Echo"])?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["knowledge", "documents"])?.isInvalidated).toBe(true);
  });
});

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
  const SECOND_CHAPTER = { ...CHAPTERS[0], id: "c2", position: 1 };
  const AGGREGATE_C1 = {
    chapter_id: CHAPTERS[0].id,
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
    api.POST.mockResolvedValue(reply.post("/api/planning/novels/{novel_id}/timeline-events", 201, EVENT));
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
    expect(queryClient.getQueryState(["planning", "timeline", NOVEL_ID])?.isInvalidated).toBe(true);
  });

  it("the edit carries only the dirtied fields — a null clears, an absent field stays", async () => {
    api.PUT.mockResolvedValue(
      reply.put("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 200, EVENT),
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
    expect(api.PUT).toHaveBeenCalledWith(
      "/api/planning/novels/{novel_id}/timeline-events/{event_id}",
      {
        params: { path: { novel_id: NOVEL_ID, event_id: "ev1" } },
        body: { title: "Der Große Bruch (korrigiert)", chapter_id: null },
      },
    );
  });

  it("a refused 422 carries its detail across the mutation boundary", async () => {
    api.PUT.mockResolvedValue(
      reply.put("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 422, {
        detail: "title must not be blank",
      }),
    );
    api.GET.mockResolvedValue(reply.get("/api/planning/novels/{novel_id}/timeline-events", 200, []));
    const edit = renderHook(() => useUpdateTimelineEvent(NOVEL_ID), { wrapper });
    await expect(
      edit.result.current.mutateAsync({ eventId: "ev1", changes: { title: "  " } }),
    ).rejects.toThrow();
    await waitFor(() => expect(edit.result.current.error).not.toBeNull());
    const thrown = edit.result.current.error;
    expect(thrown).toBeInstanceOf(ApiError);
    expect((thrown as ApiError).code).toBeNull();
    expect((thrown as { status?: number }).status).toBe(422);
    expect((thrown as { detail?: unknown }).detail).toBe("title must not be blank");
  });

  it("the delete asks the 204 route and settles the list key on failure too", async () => {
    api.DELETE.mockResolvedValue(
      reply.delete("/api/planning/novels/{novel_id}/timeline-events/{event_id}", 204, undefined),
    );
    api.GET.mockResolvedValue(reply.get("/api/planning/novels/{novel_id}/timeline-events", 200, []));
    const list = renderHook(() => useTimelineEvents(NOVEL_ID), { wrapper });
    await waitFor(() => expect(list.result.current.isSuccess).toBe(true));
    list.unmount();

    const remove = renderHook(() => useDeleteTimelineEvent(NOVEL_ID), { wrapper });
    await remove.result.current.mutateAsync("ev1");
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
    const hook = renderHook(() => useNovelScenes([CHAPTERS[0], SECOND_CHAPTER]), { wrapper });

    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(hook.result.current.data).toEqual([AGGREGATE_C1, AGGREGATE_C1]);
    // One ask per chapter, each carrying its own path param — the fan-out
    // the plan pins, never one invented bulk endpoint.
    const asks = api.GET.mock.calls.filter(
      ([path]) => path === "/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes",
    );
    expect(asks).toHaveLength(2);
    expect(asks[0][1]).toMatchObject({ params: { path: { chapter_id: CHAPTERS[0].id } } });
    expect(asks[1][1]).toMatchObject({ params: { path: { chapter_id: SECOND_CHAPTER.id } } });
    expect(queryClient.getQueryState(["planning", "scenes", CHAPTERS[0].id])?.status).toBe("success");
    expect(queryClient.getQueryState(["planning", "scenes", SECOND_CHAPTER.id])?.status).toBe("success");
  });

  it("a chapter whose aggregate read fails answers the fan-out with an error", async () => {
    api.GET.mockImplementation(async (_path: string, init?: { params?: { path?: { chapter_id?: string } } }) => {
      if (init?.params?.path?.chapter_id === CHAPTERS[0].id) {
        return reply.get("/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes", 404, {
          detail: "chapter not found",
        });
      }
      return reply.get("/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes", 200, AGGREGATE_C2);
    });
    const hook = renderHook(() => useNovelScenes([CHAPTERS[0], SECOND_CHAPTER]), { wrapper });

    await waitFor(() => expect(hook.result.current.isError).toBe(true));
    expect(hook.result.current.data).toBeUndefined();
  });

  it("invalidateChapterScenes marks exactly its chapter's key, not its siblings'", async () => {
    api.GET.mockResolvedValue(
      reply.get("/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes", 200, AGGREGATE_C1),
    );
    const hook = renderHook(() => useNovelScenes([CHAPTERS[0], SECOND_CHAPTER]), { wrapper });
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    hook.unmount();

    invalidateChapterScenes(SECOND_CHAPTER.id);
    expect(queryClient.getQueryState(["planning", "scenes", SECOND_CHAPTER.id])?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["planning", "scenes", CHAPTERS[0].id])?.isInvalidated).toBe(false);
  });
});

/**
 * The entity list's placeholder patience: the previous answer stays on
 * screen only while the ask is still the same novel's — a narrowed filter
 * must not blank the list it narrows, but a switch to another novel must
 * not carry the previous novel's rows across. Those rows are selectable,
 * with merge, edit and delete offered on them, so showing them for a
 * story they do not belong to is a lie the next click would carry out.
 */
describe("sameNovelPlaceholder", () => {
  const placeholder = sameNovelPlaceholder("novel-1");
  const previous = [{ id: "e1" }];

  it("keeps the previous answer while the novel is the same", () => {
    expect(
      placeholder(previous, { queryKey: ["knowledge", "entities", "novel-1", {}] }),
    ).toBe(previous);
  });

  it("answers undefined when the previous answer was another novel's", () => {
    expect(
      placeholder(previous, { queryKey: ["knowledge", "entities", "novel-2", {}] }),
    ).toBeUndefined();
  });

  it("answers undefined when there is no previous query", () => {
    expect(placeholder(previous, undefined)).toBeUndefined();
  });
});

// --- The settings surface's seams (W7 Task 3) -------------------------------

const SETTINGS_ROW = {
  locale: "de",
  theme: "light",
  author_name: "H. Calder",
  daily_goal_words: 500,
  update_check_interval_days: 7,
  email: "h.calder@station7.de",
  author_typology: null,
  dramatic_form: null,
  ai_role: null,
  canon_strictness: null,
};

/** The wire row behind SETTINGS_ROW: the full SettingsRead the server sends
 *  (the mapped expectations above pick their fields from it). */
const SETTINGS_WIRE = settings({ ...SETTINGS_ROW });

describe("useSettingsQuery — the tolerant read keeps a settled row through an outage", () => {
  const TOLERANT_ROW = {
    locale: "de",
    theme: "light",
    author_name: "H. Calder",
    daily_goal_words: 500,
    email: "h.calder@station7.de",
    author_typology: null,
    dramatic_form: null,
    ai_role: null,
    canon_strictness: null,
  };
  const NULLS = {
    locale: null,
    theme: null,
    author_name: null,
    daily_goal_words: null,
    email: null,
    author_typology: null,
    dramatic_form: null,
    ai_role: null,
    canon_strictness: null,
  };

  it("keeps the settled row when a refetch throws", async () => {
    api.GET.mockResolvedValueOnce(reply.get("/api/settings", 200, SETTINGS_WIRE));
    const { result } = renderHook(() => useSettingsQuery(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    api.GET.mockRejectedValueOnce(new Error("offline"));
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["settings"], exact: true });
    });

    // The outage may not erase a row the boot already adopted: the cached
    // answer is the honest reply, not the dressed nulls.
    await waitFor(() => expect(result.current.data).toEqual(TOLERANT_ROW));
    expect(queryClient.getQueryData(["settings"])).toEqual(TOLERANT_ROW);
  });

  it("keeps the settled row when a refetch answers non-ok without a body", async () => {
    api.GET.mockResolvedValueOnce(reply.get("/api/settings", 200, SETTINGS_WIRE));
    const { result } = renderHook(() => useSettingsQuery(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    api.GET.mockResolvedValueOnce(reply.get("/api/settings", 500, undefined));
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["settings"], exact: true });
    });

    await waitFor(() => expect(result.current.data).toEqual(TOLERANT_ROW));
    expect(queryClient.getQueryData(["settings"])).toEqual(TOLERANT_ROW);
  });

  it("still answers the boot's outage with nulls when no row is cached", async () => {
    api.GET.mockRejectedValueOnce(new Error("offline"));
    const { result } = renderHook(() => useSettingsQuery(), { wrapper });

    // The first read has nothing to keep: the boot's contract is the nulls
    // that let its gate open.
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual(NULLS);
  });
});

describe("useSettings — the settings surface's strict read", () => {
  it("fills [\"settings\",\"read\"] with the row a 200 carried", async () => {
    api.GET.mockResolvedValueOnce(reply.get("/api/settings", 200, SETTINGS_WIRE));
    const { result } = renderHook(() => useSettings(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual(SETTINGS_ROW);
    expect(queryClient.getQueryData(["settings", "read"])).toEqual(SETTINGS_ROW);
  });

  it("keeps a refusal as the error it is — never dressed-up nulls", async () => {
    api.GET.mockResolvedValueOnce(reply.get("/api/settings", 500, undefined));
    const { result } = renderHook(() => useSettings(), { wrapper });
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.data).toBeUndefined();
  });

  it("a network failure is an error too — the outage face's own trigger", async () => {
    api.GET.mockRejectedValueOnce(new Error("offline"));
    const { result } = renderHook(() => useSettings(), { wrapper });
    await waitFor(() => expect(result.current.isError).toBe(true));
  });

  it("the chrome's write invalidation reaches this key — one family, one refetch", async () => {
    api.GET.mockImplementation(async () => reply.get("/api/settings", 200, SETTINGS_WIRE));
    const { result } = renderHook(() => useSettings(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const before = api.GET.mock.calls.filter(([path]) => path === "/api/settings").length;
    await queryClient.invalidateQueries({ queryKey: ["settings"] });
    await waitFor(() =>
      expect(api.GET.mock.calls.filter(([path]) => path === "/api/settings").length).toBeGreaterThan(
        before,
      ),
    );
  });
});

describe("useUpdateSettings — the preference write, the novel-update rule", () => {
  it("carries the locale always and only the dirtied profile fields", async () => {
    api.PATCH.mockResolvedValueOnce(reply.patch("/api/settings", 200, SETTINGS_WIRE));
    const { result } = renderHook(() => useUpdateSettings(), { wrapper });
    result.current.mutate({ locale: "de", authorName: "Neuer Name" });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const call = api.PATCH.mock.calls.find(([path]) => path === "/api/settings");
    expect(call?.[1].body).toEqual({ locale: "de", author_name: "Neuer Name" });
    // Absent keeps: the body names no goal key at all — the server's
    // model_fields_set reads the absence as "no change".
    expect("daily_goal_words" in (call?.[1].body ?? {})).toBe(false);
  });

  it("carries the update check's interval under its wire name", async () => {
    api.PATCH.mockResolvedValueOnce(reply.patch("/api/settings", 200, SETTINGS_WIRE));
    const { result } = renderHook(() => useUpdateSettings(), { wrapper });
    result.current.mutate({ locale: "de", update_check_interval_days: 3 });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const call = api.PATCH.mock.calls.find(([path]) => path === "/api/settings");
    expect(call?.[1].body).toEqual({ locale: "de", update_check_interval_days: 3 });
    expect("author_name" in (call?.[1].body ?? {})).toBe(false);
    expect("daily_goal_words" in (call?.[1].body ?? {})).toBe(false);
  });

  it("a carried null clears — the name back to the email label, the goal to no goal", async () => {
    api.PATCH.mockResolvedValueOnce(
      reply.patch("/api/settings", 200, { ...SETTINGS_WIRE, author_name: null }),
    );
    const { result } = renderHook(() => useUpdateSettings(), { wrapper });
    result.current.mutate({ locale: null, authorName: null, dailyGoalWords: null });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const call = api.PATCH.mock.calls.find(([path]) => path === "/api/settings");
    expect(call?.[1].body).toEqual({ locale: null, author_name: null, daily_goal_words: null });
  });

  it("a settled write invalidates the settings prefix beside the activity key", async () => {
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") return reply.get("/api/settings", 200, SETTINGS_WIRE);
      if (path === "/api/writing/activity") {
        return reply.get("/api/writing/activity", 200, {
          points: [],
          streak_days: 0,
          weekly_average: 0,
          today_words: 0,
          daily_goal_words: null,
          goal_met: false,
          goal_remaining: 0,
          novels: [],
        });
      }
      throw new Error(`unexpected request: ${path}`);
    });
    api.PATCH.mockResolvedValue(reply.patch("/api/settings", 200, SETTINGS_WIRE));
    const settings = renderHook(() => useSettings(), { wrapper });
    const activity = renderHook(() => useActivityQuery(), { wrapper });
    await waitFor(() => expect(settings.result.current.isSuccess).toBe(true));
    await waitFor(() => expect(activity.result.current.isSuccess).toBe(true));
    const reads = () => api.GET.mock.calls.length;
    const before = reads();
    const { result } = renderHook(() => useUpdateSettings(), { wrapper });
    result.current.mutate({ locale: "de", dailyGoalWords: 750 });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    await waitFor(() => expect(reads()).toBeGreaterThan(before + 1));
  });

  it("a 422 refusal carries status and detail across the mutation boundary", async () => {
    api.PATCH.mockResolvedValueOnce(
      reply.patch("/api/settings", 422, {
        detail: [{ loc: ["body", "daily_goal_words"], msg: "out of bounds", type: "value_error" }],
      }),
    );
    const { result } = renderHook(() => useUpdateSettings(), { wrapper });
    result.current.mutate({ locale: "de", dailyGoalWords: 0 });
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect((result.current.error as Error & { status?: number }).status).toBe(422);
    expect((result.current.error as Error & { detail?: unknown }).detail).toEqual([
      { loc: ["body", "daily_goal_words"], msg: "out of bounds", type: "value_error" },
    ]);
  });
});

describe("useTheme — the one theme write, the rail's and the page's seam", () => {
  it("applies at once, PATCHes the theme door, refreshes the cached row", async () => {
    api.GET.mockResolvedValue(reply.get("/api/settings", 200, SETTINGS_WIRE));
    const probe = renderHook(() => useSettingsQuery(), { wrapper });
    await waitFor(() => expect(probe.result.current.isSuccess).toBe(true));
    api.PATCH.mockResolvedValueOnce(reply.patch("/api/settings/theme", 200, { theme: "dark" }));
    const { result } = renderHook(() => useTheme(), { wrapper });
    expect(result.current.theme).toBe("light");
    const before = api.GET.mock.calls.filter(([path]) => path === "/api/settings").length;
    await act(async () => {
      await result.current.setTheme("dark");
    });
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } });
    // The invalidation is the row's refetch — the next reader sees the write.
    await waitFor(() =>
      expect(api.GET.mock.calls.filter(([path]) => path === "/api/settings").length).toBeGreaterThan(
        before,
      ),
    );
  });

  it("Systemstandard clears the attribute and writes the carried null", async () => {
    queryClient.setQueryData(["settings"], { ...SETTINGS_ROW, theme: "dark" });
    api.GET.mockResolvedValue(reply.get("/api/settings", 200, { ...SETTINGS_WIRE, theme: null }));
    api.PATCH.mockResolvedValueOnce(reply.patch("/api/settings/theme", 200, { theme: null }));
    const { result } = renderHook(() => useTheme(), { wrapper });
    await act(async () => {
      await result.current.setTheme(null);
    });
    expect(document.documentElement.dataset.theme).toBeUndefined();
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: null } });
  });

  it("a refusal restores the prior appearance — never a half-applied choice", async () => {
    queryClient.setQueryData(["settings"], { ...SETTINGS_ROW, theme: "light" });
    api.PATCH.mockResolvedValueOnce(reply.patch("/api/settings/theme", 409, { detail: "refused" }));
    const { result } = renderHook(() => useTheme(), { wrapper });
    await act(async () => {
      await result.current.setTheme("dark");
    });
    expect(document.documentElement.dataset.theme).toBe("light");
    // A refused write asks nothing: no invalidation follows a refusal.
    expect(api.GET.mock.calls.length).toBe(0);
  });
});

describe("useAssistantSessionsQuery — the mode rides the key and the wire", () => {
  const SESSION_ROW = {
    id: "71bfa163-2c8f-4a6f-9e07-6f5f2c8d1b63",
    novel_id: NOVEL_ID,
    mode: "knowledge.entity",
    entity_type: "object",
    target_id: null,
    name: "Mira",
    closed_at: null,
    created_at: "2026-11-24T14:00:00Z",
    updated_at: "2026-11-24T14:00:00Z",
  };

  it("sends the mode and caches under [\"chat\", \"sessions\", novel, mode]", async () => {
    api.GET.mockResolvedValue(reply.get("/api/chat/sessions", 200, { items: [SESSION_ROW] }));
    const hook = renderHook(() => useAssistantSessionsQuery(NOVEL_ID, "knowledge.entity"), {
      wrapper,
    });

    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(hook.result.current.data).toEqual([SESSION_ROW]);
    // The mode is part of the key and of the wire alike: one consumer's rows
    // never stand in another's cache, and the server filters, not the face.
    expect(api.GET).toHaveBeenCalledWith("/api/chat/sessions", {
      params: { query: { novel_id: NOVEL_ID, mode: "knowledge.entity" } },
    });
    expect(
      queryClient.getQueryState(["chat", "sessions", NOVEL_ID, "knowledge.entity"])?.status,
    ).toBe("success");
    expect(queryClient.getQueryData(["chat", "sessions", NOVEL_ID])).toBeUndefined();
  });

  it("a second mode asks its own mode and caches apart", async () => {
    api.GET.mockResolvedValue(reply.get("/api/chat/sessions", 200, { items: [SESSION_ROW] }));
    const interviews = renderHook(() => useAssistantSessionsQuery(NOVEL_ID, "knowledge.entity"), {
      wrapper,
    });
    const chats = renderHook(() => useAssistantSessionsQuery(NOVEL_ID, "chat.free"), { wrapper });

    await waitFor(() => expect(interviews.result.current.isSuccess).toBe(true));
    await waitFor(() => expect(chats.result.current.isSuccess).toBe(true));
    expect(api.GET).toHaveBeenCalledWith("/api/chat/sessions", {
      params: { query: { novel_id: NOVEL_ID, mode: "chat.free" } },
    });
    expect(queryClient.getQueryState(["chat", "sessions", NOVEL_ID, "chat.free"])?.status).toBe(
      "success",
    );
    expect(
      queryClient.getQueryState(["chat", "sessions", NOVEL_ID, "knowledge.entity"])?.status,
    ).toBe("success");
  });
});
