/**
 * The live test's consumer half (#1079): a throw from one of the sink's own
 * callbacks is this surface's bug, not the wire's — the real error is logged
 * and the face is named as the app's failure, never as `network`.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { startLiveTest } from "./promptsQuery";

const encoder = new TextEncoder();

function answer(frames: readonly string[]): Response {
  return new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        for (const frame of frames) controller.enqueue(encoder.encode(frame));
        controller.close();
      },
    }),
    { status: 200, headers: { "Content-Type": "text/event-stream" } },
  );
}

function sink() {
  return {
    context: vi.fn(),
    delta: vi.fn(),
    done: vi.fn(),
    error: vi.fn(),
    refused: vi.fn(),
    failed: vi.fn(),
    network: vi.fn(),
    crashed: vi.fn(),
  };
}

describe("startLiveTest — a throw from the consumer's own callback", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("logs the real stack and names the app's error, never a network failure", async () => {
    const bug = new Error("the delta render crashed");
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(answer(['data: {"delta": "x"}\n\nevent: done\ndata: {}\n\n'])));
    const target = sink();
    target.delta.mockImplementation(() => {
      throw bug;
    });

    await startLiveTest("chat.ask", { content: null, novel_id: null }, new AbortController().signal, target);

    expect(target.crashed).toHaveBeenCalledTimes(1);
    expect(target.network).not.toHaveBeenCalled();
    expect(target.done).not.toHaveBeenCalled();
    expect(log).toHaveBeenCalledWith("[prompts] the live test's reader callback failed", bug);
  });

  it("a throw after the stop is still logged, but the retired test reports nothing", async () => {
    const bug = new Error("late callback bug");
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    const controller = new AbortController();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(answer(['data: {"delta": "x"}\n\nevent: done\ndata: {}\n\n'])),
    );
    const target = sink();
    target.delta.mockImplementation(() => {
      controller.abort();
      throw bug;
    });

    await startLiveTest("chat.ask", { content: null, novel_id: null }, controller.signal, target);

    expect(log).toHaveBeenCalledWith("[prompts] the live test's reader callback failed", bug);
    expect(target.crashed).not.toHaveBeenCalled();
    expect(target.network).not.toHaveBeenCalled();
  });
});
