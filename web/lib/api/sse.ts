/**
 * The SSE frame reader (W4 Task 16) — the shell's transport seam for the
 * kernel's streaming contract (`app/kernel/llm/streaming.py`): `data:` frames
 * carry JSON payloads, one terminal `event: done` or `event: error` closes
 * the stream. Writing's continuation is the first consumer; chat's stream
 * speaks the same frames.
 *
 * fetch, not the typed client: openapi-typesafe-fetch buffers the whole answer before
 * it parses, and a continuation must arrive piece by piece — the ghost
 * preview grows with the wire. The reader owns only the framing (the SSE
 * field grammar the kernel spells); what a frame's payload means belongs to
 * the capability that asked. `readAnswer` carries the ending on top of it:
 * the frame loop, the abort check and the one terminal frame, spelled once
 * for every consumer.
 */

/** One frame as the wire delivers it: the event name (`message` when the
 *  frame carries none — the SSE default) and the raw data payload. */
export interface SseFrame {
  event: string;
  data: string;
}

/** The value after a field's colon, minus the one optional leading space
 *  the SSE grammar allows (`data: x` and `data:x` carry the same value). */
function fieldValue(line: string, colon: number): string {
  const value = line.slice(colon + 1);
  return value.startsWith(" ") ? value.slice(1) : value;
}

/**
 * Read an SSE response body frame by frame. Lines arrive as the network
 * delivers them — a frame may split across any number of chunks — and a
 * blank line dispatches what accumulated. Comments (`:`) and the fields the
 * kernel never sends (`id:`, `retry:`) are ignored; multi-line `data:` joins
 * with newlines, the SSE grammar's own rule. A stream that closes holding an
 * unterminated frame dispatches it at the end: the kernel always terminates
 * its frames, but a reader that drops the last one on a truncation would
 * hide the terminal event exactly when it matters most.
 */
export async function* readSse(body: ReadableStream<Uint8Array>): AsyncGenerator<SseFrame> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let event = "";
  let data: string[] = [];

  /** One accumulated frame, or null when nothing accumulated. */
  const dispatch = (): SseFrame | null => {
    if (data.length === 0 && event === "") return null;
    const frame = { event: event === "" ? "message" : event, data: data.join("\n") };
    event = "";
    data = [];
    return frame;
  };

  /** Consume every whole line the buffer holds; the remainder stays. */
  function* lines(): Generator<SseFrame> {
    for (;;) {
      const at = buffer.indexOf("\n");
      if (at === -1) return;
      const line = buffer.slice(0, at).replace(/\r$/, "");
      buffer = buffer.slice(at + 1);
      if (line === "") {
        const frame = dispatch();
        if (frame !== null) yield frame;
      } else if (line.startsWith(":")) {
        // A comment — the keep-alive the SSE grammar reserves.
      } else if (line.startsWith("data:")) {
        data.push(fieldValue(line, 4));
      } else if (line.startsWith("event:")) {
        event = fieldValue(line, 5);
      }
      // Unknown fields (id:, retry:) carry no meaning for this contract.
    }
  }

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      yield* lines();
    }
    buffer += decoder.decode();
    // The close may leave a last line without its newline — read it too.
    if (buffer !== "") buffer += "\n";
    yield* lines();
    const last = dispatch();
    if (last !== null) yield last;
  } finally {
    reader.releaseLock();
  }
}

/** What one running stream tells its consumer: a data frame's raw payload
 *  (`data` before the end — the consumer knows whether it carries a delta, a
 *  context or sources), the done frame, or the one ending that failed. */
export interface AnswerReader {
  frame(data: string): void;
  done(): void;
  error(code: string): void;
}

/** A consumer callback's own throw, wrapped so the frame loop can tell it
 *  from a read that failed: only the transport degrades to `network`. */
class ConsumerCallbackError {
  constructor(readonly thrown: unknown) {}
}

/** Run one consumer callback. Its throw leaves the loop as the consumer's
 *  own error, never as a network failure. */
function callConsumer(callback: () => void): void {
  try {
    callback();
  } catch (thrown) {
    throw new ConsumerCallbackError(thrown);
  }
}

/** The code a terminal error frame carries — the payload's own `code`, or
 *  the contract's fallback when a malformed frame names none. */
function errorCodeOf(data: string): string {
  try {
    const payload = JSON.parse(data) as { code?: unknown };
    return typeof payload.code === "string" ? payload.code : "unknown";
  } catch {
    return "unknown";
  }
}

/**
 * Read one answer to its single terminal frame. The frame loop, the abort
 * check and the ending rules are the same for every consumer: a data frame
 * hands its raw payload over, `event: done` ends the read, `event: error`
 * ends it with its code (`unknown` when the frame names none), a close
 * without a terminal frame is the silent close the routers' docblocks
 * forbid, named `interrupted`, and a read that throws is `network`. A throw
 * from one of the reader's own callbacks is not a read failure: it reaches
 * the caller unchanged, so a consumer's bug never wears the network face.
 * Every frame is checked against the stop first — after it, nothing reaches
 * the reader and no ending is reported: a chosen stop is no failure.
 */
export async function readAnswer(
  body: ReadableStream<Uint8Array>,
  signal: AbortSignal,
  reader: AnswerReader,
): Promise<void> {
  try {
    for await (const frame of readSse(body)) {
      if (signal.aborted) return;
      if (frame.event === "done") {
        callConsumer(() => reader.done());
        return;
      }
      if (frame.event === "error") {
        callConsumer(() => reader.error(errorCodeOf(frame.data)));
        return;
      }
      callConsumer(() => reader.frame(frame.data));
    }
    if (!signal.aborted) callConsumer(() => reader.error("interrupted"));
  } catch (cause) {
    if (cause instanceof ConsumerCallbackError) throw cause.thrown;
    if (!signal.aborted) reader.error("network");
  }
}
