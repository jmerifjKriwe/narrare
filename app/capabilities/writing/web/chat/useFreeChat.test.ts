// @vitest-environment jsdom
/**
 * The first-send creation race (fix round I2): the guard arms
 * synchronously before the create await, so a second send during that
 * await cannot create a second session, and a fresh conversation
 * started during the await supersedes the late resolution instead of
 * being hijacked into streaming. The query seam is mocked at its module
 * boundary — the wire's truth is the E2E leg's.
 */
import { act, cleanup, configure, renderHook } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ open: vi.fn(), close: vi.fn(), fetchFn: vi.fn() }));

vi.mock("@shell/lib/query", () => ({
  queryClient: { invalidateQueries: vi.fn() },
  useAssistantSessionsQuery: () => ({
    data: [],
    isSuccess: true,
    isPending: false,
    isError: false,
    refetch: vi.fn(),
  }),
  useAssistantSessionQuery: () => ({ data: undefined, isPending: false, isError: false, refetch: vi.fn() }),
  useOpenAssistantSession: () => ({ mutateAsync: mocks.open }),
  useCloseAssistantSession: () => ({ mutateAsync: mocks.close }),
}));

import { useFreeChat } from "./useFreeChat";

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

beforeEach(() => {
  sessionStorage.clear();
  mocks.close.mockResolvedValue({});
  mocks.fetchFn.mockResolvedValue({
    ok: true,
    body: new ReadableStream({ start(controller) { controller.close(); } }),
  });
  vi.stubGlobal("fetch", mocks.fetchFn);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

describe("the creation guard (I2)", () => {
  it("a second send during the create await does not create again", async () => {
    const create = deferred<{ id: string }>();
    mocks.open.mockReturnValue(create.promise);
    const { result } = renderHook(() => useFreeChat("novel-1"));
    act(() => result.current.setComposer("Frage?"));
    act(() => {
      result.current.send();
      result.current.send();
    });
    expect(mocks.open).toHaveBeenCalledTimes(1);
    expect(result.current.creating).toBe(true);
    await act(async () => {
      create.resolve({ id: "s1" });
    });
    expect(mocks.fetchFn).toHaveBeenCalledTimes(1);
    expect(String(mocks.fetchFn.mock.calls[0][0])).toContain("/s1/");
    expect(result.current.creating).toBe(false);
    expect(result.current.sessionId).toBe("s1");
  });

  it("a fresh conversation during the create await supersedes the late resolution", async () => {
    const create = deferred<{ id: string }>();
    mocks.open.mockReturnValue(create.promise);
    const { result } = renderHook(() => useFreeChat("novel-1"));
    act(() => result.current.setComposer("Frage?"));
    act(() => result.current.send());
    expect(mocks.open).toHaveBeenCalledTimes(1);
    act(() => result.current.newConversation());
    await act(async () => {
      create.resolve({ id: "s1" });
    });
    expect(mocks.fetchFn).not.toHaveBeenCalled();
    expect(result.current.sessionId).toBeNull();
    expect(result.current.creating).toBe(false);
  });
});
