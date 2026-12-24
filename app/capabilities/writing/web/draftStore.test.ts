/**
 * The writing draft store's transactions, against fake-indexeddb installed
 * on globalThis: the upgrade's policy row, the writer bindings, the write,
 * acknowledge, close and discard contracts with their refusals, the book
 * purge and the protection switch's purge. Node environment: the package
 * provides the IndexedDB API the environment lacks.
 */
import { IDBFactory } from "@shell/lib/test/indexedDb";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  acknowledgeDraft,
  closeDraftSession,
  discardDraft,
  discardDraftGroup,
  listDrafts,
  openDraftSession,
  probeDraftStorage,
  purgeBookDrafts,
  readDraftPolicy,
  setDraftProtection,
  writeDraft,
  type DraftSession,
  type DraftSnapshot,
} from "./draftStore";

beforeEach(() => {
  // A fresh factory per test is the package's documented isolation: no row
  // survives into the next test.
  vi.stubGlobal("indexedDB", new IDBFactory());
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function freshSession(names?: { book?: string; scene?: string }): Promise<DraftSession> {
  const opened = await openDraftSession("b1", "s1", names);
  expect(opened).not.toBeNull();
  return opened!;
}

function snapshot(session: DraftSession, sequence: number, text = "Prosa"): DraftSnapshot {
  return { ...session, sequence, baseRevision: "v1", capturedAt: 1766000000000 + sequence, text };
}

async function written(sequence = 1, text = "Prosa"): Promise<{ session: DraftSession; snap: DraftSnapshot }> {
  const session = await freshSession({ book: "Das Buch", scene: "Die Szene" });
  const snap = snapshot(session, sequence, text);
  expect(await writeDraft(snap)).toBe(true);
  return { session, snap };
}

describe("the upgrade and the policy", () => {
  it("a first open builds the policy row: enabled, epoch 0, an installation id", async () => {
    const policy = await readDraftPolicy();
    expect(policy.enabled).toBe(true);
    expect(policy.policyEpoch).toBe(0);
    expect(policy.installationId).toMatch(/[0-9a-f-]{36}/);
  });

  it("the storage probe writes, reads back and removes its token", async () => {
    await expect(probeDraftStorage()).resolves.toBe(true);
  });

  it("an open against a database of a newer version refuses with its own name", async () => {
    // The store opens version 1; a database already at a newer version
    // answers that open with a VersionError, the real API's refusal.
    const newer = indexedDB.open("narrare-writing-drafts", 2);
    await new Promise<void>((resolve, reject) => {
      newer.onsuccess = () => {
        newer.result.close();
        resolve();
      };
      newer.onerror = () => reject(newer.error);
    });
    await expect(readDraftPolicy()).rejects.toThrow("Draft storage unavailable");
  });
});

describe("openDraftSession", () => {
  it("a fresh session carries the policy's identity, titles and epoch 0, frozen", async () => {
    const opened = await freshSession({ book: "Das Buch", scene: "Die Szene" });
    expect(Object.isFrozen(opened)).toBe(true);
    expect(opened).toMatchObject({
      bookId: "b1", sceneId: "s1", bookEpoch: 0,
      installationId: (await readDraftPolicy()).installationId,
      bookTitle: "Das Buch", sceneTitle: "Die Szene",
    });
    expect(opened.sessionId).toMatch(/[0-9a-f-]{36}/);
  });

  it("a switched-off policy opens no session", async () => {
    await setDraftProtection(false);
    await expect(openDraftSession("b1", "s1")).resolves.toBeNull();
  });
});

describe("writeDraft — the snapshot and its refusals", () => {
  it("stores the snapshot under the session and lists it back", async () => {
    const { snap } = await written();
    expect(await listDrafts()).toEqual([snap]);
  });

  it("a session the store never opened writes nothing", async () => {
    const session = await freshSession();
    const stranger = { ...session, sessionId: "not-mine" };
    await expect(writeDraft(snapshot(stranger, 1))).resolves.toBe(false);
    expect(await listDrafts()).toEqual([]);
  });

  it("a replayed or older sequence is refused — the watermark only moves forward", async () => {
    const { session } = await written(2);
    await expect(writeDraft(snapshot(session, 2))).resolves.toBe(false);
    await expect(writeDraft(snapshot(session, 1))).resolves.toBe(false);
    expect(await listDrafts()).toHaveLength(1);
  });

  it("a writer identity the purge fenced (older book epoch) writes nothing", async () => {
    const { session } = await written();
    await purgeBookDrafts("b1");
    await expect(writeDraft(snapshot(session, 2))).resolves.toBe(false);
    expect(await listDrafts()).toEqual([]);
  });

  it("a value IndexedDB cannot clone refuses the whole transaction and leaves no trace", async () => {
    const session = await freshSession();
    const unclonable = snapshot(session, 1);
    (unclonable as { text: unknown }).text = () => "not a string";
    await expect(writeDraft(unclonable)).rejects.toThrow("Draft transaction failed");
    // No half transaction: the writer watermark did not move, the next
    // proper write lands as the first.
    await expect(writeDraft(snapshot(session, 1))).resolves.toBe(true);
    expect(await listDrafts()).toHaveLength(1);
  });
});

describe("acknowledgeDraft — the save's consumption", () => {
  it("an exact acknowledgement consumes the stored generation", async () => {
    const { snap } = await written();
    await expect(acknowledgeDraft(snap)).resolves.toBe(true);
    expect(await listDrafts()).toEqual([]);
  });

  it("a save that overtakes the local write supersedes that exact generation", async () => {
    const { session } = await written(1);
    await expect(acknowledgeDraft(snapshot(session, 2))).resolves.toBe(true);
    expect(await listDrafts()).toEqual([]);
  });

  it("an older completion with a newer draft stored is kept, not deleted", async () => {
    const { session } = await written(3);
    await expect(acknowledgeDraft(snapshot(session, 1))).resolves.toBe(true);
    expect(await listDrafts()).toHaveLength(1);
  });

  it("a superseding acknowledgement retires a closed writer's last generation outright", async () => {
    const { session } = await written(1);
    await closeDraftSession(session);
    await expect(acknowledgeDraft(snapshot(session, 2))).resolves.toBe(true);
    // The tombstone is gone: no copy remains, and no writer answers anymore.
    expect(await listDrafts()).toEqual([]);
    await expect(writeDraft(snapshot(session, 3))).resolves.toBe(false);
  });

  it("refuses a writer the store never opened", async () => {
    const session = await freshSession();
    const stranger = { ...session, sessionId: "not-mine" };
    await expect(acknowledgeDraft(snapshot(stranger, 1))).resolves.toBe(false);
  });
});

describe("closeDraftSession — the tab's exit", () => {
  it("a stored generation tombstones the writer: the closed binding writes nothing", async () => {
    const { session } = await written();
    await closeDraftSession(session);
    await expect(writeDraft(snapshot(session, 2))).resolves.toBe(false);
    expect(await listDrafts()).toHaveLength(1);
  });

  it("an empty session's binding is removed outright", async () => {
    const session = await freshSession();
    await closeDraftSession(session);
    await expect(writeDraft(snapshot(session, 1))).resolves.toBe(false);
    expect(await listDrafts()).toEqual([]);
    // A second close finds nothing and stays silent.
    await expect(closeDraftSession(session)).resolves.toBeUndefined();
  });
});

describe("discardDraft — the explicit discard", () => {
  it("removes the stored copy and fences the binding at the discarded sequence", async () => {
    const { snap } = await written();
    await expect(discardDraft(snap)).resolves.toBe(true);
    expect(await listDrafts()).toEqual([]);
    // The watermark fences at the discarded sequence: a late or replayed
    // write of the discarded text cannot resurrect it.
    await expect(writeDraft(snap)).resolves.toBe(false);
  });

  it("a never-written snapshot discards to a fence without a stored row", async () => {
    const session = await freshSession();
    const snap = snapshot(session, 1);
    await expect(discardDraft(snap)).resolves.toBe(true);
    await expect(writeDraft(snap)).resolves.toBe(false);
    expect(await listDrafts()).toEqual([]);
  });

  it("refuses an unknown writer", async () => {
    const session = await freshSession();
    const stranger = { ...session, sessionId: "not-mine" };
    await expect(discardDraft(snapshot(stranger, 1))).resolves.toBe(false);
  });

  it("refuses when the writer has moved past the snapshot (drift)", async () => {
    const { session } = await written(2);
    await expect(discardDraft(snapshot(session, 1))).resolves.toBe(false);
    expect(await listDrafts()).toHaveLength(1);
  });

  it("a stored copy that moved ahead of the discarded snapshot refuses — refresh first", async () => {
    const { session, snap } = await written(1);
    const newer = snapshot(session, 2);
    await writeDraft(newer);
    await expect(discardDraft(snap)).resolves.toBe(false);
    // The refusal preceded any delete: the store's truth stands.
    expect(await listDrafts()).toEqual([newer]);
  });

  it("refuses a same-sequence snapshot with different text", async () => {
    const { session } = await written(1, "Prosa");
    await expect(discardDraft(snapshot(session, 1, "Andere Prosa"))).resolves.toBe(false);
    expect(await listDrafts()).toHaveLength(1);
  });
});

describe("discardDraftGroup — one discard naming every collapsed session", () => {
  it("removes every session's stored copy in one transaction", async () => {
    const first = await freshSession();
    const second = await freshSession();
    const snaps = [snapshot(first, 1), snapshot(second, 1)];
    for (const snap of snaps) await writeDraft(snap);
    await expect(discardDraftGroup(snaps)).resolves.toBe(true);
    expect(await listDrafts()).toEqual([]);
    // The live bindings stay usable for later writes.
    await expect(writeDraft(snapshot(first, 2))).resolves.toBe(true);
  });

  it("an empty selection refuses", async () => {
    await expect(discardDraftGroup([])).resolves.toBe(false);
  });

  it("refuses a selection that is not one scene's identical text", async () => {
    const first = await freshSession();
    const second = await freshSession();
    const snaps = [snapshot(first, 1, "Prosa"), snapshot(second, 1, "Andere Prosa")];
    for (const snap of snaps) await writeDraft(snap);
    await expect(discardDraftGroup(snaps)).resolves.toBe(false);
    expect(await listDrafts()).toHaveLength(2);
  });

  it("refuses a selection whose stored rows are partly gone — refresh first", async () => {
    const first = await freshSession();
    const second = await freshSession();
    const snaps = [snapshot(first, 1), snapshot(second, 1)];
    for (const snap of snaps) await writeDraft(snap);
    await discardDraft(snaps[0]!);
    await expect(discardDraftGroup(snaps)).resolves.toBe(false);
    // The refusal preceded any delete: the second row survived untouched.
    expect(await listDrafts()).toEqual([snaps[1]!]);
  });
});

describe("purgeBookDrafts — the confirmed deletion's local fence", () => {
  it("removes the book's writers and drafts and bumps its epoch, other books untouched", async () => {
    const book = await freshSession();
    await writeDraft(snapshot(book, 1));
    const other = await openDraftSession("b2", "s9");
    expect(other).not.toBeNull();
    await writeDraft(snapshot(other!, 1));

    await purgeBookDrafts("b1");
    const remaining = await listDrafts();
    expect(remaining).toHaveLength(1);
    expect(remaining[0]!.bookId).toBe("b2");
    // The old binding is fenced by the bumped epoch; a new session starts
    // at epoch 1.
    await expect(writeDraft(snapshot(book, 2))).resolves.toBe(false);
    const reopened = await openDraftSession("b1", "s1");
    expect(reopened!.bookEpoch).toBe(1);
    expect((await openDraftSession("b2", "s9"))!.bookEpoch).toBe(0);
  });
});

describe("setDraftProtection — the protection switch's own contract", () => {
  it("switching off purges every copy and binding and bumps the epoch", async () => {
    await written();
    await setDraftProtection(false);
    expect(await listDrafts()).toEqual([]);
    const policy = await readDraftPolicy();
    expect(policy.enabled).toBe(false);
    expect(policy.policyEpoch).toBe(1);
    await expect(openDraftSession("b1", "s1")).resolves.toBeNull();
  });

  it("switching back on re-arms with a fresh epoch", async () => {
    await setDraftProtection(false);
    await setDraftProtection(true);
    const policy = await readDraftPolicy();
    expect(policy.enabled).toBe(true);
    expect(policy.policyEpoch).toBe(2);
  });

  it("writing the same state twice is a no-op — the epoch does not move", async () => {
    await setDraftProtection(true);
    const policy = await readDraftPolicy();
    expect(policy.policyEpoch).toBe(0);
  });
});
