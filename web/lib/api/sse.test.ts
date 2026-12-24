/**
 * The SSE frame reader (W4 Task 16) — the shell's transport seam for the
 * kernel's streaming contract (`app/kernel/llm/streaming.py`): `data:` frames
 * carry the JSON deltas, one terminal `event: done` or `event: error` closes
 * the stream. The reader parses exactly those bytes — frames split across
 * network chunks included — and nothing else: no buffering of the whole
 * answer (the typed client's shape), no invented events.
 */
import { describe, expect, it, vi } from "vitest";

import { readAnswer, readSse, type SseFrame } from "./sse";

const encoder = new TextEncoder();

/** A stream that delivers the given chunks in order, then closes. */
function streamOf(chunks: readonly string[]): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

async function framesOf(chunks: readonly string[]): Promise<SseFrame[]> {
  const frames: SseFrame[] = [];
  for await (const frame of readSse(streamOf(chunks))) frames.push(frame);
  return frames;
}

/** A stream that delivers already-encoded chunks in order, then closes. */
function streamOfBytes(chunks: readonly Uint8Array[]): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(chunk);
      controller.close();
    },
  });
}

async function framesOfBytes(chunks: readonly Uint8Array[]): Promise<SseFrame[]> {
  const frames: SseFrame[] = [];
  for await (const frame of readSse(streamOfBytes(chunks))) frames.push(frame);
  return frames;
}

describe("readSse — the kernel's frame contract", () => {
  it("reads data frames as the default message event, one per blank line", async () => {
    const frames = await framesOf([
      'data: {"delta": "Der Nebel hob sich "}\n\n',
      'data: {"delta": "vom See."}\n\n',
      "event: done\ndata: {}\n\n",
    ]);
    expect(frames).toEqual([
      { event: "message", data: '{"delta": "Der Nebel hob sich "}' },
      { event: "message", data: '{"delta": "vom See."}' },
      { event: "done", data: "{}" },
    ]);
  });

  it("reads the coded error frame — the event name and the JSON payload", async () => {
    const frames = await framesOf([
      'event: error\ndata: {"code": "key-unavailable"}\n\n',
    ]);
    expect(frames).toEqual([{ event: "error", data: '{"code": "key-unavailable"}' }]);
  });

  it("a frame split across chunks arrives whole — the network decides the pieces", async () => {
    const frames = await framesOf([
      'data: {"del',
      'ta": "eins"}\n',
      '\ndata: {"delta": "zwei"}\n\nevent: do',
      "ne\ndata: {}\n\n",
    ]);
    expect(frames).toEqual([
      { event: "message", data: '{"delta": "eins"}' },
      { event: "message", data: '{"delta": "zwei"}' },
      { event: "done", data: "{}" },
    ]);
  });

  it("multi-line data joins with newlines, the event line names the frame", async () => {
    const frames = await framesOf(["event: custom\ndata: eins\ndata: zwei\n\n"]);
    expect(frames).toEqual([{ event: "custom", data: "eins\nzwei" }]);
  });

  it("comments and unknown fields never become frames", async () => {
    const frames = await framesOf([
      ": keep-alive\n\n",
      "id: 7\nretry: 1000\ndata: {}\n\n",
    ]);
    expect(frames).toEqual([{ event: "message", data: "{}" }]);
  });

  it("CRLF line endings parse as LF ones", async () => {
    const frames = await framesOf(['data: {"delta": "x"}\r\n\r\nevent: done\r\ndata: {}\r\n\r\n']);
    expect(frames).toEqual([
      { event: "message", data: '{"delta": "x"}' },
      { event: "done", data: "{}" },
    ]);
  });

  it("a trailing frame without its final blank line still dispatches at close", async () => {
    const frames = await framesOf(['data: {"delta": "x"}\n\nevent: done\ndata: {}']);
    expect(frames).toEqual([
      { event: "message", data: '{"delta": "x"}' },
      { event: "done", data: "{}" },
    ]);
  });

  it("an empty stream yields no frames", async () => {
    expect(await framesOf([])).toEqual([]);
    expect(await framesOf(["\n\n"])).toEqual([]);
  });

  it("strips exactly one leading space after the field colon", async () => {
    const frames = await framesOf(["data:  zwei Leerzeichen\n\n"]);
    expect(frames).toEqual([{ event: "message", data: " zwei Leerzeichen" }]);
  });
});

