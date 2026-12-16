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
import { isModelChange } from "@shell/lib/api/client";
import { ApiError } from "@shell/lib/api/errors";
import { queryClient, useDocumentsQuery } from "@shell/lib/query";
import {
  useDeleteDocument,
  useMergeEntities,
  useSourceSearch,
  useUpdateEntity,
  useUpdateVoiceProfile,
  useUploadDocument,
} from "./knowledgeQuery";
import { apiMock, reply } from "@shell/lib/test/api";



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
    api.POST.mockResolvedValue(mismatch());
    const sources = renderHook(() => useSourceSearch("Echo"), { wrapper });

    await waitFor(() => expect(sources.result.current.isError).toBe(true));
    // The same enriched shape the dock's door meets (writingQuery.test.ts):
    // whichever door asked, the face names the mismatch, never an outage.
    expect(sources.result.current.error).toBeInstanceOf(ApiError);
    expect((sources.result.current.error as ApiError).code).toBe("embedding-mismatch");
    expect(isModelChange(sources.result.current.error)).toBe(true);
    expect((sources.result.current.error as { status?: number }).status).toBe(409);
    expect(queryClient.getQueryState(["knowledge", "passages", "Echo"])?.status).toBe("error");
  });
});

describe("the document mutations' invalidation family — the archive and the corpus move together", () => {
  it("a settled delete refetches a standing passage query — a deleted document must not survive a same-string resubmit", async () => {
    api.POST.mockResolvedValue(reply.post("/api/knowledge/search", 200, []));
    api.GET.mockResolvedValue(reply.get("/api/knowledge/documents", 200, []));
    api.DELETE.mockResolvedValue(reply.delete("/api/knowledge/documents/{document_id}", 204, undefined));
    const passages = renderHook(() => useSourceSearch("Echo"), { wrapper });
    await waitFor(() => expect(passages.result.current.isSuccess).toBe(true));
    const asks = () => api.POST.mock.calls.filter(([path]) => path === "/api/knowledge/search").length;
    expect(asks()).toBe(1);
    // A dock's scene-passages list stands in the same cache: the chunk
    // cascade empties it server-side, so the settle must invalidate it
    // too. Seeded under its public key — the writing hook stays writing's
    // own test surface; the key is the contract both sides share.
    queryClient.setQueryData(["writing", "scene-passages", "s1"], []);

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
const ENTITY_ROW = {
  id: "e-tgt",
  novel_id: "n1",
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
    api.POST.mockResolvedValue(
      reply.post("/api/knowledge/entities/{entity_id}/merge", 200, ENTITY_ROW),
    );
    queryClient.setQueryData(["knowledge", "voice-profile", "e-src"], VOICE_ROW);
    queryClient.setQueryData(["knowledge", "voice-profile", "e-tgt"], VOICE_ROW);

    const merge = renderHook(() => useMergeEntities("n1"), { wrapper });
    await merge.result.current.mutateAsync({ sourceId: "e-src", targetId: "e-tgt" });

    expect(queryClient.getQueryState(["knowledge", "voice-profile", "e-src"])?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(["knowledge", "voice-profile", "e-tgt"])?.isInvalidated).toBe(true);
  });

  it("a settled entity update invalidates the voice-profile read (a retype may have deleted it)", async () => {
    api.PATCH.mockResolvedValue(
      reply.patch("/api/knowledge/entities/{entity_id}", 200, ENTITY_ROW),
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
    api.PATCH.mockResolvedValue(
      reply.patch("/api/knowledge/entities/{entity_id}/voice-profile", 200, VOICE_ROW),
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
