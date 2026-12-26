// @vitest-environment jsdom
/**
 * The first-send creation race (fix round I2): the guard arms
 * synchronously before the create await, so a second send during that
 * await cannot create a second session, and a fresh conversation
 * started during the await supersedes the late resolution instead of
 * being hijacked into streaming. The query seam is mocked at its module
 * boundary — the wire's truth is the E2E leg's.
 */
import { act, cleanup, configure, renderHook, waitFor } from "@testing-library/react";

// Full-suite load: see WorkspacePage.test.tsx.
configure({ asyncUtilTimeout: 5000 });
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  open: vi.fn(),
  close: vi.fn(),
  fetchFn: vi.fn(),
  invalidate: vi.fn(),
  sessionsRefetch: vi.fn(),
  sessionRefetch: vi.fn(),
  sessionsPending: false,
  sessionsIsSuccess: true,
  sessionsIsError: false,
  sessions: [] as Array<Record<string, unknown>>,
// Session reads by id: the entry tests script the pointer's row, the
  // adopted row and the listed rows through this one map.
  sessionById: {} as Record<string, Record<string, unknown>>,
}));

vi.mock("@shell/lib/query", () => ({
  queryClient: { invalidateQueries: mocks.invalidate },
  useAssistantSessionsQuery: () => ({
    data: mocks.sessionsPending || mocks.sessionsIsError ? undefined : mocks.sessions,
    isSuccess: mocks.sessionsPending ? false : mocks.sessionsIsSuccess,
    isPending: mocks.sessionsPending,
    isError: mocks.sessionsIsError,
    refetch: mocks.sessionsRefetch,
  }),
  useAssistantSessionQuery: (id: string | null) => ({
    data: id ? mocks.sessionById[id] : undefined,
    isPending: false,
    isError: false,
    refetch: mocks.sessionRefetch,
  }),
  useOpenAssistantSession: () => ({ mutateAsync: mocks.open }),
  useCloseAssistantSession: () => ({ mutateAsync: mocks.close }),
}));

import { useFreeChat } from "./useFreeChat";
import { loadChatDraft, saveChatDraft, saveChatSessionPointer } from "./chatState";

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

beforeEach(() => {
  sessionStorage.clear();
  mocks.sessionsPending = false;
  mocks.sessionsIsSuccess = true;
  mocks.sessionsIsError = false;
  mocks.sessions = [];
  mocks.sessionById = {};
  mocks.invalidate.mockResolvedValue(undefined);
  mocks.open.mockResolvedValue({ id: "created-1" });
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
    expect(String(mocks.fetchFn.mock.calls[0]![0])).toContain("/s1/");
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

// ---------------------------------------------------------------------------
// The state machine around the creation guard above: entry adoption, the
// stream's frames, stop/fail/regenerate/retry, and the session switches.
// The query seam is the same mock as the guard tests', now scripted per
// test through mocks.sessions / mocks.sessionById; the wire is a real
// ReadableStream, so readAnswer's own framing is exercised for real.

function row(id: string, closedAt: string | null = null) {
  return { id, closed_at: closedAt, name: id, novel_id: "novel-1", mode: "chat.free" };
}

function turn(role: "user" | "assistant", text: string, seq: number) {
  return {
    seq,
    role,
    text,
    created_at: "2026-12-11T10:00:00Z",
    act: null,
    proposal: null,
    suggestion: null,
    suggestion_state: null,
  };
}

function sessionData(turns: ReturnType<typeof turn>[] = [], closedAt: string | null = null) {
  return { closed_at: closedAt, turns };
}

/** Adopt `id` through the verified-open pointer, the entry path a reload takes. */
function renderAdopted(id = "s1", turns: ReturnType<typeof turn>[] = []) {
  saveChatSessionPointer("novel-1", id);
  mocks.sessionById[id] = sessionData(turns);
  return renderHook(() => useFreeChat("novel-1"));
}

interface ControlledStream {
  stream: ReadableStream<Uint8Array>;
  push: (text: string) => void;
  close: () => void;
}

function controlledStream(): ControlledStream {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const stream = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c;
    },
  });
  return {
    stream,
    push: (text) => controller.enqueue(new TextEncoder().encode(text)),
    close: () => {
      try {
        controller.close();
      } catch {
        // already closed by the reader's end
      }
    },
  };
}

