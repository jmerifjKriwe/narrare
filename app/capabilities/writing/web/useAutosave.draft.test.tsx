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
  writeDraft: vi.fn(async (_snapshot?: unknown) => true),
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
import { apiMock, reply, strictReply } from "@shell/lib/test/api";

import type { DraftCapture } from "./draftCapture";
import { useCleanup } from "./recoveryPrepare";
import { AUTOSAVE_DELAY_MS, CleanupOwners, useAutosave } from "./useAutosave";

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

function strictPut(body: string, expectedVersion?: string, sceneId = "s1") {
  return strictReply(ok(), {
    params: { path: { scene_id: sceneId } },
    body: expectedVersion === undefined ? { body } : { body, expected_version: expectedVersion },
  });
}

function strictGate(gate: Promise<ReturnType<typeof ok>>, body: string, sceneId = "s1") {
  const check = strictPut(body, undefined, sceneId);
  return (path: string, init?: unknown) => {
    check(path, init);
    return gate;
  };
}

async function expectPutSettled(index = 0, status = 200) {
  const result = api.PUT.mock.results[index];
  expect(result?.type).toBe("return");
  const answer = await (result!.value as { response: Response } | Promise<{ response: Response }>);
  expect(answer.response.status).toBe(status);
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
  store.writeDraft.mockResolvedValue(true);
  store.acknowledgeDraft.mockResolvedValue(true);
  store.discardDraft.mockResolvedValue(true);
  store.closeDraftSession.mockResolvedValue(undefined);
  api.PUT.mockReset();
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
    api.PUT.mockImplementationOnce(strictGate(gate.promise, "Der Nachsatz."));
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
    await expectPutSettled();
  });
});

