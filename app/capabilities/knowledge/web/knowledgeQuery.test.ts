// @vitest-environment jsdom

/**
 * Knowledge's query hooks (#1261 split): the sources door of the shared
 * passages family and the document mutations' invalidation family, tested
 * beside knowledgeQuery. Cross-capability cache contracts assert through
 * public keys (seeded entries), never by importing a sibling capability's
 * hooks.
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
import type { components } from "@shell/lib/api/schema";
import { isModelChange, type Entity } from "@shell/lib/api/client";
import { ApiError } from "@shell/lib/api/errors";
import { queryClient, useDocumentsQuery, useEntitiesQuery } from "@shell/lib/query";
import {
  fetchExtractionPlan,
  useConsistencyPlanQuery,
  useCreateOverlay,
  useDeleteDocument,
  useDeleteEntity,
  useEnqueueCheck,
  useEnqueueExtraction,
  useExtractionPlanQuery,
  useMergeEntities,
  usePromoteEntity,
  useSourceSearch,
  useUpdateEntity,
  useOperationAvailability,
  useUpdateVoiceProfile,
  useUploadDocument,
} from "./knowledgeQuery";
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

describe("the shared [\"knowledge\", \"passages\"] family — the sources door", () => {
  /** The 409 the corpus answers when its embeddings are another model's. */
  function mismatch() {
    return reply.post("/api/knowledge/search", 409, {
      detail: { code: "embedding-mismatch", stored: 1536, found: 768 },
    });
  }

  it("the sources door throws the enriched refusal under the family key", async () => {
    api.POST.mockImplementation(
      strictReply(mismatch(), {
        body: { query: "Echo", limit: 5 },
      }),
    );
    const sources = renderHook(() => useSourceSearch("Echo"), { wrapper });

    await waitFor(() => expect(sources.result.current.isError).toBe(true));
    // The same enriched shape the dock's door meets (writingQuery.test.ts):
    // whichever door asked, the face names the mismatch, never an outage.
    expect(sources.result.current.error).toBeInstanceOf(ApiError);
    expect((sources.result.current.error as ApiError).code).toBe("embedding-mismatch");
    expect(isModelChange(sources.result.current.error)).toBe(true);
    expect((sources.result.current.error as { status?: number }).status).toBe(409);
    expect(queryClient.getQueryState(["knowledge", "passages", "Echo"])?.status).toBe("error");
    expect(api.POST.mock.results[0]?.type).toBe("return");
    expect(
      (api.POST.mock.results[0]!.value as { response: Response }).response.status,
    ).toBe(409);
  });
});