const sourcesFrame = (sources: unknown[]) => `data: ${JSON.stringify({ sources })}\n\n`;
const deltaFrame = (delta: unknown) => `data: ${JSON.stringify({ delta })}\n\n`;
const doneFrame = "event: done\ndata: {}\n\n";
const errorFrame = (code: string) => `event: error\ndata: ${JSON.stringify({ code })}\n\n`;

/** A fetch answer whose body is already the whole SSE exchange. */
function sseFetch(frames: string[]) {
  const body = controlledStream();
  for (const frame of frames) body.push(frame);
  body.close();
  return { ok: true, status: 200, body: body.stream, json: async () => null };
}

function fetchInit(call = 0): { body: string; signal: AbortSignal } {
  const init = mocks.fetchFn.mock.calls[call];
  expect(init).toBeDefined();
  return init![1] as { body: string; signal: AbortSignal };
}

const SOURCE = { chunk_id: "c1", document_title: "Notizen", text: "Beleg eins" };

describe("entry adoption (spec §8.8 tile 1)", () => {
  it("adopts the listed open row and restores its stored draft into the composer", () => {
    mocks.sessions = [row("listed")];
    mocks.sessionById["listed"] = sessionData();
    saveChatDraft("listed", "Entwurf aus der SessionStorage");
    const { result } = renderHook(() => useFreeChat("novel-1"));
    expect(result.current.sessionId).toBe("listed");
    expect(result.current.composer).toBe("Entwurf aus der SessionStorage");
    expect(sessionStorage.getItem("narrare.chatSession.novel-1")).toBe("listed");
  });

  it("a verified-open pointer without a draft fills in only when no conversation is open", () => {
    saveChatSessionPointer("novel-1", "ptr");
    mocks.sessionById["ptr"] = sessionData();
    mocks.sessions = [row("ended", "2026-12-11T10:00:00Z")];
    const { result } = renderHook(() => useFreeChat("novel-1"));
    expect(result.current.sessionId).toBe("ptr");
  });

  it("a plain open pointer loses to the listed open row", () => {
    saveChatSessionPointer("novel-1", "ptr");
    mocks.sessionById["ptr"] = sessionData();
    mocks.sessions = [row("listed")];
    mocks.sessionById["listed"] = sessionData();
    const { result } = renderHook(() => useFreeChat("novel-1"));
    expect(result.current.sessionId).toBe("listed");
  });

  it("a draft-carrying pointer wins over the listed open row", () => {
    saveChatSessionPointer("novel-1", "turnless");
    mocks.sessionById["turnless"] = sessionData();
    saveChatDraft("turnless", "Die gestoppte Frage");
    mocks.sessions = [row("listed")];
    mocks.sessionById["listed"] = sessionData();
    const { result } = renderHook(() => useFreeChat("novel-1"));
    expect(result.current.sessionId).toBe("turnless");
    expect(result.current.composer).toBe("Die gestoppte Frage");
  });

  it("a closed pointer adopts nothing — the empty face", () => {
    saveChatSessionPointer("novel-1", "ended");
    mocks.sessionById["ended"] = sessionData([], "2026-12-11T10:00:00Z");
    mocks.sessions = [row("ended", "2026-12-11T10:00:00Z")];
    const { result } = renderHook(() => useFreeChat("novel-1"));
    expect(result.current.sessionId).toBeNull();
  });

  it("waits for the pointer's read before adopting the listed row", async () => {
    saveChatSessionPointer("novel-1", "ptr");
    mocks.sessions = [row("listed")];
    mocks.sessionById["listed"] = sessionData();
    const { result, rerender } = renderHook(() => useFreeChat("novel-1"));
    // The pointer has not answered yet: nothing is adopted on a guess.
    expect(result.current.sessionId).toBeNull();
    mocks.sessionById["ptr"] = sessionData();
    rerender();
    expect(result.current.sessionId).toBe("listed");
  });
});

