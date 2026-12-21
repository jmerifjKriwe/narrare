export type DraftPolicy = Readonly<{
  installationId: string;
  enabled: boolean;
  policyEpoch: number;
}>;

export type DraftSession = Readonly<{
  installationId: string;
  policyEpoch: number;
  bookEpoch: number;
  bookId: string;
  sceneId: string;
  sessionId: string;
  /** The names the writer knows, for the offline reader's card — never
   *  manuscript text, and never part of the writer identity (a rename
   *  must not orphan a binding). */
  bookTitle?: string;
  sceneTitle?: string;
}>;

export type DraftSnapshot = DraftSession & Readonly<{
  sequence: number;
  baseRevision: string | null;
  capturedAt: number;
  text: string;
}>;

type Writer = DraftSession & { watermark: number; closed?: boolean };

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("narrare-writing-drafts", 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      db.createObjectStore("meta").put({
        installationId: crypto.randomUUID(), enabled: true, policyEpoch: 0,
      }, "policy");
      for (const name of ["writers", "drafts"]) {
        db.createObjectStore(name, { keyPath: "sessionId" }).createIndex("book", "bookId");
      }
    };
    request.onerror = () => reject(new Error("Draft storage unavailable"));
    request.onblocked = () => {
      request.onsuccess = () => request.result.close();
      reject(new Error("Draft storage blocked"));
    };
    request.onsuccess = () => resolve(request.result);
  });
}

function result<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(new Error("Draft request failed"));
  });
}

type Stores = { meta: IDBObjectStore; writers: IDBObjectStore; drafts: IDBObjectStore };

// Only await requests from this transaction inside the callback. Request success
// alone says nothing about commit (including quota failures at commit time).
async function transact<T>(operation: (stores: Stores) => Promise<T>): Promise<T> {
  const db = await openDatabase();
  try {
    const tx = db.transaction(["meta", "writers", "drafts"], "readwrite");
    const committed = new Promise<boolean>((resolve) => {
      tx.oncomplete = () => resolve(true);
      tx.onabort = () => resolve(false);
    });
    try {
      const value = await operation({
        meta: tx.objectStore("meta"),
        writers: tx.objectStore("writers"),
        drafts: tx.objectStore("drafts"),
      });
      if (await committed) return value;
    } catch {
      try {
        tx.abort();
      } catch {
        // Already aborted by IndexedDB.
      }
    }
    throw new Error("Draft transaction failed");
  } finally {
    db.close();
  }
}

export function readDraftPolicy(): Promise<DraftPolicy> {
  return transact(({meta}) => result(meta.get("policy")));
}

export function probeDraftStorage(): Promise<boolean> {
  return transact(async ({meta}) => {
    const token = crypto.randomUUID();
    meta.put(token, "probe");
    const valid = await result(meta.get("probe")) === token;
    meta.delete("probe");
    return valid;
  });
}

export function openDraftSession(
  bookId: string,
  sceneId: string,
  names?: { book?: string | undefined; scene?: string | undefined },
): Promise<DraftSession | null> {
  return transact(async ({meta, writers}) => {
    const policy: DraftPolicy = await result(meta.get("policy"));
    if (!policy.enabled) return null;
    const session: DraftSession = {
      installationId: policy.installationId,
      policyEpoch: policy.policyEpoch,
      bookEpoch: (await result(meta.get(["book", bookId]))) ?? 0,
      bookId, sceneId, sessionId: crypto.randomUUID(),
      ...(names?.book ? {bookTitle: names.book} : {}),
      ...(names?.scene ? {sceneTitle: names.scene} : {}),
    };
    writers.add({...session, watermark: 0});
    return Object.freeze(session);
  });
}

// Purge and disable remove the registrations in the same transaction. No
// snapshot operation can create one, even after re-enable or database loss.
function sameWriter(row: DraftSession, session: DraftSession): boolean {
  return row.sessionId === session.sessionId &&
    row.installationId === session.installationId &&
    row.policyEpoch === session.policyEpoch && row.bookEpoch === session.bookEpoch &&
    row.bookId === session.bookId && row.sceneId === session.sceneId;
}

async function lookup(writers: IDBObjectStore, session: DraftSession): Promise<Writer | undefined> {
  const row: Writer | undefined = await result(writers.get(session.sessionId));
  if (row && sameWriter(row, session)) return row;
}

