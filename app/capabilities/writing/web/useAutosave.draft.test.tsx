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

import { useCleanup } from "./recoveryPrepare";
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

describe("the export text across the protection switch", () => {
  it("survives the protection being switched off", async () => {
    store.readDraftPolicy.mockResolvedValue({ installationId: "i1", enabled: true, policyEpoch: 0 });
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    await tick(0);
    act(() => result.current.schedule("Der uns gespeicherte Satz."));
    await tick(AUTOSAVE_DELAY_MS);
    expect(result.current.currentText()).toBe("Der uns gespeicherte Satz.");
    // The reader's switch writes the policy key; the editor follows it.
    store.readDraftPolicy.mockResolvedValue({ installationId: "i1", enabled: false, policyEpoch: 1 });
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", { key: "writing-policy" }));
    });
    await tick(0);
    expect(result.current.localStatus).toBe("off");
    // The unsaved words stay exportable — never the server body in their place.
    expect(result.current.currentText()).toBe("Der uns gespeicherte Satz.");
  });

  it("and the recaptured text survives switching back on", async () => {
    store.readDraftPolicy.mockResolvedValue({ installationId: "i1", enabled: true, policyEpoch: 0 });
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    await tick(0);
    act(() => result.current.schedule("Der uns gespeicherte Satz."));
    await tick(AUTOSAVE_DELAY_MS);
    store.readDraftPolicy.mockResolvedValue({ installationId: "i1", enabled: false, policyEpoch: 1 });
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", { key: "writing-policy" }));
    });
    await tick(0);
    store.readDraftPolicy.mockResolvedValue({ installationId: "i1", enabled: true, policyEpoch: 2 });
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", { key: "writing-policy" }));
    });
    await tick(0);
    // Re-armed: the recaptured words are still the export's truth.
    expect(result.current.currentText()).toBe("Der uns gespeicherte Satz.");
  });

  it("survives a storage failure behind the re-opened capture", async () => {
    // The protection returns but the store refuses: the session never
    // opens, the editor is degraded — and the unsaved words stay the
    // export's truth instead of the server body.
    store.readDraftPolicy.mockResolvedValue({ installationId: "i1", enabled: true, policyEpoch: 0 });
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    await tick(0);
    act(() => result.current.schedule("Der Satz überlebt den Speicherbruch."));
    expect(result.current.currentText()).toBe("Der Satz überlebt den Speicherbruch.");
    store.openDraftSession.mockRejectedValue(new Error("refused store"));
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", { key: "writing-policy" }));
    });
    await tick(0);
    expect(result.current.localStatus).toBe("degraded");
    expect(result.current.currentText()).toBe("Der Satz überlebt den Speicherbruch.");
  });
});

describe("cleanup retries resolve the capture's degraded state", () => {
  it("a failed acknowledgement degrades the face; the successful retry resolves exactly its own sequence", async () => {
    // Every acknowledgement is held until the test resolves it, in call
    // order: the capture's own attempt, then the queued retry through the
    // OWNING capture, for each landed save. A direct store retry would
    // succeed while the capture's failure set stands — the editor would
    // remain degraded forever.
    const holds: Array<(ok: boolean) => void> = [];
    store.acknowledgeDraft.mockImplementation(
      () => new Promise<boolean>((resolve) => holds.push(resolve)),
    );
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    await tick(0);
    act(() => result.current.schedule("Der erste Satz."));
    await tick(AUTOSAVE_DELAY_MS);
    // The write landed; its acknowledgement is refused — the editor is
    // degraded until the retry resolves.
    await vi.waitFor(() => expect(holds.length).toBe(1));
    await act(async () => { holds[0]!(false); });
    await vi.waitFor(() => expect(result.current.localStatus).toBe("degraded"));
    // The queued retry stands (held at index 1). A NEWER edit lands while
    // it stands, and its own acknowledgement fails too.
    act(() => result.current.schedule("Der zweite Satz."));
    await tick(AUTOSAVE_DELAY_MS);
    await vi.waitFor(() => expect(holds.length).toBe(3));
    await act(async () => { holds[2]!(false); });
    await vi.waitFor(() => expect(holds.length).toBe(4));
    // The OLD sequence's retry succeeds: it resolves exactly its own
    // failure — the newer failed sequence keeps the degraded face.
    await act(async () => { holds[1]!(true); });
    expect(result.current.localStatus).toBe("degraded");
    // The newer sequence's retry resolves the last failure: protected.
    await act(async () => { holds[3]!(true); });
    await vi.waitFor(() => expect(result.current.localStatus).toBe("protected"));
  });
});

describe("the discard's cleanup retry after the capture is gone", () => {
  it("the store hears the dropped draft when the torn-down capture declines", async () => {
    // The leave path tears the capture down after `discard`: teardown sets
    // the capture's stopped flag, and a stopped capture answers every later
    // discard with false — forever. The queued cleanup retry must fall back
    // to the store, or the dropped draft survives in storage and the reader
    // would offer text the user chose to throw away.
    let releaseFirstDiscard!: (ok: boolean) => void;
    let discardCalls = 0;
    store.discardDraft.mockImplementation(() => {
      discardCalls += 1;
      if (discardCalls === 1) {
        return new Promise<boolean>((resolve) => { releaseFirstDiscard = resolve; });
      }
      return Promise.resolve(true);
    });
    const { result, unmount } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    const probe = renderHook(() => useCleanup());
    await tick(0);
    act(() => result.current.schedule("Der weggeworfene Satz."));
    // The user drops the draft; the capture's own discard is held on the
    // wire while the page leaves and tears the capture down.
    act(() => result.current.discard());
    await act(async () => { unmount(); });
    await vi.waitFor(() => expect(store.closeDraftSession).toHaveBeenCalled());
    expect(store.discardDraft).toHaveBeenCalledTimes(1);
    // The held first discard answers false — the capture is already stopped.
    await act(async () => { releaseFirstDiscard(false); });
    // The cleanup retry still resolves: the store takes the discard.
    await vi.waitFor(() => expect(store.discardDraft).toHaveBeenCalledTimes(2));
    const retry = store.discardDraft.mock.calls[1] as unknown as [unknown] | undefined;
    expect(retry).toBeDefined();
    expect((retry![0] as { sessionId: string }).sessionId).toBe(session.sessionId);
    await vi.waitFor(() => expect(probe.result.current).toBeNull());
  });
});