describe("entry pending (T1)", () => {
  it("a deferred sessions query reports pending; after it resolves the entry adopts with its draft", () => {
    mocks.sessionsPending = true;
    mocks.sessions = [row("listed")];
    mocks.sessionById["listed"] = sessionData();
    saveChatDraft("listed", "Entwurf aus der SessionStorage");
    const { result, rerender } = renderHook(() => useFreeChat("novel-1"));
    expect(result.current.entryPending).toBe(true);
    expect(result.current.sessionId).toBeNull();
    act(() => result.current.setComposer("Verirrte Eingabe"));
    act(() => result.current.send());
    expect(mocks.open).not.toHaveBeenCalled();
    expect(mocks.fetchFn).not.toHaveBeenCalled();

    mocks.sessionsPending = false;
    mocks.sessionsIsSuccess = true;
    rerender();
    expect(result.current.entryPending).toBe(false);
    expect(result.current.sessionId).toBe("listed");
    expect(result.current.composer).toBe("Entwurf aus der SessionStorage");
  });

  it("entry settles on a sessions error so the empty face stays reachable", () => {
    mocks.sessionsPending = false;
    mocks.sessionsIsSuccess = false;
    mocks.sessionsIsError = true;
    const { result } = renderHook(() => useFreeChat("novel-1"));
    expect(result.current.entryPending).toBe(false);
    expect(result.current.sessionId).toBeNull();
    expect(result.current.sessionsFailed).toBe(true);
  });

  it("a pending pointer read also reports entry pending until it answers", () => {
    saveChatSessionPointer("novel-1", "ptr");
    mocks.sessions = [row("listed")];
    mocks.sessionById["listed"] = sessionData();
    const { result, rerender } = renderHook(() => useFreeChat("novel-1"));
    expect(result.current.entryPending).toBe(true);
    expect(result.current.sessionId).toBeNull();
    mocks.sessionById["ptr"] = sessionData();
    rerender();
    expect(result.current.entryPending).toBe(false);
    expect(result.current.sessionId).toBe("listed");
  });
});

describe("busy elsewhere (T2)", () => {
  it("switching away mid-stream reports busy, blocks send, and clears on done", async () => {
    const { result } = renderAdopted("s1");
    const wire = controlledStream();
    mocks.fetchFn.mockResolvedValue({ ok: true, status: 200, body: wire.stream, json: async () => null });
    act(() => result.current.setComposer("Frage in s1?"));
    act(() => result.current.send());
    await waitFor(() => expect(result.current.stream?.question).toBe("Frage in s1?"));
    expect(result.current.busyElsewhere).toBe(false);
    mocks.sessionById["s2"] = sessionData();
    act(() => result.current.openConversation("s2"));
    expect(result.current.sessionId).toBe("s2");
    expect(result.current.stream).toBeNull();
    expect(result.current.busyElsewhere).toBe(true);
    // Typing stays in the shown slot; send is a no-op while busy elsewhere.
    act(() => result.current.setComposer("Frage in s2?"));
    expect(result.current.composer).toBe("Frage in s2?");
    act(() => result.current.send());
    expect(mocks.fetchFn).toHaveBeenCalledTimes(1);
    act(() => result.current.regenerate());
    act(() => result.current.retry());
    expect(mocks.fetchFn).toHaveBeenCalledTimes(1);

    act(() => {
      wire.push(deltaFrame("Antwort."));
      wire.push(doneFrame);
      wire.close();
    });
    await waitFor(() => expect(result.current.busyElsewhere).toBe(false));
    expect(result.current.stream).toBeNull();
    act(() => result.current.openConversation("s1"));
    expect(result.current.finishedAnswer?.text).toBe("Antwort.");
  });

  it("busy elsewhere clears on stop, and the stopped partial waits on its own slot", async () => {
    const { result } = renderAdopted("s1");
    const wire = controlledStream();
    mocks.fetchFn.mockResolvedValue({ ok: true, status: 200, body: wire.stream, json: async () => null });
    act(() => result.current.setComposer("Frage?"));
    act(() => result.current.send());
    act(() => wire.push(deltaFrame("Teilantwort")));
    await waitFor(() => expect(result.current.stream?.text).toBe("Teilantwort"));
    mocks.sessionById["s2"] = sessionData();
    act(() => result.current.openConversation("s2"));
    expect(result.current.busyElsewhere).toBe(true);
    act(() => result.current.stop());
    expect(result.current.busyElsewhere).toBe(false);
    expect(result.current.stopped).toBeNull();
    act(() => result.current.openConversation("s1"));
    expect(result.current.stopped?.text).toBe("Teilantwort");
    act(() => {
      wire.push(doneFrame);
      wire.close();
    });
  });
});

