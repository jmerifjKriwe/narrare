// @vitest-environment jsdom

/**
 * The shell query hooks' tests (the #1261 split): the reads the chrome and
 * every capability mount through the shell module — novels/chapters lists,
 * settings reads, theme, assistant sessions — plus the placeholder rule.
 * Capability-owned hooks are tested beside their modules
 * (`writingQuery.test.ts`, `knowledgeQuery.test.ts`, `planningQuery.test.ts`,
 * `settingsQuery.test.ts`); cross-capability cache contracts assert through
 * the shared cache's public keys there.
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
import {
  queryClient,
  sameNovelPlaceholder,
  useAssistantSessionsQuery,
  useChaptersQuery,
  useNovelQuery,
  useNovelsQuery,
  useSettings,
  useSettingsQuery,
  useTheme,
} from "./query";
import { apiMock, reply, strictReply } from "./test/api";
import { novel, settings } from "./test/fixtures";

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

describe("useTheme — the one theme write, the rail's and the page's seam", () => {
  function seedThemeCaches(theme: string | null) {
    const tolerant = {
      locale: SETTINGS_ROW.locale,
      theme,
      author_name: "Tolerant Author",
      daily_goal_words: 111,
      email: SETTINGS_ROW.email,
      author_typology: SETTINGS_ROW.author_typology,
      dramatic_form: SETTINGS_ROW.dramatic_form,
      ai_role: SETTINGS_ROW.ai_role,
      canon_strictness: SETTINGS_ROW.canon_strictness,
    };
    const strict = {
      ...tolerant,
      author_name: "Strict Author",
      daily_goal_words: 222,
      update_check_interval_days: 9,
    };
    queryClient.setQueryData(["settings"], tolerant);
    queryClient.setQueryData(["settings", "read"], strict);
    return { tolerant, strict };
  }

  it("applies at once, PATCHes the theme door, refreshes the cached row", async () => {
    api.GET.mockResolvedValue(reply.get("/api/settings", 200, SETTINGS_WIRE));
    const probe = renderHook(() => useSettingsQuery(), { wrapper });
    await waitFor(() => expect(probe.result.current.isSuccess).toBe(true));
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/settings/theme", 200, { theme: "dark" }), { body: { theme: "dark" } }),
    );
    const { result } = renderHook(() => useTheme(), { wrapper });
    expect(result.current.theme).toBe("light");
    const before = api.GET.mock.calls.filter(([path]) => path === "/api/settings").length;
    await act(async () => {
      await result.current.setTheme("dark");
    });
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(200);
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
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/settings/theme", 200, { theme: null }), { body: { theme: null } }),
    );
    const { result } = renderHook(() => useTheme(), { wrapper });
    await act(async () => {
      await result.current.setTheme(null);
    });
    expect(document.documentElement.dataset.theme).toBeUndefined();
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: null } });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(200);
  });

  it("patches both settings caches optimistically while the write is pending, then succeeds", async () => {
    const { tolerant, strict } = seedThemeCaches("light");
    let serverTheme: string | null = "light";
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/settings") {
        return reply.get(
          "/api/settings",
          200,
          settings({
            ...SETTINGS_ROW,
            theme: serverTheme,
            author_name: "Tolerant Author",
            daily_goal_words: 111,
          }),
        );
      }
      throw new Error(`unexpected request: ${path}`);
    });
    const pendingAnswer = reply.patch("/api/settings/theme", 200, { theme: "dark" });
    const strictPending = strictReply(pendingAnswer, { body: { theme: "dark" } });
    let settlePatch!: () => void;
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      const answer = strictPending(path, init);
      return new Promise((resolve) => {
        settlePatch = () => resolve(answer);
      });
    });
    const { result } = renderHook(() => useTheme(), { wrapper });
    let pending!: Promise<void>;
    await act(async () => {
      pending = result.current.setTheme("dark");
    });

    // The pending write already paints the row in both caches, keeping every
    // other field of each cache intact.
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(queryClient.getQueryData(["settings"])).toEqual({ ...tolerant, theme: "dark" });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual({ ...strict, theme: "dark" });
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } });

    serverTheme = "dark";
    await act(async () => {
      settlePatch();
      await pending;
    });
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(queryClient.getQueryData(["settings"])).toEqual({ ...tolerant, theme: "dark" });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual({ ...strict, theme: "dark" });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    const delivered = await (api.PATCH.mock.results[0]?.value as Promise<{ response: Response }>);
    expect(delivered).toBe(pendingAnswer);
    expect(delivered.response.status).toBe(200);
  });

  it("a failed write rolls back only the theme fields in both caches", async () => {
    const { tolerant, strict } = seedThemeCaches("light");
    const probe = strictReply(reply.patch("/api/settings/theme", 200, { theme: "dark" }), {
      body: { theme: "dark" },
    });
    let rejectPatch!: (reason?: unknown) => void;
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      probe(path, init);
      return new Promise((_resolve, reject) => {
        rejectPatch = reject;
      });
    });
    const { result } = renderHook(() => useTheme(), { wrapper });
    let pending!: Promise<void>;
    await act(async () => {
      pending = result.current.setTheme("dark");
    });
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } });
    expect(queryClient.getQueryData(["settings"])).toEqual({ ...tolerant, theme: "dark" });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual({ ...strict, theme: "dark" });

    // Another writer moves a non-theme field while the theme write is out:
    // the rollback touches the theme alone and keeps that newer field.
    await act(async () => {
      queryClient.setQueryData<Record<string, unknown>>(["settings"], (current) => ({
        ...current,
        author_name: "New Author",
      }));
      queryClient.setQueryData<Record<string, unknown>>(["settings", "read"], (current) => ({
        ...current,
        author_name: "New Author",
      }));
    });
    await act(async () => {
      rejectPatch(new Error("offline"));
      await pending;
    });
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(queryClient.getQueryData(["settings"])).toEqual({
      ...tolerant,
      theme: "light",
      author_name: "New Author",
    });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual({
      ...strict,
      theme: "light",
      author_name: "New Author",
    });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
  });

  it("a refusal restores the prior appearance in both caches — never a half-applied choice", async () => {
    const { tolerant, strict } = seedThemeCaches("light");
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/settings/theme", 409, { detail: "refused" }), {
        body: { theme: "dark" },
      }),
    );
    const { result } = renderHook(() => useTheme(), { wrapper });
    await act(async () => {
      await result.current.setTheme("dark");
    });
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(queryClient.getQueryData(["settings"])).toEqual(tolerant);
    expect(queryClient.getQueryData(["settings", "read"])).toEqual(strict);
    // A refused write asks nothing: no invalidation follows a refusal.
    expect(api.GET.mock.calls.length).toBe(0);
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(409);
  });

  it("a refused write leaves an uncached strict settings read alive to complete", async () => {
    queryClient.setQueryData(["settings"], { ...SETTINGS_ROW, theme: "light" });
    let answerSettings!: (value: unknown) => void;
    const settingsRead = new Promise<unknown>((resolve) => {
      answerSettings = resolve;
    });
    api.GET.mockImplementation((path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      return settingsRead;
    });
    api.PATCH.mockImplementationOnce(
      strictReply(reply.patch("/api/settings/theme", 409, { detail: "refused" }), {
        body: { theme: "dark" },
      }),
    );
    const themeHook = renderHook(() => useTheme(), { wrapper });
    const strictHook = renderHook(() => useSettings(), { wrapper });
    await waitFor(() => expect(queryClient.getQueryState(["settings", "read"])?.fetchStatus).toBe("fetching"));

    await act(async () => {
      await themeHook.result.current.setTheme("dark");
    });
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    expect(
      (api.PATCH.mock.results[0]?.value as { response?: Response } | undefined)?.response?.status,
    ).toBe(409);

    // The strict page's first read was not cancelled with the write, so its
    // answer still lands instead of leaving the settings page loading.
    answerSettings(reply.get("/api/settings", 200, settings({ ...SETTINGS_ROW, theme: "light" })));
    await waitFor(() => expect(strictHook.result.current.isSuccess).toBe(true));
    expect(strictHook.result.current.data?.theme).toBe("light");
  });

  it("an older refused write does not undo a newer pending choice and its success confirms it", async () => {
    const { tolerant, strict } = seedThemeCaches("light");
    let serverTheme: string | null = "light";
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      return reply.get(
        "/api/settings",
        200,
        settings({
          ...SETTINGS_ROW,
          theme: serverTheme,
          author_name: "Tolerant Author",
          daily_goal_words: 111,
        }),
      );
    });
    const firstAnswer = reply.patch("/api/settings/theme", 409, { detail: "refused" });
    const secondAnswer = reply.patch("/api/settings/theme", 200, { theme: null });
    const strictFirst = strictReply(firstAnswer, { body: { theme: "dark" } });
    const strictSecond = strictReply(secondAnswer, { body: { theme: null } });
    let settleFirst!: () => void;
    let settleSecond!: () => void;
    let calls = 0;
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      calls += 1;
      const answer = calls === 1 ? strictFirst(path, init) : strictSecond(path, init);
      return new Promise((resolve) => {
        if (calls === 1) settleFirst = () => resolve(answer);
        else settleSecond = () => resolve(answer);
      });
    });
    const first = renderHook(() => useTheme(), { wrapper });
    const second = renderHook(() => useTheme(), { wrapper });
    let firstWrite!: Promise<void>;
    let secondWrite!: Promise<void>;
    await act(async () => {
      firstWrite = first.result.current.setTheme("dark");
      secondWrite = second.result.current.setTheme(null);
    });
    expect(api.PATCH).toHaveBeenCalledTimes(1);
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } });
    expect(document.documentElement.dataset.theme).toBeUndefined();
    expect(queryClient.getQueryData(["settings"])).toEqual({ ...tolerant, theme: null });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual({ ...strict, theme: null });

    // The older write is refused: the newer pending choice stands, no rollback.
    await act(async () => {
      settleFirst();
      await firstWrite;
    });
    expect(document.documentElement.dataset.theme).toBeUndefined();
    expect(queryClient.getQueryData(["settings"])).toEqual({ ...tolerant, theme: null });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual({ ...strict, theme: null });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    const firstDelivered = await (api.PATCH.mock.results[0]?.value as Promise<{ response: Response }>);
    expect(firstDelivered).toBe(firstAnswer);
    expect(firstDelivered.response.status).toBe(409);

    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(2));
    expect(api.PATCH).toHaveBeenLastCalledWith("/api/settings/theme", { body: { theme: null } });
    serverTheme = null;
    await act(async () => {
      settleSecond();
      await secondWrite;
    });
    expect(document.documentElement.dataset.theme).toBeUndefined();
    expect(queryClient.getQueryData(["settings"])).toEqual({ ...tolerant, theme: null });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual({ ...strict, theme: null });
    expect(api.PATCH.mock.results[1]?.type).toBe("return");
    const secondDelivered = await (api.PATCH.mock.results[1]?.value as Promise<{ response: Response }>);
    expect(secondDelivered).toBe(secondAnswer);
    expect(secondDelivered.response.status).toBe(200);
  });

  it("a newer refused write rolls back to the last confirmed choice, not the pre-click baseline", async () => {
    const { tolerant, strict } = seedThemeCaches("light");
    let serverTheme: string | null = "light";
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      return reply.get(
        "/api/settings",
        200,
        settings({
          ...SETTINGS_ROW,
          theme: serverTheme,
          author_name: "Tolerant Author",
          daily_goal_words: 111,
        }),
      );
    });
    const firstAnswer = reply.patch("/api/settings/theme", 200, { theme: "dark" });
    const secondAnswer = reply.patch("/api/settings/theme", 409, { detail: "refused" });
    const strictFirst = strictReply(firstAnswer, { body: { theme: "dark" } });
    const strictSecond = strictReply(secondAnswer, { body: { theme: null } });
    let settleFirst!: () => void;
    let settleSecond!: () => void;
    let calls = 0;
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      calls += 1;
      const answer = calls === 1 ? strictFirst(path, init) : strictSecond(path, init);
      return new Promise((resolve) => {
        if (calls === 1) settleFirst = () => resolve(answer);
        else settleSecond = () => resolve(answer);
      });
    });
    const first = renderHook(() => useTheme(), { wrapper });
    const second = renderHook(() => useTheme(), { wrapper });
    let firstWrite!: Promise<void>;
    let secondWrite!: Promise<void>;
    await act(async () => {
      firstWrite = first.result.current.setTheme("dark");
      secondWrite = second.result.current.setTheme(null);
    });
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } });

    // The first write commits dark while the newer system choice is pending:
    // the pending choice remains authoritative, and dark becomes the baseline.
    serverTheme = "dark";
    await act(async () => {
      settleFirst();
      await firstWrite;
    });
    expect(document.documentElement.dataset.theme).toBeUndefined();
    expect(queryClient.getQueryData(["settings"])).toEqual({ ...tolerant, theme: null });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual({ ...strict, theme: null });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    const firstDelivered = await (api.PATCH.mock.results[0]?.value as Promise<{ response: Response }>);
    expect(firstDelivered).toBe(firstAnswer);
    expect(firstDelivered.response.status).toBe(200);

    await waitFor(() => expect(api.PATCH).toHaveBeenCalledTimes(2));
    expect(api.PATCH).toHaveBeenLastCalledWith("/api/settings/theme", {
      body: { theme: null },
    });
    await act(async () => {
      settleSecond();
      await secondWrite;
    });
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(queryClient.getQueryData(["settings"])).toEqual({ ...tolerant, theme: "dark" });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual({ ...strict, theme: "dark" });
    expect(api.PATCH.mock.results[1]?.type).toBe("return");
    const secondDelivered = await (api.PATCH.mock.results[1]?.value as Promise<{ response: Response }>);
    expect(secondDelivered).toBe(secondAnswer);
    expect(secondDelivered.response.status).toBe(409);
  });

  it("a settings refetch carrying the old theme during a pending write keeps the choice and updates other fields", async () => {
    const { tolerant, strict } = seedThemeCaches("light");
    let serverTheme: string | null = "light";
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      return reply.get(
        "/api/settings",
        200,
        settings({
          ...SETTINGS_ROW,
          theme: serverTheme,
          author_name: "Fresh Author",
          daily_goal_words: 111,
        }),
      );
    });
    const keptAnswer = reply.patch("/api/settings/theme", 200, { theme: "dark" });
    const strictKept = strictReply(keptAnswer, { body: { theme: "dark" } });
    let settle!: () => void;
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      const answer = strictKept(path, init);
      return new Promise((resolve) => {
        settle = () => resolve(answer);
      });
    });
    const { result } = renderHook(() => useTheme(), { wrapper });
    let pending!: Promise<void>;
    await act(async () => {
      pending = result.current.setTheme("dark");
    });
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } });

    // A refetch started while the write is pending answers the old server
    // theme; the unrelated author field still updates, the theme stays local.
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["settings"] });
    });
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(queryClient.getQueryData(["settings"])).toEqual({
      ...tolerant,
      theme: "dark",
      author_name: "Fresh Author",
    });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual({ ...strict, theme: "dark" });

    serverTheme = "dark";
    await act(async () => {
      settle();
      await pending;
    });
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(queryClient.getQueryData(["settings"])).toEqual({
      ...tolerant,
      theme: "dark",
      author_name: "Fresh Author",
    });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual({ ...strict, theme: "dark" });
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    const delivered = await (api.PATCH.mock.results[0]?.value as Promise<{ response: Response }>);
    expect(delivered).toBe(keptAnswer);
    expect(delivered.response.status).toBe(200);
  });

  it("a settings refetch carrying the old theme during a pending write still rolls back on refusal, keeping other fields", async () => {
    const { tolerant, strict } = seedThemeCaches("light");
    api.GET.mockImplementation(async (path: string) => {
      if (path !== "/api/settings") throw new Error(`unexpected request: ${path}`);
      return reply.get(
        "/api/settings",
        200,
        settings({
          ...SETTINGS_ROW,
          theme: "light",
          author_name: "Fresh Author",
          daily_goal_words: 111,
        }),
      );
    });
    const refusedAnswer = reply.patch("/api/settings/theme", 409, { detail: "refused" });
    const strictRefused = strictReply(refusedAnswer, { body: { theme: "dark" } });
    let settle!: () => void;
    api.PATCH.mockImplementation((path: string, init?: unknown) => {
      const answer = strictRefused(path, init);
      return new Promise((resolve) => {
        settle = () => resolve(answer);
      });
    });
    const { result } = renderHook(() => useTheme(), { wrapper });
    let pending!: Promise<void>;
    await act(async () => {
      pending = result.current.setTheme("dark");
    });
    expect(api.PATCH).toHaveBeenCalledWith("/api/settings/theme", { body: { theme: "dark" } });
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["settings"] });
    });
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(queryClient.getQueryData(["settings"])).toEqual({
      ...tolerant,
      theme: "dark",
      author_name: "Fresh Author",
    });

    await act(async () => {
      settle();
      await pending;
    });
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(queryClient.getQueryData(["settings"])).toEqual({
      ...tolerant,
      theme: "light",
      author_name: "Fresh Author",
    });
    expect(queryClient.getQueryData(["settings", "read"])).toEqual(strict);
    expect(api.PATCH.mock.results[0]?.type).toBe("return");
    const delivered = await (api.PATCH.mock.results[0]?.value as Promise<{ response: Response }>);
    expect(delivered).toBe(refusedAnswer);
    expect(delivered.response.status).toBe(409);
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