describe("the document mutations' invalidation family — the archive and the corpus move together", () => {
  it("a settled delete refetches a standing passage query — a deleted document must not survive a same-string resubmit", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/knowledge/search", 200, []), {
        body: { query: "Echo", limit: 5 },
      }),
    );
    api.GET.mockResolvedValue(reply.get("/api/knowledge/documents", 200, []));
    api.DELETE.mockImplementation(
      strictReply(reply.delete("/api/knowledge/documents/{document_id}", 204, undefined), {
        params: { path: { document_id: "d1" } },
      }),
    );
    const passages = renderHook(() => useSourceSearch("Echo"), { wrapper });
    await waitFor(() => expect(passages.result.current.isSuccess).toBe(true));
    const asks = () => api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/search").length;
    expect(asks()).toBe(1);
    // A dock's scene-passages list stands in the same cache: the chunk
    // cascade empties it server-side, so the settle must invalidate it
    // too. Seeded under its public key — the writing hook stays writing's
    // own test surface; the key is the contract both sides share.
    queryClient.setQueryData(["writing", "scene-passages", "s1"], []);
    // Likewise the shared embedding state the sources banner reads: the
    // delete changes the stale count the settle must not leave cached.
    queryClient.setQueryData(["knowledge-embedding-state"], {
      total_documents: 1,
      stale_documents: 1,
      stale: true,
    });

    const del = renderHook(() => useDeleteDocument(), { wrapper });
    await del.result.current.mutateAsync("d1");
    // The settle invalidates the passages family: the standing same-string
    // query asks the corpus again, so a just-deleted document's chunks are
    // not replayed from the cache.
    await waitFor(() => expect(asks()).toBeGreaterThan(1));
    expect(queryClient.getQueryState(["writing", "scene-passages", "s1"])?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["knowledge-embedding-state"])?.isInvalidated).toBe(true);
  });

  it("a settled upload invalidates the passages family beside the documents list", async () => {
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/documents") {
        const body = (init as { body?: unknown } | undefined)?.body;
        expect(body).toBeInstanceOf(FormData);
        expect(((body as FormData).get("file") as File).name).toBe("Neue Quelle.txt");
        return Promise.resolve(
          strictReply(
            reply.post("/api/knowledge/documents", 201, {
              id: "d1",
              title: "Neue Quelle.txt",
              created_at: "2026-11-19T10:00:00Z",
              byte_size: 1,
              chunk_count: 0,
              stale: false,
            }),
            {},
          )(path, init),
        );
      }
      return Promise.resolve(
        strictReply(reply.post("/api/knowledge/search", 200, []), {
          body: { query: "Echo", limit: 5 },
        })(path, init),
      );
    });
    api.GET.mockResolvedValue(reply.get("/api/knowledge/documents", 200, []));
    const passages = renderHook(() => useSourceSearch("Echo"), { wrapper });
    const documents = renderHook(() => useDocumentsQuery(), { wrapper });
    await waitFor(() => expect(passages.result.current.isSuccess).toBe(true));
    // Unmounted, the entries hold the invalidated state instead of
    // refetching it away — the prefix-reach pin's shape.
    passages.unmount();
    documents.unmount();
    // The upload changes the total document count the settings/archive
    // embedding state carries; seeded under the public key it shares.
    queryClient.setQueryData(["knowledge-embedding-state"], {
      total_documents: 0,
      stale_documents: 0,
      stale: false,
    });

    const upload = renderHook(() => useUploadDocument(), { wrapper });
    await upload.result.current.mutateAsync(new File(["x"], "Neue Quelle.txt", { type: "text/plain" }));
    expect(queryClient.getQueryState(["knowledge", "passages", "Echo"])?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["knowledge", "documents"])?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["knowledge-embedding-state"])?.isInvalidated).toBe(true);
  });
});