describe("the export text across the protection switch", () => {
  it("survives the protection being switched off", async () => {
    store.readDraftPolicy.mockResolvedValue({ installationId: "i1", enabled: true, policyEpoch: 0 });
    api.PUT.mockImplementation(strictPut("Der uns gespeicherte Satz."));
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    await tick(0);
    act(() => result.current.schedule("Der uns gespeicherte Satz."));
    await tick(AUTOSAVE_DELAY_MS);
    expect(result.current.currentText()).toBe("Der uns gespeicherte Satz.");
    await expectPutSettled();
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
    api.PUT.mockImplementation(strictPut("Der uns gespeicherte Satz."));
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    await tick(0);
    act(() => result.current.schedule("Der uns gespeicherte Satz."));
    await tick(AUTOSAVE_DELAY_MS);
    await expectPutSettled();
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
    api.PUT
      .mockImplementationOnce(strictPut("Der erste Satz."))
      .mockImplementationOnce(strictPut("Der zweite Satz.", "v-next"));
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
    await expectPutSettled(0);
    await expectPutSettled(1);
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

describe("the store's answers to the session open", () => {
  it("a refused session opens nothing: the editor is degraded, the words stay exportable", async () => {
    store.readDraftPolicy.mockResolvedValue({ installationId: "i1", enabled: true, policyEpoch: 0 });
    store.openDraftSession.mockResolvedValue(null);
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    await tick(0);
    expect(result.current.localStatus).toBe("degraded");
    act(() => result.current.schedule("Der Satz ohne Speicher."));
    expect(result.current.currentText()).toBe("Der Satz ohne Speicher.");
  });

  it("words typed before the store came back are recaptured by the opened session", async () => {
    store.readDraftPolicy.mockResolvedValue({ installationId: "i1", enabled: true, policyEpoch: 0 });
    let releaseSession!: (value: typeof session) => void;
    store.openDraftSession.mockReturnValueOnce(
      new Promise((resolve) => { releaseSession = resolve; }),
    );
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    await tick(0);
    // The words land while no capture exists — the hook holds them pending.
    act(() => result.current.schedule("Der Satz vor dem Speicher."));
    expect(result.current.currentText()).toBe("Der Satz vor dem Speicher.");
    await act(async () => {
      releaseSession(session);
    });
    await tick(0);
    // The recaptured text is the export's truth and the store's first write.
    expect(result.current.currentText()).toBe("Der Satz vor dem Speicher.");
    await vi.waitFor(() => expect(store.writeDraft).toHaveBeenCalled());
    const recaptured = (store.writeDraft.mock.calls[0] as unknown as [{ sequence: number; text: string }])[0];
    expect(recaptured.sequence).toBe(1);
    expect(recaptured.text).toBe("Der Satz vor dem Speicher.");
  });
});

/** The Web Locks stand-in jsdom lacks: request runs the callback at once and
 *  holds the lock until the callback's own promise settles; query lists the
 *  held names. Named as the stand-in it does. */
function stubLocks() {
  const active = new Set<string>();
  const requested: string[] = [];
  const locks = {
    request: vi.fn((name: string, callback: () => Promise<unknown>) => {
      requested.push(name);
      const result = callback();
      active.add(name);
      return Promise.resolve(result).finally(() => {
        active.delete(name);
      });
    }),
    query: vi.fn(async () => ({ held: [...active].map((name) => ({ name })) })),
  };
  Object.defineProperty(navigator, "locks", { configurable: true, value: locks });
  return {
    active,
    requested,
    restore: () => {
      delete (navigator as unknown as Record<string, unknown>).locks;
    },
  };
}

describe("the pending-edit Web Lock", () => {
  it("is held from the first edit across the debounce and the in-flight save, and released when the save lands", async () => {
    const lock = stubLocks();
    try {
      const gate = deferred();
      api.PUT.mockImplementationOnce(strictGate(gate.promise, "Der gehaltene Satz."));
      const { result } = renderHook(
        ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
        { initialProps: { sceneId: "s1" } },
      );
      await tick(0);
      expect(lock.active.size).toBe(0);
      act(() => result.current.schedule("Der gehaltene Satz."));
      await tick(0);
      expect([...lock.active]).toEqual(["narrare-writing-pending:s1"]);
      expect(lock.requested).toEqual(["narrare-writing-pending:s1"]);
      await tick(AUTOSAVE_DELAY_MS);
      expect(api.PUT).toHaveBeenCalledTimes(1);
      // The PUT is on the wire; the editor still holds the pending lock.
      expect([...lock.active]).toEqual(["narrare-writing-pending:s1"]);
      await act(async () => {
        gate.resolve(ok());
      });
      await tick(0);
      await vi.waitFor(() => expect(result.current.status).toBe("saved"));
      expect(lock.active.size).toBe(0);
      await expectPutSettled();
    } finally {
      lock.restore();
    }
  });

  it("stays held while a save failed, and releases on explicit discard or a scene switch", async () => {
    const lock = stubLocks();
    try {
      api.PUT.mockImplementationOnce(
        strictReply(reply.put("/api/writing/scenes/{scene_id}", 500, undefined), {
          params: { path: { scene_id: "s1" } },
          body: { body: "Der gescheiterte Satz." },
        }),
      );
      const { result, rerender } = renderHook(
        ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
        { initialProps: { sceneId: "s1" } },
      );
      await tick(0);
      act(() => result.current.schedule("Der gescheiterte Satz."));
      await tick(AUTOSAVE_DELAY_MS);
      await vi.waitFor(() => expect(result.current.status).toBe("failed"));
      expect(api.PUT.mock.results[0]?.type).toBe("return");
      expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(500);
      expect([...lock.active]).toEqual(["narrare-writing-pending:s1"]);
      // The explicit discard drops the words and lets the lock go.
      act(() => result.current.discard());
      await tick(0);
      expect(lock.active.size).toBe(0);
      // Again, and leaving the scene releases the old scene's pending lock.
      act(() => result.current.schedule("Noch ein Satz."));
      await tick(0);
      expect([...lock.active]).toEqual(["narrare-writing-pending:s1"]);
      await act(async () => {
        rerender({ sceneId: "s2" });
      });
      await tick(0);
      expect(lock.active.has("narrare-writing-pending:s1")).toBe(false);
    } finally {
      lock.restore();
    }
  });

  it("releases the pending lock on unmount when the failed save's body is still pending", async () => {
    const lock = stubLocks();
    try {
      api.PUT.mockImplementation(
        strictReply(reply.put("/api/writing/scenes/{scene_id}", 500, undefined), {
          params: { path: { scene_id: "s1" } },
          body: { body: "Der ungesicherte Satz." },
        }),
      );
      const { result, unmount } = renderHook(
        ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
        { initialProps: { sceneId: "s1" } },
      );
      await tick(0);
      act(() => result.current.schedule("Der ungesicherte Satz."));
      await tick(AUTOSAVE_DELAY_MS);
      await vi.waitFor(() => expect(result.current.status).toBe("failed"));
      expect(api.PUT.mock.results[0]?.type).toBe("return");
      expect((api.PUT.mock.results[0]!.value as { response: Response }).response.status).toBe(500);
      // The pending body survives its failed save, so the lock is still held.
      expect([...lock.active]).toEqual(["narrare-writing-pending:s1"]);
      // The editor goes away: the final flush fails again (pending stays),
      // and the lock is released once that flush settles — the tab's editor
      // is gone, so a reader on this origin may apply again.
      await act(async () => {
        unmount();
      });
      await tick(0);
      await vi.waitFor(() => expect(lock.active.size).toBe(0));
    } finally {
      lock.restore();
    }
  });

  it("keeps the lock held across a policy change while the save is pending", async () => {
    const lock = stubLocks();
    try {
      const gate = deferred();
      api.PUT.mockImplementationOnce(strictGate(gate.promise, "Der gehaltene Satz."));
      let policy = { installationId: "i1", enabled: true, policyEpoch: 0 };
      store.readDraftPolicy.mockImplementation(async () => policy);
      const { result } = renderHook(
        ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
        { initialProps: { sceneId: "s1" } },
      );
      await tick(0);
      act(() => result.current.schedule("Der gehaltene Satz."));
      await tick(AUTOSAVE_DELAY_MS);
      expect(api.PUT).toHaveBeenCalledTimes(1);
      // The protection switch flips while the PUT is in flight: the capture
      // effect re-runs, but the pending edit still belongs to this editor
      // and the lock stays held.
      policy = { installationId: "i1", enabled: true, policyEpoch: 1 };
      await act(async () => {
        window.dispatchEvent(new StorageEvent("storage", { key: "writing-policy" }));
      });
      await tick(0);
      expect([...lock.active]).toEqual(["narrare-writing-pending:s1"]);
      await act(async () => {
        gate.resolve(ok());
      });
      await tick(0);
      await vi.waitFor(() => expect(result.current.status).toBe("saved"));
      expect(lock.active.size).toBe(0);
      await expectPutSettled();
    } finally {
      lock.restore();
    }
  });

  it("saves and discards still work where the Locks API is absent", async () => {
    expect((navigator as unknown as { locks?: unknown }).locks).toBeUndefined();
    api.PUT.mockImplementation(strictPut("Ohne Locks."));
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    await tick(0);
    act(() => result.current.schedule("Ohne Locks."));
    await tick(AUTOSAVE_DELAY_MS);
    await vi.waitFor(() => expect(result.current.status).toBe("saved"));
    await expectPutSettled();
    act(() => result.current.schedule("Weggeworfen."));
    act(() => result.current.discard());
    await vi.waitFor(() => expect(result.current.status).toBe("idle"));
  });
});

describe("a capture recaptured by a new session after disable/re-enable", () => {
  it("a save landing acknowledges the recaptured session's snapshot too — no orphan stored draft", async () => {
    const gate = deferred();
    api.PUT.mockImplementationOnce(strictGate(gate.promise, "Der Satz."));
    const recapturedSession = { ...session, sessionId: "w2" };
    store.openDraftSession.mockResolvedValueOnce(session).mockResolvedValueOnce(recapturedSession);
    let policy = { installationId: "i1", enabled: true, policyEpoch: 0 };
    store.readDraftPolicy.mockImplementation(async () => policy);
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    await tick(0);
    act(() => result.current.schedule("Der Satz."));
    await tick(AUTOSAVE_DELAY_MS);
    expect(api.PUT).toHaveBeenCalledTimes(1);
    // The protection switches off while the PUT is on the wire...
    policy = { installationId: "i1", enabled: false, policyEpoch: 1 };
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", { key: "writing-policy" }));
    });
    await tick(0);
    expect(result.current.localStatus).toBe("off");
    // ...and back on: a new capture session recaptures the still-unsent words.
    policy = { installationId: "i1", enabled: true, policyEpoch: 2 };
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", { key: "writing-policy" }));
    });
    await tick(0);
    expect(store.openDraftSession).toHaveBeenCalledTimes(2);
    await vi.waitFor(() => expect(store.writeDraft).toHaveBeenCalled());
    const written = store.writeDraft.mock.calls.map((call) => call[0] as { sessionId: string; text: string });
    expect(written.some((snap) => snap.sessionId === "w2" && snap.text === "Der Satz.")).toBe(true);
    // The save lands: both sessions' snapshots are acknowledged, so the
    // recaptured one is never left behind as an orphan stored draft.
    await act(async () => {
      gate.resolve(ok());
    });
    await tick(0);
    await vi.waitFor(() => expect(store.acknowledgeDraft).toHaveBeenCalledTimes(2));
    const acknowledged = store.acknowledgeDraft.mock.calls.map(
      (call) => call[0] as { sessionId: string; sequence: number; text: string },
    );
    expect(acknowledged.map((snap) => snap.sessionId).sort()).toEqual(["w1", "w2"]);
    expect(acknowledged.every((snap) => snap.sequence === 1 && snap.text === "Der Satz.")).toBe(true);
    await vi.waitFor(() => expect(result.current.localStatus).toBe("protected"));
    await expectPutSettled();
  });
});