export function writeDraft(snapshot: DraftSnapshot): Promise<boolean> {
  return transact(async ({writers, drafts}) => {
    const row = await lookup(writers, snapshot);
    if (!row || row.closed || row.watermark >= snapshot.sequence) return false;
    writers.put({...row, watermark: snapshot.sequence});
    drafts.put(snapshot);
    return true;
  });
}

export function acknowledgeDraft(snapshot: DraftSnapshot): Promise<boolean> {
  return transact(async ({writers, drafts}) => {
    const row = await lookup(writers, snapshot);
    if (!row) return false;
    const current: DraftSnapshot | undefined = await result(drafts.get(row.sessionId));
    // The writer watermark and stored generation were committed together.
    // A save that overtakes the local write supersedes that exact generation.
    if (current) {
      if (!sameWriter(current, row) || current.sequence !== row.watermark) return false;
      const exact = current.sequence === snapshot.sequence;
      const superseded = snapshot.sequence > row.watermark;
      if (!exact && !superseded) return true; // Older completion, newer draft.
      drafts.delete(current.sessionId);
      if (row.closed) {
        writers.delete(row.sessionId);
        return true;
      }
    }
    if (snapshot.sequence > row.watermark) writers.put({...row, watermark: snapshot.sequence});
    return true;
  });
}

export function closeDraftSession(session: DraftSession): Promise<void> {
  return transact(async ({writers, drafts}) => {
    const row = await lookup(writers, session);
    if (!row) return;
    if (await result(drafts.count(row.sessionId))) writers.put({...row, closed: true});
    else writers.delete(row.sessionId);
  });
}

export function listDrafts(): Promise<DraftSnapshot[]> {
  return transact(({drafts}) => result(drafts.getAll()));
}

function discard(selected: readonly DraftSnapshot[], requireStored: boolean): Promise<boolean> {
  return transact(async ({writers, drafts}) => {
    const first = selected[0];
    if (!first) return false;
    const checked: Writer[] = [];
    for (const snapshot of selected) {
      if (snapshot.bookId !== first.bookId || snapshot.sceneId !== first.sceneId ||
        snapshot.text !== first.text) return false;
      const row = await lookup(writers, snapshot);
      if (!row || row.watermark > snapshot.sequence) return false;
      const current: DraftSnapshot | undefined = await result(drafts.get(row.sessionId));
      if (!current && requireStored) return false;
      if (current && !sameWriter(current, row)) return false;
      // An older stored copy is this writer's own late generation: the
      // explicit discard retires it and fences at the discarded sequence.
      // Only a newer stored copy refuses — refresh first.
      if (current && current.sequence > snapshot.sequence) return false;
      if (current && current.sequence === snapshot.sequence &&
        current.text !== snapshot.text) return false;
      checked.push({...row, watermark: snapshot.sequence});
    }
    for (const row of checked) {
      drafts.delete(row.sessionId);
      // Keep live bindings usable; delayed writes through the selected
      // sequence are fenced by the watermark. Closed bindings need no tombstone.
      if (row.closed) writers.delete(row.sessionId);
      else writers.put(row);
    }
    return true;
  });
}

export function discardDraft(snapshot: DraftSnapshot): Promise<boolean> {
  return discard([snapshot], false);
}

export function discardDraftGroup(selected: readonly DraftSnapshot[]): Promise<boolean> {
  return discard(selected, true);
}

export function purgeBookDrafts(bookId: string): Promise<void> {
  return transact(async ({meta, writers, drafts}) => {
    const key = ["book", bookId];
    meta.put(((await result(meta.get(key))) ?? 0) + 1, key);
    for (const store of [writers, drafts]) {
      for (const id of await result(store.index("book").getAllKeys(bookId))) store.delete(id);
    }
  });
}

export function setDraftProtection(enabled: boolean): Promise<void> {
  return transact(async ({meta, writers, drafts}) => {
    const policy: DraftPolicy = await result(meta.get("policy"));
    if (policy.enabled === enabled) return;
    if (!enabled) {
      writers.clear();
      drafts.clear();
      meta.clear();
    }
    meta.put({...policy, enabled, policyEpoch: policy.policyEpoch + 1}, "policy");
  });
}