describe("series-tier writes invalidate the whole entities family (fix round 1, IMPORTANT 1)", () => {
  const VOL1 = "11111111-1111-1111-1111-111111111111";
  const VOL2 = "22222222-2222-2222-2222-222222222222";
  const SERIES = "33333333-3333-3333-3333-333333333333";

  function row(overrides: Partial<Entity> = {}): Entity {
    return {
      id: "e1",
      novel_id: VOL1,
      series_id: null,
      overrides_entity_id: null,
      name: "Mira",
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

  function warmVol2(rows: Entity[]): void {
    api.GET.mockImplementation(async (path: string) => {
      if (path === "/api/knowledge/novels/{novel_id}/entities") {
        return reply.get("/api/knowledge/novels/{novel_id}/entities", 200, rows);
      }
      throw new Error(`unexpected GET: ${path}`);
    });
  }

  it("promote in Vol1 stales a warm Vol2 entities cache and the series family", async () => {
    warmVol2([row({ id: "e9", name: "Gamma" })]);
    queryClient.setQueryData(["series", SERIES], { id: SERIES });
    const vol2 = renderHook(() => useEntitiesQuery(VOL2), { wrapper });
    await waitFor(() => expect(vol2.result.current.isSuccess).toBe(true));
    vol2.unmount();

    api.POST.mockImplementation(
      strictReply(
        reply.post(
          "/api/knowledge/entities/{entity_id}/promote",
          200,
          row({ novel_id: null, series_id: SERIES, scope: "series" }),
        ),
        { params: { path: { entity_id: "e1" } } },
      ),
    );
    const promote = renderHook(() => usePromoteEntity(VOL1), { wrapper });
    await promote.result.current.mutateAsync("e1");

    const vol2Entries = queryClient.getQueryCache().findAll({ queryKey: ["knowledge", "entities", VOL2] });
    expect(vol2Entries).toHaveLength(1);
    expect(vol2Entries[0]!.state.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["series", SERIES])?.isInvalidated).toBe(true);
  });

  it("deleting a cached canon row stales the family; a volume row stays per-novel", async () => {
    const canon = row({ id: "c1", novel_id: null, series_id: SERIES, scope: "series" });
    warmVol2([canon]);
    const vol2 = renderHook(() => useEntitiesQuery(VOL2), { wrapper });
    await waitFor(() => expect(vol2.result.current.isSuccess).toBe(true));
    vol2.unmount();
    queryClient.setQueryData(["series", SERIES], { id: SERIES });

    const deletedIds = ["c1", "e9"];
    api.DELETE.mockImplementation((path: string, init?: unknown) => {
      const expectedId = deletedIds.shift();
      return strictReply(reply.delete("/api/knowledge/entities/{entity_id}", 204, undefined), {
        params: { path: { entity_id: expectedId } },
      })(path, init);
    });
    const remove = renderHook(() => useDeleteEntity(VOL1), { wrapper });
    await remove.result.current.mutateAsync("c1");
    const afterCanonDelete = queryClient.getQueryCache().findAll({ queryKey: ["knowledge", "entities", VOL2] });
    expect(afterCanonDelete).toHaveLength(1);
    expect(afterCanonDelete[0]!.state.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["series", SERIES])?.isInvalidated).toBe(true);

    // A plain volume-row delete touches only its own novel's list: the
    // warm series family stands beside it, untouched by the delete.
    queryClient.clear();
    queryClient.setQueryData(["series", SERIES], { id: SERIES });
    warmVol2([row({ id: "e9", name: "Gamma" })]);
    const vol2Again = renderHook(() => useEntitiesQuery(VOL2), { wrapper });
    await waitFor(() => expect(vol2Again.result.current.isSuccess).toBe(true));
    vol2Again.unmount();
    expect(queryClient.getQueryState(["series", SERIES])?.isInvalidated).toBe(false);
    const removeVolume = renderHook(() => useDeleteEntity(VOL2), { wrapper });
    await removeVolume.result.current.mutateAsync("e9");
    const afterVolumeDelete = queryClient.getQueryCache().findAll({ queryKey: ["knowledge", "entities", VOL2] });
    expect(afterVolumeDelete).toHaveLength(1);
    expect(afterVolumeDelete[0]!.state.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["series", SERIES])?.isInvalidated).toBe(false);
  });

  it("an overlay create stales the novel relations key (HeyDeer H6)", async () => {
    // The dossier graph cache stands warm under the novel-relations key
    // with an edge into the canon row the overlay now hides.
    queryClient.setQueryData(["knowledge", "relations", "novel", VOL1], [{ id: "r1" }]);
    api.POST.mockImplementation(
      strictReply(
        reply.post(
          "/api/knowledge/novels/{novel_id}/entities/{canon_entity_id}/override",
          201,
          row({ id: "o1", novel_id: VOL1, overrides_entity_id: "c1" }),
        ),
        {
          params: { path: { novel_id: VOL1, canon_entity_id: "c1" } },
          body: {},
        },
      ),
    );
    const overlay = renderHook(() => useCreateOverlay(VOL1), { wrapper });
    await overlay.result.current.mutateAsync("c1");
    expect(api.POST).toHaveBeenCalledWith(
      "/api/knowledge/novels/{novel_id}/entities/{canon_entity_id}/override",
      { params: { path: { novel_id: VOL1, canon_entity_id: "c1" } }, body: {} },
    );
    expect(
      queryClient.getQueryState(["knowledge", "relations", "novel", VOL1])?.isInvalidated,
    ).toBe(true);
  });
});

