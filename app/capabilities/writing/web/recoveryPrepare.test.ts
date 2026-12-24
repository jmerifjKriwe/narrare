// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook } from "@testing-library/react";

const store = vi.hoisted(() => ({
  probeDraftStorage: vi.fn(),
  readDraftPolicy: vi.fn(),
}));

vi.mock("./draftStore", () => store);

import {
  prepareRecoveryReader,
  queueCleanup,
  useCleanup,
  useReader,
} from "./recoveryPrepare";

function stubNavigator(register: unknown) {
  vi.stubGlobal("navigator", { serviceWorker: { register } });
}

describe("prepareRecoveryReader", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("is a no-op where service workers do not exist (jsdom, insecure origins)", () => {
    vi.stubGlobal("navigator", {});
    expect(() => prepareRecoveryReader()).not.toThrow();
  });

  it("swallows a refused registration — the prepare is never an editor error", async () => {
    const register = vi.fn().mockRejectedValue(new Error("offline"));
    stubNavigator(register);
    await expect(prepareRecoveryReader()).resolves.toBe(false);
    expect(register).toHaveBeenCalledTimes(1);
    expect(register).toHaveBeenCalledWith("/recovery/recovery-worker.js", { scope: "/recovery/" });
  });

  it("requires the ready message from a frame under worker control", async () => {
    stubNavigator(vi.fn().mockResolvedValue({ active: { state: "activated" } }));
    let inserted: HTMLIFrameElement | undefined;
    const append = document.body.append.bind(document.body);
    vi.spyOn(document.body, "append").mockImplementation(((...nodes: Node[]) => {
      const node = nodes[0];
      if (node instanceof HTMLIFrameElement) inserted = node;
      return append(...nodes);
    }) as typeof document.body.append);
    const pending = prepareRecoveryReader();
    await vi.waitFor(() => expect(inserted).toBeTruthy());
    expect(inserted?.getAttribute("src")).toBe("/recovery/");
    expect(inserted?.hasAttribute("hidden")).toBe(true);
    // The frame under worker control answers with its readiness message
    // (delivered here as the DOM event an answer would arrive as).
    window.dispatchEvent(new MessageEvent("message", {
      origin: window.location.origin,
      source: inserted!.contentWindow,
      data: "reader-ready",
    }));
    await expect(pending).resolves.toBe(true);
  });

  it("waits for a not-yet-activated worker to reach activated", async () => {
    vi.useFakeTimers();
    const listeners = new Map<string, () => void>();
    const worker = {
      state: "installing",
      addEventListener: (type: string, handler: () => void) => {
        listeners.set(type, handler);
      },
    };
    stubNavigator(vi.fn().mockResolvedValue({ installing: worker }));
    const pending = prepareRecoveryReader();
    await vi.advanceTimersByTimeAsync(0);
    expect(listeners.get("statechange")).toBeTruthy();
    worker.state = "activated";
    listeners.get("statechange")!();
    await vi.advanceTimersByTimeAsync(0);
    // The activation wait is over — the frame handshake decides the answer.
    await vi.waitFor(async () => {
      await vi.advanceTimersByTimeAsync(8001);
      await expect(pending).resolves.toBe(false);
    });
  });

  it("reports failure when the frame never answers", async () => {
    vi.useFakeTimers();
    stubNavigator(vi.fn().mockResolvedValue({ active: { state: "activated" } }));
    const pending = prepareRecoveryReader();
    await vi.advanceTimersByTimeAsync(8001);
    await expect(pending).resolves.toBe(false);
  });
});

describe("queueCleanup", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("retries a failed cleanup operation until it succeeds", async () => {
    let calls = 0;
    const operation = vi.fn(async () => {
      calls += 1;
      return calls < 2 ? false : true;
    });
    queueCleanup(operation);
    await vi.waitFor(() => expect(calls).toBe(1));
    const { result } = renderHook(() => useCleanup());
    await vi.waitFor(() => expect(result.current).toBeTruthy());
    await act(async () => {
      result.current!();
      await vi.waitFor(() => expect(calls).toBe(2));
    });
    expect(result.current).toBeNull();
  });
});


describe("useReader — the policy key re-opens the reader", () => {
  it("a storage event on the policy key prepares again; a stranger's key does not", async () => {
    stubNavigator(vi.fn().mockResolvedValue({ active: { state: "activated" } }));
    store.probeDraftStorage.mockResolvedValue(true);
    let inserted: HTMLIFrameElement | undefined;
    const append = document.body.append.bind(document.body);
    vi.spyOn(document.body, "append").mockImplementation(((...nodes: Node[]) => {
      const node = nodes[0];
      if (node instanceof HTMLIFrameElement) inserted = node;
      return append(...nodes);
    }) as typeof document.body.append);
    const register = navigator.serviceWorker.register as ReturnType<typeof vi.fn>;
    const { result } = renderHook(() => useReader(true));
    await vi.waitFor(() => expect(inserted).toBeTruthy());
    window.dispatchEvent(new MessageEvent("message", {
      origin: window.location.origin,
      source: inserted!.contentWindow,
      data: "reader-ready",
    }));
    await vi.waitFor(() => expect(result.current).toBe(true));
    const callsAfterFirstPrepare = register.mock.calls.length;
    // The reader's switch wrote the policy key: the editor follows it.
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", { key: "writing-policy" }));
    });
    await vi.waitFor(() => expect(register.mock.calls.length).toBeGreaterThan(callsAfterFirstPrepare));
    // A stranger's key is not the policy: nothing prepares again.
    const callsNow = register.mock.calls.length;
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", { key: "something-else" }));
    });
    await act(async () => {
      window.dispatchEvent(new StorageEvent("storage", {}));
    });
    expect(register.mock.calls.length).toBe(callsNow);
  });

  it("an offline editor prepares nothing and stays unanswered", async () => {
    const register = vi.fn();
    stubNavigator(register);
    const { result } = renderHook(() => useReader(false));
    await vi.waitFor(() => expect(result.current).toBeNull());
    expect(register).not.toHaveBeenCalled();
  });
});

describe("useReader", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("a switched-off policy does not fold the prepared reader into not-ready", async () => {
    // The reader's own switch turned the protection off: the readiness
    // the strip reads is the prepared truth alone — the off naming is
    // localStatus's job, and the limit line must not advise HTTPS for a
    // choice the writer made.
    stubNavigator(vi.fn().mockResolvedValue({ active: { state: "activated" } }));
    store.probeDraftStorage.mockResolvedValue(true);
    store.readDraftPolicy.mockResolvedValue({ enabled: false });
    let inserted: HTMLIFrameElement | undefined;
    const append = document.body.append.bind(document.body);
    vi.spyOn(document.body, "append").mockImplementation(((...nodes: Node[]) => {
      const node = nodes[0];
      if (node instanceof HTMLIFrameElement) inserted = node;
      return append(...nodes);
    }) as typeof document.body.append);
    const { result } = renderHook(() => useReader(true));
    await vi.waitFor(() => expect(inserted).toBeTruthy());
    window.dispatchEvent(new MessageEvent("message", {
      origin: window.location.origin,
      source: inserted!.contentWindow,
      data: "reader-ready",
    }));
    await vi.waitFor(() => expect(result.current).toBe(true));
    // The policy is deliberately not consulted for readiness.
    expect(store.readDraftPolicy).not.toHaveBeenCalled();
  });
});