describe("readSse — byte-level chunk boundaries", () => {
  // One complete message carrying two-byte umlauts (ö, ß), a four-byte emoji
  // (😀), CRLF line endings and one terminal done frame.
  const MESSAGE =
    'data: {"delta": "Größe "}\r\n\r\n' +
    'data: {"delta": "😀"}\r\n\r\n' +
    "event: done\r\ndata: {}\r\n\r\n";
  const BYTES = encoder.encode(MESSAGE);
  const EXPECTED: SseFrame[] = [
    { event: "message", data: '{"delta": "Größe "}' },
    { event: "message", data: '{"delta": "😀"}' },
    { event: "done", data: "{}" },
  ];

  function expectExactFrames(frames: readonly SseFrame[], context: string): void {
    const text = frames.map((frame) => `${frame.event}: ${frame.data}`).join("\n");
    expect(text, context).not.toContain("\uFFFD");
    expect(frames.filter((frame) => frame.event === "done"), context).toHaveLength(1);
    expect(frames, context).toEqual(EXPECTED);
  }

  it("decodes the unsplit reference bytes to the exact frame sequence", async () => {
    expectExactFrames(await framesOfBytes([BYTES]), "unsplit reference");
  });

  it("decodes every two-way byte split to the same frames", async () => {
    for (let split = 1; split < BYTES.length; split += 1) {
      const frames = await framesOfBytes([BYTES.slice(0, split), BYTES.slice(split)]);
      expectExactFrames(frames, `split after byte ${split} of ${BYTES.length}`);
    }
  });

  it("decodes one byte per chunk to the same frames", async () => {
    const chunks = Array.from(BYTES, (_, index) => BYTES.slice(index, index + 1));
    expectExactFrames(await framesOfBytes(chunks), `single-byte chunks (${chunks.length} bytes)`);
  });
});