const ENTITY_ROW: Entity = {
  id: "e-tgt",
  novel_id: "n1",
  scope: "volume",
  name: "Mira",
  type: "character",
  aliases: [],
  tags: [],
  content: "",
  created_at: "2026-11-18T10:00:00Z",
  updated_at: "2026-11-18T10:00:00Z",
};

const VOICE_ROW = {
  id: "v1",
  user_id: "u1",
  subject_kind: "character",
  entity_id: "e1",
  novel_id: "n1",
  diction: null,
  syntax_habits: null,
  rhythm_cadence: null,
  speech_habits: null,
  address_forms: null,
  catchphrases: [],
  taboo_words: [],
  example_lines: [],
  want: "Heim",
  need: null,
  lie: null,
  narrative_person: null,
  tense: null,
  pov_habits: null,
  narrator_distance: null,
  origin: "user",
  prompt_key: null,
  prompt_version: null,
  shape_version: "voice-profile/1",
  evidence_span_ids: [],
  analysis_run_id: null,
  created_at: "2026-11-18T10:00:00Z",
  updated_at: "2026-11-18T10:00:00Z",
};

describe("the voice-profile cache family — merges, retypes and saves re-ask the affected reads", () => {
  it("a settled merge invalidates both ends' voice-profile reads (the fold moves the row)", async () => {
    api.POST.mockImplementation(
      strictReply(reply.post("/api/knowledge/entities/{entity_id}/merge", 200, ENTITY_ROW), {
        params: { path: { entity_id: "e-src" } },
        body: { target_id: "e-tgt" },
      }),
    );
    queryClient.setQueryData(["knowledge", "voice-profile", "e-src"], VOICE_ROW);
    queryClient.setQueryData(["knowledge", "voice-profile", "e-tgt"], VOICE_ROW);

    const merge = renderHook(() => useMergeEntities("n1"), { wrapper });
    await merge.result.current.mutateAsync({ sourceId: "e-src", targetId: "e-tgt" });

    expect(queryClient.getQueryState(["knowledge", "voice-profile", "e-src"])?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["knowledge", "voice-profile", "e-tgt"])?.isInvalidated).toBe(true);
  });

  it("a settled entity update invalidates the voice-profile read (a retype may have deleted it)", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/knowledge/entities/{entity_id}", 200, ENTITY_ROW), {
        params: { path: { entity_id: "e1" } },
        body: { type: "location" },
      }),
    );
    queryClient.setQueryData(["knowledge", "voice-profile", "e1"], VOICE_ROW);

    const update = renderHook(() => useUpdateEntity("n1"), { wrapper });
    await update.result.current.mutateAsync({
      entityId: "e1",
      changes: { type: "location" },
    });

    expect(queryClient.getQueryState(["knowledge", "voice-profile", "e1"])?.isInvalidated).toBe(true);
  });

  it("a settled voice-profile save invalidates its read and the novel shelf (touch_novel moved)", async () => {
    api.PATCH.mockImplementation(
      strictReply(reply.patch("/api/knowledge/entities/{entity_id}/voice-profile", 200, VOICE_ROW), {
        params: { path: { entity_id: "e1" } },
        body: { want: "Heim" },
      }),
    );
    queryClient.setQueryData(["knowledge", "voice-profile", "e1"], VOICE_ROW);
    queryClient.setQueryData(["novels", { include_archived: false }], []);

    const save = renderHook(() => useUpdateVoiceProfile(), { wrapper });
    await save.result.current.mutateAsync({
      entityId: "e1",
      changes: { want: "Heim" },
    });

    expect(queryClient.getQueryState(["knowledge", "voice-profile", "e1"])?.isInvalidated).toBe(true);
    expect(
      queryClient.getQueryState(["novels", { include_archived: false }])?.isInvalidated,
    ).toBe(true);
  });
});