describe("a cleared composer (T3)", () => {
  it("stop saves the draft, but an explicit clear stays cleared across switches", async () => {
    const { result } = renderAdopted("s1");
    const wire = controlledStream();
    mocks.fetchFn.mockResolvedValue({ ok: true, status: 200, body: wire.stream, json: async () => null });
    act(() => result.current.setComposer("Gestoppte Frage?"));
    act(() => result.current.send());
    act(() => wire.push(deltaFrame("Teilantwort")));
    await waitFor(() => expect(result.current.stream?.text).toBe("Teilantwort"));
    act(() => result.current.stop());
    expect(loadChatDraft("s1")).toBe("Gestoppte Frage?");
    expect(result.current.composer).toBe("Gestoppte Frage?");

    act(() => result.current.setComposer(""));
    expect(result.current.composer).toBe("");
    expect(loadChatDraft("s1")).toBeNull();

    mocks.sessionById["s2"] = sessionData();
    act(() => result.current.openConversation("s2"));
    expect(result.current.composer).toBe("");
    act(() => result.current.openConversation("s1"));
    expect(result.current.composer).toBe("");
    act(() => {
      wire.push(doneFrame);
      wire.close();
    });
  });
});

describe("send on an adopted session", () => {
  it("streams thinking → sources → deltas → done, then overlays the stored pair's answer", async () => {
    const { result } = renderAdopted("s1");
    expect(result.current.sessionId).toBe("s1");
    const wire = controlledStream();
    mocks.fetchFn.mockResolvedValue({ ok: true, status: 200, body: wire.stream, json: async () => null });
    act(() => result.current.setComposer("Wo war der Leuchtturm?"));
    act(() => result.current.send());
    expect(result.current.stream?.phase).toBe("thinking");
    expect(result.current.stream?.question).toBe("Wo war der Leuchtturm?");
    expect(JSON.parse(fetchInit().body)).toEqual({ text: "Wo war der Leuchtturm?", regenerate: false });
    // The question waits as a draft from the first send on (reload-safe).
    expect(loadChatDraft("s1")).toBe("Wo war der Leuchtturm?");

    act(() => wire.push(sourcesFrame([SOURCE, { chunk_id: "c2" }])));
    await waitFor(() => expect(result.current.stream?.sources).toEqual([SOURCE]));
    act(() => wire.push("data: {kaputt\n\n"));
    act(() => wire.push(deltaFrame(42)));
    act(() => wire.push(deltaFrame("Der Leucht")));
    await waitFor(() => expect(result.current.stream?.text).toBe("Der Leucht"));
    expect(result.current.stream?.phase).toBe("streaming");
    act(() => wire.push(deltaFrame("turm war dunkel.")));
    await waitFor(() => expect(result.current.stream?.text).toBe("Der Leuchtturm war dunkel."));

    act(() => {
      wire.push(doneFrame);
      wire.close();
    });
    await waitFor(() => expect(result.current.finishedAnswer).not.toBeNull());
    expect(result.current.finishedAnswer).toEqual({ text: "Der Leuchtturm war dunkel.", sources: [SOURCE] });
    expect(result.current.stream).toBeNull();
    expect(result.current.composer).toBe("");
    expect(loadChatDraft("s1")).toBeNull();
    expect(result.current.failure).toBeNull();
    expect(result.current.stopped).toBeNull();
    expect(mocks.invalidate).toHaveBeenCalledWith({ queryKey: ["chat", "session", "s1"] });
    expect(mocks.invalidate).toHaveBeenCalledWith({ queryKey: ["chat", "sessions", "novel-1", "chat.free"] });
  });

  it("stop aborts, keeps the partial under its mark, and restores the question + draft", async () => {
    const { result } = renderAdopted("s1");
    const wire = controlledStream();
    mocks.fetchFn.mockResolvedValue({ ok: true, status: 200, body: wire.stream, json: async () => null });
    act(() => result.current.setComposer("Frage eins?"));
    act(() => result.current.send());
    act(() => result.current.send()); // a second send mid-stream is a no-op
    expect(mocks.fetchFn).toHaveBeenCalledTimes(1);
    act(() => wire.push(deltaFrame("Teilantwort")));
    await waitFor(() => expect(result.current.stream?.text).toBe("Teilantwort"));
    const signal = fetchInit().signal;
    act(() => result.current.stop());
    expect(signal.aborted).toBe(true);
    expect(result.current.stopped).toEqual({
      sessionId: "s1",
      text: "Teilantwort",
      question: "Frage eins?",
      regenerate: false,
    });
    expect(result.current.composer).toBe("Frage eins?");
    expect(loadChatDraft("s1")).toBe("Frage eins?");
    expect(result.current.stream).toBeNull();
    act(() => {
      wire.push(doneFrame);
      wire.close();
    });
  });

  it("an error frame fails by its code, restores the question — and retry re-sends it", async () => {
    const { result } = renderAdopted("s1");
    mocks.fetchFn.mockResolvedValue(sseFetch([deltaFrame("halb"), errorFrame("provider-error")]));
    act(() => result.current.setComposer("Frage zum Wiederholen?"));
    act(() => result.current.send());
    await waitFor(() => expect(result.current.failure).not.toBeNull());
    expect(result.current.failure).toEqual({
      sessionId: "s1",
      code: "provider-error",
      question: "Frage zum Wiederholen?",
      regenerate: false,
      partial: "halb",
    });
    expect(result.current.composer).toBe("Frage zum Wiederholen?");
    expect(loadChatDraft("s1")).toBe("Frage zum Wiederholen?");
    expect(result.current.stream).toBeNull();

    // The failure's retry re-sends its question onto the same session.
    mocks.fetchFn.mockResolvedValue(sseFetch([deltaFrame("Die Antwort."), doneFrame]));
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.finishedAnswer).not.toBeNull());
    expect(result.current.finishedAnswer?.text).toBe("Die Antwort.");
    expect(result.current.failure).toBeNull();
    expect(JSON.parse(fetchInit(1).body)).toEqual({ text: "Frage zum Wiederholen?", regenerate: false });
    // Cleared by the landing, a further retry sends nothing.
    act(() => result.current.retry());
    expect(mocks.fetchFn).toHaveBeenCalledTimes(2);
  });

  it("retrying a partial failure then failing pre-stream drops the stale partial", async () => {
    const { result } = renderAdopted("s1");
    mocks.fetchFn.mockResolvedValue(sseFetch([deltaFrame("halb"), errorFrame("provider-error")]));
    act(() => result.current.setComposer("Frage zum Wiederholen?"));
    act(() => result.current.send());
    await waitFor(() => expect(result.current.failure?.partial).toBe("halb"));

    mocks.fetchFn.mockResolvedValue({
      ok: false,
      status: 503,
      body: null,
      json: async () => ({ detail: "kaputt" }),
    });
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.failure?.code).toBe("http-503"));
    expect(result.current.failure).toEqual({
      sessionId: "s1",
      code: "http-503",
      question: "Frage zum Wiederholen?",
      regenerate: false,
      partial: "",
    });
  });

  it("a pre-stream 409 answers its code as the failure face's state", async () => {
    const { result } = renderAdopted("s1");
    mocks.fetchFn.mockResolvedValue({
      ok: false,
      status: 409,
      body: null,
      json: async () => ({ detail: { code: "embedding-mismatch" } }),
    });
    act(() => result.current.setComposer("Frage?"));
    act(() => result.current.send());
    await waitFor(() => expect(result.current.failure?.code).toBe("embedding-mismatch"));
    expect(result.current.failure?.partial).toBe("");
    expect(result.current.composer).toBe("Frage?");
    expect(result.current.stream).toBeNull();
    expect(loadChatDraft("s1")).toBe("Frage?");
  });

  it("a pre-stream session-closed refetches instead of drawing a failure face", async () => {
    const { result } = renderAdopted("s1");
    mocks.fetchFn.mockResolvedValue({
      ok: false,
      status: 409,
      body: null,
      json: async () => ({ detail: { code: "session-closed" } }),
    });
    act(() => result.current.setComposer("Frage?"));
    act(() => result.current.send());
    await waitFor(() =>
      expect(mocks.invalidate).toHaveBeenCalledWith({ queryKey: ["chat", "session", "s1"] }),
    );
    expect(mocks.invalidate).toHaveBeenCalledWith({ queryKey: ["chat", "sessions"] });
    expect(result.current.failure).toBeNull();
    expect(result.current.stopped).toBeNull();
    expect(result.current.stream).toBeNull();
  });

  it("a fetch that throws degrades to the network failure", async () => {
    const { result } = renderAdopted("s1");
    mocks.fetchFn.mockRejectedValue(new TypeError("offline"));
    act(() => result.current.setComposer("Frage?"));
    act(() => result.current.send());
    await waitFor(() => expect(result.current.failure?.code).toBe("network"));
    expect(result.current.failure?.partial).toBe("");
    expect(result.current.composer).toBe("Frage?");
  });

  it("a refusal without a wire code falls back to its http status", async () => {
    const { result } = renderAdopted("s1");
    mocks.fetchFn.mockResolvedValue({
      ok: false,
      status: 503,
      body: null,
      json: async () => ({ detail: "kaputt" }),
    });
    act(() => result.current.setComposer("Frage?"));
    act(() => result.current.send());
    await waitFor(() => expect(result.current.failure?.code).toBe("http-503"));
    expect(result.current.failure?.partial).toBe("");
  });

  it("no unmount abort: the stream survives the face going away", async () => {
    const { result, unmount } = renderAdopted("s1");
    const wire = controlledStream();
    mocks.fetchFn.mockResolvedValue({ ok: true, status: 200, body: wire.stream, json: async () => null });
    act(() => result.current.setComposer("Frage?"));
    act(() => result.current.send());
    await waitFor(() => expect(result.current.stream?.question).toBe("Frage?"));
    const signal = fetchInit().signal;
    unmount();
    expect(signal.aborted).toBe(false);
  });
});

