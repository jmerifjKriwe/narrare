import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createDraftCapture, type DraftStatus } from "./draftCapture";
import type { DraftSnapshot } from "./draftStore";

const session = {
  installationId: "local", bookId: "book", sceneId: "scene",
  sessionId: "tab", policyEpoch: 0, bookEpoch: 0,
};

function setup(
  write = async () => true,
  acknowledgeDraft = async () => true,
  discardDraft = async () => true,
) {
  const writes: DraftSnapshot[] = [];
  const statuses: DraftStatus[] = [];
  const capture = createDraftCapture(session, (status) => statuses.push(status), {
    writeDraft(snapshot) {
      writes.push(snapshot);
      return write();
    },
    acknowledgeDraft,
    discardDraft,
    closeDraftSession: async () => {},
  });
  return { ...capture, writes, statuses };
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

it("issues at 500 ms and warns at 1000 ms even during continuous input", async () => {
  const { change, writes, statuses } = setup(() => new Promise<boolean>(() => {}));
  for (let i = 0; i < 10; i++) {
    change(String(i), "v1");
    await vi.advanceTimersByTimeAsync(100);
    if (i === 4) {
      expect(writes).toHaveLength(1);
      expect(writes[0]).toMatchObject({ sequence: 5, text: "4" });
    }
    if (i < 9) expect(statuses.at(-1)).toBe("pending");
  }
  expect(writes).toHaveLength(1);
  expect(statuses.at(-1)).toBe("degraded");
});

it("captures a single key, exact UTF-8 and empty text without an unload", async () => {
  const { change, writes, statuses } = setup();
  for (const text of ["x", " \r\né🙂e\u0301\n", ""]) {
    const capturedAt = Date.now();
    const snapshot = change(text, "rev");
    await vi.advanceTimersByTimeAsync(500);
    expect(writes.at(-1)).toEqual({
      ...session, text, baseRevision: "rev", capturedAt, sequence: writes.length,
    });
    expect(snapshot).toEqual(writes.at(-1));
    expect(statuses.at(-1)).toBe("protected");
  }
});

it("keeps a failed change available to flush and resolves on late confirmation", async () => {
  let finish!: (ok: boolean) => void;
  let attempt = 0;
  const capture = setup(async () => {
    if (++attempt === 1) throw new Error("quota");
    return new Promise<boolean>((resolve) => { finish = resolve; });
  });
  const first = capture.change("a", null);
  await vi.advanceTimersByTimeAsync(500);
  expect(capture.statuses.at(-1)).toBe("degraded");
  const retry = capture.flush();
  await vi.advanceTimersByTimeAsync(600);
  expect(capture.statuses.at(-1)).toBe("degraded");
  finish(true);
  await retry;
  expect(capture.writes).toEqual([first, first]);
  expect(capture.statuses.at(-1)).toBe("protected");
});

it("server success covers only its prefix and supersedes a late failure", async () => {
  let fail!: (ok: boolean) => void;
  const capture = setup(() => new Promise<boolean>((resolve) => { fail = resolve; }));
  const first = capture.change("a", null);
  await vi.advanceTimersByTimeAsync(500);
  const second = capture.change("ab", null);
  await capture.acknowledge(first);
  expect(capture.statuses.at(-1)).toBe("pending");
  await capture.acknowledge(second);
  fail(false);
  await vi.advanceTimersByTimeAsync(1000);
  expect(capture.statuses.at(-1)).toBe("protected");
  expect(capture.writes).toEqual([first]);
});

it("an older completion cannot reset the next edit's deadline", async () => {
  let finish!: (ok: boolean) => void;
  const capture = setup(() => new Promise<boolean>((resolve) => { finish = resolve; }));
  capture.change("a", null);
  await vi.advanceTimersByTimeAsync(500);
  capture.change("b", null);
  await vi.advanceTimersByTimeAsync(400);
  finish(true);
  await vi.advanceTimersByTimeAsync(599);
  expect(capture.statuses.at(-1)).toBe("pending");
  await vi.advanceTimersByTimeAsync(1);
  expect(capture.statuses.at(-1)).toBe("degraded");
});

it("flushes once on teardown and cancels discarded changes", async () => {
  const capture = setup();
  const snapshot = capture.change("a", null);
  await capture.teardown();
  const other = setup();
  await other.discard(other.change("b", null));
  await vi.advanceTimersByTimeAsync(1200);
  expect(capture.writes).toEqual([snapshot]);
  expect(other.writes).toEqual([]);
  expect(other.statuses.at(-1)).toBe("protected");
});

it("reports failed cleanup until retry succeeds without writing saved text", async () => {
  let ok = false;
  const capture = setup(undefined, async () => ok);
  const snapshot = capture.change("a", "base");
  expect(await capture.acknowledge(snapshot)).toBe(false);
  expect(capture.statuses.at(-1)).toBe("degraded");
  ok = true;
  expect(await capture.acknowledge(snapshot)).toBe(true);
  expect(capture.statuses.at(-1)).toBe("protected");
  await vi.advanceTimersByTimeAsync(1000);
  expect(capture.writes).toEqual([]);
});

it("measures elapsed protection time through a backward wall-clock adjustment", async () => {
  const capture = setup(() => new Promise<boolean>(() => {}));
  capture.change("first", null);
  await vi.advanceTimersByTimeAsync(500);
  const adjusted = Date.now() - 60_000;
  vi.setSystemTime(adjusted);
  expect(capture.change("second", null).capturedAt).toBe(adjusted);
  await vi.advanceTimersByTimeAsync(499);
  expect(capture.statuses.at(-1)).toBe("pending");
  await vi.advanceTimersByTimeAsync(1);
  expect(capture.statuses.at(-1)).toBe("degraded");
});

it("coalesces a prolonged stall and drains only the latest text on recovery", async () => {
  let resume!: (ok: boolean) => void;
  const stall = new Promise<boolean>((resolve) => { resume = resolve; });
  const capture = setup(() => stall);
  const first = capture.change("first", null);
  await vi.advanceTimersByTimeAsync(500);
  for (let i = 0; i < 100; i++) {
    capture.change(String(i), "rev");
    await vi.advanceTimersByTimeAsync(100);
  }
  expect(capture.statuses.at(-1)).toBe("degraded");
  expect(capture.writes).toEqual([first]);
  resume(true);
  await vi.advanceTimersByTimeAsync(0);
  expect(capture.writes).toHaveLength(2);
  expect(capture.writes[1]).toMatchObject({ sequence: 101, text: "99" });
  expect(capture.statuses.at(-1)).toBe("protected");
});

it("shares an outstanding discard and continues the writer for intervening edits", async () => {
  let finish!: (ok: boolean) => void;
  const delayed = new Promise<boolean>((resolve) => { finish = resolve; });
  let calls = 0;
  const capture = setup(undefined, undefined, () => {
    calls++;
    return delayed;
  });
  const old = capture.change("discard", null);
  const first = capture.discard(old);
  const duplicate = capture.discard(old);
  const newer = capture.change("keep", null);
  finish(true);
  expect(await first).toBe(true);
  expect(await duplicate).toBe(true);
  expect(calls).toBe(1);
  expect(capture.statuses.at(-1)).toBe("pending");
  await vi.advanceTimersByTimeAsync(500);
  const after = capture.change("after", null);
  await capture.flush();
  expect(capture.writes).toEqual([newer, after]);
  expect(capture.statuses.at(-1)).toBe("protected");
});

it("issues a new write within 500 ms after the server covers a permanent stall", async () => {
  let calls = 0;
  const capture = setup(() => ++calls === 1 ? new Promise<boolean>(() => {}) : Promise.resolve(true));
  const first = capture.change("first", null);
  const original = capture.flush();
  expect(await capture.acknowledge(first)).toBe(true);
  const next = capture.change("second", "rev");
  await vi.advanceTimersByTimeAsync(500);
  expect(capture.writes).toEqual([first, next]);
  expect(capture.statuses.at(-1)).toBe("protected");
  expect(await original).toBe(true);
});

for (const lateResult of [true, false]) {
  it(`isolates the next queue when a covered write resolves to ${lateResult}`, async () => {
    const finishes: Array<(ok: boolean) => void> = [];
    const capture = setup(() => new Promise<boolean>((resolve) => { finishes.push(resolve); }));
    const first = capture.change("first", null);
    await vi.advanceTimersByTimeAsync(500);
    const second = capture.change("second", null);
    await vi.advanceTimersByTimeAsync(500);
    const queued = capture.flush();
    await capture.acknowledge(first);
    expect(capture.writes).toEqual([first, second]);

    const third = capture.change("third", null);
    await vi.advanceTimersByTimeAsync(500);
    const pending = capture.flush();
    finishes[0]?.(lateResult);
    await vi.advanceTimersByTimeAsync(0);
    expect(capture.flush()).toBe(pending);
    expect(capture.writes).toEqual([first, second]);
    finishes[1]?.(true);
    expect(await queued).toBe(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(capture.writes).toEqual([first, second, third]);
    finishes[2]?.(true);
    expect(await pending).toBe(true);
    expect(capture.statuses.at(-1)).toBe("protected");
  });
}

it("keeps a newer failed cleanup visible after an older discard succeeds", async () => {
  let finish!: (ok: boolean) => void;
  let ok = false;
  const capture = setup(undefined, async () => ok,
    () => new Promise<boolean>((resolve) => { finish = resolve; }));
  const discarding = capture.discard(capture.change("old", null));
  const newer = capture.change("new", null);
  expect(await capture.acknowledge(newer)).toBe(false);
  expect(capture.statuses.at(-1)).toBe("degraded");
  finish(true);
  expect(await discarding).toBe(true);
  expect(capture.statuses.at(-1)).toBe("degraded");
  ok = true;
  expect(await capture.acknowledge(newer)).toBe(true);
  expect(capture.statuses.at(-1)).toBe("protected");
});

describe("the refusal and teardown edges", () => {
  it("an acknowledgement for a stranger's session or a future sequence is refused", async () => {
    const capture = setup();
    const snapshot = capture.change("a", null);
    const stranger = { ...snapshot, sessionId: "other-tab" };
    expect(await capture.acknowledge(stranger)).toBe(false);
    expect(await capture.acknowledge({ ...snapshot, sequence: 5 })).toBe(false);
    expect(capture.writes).toEqual([]);
  });

  it("a teardown whose close fails answers false although the flush landed", async () => {
    const capture = createDraftCapture(session, () => {}, {
      writeDraft: async () => true,
      acknowledgeDraft: async () => true,
      discardDraft: async () => true,
      closeDraftSession: async () => {
        throw new Error("storage refused");
      },
    });
    capture.change("a", null);
    expect(await capture.teardown()).toBe(false);
  });
});
