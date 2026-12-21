// @vitest-environment jsdom
/**
 * The autosave's draft side, on a mocked store: the capture wiring, the
 * acknowledgements and the store's state across a scene switch. The main
 * useAutosave suite runs the capture-less paths; this file owns the ones
 * that need a live writer.
 */
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const session = {
  installationId: "i1",
  policyEpoch: 0,
  bookEpoch: 0,
  bookId: "n1",
  sceneId: "s1",
  sessionId: "w1",
};

const store = vi.hoisted(() => ({
  openDraftSession: vi.fn(),
  closeDraftSession: vi.fn(async () => undefined),
  discardDraft: vi.fn(async () => true),
  acknowledgeDraft: vi.fn(async (_snapshot?: unknown) => true),
  readDraftPolicy: vi.fn(async () => ({ installationId: "i1", enabled: true, policyEpoch: 0 })),
}));

vi.mock("./draftStore", () => store);

vi.mock("@shell/lib/api/client", () => ({
  client: { GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), PUT: vi.fn(), DELETE: vi.fn() },
}));

import { queryClient } from "@shell/lib/query";
import { setSaveStatus } from "@shell/lib/saveStatus";
import { apiMock, reply } from "@shell/lib/test/api";

import { AUTOSAVE_DELAY_MS, useAutosave } from "./useAutosave";

const api = apiMock();
const CHAPTER = "c1";
const NOVEL = "n1";

function sceneRow(bodyVersion = "v-next") {
  return {
    id: "s1",
    chapter_id: CHAPTER,
    title: "Szene",
    body: "Prosa",
    setting: null,
    story_time: null,
    position: 1,
    word_count: 1,
    body_version: bodyVersion,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-10T10:00:00Z",
  };
}

function ok(bodyVersion = "v-next") {
  return reply.put("/api/writing/scenes/{scene_id}", 200, sceneRow(bodyVersion));
}

function deferred() {
  let resolve!: (value: ReturnType<typeof ok>) => void;
  const promise = new Promise<ReturnType<typeof ok>>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

async function tick(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  setSaveStatus("idle");
  store.openDraftSession.mockResolvedValue(session);
  store.acknowledgeDraft.mockResolvedValue(true);
  store.discardDraft.mockResolvedValue(true);
  store.closeDraftSession.mockResolvedValue(undefined);
  api.PUT.mockResolvedValue(ok());
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
  queryClient.clear();
  setSaveStatus("idle");
});

describe("the autosave's draft side across a scene switch", () => {
  it("a save landing after the switch reaches the closed writer's acknowledgement", async () => {
    const gate = deferred();
    api.PUT.mockReturnValueOnce(gate.promise);
    const { result, rerender } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    // The session opened; a body is pending and its PUT sits in flight.
    await tick(0);
    act(() => result.current.schedule("Der Nachsatz."));
    await tick(AUTOSAVE_DELAY_MS);
    expect(api.PUT).toHaveBeenCalledTimes(1);
    // The writer switches scenes: the hook retires the document — its
    // writer closes — while the PUT is still on the wire.
    await act(async () => {
      rerender({ sceneId: "s2" });
    });
    expect(store.closeDraftSession).toHaveBeenCalled();
    gate.resolve(ok());
    await tick(0);
    // The retired answer is stale for THIS hook — but the store must
    // still hear about the landed generation through the closed writer.
    expect(store.acknowledgeDraft).toHaveBeenCalled();
    const call = store.acknowledgeDraft.mock.calls[0];
    expect(call).toBeDefined();
    const acknowledged = call![0] as { sessionId: string; sequence: number };
    expect(acknowledged.sessionId).toBe(session.sessionId);
    expect(acknowledged.sequence).toBe(1);
  });
});