describe("regenerate", () => {
  const turns = [
    turn("user", "Erste Frage?", 1),
    turn("assistant", "Erste Antwort.", 2),
    turn("user", "Letzte Frage?", 3),
    turn("assistant", "Letzte Antwort.", 4),
  ];

  it("re-sends the last stored question as {regenerate:true} without re-showing it", async () => {
    const { result } = renderAdopted("s1", turns);
    const wire = controlledStream();
    mocks.fetchFn.mockResolvedValue({ ok: true, status: 200, body: wire.stream, json: async () => null });
    act(() => result.current.setComposer("Stehender Entwurf"));
    act(() => result.current.regenerate());
    expect(JSON.parse(fetchInit().body)).toEqual({ text: "", regenerate: true });
    expect(result.current.stream?.regenerate).toBe(true);
    expect(result.current.stream?.question).toBeNull();
    act(() => wire.push(deltaFrame("Neu generierte Antwort.")));
    await waitFor(() => expect(result.current.stream?.text).toBe("Neu generierte Antwort."));
    act(() => {
      wire.push(doneFrame);
      wire.close();
    });
    await waitFor(() => expect(result.current.finishedAnswer).not.toBeNull());
    expect(result.current.finishedAnswer).toEqual({ text: "Neu generierte Antwort.", sources: [] });
    expect(result.current.composer).toBe("Stehender Entwurf");
  });

  it("stopping a regenerate keeps the standing composer, unsaved as draft", async () => {
    const { result } = renderAdopted("s1", turns);
    const wire = controlledStream();
    mocks.fetchFn.mockResolvedValue({ ok: true, status: 200, body: wire.stream, json: async () => null });
    act(() => result.current.setComposer("Stehender Entwurf"));
    act(() => result.current.regenerate());
    act(() => wire.push(deltaFrame("Halbe neue Antwort")));
    await waitFor(() => expect(result.current.stream?.text).toBe("Halbe neue Antwort"));
    act(() => result.current.stop());
    expect(result.current.stopped).toEqual({
      sessionId: "s1",
      text: "Halbe neue Antwort",
      question: "",
      regenerate: true,
    });
    expect(result.current.composer).toBe("Stehender Entwurf");
    expect(loadChatDraft("s1")).toBeNull();
    act(() => {
      wire.push(doneFrame);
      wire.close();
    });
  });

  it("a failed regenerate retries as a regenerate, composer untouched", async () => {
    const { result } = renderAdopted("s1", turns);
    mocks.fetchFn.mockResolvedValue(sseFetch([errorFrame("provider-unavailable")]));
    act(() => result.current.setComposer("Stehender Entwurf"));
    act(() => result.current.regenerate());
    await waitFor(() => expect(result.current.failure?.code).toBe("provider-unavailable"));
    expect(result.current.failure?.regenerate).toBe(true);
    expect(result.current.failure?.question).toBe("");
    expect(result.current.composer).toBe("Stehender Entwurf");
    mocks.fetchFn.mockResolvedValue(sseFetch([deltaFrame("Noch einmal."), doneFrame]));
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.finishedAnswer?.text).toBe("Noch einmal."));
    expect(JSON.parse(fetchInit(1).body)).toEqual({ text: "", regenerate: true });
  });

  it("regenerate with no user turn in the displayed window still posts {regenerate:true}", async () => {
    // The user turn aged out of the bounded read (assistant-only window,
    // seq 2..N): the server resolves the question itself, so the client
    // must not pre-scan the displayed turns and silently stand down.
    const { result } = renderAdopted("s1", [
      turn("assistant", "Letzte Antwort im Fenster.", 2),
      turn("assistant", "Noch eine Antwort.", 3),
    ]);
    const wire = controlledStream();
    mocks.fetchFn.mockResolvedValue({ ok: true, status: 200, body: wire.stream, json: async () => null });
    act(() => result.current.regenerate());
    expect(mocks.fetchFn).toHaveBeenCalledTimes(1);
    expect(String(mocks.fetchFn.mock.calls[0]![0])).toContain("/s1/turns/stream");
    expect(JSON.parse(fetchInit().body)).toEqual({ text: "", regenerate: true });
    expect(result.current.stream?.regenerate).toBe(true);
    expect(result.current.stream?.question).toBeNull();
    act(() => {
      wire.push(doneFrame);
      wire.close();
    });
  });
});

