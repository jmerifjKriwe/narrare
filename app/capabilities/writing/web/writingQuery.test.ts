// @vitest-environment jsdom

/**
 * Writing's query hooks (#1261 split): the activity aggregate, the shelf
 * invalidation family and the passage search, tested beside writingQuery.
 * Shell reads (novels, chapters) are imported from `@shell/lib/query`;
 * the shared passages family's other door is asserted in
 * knowledgeQuery.test.ts under the same public key.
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
const draftsStore = vi.hoisted(() => ({
  purgeBookDrafts: vi.fn(async () => {}),
}));
vi.mock("./draftStore", () => draftsStore);

const cleanup = vi.hoisted(() => ({
  queueCleanup: vi.fn((operation: () => Promise<unknown>) => {
    void operation().catch(() => false);
  }),
}));
vi.mock("./recoveryPrepare", () => cleanup);

import { isModelChange } from "@shell/lib/api/client";
import { ApiError } from "@shell/lib/api/errors";
import { queryClient, useNovelsQuery } from "@shell/lib/query";
import {
  useActivityQuery,
  useArchiveNovel,
  useDeleteNovel,
  usePassageSearch,
  useScenePassagesQuery,
} from "./writingQuery";
import { apiMock, reply, strictReply } from "@shell/lib/test/api";
import { novel } from "@shell/lib/test/fixtures";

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

const NOVEL = novel({
  id: NOVEL_ID,
  title: "Das erreichbare Buch",
  created_at: "2026-10-30T09:00:00Z",
  updated_at: "2026-10-30T09:00:00Z",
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
    api.PATCH.mockImplementation(
      strictReply(
        reply.patch("/api/writing/novels/{novel_id}", 200, { ...NOVEL, archived_at: "2026-11-16T08:00:00Z" }),
        { params: { path: { novel_id: NOVEL_ID } } },
      ),
    );
    const archive = renderHook(() => useArchiveNovel(), { wrapper });
    await archive.result.current.mutateAsync({ novelId: NOVEL_ID, archived: true });
    expect(api.PATCH.mock.calls[0]?.[1]).toEqual({ params: { path: { novel_id: NOVEL_ID } }, body: { archived_at: expect.any(String) } });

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
    api.POST.mockImplementation(strictReply(mismatch(), { body: { query: "Echo", limit: 5 } }));
    const dock = renderHook(() => usePassageSearch("Echo"), { wrapper });

    await waitFor(() => expect(dock.result.current.isError).toBe(true));
    // The refusal carries its status, code and detail — `isModelChange` is
    // the very predicate the sources face keys its mismatch face on.
    expect(dock.result.current.error).toBeInstanceOf(ApiError);
    expect((dock.result.current.error as ApiError).code).toBe("embedding-mismatch");
    expect(isModelChange(dock.result.current.error)).toBe(true);
    expect((dock.result.current.error as { status?: number }).status).toBe(409);
    expect(api.POST.mock.results[0]?.type).toBe("return"); expect((api.POST.mock.results[0]!.value as { response: Response }).response.status).toBe(409);
    // The failure is cached under the family key both doors read.
    expect(queryClient.getQueryState(["knowledge", "passages", "Echo"])?.status).toBe("error");

    // The sources door meets this same cached refusal under the same key —
    // its half of the family contract is asserted in knowledgeQuery.test.ts
    // beside useSourceSearch, through the shared cache entry.
  });
});

describe("useScenePassagesQuery — the lore dock's cache key", () => {
  it("populates the [\"writing\", \"scene-passages\", sceneId] entry the knowledge delete settles against", async () => {
    api.GET.mockResolvedValue(reply.get("/api/writing/scenes/{scene_id}/passages", 200, []));
    const hook = renderHook(() => useScenePassagesQuery("s1"), { wrapper });
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    // The knowledge-side invalidation test seeds and asserts this exact
    // public key; if the hook's key ever moves, this side fails instead
    // of the delete settling against a stale entry nobody reads.
    expect(queryClient.getQueryState(["writing", "scene-passages", "s1"])?.status).toBe("success");
  });
});

describe("useDeleteNovel — the local purge boundary", () => {
  const novelUrl = "/api/writing/novels/{novel_id}";

  function queuedOperation() {
    const calls = cleanup.queueCleanup.mock.calls;
    expect(calls.length).toBeGreaterThan(0);
    return calls.at(-1)![0] as () => Promise<unknown>;
  }

  it("a confirmed delete purges this book's drafts only once the server confirms it is gone", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/writing/novels/{novel_id}", 204, undefined), {
        params: { path: { novel_id: NOVEL_ID } },
      }),
    );
    api.GET.mockResolvedValue(reply.get(novelUrl, 404, { detail: "novel not found" }));
    const deletion = renderHook(() => useDeleteNovel(), { wrapper });
    await deletion.result.current.mutateAsync(NOVEL_ID);
    await vi.waitFor(() => expect(draftsStore.purgeBookDrafts).toHaveBeenCalledWith(NOVEL_ID));
    expect(api.GET).toHaveBeenCalledWith(novelUrl, { params: { path: { novel_id: NOVEL_ID } } });
  });

  it("a book that exists again retires the cleanup task without purging", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/writing/novels/{novel_id}", 204, undefined), {
        params: { path: { novel_id: NOVEL_ID } },
      }),
    );
    api.GET.mockResolvedValue(reply.get(novelUrl, 200, NOVEL));
    const deletion = renderHook(() => useDeleteNovel(), { wrapper });
    await deletion.result.current.mutateAsync(NOVEL_ID);
    await vi.waitFor(() => expect(api.GET).toHaveBeenCalled());
    // The task answers true: the retry queue drops it, so a restored book's
    // newer drafts are never purged or fenced.
    await expect(queuedOperation()()).resolves.toBe(true);
    expect(draftsStore.purgeBookDrafts).not.toHaveBeenCalled();
  });

  it("a network failure keeps the task for retry; a later 404 purges", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/writing/novels/{novel_id}", 204, undefined), {
        params: { path: { novel_id: NOVEL_ID } },
      }),
    );
    api.GET.mockRejectedValueOnce(new Error("offline"));
    const deletion = renderHook(() => useDeleteNovel(), { wrapper });
    await deletion.result.current.mutateAsync(NOVEL_ID);
    await vi.waitFor(() => expect(api.GET).toHaveBeenCalledTimes(1));
    expect(draftsStore.purgeBookDrafts).not.toHaveBeenCalled();
    const operation = queuedOperation();
    // The retry's confirmation sees the book gone: it purges and drops the task.
    api.GET.mockResolvedValueOnce(reply.get(novelUrl, 404, { detail: "novel not found" }));
    await expect(operation()).resolves.toBe(true);
    expect(draftsStore.purgeBookDrafts).toHaveBeenCalledWith(NOVEL_ID);
  });

  it("a 5xx answer cannot tell: the task stays for retry without purging", async () => {
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/writing/novels/{novel_id}", 204, undefined), {
        params: { path: { novel_id: NOVEL_ID } },
      }),
    );
    api.GET.mockResolvedValue(reply.get(novelUrl, 500, undefined));
    const deletion = renderHook(() => useDeleteNovel(), { wrapper });
    await deletion.result.current.mutateAsync(NOVEL_ID);
    await vi.waitFor(() => expect(api.GET).toHaveBeenCalled());
    await expect(queuedOperation()()).resolves.toBe(false);
    expect(draftsStore.purgeBookDrafts).not.toHaveBeenCalled();
  });

  it("a refused delete purges nothing — a refusal never fences local copies", async () => {
    api.DELETE.mockImplementation(
      strictReply(
        reply.delete("/api/writing/novels/{novel_id}", 404, {
          detail: "the book is not there",
        }),
        { params: { path: { novel_id: NOVEL_ID } } },
      ),
    );
    const deletion = renderHook(() => useDeleteNovel(), { wrapper });
    await expect(deletion.result.current.mutateAsync(NOVEL_ID)).rejects.toThrow("404");
    expect(api.DELETE.mock.results[0]?.type).toBe("return"); expect((api.DELETE.mock.results[0]!.value as { response: Response }).response.status).toBe(404);
    expect(draftsStore.purgeBookDrafts).not.toHaveBeenCalled();
  });
});