type AnalysisPlan = components["schemas"]["AnalysisPlanRead"];

const PLAN: AnalysisPlan = {
  analysis: "knowledge.check-consistency",
  planned_calls: 1,
  max_calls: 4,
  answer_retries: 1,
  job_attempts: 2,
  estimated_cost_usd: 0,
  segments: [
    {
      chapter_id: "c1",
      position: 0,
      title: "Ankunft",
      start: 0,
      end: 12,
      chars: 12,
      call: 0,
    },
  ],
  plan_digest: "a".repeat(64),
};

describe("the analysis preview hooks and confirmed enqueue bodies", () => {
  it("reads the consistency plan under its public key", async () => {
    api.GET.mockResolvedValue(
      reply.get("/api/knowledge/consistency/{novel_id}/plan", 200, PLAN),
    );
    const preview = renderHook(() => useConsistencyPlanQuery("n1"), { wrapper });
    await waitFor(() => expect(preview.result.current.isSuccess).toBe(true));
    expect(api.GET).toHaveBeenCalledWith("/api/knowledge/consistency/{novel_id}/plan", {
      params: { path: { novel_id: "n1" } },
    });
    expect(queryClient.getQueryData(["knowledge", "plan", "consistency", "n1"])).toEqual(PLAN);
  });

  it("disables the extraction preview when the chapter target is absent", async () => {
    const absent = renderHook(() => useExtractionPlanQuery("n1", null), { wrapper });
    await waitFor(() => expect(absent.result.current.fetchStatus).toBe("idle"));
    expect(api.GET).not.toHaveBeenCalled();
  });

  it("reads the extraction plan for the chosen chapter", async () => {
    const extractionPlan: AnalysisPlan = {
      ...PLAN,
      analysis: "knowledge.extract-entities",
      segments: [{ ...PLAN.segments[0]!, chapter_id: "c2", position: 1, title: "Nevada Echoes" }],
    };
    api.GET.mockResolvedValue(
      reply.get("/api/knowledge/extraction/{novel_id}/plan", 200, extractionPlan),
    );
    const preview = renderHook(() => useExtractionPlanQuery("n1", "c2"), { wrapper });
    await waitFor(() => expect(preview.result.current.isSuccess).toBe(true));
    expect(api.GET).toHaveBeenCalledWith("/api/knowledge/extraction/{novel_id}/plan", {
      params: { path: { novel_id: "n1" }, query: { chapter_id: "c2" } },
    });
    expect(queryClient.getQueryData(["knowledge", "plan", "extraction", "n1", "c2"])).toEqual(
      extractionPlan,
    );
  });

  it("fetchExtractionPlan asks a specific chapter explicitly and forces a fresh read", async () => {
    const extractionPlan: AnalysisPlan = {
      ...PLAN,
      analysis: "knowledge.extract-entities",
      segments: [{ ...PLAN.segments[0]!, chapter_id: "c2", position: 1, title: "Nevada Echoes" }],
    };
    api.GET.mockResolvedValue(
      reply.get("/api/knowledge/extraction/{novel_id}/plan", 200, extractionPlan),
    );
    await expect(fetchExtractionPlan("n1", "c2")).resolves.toEqual(extractionPlan);
    await expect(fetchExtractionPlan("n1", "c2")).resolves.toEqual(extractionPlan);
    expect(api.GET).toHaveBeenCalledTimes(2);
    expect(api.GET).toHaveBeenNthCalledWith(1, "/api/knowledge/extraction/{novel_id}/plan", {
      params: { path: { novel_id: "n1" }, query: { chapter_id: "c2" } },
    });
  });

  it("sends the confirmation digest in both enqueue bodies", async () => {
    api.POST.mockImplementation((path: string, init?: unknown) => {
      if (path === "/api/knowledge/consistency/{novel_id}") {
        return Promise.resolve(
          strictReply(reply.post("/api/knowledge/consistency/{novel_id}", 202, { job_id: "j1" }), {
            params: { path: { novel_id: "n1" } },
            body: { plan_digest: "check-digest" },
          })(path, init),
        );
      }
      return Promise.resolve(
        strictReply(reply.post("/api/knowledge/extraction/{novel_id}", 202, { job_id: "j1" }), {
          params: { path: { novel_id: "n1" } },
          body: { chapter_id: "c2", plan_digest: "extract-digest" },
        })(path, init),
      );
    });
    const check = renderHook(() => useEnqueueCheck("n1"), { wrapper });
    await check.result.current.mutateAsync({ plan_digest: "check-digest" });
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/consistency/{novel_id}", {
      params: { path: { novel_id: "n1" } },
      body: { plan_digest: "check-digest" },
    });
    const extraction = renderHook(() => useEnqueueExtraction("n1"), { wrapper });
    await extraction.result.current.mutateAsync({
      chapterId: "c2",
      plan_digest: "extract-digest",
    });
    expect(api.POST).toHaveBeenCalledWith("/api/knowledge/extraction/{novel_id}", {
      params: { path: { novel_id: "n1" } },
      body: { chapter_id: "c2", plan_digest: "extract-digest" },
    });
  });
});