describe("the first send on a fresh conversation", () => {
  it("a failed create fails on the new slot; retry creates and sends", async () => {
    mocks.open.mockRejectedValueOnce(new Error("offline"));
    const { result } = renderHook(() => useFreeChat("novel-1"));
    act(() => result.current.setComposer("Allererste Frage?"));
    act(() => result.current.send());
    await waitFor(() => expect(result.current.failure?.code).toBe("network"));
    expect(result.current.failure?.sessionId).toBe("__new__");
    expect(result.current.composer).toBe("Allererste Frage?");
    expect(result.current.creating).toBe(false);
    expect(mocks.fetchFn).not.toHaveBeenCalled();

    mocks.open.mockResolvedValue({ id: "s-new" });
    mocks.fetchFn.mockResolvedValue(sseFetch([deltaFrame("Antwort."), doneFrame]));
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.finishedAnswer?.text).toBe("Antwort."));
    expect(mocks.open).toHaveBeenCalledTimes(2);
    expect(result.current.sessionId).toBe("s-new");
    const sentCall = mocks.fetchFn.mock.calls[0];
    expect(sentCall).toBeDefined();
    expect(String(sentCall![0])).toContain("/s-new/");
  });

  it("send stands down on a blank, overlong or closed conversation", () => {
    const { result } = renderHook(() => useFreeChat("novel-1"));
    act(() => result.current.setComposer("   "));
    act(() => result.current.send());
    act(() => result.current.setComposer("x".repeat(4001)));
    act(() => result.current.send());
    expect(mocks.open).not.toHaveBeenCalled();
    expect(mocks.fetchFn).not.toHaveBeenCalled();

    const closed = renderAdopted("s-closed");
    mocks.sessionById["s-closed"] = sessionData([], "2026-12-11T10:00:00Z");
    closed.rerender();
    act(() => closed.result.current.setComposer("Frage?"));
    act(() => closed.result.current.send());
    act(() => closed.result.current.regenerate());
    expect(mocks.fetchFn).not.toHaveBeenCalled();
  });
});