describe("a confirmed purge retires the pending cleanup", () => {
  it("the acknowledgement retry is retired by a switched-off policy instead of facing a removed writer", async () => {
    store.acknowledgeDraft.mockResolvedValue(false);
    api.PUT.mockImplementation(strictPut("Der Satz."));
    let policy = { installationId: "i1", enabled: true, policyEpoch: 0 };
    store.readDraftPolicy.mockImplementation(async () => policy);
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    const probe = renderHook(() => useCleanup());
    await tick(0);
    act(() => result.current.schedule("Der Satz."));
    await tick(AUTOSAVE_DELAY_MS);
    await expectPutSettled();
    // The capture's own acknowledgement failed and the queued retry failed
    // too (the writer still exists, the store refuses).
    await vi.waitFor(() => expect(store.acknowledgeDraft).toHaveBeenCalledTimes(2));
    await vi.waitFor(() => expect(probe.result.current).not.toBeNull());
    // An unresolved storage failure keeps the retry: a policy read that
    // fails establishes nothing.
    store.readDraftPolicy.mockRejectedValueOnce(new Error("storage"));
    await act(async () => {
      probe.result.current?.();
    });
    await tick(0);
    // The unresolved storage failure kept the retry: it tried the owner again.
    await vi.waitFor(() => expect(store.acknowledgeDraft).toHaveBeenCalledTimes(3));
    await vi.waitFor(() => expect(probe.result.current).not.toBeNull());
    // The confirmed disable purges writers and drafts: the copy cannot
    // remain, so the retry is retired rather than facing the removed writer.
    policy = { installationId: "i1", enabled: false, policyEpoch: 1 };
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", { key: "writing-policy" }));
    });
    await tick(0);
    await act(async () => {
      probe.result.current?.();
    });
    await tick(0);
    expect(store.acknowledgeDraft).toHaveBeenCalledTimes(3);
    await vi.waitFor(() => expect(probe.result.current).toBeNull());
  });

  it("the discard retry is retired the same way, while the direct-store fallback stays for a stopped capture", async () => {
    store.discardDraft.mockResolvedValue(false);
    let policy = { installationId: "i1", enabled: true, policyEpoch: 0 };
    store.readDraftPolicy.mockImplementation(async () => policy);
    const { result } = renderHook(
      ({ sceneId }) => useAutosave(sceneId, CHAPTER, NOVEL),
      { initialProps: { sceneId: "s1" } },
    );
    const probe = renderHook(() => useCleanup());
    await tick(0);
    act(() => result.current.schedule("Der weggeworfene Satz."));
    await tick(0);
    act(() => result.current.discard());
    await tick(0);
    // The capture's own discard failed, the owner's retry failed and the
    // direct-store fallback followed it — the writer still exists.
    await vi.waitFor(() => expect(store.discardDraft).toHaveBeenCalledTimes(3));
    await vi.waitFor(() => expect(probe.result.current).not.toBeNull());
    policy = { installationId: "i1", enabled: false, policyEpoch: 1 };
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", { key: "writing-policy" }));
    });
    await tick(0);
    await act(async () => {
      probe.result.current?.();
    });
    await tick(0);
    expect(store.discardDraft).toHaveBeenCalledTimes(3);
    await vi.waitFor(() => expect(probe.result.current).toBeNull());
  });
});