describe("the operation availability hook", () => {
  const NOVEL_A = "11111111-1111-1111-1111-111111111111";
  const NOVEL_B = "22222222-2222-2222-2222-222222222222";

  it("asks availability for the described operation and the open novel", async () => {
    const answer = {
      operation_id: "knowledge.check-consistency",
      state: "ready",
      reason: null,
    } as const;
    api.GET.mockResolvedValue(
      reply.get("/api/operations/{operation_id}/availability", 200, answer),
    );
    const hook = renderHook(
      () => useOperationAvailability("knowledge.check-consistency", NOVEL_A),
      { wrapper },
    );
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(api.GET).toHaveBeenCalledWith(
      "/api/operations/{operation_id}/availability",
      {
        params: {
          path: { operation_id: "knowledge.check-consistency" },
          query: { novel_id: NOVEL_A },
        },
      },
    );
    expect(hook.result.current.data).toEqual(answer);
  });

  it("keeps no data of the previous novel", async () => {
    let releaseB = (_value: unknown) => {};
    api.GET.mockImplementation((path: string, init: { params: { query: { novel_id: string } } }) => {
      if (path !== "/api/operations/{operation_id}/availability") {
        throw new Error(`unexpected GET: ${path}`);
      }
      const novelId = init.params.query.novel_id;
      if (novelId === NOVEL_A) {
        return Promise.resolve(
          reply.get("/api/operations/{operation_id}/availability", 200, {
            operation_id: "knowledge.check-consistency",
            state: "ready",
            reason: null,
          } as const),
        );
      }
      return new Promise((resolve) => {
        releaseB = resolve;
      });
    });
    const hook = renderHook(
      ({ novelId }: { novelId: string }) =>
        useOperationAvailability("knowledge.check-consistency", novelId),
      { wrapper, initialProps: { novelId: NOVEL_A } },
    );
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(hook.result.current.data?.state).toBe("ready");

    hook.rerender({ novelId: NOVEL_B });
    expect(hook.result.current.data).toBeUndefined();
    expect(hook.result.current.isPending).toBe(true);
    releaseB(
      reply.get("/api/operations/{operation_id}/availability", 200, {
        operation_id: "knowledge.check-consistency",
        state: "unavailable",
        reason: "ai-disabled",
      } as const),
    );
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(hook.result.current.data).toMatchObject({
      state: "unavailable",
      reason: "ai-disabled",
    });
  });
});