describe("switching, ending and starting over", () => {
  it("openConversation restores the target's draft and keeps the from-slot's composer", () => {
    const { result } = renderAdopted("s1");
    mocks.sessionById["s2"] = sessionData();
    saveChatDraft("s2", "Entwurf in s2");
    act(() => result.current.setComposer("Frage in s1"));
    act(() => result.current.openConversation("s2"));
    expect(result.current.sessionId).toBe("s2");
    expect(result.current.composer).toBe("Entwurf in s2");
    expect(sessionStorage.getItem("narrare.chatSession.novel-1")).toBe("s2");
    act(() => result.current.openConversation("s1"));
    expect(result.current.composer).toBe("Frage in s1");
    act(() => result.current.showList());
    expect(result.current.view).toBe("list");
    act(() => result.current.showChat());
    expect(result.current.view).toBe("chat");
  });

  it("endConversation mid-stream aborts first, then closes and clears draft + pointer", async () => {
    const { result } = renderAdopted("s1");
    const wire = controlledStream();
    mocks.fetchFn.mockResolvedValue({ ok: true, status: 200, body: wire.stream, json: async () => null });
    act(() => result.current.setComposer("Frage?"));
    act(() => result.current.send());
    await waitFor(() => expect(result.current.stream?.question).toBe("Frage?"));
    const signal = fetchInit().signal;
    let abortedAtClose: boolean | null = null;
    mocks.close.mockImplementation(async () => {
      abortedAtClose = signal.aborted;
      return {};
    });
    act(() => result.current.endConversation("s1"));
    expect(abortedAtClose).toBe(true);
    expect(mocks.close).toHaveBeenCalledWith("s1");
    expect(loadChatDraft("s1")).toBeNull();
    expect(sessionStorage.getItem("narrare.chatSession.novel-1")).toBeNull();
    act(() => {
      wire.push(doneFrame);
      wire.close();
    });
  });

  it("ending another conversation leaves the pointer — and the open face — alone", () => {
    const { result } = renderAdopted("s1");
    saveChatDraft("s2", "Entwurf s2");
    act(() => result.current.endConversation("s2"));
    expect(mocks.close).toHaveBeenCalledWith("s2");
    expect(sessionStorage.getItem("narrare.chatSession.novel-1")).toBe("s1");
    expect(loadChatDraft("s2")).toBeNull();
    expect(result.current.sessionId).toBe("s1");
  });

  it("newConversation clears to the empty face and stays there (resume suppressed)", () => {
    mocks.sessions = [row("s1")];
    const { result, rerender } = renderAdopted("s1");
    act(() => result.current.setComposer("Unfertig"));
    act(() => result.current.newConversation());
    expect(result.current.sessionId).toBeNull();
    expect(result.current.composer).toBe("");
    expect(sessionStorage.getItem("narrare.chatSession.novel-1")).toBeNull();
    rerender();
    expect(result.current.sessionId).toBeNull();
  });
});