describe("CleanupOwners — a retired capture is retained only while its cleanup is outstanding", () => {
  const capture = () => ({}) as DraftCapture;

  it("releases a retired capture with no outstanding cleanup, keeping the current one", () => {
    const owners = new CleanupOwners();
    const first = capture();
    const second = capture();
    owners.opened("w1", first);
    expect(owners.owner("w1")).toBe(first);
    owners.opened("w2", second);
    owners.current(second);
    owners.retired("w1");
    expect(owners.owner("w1")).toBeNull();
    expect(owners.owner("w2")).toBe(second);
    expect(owners.retained).toBe(1);
  });

  it("keeps a retired capture while a cleanup is outstanding and releases it when the cleanup settles", () => {
    const owners = new CleanupOwners();
    const first = capture();
    owners.opened("w1", first);
    owners.current(null);
    owners.retain("w1");
    owners.retired("w1");
    expect(owners.owner("w1")).toBe(first);
    owners.settled("w1");
    expect(owners.owner("w1")).toBeNull();
    expect(owners.retained).toBe(0);
  });

  it("re-registers a capture whose cleanup failed after the retirement released it", () => {
    const owners = new CleanupOwners();
    const first = capture();
    owners.opened("w1", first);
    owners.current(null);
    owners.retired("w1");
    expect(owners.owner("w1")).toBeNull();
    owners.retain("w1", first);
    expect(owners.owner("w1")).toBe(first);
    owners.settled("w1");
    expect(owners.owner("w1")).toBeNull();
  });

  it("does not release the editor's own current capture when a cleanup settles", () => {
    const owners = new CleanupOwners();
    const current = capture();
    owners.opened("w1", current);
    owners.retain("w1");
    owners.settled("w1");
    expect(owners.owner("w1")).toBe(current);
  });
});
