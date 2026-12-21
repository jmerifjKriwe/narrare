import * as store from "./draftStore";
import type { DraftSession, DraftSnapshot } from "./draftStore";

export type DraftStatus = "pending" | "protected" | "degraded" | "off";
export type DraftRepository = Pick<
  typeof store,
  "writeDraft" | "acknowledgeDraft" | "discardDraft" | "closeDraftSession"
>;

function completion() {
  let resolve!: (value: boolean | PromiseLike<boolean>) => void;
  const done = new Promise<boolean>((finish) => { resolve = finish; });
  return { done, resolve };
}

type Completion = ReturnType<typeof completion>;
type Write = Completion & { sequence: number; queued?: Completion };

export function createDraftCapture(
  session: DraftSession,
  onStatus: (status: DraftStatus) => void,
  repository: DraftRepository = store,
) {
  let latest: DraftSnapshot | undefined;
  let covered = 0;
  let failed = 0;
  const cleanupFailures = new Set<number>();
  let stopped = false;
  let status: DraftStatus | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let deadline: ReturnType<typeof setTimeout> | undefined;
  let writing: Write | undefined;
  let discarding: { sequence: number; done: Promise<boolean> } | undefined;
  // Only timestamps, never a queue of manuscript copies. A save may cover
  // an arbitrary prefix, leaving the next edit's original deadline intact.
  let pending: {sequence: number; at: number}[] = [];

  function update() {
    if (stopped) return;
    clearTimeout(deadline);
    const first = pending[0];
    const remaining = first ? first.at + 1000 - performance.now() : 0;
    let next: DraftStatus = "protected";
    if (first) {
      if (failed > covered || remaining <= 0) next = "degraded";
      else {
        next = "pending";
        deadline = setTimeout(update, remaining);
      }
    }
    if (cleanupFailures.size) next = "degraded";
    if (status !== next) {
      status = next;
      onStatus(next);
    }
  }

  function confirm(sequence: number) {
    if (sequence <= covered) return;
    covered = sequence;
    pending = pending.filter((edit) => edit.sequence > covered);
    if (!pending.length) {
      clearTimeout(timer);
      timer = undefined;
    }
    if (writing && writing.sequence <= covered) release(writing, true);
    update();
  }

  function release(active: Write, ok: boolean) {
    if (writing !== active) return;
    writing = undefined;
    active.resolve(ok);
    // Only the owner of this queue can drain it. Coverage can release the
    // slot even when the underlying storage promise never settles.
    if (active.queued) active.queued.resolve(flush());
  }

  async function write(active: Write, snapshot: DraftSnapshot) {
    let ok = false;
    try {
      ok = await repository.writeDraft(snapshot);
    } catch {
      // Keep the latest snapshot available for a retry.
    }
    if (writing !== active) return;
    if (ok) {
      confirm(active.sequence);
    } else {
      failed = active.sequence;
      update();
      release(active, false);
    }
  }

  function flush(): Promise<boolean> {
    clearTimeout(timer);
    timer = undefined;
    if (!latest || latest.sequence <= covered) return Promise.resolve(true);
    if (writing) {
      if (writing.sequence === latest.sequence) return writing.done;
      writing.queued ??= completion();
      return writing.queued.done;
    }
    const active: Write = { sequence: latest.sequence, ...completion() };
    writing = active;
    void write(active, latest);
    return active.done;
  }

  function change(text: string, baseRevision: string | null): DraftSnapshot {
    if (stopped) throw new Error("Draft capture closed");
    const sequence = (latest?.sequence ?? 0) + 1;
    const capturedAt = Date.now();
    const at = performance.now();
    latest = Object.freeze({...session, sequence, capturedAt, text, baseRevision});
    // If storage stalls indefinitely, one expired marker covers every
    // expired edit up to its sequence. Keep precise deadlines for recent input.
    if (pending[1] && pending[1].at <= at - 1000) {
      const expired = pending.findLastIndex((edit) => edit.at <= at - 1000);
      pending.splice(0, expired);
    }
    pending.push({ sequence, at });
    if (timer === undefined) {
      timer = setTimeout(() => {
        void flush();
      }, 500);
    }
    if (pending.length === 1) update();
    return latest;
  }

  async function acknowledge(snapshot: DraftSnapshot): Promise<boolean> {
    if (
      snapshot.sessionId !== session.sessionId ||
      !latest ||
      snapshot.sequence > latest.sequence
    ) return false;
    confirm(snapshot.sequence);
    const ok = await repository.acknowledgeDraft(snapshot).catch(() => false);
    if (ok) cleanupFailures.delete(snapshot.sequence);
    else cleanupFailures.add(snapshot.sequence);
    update();
    return ok;
  }

  // Discard fences one generation. A later change keeps the same session
  // and a higher sequence, even while the cleanup transaction is pending.
  function discard(snapshot: DraftSnapshot): Promise<boolean> {
    if (discarding?.sequence === snapshot.sequence && snapshot.sessionId === session.sessionId) {
      return discarding.done;
    }
    if (discarding || stopped || snapshot !== latest) return Promise.resolve(false);
    const done = discardCurrent(snapshot).finally(() => {
      discarding = undefined;
    });
    discarding = { sequence: snapshot.sequence, done };
    return done;
  }

  async function discardCurrent(snapshot: DraftSnapshot): Promise<boolean> {
    const ok = await repository.discardDraft(snapshot).catch(() => false);
    if (ok) {
      for (const sequence of cleanupFailures) {
        if (sequence <= snapshot.sequence) cleanupFailures.delete(sequence);
      }
      confirm(snapshot.sequence);
    } else {
      cleanupFailures.add(snapshot.sequence);
    }
    update();
    return ok;
  }

  async function teardown(): Promise<boolean> {
    stopped = true;
    clearTimeout(deadline);
    const ok = await flush();
    try {
      await repository.closeDraftSession(session);
      return ok;
    } catch {
      return false;
    }
  }

  return {change, acknowledge, discard, flush, teardown};
}

export type DraftCapture = ReturnType<typeof createDraftCapture>;