describe("readAnswer — the kernel's terminal contract", () => {
  const DELTA = 'data: {"delta": "Der Nebel hob sich "}\n\n';
  const DONE = "event: done\ndata: {}\n\n";
  const readerSpy = () => ({ frame: vi.fn(), done: vi.fn(), error: vi.fn() });

  /** A stream the test feeds by hand, so a frame can land after the stop. */
  function heldStream() {
    let controller!: ReadableStreamDefaultController<Uint8Array>;
    const stream = new ReadableStream<Uint8Array>({
      start: (c) => {
        controller = c;
      },
    });
    const encoder = new TextEncoder();
    return { stream, push: (text: string) => controller.enqueue(encoder.encode(text)) };
  }

  it("reads the answer's data frames to its done frame, in order", async () => {
    const reader = readerSpy();
    await readAnswer(streamOf([DELTA, DONE]), new AbortController().signal, reader);
    expect(reader.frame).toHaveBeenCalledTimes(1);
    expect(reader.frame).toHaveBeenCalledWith('{"delta": "Der Nebel hob sich "}');
    expect(reader.done).toHaveBeenCalledTimes(1);
    expect(reader.error).not.toHaveBeenCalled();
  });

  it("the coded error frame is the one ending — its code, or unknown when the frame names none", async () => {
    const coded = readerSpy();
    await readAnswer(
      streamOf([DELTA, 'event: error\ndata: {"code": "key-unavailable"}\n\n']),
      new AbortController().signal,
      coded,
    );
    expect(coded.frame).toHaveBeenCalledTimes(1);
    expect(coded.error).toHaveBeenCalledTimes(1);
    expect(coded.error).toHaveBeenCalledWith("key-unavailable");
    expect(coded.done).not.toHaveBeenCalled();

    const malformed = readerSpy();
    await readAnswer(streamOf(["event: error\ndata: not json\n\n"]), new AbortController().signal, malformed);
    expect(malformed.error).toHaveBeenCalledWith("unknown");
  });

  it("a close without a terminal frame is interrupted", async () => {
    const reader = readerSpy();
    await readAnswer(streamOf([DELTA]), new AbortController().signal, reader);
    expect(reader.frame).toHaveBeenCalledTimes(1);
    expect(reader.error).toHaveBeenCalledWith("interrupted");
    expect(reader.done).not.toHaveBeenCalled();
  });

  it("a read that throws is network", async () => {
    const reader = readerSpy();
    const stream = new ReadableStream<Uint8Array>({
      start: (controller) => controller.error(new Error("the connection died")),
    });
    await readAnswer(stream, new AbortController().signal, reader);
    expect(reader.error).toHaveBeenCalledTimes(1);
    expect(reader.error).toHaveBeenCalledWith("network");
  });

  it("a throw from the consumer's frame callback propagates — the read did not fail", async () => {
    const bug = new Error("the dock's render crashed");
    const reader = { frame: vi.fn(() => { throw bug; }), done: vi.fn(), error: vi.fn() };
    await expect(readAnswer(streamOf([DELTA, DONE]), new AbortController().signal, reader)).rejects.toBe(bug);
    // The real error is never relabeled as a transport failure.
    expect(reader.error).not.toHaveBeenCalled();
  });

  it("a throw from the consumer's done callback propagates — the read did not fail", async () => {
    const bug = new Error("the done handler crashed");
    const reader = { frame: vi.fn(), done: vi.fn(() => { throw bug; }), error: vi.fn() };
    await expect(readAnswer(streamOf([DONE]), new AbortController().signal, reader)).rejects.toBe(bug);
    expect(reader.error).not.toHaveBeenCalled();
  });

  it("a throw from the consumer's error callback propagates — including the interrupted ending", async () => {
    const bug = new Error("the error face crashed");
    const coded = { frame: vi.fn(), done: vi.fn(), error: vi.fn(() => { throw bug; }) };
    await expect(
      readAnswer(streamOf(['event: error\ndata: {"code": "key-unavailable"}\n\n']), new AbortController().signal, coded),
    ).rejects.toBe(bug);

    const interrupted = { frame: vi.fn(), done: vi.fn(), error: vi.fn(() => { throw bug; }) };
    await expect(readAnswer(streamOf([DELTA]), new AbortController().signal, interrupted)).rejects.toBe(bug);
  });

  it("a consumer throw retires the stream — the body is released", async () => {
    const stream = streamOf([DELTA, DONE]);
    const reader = { frame: vi.fn(() => { throw new Error("bug"); }), done: vi.fn(), error: vi.fn() };
    await expect(readAnswer(stream, new AbortController().signal, reader)).rejects.toThrow("bug");
    expect(stream.locked).toBe(false);
  });

  it("a consumer throw after the stop still propagates — a bug is no chosen stop", async () => {
    const controller = new AbortController();
    const bug = new Error("the callback crashed while the stop landed");
    const reader = {
      frame: vi.fn(() => {
        controller.abort();
        throw bug;
      }),
      done: vi.fn(),
      error: vi.fn(),
    };
    await expect(readAnswer(streamOf([DELTA, DONE]), controller.signal, reader)).rejects.toBe(bug);
    expect(reader.error).not.toHaveBeenCalled();
  });

  it("an aborted signal ends the read silently — nothing reaches the reader after the stop", async () => {
    const wire = heldStream();
    const controller = new AbortController();
    const reader = readerSpy();
    const reading = readAnswer(wire.stream, controller.signal, reader);
    wire.push(DELTA);
    await vi.waitFor(() => expect(reader.frame).toHaveBeenCalledTimes(1));
    controller.abort();
    wire.push(DONE);
    await reading;
    expect(reader.done).not.toHaveBeenCalled();
    expect(reader.error).not.toHaveBeenCalled();
  });
});
